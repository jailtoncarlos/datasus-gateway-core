"""Tabelas da Silver e da Gold em Parquet, com o resumo das linhas que as identifica (#46).

Os bytes de um Parquet mudam com a versão do escritor. Por isso cada parte tem dois números: o
SHA-256 do arquivo, que prova a integridade, e o digest lógico, que só muda se as linhas mudarem.

O digest lógico `linhas-v1` pode ser refeito por outra implementação:

1. As colunas ficam em ordem de nome. O cabeçalho é o JSON `["linhas-v1", [[nome, tipo], …]]`.
2. Cada linha é o JSON da lista dos valores nessa ordem, em UTF-8, sem espaço e sem escapar
   acento. Data e instante são texto ISO 8601, com o instante em UTC; decimal é texto sem
   zero sobrando; real é o menor número que o recompõe; ausente é `null`.
3. O digest é o SHA-256 do cabeçalho, de uma quebra de linha e dos SHA-256 das linhas, em
   bytes e em ordem crescente. Linha repetida conta quantas vezes aparece.

A ordem das linhas e das colunas, a compressão, a codificação em dicionário e a largura do inteiro
não mudam o digest.

Este módulo pede o extra `parquet` do pacote.
"""

import hashlib
import json
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO

from datasus_gateway_core.errors import LayoutError, SourceIntegrityError
from datasus_gateway_core.object_storage import ObjectStorage
from datasus_gateway_core.storage import sha256_file

try:
    import pyarrow as pa  # type: ignore[import-untyped]
    import pyarrow.parquet as pq  # type: ignore[import-untyped]
except ImportError as exc:
    raise ImportError('Para gravar ou ler Parquet, instale o pacote com o extra `parquet`.') from exc

# Trocar a versão é mudança revisada: o mesmo conjunto de linhas dá outro SHA-256 e o mesmo digest lógico.
WRITER_VERSION = '26.0.1'
DIGEST_VERSION = 'linhas-v1'
ROW_GROUP_ROWS = 122_880
_BLOCK = 1024 * 1024


@dataclass(frozen=True)
class ParquetPart:
    """O que o manifesto guarda de uma parte gravada.

    Attributes:
        key: Chave no armazenamento.
        sha256: SHA-256 do arquivo.
        byte_size: Tamanho do arquivo.
        rows: Linhas gravadas.
        logical_digest: Digest lógico das linhas, em hexadecimal.
        writer: Nome e versão do escritor.
    """

    key: str
    sha256: str
    byte_size: int
    rows: int
    logical_digest: str
    writer: str

    def manifest_entry(self) -> dict[str, str | int]:
        """Registro da parte, nos nomes que `validate_table_parts` confere."""
        return {
            'chave': self.key,
            'sha256': self.sha256,
            'bytes': self.byte_size,
            'linhas': self.rows,
            'digest_logico': self.logical_digest,
            'escritor': self.writer,
        }


class LogicalDigest:
    """Digest lógico acumulado lote a lote; guarda 32 bytes por linha."""

    def __init__(self, schema: pa.Schema) -> None:
        """Fixa as colunas; recusa nome repetido e tipo sem forma canônica."""
        if len(set(schema.names)) != len(schema.names) or not schema.names:
            raise LayoutError('A tabela precisa de colunas com nomes únicos.')
        self._schema = schema
        self._names = sorted(schema.names)
        kinds = [[name, _kind(schema.field(name))] for name in self._names]
        self._header = _json([DIGEST_VERSION, kinds])
        # Um balde por primeiro byte: ordenar um de cada vez evita a lista inteira na memória.
        self._buckets = [bytearray() for _ in range(256)]
        self.rows = 0

    def update(self, batch: pa.RecordBatch) -> None:
        """Soma as linhas de um lote com o mesmo schema."""
        if not batch.schema.equals(self._schema):
            raise LayoutError('O lote tem schema diferente do declarado.')
        columns = [_values(batch.column(name), name) for name in self._names]
        for row in zip(*columns, strict=True):
            line = hashlib.sha256(_json(row)).digest()
            self._buckets[line[0]] += line
        self.rows += batch.num_rows

    def hexdigest(self) -> str:
        """Digest das linhas somadas até aqui."""
        total = hashlib.sha256(self._header + b'\n')
        for bucket in self._buckets:
            for line in sorted(bytes(bucket[start : start + 32]) for start in range(0, len(bucket), 32)):
                total.update(line)
        return total.hexdigest()


def write_parquet(
    storage: ObjectStorage, key: str, schema: pa.Schema, batches: Iterable[pa.RecordBatch]
) -> ParquetPart:
    """Grava uma parte em Parquet pela interface de armazenamento e devolve o que a identifica.

    O arquivo é montado num temporário e só vai para o destino inteiro. Repetir a mesma
    gravação devolve a mesma parte; outro conteúdo na mesma chave é recusado. Coluna codificada
    em dicionário vai com o tipo do valor: os bytes não dependem de como o lote chegou.

    Args:
        storage: Destino.
        key: Chave da parte, terminada em `.parquet`.
        schema: Schema declarado da tabela.
        batches: Lotes com esse schema; `batches_from_rows` faz os de uma lista de linhas.

    Raises:
        LayoutError: Chave, schema ou versão do escritor fora do combinado.
        SourceIntegrityError: A chave já guarda outro conteúdo.
    """
    if not key.endswith('.parquet'):
        raise LayoutError(f'A parte precisa terminar em .parquet: {key}.')
    if pa.__version__ != WRITER_VERSION:
        raise LayoutError(f'O escritor fixado é o pyarrow {WRITER_VERSION}; o instalado é o {pa.__version__}.')
    plain = _decoded_schema(schema)
    digest = LogicalDigest(plain)
    with tempfile.TemporaryDirectory(prefix='parquet-') as folder:
        path = Path(folder, 'parte.parquet')
        # Tudo que muda os bytes fica escrito aqui, e não no padrão da biblioteca.
        with pq.ParquetWriter(
            path, plain, version='2.6', data_page_version='1.0', compression='zstd', compression_level=3
        ) as writer:
            for group in _row_groups(schema, plain, batches):
                digest.update(group)
                writer.write_batch(group, row_group_size=ROW_GROUP_ROWS)
        part = ParquetPart(
            key, sha256_file(path), path.stat().st_size, digest.rows, digest.hexdigest(), f'pyarrow {WRITER_VERSION}'
        )
        if not storage.create(key, path) and _stored_sha256(storage, key) != part.sha256:
            raise SourceIntegrityError(f'{key} já guarda outro conteúdo; uma edição nova pede outra chave.')
    return part


def batches_from_rows(
    schema: pa.Schema, rows: Iterable[Mapping[str, object]], size: int = 65_536
) -> Iterator[pa.RecordBatch]:
    """Lotes a partir de linhas em dicionário; coluna faltando ou sobrando é erro, não ausente.

    Raises:
        LayoutError: Linha com outras colunas ou valor que não cabe no tipo. A mensagem não
            repete o valor.
    """
    names = set(schema.names)
    pending: list[dict[str, object]] = []

    def convert() -> pa.RecordBatch:
        try:
            return pa.RecordBatch.from_pylist(pending, schema=schema)
        except (pa.ArrowException, TypeError, ValueError, OverflowError):
            # Sem encadear: a mensagem do Arrow traz o valor, que pode ser dado pessoal.
            raise LayoutError('Valor incompatível com o tipo declarado no schema.') from None

    for row in rows:
        if row.keys() != names:
            raise LayoutError(f'Linha com colunas diferentes do schema: {", ".join(sorted(row.keys() ^ names))}.')
        pending.append(dict(row))
        if len(pending) == size:
            yield convert()
            pending.clear()
    if pending:
        yield convert()


def parquet_digest(source: BinaryIO) -> str:
    """Refaz o digest lógico a partir do arquivo gravado, para conferir com o do manifesto."""
    try:
        file = pq.ParquetFile(source)
        digest = LogicalDigest(file.schema_arrow.remove_metadata())
        for batch in file.iter_batches():
            digest.update(batch.replace_schema_metadata(None))
    except pa.ArrowException as exc:
        raise SourceIntegrityError('O arquivo não é um Parquet legível.') from exc
    return digest.hexdigest()


def _stored_sha256(storage: ObjectStorage, key: str) -> str:
    received = hashlib.sha256()
    with storage.open(key) as stream:
        while block := stream.read(_BLOCK):
            received.update(block)
    return received.hexdigest()


def _decoded(column: pa.Array) -> pa.Array:
    return column.dictionary_decode() if pa.types.is_dictionary(column.type) else column


def _decoded_schema(schema: pa.Schema) -> pa.Schema:
    fields = [
        field.with_type(field.type.value_type) if pa.types.is_dictionary(field.type) else field for field in schema
    ]
    return pa.schema(fields, metadata=schema.metadata)


def _row_groups(schema: pa.Schema, plain: pa.Schema, batches: Iterable[pa.RecordBatch]) -> Iterator[pa.RecordBatch]:
    """Lotes do mesmo tamanho, para o arquivo não depender de como as linhas chegaram."""
    pending: list[pa.RecordBatch] = []
    rows = 0
    for batch in batches:
        if not batch.schema.equals(schema):
            raise LayoutError('O lote tem schema diferente do declarado.')
        # Antes de juntar: o Arrow não une dicionários diferentes quando um deles guarda nulo.
        batch = pa.record_batch([_decoded(column) for column in batch.columns], schema=plain)
        while batch.num_rows:
            taken = batch.slice(0, ROW_GROUP_ROWS - rows)
            pending.append(taken)
            rows += taken.num_rows
            batch = batch.slice(taken.num_rows)
            if rows == ROW_GROUP_ROWS:
                yield pa.concat_batches(pending)
                pending, rows = [], 0
    if pending:
        yield pa.concat_batches(pending)


def _kind(field: pa.Field) -> str:
    """Tipo lógico da coluna: a largura e a codificação física não contam."""
    kind = field.type.value_type if pa.types.is_dictionary(field.type) else field.type
    types = pa.types
    if types.is_timestamp(kind):
        return 'instante' if kind.tz else 'instante_sem_fuso'
    kinds = {
        'texto': types.is_string(kind) or types.is_large_string(kind) or types.is_string_view(kind),
        'inteiro': types.is_integer(kind),
        'logico': types.is_boolean(kind),
        'decimal': types.is_decimal(kind),
        'real': types.is_floating(kind),
        'data': types.is_date(kind),
    }
    for name, matches in kinds.items():
        if matches:
            return name
    raise LayoutError(f'Tipo sem forma canônica na coluna {field.name}: {field.type}.')


def _values(column: pa.Array, name: str) -> list[object]:
    # A codificação não conta: as conversões abaixo olham o tipo do valor.
    column = _decoded(column)
    kind = column.type
    try:
        if pa.types.is_timestamp(kind):
            # Micros é o que o Python guarda; nano com resto é recusado, e não arredondado.
            column = column.cast(pa.timestamp('us', tz='UTC' if kind.tz else None))
        elif pa.types.is_date(kind):
            column = column.cast(pa.date32())
        values: list[object] = column.to_pylist()
    except (pa.ArrowException, ValueError, OverflowError):
        raise LayoutError(f'Valor sem forma canônica na coluna {name}.') from None
    if pa.types.is_timestamp(kind) or pa.types.is_date(kind) or pa.types.is_decimal(kind):
        return [_text(value) for value in values]
    if pa.types.is_floating(kind):
        # NaN e infinito não têm JSON; -0.0 é o mesmo número que 0.0.
        if any(value != value or value in (float('inf'), float('-inf')) for value in values if value is not None):
            raise LayoutError(f'A coluna {name} tem NaN ou infinito; use ausente.')
        return [value if value is None else value + 0.0 for value in values]  # type: ignore[operator]
    return values


def _text(value: object) -> str | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat() if value.tzinfo else value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        # 1.50 e 1.5 são o mesmo valor; `normalize` arredondaria acima de 28 algarismos.
        text = format(value, 'f')
        text = text.rstrip('0').rstrip('.') if '.' in text else text
        return '0' if text in {'-0', ''} else text
    return None


def _json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
