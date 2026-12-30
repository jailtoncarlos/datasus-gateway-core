"""Transporte FTP parametrizável e equivalente local, sem regras de nenhum sistema.

Unifica o `FtpTransport` e o `SigtapTransport` do sia-sus-datasource (na época sia-sus-gateway) com o acesso por
faixa e os validadores remotos do cnes-datasource (na época cnes-gateway). Servidor, diretório e padrão de
nome permitido são do chamador.
"""

import fnmatch
import logging
import os
import re
import socket
import tempfile
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from ftplib import FTP, all_errors, error_perm
from ipaddress import ip_address
from pathlib import Path
from typing import BinaryIO, Protocol
from urllib.parse import urlparse

from datasus_gateway_core._network_metrics import record_network
from datasus_gateway_core.errors import (
    GatewayError,
    SourceConnectionError,
    SourceIntegrityError,
    SourceUnavailableError,
)

DEFAULT_TIMEOUT = 30.0
BLOCK_SIZE = 65536

# Respostas para comando não suportado ou indisponível: sem MDTM/SIZE o validador é
# considerado ausente, e a verificação recai sobre o conteúdo. Outros 5xx sobem.
UNSUPPORTED_REPLIES = frozenset({'500', '501', '502', '504', '550'})
_MDTM = re.compile(r'[0-9]{14}(\.[0-9]+)?')


@dataclass(frozen=True)
class RemoteValidators:
    """O que o servidor diz sobre o arquivo, sem transferir conteúdo.

    Attributes:
        modified: `MDTM` como o servidor devolve, ou `None` se não houver.
        size: `SIZE` em bytes, ou `None`.
    """

    modified: str | None = None
    size: int | None = None
    etag: str | None = None
    version_id: str | None = None
    integrity_method: str | None = None

    crc32: int | None = None

    def __post_init__(self) -> None:
        """Recusa CRC fora do intervalo unsigned de 32 bits."""
        if self.crc32 is not None and (type(self.crc32) is not int or not 0 <= self.crc32 <= 0xFFFFFFFF):
            raise ValueError('CRC-32 deve ser inteiro unsigned de 32 bits.')

    @property
    def usable(self) -> bool:
        """Diz se há validador suficiente para decidir sem baixar."""
        return self.modified is not None or self.size is not None


@dataclass(frozen=True)
class RetryPolicy:
    """Repetição das operações FTP, com espera diferente para recusa e silêncio.

    O FTP do DATASUS falha de forma intermitente: uma faixa volta curta ou recusada
    e a seguinte, idêntica, funciona. Recusa (5xx) e faixa curta repetem rápido;
    silêncio (rede) espera em progressão exponencial até `max_backoff`.
    """

    attempts: int = 6
    refusal_backoff: float = 2.0
    silence_backoff: float = 5.0
    max_backoff: float = 60.0
    sleep: Callable[[float], None] = field(default=time.sleep, compare=False, repr=False)

    def __post_init__(self) -> None:
        """Rejeita política sem tentativa ou com espera negativa."""
        if self.attempts < 1 or min(self.refusal_backoff, self.silence_backoff, self.max_backoff) < 0:
            raise ValueError('Política de repetição inválida.')


class _DirectoryError(GatewayError):
    """550 ao entrar no diretório: repetir, mas nunca autorizar outra origem."""


def retry_call[T](operation: Callable[[], T], policy: RetryPolicy) -> T:
    """Repete falha de conexão; ausência, integridade e erro local sobem imediatamente.

    A operação precisa ser idempotente e recriar seu estado parcial em cada chamada.
    O 550 de diretório é repetido, mas continua sendo erro de configuração ao esgotar.
    """
    for attempt in range(policy.attempts):
        try:
            return operation()
        except (SourceConnectionError, _DirectoryError) as exc:
            if attempt + 1 == policy.attempts:
                raise
            cause = exc.__cause__
            wait = (
                policy.refusal_backoff * (attempt + 1)
                if isinstance(cause, error_perm)
                else min(policy.silence_backoff * 2**attempt, policy.max_backoff)
            )
            policy.sleep(wait)
    raise AssertionError('Política sem tentativa.')


@dataclass(frozen=True)
class LimitedReceiver:
    """Receptor com teto explícito, aplicado também ao temporário de repetição.

    Continua sendo uma função de bytes para None para qualquer transporte existente.
    """

    receive: Callable[[bytes], None]
    max_bytes: int

    def __post_init__(self) -> None:
        """Exige teto positivo."""
        if self.max_bytes <= 0:
            raise ValueError('O limite de bytes deve ser positivo.')

    def __call__(self, block: bytes) -> None:
        """Entrega um bloco ao receptor original."""
        self.receive(block)


class Transport(Protocol):
    """Fronteira substituível de aquisição: FTP real ou diretório local."""

    def list_names(self, pattern: str) -> list[str]:
        """Lista nomes do diretório que casam com o padrão `fnmatch`."""
        ...

    def download(self, name: str, receive: Callable[[bytes], None]) -> None:
        """Entrega o arquivo em blocos ao consumidor.

        Raises:
            SourceUnavailableError: Arquivo ausente, em qualquer transporte.
        """
        ...

    def metadata(self, name: str) -> RemoteValidators:
        """Consulta validadores sem transferir conteúdo."""
        ...

    def read_range(self, name: str, start: int, end: int) -> bytes:
        """Devolve exatamente os bytes de `start` a `end`, inclusive.

        Raises:
            SourceUnavailableError: Arquivo ausente, em qualquer transporte.
        """
        ...

    def url(self, name: str) -> str:
        """URL de origem do arquivo, para a proveniência."""
        ...


def check_name(name: str, allowed: str | None) -> None:
    """Recusa nome com caminho e, se houver padrão, nome fora dele."""
    if not name or name in {'.', '..'} or '/' in name or '\\' in name or '\x00' in name:
        raise ValueError('Nome de arquivo inválido.')
    if allowed is not None and not re.fullmatch(allowed, name):
        raise ValueError('Nome de arquivo fora do padrão permitido.')


def _check_range(start: int, end: int) -> int:
    if start < 0 or end < start:
        raise ValueError('Faixa de bytes inválida.')
    return end - start + 1


def _parse_mdtm(reply: str) -> str:
    value = reply[4:].strip() if reply.startswith('213 ') else ''
    if not _MDTM.fullmatch(value):
        raise GatewayError(f'MDTM em formato inesperado: {reply!r}.')
    try:
        datetime.strptime(value[:14], '%Y%m%d%H%M%S')
    except ValueError as exc:
        raise GatewayError(f'MDTM com data inválida: {reply!r}.') from exc
    return value


class _ControlTimeoutError(TimeoutError):
    """Timeout somente na resposta final após EOF limpo do canal de dados."""


def _retrieve(ftp: FTP, command: str, receive: Callable[[bytes], None], blocksize: int) -> None:
    ftp.voidcmd('TYPE I')
    with ftp.transfercmd(command) as connection:
        while block := connection.recv(blocksize):
            receive(block)
    try:
        ftp.voidresp()
    except TimeoutError as exc:
        raise _ControlTimeoutError from exc


def _validators(ftp: FTP, name: str) -> RemoteValidators:
    values: dict[str, str | int | None] = {'modified': None, 'size': None}
    ftp.voidcmd('TYPE I')
    for key, command in (('modified', f'MDTM {name}'), ('size', f'SIZE {name}')):
        try:
            reply = ftp.sendcmd(command)
        except error_perm as exc:
            if str(exc)[:3] not in UNSUPPORTED_REPLIES:
                raise
            continue
        if key == 'modified':
            values[key] = _parse_mdtm(reply)
        else:
            if not reply.startswith('213 '):
                raise GatewayError(f'SIZE em formato inesperado: {reply!r}.')
            try:
                values[key] = int(reply[4:].strip())
            except ValueError as exc:
                raise GatewayError('Validador remoto inválido.') from exc
    return RemoteValidators(values['modified'], values['size'])  # type: ignore[arg-type]


class FtpTransport:
    """Cliente FTP anônimo restrito a um servidor e um diretório.

    Args:
        host: Servidor, por exemplo `ftp.datasus.gov.br`.
        directory: Diretório absoluto, por exemplo `/dissemin/publicos/SIASUS/200801_/Dados`.
        allowed: Expressão regular que o nome do arquivo precisa casar por inteiro. É do gateway.
        timeout: Segundos de espera de conexão e leitura.
        retry: Política de repetição de listagem, metadados, download e leitura por faixa.
        connection_address: Endereço IP temporariamente resolvido para a origem declarada.
    """

    def __init__(
        self,
        host: str,
        directory: str,
        *,
        allowed: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        retry: RetryPolicy | None = None,
        connection_address: str | None = None,
    ) -> None:
        """Valida a configuração sem abrir conexão."""
        if not host or '/' in host or not directory.startswith('/'):
            raise ValueError('Servidor ou diretório inválido.')
        if timeout <= 0:
            raise ValueError('O timeout deve ser positivo.')
        self.host = host
        self.directory = directory.rstrip('/') or '/'
        self.allowed = allowed
        self.timeout = timeout
        self.retry = retry or RetryPolicy()
        self.connection_address = str(ip_address(connection_address)) if connection_address is not None else None

    @classmethod
    def from_url(cls, url: str, **options: object) -> tuple['FtpTransport', str]:
        """Separa `ftp://servidor/diretório/arquivo` em transporte e nome."""
        parsed = urlparse(url)
        path = Path(parsed.path)
        if parsed.scheme != 'ftp' or not parsed.hostname or not path.name:
            raise ValueError('URL FTP inválida.')
        return cls(parsed.hostname, str(path.parent), **options), path.name  # type: ignore[arg-type]

    def url(self, name: str) -> str:
        """URL de origem do arquivo."""
        return f'ftp://{self.host}{self.directory.rstrip("/")}/{name}'

    def _connect(self) -> FTP:
        record_network('ftp')
        ftp = FTP(self.connection_address or self.host, timeout=self.timeout)
        try:
            if ftp.sock is not None:
                ftp.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                for option, value in (('TCP_KEEPIDLE', 60), ('TCP_KEEPINTVL', 15), ('TCP_KEEPCNT', 4)):
                    if (number := getattr(socket, option, None)) is not None:
                        with suppress(OSError):  # Ajustes opcionais dependem do sistema.
                            ftp.sock.setsockopt(socket.IPPROTO_TCP, number, value)
            ftp.login()
            try:
                ftp.cwd(self.directory)
            except error_perm as exc:
                if str(exc).startswith('550'):
                    raise _DirectoryError('Diretório FTP indisponível ou incorreto.') from exc
                raise
        except Exception:
            ftp.close()
            raise
        return ftp

    def _absent(self, ftp: FTP, name: str, exc: error_perm) -> SourceUnavailableError | None:
        """Decide se o 550 do `RETR` é arquivo ausente, que não se repete.

        Nem todo 550 é ausência: o FTP do DATASUS responde `550 The specified network name is
        no longer available` de forma transitória para arquivo que existe (medido pelo
        cnes-datasource (na época cnes-gateway) em 16/09/2026). Por isso a mesma conexão lista o diretório: só o nome fora
        da listagem é ausência. Se a listagem falhar, vale recusa transitória. O 550 do `cwd`
        não passa por aqui: diretório errado é configuração e sobe como `GatewayError`.
        """
        if str(exc)[:3] != '550':
            return None
        try:
            listed = {Path(item).name for item in ftp.nlst()}
        except all_errors:
            return None
        return None if name in listed else SourceUnavailableError(f'Arquivo ausente: {self.url(name)}.')

    def list_names(self, pattern: str) -> list[str]:
        """Lista com repetição; falha do servidor não significa diretório vazio."""

        def operation() -> list[str]:
            try:
                with self._connect() as ftp:
                    names = [Path(name).name for name in ftp.nlst()]
            except error_perm as exc:
                raise SourceConnectionError('A fonte recusou a listagem.') from exc
            except all_errors as exc:
                raise SourceConnectionError('A fonte não respondeu à listagem.') from exc
            return sorted(name for name in names if fnmatch.fnmatchcase(name, pattern))

        return retry_call(operation, self.retry)

    def download(self, name: str, receive: Callable[[bytes], None]) -> None:
        """Repete em temporário novo e só entrega bytes de uma tentativa completa.

        Falhas locais de escrita e do receptor não são falhas da fonte nem se repetem.
        O temporário evita concatenar prefixos de transferências interrompidas.
        """
        check_name(name, self.allowed)

        def operation() -> BinaryIO:
            stream = tempfile.TemporaryFile()  # noqa: SIM115 - ownership transferred to the successful caller
            local_error: OSError | None = None
            total = 0

            def store(block: bytes) -> None:
                nonlocal local_error, total
                total += len(block)
                if isinstance(receive, LimitedReceiver) and total > receive.max_bytes:
                    raise SourceIntegrityError('Arquivo excede o limite de download.')
                try:
                    stream.write(block)
                except OSError as exc:
                    local_error = exc
                    raise

            try:
                try:
                    with self._connect() as ftp:
                        try:
                            before = _validators(ftp, name)
                            try:
                                _retrieve(ftp, f'RETR {name}', store, BLOCK_SIZE)
                            except _ControlTimeoutError:
                                ftp.close()
                                if before.size is None or before.modified is None or total != before.size:
                                    raise
                                after = self._metadata_once(name)
                                if before != after:
                                    raise SourceIntegrityError('A edição FTP mudou durante a transferência.') from None
                                logging.getLogger(__name__).warning(
                                    'Resposta final FTP expirou após EOF limpo; SIZE e MDTM estáveis conferidos.'
                                )
                            if before.size is not None and total != before.size:
                                raise SourceIntegrityError('Transferência FTP com tamanho diferente de SIZE.')
                        except error_perm as exc:
                            if (missing := self._absent(ftp, name, exc)) is not None:
                                raise missing from exc
                            raise
                except all_errors as exc:
                    if local_error is not None:
                        raise local_error from None
                    raise SourceConnectionError('A fonte não concluiu a transferência.') from exc
                stream.seek(0)
                return stream
            except BaseException:
                stream.close()
                raise

        with retry_call(operation, self.retry) as stream:
            while block := stream.read(BLOCK_SIZE):
                receive(block)

    def _metadata_once(self, name: str) -> RemoteValidators:
        """Consulta `MDTM` e `SIZE` em modo binário.

        Resposta de comando não suportado ou arquivo indisponível vira validador ausente,
        que não equivale a fonte estável. Outros erros sobem.
        """
        check_name(name, self.allowed)
        try:
            with self._connect() as ftp:
                return _validators(ftp, name)
        except all_errors as exc:
            raise SourceConnectionError('A fonte não respondeu à consulta de validadores.') from exc
        except ValueError as exc:
            raise GatewayError('Validador remoto inválido.') from exc

    def metadata(self, name: str) -> RemoteValidators:
        """Consulta validadores, repetindo somente falha de conexão."""
        check_name(name, self.allowed)
        return retry_call(lambda: self._metadata_once(name), self.retry)

    def _stream_bounded(self, name: str, start: int, receive: Callable[[bytes], int], *, max_bytes: int) -> None:
        """Fluxo limitado com tamanho seguinte decidido pelo receptor e retomada exata.

        O receptor deve guardar saída provisória; retorno zero encerra a faixa.
        Seus erros não se repetem. Depois do primeiro byte aceito, a retomada
        exige validadores conhecidos e iguais; antes dele, a tentativa recomeça.
        """
        check_name(name, self.allowed)
        if start < 0 or max_bytes < 30:
            raise ValueError('Faixa ou limite inválido.')
        accepted = 0
        needed = 30
        baseline: RemoteValidators | None = None
        for attempt in range(self.retry.attempts):
            ftp: FTP | None = None
            local_error: OSError | None = None
            try:
                ftp = self._connect()
                current = _validators(ftp, name)
                if not accepted:  # sem byte recebido, a repetição é um pedido novo
                    baseline = current
                elif baseline is None or baseline != current or baseline.modified is None or baseline.size is None:
                    raise SourceIntegrityError('Não é possível vincular a retomada à mesma edição FTP.')
                ftp.voidcmd('TYPE I')
                try:
                    connection = ftp.transfercmd(f'RETR {name}', rest=(start + accepted) or None)
                except error_perm as exc:
                    if (missing := self._absent(ftp, name, exc)) is not None:
                        raise missing from exc
                    raise
                with connection:
                    while needed:
                        block = connection.recv(min(BLOCK_SIZE, needed, max_bytes - accepted + 1))
                        if not block:
                            raise EOFError('Fluxo terminou antes da faixa declarada.')
                        if accepted + len(block) > max_bytes:
                            raise SourceIntegrityError('Fluxo excede o teto de bytes comprimidos.')
                        try:
                            following = receive(block)
                        except OSError as exc:
                            local_error = exc
                            raise
                        if type(following) is not int or following < 0 or following > max_bytes - accepted - len(block):
                            raise ValueError('Receptor declarou quantidade seguinte inválida.')
                        accepted += len(block)
                        needed = following
                return
            except _DirectoryError:
                if attempt + 1 == self.retry.attempts:
                    raise
                wait = self.retry.refusal_backoff * (attempt + 1)
            except error_perm as exc:
                if local_error is not None:
                    raise local_error from None
                if attempt + 1 == self.retry.attempts:
                    raise SourceConnectionError('A fonte recusou a faixa com retomada.') from exc
                wait = self.retry.refusal_backoff * (attempt + 1)
            except all_errors as exc:
                if local_error is not None:
                    raise local_error from None
                if attempt + 1 == self.retry.attempts:
                    raise SourceConnectionError('A fonte não concluiu a faixa com retomada.') from exc
                wait = min(self.retry.silence_backoff * 2**attempt, self.retry.max_backoff)
            finally:
                if ftp is not None:
                    ftp.close()  # Faixa abortada intencionalmente, sem QUIT/voidresp.
            self.retry.sleep(wait)

    def read_range(self, name: str, start: int, end: int) -> bytes:
        """Lê a faixa por `REST`, repetindo conforme a política; aborta a transferência ao completar."""
        check_name(name, self.allowed)
        expected = _check_range(start, end)
        reason = 'nenhuma tentativa'
        for attempt in range(self.retry.attempts):
            buffer = bytearray()
            try:
                ftp = self._connect()
                try:
                    ftp.voidcmd('TYPE I')
                    # Sem REST quando a faixa começa no início: o servidor às vezes não responde a ele.
                    try:
                        connection = ftp.transfercmd(f'RETR {name}', rest=start or None)
                    except error_perm as exc:
                        if (missing := self._absent(ftp, name, exc)) is not None:
                            raise missing from exc
                        raise
                    with connection:
                        while len(buffer) < expected:
                            chunk = connection.recv(min(8192, expected - len(buffer)))
                            if not chunk:
                                break
                            buffer.extend(chunk)
                finally:
                    # Fecha sem QUIT: a transferência foi abortada de propósito, e o
                    # servidor responde 426 a ela; o QUIT leria essa resposta como erro.
                    ftp.close()
            except _DirectoryError:
                if attempt + 1 == self.retry.attempts:
                    raise
                reason = 'diretório indisponível ou incorreto'
                wait = self.retry.refusal_backoff * (attempt + 1)
            except error_perm as exc:
                reason = f'o servidor recusou: {str(exc).strip()}'
                wait = self.retry.refusal_backoff * (attempt + 1)
            except all_errors as exc:
                reason = f'o servidor não respondeu: {type(exc).__name__}'
                wait = min(self.retry.silence_backoff * 2**attempt, self.retry.max_backoff)
            else:
                if len(buffer) == expected:
                    return bytes(buffer)
                reason = f'faixa curta: {len(buffer)} de {expected} bytes'
                wait = self.retry.refusal_backoff * (attempt + 1)
            if attempt + 1 < self.retry.attempts:
                self.retry.sleep(wait)
        raise SourceConnectionError(
            f'Faixa {start}-{end} de {self.url(name)} após {self.retry.attempts} tentativas: {reason}.'
        )


class LocalTransport:
    """Mesmo contrato sobre um diretório local, para testes e homologação sem rede."""

    def __init__(self, directory: Path, *, allowed: str | None = None) -> None:
        """Exige diretório existente."""
        self.directory = Path(directory)
        if not self.directory.is_dir():
            raise ValueError('Diretório local inexistente.')
        self.allowed = allowed

    def url(self, name: str) -> str:
        """URL `file://` absoluta do arquivo."""
        return (self.directory / name).resolve().as_uri()

    def _path(self, name: str) -> Path:
        check_name(name, self.allowed)
        path = self.directory / name
        if not path.is_file():
            raise SourceUnavailableError(f'Arquivo ausente: {name}.')
        return path

    def list_names(self, pattern: str) -> list[str]:
        """Lista arquivos regulares do diretório."""
        return sorted(p.name for p in self.directory.iterdir() if p.is_file() and fnmatch.fnmatchcase(p.name, pattern))

    def download(self, name: str, receive: Callable[[bytes], None]) -> None:
        """Entrega o arquivo em blocos."""
        with self._path(name).open('rb') as stream:
            while block := stream.read(BLOCK_SIZE):
                receive(block)

    def metadata(self, name: str) -> RemoteValidators:
        """`mtime` em UTC no formato do `MDTM` e o tamanho."""
        stat = os.stat(self._path(name))
        modified = datetime.fromtimestamp(stat.st_mtime, UTC).strftime('%Y%m%d%H%M%S')
        return RemoteValidators(modified, stat.st_size)

    def read_range(self, name: str, start: int, end: int) -> bytes:
        """Devolve a faixa exata ou falha; nunca uma faixa curta."""
        expected = _check_range(start, end)
        with self._path(name).open('rb') as stream:
            stream.seek(start)
            data = stream.read(expected)
        if len(data) != expected:
            raise SourceIntegrityError(f'Faixa {start}-{end} de {name} fora do arquivo.')
        return data
