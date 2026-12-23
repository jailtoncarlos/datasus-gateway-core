"""Perfil de fixtures sintéticas: privacidade e supressão cruzada, sem valores reais."""

import json

import pytest
from test_dictionary import make_spec

from datasus_gateway_core.dictionary import SchemaConsistencyError
from datasus_gateway_core.profile import profile_rows
from datasus_gateway_core.schema import ColumnSpec, Origin


def rows(count):
    return [{'CODE': f'{index:03}', 'COUNT': '10'} for index in range(count)]


def with_cut(personal='nao_pessoal'):
    spec = make_spec()
    cut = ColumnSpec(
        name='cut',
        source_name='CUT',
        description='Grupo sintético',
        data_type='C',
        size='1',
        role='dimensao',
        personal_data=personal,
        domain_values=('A', 'B'),
        domain_origin='domínio sintético declarado',
        origin=Origin(kind='H', reference='fixture'),
    )
    return spec.model_copy(update={'columns': (*spec.columns, cut)})


def test_zero_and_false_are_filled_not_missing():
    spec = make_spec()
    sample = [{'CODE': f'{index:03}', 'COUNT': 0 if index < 5 else False} for index in range(10)]
    profile = profile_rows(spec, sample)
    assert profile.rows == 10
    assert profile.columns['COUNT'].filled == 10
    assert profile.columns['COUNT'].missing == 0
    assert profile.candidate_key_unique is True
    assert profile.columns['COUNT'].cardinality_band == '<5'


def test_tiny_missing_count_suppresses_global_complements_and_key_status():
    sample = rows(10)
    sample[0]['COUNT'] = None
    profile = profile_rows(make_spec(), sample)
    assert profile.columns['COUNT'].missing == '<5'
    assert profile.columns['COUNT'].filled == 'suprimido'
    assert profile.rows == 'suprimido'
    assert profile.candidate_key_unique is None
    assert profile.complementary_suppression


def test_blank_text_and_bytes_missing_but_zero_text_filled():
    sample = [{'CODE': f'{index:03}', 'COUNT': value} for index, value in enumerate([None, '', b'', '  ', b'  '] * 2)]
    result = profile_rows(make_spec(), sample)
    assert result.columns['COUNT'].missing == 10
    assert result.columns['COUNT'].filled == 0
    sample = [{'CODE': f'{index:03}', 'COUNT': '0'} for index in range(10)]
    assert profile_rows(make_spec(), sample).columns['COUNT'].filled == 10


@pytest.mark.parametrize(
    'count,band', [(0, '0'), (4, '<5'), (5, '5–9'), (10, '10–99'), (100, '100–999'), (1000, '1000+'), (1200, '1000+')]
)
def test_cardinality_is_a_band_never_raw_values(count, band):
    result = profile_rows(make_spec(), rows(count))
    assert result.columns['CODE'].cardinality_band == band


def test_duplicate_keys_are_exact_when_counts_allow_publication():
    sample = rows(10) + rows(5)
    result = profile_rows(make_spec(), sample)
    assert result.rows == 15
    assert result.duplicate_key_rows == 5
    assert result.candidate_key_unique is False
    assert result.missing_key_rows == 0


def test_missing_candidate_key_never_becomes_zero_or_unique():
    sample = rows(10)
    for item in sample[:5]:
        item['CODE'] = None
    result = profile_rows(make_spec(), sample)
    assert result.missing_key_rows == 5
    assert result.candidate_key_unique is False
    assert result.columns['CODE'].missing == 5


def test_partition_small_count_protects_every_related_total_and_marginal():
    sample = [{**item, 'CUT': 'A' if index < 2 else 'B'} for index, item in enumerate(rows(100))]
    result = profile_rows(with_cut(), sample, cuts=['CUT'])
    assert result.rows == 'suprimido'
    assert result.groups[0].rows == '<5'
    assert result.groups[1].rows == 'suprimido'
    assert result.columns['CODE'].filled == 'suprimido'
    for group in result.groups:
        for column in group.columns.values():
            assert column.filled == 0 or isinstance(column.filled, str)
            assert column.missing == 0 or isinstance(column.missing, str)
    assert result.candidate_key_unique is None


def test_unknown_and_personal_input_values_are_never_serialized_or_used_as_labels():
    spec = with_cut()
    personal = ColumnSpec(
        name='private',
        source_name='PRIVATE',
        description='Campo sintético sensível',
        data_type='C',
        role='atributo',
        personal_data='dado_sensivel',
        origin=Origin(kind='H', reference='fixture'),
    )
    spec = spec.model_copy(update={'columns': (*spec.columns, personal)})
    marker = 'NEVER_EMIT_SYNTHETIC_VALUE'
    sample = [{**item, 'CUT': marker, 'PRIVATE': marker} for item in rows(10)]
    result = profile_rows(spec, sample, cuts=['CUT'])
    output = result.model_dump_json()
    assert marker not in output
    assert '__fora_dominio__' in output
    assert 'secret' not in output and 'fingerprint' not in output
    assert json.loads(output)['columns']['PRIVATE']['cardinality_band'] == '<5'


@pytest.mark.parametrize('personal', ['identificador_direto', 'quase_identificador', 'dado_sensivel'])
def test_personal_columns_cannot_be_profile_cuts(personal):
    with pytest.raises(SchemaConsistencyError, match='não pessoal'):
        profile_rows(with_cut(personal), [], cuts=['CUT'])


def test_limits_fail_without_returning_partial_profile_or_value():
    sample = rows(11)
    with pytest.raises(SchemaConsistencyError, match='nenhum relatório parcial'):
        profile_rows(make_spec(), sample, max_rows=10)
    with pytest.raises(SchemaConsistencyError):
        profile_rows(make_spec(), [{'CODE': 'fixture', 'COUNT': float('nan')}])


def test_unknown_column_error_contains_no_row_values():
    marker = 'NEVER_EMIT_SYNTHETIC_VALUE'
    with pytest.raises(SchemaConsistencyError) as exc:
        profile_rows(make_spec(), [{'CODE': marker, 'COUNT': marker, 'EXTRA': marker}])
    assert marker not in str(exc.value)


def test_ephemeral_tokens_do_not_change_safe_output():
    first = profile_rows(make_spec(), rows(10)).model_dump_json()
    second = profile_rows(make_spec(), rows(10)).model_dump_json()
    assert first == second


def test_large_cut_cross_product_and_unknown_cut_fail():
    spec = with_cut()
    wide = spec.columns[-1].model_copy(update={'domain_values': tuple(str(i) for i in range(63))})
    with pytest.raises(SchemaConsistencyError, match='64'):
        profile_rows(spec.model_copy(update={'columns': (*spec.columns[:-1], wide)}), [], cuts=['CUT'])
    with pytest.raises(SchemaConsistencyError):
        profile_rows(spec, [], cuts=['UNKNOWN'])


def test_distinct_typed_keys_do_not_alias_internal_normalization_tags():
    import base64

    values = [bytes([index]) for index in range(5)]
    sample = [{'CODE': value, 'COUNT': 'x'} for value in values]
    sample += [{'CODE': {'bytes': base64.b64encode(value).decode('ascii')}, 'COUNT': 'x'} for value in values]
    result = profile_rows(make_spec(), sample)
    assert result.candidate_key_unique is True
    assert result.duplicate_key_rows == 0
    assert result.columns['CODE'].cardinality_band == '10–99'


def test_ascii_dbf_cut_values_use_declared_labels_without_exposing_raw_bytes():
    sample = [{**item, 'CUT': b'A ' if index < 10 else b'B '} for index, item in enumerate(rows(20))]
    result = profile_rows(with_cut(), sample, cuts=['CUT'])
    assert result.groups[0].declared_values == ('A',)
    assert result.groups[0].rows == 10
    assert result.groups[1].rows == 10
    assert result.groups[-1].rows == 0
