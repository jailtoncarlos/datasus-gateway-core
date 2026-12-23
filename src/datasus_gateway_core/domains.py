"""Mecanismos de domínio versionado; não inventam tabelas oficiais nem política clínica."""

import calendar
import re
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AwareDatetime, ConfigDict, Field, field_validator, model_validator

from datasus_gateway_core.errors import LayoutError
from datasus_gateway_core.provenance import aware
from datasus_gateway_core.schema import Origin, SchemaModel
from datasus_gateway_core.storage import canonical, sha256_bytes, sha256_file

Dimension = Literal[
    'municipio_ibge',
    'uf',
    'sexo',
    'raca_cor',
    'cid10',
    'procedimento_sigtap',
    'cnes',
    'competencia',
    'faixa_etaria',
    'instrumento_registro',
    'cbo',
    'estado_ingestao',
]
_CBO_LEVELS = ('grande_grupo', 'subgrupo_principal', 'subgrupo', 'familia', 'ocupacao')
_WIDTHS = {'municipio_ibge': 7, 'procedimento_sigtap': 10, 'cnes': 7}


class DomainError(LayoutError):
    """Valor, versão ou referência incompatível; a mensagem não inclui valor de entrada."""


class ReferenceModel(SchemaModel):
    """Metadados de referência com entrada oculta em erros de validação."""

    model_config = ConfigDict(hide_input_in_errors=True)


class ReferenceSource(ReferenceModel):
    """Origem declarada; aprovação exige conferência externa, não inferência por URL."""

    origin: Origin
    source_url: str
    source_version: str = Field(min_length=1)
    downloaded_at: AwareDatetime
    source_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    approved: bool = Field(default=False, strict=True)
    approval_reference: str | None = None

    @field_validator('downloaded_at')
    @classmethod
    def utc_observation(cls, value: datetime) -> datetime:
        """Normaliza somente instante da fonte, não data de pessoa."""
        return aware(value)

    @field_validator('source_url')
    @classmethod
    def clean_url(cls, value: str) -> str:
        """Recusa credencial e URL temporária em metadado público de referência."""
        if value != value.strip():
            raise ValueError('URL de referência não canônica.')
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {'ftp', 'https'}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError('Exige URL estável FTP/HTTPS sem credenciais ou consulta.')
        return value

    @model_validator(mode='after')
    def hypothesis_is_not_approved(self) -> 'ReferenceSource':
        """Hipótese não ganha aprovação para produção por acidente."""
        if self.approved and self.origin.kind == 'H':
            raise ValueError('Hipótese não pode ser aprovada como referência normativa.')
        if self.approved and not (self.approval_reference or '').strip():
            raise ValueError('Referência rastreável de aprovação normativa obrigatória.')
        return self


class ReferenceRow(ReferenceModel):
    """Código canônico e aliases de tabela não pessoal, sem registro de paciente."""

    code: str = Field(min_length=1)
    label: str = Field(min_length=1)
    aliases: tuple[str, ...] = ()
    parent: str | None = None
    level: str | None = None
    min_age: int | None = Field(default=None, ge=0, strict=True)
    max_age: int | None = Field(default=None, ge=0, strict=True)

    @model_validator(mode='after')
    def clean_tokens(self) -> 'ReferenceRow':
        """Preserva códigos sem coerção e não aceita aliases vazios."""
        if any(not value or value != value.strip() for value in (self.code, *self.aliases)) or not self.label.strip():
            raise ValueError('Código/alias vazio ou com preenchimento não canônico.')
        if self.max_age is not None and (self.min_age is None or self.max_age < self.min_age):
            raise ValueError('Intervalo etário inválido.')
        return self


def records_digest(rows: tuple[ReferenceRow, ...]) -> str:
    """Hash dos registros normalizados, independente da ordem da tabela."""
    payload = []
    for row in sorted(rows, key=lambda item: item.code):
        record = row.model_dump(mode='json')
        record['aliases'] = sorted(row.aliases)
        payload.append(record)
    return sha256_bytes(canonical(payload))


def normalize_competence(value: str | bytes | None) -> str | None:
    """Competência AAAAMM válida; ausência continua ausente, zero não vira ausência."""
    text = _text(value)
    if text is None:
        return None
    if not re.fullmatch(r'[0-9]{6}', text):
        raise DomainError('Competência fora do formato AAAAMM.')
    try:
        date(int(text[:4]), int(text[4:]), 1)
    except ValueError:
        raise DomainError('Competência com ano ou mês inválido.') from None
    return text


def _metadata_competence(value: str) -> str | None:
    try:
        return normalize_competence(value)
    except DomainError:
        raise ValueError('Competência inválida nos metadados da referência.') from None


class ReferenceTable(ReferenceModel):
    """Uma edição de tabela, com integridade e contexto explícitos."""

    dimension: Dimension
    source: ReferenceSource
    rows: tuple[ReferenceRow, ...] = Field(min_length=1)
    records_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    competence: str | None = None

    @model_validator(mode='after')
    def coherent(self) -> 'ReferenceTable':
        """Confere integridade, aliases, formatos e hierarquias declaradas."""
        if records_digest(self.rows) != self.records_sha256:
            raise ValueError('Hash dos registros de referência diverge.')
        by_code = {row.code: row for row in self.rows}
        if len(by_code) != len(self.rows):
            raise ValueError('Código canônico duplicado na referência.')
        index: dict[str, str] = {}
        for row in self.rows:
            width = _WIDTHS.get(self.dimension)
            if width is not None and not re.fullmatch(rf'[0-9]{{{width}}}', row.code):
                raise ValueError('Código canônico com largura/formato incompatível.')
            if self.dimension == 'uf' and not re.fullmatch(r'[A-Z]{2}', row.code):
                raise ValueError('UF canônica precisa de duas letras maiúsculas.')
            if self.dimension == 'competencia' and _metadata_competence(row.code) != row.code:
                raise ValueError('Competência canônica fora do formato AAAAMM.')
            aliases = (row.code, *row.aliases)
            if self.dimension == 'municipio_ibge':
                aliases += (row.code[:6],)
            for alias in aliases:
                if alias in index and index[alias] != row.code:
                    raise ValueError('Alias/ponte de município ambígua.')
                index[alias] = row.code
        if self.dimension == 'procedimento_sigtap':
            if self.competence is None:
                raise ValueError('Tabela SIGTAP exige competência explícita.')
            if _metadata_competence(self.competence) != self.competence:
                raise ValueError('Competência de referência não canônica.')
        elif self.competence is not None:
            raise ValueError('Contexto de competência é reservado à tabela SIGTAP.')
        if self.dimension == 'cbo':
            for row in self.rows:
                if row.level not in _CBO_LEVELS:
                    raise ValueError('CBO exige um dos cinco níveis declarados.')
                position = _CBO_LEVELS.index(row.level)
                if position == 0:
                    if row.parent is not None:
                        raise ValueError('Grande grupo CBO não tem pai nesta tabela.')
                elif row.parent not in by_code or by_code[row.parent].level != _CBO_LEVELS[position - 1]:
                    raise ValueError('Hierarquia CBO incompleta ou com nível de pai incompatível.')
        if self.dimension == 'faixa_etaria':
            ordered = sorted(self.rows, key=lambda row: -1 if row.min_age is None else row.min_age)
            last_upper: int | None = -1
            for row in ordered:
                if row.min_age is None or last_upper is None or row.min_age <= last_upper:
                    raise ValueError('Faixas etárias ausentes, sobrepostas ou sem ordem válida.')
                last_upper = row.max_age
        return self


class DomainStandard(ReferenceModel):
    """Versão imutável da combinação de tabelas usada para gravar a Silver."""

    format_version: Literal['1.0'] = '1.0'
    leap_day_policy: Literal['feb28', 'mar1'] | None = None
    standard_version: str = Field(pattern=r'^[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?$')
    tables: tuple[ReferenceTable, ...] = Field(min_length=1)

    @model_validator(mode='after')
    def unique_tables(self) -> 'DomainStandard':
        """Não escolhe silenciosamente uma versão/contexto concorrente."""
        keys = [(table.dimension, table.competence) for table in self.tables]
        if len(keys) != len(set(keys)):
            raise ValueError('Dimensão/contexto duplicado no mesmo padrão.')
        return self

    def metadata(self) -> dict[str, object]:
        """Metadados para o adaptador Silver registrar, sem alterar manifesto fechado."""
        tables = sorted(self.tables, key=lambda table: (table.dimension, table.competence or ''))
        identity = {
            'format_version': self.format_version,
            'standard_version': self.standard_version,
            'leap_day_policy': self.leap_day_policy,
            'tables': [
                {
                    'dimension': table.dimension,
                    'competence': table.competence,
                    'records_sha256': table.records_sha256,
                    'source': table.source.model_dump(mode='json'),
                }
                for table in tables
            ],
        }
        return {
            'domain_standard_version': self.standard_version,
            'age_leap_day_policy': self.leap_day_policy,
            'domain_standard_sha256': sha256_bytes(canonical(identity)),
            'references': [
                {
                    'dimension': table.dimension,
                    'competence': table.competence,
                    'source_version': table.source.source_version,
                    'source_url': table.source.source_url,
                    'source_sha256': table.source.source_sha256,
                    'records_sha256': table.records_sha256,
                    'approved': table.source.approved,
                    'approval_reference': table.source.approval_reference,
                }
                for table in tables
            ],
        }


def _text(value: str | bytes | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        try:
            value = value.decode('ascii')
        except UnicodeDecodeError:
            raise DomainError('Código binário fora do alfabeto declarado.') from None
    if not isinstance(value, str):
        raise DomainError('Código deve ser texto; não perder zeros por coerção numérica.')
    return value.strip() or None


class Standardizer:
    """Lookups O(1) compilados uma vez por edição, sem serviço externo em runtime."""

    def __init__(self, standard: DomainStandard, *, study: bool = False) -> None:
        """Produção exige referências aprovadas; hipótese só serve a estudo explícito."""
        if not study and any(not table.source.approved for table in standard.tables):
            raise DomainError('Padrão contém referência não aprovada; uso produtivo recusado.')
        self._standard = standard
        self._tables = {(table.dimension, table.competence): table for table in standard.tables}
        self._indexes: dict[tuple[Dimension, str | None], dict[str, ReferenceRow]] = {}
        for key, table in self._tables.items():
            index = {}
            for row in table.rows:
                for alias in (row.code, *row.aliases):
                    index[alias] = row
                if table.dimension == 'municipio_ibge':
                    index[row.code[:6]] = row
            self._indexes[key] = index

    @property
    def standard(self) -> DomainStandard:
        """Padrão fixado no compilador; não substituir sem recompilar os índices."""
        return self._standard

    def metadata(self) -> dict[str, object]:
        """Identidade da mesma edição efetivamente usada pelo normalizador."""
        return self._standard.metadata()

    def normalize(
        self, dimension: Dimension, value: str | bytes | None, *, competence: str | None = None
    ) -> str | None:
        """Resolve somente a edição/contexto solicitado, sem estimar código ou usar latest."""
        key = (dimension, competence)
        if key not in self._indexes:
            raise DomainError('Referência/contexto solicitado não está no padrão fixado.')
        text = _text(value)
        if text is None:
            return None
        try:
            return self._indexes[key][text].code
        except KeyError:
            raise DomainError('Código não consta da referência fixada.') from None

    def cbo_path(self, value: str | bytes | None) -> tuple[ReferenceRow, ...] | None:
        """Percorre cinco níveis conforme os pais da edição, sem inventar hierarquia."""
        code = self.normalize('cbo', value)
        if code is None:
            return None
        rows = {row.code: row for row in self._tables[('cbo', None)].rows}
        path = []
        while code is not None:
            row = rows[code]
            path.append(row)
            code = row.parent
        return tuple(reversed(path))

    def age_at_event(self, birth: date | None, event: date | None) -> int | None:
        """Calcula com a política de aniversário fixada na mesma versão do padrão."""
        return age_at_event(birth, event, leap_day_policy=self._standard.leap_day_policy)

    def age_band(self, age: int | None) -> str | None:
        """Usa intervalos fornecidos; nenhum corte clínico/PCDT é embutido."""
        key = ('faixa_etaria', None)
        if key not in self._tables:
            raise DomainError('Referência de faixas etárias ausente.')
        if age is None:
            return None
        if type(age) is not int or age < 0:
            raise DomainError('Idade inválida para a referência.')
        for row in self._tables[key].rows:
            if row.min_age is not None and age >= row.min_age and (row.max_age is None or age <= row.max_age):
                return row.code
        raise DomainError('Idade fora dos intervalos declarados; não converter em ausência.')


def normalize_iso_date(
    value: str | bytes | None, *, source_format: Literal['iso', 'yyyymmdd', 'ddmmyyyy'] = 'iso'
) -> str | None:
    """Data ISO 8601 a partir de formato explícito, sem adivinhar dia/mês."""
    if source_format not in {'iso', 'yyyymmdd', 'ddmmyyyy'}:
        raise DomainError('Formato de data não declarado.')
    text = _text(value)
    if text is None:
        return None
    try:
        if source_format == 'iso' and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', text):
            return date.fromisoformat(text).isoformat()
        if source_format in {'yyyymmdd', 'ddmmyyyy'} and re.fullmatch(r'[0-9]{8}', text):
            if source_format == 'yyyymmdd':
                year, month, day = int(text[:4]), int(text[4:6]), int(text[6:])
            else:
                day, month, year = int(text[:2]), int(text[2:4]), int(text[4:])
            return date(year, month, day).isoformat()
    except ValueError:
        pass
    raise DomainError('Data inválida ou incompatível com o formato declarado.')


def age_at_event(
    birth: date | None, event: date | None, *, leap_day_policy: Literal['feb28', 'mar1'] | None = None
) -> int | None:
    """Idade em anos completos na data do evento, nunca no dia da execução."""
    if leap_day_policy not in {None, 'feb28', 'mar1'}:
        raise DomainError('Política de aniversário não declarada.')
    if (birth is not None and type(birth) is not date) or (event is not None and type(event) is not date):
        raise DomainError('Idade exige datas de calendário, não textos ou instantes.')
    if birth is None or event is None:
        return None
    if event < birth:
        raise DomainError('Datas incompatíveis para idade na data do evento.')
    anniversary = (birth.month, birth.day)
    if anniversary == (2, 29) and not calendar.isleap(event.year):
        if leap_day_policy is None:
            raise DomainError('Aniversário de 29/02 exige política explícita na versão do padrão.')
        anniversary = (2, 28) if leap_day_policy == 'feb28' else (3, 1)
    return event.year - birth.year - ((event.month, event.day) < anniversary)


def read_standard(path: Path) -> DomainStandard:
    """Lê artefato versionado local; não baixa catálogo nem aprova sua autoridade."""
    try:
        return DomainStandard.model_validate_json(Path(path).read_bytes())
    except (OSError, ValueError, TypeError):
        raise DomainError('Artefato de referência local inválido; conteúdo não é exibido.') from None


def verify_source_blob(table: ReferenceTable, path: Path) -> None:
    """Confere bytes do documento/fonte observado sem conceder aprovação normativa."""
    try:
        matches = sha256_file(Path(path)) == table.source.source_sha256
    except OSError:
        raise DomainError('Arquivo da fonte de referência não pode ser conferido.') from None
    if not matches:
        raise DomainError('Hash do arquivo-fonte diverge da referência declarada.')
