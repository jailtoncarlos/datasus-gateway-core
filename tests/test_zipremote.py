import zipfile

import pytest

from datasus_gateway_core import LocalTransport, SourceIntegrityError, fetch_member, list_members, plan_members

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
