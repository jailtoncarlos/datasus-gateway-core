import struct
import zipfile
import zlib

import pytest

from datasus_gateway_core import LocalTransport, SourceIntegrityError, fetch_member, list_members, plan_members
from datasus_gateway_core.zipremote import Member


def test_truncated_deflate_is_rejected_even_if_content_and_crc_match(tmp_path):
    content = b'hello'
    encoder = zlib.compressobj(wbits=-15)
    compressed = (encoder.compress(content) + encoder.flush())[:-1]
    header = bytearray(30)
    header[:4] = b'PK\x03\x04'
    struct.pack_into('<H', header, 8, 8)
    struct.pack_into('<III', header, 14, zlib.crc32(content), len(compressed), len(content))
    struct.pack_into('<H', header, 26, 5)
    (tmp_path / 'truncated.zip').write_bytes(bytes(header) + b'entry' + compressed)
    member = Member('entry', len(compressed), len(content), 0, zlib.crc32(content), 8)
    with pytest.raises(SourceIntegrityError, match='DEFLATE truncado'):
        fetch_member(LocalTransport(tmp_path), 'truncated.zip', member)


TABLES = {
    'tbEstabelecimento202607.csv': ('CO_CNES;CO_MUNICIPIO_GESTOR\n' + '0000001;410690\n' * 3000).encode('latin-1'),
    'tbMunicipio202607.csv': 'CO_MUNICIPIO;NO_MUNICIPIO\n410690;CURITIBA\n'.encode('latin-1'),
    'LEIAME.txt': b'leiame',
}


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / 'BASE_DE_DADOS_CNES_202607.ZIP'
    with zipfile.ZipFile(path, 'w') as zf:
        for name, data in TABLES.items():
            method = zipfile.ZIP_STORED if name.endswith('.txt') else zipfile.ZIP_DEFLATED
            zf.writestr(name, data, compress_type=method)
    return LocalTransport(tmp_path), path.name, path.stat().st_size


def test_index_declares_crc_and_one_member_is_fetched_alone(archive):
    transport, name, size = archive
    members = list_members(transport, name, size)
    assert [m.name for m in members] == list(TABLES)
    assert {m.method for m in members} == {0, 8}
    for member in members:
        assert fetch_member(transport, name, member, chunk_bytes=97) == TABLES[member.name]


def test_crc_mismatch_is_an_error_not_a_warning(archive):
    transport, name, size = archive
    member = list_members(transport, name, size)[0]
    forged = type(member)(
        member.name, member.compressed_size, member.uncompressed_size, member.local_header_offset, member.crc32 ^ 1
    )
    with pytest.raises(SourceIntegrityError, match='CRC-32'):
        fetch_member(transport, name, forged)


def test_not_a_zip(tmp_path):
    (tmp_path / 'x.zip').write_bytes(b'\x00' * 100)
    with pytest.raises(SourceIntegrityError):
        list_members(LocalTransport(tmp_path), 'x.zip', 100)


def test_plan_by_crc_of_previous_generation(archive):
    transport, name, size = archive
    members = list_members(transport, name, size)
    key = lambda n: n.replace('202607', '')  # noqa: E731
    crc = {key(m.name): m.crc32 for m in members}
    previous = {**crc, 'tbMunicipio.csv': crc['tbMunicipio.csv'] ^ 1, 'LEIAME.txt': None}
    previous.pop('tbEstabelecimento.csv')
    plans = {p.key: p for p in plan_members(members, previous, key=key)}
    assert plans['tbEstabelecimento.csv'].status == 'new'
    assert plans['tbMunicipio.csv'].status == 'changed'
    assert plans['LEIAME.txt'].status == 'changed'
    assert plan_members(members, crc, key=key, only=('tbMunicipio.csv',))[0].status == 'unchanged'
    oversized = plan_members(members, crc, key=key, max_member_bytes=100)
    assert {p.key for p in oversized if p.status == 'oversized'} == {'tbEstabelecimento.csv'}
    assert not any(p.needs_fetch for p in oversized)
    with pytest.raises(SourceIntegrityError):
        plan_members(members, crc, key=key, only=('tbAusente.csv',))


def forge(member, **changes):
    fields = {
        'name': member.name,
        'compressed_size': member.compressed_size,
        'uncompressed_size': member.uncompressed_size,
        'local_header_offset': member.local_header_offset,
        'crc32': member.crc32,
        'method': member.method,
    }
    return type(member)(**{**fields, **changes})


def test_decompression_stops_at_the_declared_size(tmp_path):
    import tracemalloc

    path = tmp_path / 'bomba.zip'
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('zeros.csv', b'\x00' * 5_000_000, compress_type=zipfile.ZIP_DEFLATED)
    transport = LocalTransport(tmp_path)
    member = forge(list_members(transport, path.name, path.stat().st_size)[0], uncompressed_size=10)
    forged_header = bytearray(path.read_bytes())
    struct.pack_into('<I', forged_header, 22, 10)
    path.write_bytes(forged_header)
    tracemalloc.start()
    try:
        with pytest.raises(SourceIntegrityError, match='além dos 10 bytes'):
            fetch_member(transport, path.name, member)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 1_000_000


def test_stored_member_sizes_must_agree(archive):
    transport, name, size = archive
    stored = next(m for m in list_members(transport, name, size) if m.method == 0)
    with pytest.raises(SourceIntegrityError, match='guardado'):
        fetch_member(transport, name, forge(stored, uncompressed_size=stored.uncompressed_size - 1))


@pytest.mark.parametrize('offset', [20, 24, 42])
def test_zip64_member_is_refused(tmp_path, offset):
    path = tmp_path / 'z64.zip'
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('a.csv', b'abc')
    data = bytearray(path.read_bytes())
    central = data.rfind(b'PK\x01\x02')
    data[central + offset : central + offset + 4] = b'\xff\xff\xff\xff'
    path.write_bytes(bytes(data))
    with pytest.raises(SourceIntegrityError, match='ZIP64'):
        list_members(LocalTransport(tmp_path), path.name, len(data))


@pytest.mark.parametrize(
    ('stored', 'marked'),
    [('município.csv'.encode(), True), ('município.csv'.encode('cp437'), False)],
    ids=['utf-8 com a marca', 'cp437 sem a marca'],
)
def test_nome_acentuado_e_lido_com_e_sem_a_marca_de_utf8(tmp_path, stored, marked):
    path = tmp_path / 'acento.zip'
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('município.csv' if marked else 'munic?pio.csv', b'410690;CURITIBA')
    if not marked:  # o zipfile só grava nome acentuado em UTF-8; o byte CP437 entra nos dois cabeçalhos
        path.write_bytes(path.read_bytes().replace(b'munic?pio.csv', stored))
    assert path.read_bytes().count(stored) == 2
    transport = LocalTransport(tmp_path)
    (member,) = list_members(transport, path.name, path.stat().st_size)
    assert member.name == zipfile.ZipFile(path).namelist()[0] == 'município.csv'
    assert fetch_member(transport, path.name, member) == b'410690;CURITIBA'


def test_nome_marcado_como_utf8_mas_invalido_e_recusado(tmp_path):
    path = tmp_path / 'invalido.zip'
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('município.csv', b'x')
    path.write_bytes(path.read_bytes().replace('í'.encode(), b'\xff\xff'))
    with pytest.raises(SourceIntegrityError, match='codificação inválida'):
        list_members(LocalTransport(tmp_path), path.name, path.stat().st_size)
