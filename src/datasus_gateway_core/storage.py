"""Armazenamento por conteúdo: JSON canônico, escrita atômica, trava e cache de originais.

Une `extractor/storage.py` e `source.py` do sia-sus-datasource (na época sia-sus-gateway) com `store.py` do cnes-datasource (na época cnes-gateway).
"""

import fcntl
import hashlib
import json
import logging
import os
import re
import tempfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from datasus_gateway_core.errors import GatewayError, SourceIntegrityError, SourceUnavailableError
from datasus_gateway_core.http import _strong_etag
from datasus_gateway_core.provenance import Batch, ConfirmationBasis, Listing, SourceFile, is_official_url
from datasus_gateway_core.sources import AcquisitionSources, SelectedSource
from datasus_gateway_core.transport import FtpTransport, LimitedReceiver, RemoteValidators, Transport

LOCK_NAME = '.extract.lock'
POINTER = 'current.json'
DEFAULT_MAX_DOWNLOAD_BYTES = 256 * 1024**2
_SHA256 = re.compile(r'[0-9a-f]{64}')
_PARTS = 'abcdefghijklmnopqrstuvwxyz'
_LOG = logging.getLogger(__name__)


class _NewerOfficialError(GatewayError):
    pass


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


def _verify_crc32(path: Path, expected: int | None) -> None:
    if expected is None:
        return
    actual = 0
    with path.open('rb') as stream:
        while block := stream.read(65536):
            actual = zlib.crc32(block, actual)
    if actual != expected:
        raise SourceIntegrityError('CRC-32 dos bytes adquiridos diverge do validador observado.')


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
        transport: Transport | AcquisitionSources,
        *,
        max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Exige teto positivo."""
        if max_bytes <= 0:
            raise ValueError('O limite de bytes deve ser positivo.')
        self.root = Path(root)
        self.sources = transport if isinstance(transport, AcquisitionSources) else None
        self.transport = transport.official if isinstance(transport, AcquisitionSources) else transport
        self.max_bytes = max_bytes
        self.now = now

    def _directory(self, filename: str, key: str | None) -> Path:
        directory = key or filename
        if '/' in directory or directory in {'', '.', '..'}:
            raise ValueError('Chave de cache inválida.')
        return self.root / directory

    def acquire(
        self,
        filename: str,
        *,
        key: str | None = None,
        refresh: bool = True,
        min_bytes: int = 1,
        force_transfer: bool = False,
        require_current: bool = False,
        observe_transfer: Callable[[int], None] | None = None,
        selected: SelectedSource | None = None,
    ) -> tuple[Path, SourceFile]:
        """Baixa a versão atual ou, com `refresh=False`, verifica a cópia local sem rede.

        Grava `<sha256><sufixo>` e só depois troca o ponteiro: uma falha não apaga a
        versão anterior. Versões anteriores ficam no diretório.

        `force_transfer` exige os bytes mesmo se a edição forte do espelho já estiver no cache.
        `require_current` recusa espelho anterior à última edição oficial e só revalida cache por ETag forte.
        `observe_transfer` recebe o tamanho de uma transferência concluída, inclusive zero bytes; reuso não chama o observador.
        `selected` fixa a origem já escolhida por `AcquisitionSources.run` para uma coleção inteira.
        """
        directory = self._directory(filename, key)
        if not refresh:
            result = self.cached(filename, key=key)
            if result[1].byte_size < min_bytes:
                raise SourceIntegrityError('Arquivo menor que o mínimo do formato.')
            return result

        def operation(selected: SelectedSource) -> tuple[Path, SourceFile]:
            return self._acquire_from(
                selected,
                filename,
                key=key,
                min_bytes=min_bytes,
                keep_newer=not require_current,
                reuse_mirror=not force_transfer,
                require_strong_mirror=require_current,
                observe_transfer=observe_transfer,
            )

        if selected is not None:
            if (
                self.sources is None
                or selected.origin not in {'oficial', 'espelho'}
                or selected.transport
                is not (self.sources.official if selected.origin == 'oficial' else self.sources.mirror)
            ):
                raise ValueError('Origem selecionada diverge da configuração do cache.')
            result = operation(selected)
        elif self.sources:
            result = self.sources.run(operation)
        else:
            result = operation(
                SelectedSource(self.transport, 'oficial' if isinstance(self.transport, FtpTransport) else None)
            )
        self._publish(directory, result[1])
        return result

    def _read_record(self, directory: Path, name: str) -> SourceFile | None:
        pointer = directory / name
        if not pointer.exists():
            return None
        try:
            source = SourceFile.from_json(json.loads(pointer.read_text()))
            self._verified(directory, source)
            return source
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise SourceIntegrityError('Registro de versão local inválido.') from exc

    @staticmethod
    def _version_key(validators: RemoteValidators) -> str:
        identity = canonical({'etag': validators.etag, 'version_id': validators.version_id, 'size': validators.size})
        return 'mirror-' + sha256_bytes(identity) + '.json'

    def _official_url(self, filename: str) -> str:
        return (self.sources.official if self.sources else self.transport).url(filename)

    def _matches_configuration(self, source: SourceFile) -> bool:
        official_url = self._official_url(source.filename)
        if source.origin == 'oficial':
            return source.url == official_url and source.official_url == official_url
        if source.origin == 'espelho':
            return bool(
                self.sources
                and self.sources.mirror
                and source.url == self.sources.mirror.url(source.filename)
                and source.official_url == official_url
            )
        # Legado sem origem continua Bronze legível, nunca base de confirmação.
        return not source.confirmation_valid

    def _write_record(self, directory: Path, name: str, source: SourceFile) -> None:
        # Preserva recibos anteriores mesmo quando o ponteiro muda de configuração.
        pointer = directory / name
        if pointer.exists():
            previous = json.loads(pointer.read_text())
            atomic_json(directory / ('receipt-' + sha256_bytes(canonical(previous)) + '.json'), previous)
        data = source.to_json()
        atomic_json(directory / ('receipt-' + sha256_bytes(canonical(data)) + '.json'), data)
        atomic_json(pointer, data)

    def _publish(self, directory: Path, source: SourceFile) -> None:
        self._write_record(directory, POINTER, source)
        if source.origin == 'oficial' and source.confirmation_valid:
            self._write_record(directory, 'official-latest.json', source)
        elif source.validators and source.validators.etag:
            self._write_record(directory, self._version_key(source.validators), source)

    def restore_official(self, source: SourceFile, open_original: Callable[[], BinaryIO]) -> None:
        """Reconstitui a base oficial do cache com bytes e proveniência já preservados.

        A cópia é conferida integralmente antes do ponteiro local; não faz consulta
        à origem nem muda a edição corrente do cache.
        """
        if (
            source.origin != 'oficial'
            or not source.confirmation_valid
            or not self._matches_configuration(source)
            or source.byte_size > self.max_bytes
        ):
            raise SourceIntegrityError('Base oficial preservada incompatível com o cache.')
        directory = self._directory(source.filename, None)
        if self._read_record(directory, 'official-latest.json') == source:
            return
        directory.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with open_original() as original, tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
                temporary = Path(stream.name)
                digest = hashlib.sha256()
                total = 0
                while block := original.read(1024**2):
                    total += len(block)
                    if total > source.byte_size:
                        raise SourceIntegrityError('Base oficial preservada excede o tamanho observado.')
                    digest.update(block)
                    stream.write(block)
                if total != source.byte_size or digest.hexdigest() != source.sha256:
                    raise SourceIntegrityError('Base oficial preservada diverge de tamanho ou SHA-256.')
                stream.flush()
                os.fsync(stream.fileno())
            _verify_crc32(temporary, source.validators.crc32 if source.validators else None)
            temporary.replace(directory / f'{source.sha256}{Path(source.filename).suffix}')
            temporary = None
            self._write_record(directory, 'official-latest.json', source)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _acquire_from(
        self,
        selected: SelectedSource,
        filename: str,
        *,
        key: str | None = None,
        min_bytes: int = 1,
        keep_newer: bool = True,
        reuse_mirror: bool = True,
        require_strong_mirror: bool = False,
        observe_transfer: Callable[[int], None] | None = None,
    ) -> tuple[Path, SourceFile]:
        directory = self._directory(filename, key)
        transport = selected.transport
        validators = transport.metadata(filename)
        if validators.size is not None and validators.size < min_bytes:
            raise SourceIntegrityError('Arquivo menor que o mínimo do formato.')
        if validators.size is not None and validators.size > self.max_bytes:
            raise SourceIntegrityError('Arquivo excede o limite de download.')
        latest = self._read_record(directory, 'official-latest.json')
        if latest is not None and (not self._matches_configuration(latest) or latest.origin != 'oficial'):
            latest = None
        if latest is None:
            previous = self._read_record(directory, POINTER)
            official_url = self._official_url(filename)
            if (
                previous
                and self._matches_configuration(previous)
                and previous.origin == 'oficial'
                and previous.url == official_url
            ):
                latest = previous
        if latest is not None and latest.filename != filename:
            raise SourceIntegrityError('Registro oficial local pertence a outro arquivo.')
        if selected.origin == 'espelho':
            # Não usa Last-Modified. Só a data original e uma edição oficial local
            # permitem detectar retrocesso, mesmo quando o tamanho não muda.
            if (
                latest
                and latest.validators
                and latest.validators.modified
                and validators.modified
                and latest.validators.modified > validators.modified
            ):
                _LOG.warning('Espelho mais antigo que edição oficial local; preservada cópia oficial.')
                if latest.byte_size < min_bytes:
                    raise SourceIntegrityError('Cópia oficial menor que o mínimo do formato.')
                if not keep_newer:
                    raise _NewerOfficialError(
                        'Espelho anterior à edição oficial local; lote não pode misturar origens.'
                    )
                return self._verified(directory, latest), latest
            if reuse_mirror and validators.etag and (not require_strong_mirror or _strong_etag(validators.etag)):
                version = self._read_record(directory, self._version_key(validators))
                if (
                    version is not None
                    and version.origin == selected.origin
                    and self._matches_configuration(version)
                    and version.url == transport.url(filename)
                ):
                    if version.byte_size < min_bytes:
                        raise SourceIntegrityError('Arquivo menor que o mínimo do formato.')
                    if version.filename != filename:
                        raise SourceIntegrityError('Registro de versão pertence a outro arquivo.')
                    confirmed = bool(
                        latest
                        and latest.confirmation_valid
                        and latest.origin == 'oficial'
                        and latest.sha256 == version.sha256
                        and latest.byte_size == version.byte_size
                        and latest.validators
                        and latest.validators.modified is not None
                        and latest.validators.modified == validators.modified
                    )
                    version_path = self._verified(directory, version)
                    _verify_crc32(version_path, validators.crc32)
                    return version_path, replace(
                        version,
                        validators=validators,
                        fallback_reason=selected.reason,
                        confirmation_basis=ConfirmationBasis.from_source(latest) if confirmed and latest else None,
                        confirmed=confirmed,
                        confirmed_at=self.now() if confirmed else None,
                        confirmation_reason='Última edição oficial registrada confere.'
                        if confirmed
                        else 'Não conferido com o FTP oficial.',
                    )
        directory.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
                temporary = Path(stream.name)
                digest = hashlib.sha256()
                total = 0
                crc32 = 0

                def receive(block: bytes) -> None:
                    nonlocal total, crc32
                    total += len(block)
                    if total > self.max_bytes:
                        raise SourceIntegrityError('Arquivo excede o limite de download.')
                    digest.update(block)
                    crc32 = zlib.crc32(block, crc32)
                    stream.write(block)

                transport.download(filename, LimitedReceiver(receive, self.max_bytes))
                if observe_transfer is not None:
                    observe_transfer(total)
                stream.flush()
                os.fsync(stream.fileno())
            if total < min_bytes:
                raise SourceIntegrityError('Arquivo vazio ou menor que o mínimo do formato.')
            if validators.size is not None and validators.size != total:
                raise SourceIntegrityError(
                    f'{filename}: {total} bytes recebidos, o servidor informou {validators.size}.'
                )
            if validators.crc32 is not None and crc32 != validators.crc32:
                raise SourceIntegrityError('CRC-32 dos bytes adquiridos diverge do validador observado.')
            if selected.origin == 'oficial' and transport.metadata(filename) != validators:
                raise SourceIntegrityError(
                    'A edição oficial mudou durante a transferência; nenhuma versão foi publicada.'
                )
            official_url = self._official_url(filename)
            matches_latest = bool(
                latest
                and latest.confirmation_valid
                and latest.origin == 'oficial'
                and latest.sha256 == digest.hexdigest()
                and latest.byte_size == total
                and latest.validators
                and latest.validators.modified is not None
                and latest.validators.modified == validators.modified
            )
            from_official = selected.origin == 'oficial' and is_official_url(official_url, filename)
            confirmed = from_official or matches_latest
            source = SourceFile(
                filename,
                transport.url(filename),
                digest.hexdigest(),
                self.now(),
                total,
                validators,
                origin=selected.origin,
                fallback_reason=selected.reason,
                official_url=official_url,
                confirmation_basis=(
                    ConfirmationBasis.from_source(latest)
                    if selected.origin == 'espelho' and matches_latest and latest
                    else None
                ),
                confirmed=confirmed,
                confirmed_at=self.now() if confirmed else None,
                confirmation_reason=(
                    'Obtido do oficial.'
                    if from_official
                    else 'Host fora da lista oficial do DATASUS; não autoriza Gold.'
                    if selected.origin == 'oficial'
                    else 'SHA-256, tamanho e data da última edição oficial registrada.'
                    if confirmed
                    else 'Não conferido com o FTP oficial.'
                ),
            )
            path = directory / f'{source.sha256}{Path(filename).suffix}'
            temporary.replace(path)
            temporary = None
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
            if source.filename != filename or not self._matches_configuration(source):
                raise ValueError('Ponteiro de outro arquivo ou configuração de fonte.')
            return self._verified(pointer.parent, source), source
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise SourceIntegrityError(f'Cópia local de {filename} inválida; atualize a fonte.') from exc

    def _verified(self, directory: Path, source: SourceFile) -> Path:
        path = directory / f'{source.sha256}{Path(source.filename).suffix}'
        size = path.stat().st_size
        if size != source.byte_size or size > self.max_bytes or sha256_file(path) != source.sha256:
            raise ValueError('Tamanho ou hash divergente.')
        _verify_crc32(path, source.validators.crc32 if source.validators else None)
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
        if Path(manifest).name != manifest or manifest in {'', '.', '..'}:
            raise ValueError('Nome de manifesto inválido.')
        pointer = self.root / manifest
        if not refresh:
            return self._cached_batch(pointer, part_of)

        def operation(selected: SelectedSource) -> tuple[Batch, tuple[Path, ...]]:
            observed_at = self.now()
            transport = selected.transport
            names = [n for n in transport.list_names(pattern) if part_of(n) is not None]
            if not names:
                raise SourceUnavailableError(f'Lote não publicado: {pattern}.')
            names.sort(key=lambda n: part_of(n) or '')
            validate_parts([part_of(n) or '' for n in names])
            acquired = [self._acquire_from(selected, name, keep_newer=False) for name in names]
            listing = Listing(transport.url(pattern).rsplit('/', 1)[0] + '/', observed_at, tuple(names), pattern)
            return Batch(listing, tuple(source for _, source in acquired)), tuple(path for path, _ in acquired)

        try:
            result = (
                self.sources.run(operation)
                if self.sources
                else operation(
                    SelectedSource(self.transport, 'oficial' if isinstance(self.transport, FtpTransport) else None)
                )
            )
        except _NewerOfficialError:
            # Um lote oficial anterior completo pode ser reutilizado; jamais uma
            # parte oficial mais nova misturada às demais partes do espelho.
            previous = self._cached_batch(pointer, part_of)
            if not all(source.origin == 'oficial' for source in previous[0].files):
                raise SourceIntegrityError(
                    'Sem lote oficial completo para preservar diante de espelho antigo.'
                ) from None
            return previous
        batch, paths = result
        for source in batch.files:
            self._publish(self._directory(source.filename, None), source)
        atomic_json(pointer, self._batch_json(batch, part_of))
        return batch, paths

    def confirm_batch(self, manifest: str, part_of: Callable[[str], str | None]) -> Batch:
        """Compara bytes, data e tamanho com transferência oficial nova e registra resultado.

        Nunca confirma por tamanho ou por uma edição oficial histórica apenas.
        Uma divergência mantém o lote bloqueado e exige revisão do uso do espelho.
        """
        if Path(manifest).name != manifest or manifest in {'', '.', '..'}:
            raise ValueError('Nome de manifesto inválido.')
        batch, _ = self._cached_batch(self.root / manifest, part_of, for_confirmation=True)
        official = self.sources.official if self.sources else self.transport
        # Uma reconferência em andamento nunca deixa confirmação anterior ativa
        # caso a rede falhe depois de observar uma nova edição oficial.
        pending = Batch(
            batch.listing,
            tuple(
                replace(
                    source,
                    confirmed=False,
                    confirmed_at=None,
                    confirmation_reason='Conferência oficial em andamento; Gold bloqueada.',
                )
                for source in batch.files
            ),
        )
        for source in pending.files:
            directory = self._directory(source.filename, None)
            latest = self._read_record(directory, 'official-latest.json')
            if latest is not None and self._matches_configuration(latest):
                invalidated = replace(
                    latest,
                    confirmed=False,
                    confirmed_at=None,
                    confirmation_reason='Reconferência em andamento; base oficial anterior não autoriza confirmação imediata.',
                )
                self._write_record(directory, 'official-latest.json', invalidated)
            self._publish(directory, source)
        atomic_json(self.root / manifest, self._batch_json(pending, part_of))
        comparison = FileCache(
            self.root / '.official-confirmation',
            AcquisitionSources(official, None, mode='oficial'),
            max_bytes=self.max_bytes,
            now=self.now,
        )
        results: list[SourceFile] = []
        for source in batch.files:
            observed_path, observed = comparison.acquire(source.filename)
            current = official.metadata(source.filename)
            stable = current == observed.validators
            if not stable:
                observed = replace(
                    observed,
                    confirmed=False,
                    confirmed_at=None,
                    confirmation_reason='Edição oficial mudou durante a conferência; não usar como base de confirmação.',
                )
            same_date = bool(
                source.validators
                and source.validators.modified is not None
                and source.validators.modified == current.modified
            )
            matches = (
                stable
                and observed.confirmation_valid
                and same_date
                and source.byte_size == observed.byte_size
                and source.sha256 == observed.sha256
            )
            result = replace(
                source,
                confirmation_basis=ConfirmationBasis.from_source(observed) if matches else None,
                confirmed=matches,
                confirmed_at=self.now(),
                confirmation_reason=(
                    'Data, tamanho e SHA-256 iguais à edição oficial consultada.'
                    if matches
                    else 'Divergência com edição oficial: revisar uso provisório do espelho.'
                ),
            )
            results.append(result)
            # Última observação oficial é mantida separada da origem original.
            directory = self._directory(source.filename, None)
            official_object = directory / observed_path.name
            with suppress(FileExistsError):
                os.link(observed_path, official_object)
            self._verified(directory, observed)
            self._write_record(directory, 'official-latest.json', observed)
        confirmed = Batch(batch.listing, tuple(results))
        for source in results:
            self._publish(self._directory(source.filename, None), source)
        atomic_json(self.root / manifest, self._batch_json(confirmed, part_of))
        return confirmed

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

    def _cached_batch(
        self, pointer: Path, part_of: Callable[[str], str | None], *, for_confirmation: bool = False
    ) -> tuple[Batch, tuple[Path, ...]]:
        if not pointer.exists():
            raise SourceUnavailableError('Sem manifesto local do lote completo.')
        try:
            records = json.loads(pointer.read_text())
            sources = tuple(SourceFile.from_json(record['source']) for record in records)
            if not all(
                self._matches_configuration(source)
                or (
                    for_confirmation
                    and source.origin == 'espelho'
                    and source.official_url == self._official_url(source.filename)
                )
                for source in sources
            ):
                raise ValueError('Lote de outra configuração de fonte.')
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
