"""Falhas sintéticas: nenhuma consulta à rede nem dado de paciente."""

import errno
from ftplib import error_perm

import pytest
from test_transport import DATA, FakeFTP, make

from datasus_gateway_core.errors import (
    GatewayError,
    SourceConnectionError,
    SourceIntegrityError,
    SourceUnavailableError,
)
from datasus_gateway_core.storage import FileCache, sha256_bytes
from datasus_gateway_core.transport import retry_call


@pytest.fixture
def ftp(monkeypatch):
    from datasus_gateway_core import transport

    FakeFTP.script = {}
    FakeFTP.log = []
    monkeypatch.setattr(transport, 'FTP', FakeFTP)
    return FakeFTP


@pytest.mark.parametrize('operation', ['list_names', 'metadata', 'download'])
@pytest.mark.parametrize('failure', [ConnectionRefusedError(), TimeoutError(), ConnectionResetError(), OSError('DNS')])
def test_network_failure_is_retried_and_classified(ftp, monkeypatch, operation, failure):
    client, sleeps = make()
    calls = []

    def connect():
        calls.append(1)
        raise failure

    monkeypatch.setattr(client, '_connect', connect)
    args = ('*',) if operation == 'list_names' else ('X.dbc',)
    if operation == 'download':
        args += (lambda block: None,)
    with pytest.raises(SourceConnectionError) as caught:
        getattr(client, operation)(*args)
    assert isinstance(caught.value, GatewayError)
    assert len(calls) == 3
    assert sleeps == [5, 8]


@pytest.mark.parametrize('operation', ['list_names', 'metadata', 'download'])
def test_each_operation_recovers_after_connection_failure(ftp, monkeypatch, operation):
    client, sleeps = make()
    original = client._connect
    calls = []

    def connect():
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError()
        return original()

    monkeypatch.setattr(client, '_connect', connect)
    ftp.script = {'names': ['X.dbc'], 'MDTM': '213 20261222000000', 'SIZE': '213 200'}
    result = []
    if operation == 'download':
        client.download('X.dbc', result.append)
        assert b''.join(result) == DATA[:200]
    elif operation == 'metadata':
        assert client.metadata('X.dbc').size == 200
    else:
        assert client.list_names('*') == ['X.dbc']
    assert len(calls) == 2
    assert sleeps == [5]


def test_interrupted_download_never_leaks_prefix_into_cache(ftp, monkeypatch, tmp_path):
    client, sleeps = make()
    calls = []

    def retr(self, command, receive, blocksize):
        calls.append(1)
        receive(b'partial' if len(calls) == 1 else b'complete')
        if len(calls) == 1:
            raise ConnectionResetError()

    monkeypatch.setattr('datasus_gateway_core.transport._retrieve', retr)
    ftp.script = {'MDTM': '213 20261222000000', 'SIZE': '213 8'}
    path, source = FileCache(tmp_path, client).acquire('X.dbc')
    assert path.read_bytes() == b'complete'
    assert source.sha256 == sha256_bytes(b'complete')
    assert len(calls) == 2
    assert sleeps == [5]
    assert len(list((tmp_path / 'X.dbc').iterdir())) == 4
    assert len(list((tmp_path / 'X.dbc').glob('receipt-*.json'))) == 1


@pytest.mark.parametrize(
    'failure', [OSError(errno.ENOSPC, 'full'), PermissionError('denied'), SourceIntegrityError('limit')]
)
def test_receiver_failure_is_local_and_not_retried(ftp, failure):
    client, sleeps = make()

    def receive(block):
        raise failure

    with pytest.raises(type(failure)) as caught:
        client.download('X.dbc', receive)
    assert caught.value is failure
    assert len([x for x in ftp.log if x[0] == 'retr']) == 1
    assert sleeps == []


def test_spool_write_error_is_local_and_not_retried(ftp, monkeypatch):
    from datasus_gateway_core import transport

    client, sleeps = make()
    original = transport.tempfile.TemporaryFile
    closed = []

    class FullDisk:
        def __init__(self):
            self.stream = original()

        def write(self, block):
            raise OSError(errno.ENOSPC, 'full')

        def close(self):
            closed.append(True)
            self.stream.close()

    monkeypatch.setattr(transport.tempfile, 'TemporaryFile', FullDisk)
    with pytest.raises(OSError) as caught:
        client.download('X.dbc', lambda block: None)
    assert caught.value.errno == errno.ENOSPC
    assert sleeps == [] and closed == [True]


@pytest.mark.parametrize('operation', ['list_names', 'metadata', 'download'])
def test_directory_550_retried_but_not_connection_failure(ftp, operation):
    client, sleeps = make()
    ftp.script = {'cwd_error': True}
    args = ('*',) if operation == 'list_names' else ('X.dbc',)
    if operation == 'download':
        args += (lambda block: None,)
    with pytest.raises(GatewayError) as caught:
        getattr(client, operation)(*args)
    assert not isinstance(caught.value, (SourceConnectionError, SourceUnavailableError))
    assert sleeps == [1, 2]
    assert len([x for x in ftp.log if x[0] == 'connect']) == 3


@pytest.mark.parametrize(
    'failure',
    [
        SourceUnavailableError('missing'),
        ValueError('name'),
        SourceIntegrityError('limit'),
        OSError(errno.ENOSPC, 'full'),
    ],
)
def test_public_retry_does_not_retry_non_connection_errors(failure):
    client, sleeps = make()
    calls = []

    def operation():
        calls.append(1)
        raise failure

    with pytest.raises(type(failure)):
        retry_call(operation, client.retry)
    assert calls == [1] and sleeps == []


def test_public_retry_recovers_and_returns_value():
    client, sleeps = make()
    calls = []

    def operation():
        calls.append(1)
        if len(calls) < 3:
            raise SourceConnectionError('offline')
        return 42

    assert retry_call(operation, client.retry) == 42
    assert sleeps == [5, 8]


def test_cache_ceiling_aborts_before_spooling_the_whole_source(ftp, monkeypatch, tmp_path):
    client, sleeps = make()
    blocks = []

    def retr(self, command, receive, blocksize):
        for _ in range(100):
            blocks.append(1)
            receive(b'12345678')

    monkeypatch.setattr('datasus_gateway_core.transport._retrieve', retr)
    ftp.script = {'MDTM': '213 20261222000000', 'SIZE': error_perm('502 unsupported')}
    with pytest.raises(SourceIntegrityError, match='limite'):
        FileCache(tmp_path, client, max_bytes=10).acquire('X.dbc')
    assert len(blocks) == 2
    assert sleeps == []
    assert not list((tmp_path / 'X.dbc').iterdir())


def test_nlst_550_after_successful_cwd_is_retried_as_source_failure(ftp, monkeypatch):
    client, sleeps = make()

    def nlst(self):
        raise error_perm('550 access refused')

    monkeypatch.setattr(ftp, 'nlst', nlst)
    with pytest.raises(SourceConnectionError):
        client.list_names('*')
    assert sleeps == [1, 2]


def test_range_directory_550_is_retried_but_remains_configuration(ftp):
    client, sleeps = make()
    ftp.script = {'cwd_error': True}
    with pytest.raises(GatewayError) as caught:
        client.read_range('X.dbc', 0, 3)
    assert not isinstance(caught.value, SourceConnectionError)
    assert sleeps == [1, 2]
