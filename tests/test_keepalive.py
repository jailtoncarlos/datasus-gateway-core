"""Canal de controle e dados sintéticos; nenhuma transferência real."""

import socket

import pytest
from test_transport import DATA, FakeConnection, FakeFTP

from datasus_gateway_core import (
    FtpTransport,
    RemoteValidators,
    RetryPolicy,
    SourceConnectionError,
    SourceIntegrityError,
)
from datasus_gateway_core import transport as module


@pytest.fixture
def client(monkeypatch):
    FakeFTP.log = []
    FakeFTP.script = {'MDTM': '213 20261222000000', 'SIZE': '213 200'}
    monkeypatch.setattr(module, 'FTP', FakeFTP)
    return FtpTransport('ftp.datasus.gov.br', '/synthetic', retry=RetryPolicy(attempts=1))


def test_keepalive_ativo_no_socket_de_controle(client, monkeypatch):
    control = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    original = FakeFTP.__init__

    def create(self, host, timeout):
        original(self, host, timeout)
        self.sock = control

    monkeypatch.setattr(FakeFTP, '__init__', create)
    try:
        client._connect()
        assert control.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) == 1
        for option, expected in [('TCP_KEEPIDLE', 60), ('TCP_KEEPINTVL', 15), ('TCP_KEEPCNT', 4)]:
            if hasattr(socket, option):
                assert control.getsockopt(socket.IPPROTO_TCP, getattr(socket, option)) == expected
    finally:
        control.close()


def timeout(self):
    raise TimeoutError('controle ocioso simulado')


@pytest.mark.parametrize('length,success', [(200, True), (100, False), (201, False)])
def test_timeout_voidresp_so_aceita_eof_com_tamanho_exato(client, monkeypatch, caplog, length, success):
    FakeFTP.script['ranges'] = [length]
    monkeypatch.setattr(FakeFTP, 'voidresp', timeout)
    received = []
    if success:
        client.download('X.dbc', received.append)
        assert b''.join(received) == DATA[:200]
        assert 'EOF limpo' in caplog.text
        assert len([entry for entry in FakeFTP.log if entry[0] == 'connect']) == 2
    else:
        with pytest.raises(SourceConnectionError):
            client.download('X.dbc', received.append)
        assert received == [] and 'EOF limpo' not in caplog.text


def test_timeout_dados_mesmo_apos_size_exato_continua_falhando(client, monkeypatch):
    class Interrupted(FakeConnection):
        def recv(self, size):
            data = super().recv(size)
            if not data:
                raise TimeoutError('dados não encerraram com EOF')
            return data

    monkeypatch.setattr(FakeFTP, 'transfercmd', lambda *args: Interrupted(DATA[:200]))
    received = []
    with pytest.raises(SourceConnectionError):
        client.download('X.dbc', received.append)
    assert received == []


@pytest.mark.parametrize('missing', ['MDTM', 'SIZE'])
def test_timeout_nao_confirma_sem_validadores(client, monkeypatch, missing):
    del FakeFTP.script[missing]
    monkeypatch.setattr(FakeFTP, 'voidresp', timeout)
    received = []
    with pytest.raises(SourceConnectionError):
        client.download('X.dbc', received.append)
    assert received == []


def test_edicao_mudou_apos_timeout_nao_publica_bytes(client, monkeypatch):
    monkeypatch.setattr(FakeFTP, 'voidresp', timeout)
    monkeypatch.setattr(client, '_metadata_once', lambda name: RemoteValidators('20261223000000', 200))
    received = []
    with pytest.raises(SourceIntegrityError, match='edição'):
        client.download('X.dbc', received.append)
    assert received == []


def test_timeout_em_quit_nao_e_aceito_como_resposta_final(client, monkeypatch):
    def fail_exit(self, *args):
        raise TimeoutError('QUIT expirou')

    monkeypatch.setattr(FakeFTP, '__exit__', fail_exit)
    received = []
    with pytest.raises(SourceConnectionError):
        client.download('X.dbc', received.append)
    assert received == []


def test_resposta_final_normal_com_size_divergente_e_integridade(client):
    FakeFTP.script['ranges'] = [100]
    received = []
    with pytest.raises(SourceIntegrityError, match='SIZE'):
        client.download('X.dbc', received.append)
    assert received == []
