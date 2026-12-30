"""Contrato de inventários físicos e provas de confinamento."""

import fnmatch
import json
import os
import socket
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from ftplib import error_perm
from io import BytesIO
from ipaddress import ip_address
from pathlib import Path
from types import SimpleNamespace

import pytest

from datasus_gateway_core.errors import SourceConnectionError, SourceIntegrityError
from datasus_gateway_core.https import HttpsTransport
from datasus_gateway_core.inventory import (
    InventoryEntry,
    ListingEvidence,
    apache_inventory,
    ftp_inventory,
    parse_apache_index,
    parse_ftp_listing,
    s3_inventory,
)
from datasus_gateway_core.transport import FtpTransport, RetryPolicy

FTP_URL = 'ftp://ftp.example.test/cat%C3%A1logo/'
HTTP_URL = 'https://example.test/cat%C3%A1logo/'
UNIX = (
    'total 3\r\n'
    'drwxr-xr-x 2 root root 4096 Dec 30 09:00 .\r\n'
    'drwxr-xr-x 2 root root 4096 Dec 30 09:00 ..\r\n'
    '-rw-r--r-- 1 root root 152 Dec 29 2026 UF Paraná.csv\r\n'
    'drwxr-xr-x 2 root root 4096 Dec 30 09:00 2026\r\n'
    'lrwxrwxrwx 1 root root 3 Dec 30 09:00 link -> ../outside\r\n'
).encode()
MLSD = (
    'type=cdir; .\r\n'
    'modify=20261230090000;type=dir; 2026\r\n'
    'type=file;size=152;modify=20261229000000; UF Paraná.csv\r\n'
).encode()
HTML = (
    '<html><head><title>Index of /catálogo/</title></head><body>'
    '<a href="?C=N;O=D">Name</a><a href="../">Parent</a>'
    '<a href="//outside.example/file.csv">Outside</a>'
    '<a href="https://outside.example/file.csv">Outside</a>'
    '<a href="/another/file.csv">Another</a><a href="nested/file.csv">Nested</a>'
    '<a href="%2e%2e%2fsecret.csv">Traversal</a><a href="back%5Cslash.csv">Backslash</a>'
    '<a href="invalid%zz.csv">Bad escape</a><a href="control%0d.csv">Control</a>'
    '<a href="UF%20Paran%C3%A1.csv">UF Paraná.csv</a>'
    '<a href="2026/">2026</a><a href="UF%20Paran%C3%A1.csv">Duplicate</a></body></html>'
).encode()


@pytest.mark.parametrize(('method', 'payload'), [('list', UNIX), ('mlsd', MLSD)])
def test_ftp_formats_preserve_names_and_file_size(method, payload):
    evidence = ListingEvidence(FTP_URL, method, payload)
    entries = {entry.name: entry for entry in parse_ftp_listing(evidence)}
    assert set(entries) == {'2026', 'UF Paraná.csv'}
    assert entries['2026'].is_directory
    file = entries['UF Paraná.csv']
    assert file.kind == 'file'
    assert file.path == '/catálogo/UF Paraná.csv'
    assert file.url == FTP_URL + 'UF%20Paran%C3%A1.csv'
    assert file.validators.size == 152
    assert file.validators.modified == ('20261229000000' if method == 'mlsd' else None)
    assert len(evidence.sha256) == 64


def test_dos_nlst_and_empty_listings():
    dos = ListingEvidence(
        FTP_URL, 'list', b'12-30-26  09:00AM       <DIR>  2026\r\n12-29-26  01:20PM  152 file a.csv\r\n'
    )
    assert [(entry.name, entry.kind) for entry in parse_ftp_listing(dos)] == [
        ('2026', 'directory'),
        ('file a.csv', 'file'),
    ]
    nlst = ListingEvidence(FTP_URL, 'nlst', '/catálogo/UF Paraná.csv\r\n'.encode())
    assert parse_ftp_listing(nlst)[0].kind == 'unknown'
    assert parse_ftp_listing(nlst, nlst_files_only=True)[0].kind == 'file'
    for method in ('mlsd', 'list', 'nlst'):
        assert parse_ftp_listing(ListingEvidence(FTP_URL, method, b'')) == ()


@pytest.mark.parametrize(
    ('method', 'payload'),
    [
        ('mlsd', b'type=file;size=-1; x\r\n'),
        ('mlsd', b'type=unknown; x\r\n'),
        ('mlsd', b'type=file;size=1;size=2; x\r\n'),
        ('mlsd', b'type=file; ../outside\r\n'),
        ('list', b'unsupported format\r\n'),
        ('list', UNIX + b'-rw-r--r-- 1 root root 1 Dec 30 09:00 2026\r\n'),
        ('nlst', b'/other/file.csv\r\n'),
        ('nlst', b'back\\slash\r\n'),
    ],
)
def test_ftp_invalid_or_conflicting_entries_fail_closed(method, payload):
    with pytest.raises(SourceIntegrityError):
        parse_ftp_listing(ListingEvidence(FTP_URL, method, payload))


class DataConnection:
    def __init__(self, body):
        self.stream = BytesIO(body)

    def recv(self, size):
        return self.stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


class FakeFtp:
    encoding = 'utf-8'
    sock = None

    def __init__(self, script, calls):
        self.script = script
        self.calls = calls

    def voidcmd(self, command):
        self.calls.append(command)

    def transfercmd(self, command):
        self.calls.append(command)
        result = self.script[command]
        if isinstance(result, Exception):
            raise result
        return DataConnection(result)

    def voidresp(self):
        self.calls.append('226')

    def close(self):
        self.calls.append('close')


def ftp_client(monkeypatch, script, **kwargs):
    calls = []
    transport = FtpTransport('ftp.example.test', '/catálogo', retry=RetryPolicy(attempts=1), **kwargs)
    monkeypatch.setattr(transport, '_connect', lambda: FakeFtp(script, calls))
    return transport, calls


def test_ftp_inventory_falls_back_only_for_unsupported_commands_and_keeps_evidence(monkeypatch):
    transport, calls = ftp_client(
        monkeypatch, {'MLSD': error_perm('502 unsupported'), 'LIST': UNIX}, connection_address='192.0.2.1'
    )
    page = ftp_inventory(transport, '*')
    assert calls == ['TYPE A', 'MLSD', 'close', 'TYPE A', 'LIST', '226', 'close']
    assert page.evidence[0].method == 'list'
    assert page.evidence[0].payload == UNIX
    assert page.evidence[0].url == FTP_URL
    assert page.evidence[0].connection_address == '192.0.2.1'
    assert page.select_file('UF Paraná.csv').url == FTP_URL + 'UF%20Paran%C3%A1.csv'
    with pytest.raises(ValueError):
        page.select_file('2026')
    assert [entry.name for entry in page.entries] == ['2026', 'UF Paraná.csv']


def test_ftp_no_fallback_for_access_failure_or_invalid_response(monkeypatch):
    transport, calls = ftp_client(monkeypatch, {'MLSD': error_perm('550 denied'), 'LIST': UNIX})
    with pytest.raises(SourceConnectionError):
        ftp_inventory(transport, '*')
    assert 'LIST' not in calls
    transport, calls = ftp_client(monkeypatch, {'MLSD': b'error page', 'LIST': UNIX})
    with pytest.raises(SourceIntegrityError):
        ftp_inventory(transport, '*')
    assert 'LIST' not in calls


def test_ftp_bounds_and_selection(monkeypatch):
    transport, calls = ftp_client(monkeypatch, {'MLSD': MLSD}, allowed=r'UF .*\.csv')
    page = ftp_inventory(transport, '*.csv', max_entries=1)
    assert page.entries == (page.select_file('UF Paraná.csv'),)
    assert 'RETR' not in calls
    with pytest.raises(SourceIntegrityError, match='teto'):
        ftp_inventory(transport, '*', max_entries=1)
    with pytest.raises(SourceIntegrityError, match='limite de bytes'):
        ftp_inventory(transport, '*', max_bytes=10)


def test_nlst_needs_explicit_type_guarantee(monkeypatch):
    transport, _ = ftp_client(monkeypatch, {'NLST': b'file.csv\r\n'})
    page = ftp_inventory(transport, '*.csv', formats=('nlst',))
    with pytest.raises(ValueError):
        page.select_file('file.csv')
    assert ftp_inventory(transport, '*.csv', formats=('nlst',), nlst_files_only=True).select_file('file.csv')


def test_apache_index_filters_unsafe_links_and_deduplicates():
    evidence = ListingEvidence(HTTP_URL, 'apache', HTML)
    items = {entry.name: entry for entry in parse_apache_index(evidence)}
    assert items == {
        '2026': InventoryEntry('directory', '2026', '/catálogo/2026/', HTTP_URL + '2026/'),
        'UF Paraná.csv': InventoryEntry(
            'file', 'UF Paraná.csv', '/catálogo/UF Paraná.csv', HTTP_URL + 'UF%20Paran%C3%A1.csv'
        ),
    }
    assert parse_apache_index(ListingEvidence(HTTP_URL, 'apache', b'<title>Index of /</title>')) == ()
    with pytest.raises(SourceIntegrityError):
        parse_apache_index(ListingEvidence(HTTP_URL, 'apache', b'<title>Access forbidden</title>'))


@pytest.mark.parametrize(
    'links',
    [
        b'<a href="A.csv">A</a><a href="%41.csv">A</a>',
        b'<a href="A.csv">A</a><a href="A.csv/">A</a>',
    ],
)
def test_apache_ambiguous_aliases_fail(links):
    with pytest.raises(SourceIntegrityError, match='ambiguamente'):
        parse_apache_index(ListingEvidence(HTTP_URL, 'apache', b'<title>Index of /</title>' + links))


def test_apache_metadata_keeps_display_date_and_rounded_size_as_facts():
    index = (
        b'<title>Index of /</title><table><tr><td><a href="file.csv">file.csv</a></td>'
        b'<td>2026-12-30 06:30</td><td>336K</td></tr></table>'
        b'<pre><a href="small.csv">small.csv</a> 30-Dec-2026 06:30  123\n</pre>'
    )
    entries = {entry.name: entry for entry in parse_apache_index(ListingEvidence(HTTP_URL, 'apache', index))}
    assert entries['file.csv'].validators.size is None
    assert entries['file.csv'].validators.modified is None
    assert dict(entries['file.csv'].facts) == {'apache_date': '2026-12-30 06:30', 'apache_size': '336K'}
    assert entries['small.csv'].validators.size == 123
    assert dict(entries['small.csv'].facts)['apache_date'] == '30-Dec-2026 06:30'


@dataclass
class HttpResponse:
    status: int = 200
    url: str = HTTP_URL
    body: bytes = HTML
    headers: dict | None = None

    def __post_init__(self):
        self.headers = self.headers or {'etag': 'index-etag', 'content-type': 'text/html'}


class HttpClient:
    def __init__(self, response, *, max_redirects=0):
        self.response = response
        self.policy = SimpleNamespace(max_redirects=max_redirects)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.response


def test_generic_http_transport_reused_and_bounded():
    client = HttpClient(HttpResponse())
    page = apache_inventory(client, HTTP_URL, '*.csv', max_entries=1)
    assert page.select_file('UF Paraná.csv')
    assert page.evidence[0].payload == HTML
    assert ('etag', 'index-etag') in page.evidence[0].headers
    assert client.calls == [
        (
            'GET',
            HTTP_URL,
            {'headers': {'Accept': 'text/html'}, 'max_bytes': 4194304, 'refresh': True, 'use_cache': False},
        )
    ]
    with pytest.raises(SourceIntegrityError):
        apache_inventory(client, HTTP_URL, '*', max_bytes=1)
    with pytest.raises(SourceIntegrityError):
        apache_inventory(HttpClient(HttpResponse(url='https://example.test/other/')), HTTP_URL, '*')
    with pytest.raises(SourceIntegrityError):
        apache_inventory(HttpClient(HttpResponse(status=206)), HTTP_URL, '*')
    redirects = HttpClient(HttpResponse(), max_redirects=1)
    with pytest.raises(ValueError, match='redirecionamentos'):
        apache_inventory(redirects, HTTP_URL, '*')
    assert redirects.calls == []


class HttpsResponse:
    status = 200
    headers = {}

    def __init__(self, body):
        self.body = BytesIO(body)
        self.released = False

    def read(self, limit):
        return self.body.read(limit)

    def close(self):
        pass

    def release_conn(self):
        self.released = True


def https_client(monkeypatch, *pages):
    transport = HttpsTransport('https://example.test/cat%C3%A1logo', listing_url='https://example.test', prefix='data')
    calls = []
    responses = [HttpsResponse(page) for page in pages]
    queue = iter(responses)

    def request(method, url, *, fields):
        calls.append((method, url, fields))
        return next(queue)

    monkeypatch.setattr(transport, '_request', request)
    return transport, calls, responses


def s3_page(contents='', *, token=None):
    continuation = f'<NextContinuationToken>{token}</NextContinuationToken>' if token is not None else ''
    return (
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f'<IsTruncated>{str(token is not None).lower()}</IsTruncated>{contents}{continuation}'
        '</ListBucketResult>'
    ).encode()


FILE = '<Contents><Key>data/UF Paraná.csv</Key><Size>152</Size><ETag>"abc"</ETag><LastModified>2026-12-29T00:00:00Z</LastModified></Contents>'
DIR = '<CommonPrefixes><Prefix>data/2026/</Prefix></CommonPrefixes>'


def test_existing_https_apache_requires_configured_directory(monkeypatch):
    transport, calls, responses = https_client(monkeypatch, HTML)
    with pytest.raises(ValueError):
        apache_inventory(transport, 'https://elsewhere.example/', '*')
    assert not calls
    page = apache_inventory(transport, HTTP_URL, '*')
    assert page.select_file('UF Paraná.csv')
    assert responses[0].released


def test_s3_inventory_paginates_and_preserves_evidence(monkeypatch):
    pages = (s3_page(FILE, token='opaque+/='), s3_page(FILE + DIR))
    transport, calls, responses = https_client(monkeypatch, *pages)
    inventory = s3_inventory(transport, '*', page_size=2, max_pages=2)
    assert inventory.continuation_token is None
    assert len(inventory.evidence) == 2
    assert tuple(item.payload for item in inventory.evidence) == pages
    assert calls[0][2] == {'list-type': '2', 'prefix': 'data/', 'delimiter': '/', 'max-keys': '2'}
    assert calls[1][2]['continuation-token'] == 'opaque+/='
    assert all(item.released for item in responses)
    assert [entry.name for entry in inventory.entries] == ['2026', 'UF Paraná.csv']
    file = inventory.select_file('UF Paraná.csv')
    assert file.validators.size == 152
    assert file.validators.etag == '"abc"'
    assert file.validators.modified is None
    assert ('LastModified', '2026-12-29T00:00:00Z') in file.facts


def test_s3_only_one_page_by_default_and_explicit_resume(monkeypatch):
    transport, calls, _ = https_client(monkeypatch, s3_page(FILE, token='next'), s3_page(DIR))
    first = s3_inventory(transport, '*')
    assert first.continuation_token == 'next'
    assert len(calls) == 1
    second = s3_inventory(transport, '*', continuation_token=first.continuation_token)
    assert second.continuation_token is None
    assert second.entries[0].is_directory
    assert calls[1][2]['continuation-token'] == 'next'


@pytest.mark.parametrize(
    'contents',
    [
        '<Contents><Key>outside/X.csv</Key></Contents>',
        '<Contents><Key>data/sub/X.csv</Key></Contents>',
        '<CommonPrefixes><Prefix>data/sub</Prefix></CommonPrefixes>',
        '<Contents><Key>data/X.csv</Key><Size>-1</Size></Contents>',
        FILE + FILE.replace('152', '153'),
    ],
)
def test_s3_rejects_outside_or_conflicting_entries(monkeypatch, contents):
    transport, _, responses = https_client(monkeypatch, s3_page(contents))
    with pytest.raises(SourceIntegrityError):
        s3_inventory(transport, '*')
    assert responses[0].released


def test_s3_rejects_repeated_token(monkeypatch):
    transport, _, _ = https_client(monkeypatch, s3_page(FILE, token='same'))
    with pytest.raises(SourceIntegrityError):
        s3_inventory(transport, '*', continuation_token='same')


def test_s3_empty_invalid_and_bounded_pages(monkeypatch):
    transport, _, responses = https_client(monkeypatch, s3_page(), b'<html/>', s3_page(FILE), s3_page(FILE + DIR))
    assert s3_inventory(transport, '*').entries == ()
    with pytest.raises(SourceIntegrityError):
        s3_inventory(transport, '*')
    with pytest.raises(SourceIntegrityError, match='limite de bytes'):
        s3_inventory(transport, '*', max_bytes=10)
    with pytest.raises(SourceIntegrityError, match='tamanho de página'):
        s3_inventory(transport, '*', page_size=1)
    assert all(response.released for response in responses)


@pytest.mark.parametrize('label', ['ans-ftp', 'ans-https', 'datasus-ftp'])
def test_replay_preserved_live_inventory(label):
    directory = Path(__file__).resolve().parents[1] / 'docs/studies/research/2026-12-30-inventario-fisico'
    metadata = json.loads((directory / (label + '.json')).read_text())
    original = (directory / metadata['original']).read_bytes()
    evidence = ListingEvidence(metadata['url'], metadata['method'], original)
    assert evidence.sha256 == metadata['sha256']
    assert len(original) == metadata['bytes']
    entries = parse_apache_index(evidence) if label == 'ans-https' else parse_ftp_listing(evidence)
    selected = sorted(
        (entry for entry in entries if fnmatch.fnmatchcase(entry.name, metadata['selection_pattern'])),
        key=lambda entry: (not entry.is_directory, entry.name),
    )
    assert [entry.name for entry in selected] == metadata['selected_names']
    if proof := metadata.get('validated_file'):
        entry = next(entry for entry in selected if entry.name == proof['name'])
        assert entry.kind == 'file'
        assert entry.validators.size == proof['validators']['size']


def record_live_inventory(page, label, pattern, address=None, validated=None):
    """Preserva as respostas públicas de homologação quando solicitado."""
    if path := os.getenv('INVENTORY_EVIDENCE_DIR'):
        directory = Path(path)
        directory.mkdir(parents=True, exist_ok=True)
        evidence = page.evidence[0]
        original = label + '.original'
        (directory / original).write_bytes(evidence.payload)
        result = {
            'url': evidence.url,
            'method': evidence.method,
            'sha256': evidence.sha256,
            'original': original,
            'bytes': len(evidence.payload),
            'captured_at': datetime.now(UTC).isoformat(),
            'parameters': dict(evidence.parameters),
            'headers': dict(evidence.headers),
            'connection_address': evidence.connection_address or address,
            'selection_pattern': pattern,
            'selected_names': [entry.name for entry in page.entries],
        }
        if validated is not None:
            entry, validators = validated
            result['validated_file'] = {'name': entry.name, 'validators': asdict(validators)}
        (directory / (label + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')


@pytest.mark.network
def test_real_ans_ftp_inventory_and_validators():
    transport = FtpTransport(
        'ftp.dadosabertos.ans.gov.br',
        '/FTP/PDA/operadoras_de_plano_de_saude_ativas',
        timeout=20,
        retry=RetryPolicy(attempts=1),
        connection_address=os.getenv('ANS_INVENTORY_FTP_ADDRESS'),
    )
    page = ftp_inventory(transport, '*.csv')
    assert page.entries
    entry = page.select_file(page.entries[0].name)
    validators = transport.metadata(entry.name)
    assert validators.size and validators.modified
    assert entry.validators.size == validators.size
    record_live_inventory(page, 'ans-ftp', '*.csv', validated=(entry, validators))
    print('ANS FTP', page.evidence[0].method, page.evidence[0].sha256, len(page.entries), entry.name, validators.size)


@pytest.mark.network
def test_real_ans_apache_inventory(monkeypatch):
    directory = 'https://dadosabertos.ans.gov.br/FTP/PDA/operadoras_de_plano_de_saude_ativas/'
    if address := os.getenv('ANS_INVENTORY_HTTPS_ADDRESS'):
        # Um endereço resolvido externamente permite repetir o ensaio sem
        # alterar o hostname/SNI, a política TLS ou a configuração do host.
        verified_address = str(ip_address(address))
        resolver = socket.getaddrinfo

        def resolve(host, port, *args, **kwargs):
            return resolver(verified_address if host == 'dadosabertos.ans.gov.br' else host, port, *args, **kwargs)

        monkeypatch.setattr(socket, 'getaddrinfo', resolve)
    page = apache_inventory(HttpsTransport(directory, timeout=20), directory, '*.csv')
    assert page.entries
    assert page.select_file(page.entries[0].name).url.startswith(directory)
    record_live_inventory(page, 'ans-https', '*.csv', os.getenv('ANS_INVENTORY_HTTPS_ADDRESS'))
    print('ANS HTTPS', page.evidence[0].sha256, len(page.entries), page.entries[0].name)


@pytest.mark.network
def test_real_datasus_ftp_inventory_and_validators():
    transport = FtpTransport(
        'ftp2.datasus.gov.br',
        '/public/sistemas/tup/downloads',
        timeout=20,
        retry=RetryPolicy(attempts=1),
    )
    page = ftp_inventory(transport, 'TabelaUnificada_*.zip')
    assert page.entries
    entry = page.select_file(page.entries[-1].name)
    validators = transport.metadata(entry.name)
    assert validators.size and validators.modified
    record_live_inventory(page, 'datasus-ftp', 'TabelaUnificada_*.zip', validated=(entry, validators))
    print(
        'DATASUS FTP', page.evidence[0].method, page.evidence[0].sha256, len(page.entries), entry.name, validators.size
    )
