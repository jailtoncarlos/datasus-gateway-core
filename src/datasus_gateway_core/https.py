"""Transporte HTTPS verificado, com inventário S3 e identidade de versão."""

import fnmatch
import hashlib
import re
import ssl
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit
from urllib.request import getproxies, proxy_bypass
from xml.etree import ElementTree

import urllib3

from datasus_gateway_core._network_metrics import record_network
from datasus_gateway_core.errors import (
    GatewayError,
    SourceConnectionError,
    SourceIntegrityError,
    SourceUnavailableError,
)
from datasus_gateway_core.transport import BLOCK_SIZE, RemoteValidators, check_name

_MD5 = re.compile(r'[0-9a-fA-F]{32}')


def _https_url(url: str) -> str:
    message = 'Exige URL HTTPS sem credencial, consulta ou fragmento.'
    if any(ord(char) <= 32 or ord(char) == 127 for char in url):
        raise ValueError(message)
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ValueError(message) from None
    if (
        parsed.scheme != 'https'
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or '?' in url
        or '#' in url
        or port == 0
    ):
        raise ValueError(message)
    return url.rstrip('/')


def _https_pool(url: str, proxies: dict[str, str], context: ssl.SSLContext) -> urllib3.PoolManager:
    proxy = proxies.get('https')
    if proxy and not proxy_bypass(urlsplit(url).netloc):
        return urllib3.ProxyManager(proxy, ssl_context=context, proxy_ssl_context=context)
    return urllib3.PoolManager(ssl_context=context)


def _source_time(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        instant = datetime.fromtimestamp(float(value), UTC)
    except (ValueError, OverflowError, OSError):
        try:
            instant = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if instant.tzinfo is None:
                raise ValueError
        except ValueError as exc:
            raise SourceIntegrityError('Data original HTTPS inválida.') from exc
    return instant.astimezone(UTC).strftime('%Y%m%d%H%M%S')


class HttpsTransport:
    """HTTPS com TLS obrigatório e listagem S3 por prefixo, paginada.

    `base_url` contém o diretório de objetos; `listing_url` aponta para a raiz
    S3 e `prefix` limita o inventário. Uma fonte com inventário próprio pode
    fornecer `list_names` numa subclasse sem mudar download/validação.
    Não aceita desligar TLS, redirecionamentos, login nem respostas 401/403.
    """

    def __init__(
        self,
        base_url: str,
        *,
        listing_url: str | None = None,
        prefix: str = '',
        allowed: str | None = None,
        timeout: float = 30,
    ) -> None:
        """Configura endpoints sem abrir conexão."""
        self.base_url = _https_url(base_url)
        self.listing_url = _https_url(listing_url or base_url)
        if prefix.startswith('/') or '..' in prefix.split('/') or timeout <= 0:
            raise ValueError('Prefixo ou timeout inválido.')
        self.prefix = prefix.rstrip('/') + '/' if prefix else ''
        self.allowed = allowed
        context = ssl.create_default_context()
        proxies = getproxies()
        self.pool = _https_pool(self.base_url, proxies, context)
        # Listing can have a different origin, with a different NO_PROXY rule.
        self._listing_pool = (
            _https_pool(self.listing_url, proxies, context)
            if urlsplit(self.listing_url).netloc != urlsplit(self.base_url).netloc
            else None
        )
        self.timeout = urllib3.Timeout(connect=timeout, read=timeout)
        self._versions: dict[str, RemoteValidators] = {}

    def url(self, name: str) -> str:
        """URL real, com nome escapado para não injetar consultas."""
        check_name(name, None)
        return self.base_url + '/' + quote(name, safe='')

    def _request(
        self,
        method: str,
        url: str,
        *,
        fields: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> urllib3.response.BaseHTTPResponse:
        try:
            pool = self._listing_pool if url == self.listing_url and self._listing_pool is not None else self.pool
            record_network('http')
            response = pool.request(
                method,
                url,
                timeout=self.timeout,
                retries=False,
                redirect=False,
                preload_content=False,
                fields=fields,
                headers=headers,
            )
        except urllib3.exceptions.HTTPError as exc:
            raise SourceConnectionError('A fonte HTTPS não respondeu.') from exc
        if response.status not in {200, 206}:
            status = response.status
            response.close()
            response.release_conn()
            if status == 404:
                raise SourceUnavailableError('Arquivo ou inventário HTTPS ausente.')
            if status == 412:
                raise SourceIntegrityError('A versão HTTPS mudou antes da transferência.')
            if status in {401, 403} or 300 <= status < 400:
                raise GatewayError(f'Acesso HTTPS encerrado: HTTP {status}.')
            if status >= 500 or status in {408, 429}:
                raise SourceConnectionError(f'A fonte HTTPS está indisponível: HTTP {status}.')
            raise GatewayError(f'Resposta HTTPS inesperada: HTTP {status}.')
        return response

    @staticmethod
    def _release(response: urllib3.response.BaseHTTPResponse) -> None:
        response.close()
        response.release_conn()

    def list_names(self, pattern: str) -> list[str]:
        """Consulta todas as páginas do prefixo, sem tratar acesso recusado como vazio."""
        names: set[str] = set()
        literal = re.split(r'[*?\[]', pattern, maxsplit=1)[0]
        query_prefix = self.prefix + literal
        token: str | None = None
        seen: set[str] = set()
        while True:
            fields = {'list-type': '2', 'prefix': query_prefix}
            if token is not None:
                fields['continuation-token'] = token
            response = self._request('GET', self.listing_url, fields=fields)
            try:
                data = response.read(4 * 1024**2 + 1)
                if len(data) > 4 * 1024**2:
                    raise SourceIntegrityError('Página do inventário HTTPS acima do limite.')
                root = ElementTree.fromstring(data)
                if root.tag.rsplit('}', 1)[-1] != 'ListBucketResult' or root.findtext('{*}IsTruncated') not in {
                    'true',
                    'false',
                }:
                    raise SourceIntegrityError('Resposta não é um inventário S3 completo.')
                for item in root.findall('{*}Contents/{*}Key'):
                    key = item.text or ''
                    if not key.startswith(self.prefix):
                        raise SourceIntegrityError('Inventário fora do prefixo solicitado.')
                    name = key[len(self.prefix) :]
                    if name and '/' not in name and fnmatch.fnmatchcase(name, pattern):
                        check_name(name, None)
                        names.add(name)
                if root.findtext('{*}IsTruncated') != 'true':
                    return sorted(names)
                token = root.findtext('{*}NextContinuationToken')
                if not token or token in seen:
                    raise SourceIntegrityError('Paginação HTTPS sem progresso.')
                seen.add(token)
            except (ElementTree.ParseError, urllib3.exceptions.HTTPError) as exc:
                raise SourceIntegrityError('Inventário HTTPS inválido ou interrompido.') from exc
            finally:
                self._release(response)

    def metadata(self, name: str) -> RemoteValidators:
        """HEAD da versão: data original vem só de x-amz-meta-mtime."""
        check_name(name, self.allowed)
        response = self._request('HEAD', self.url(name))
        try:
            try:
                size = int(response.headers['Content-Length'])
                if size < 0:
                    raise ValueError
            except (KeyError, ValueError) as exc:
                raise SourceIntegrityError('Tamanho HTTPS ausente ou inválido.') from exc
            etag = response.headers.get('ETag')
            if not etag:
                raise SourceIntegrityError('ETag HTTPS ausente: não é possível fixar a versão.')
            validators = RemoteValidators(
                modified=_source_time(response.headers.get('x-amz-meta-mtime')),
                size=size,
                etag=etag,
                version_id=response.headers.get('x-amz-version-id'),
                integrity_method='md5_etag' if _MD5.fullmatch(etag.strip('"')) else 'size_only',
            )
            self._versions[name] = validators
            return validators
        finally:
            self._release(response)

    def _get(self, name: str, validators: RemoteValidators, **headers: str) -> urllib3.response.BaseHTTPResponse:
        headers['If-Match'] = validators.etag or ''
        fields = {'versionId': validators.version_id} if validators.version_id else None
        response = self._request('GET', self.url(name), headers=headers, fields=fields)
        if response.headers.get('ETag') != validators.etag or (
            validators.version_id and response.headers.get('x-amz-version-id') != validators.version_id
        ):
            self._release(response)
            raise SourceIntegrityError('A identidade da versão HTTPS diverge do HEAD.')
        return response

    def download(self, name: str, receive: Callable[[bytes], None]) -> None:
        """Confere tamanho e MD5 quando ETag simples; multipart registra só tamanho."""
        check_name(name, self.allowed)
        validators = self._versions.pop(name, None) or self.metadata(name)
        self._versions.pop(name, None)
        response = self._get(name, validators)
        digest = hashlib.md5(usedforsecurity=False)
        total = 0
        try:
            while True:
                try:
                    block = response.read(BLOCK_SIZE)
                except urllib3.exceptions.HTTPError as exc:
                    raise SourceConnectionError('Transferência HTTPS interrompida.') from exc
                if not block:
                    break
                total += len(block)
                if validators.size is not None and total > validators.size:
                    raise SourceIntegrityError('Download HTTPS excedeu o tamanho anunciado.')
                digest.update(block)
                receive(block)
            if total != validators.size:
                raise SourceIntegrityError('Download HTTPS truncado.')
            if (
                validators.integrity_method == 'md5_etag'
                and digest.hexdigest() != (validators.etag or '').strip('"').lower()
            ):
                raise SourceIntegrityError('MD5 do download HTTPS diverge do ETag.')
        finally:
            self._release(response)

    def read_range(self, name: str, start: int, end: int) -> bytes:
        """Lê faixa exata da versão fixada, exigindo Content-Range correto."""
        if start < 0 or end < start:
            raise ValueError('Faixa inválida.')
        validators = self.metadata(name)
        self._versions.pop(name, None)
        response = self._get(name, validators, Range=f'bytes={start}-{end}')
        try:
            expected = end - start + 1
            if (
                response.status != 206
                or response.headers.get('Content-Range') != f'bytes {start}-{end}/{validators.size}'
            ):
                raise SourceIntegrityError('Faixa HTTPS não respeitada.')
            data = response.read(expected + 1)
            if len(data) != expected:
                raise SourceIntegrityError('Faixa HTTPS curta ou excedente.')
            return data
        except urllib3.exceptions.HTTPError as exc:
            raise SourceConnectionError('Faixa HTTPS interrompida.') from exc
        finally:
            self._release(response)
