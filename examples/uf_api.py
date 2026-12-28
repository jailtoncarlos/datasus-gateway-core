"""Exemplo estrutural da API pública de UF; reconferência documental ainda pendente.

Não consulta rede nem contém linhas de pessoa. Não é evidência de homologação.
O exemplo conserva os quatro campos do endpoint v1, incluindo região como JSON.
"""

from pathlib import Path

from datasus_gateway_core.dictionary import render_bus_matrix, render_dictionary
from datasus_gateway_core.schema import ColumnSpec, DatasetSpec, Origin
from datasus_gateway_core.storage import atomic_write, canonical


def build_spec() -> DatasetSpec:
    """Declara o exemplo sem inferir restrições físicas não conferidas."""
    origin = Origin(
        kind='H',
        reference=(
            'API de Localidades IBGE v1, seção Estados, '
            'https://servicodados.ibge.gov.br/api/docs/localidades#api-UFs-estadosGet; '
            'reconferência da edição documental pendente nesta execução sem DNS.'
        ),
    )
    return DatasetSpec(
        id='ibge.uf.api.v1.example',
        name='UF — exemplo estrutural da API v1',
        source='IBGE API de Localidades',
        location='https://servicodados.ibge.gov.br/api/v1/localidades/estados',
        layout='Resposta JSON v1 (id, sigla, nome, regiao); conferir edição antes da adoção produtiva.',
        access='HTTPS público, sem credencial',
        format='JSON',
        periodicity='sob demanda',
        lag='não aferida',
        republication='nova observação preserva original por hash; não sobrescrever edição histórica',
        grain='Uma linha por UF retornada pelo endpoint; não representa pessoas.',
        candidate_key=('id',),
        columns=(
            ColumnSpec(
                name='id',
                source_name='id',
                description='Código da UF',
                data_type='integer',
                role='identificador_tecnico',
                conformed_dimension='UF',
                finest_level='UF',
                origin=origin,
                nullability='não aferida',
                rules=('Não converter código ausente em zero.',),
            ),
            ColumnSpec(
                name='abbreviation',
                source_name='sigla',
                description='Sigla da UF',
                data_type='text',
                role='dimensao',
                conformed_dimension='UF',
                finest_level='UF',
                origin=origin,
                domain='Domínio oficial da API, ainda não fixado neste exemplo.',
                domain_origin=origin.reference,
            ),
            ColumnSpec(
                name='name',
                source_name='nome',
                description='Nome da UF, não nome de pessoa',
                data_type='text',
                role='atributo',
                origin=origin,
            ),
            ColumnSpec(
                name='region',
                source_name='regiao',
                description='Objeto de região (id, sigla, nome)',
                data_type='json',
                role='dimensao',
                conformed_dimension='regiao',
                finest_level='região',
                origin=origin,
            ),
        ),
        absent_dimensions={'tempo': 'Endpoint não declara data de evento; aquisição não vira data do fenômeno.'},
        prohibitions=('Não juntar informação de pessoa ao exemplo.',),
        limits=(
            'Exemplo completo da estrutura declarada, não de domínio ou cobertura aferidos.',
            'Tipo e nulidade devem ser reconferidos no contrato oficial versionado antes da produção.',
            'Sem largura física contratada; size=None não afirma conferência de tamanho.',
        ),
    )


def main() -> None:
    """Regenera artefatos somente a partir do modelo pydantic."""
    root = Path(__file__).resolve().parents[1]
    spec = build_spec()
    atomic_write(root / 'examples/uf_api.schema.json', canonical(spec.model_dump(mode='json', by_alias=True)))
    atomic_write(root / 'docs/examples/uf-api.md', render_dictionary(spec, 'examples/uf_api.py').encode())
    atomic_write(root / 'docs/examples/matriz.md', render_bus_matrix([spec]).encode())
    atomic_write(root / 'docs/dataset-spec.schema.json', canonical(DatasetSpec.model_json_schema(by_alias=True)))


if __name__ == '__main__':
    main()
