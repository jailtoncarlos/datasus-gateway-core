"""Seleção da origem para uma aquisição inteira, fora dos transportes."""

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from datasus_gateway_core.errors import GatewayError, SourceConnectionError, SourceUnavailableError
from datasus_gateway_core.https import HttpsTransport, _https_url
from datasus_gateway_core.provenance import OFFICIAL_HOSTS
from datasus_gateway_core.transport import FtpTransport, RetryPolicy, Transport

_LOG = logging.getLogger(__name__)
MIRROR_ENDPOINT = 'https://datasus-ftp-mirror.nyc3.digitaloceanspaces.com'
_SUPPORTED = frozenset({'SIASUS', 'SIHSUS', 'SIM', 'CNES'})


@dataclass(frozen=True)
class SelectedSource:
    """Origem única da tentativa de arquivo ou lote."""

    transport: Transport
    origin: str | None
    reason: str | None = None


class AcquisitionSources:
    """FTP primeiro; apenas SourceConnectionError autoriza espelho após tentativas.

    A função passada a `run` precisa ser transacional: falha não publica ponteiros.
    Uma instância representa uma execução e compartilha seu prazo de recuperação.
    """

    def __init__(
        self,
        official: Transport,
        mirror: Transport | None,
        *,
        mode: str | None = None,
        cooldown: float = 300,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """Lê DATASUS_ORIGEM quando o modo não é explícito."""
        self.mode = mode or os.environ.get('DATASUS_ORIGEM', 'auto')
        if self.mode not in {'auto', 'oficial', 'espelho'} or cooldown < 0:
            raise ValueError('Origem ou prazo de recuperação inválido.')
        self.official = official
        self.mirror = mirror
        self.cooldown = cooldown
        self.monotonic = monotonic
        self._until = 0.0
        self._reason: str | None = None

    def _mirror(self, reason: str | None) -> SelectedSource:
        if self.mirror is None:
            if reason:
                raise GatewayError('FTP oficial indisponível; o espelho não cobre esta fonte.')
            raise GatewayError('O espelho não cobre esta fonte.')
        return SelectedSource(self.mirror, 'espelho', reason)

    def run[T](self, operation: Callable[[SelectedSource], T]) -> T:
        """Executa tudo na mesma origem e recomeça inteiro somente na queda do oficial."""
        if self.mode == 'espelho':
            return operation(self._mirror('Origem espelho solicitada explicitamente.'))
        if self.mode == 'auto' and self._reason is not None and self.monotonic() < self._until:
            return self._run_mirror(operation, self._reason)
        try:
            return operation(SelectedSource(self.official, 'oficial'))
        except SourceConnectionError:
            if self.mode == 'oficial':
                raise
            # Não inclui mensagem arbitrária de terceiro, URL, login nem conteúdo no log.
            self._reason = 'FTP oficial indisponível após esgotar a política de repetição.'
            self._until = self.monotonic() + self.cooldown
            _LOG.warning('Aquisição mudou de oficial para espelho: %s Arquivos não confirmados.', self._reason)
            return self._run_mirror(operation, self._reason)

    def _run_mirror[T](self, operation: Callable[[SelectedSource], T], reason: str) -> T:
        try:
            return operation(self._mirror(reason))
        except (SourceConnectionError, SourceUnavailableError) as exc:
            raise GatewayError('FTP oficial indisponível; a aquisição no espelho também falhou.') from exc


def datasus_sources(
    host: str,
    directory: str,
    *,
    allowed: str | None = None,
    retry: RetryPolicy | None = None,
    timeout: float = 30,
    mode: str | None = None,
    cooldown: float = 300,
    mirror_endpoint: str | None = None,
) -> AcquisitionSources:
    """Fábrica de aquisição DATASUS; não mapeia diretórios de fontes não espelhadas.

    O endpoint explícito prevalece sobre DATASUS_ESPELHO_URL e o padrão. A
    estrutura pública remove `/dissemin/publicos/` do caminho FTP. SIGTAP,
    SISCAN, população, Painel e ZIP nacional de CNES não têm mapeamento aqui.
    """
    endpoint = _https_url(
        mirror_endpoint if mirror_endpoint is not None else os.environ.get('DATASUS_ESPELHO_URL', MIRROR_ENDPOINT)
    )
    official = FtpTransport(host, directory, allowed=allowed, timeout=timeout, retry=retry)
    prefix = directory.removeprefix('/dissemin/publicos/').strip('/')
    supported = (
        host in OFFICIAL_HOSTS and directory.startswith('/dissemin/publicos/') and prefix.split('/')[0] in _SUPPORTED
    )
    mirror = (
        HttpsTransport(endpoint + '/' + prefix, listing_url=endpoint, prefix=prefix, allowed=allowed, timeout=timeout)
        if supported
        else None
    )
    return AcquisitionSources(official, mirror, mode=mode, cooldown=cooldown)
