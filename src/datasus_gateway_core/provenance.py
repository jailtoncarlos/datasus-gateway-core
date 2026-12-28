"""Proveniência do arquivo adquirido: o que um adaptador F01 precisa, sem conhecer o F01."""

import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from urllib.parse import unquote, urlsplit

from datasus_gateway_core.transport import RemoteValidators, check_name

_SHA256 = re.compile(r'[0-9a-f]{64}')
# Lista fechada: só estes hosts, escritos exatamente assim, contam como FTP oficial.
OFFICIAL_HOSTS = frozenset({'ftp.datasus.gov.br', 'ftp2.datasus.gov.br'})


def aware(value: datetime | str) -> datetime:
    """Converte para `datetime` em UTC; recusa instante ingênuo.

    Um instante com outro deslocamento (por exemplo `-03:00`) é o mesmo instante e
    é normalizado para UTC, para que a proveniência grave sempre `+00:00`.
    """
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        raise ValueError('Instante sem fuso; use UTC.')
    return result.astimezone(UTC)


def _source_url(value: str | None, scheme: str, filename: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        return bool(
            parsed.scheme == scheme
            and parsed.hostname
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
            and unquote(parsed.path.rsplit('/', 1)[-1]) == filename
        )
    except ValueError:
        return False


def is_official_url(value: str | None, filename: str) -> bool:
    """Diz se a URL é do arquivo num host oficial, na forma canônica que o core grava.

    Compara o texto original, e não o host interpretado: sufixo, prefixo, maiúsculas,
    porta, usuário ou caractere que o interpretador de URL descarta são recusados.
    """
    return _source_url(value, 'ftp', filename) and str(value).startswith(
        tuple(f'ftp://{host}/' for host in OFFICIAL_HOSTS)
    )


@dataclass(frozen=True)
class ConfirmationBasis:
    """Edição oficial observada usada para comparar um original do espelho.

    É evidência de consistência do registro, não assinatura nem autenticação do cache.
    """

    official_url: str
    sha256: str
    byte_size: int
    modified: str

    def __post_init__(self) -> None:
        """Recusa uma identidade oficial incompleta."""
        if not _SHA256.fullmatch(self.sha256) or self.byte_size < 0 or not self.modified.strip():
            raise ValueError('Base de confirmação oficial incompleta.')

    @classmethod
    def from_source(cls, source: 'SourceFile') -> 'ConfirmationBasis':
        """Vincula a comparação à edição oficial efetivamente adquirida."""
        if not source.confirmation_valid or source.origin != 'oficial' or not source.validators:
            raise ValueError('Base não é uma aquisição oficial confirmada.')
        if source.validators.modified is None:
            raise ValueError('Base oficial sem data da fonte.')
        return cls(source.url, source.sha256, source.byte_size, source.validators.modified)


@dataclass(frozen=True)
class SourceFile:
    """Uma versão exata de um arquivo da fonte.

    Os cinco primeiros campos e a serialização de `to_json` são os do `Provenance`
    do sia-sus-datasource (na época sia-sus-gateway), para que ponteiros `current.json` já gravados continuem legíveis.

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
    confirmation_basis: ConfirmationBasis | None = None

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
        if not self.confirmation_valid:
            object.__setattr__(self, 'confirmed', False)

    @property
    def confirmation_valid(self) -> bool:
        """Exige origem, instante e identidade coerentes além da flag isolada.

        A URL oficial precisa ser de um host de `OFFICIAL_HOSTS`, por comparação exata.
        Registros legados incompletos continuam Bronze; não autorizam Gold.
        """
        if (
            self.confirmed is not True
            or self.confirmed_at is None
            or self.confirmed_at < self.downloaded_at
            or not isinstance(self.confirmation_reason, str)
            or not self.confirmation_reason.strip()
            or not is_official_url(self.official_url, self.filename)
            or (self.validators is not None and self.validators.size not in {None, self.byte_size})
        ):
            return False
        if self.origin == 'oficial':
            return self.url == self.official_url
        basis = self.confirmation_basis
        return bool(
            self.origin == 'espelho'
            and _source_url(self.url, 'https', self.filename)
            and isinstance(basis, ConfirmationBasis)
            and basis.official_url == self.official_url
            and basis.sha256 == self.sha256
            and basis.byte_size == self.byte_size
            and self.validators
            and self.validators.size == self.byte_size
            and basis.modified
            and basis.modified == self.validators.modified
        )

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
        if self.confirmation_basis is not None:
            data['confirmation_basis'] = asdict(self.confirmation_basis)
        return data

    @classmethod
    def from_json(cls, data: dict[str, object]) -> 'SourceFile':
        """Lê o formato de `to_json`, inclusive ponteiros antigos sem `validators`."""
        validators = data.get('validators')
        basis = data.get('confirmation_basis')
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
            confirmation_basis=ConfirmationBasis(**basis) if isinstance(basis, dict) else None,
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
        return bool(self.files) and self.complete and all(source.confirmation_valid for source in self.files)

    def require_confirmed(self) -> None:
        """Portão que o publicador chama antes de gravar qualquer saída Gold."""
        from datasus_gateway_core.errors import SourceIntegrityError

        if not self.confirmed:
            raise SourceIntegrityError('Publicação Gold recusada: lote incompleto ou não confirmado com o FTP oficial.')
