import pytest
from conftest import synthetic_dbc, write_dbf

from datasus_gateway_core import SourceIntegrityError, read_dbf_field_descriptors, read_dbf_fields


def test_dbf_and_dbc_fields_without_decompression_or_records(tmp_path, monkeypatch):
    import datasus_gateway_core.dbc as module

    path = tmp_path / 'header.dbf'
    write_dbf(path, [{'CODE': b'001', 'COUNT': b'12'}])
    data = bytearray(path.read_bytes())
    data[32 + 32 + 11] = ord('N')
    path.write_bytes(data)
    dbc = tmp_path / 'header.dbc'
    dbc.write_bytes(synthetic_dbc(bytes(data)))

    def refuse(*args, **kwargs):
        raise AssertionError('Metadados não podem descompactar ou ler registros.')

    monkeypatch.setattr(module.datasus_dbc, 'decompress', refuse)
    monkeypatch.setattr(module.DBF, '__iter__', refuse)
    expected = [('CODE', 'C', 3), ('COUNT', 'N', 2)]
    assert read_dbf_fields(path) == expected
    assert read_dbf_fields(dbc) == expected
    # O cabeçalho é suficiente; o corpo comprimido não precisa existir.
    dbc.write_bytes(dbc.read_bytes()[: int.from_bytes(data[8:10], 'little')])
    assert read_dbf_fields(dbc) == expected


def test_descriptors_preserve_observed_decimals_without_reading_records(tmp_path, monkeypatch):
    import datasus_gateway_core.dbc as module

    path = tmp_path / 'decimal.dbf'
    write_dbf(path, [{'AMOUNT': b'12.50', 'CODE': b'001'}])
    data = bytearray(path.read_bytes())
    data[43] = ord('N')
    data[49] = 2
    header_size = int.from_bytes(data[8:10], 'little')
    path.write_bytes(data[:header_size])

    def refuse(*args, **kwargs):
        raise AssertionError('Descritores não podem descompactar ou ler registros.')

    monkeypatch.setattr(module.datasus_dbc, 'decompress', refuse)
    monkeypatch.setattr(module.DBF, '__iter__', refuse)
    assert read_dbf_field_descriptors(path) == [('AMOUNT', 'N', 5, 2), ('CODE', 'C', 3, 0)]
    assert read_dbf_fields(path) == [('AMOUNT', 'N', 5), ('CODE', 'C', 3)]


def test_all_descriptors_are_read_beyond_four_kib(tmp_path):
    path = tmp_path / 'many.dbf'
    fields = {f'F{i:03d}': b'00' for i in range(150)}
    write_dbf(path, [fields])
    assert read_dbf_fields(path) == [(name, 'C', 2) for name in fields]


@pytest.mark.parametrize('damage', ['fixed-header', 'descriptor', 'terminator', 'field-type'])
def test_malformed_metadata_is_an_integrity_error(tmp_path, damage):
    path = tmp_path / 'damaged.dbf'
    write_dbf(path, [{'CODE': b'001'}])
    data = bytearray(path.read_bytes())
    if damage == 'fixed-header':
        data = data[:20]
    elif damage == 'descriptor':
        data = data[:45]
    elif damage == 'terminator':
        data[64] = 0
    else:
        data[43] = ord('?')
    path.write_bytes(data)
    with pytest.raises(SourceIntegrityError):
        read_dbf_fields(path)
