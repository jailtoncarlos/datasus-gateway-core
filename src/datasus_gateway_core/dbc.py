"""Descompactação DBC e leitura DBF com teto explícito e checagem de truncamento."""

import struct
import tempfile
from collections.abc import Iterator
from pathlib import Path

import datasus_dbc
from dbfread import DBF

from datasus_gateway_core.errors import LayoutError, SourceIntegrityError

GIB = 1024**3
DEFAULT_MAX_DBF_BYTES = GIB
# No Visual FoxPro, 263 bytes de vínculo com o banco (.dbc do FoxPro) vêm depois do terminador.
_VISUAL_FOXPRO_VERSIONS = frozenset({0x30, 0x31, 0x32})
_VISUAL_FOXPRO_BACKLINK = 263


def declared_dbf_size(path: Path) -> int:
    """Tamanho do DBF expandido segundo o cabeçalho, sem descompactar.

    Raises:
        SourceIntegrityError: Se o cabeçalho estiver incompleto ou incoerente.
    """
    with Path(path).open('rb') as stream:
        header = stream.read(32)
    if len(header) != 32:
        raise SourceIntegrityError('Cabeçalho DBC incompleto.')
    count, header_size, record_size = struct.unpack_from('<IHH', header, 4)
    if header_size < 33 or record_size < 1:
        raise SourceIntegrityError('Cabeçalho DBC com tamanhos inválidos.')
    return int(header_size) + int(count) * int(record_size)


def read_dbf_fields(path: Path) -> list[tuple[str, str, int]]:
    """Lê nome, tipo e tamanho dos campos, mantendo a interface de três itens."""
    return [(name, kind, length) for name, kind, length, _ in read_dbf_field_descriptors(path)]


def read_dbf_field_descriptors(path: Path) -> list[tuple[str, str, int, int]]:
    """Lê nome, tipo, tamanho e casas decimais, preservando a ordem da fonte.

    Aceita DBF ou o cabeçalho DBF preservado no DBC, sem descompactar nem
    carregar registros. A interpretação dos descritores usa o mesmo `dbfread`
    da leitura de registros; campos memo não exigem o arquivo auxiliar.

    Raises:
        SourceIntegrityError: Cabeçalho incompleto ou descritor inválido.
    """
    try:
        declared_dbf_size(path)
        _require_terminator(path)
        table = DBF(str(path), raw=True, load=False, ignorecase=False, ignore_missing_memofile=True)
        _validate_record_layout(table)
        return [(field.name, field.type, field.length, field.decimal_count) for field in table.fields]
    except (OSError, ValueError, struct.error) as exc:
        raise SourceIntegrityError('Não foi possível ler os campos do cabeçalho DBF.') from exc


def read_dbc(
    path: Path,
    required_fields: frozenset[str],
    *,
    max_dbf_bytes: int = DEFAULT_MAX_DBF_BYTES,
    temp_dir: Path | None = None,
) -> Iterator[dict[str, bytes]]:
    """Descompacta para um temporário e projeta os campos pedidos, em bytes crus.

    O teto vale para o DBF expandido e é conferido pelo cabeçalho antes da
    descompactação. O padrão é 1 GiB; arquivos maiores exigem teto informado.
    O teto e o cabeçalho são validados na chamada; a descompactação e a
    leitura acontecem ao iterar.

    Args:
        path: Arquivo `.dbc`.
        required_fields: Campos que precisam existir; só eles são entregues.
        max_dbf_bytes: Teto do DBF expandido.
        temp_dir: Onde descompactar; o padrão é o temporário do sistema.

    Raises:
        ValueError: Se o teto não for positivo.
        SourceIntegrityError: Cabeçalho, tamanho ou fluxo comprimido divergente.
        LayoutError: Campo obrigatório ausente.
    """
    if max_dbf_bytes <= 0:
        raise ValueError('O limite de bytes do DBF deve ser positivo.')
    expected = declared_dbf_size(path)
    if expected > max_dbf_bytes:
        raise SourceIntegrityError(
            f'DBF declarado com {expected} bytes, acima do teto de {max_dbf_bytes} bytes; informe max_dbf_bytes.'
        )
    return _decompressed_rows(path, required_fields, expected, temp_dir)


def _decompressed_rows(
    path: Path, required_fields: frozenset[str], expected: int, temp_dir: Path | None
) -> Iterator[dict[str, bytes]]:
    with tempfile.TemporaryDirectory(prefix='datasus-dbf-', dir=temp_dir) as directory:
        target = Path(directory) / 'records.dbf'
        try:
            datasus_dbc.decompress(str(path), str(target))
            if not expected <= target.stat().st_size <= expected + 1:
                raise SourceIntegrityError('Comprimento DBF divergente do cabeçalho.')
            yield from read_dbf(target, required_fields)
        except (ValueError, OSError, struct.error) as exc:
            raise SourceIntegrityError('Não foi possível decodificar o arquivo DBC.') from exc


def read_dbf(path: Path, required_fields: frozenset[str]) -> Iterator[dict[str, bytes]]:
    """Valida cabeçalho, área física e campos antes de iterar; ao fim, confere a contagem.

    Bytes além do EOF são tolerados aqui; `read_dbc` os recusa no DBF expandido.
    Registros marcados como excluídos não são entregues, mas entram na conta do truncamento.
    """
    expected = declared_dbf_size(path)
    _require_terminator(path)
    if Path(path).stat().st_size < expected:
        raise SourceIntegrityError('Área física de registros DBF truncada.')
    table = DBF(str(path), raw=True, load=False, ignorecase=False)
    _validate_record_layout(table)
    missing = required_fields.difference(table.field_names)
    if missing:
        raise LayoutError(f'Campos obrigatórios ausentes: {", ".join(sorted(missing))}.')
    seen = 0
    for row in table:
        seen += 1
        yield {field: row[field] for field in required_fields}
    if seen + sum(1 for _ in table.deleted) != table.header.numrecords:
        raise SourceIntegrityError('O arquivo DBF está truncado.')


def _require_terminator(path: Path) -> None:
    """Exige o 0x0D no fim do cabeçalho ou, no Visual FoxPro, antes dos bytes de vínculo."""
    with Path(path).open('rb') as stream:
        start = stream.read(32)
        header_size = int.from_bytes(start[8:10], 'little')
        header = start + stream.read(header_size - len(start))
    ends = [header_size - 1]
    if header[0] in _VISUAL_FOXPRO_VERSIONS:
        ends.append(header_size - 1 - _VISUAL_FOXPRO_BACKLINK)
    if len(header) != header_size or not any(end >= 32 and header[end] == 0x0D for end in ends):
        raise SourceIntegrityError('Cabeçalho DBF sem terminador na posição declarada.')


def _validate_record_layout(table: DBF) -> None:
    """Confere a largura interpretada pelo parser, incluindo o marcador de exclusão."""
    if 1 + sum(field.length for field in table.fields) != table.header.recordlen:
        raise SourceIntegrityError('Tamanho do registro DBF diverge dos descritores de campos.')
