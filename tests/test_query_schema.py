"""Consultas sintéticas não são cabeçalhos físicos nem chaves de registros."""

import hashlib
import json

import pytest
from pydantic import ValidationError
from test_dictionary import make_spec

from datasus_gateway_core.dictionary import (
    ObservedColumn,
    SchemaConsistencyError,
    check_columns,
    check_dictionary,
    check_query_fields,
    render_bus_matrix,
    render_dictionary,
    schema_fingerprint,
    validate_query_spec,
    validate_spec,
)
from datasus_gateway_core.profile import profile_rows
from datasus_gateway_core.schema import ObservedQueryField, QueryDatasetSpec, QueryField


def query():
    physical = make_spec().model_dump()
    return QueryDatasetSpec(
        **(
            physical
            | {
                'candidate_key': (),
                'format': 'consulta contextual',
                'grain': 'Uma célula agregada depende da seleção declarada.',
                'context_key': ('endpoint', 'selection'),
                'query_fields': (
                    QueryField(column_name='code', axis='filter', source_key='choice'),
                    QueryField(column_name='count', axis='measure', source_key='count_total'),
                ),
            }
        )
    )


def test_context_components_need_not_be_columns_and_no_row_axis_is_required():
    spec = query()
    validate_query_spec(spec)
    assert spec.candidate_key == ()
    assert spec.key_scope == 'query_context'
    assert spec.query_contract_version == 'query-1.0'
    observed = [
        ObservedQueryField(axis='filter', source_key='choice'),
        ObservedQueryField(axis='measure', source_key='count_total'),
    ]
    check_query_fields(spec, observed)
    document = render_dictionary(spec, 'synthetic-query-v1')
    check_dictionary(spec, document, 'synthetic-query-v1')
    assert 'query_context' in document
    assert 'query_fields' in document
    assert render_bus_matrix([spec]) == render_bus_matrix([spec])


@pytest.mark.parametrize('change', ['missing', 'new', 'duplicate', 'axis'])
def test_observed_drift_is_checked_using_only_real_axis_and_source_key(change):
    observed = [
        ObservedQueryField(axis='filter', source_key='choice'),
        ObservedQueryField(axis='measure', source_key='count_total'),
    ]
    if change == 'missing':
        observed.pop()
    elif change == 'new':
        observed.append(ObservedQueryField(axis='column', source_key='new_source_key'))
    elif change == 'duplicate':
        observed.append(observed[0])
    else:
        observed[0] = ObservedQueryField(axis='row', source_key='choice')
    with pytest.raises(SchemaConsistencyError):
        check_query_fields(query(), observed)
    with pytest.raises(ValidationError):
        ObservedQueryField(axis='row', source_key='choice', column_name='fabricated')


@pytest.mark.parametrize('context', [(), ('endpoint', 'endpoint'), (' ',)])
def test_invalid_context_key_is_rejected_even_after_unvalidated_copy(context):
    with pytest.raises(SchemaConsistencyError):
        validate_query_spec(query().model_copy(update={'context_key': context}))


def test_candidate_key_cannot_be_forged_for_a_contextual_query():
    with pytest.raises(ValidationError):
        QueryDatasetSpec(**(query().model_dump() | {'candidate_key': ('CODE',)}))
    with pytest.raises(SchemaConsistencyError):
        validate_query_spec(query().model_copy(update={'candidate_key': ('CODE',)}))


@pytest.mark.parametrize(
    'field',
    [
        QueryField(column_name='unknown', axis='filter', source_key='choice'),
        QueryField(column_name='count', axis='filter', source_key='choice'),
    ],
)
def test_invalid_canonical_reference_or_duplicate_axis_source_pair_fails(field):
    spec = query()
    with pytest.raises(SchemaConsistencyError):
        validate_query_spec(spec.model_copy(update={'query_fields': (*spec.query_fields, field)}))


def test_same_source_key_on_distinct_axes_is_not_a_duplicate():
    spec = query()
    fields = (
        QueryField(column_name='code', axis='filter', source_key='same'),
        QueryField(column_name='code', axis='column', source_key='same'),
    )
    validate_query_spec(spec.model_copy(update={'query_fields': fields}))


def test_physical_header_and_row_profile_paths_explicitly_refuse_query_specs():
    spec = query()
    with pytest.raises(SchemaConsistencyError, match='contextual'):
        validate_spec(spec)
    with pytest.raises(SchemaConsistencyError, match='contextual'):
        check_columns(spec, [ObservedColumn(name='CODE', data_type='C')])
    with pytest.raises(SchemaConsistencyError, match='contextual'):
        profile_rows(spec, [])
    with pytest.raises(SchemaConsistencyError, match='perfil físico'):
        render_bus_matrix([spec], {spec.id: object()})


def test_query_extensions_and_axis_identity_are_included_in_fingerprints():
    class ExtendedQuery(QueryDatasetSpec):
        notes: str

    spec = query()
    extended = ExtendedQuery(**spec.model_dump(), notes='synthetic extension')
    assert schema_fingerprint(extended) != schema_fingerprint(spec)
    assert schema_fingerprint(spec.model_copy(update={'context_key': ('different',)})) != schema_fingerprint(spec)
    assert 'synthetic extension' in render_dictionary(extended, 'synthetic-query-v1')


def test_existing_physical_artifacts_remain_byte_identical_to_the_base():
    # Digests recorded from the unchanged parent commit and its existing synthetic fixture.
    spec = make_spec()
    assert schema_fingerprint(spec) == 'bf48e96091feef955fe322c176238e097b06f33d1e18b4137889bc621d398f63'
    assert hashlib.sha256(render_dictionary(spec, 'synthetic-v1').encode()).hexdigest() == (
        'e259f24718e093d518ea703edb8a9540121e3819696ee3ffe10c2204f9e22faf'
    )
    assert hashlib.sha256(render_bus_matrix([spec]).encode()).hexdigest() == (
        '56b3617a41d199fe010fd6af935d3c5084ab0e83aded9238ea5df8a71c907661'
    )
    assert hashlib.sha256(json.dumps(spec.model_json_schema(), sort_keys=True).encode()).hexdigest() == (
        '7022ebaa053602a8a050d3f09f436d8f9616a4232906d8cf8374d08c2944897f'
    )
    with pytest.raises(SchemaConsistencyError):
        validate_spec(spec.model_copy(update={'candidate_key': ()}))


def test_query_field_extensions_and_repeated_source_labels_are_preserved():
    class ExtendedField(QueryField):
        note: str

    spec = query()
    field = ExtendedField(column_name='code', axis='filter', source_key='choice', note='synthetic field extension')
    changed = spec.model_copy(update={'query_fields': (field, spec.query_fields[1])})
    assert schema_fingerprint(changed) != schema_fingerprint(spec)
    assert 'synthetic field extension' in render_dictionary(changed, 'synthetic-query-v1')
    # Original labels may repeat across axes; canonical logical names stay distinct.
    columns = tuple(column.model_copy(update={'source_name': 'repeated'}) for column in spec.columns)
    validate_query_spec(spec.model_copy(update={'columns': columns}))


@pytest.mark.parametrize('candidate', [None, [], ('CODE',)])
def test_non_tuple_or_nonempty_candidate_is_not_accepted_after_model_copy(candidate):
    with pytest.raises(SchemaConsistencyError):
        validate_query_spec(query().model_copy(update={'candidate_key': candidate}))


@pytest.mark.parametrize(
    'update',
    [
        {'query_contract_version': 'query-2.0'},
        {'key_scope': 'physical_row'},
        {'query_contract_version': None},
        {'key_scope': None},
    ],
)
def test_forged_scope_or_contract_version_is_rejected(update):
    with pytest.raises(SchemaConsistencyError):
        validate_query_spec(query().model_copy(update=update))


@pytest.mark.parametrize('update', [{'source_key': ' '}, {'column_name': ' '}, {'axis': 'unknown'}])
def test_forged_nested_query_field_is_rejected(update):
    spec = query()
    invalid = spec.query_fields[0].model_copy(update=update)
    with pytest.raises(SchemaConsistencyError):
        validate_query_spec(spec.model_copy(update={'query_fields': (invalid,)}))


def test_cli_query_json_generate_check_and_drift(tmp_path):
    from datasus_gateway_core.dictionary_cli import main

    spec = query()
    path = tmp_path / 'query.json'
    path.write_text(spec.model_dump_json(by_alias=True))
    document = tmp_path / 'query.md'
    assert main(['generate', '--schema', str(path), '--output', str(document)]) == 0
    assert document.read_text() == render_dictionary(spec, path.name)
    observed = tmp_path / 'observed-query.json'
    observed.write_text(
        json.dumps([{'axis': 'filter', 'source_key': 'choice'}, {'axis': 'measure', 'source_key': 'count_total'}])
    )
    args = ['check', '--schema', str(path), '--dictionary', str(document), '--query-fields', str(observed)]
    assert main(args) == 0
    observed.write_text(json.dumps([{'axis': 'filter', 'source_key': 'new'}]))
    assert main(args) == 1
    rows = tmp_path / 'rows.jsonl'
    rows.write_text('{}\n')
    profile = tmp_path / 'profile.json'
    assert main(['profile', '--schema', str(path), '--rows', str(rows), '--output', str(profile)]) == 1
    assert not profile.exists()


@pytest.mark.parametrize(
    'update',
    [
        {'query_contract_version': 'query-2.0'},
        {'key_scope': 'unknown'},
        {'query_contract_version': None},
        {'key_scope': None},
    ],
)
def test_cli_rejects_unknown_or_incomplete_query_discriminators(tmp_path, update, capsys):
    from datasus_gateway_core.dictionary_cli import main

    path = tmp_path / 'invalid.json'
    path.write_text(json.dumps(query().model_dump(mode='json', by_alias=True) | update))
    output = tmp_path / 'dictionary.md'
    assert main(['generate', '--schema', str(path), '--output', str(output)]) == 1
    assert not output.exists()
    assert 'query-2.0' not in capsys.readouterr().out


def test_cli_query_json_schema_has_context_identity_and_no_physical_key(tmp_path):
    from datasus_gateway_core.dictionary_cli import main
    from datasus_gateway_core.storage import canonical

    query_file = tmp_path / 'query.json'
    query_file.write_text(query().model_dump_json(by_alias=True))
    target = tmp_path / 'query-contract.json'
    assert main(['json-schema', '--schema', str(query_file), '--output', str(target)]) == 0
    assert target.read_bytes() == canonical(QueryDatasetSpec.model_json_schema(by_alias=True))
    properties = json.loads(target.read_bytes())['properties']
    assert properties['query_contract_version']['const'] == 'query-1.0'
    assert properties['key_scope']['const'] == 'query_context'
    assert properties['chave_candidata']['maxItems'] == 0
    assert properties['chave_candidata']['default'] == []


def test_cli_json_schema_physical_parity_and_mixed_selection_refusal(tmp_path):
    from datasus_gateway_core.dictionary_cli import main
    from datasus_gateway_core.schema import DatasetSpec
    from datasus_gateway_core.storage import canonical

    physical = tmp_path / 'physical.json'
    physical.write_text(make_spec().model_dump_json(by_alias=True))
    query_file = tmp_path / 'query.json'
    query_file.write_text(query().model_dump_json(by_alias=True))
    target = tmp_path / 'contract.json'
    for selection in ([], ['--schema', str(physical)], ['--schema', str(physical)] * 2):
        assert main(['json-schema', *selection, '--output', str(target)]) == 0
        assert target.read_bytes() == canonical(DatasetSpec.model_json_schema(by_alias=True))
    previous = target.read_bytes()
    assert main(['json-schema', '--schema', str(physical), '--schema', str(query_file), '--output', str(target)]) == 1
    assert target.read_bytes() == previous
