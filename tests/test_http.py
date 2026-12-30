"""Contrato HTTP comum: falhas de rede, conteúdo, versão, cache e isolamento."""

import hashlib
import io
import json
import shutil
import ssl
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import urllib3

import datasus_gateway_core
from datasus_gateway_core import (
    HttpClient,
    HttpDownload,
    HttpPolicy,
    HttpResponse,
    HttpStatusError,
    SourceConnectionError,
    SourceIntegrityError,
    SourceUnavailableError,
    http,
)

URL = 'https://public.example.test/data'
BODY = b'header;value\nitem;4\n'
ETAG = '"strong-1"'


class Response:
    def __init__(self, body=b'', status=200, headers=None, *, failure=None):
        self.body = io.BytesIO(body)
        self.status = status
        self.headers = urllib3.HTTPHeaderDict(headers or {})
        self.failure = failure
        self.closed = False
        self.released = False

    def read(self, amount, **kwargs):
        result = self.body.read(amount)
        if not result and self.failure:
            raise self.failure
        return result

    def close(self):
        self.closed = True

    def release_conn(self):
        self.released = True


class Pool:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        response = self.results.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def clear(self):
        pass


@pytest.fixture
def make_client(monkeypatch):
    clients = []

    def make(*results, **policy):
        waits = []
        client = HttpClient(HttpPolicy(('https://public.example.test',), sleep=waits.append, **policy))
        pool = Pool(*results)
        monkeypatch.setitem(client._pools, ('https', 'public.example.test', 443), pool)
        clients.append(client)
        return client, pool, waits

    yield make
    for client in clients:
        client.close()


def test_public_exports():
    for cls in (HttpClient, HttpPolicy, HttpResponse, HttpDownload, HttpStatusError):
        assert getattr(datasus_gateway_core, cls.__name__) is cls
        assert cls.__name__ in datasus_gateway_core.__all__


def test_methods_query_headers_limits_and_transport_options(make_client):
    response = Response(b'{}', headers={'Content-Length': '2', 'Content-Type': 'application/json'})
    client, pool, _ = make_client(response, Response(headers={'Content-Length': '500'}))
    result = client.request(
        'POST',
        URL + '?fixed=1',
        params=[('q', 'ação'), ('q', 'two')],
        headers={'Content-Type': 'application/json'},
        body=b'{"read":true}',
        read_only=True,
        max_bytes=2,
    )
    method, url, kwargs = pool.calls[0]
    assert method == 'POST' and parse_qs(urlsplit(url).query) == {'fixed': ['1'], 'q': ['ação', 'two']}
    assert kwargs['body'] == b'{"read":true}'
    assert kwargs['headers'] == {'content-type': 'application/json', 'accept-encoding': 'identity'}
    assert kwargs['retries'] is False and kwargs['redirect'] is False
    assert kwargs['timeout'].connect_timeout == 10 and kwargs['timeout'].read_timeout == 30
    assert kwargs['pool_timeout'] == 10
    assert result.status == 200 and json.loads(result.body) == {}
    assert result.headers['content-type'] == 'application/json' and result.freshness == 'network'
    assert response.closed and response.released
    assert client.head(URL).body == b''
    for method in ('PUT', 'DELETE', 'POST', 'PATCH'):
        with pytest.raises(ValueError):
            client.request(method, URL)
    with pytest.raises(ValueError):
        client.get(URL, headers={'Host': 'another.example.test'})
    with pytest.raises(ValueError):
        client.get(URL, headers={'Authorization': 'x\r\ny'})
    with pytest.raises(ValueError):
        client.request('POST', URL, body=b'x' * (1024**2 + 1), read_only=True)
    assert len(pool.calls) == 2


def test_bodyless_read_failure_closes_connection(make_client):
    response = Response(failure=EOFError())
    client, _, _ = make_client(response, attempts=1)
    with pytest.raises(SourceConnectionError):
        client.head(URL)
    assert response.closed and response.released


def test_chunked_304_preserves_metadata_without_reading_chunks(make_client):
    response = Response(status=304, headers={'Transfer-Encoding': 'chunked'}, failure=EOFError())
    client, _, _ = make_client(response, attempts=1)
    result = client.get(URL, headers={'If-None-Match': ETAG})
    assert result.status == 304 and result.body == b''
    assert response.closed and response.released


@pytest.mark.parametrize(
    'url',
    [
        'http://public.example.test/data',
        'https://public.example.test:444/data',
        'https://user:pass@public.example.test/data',
        'https://public.example.test.evil.test/data',
        'https://public.example.test/data#fragment',
    ],
)
def test_origins_rejected_before_network(make_client, url):
    client, pool, _ = make_client()
    with pytest.raises(ValueError):
        client.get(url)
    assert not pool.calls


def test_redirect_same_origin_only_opt_in(make_client):
    client, pool, _ = make_client(
        Response(status=302, headers={'Location': '/other'}), Response(b'OK'), max_redirects=1
    )
    assert client.get(URL).url == 'https://public.example.test/other'
    assert len(pool.calls) == 2
    for location in ('http://public.example.test/other', 'https://different.example.test/other', 'https://[invalid'):
        client, pool, _ = make_client(Response(status=302, headers={'Location': location}), max_redirects=1)
        with pytest.raises(HttpStatusError):
            client.get(URL)
        assert len(pool.calls) == 1
    client, pool, _ = make_client(Response(status=302, headers={'Location': '/other'}), max_redirects=1)
    with pytest.raises(HttpStatusError):
        client.request('POST', URL, read_only=True)
    assert len(pool.calls) == 1


@pytest.mark.parametrize('status', [408, 429, 500, 502, 503, 504, 599])
def test_retry_statuses_and_retry_after_seconds(make_client, status):
    failures = [Response(status=status, headers={'Retry-After': '12'}), Response(status=status)]
    client, pool, waits = make_client(*failures, Response(BODY), max_backoff=5)
    assert client.get(URL).body == BODY
    assert waits == [5, 1]
    assert len(pool.calls) == 3 and all(r.closed and r.released for r in failures)


def test_retry_after_date_and_exhaustion(make_client, monkeypatch):
    now = datetime(2026, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(http, '_now', lambda: now)
    date = format_datetime(now + timedelta(seconds=7), usegmt=True)
    client, pool, waits = make_client(
        Response(status=429, headers={'Retry-After': date}),
        urllib3.exceptions.ReadTimeoutError(None, URL, 'timeout'),
        EOFError(),
        attempts=3,
    )
    with pytest.raises(SourceConnectionError):
        client.request('POST', URL, body=b'query', read_only=True)
    assert waits == [7, 1] and len(pool.calls) == 3


@pytest.mark.parametrize(
    ('status', 'error'),
    [
        (401, HttpStatusError),
        (403, HttpStatusError),
        (404, SourceUnavailableError),
        (410, SourceUnavailableError),
        (412, SourceIntegrityError),
        (301, HttpStatusError),
        (206, HttpStatusError),
    ],
)
def test_terminal_statuses_not_retried(make_client, status, error):
    client, pool, waits = make_client(Response(status=status))
    with pytest.raises(error):
        client.get(URL)
    assert len(pool.calls) == 1 and waits == []


def test_tls_error_not_retried(make_client):
    client, pool, waits = make_client(urllib3.exceptions.SSLError('verification failure'))
    with pytest.raises(SourceIntegrityError):
        client.get(URL)
    assert len(pool.calls) == 1 and waits == []


def test_response_and_download_retry_without_combining_bytes(make_client, tmp_path):
    partial = Response(b'old;', headers={'Content-Length': str(len(BODY))}, failure=EOFError())
    client, _, waits = make_client(partial, Response(BODY, headers={'Content-Length': str(len(BODY))}))
    assert client.get(URL).body == BODY and waits == [0.5]
    initial = Response(headers={'Content-Length': str(len(BODY)), 'ETag': ETAG, 'x-amz-version-id': 'v1'})
    partial = Response(b'old;', headers={'ETag': ETAG, 'x-amz-version-id': 'v1', 'Content-Length': str(len(BODY))})
    final = Response(
        BODY,
        headers={
            'ETag': ETAG,
            'x-amz-version-id': 'v1',
            'Content-Length': str(len(BODY)),
            'Last-Modified': 'Wed, 30 Dec 2026 00:00:00 GMT',
        },
    )
    client, pool, waits = make_client(initial, partial, final)
    target = tmp_path / 'original.csv'
    target.write_bytes(b'existing')
    publication = client.download(
        URL, target, max_bytes=100, validate=lambda p: p.read_bytes().startswith(b'header') or pytest.fail()
    )
    assert target.read_bytes() == BODY
    assert publication.sha256 == hashlib.sha256(BODY).hexdigest()
    assert publication.verification == ('sha256', 'content-length', 'strong-etag', 'version-id', 'content')
    assert publication.last_modified == 'Wed, 30 Dec 2026 00:00:00 GMT'
    assert publication.etag == ETAG and publication.version_id == 'v1'
    assert all(call[2]['headers']['if-match'] == ETAG for call in pool.calls[1:])
    assert waits == [0.5] and list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize('head', [Response(status=405), Response(headers={}), Response(headers={'ETag': 'W/"weak"'})])
def test_download_without_strong_etag_reports_only_verified_evidence(make_client, tmp_path, head):
    client, _, _ = make_client(head, Response(BODY, headers={'Content-Length': str(len(BODY))}))
    result = client.download(URL, tmp_path / 'vigitel.csv', max_bytes=100)
    assert result.verification == ('sha256', 'content-length')
    assert result.etag is None and result.version_id is None
    assert result.path.read_bytes() == BODY


@pytest.mark.parametrize(
    'headers,expected',
    [
        ({'ETag': '"changed"', 'Content-Length': str(len(BODY))}, None),
        ({'ETag': ETAG, 'Content-Length': '1000'}, None),
        ({'ETag': ETAG, 'Content-Length': str(len(BODY))}, '0' * 64),
        ({'ETag': ETAG, 'Content-Length': str(len(BODY)), 'Content-Encoding': 'gzip'}, None),
        ({'ETag': ETAG, 'Content-Length': str(len(BODY)), 'Transfer-Encoding': 'chunked'}, None),
    ],
)
def test_integrity_failures_preserve_existing_file_no_retry(make_client, tmp_path, headers, expected):
    client, pool, waits = make_client(Response(headers={'ETag': ETAG}), Response(BODY, headers=headers))
    target = tmp_path / 'data.csv'
    target.write_bytes(b'previous')
    with pytest.raises(SourceIntegrityError):
        client.download(URL, target, max_bytes=100, expected_sha256=expected)
    assert target.read_bytes() == b'previous' and len(pool.calls) == 2 and waits == []
    assert list(tmp_path.iterdir()) == [target]


def test_local_failure_and_content_validator_not_retried(make_client, tmp_path):
    client, pool, waits = make_client(Response(), Response(BODY))
    with pytest.raises(FileNotFoundError):
        client.download(URL, tmp_path / 'missing' / 'file.csv', max_bytes=100)
    assert len(pool.calls) == 2 and waits == []
    client, pool, waits = make_client(Response(), Response(BODY))
    with pytest.raises(SourceIntegrityError):
        client.download(URL, tmp_path / 'file.csv', max_bytes=100, validate=lambda p: p.write_bytes(b'changed'))
    assert len(pool.calls) == 2 and waits == [] and list(tmp_path.iterdir()) == []


def test_download_retry_exhaustion_erases_partial_and_leaves_previous(make_client, tmp_path):
    client, pool, waits = make_client(
        Response(), *[Response(b'partial', headers={'Content-Length': '100'}) for _ in range(3)], attempts=3
    )
    file = tmp_path / 'data'
    file.write_bytes(b'old')
    with pytest.raises(SourceConnectionError):
        client.download(URL, file, max_bytes=100)
    assert file.read_bytes() == b'old' and len(pool.calls) == 4 and waits == [0.5, 1]
    assert list(tmp_path.iterdir()) == [file]


def test_changed_version_id_and_same_etag_never_replaces_original(make_client, tmp_path):
    client, pool, waits = make_client(
        Response(headers={'ETag': ETAG, 'x-amz-version-id': 'v1'}),
        Response(BODY, headers={'ETag': ETAG, 'x-amz-version-id': 'v2'}),
    )
    target = tmp_path / 'original.csv'
    target.write_bytes(b'previous')
    with pytest.raises(SourceIntegrityError):
        client.download(URL, target, max_bytes=100)
    assert len(pool.calls) == 2 and waits == []
    assert target.read_bytes() == b'previous'
    assert list(tmp_path.iterdir()) == [target]


def test_range_checks_strong_etag_and_content_range(make_client):
    response = Response(
        b'abc', status=206, headers={'ETag': ETAG, 'Content-Range': 'bytes 2-4/10', 'Content-Length': '3'}
    )
    client, pool, _ = make_client(response)
    assert client.read_range(URL, 2, 4, total_size=10, expected_etag=ETAG) == b'abc'
    assert pool.calls[0][2]['headers']['range'] == 'bytes=2-4'
    with pytest.raises(ValueError):
        client.read_range(URL, 2, 4, total_size=10, expected_etag='W/"weak"')
    for response in (
        Response(BODY),
        Response(b'abc', status=206, headers={'ETag': ETAG, 'Content-Range': 'bytes 3-5/10'}),
    ):
        client, pool, waits = make_client(response)
        with pytest.raises(SourceIntegrityError):
            client.read_range(URL, 2, 4, total_size=10, expected_etag=ETAG)
        assert len(pool.calls) == 1 and waits == []


def test_range_retry_restarts_the_same_fixed_version(make_client):
    headers = {'ETag': ETAG, 'Content-Range': 'bytes 2-4/10', 'Content-Length': '3', 'x-amz-version-id': 'v1'}
    client, pool, waits = make_client(
        Response(b'a', status=206, headers=headers),
        Response(b'abc', status=206, headers=headers),
    )
    assert client.read_range(URL, 2, 4, total_size=10, expected_etag=ETAG, expected_version='v1') == b'abc'
    assert pool.calls[0][2]['headers'] == pool.calls[1][2]['headers']
    assert waits == [0.5]


def public(body=BODY, **headers):
    return Response(body, headers={'Cache-Control': 'public, max-age=60', 'ETag': ETAG, **headers})


def test_cache_key_method_query_body_headers_and_refresh(make_client):
    client, pool, _ = make_client(*[public(str(i).encode()) for i in range(7)])
    assert client.get(URL, use_cache=True).body == b'0'
    assert client.get(URL, use_cache=True).freshness == 'cache'
    assert client.get(URL, params={'q': 'one'}, use_cache=True).body == b'1'
    assert client.get(URL, params={'q': 'two'}, use_cache=True).body == b'2'
    assert client.get(URL, headers={'Accept-Language': 'pt'}, use_cache=True).body == b'3'
    assert client.request('POST', URL, body=b'a', read_only=True, use_cache=True).body == b'4'
    assert client.request('POST', URL, body=b'b', read_only=True, use_cache=True).body == b'5'
    assert client.request('POST', URL, body=b'a', read_only=True, use_cache=True).freshness == 'cache'
    assert client.get(URL, use_cache=True, refresh=True).body == b'6'
    assert pool.calls[-1][2]['headers']['if-none-match'] == ETAG
    assert len(pool.calls) == 7


@pytest.mark.parametrize(
    'headers',
    [
        {'Cache-Control': 'private, max-age=60'},
        {'Cache-Control': 'public, no-store'},
        {'Cache-Control': 'public, public, max-age=60'},
        {'Vary': '*'},
        {'Set-Cookie': 'identity=secret'},
    ],
)
def test_sensitive_or_invalid_responses_not_cached(make_client, headers):
    client, pool, _ = make_client(public(b'a', **headers), public(b'b', **headers))
    assert client.get(URL, use_cache=True).body == b'a'
    assert client.get(URL, use_cache=True).body == b'b'
    assert not client._cache and len(pool.calls) == 2


@pytest.mark.parametrize(
    'kwargs',
    [
        {'headers': {'Authorization': 'Bearer one'}},
        {'headers': {'Cookie': 'id=one'}},
        {'headers': {'X-Api-Key': 'one'}},
        {'params': {'api_key': 'one'}},
    ],
)
def test_credential_bearing_requests_never_cached(make_client, kwargs):
    client, pool, _ = make_client(public(b'a'), public(b'b'))
    assert client.get(URL, use_cache=True, **kwargs).body == b'a'
    assert client.get(URL, use_cache=True, **kwargs).body == b'b'
    assert not client._cache and len(pool.calls) == 2


def test_cache_age_revalidation_and_explicitly_stale(make_client, monkeypatch):
    now = datetime(2026, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(http, '_now', lambda: now)
    client, pool, waits = make_client(
        public(Age='59'),
        Response(status=304, headers={'Cache-Control': 'public, max-age=10', 'ETag': ETAG}),
        Response(status=503),
        attempts=1,
        stale_if_error=20,
    )
    first = client.get(URL, use_cache=True)
    assert first.freshness == 'network'
    now += timedelta(seconds=2)
    second = client.get(URL, use_cache=True)
    assert second.freshness == 'revalidated' and second.body == first.body
    assert second.fetched_at == first.fetched_at and second.validated_at == now
    assert pool.calls[1][2]['headers']['if-none-match'] == ETAG
    now += timedelta(seconds=11)
    stale = client.get(URL, use_cache=True)
    assert stale.freshness == 'stale' and stale.validated_at == second.validated_at
    assert waits == []


def test_no_stale_on_403_or_must_revalidate(make_client, monkeypatch):
    now = datetime(2026, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(http, '_now', lambda: now)
    client, _, _ = make_client(public(), Response(status=403), stale_if_error=100)
    client.get(URL, use_cache=True)
    now += timedelta(seconds=61)
    with pytest.raises(HttpStatusError):
        client.get(URL, use_cache=True)
    client, _, _ = make_client(
        public(**{'Cache-Control': 'public, must-revalidate, max-age=0'}),
        Response(status=503),
        stale_if_error=100,
        attempts=1,
    )
    client.get(URL, use_cache=True)
    with pytest.raises(SourceConnectionError):
        client.get(URL, use_cache=True)


def test_terminal_failure_on_refresh_invalidates_previous_cache(make_client):
    client, pool, _ = make_client(public(b'old'), Response(status=403), public(b'new'))
    assert client.get(URL, use_cache=True).body == b'old'
    with pytest.raises(HttpStatusError):
        client.get(URL, use_cache=True, refresh=True)
    assert client.get(URL, use_cache=True).body == b'new'
    assert len(pool.calls) == 3


@pytest.mark.parametrize(
    ('revalidation', 'error'),
    [
        ([Response(status=304, headers={'ETag': '"divergent"'})], 'ETag'),
        ([Response(status=304, headers={'Content-Length': '100'})], 'Comprimento'),
        (
            [Response(status=302, headers={'Location': '/other'}), Response(status=304)],
            'sem representação correspondente',
        ),
    ],
)
def test_invalid_304_evicts_observed_cache_entry(make_client, revalidation, error):
    client, pool, _ = make_client(public(b'old'), *revalidation, public(b'new'), max_redirects=1)
    assert client.get(URL, use_cache=True).body == b'old'
    with pytest.raises(SourceIntegrityError, match=error):
        client.get(URL, use_cache=True, refresh=True)
    fresh = client.get(URL, use_cache=True)
    assert fresh.body == b'new' and fresh.freshness == 'network'
    assert len(pool.calls) == len(revalidation) + 2


def test_invalid_304_keeps_newer_concurrent_cache_entry(make_client, monkeypatch):
    client, pool, _ = make_client(public(b'old'), public(b'new'), Response(status=304, headers={'ETag': '"divergent"'}))
    assert client.get(URL, use_cache=True).body == b'old'
    started = threading.Event()
    proceed = threading.Event()
    original = client._small

    def delay_first_revalidation(*args):
        if not started.is_set():
            started.set()
            assert proceed.wait(5)
        return original(*args)

    monkeypatch.setattr(client, '_small', delay_first_revalidation)
    with ThreadPoolExecutor(max_workers=1) as executor:
        delayed = executor.submit(client.get, URL, use_cache=True, refresh=True)
        try:
            assert started.wait(5)
            assert client.get(URL, use_cache=True, refresh=True).body == b'new'
        finally:
            proceed.set()
        with pytest.raises(SourceIntegrityError, match='ETag'):
            delayed.result(timeout=5)
    fresh = client.get(URL, use_cache=True)
    assert fresh.body == b'new' and fresh.freshness == 'cache'
    assert len(pool.calls) == 3


def test_delayed_valid_304_keeps_newer_concurrent_cache_entry(make_client, monkeypatch):
    now = datetime(2026, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(http, '_now', lambda: now)
    client, pool, _ = make_client(
        public(b'old'), public(b'new', ETag='"strong-2"'), Response(status=304, headers={'ETag': ETAG})
    )
    assert client.get(URL, use_cache=True).body == b'old'
    started = threading.Event()
    proceed = threading.Event()
    original = client._small

    def delay_first_revalidation(*args):
        if not started.is_set():
            started.set()
            assert proceed.wait(5)
        return original(*args)

    monkeypatch.setattr(client, '_small', delay_first_revalidation)
    with ThreadPoolExecutor(max_workers=1) as executor:
        delayed = executor.submit(client.get, URL, use_cache=True, refresh=True)
        try:
            assert started.wait(5)
            now += timedelta(seconds=1)
            newer = client.get(URL, use_cache=True, refresh=True)
            assert newer.body == b'new'
            now += timedelta(seconds=1)
        finally:
            proceed.set()
        revalidated = delayed.result(timeout=5)
    assert revalidated.body == b'old' and revalidated.freshness == 'revalidated'
    assert revalidated.validated_at > newer.validated_at
    fresh = client.get(URL, use_cache=True)
    assert fresh.body == b'new' and fresh.freshness == 'cache'
    assert fresh.headers['etag'] == '"strong-2"' and fresh.validated_at == newer.validated_at
    assert len(pool.calls) == 3


def test_redirected_resource_does_not_populate_cache_for_original(make_client):
    client, pool, _ = make_client(
        Response(status=302, headers={'Location': '/other'}),
        public(b'old'),
        Response(status=302, headers={'Location': '/other'}),
        public(b'new'),
        max_redirects=1,
    )
    assert client.get(URL, use_cache=True).body == b'old'
    assert client.get(URL, use_cache=True).body == b'new'
    assert len(pool.calls) == 4


def test_expires_cache_budget_and_standalone_conditional(make_client, monkeypatch):
    now = datetime(2026, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(http, '_now', lambda: now)
    client, pool, _ = make_client(
        public(
            b'a', **{'Cache-Control': 'public', 'Expires': format_datetime(now + timedelta(seconds=20), usegmt=True)}
        ),
        public(b'b'),
        public(b'c'),
        Response(status=304),
        cache_entries=1,
        cache_max_bytes=1,
    )
    assert client.get(URL, use_cache=True).body == b'a'
    assert client.get(URL, use_cache=True).freshness == 'cache'
    assert client.get(URL + '2', use_cache=True).body == b'b'
    assert client.get(URL, use_cache=True).body == b'c'
    assert client.head(URL, headers={'If-None-Match': ETAG}).status == 304
    assert len(pool.calls) == 4 and len(client._cache) == 1


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header('X-Client-Port', str(self.client_address[1]))
        super().end_headers()

    def respond(self, body, *, etag=None):
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        if etag:
            self.send_header('ETag', etag)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def do_GET(self):
        if self.path == '/no-content':
            self.send_response(204)
            self.end_headers()
        elif self.path == '/ans.csv' and self.headers.get('If-None-Match') == ETAG:
            self.send_response(304)
            self.send_header('ETag', ETAG)
            self.send_header('Content-Length', str(len(BODY)))
            self.end_headers()
        elif self.path.startswith('/api?'):
            self.respond(json.dumps(parse_qs(urlsplit(self.path).query)).encode())
        elif self.path == '/form':
            self.respond(b'<form action="/query" method="POST"></form>')
        else:
            self.respond(BODY, etag=ETAG if self.path == '/ans.csv' else None)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        length = int(self.headers['Content-Length'])
        if self.rfile.read(length) == urlencode({'Linha': 'UF', 'Coluna': 'nao_ativa'}).encode():
            self.respond(b'<a href="/result.csv">Salva como CSV</a>')
        else:
            self.send_error(400)


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv('NO_PROXY', '127.0.0.1')
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{httpd.server_port}'
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join()


@pytest.mark.parametrize(
    ('method', 'path', 'headers', 'status'),
    [
        ('HEAD', '/ans.csv', {}, 200),
        ('GET', '/no-content', {}, 204),
        ('GET', '/ans.csv', {'If-None-Match': ETAG}, 304),
    ],
)
def test_bodyless_response_reuses_connection(server, method, path, headers, status):
    with HttpClient(HttpPolicy((server,), allow_http=True, pool_size=1)) as client:
        first = client.get(server + '/ans.csv')
        empty = client.request(method, server + path, headers=headers)
        last = client.get(server + '/ans.csv')

    assert empty.status == status and empty.body == b''
    assert first.body == last.body == BODY
    assert first.headers['x-client-port'] == empty.headers['x-client-port'] == last.headers['x-client-port']


def test_local_source_integration_with_pool_csv_query_and_form(server, tmp_path):
    with pytest.raises(ValueError):
        HttpPolicy((server,))
    with HttpClient(HttpPolicy((server,), allow_http=True, pool_size=2)) as client:
        with ThreadPoolExecutor(max_workers=6) as executor:
            results = list(executor.map(lambda n: client.get(server + '/api', params={'n': str(n)}), range(12)))
        assert [json.loads(r.body)['n'][0] for r in results] == [str(n) for n in range(12)]
        assert client.get(server + '/form').status == 200
        form = client.request(
            'POST',
            server + '/query',
            read_only=True,
            body=urlencode({'Linha': 'UF', 'Coluna': 'nao_ativa'}).encode(),
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        )
        assert b'Salva como CSV' in form.body
        assert client.get(server + '/result.csv').body == BODY
        for path, etag in (('/vigitel.csv', None), ('/ans.csv', ETAG)):
            result = client.download(server + path, tmp_path / path[1:], max_bytes=100)
            assert result.etag == etag and result.sha256 == hashlib.sha256(BODY).hexdigest()
            assert result.url.startswith('http://')
        with pytest.raises(ValueError):
            client.get(server + '/form', headers={'Authorization': 'secret'})
    with pytest.raises(RuntimeError):
        client.get(server + '/form')


def test_tls_verified_with_real_certificate_and_wrong_hostname(monkeypatch, tmp_path):
    if shutil.which('openssl') is None:
        pytest.skip('openssl is required for ephemeral localhost certificate')
    monkeypatch.setenv('NO_PROXY', 'localhost,127.0.0.1')
    monkeypatch.delenv('SSL_CERT_FILE', raising=False)
    key = tmp_path / 'key.pem'
    cert = tmp_path / 'cert.pem'
    subprocess.run(
        [
            'openssl',
            'req',
            '-x509',
            '-newkey',
            'rsa:2048',
            '-nodes',
            '-keyout',
            str(key),
            '-out',
            str(cert),
            '-days',
            '1',
            '-subj',
            '/CN=localhost',
            '-addext',
            'subjectAltName=DNS:localhost',
        ],
        check=True,
        capture_output=True,
    )
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f'https://localhost:{httpd.server_port}'
        with HttpClient(HttpPolicy((origin,), attempts=1)) as client, pytest.raises(SourceIntegrityError):
            client.get(origin + '/ans.csv')
        monkeypatch.setenv('SSL_CERT_FILE', str(cert))
        with HttpClient(HttpPolicy((origin,), attempts=1)) as client:
            assert client.get(origin + '/ans.csv').body == BODY
        wrong_host = f'https://127.0.0.1:{httpd.server_port}'
        with HttpClient(HttpPolicy((wrong_host,), attempts=1)) as client, pytest.raises(SourceIntegrityError):
            client.get(wrong_host + '/ans.csv')
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join()
