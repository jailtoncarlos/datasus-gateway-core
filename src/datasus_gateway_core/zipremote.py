"""ZIP remoto lido por faixa: índice, CRC-32 por membro e busca de um membro só.

Portado de `cnes/bulk.py` (`list_members`, `fetch_member`) e de
`cnes/extractor/acquisition.py` (`plan_members`, `fetch_planned`). A
decodificação do conteúdo e o nome lógico do membro ficam com o gateway.
"""

import struct
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

from datasus_gateway_core.errors import SourceIntegrityError
from datasus_gateway_core.transport import Transport

TAIL_BYTES = 65_536
CHUNK_BYTES = 2_000_000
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


def list_members(transport: Transport, name: str, total_size: int) -> list[Member]:
    """Lê só a cauda e o diretório central do ZIP.

    Raises:
        SourceIntegrityError: Sem fim de diretório central, ZIP64 ou índice truncado.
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
        method = struct.unpack('<H', directory[i + 10 : i + 12])[0]
        crc, compressed, raw = struct.unpack('<III', directory[i + 16 : i + 28])
        name_len, extra_len, comment_len = struct.unpack('<HHH', directory[i + 28 : i + 34])
        local = struct.unpack('<I', directory[i + 42 : i + 46])[0]
        if 0xFFFFFFFF in (compressed, raw, local):
            raise SourceIntegrityError('ZIP64 ainda não é suportado.')
        member_name = directory[i + 46 : i + 46 + name_len].decode('cp437')
        members.append(Member(member_name, compressed, raw, local, crc, method))
        i += 46 + name_len + extra_len + comment_len
    if len(members) != entries:
        raise SourceIntegrityError('Diretório central truncado.')
    return members


def fetch_member(transport: Transport, name: str, member: Member, *, chunk_bytes: int = CHUNK_BYTES) -> bytes:
    """Busca e descomprime um membro e confere o CRC-32 declarado.

    A saída nunca passa do tamanho cru declarado no índice: a descompressão para no
    primeiro byte a mais, sem expandir o resto em memória.

    Raises:
        SourceIntegrityError: Cabeçalho local, método, tamanho ou CRC divergente.
    """
    header = transport.read_range(name, member.local_header_offset, member.local_header_offset + 29)
    if header[:4] != b'PK\x03\x04':
        raise SourceIntegrityError(f'Cabeçalho local inesperado em {member.name}.')
    if member.method not in {0, 8}:
        raise SourceIntegrityError(f'Método de compressão {member.method} não suportado em {member.name}.')
    limit = member.uncompressed_size
    if member.method == 0 and member.compressed_size != limit:
        raise SourceIntegrityError(
            f'{member.name}: membro guardado com {member.compressed_size} bytes, o índice declarou {limit}.'
        )
    name_len, extra_len = struct.unpack('<HH', header[26:30])
    begin = member.local_header_offset + 30 + name_len + extra_len
    decompressor = zlib.decompressobj(-zlib.MAX_WBITS) if member.method == 8 else None
    parts: list[bytes] = []
    produced = 0

    def keep(out: bytes) -> None:
        nonlocal produced
        produced += len(out)
        if produced > limit:
            raise SourceIntegrityError(f'{member.name}: expande além dos {limit} bytes declarados.')
        parts.append(out)

    read = 0
    while read < member.compressed_size:
        end = min(begin + read + chunk_bytes - 1, begin + member.compressed_size - 1)
        chunk = transport.read_range(name, begin + read, end)
        if decompressor is None:
            keep(chunk)
        else:
            # Pede no máximo um byte além do que falta: passar disso já é divergência.
            keep(decompressor.decompress(chunk, limit - produced + 1))
            if decompressor.unconsumed_tail:
                raise SourceIntegrityError(f'{member.name}: expande além dos {limit} bytes declarados.')
        read = end - begin + 1
    if decompressor is not None:
        keep(decompressor.flush())
        if not decompressor.eof:
            raise SourceIntegrityError(f'{member.name}: fluxo DEFLATE truncado.')
    content = b''.join(parts)
    if len(content) != member.uncompressed_size:
        raise SourceIntegrityError(
            f'{member.name}: {len(content)} bytes, o índice declarou {member.uncompressed_size}.'
        )
    if member.crc32 is not None and zlib.crc32(content) != member.crc32:
        raise SourceIntegrityError(
            f'{member.name}: CRC-32 {zlib.crc32(content):08x}, o índice declarou {member.crc32:08x}.'
        )
    return content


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
