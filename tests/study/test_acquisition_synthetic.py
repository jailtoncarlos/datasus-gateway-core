"""Provas locais dos contratos E08/E10/E11/E12; não homologam fontes reais."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from datasus_gateway_core.errors import GatewayError
from datasus_gateway_core.storage import FileCache, extraction_lock
from datasus_gateway_core.transport import LocalTransport


class CountingTransport(LocalTransport):
    calls = 0
    interrupted = False

    def download(self, name, receive):
        self.calls += 1
        if self.interrupted:
            receive(b'partial')
            raise TimeoutError('interrupção sintética')
        super().download(name, receive)


def test_e08_e11_same_size_new_edition_and_offline(tmp_path):
    remote = tmp_path / 'source'
    remote.mkdir()
    original = remote / 'synthetic.bin'
    original.write_bytes(b'edition-a')
    transport = CountingTransport(remote)
    cache = FileCache(tmp_path / 'cache', transport)
    first_path, first = cache.acquire(original.name)
    original.write_bytes(b'edition-b')
    second_path, second = cache.acquire(original.name)
    assert first.byte_size == second.byte_size
    assert first.sha256 != second.sha256
    assert first_path.read_bytes() == b'edition-a'
    assert second_path.read_bytes() == b'edition-b'
    assert cache.acquire(original.name, refresh=False)[1].sha256 == second.sha256
    assert transport.calls == 2


def test_e10_interrupted_download_preserves_pointer_and_cleans_temporary(tmp_path):
    remote = tmp_path / 'source'
    remote.mkdir()
    (remote / 'synthetic.bin').write_bytes(b'edition-a')
    transport = CountingTransport(remote)
    cache = FileCache(tmp_path / 'cache', transport)
    first_path, first = cache.acquire('synthetic.bin')
    before = {p.name for p in first_path.parent.iterdir()}
    transport.interrupted = True
    with pytest.raises(TimeoutError):
        cache.acquire('synthetic.bin')
    assert cache.cached('synthetic.bin')[1].sha256 == first.sha256
    assert {first_path.name, 'current.json'} <= before
    assert {p.name for p in first_path.parent.iterdir()} == before


def test_e12_concurrent_writer_requires_explicit_caller_lock(tmp_path):
    entered = Event()
    release = Event()

    def writer():
        with extraction_lock(tmp_path):
            entered.set()
            assert release.wait(timeout=5)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(writer)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(GatewayError), extraction_lock(tmp_path):
                pytest.fail('dois escritores entraram')
        finally:
            release.set()
        future.result(timeout=5)
