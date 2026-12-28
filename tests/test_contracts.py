"""ODCS public wire conformance, not a test against an OpenMetadata instance."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from jsonschema import Draft201909Validator
from pydantic import ValidationError
from referencing import Registry
from referencing.exceptions import NoSuchResource

from datasus_gateway_core.contracts import (
    ContractExportError,
    SilverColumnSpec,
    SilverTableSpec,
    contract_fingerprint,
    documentary_constraints,
    render_odcs,
    render_odcs_json,
)

ROOT = Path(__file__).resolve().parents[1]


def example_module():
    module_spec = importlib.util.spec_from_file_location('contract_examples', ROOT / 'examples/contracts_v1.py')
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module


@pytest.fixture
def silver():
    return example_module().SILVER


@pytest.fixture
def validator():
    path = ROOT / 'tests/contracts/odcs/v3.1.0/schema.json'
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == '2cb7dd6fe43344d2233e0406438622681dc3ebadcf8f0d606a15b40c8f6752c0'
    )
    schema = json.loads(path.read_text())
    Draft201909Validator.check_schema(schema)

    def no_network(_uri):
        raise NoSuchResource(ref='network-disabled')

    return Draft201909Validator(schema, registry=Registry(retrieve=no_network))


def altered(spec, index=0, **changes):
    raw = spec.model_dump(mode='python')
    raw['columns'][index].update(changes)
    return SilverTableSpec.model_validate(raw)


def test_synthetic_example_is_published_schema_valid_with_no_network(silver, validator):
    document = render_odcs(silver)
    validator.validate(document)
    assert document['apiVersion'] == 'v3.1.0'
    assert document['status'] == 'draft'
    assert render_odcs_json(silver) == render_odcs_json(silver)
    metadata = {p['property']: p['value'] for p in document['customProperties']}
    assert metadata['datasus.declaredSchema'] == silver.model_dump(mode='json', by_alias=True, serialize_as_any=True)
    assert metadata['datasus.mapping']['operationalValidation'] == 'not_executed'
    assert metadata['datasus.mapping']['openMetadataImport'] == 'not_executed'
    assert metadata['datasus.mapping']['sourceFingerprint'] == contract_fingerprint(silver)


@pytest.mark.parametrize('data_type', ['string', 'integer', 'number', 'boolean', 'date', 'timestamp'])
@pytest.mark.parametrize('nullability', ['required', 'nullable'])
def test_types_and_nullability_are_explicit_not_inferred(silver, validator, data_type, nullability):
    spec = altered(silver, index=1, data_type=data_type, nullability=nullability, domain=None, domain_values=())
    doc = render_odcs(spec)
    validator.validate(doc)
    column = doc['schema'][0]['properties'][1]
    assert column['logicalType'] == data_type
    assert column['required'] is (nullability == 'required')
    assert contract_fingerprint(spec) != contract_fingerprint(silver)


def test_zero_length_and_unknown_uniqueness_are_not_lost(silver, validator):
    doc = render_odcs(silver)
    column = doc['schema'][0]['properties'][0]
    assert column['logicalTypeOptions'] == {'minLength': 0, 'maxLength': 8}
    assert column['unique'] is True
    assert 'unique' not in doc['schema'][0]['properties'][1]
    assert render_odcs(altered(silver, index=1, unique=False))['schema'][0]['properties'][1]['unique'] is False
    validator.validate(doc)


@pytest.mark.parametrize(
    'changes',
    [
        {'data_type': 'C'},
        {'nullability': 'medida no perfil'},
        {'unique': 'false'},
        {'unique': 0},
        {'min_length': True},
        {'min_length': 9, 'max_length': 8},
        {'data_type': 'integer'},
        {'personal_data': 'quase_identificador', 'domain_values': ('PERSONAL_SENTINEL',)},
    ],
)
def test_ambiguous_or_contradictory_column_rejected_without_input_echo(silver, changes):
    with pytest.raises(ValidationError) as error:
        altered(silver, **changes)
    assert 'PERSONAL_SENTINEL' not in str(error.value)


@pytest.mark.parametrize(
    'changes',
    [
        {'candidate_key': ()},
        {'candidate_key': ('missing',)},
        {'candidate_key': ('item_code', 'item_code')},
    ],
)
def test_invalid_declared_key_rejected(silver, changes):
    raw = silver.model_dump(mode='python')
    raw.update(changes)
    with pytest.raises(ValueError):
        SilverTableSpec.model_validate(raw)


@pytest.mark.parametrize('changes', [{'nullability': 'nullable'}, {'unique': False}])
def test_primary_key_flag_cannot_contradict_column(silver, changes):
    with pytest.raises(ValueError):
        altered(silver, **changes)


def test_candidate_key_does_not_automatically_become_primary_key(silver):
    raw = silver.model_dump(mode='python')
    raw['declare_primary_key'] = False
    doc = render_odcs(SilverTableSpec.model_validate(raw))
    assert not any('primaryKey' in p for p in doc['schema'][0]['properties'])
    raw['declare_primary_key'] = True
    doc = render_odcs(SilverTableSpec.model_validate(raw))
    assert doc['schema'][0]['properties'][0]['primaryKeyPosition'] == 1


def test_composite_key_does_not_assert_individual_uniqueness(silver):
    raw = silver.model_dump(mode='python')
    raw['candidate_key'] = ('item_code', 'status_code')
    raw['columns'][0]['unique'] = False
    raw['columns'][1]['unique'] = False
    raw['columns'][1]['nullability'] = 'required'
    doc = render_odcs(SilverTableSpec.model_validate(raw))
    assert [p.get('primaryKeyPosition') for p in doc['schema'][0]['properties']] == [1, 2, None]
    assert doc['schema'][0]['properties'][0]['unique'] is False


def test_domains_rules_and_privacy_are_preserved_not_claimed_executable(silver):
    doc = render_odcs(silver)
    metadata = {p['property']: p['value'] for p in doc['customProperties']}
    assert {'status_code.domain', 'status_code.rules', 'example_bucket.privacy_policy'} <= set(
        documentary_constraints(silver)
    )
    assert metadata['datasus.declaredSchema']['colunas'][1]['valores_dominio'] == ['A', 'B']
    assert doc['schema'][0]['properties'][2]['classification'] == 'quase_identificador'
    assert not any('examples' in p or 'quality' in p for p in doc['schema'][0]['properties'])
    with pytest.raises(ContractExportError, match='documentais'):
        render_odcs(silver, require_native_rules=True)
    changed = altered(silver, index=1, domain_values=('A', 'C'))
    assert render_odcs_json(changed) != render_odcs_json(silver)
    assert contract_fingerprint(changed) != contract_fingerprint(silver)


def test_native_only_declaration_has_explicit_non_execution_scope(silver, validator):
    raw = silver.model_dump(mode='python')
    raw['prohibitions'] = ()
    for column in raw['columns']:
        column.update(domain=None, domain_values=(), rules=(), personal_data='nao_pessoal')
    spec = SilverTableSpec.model_validate(raw)
    assert not documentary_constraints(spec)
    validator.validate(render_odcs(spec, require_native_rules=True))


def test_boundary_revalidates_model_copy_and_rejects_rows_as_extra(silver):
    with pytest.raises(ContractExportError):
        render_odcs(silver.model_copy(update={'declare_primary_key': 'false'}))
    raw = silver.model_dump(mode='python')
    raw['rows'] = [{'value': 'PERSONAL_SENTINEL'}]
    with pytest.raises(ValidationError) as error:
        SilverTableSpec.model_validate(raw)
    assert 'PERSONAL_SENTINEL' not in str(error.value)


def test_alias_roundtrip_retains_specialist_types(silver):
    restored = SilverTableSpec.model_validate(silver.model_dump(mode='json', by_alias=True))
    assert restored == silver
    assert all(isinstance(column, SilverColumnSpec) for column in restored.columns)
    assert restored.model_json_schema(by_alias=True)['properties']['colunas']


def read_back(text):
    """Reconstrói o modelo só com o que está escrito no contrato."""
    document = json.loads(text)
    custom = {item['property']: item['value'] for item in document['customProperties']}
    return document, SilverTableSpec.model_validate(custom['datasus.declaredSchema'])


@pytest.mark.parametrize('origin', ['gerado', 'versionado'])
def test_generated_odcs_read_back_describes_the_same_model(silver, origin):
    path = ROOT / 'docs/contracts/v1/silver.odcs.json'
    document, rebuilt = read_back(render_odcs_json(silver) if origin == 'gerado' else path.read_text())
    assert rebuilt == silver
    assert contract_fingerprint(rebuilt) == contract_fingerprint(silver)
    assert [column.domain_values for column in rebuilt.columns] == [(), ('A', 'B'), ()]
    # Os campos nativos do ODCS são o que outra ferramenta lê; precisam dizer o mesmo que o modelo.
    table = document['schema'][0]
    assert table['name'] == silver.id
    native = [
        (item['name'], item['description'], item['logicalType'], item['required'], item['classification'])
        for item in table['properties']
    ]
    assert native == [
        (column.name, column.description, column.data_type, column.nullability == 'required', column.personal_data)
        for column in silver.columns
    ]
    assert [item['name'] for item in table['properties'] if item.get('primaryKey')] == ['item_code']


def test_wire_schema_catches_tampered_type_and_constraint(silver, validator):
    doc = render_odcs(silver)
    doc['schema'][0]['properties'][0]['logicalType'] = 'C'
    assert list(validator.iter_errors(doc))
    doc = render_odcs(silver)
    doc['schema'][0]['properties'][0]['logicalTypeOptions']['minLength'] = -1
    assert list(validator.iter_errors(doc))


def test_example_drift_guard_and_old_oracle_hashes(monkeypatch, tmp_path):
    module_spec = importlib.util.spec_from_file_location(
        'export_contract_examples', ROOT / 'scripts/export_contract_examples.py'
    )
    script = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(script)
    assert script.main(['--check']) == 0
    expected = script.rendered_artifacts()
    assert expected == script.rendered_artifacts()
    for oracle in json.loads((ROOT / 'tests/contracts/provenance.json').read_text())['oracles']:
        path = ROOT / 'tests/contracts' / oracle['path']
        assert hashlib.sha256(path.read_bytes()).hexdigest() == oracle['sha256']
        assert (ROOT / 'tests/contracts' / oracle['license_file']).is_file()
    for attribution in json.loads((ROOT / 'tests/contracts/provenance.json').read_text())['attributions']:
        assert (
            hashlib.sha256((ROOT / 'tests/contracts' / attribution['path']).read_bytes()).hexdigest()
            == attribution['sha256']
        )
    # Isolated output tree with the actual same source; no tracked artifact is mutated.
    (tmp_path / 'examples').mkdir()
    (tmp_path / 'examples/contracts_v1.py').write_bytes((ROOT / 'examples/contracts_v1.py').read_bytes())
    monkeypatch.setattr(script, 'ROOT', tmp_path)
    assert script.main([]) == 0
    path = tmp_path / 'docs/contracts/v1/silver.odcs.json'
    doc = json.loads(path.read_text())
    doc['schema'][0]['properties'][0]['required'] = False
    path.write_text(json.dumps(doc))
    assert script.main(['--check']) == 1


def test_source_key_maps_to_canonical_column_without_guessing(silver, validator):
    raw = silver.model_dump(mode='python')
    raw['columns'][0]['source_name'] = 'ORIGINAL_KEY'
    raw['candidate_key'] = ('ORIGINAL_KEY',)
    spec = SilverTableSpec.model_validate(raw)
    doc = render_odcs(spec)
    validator.validate(doc)
    column = doc['schema'][0]['properties'][0]
    assert column['name'] == 'item_code'
    assert column['primaryKeyPosition'] == 1
    metadata = {p['property']: p['value'] for p in doc['customProperties']}
    assert metadata['datasus.declaredSchema']['chave_candidata'] == ['ORIGINAL_KEY']


def test_documentary_precision_zero_and_origin_changes_are_fingerprinted(silver):
    changed = altered(silver, index=1, decimal_places=0)
    doc = render_odcs(changed)
    metadata = {p['property']: p['value'] for p in doc['customProperties']}
    assert metadata['datasus.declaredSchema']['colunas'][1]['casas_decimais'] == 0
    assert 'status_code.physical_size' in documentary_constraints(changed)
    with pytest.raises(ContractExportError):
        render_odcs(changed, require_native_rules=True)
    raw = silver.model_dump(mode='python')
    raw['columns'][1]['origin']['reference'] = 'outra origem sintética'
    changed_origin = SilverTableSpec.model_validate(raw)
    assert contract_fingerprint(changed_origin) != contract_fingerprint(silver)
    assert render_odcs_json(changed_origin) != render_odcs_json(silver)


@pytest.mark.parametrize('field,value', [('name', ''), ('source_name', ' padded '), ('name', 'X\x00Y')])
def test_column_identity_is_explicit_not_coerced(silver, field, value):
    with pytest.raises(ValueError):
        altered(silver, **{field: value})
