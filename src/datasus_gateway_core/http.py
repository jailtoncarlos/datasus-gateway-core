"""HTTP de leitura para fontes públicas, independente do espelho DATASUS."""

import hashlib
import io
import math
import os
import re
import ssl
import tempfile
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from types import MappingProxyType
from typing import IO, Literal
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import getproxies, parse_http_list, proxy_bypass

import urllib3

from datasus_gateway_core._network_metrics import record_network
from datasus_gateway_core.errors import (
    GatewayError,
    SourceConnectionError,
    SourceIntegrityError,
    SourceUnavailableError,
)
from datasus_gateway_core.transport import BLOCK_SIZE

type Query = Mapping[str, str] | Sequence[tuple[str, str]]
type Freshness = Literal['network', 'cache', 'revalidated', 'stale']
Origin = tuple[str, str, int]

# Cabeçalhos de representação que um chamador pode usar no cache público.
_PUBLIC_HEADERS = frozenset({'accept', 'accept-encoding', 'accept-language', 'content-type', 'user-agent'})
_SECRET_NAME = re.compile(r'(?i)(token|secret|password|passwd|credential|signature|api.?key|auth|session|cookie)')
_CONDITIONAL_HEADERS = frozenset(
    {'if-match', 'if-none-match', 'if-modified-since', 'if-unmodified-since', 'if-range', 'range'}
)
_HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9a-z-]+")
_FORBIDDEN_HEADERS = frozenset({'host', 'transfer-encoding', 'content-length', 'connection', 'proxy-authorization'})
_ENTITY_TAG = re.compile(r'"[\x21\x23-\x7e\x80-\xff]*"')


def _origin(url: str) -> Origin:
    if any(ord(char) <= 32 or ord(char) == 127 for char in url) or '\\' in url or '#' in url:
        raise ValueError('URL HTTP inválida.')
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {'http', 'https'}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port == 0
    ):
        raise ValueError('Exige URL HTTP(S) absoluta sem credenciais ou fragmento.')
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)


def _strong_etag(value: str | None) -> str | None:
    return value if value is not None and _ENTITY_TAG.fullmatch(value) else None


def _http_date(value: str | None) -> datetime | None:
    if value:
        try:
            instant = parsedate_to_datetime(value)
            return instant.astimezone(UTC) if instant.tzinfo else None
        except (ValueError, TypeError, OverflowError):
            pass
    return None


def _seconds(value: str | None) -> int | None:
    if value and re.fullmatch(r'[0-9]{1,15}', value):
        return int(value)
    return None


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class HttpPolicy:
    """Política por fonte, com origens exatas e limites de rede e cache."""

    allowed_origins: tuple[str, ...]
    allow_http: bool = False
    connect_timeout: float = 10
    read_timeout: float = 30
    pool_size: int = 8
    attempts: int = 4
    backoff: float = 0.5
    max_backoff: float = 60
    max_redirects: int = 0
    max_request_bytes: int = 1024**2
    max_response_bytes: int = 8 * 1024**2
    cache_entries: int = 64
    cache_max_bytes: int = 512 * 1024
    cache_ttl: int = 300
    stale_if_error: int = 0
    sleep: Callable[[float], None] = field(default=time.sleep, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Valida limites e autorização para HTTP legado."""
        if not self.allowed_origins:
            raise ValueError('Configure ao menos uma origem HTTP.')
        for url in self.allowed_origins:
            scheme, _, _ = _origin(url)
            parsed = urlsplit(url)
            if parsed.path not in {'', '/'} or '?' in url or (scheme == 'http' and not self.allow_http):
                raise ValueError('Origem HTTP(S) inválida ou HTTP legado não autorizado.')
        if (
            any(not math.isfinite(n) or n <= 0 for n in (self.connect_timeout, self.read_timeout))
            or any(not math.isfinite(n) or n < 0 for n in (self.backoff, self.max_backoff))
            or any(
                type(n) is not int or n < 1
                for n in (self.pool_size, self.attempts, self.max_request_bytes, self.max_response_bytes)
            )
            or any(
                type(n) is not int or n < 0
                for n in (
                    self.max_redirects,
                    self.cache_entries,
                    self.cache_max_bytes,
                    self.cache_ttl,
                    self.stale_if_error,
                )
            )
            or self.cache_ttl > 31_536_000
            or self.stale_if_error > 31_536_000
        ):
            raise ValueError('Limites HTTP inválidos.')


@dataclass(frozen=True)
class HttpResponse:
    """Resposta completa até o teto solicitado, com estado de frescor explícito.

    Os nomes dos cabeçalhos são normalizados em minúsculas. Uma resposta
    revalidada mantém fetched_at do corpo e registra a confirmação em validated_at.
    """

    status: int
    headers: Mapping[str, str]
    body: bytes
    url: str
    fetched_at: datetime
    validated_at: datetime
    freshness: Freshness = 'network'


@dataclass(frozen=True)
class HttpDownload:
    """Identidade e verificações do original completo, já gravado atomicamente."""

    path: Path
    sha256: str
    size: int
    url: str
    etag: str | None
    last_modified: str | None
    version_id: str | None
    verification: tuple[str, ...]
    fetched_at: datetime


class HttpStatusError(GatewayError):
    """Status HTTP terminal, inclusive acesso recusado e método indisponível."""

    def __init__(self, status: int) -> None:
        """Preserva o status sem incluir URL, corpo de resposta ou cabeçalhos."""
        self.status = status
        super().__init__(f'Resposta HTTP inesperada: {status}.')


class _TransientHttpError(SourceConnectionError):
    def __init__(self, status: int, retry_after: str | None) -> None:
        self.status = status
        self.retry_after = retry_after
        super().__init__(f'Fonte temporariamente indisponível: HTTP {status}.')


@dataclass(frozen=True)
class _CacheEntry:
    response: HttpResponse
    expires_at: datetime
    stale_until: datetime


def _directives(value: str) -> dict[str, str]:
    result = {}
    for item in parse_http_list(value):
        name, _, arg = item.strip().partition('=')
        name = name.lower()
        if name in result:
            # Diretivas duplicadas são ambíguas: não reutilizar.
            return {'no-store': ''}
        result[name] = arg.strip().strip('"')
    return result


def _cache_entry(response: HttpResponse, policy: HttpPolicy) -> _CacheEntry | None:
    headers = response.headers
    directives = _directives(headers.get('cache-control', ''))
    if (
        response.status != 200
        or directives.get('public') != ''
        or 'private' in directives
        or 'no-store' in directives
        or 'set-cookie' in headers
        or '*' in headers.get('vary', '')
        or not policy.cache_entries
        or len(response.body) > policy.cache_max_bytes
    ):
        return None
    now = response.validated_at
    parsed_date = _http_date(headers.get('date'))
    if 'date' in headers and parsed_date is None:
        return None
    server_date = parsed_date or now
    if 'age' in headers and _seconds(headers['age']) is None:
        return None
    age = max(_seconds(headers.get('age')) or 0, (now - server_date).total_seconds(), 0)
    lifetime = _seconds(directives.get('max-age'))
    if 'max-age' in directives and lifetime is None:
        return None
    if lifetime is None:
        expires = _http_date(headers.get('expires'))
        lifetime = max(0, int((expires - server_date).total_seconds())) if expires else 0
    ttl = min(float(lifetime), policy.cache_ttl)
    if 'no-cache' in directives:
        ttl = 0
    expires_at = now + timedelta(seconds=max(-31_536_000, ttl - age))
    stale = 0 if {'no-cache', 'must-revalidate', 'proxy-revalidate'} & directives.keys() else policy.stale_if_error
    announced_stale = _seconds(directives.get('stale-if-error'))
    if 'stale-if-error' in directives:
        stale = min(stale, announced_stale or 0)
    return _CacheEntry(response, expires_at, expires_at + timedelta(seconds=stale))


def _cache_key(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> str:
    digest = hashlib.sha256()
    for part in (method.encode(), url.encode(), repr(sorted(headers.items())).encode(), body or b''):
        digest.update(len(part).to_bytes(8, 'big'))
        digest.update(part)
    return digest.hexdigest()


def _response_headers(response: urllib3.BaseHTTPResponse) -> Mapping[str, str]:
    # HTTPHeaderDict retorna valores combinados, inclusive cabeçalhos repetidos.
    return MappingProxyType({name.lower(): response.headers[name] for name in response.headers})


def _content_length(headers: Mapping[str, str]) -> int | None:
    if 'content-length' not in headers:
        return None
    length = _seconds(headers['content-length'])
    if length is None or 'transfer-encoding' in headers:
        raise SourceIntegrityError('Comprimento HTTP inválido ou ambíguo.')
    return length


def _copy(
    response: urllib3.BaseHTTPResponse,
    target: IO[bytes],
    headers: Mapping[str, str],
    max_bytes: int,
) -> tuple[int, str]:
    if headers.get('content-encoding', 'identity').lower() != 'identity':
        raise SourceIntegrityError('Fonte não respeitou Accept-Encoding: identity.')
    if headers.get('transfer-encoding', 'chunked').lower() != 'chunked':
        raise SourceIntegrityError('Codificação de transferência HTTP não suportada.')
    announced = _content_length(headers)
    if announced is not None and announced > max_bytes:
        raise SourceIntegrityError('Resposta HTTP acima do limite de bytes.')
    total = 0
    digest = hashlib.sha256()
    while True:
        try:
            block = response.read(min(BLOCK_SIZE, max_bytes - total + 1), decode_content=False)
        except (urllib3.exceptions.HTTPError, EOFError) as exc:
            raise SourceConnectionError('Leitura HTTP interrompida.') from exc
        if not block:
            break
        total += len(block)
        if total > max_bytes or (announced is not None and total > announced):
            raise SourceIntegrityError('Resposta HTTP excedeu o tamanho permitido.')
        target.write(block)
        digest.update(block)
    if announced is not None and announced != total:
        raise SourceConnectionError('Leitura HTTP truncada.')
    return total, digest.hexdigest()


class HttpClient:
    """Cliente HTTP com pool reutilizável, sem sessão de cookies ou cache global.

    O cliente pode ser compartilhado entre threads. O encerramento deve ocorrer
    depois de os consumidores concluírem suas chamadas.
    """

    def __init__(self, policy: HttpPolicy) -> None:
        """Configura um pool TLS verificado por origem, respeitando NO_PROXY."""
        self.policy = policy
        context = ssl.create_default_context()
        proxies = getproxies()
        self._pools: dict[Origin, urllib3.PoolManager] = {}
        for url in policy.allowed_origins:
            origin = _origin(url)
            proxy = proxies.get(origin[0])
            if proxy and not proxy_bypass(urlsplit(url).netloc):
                pool: urllib3.PoolManager = urllib3.ProxyManager(
                    proxy, ssl_context=context, proxy_ssl_context=context, maxsize=policy.pool_size, block=True
                )
            else:
                pool = urllib3.PoolManager(ssl_context=context, maxsize=policy.pool_size, block=True)
            self._pools[origin] = pool
        self._cache: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._cache_lock = threading.Lock()
        self._closed = False

    def __enter__(self) -> 'HttpClient':
        """Permite delimitar a vida útil dos pools."""
        return self

    def __exit__(self, *_: object) -> None:
        """Fecha os pools ao deixar o contexto."""
        self.close()

    def close(self) -> None:
        """Libera conexões e cache de respostas."""
        self._closed = True
        for pool in self._pools.values():
            pool.clear()
        with self._cache_lock:
            self._cache.clear()

    def _url(self, url: str, params: Query | None = None) -> str:
        if self._closed:
            raise RuntimeError('Cliente HTTP encerrado.')
        if _origin(url) not in self._pools:
            raise ValueError('Origem HTTP não autorizada.')
        if params:
            parsed = urlsplit(url)
            query = '&'.join(filter(None, (parsed.query, urlencode(params))))
            return urlunsplit(parsed._replace(query=query))
        return url

    def _headers(self, url: str, headers: Mapping[str, str] | None) -> dict[str, str]:
        values = {}
        for name, value in (headers or {}).items():
            name = name.lower()
            if (
                not _HEADER_NAME.fullmatch(name)
                or name in values
                or any(ord(c) < 32 or ord(c) > 255 or ord(c) == 127 for c in value)
            ):
                raise ValueError('Cabeçalho HTTP inválido ou duplicado.')
            values[name] = value
        if _FORBIDDEN_HEADERS & values.keys():
            raise ValueError('Cabeçalho de transporte reservado.')
        if urlsplit(url).scheme == 'http' and set(values) - (_PUBLIC_HEADERS | _CONDITIONAL_HEADERS):
            raise ValueError('HTTP legado aceita somente cabeçalhos públicos de representação e validação.')
        if urlsplit(url).scheme == 'http' and any(
            _SECRET_NAME.search(name) for name, _ in parse_qsl(urlsplit(url).query)
        ):
            raise ValueError('HTTP legado não admite parâmetros de credenciais.')
        if values.get('accept-encoding', 'identity').lower() != 'identity':
            raise ValueError('Exige codificação identity para verificar os bytes.')
        values['accept-encoding'] = 'identity'
        return values

    def _retry[T](self, action: Callable[[], T]) -> T:
        delay = min(self.policy.backoff, self.policy.max_backoff)
        for attempt in range(self.policy.attempts):
            try:
                return action()
            except SourceConnectionError as exc:
                if attempt + 1 == self.policy.attempts:
                    raise
                wait = delay
                if isinstance(exc, _TransientHttpError):
                    seconds = _seconds(exc.retry_after)
                    date = _http_date(exc.retry_after) if seconds is None else None
                    if seconds is not None:
                        wait = max(wait, seconds)
                    elif date is not None:
                        wait = max(wait, (date - _now()).total_seconds())
                self.policy.sleep(min(wait, self.policy.max_backoff))
                delay = min(delay * 2, self.policy.max_backoff)
        raise AssertionError('Política sem tentativas.')

    @contextmanager
    def _open(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        statuses: set[int],
    ) -> Iterator[tuple[urllib3.BaseHTTPResponse, str]]:
        for redirect in range(self.policy.max_redirects + 1):
            try:
                record_network('http')
                response = self._pools[_origin(url)].request(
                    method,
                    url,
                    headers=headers,
                    body=body,
                    retries=False,
                    redirect=False,
                    preload_content=False,
                    decode_content=False,
                    timeout=urllib3.Timeout(connect=self.policy.connect_timeout, read=self.policy.read_timeout),
                    pool_timeout=self.policy.connect_timeout,
                )
            except urllib3.exceptions.SSLError as exc:
                raise SourceIntegrityError('Verificação TLS falhou.') from exc
            except urllib3.exceptions.ProxyError as exc:
                if isinstance(exc.original_error, (urllib3.exceptions.SSLError, ssl.SSLError)):
                    raise SourceIntegrityError('Verificação TLS do proxy falhou.') from exc
                raise SourceConnectionError('Proxy HTTP não respondeu.') from exc
            except (urllib3.exceptions.HTTPError, EOFError) as exc:
                raise SourceConnectionError('Fonte HTTP não respondeu.') from exc
            try:
                status = response.status
                if status in statuses:
                    yield response, url
                    return
                if status in {301, 302, 303, 307, 308} and redirect < self.policy.max_redirects:
                    location = response.headers.get('location')
                    if method not in {'GET', 'HEAD'} or not location:
                        raise HttpStatusError(status)
                    try:
                        target = urljoin(url, location)
                        target_origin = _origin(target)
                    except ValueError as exc:
                        raise HttpStatusError(status) from exc
                    if target_origin != _origin(url):
                        raise HttpStatusError(status)
                    url = self._url(target)
                    continue
                if status in {404, 410}:
                    raise SourceUnavailableError(f'Recurso HTTP ausente: {status}.')
                if status == 412:
                    raise SourceIntegrityError('A versão HTTP mudou antes da transferência.')
                if status in {408, 429} or (500 <= status <= 599 and not (method == 'HEAD' and status == 501)):
                    raise _TransientHttpError(status, response.headers.get('retry-after'))
                raise HttpStatusError(status)
            finally:
                response.close()
                response.release_conn()

    def _limit(self, max_bytes: int | None) -> int:
        limit = self.policy.max_response_bytes if max_bytes is None else max_bytes
        if type(limit) is not int or limit <= 0:
            raise ValueError('Teto de resposta HTTP deve ser positivo.')
        return limit

    def _small(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None, limit: int, revalidate: bool
    ) -> HttpResponse:
        statuses = {200, 204, 304} if revalidate else {200, 204}
        with self._open(method, url, headers, body, statuses) as (response, final_url):
            received = _response_headers(response)
            target = io.BytesIO()
            if method != 'HEAD' and response.status not in {204, 304}:
                _copy(response, target, received, limit)
            else:
                _content_length(received)
                # Uma leitura vazia permite ao urllib3 devolver a conexão ao pool.
                # Em 204/304 com Transfer-Encoding, http.client pode tentar ler chunks
                # mesmo sem corpo. Nesse caso, o encerramento em _open descarta a conexão.
                if method == 'HEAD' or 'transfer-encoding' not in received:
                    try:
                        unexpected = response.read(1, decode_content=False)
                    except (urllib3.exceptions.HTTPError, EOFError) as exc:
                        raise SourceConnectionError('Leitura HTTP interrompida.') from exc
                    if unexpected:
                        raise SourceIntegrityError('Resposta HTTP sem corpo retornou bytes.')
            now = _now()
            return HttpResponse(response.status, received, target.getvalue(), final_url, now, now)

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Query | None = None,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        read_only: bool = False,
        max_bytes: int | None = None,
        refresh: bool = False,
        use_cache: bool = False,
    ) -> HttpResponse:
        """GET/HEAD ou POST de leitura explícita, com repetição da resposta inteira.

        O cache é opt-in por chamada e exige Cache-Control: public. O chamador
        deve fornecer somente consultas públicas, sem credenciais no corpo/URL.
        """
        method = method.upper()
        if method not in {'GET', 'HEAD', 'POST'} or (method == 'POST' and not read_only):
            raise ValueError('Somente GET, HEAD e POST explicitamente de leitura são permitidos.')
        if body is not None and (method != 'POST' or not isinstance(body, bytes)):
            raise ValueError('Somente POST de leitura admite corpo bytes repetível.')
        if body is not None and len(body) > self.policy.max_request_bytes:
            raise ValueError('Corpo da consulta HTTP acima do limite de bytes.')
        url = self._url(url, params)
        values = self._headers(url, headers)
        limit = self._limit(max_bytes)
        cache_allowed = (
            use_cache
            and self.policy.cache_entries > 0
            and set(values) <= _PUBLIC_HEADERS
            and not any(_SECRET_NAME.search(name) for name, _ in parse_qsl(urlsplit(url).query))
        )
        key = _cache_key(method, url, values, body) if cache_allowed else None
        entry = None
        if key is not None:
            with self._cache_lock:
                entry = self._cache.get(key)
                if entry:
                    self._cache.move_to_end(key)
        if entry and len(entry.response.body) > limit:
            entry = None
        if entry and not refresh and _now() < entry.expires_at:
            return replace(entry.response, freshness='cache')
        # Condicionais só têm semântica 304 em GET/HEAD. POST é reconsultado.
        if entry and method in {'GET', 'HEAD'} and entry.response.url == url:
            etag = entry.response.headers.get('etag')
            modified = entry.response.headers.get('last-modified')
            if etag is not None and _strong_etag(etag.removeprefix('W/')):
                values['if-none-match'] = etag
            elif modified is not None and _http_date(modified) is not None:
                values['if-modified-since'] = modified
        revalidate = method in {'GET', 'HEAD'} and ('if-none-match' in values or 'if-modified-since' in values)
        try:
            response = self._retry(lambda: self._small(method, url, values, body, limit, revalidate))
            if response.status == 304 and entry is not None:
                if response.url != entry.response.url:
                    raise SourceIntegrityError('Revalidação HTTP sem representação correspondente.')
                original = entry.response
                if (
                    response.headers.get('etag')
                    and original.headers.get('etag')
                    and response.headers['etag'].removeprefix('W/') != original.headers['etag'].removeprefix('W/')
                ):
                    raise SourceIntegrityError('ETag diverge da representação revalidada.')
                announced = _content_length(response.headers)
                if method == 'GET' and announced is not None and announced != len(original.body):
                    raise SourceIntegrityError('Comprimento diverge da representação revalidada.')
                new_headers = dict(original.headers)
                # Date/Age de uma resposta anterior não representam a revalidação.
                new_headers.pop('date', None)
                new_headers.pop('age', None)
                new_headers.update(response.headers)
                response = replace(
                    original,
                    headers=MappingProxyType(new_headers),
                    validated_at=response.validated_at,
                    freshness='revalidated',
                )
        except SourceConnectionError:
            if entry and _now() < entry.stale_until and self.policy.stale_if_error:
                return replace(entry.response, freshness='stale')
            raise
        except (HttpStatusError, SourceUnavailableError, SourceIntegrityError):
            if key is not None:
                with self._cache_lock:
                    if self._cache.get(key) is entry:
                        self._cache.pop(key, None)
            raise
        if key is not None:
            updated = _cache_entry(response, self.policy) if response.url == url else None
            with self._cache_lock:
                existing = self._cache.get(key)
                # O 304 confirma somente a representação usada na consulta condicional.
                if response.freshness == 'revalidated' and existing is not entry:
                    return response
                if existing is None or existing.response.validated_at <= response.validated_at:
                    self._cache.pop(key, None)
                    if updated:
                        self._cache[key] = updated
                    while len(self._cache) > self.policy.cache_entries:
                        self._cache.popitem(last=False)
        return response

    def get(
        self,
        url: str,
        *,
        params: Query | None = None,
        headers: Mapping[str, str] | None = None,
        max_bytes: int | None = None,
        refresh: bool = False,
        use_cache: bool = False,
    ) -> HttpResponse:
        """Atalho para GET de leitura."""
        return self.request(
            'GET', url, params=params, headers=headers, max_bytes=max_bytes, refresh=refresh, use_cache=use_cache
        )

    def head(
        self,
        url: str,
        *,
        params: Query | None = None,
        headers: Mapping[str, str] | None = None,
        refresh: bool = False,
        use_cache: bool = False,
    ) -> HttpResponse:
        """Atalho para HEAD de metadados."""
        return self.request('HEAD', url, params=params, headers=headers, refresh=refresh, use_cache=use_cache)

    def download(
        self,
        url: str,
        destination: Path,
        *,
        params: Query | None = None,
        headers: Mapping[str, str] | None = None,
        max_bytes: int,
        expected_sha256: str | None = None,
        expected_etag: str | None = None,
        expected_version: str | None = None,
        validate: Callable[[Path], None] | None = None,
    ) -> HttpDownload:
        """Adquire original inteiro, verifica e troca destino só após sucesso.

        HEAD fixa ETag forte e versão publicada quando disponíveis. Se HEAD não
        for implementado, o GET integral continua permitido. Cada tentativa
        usa um temporário distinto. O callback valida formato sem alterar bytes.
        """
        url = self._url(url, params)
        values = self._headers(url, headers)
        limit = self._limit(max_bytes)
        if expected_etag is not None and not _strong_etag(expected_etag):
            raise ValueError('ETag esperado precisa ser forte.')
        if expected_sha256 is not None and not re.fullmatch(r'[0-9a-fA-F]{64}', expected_sha256):
            raise ValueError('SHA-256 esperado inválido.')
        if _CONDITIONAL_HEADERS & values.keys():
            raise ValueError('Condicionais de download são controladas pelo cliente.')
        metadata = None
        try:
            metadata = self.head(url, headers=values)
        except HttpStatusError as exc:
            if exc.status not in {405, 501}:
                raise
        if metadata:
            etag = _strong_etag(metadata.headers.get('etag'))
            version = metadata.headers.get('x-amz-version-id')
            if (expected_etag and etag and expected_etag != etag) or (
                expected_version and version and expected_version != version
            ):
                raise SourceIntegrityError('Metadados iniciais divergem da versão esperada.')
            expected_etag = expected_etag or etag
            expected_version = expected_version or version
            size = _content_length(metadata.headers)
            if size is not None and size > limit:
                raise SourceIntegrityError('Original HTTP acima do limite de bytes.')
        if expected_etag:
            values['if-match'] = expected_etag

        def acquire() -> HttpDownload:
            tmp: Path | None = None
            try:
                with self._open('GET', url, values, None, {200}) as (response, final_url):
                    received = _response_headers(response)
                    etag = received.get('etag')
                    version = received.get('x-amz-version-id')
                    if expected_etag and etag != expected_etag or expected_version and version != expected_version:
                        raise SourceIntegrityError('Original HTTP diverge da versão fixada.')
                    if metadata and (expected_etag or expected_version) and final_url != metadata.url:
                        raise SourceIntegrityError('URL final diverge dos metadados da versão fixada.')
                    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.http-', delete=False) as handle:
                        tmp = Path(handle.name)
                        size, digest = _copy(response, handle.file, received, limit)
                        handle.flush()
                        os.fsync(handle.fileno())
                    if metadata and (expected_etag or expected_version):
                        announced = _content_length(metadata.headers)
                        if announced is not None and size != announced:
                            raise SourceIntegrityError('Tamanho diverge da versão fixada no HEAD.')
                    if expected_sha256 and digest != expected_sha256.lower():
                        raise SourceIntegrityError('SHA-256 do original diverge do esperado.')
                    checks = ['sha256']
                    if _content_length(received) is not None:
                        checks.append('content-length')
                    if expected_etag:
                        checks.append('strong-etag')
                    if expected_version:
                        checks.append('version-id')
                    if expected_sha256:
                        checks.append('expected-sha256')
                    if validate is not None:
                        try:
                            validate(tmp)
                        except SourceConnectionError as exc:
                            raise SourceIntegrityError('Validador local do original HTTP falhou.') from exc
                        with tmp.open('rb') as verified:
                            if hashlib.file_digest(verified, 'sha256').hexdigest() != digest:
                                raise SourceIntegrityError('Validador alterou o original HTTP.')
                        checks.append('content')
                    os.replace(tmp, destination)
                    return HttpDownload(
                        destination,
                        digest,
                        size,
                        final_url,
                        etag,
                        received.get('last-modified'),
                        version,
                        tuple(checks),
                        _now(),
                    )
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)

        return self._retry(acquire)

    def read_range(
        self,
        url: str,
        start: int,
        end: int,
        *,
        total_size: int,
        expected_etag: str,
        expected_version: str | None = None,
        params: Query | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> bytes:
        """Lê uma faixa apenas de uma versão forte com Content-Range confirmado."""
        if not (0 <= start <= end < total_size) or not _strong_etag(expected_etag):
            raise ValueError('Faixa inválida ou ETag forte ausente.')
        size = end - start + 1
        if size > self.policy.max_response_bytes:
            raise SourceIntegrityError('Faixa HTTP acima do limite de bytes.')
        url = self._url(url, params)
        values = self._headers(url, headers)
        if _CONDITIONAL_HEADERS & values.keys():
            raise ValueError('Condicionais de faixa são controladas pelo cliente.')
        values.update({'range': f'bytes={start}-{end}', 'if-match': expected_etag})

        def acquire() -> bytes:
            try:
                with self._open('GET', url, values, None, {206}) as (response, _):
                    received = _response_headers(response)
                    if (
                        received.get('etag') != expected_etag
                        or expected_version
                        and received.get('x-amz-version-id') != expected_version
                        or received.get('content-range') != f'bytes {start}-{end}/{total_size}'
                    ):
                        raise SourceIntegrityError('Versão ou Content-Range divergente.')
                    target = io.BytesIO()
                    copied, _ = _copy(response, target, received, size)
                    if copied != size:
                        raise SourceConnectionError('Faixa HTTP truncada.')
                    return target.getvalue()
            except HttpStatusError as exc:
                if exc.status in {200, 416}:
                    raise SourceIntegrityError('Fonte não confirmou a faixa solicitada.') from exc
                raise

        return self._retry(acquire)
