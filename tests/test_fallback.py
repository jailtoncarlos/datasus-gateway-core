"""Lotes sintéticos: origem, transação e portão de publicação."""

import fnmatch
import hashlib
from collections import Counter
from datetime import UTC, datetime

import pytest

from datasus_gateway_core.errors import (
    GatewayError,
    SourceConnectionError,
    SourceIntegrityError,
    SourceUnavailableError,
)
from datasus_gateway_core.provenance import Batch, Listing, SourceFile
from datasus_gateway_core.sources import AcquisitionSources, datasus_sources
from datasus_gateway_core.storage import FileCache
from datasus_gateway_core.transport import RemoteValidators, check_name

NOW = datetime(2026, 12, 23, tzinfo=UTC)


def part_of(name):
    if name == 'X.dbc':
        return ''
    if name in {'Xa.dbc', 'Xb.dbc', 'Xc.dbc'}:
        return name[1]
    return None


class Remote:
    def __init__(self, origin, files=None, modified='20261222000000'):
        self.origin = origin
        self.files = files or {'X.dbc': b'synthetic'}
        self.modified = modified
        self.calls = Counter()
        self.failures = {}
        self.before = None

    def _call(self, operation, name):
        self.calls[operation] += 1
        if self.before:
            self.before(operation, name)
        failure = self.failures.get((operation, name)) or self.failures.get(operation)
        if failure:
            raise failure

    def url(self, name):
        return ('ftp://ftp.datasus.gov.br/' if self.origin == 'oficial' else 'https://mirror.test/') + name

    def list_names(self, pattern):
        self._call('list', pattern)
        return sorted(n for n in self.files if fnmatch.fnmatchcase(n, pattern))

    def metadata(self, name):
        check_name(name, None)
        self._call('metadata', name)
        if name not in self.files:
            raise SourceUnavailableError('missing')
        etag = hashlib.md5(self.files[name], usedforsecurity=False).hexdigest() if self.origin == 'espelho' else None
        return RemoteValidators(self.modified, len(self.files[name]), etag=etag)

    def download(self, name, receive):
        self._call('download', name)
        if name not in self.files:
            raise SourceUnavailableError('missing')
        receive(self.files[name])

    def read_range(self, name, start, end):
        return self.files[name][start : end + 1]


@pytest.fixture
def setup(tmp_path):
    official, mirror = Remote('oficial'), Remote('espelho')
    sources = AcquisitionSources(official, mirror)
    return official, mirror, sources, FileCache(tmp_path / 'cache', sources, now=lambda: NOW)


@pytest.mark.parametrize('operation', ['metadata', 'download'])
def test_fallback_only_after_connection_error(setup, operation, caplog):
    official, mirror, _, cache = setup
    official.failures[operation] = SourceConnectionError('offline')
    path, source = cache.acquire('X.dbc')
    assert path.read_bytes() == b'synthetic'
    assert official.calls[operation] == 1 and mirror.calls['download'] == 1
    assert source.origin == 'espelho' and not source.confirmed
    assert source.fallback_reason
    assert source.url == mirror.url('X.dbc')
    assert source.official_url == official.url('X.dbc')
    assert source.validators.modified == '20261222000000'
    assert 'não confirmados' in caplog.text


@pytest.mark.parametrize(
    'failure',
    [
        SourceUnavailableError('missing'),
        GatewayError('directory'),
        ValueError('name'),
        SourceIntegrityError('limit'),
        PermissionError('local'),
    ],
)
@pytest.mark.parametrize('operation', ['metadata', 'download'])
def test_non_connection_failure_never_selects_mirror(setup, operation, failure):
    official, mirror, _, cache = setup
    official.failures[operation] = failure
    with pytest.raises(type(failure)):
        cache.acquire('X.dbc')
    assert not mirror.calls


def test_absent_from_official_listing_does_not_use_mirror(setup):
    official, mirror, _, cache = setup
    official.files = {}
    with pytest.raises(SourceUnavailableError):
        cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert not mirror.calls


def test_invalid_filename_and_ceiling_do_not_use_mirror(setup):
    official, mirror, _, cache = setup
    with pytest.raises(ValueError):
        cache.acquire('../X.dbc')
    cache.max_bytes = 1
    with pytest.raises(SourceIntegrityError):
        cache.acquire('X.dbc')
    assert not mirror.calls
    assert not official.calls['download']


def test_cooldown_shares_failure_then_retries_official(setup):
    official, mirror, sources, cache = setup
    clock = [100.0]
    sources.monotonic = lambda: clock[0]
    sources.cooldown = 10
    official.failures['metadata'] = SourceConnectionError('offline')
    cache.acquire('X.dbc')
    clock[0] = 109
    cache.acquire('X.dbc')
    assert official.calls['metadata'] == 1
    assert mirror.calls['download'] == 1  # same version even refresh=True
    official.failures.clear()
    clock[0] = 110
    _, source = cache.acquire('X.dbc')
    assert source.origin == 'oficial' and source.confirmed
    assert official.calls['metadata'] == 3


@pytest.mark.parametrize('mode', ['oficial', 'espelho'])
def test_explicit_modes_do_not_change_origin(setup, mode):
    official, mirror, sources, cache = setup
    sources.mode = mode
    if mode == 'oficial':
        official.failures['metadata'] = SourceConnectionError('offline')
        with pytest.raises(SourceConnectionError):
            cache.acquire('X.dbc')
        assert not mirror.calls
    else:
        cache.acquire('X.dbc')
        assert not official.calls


def test_env_mode_and_invalid_values(monkeypatch):
    monkeypatch.setenv('DATASUS_ORIGEM', 'espelho')
    assert AcquisitionSources(Remote('oficial'), Remote('espelho')).mode == 'espelho'
    monkeypatch.setenv('DATASUS_ORIGEM', 'invalid')
    with pytest.raises(ValueError):
        AcquisitionSources(Remote('oficial'), None)


def test_unsupported_source_reports_official_failure_and_no_mirror(setup):
    official, _, sources, cache = setup
    sources.mirror = None
    official.failures['metadata'] = SourceConnectionError('offline')
    with pytest.raises(GatewayError, match='oficial indisponível.*não cobre'):
        cache.acquire('X.dbc')


def test_missing_mirror_reports_both_failures(setup):
    official, mirror, _, cache = setup
    official.failures['metadata'] = SourceConnectionError('offline')
    mirror.files = {}
    with pytest.raises(GatewayError, match='oficial indisponível.*espelho também falhou'):
        cache.acquire('X.dbc')


def test_falling_mid_batch_restarts_listing_and_all_parts_without_publishing_partial(setup):
    official, mirror, _, cache = setup
    official.files = {'Xa.dbc': b'official-a', 'Xb.dbc': b'official-b'}
    mirror.files = {'Xa.dbc': b'mirror-a', 'Xb.dbc': b'mirror-b'}
    official.failures[('download', 'Xb.dbc')] = SourceConnectionError('interrupted')
    observed = []

    def assert_unpublished(operation, name):
        observed.append((operation, name))
        assert not list(cache.root.glob('*/current.json'))
        assert not (cache.root / 'batch.json').exists()

    official.before = mirror.before = assert_unpublished
    batch, paths = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert [p.read_bytes() for p in paths] == [b'mirror-a', b'mirror-b']
    assert all(s.origin == 'espelho' and not s.confirmed for s in batch.files)
    assert batch.listing.authority == 'https://mirror.test/'
    assert mirror.calls['list'] == 1 and mirror.calls['download'] == 2
    assert official.calls['download'] == 2
    assert cache.acquire_batch('batch.json', 'X*.dbc', part_of, refresh=False) == (batch, paths)


@pytest.mark.parametrize(
    'files',
    [
        {'X.dbc': b'one'},
        {'Xa.dbc': b'a', 'Xb.dbc': b'b'},
    ],
)
def test_single_and_split_batches(setup, files):
    official, _, _, cache = setup
    official.files = files
    batch, _ = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert batch.complete and batch.confirmed
    batch.require_confirmed()


def test_single_changes_to_split_without_duplicate_lines(setup):
    official, _, _, cache = setup
    cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    official.files = {'Xa.dbc': b'aa', 'Xb.dbc': b'bb'}
    batch, paths = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert batch.listing.names == ('Xa.dbc', 'Xb.dbc')
    assert b''.join(p.read_bytes() for p in paths) == b'aabb'


@pytest.mark.parametrize(
    'files',
    [
        {'X.dbc': b'one', 'Xa.dbc': b'a', 'Xb.dbc': b'b'},
        {'Xb.dbc': b'b'},
        {'Xa.dbc': b'a', 'Xc.dbc': b'c'},
    ],
)
def test_ambiguous_or_incomplete_batch_never_overwrites_previous_pointers(setup, files):
    official, mirror, _, cache = setup
    original = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    pointer = (cache.root / 'X.dbc/current.json').read_bytes()
    official.files = files
    with pytest.raises(SourceIntegrityError):
        cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert (cache.root / 'X.dbc/current.json').read_bytes() == pointer
    assert cache.acquire_batch('batch.json', 'X*.dbc', part_of, refresh=False) == original
    assert not mirror.calls


def test_mirror_never_replaces_newer_official_even_when_size_same(setup, caplog):
    official, mirror, _, cache = setup
    original = cache.acquire('X.dbc')
    official.failures['metadata'] = SourceConnectionError('offline')
    mirror.modified = '20261221000000'
    mirror.files['X.dbc'] = b'different'
    assert cache.acquire('X.dbc') == original
    assert not mirror.calls['download']
    assert 'preservada cópia oficial' in caplog.text


def test_older_mirror_preserves_entire_official_batch_without_mixing(setup):
    official, mirror, _, cache = setup
    official.files = {'Xa.dbc': b'official-a', 'Xb.dbc': b'official-b'}
    original = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    official.failures['list'] = SourceConnectionError('offline')
    mirror.files = {'Xa.dbc': b'mirror-a', 'Xb.dbc': b'mirror-b'}
    mirror.modified = '20261221000000'
    assert cache.acquire_batch('batch.json', 'X*.dbc', part_of) == original


def test_missing_source_date_never_uses_last_modified_to_confirm(setup):
    official, mirror, _, cache = setup
    cache.acquire('X.dbc')
    official.failures['metadata'] = SourceConnectionError('offline')
    mirror.modified = None
    _, source = cache.acquire('X.dbc')
    assert source.origin == 'espelho' and not source.confirmed


def test_exact_latest_official_record_can_confirm_immediately(setup):
    official, _, _, cache = setup
    cache.acquire('X.dbc')
    official.failures['metadata'] = SourceConnectionError('offline')
    _, source = cache.acquire('X.dbc')
    assert source.origin == 'espelho' and source.confirmed


def test_old_official_hash_does_not_confirm_mirror(setup):
    official, mirror, _, cache = setup
    cache.acquire('X.dbc')
    official.files['X.dbc'] = b'new bytes'
    cache.acquire('X.dbc')
    official.failures['metadata'] = SourceConnectionError('offline')
    _, source = cache.acquire('X.dbc')
    assert source.sha256 == hashlib.sha256(mirror.files['X.dbc']).hexdigest()
    assert not source.confirmed


def test_mirror_version_cached_but_official_refresh_always_downloads(setup):
    official, mirror, sources, cache = setup
    sources.mode = 'espelho'
    first = cache.acquire('X.dbc')
    assert cache.acquire('X.dbc') == first
    assert mirror.calls['download'] == 1
    sources.mode = 'oficial'
    cache.acquire('X.dbc')
    cache.acquire('X.dbc')
    assert official.calls['download'] == 2
    sources.mode = 'espelho'
    cache.acquire('X.dbc')
    assert mirror.calls['download'] == 1


def test_confirm_checks_hash_date_size_and_writes_result(setup):
    official, _, sources, cache = setup
    sources.mode = 'espelho'
    batch, _ = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert not batch.confirmed
    confirmed = cache.confirm_batch('batch.json', part_of)
    assert confirmed.confirmed
    confirmed.require_confirmed()
    assert confirmed.files[0].origin == 'espelho'
    assert cache.acquire_batch('batch.json', 'X*.dbc', part_of, refresh=False)[0] == confirmed
    assert official.calls['download'] == 1


@pytest.mark.parametrize('change', ['hash_same_size', 'date', 'size'])
def test_confirmation_refuses_stale_or_different_edition(setup, change):
    official, _, sources, cache = setup
    sources.mode = 'espelho'
    cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    if change == 'hash_same_size':
        official.files['X.dbc'] = b'different'
    elif change == 'date':
        official.modified = '20261223000000'
    else:
        official.files['X.dbc'] = b'short'
    result = cache.confirm_batch('batch.json', part_of)
    assert not result.confirmed
    assert 'Divergência' in result.files[0].confirmation_reason
    with pytest.raises(SourceIntegrityError):
        result.require_confirmed()


def test_gold_publisher_refuses_unconfirmed_before_writing(setup, tmp_path):
    _, _, sources, cache = setup
    sources.mode = 'espelho'
    batch, _ = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    target = tmp_path / 'gold.json'

    def publish(value):
        value.require_confirmed()
        target.write_text('{}')

    with pytest.raises(SourceIntegrityError, match='Gold recusada'):
        publish(batch)
    assert not target.exists()


def test_legacy_provenance_readable_but_unknown_confirmation_is_not_gold():
    source = SourceFile.from_json(
        {'filename': 'X.dbc', 'url': 'ftp://test/X.dbc', 'sha256': 'a' * 64, 'downloaded_at': str(NOW), 'byte_size': 1}
    )
    assert source.origin is None and not source.confirmed
    batch = Batch(Listing('ftp://test/', NOW, ('X.dbc',), '*'), (source,))
    with pytest.raises(SourceIntegrityError):
        batch.require_confirmed()


@pytest.mark.parametrize('directory', ['/public/sistemas/tup/downloads', '/dissemin/publicos/SISCAN/SISCAN', '/cnes'])
def test_factory_does_not_invent_unsupported_mappings(directory):
    assert datasus_sources('ftp.datasus.gov.br', directory).mirror is None


@pytest.mark.parametrize(
    'directory',
    [
        '/dissemin/publicos/SIHSUS/200801_/Dados',
        '/dissemin/publicos/SIM/CID10/DORES',
        '/dissemin/publicos/SIM/PRELIM/DORES',
    ],
)
def test_factory_keeps_exact_directory_separation(directory):
    sources = datasus_sources('ftp.datasus.gov.br', directory)
    assert sources.mirror.url('X.dbc').endswith(directory.removeprefix('/dissemin/publicos') + '/X.dbc')
    assert sources.official.directory == directory


def test_local_transport_is_not_implicitly_confirmed_official(tmp_path):
    from datasus_gateway_core import LocalTransport

    remote = tmp_path / 'local'
    remote.mkdir()
    (remote / 'X.dbc').write_bytes(b'synthetic')
    cache = FileCache(tmp_path / 'cache', LocalTransport(remote))
    batch, _ = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert not batch.confirmed
    with pytest.raises(SourceIntegrityError):
        batch.require_confirmed()


def test_mirror_cache_cannot_keep_confirmation_from_older_official_edition(setup):
    official, _, sources, cache = setup
    cache.acquire('X.dbc')
    sources.mode = 'espelho'
    assert cache.acquire('X.dbc')[1].confirmed
    sources.mode = 'oficial'
    official.files['X.dbc'] = b'different'
    cache.acquire('X.dbc')
    sources.mode = 'espelho'
    assert not cache.acquire('X.dbc')[1].confirmed


def test_official_goes_down_mid_batch_without_complete_previous_manifest_refuses_older_mirror(setup):
    official, mirror, _, cache = setup
    cache.acquire('X.dbc')
    official.failures['list'] = SourceConnectionError('offline')
    mirror.modified = '20261221000000'
    with pytest.raises(GatewayError):
        cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert not (cache.root / 'batch.json').exists()


def test_duplicate_or_incomplete_unconfirmed_batch_cannot_publish():
    source = SourceFile('X.dbc', 'ftp://ftp.datasus.gov.br/X.dbc', 'a' * 64, NOW, 1, origin='oficial', confirmed=True)
    listing = Listing('ftp://ftp.datasus.gov.br/', NOW, ('X.dbc', 'Xa.dbc'), '*')
    with pytest.raises(SourceIntegrityError):
        Batch(listing, (source,)).require_confirmed()


def test_different_official_confirmation_keeps_registry_object_readable(setup):
    official, _, sources, cache = setup
    sources.mode = 'espelho'
    cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    official.files['X.dbc'] = b'new official bytes'
    assert not cache.confirm_batch('batch.json', part_of).confirmed
    sources.mode = 'oficial'
    path, source = cache.acquire('X.dbc')
    assert source.confirmed and path.read_bytes() == b'new official bytes'


def test_failed_reconfirmation_revokes_previous_batch_confirmation(setup):
    official, _, sources, cache = setup
    sources.mode = 'oficial'
    cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    official.failures['metadata'] = SourceConnectionError('offline')
    with pytest.raises(SourceConnectionError):
        cache.confirm_batch('batch.json', part_of)
    batch, _ = cache.acquire_batch('batch.json', 'X*.dbc', part_of, refresh=False)
    assert not batch.confirmed
    with pytest.raises(SourceIntegrityError):
        batch.require_confirmed()


def test_official_change_during_confirmation_cannot_confirm_mirror_later(setup):
    official, mirror, sources, cache = setup
    sources.mode = 'espelho'
    cache.acquire_batch('batch.json', 'X*.dbc', part_of)

    def change(operation, name):
        if operation == 'metadata' and official.calls['metadata'] == 3:
            official.modified = '20261223000000'

    official.before = change
    assert not cache.confirm_batch('batch.json', part_of).confirmed
    # Retorna ao horário anterior só no espelho, sem inventar nova observação oficial.
    assert mirror.modified == '20261222000000'
    assert not cache.acquire('X.dbc')[1].confirmed


def test_official_change_during_acquisition_never_publishes_pointer(setup):
    official, mirror, _, cache = setup

    def change(operation, name):
        if operation == 'metadata' and official.calls['metadata'] == 2:
            official.modified = '20261223000000'

    official.before = change
    with pytest.raises(SourceIntegrityError, match='edição oficial mudou'):
        cache.acquire('X.dbc')
    assert not (cache.root / 'X.dbc/current.json').exists()
    assert not mirror.calls


def test_cached_mirror_version_honors_minimum_bytes(setup):
    _, mirror, sources, cache = setup
    sources.mode = 'espelho'
    cache.acquire('X.dbc')
    with pytest.raises(SourceIntegrityError, match='mínimo'):
        cache.acquire('X.dbc', min_bytes=100)
    assert mirror.calls['download'] == 1


def test_failed_newer_official_download_cannot_reconfirm_old_mirror(setup):
    official, _, sources, cache = setup
    cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    sources.mode = 'espelho'
    assert cache.acquire_batch('batch.json', 'X*.dbc', part_of)[0].confirmed
    official.modified = '20261223000000'
    official.files['X.dbc'] = b'new'
    official.failures['download'] = SourceConnectionError('offline')
    with pytest.raises(SourceConnectionError):
        cache.confirm_batch('batch.json', part_of)
    assert not cache.acquire_batch('batch.json', 'X*.dbc', part_of)[0].confirmed


@pytest.mark.parametrize('legacy', [False, True])
def test_local_cached_batch_flag_alone_never_authorizes_gold(tmp_path, legacy):
    import json

    from datasus_gateway_core import LocalTransport

    remote = tmp_path / 'local'
    remote.mkdir()
    (remote / 'X.dbc').write_bytes(b'synthetic')
    cache = FileCache(tmp_path / 'cache', LocalTransport(remote), now=lambda: NOW)
    _, original_paths = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    pointer = cache.root / 'batch.json'
    records = json.loads(pointer.read_text())
    if legacy:
        records[0]['source'] = {
            key: value
            for key, value in records[0]['source'].items()
            if key in {'filename', 'url', 'sha256', 'downloaded_at', 'byte_size'}
        }
    records[0]['source']['confirmed'] = True
    pointer.write_text(json.dumps(records))
    replay, paths = cache.acquire_batch('batch.json', 'X*.dbc', part_of, refresh=False)
    assert paths == original_paths and paths[0].read_bytes() == b'synthetic'
    assert not replay.files[0].confirmed
    with pytest.raises(SourceIntegrityError):
        replay.require_confirmed()


def test_legacy_mirror_confirmation_requires_fresh_official_comparison(setup):
    import json

    official, _, sources, cache = setup
    sources.mode = 'espelho'
    cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    confirmed = cache.confirm_batch('batch.json', part_of)
    assert confirmed.confirmed and confirmed.files[0].confirmation_basis
    pointer = cache.root / 'batch.json'
    records = json.loads(pointer.read_text())
    del records[0]['source']['confirmation_basis']
    pointer.write_text(json.dumps(records))
    replay, _ = cache.acquire_batch('batch.json', 'X*.dbc', part_of, refresh=False)
    assert not replay.confirmed
    with pytest.raises(SourceIntegrityError):
        replay.require_confirmed()
    renewed = cache.confirm_batch('batch.json', part_of)
    renewed.require_confirmed()
    assert official.calls['download'] == 2
    assert renewed.files[0].origin == 'espelho'
    assert renewed.files[0].confirmation_basis.sha256 == renewed.files[0].sha256


def test_failed_reconfirmation_revokes_previously_valid_basis(setup):
    official, _, sources, cache = setup
    sources.mode = 'espelho'
    cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    cache.confirm_batch('batch.json', part_of).require_confirmed()
    official.failures['download'] = SourceConnectionError('offline')
    with pytest.raises(SourceConnectionError):
        cache.confirm_batch('batch.json', part_of)
    replay, _ = cache.acquire_batch('batch.json', 'X*.dbc', part_of, refresh=False)
    assert not replay.confirmed
    with pytest.raises(SourceIntegrityError):
        replay.require_confirmed()


class LocatedRemote(Remote):
    def __init__(self, origin, base, **kwargs):
        super().__init__(origin, **kwargs)
        self.base = base

    def url(self, name):
        return self.base + name


@pytest.mark.parametrize('base', ['ftp://ftp2.datasus.gov.br/', 'ftp://ftp.datasus.gov.br/other/'])
@pytest.mark.parametrize('cached_version', [False, True])
def test_other_official_identity_never_confirms_or_preserves_old_mirror(tmp_path, base, cached_version):
    import json

    a = Remote('oficial')
    mirror = Remote('espelho')
    first = FileCache(tmp_path, AcquisitionSources(a, mirror), now=lambda: NOW)
    original_path, original = first.acquire('X.dbc')
    first.sources.mode = 'espelho'
    if cached_version:
        assert first.acquire('X.dbc')[1].confirmed
    b = LocatedRemote('oficial', base, files={'X.dbc': b'different'}, modified='20261221000000')
    second = FileCache(tmp_path, AcquisitionSources(b, mirror, mode='espelho'), now=lambda: NOW)
    _, result = second.acquire('X.dbc')
    assert result.origin == 'espelho' and not result.confirmed
    assert result.official_url == b.url('X.dbc') and result.confirmation_basis is None
    assert mirror.calls['download'] == (2 if cached_version else 1)
    assert original_path.read_bytes() == b'synthetic'
    receipts = [json.loads(path.read_text()) for path in (tmp_path / 'X.dbc').glob('receipt-*.json')]
    assert original.to_json() in receipts
    assert not b.calls


@pytest.mark.parametrize('base', ['ftp://ftp2.datasus.gov.br/', 'ftp://ftp.datasus.gov.br/other/'])
@pytest.mark.parametrize('origin', ['oficial', 'espelho'])
def test_foreign_offline_and_confirmation_reuse_is_refused(tmp_path, base, origin):
    a, mirror = Remote('oficial'), Remote('espelho')
    first = FileCache(tmp_path, AcquisitionSources(a, mirror), now=lambda: NOW)
    first.acquire_batch('batch.json', 'X*.dbc', part_of)
    if origin == 'espelho':
        first.sources.mode = 'espelho'
        first.acquire_batch('batch.json', 'X*.dbc', part_of)[0].require_confirmed()
    manifest = (tmp_path / 'batch.json').read_bytes()
    b = LocatedRemote('oficial', base, files={'X.dbc': b'different'})
    second = FileCache(tmp_path, AcquisitionSources(b, mirror, mode='espelho'), now=lambda: NOW)
    for operation in [
        lambda: second.cached('X.dbc'),
        lambda: second.acquire('X.dbc', refresh=False),
        lambda: second.acquire_batch('batch.json', 'X*.dbc', part_of, refresh=False),
        lambda: second.confirm_batch('batch.json', part_of),
    ]:
        with pytest.raises(SourceIntegrityError):
            operation()
    assert (tmp_path / 'batch.json').read_bytes() == manifest
    assert not b.calls


def test_batch_parts_are_reacquired_from_configured_mirror_without_foreign_newness(tmp_path):
    a = Remote('oficial', files={'Xa.dbc': b'part-a', 'Xb.dbc': b'part-b'}, modified='20261224000000')
    mirror = Remote('espelho', files={'Xa.dbc': b'part-a', 'Xb.dbc': b'part-b'})
    first = FileCache(tmp_path, AcquisitionSources(a, mirror), now=lambda: NOW)
    first.acquire_batch('batch.json', 'X*.dbc', part_of)
    first.sources.mode = 'espelho'
    # Build valid A mirror receipts without triggering its newer-date preservation.
    mirror.modified = a.modified
    first.acquire_batch('batch.json', 'X*.dbc', part_of)
    b = LocatedRemote('oficial', 'ftp://ftp2.datasus.gov.br/', files={'Xa.dbc': b'othera', 'Xb.dbc': b'otherb'})
    mirror.modified = '20261222000000'
    second = FileCache(tmp_path, AcquisitionSources(b, mirror, mode='espelho'), now=lambda: NOW)
    batch, _ = second.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert batch.complete and not batch.confirmed
    assert all(source.origin == 'espelho' and source.official_url == b.url(source.filename) for source in batch.files)
    assert all(source.confirmation_basis is None for source in batch.files)
    assert mirror.calls['download'] == 4


def test_changed_mirror_url_never_reuses_other_endpoint_version(tmp_path):
    official, mirror = Remote('oficial'), Remote('espelho')
    first = FileCache(tmp_path, AcquisitionSources(official, mirror), now=lambda: NOW)
    first.acquire('X.dbc')
    first.sources.mode = 'espelho'
    first.acquire('X.dbc')
    other = LocatedRemote('espelho', 'https://other.test/other/')
    second = FileCache(tmp_path, AcquisitionSources(official, other, mode='espelho'), now=lambda: NOW)
    with pytest.raises(SourceIntegrityError):
        second.cached('X.dbc')
    _, source = second.acquire('X.dbc')
    assert source.url == other.url('X.dbc') and source.confirmed
    assert other.calls['download'] == 1


def test_new_official_acquisition_is_required_before_new_origin_can_confirm(tmp_path):
    a, mirror = Remote('oficial'), Remote('espelho')
    first = FileCache(tmp_path, AcquisitionSources(a, mirror), now=lambda: NOW)
    old_path, _ = first.acquire('X.dbc')
    first.sources.mode = 'espelho'
    first.acquire('X.dbc')
    b = LocatedRemote('oficial', 'ftp://ftp2.datasus.gov.br/', files={'X.dbc': b'different'})
    sources = AcquisitionSources(b, mirror, mode='espelho')
    second = FileCache(tmp_path, sources, now=lambda: NOW)
    assert not second.acquire('X.dbc')[1].confirmed
    sources.mode = 'oficial'
    _, official_b = second.acquire('X.dbc')
    assert official_b.confirmed and official_b.url == b.url('X.dbc')
    sources.mode = 'espelho'
    assert not second.acquire('X.dbc')[1].confirmed
    mirror.files['X.dbc'] = b'different'
    path, confirmed_b = second.acquire('X.dbc')
    assert path.read_bytes() == b'different' and confirmed_b.confirmed
    assert confirmed_b.confirmation_basis.official_url == b.url('X.dbc')
    assert confirmed_b.confirmation_basis.sha256 == official_b.sha256
    assert old_path.read_bytes() == b'synthetic'
