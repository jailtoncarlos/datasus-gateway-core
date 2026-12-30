"""Contratos e chaves das camadas de fonte; dados inteiramente sintéticos."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from datasus_gateway_core.errors import ManifestError, StorageError
from datasus_gateway_core.layer_manifest import (
    SCHEMA_NAME,
    LayerManifest,
    json_schema,
    layer_edition_id,
    layer_manifest_bytes,
    layer_manifest_identity,
    scope_key,
    validate_layer_manifest,
)
from datasus_gateway_core.manifest import ScopeV2
from datasus_gateway_core.object_storage import LayerLayout, LocalStorage
from datasus_gateway_core.storage import canonical, sha256_bytes


def scope(**updates):
    return ScopeV2.model_validate(
        {
            'fonte': 'sia',
            'familia': 'pa',
            'uf': 'PR',
            'escopo': 'uf',
            'eixo_temporal': 'referencia',
            'competencia': '202607',
            'periodo_parcial': False,
            **updates,
        }
    )


def manifest(camada='silver'):
    value = {
        'contract_version': '1.0',
        'camada': camada,
        'fonte': 'sia',
        'familia': 'pa',
        'tabela': 'pa',
        'recorte': scope().model_dump(exclude_unset=True),
        'schema_version': '1.0',
        'origem': {
            'camada': 'bronze' if camada == 'silver' else 'silver',
            'edicao': 'a' * 64,
            'manifesto_sha256': 'b' * 64,
            'geracao_aquisicao': 1,
        },
        'estado_observado': 'adquirido',
        'especialista': {'versao': '0.3.0', 'repositorio': 'sia', 'commit': 'c' * 40, 'artefato_sha256': 'd' * 64},
        'partes': [
            {
                'chave': f'part-{n}.parquet',
                'sha256': 'e' * 64,
                'bytes': 100,
                'linhas': n + 1,
                'digest_logico': 'f' * 64,
                'escritor': 'pyarrow 26.0.1',
            }
            for n in range(2)
        ],
    }
    value['edicao'] = layer_edition_id(value)
    for number, part in enumerate(value['partes']):
        part['chave'] = LayerLayout('sia').part(camada, 'pa', '1.0', scope(), number, value['edicao'])
    return value


@pytest.mark.parametrize('camada', ['silver', 'gold'])
def test_model_and_identity_round_trip(camada):
    value = manifest(camada)
    validate_layer_manifest(value)
    model = LayerManifest.model_validate_json(canonical(value))
    assert model.model_dump(exclude_unset=True) == value
    assert layer_manifest_bytes(value) == canonical(value).removesuffix(b'\n')
    assert layer_manifest_identity(value) == (value['edicao'], sha256_bytes(layer_manifest_bytes(value)))
    assert Draft202012Validator(json.loads(json_schema())).is_valid(value)
    value['partes'].reverse()
    assert layer_edition_id(value) == value['edicao']
    validate_layer_manifest(value)
    # SHA de bytes é prova de integridade, separado da edição lógica (ADR 0003).
    value['partes'][0]['sha256'] = '0' * 64
    assert layer_edition_id(value) == value['edicao']
    value['partes'][0]['digest_logico'] = '0' * 64
    assert layer_edition_id(value) != value['edicao']


@pytest.mark.parametrize('change', ['edicao', 'chave', 'origem', 'digest', 'duplicada', 'tipo', 'extra', 'vazio'])
def test_refuses_inconsistent_manifest(change):
    value = manifest()
    if change == 'edicao':
        value['edicao'] = '0' * 64
    if change == 'chave':
        value['partes'][0]['chave'] = 'part-0.parquet'
    if change == 'origem':
        value['origem']['camada'] = 'silver'
    if change == 'digest':
        del value['partes'][0]['digest_logico']
    if change == 'duplicada':
        value['partes'].append(deepcopy(value['partes'][0]))
    if change == 'tipo':
        value['partes'][0]['bytes'] = '100'
    if change == 'extra':
        value['foo'] = 'extra'
    if change == 'vazio':
        value['estado_observado'] = 'vazio_valido'
    with pytest.raises(ManifestError):
        validate_layer_manifest(value)


@pytest.mark.parametrize(
    'updates,expected',
    [
        ({}, 'uf=PR/escopo=uf/periodo=202607'),
        ({'competencia': '2026'}, 'uf=PR/escopo=uf/periodo=2026'),
        ({'uf': 'BR', 'escopo': 'nacional'}, 'uf=BR/escopo=nacional/periodo=202607'),
        ({'escopo': 'municipio-4106902'}, 'uf=PR/escopo=municipio-4106902/periodo=202607'),
    ],
)
def test_scope_key(updates, expected):
    assert scope_key(scope(**updates)) == expected


def test_new_edition_does_not_touch_previous(tmp_path):
    layout = LayerLayout('sia')
    storage = LocalStorage(tmp_path)
    first = layout.part('silver', 'pa', '1.0', scope(), 0, 'a' * 64)
    second = layout.part('silver', 'pa', '1.0', scope(), 0, 'b' * 64)
    assert storage.create(first, b'old')
    assert storage.create(second, b'new')
    assert storage.read(first) == b'old'
    assert storage.read(second) == b'new'
    with pytest.raises(StorageError):
        layout.part('silver', 'pa', '1.0', scope(), 0, '')
    with pytest.raises(ManifestError):
        layout.part('silver', 'pa', '1.0', 'PR/202607', 0, 'a' * 64)


def test_versioned_schema():
    root = Path(__file__).resolve().parents[1]
    assert (root / 'docs/contracts/layers' / SCHEMA_NAME).read_text(encoding='utf-8') == json_schema()


def test_readme_example():
    root = Path(__file__).resolve().parents[1]
    readme = (root / 'README.md').read_text(encoding='utf-8')
    key = LayerLayout('sia').part('silver', 'pa', '1.0', scope(), 0, 'a' * 64)
    assert key.replace('a' * 64, '{edition_id}') in readme


@pytest.mark.parametrize('number,accepted', [(1.0, True), (1.5, False), (True, False), ('1', False)])
@pytest.mark.parametrize('field', ['bytes', 'linhas', 'geracao_aquisicao'])
def test_integer_verdict_matches_json_schema(number, accepted, field):
    value = manifest()
    fields = value['origem'] if field == 'geracao_aquisicao' else value['partes'][0]
    if field == 'bytes' and accepted:
        number = 100.0
    fields[field] = number
    schema = Draft202012Validator(json.loads(json_schema()))
    assert schema.is_valid(value) is accepted
    if accepted:
        assert layer_edition_id(value) == value['edicao']
        validate_layer_manifest(value)
    else:
        with pytest.raises(ManifestError):
            validate_layer_manifest(value)
