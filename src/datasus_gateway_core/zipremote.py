"""ZIP remoto lido por faixa: índice, CRC-32 por membro e busca de um membro só.

Portado de `cnes/bulk.py` (`list_members`, `fetch_member`) e de
`cnes/extractor/acquisition.py` (`plan_members`, `fetch_planned`). A
decodificação do conteúdo e o nome lógico do membro ficam com o gateway.
"""

import io
import os
import struct
import tempfile
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from datasus_gateway_core.errors import SourceIntegrityError
from datasus_gateway_core.transport import Transport

TAIL_BYTES = 65_536
CHUNK_BYTES = 2_000_000
EXPAND_BYTES = 65_536
DEFAULT_MAX_MEMBER_BYTES = 512 * 1024**2


@dataclass(frozen=True)
class Member:
    """Um membro do ZIP, como o diretório central o declara.

    Attributes:
        name: Nome dentro do ZIP.
        compressed_size: Tamanho comprimido.
        uncompressed_size: Tamanho cru.
        local_header_offset: Posição do cabeçalho local.
        crc32: CRC-32 do conteúdo cru; `None` quer dizer "não lido", não zero.
        method: Método de compressão (0 guardado, 8 deflate).
    """

    name: str
    compressed_size: int
    uncompressed_size: int
    local_header_offset: int
    crc32: int | None = None
    method: int = 8


def _member_name(raw: bytes | bytearray, flags: int) -> str:
    """Decodifica o nome pela marca UTF-8 (bit 11) do próprio cabeçalho; sem ela, vale o CP437."""
    try:
        return raw.decode('utf-8' if flags & 0x800 else 'cp437')
    except UnicodeError as exc:
        raise SourceIntegrityError('Nome do membro com codificação inválida.') from exc


def list_members(transport: Transport, name: str, total_size: int) -> list[Member]:
    """Lê só a cauda e o diretório central do ZIP.

    Raises:
        SourceIntegrityError: Sem fim de diretório central, ZIP64 índice truncado ou nome
            de membro com codificação inválida.
    """
    if total_size < 22:
        raise SourceIntegrityError('Arquivo pequeno demais para ser ZIP.')
    start = max(0, total_size - TAIL_BYTES)
    tail = transport.read_range(name, start, total_size - 1)
    position = tail.rfind(b'PK\x05\x06')
    if position < 0 or len(tail) < position + 22:
        raise SourceIntegrityError('Fim do diretório central não encontrado.')
    entries, size, offset = struct.unpack('<HII', tail[position + 10 : position + 20])
    if offset == 0xFFFFFFFF or entries == 0xFFFF:
        raise SourceIntegrityError('ZIP64 ainda não é suportado.')
    if offset + size > total_size:
        raise SourceIntegrityError('Diretório central fora do arquivo.')
    directory = transport.read_range(name, offset, offset + size - 1) if size else b''
    members: list[Member] = []
    i = 0
    while i + 46 <= len(directory) and len(members) < entries:
        if directory[i : i + 4] != b'PK\x01\x02':
            raise SourceIntegrityError('Entrada do diretório central com assinatura inesperada.')
        flags, method = struct.unpack('<HH', directory[i + 8 : i + 12])
        crc, compressed, raw = struct.unpack('<III', directory[i + 16 : i + 28])
        name_len, extra_len, comment_len = struct.unpack('<HHH', directory[i + 28 : i + 34])
        local = struct.unpack('<I', directory[i + 42 : i + 46])[0]
        if 0xFFFFFFFF in (compressed, raw, local):
            raise SourceIntegrityError('ZIP64 ainda não é suportado.')
        member_name = _member_name(directory[i + 46 : i + 46 + name_len], flags)
        members.append(Member(member_name, compressed, raw, local, crc, method))
        i += 46 + name_len + extra_len + comment_len
    if len(members) != entries:
        raise SourceIntegrityError('Diretório central truncado.')
    return members


def fetch_member_into(
    transport: Transport,
    name: str,
    member: Member,
    destination: Path | Callable[[bytes], object],
    *,
    max_member_bytes: int,
    chunk_bytes: int = CHUNK_BYTES,
) -> int:
    """Expande em temporário limitado; publica somente após tamanho e CRC conferidos.

    O caminho é trocado atomicamente; callback só recebe conteúdo já validado,
    mas precisa tratar seus próprios efeitos se falhar durante a entrega final.
    `chunk_bytes` é o tamanho de cada faixa pedida; no FTP não se aplica, porque
    o membro vem numa só transferência.
    """
    if max_member_bytes <= 0 or chunk_bytes <= 0:
        raise ValueError('Limites de expansão e bloco devem ser positivos.')
    limit = member.uncompressed_size
    if min(member.compressed_size, limit, member.local_header_offset) < 0 or limit > max_member_bytes:
        raise SourceIntegrityError('Membro excede o teto de expansão ou tem tamanho inválido.')
    if member.method not in {0, 8}:
        raise SourceIntegrityError('Método de compressão não suportado.')
    if member.method == 0 and member.compressed_size != limit:
        raise SourceIntegrityError('Tamanhos do membro guardado divergem.')
    target = Path(destination) if isinstance(destination, Path) else None
    directory = target.parent if target else None
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as output:
            temporary = Path(output.name)
            prefix = bytearray()
            header_length = 30
            compressed = 0
            produced = 0
            crc = 0
            expected_crc = member.crc32
            decoder = zlib.decompressobj(-zlib.MAX_WBITS) if member.method == 8 else None

            def keep(data: bytes) -> None:
                nonlocal produced, crc
                produced += len(data)
                if produced > limit:
                    raise SourceIntegrityError(f'{member.name}: expande além dos {limit} bytes declarados.')
                crc = zlib.crc32(data, crc)
                output.write(data)

            def expand(pending: bytes) -> None:
                # Entrada consumida não quer dizer saída entregue: o zlib pode reter bytes já expandidos.
                assert decoder is not None
                while True:
                    data = decoder.decompress(pending, min(EXPAND_BYTES, limit - produced + 1))
                    keep(data)
                    pending = decoder.unconsumed_tail
                    if decoder.eof or not (pending or data):
                        return

            def receive(block: bytes) -> int:
                nonlocal header_length, compressed, expected_crc
                if len(prefix) < header_length:
                    prefix.extend(block)
                    if len(prefix) < 30:
                        return 30 - len(prefix)
                    if header_length == 30:
                        if prefix[:4] != b'PK\x03\x04':
                            raise SourceIntegrityError('Cabeçalho local inesperado.')
                        flags, method = struct.unpack_from('<HH', prefix, 6)
                        local_crc, packed, raw = struct.unpack_from('<III', prefix, 14)
                        name_len, extra_len = struct.unpack_from('<HH', prefix, 26)
                        if flags & 1 or method != member.method:
                            raise SourceIntegrityError('Identidade do cabeçalho local divergente ou criptografada.')
                        if not flags & 8:
                            if expected_crc is None:
                                expected_crc = local_crc
                            if member.crc32 is not None and local_crc != member.crc32:
                                raise SourceIntegrityError('CRC-32 local diverge do índice.')
                            if packed != member.compressed_size or raw != limit:
                                raise SourceIntegrityError(
                                    f'{member.name}: cabeçalho local diverge; expande além dos {limit} bytes declarados.'
                                )
                        header_length += name_len + extra_len
                    if len(prefix) < header_length:
                        return header_length - len(prefix)
                    name_len = struct.unpack_from('<H', prefix, 26)[0]
                    flags = struct.unpack_from('<H', prefix, 6)[0]
                    if _member_name(prefix[30 : 30 + name_len], flags) != member.name:
                        raise SourceIntegrityError('Nome do membro diverge do índice.')
                    return member.compressed_size
                compressed += len(block)
                if decoder is None:
                    keep(block)
                else:
                    for begin in range(0, len(block), EXPAND_BYTES):
                        expand(block[begin : begin + EXPAND_BYTES])
                    if decoder.unused_data:
                        raise SourceIntegrityError('Bytes após o fim do fluxo DEFLATE.')
                return member.compressed_size - compressed

            maximum = 30 + 2 * 65535 + member.compressed_size
            if hasattr(transport, '_stream_bounded'):
                transport._stream_bounded(name, member.local_header_offset, receive, max_bytes=maximum)
            else:
                baseline = transport.metadata(name)
                offset = member.local_header_offset
                needed = 30
                while needed:
                    count = min(needed, chunk_bytes)
                    block = transport.read_range(name, offset, offset + count - 1)
                    if len(block) != count:
                        raise SourceIntegrityError('Faixa do membro truncada.')
                    offset += len(block)
                    needed = receive(block)
                if transport.metadata(name) != baseline:
                    raise SourceIntegrityError('A edição mudou durante a leitura do membro.')
            if decoder is not None and not decoder.eof:
                raise SourceIntegrityError(f'{member.name}: fluxo DEFLATE truncado.')
            if produced != limit or compressed != member.compressed_size:
                raise SourceIntegrityError('Tamanho expandido ou comprimido divergente.')
            if expected_crc is not None and crc != expected_crc:
                raise SourceIntegrityError('CRC-32 do membro divergente.')
            output.flush()
            os.fsync(output.fileno())
        if target:
            os.replace(temporary, target)
        else:
            with temporary.open('rb') as verified:
                while block := verified.read(EXPAND_BYTES):
                    destination(block)  # type: ignore[operator]
        return produced
    except zlib.error as exc:
        raise SourceIntegrityError('Fluxo DEFLATE inválido.') from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def fetch_member(transport: Transport, name: str, member: Member, *, chunk_bytes: int = CHUNK_BYTES) -> bytes:
    """API de bytes para membros pequenos; conserva chunk_bytes como bloco de leitura."""
    output = io.BytesIO()
    fetch_member_into(
        transport,
        name,
        member,
        output.write,
        max_member_bytes=max(1, member.uncompressed_size),
        chunk_bytes=chunk_bytes,
    )
    return output.getvalue()


MemberStatus = Literal['unchanged', 'changed', 'new', 'oversized']


@dataclass(frozen=True)
class MemberPlan:
    """Decisão sobre um membro antes de qualquer transferência."""

    key: str
    member: Member
    status: MemberStatus
    reason: str

    @property
    def needs_fetch(self) -> bool:
        """Diz se o membro precisa e pode ser transferido."""
        return self.status in {'changed', 'new'}


def plan_members(
    members: list[Member],
    previous_crc: Mapping[str, int | None] | None = None,
    *,
    key: Callable[[str], str] = lambda name: name,
    only: tuple[str, ...] | None = None,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
) -> tuple[MemberPlan, ...]:
    """Decide membro a membro o que baixar, pelo CRC-32 da geração anterior.

    Args:
        members: Saída de `list_members`.
        previous_crc: `{chave: crc32}` da geração anterior; `None` trata tudo como novo.
        key: Nome lógico do membro (no CNES, a tabela sem a competência).
        only: Recorte de chaves; ausência de uma delas é erro.
        max_member_bytes: Teto do tamanho cru; acima dele o plano marca `oversized`.

    Raises:
        SourceIntegrityError: Chave pedida ausente ou repetida no arquivo.
    """
    previous = previous_crc or {}
    by_key: dict[str, Member] = {}
    for member in members:
        name = key(member.name)
        if name in by_key:
            raise SourceIntegrityError(f'Dois membros com a mesma chave: {name}.')
        by_key[name] = member
    if only is not None:
        missing = sorted(set(only) - set(by_key))
        if missing:
            raise SourceIntegrityError(f'Membros ausentes: {", ".join(missing)}.')
    plans = []
    for name in sorted(only if only is not None else by_key):
        member = by_key[name]
        old = previous.get(name)
        if member.uncompressed_size > max_member_bytes:
            plans.append(MemberPlan(name, member, 'oversized', f'{member.uncompressed_size} bytes crus, acima do teto'))
        elif name not in previous:
            plans.append(MemberPlan(name, member, 'new', 'sem geração anterior'))
        elif old is None or member.crc32 is None:
            plans.append(MemberPlan(name, member, 'changed', 'CRC ausente de um dos lados'))
        elif old == member.crc32:
            plans.append(MemberPlan(name, member, 'unchanged', f'CRC-32 idêntico ({old:08x})'))
        else:
            plans.append(MemberPlan(name, member, 'changed', f'CRC-32 {old:08x} → {member.crc32:08x}'))
    return tuple(plans)
