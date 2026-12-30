"""Armazenamento das camadas raw, Silver e Gold: uma interface, em pasta local ou em S3 (#43).

Só há dois jeitos de gravar. `create` é para o que não muda depois de gravado (original, parte
e manifesto): quem chega primeiro fica, e ninguém sobrescreve. `replace` é para o ponteiro
`current`, trocado inteiro e por último. Não há como apagar: retenção é outra decisão.

A pasta local não pede instalação. O S3 pede o extra `s3` do pacote.
"""

import io
import os
import re
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO, Literal

from datasus_gateway_core.errors import ObjectNotFoundError, StorageError
from datasus_gateway_core.settings import Option, Setting, local_directory

if TYPE_CHECKING:
    from datasus_gateway_core.manifest import ScopeV2

Layer = Literal['raw', 'silver', 'gold']

_SEGMENT = r'[A-Za-z0-9_=-][A-Za-z0-9._=-]*'
_KEY = re.compile(rf'{_SEGMENT}(?:/{_SEGMENT})*')
# O temporário começa com ponto, que nenhuma chave aceita: a listagem nunca o mostra.
_STAGED = '.parcial-'
_PROBE = '.sonda-gravacao-condicional'
_BUCKET = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{1,62}')
_ENDPOINT = re.compile(r'https?://[^\s/@?#]+/?', re.IGNORECASE)
_BLOCK = 1024 * 1024
DEFAULT_PART_BYTES = 16 * _BLOCK
_MIN_PART_BYTES = 5 * _BLOCK
_MAX_PARTS = 10_000


@dataclass(frozen=True, order=True)
class StoredObject:
    """Objeto guardado: a chave e o tamanho em bytes."""

    key: str
    size: int


class ObjectStorage(ABC):
    """Contrato que os dois backends cumprem, provado pelo mesmo conjunto de testes.

    A chave usa `/`, sem barra no começo nem no fim, e segmentos com letras sem acento,
    algarismos, `_`, `-`, `=` e ponto que não seja o primeiro caractere.
    """

    @abstractmethod
    def create(self, key: str, content: bytes | Path) -> bool:
        """Grava o objeto uma vez só, inteiro ou nada.

        Args:
            key: Chave do objeto.
            content: Os bytes, ou o arquivo de onde lê-los sem carregar tudo na memória.

        Returns:
            `False` se a chave já existia. O que estava lá fica como estava, sem ser
            comparado: quem grava por hash confere o hash.
        """

    @abstractmethod
    def replace(self, key: str, content: bytes) -> None:
        """Troca o objeto inteiro. Quem lê vê o anterior ou o novo, nunca uma mistura."""

    @abstractmethod
    def open(self, key: str) -> BinaryIO:
        """Abre para leitura em sequência; ausência levanta `ObjectNotFoundError`."""

    @abstractmethod
    def stat(self, key: str) -> StoredObject | None:
        """Tamanho do objeto, ou `None` se ele não existe."""

    @abstractmethod
    def list_objects(self, prefix: str = '') -> Iterator[StoredObject]:
        """Objetos cuja chave começa com `prefix`, em ordem de chave.

        `prefix` é texto, como no S3: `sia/cur` acha `sia/current/…`.
        """

    def read(self, key: str) -> bytes:
        """Bytes do objeto inteiro."""
        with self.open(key) as stream:
            return stream.read()


def check_key(key: str) -> str:
    """Devolve a chave, ou recusa a que não for canônica."""
    if not _KEY.fullmatch(key):
        raise StorageError(f'Chave de objeto inválida: {key!r}.')
    return key


class LocalStorage(ObjectStorage):
    """Pasta local. O arquivo só aparece com o nome final depois de gravado por inteiro."""

    def __init__(self, root: Path) -> None:
        """Usa `root` como raiz; a pasta é criada na primeira gravação."""
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / check_key(key)

    @contextmanager
    def _staged(self, path: Path, content: bytes | Path) -> Iterator[Path]:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=_STAGED, delete=False) as stream:
            staged = Path(stream.name)
            try:
                for block in _blocks(content, _BLOCK):
                    stream.write(block)
                stream.flush()
                os.fsync(stream.fileno())
                yield staged
            finally:
                staged.unlink(missing_ok=True)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def create(self, key: str, content: bytes | Path) -> bool:
        """Grava uma vez; o vínculo do nome final é atômico entre processos."""
        path = self._path(key)
        if path.is_file():
            return False
        with _local_errors(key), self._staged(path, content) as staged:
            try:
                os.link(staged, path)
            except FileExistsError:
                if not path.is_file():
                    raise
                return False
        return True

    def replace(self, key: str, content: bytes) -> None:
        """Troca o arquivo pelo novo com `rename`."""
        path = self._path(key)
        with _local_errors(key), self._staged(path, content) as staged:
            staged.replace(path)

    def open(self, key: str) -> BinaryIO:
        """Abre o arquivo; quem já abriu continua lendo a versão que abriu."""
        path = self._path(key)
        if not path.is_file():
            raise ObjectNotFoundError(f'Objeto ausente: {key}.')
        with _local_errors(key):
            return path.open('rb')

    def stat(self, key: str) -> StoredObject | None:
        """Tamanho do arquivo."""
        path = self._path(key)
        return StoredObject(key, path.stat().st_size) if path.is_file() else None

    def list_objects(self, prefix: str = '') -> Iterator[StoredObject]:
        """Percorre só a pasta mais funda que o prefixo já determina."""
        folder = self.root / _folder(prefix)
        found = []
        for directory, _, names in os.walk(folder, onerror=_raise_unless_missing):
            for name in names:
                path = Path(directory, name)
                key = path.relative_to(self.root).as_posix()
                if key.startswith(prefix) and _KEY.fullmatch(key):
                    found.append(StoredObject(key, path.stat().st_size))
        yield from sorted(found)


def _raise_unless_missing(error: OSError) -> None:
    if not isinstance(error, FileNotFoundError | NotADirectoryError):
        raise StorageError(f'Não foi possível listar a pasta: {error.strerror}.') from error


@contextmanager
def _local_errors(key: str) -> Iterator[None]:
    try:
        yield
    except OSError as exc:
        if isinstance(exc, ObjectNotFoundError):
            raise
        raise StorageError(f'Falha na pasta local em {key}: {exc.strerror}.') from exc


def _folder(prefix: str) -> str:
    folder = prefix.rpartition('/')[0]
    if folder:
        check_key(folder)
    elif '/' in prefix:
        raise StorageError(f'Prefixo inválido: {prefix!r}.')
    return folder


def _blocks(content: bytes | Path, size: int) -> Iterator[bytes]:
    with io.BytesIO(content) if isinstance(content, bytes) else Path(content).open('rb') as stream:
        while block := stream.read(size):
            yield block


class S3Storage(ObjectStorage):
    """Servidor com a API S3, de qualquer fornecedor.

    A credencial vem do ambiente ou do perfil, como o `boto3` manda, e nunca do arquivo de
    configuração. O servidor precisa respeitar `If-None-Match: *` na gravação: é o que impede
    dois processos de gravarem manifestos diferentes na mesma edição. Antes da primeira
    gravação, uma sonda confere isso e recusa o servidor que ignora a condição.

    Args:
        bucket: Nome do balde, que já existe.
        prefix: Pasta do balde onde as chaves começam; vazio usa a raiz.
        endpoint_url: Endereço do servidor; sem ele, o da AWS.
        region: Região pedida pela assinatura.
        part_bytes: Tamanho de cada parte. Arquivo maior que isso vai em partes.
        client: Cliente `boto3` pronto; dispensa endereço e região.
    """

    def __init__(
        self,
        bucket: str,
        prefix: str = '',
        *,
        endpoint_url: str | None = None,
        region: str | None = None,
        part_bytes: int = DEFAULT_PART_BYTES,
        client: Any = None,  # noqa: ANN401 — o boto3 não publica o tipo do cliente
    ) -> None:
        """Valida o destino; nada é consultado no servidor."""
        # As mensagens não repetem o valor: um endereço digitado errado pode trazer a senha.
        if not _BUCKET.fullmatch(bucket) or part_bytes < _MIN_PART_BYTES:
            raise StorageError('O S3 exige um nome de balde válido e partes de ao menos 5 MiB.')
        if endpoint_url and not _ENDPOINT.fullmatch(endpoint_url):
            raise StorageError('Endereço do S3 inválido: use http(s)://servidor[:porta], sem usuário nem senha.')
        self._bucket = bucket
        self._prefix = check_key(prefix) + '/' if prefix else ''
        self._part_bytes = part_bytes
        self._client = client if client is not None else _s3_client(endpoint_url, region)
        self._proven: set[str] = set()

    def _target(self, key: str) -> dict[str, str]:
        return {'Bucket': self._bucket, 'Key': self._prefix + check_key(key)}

    def create(self, key: str, content: bytes | Path) -> bool:
        """Grava com a condição de a chave não existir; arquivo grande vai em partes."""
        target = self._target(key)
        with _s3_errors(key):
            size = len(content) if isinstance(content, bytes) else Path(content).stat().st_size
        if size > self._part_bytes and self.stat(key) is not None:
            return False
        in_parts = size > self._part_bytes
        upload = self._upload_parts if in_parts else self._upload
        self._require_condition(key, in_parts=in_parts)
        for _ in range(3):
            try:
                with _s3_errors(key):
                    upload(target, content)
            except _RefusedConditionError as exc:
                if exc.exists:
                    return False
            else:
                return True
        raise StorageError(f'Gravações simultâneas não deixaram concluir {key}.')

    def _require_condition(self, key: str, *, in_parts: bool) -> None:
        """Prova, uma vez por jeito de gravar, que o servidor não sobrescreve quando se pede.

        A sonda é um objeto fixo na pasta da fonte, onde a credencial já grava. O nome começa com
        ponto, que nenhuma chave aceita: ela não aparece na listagem nem pode ser lida como edição.
        """
        way = 'em partes' if in_parts else 'simples'
        if way in self._proven:
            return
        source, separator, _ = key.partition('/')
        target = {'Bucket': self._bucket, 'Key': f'{self._prefix}{source + "/" if separator else ""}{_PROBE}'}
        upload = self._upload_parts if in_parts else self._upload
        try:
            # A primeira pode criar a sonda; a segunda tem de ser recusada.
            for _ in range(2):
                with _s3_errors('sonda'):
                    upload(target, b'sonda')
        except _RefusedConditionError:
            self._proven.add(way)
            return
        raise StorageError(
            f'O servidor S3 ignora a gravação condicional ({way}) e sobrescreveria uma edição; nada foi gravado.'
        )

    def _upload(self, target: dict[str, str], content: bytes | Path) -> None:
        body = content if isinstance(content, bytes) else Path(content).read_bytes()
        self._client.put_object(**target, Body=body, IfNoneMatch='*')

    def _upload_parts(self, target: dict[str, str], content: bytes | Path) -> None:
        upload = target | {'UploadId': self._client.create_multipart_upload(**target)['UploadId']}
        try:
            parts = []
            for number, block in enumerate(_blocks(content, self._part_bytes), start=1):
                if number > _MAX_PARTS:
                    raise StorageError('Arquivo com mais partes do que o S3 aceita; aumente `part_bytes`.')
                sent = self._client.upload_part(**upload, PartNumber=number, Body=block)
                parts.append({'PartNumber': number, 'ETag': sent['ETag']})
            self._client.complete_multipart_upload(**upload, MultipartUpload={'Parts': parts}, IfNoneMatch='*')
        except BaseException:
            # Parte solta ocupa espaço e não aparece na listagem. O erro original é o que importa.
            with suppress(Exception):
                self._client.abort_multipart_upload(**upload)
            raise

    def replace(self, key: str, content: bytes) -> None:
        """Troca o objeto; no S3 a troca já é atômica."""
        target = self._target(key)
        self._require_condition(key, in_parts=False)
        with _s3_errors(key):
            self._client.put_object(**target, Body=content)

    def open(self, key: str) -> BinaryIO:
        """Abre o corpo da resposta; quem já abriu continua lendo a versão que abriu."""
        with _s3_errors(key):
            answer = self._client.get_object(**self._target(key))
        return io.BufferedReader(_Body(key, answer['Body']), _BLOCK)

    def stat(self, key: str) -> StoredObject | None:
        """Tamanho informado pelo servidor."""
        try:
            with _s3_errors(key):
                return StoredObject(key, self._client.head_object(**self._target(key))['ContentLength'])
        except ObjectNotFoundError:
            return None

    def list_objects(self, prefix: str = '') -> Iterator[StoredObject]:
        """Lista página por página."""
        _folder(prefix)
        pages = self._client.get_paginator('list_objects_v2').paginate(
            Bucket=self._bucket, Prefix=self._prefix + prefix
        )
        with _s3_errors(prefix):
            for page in pages:
                for item in page.get('Contents', []):
                    key = item['Key'].removeprefix(self._prefix)
                    if _KEY.fullmatch(key):
                        yield StoredObject(key, item['Size'])


class _Body(io.RawIOBase):
    """Corpo da resposta do S3 como arquivo; a queda no meio vira erro, nunca fim de arquivo."""

    def __init__(self, key: str, body: Any) -> None:  # noqa: ANN401 — tipo interno do botocore
        self._key = key
        self._body = body

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:  # noqa: ANN401 — assinatura da biblioteca padrão
        with _s3_errors(self._key):
            block: bytes = self._body.read(len(buffer))
        buffer[: len(block)] = block
        return len(block)

    def close(self) -> None:
        self._body.close()
        super().close()


class _RefusedConditionError(StorageError):
    """A condição `If-None-Match` não valeu: a chave existe, ou outra gravação dela estava em curso."""

    def __init__(self, key: str, *, exists: bool) -> None:
        super().__init__(f'Outra gravação chegou antes em {key}.')
        self.exists = exists


@contextmanager
def _s3_errors(key: str) -> Iterator[None]:
    """Traduz o erro do boto3 para os do core, sem repetir a resposta do servidor."""
    from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

    try:
        yield
    except ClientError as exc:
        code = str(exc.response.get('Error', {}).get('Code', ''))
        status = exc.response.get('ResponseMetadata', {}).get('HTTPStatusCode')
        if code in {'PreconditionFailed', 'ConditionalRequestConflict'}:
            raise _RefusedConditionError(key, exists=code == 'PreconditionFailed') from exc
        if status == 404 and code != 'NoSuchBucket':
            raise ObjectNotFoundError(f'Objeto ausente: {key}.') from exc
        raise StorageError(f'O S3 recusou a operação em {key}: {code or status}.') from exc
    except StorageError:
        raise
    except (BotoCoreError, OSError) as exc:
        raise StorageError(f'O S3 não completou a operação em {key}: {type(exc).__name__}.') from exc


def _s3_client(endpoint_url: str | None, region: str | None) -> Any:  # noqa: ANN401 — idem
    try:
        import boto3  # type: ignore[import-untyped]
        from botocore.config import Config  # type: ignore[import-untyped]
        from botocore.exceptions import BotoCoreError
    except ImportError as exc:
        raise StorageError('Para gravar no S3, instale o pacote com o extra `s3`.') from exc
    # Servidor próprio não resolve `balde.servidor`. O CRC extra que o boto3 passou a mandar por
    # padrão nem todo servidor entende; aqui quem prova os bytes é o SHA-256 do manifesto.
    config = Config(
        s3={'addressing_style': 'path'} if endpoint_url else None,
        request_checksum_calculation='when_required',
        response_checksum_validation='when_required',
        retries={'mode': 'standard', 'max_attempts': 4},
    )
    try:
        return boto3.client('s3', endpoint_url=endpoint_url, region_name=region, config=config)
    except (BotoCoreError, ValueError):
        # Sem encadear: a mensagem do botocore repete o endereço.
        raise StorageError('O endereço ou a região do S3 não é válido.') from None


class ScopedStorage(ObjectStorage):
    """Lê tudo e grava só dentro de um prefixo; sem prefixo, só lê.

    Evita o engano no código. Quem impede de verdade é a credencial do servidor, ou a
    permissão da pasta.
    """

    def __init__(self, storage: ObjectStorage, writes: str | None) -> None:
        """Guarda o armazenamento e o prefixo de gravação, como `sia`."""
        self._storage = storage
        self._writes = check_key(writes) + '/' if writes else None

    def _allowed(self, key: str) -> str:
        if self._writes is None or not check_key(key).startswith(self._writes):
            raise StorageError(f'Gravação fora do prefixo permitido: {key}.')
        return key

    def create(self, key: str, content: bytes | Path) -> bool:
        """Grava uma vez, se a chave está no prefixo."""
        return self._storage.create(self._allowed(key), content)

    def replace(self, key: str, content: bytes) -> None:
        """Troca, se a chave está no prefixo."""
        self._storage.replace(self._allowed(key), content)

    def open(self, key: str) -> BinaryIO:
        """Lê qualquer chave."""
        return self._storage.open(key)

    def stat(self, key: str) -> StoredObject | None:
        """Consulta qualquer chave."""
        return self._storage.stat(key)

    def list_objects(self, prefix: str = '') -> Iterator[StoredObject]:
        """Lista qualquer prefixo."""
        return self._storage.list_objects(prefix)


@dataclass(frozen=True)
class LayerLayout:
    """Chaves das camadas de uma fonte, iguais nos dois backends.

    O recorte v2 é convertido para os segmentos UF, escopo e período.
    """

    source: str

    def original(self, sha256: str, extension: str) -> str:
        """Arquivo original, pelo hash: `<fonte>/raw/objects/<sha256>.<ext>`."""
        return self._key('raw', 'objects', f'{sha256}.{extension}')

    def part(
        self, layer: Literal['silver', 'gold'], table: str, schema: str, scope: 'ScopeV2', number: int, edition_id: str
    ) -> str:
        """Chave de uma parte Parquet imutável da edição de Silver ou Gold."""
        from datasus_gateway_core.layer_manifest import scope_key

        if layer not in ('silver', 'gold') or not re.fullmatch(r'[0-9a-f]{64}', edition_id):
            raise StorageError('A parte deve pertencer a uma edição de Silver ou Gold.')
        if type(number) is not int or number < 0:
            raise StorageError('Número de parte inválido.')
        if any(not re.fullmatch(_SEGMENT, segment) for segment in (self.source, table, schema)):
            raise StorageError('Fonte, tabela ou versão inválida.')
        recorte = scope_key(scope)
        if scope.fonte != self.source:
            raise StorageError('Recorte de outra fonte.')
        return self._key(layer, table, f'schema={schema}', recorte, f'edicao={edition_id}', f'part-{number}.parquet')

    def manifest(self, layer: Layer, edition: str) -> str:
        """Manifesto, que não muda: `<fonte>/manifests/<camada>/<edição>.json`."""
        return self._key('manifests', layer, f'{edition}.json')

    def current(self, layer: Layer, name: str, scope: 'ScopeV2') -> str:
        """Ponteiro da tabela ou família no recorte, trocado por último."""
        from datasus_gateway_core.layer_manifest import scope_key

        if layer not in ('raw', 'silver', 'gold') or not re.fullmatch(_SEGMENT, name):
            raise StorageError('Camada ou nome inválido no ponteiro.')
        recorte = scope_key(scope)
        if scope.fonte != self.source:
            raise StorageError('Recorte de outra fonte.')
        return self._key('current', layer, name, f'{recorte}.json')

    def _key(self, *segments: str) -> str:
        return check_key('/'.join((self.source, *segments)))


def storage_options(name: str) -> tuple[Option, ...]:
    """Campos de configuração do armazenamento, com a pasta local `name` como padrão.

    `storage` é uma pasta ou `s3://balde/pasta`. `s3_endpoint` é o endereço do servidor e
    `s3_region` é a região. Senha e chave de acesso não entram aqui.
    """
    return (Option('storage', default=local_directory(name), path=True), Option('s3_endpoint'), Option('s3_region'))


def open_storage(settings: Mapping[str, Setting]) -> ObjectStorage:
    """Abre o backend que a configuração escolheu, lida com `storage_options`."""
    target = settings['storage'].value
    if not target:
        raise StorageError('A configuração não diz onde fica o armazenamento.')
    scheme, separator, rest = target.partition('://')
    if not separator:
        return LocalStorage(Path(target))
    if scheme != 's3':
        raise StorageError(f'Armazenamento não suportado: {scheme}://. Use uma pasta ou s3://.')
    bucket, _, prefix = rest.partition('/')
    return S3Storage(
        bucket,
        prefix.strip('/'),
        endpoint_url=settings['s3_endpoint'].value,
        region=settings['s3_region'].value,
    )
