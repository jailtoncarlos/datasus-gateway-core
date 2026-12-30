"""Inventário físico limitado de diretórios públicos, independente da semântica da fonte."""

import fnmatch
import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from ftplib import FTP, all_errors, error_perm
from html.parser import HTMLParser
from typing import Literal, Protocol
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree

import urllib3

from datasus_gateway_core.errors import GatewayError, SourceConnectionError, SourceIntegrityError
from datasus_gateway_core.https import HttpsTransport
from datasus_gateway_core.transport import BLOCK_SIZE, FtpTransport, RemoteValidators, check_name, retry_call

DEFAULT_MAX_BYTES = 4 * 1024**2
_NO_VALIDATORS = RemoteValidators()
EntryKind = Literal['file', 'directory', 'unknown']
FtpFormat = Literal['mlsd', 'list', 'nlst']
_UNSUPPORTED = frozenset({'500', '501', '502', '504'})
_UNIX = re.compile(
    r'(?P<mode>[-dlbcps][rwxStTs-]{9}[+@.]?)\s+\d+\s+\S+\s+\S+\s+'
    r'(?P<size>\d+)\s+(?P<date>\S+\s+\d{1,2}\s+\S+) (?P<name>.+)'
)
_DOS = re.compile(
    r'(?P<date>\d{2}-\d{2}-\d{2,4}\s+\d{2}:\d{2}(?:AM|PM))\s+'
    r'(?P<size><DIR>|\d+)\s+(?P<name>.+)',
    re.IGNORECASE,
)
_APACHE_DATE = r'(?:\d{4}-\d{2}-\d{2}|\d{2}-[A-Za-z]{3}-\d{4})\s+\d{2}:\d{2}'
_APACHE_SIZE = r'(?:\d+(?:\.\d+)?[KMGTPE]?|-)'
_APACHE_PRE = re.compile(rf'\s+({_APACHE_DATE})\s+({_APACHE_SIZE})(?:\s|$)')


@dataclass(frozen=True)
class InventoryEntry:
    """Filho físico imediato da origem declarada.

    Validadores da listagem são observações, não prova de identidade da edição
    adquirida. Os fatos textuais preservam a semântica original da listagem.
    """

    kind: EntryKind
    name: str
    path: str
    url: str
    validators: RemoteValidators = _NO_VALIDATORS
    facts: tuple[tuple[str, str], ...] = ()

    @property
    def is_directory(self) -> bool:
        """Indica se a listagem identifica um diretório."""
        return self.kind == 'directory'


@dataclass(frozen=True)
class ListingEvidence:
    """Resposta original da consulta, com identidade e método por página."""

    url: str
    method: str
    payload: bytes
    parameters: tuple[tuple[str, str], ...] = ()
    connection_address: str | None = None
    headers: tuple[tuple[str, str], ...] = ()

    @property
    def sha256(self) -> str:
        """Identifica os bytes preservados, inclusive quebras de linha."""
        return hashlib.sha256(self.payload).hexdigest()


@dataclass(frozen=True)
class InventoryPage:
    """Entradas deduplicadas e evidências; cursor S3 indica continuação explícita."""

    entries: tuple[InventoryEntry, ...]
    evidence: tuple[ListingEvidence, ...]
    continuation_token: str | None = None

    def select_file(self, name: str) -> InventoryEntry:
        """Exige seleção exata de arquivo comprovado pela listagem."""
        _valid_name(name)
        for entry in self.entries:
            if entry.name == name and entry.kind == 'file':
                return entry
        raise ValueError('Arquivo não confirmado pelo inventário consultado.')


def _valid_name(name: str) -> None:
    check_name(name, None)
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError('Nome contém caractere de controle.')


def _directory(url: str) -> str:
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {'ftp', 'http', 'https'}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or '?' in url
        or '#' in url
        or '\\' in url
        or any(ord(char) <= 32 or ord(char) == 127 for char in url)
    ):
        raise ValueError('Origem de diretório inválida.')
    if not parsed.path.startswith('/') and parsed.path:
        raise ValueError('Diretório absoluto obrigatório.')
    if parsed.port == 0:
        raise ValueError('Porta de origem inválida.')
    for component in parsed.path.strip('/').split('/') if parsed.path.strip('/') else ():
        _valid_name(_decode_component(component))
    if '//' in parsed.path:
        raise ValueError('Diretório contém componentes vazios.')
    return url.rstrip('/') + '/'


def _decode_component(component: str) -> str:
    if re.search(r'%(?![0-9a-fA-F]{2})', component):
        raise ValueError('Escape de URL inválido.')
    return unquote(component, errors='strict')


def _ftp_url(transport: FtpTransport) -> str:
    components = transport.directory.strip('/').split('/') if transport.directory != '/' else []
    for component in components:
        _valid_name(component)
    encoded = '/'.join(quote(component, safe='') for component in components)
    return _directory(f'ftp://{transport.host}/{encoded}')


def _entry(
    directory: str,
    name: str,
    kind: EntryKind,
    *,
    validators: RemoteValidators = _NO_VALIDATORS,
    facts: tuple[tuple[str, str], ...] = (),
) -> InventoryEntry:
    _valid_name(name)
    suffix = '/' if kind == 'directory' else ''
    path = unquote(urlsplit(directory).path, errors='strict') + name + suffix
    return InventoryEntry(kind, name, path, directory + quote(name, safe='') + suffix, validators, facts)


def _limits(max_entries: int, max_bytes: int) -> None:
    if max_entries <= 0 or max_bytes <= 0:
        raise ValueError('Limites de inventário precisam ser positivos.')


def _deduplicate(entries: Iterable[InventoryEntry]) -> dict[str, InventoryEntry]:
    found: dict[str, InventoryEntry] = {}
    for entry in entries:
        previous = found.get(entry.name)
        if previous is not None and previous != entry:
            raise SourceIntegrityError('Inventário apresenta entradas conflitantes para o mesmo nome.')
        found[entry.name] = entry
    return found


def _select(
    entries: Iterable[InventoryEntry], pattern: str, allowed: tuple[str | None, ...], max_entries: int
) -> tuple[InventoryEntry, ...]:
    found = _deduplicate(entries)
    selected = [
        item
        for item in found.values()
        if fnmatch.fnmatchcase(item.name, pattern)
        and (item.kind == 'directory' or all(rule is None or re.fullmatch(rule, item.name) for rule in allowed))
    ]
    if len(selected) > max_entries:
        raise SourceIntegrityError('Inventário selecionado excede o teto; restrinja o padrão ou diretório.')
    return tuple(sorted(selected, key=lambda item: (item.kind != 'directory', item.name)))


def _ftp_payload(ftp: FTP, command: str, max_bytes: int) -> bytes:
    ftp.voidcmd('TYPE A')
    data = bytearray()
    with ftp.transfercmd(command.upper()) as connection:
        while block := connection.recv(BLOCK_SIZE):
            if len(data) + len(block) > max_bytes:
                raise SourceIntegrityError('Listagem FTP excede o limite de bytes.')
            data.extend(block)
    ftp.voidresp()
    return bytes(data)


def _ftp_lines(payload: bytes, encoding: str) -> list[str]:
    try:
        return payload.decode(encoding).splitlines()
    except UnicodeError as exc:
        raise SourceIntegrityError('Codificação da listagem FTP inválida.') from exc


def _mlsd(line: str, directory: str) -> InventoryEntry | None:
    fields, separator, name = line.partition(' ')
    if not separator or not fields.endswith(';'):
        raise SourceIntegrityError('Linha MLSD inválida.')
    facts: dict[str, str] = {}
    for field in fields[:-1].split(';'):
        key, equal, value = field.partition('=')
        if not equal or not key or key.casefold() in facts:
            raise SourceIntegrityError('Fato MLSD inválido ou repetido.')
        facts[key.casefold()] = value
    kind = facts.get('type', '').casefold()
    if kind not in {'file', 'dir'}:
        if kind in {'cdir', 'pdir'} or kind.startswith('os.'):
            return None
        raise SourceIntegrityError('Tipo MLSD não identificado.')
    if name in {'.', '..'}:
        return None
    size = facts.get('size')
    if size is not None and (not size.isascii() or not size.isdigit()):
        raise SourceIntegrityError('Tamanho MLSD inválido.')
    modified = facts.get('modify')
    if modified is not None and not re.fullmatch(r'[0-9]{14}(?:\.[0-9]+)?', modified):
        raise SourceIntegrityError('Data MLSD inválida.')
    return _entry(
        directory,
        name,
        'directory' if kind == 'dir' else 'file',
        validators=RemoteValidators(modified=modified, size=int(size) if size is not None and kind == 'file' else None),
        facts=tuple(sorted(facts.items())),
    )


def _list_line(line: str, directory: str) -> InventoryEntry | None:
    if line.startswith('total ') and line[6:].strip().isdigit():
        return None
    unix = _UNIX.fullmatch(line)
    dos = _DOS.fullmatch(line)
    facts: tuple[tuple[str, str], ...]
    if unix is not None:
        name = unix['name']
        mode = unix['mode']
        if mode[0] not in {'-', 'd'} or name in {'.', '..'}:
            return None
        kind: EntryKind = 'directory' if mode.startswith('d') else 'file'
        size = int(unix['size']) if kind == 'file' else None
        facts = (('list_date', unix['date']), ('mode', mode))
    elif dos is not None:
        name = dos['name']
        if name in {'.', '..'}:
            return None
        kind = 'directory' if dos['size'].upper() == '<DIR>' else 'file'
        size = int(dos['size']) if kind == 'file' else None
        facts = (('list_date', dos['date']),)
    else:
        raise SourceIntegrityError('Formato de linha LIST FTP desconhecido.')
    return _entry(directory, name, kind, validators=RemoteValidators(size=size), facts=facts)


def _nlst_name(line: str, directory: str, files_only: bool) -> InventoryEntry | None:
    parent = unquote(urlsplit(directory).path)
    name = line.removeprefix(parent) if line.startswith(parent) else line
    if name in {'.', '..'}:
        return None
    return _entry(directory, name, 'file' if files_only else 'unknown')


def parse_ftp_listing(
    evidence: ListingEvidence, *, encoding: str = 'utf-8', nlst_files_only: bool = False
) -> tuple[InventoryEntry, ...]:
    """Interpreta MLSD, LIST Unix/DOS e NLST; nomes sem tipo continuam desconhecidos."""
    directory = _directory(evidence.url)
    if urlsplit(directory).scheme != 'ftp':
        raise ValueError('Evidência não pertence ao protocolo FTP.')
    if evidence.method not in {'mlsd', 'list', 'nlst'}:
        raise ValueError('Método de listagem FTP desconhecido.')
    entries = []
    for line in _ftp_lines(evidence.payload, encoding):
        if not line:
            continue
        try:
            if evidence.method == 'mlsd':
                item = _mlsd(line, directory)
            elif evidence.method == 'list':
                item = _list_line(line, directory)
            else:
                item = _nlst_name(line, directory, nlst_files_only)
        except ValueError as exc:
            raise SourceIntegrityError('Entrada FTP inválida.') from exc
        if item is not None:
            entries.append(item)
    return tuple(_deduplicate(entries).values())


def ftp_inventory(
    transport: FtpTransport,
    pattern: str,
    *,
    max_entries: int = 1000,
    max_bytes: int = DEFAULT_MAX_BYTES,
    formats: tuple[FtpFormat, ...] = ('mlsd', 'list'),
    nlst_files_only: bool = False,
) -> InventoryPage:
    """Consulta um diretório pelo mesmo transporte FTP usado na aquisição.

    A lista de métodos é explícita por fonte. A ausência do comando, comprovada
    por resposta FTP, é o único motivo para passar ao método seguinte. NLST
    sem garantia declarada de somente arquivos deixa o tipo desconhecido.
    """
    _limits(max_entries, max_bytes)
    if not formats or len(set(formats)) != len(formats) or not set(formats) <= {'mlsd', 'list', 'nlst'}:
        raise ValueError('Métodos FTP inválidos.')
    directory = _ftp_url(transport)

    def operation() -> tuple[ListingEvidence, str]:
        try:
            for index, method in enumerate(formats):
                ftp = transport._connect()
                try:
                    try:
                        payload = _ftp_payload(ftp, method, max_bytes)
                    except error_perm as exc:
                        if str(exc)[:3] in _UNSUPPORTED and index + 1 < len(formats):
                            continue
                        raise
                    peer = str(ftp.sock.getpeername()[0]) if ftp.sock is not None else transport.connection_address
                    return ListingEvidence(directory, method, payload, connection_address=peer), ftp.encoding
                finally:
                    ftp.close()
        except all_errors as exc:
            raise SourceConnectionError('A fonte FTP não concluiu o inventário.') from exc
        raise GatewayError('Nenhum método FTP configurado concluiu o inventário.')

    evidence, encoding = retry_call(operation, transport.retry)
    entries = parse_ftp_listing(evidence, encoding=encoding, nlst_files_only=nlst_files_only)
    return InventoryPage(_select(entries, pattern, (transport.allowed,), max_entries), (evidence,))


class _IndexParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.index = False
        self.heading = False
        self.facts: dict[str, tuple[tuple[str, str], ...]] = {}
        self.row: list[str] | None = None
        self.row_links: list[tuple[int, str]] = []
        self.in_cell = False
        self.pre = False
        self.pre_link: str | None = None
        self.after_link = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {'title', 'h1'}:
            self.heading = True
        if tag == 'a' and (link := dict(attrs).get('href')):
            self.links.append(link)
            if self.row is not None and self.in_cell:
                self.row_links.append((len(self.row) - 1, link))
            if self.pre:
                self.pre_link = link
                self.after_link = False
        if tag == 'tr':
            self.row = []
            self.row_links = []
        if tag == 'td' and self.row is not None:
            self.row.append('')
            self.in_cell = True
        if tag == 'pre':
            self.pre = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {'title', 'h1'}:
            self.heading = False
        if tag == 'td':
            self.in_cell = False
        if tag == 'tr' and self.row is not None:
            for index, link in self.row_links:
                if index + 2 < len(self.row):
                    self._record_facts(link, self.row[index + 1], self.row[index + 2])
            self.row = None
        if tag == 'a' and self.pre:
            self.after_link = True
        if tag == 'pre':
            self.pre = False
            self.pre_link = None

    def handle_data(self, data: str) -> None:
        if self.heading and 'index of' in data.casefold():
            self.index = True
        if self.row is not None and self.in_cell:
            self.row[-1] += data
        if self.pre_link is not None and self.after_link:
            if match := _APACHE_PRE.match(data):
                self._record_facts(self.pre_link, *match.groups())
            self.after_link = False

    def _record_facts(self, link: str, date: str, size: str) -> None:
        date, size = date.strip(), size.strip()
        if not re.fullmatch(_APACHE_DATE, date) or not re.fullmatch(_APACHE_SIZE, size):
            return
        facts = (('apache_date', date), ('apache_size', size))
        if link in self.facts and self.facts[link] != facts:
            raise SourceIntegrityError('Índice Apache possui metadados conflitantes para o mesmo link.')
        self.facts[link] = facts


def parse_apache_index(evidence: ListingEvidence, *, encoding: str = 'utf-8') -> tuple[InventoryEntry, ...]:
    """Interpreta somente filhos diretos, recusando codificações ambíguas."""
    directory = _directory(evidence.url)
    if urlsplit(directory).scheme not in {'http', 'https'}:
        raise ValueError('Evidência não pertence ao protocolo HTTP(S).')
    parser = _IndexParser()
    try:
        parser.feed(evidence.payload.decode(encoding))
        parser.close()
    except UnicodeError as exc:
        raise SourceIntegrityError('Codificação do índice HTTP inválida.') from exc
    if not parser.index:
        raise SourceIntegrityError('Resposta não corresponde a um índice Apache.')
    entries: dict[str, tuple[str, InventoryEntry]] = {}
    for link in parser.links:
        try:
            if link != link.strip() or any(ord(char) < 32 or ord(char) == 127 for char in link):
                continue
            parsed = urlsplit(link)
            if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or parsed.path.startswith('/'):
                continue
            folder = parsed.path.endswith('/')
            name = _decode_component(parsed.path.removesuffix('/'))
            facts = parser.facts.get(link, ())
            display_size = dict(facts).get('apache_size', '')
            size = int(display_size) if not folder and display_size.isascii() and display_size.isdigit() else None
            item = _entry(
                directory, name, 'directory' if folder else 'file', validators=RemoteValidators(size=size), facts=facts
            )
        except ValueError:
            continue
        if name in entries and entries[name][0] != parsed.path:
            raise SourceIntegrityError('Índice HTTP possui nomes ambiguamente codificados.')
        entries[name] = (parsed.path, item)
    return tuple(item for _, item in entries.values())


class _HttpIndexResponse(Protocol):
    @property
    def status(self) -> int: ...
    @property
    def url(self) -> str: ...
    @property
    def headers(self) -> Mapping[str, str]: ...
    @property
    def body(self) -> bytes: ...


class _HttpIndexPolicy(Protocol):
    @property
    def max_redirects(self) -> int: ...


class HttpIndexClient(Protocol):
    """Subconjunto do HttpClient genérico, também substituível por fixtures."""

    @property
    def policy(self) -> _HttpIndexPolicy:
        """Política configurada para o cliente utilizado na aquisição."""

    def request(
        self, method: str, url: str, *, headers: Mapping[str, str], max_bytes: int, refresh: bool, use_cache: bool
    ) -> _HttpIndexResponse:
        """Consulta a origem usando sua política de transporte."""


def _https_evidence(
    transport: HttpsTransport, url: str, method: str, max_bytes: int, fields: Mapping[str, str] | None = None
) -> ListingEvidence:
    response = transport._request('GET', url, fields=fields)
    try:
        if response.status != 200:
            raise SourceIntegrityError('Resposta parcial não constitui inventário.')
        payload = response.read(max_bytes + 1)
        if len(payload) > max_bytes:
            raise SourceIntegrityError('Inventário HTTPS excede o limite de bytes.')
        headers = tuple(
            sorted(
                (key.lower(), value)
                for key, value in response.headers.items()
                if key.lower() in {'etag', 'last-modified', 'content-type', 'content-length'}
            )
        )
        return ListingEvidence(url, method, payload, tuple(sorted((fields or {}).items())), headers=headers)
    except urllib3.exceptions.HTTPError as exc:
        raise SourceConnectionError('Inventário HTTPS interrompido.') from exc
    finally:
        transport._release(response)


def apache_inventory(
    transport: HttpsTransport | HttpIndexClient,
    directory_url: str,
    pattern: str,
    *,
    max_entries: int = 1000,
    max_bytes: int = DEFAULT_MAX_BYTES,
    encoding: str = 'utf-8',
    allowed: str | None = None,
) -> InventoryPage:
    """Consulta um índice Apache no diretório aprovado pelo especialista."""
    _limits(max_entries, max_bytes)
    directory = _directory(directory_url)
    if urlsplit(directory).scheme not in {'http', 'https'}:
        raise ValueError('Índice Apache requer HTTP(S).')
    if isinstance(transport, HttpsTransport):
        if directory != _directory(transport.base_url):
            raise ValueError('Diretório fora da configuração do transporte.')
        evidence = _https_evidence(transport, directory, 'apache', max_bytes)
        transport_allowed = transport.allowed
    else:
        if transport.policy.max_redirects != 0:
            raise ValueError('O inventário HTTP exige redirecionamentos desabilitados.')
        response = transport.request(
            'GET', directory, headers={'Accept': 'text/html'}, max_bytes=max_bytes, refresh=True, use_cache=False
        )
        if response.status != 200 or response.url != directory:
            raise SourceIntegrityError('Índice HTTP mudou de URL ou retornou resposta incompleta.')
        if len(response.body) > max_bytes:
            raise SourceIntegrityError('Índice HTTP excede o limite de bytes.')
        evidence = ListingEvidence(
            directory,
            'apache',
            response.body,
            headers=tuple(
                sorted(
                    (key.lower(), value)
                    for key, value in response.headers.items()
                    if key.lower() in {'etag', 'last-modified', 'content-type', 'content-length'}
                )
            ),
        )
        transport_allowed = None
    entries = parse_apache_index(evidence, encoding=encoding)
    return InventoryPage(_select(entries, pattern, (transport_allowed, allowed), max_entries), (evidence,))


def _s3_entries(
    evidence: ListingEvidence, prefix: str, query_prefix: str, directory: str
) -> tuple[list[InventoryEntry], str | None]:
    try:
        root = ElementTree.fromstring(evidence.payload)
    except ElementTree.ParseError as exc:
        raise SourceIntegrityError('XML do inventário S3 inválido.') from exc
    truncated = root.findtext('{*}IsTruncated')
    if root.tag.rsplit('}', 1)[-1] != 'ListBucketResult' or truncated not in {'true', 'false'}:
        raise SourceIntegrityError('Resposta não é uma listagem S3.')
    entries = []
    for element in root.findall('{*}Contents') + root.findall('{*}CommonPrefixes'):
        folder = element.tag.rsplit('}', 1)[-1] == 'CommonPrefixes'
        key = element.findtext('{*}Prefix' if folder else '{*}Key') or ''
        if not key.startswith(query_prefix):
            raise SourceIntegrityError('Listagem S3 fora do prefixo autorizado.')
        name = key[len(prefix) :]
        if not name:
            continue  # Marcador do próprio diretório S3.
        if folder:
            if not name.endswith('/'):
                raise SourceIntegrityError('Diretório S3 inválido.')
            name = name[:-1]
        elif name.endswith('/'):
            continue  # Marcador de subdiretório; CommonPrefixes fornece sua identidade.
        if '/' in name:
            raise SourceIntegrityError('Listagem S3 não respeitou o delimitador de diretório.')
        size = element.findtext('{*}Size')
        if size is not None and (not size.isascii() or not size.isdigit()):
            raise SourceIntegrityError('Tamanho S3 inválido.')
        facts = tuple(
            (tag, value)
            for tag in ('LastModified', 'StorageClass')
            if (value := element.findtext('{*}' + tag)) is not None
        )
        try:
            entries.append(
                _entry(
                    directory,
                    name,
                    'directory' if folder else 'file',
                    validators=RemoteValidators(
                        size=int(size) if size is not None and not folder else None, etag=element.findtext('{*}ETag')
                    ),
                    facts=facts,
                )
            )
        except ValueError as exc:
            raise SourceIntegrityError('Nome S3 inválido.') from exc
    token = root.findtext('{*}NextContinuationToken') if truncated == 'true' else None
    if truncated == 'true' and not token:
        raise SourceIntegrityError('Listagem S3 truncada sem cursor.')
    return entries, token


def s3_inventory(
    transport: HttpsTransport,
    pattern: str,
    *,
    page_size: int = 1000,
    max_pages: int = 1,
    max_bytes: int = DEFAULT_MAX_BYTES,
    continuation_token: str | None = None,
) -> InventoryPage:
    """Consulta até o número explícito de páginas S3, com cursor para retomada."""
    _limits(max_pages, max_bytes)
    if not 1 <= page_size <= 1000:
        raise ValueError('Página S3 deve conter entre 1 e 1000 entradas.')
    directory = _directory(transport.base_url)
    _directory(transport.listing_url)
    for component in transport.prefix.rstrip('/').split('/') if transport.prefix else ():
        _valid_name(component)
    if not pattern or any(char in pattern for char in '/\\') or any(ord(char) < 32 for char in pattern):
        raise ValueError('Padrão S3 deve selecionar nomes do diretório.')
    entries: list[InventoryEntry] = []
    evidence = []
    token = continuation_token
    seen = {token} if token is not None else set()
    literal_prefix = re.split(r'[*?\[]', pattern, maxsplit=1)[0]
    for _ in range(max_pages):
        fields = {
            'list-type': '2',
            'prefix': transport.prefix + literal_prefix,
            'delimiter': '/',
            'max-keys': str(page_size),
        }
        if token is not None:
            fields['continuation-token'] = token
        source = _https_evidence(transport, transport.listing_url, 's3', max_bytes, fields)
        evidence.append(source)
        page_entries, token = _s3_entries(source, transport.prefix, fields['prefix'], directory)
        if len(page_entries) > page_size:
            raise SourceIntegrityError('Listagem S3 excedeu o tamanho de página solicitado.')
        entries.extend(page_entries)
        if token is None:
            break
        if token in seen:
            raise SourceIntegrityError('Paginação S3 sem progresso.')
        seen.add(token)
    return InventoryPage(_select(entries, pattern, (transport.allowed,), page_size * max_pages), tuple(evidence), token)
