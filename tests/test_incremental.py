"""Contrato incremental: frescor, identidade, retomada, falhas e lote."""

import errno
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
import urllib3
from test_fallback import Remote
from test_http import ETAG, URL, Response
from test_http import make_client as make_client

from datasus_gateway_core import (
    AcquisitionItem,
    AcquisitionSources,
    IncrementalAcquirer,
    IncrementalPolicy,
    LocalTransport,
    SourceIntegrityError,
    inventory_items,
)
from datasus_gateway_core.errors import GatewayError, SourceConnectionError, SourceUnavailableError, StorageError
from datasus_gateway_core.inventory import InventoryEntry, InventoryPage, ListingEvidence
from datasus_gateway_core.object_storage import LocalStorage
from datasus_gateway_core.storage import FileCache, extraction_lock, sha256_bytes

DATA = b'abcdefghijklmno'
ITEM = AcquisitionItem(key='file', name='file.csv', url=URL)


def head(data=DATA, etag=ETAG, *, ranges=False):
    headers = {'Content-Length': str(len(data))}
    if etag:
        headers['ETag'] = etag
    if ranges:
        headers['Accept-Ranges'] = 'bytes'
    return Response(headers=headers)


def body(data=DATA, etag=ETAG):
    headers = {'Content-Length': str(len(data))}
    if etag:
        headers['ETag'] = etag
    return Response(data, headers=headers)


def full(data=DATA, etag=ETAG):
    # O planejador consulta HEAD; o transporte integral refixa a versão no HEAD.
    return head(data, etag), head(data, etag), body(data, etag)


def range_response(start, end, data=DATA, etag=ETAG):
    chunk = data[start : end + 1]
    return Response(
        chunk,
        status=206,
        headers={'ETag': etag, 'Content-Range': f'bytes {start}-{end}/{len(data)}', 'Content-Length': str(len(chunk))},
    )


def engine(tmp_path, client, policy=None, **kwargs):
    return IncrementalAcquirer(
        LocalStorage(tmp_path / 'objects'),
        tmp_path / 'work',
        'fonte',
        client,
        policy=policy or IncrementalPolicy(),
        **kwargs,
    )


def test_http_conditional_reuse_offline_and_changed_version(tmp_path, make_client):
    changed = DATA[:-1] + b'z'
    client, pool, _ = make_client(*full(), Response(status=304, headers={'ETag': ETAG}), *full(changed, '"new"'))
    acq = engine(tmp_path, client)
    assert acq.plan('recorte', [ITEM]) == {'file': 'new'}
    first = acq.acquire('recorte', [ITEM])
    assert first.complete
    old = first.results[0].observation
    assert old.object_created and old.transferred_bytes == len(DATA)
    pinned = acq.replay('recorte')
    assert pinned.freshness == 'offline'
    assert len(pool.calls) == 3
    second = acq.acquire('recorte', [ITEM])
    assert second.complete and second.edition_id == first.edition_id
    reused = second.results[0].observation
    assert second.results[0].state == 'validated_reused' and reused.transferred_bytes == 0 and not reused.object_created
    assert second.metrics['zero_transfer_reuses'] == 1 and second.metrics['transferred_bytes'] == 0
    assert first.metrics['http_requests'] == 3
    assert second.metrics['http_requests'] == 1
    assert second.metrics['calls'] == 1 and second.metrics['objects_reused'] == 1
    assert reused.original.sha256 == old.original.sha256 and reused.full_download_at == old.full_download_at
    assert pool.calls[3][2]['headers']['if-none-match'] == ETAG
    third = acq.acquire('recorte', [ITEM])
    assert third.complete and third.results[0].state == 'version_changed'
    assert third.edition_id != first.edition_id
    assert acq.replay('recorte', receipt_sha256=pinned.receipt_sha256).receipt == first
    assert acq.storage.read(old.object_key) == DATA
    assert acq.storage.read(third.results[0].observation.object_key) == changed


def test_no_weak_validator_reuse_and_catalog_revision_forces_download(tmp_path, make_client):
    client, pool, _ = make_client(*full(etag='W/"weak"'), *full(etag='W/"weak"'), *full(etag='W/"weak"'))
    acq = engine(tmp_path, client)
    first = acq.acquire('recorte', [ITEM])
    assert first.complete
    second = acq.acquire('recorte', [ITEM])
    assert second.complete
    assert second.results[0].observation.transferred_bytes == len(DATA)
    changed = ITEM.model_copy(update={'catalog_revision': '20261230', 'catalog_date': '2026-12-30'})
    assert acq.plan('recorte', [changed])['file'] == 'version_changed'
    third = acq.acquire('recorte', [changed])
    assert third.complete
    assert third.results[0].observation.item.catalog_date == '2026-12-30'
    assert all('if-none-match' not in call[2]['headers'] for call in pool.calls)


def test_periodic_full_revalidation_and_force(tmp_path, make_client):
    now = [datetime(2026, 12, 30, tzinfo=UTC)]
    client, pool, _ = make_client(*full(), *full(), *full())
    acq = engine(tmp_path, client, IncrementalPolicy(full_refresh_after=timedelta(days=1)), now=lambda: now[0])
    assert acq.acquire('recorte', [ITEM]).complete
    now[0] += timedelta(days=2)
    assert acq.acquire('recorte', [ITEM]).complete
    assert acq.acquire('recorte', [ITEM], force_refresh=True).complete
    assert len(pool.calls) == 9 and all('if-none-match' not in call[2]['headers'] for call in pool.calls)


@pytest.mark.parametrize('headers', [{'ETag': '"changed"'}, {'Content-Length': '1'}])
def test_bad_304_preserves_previous_current(tmp_path, make_client, headers):
    client, _, _ = make_client(*full(), Response(status=304, headers=headers))
    acq = engine(tmp_path, client)
    assert acq.acquire('recorte', [ITEM]).complete
    before = acq.replay('recorte')
    failed = acq.acquire('recorte', [ITEM])
    assert not failed.complete and failed.results[0].error == 'integrity'
    assert acq.replay('recorte') == before


def test_corrupt_cached_object_refused_on_304_and_replay(tmp_path, make_client):
    client, _, _ = make_client(*full(), Response(status=304, headers={'ETag': ETAG}))
    acq = engine(tmp_path, client)
    first = acq.acquire('recorte', [ITEM])
    assert first.complete
    old = first.results[0].observation
    (tmp_path / 'objects' / old.object_key).write_bytes(b'x' * len(DATA))
    assert not acq.acquire('recorte', [ITEM]).complete
    with pytest.raises(SourceIntegrityError):
        acq.replay('recorte')


def test_http_range_resume_after_exhaustion(tmp_path, make_client):
    client, pool, _ = make_client(
        head(ranges=True),
        range_response(0, 4),
        urllib3.exceptions.ProtocolError('interruption'),
        head(ranges=True),
        range_response(5, 9),
        range_response(10, 14),
        attempts=1,
    )
    acq = engine(tmp_path, client, IncrementalPolicy(range_bytes=5))
    first = acq.acquire('recorte', [ITEM])
    assert not first.complete
    assert first.results[0].failed_bytes == 5
    assert first.metrics['http_requests'] == 3
    with pytest.raises(SourceUnavailableError):
        acq.replay('recorte')
    second = acq.acquire('recorte', [ITEM])
    assert second.complete
    observation = second.results[0].observation
    assert observation.resumed_bytes == 5 and observation.transferred_bytes == 10
    assert acq.storage.read(observation.object_key) == DATA
    assert [c[2]['headers']['range'] for c in pool.calls if 'range' in c[2]['headers']] == [
        'bytes=0-4',
        'bytes=5-9',
        'bytes=5-9',
        'bytes=10-14',
    ]


def test_http_range_unsupported_restarts_full_and_force_reacquires(tmp_path, make_client):
    client, _, _ = make_client(
        head(ranges=True),
        body(),
        head(),
        body(),
        head(ranges=True),
        range_response(0, 4),
        range_response(5, 9),
        range_response(10, 14),
    )
    acq = engine(tmp_path, client, IncrementalPolicy(range_bytes=5))
    first = acq.acquire('recorte', [ITEM])
    assert first.complete
    second = acq.acquire('recorte', [ITEM], force_refresh=True)
    assert second.complete
    assert second.results[0].observation.transferred_bytes == len(DATA)
    assert second.results[0].observation.resumed_bytes == 0


def test_transport_reacquires_same_size_and_metadata(tmp_path):
    root = tmp_path / 'source'
    root.mkdir()
    file = root / 'file.dat'
    file.write_bytes(DATA)
    transport = LocalTransport(root)
    item = AcquisitionItem(key='local', name=file.name, url=transport.url(file.name))
    acq = engine(tmp_path, transport)
    first = acq.acquire('recorte', [item])
    assert first.complete
    stat = file.stat()
    file.write_bytes(DATA[::-1])
    import os

    os.utime(file, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    second = acq.acquire('recorte', [item])
    assert second.complete and second.results[0].state == 'version_changed'
    assert acq.storage.read(second.results[0].observation.object_key) == DATA[::-1]


def test_transport_trusted_digest_allows_ranges_and_member_selectivity(tmp_path):
    root = tmp_path / 'source'
    root.mkdir()
    (root / 'file.dat').write_bytes(DATA)
    with ZipFile(root / 'files.zip', 'w', ZIP_DEFLATED) as archive:
        archive.writestr('one.csv', DATA)
        archive.writestr('other.csv', b'second')
    transport = LocalTransport(root)
    item = AcquisitionItem(
        key='range', name='file.dat', url=transport.url('file.dat'), expected_sha256=sha256_bytes(DATA)
    )
    member = AcquisitionItem(key='member', name='files.zip', url=transport.url('files.zip'), member='one.csv')
    acq = engine(tmp_path, transport, IncrementalPolicy(range_bytes=5, workers=2))
    receipt = acq.acquire('recorte', [item, member])
    assert receipt.complete
    assert 'ftp-range' in receipt.results[0].observation.verification
    assert 'zip-member-crc' in receipt.results[1].observation.verification
    assert all(acq.storage.read(r.observation.object_key) == DATA for r in receipt.results)


def test_partial_collection_never_replaces_complete_current(tmp_path):
    root = tmp_path / 'source'
    root.mkdir()
    (root / 'a.csv').write_bytes(DATA)
    (root / 'b.csv').write_bytes(DATA[::-1])
    transport = LocalTransport(root)
    items = [AcquisitionItem(key=name, name=name, url=transport.url(name)) for name in ('a.csv', 'b.csv')]
    acq = engine(tmp_path, transport, IncrementalPolicy(workers=2))
    assert acq.acquire('recorte', items).complete
    pinned = acq.replay('recorte')
    (root / 'a.csv').write_bytes(DATA[::-1])
    (root / 'b.csv').unlink()
    failed = acq.acquire('recorte', items)
    assert not failed.complete and failed.results[1].state == 'unavailable'
    assert failed.metrics['unavailable'] == 1 and failed.metrics['observed'] == 1
    assert acq.replay('recorte') == pinned
    (root / 'b.csv').write_bytes(DATA)
    resumed = acq.acquire('recorte', items)
    assert resumed.complete
    assert resumed.results[0].state == 'validated_reused' and not resumed.results[0].observation.object_created
    assert acq.replay('recorte').receipt == resumed


def test_pointer_failure_is_recoverable_without_duplicate_original(tmp_path):
    class FailingStorage(LocalStorage):
        refuse = False

        def replace(self, key, content):
            if self.refuse and key.endswith('/current.json'):
                raise StorageError('write failed')
            return super().replace(key, content)

    root = tmp_path / 'source'
    root.mkdir()
    (root / 'a.csv').write_bytes(DATA)
    transport = LocalTransport(root)
    item = AcquisitionItem(key='a', name='a.csv', url=transport.url('a.csv'))
    storage = FailingStorage(tmp_path / 'objects')
    acq = IncrementalAcquirer(storage, tmp_path / 'work', 'fonte', transport)
    first = acq.acquire('r', [item])
    assert first.complete
    pinned = acq.replay('r')
    (root / 'a.csv').write_bytes(DATA[::-1])
    storage.refuse = True
    with pytest.raises(StorageError):
        acq.acquire('r', [item])
    assert acq.replay('r') == pinned
    storage.refuse = False
    retried = acq.acquire('r', [item])
    assert retried.complete and not retried.results[0].observation.object_created


def test_shared_workdir_serializes_same_collection(tmp_path):
    root = tmp_path / 'source'
    root.mkdir()
    (root / 'a.csv').write_bytes(DATA)
    transport = LocalTransport(root)
    item = AcquisitionItem(key='a', name='a.csv', url=transport.url('a.csv'))
    acq = engine(tmp_path, transport)
    with extraction_lock(tmp_path / 'work/fonte/observations/r'), pytest.raises(GatewayError):
        acq.acquire('r', [item])
    assert acq.acquire('r', [item]).complete


def test_unavailable_and_selection_bound_without_network(tmp_path, make_client):
    client, pool, _ = make_client()
    acq = engine(tmp_path, client, IncrementalPolicy(max_items=1))
    missing = ITEM.model_copy(update={'available': False})
    assert acq.plan('r', [missing]) == {'file': 'unavailable'}
    receipt = acq.acquire('r', [missing])
    assert not receipt.complete and receipt.results[0].state == 'unavailable'
    with pytest.raises(ValueError):
        acq.acquire('r', [ITEM, ITEM.model_copy(update={'key': 'other'})])
    with pytest.raises(ValueError):
        acq.acquire('r/current.json', [ITEM])
    assert pool.calls == []


def test_inventory_selects_only_exact_files_and_preserves_evidence():
    evidence = ListingEvidence('https://example.test/files/', 'GET', b'directory')
    page = InventoryPage(
        (InventoryEntry('file', 'a b.csv', '/files/a b.csv', 'https://example.test/files/a%20b.csv'),),
        (evidence,),
    )
    (item,) = inventory_items(page, ['a b.csv'], catalog_revision='2026-12')
    assert item.name == 'a b.csv' and item.url.endswith('/a%20b.csv')
    assert item.inventory_sha256 == (evidence.sha256,) and item.catalog_revision == '2026-12'
    with pytest.raises(ValueError):
        inventory_items(page, ['a b.csv', 'a b.csv'])
    with pytest.raises(ValueError):
        inventory_items(page, ['b.csv'])


def test_disk_full_preserves_current_and_retries(tmp_path):
    class FullStorage(LocalStorage):
        full = False

        def create(self, key, content):
            if self.full and '/raw/objects/' in key:
                raise OSError(errno.ENOSPC, 'disk full')
            return super().create(key, content)

    root = tmp_path / 'source'
    root.mkdir()
    file = root / 'a.csv'
    file.write_bytes(DATA)
    transport = LocalTransport(root)
    item = AcquisitionItem(key='a', name=file.name, url=transport.url(file.name))
    storage = FullStorage(tmp_path / 'objects')
    acq = IncrementalAcquirer(storage, tmp_path / 'work', 'fonte', transport)
    assert acq.acquire('r', [item]).complete
    before = acq.replay('r')
    file.write_bytes(DATA[::-1])
    storage.full = True
    failed = acq.acquire('r', [item])
    assert not failed.complete and failed.results[0].error == 'acquisition'
    assert acq.replay('r') == before
    storage.full = False
    assert acq.acquire('r', [item]).complete
    assert acq.replay('r').receipt.edition_id != before.receipt.edition_id


def test_network_counter_includes_retry_before_success(tmp_path, make_client):
    client, pool, _ = make_client(urllib3.exceptions.ProtocolError('retry'), *full(), attempts=2)
    acq = engine(tmp_path, client)
    receipt = acq.acquire('r', [ITEM])
    assert receipt.complete and receipt.metrics['http_requests'] == len(pool.calls) == 4
    assert receipt.metrics['calls'] == 2


class QuotedMirror(Remote):
    def metadata(self, name):
        validators = super().metadata(name)
        return replace(validators, etag=f'"{validators.etag}"')


class WeakMirror(Remote):
    def metadata(self, name):
        return replace(super().metadata(name), etag='W/"fixed"')


class NoEtagMirror(Remote):
    def metadata(self, name):
        return replace(super().metadata(name), etag=None)


def _datasus_engine(tmp_path, work, official, mirror, mode, **kwargs):
    return IncrementalAcquirer(
        LocalStorage(tmp_path / 'objects'),
        tmp_path / work,
        'datasus',
        AcquisitionSources(official, mirror, mode=mode),
        **kwargs,
    )


def test_auto_fallback_restarts_entire_collection_even_without_cooldown(tmp_path):
    official = Remote('oficial', {'Xa.dbc': b'official-a', 'Xb.dbc': b'official-b'})
    mirror = QuotedMirror('espelho', {'Xa.dbc': b'mirror-a', 'Xb.dbc': b'mirror-b'}, modified='20261223000000')
    official.failures['metadata', 'Xb.dbc'] = SourceConnectionError('offline')
    items = [AcquisitionItem(key=name, name=name, url=official.url(name)) for name in official.files]
    sources = AcquisitionSources(official, mirror, mode='auto', cooldown=0)
    acq = engine(tmp_path, sources)

    for attempt, expected_bytes in enumerate((len(b'official-a' + b'mirror-a' + b'mirror-b'), len(b'official-a'))):
        receipt = acq.acquire('r', items)
        assert receipt.complete and acq.replay('r').receipt == receipt
        assert receipt.metrics['transferred_bytes'] == expected_bytes
        assert receipt.metrics['calls'] == 4
        assert receipt.metrics['zero_transfer_reuses'] == attempt
        assert receipt.metrics['objects_created'] == (2 if attempt == 0 else 0)
        assert receipt.metrics['objects_reused'] == (0 if attempt == 0 else 2)
        assert receipt.metrics['discarded_objects_created'] == (1 if attempt == 0 else 0)
        assert receipt.metrics['discarded_objects_reused'] == (0 if attempt == 0 else 1)
        for result in receipt.results:
            original = result.observation.original
            assert original.origin == 'espelho' and original.fallback_reason
            assert acq.storage.read(result.observation.object_key) == mirror.files[original.filename]
    assert official.calls['download'] == 2
    assert mirror.calls['download'] == 2
    assert mirror.calls['metadata'] == 4


def test_auto_fallback_incomplete_mirror_preserves_current_and_official_history(tmp_path):
    official = Remote('oficial', {'Xa.dbc': b'old-a', 'Xb.dbc': b'old-b'})
    mirror = QuotedMirror('espelho', {'Xa.dbc': b'new-a'}, modified='20261223000000')
    items = [AcquisitionItem(key=name, name=name, url=official.url(name)) for name in official.files]
    sources = AcquisitionSources(official, mirror, mode='auto', cooldown=0)
    acq = engine(tmp_path, sources)
    assert acq.acquire('r', items).complete
    pinned = acq.replay('r')

    official.files['Xa.dbc'] = b'new-a'
    official.modified = mirror.modified
    official.failures['metadata', 'Xb.dbc'] = SourceConnectionError('offline')
    receipt = acq.acquire('r', items)
    assert not receipt.complete and acq.replay('r') == pinned
    original = receipt.results[0].observation.original
    assert original.origin == 'espelho' and original.confirmation_valid
    assert receipt.results[1].state == 'unavailable'


def test_auto_does_not_restart_collection_for_non_connection_failure(tmp_path):
    official = Remote('oficial', {'Xa.dbc': b'official-a', 'Xb.dbc': b'official-b'})
    mirror = QuotedMirror('espelho', official.files.copy())
    official.failures['metadata', 'Xb.dbc'] = SourceUnavailableError('missing')
    items = [AcquisitionItem(key=name, name=name, url=official.url(name)) for name in official.files]
    acq = engine(tmp_path, AcquisitionSources(official, mirror, mode='auto', cooldown=0))

    receipt = acq.acquire('r', items)
    assert not receipt.complete and not mirror.calls
    assert receipt.results[0].observation.original.origin == 'oficial'
    assert receipt.results[1].state == 'unavailable'


@pytest.mark.parametrize('terminal', [SourceIntegrityError('invalid'), SourceUnavailableError('missing')])
def test_terminal_official_error_prevents_later_connection_fallback(tmp_path, terminal):
    official = Remote('oficial', {'Xa.dbc': b'official-a', 'Xb.dbc': b'official-b', 'Xc.dbc': b'official-c'})
    mirror = QuotedMirror('espelho', official.files.copy())
    items = [AcquisitionItem(key=name, name=name, url=official.url(name)) for name in official.files]
    acq = engine(tmp_path, AcquisitionSources(official, mirror, mode='auto', cooldown=0))
    assert acq.acquire('r', items).complete
    before = acq.replay('r')
    official.failures['metadata', 'Xa.dbc'] = terminal
    official.failures['metadata', 'Xb.dbc'] = SourceConnectionError('offline')
    receipt = acq.acquire('r', items)
    assert not receipt.complete and not mirror.calls
    assert receipt.results[0].error == (
        'integrity' if isinstance(terminal, SourceIntegrityError) else 'source-unavailable'
    )
    assert receipt.results[1].error == 'connection'
    assert receipt.results[2].observation.original.origin == 'oficial'
    assert receipt.metrics['calls'] == 3 and receipt.metrics['transferred_bytes'] == len(b'official-c')
    assert receipt.metrics['observed'] == 1 and receipt.metrics['discarded_objects_created'] == 0
    assert receipt.metrics['zero_transfer_reuses'] == 0
    assert acq.replay('r') == before
    checkpoint, _ = acq._read_receipt('r', 'checkpoint')
    assert checkpoint == receipt


def test_official_history_protects_cold_workdir_and_survives_newer_mirror(tmp_path):
    official = Remote('oficial', {'X.dbc': b'newer'}, modified='20261230000000')
    mirror = QuotedMirror('espelho', {'X.dbc': b'older'}, modified='20261229000000')
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    first = _datasus_engine(tmp_path, 'work1', official, mirror, 'oficial')
    assert first.acquire('r', [item]).complete
    pinned = first.replay('r')
    assert pinned.receipt.results[0].observation.original.confirmation_valid
    cold = _datasus_engine(tmp_path, 'work2', official, mirror, 'espelho')
    rejected = cold.acquire('r', [item])
    assert not rejected.complete and not mirror.calls['download']
    assert cold.replay('r') == pinned
    # Uma edição do espelho mais nova pode ser observada, mas não apaga a base oficial.
    mirror.modified = '20261231000000'
    mirror.files['X.dbc'] = b'latest'
    revised = cold.acquire('r', [item])
    assert revised.complete and not revised.results[0].observation.original.confirmation_valid
    revised_pin = cold.replay('r')
    mirror.modified = '20261229000000'
    mirror.files['X.dbc'] = b'older'
    next_cold = _datasus_engine(tmp_path, 'work3', official, mirror, 'espelho')
    assert not next_cold.acquire('r', [item]).complete
    assert mirror.calls['download'] == 1
    assert next_cold.replay('r') == revised_pin


def test_cold_workdir_rebuilds_legacy_history_and_confirms_same_official_edition(tmp_path):
    official = Remote('oficial', {'X.dbc': b'first'}, modified='20261230000000')
    mirror = QuotedMirror('espelho', {'X.dbc': b'first'}, modified=official.modified)
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    first = _datasus_engine(tmp_path, 'work1', official, mirror, 'oficial')
    assert first.acquire('r', [item]).complete
    cold = _datasus_engine(tmp_path, 'work2', official, mirror, 'espelho')
    confirmed = cold.acquire('r', [item])
    assert confirmed.complete and confirmed.results[0].observation.original.confirmation_valid
    mirror.modified = '20261231000000'
    mirror.files['X.dbc'] = b'later'
    assert cold.acquire('r', [item]).complete
    # Simula a persistência dos recibos anteriores à introdução do índice oficial.
    (tmp_path / 'objects/datasus/observations/r/official.json').unlink()
    mirror.modified = '20261229000000'
    mirror.files['X.dbc'] = b'older'
    next_cold = _datasus_engine(tmp_path, 'work3', official, mirror, 'espelho')
    assert not next_cold.acquire('r', [item]).complete
    assert next_cold.replay('r').receipt.results[0].observation.original.sha256 == sha256_bytes(b'later')


@pytest.mark.parametrize('mirror_type', [WeakMirror, NoEtagMirror])
def test_unstable_mirror_etag_forces_complete_transfer_with_frozen_clock(tmp_path, mirror_type):
    now = datetime(2026, 12, 30, tzinfo=UTC)
    official = Remote('oficial', {'X.dbc': b'first'})
    mirror = mirror_type('espelho', {'X.dbc': b'first'})
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    acq = _datasus_engine(tmp_path, 'work', official, mirror, 'espelho', now=lambda: now)
    first = acq.acquire('r', [item])
    assert first.complete and first.metrics['transferred_bytes'] == 5
    mirror.files['X.dbc'] = b'later'
    second = acq.acquire('r', [item])
    assert second.complete and second.results[0].state == 'version_changed'
    assert second.metrics['transferred_bytes'] == 5 and mirror.calls['download'] == 2
    assert acq.replay('r').receipt.results[0].observation.original.sha256 == sha256_bytes(b'later')
    if mirror_type is WeakMirror:
        # O contrato preexistente do FileCache não muda sem require_current.
        cache = FileCache(tmp_path / 'legacy', AcquisitionSources(official, mirror, mode='espelho'), now=lambda: now)
        _, previous = cache.acquire('X.dbc')
        mirror.files['X.dbc'] = b'first'
        _, reused = cache.acquire('X.dbc')
        assert previous.sha256 == reused.sha256 == sha256_bytes(b'later')


def test_strong_mirror_reuse_metrics_do_not_depend_on_clock(tmp_path):
    now = datetime(2026, 12, 30, tzinfo=UTC)
    official = Remote('oficial', {'X.dbc': b'first'})
    mirror = QuotedMirror('espelho', {'X.dbc': b'first'})
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    acq = _datasus_engine(tmp_path, 'work', official, mirror, 'espelho', now=lambda: now)
    first = acq.acquire('r', [item])
    second = acq.acquire('r', [item])
    assert first.complete and second.complete and mirror.calls['download'] == 1
    assert first.metrics['transferred_bytes'] == 5 and second.metrics['transferred_bytes'] == 0
    assert second.metrics['zero_transfer_reuses'] == 1


def test_official_index_preserves_observation_when_checkpoint_publication_fails(tmp_path):
    class FailingCheckpoint(LocalStorage):
        fail = True

        def replace(self, key, content):
            if self.fail and key.endswith('/checkpoint.json'):
                raise StorageError('checkpoint unavailable')
            return super().replace(key, content)

    official = Remote('oficial', {'X.dbc': b'newer'}, modified='20261230000000')
    mirror = QuotedMirror('espelho', {'X.dbc': b'older'}, modified='20261229000000')
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    storage = FailingCheckpoint(tmp_path / 'objects')
    first = IncrementalAcquirer(
        storage, tmp_path / 'work1', 'datasus', AcquisitionSources(official, mirror, mode='oficial')
    )
    with pytest.raises(StorageError):
        first.acquire('r', [item])
    with pytest.raises(SourceUnavailableError):
        first.replay('r')
    storage.fail = False
    cold = IncrementalAcquirer(
        storage, tmp_path / 'work2', 'datasus', AcquisitionSources(official, mirror, mode='espelho')
    )
    assert not cold.acquire('r', [item]).complete
    assert mirror.calls['download'] == 0
    with pytest.raises(SourceUnavailableError):
        cold.replay('r')


@pytest.mark.parametrize('seeded', [False, True])
def test_official_index_replace_failure_recovers_pending_receipt_with_cold_workdir(tmp_path, seeded):
    class FailingIndex(LocalStorage):
        fail = False

        def replace(self, key, content):
            if self.fail and key.endswith('/official.json') and json.loads(content)['items']:
                raise StorageError('official index unavailable')
            return super().replace(key, content)

    now = datetime(2026, 12, 30, tzinfo=UTC)
    official = Remote('oficial', {'X.dbc': b'first'}, modified='20261228000000')
    mirror = QuotedMirror('espelho', {'X.dbc': b'older'}, modified='20261229000000')
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    storage = FailingIndex(tmp_path / 'objects')
    first = IncrementalAcquirer(
        storage,
        tmp_path / 'work1',
        'datasus',
        AcquisitionSources(official, mirror, mode='oficial'),
        now=lambda: now,
    )
    if seeded:
        assert first.acquire('r', [item]).complete
        before = first.replay('r')
    official.modified = '20261230000000'
    official.files['X.dbc'] = b'newer'
    storage.fail = True
    with pytest.raises(StorageError, match='official index unavailable'):
        first.acquire('r', [item])
    base = 'datasus/observations/r'
    pending = json.loads(storage.read(f'{base}/official-pending.json'))
    identity, digest = next(iter(pending.items()))
    assert storage.stat(f'{base}/receipts/{digest}.json') is not None
    index = json.loads(storage.read(f'{base}/official.json'))['items']
    assert bool(index) == seeded and index.get(identity) != digest
    storage.fail = False
    cold = IncrementalAcquirer(
        storage,
        tmp_path / 'work2',
        'datasus',
        AcquisitionSources(official, mirror, mode='espelho'),
        now=lambda: now,
    )
    assert not cold.acquire('r', [item]).complete
    assert mirror.calls['download'] == 0
    assert json.loads(storage.read(f'{base}/official.json'))['items'][identity] == digest
    assert json.loads(storage.read(f'{base}/official-pending.json')) is None
    if seeded:
        assert cold.replay('r') == before
    else:
        with pytest.raises(SourceUnavailableError):
            cold.replay('r')


@pytest.mark.parametrize('legacy', [False, True])
def test_reconstruct_official_history_uses_valid_mdtm_when_clock_is_frozen(tmp_path, legacy):
    now = datetime(2026, 12, 30, tzinfo=UTC)
    official = Remote('oficial', {'X.dbc': b'first'}, modified='20261228000000')
    mirror = QuotedMirror('espelho', {'X.dbc': b'older'}, modified='20261229000000')
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    first = _datasus_engine(tmp_path, 'work1', official, mirror, 'oficial', now=lambda: now)
    assert first.acquire('r', [item]).complete
    index = tmp_path / 'objects/datasus/observations/r/official.json'
    older_index = json.loads(index.read_text())['items']
    official.modified = '20261230000000'
    official.files['X.dbc'] = b'newer'
    assert first.acquire('r', [item]).complete
    before = first.replay('r')
    newer_index = json.loads(index.read_text())['items']
    if legacy:
        index.write_text(json.dumps(older_index))
    else:
        index.unlink()
    cold = _datasus_engine(tmp_path, 'work2', official, mirror, 'espelho', now=lambda: now)
    assert not cold.acquire('r', [item]).complete and not mirror.calls['download']
    # O recibo reconstruído pertence à edição mais nova (determinada pelo MDTM).
    assert json.loads(index.read_text())['items'] == newer_index
    assert cold.replay('r') == before


def test_reconstruct_refuses_distinct_official_bytes_with_ambiguous_order(tmp_path):
    now = datetime(2026, 12, 30, tzinfo=UTC)
    official = Remote('oficial', {'X.dbc': b'first'}, modified='20261230000000')
    mirror = QuotedMirror('espelho', {'X.dbc': b'first'}, modified=official.modified)
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    first = _datasus_engine(tmp_path, 'work1', official, mirror, 'oficial', now=lambda: now)
    assert first.acquire('r', [item]).complete
    official.files['X.dbc'] = b'later'
    assert first.acquire('r', [item]).complete
    before = first.replay('r')
    (tmp_path / 'objects/datasus/observations/r/official.json').unlink()
    cold = _datasus_engine(tmp_path, 'work2', official, mirror, 'espelho', now=lambda: now)
    with pytest.raises(SourceIntegrityError, match='ordem ambígua'):
        cold.acquire('r', [item])
    assert not mirror.calls and cold.replay('r') == before


def test_pending_marker_recovers_causal_order_even_when_index_is_absent(tmp_path):
    class FailingIndex(LocalStorage):
        fail = False

        def replace(self, key, content):
            if self.fail and key.endswith('/official.json'):
                raise StorageError('official index unavailable')
            return super().replace(key, content)

    now = datetime(2026, 12, 30, tzinfo=UTC)
    official = Remote('oficial', {'X.dbc': b'first'}, modified='20261230000000')
    mirror = QuotedMirror('espelho', {'X.dbc': b'later'}, modified=official.modified)
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    storage = FailingIndex(tmp_path / 'objects')
    first = IncrementalAcquirer(
        storage,
        tmp_path / 'work1',
        'datasus',
        AcquisitionSources(official, mirror, mode='oficial'),
        now=lambda: now,
    )
    assert first.acquire('r', [item]).complete
    official.files['X.dbc'] = b'later'
    storage.fail = True
    with pytest.raises(StorageError):
        first.acquire('r', [item])
    (tmp_path / 'objects/datasus/observations/r/official.json').unlink()
    storage.fail = False
    cold = IncrementalAcquirer(
        storage,
        tmp_path / 'work2',
        'datasus',
        AcquisitionSources(official, mirror, mode='espelho'),
        now=lambda: now,
    )
    receipt = cold.acquire('r', [item])
    assert receipt.complete and receipt.results[0].observation.original.confirmation_valid
    assert receipt.results[0].observation.original.sha256 == sha256_bytes(b'later')


@pytest.mark.parametrize('failure', ['receipt', 'clear'])
def test_pending_official_transaction_is_recoverable_at_other_publication_steps(tmp_path, failure):
    class FailingStep(LocalStorage):
        fail = True

        def create(self, key, content):
            if self.fail and failure == 'receipt' and '/receipts/' in key:
                raise StorageError('receipt unavailable')
            return super().create(key, content)

        def replace(self, key, content):
            if (
                self.fail
                and failure == 'clear'
                and key.endswith('/official-pending.json')
                and json.loads(content) is None
            ):
                raise StorageError('pending clear unavailable')
            return super().replace(key, content)

    official = Remote('oficial', {'X.dbc': b'newer'}, modified='20261230000000')
    mirror = QuotedMirror('espelho', {'X.dbc': b'older'}, modified='20261229000000')
    item = AcquisitionItem(key='file', name='X.dbc', url=official.url('X.dbc'))
    storage = FailingStep(tmp_path / 'objects')
    first = IncrementalAcquirer(
        storage, tmp_path / 'work1', 'datasus', AcquisitionSources(official, mirror, mode='oficial')
    )
    with pytest.raises(StorageError):
        first.acquire('r', [item])
    base = 'datasus/observations/r'
    assert json.loads(storage.read(f'{base}/official-pending.json')) is not None
    storage.fail = False
    cold = IncrementalAcquirer(
        storage,
        tmp_path / 'work2',
        'datasus',
        AcquisitionSources(official, mirror, mode='oficial' if failure == 'receipt' else 'espelho'),
    )
    receipt = cold.acquire('r', [item])
    if failure == 'receipt':
        assert receipt.complete and receipt.results[0].observation.original.confirmation_valid
    else:
        assert not receipt.complete and not mirror.calls['download']
    assert json.loads(storage.read(f'{base}/official-pending.json')) is None
