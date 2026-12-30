import io
from ftplib import error_perm, error_temp

import pytest

from datasus_gateway_core import transport as module
from datasus_gateway_core.errors import GatewayError, SourceIntegrityError, SourceUnavailableError
from datasus_gateway_core.transport import FtpTransport, LocalTransport, RemoteValidators, RetryPolicy, check_name

DATA = bytes(range(256)) * 40


class FakeConnection:
    def __init__(self, data):
        self.stream = io.BytesIO(data)

    def recv(self, size):
        return self.stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeFTP:
    """Servidor roteirizado: cada instância é uma conexão."""

    script = {}
    log = []

    def __init__(self, host, timeout):
        self.sock = None
        self.log.append(('connect', host, timeout))

    def login(self):
        pass

    def cwd(self, directory):
        self.log.append(('cwd', directory))
        if self.script.get('cwd_error'):
            raise error_perm('550 diretório')

    def nlst(self):
        return self.script.get('names', [])

    def voidcmd(self, command):
        return '200 ok'

    def sendcmd(self, command):
        reply = self.script.get(command.split()[0], error_perm('502 unsupported'))
        if isinstance(reply, Exception):
            raise reply
        return reply

    def voidresp(self):
        return '226 complete'

    def transfercmd(self, command, rest=0):
        self.log.append(('retr', command))
        outcomes = self.script.get('ranges', [200])
        outcome = outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return FakeConnection(DATA[rest : rest + outcome])

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def ftp(monkeypatch):
    FakeFTP.script = {}
    FakeFTP.log = []
    monkeypatch.setattr(module, 'FTP', FakeFTP)
    return FakeFTP


def make(**options):
    sleeps = []
    retry = RetryPolicy(attempts=3, refusal_backoff=1, silence_backoff=5, max_backoff=8, sleep=sleeps.append)
    return FtpTransport('ftp.datasus.gov.br', '/dissemin/x/', retry=retry, **options), sleeps


def test_configuration_is_validated_and_url_is_built():
    transport, _ = make()
    assert transport.url('PAPR2607.dbc') == 'ftp://ftp.datasus.gov.br/dissemin/x/PAPR2607.dbc'
    for host, directory in [('', '/x'), ('a/b', '/x'), ('h', 'x')]:
        with pytest.raises(ValueError):
            FtpTransport(host, directory)
    with pytest.raises(ValueError):
        FtpTransport('h', '/x', timeout=0)
    with pytest.raises(ValueError):
        RetryPolicy(attempts=0)


def test_from_url_splits_server_directory_and_name():
    transport, name = FtpTransport.from_url('ftp://ftp2.datasus.gov.br/public/sistemas/tup/downloads/T.zip')
    assert (transport.host, transport.directory, name) == (
        'ftp2.datasus.gov.br',
        '/public/sistemas/tup/downloads',
        'T.zip',
    )
    with pytest.raises(ValueError):
        FtpTransport.from_url('https://x/y.zip')


def test_temporary_connection_address_keeps_the_configured_origin(ftp):
    transport, _ = make(connection_address='192.0.2.1')
    ftp.script = {'MDTM': '213 20261119184909', 'SIZE': '213 152'}
    assert transport.metadata('X.csv').size == 152
    assert ('connect', '192.0.2.1', 30.0) in ftp.log
    assert transport.url('X.csv') == 'ftp://ftp.datasus.gov.br/dissemin/x/X.csv'
    with pytest.raises(ValueError):
        make(connection_address='unverified.example.test')


@pytest.mark.parametrize('name', ['', '.', '..', 'a/b', 'a\\b', 'a\x00'])
def test_names_with_path_are_refused(name):
    with pytest.raises(ValueError):
        check_name(name, None)


def test_allowed_pattern_belongs_to_the_caller(ftp):
    transport, _ = make(allowed=r'PA[A-Z]{2}[0-9]{4}[a-z]?\.dbc')
    with pytest.raises(ValueError):
        transport.download('RDPR2607.dbc', lambda block: None)
    received = []
    transport.download('PAPR2607.dbc', received.append)
    assert b''.join(received) == DATA[:200]
    assert ('cwd', '/dissemin/x') in ftp.log


def test_listing_filters_and_distinguishes_failure_from_empty(ftp):
    transport, _ = make()
    ftp.script = {'names': ['/dissemin/x/PAPR2607.dbc', 'PAPR2606.dbc', 'RDPR2607.dbc']}
    assert transport.list_names('PAPR*') == ['PAPR2606.dbc', 'PAPR2607.dbc']
    ftp.script = {'names': []}
    assert transport.list_names('PAPR*') == []
    ftp.script = {'cwd_error': True}
    with pytest.raises(GatewayError):
        transport.list_names('PAPR*')


def test_metadata_reads_mdtm_and_size(ftp):
    transport, _ = make()
    ftp.script = {'MDTM': '213 20261119184909', 'SIZE': '213 157472099'}
    assert transport.metadata('PAPR2607.dbc') == RemoteValidators('20261119184909', 157472099)


def test_unsupported_command_is_missing_validator_not_stable_source(ftp):
    transport, _ = make()
    ftp.script = {'MDTM': error_perm('502 not implemented'), 'SIZE': error_perm('550 not available')}
    result = transport.metadata('PAPR2607.dbc')
    assert result == RemoteValidators(None, None)
    assert not result.usable


def test_other_refusals_and_bad_formats_raise(ftp):
    transport, _ = make()
    ftp.script = {'MDTM': error_perm('530 not logged in'), 'SIZE': '213 1'}
    with pytest.raises(GatewayError):
        transport.metadata('PAPR2607.dbc')
    ftp.script = {'MDTM': '213 2026-11-19', 'SIZE': '213 1'}
    with pytest.raises(GatewayError):
        transport.metadata('PAPR2607.dbc')
    ftp.script = {'MDTM': '213 20261399000000', 'SIZE': '213 1'}
    with pytest.raises(GatewayError):
        transport.metadata('PAPR2607.dbc')


def test_range_returns_exact_bytes_after_short_and_refused_attempts(ftp):
    transport, sleeps = make()
    # 550 transitório do DATASUS com o arquivo presente na listagem: repete.
    ftp.script = {
        'names': ['X.zip'],
        'ranges': [10, error_perm('550 The specified network name is no longer available'), 64],
    }
    assert transport.read_range('X.zip', 100, 163) == DATA[100:164]
    assert sleeps == [1, 2]


def test_range_backs_off_on_silence_and_reports_the_last_cause(ftp):
    transport, sleeps = make()
    ftp.script = {'ranges': [OSError('timeout'), error_temp('421 busy'), OSError('timeout')]}
    with pytest.raises(GatewayError, match='não respondeu'):
        transport.read_range('X.zip', 0, 9)
    assert sleeps == [5, 8]


def test_range_rejects_invalid_bounds():
    transport, _ = make()
    with pytest.raises(ValueError):
        transport.read_range('X.zip', 10, 9)


def test_local_transport_has_the_same_contract(tmp_path):
    (tmp_path / 'PAPR2607.dbc').write_bytes(DATA)
    (tmp_path / 'sub').mkdir()
    transport = LocalTransport(tmp_path)
    assert transport.list_names('*') == ['PAPR2607.dbc']
    received = []
    transport.download('PAPR2607.dbc', received.append)
    assert b''.join(received) == DATA
    assert transport.metadata('PAPR2607.dbc').size == len(DATA)
    assert len(transport.metadata('PAPR2607.dbc').modified) == 14
    assert transport.read_range('PAPR2607.dbc', 5, 9) == DATA[5:10]
    assert transport.url('PAPR2607.dbc').startswith('file://')
    with pytest.raises(SourceIntegrityError):
        transport.read_range('PAPR2607.dbc', len(DATA) - 1, len(DATA))
    with pytest.raises(SourceUnavailableError):
        transport.metadata('ausente.dbc')


@pytest.mark.network
def test_real_datasus_ftp_listing_metadata_and_range():
    """Consulta o FTP público do DATASUS: lista, MDTM/SIZE e 64 KiB do SIGTAP."""
    transport = FtpTransport(
        'ftp2.datasus.gov.br', '/public/sistemas/tup/downloads', allowed=r'TabelaUnificada_[0-9]{6}_v[0-9]+\.zip'
    )
    names = transport.list_names('TabelaUnificada_*.zip')
    assert names
    latest = names[-1]
    validators = transport.metadata(latest)
    assert validators.size and validators.size > 65536
    assert validators.modified and len(validators.modified) >= 14
    assert len(transport.read_range(latest, 0, 65535)) == 65536
    assert transport.read_range(latest, 0, 3) == b'PK\x03\x04'


def refuse_retr(self, command, callback, blocksize):
    raise error_perm('550 The system cannot find the file specified.')


def test_missing_file_is_unavailable_and_not_retried(ftp, tmp_path, monkeypatch):
    client, sleeps = make()
    monkeypatch.setattr(module, '_retrieve', refuse_retr)
    ftp.script = {'names': ['OUTRO.dbc'], 'ranges': [error_perm('550 The system cannot find the file specified.')]}
    with pytest.raises(SourceUnavailableError, match='Arquivo ausente'):
        client.download('PAPR2607.dbc', lambda block: None)
    with pytest.raises(SourceUnavailableError, match='Arquivo ausente'):
        client.read_range('PAPR2607.dbc', 10, 20)
    assert sleeps == []
    assert sum(1 for entry in ftp.log if entry[0] == 'connect') == 2
    local = LocalTransport(tmp_path)
    with pytest.raises(SourceUnavailableError):
        local.download('PAPR2607.dbc', lambda block: None)
    with pytest.raises(SourceUnavailableError):
        local.read_range('PAPR2607.dbc', 10, 20)


def test_wrong_directory_stays_a_configuration_error(ftp):
    client, sleeps = make()
    ftp.script = {'cwd_error': True}
    with pytest.raises(GatewayError) as caught:
        client.download('PAPR2607.dbc', lambda block: None)
    assert not isinstance(caught.value, SourceUnavailableError)


def test_transient_550_on_listed_file_is_not_absence(ftp, monkeypatch):
    client, _ = make()
    monkeypatch.setattr(module, '_retrieve', refuse_retr)
    ftp.script = {'names': ['PAPR2607.dbc']}
    with pytest.raises(GatewayError) as caught:
        client.download('PAPR2607.dbc', lambda block: None)
    assert not isinstance(caught.value, SourceUnavailableError)
