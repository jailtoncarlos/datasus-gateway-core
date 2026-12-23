"""Offline contract tests for verified HTTPS and S3 version identity."""

import hashlib
import io
import shutil
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import urllib3

from datasus_gateway_core.errors import (
    GatewayError,
    SourceConnectionError,
    SourceIntegrityError,
    SourceUnavailableError,
)
from datasus_gateway_core.https import HttpsTransport

BODY = b'complete public fixture'
BODY_SIZE = len(BODY)
ETAG = '"' + hashlib.md5(BODY, usedforsecurity=False).hexdigest() + '"'


class Response:
    def __init__(self, data=b'', status=200, headers=None, failure=None):
        self.status = status
        self.headers = headers or {}
        self.body = io.BytesIO(data)
        self.failure = failure
        self.closed = False
        self.released = False

    def read(self, amount=None):
        if self.failure:
            raise self.failure
        return self.body.read(amount)

    def close(self):
        self.closed = True

    def release_conn(self):
        self.released = True


class Pool:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        outcome = self.responses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def head(*, size=BODY_SIZE, etag=ETAG, version='v1', mtime='2026-12-22T03:04:05Z'):
    headers = {'Content-Length': str(size)}
    for key, value in [('ETag', etag), ('x-amz-version-id', version), ('x-amz-meta-mtime', mtime)]:
        if value is not None:
            headers[key] = value
    return Response(headers=headers)


def get(data=BODY, *, etag=ETAG, version='v1', status=200, headers=None, failure=None):
    return Response(data, status, {'ETag': etag, 'x-amz-version-id': version, **(headers or {})}, failure)


def client(*responses):
    transport = HttpsTransport(
        'https://objects.example.test/bucket/data', listing_url='https://objects.example.test/bucket', prefix='data'
    )
    transport.pool = Pool(*responses)
    return transport


def page(keys, *, truncated=False, token=None):
    contents = ''.join(f'<Contents><Key>{key}</Key></Contents>' for key in keys)
    continuation = f'<NextContinuationToken>{token}</NextContinuationToken>' if token is not None else ''
    return Response(
        (
            f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{contents}<IsTruncated>{str(truncated).lower()}</IsTruncated>{continuation}</ListBucketResult>'
        ).encode()
    )


def test_listing_paginates_exact_prefix_and_deduplicates():
    first = page(['data/B.dbc', 'data/sub/ignored.dbc', 'data/A.txt'], truncated=True, token='opaque+/=')
    second = page(['data/A.dbc', 'data/B.dbc'])
    transport = client(first, second)
    assert transport.list_names('*.dbc') == ['A.dbc', 'B.dbc']
    assert transport.pool.calls[0][2]['fields'] == {'list-type': '2', 'prefix': 'data/'}
    assert transport.pool.calls[1][2]['fields'] == {
        'list-type': '2',
        'prefix': 'data/',
        'continuation-token': 'opaque+/=',
    }
    assert all(r.closed and r.released for r in [first, second])


@pytest.mark.parametrize(
    'responses',
    [
        [page(['outside/X.dbc'])],
        [page([], truncated=True)],
        [page([], truncated=True, token='same'), page([], truncated=True, token='same')],
        [Response(b'<broken')],
        [Response(b'<html/>')],
        [Response(b'<ListBucketResult/>')],
        [Response(b'x' * (4 * 1024**2 + 1))],
    ],
)
def test_invalid_inventory_is_never_empty_success(responses):
    transport = client(*responses)
    with pytest.raises(SourceIntegrityError):
        transport.list_names('*')
    assert all(r.closed and r.released for r in responses)


def test_empty_inventory_is_empty():
    assert client(page([])).list_names('*') == []


def test_head_get_reuses_exact_version_and_records_original_timestamp():
    h, g = head(), get()
    transport = client(h, g)
    validators = transport.metadata('A.dbc')
    assert validators.modified == '20261222030405'
    assert validators.size == len(BODY)
    assert validators.etag == ETAG
    assert validators.version_id == 'v1'
    assert validators.integrity_method == 'md5_etag'
    output = []
    transport.download('A.dbc', output.append)
    assert b''.join(output) == BODY
    assert [c[0] for c in transport.pool.calls] == ['HEAD', 'GET']
    assert transport.pool.calls[1][2]['headers']['If-Match'] == ETAG
    assert transport.pool.calls[1][2]['fields'] == {'versionId': 'v1'}
    assert h.closed and h.released and g.closed and g.released


@pytest.mark.parametrize('etag', ['"deadbeef-2"', '"opaque-server-validator"'])
def test_non_md5_etag_records_size_only_without_false_md5_claim(etag):
    transport = client(head(etag=etag, mtime=None), get(etag=etag))
    validators = transport.metadata('A.dbc')
    assert validators.integrity_method == 'size_only'
    assert validators.modified is None
    output = []
    transport.download('A.dbc', output.append)
    assert b''.join(output) == BODY


@pytest.mark.parametrize('g', [get(b'X' * len(BODY)), get(BODY[:-1]), get(BODY + b'x')])
def test_download_rejects_digest_and_length_mismatch(g):
    transport = client(head(), g)
    with pytest.raises(SourceIntegrityError):
        transport.download('A.dbc', lambda b: None)
    assert g.closed and g.released


@pytest.mark.parametrize('g', [get(etag='"changed"'), get(version='v2'), Response(status=412)])
def test_mutation_between_head_and_get_fails_without_delivering_bytes(g):
    transport = client(head(), g)
    output = []
    with pytest.raises(SourceIntegrityError):
        transport.download('A.dbc', output.append)
    assert output == []
    assert g.closed and g.released


@pytest.mark.parametrize(
    'headers',
    [
        {},
        {'Content-Length': '-1', 'ETag': ETAG},
        {'Content-Length': 'oops', 'ETag': ETAG},
        {'Content-Length': '1'},
        {'Content-Length': '1', 'ETag': ETAG, 'x-amz-meta-mtime': 'not-a-date'},
    ],
)
def test_invalid_head_fails_closed(headers):
    h = Response(headers=headers)
    with pytest.raises(SourceIntegrityError):
        client(h).metadata('A.dbc')
    assert h.closed and h.released


def test_range_is_exact_and_conditioned_on_head_version():
    g = get(BODY[2:7], status=206, headers={'Content-Range': f'bytes 2-6/{len(BODY)}'})
    transport = client(head(), g)
    assert transport.read_range('A.dbc', 2, 6) == BODY[2:7]
    kwargs = transport.pool.calls[-1][2]
    assert kwargs['headers'] == {'Range': 'bytes=2-6', 'If-Match': ETAG}
    assert kwargs['fields'] == {'versionId': 'v1'}
    assert g.closed and g.released


@pytest.mark.parametrize(
    'status,range_header,data',
    [
        (200, f'bytes 2-6/{len(BODY)}', BODY[2:7]),
        (206, None, BODY[2:7]),
        (206, f'bytes 1-5/{len(BODY)}', BODY[2:7]),
        (206, 'bytes 2-6/999', BODY[2:7]),
        (206, f'bytes 2-6/{len(BODY)}', b'ab'),
        (206, f'bytes 2-6/{len(BODY)}', b'abcdef'),
    ],
)
def test_range_rejects_ignored_wrong_short_and_excessive_response(status, range_header, data):
    g = get(data, status=status, headers={'Content-Range': range_header})
    with pytest.raises(SourceIntegrityError):
        client(head(), g).read_range('A.dbc', 2, 6)
    assert g.closed and g.released


@pytest.mark.parametrize('operation', ['list', 'metadata', 'download', 'range'])
@pytest.mark.parametrize(
    'status,error',
    [
        (401, GatewayError),
        (403, GatewayError),
        (301, GatewayError),
        (302, GatewayError),
        (404, SourceUnavailableError),
        (503, SourceConnectionError),
    ],
)
def test_http_denials_redirects_and_missing_never_trigger_bypass(operation, status, error):
    denied = Response(status=status)
    transport = client(denied)
    with pytest.raises(error) as caught:
        if operation == 'list':
            transport.list_names('*')
        elif operation == 'metadata':
            transport.metadata('A.dbc')
        elif operation == 'download':
            transport.download('A.dbc', lambda b: None)
        else:
            transport.read_range('A.dbc', 0, 1)
    if status in {401, 403, 301, 302}:
        assert not isinstance(caught.value, (SourceConnectionError, SourceUnavailableError))
    assert len(transport.pool.calls) == 1
    assert denied.closed and denied.released
    kwargs = transport.pool.calls[0][2]
    assert kwargs['redirect'] is False and kwargs['retries'] is False


def test_tls_failure_propagates_as_connection_error_without_http_fallback():
    transport = client(urllib3.exceptions.SSLError('untrusted chain'))
    with pytest.raises(SourceConnectionError):
        transport.metadata('A.dbc')
    assert len(transport.pool.calls) == 1
    assert transport.pool.calls[0][1].startswith('https://')


@pytest.mark.parametrize(
    'url',
    [
        'http://objects.example.test',
        'https://user:secret@objects.example.test',
        'https://objects.example.test/?x=1',
        'https://objects.example.test/#frag',
    ],
)
def test_configuration_rejects_plaintext_credentials_and_query_injection(url):
    with pytest.raises(ValueError):
        HttpsTransport(url)


def test_public_configuration_cannot_disable_certificate_verification():
    with pytest.raises(TypeError):
        HttpsTransport('https://objects.example.test', verify=False)
    transport = HttpsTransport('https://objects.example.test')
    context = transport.pool.connection_pool_kw['ssl_context']
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


def test_local_tls_untrusted_fails_and_trusted_ca_succeeds(monkeypatch, tmp_path):
    # This local certificate test never uses a provider/environment proxy.
    for key in (
        'HTTPS_PROXY',
        'https_proxy',
        'HTTP_PROXY',
        'http_proxy',
        'ALL_PROXY',
        'all_proxy',
        'NO_PROXY',
        'no_proxy',
    ):
        monkeypatch.delenv(key, raising=False)
    if shutil.which('openssl') is None:
        pytest.skip('openssl required for ephemeral localhost certificate')
    cert, key = tmp_path / 'cert.pem', tmp_path / 'key.pem'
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

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_response(200)
            self.send_header('Content-Length', str(len(BODY)))
            self.send_header('ETag', ETAG)
            self.end_headers()

        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Length', str(len(BODY)))
            self.send_header('ETag', ETAG)
            self.end_headers()
            self.wfile.write(BODY)

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f'https://localhost:{server.server_port}'
        untrusted = HttpsTransport(url, timeout=2)
        with pytest.raises(SourceConnectionError):
            untrusted.metadata('A.dbc')
        untrusted.pool.clear()
        monkeypatch.setenv('SSL_CERT_FILE', str(cert))
        trusted = HttpsTransport(url, timeout=2)
        output = []
        trusted.download('A.dbc', output.append)
        assert b''.join(output) == BODY
        trusted.pool.clear()
        with monkeypatch.context() as proxy_environment:
            proxy_environment.setenv('HTTPS_PROXY', 'https://proxy.example.test:8443')
            proxied = HttpsTransport('https://objects.example.test')
            proxy_context = proxied.pool.proxy_ssl_context
            synthetic_ca = ssl.PEM_cert_to_DER_cert(cert.read_text())
            assert any(ca == synthetic_ca for ca in proxy_context.get_ca_certs(binary_form=True))
            assert proxy_context.check_hostname and proxy_context.verify_mode == ssl.CERT_REQUIRED
            proxied.pool.clear()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_unversioned_object_still_uses_if_match_and_never_last_modified_as_source_time():
    h = head(version=None, mtime=None)
    h.headers['Last-Modified'] = 'Mon, 22 Dec 2026 00:00:00 GMT'
    transport = client(h, get(version=None))
    validators = transport.metadata('A.dbc')
    assert validators.modified is None
    transport.download('A.dbc', lambda b: None)
    assert transport.pool.calls[-1][2]['fields'] is None
    assert transport.pool.calls[-1][2]['headers']['If-Match'] == ETAG


def test_completed_download_does_not_reuse_old_head_on_next_download():
    transport = client(head(), get(), head(), get())
    transport.download('A.dbc', lambda b: None)
    transport.download('A.dbc', lambda b: None)
    assert [call[0] for call in transport.pool.calls] == ['HEAD', 'GET', 'HEAD', 'GET']


@pytest.mark.parametrize('operation', ['download', 'range'])
def test_interrupted_stream_is_connection_error_and_releases_response(operation):
    g = get(
        status=206 if operation == 'range' else 200,
        headers={'Content-Range': f'bytes 0-1/{len(BODY)}'},
        failure=urllib3.exceptions.ProtocolError('interrupted'),
    )
    transport = client(head(), g)
    with pytest.raises(SourceConnectionError):
        if operation == 'download':
            transport.download('A.dbc', lambda b: None)
        else:
            transport.read_range('A.dbc', 0, 1)
    assert g.closed and g.released
    assert len(transport.pool.calls) == 2


def test_receiver_local_failure_is_unchanged_and_not_repeated():
    g = get()
    transport = client(head(), g)
    failure = PermissionError('local destination denied')

    def receive(block):
        raise failure

    with pytest.raises(PermissionError) as caught:
        transport.download('A.dbc', receive)
    assert caught.value is failure
    assert len(transport.pool.calls) == 2
    assert g.closed and g.released


@pytest.mark.parametrize('start,end', [(-1, 0), (5, 4)])
def test_invalid_range_never_opens_connection(start, end):
    transport = client()
    with pytest.raises(ValueError):
        transport.read_range('A.dbc', start, end)
    assert not transport.pool.calls


@pytest.mark.parametrize('name', ['../A.dbc', 'path/A.dbc', 'path\\A.dbc', '', '.', '..'])
def test_invalid_name_never_opens_connection(name):
    transport = client()
    with pytest.raises(ValueError):
        transport.download(name, lambda b: None)
    assert not transport.pool.calls
