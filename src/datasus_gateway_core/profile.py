"""Perfil agregado sem valores de linhas, com supressão complementar conservadora."""

import base64
import hmac
import itertools
import math
import secrets
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from pydantic import Field

from datasus_gateway_core.dictionary import SchemaConsistencyError, schema_fingerprint, validate_spec
from datasus_gateway_core.schema import DatasetSpec, SchemaModel
from datasus_gateway_core.storage import canonical

Count = int | str
_MISSING = '__ausente__'
_OUTSIDE = '__fora_dominio__'


class ColumnProfile(SchemaModel):
    """Apenas contagens e faixa de cardinalidade; nenhum valor observado."""

    filled: Count
    missing: Count
    cardinality_band: str


class GroupProfile(SchemaModel):
    """Rótulos vêm exclusivamente do domínio declarado, nunca da entrada desconhecida."""

    declared_values: tuple[str, ...]
    rows: Count
    columns: dict[str, ColumnProfile]


class DatasetProfile(SchemaModel):
    """Relatório seguro para serialização, sem exemplos nem identificadores de linhas."""

    profile_version: str = '1.0'
    dataset_id: str
    schema_sha256: str
    rows: Count
    columns: dict[str, ColumnProfile]
    candidate_key_unique: bool | None
    duplicate_key_rows: Count
    missing_key_rows: Count
    cuts: tuple[str, ...] = ()
    groups: tuple[GroupProfile, ...] = ()
    complementary_suppression: bool
    limitations: tuple[str, ...] = Field(default=())


@dataclass
class _Column:
    filled: int = 0
    missing: int = 0
    distinct: set[bytes] = field(default_factory=set)


@dataclass
class _Group:
    rows: int = 0
    columns: dict[str, _Column] = field(default_factory=dict)


def _missing(value: object) -> bool:
    return value is None or (isinstance(value, (str, bytes)) and not value.strip())


def _normalized(value: object) -> object:
    # Tags são aplicadas a TODOS os tipos, inclusive objetos/listas. Um objeto
    # legítimo {"bytes": "..."} nunca se confunde com um valor binário.
    if value is None:
        return ['null']
    if isinstance(value, bool):
        return ['boolean', value]
    if isinstance(value, str):
        return ['text', value]
    if isinstance(value, int):
        return ['integer', value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SchemaConsistencyError('Valor não finito: perfil não emitido.')
        return ['number', value]
    if isinstance(value, bytes):
        return ['bytes', base64.b64encode(value).decode('ascii')]
    if isinstance(value, datetime):
        return ['datetime', value.isoformat()]
    if isinstance(value, date):
        return ['date', value.isoformat()]
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise SchemaConsistencyError('Valor não finito: perfil não emitido.')
        return ['decimal', str(value)]
    if isinstance(value, list):
        return ['list', [_normalized(item) for item in value]]
    if isinstance(value, tuple):
        return ['tuple', [_normalized(item) for item in value]]
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise SchemaConsistencyError('Objeto com chave não textual: perfil não emitido.')
        return ['object', {key: _normalized(item) for key, item in value.items()}]
    raise SchemaConsistencyError('Tipo de valor não suportado: perfil não emitido.')


def _declared_cut(value: object, domain: tuple[str, ...]) -> str:
    if _missing(value):
        return _MISSING
    if isinstance(value, bytes):
        try:
            candidate = value.decode('ascii').strip()
        except UnicodeDecodeError:
            return _OUTSIDE
    elif isinstance(value, str):
        candidate = value.strip()
    elif isinstance(value, (int, float, bool)):
        candidate = str(value)
    else:
        return _OUTSIDE
    return candidate if candidate in domain else _OUTSIDE


def _band(count: int) -> str:
    if count == 0:
        return '0'
    if count < 5:
        return '<5'
    if count < 10:
        return '5–9'
    if count < 100:
        return '10–99'
    if count < 1000:
        return '100–999'
    return '1000+'


def profile_rows(
    spec: DatasetSpec,
    rows: Iterable[Mapping[str, object]],
    *,
    cuts: Sequence[str] = (),
    max_rows: int = 1_000_000,
) -> DatasetProfile:
    """Mede preenchimento, cardinalidade por faixa e unicidade exata da chave.

    O limite de linhas é explícito: excedê-lo falha sem emitir perfil parcial.
    Distintos e chaves são HMACs efêmeros em memória, descartados ao retornar;
    segredo e valores nunca entram no relatório. Corte exige domínio declarado
    não pessoal. Se qualquer contagem do perfil é 1–4, todas as contagens
    positivas relacionadas são protegidas, inclusive totais e marginais.
    Essa política conservadora evita recuperação por subtração entre tabelas.
    """
    validate_spec(spec)
    if max_rows < 1 or len(set(cuts)) != len(cuts):
        raise ValueError('Limite ou cortes inválidos.')
    columns = {column.source_name: column for column in spec.columns}
    cut_columns = []
    for name in cuts:
        column = columns.get(name)
        if (
            column is None
            or column.personal_data != 'nao_pessoal'
            or not column.domain_values
            or not column.domain_origin
        ):
            raise SchemaConsistencyError('Corte exige coluna não pessoal com domínio e origem declarados.')
        if {_MISSING, _OUTSIDE} & set(column.domain_values) or len(set(column.domain_values)) != len(
            column.domain_values
        ):
            raise SchemaConsistencyError('Domínio de corte contém rótulo reservado ou duplicado.')
        cut_columns.append(column)
    size = math.prod(len(column.domain_values) + 2 for column in cut_columns) if cut_columns else 0
    if size > 64:
        raise SchemaConsistencyError('Cortes geram mais de 64 partições; perfil não emitido.')
    groups = (
        {
            combination: _Group(columns={name: _Column() for name in columns})
            for combination in itertools.product(
                *(column.domain_values + (_MISSING, _OUTSIDE) for column in cut_columns)
            )
        }
        if cut_columns
        else {}
    )
    aggregate = _Group(columns={name: _Column() for name in columns})
    secret = secrets.token_bytes(32)
    key_tokens: set[bytes] = set()
    duplicates = missing_keys = 0

    def token(value: object) -> bytes:
        return hmac.digest(secret, canonical(_normalized(value)), 'sha256')

    def add(group: _Group, row: Mapping[str, object]) -> None:
        group.rows += 1
        for name, stats in group.columns.items():
            value = row[name]
            if _missing(value):
                stats.missing += 1
            else:
                stats.filled += 1
                if len(stats.distinct) < 1000:
                    stats.distinct.add(token(value))

    for row in rows:
        if set(row) != set(columns):
            raise SchemaConsistencyError('Colunas da linha divergem do schema; valores não são exibidos.')
        if aggregate.rows >= max_rows:
            raise SchemaConsistencyError('Limite de linhas do perfil excedido; nenhum relatório parcial.')
        add(aggregate, row)
        if cut_columns:
            values = tuple(_declared_cut(row[column.source_name], column.domain_values) for column in cut_columns)
            add(groups[values], row)
        key_values = [row[name] for name in spec.candidate_key]
        if any(_missing(value) for value in key_values):
            missing_keys += 1
        else:
            fingerprint = token(key_values)
            if fingerprint in key_tokens:
                duplicates += 1
            key_tokens.add(fingerprint)

    raw_counts = [aggregate.rows, duplicates, missing_keys]
    for group in [aggregate, *groups.values()]:
        raw_counts.append(group.rows)
        for stats in group.columns.values():
            raw_counts.extend([stats.filled, stats.missing])
    suppress = any(0 < count < 5 for count in raw_counts)

    def protect(count: int) -> Count:
        if count == 0:
            return 0
        if count < 5:
            return '<5'
        return 'suprimido' if suppress else count

    def safe_columns(group: _Group) -> dict[str, ColumnProfile]:
        return {
            name: ColumnProfile(
                filled=protect(stats.filled),
                missing=protect(stats.missing),
                cardinality_band=_band(len(stats.distinct)),
            )
            for name, stats in group.columns.items()
        }

    return DatasetProfile(
        dataset_id=spec.id,
        schema_sha256=schema_fingerprint(spec),
        rows=protect(aggregate.rows),
        columns=safe_columns(aggregate),
        candidate_key_unique=None if suppress else not (duplicates or missing_keys),
        duplicate_key_rows=protect(duplicates),
        missing_key_rows=protect(missing_keys),
        cuts=tuple(cuts),
        groups=tuple(
            GroupProfile(declared_values=values, rows=protect(group.rows), columns=safe_columns(group))
            for values, group in groups.items()
        ),
        complementary_suppression=suppress,
        limitations=(
            'Cardinalidade limitada à faixa 1000+; valores e HMACs nunca são serializados.',
            'Supressão complementar conservadora protege todo o perfil quando alguma contagem é 1–4.',
            'Medição restrita às linhas fornecidas; não prova cobertura da fonte.',
        ),
    )
