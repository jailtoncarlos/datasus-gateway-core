"""Contrato Bronze (#44): exemplos sintéticos e metadados históricos G1."""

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
from datasus_gateway_core.storage import sha256_bytes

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


def test_g1_cnes_historical_edition_and_manifest_are_preserved():
    """Candidato G1 já preservado pela central, sem valores do arquivo original."""
    fixture = Path(__file__).with_name('fixtures') / 'bronze/g1-cnes-202607.json'
    payload = fixture.read_bytes()
    assert sha256_bytes(payload) == '61864c3244ef50d29468177b5b8fcdd7f51b43c0bce415e8d90d93e5c0b644e2'
    manifest = json.loads(payload)
    assert manifest['edicao'] == '33d03a79b90b0f496585c6bb045abce8c72a0c32d48e168c6962fe254e018457'
    assert manifest['recorte']['fonte'] == 'CNES'
    assert manifest['recorte']['competencia'] == '202607'
    assert manifest['proveniencia']['sintetico'] is False
    validate_bronze_manifest(manifest)
    assert edition_id(manifest) == manifest['edicao']
    schema = json.loads(json_schema('bronze-manifest-v1.schema.json'))
    Draft202012Validator(schema, format_checker=FORMATS).validate(manifest)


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
        bronze('2.0', competencia='2025', eixo_temporal='diagnostico', uf='BR', escopo='nacional'),
        bronze('2.0', competencia='2024', eixo_temporal='obito', situacao='definitivo'),
        bronze(
            '2.0', competencia='2026', eixo_temporal='obito', situacao='preliminar', periodo_parcial=True, escopo='uf'
        ),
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


# --- escopo do v2: lista fechada e coerente com a UF


def _schema_accepts(manifest):
    schema = json.loads(json_schema('bronze-manifest-v2.schema.json'))
    return Draft202012Validator(schema, format_checker=FORMATS).is_valid(manifest)


@pytest.mark.parametrize(
    ('uf', 'extent'), [('PR', 'uf'), ('BR', 'nacional'), ('PR', 'municipio-4106902'), ('DF', 'municipio-5300108')]
)
def test_v2_accepts_the_three_extents(uf, extent):
    manifest = bronze('2.0', uf=uf, escopo=extent)
    validate_bronze_manifest(manifest)
    assert _schema_accepts(manifest)


@pytest.mark.parametrize(
    ('uf', 'extent'),
    [
        ('BR', 'uf'),
        ('PR', 'nacional'),
        ('SP', 'municipio-4106902'),
        ('BR', 'municipio-4106902'),
        ('PR', 'municipio-3400000'),
    ],
)
def test_v2_refuses_an_extent_that_does_not_match_the_state(uf, extent):
    manifest = bronze('2.0', uf=uf, escopo=extent)
    assert 'recorte.escopo' in refusal(manifest)
    assert not _schema_accepts(manifest)


@pytest.mark.parametrize(
    'extent',
    [
        'residencia',
        'definitivo',
        'UF',
        'municipio',
        'municipio-410690',
        'municipio-41069021',
        'municipio-9999999',
        'municipio-4106902\n',
        'uf\n',
    ],
)
def test_v2_refuses_any_other_extent(extent):
    manifest = bronze('2.0', escopo=extent)
    assert 'recorte.escopo' in refusal(manifest)
    assert not _schema_accepts(manifest)


@pytest.mark.parametrize('uf', ['XX', 'ZZ', 'pr', 'PR\n', 'P', 'PRR', ''])
def test_v2_refuses_what_is_not_a_state(uf):
    manifest = bronze('2.0', uf=uf, escopo='uf')
    assert 'recorte.uf' in refusal(manifest)
    assert not _schema_accepts(manifest)


def test_v2_accepts_one_state_per_municipality_code():
    """Cada UF aceita `uf` e um prefixo de município; `BR` aceita só `nacional`. O schema diz o mesmo."""
    states = [
        'RO',
        'AC',
        'AM',
        'RR',
        'PA',
        'AP',
        'TO',
        'MA',
        'PI',
        'CE',
        'RN',
        'PB',
        'PE',
        'AL',
        'SE',
        'BA',
        'MG',
        'ES',
        'RJ',
        'SP',
        'PR',
        'SC',
        'RS',
        'MS',
        'MT',
        'GO',
        'DF',
    ]
    extents = ['uf', 'nacional', *(f'municipio-{code}00000' for code in range(10, 60))]
    schema = json.loads(json_schema('bronze-manifest-v2.schema.json'))
    validator = Draft202012Validator(schema, format_checker=FORMATS)
    accepted = {}
    for uf in ('BR', *states):
        for extent in extents:
            manifest = bronze('2.0', uf=uf, escopo=extent)
            try:
                validate_bronze_manifest(manifest)
                accepted.setdefault(uf, []).append(extent)
            except ManifestError:
                assert not validator.is_valid(manifest)
            else:
                assert validator.is_valid(manifest)
    assert accepted.pop('BR') == ['nacional']
    assert {uf: (len(found), found[0]) for uf, found in accepted.items()} == dict.fromkeys(states, (2, 'uf'))
    assert accepted['PR'][1] == 'municipio-4100000' and accepted['DF'][1] == 'municipio-5300000'


@pytest.mark.parametrize(
    ('scope', 'recorded'),
    [
        ({'escopo': 'uf'}, '216ed598a1e85a90505741145b8a863a398bff14ef2729bae84aec4bc56398ea'),
        (
            {'fonte': 'SIM', 'familia': 'DO', 'escopo': 'final', 'eixo_temporal': 'referencia'},
            '268392cf798ca63216b9dc5b7182ef590055ae9e00f3f8b33613e7601b852f20',
        ),
        ({'uf': 'SP'}, '1afa776f1b0cc1505661d2ac7339bed1941e60a8d983cc22f27f3d197daf5865'),
    ],
)
def test_v1_keeps_accepting_what_was_recorded_with_the_same_edition(scope, recorded):
    """O v1 não ganha a lista: os valores foram calculados antes da regra e não podem mudar."""
    manifest = bronze(**scope)
    validate_bronze_manifest(manifest)
    assert manifest['edicao'] == recorded


# --- limite do módulo: só contrato


_OUTSIDE = re.compile(
    r'batch|lote|source_?file|path|caminho|storage|armazenamento|folder|pasta|file|arquivo|\bIO\b', re.I
)


def test_module_does_not_build_store_nor_read_a_manifest():
    """Nenhuma função recebe lote, caminho ou armazenamento, e o módulo não traz esses tipos."""
    functions = {name: item for name, item in vars(contract).items() if inspect.isfunction(item)}
    # Python 3.14 cria __annotate__ automaticamente (PEP 649).
    own = {
        name: item
        for name, item in functions.items()
        if item.__module__ == contract.__name__ and name != '__annotate__'
    }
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
