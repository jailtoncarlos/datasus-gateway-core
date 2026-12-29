"""Contrato do manifesto Bronze (#44). Todos os manifestos daqui são sintéticos."""

import inspect
import json
import re
from collections.abc import Iterator
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from datasus_gateway_core import GatewayError
from datasus_gateway_core import manifest as contract
from datasus_gateway_core.errors import ManifestError
from datasus_gateway_core.manifest import (
    BRONZE_MODELS,
    SCHEMAS,
    edition_id,
    json_schema,
    validate_bronze_manifest,
    validate_table_parts,
)

CONTRACTS = Path(__file__).resolve().parents[1] / 'docs/contracts/bronze'
FORMATS = FormatChecker()


@FORMATS.checks('date-time', raises=ValueError)
def _instant(value):
    return not isinstance(value, str) or (len(value) >= 20 and datetime.fromisoformat(value).tzinfo is not None)


def bronze(version='1.0', **scope):
    """Manifesto válido; `scope` troca campos do recorte, e a edição é refeita."""
    manifest = {
        'contract_version': version,
        'recorte': {
            'fonte': 'SIA',
            'familia': 'PA',
            'uf': 'PR',
            'escopo': 'municipio-4106902',
            'eixo_temporal': 'processamento',
            'competencia': '202607',
            **({'periodo_parcial': False} if version == '2.0' else {}),
            **scope,
        },
        'layout_version': 'teste-1',
        'cobertura': {'autoridade': 'inventario', 'revisao': 'A', 'esperados': ['principal', 'secundario']},
        'originais': [
            {
                'parte': 'principal',
                'revisao_verificada': 'A',
                'sha256': '202912d70c4945d0de7682237c0e3ee84ba980969a8ac29bb47ef34d4d7ea7ba',
                'bytes': 12,
            },
            {
                'parte': 'secundario',
                'revisao_verificada': 'A',
                'sha256': '9e9d4e93584d5fae25ffadc9d0f907d9ab7015d748c9ed6c2171776e0e8bd9fc',
                'bytes': 13,
            },
        ],
        'derivados': [{'nome': 'recorte.parquet', 'sha256': 'b' * 64, 'originais': ['principal']}],
        'atendimentos_observados': ['202606', '202607'],
        'proveniencia': {
            'origem': 'fixture://sia',
            'observado_em': '2026-12-12T12:00:00Z',
            'sintetico': True,
            'especialista': {'repositorio': 'exemplo/sia', 'commit': '0' * 40, 'artefato_sha256': 'a' * 64},
        },
    }
    return manifest | {'edicao': edition_id(manifest)}


def refusal(manifest):
    with pytest.raises(ManifestError) as caught:
        validate_bronze_manifest(manifest)
    return str(caught.value)


# --- identidade da edição


def test_edition_keeps_the_hash_already_recorded():
    """Os dois valores vêm de edições sintéticas gravadas antes de a conta vir para o core.

    Se um deles mudar, toda edição já publicada muda de nome: não atualize o teste.
    """
    assert bronze()['edicao'] == '3b3bccb1cabdb6b947501418cba6eaa7ff86865746bc6a308daaeb9e8f57b5a2'
    cnes = bronze(fonte='CNES', familia='cadastro-mensal', eixo_temporal='referencia')
    cnes['originais'] = [
        {
            'parte': 'estabelecimentos',
            'sha256': '5bc99425b8d966f168999d4ba6d50de300df4b7d50f0d20f25ab7c699bd79830',
            'bytes': 15,
        },
        {
            'parte': 'servicos',
            'sha256': '96ab6f24fe0d103f3b64566290bf80d3df7c1a8c83fb0c91d6cd01254602340e',
            'bytes': 19,
        },
    ]
    assert edition_id(cnes) == 'ba1917c8311db387ad05f9258a60ec633fffd58e4f031061fd5177d2c6b73dec'


def test_edition_ignores_order_attempt_and_transport():
    manifest = bronze()
    other = deepcopy(manifest)
    other['originais'].reverse()
    other['proveniencia'] |= {'origem': 'fixture://espelho', 'observado_em': '2026-12-20T00:00:00Z'}
    other['cobertura']['autoridade'] = 'outra'
    del other['edicao'], other['derivados'], other['atendimentos_observados']
    assert edition_id(other) == manifest['edicao']


@pytest.mark.parametrize(
    'change',
    [
        lambda m: m['originais'][0].update(sha256='c' * 64),
        lambda m: m['originais'][0].update(bytes=99),
        lambda m: m['originais'][0].update(parte='outra'),
        lambda m: m['recorte'].update(competencia='202606'),
        lambda m: m.update(layout_version='teste-2'),
        lambda m: m.update(contract_version='2.0'),
    ],
)
def test_edition_changes_with_what_identifies_it(change):
    manifest = bronze()
    change(manifest)
    assert edition_id(manifest) != manifest['edicao']


# --- formato


@pytest.mark.parametrize(
    'manifest',
    [
        bronze(),
        bronze('2.0'),
        bronze('2.0', competencia='2025', eixo_temporal='diagnostico', uf='BR'),
        bronze('2.0', competencia='2024', eixo_temporal='obito', situacao='definitivo'),
        bronze('2.0', competencia='2026', eixo_temporal='obito', situacao='preliminar', periodo_parcial=True),
    ],
)
def test_valid_manifest_passes_and_is_not_changed(manifest):
    before = deepcopy(manifest)
    validate_bronze_manifest(manifest)
    assert manifest == before
    for optional in ('derivados', 'atendimentos_observados'):
        del manifest[optional]
    validate_bronze_manifest(manifest)
    assert 'derivados' not in manifest


@pytest.mark.parametrize(
    ('manifest', 'field'),
    [
        (bronze(competencia='2025'), 'recorte.competencia'),
        (bronze(periodo_parcial=False), 'recorte.periodo_parcial'),
        (bronze('2.0', competencia='202513'), 'recorte.competencia'),
        (bronze('2.0', competencia=2025), 'recorte.competencia'),
        (bronze('2.0', situacao=None), 'recorte.situacao'),
        (bronze('2.0', periodo_parcial='false'), 'recorte.periodo_parcial'),
        (bronze() | {'derivados': None}, 'derivados'),
        (bronze() | {'extra': 1}, 'extra'),
    ],
)
def test_wrong_field_is_named(manifest, field):
    assert field in refusal(manifest)


def test_error_does_not_show_the_value_nor_chain_it():
    manifest = bronze()
    manifest['originais'][0]['sha256'] = 'valor-recebido'
    with pytest.raises(ManifestError, match=r'originais\.0\.sha256') as caught:
        validate_bronze_manifest(manifest)
    assert 'valor-recebido' not in str(caught.value) and caught.value.__suppress_context__
    assert isinstance(caught.value, GatewayError) and isinstance(caught.value, ValueError)


@pytest.mark.parametrize('version', [None, '3.0', 2.0, ['1.0']])
def test_unknown_contract_version_is_refused(version):
    assert '1.0, 2.0' in refusal(bronze() | {'contract_version': version})


@pytest.mark.parametrize('value', [None, [], 'texto', 1])
def test_what_is_not_an_object_is_refused(value):
    assert 'objeto' in refusal(value)


@pytest.mark.parametrize('instant', ['2026-12-13T12:30:00', '2026-12-13', '2026-13-01T00:00:00Z'])
def test_instant_without_valid_offset_is_refused(instant):
    manifest = bronze()
    manifest['proveniencia']['observado_em'] = instant
    assert 'observado_em' in refusal(manifest)


# --- coerência, que o JSON Schema não confere


def _repeat_part(manifest):
    manifest['originais'].append(deepcopy(manifest['originais'][0]))


@pytest.mark.parametrize(
    ('change', 'reason'),
    [
        (lambda m: m['originais'].pop(), 'esperado'),
        (lambda m: m['cobertura']['esperados'].append('terceira'), 'esperado'),
        (_repeat_part, 'esperado'),
        (lambda m: m['originais'][1].update(revisao_verificada='B'), 'revisão'),
        (lambda m: m.update(edicao='f' * 64), 'edição'),
        (lambda m: m['derivados'].append(deepcopy(m['derivados'][0])), 'repetido'),
        (lambda m: m['derivados'][0].update(originais=['fora']), 'fora da edição'),
    ],
)
def test_incoherent_manifest_passes_the_schema_and_is_refused(change, reason):
    manifest = bronze()
    change(manifest)
    BRONZE_MODELS['1.0'].model_validate(manifest)
    assert reason in refusal(manifest)


# --- limite do módulo: só contrato


_OUTSIDE = re.compile(
    r'batch|lote|source_?file|path|caminho|storage|armazenamento|folder|pasta|file|arquivo|\bIO\b', re.I
)


def test_module_does_not_build_store_nor_read_a_manifest():
    """Nenhuma função recebe lote, caminho ou armazenamento, e o módulo não traz esses tipos."""
    functions = {name: item for name, item in vars(contract).items() if inspect.isfunction(item)}
    own = {name: item for name, item in functions.items() if item.__module__ == contract.__name__}
    parameters = [
        (name, parameter) for name, item in own.items() for parameter in inspect.signature(item).parameters.values()
    ]
    # Sem anotação não dá para saber o que a função recebe; por isso o nome também conta.
    assert [(name, p.name) for name, p in parameters if p.annotation is p.empty] == []
    received = {(name, str(p)) for name, p in parameters if _OUTSIDE.search(str(p))}
    assert {'edition_id', 'validate_bronze_manifest', 'json_schema'} <= own.keys()
    assert received == set()
    assert not {'Batch', 'SourceFile', 'FileCache', 'ObjectStorage'} & vars(contract).keys()


# --- JSON Schema


@pytest.mark.parametrize('name', SCHEMAS)
def test_versioned_schema_is_the_generated_one(name):
    assert (CONTRACTS / name).read_text(encoding='utf-8') == json_schema(name), (
        'rode `uv run python -m datasus_gateway_core.manifest docs/contracts/bronze`'
    )


def test_every_model_has_a_versioned_schema():
    assert {path.name for path in CONTRACTS.iterdir()} == set(SCHEMAS)
    assert {model for model, _ in SCHEMAS.values()} == set(BRONZE_MODELS.values())


def _paths(value, prefix=()) -> Iterator[tuple]:
    yield prefix
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, child in items:
        yield from _paths(child, (*prefix, key))


def _mutations(base) -> Iterator[object]:
    """Troca, remove e acrescenta em cada nó do manifesto."""
    yield base
    values = (None, '', 'x y', '1.0', '2025', '202613', 'a' * 64, 'A' * 64, 0, -1, 1.0, 1.5, True, [], {}, [1], ['a'])
    for path in _paths(base):
        for value in (*values, 'remover', 'acrescentar', 'repetir'):
            changed = deepcopy(base)
            parent, node = None, changed
            for key in path:
                parent, node = node, node[key]
            if value == 'acrescentar' and isinstance(node, dict):
                node['extra'] = 1
            elif value == 'repetir' and isinstance(node, list):
                node.append(deepcopy(node[0]))
            elif value == 'remover' and parent is not None:
                del parent[path[-1]]
            elif parent is not None:
                parent[path[-1]] = value
            yield changed


@pytest.mark.parametrize(
    ('version', 'bases'),
    [
        ('1.0', [bronze()]),
        ('2.0', [bronze('2.0'), bronze('2.0', competencia='2024', eixo_temporal='obito', situacao='definitivo')]),
    ],
)
def test_schema_and_model_give_the_same_verdict(version, bases):
    model = BRONZE_MODELS[version]
    name = next(name for name, (declared, _) in SCHEMAS.items() if declared is model)
    schema = json.loads(json_schema(name))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FORMATS)

    def accepts(case):
        try:
            model.model_validate(case)
        except ValidationError:
            return False
        return True

    verdicts = [(accepts(case), validator.is_valid(case)) for base in bases for case in _mutations(base)]
    assert all(by_model == by_schema for by_model, by_schema in verdicts)
    assert len(verdicts) > 700 and {by_model for by_model, _ in verdicts} == {True, False}


# --- partes da Silver e da Gold (#46)


def part(**change):
    return {
        'chave': 'sia/silver/pa/schema=1.0/PR/202607/part-0.parquet',
        'sha256': 'a' * 64,
        'bytes': 120,
        'linhas': 0,
        'digest_logico': 'b' * 64,
        'escritor': 'pyarrow 26.0.1',
    } | change


def test_table_part_with_both_hashes_and_the_writer_passes():
    validate_table_parts([part(), part(chave='sia/gold/x/part-1.parquet', linhas=3)])


@pytest.mark.parametrize('field', ['sha256', 'digest_logico', 'escritor', 'linhas', 'bytes', 'chave'])
def test_table_part_without_a_required_field_is_refused(field):
    incomplete = part()
    del incomplete[field]
    with pytest.raises(ManifestError, match=rf'partes\.1\.{field}'):
        validate_table_parts([part(), incomplete])


@pytest.mark.parametrize(
    'change',
    [
        {'chave': 'sia/silver/pa/part-0.jsonl'},
        {'chave': 'sia/silver/pa/part-0.parquet.tmp'},
        {'chave': '/sia/part-0.parquet'},
        {'chave': '../x.parquet'},
        {'chave': 'a/../../b.parquet'},
        {'chave': 'a/./b.parquet'},
        {'chave': 'a//b.parquet'},
        {'chave': 'a/b c.parquet'},
        {'chave': 'a\\..\\b.parquet'},
        {'sha256': 'A' * 64},
        {'digest_logico': None},
        {'digest_logico': ''},
        {'escritor': 'pyarrow'},
        {'linhas': -1},
        {'linhas': '3'},
        {'bytes': 0},
        {'extra': 1},
    ],
)
def test_wrong_table_part_is_refused(change):
    (field,) = change
    with pytest.raises(ManifestError, match=rf'partes\.0\.{field}'):
        validate_table_parts([part(**change)])


@pytest.mark.parametrize('parts', [None, [], {}, ['x'], [part(), part()]])
def test_layer_without_parts_or_with_repeated_ones_is_refused(parts):
    with pytest.raises(ManifestError):
        validate_table_parts(parts)
