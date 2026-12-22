"""Fixtures sintéticas da fundação comum de schema."""

import pytest
from pydantic import ValidationError

from datasus_gateway_core.schema import ColumnSpec, DatasetSpec, Origin


def test_column_alias_roundtrip_and_immutability():
    column = ColumnSpec(
        name='count',
        source_name='QTD',
        description='Contagem sintética',
        data_type='inteiro',
        role='medida',
        aggregation='condicional',
        origin=Origin(kind='H', reference='fixture sintética'),
    )
    payload = column.model_dump(mode='json', by_alias=True)
    assert payload['nome_original'] == 'QTD'
    assert ColumnSpec.model_validate(payload) == column
    assert column.origin.reference == 'fixture sintética'
    with pytest.raises(ValidationError):
        column.name = 'changed'


def test_contract_is_generated_by_pydantic_and_rejects_unknown_fields():
    schema = DatasetSpec.model_json_schema(by_alias=True)
    assert 'colunas' in schema['properties']
    assert 'ColumnSpec' in schema['$defs']
    with pytest.raises(ValidationError):
        Origin(kind='H', reference='fixture', unknown=True)
