"""Proveniência do arquivo adquirido: o que um adaptador F01 precisa, sem conhecer o F01."""

import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from datasus_gateway_core.transport import RemoteValidators, check_name

_SHA256 = re.compile(r'[0-9a-f]{64}')


def aware(value: datetime | str) -> datetime:
    """Converte para `datetime` em UTC; recusa instante ingênuo.

    Um instante com outro deslocamento (por exemplo `-03:00`) é o mesmo instante e
    é normalizado para UTC, para que a proveniência grave sempre `+00:00`.
    """
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        raise ValueError('Instante sem fuso; use UTC.')
    return result.astimezone(UTC)


@dataclass(frozen=True)
class SourceFile:
    """Uma versão exata de um arquivo da fonte.

    Os cinco primeiros campos e a serialização de `to_json` são os do `Provenance`
    do sia-sus-gateway, para que ponteiros `current.json` já gravados continuem legíveis.

    Attributes:
        filename: Nome publicado.
        url: Origem (`ftp://` ou `file://`).
        sha256: SHA-256 dos bytes originais.
        downloaded_at: Instante da aquisição, com fuso.
        byte_size: Tamanho em bytes.
        validators: `MDTM`/`SIZE` observados antes da transferência, quando houver.
    """

    filename: str
    url: str
    sha256: str
    downloaded_at: datetime
    byte_size: int
    validators: RemoteValidators | None = None
    origin: str | None = None
    fallback_reason: str | None = None
    official_url: str | None = None
    confirmed: bool = False
    confirmed_at: datetime | None = None
    confirmation_reason: str | None = None

    def __post_init__(self) -> None:
        """Valida hash, tamanho e fuso; guarda o instante em UTC."""
        if not _SHA256.fullmatch(self.sha256) or self.byte_size < 0 or not self.filename:
            raise ValueError('Proveniência com hash, tamanho ou nome inválido.')
        check_name(self.filename, None)
        object.__setattr__(self, 'downloaded_at', aware(self.downloaded_at))
        if self.origin not in {None, 'oficial', 'espelho'}:
            raise ValueError('Origem inválida.')
        if self.confirmed_at is not None:
            object.__setattr__(self, 'confirmed_at', aware(self.confirmed_at))

    def to_json(self) -> dict[str, object]:
        """Dicionário serializável; `downloaded_at` no formato `str(datetime)`."""
        data: dict[str, object] = {
            'filename': self.filename,
            'url': self.url,
            'sha256': self.sha256,
            'downloaded_at': str(self.downloaded_at),
            'byte_size': self.byte_size,
        }
        if self.validators is not None:
            observed = asdict(self.validators)
            if self.validators.crc32 is None:
                observed.pop('crc32')
            data['validators'] = observed
        data.update(
            {
                'origin': self.origin,
                'fallback_reason': self.fallback_reason,
                'official_url': self.official_url,
                'confirmed': self.confirmed,
                'confirmed_at': str(self.confirmed_at) if self.confirmed_at else None,
                'confirmation_reason': self.confirmation_reason,
            }
        )
        return data

    @classmethod
    def from_json(cls, data: dict[str, object]) -> 'SourceFile':
        """Lê o formato de `to_json`, inclusive ponteiros antigos sem `validators`."""
        validators = data.get('validators')
        return cls(
            str(data['filename']),
            str(data['url']),
            str(data['sha256']),
            aware(str(data['downloaded_at'])),
            int(data['byte_size']),  # type: ignore[call-overload]
            RemoteValidators(**validators) if isinstance(validators, dict) else None,
            origin=str(data['origin']) if data.get('origin') else None,
            fallback_reason=str(data['fallback_reason']) if data.get('fallback_reason') else None,
            official_url=str(data['official_url']) if data.get('official_url') else None,
            confirmed=data.get('confirmed') is True,
            confirmed_at=aware(str(data['confirmed_at'])) if data.get('confirmed_at') else None,
            confirmation_reason=str(data['confirmation_reason']) if data.get('confirmation_reason') else None,
        )


@dataclass(frozen=True)
class Listing:
    """O que a autoridade listou, e quando: base para dizer se o inventário fechou.

    Attributes:
        authority: URL do diretório consultado.
        observed_at: Instante da listagem, com fuso.
        names: Nomes listados que casaram com o padrão.
        pattern: Padrão `fnmatch` usado.
    """

    authority: str
    observed_at: datetime
    names: tuple[str, ...]
    pattern: str

    def __post_init__(self) -> None:
        """Exige fuso; guarda o instante em UTC."""
        object.__setattr__(self, 'observed_at', aware(self.observed_at))


@dataclass(frozen=True)
class Batch:
    """Lote adquirido: partes esperadas pela listagem e a proveniência de cada uma."""

    listing: Listing
    files: tuple[SourceFile, ...]

    @property
    def complete(self) -> bool:
        """Diz se cada nome esperado tem exatamente uma parte adquirida."""
        return sorted(f.filename for f in self.files) == sorted(self.listing.names)

    @property
    def confirmed(self) -> bool:
        """Lote completo com todos os arquivos conferidos; legado desconhecido não autoriza Gold."""
        return bool(self.files) and self.complete and all(source.confirmed for source in self.files)

    def require_confirmed(self) -> None:
        """Portão que o publicador chama antes de gravar qualquer saída Gold."""
        from datasus_gateway_core.errors import SourceIntegrityError

        if not self.confirmed:
            raise SourceIntegrityError('Publicação Gold recusada: lote incompleto ou não confirmado com o FTP oficial.')
