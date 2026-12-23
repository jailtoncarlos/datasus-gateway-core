"""Offline configuration regressions: synthetic proxy and source endpoints only."""

import ssl
from urllib.parse import urlsplit

import pytest
import urllib3

from datasus_gateway_core.errors import GatewayError, SourceIntegrityError
from datasus_gateway_core.https import HttpsTransport
from datasus_gateway_core.sources import MIRROR_ENDPOINT, datasus_sources
from datasus_gateway_core.storage import FileCache
from datasus_gateway_core.transport import RemoteValidators


@pytest.fixture(autouse=True)
def isolated_proxy_environment(monkeypatch):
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
    monkeypatch.delenv('DATASUS_ESPELHO_URL', raising=False)


@pytest.mark.parametrize('variable', ['HTTPS_PROXY', 'https_proxy'])
def test_configured_proxy_is_used_with_verified_tls(monkeypatch, variable):
    monkeypatch.setenv(variable, 'https://proxy.example.test:8443')
    transport = HttpsTransport('https://objects.example.test/data')
    assert isinstance(transport.pool, urllib3.ProxyManager)
    assert transport.pool.proxy.host == 'proxy.example.test'
    context = transport.pool.connection_pool_kw['ssl_context']
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    proxy_context = transport.pool.proxy_ssl_context
    assert proxy_context.check_hostname and proxy_context.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.parametrize('variable', ['NO_PROXY', 'no_proxy'])
def test_configured_no_proxy_is_honored(monkeypatch, variable):
    monkeypatch.setenv('HTTPS_PROXY', 'http://proxy.example.test:8080')
    monkeypatch.setenv(variable, '.example.test')
    assert not isinstance(HttpsTransport('https://objects.example.test/data').pool, urllib3.ProxyManager)


@pytest.mark.parametrize('bypass', ['objects.example.test', 'listing.example.test'])
def test_proxy_selection_is_per_request_origin_with_separate_listing(monkeypatch, bypass):
    monkeypatch.setenv('HTTPS_PROXY', 'http://proxy.example.test:8080')
    monkeypatch.setenv('NO_PROXY', bypass)
    transport = HttpsTransport('https://objects.example.test/data', listing_url='https://listing.example.test')
    calls = []

    def request(manager, method, url, **kwargs):
        calls.append((urlsplit(url).hostname, isinstance(manager, urllib3.ProxyManager)))
        return urllib3.response.HTTPResponse(status=200, body=b'', preload_content=False)

    monkeypatch.setattr(urllib3.PoolManager, 'request', request)
    transport._request('HEAD', transport.url('X.dbc')).close()
    transport._request('GET', transport.listing_url).close()
    assert calls == [
        ('objects.example.test', bypass != 'objects.example.test'),
        ('listing.example.test', bypass != 'listing.example.test'),
    ]


def test_lowercase_proxy_and_no_proxy_take_precedence(monkeypatch):
    monkeypatch.setenv('HTTPS_PROXY', 'http://upper.example.test:8080')
    monkeypatch.setenv('https_proxy', 'http://lower.example.test:8080')
    assert HttpsTransport('https://objects.example.test').pool.proxy.host == 'lower.example.test'
    monkeypatch.setenv('NO_PROXY', '*')
    monkeypatch.setenv('no_proxy', 'elsewhere.example.test')
    assert isinstance(HttpsTransport('https://objects.example.test').pool, urllib3.ProxyManager)


def factory(**options):
    return datasus_sources('ftp.datasus.gov.br', '/dissemin/publicos/SIM/CID10/DORES', **options)


def test_endpoint_default_environment_and_explicit_precedence(monkeypatch):
    assert factory().mirror.base_url.startswith(MIRROR_ENDPOINT + '/')
    monkeypatch.setenv('DATASUS_ESPELHO_URL', 'https://configured.example.test/bucket/')
    source = factory()
    assert source.mirror.listing_url == 'https://configured.example.test/bucket'
    assert source.mirror.url('X.dbc') == 'https://configured.example.test/bucket/SIM/CID10/DORES/X.dbc'
    assert (
        factory(mirror_endpoint='https://explicit.example.test').mirror.listing_url == 'https://explicit.example.test'
    )


@pytest.mark.parametrize(
    'endpoint',
    [
        '',
        'http://mirror.example.test',
        'https://@mirror.example.test',
        'https://user:pass@mirror.example.test',
        'https://mirror.example.test?x=1',
        'https://mirror.example.test#frag',
        'https://mirror.example.test:bad',
        'https://mirror.example.test/\npath',
    ],
)
@pytest.mark.parametrize('via_environment', [False, True])
def test_invalid_endpoint_fails_closed(monkeypatch, endpoint, via_environment):
    options = {'mirror_endpoint': endpoint}
    if via_environment:
        monkeypatch.setenv('DATASUS_ESPELHO_URL', endpoint)
        options = {}
    with pytest.raises(ValueError):
        factory(**options)


def test_factory_endpoint_change_cannot_reuse_foreign_offline_or_version(tmp_path, monkeypatch):
    downloads = []
    monkeypatch.setattr(HttpsTransport, 'metadata', lambda self, name: RemoteValidators(size=9, etag='opaque'))

    def download(self, name, receive):
        downloads.append(self.url(name))
        receive(b'synthetic')

    monkeypatch.setattr(HttpsTransport, 'download', download)
    first = FileCache(tmp_path, factory(mode='espelho', mirror_endpoint='https://a.example.test'))
    _, original = first.acquire('X.dbc')
    assert not original.confirmed
    monkeypatch.setenv('DATASUS_ESPELHO_URL', 'https://b.example.test')
    second = FileCache(tmp_path, factory(mode='espelho'))
    with pytest.raises(SourceIntegrityError):
        second.cached('X.dbc')
    _, replacement = second.acquire('X.dbc')
    assert not replacement.confirmed
    assert replacement.url == 'https://b.example.test/SIM/CID10/DORES/X.dbc'
    assert replacement.official_url == original.official_url
    assert len(downloads) == 2


@pytest.mark.parametrize('status', [401, 403])
def test_proxy_access_denial_stops_without_direct_retry(monkeypatch, status):
    monkeypatch.setenv('HTTPS_PROXY', 'http://proxy.example.test:8080')
    transport = HttpsTransport('https://objects.example.test')
    calls = []

    def request(manager, method, url, **kwargs):
        calls.append(isinstance(manager, urllib3.ProxyManager))
        return urllib3.response.HTTPResponse(status=status, body=b'', preload_content=False)

    monkeypatch.setattr(urllib3.PoolManager, 'request', request)
    with pytest.raises(GatewayError, match=f'HTTP {status}'):
        transport.metadata('X.dbc')
    assert calls == [True]
