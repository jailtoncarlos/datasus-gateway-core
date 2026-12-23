"""Armazenamento por conteúdo: JSON canônico, escrita atômica, trava e cache de originais.

Une `extractor/storage.py` e `source.py` do sia-sus-datasource (na época sia-sus-gateway) com `store.py` do cnes-datasource (na época cnes-gateway).
"""

import fcntl
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from datasus_gateway_core.errors import GatewayError, SourceIntegrityError, SourceUnavailableError
from datasus_gateway_core.provenance import Batch, Listing, SourceFile
from datasus_gateway_core.transport import Transport

LOCK_NAME = '.extract.lock'
POINTER = 'current.json'
DEFAULT_MAX_DOWNLOAD_BYTES = 256 * 1024**2
_SHA256 = re.compile(r'[0-9a-f]{64}')
_PARTS = 'abcdefghijklmnopqrstuvwxyz'


def canonical(value: object) -> bytes:
    """JSON UTF-8 estável: chaves ordenadas, sem espaço incidental, sem `NaN`, com quebra final."""
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n'
    ).encode()


def sha256_bytes(data: bytes) -> str:
    """SHA-256 hexadecimal de bytes em memória."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """SHA-256 em streaming."""
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@contextmanager
def _directory_handle(path: Path) -> Iterator[int]:
    fd = os.open(path, os.O_RDONLY)
    try:
        yield fd
    finally:
        os.close(fd)


def atomic_write(path: Path, data: bytes) -> bool:
    """Troca o arquivo inteiro com `fsync` do arquivo e do diretório.

    Returns:
        `False` se o arquivo já tinha exatamente esses bytes (nada foi gravado).
    """
    path = Path(path)
    if path.is_file() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
        temporary = None
        with _directory_handle(path.parent) as fd:
            os.fsync(fd)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return True


def atomic_json(path: Path, value: object) -> bool:
    """`atomic_write` do JSON canônico."""
    return atomic_write(path, canonical(value))


@contextmanager
def extraction_lock(root: Path) -> Iterator[Path]:
    """Impede dois escritores no mesmo diretório; falha em vez de esperar (POSIX `flock`)."""
    root = Path(root)
    try:
        root.mkdir(parents=True, exist_ok=True)
        fd = os.open(root / LOCK_NAME, os.O_CREAT | os.O_RDWR, 0o644)
    except OSError as exc:
        raise GatewayError(f'Diretório sem permissão de escrita: {root}.') from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise GatewayError(f'Já existe um escritor ativo em {root}.') from exc
        try:
            yield root / LOCK_NAME
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def verify_object(root: Path, record: dict[str, object]) -> Path:
    """Confere um objeto registrado: caminho contido na raiz, tamanho e SHA-256.

    Args:
        root: Raiz do armazenamento.
        record: `path` relativo, `byte_size` e `sha256`.

    Raises:
        SourceIntegrityError: Se o objeto faltar, sair da raiz ou divergir.
    """
    try:
        base = Path(root).resolve()
        path = (base / str(record['path'])).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            raise ValueError
        if path.stat().st_size != record['byte_size'] or sha256_file(path) != record['sha256']:
            raise ValueError
        return path
    except (OSError, KeyError, ValueError) as exc:
        raise SourceIntegrityError('Objeto ausente, fora da raiz ou com integridade divergente.') from exc


def validate_parts(parts: list[str]) -> None:
    """Partes de um lote: um arquivo sem sufixo, ou `a`, `b`, … contíguos a partir de `a`."""
    if not parts or (parts != [''] and parts != list(_PARTS[: len(parts)])):
        raise SourceIntegrityError('Lote com partes ausentes, duplicadas ou ambíguas.')


class FileCache:
    """Cache imutável de originais por conteúdo, com ponteiro e manifesto de lote.

    Leiaute (o mesmo do sia-sus-datasource (na época sia-sus-gateway)): `<raiz>/<chave>/<sha256><sufixo>` e
    `<raiz>/<chave>/current.json`; o lote fica em `<raiz>/<nome do lote>`.

    Args:
        root: Raiz do cache.
        transport: De onde baixar.
        max_bytes: Teto do arquivo comprimido.
        now: Relógio injetável, em UTC.
    """

    def __init__(
        self,
        root: Path,
        transport: Transport,
        *,
        max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Exige teto positivo."""
        if max_bytes <= 0:
            raise ValueError('O limite de bytes deve ser positivo.')
        self.root = Path(root)
        self.transport = transport
        self.max_bytes = max_bytes
        self.now = now

    def _directory(self, filename: str, key: str | None) -> Path:
        directory = key or filename
        if '/' in directory or directory in {'', '.', '..'}:
            raise ValueError('Chave de cache inválida.')
        return self.root / directory

    def acquire(
        self, filename: str, *, key: str | None = None, refresh: bool = True, min_bytes: int = 1
    ) -> tuple[Path, SourceFile]:
        """Baixa a versão atual ou, com `refresh=False`, verifica a cópia local sem rede.

        Grava `<sha256><sufixo>` e só depois troca o ponteiro: uma falha não apaga a
        versão anterior. Versões anteriores ficam no diretório.
        """
        directory = self._directory(filename, key)
        if not refresh:
            return self.cached(filename, key=key)
        validators = self.transport.metadata(filename)
        directory.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
                temporary = Path(stream.name)
                digest = hashlib.sha256()
                total = 0

                def receive(block: bytes) -> None:
                    nonlocal total
                    total += len(block)
                    if total > self.max_bytes:
                        raise SourceIntegrityError('Arquivo excede o limite de download.')
                    digest.update(block)
                    stream.write(block)

                self.transport.download(filename, receive)
                stream.flush()
                os.fsync(stream.fileno())
            if total < min_bytes:
                raise SourceIntegrityError('Arquivo vazio ou menor que o mínimo do formato.')
            if validators.size is not None and validators.size != total:
                raise SourceIntegrityError(
                    f'{filename}: {total} bytes recebidos, o servidor informou {validators.size}.'
                )
            source = SourceFile(
                filename, self.transport.url(filename), digest.hexdigest(), self.now(), total, validators
            )
            path = directory / f'{source.sha256}{Path(filename).suffix}'
            temporary.replace(path)
            temporary = None
            atomic_json(directory / POINTER, source.to_json())
            return path, source
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def cached(self, filename: str, *, key: str | None = None) -> tuple[Path, SourceFile]:
        """Lê o ponteiro e confere tamanho, teto e hash da cópia local."""
        pointer = self._directory(filename, key) / POINTER
        if not pointer.exists():
            raise SourceUnavailableError(f'Sem cópia local de {filename}.')
        try:
            source = SourceFile.from_json(json.loads(pointer.read_text()))
            if source.filename != filename:
                raise ValueError('Ponteiro de outro arquivo.')
            return self._verified(pointer.parent, source), source
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise SourceIntegrityError(f'Cópia local de {filename} inválida; atualize a fonte.') from exc

    def _verified(self, directory: Path, source: SourceFile) -> Path:
        path = directory / f'{source.sha256}{Path(source.filename).suffix}'
        size = path.stat().st_size
        if size != source.byte_size or size > self.max_bytes or sha256_file(path) != source.sha256:
            raise ValueError('Tamanho ou hash divergente.')
        return path

    def acquire_batch(
        self, manifest: str, pattern: str, part_of: Callable[[str], str | None], *, refresh: bool = True
    ) -> tuple[Batch, tuple[Path, ...]]:
        """Adquire todas as partes de um lote e grava o manifesto só após sucesso integral.

        Args:
            manifest: Nome do arquivo do manifesto na raiz (no sia, `<arquivo>.month.json`).
            pattern: Padrão `fnmatch` das partes na listagem.
            part_of: Devolve o sufixo da parte (`''`, `'a'`, …) ou `None` para ignorar o nome.
            refresh: `False` lê o manifesto e confere cada cópia, sem rede.
        """
        pointer = self.root / manifest
        if not refresh:
            return self._cached_batch(pointer, part_of)
        observed_at = self.now()
        names = [n for n in self.transport.list_names(pattern) if part_of(n) is not None]
        if not names:
            raise SourceUnavailableError(f'Lote não publicado: {pattern}.')
        names.sort(key=lambda n: part_of(n) or '')
        validate_parts([part_of(n) or '' for n in names])
        acquired = [self.acquire(name) for name in names]
        listing = Listing(self.transport.url(pattern).rsplit('/', 1)[0] + '/', observed_at, tuple(names), pattern)
        batch = Batch(listing, tuple(source for _, source in acquired))
        # JSON canônico, como o current.json: bytes estáveis. A leitura do .month.json do sia não depende dos bytes.
        atomic_json(pointer, self._batch_json(batch, part_of))
        return batch, tuple(path for path, _ in acquired)

    @staticmethod
    def _batch_json(batch: Batch, part_of: Callable[[str], str | None]) -> list[dict[str, object]]:
        listing = {
            'authority': batch.listing.authority,
            'observed_at': str(batch.listing.observed_at),
            'pattern': batch.listing.pattern,
        }
        return [
            {'part': part_of(source.filename) or '', 'source': source.to_json(), 'listing': listing}
            for source in batch.files
        ]

    def _cached_batch(self, pointer: Path, part_of: Callable[[str], str | None]) -> tuple[Batch, tuple[Path, ...]]:
        if not pointer.exists():
            raise SourceUnavailableError('Sem manifesto local do lote completo.')
        try:
            records = json.loads(pointer.read_text())
            sources = tuple(SourceFile.from_json(record['source']) for record in records)
            parts = [record['part'] for record in records]
            if parts != [part_of(s.filename) for s in sources]:
                raise ValueError('Parte divergente do nome.')
            validate_parts(parts)
            paths = tuple(self._verified(self.root / s.filename, s) for s in sources)
            info = records[0].get('listing') or {}
            observed = info.get('observed_at') or str(min(s.downloaded_at for s in sources))
            listing = Listing(
                info.get('authority') or sources[0].url.rsplit('/', 1)[0] + '/',
                datetime.fromisoformat(observed),
                tuple(s.filename for s in sources),
                info.get('pattern') or '',
            )
            return Batch(listing, sources), paths
        except (OSError, ValueError, KeyError, TypeError, IndexError, SourceIntegrityError) as exc:
            raise SourceIntegrityError('Manifesto ou cópia do lote inválido.') from exc
