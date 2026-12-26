import hashlib
import json
import re
from datetime import UTC, datetime

import pytest

from datasus_gateway_core import (
    FileCache,
    GatewayError,
    LocalTransport,
    SourceIntegrityError,
    SourceUnavailableError,
    atomic_json,
    atomic_write,
    canonical,
    extraction_lock,
    validate_parts,
    verify_object,
)
from datasus_gateway_core.transport import RemoteValidators

NOW = datetime(2026, 12, 17, 10, 42, tzinfo=UTC)


def part_of(name):
    match = re.fullmatch(r'PARR2601([a-z]?)\.dbc', name)
    return match[1] if match else None


@pytest.fixture
def remote(tmp_path):
    directory = tmp_path / 'remote'
    directory.mkdir()
    (directory / 'PARR2601.dbc').write_bytes(b'a' * 40)
    return directory


def cache(tmp_path, remote, **options):
    return FileCache(tmp_path / 'cache', LocalTransport(remote), now=lambda: NOW, **options)


def test_canonical_is_stable_and_rejects_nan():
    assert canonical({'b': 1, 'a': 'é'}) == '{"a":"é","b":1}\n'.encode()
    with pytest.raises(ValueError):
        canonical({'a': float('nan')})


def test_atomic_write_reports_whether_it_wrote(tmp_path):
    path = tmp_path / 'd' / 'x.json'
    assert atomic_json(path, {'a': 1})
    assert not atomic_json(path, {'a': 1})
    assert atomic_write(path, b'outro')
    assert path.read_bytes() == b'outro'
    assert [p.name for p in path.parent.iterdir()] == ['x.json']


def test_lock_refuses_a_second_writer(tmp_path):
    with extraction_lock(tmp_path) as lock:
        assert lock.name == '.extract.lock'
        with pytest.raises(GatewayError), extraction_lock(tmp_path):
            pass
    with extraction_lock(tmp_path):
        pass


def test_verify_object_checks_containment_size_and_hash(tmp_path):
    data = b'conteudo'
    (tmp_path / 'objects').mkdir()
    (tmp_path / 'objects' / 'o.jsonl').write_bytes(data)
    record = {'path': 'objects/o.jsonl', 'byte_size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    assert verify_object(tmp_path, record).name == 'o.jsonl'
    for bad in [
        {**record, 'path': '../x'},
        {**record, 'byte_size': 1},
        {**record, 'sha256': '0' * 64},
        {'path': 'objects/o.jsonl'},
    ]:
        with pytest.raises(SourceIntegrityError):
            verify_object(tmp_path, bad)


@pytest.mark.parametrize('parts', [[''], ['a'], ['a', 'b', 'c']])
def test_contiguous_parts_are_accepted(parts):
    validate_parts(parts)


@pytest.mark.parametrize('parts', [[], ['b'], ['a', 'c'], ['', 'a'], ['a', 'a']])
def test_ambiguous_parts_are_refused(parts):
    with pytest.raises(SourceIntegrityError):
        validate_parts(parts)


def test_acquire_keeps_immutable_versions_and_offline_checks_hash(tmp_path, remote):
    store = cache(tmp_path, remote)
    first_path, first = store.acquire('PARR2601.dbc')
    assert first.sha256 == hashlib.sha256(b'a' * 40).hexdigest()
    assert first.validators == RemoteValidators(first.validators.modified, 40)
    assert first.url.startswith('file://')
    assert store.acquire('PARR2601.dbc', refresh=False) == (first_path, first)
    (remote / 'PARR2601.dbc').write_bytes(b'b' * 40)
    second_path, second = store.acquire('PARR2601.dbc')
    assert first_path.exists() and second_path != first_path
    second_path.write_bytes(b'c' * 40)
    with pytest.raises(SourceIntegrityError):
        store.acquire('PARR2601.dbc', refresh=False)


def test_ceiling_minimum_and_missing_local_copy(tmp_path, remote):
    with pytest.raises(SourceIntegrityError):
        cache(tmp_path, remote, max_bytes=39).acquire('PARR2601.dbc')
    with pytest.raises(SourceIntegrityError):
        cache(tmp_path, remote).acquire('PARR2601.dbc', min_bytes=41)
    with pytest.raises(SourceUnavailableError):
        cache(tmp_path, remote).cached('PARR2602.dbc')
    assert not list((tmp_path / 'cache' / 'PARR2601.dbc').glob('tmp*'))


class ShortTransport(LocalTransport):
    def metadata(self, name):
        return RemoteValidators('20261119184909', 41)


def test_size_announced_by_the_server_must_match(tmp_path, remote):
    store = FileCache(tmp_path / 'cache', ShortTransport(remote), now=lambda: NOW)
    with pytest.raises(SourceIntegrityError, match='o servidor informou 41'):
        store.acquire('PARR2601.dbc')


def test_cache_key_groups_versions_by_competence(tmp_path, remote):
    (remote / 'TabelaUnificada_202607_v2612111230.zip').write_bytes(b'z' * 30)
    path, source = cache(tmp_path, remote).acquire('TabelaUnificada_202607_v2612111230.zip', key='202607')
    assert path.parent.name == '202607' and path.suffix == '.zip'
    assert cache(tmp_path, remote).cached('TabelaUnificada_202607_v2612111230.zip', key='202607')[1] == source


def test_batch_manifest_is_written_only_after_every_part(tmp_path, remote):
    (remote / 'PARR2601a.dbc').write_bytes(b'x' * 40)
    (remote / 'PARR2601.dbc').unlink()
    (remote / 'PARR2601b.dbc').write_bytes(b'y' * 40)
    store = cache(tmp_path, remote)
    batch, paths = store.acquire_batch('PARR2601.dbc.month.json', 'PARR2601*.dbc', part_of)
    assert batch.complete and batch.listing.names == ('PARR2601a.dbc', 'PARR2601b.dbc')
    assert batch.listing.observed_at == NOW
    written = (store.root / 'PARR2601.dbc.month.json').read_bytes()
    assert written == canonical(json.loads(written))
    assert store.acquire_batch('PARR2601.dbc.month.json', 'PARR2601*.dbc', part_of, refresh=False) == (batch, paths)
    (remote / 'PARR2601c.dbc').write_bytes(b'z' * 40)
    (remote / 'PARR2601b.dbc').unlink()
    with pytest.raises(SourceIntegrityError):
        store.acquire_batch('PARR2601.dbc.month.json', 'PARR2601*.dbc', part_of)
    assert store.acquire_batch('PARR2601.dbc.month.json', 'PARR2601*.dbc', part_of, refresh=False) == (batch, paths)


def test_reads_pointer_and_month_manifest_written_by_sia_sus_gateway(tmp_path):
    """Formato gravado pelo sia-sus-datasource (na época sia-sus-gateway) 0.1.0 (json.dump(asdict(...), default=str))."""
    data = b'a' * 40
    sha = hashlib.sha256(data).hexdigest()
    root = tmp_path / 'cache'
    (root / 'PARR2601.dbc').mkdir(parents=True)
    (root / 'PARR2601.dbc' / f'{sha}.dbc').write_bytes(data)
    source = {
        'filename': 'PARR2601.dbc',
        'url': 'ftp://ftp.datasus.gov.br/dissemin/publicos/SIASUS/200801_/Dados/PARR2601.dbc',
        'sha256': sha,
        'downloaded_at': '2026-09-16 01:58:09.257859+00:00',
        'byte_size': 40,
    }
    (root / 'PARR2601.dbc' / 'current.json').write_text(json.dumps(source))
    (root / 'PARR2601.dbc.month.json').write_text(json.dumps([{'part': '', 'source': source}]))
    store = FileCache(root, LocalTransport(tmp_path))
    path, loaded = store.cached('PARR2601.dbc')
    assert loaded.sha256 == sha and loaded.validators is None and loaded.downloaded_at.tzinfo is not None
    batch, paths = store.acquire_batch('PARR2601.dbc.month.json', 'PARR2601*.dbc', part_of, refresh=False)
    assert paths == (path,) and batch.complete
    assert batch.listing.authority == 'ftp://ftp.datasus.gov.br/dissemin/publicos/SIASUS/200801_/Dados/'
