"""Matriz de declarações fixadas dos especialistas, sem consultar microdados."""

import argparse
import importlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from datasus_gateway_core.dictionary import (
    SchemaConsistencyError,
    normalized_type,
    render_bus_matrix,
    schema_fingerprint,
    validate_query_spec,
    validate_spec,
)
from datasus_gateway_core.profile import DatasetProfile
from datasus_gateway_core.schema import ColumnSpec, DatasetSpec, Origin, QueryDatasetSpec
from datasus_gateway_core.storage import atomic_write, canonical
from examples.sia_pa import build_spec

# Revisões verificadas em 30/12/2026. O nome local pode ainda ser -gateway.
REVISIONS = {
    'sia-sus-datasource': ('sia-sus-gateway', 'b6028c7eccd77350cecf2981a4350b05342f8852'),
    'sih-sus-datasource': ('sih-sus-gateway', 'a08d457bd166f5f89ef1624009db250e9de7897b'),
    'sim-sus-datasource': ('sim-sus-gateway', 'fbaf432132d23a1f6e5161e6f1549ee7c6a74d17'),
    'cnes-datasource': ('cnes-gateway', '65c2944d214fb2533a7a22b6947ad84a641a7c3b'),
    'painel-oncologia-datasource': ('painel-oncologia-gateway', '9fefcbb0b24d95a8cbb49db1287826dc1ae36fc9'),
    'tabnet-data-framework': ('tabnet-data-framework', 'ac2e855c1a73c3acb6c5b9c447af8d21c14e41f7'),
    'aps-datasource': ('aps-datasource', 'a506d25e04c626a5a4ae0563d0de7b9d2e23b255'),
    'ibge-datasource': ('ibge-datasource', 'cfbf64134d0209fb5f314170b81b9ec2250124e5'),
    'pns-datasource': ('pns-datasource', 'e0abf6efe347a0d7c774ae07555e3dd7dfd6f0ee'),
    'medication-data-framework': ('medication-data-framework', '5a22cf4069ad93ad3e2140a6a18826a2856e6b83'),
    'ans-datasource': ('ans-datasource', 'e4ff6f2b2a291559cb4c442b3a906c0bf0c8be3b'),
    'vigitel-datasource': ('vigitel-datasource', 'dc20c2fe4dee05b2187c95c0a384423ce2cef3b4'),
}

# Aliases dimensionais textuais; níveis e papéis de cada coluna continuam vindos da declaração.
DIMENSIONS = {
    'CNES': 'cnes',
    'município IBGE': 'municipio',
    'município IBGE (7) / DATASUS (6)': 'municipio',
    'estabelecimento (CNES)': 'cnes',
    'estabelecimento': 'cnes',
    'tempo de processamento': 'tempo_processamento',
    'tempo de atendimento': 'tempo_atendimento',
    'tempo de liberação': 'tempo_liberacao',
    'tempo de referência': 'tempo_referencia',
    'procedimento SIGTAP': 'procedimento_sigtap',
    'procedimento': 'procedimento_sigtap',
    'sigtap': 'procedimento_sigtap',
    'CID-10': 'cid10',
    'cid': 'cid10',
    'idade/faixa etária': 'idade',
    'idade/faixa': 'idade',
    'idade / faixa etária': 'idade',
    'faixa_etaria': 'idade',
    'instrumento de registro': 'instrumento',
    'raça/cor': 'raca_cor',
    'região de saúde (CIR)': 'regiao_saude',
}

TYPE_ALIASES = {
    'VARCHAR2': 'text',
    'CHAR': 'text',
    'code': 'text',
    'cbo': 'text',
    'competence': 'text',
    'flag': 'text',
    'booleano': 'boolean',
    'texto AAAA': 'text',
    'texto AAAAMM': 'text',
    'texto AAAAQn': 'text',
    'texto MM/AAAA': 'text',
    'texto MMM/AAAA': 'text',
    'texto numérico': 'text',
    'texto numérico com separador de milhar "," e decimal "." (forma 9,999.99)': 'text',
    'lista de AAAAMM': 'json',
    'lista de meses': 'json',
    'lista de texto': 'json',
    'objeto chave → lista': 'json',
}
SIA_ROLE = {
    'atributo': 'atributo',
    'dado de pessoa': 'atributo',
    'dimensão': 'dimensao',
    'identificador técnico': 'identificador_tecnico',
    'medida': 'medida',
}
PERSONAL = {
    'dado sensível': 'dado_sensivel',
    'identificador direto': 'identificador_direto',
    'não pessoal': 'nao_pessoal',
    'quase-identificador': 'quase_identificador',
    'sensivel': 'dado_sensivel',
    'pseudonimo': 'quase_identificador',
    'pessoal_se_pf': 'quase_identificador',
}


def git(workspace: Path, repo: str, *args: str) -> bytes:
    """Lê apenas a revisão local explicitamente indicada."""
    name, _ = REVISIONS[repo]
    return subprocess.check_output(['git', '-C', str(workspace / name), *args])


def declared_json(workspace: Path, repo: str, path: str) -> Any:  # noqa: ANN401 - artefato JSON de fonte
    """Lê a declaração versionada, sem mostrar o conteúdo de registros de dados."""
    return json.loads(git(workspace, repo, 'show', f'{REVISIONS[repo][1]}:{path}'))


def archive(workspace: Path, repo: str, target: Path, *paths: str) -> None:
    """Extrai somente código e metadados necessários da revisão fixada."""
    data = git(workspace, repo, 'archive', REVISIONS[repo][1], *paths)
    with tarfile.open(fileobj=io.BytesIO(data)) as snapshot:
        snapshot.extractall(target, filter='data')


def _project_fields(model: type[DatasetSpec] | type[ColumnSpec], raw: dict[str, Any]) -> dict[str, Any]:
    """Retém os campos comuns da declaração, aceitando os aliases públicos."""
    return {
        name: raw[name] if name in raw else raw[field.alias]
        for name, field in model.model_fields.items()
        if name in raw or field.alias in raw
    }


def _dimension(value: str | None) -> str | None:
    return DIMENSIONS.get(value, value) if value else None


def _type(value: str) -> str:
    if value.startswith('texto '):
        mapped = 'text'
    elif value.startswith('inteiro ('):
        mapped = 'integer'
    else:
        mapped = TYPE_ALIASES.get(value, value)
    normalized_type(mapped)
    return mapped


def project_native(raw: dict[str, Any]) -> DatasetSpec:
    """Projeta o vocabulário comum sem perder a identidade contextual TabNet."""
    model = QueryDatasetSpec if 'query_fields' in raw else DatasetSpec
    data = _project_fields(model, raw)
    columns = []
    for original in data['columns']:
        column = _project_fields(ColumnSpec, original)
        column['data_type'] = _type(column['data_type'])
        column['conformed_dimension'] = _dimension(column.get('conformed_dimension'))
        columns.append(ColumnSpec.model_validate(column))
    aliases = {column.name: column.source_name for column in columns}
    originals = {column.source_name for column in columns}
    # Alguns schemas do IBGE anotam separadamente a caixa ou classificação do
    # campo no próprio nome original. O prefixo explícito preserva a chave.
    for key in data['candidate_key']:
        annotated = [name for name in originals if name.startswith(key + ' (')]
        if len(annotated) == 1:
            aliases[key] = annotated[0]
    if data['id'] == 'ibge_projecao_2024_uf_sexo_idade':
        # O schema declara o ano como cabeçalho da coluna, após despivotar.
        aliases['ano (coluna)'] = aliases['ano_referencia']
    data['candidate_key'] = tuple(k if k in originals else aliases.get(k, k) for k in data['candidate_key'])
    data['columns'] = tuple(columns)
    data['absent_dimensions'] = {_dimension(k): v for k, v in data.get('absent_dimensions', {}).items()}
    return model.model_validate(data)


def sia_specs(workspace: Path) -> list[DatasetSpec]:
    """Projeta as chaves candidatas e dimensões expressas nas declarações legadas do SIA."""
    data = declared_json(workspace, 'sia-sus-datasource', 'docs/source-schemas.json')['datasets']
    result = []
    for name, spec in data.items():
        columns = []
        for column in spec['columns']:
            origin = column['origin'][0]
            columns.append(
                ColumnSpec(
                    name=column['name'],
                    source_name=column['name'],
                    description=column['description'],
                    data_type=_type(column['source_type'] or 'text'),
                    role=SIA_ROLE[column['role']],
                    personal_data=PERSONAL.get(column['personal_data'], column['personal_data']),
                    nullability='não aferida nesta matriz',
                    conformed_dimension=_dimension(column['conformed']),
                    finest_level=column['grain_level'],
                    origin=Origin(kind=origin['kind'], reference=origin['reference']),
                )
            )
        names = {column.source_name for column in columns}
        key = next(
            (tuple(k['columns']) for k in spec['grain']['keys'] if set(k['columns']) <= names and k['columns']), ()
        )
        result.append(
            DatasetSpec(
                id='sia.declarado.' + name,
                name=spec['title'],
                source=spec['source'],
                location=spec['file_pattern'],
                layout=spec['layout'],
                access='público, com limites de divulgação',
                format='declaração do especialista',
                periodicity=spec['periodicity'],
                lag=spec['known_lag'],
                republication=spec['republication'],
                grain=spec['grain']['statement'],
                candidate_key=key,
                columns=tuple(columns),
                limits=tuple(spec['notes'])
                + ('Chave candidata e grão declarados na fonte, sem alegar unicidade nesta projeção.',),
            )
        )
    return result


def cnes_specs(workspace: Path, temporary: Path) -> list[DatasetSpec]:
    """Usa o construtor CNES da revisão fixada e projeta o contrato legado."""
    repo = 'cnes-datasource'
    root = temporary / 'cnes'
    root.mkdir()
    archive(workspace, repo, root, 'src/cnes', 'docs/study/cnes-leiaute.json', 'docs/study/cnes-leiaute-oficial.json')
    sys.path.insert(0, str(root / 'src'))
    try:
        source = importlib.import_module('cnes.schema').carregar(root)
    finally:
        sys.path.pop(0)
    specs = []
    for dataset in source:
        raw = dataset.model_dump(mode='json')
        columns = tuple(
            ColumnSpec(
                name=c['nome'],
                source_name=c['nome'],
                description=c['descricao'] or c['nome'],
                data_type=_type(c['tipo']),
                role='atributo' if c['papel'] == 'dado_de_pessoa' else c['papel'],
                personal_data=PERSONAL.get(c['dado_pessoal'], c['dado_pessoal']),
                nullability='nulo esperado' if c['nulo_esperado'] else 'nulo não esperado',
                conformed_dimension=_dimension(c['dimensao']),
                finest_level=c['nivel'],
                origin=Origin(
                    kind=c['origem']['estado'],
                    reference=str(c['origem']['documento'] or c['origem']['arquivo'] or raw['padrao_arquivo']),
                ),
            )
            for c in raw['colunas']
        )
        specs.append(
            DatasetSpec(
                id='cnes.' + raw['nome'],
                name=raw['titulo'],
                source=raw['fonte'],
                location=raw['padrao_arquivo'],
                layout='Leiaute declarado pelo especialista CNES',
                access='público com restrições',
                format='declaração CNES',
                periodicity=raw['periodicidade'],
                lag=raw['defasagem'],
                republication=raw['republicacao'],
                grain=raw['grao'],
                candidate_key=tuple(raw['chave_candidata']),
                columns=columns,
                limits=('Projeção da declaração do especialista para a matriz.',),
            )
        )
    return specs


def native_python(
    workspace: Path, temporary: Path, repo: str, module: str, paths: tuple[str, ...]
) -> list[DatasetSpec]:
    """Importa tipos/geradores do próprio especialista em árvore descartável."""
    root = temporary / repo
    root.mkdir()
    archive(workspace, repo, root, *paths)
    sys.path.insert(0, str(root / 'src'))
    try:
        loaded = importlib.import_module(module)
        if repo == 'sih-sus-datasource':
            local = importlib.import_module('sih_sus_datasource.schema')
            return [
                project_native(loaded.shared_schema(spec, '202610', derived=True).model_dump(mode='json'))
                for spec in local.DATASETS.values()
            ]
        return [
            project_native(loaded.declared_schema(edition, derived=True).model_dump(mode='json'))
            for edition in ('final/DOPR2025', 'preliminar/DOPR2026')
        ]
    finally:
        sys.path.pop(0)


def ibge_specs(workspace: Path, temporary: Path) -> list[DatasetSpec]:
    """Usa o módulo pydantic do especialista de população."""
    path = temporary / 'ibge_schema.py'
    path.write_bytes(
        git(workspace, 'ibge-datasource', 'show', REVISIONS['ibge-datasource'][1] + ':scripts/study/ibge_schema.py')
    )
    module_spec = importlib.util.spec_from_file_location('ibge_pinned_schema', path)
    assert module_spec and module_spec.loader
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[module_spec.name] = module
    module_spec.loader.exec_module(module)
    return [project_native(spec.model_dump(mode='json')) for spec in module.DATASETS]


def aps_specs(workspace: Path) -> list[DatasetSpec]:
    """Lê o artefato gerado pelo módulo APS, com aliases públicos."""
    raw = declared_json(workspace, 'aps-datasource', 'docs/study/evidencias/aps-grao-dimensoes/schema.json')
    return [project_native(spec) for spec in raw['conjuntos']]


def tabnet_specs(workspace: Path, temporary: Path, python: Path) -> list[DatasetSpec]:
    """Executa o adaptador contextual publicado usando as dependências do próprio TabNet."""
    repo = 'tabnet-data-framework'
    root = temporary / repo
    root.mkdir()
    archive(workspace, repo, root, 'tabnet_framework')
    code = """
import json
from tabnet_framework.siscan.schema.breast import build_datasets, LAYOUT_FILE
from tabnet_framework.siscan.schema.shared import shared_query_schema
layout = json.loads(LAYOUT_FILE.read_text())
print(json.dumps([shared_query_schema(spec, layout['formularios'][spec.name]).model_dump(mode='json')
                  for spec in build_datasets()], ensure_ascii=False))
"""
    output = subprocess.check_output([str(python), '-c', code], cwd=root, env={**os.environ, 'PYTHONPATH': str(root)})
    return [project_native(spec) for spec in json.loads(output)]


def main() -> None:
    """Gera a matriz e registra tanto as entradas quanto as lacunas reais."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tabnet-python', type=Path, required=True)
    parser.add_argument('--profile', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    workspace = args.workspace.resolve()
    coverage = {}
    pa = build_spec()
    profile = DatasetProfile.model_validate_json(args.profile.read_bytes())
    specs = [pa]
    inputs = {
        'sia-sus-datasource': ['docs/source-schemas.json'],
        'cnes-datasource': ['src/cnes/schema.py', 'docs/study/cnes-leiaute.json'],
        'sih-sus-datasource': ['src/sih_sus_datasource/schema/shared.py'],
        'sim-sus-datasource': [
            'src/sim_sus_datasource/schema/__init__.py',
            'src/sim_sus_datasource/schema/layouts.json',
        ],
        'ibge-datasource': ['scripts/study/ibge_schema.py'],
        'aps-datasource': ['docs/study/evidencias/aps-grao-dimensoes/schema.json'],
        'tabnet-data-framework': [
            'tabnet_framework/siscan/schema/shared.py',
            'tabnet_framework/siscan/schema/layout_breast_pr.json',
        ],
        'painel-oncologia-datasource': ['docs/dataset-schemas.json'],
    }
    with tempfile.TemporaryDirectory(prefix='schema-matrix-') as folder:
        temporary = Path(folder)
        loaders = {
            'sia-sus-datasource': lambda: sia_specs(workspace),
            'cnes-datasource': lambda: cnes_specs(workspace, temporary),
            'sih-sus-datasource': lambda: native_python(
                workspace,
                temporary,
                'sih-sus-datasource',
                'sih_sus_datasource.schema.shared',
                ('src/sih_sus_datasource',),
            ),
            'sim-sus-datasource': lambda: native_python(
                workspace, temporary, 'sim-sus-datasource', 'sim_sus_datasource.schema', ('src/sim_sus_datasource',)
            ),
            'ibge-datasource': lambda: ibge_specs(workspace, temporary),
            'aps-datasource': lambda: aps_specs(workspace),
            'tabnet-data-framework': lambda: tabnet_specs(workspace, temporary, args.tabnet_python.absolute()),
        }
        for repo, (_, revision) in REVISIONS.items():
            sha = git(workspace, repo, 'rev-parse', revision).decode().strip()
            entry: dict[str, Any] = {'commit': sha, 'declarations': inputs.get(repo, []), 'datasets': [], 'gaps': []}
            coverage[repo] = entry
            if repo == 'painel-oncologia-datasource':
                pobr = declared_json(workspace, repo, 'docs/dataset-schemas.json')['dataset']
                entry['gaps'].append(
                    {
                        'dataset': 'POBR',
                        'reason': 'Sem chave observável; core#61.',
                        'declared_dimensions': [
                            {
                                'column': c['name'],
                                'dimension': _dimension(c['conformed_dimension']),
                                'level': c['grain_level'],
                            }
                            for c in pobr['columns']
                            if c['conformed_dimension']
                        ],
                    }
                )
                continue
            if repo not in loaders:
                entry['gaps'].append({'reason': 'Sem declaração DatasetSpec localizada na main fixada.'})
                continue
            for spec in loaders[repo]():
                try:
                    if isinstance(spec, QueryDatasetSpec):
                        validate_query_spec(spec)
                    else:
                        validate_spec(spec)
                except SchemaConsistencyError as exc:
                    gap = {
                        'dataset': spec.id,
                        'reason': str(exc),
                        'declared_dimensions': [
                            {'column': c.source_name, 'dimension': c.conformed_dimension, 'level': c.finest_level}
                            for c in spec.columns
                            if c.conformed_dimension
                        ],
                    }
                    if repo == 'ibge-datasource' and spec.id.startswith('sidra_'):
                        gap['issue'] = 'ibge-datasource#19'
                    entry['gaps'].append(gap)
                    continue
                specs.append(spec)
                entry['datasets'].append({'id': spec.id, 'schema_sha256': schema_fingerprint(spec)})
        coverage['sia-sus-datasource']['datasets'].append({'id': pa.id, 'schema_sha256': schema_fingerprint(pa)})
    result = render_bus_matrix(specs, {pa.id: profile})
    atomic_write(args.output / 'matrix.md', result.encode())
    atomic_write(
        args.output / 'matrix-sources.json',
        canonical(
            {
                'repositories': coverage,
                'dataset_count': len(specs),
                'profiled': [pa.id],
                'gaps': sum(len(entry['gaps']) for entry in coverage.values()),
            }
        ),
    )


if __name__ == '__main__':
    main()
