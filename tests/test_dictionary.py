"""Divergência real de cabeçalho e geração reproduzível sem rede."""

import subprocess
import sys

import pytest
from conftest import write_dbf

from datasus_gateway_core.dictionary import (
    ObservedColumn,
    SchemaConsistencyError,
    check_columns,
    check_dictionary,
    observe_dbf_columns,
    render_bus_matrix,
    render_dictionary,
    schema_fingerprint,
)
from datasus_gateway_core.schema import ColumnSpec, DatasetSpec, Origin


@pytest.fixture
def spec():
    return make_spec()


def make_spec():
    origin = Origin(kind='H', reference='fixture sintética, versão 1')
    return DatasetSpec(
        id='synthetic',
        name='Contrato sintético',
        source='fixture',
        location='tests',
        layout='v1',
        access='local',
        format='DBF',
        periodicity='fixture',
        lag='não aplicável',
        republication='nova edição por hash',
        grain='Uma linha sintética por CODE',
        candidate_key=('CODE',),
        columns=(
            ColumnSpec(
                name='code',
                source_name='CODE',
                description='Código técnico sintético',
                data_type='C',
                size='3',
                role='identificador_tecnico',
                conformed_dimension='codigo',
                finest_level='código',
                origin=origin,
            ),
            ColumnSpec(
                name='count',
                source_name='COUNT',
                description='Contagem sintética',
                data_type='C',
                size='2',
                role='medida',
                aggregation='soma',
                origin=origin,
            ),
        ),
        absent_dimensions={'tempo': 'não existe nesta fixture'},
    )


def test_generated_dictionary_and_schema_are_stable_across_processes(spec, tmp_path):
    path = tmp_path / 'schema.json'
    path.write_text(spec.model_dump_json(by_alias=True))
    script = (
        'from pathlib import Path; from datasus_gateway_core.schema import DatasetSpec; '
        'from datasus_gateway_core.dictionary import render_dictionary; '
        f's=DatasetSpec.model_validate_json(Path({str(path)!r}).read_bytes()); '
        'print(render_dictionary(s,"schema.json"),end="")'
    )
    first = subprocess.check_output([sys.executable, '-c', script])
    second = subprocess.check_output([sys.executable, '-c', script])
    assert first == second == render_dictionary(spec, 'schema.json').encode()
    assert 'Não editar à mão' in first.decode()


def test_dictionary_drift_fails_for_any_document_change(spec):
    generated = render_dictionary(spec, 'schema.json')
    check_dictionary(spec, generated, 'schema.json')
    with pytest.raises(SchemaConsistencyError, match='Dicionário'):
        check_dictionary(spec, generated.replace('Contagem sintética', 'alterado'), 'schema.json')


def test_actual_dbf_descriptors_are_checked_without_copying_schema(spec, tmp_path):
    path = tmp_path / 'synthetic.dbf'
    write_dbf(path, [{'CODE': b'001', 'COUNT': b'12'}])
    check_columns(spec, observe_dbf_columns(path))
    changed = bytearray(path.read_bytes())
    changed[43] = ord('N')
    path.write_bytes(changed)
    with pytest.raises(SchemaConsistencyError, match='Tipo'):
        check_columns(spec, observe_dbf_columns(path))


@pytest.mark.parametrize(
    'observed',
    [
        [ObservedColumn(name='CODE', data_type='C', size=3)],
        [
            ObservedColumn(name='CODE', data_type='C', size=3),
            ObservedColumn(name='COUNT', data_type='C', size=2),
            ObservedColumn(name='EXTRA', data_type='C', size=1),
        ],
        [ObservedColumn(name='CODE', data_type='C', size=4), ObservedColumn(name='COUNT', data_type='C', size=2)],
        [ObservedColumn(name='CODE', data_type='C', size=3), ObservedColumn(name='COUNT', data_type='N', size=2)],
        [ObservedColumn(name='CODE', data_type='C', size=3), ObservedColumn(name='CODE', data_type='C', size=3)],
    ],
)
def test_missing_extra_size_type_and_duplicate_columns_fail(spec, observed):
    with pytest.raises(SchemaConsistencyError):
        check_columns(spec, observed)


def test_unknown_types_and_ambiguous_sizes_do_not_silently_pass(spec):
    observed = [ObservedColumn(name='CODE', data_type='C', size=3), ObservedColumn(name='COUNT', data_type='C', size=2)]
    for changed in [
        spec.columns[0].model_copy(update={'data_type': 'unknown'}),
        spec.columns[0].model_copy(update={'size': '3 ou 4'}),
    ]:
        with pytest.raises(SchemaConsistencyError):
            check_columns(spec.model_copy(update={'columns': (changed, spec.columns[1])}), observed)


def test_specialist_extension_changes_fingerprint_and_dictionary(spec):
    class Extended(ColumnSpec):
        valid_from: str

    base = spec.columns[0].model_dump()
    a = Extended(**base, valid_from='202601')
    b = Extended(**base, valid_from='202602')
    first = spec.model_copy(update={'columns': (a, spec.columns[1])})
    second = spec.model_copy(update={'columns': (b, spec.columns[1])})
    assert schema_fingerprint(first) != schema_fingerprint(second)
    assert '202601' in render_dictionary(first, 'schema.json')


def test_mapping_order_and_markdown_special_characters_are_stable(spec):
    first = spec.model_copy(update={'absent_dimensions': {'z': 'Z', 'a': 'A'}})
    second = spec.model_copy(update={'absent_dimensions': {'a': 'A', 'z': 'Z'}})
    assert render_dictionary(first, 'schema.json') == render_dictionary(second, 'schema.json')
    changed = spec.columns[0].model_copy(update={'description': 'a|b\n<script>'})
    text = render_dictionary(spec.model_copy(update={'columns': (changed, spec.columns[1])}), 'schema.json')
    assert 'a&#124;b<br>&lt;script&gt;' in text


def test_matrix_sorts_datasets_and_dimensions_and_disclaims_measurement(spec):
    other = spec.model_copy(update={'id': 'another'})
    assert render_bus_matrix([spec, other]) == render_bus_matrix([other, spec])
    assert 'Preenchimento não medido' in render_bus_matrix([spec])
    assert 'código' in render_bus_matrix([spec])


def test_candidate_key_conditional_rule_and_empty_schema_fail_explicitly(spec):
    variants = [spec.model_copy(update={'candidate_key': ('MISSING',)}), spec.model_copy(update={'columns': ()})]
    conditional = spec.columns[1].model_copy(update={'aggregation': 'condicional', 'rules': ()})
    variants.append(spec.model_copy(update={'columns': (spec.columns[0], conditional)}))
    for variant in variants:
        with pytest.raises(SchemaConsistencyError):
            render_dictionary(variant, 'schema.json')


def test_decimal_places_are_checked(spec):
    column = spec.columns[1].model_copy(update={'data_type': 'N', 'decimal_places': 2})
    updated = spec.model_copy(update={'columns': (spec.columns[0], column)})
    observed = [
        ObservedColumn(name='CODE', data_type='C', size=3),
        ObservedColumn(name='COUNT', data_type='N', size=2, decimal_places=0),
    ]
    with pytest.raises(SchemaConsistencyError, match='Casas decimais'):
        check_columns(updated, observed)
