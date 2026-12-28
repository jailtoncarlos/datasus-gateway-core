"""FTP sintético com interrupção roteirizada e retomada exata."""

import io
import random
import zipfile

import pytest

from datasus_gateway_core import (
    FtpTransport,
    LocalTransport,
    RetryPolicy,
    SourceIntegrityError,
    fetch_member,
    fetch_member_into,
    list_members,
)
from datasus_gateway_core import transport as module


@pytest.fixture
def source(tmp_path, monkeypatch, request):
    payload = getattr(request, 'param', None) or random.Random(2026).randbytes(200_000)
    path = tmp_path / 'synthetic.zip'
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('entry.bin', payload)
    raw = path.read_bytes()
    member = list_members(LocalTransport(tmp_path), path.name, len(raw))[0]
    state = {'connections': 0, 'rest': [], 'cut': None, 'changed': False, 'validators': True}

    class Connection:
        def __init__(self, start, first):
            self.position = start
            self.first = first

        def recv(self, size):
            cut = state['cut'] if self.first else None
            if cut is not None and self.position >= cut:
                raise TimeoutError('queda sintética')
            end = min(len(raw), self.position + size, cut if cut is not None else len(raw))
            block = raw[self.position : end]
            self.position = end
            return block

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FTP:
        def __init__(self, host, timeout):
            self.sock = None
            state['connections'] += 1
            self.first = state['connections'] == 1

        def login(self):
            pass

        def cwd(self, directory):
            pass

        def voidcmd(self, command):
            return '200 OK'

        def sendcmd(self, command):
            if not state['validators']:
                raise module.error_perm('502 Command not implemented')
            if command.startswith('SIZE'):
                return f'213 {len(raw)}'
            return '213 20261223000000' if state['changed'] and not self.first else '213 20261222000000'

        def transfercmd(self, command, rest=None):
            state['rest'].append(rest)
            return Connection(rest or 0, self.first)

        def close(self):
            pass

    monkeypatch.setattr(module, 'FTP', FTP)
    client = FtpTransport('synthetic.test', '/zip', retry=RetryPolicy(attempts=2, sleep=lambda _: None))
    return client, member, payload, state


def test_uma_conexao_inclui_cabecalho_e_payload(source, tmp_path):
    client, member, payload, state = source
    destination = tmp_path / 'verified.bin'
    assert fetch_member_into(client, 'synthetic.zip', member, destination, max_member_bytes=len(payload)) == len(
        payload
    )
    assert destination.read_bytes() == payload
    assert state['connections'] == 1 and state['rest'] == [None]


def test_retomada_na_primeira_posicao_comprimida_ausente(source):
    client, member, payload, state = source
    cut = 30 + len(member.name) + 123
    state['cut'] = cut
    verified = io.BytesIO()
    fetch_member_into(client, 'synthetic.zip', member, verified.write, max_member_bytes=len(payload))
    assert verified.getvalue() == payload
    assert state['connections'] == 2 and state['rest'] == [None, cut]


def test_retomada_recusa_outra_edicao_sem_alterar_destino(source, tmp_path):
    client, member, payload, state = source
    state['cut'] = 30 + len(member.name) + 123
    state['changed'] = True
    destination = tmp_path / 'existing.bin'
    destination.write_bytes(b'previous')
    with pytest.raises(SourceIntegrityError, match='edição'):
        fetch_member_into(client, 'synthetic.zip', member, destination, max_member_bytes=len(payload))
    assert destination.read_bytes() == b'previous'
    assert state['connections'] == 2 and len(state['rest']) == 1


@pytest.mark.parametrize('situation', [{'validators': False}, {'changed': True}], ids=['sem MDTM e SIZE', 'outra data'])
def test_queda_antes_do_primeiro_byte_recomeca_o_pedido(source, situation):
    client, member, payload, state = source
    state.update(situation, cut=0)
    assert fetch_member(client, 'synthetic.zip', member) == payload
    assert state['connections'] == 2 and state['rest'] == [None, None]


def test_sem_validadores_nao_retoma_depois_do_primeiro_byte(source):
    client, member, _, state = source
    state.update(validators=False, cut=30 + len(member.name) + 123)
    with pytest.raises(SourceIntegrityError, match='edição'):
        fetch_member(client, 'synthetic.zip', member)


def test_callback_local_falha_sem_repetir_a_fonte(source):
    client, member, payload, state = source

    def fail(block):
        raise PermissionError('destino sintético indisponível')

    with pytest.raises(PermissionError):
        fetch_member_into(client, 'synthetic.zip', member, fail, max_member_bytes=len(payload))
    assert state['connections'] == 1


def test_streaming_grande_nao_acumula_comprimido_ou_expandido(tmp_path):
    import tracemalloc

    path = tmp_path / 'large.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('large.bin', b'X' * 8_000_000)
    local = LocalTransport(tmp_path)
    member = list_members(local, path.name, path.stat().st_size)[0]
    target = tmp_path / 'large.bin'
    tracemalloc.start()
    try:
        fetch_member_into(local, path.name, member, target, max_member_bytes=8_000_000, chunk_bytes=65_536)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 1_000_000
    assert target.stat().st_size == 8_000_000


def test_teto_explicitamente_insuficiente_nao_conecta(source, tmp_path):
    client, member, payload, state = source
    with pytest.raises(SourceIntegrityError, match='teto'):
        fetch_member_into(client, 'synthetic.zip', member, tmp_path / 'none', max_member_bytes=1)
    assert state['connections'] == 0


@pytest.mark.parametrize('failure', [PermissionError('local'), OSError('disk'), SourceIntegrityError('limit')])
def test_erro_local_durante_recepcao_nao_repete(source, failure):
    client, _, _, state = source

    def fail(block):
        raise failure

    with pytest.raises(type(failure)) as caught:
        client._stream_bounded('synthetic.zip', 0, fail, max_bytes=1000)
    assert caught.value is failure
    assert state['connections'] == 1


@pytest.mark.parametrize('needed', [-1, True, 10000])
def test_callback_nao_pode_ampliar_teto_ou_retornar_negativo(source, needed):
    client, _, _, state = source
    with pytest.raises(ValueError):
        client._stream_bounded('synthetic.zip', 0, lambda block: needed, max_bytes=1000)
    assert state['connections'] == 1


def compressible(size):
    line = b'0000001;410690;0;0\n'
    return (line * (size // len(line) + 1))[:size]


# O descompressor entrega no máximo 65.536 bytes por vez: a sobra só sai se for pedida.
COMPRESSIBLE = [
    bytes(65_536),
    bytes(65_537),
    compressible(65_537),
    compressible(131_073),
    compressible(655_361),
]


@pytest.mark.parametrize('payload', COMPRESSIBLE, ids=len)
@pytest.mark.parametrize('chunk_bytes', [97, 2_000_000])
def test_membro_que_comprime_bem_e_lido_inteiro(tmp_path, payload, chunk_bytes):
    path = tmp_path / 'compressible.zip'
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('table.csv', payload)
    local = LocalTransport(tmp_path)
    member = list_members(local, path.name, path.stat().st_size)[0]
    assert fetch_member(local, path.name, member, chunk_bytes=chunk_bytes) == payload


@pytest.mark.parametrize('source', COMPRESSIBLE, indirect=True, ids=len)
def test_membro_que_comprime_bem_e_lido_inteiro_no_ftp(source):
    client, member, payload, state = source
    assert fetch_member(client, 'synthetic.zip', member) == payload
    assert state['connections'] == 1


def test_fora_do_ftp_o_bloco_pedido_define_o_numero_de_faixas(tmp_path):
    class Counting(LocalTransport):
        ranges = checks = 0

        def read_range(self, name, start, end):
            self.ranges += 1
            return super().read_range(name, start, end)

        def metadata(self, name):
            self.checks += 1
            return super().metadata(name)

    payload = random.Random(8).randbytes(1_000_000)
    path = tmp_path / 'ranges.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('entry.bin', payload)
    member = list_members(LocalTransport(tmp_path), path.name, path.stat().st_size)[0]
    transport = Counting(tmp_path)
    assert fetch_member(transport, path.name, member, chunk_bytes=250_000) == payload
    assert transport.ranges == 2 + 4  # cabeçalho fixo, nome e quatro blocos
    assert transport.checks == 2  # antes e depois do membro
