import pytest
from conftest import synthetic_dbc, write_dbf

from datasus_gateway_core import LayoutError, SourceIntegrityError, declared_dbf_size, read_dbc

ROW = {
    'PA_MVM': b'202601',
    'PA_CMP': b'202512',
    'PA_PROC_ID': b'0201010585',
    'PA_QTDAPR': b'2',
    'PA_CIDPRI': b'',
}


def dbc(tmp_path, rows):
    dbf = tmp_path / 'input.dbf'
    write_dbf(dbf, rows)
    path = tmp_path / 'input.dbc'
    path.write_bytes(synthetic_dbc(dbf.read_bytes()))
    return path, dbf


def test_reads_requested_fields_as_raw_bytes(tmp_path):
    path, dbf = dbc(tmp_path, [ROW, {**ROW, 'PA_QTDAPR': b'7'}])
    rows = list(read_dbc(path, frozenset({'PA_PROC_ID', 'PA_QTDAPR'}), max_dbf_bytes=dbf.stat().st_size))
    assert [r['PA_QTDAPR'].strip() for r in rows] == [b'2', b'7']
    assert set(rows[0]) == {'PA_PROC_ID', 'PA_QTDAPR'}


def test_declared_size_is_bounded_before_decompression_and_named_in_the_error(tmp_path):
    header = bytearray(32)
    header[4:8] = (2**32 - 1).to_bytes(4, 'little')
    header[8:10] = (33).to_bytes(2, 'little')
    header[10:12] = (100).to_bytes(2, 'little')
    path = tmp_path / 'oversized.dbc'
    path.write_bytes(header)
    with pytest.raises(SourceIntegrityError, match='acima do teto de 1073741824'):
        list(read_dbc(path, frozenset()))


def test_explicit_ceiling_and_invalid_value(tmp_path):
    path, dbf = dbc(tmp_path, [ROW])
    assert declared_dbf_size(path) == dbf.stat().st_size - 1
    with pytest.raises(SourceIntegrityError):
        list(read_dbc(path, frozenset(ROW), max_dbf_bytes=32))
    (row,) = read_dbc(path, frozenset(ROW), max_dbf_bytes=dbf.stat().st_size)
    assert {k: v.strip() for k, v in row.items()} == ROW
    with pytest.raises(ValueError):
        list(read_dbc(path, frozenset(ROW), max_dbf_bytes=0))


def test_corrupted_stream_fails(tmp_path):
    path, _ = dbc(tmp_path, [ROW])
    path.write_bytes(path.read_bytes()[:-12])
    with pytest.raises(SourceIntegrityError):
        list(read_dbc(path, frozenset(ROW)))


def test_missing_field_is_a_layout_error(tmp_path):
    path, _ = dbc(tmp_path, [ROW])
    with pytest.raises(LayoutError, match='PA_AUSENTE'):
        list(read_dbc(path, frozenset({'PA_AUSENTE'})))


def test_incomplete_header_fails(tmp_path):
    path = tmp_path / 'short.dbc'
    path.write_bytes(b'\x03' * 10)
    with pytest.raises(SourceIntegrityError):
        list(read_dbc(path, frozenset()))


def test_decompresses_in_the_directory_given_and_cleans_up(tmp_path):
    path, _ = dbc(tmp_path, [ROW])
    work = tmp_path / 'work'
    work.mkdir()
    for _ in read_dbc(path, frozenset(ROW), temp_dir=work):
        assert any(work.iterdir())
    assert not any(work.iterdir())


def test_ceiling_and_header_fail_at_the_call_not_at_the_first_next(tmp_path):
    path, _ = dbc(tmp_path, [ROW])
    with pytest.raises(ValueError):
        read_dbc(path, frozenset(ROW), max_dbf_bytes=0)
    with pytest.raises(SourceIntegrityError, match='acima do teto'):
        read_dbc(path, frozenset(ROW), max_dbf_bytes=32)
    short = tmp_path / 'short-call.dbc'
    short.write_bytes(b'\x03' * 10)
    with pytest.raises(SourceIntegrityError, match='incompleto'):
        read_dbc(short, frozenset())


@pytest.mark.parametrize('deleted', [False, True])
@pytest.mark.parametrize('cut', [2, 8, 22])
def test_registro_final_incompleto_falha_antes_de_entregar_linhas(tmp_path, cut, deleted):
    from datasus_gateway_core import read_dbf

    path = tmp_path / 'synthetic.dbf'
    rows = [{'CODMUNRES': b'410690', 'LABEL': b'SYNTHETIC DATA', 'EMPTY': b' '}] * 4
    write_dbf(path, rows)
    raw = bytearray(path.read_bytes())
    if deleted:
        raw[129 + 3 * 22] = ord('*')
    assert len(raw) == 218
    path.write_bytes(raw[:-cut])
    with pytest.raises(SourceIntegrityError, match='truncada'):
        next(read_dbf(path, frozenset(rows[0])))


@pytest.mark.parametrize('eof', [True, False])
@pytest.mark.parametrize('deleted', [False, True])
def test_area_completa_com_e_sem_eof_preserva_exclusao_e_bytes(tmp_path, eof, deleted):
    from datasus_gateway_core import read_dbf

    path = tmp_path / 'synthetic.dbf'
    write_dbf(path, [{'VALUE': b'A '}, {'VALUE': b'B '}])
    raw = bytearray(path.read_bytes())
    if deleted:
        raw[int.from_bytes(raw[8:10], 'little')] = ord('*')
    path.write_bytes(raw if eof else raw[:-1])
    expected = [{'VALUE': b'B '}] if deleted else [{'VALUE': b'A '}, {'VALUE': b'B '}]
    assert list(read_dbf(path, frozenset({'VALUE'}))) == expected


@pytest.mark.parametrize('length', [0, 31, 32, 64])
def test_cabecalho_dbf_truncado_falha_com_integridade(tmp_path, length):
    from datasus_gateway_core import read_dbf

    path = tmp_path / 'synthetic.dbf'
    write_dbf(path, [{'VALUE': b'ABC'}])
    path.write_bytes(path.read_bytes()[:length])
    with pytest.raises(SourceIntegrityError):
        next(read_dbf(path, frozenset({'VALUE'})))
