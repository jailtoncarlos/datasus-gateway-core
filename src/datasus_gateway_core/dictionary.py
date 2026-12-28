"""Dicionário determinístico e conferência estrutural, sem copiar valores de linhas."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import Field

from datasus_gateway_core.errors import LayoutError
from datasus_gateway_core.schema import DatasetSpec, ObservedQueryField, QueryDatasetSpec, QueryField, SchemaModel
from datasus_gateway_core.storage import canonical, sha256_bytes

if TYPE_CHECKING:
    from datasus_gateway_core.profile import DatasetProfile

_TYPES = {
    'texto': 'text',
    'text': 'text',
    'str': 'text',
    'string': 'text',
    'c': 'text',
    'inteiro': 'integer',
    'int': 'integer',
    'integer': 'integer',
    'i': 'integer',
    'decimal': 'number',
    'numero': 'number',
    'number': 'number',
    'float': 'number',
    'n': 'number',
    'f': 'number',
    'boolean': 'boolean',
    'bool': 'boolean',
    'logico': 'boolean',
    'l': 'boolean',
    'data': 'date',
    'date': 'date',
    'd': 'date',
    'datetime': 'datetime',
    'timestamp': 'datetime',
    'data_hora': 'datetime',
    'bytes': 'bytes',
    'binary': 'bytes',
    'json': 'json',
}


class SchemaConsistencyError(LayoutError):
    """Schema, dicionário ou descritores observados divergem; não contém valores de linhas."""


class ObservedColumn(SchemaModel):
    """Descritor do arquivo lido: tipo e largura física, sem conteúdo de pessoa."""

    name: str
    data_type: str
    size: int | None = Field(default=None, ge=0)
    decimal_places: int | None = Field(default=None, ge=0)


def normalized_type(value: str) -> str:
    """Normaliza vocabulário explícito; tipo desconhecido não passa silenciosamente."""
    try:
        return _TYPES[value.strip().lower()]
    except KeyError as exc:
        raise SchemaConsistencyError('Tipo sem correspondência no vocabulário comum.') from exc


def _cell(value: object) -> str:
    if value is None:
        return '—'
    if isinstance(value, Mapping):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    if isinstance(value, (tuple, list)):
        value = '; '.join(str(item) for item in value) or '—'
    return (
        str(value)
        .replace('&', '&amp;')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
        .replace('|', '&#124;')
        .replace('\r\n', '\n')
        .replace('\n', '<br>')
    )


def validate_spec(spec: DatasetSpec) -> None:
    """Confere nomes/chave e documentação de medida, sem invalidar o modelo legado."""
    if isinstance(spec, QueryDatasetSpec):
        raise SchemaConsistencyError('Consulta contextual exige validação de consulta, não esquema físico.')
    names = [column.name for column in spec.columns]
    originals = [column.source_name for column in spec.columns]
    if not names or len(set(names)) != len(names) or len(set(originals)) != len(originals):
        raise SchemaConsistencyError('Schema vazio ou com nomes de coluna duplicados.')
    if not spec.candidate_key or not set(spec.candidate_key) <= set(originals):
        raise SchemaConsistencyError('Chave candidata deve declarar nomes originais existentes.')
    for column in spec.columns:
        normalized_type(column.data_type)
        if column.aggregation == 'condicional' and not column.rules:
            raise SchemaConsistencyError('Agregação condicional sem regra documentada.')


def validate_query_spec(spec: QueryDatasetSpec) -> None:
    """Valida nomes lógicos e identidades dos eixos sem fabricar chave física."""
    names = [column.name for column in spec.columns]
    if not names or len(set(names)) != len(names):
        raise SchemaConsistencyError('Consulta vazia ou com nomes canônicos duplicados.')
    if spec.query_contract_version != 'query-1.0' or spec.key_scope != 'query_context':
        raise SchemaConsistencyError('Versão ou escopo de consulta contextual inválido.')
    if type(spec.candidate_key) is not tuple or spec.candidate_key != ():
        raise SchemaConsistencyError('Consulta contextual não admite chave candidata física.')
    if (
        not spec.context_key
        or len(set(spec.context_key)) != len(spec.context_key)
        or any(not isinstance(component, str) or not component.strip() for component in spec.context_key)
    ):
        raise SchemaConsistencyError('Chave contextual exige componentes de metadados distintos e não vazios.')
    if any(
        not isinstance(field, QueryField)
        or not isinstance(field.axis, str)
        or field.axis not in {'row', 'column', 'filter', 'measure'}
        or not isinstance(field.source_key, str)
        or not field.source_key.strip()
        or not isinstance(field.column_name, str)
        or not field.column_name.strip()
        for field in spec.query_fields
    ):
        raise SchemaConsistencyError('Campo de consulta exige eixo suportado e identidades não vazias.')
    fields = [(field.axis, field.source_key) for field in spec.query_fields]
    if not fields or len(set(fields)) != len(fields):
        raise SchemaConsistencyError('Identidades de eixo/chave da consulta vazias ou duplicadas.')
    if any(field.column_name not in names for field in spec.query_fields):
        raise SchemaConsistencyError('Campo de consulta referencia coluna canônica inexistente.')
    for column in spec.columns:
        normalized_type(column.data_type)
        if column.aggregation == 'condicional' and not column.rules:
            raise SchemaConsistencyError('Agregação condicional sem regra documentada.')


def check_query_fields(spec: QueryDatasetSpec, observed: Sequence[ObservedQueryField]) -> None:
    """Compara identidades observadas; não deduz nomes canônicos do schema esperado."""
    validate_query_spec(spec)
    actual = [(field.axis, field.source_key) for field in observed]
    expected = {(field.axis, field.source_key) for field in spec.query_fields}
    if len(set(actual)) != len(actual) or set(actual) != expected:
        raise SchemaConsistencyError('Eixos/chaves observados divergem da consulta declarada.')


def _validate_document_spec(spec: DatasetSpec) -> None:
    if isinstance(spec, QueryDatasetSpec):
        validate_query_spec(spec)
    else:
        validate_spec(spec)


def schema_fingerprint(spec: DatasetSpec) -> str:
    """Identidade do schema declarado, incluindo extensões do especialista."""
    return sha256_bytes(canonical(spec.model_dump(mode='json', by_alias=True, serialize_as_any=True)))


def render_dictionary(spec: DatasetSpec, source_ref: str) -> str:
    """Gera todos os metadados em Markdown estável; não consulta fonte nem usa relógio."""
    _validate_document_spec(spec)
    if not source_ref.strip():
        raise ValueError('Referência do schema obrigatória.')
    out = [
        f'# {_cell(spec.name)}',
        '',
        f'> Gerado de `{_cell(source_ref)}`. Não editar à mão.',
        f'> SHA-256 do schema declarado: `{schema_fingerprint(spec)}`.',
        '',
        '## Conjunto',
        '',
        '| Atributo | Declaração |',
        '|---|---|',
    ]
    for key, value in spec.model_dump(mode='json', by_alias=True, serialize_as_any=True).items():
        if key != 'colunas':
            out.append(f'| {_cell(key)} | {_cell(value)} |')
    out.extend(['', '## Colunas', ''])
    # Os campos vêm do próprio modelo pydantic, inclusive extensões presentes.
    for column in spec.columns:
        out.extend([f'### {_cell(column.source_name)}', '', '| Atributo | Declaração |', '|---|---|'])
        for key, value in column.model_dump(mode='json', by_alias=True).items():
            out.append(f'| {_cell(key)} | {_cell(value)} |')
        out.append('')
    return '\n'.join(out).rstrip() + '\n'


def check_dictionary(spec: DatasetSpec, document: str, source_ref: str) -> None:
    """Falha se qualquer byte do dicionário difere da geração do schema atual."""
    if document != render_dictionary(spec, source_ref):
        raise SchemaConsistencyError('Dicionário versionado diverge do schema declarado; regenere-o.')


def check_columns(spec: DatasetSpec, observed: Sequence[ObservedColumn]) -> None:
    """Confere presença, tipo e tamanho físico exato quando declarado.

    `size=None` declara largura não contratada. Tamanho descritivo não numérico
    não é interpretado: exige adapter explícito, em vez de ignorar a divergência.
    O chamador deve fornecer descritores reais, não copiá-los do schema.
    """
    validate_spec(spec)
    expected = {column.source_name: column for column in spec.columns}
    actual = {column.name: column for column in observed}
    if len(actual) != len(observed):
        raise SchemaConsistencyError('Descritores observados contêm nomes duplicados.')
    if set(expected) != set(actual):
        raise SchemaConsistencyError('Colunas ausentes ou não declaradas no arquivo observado.')
    for name, column in expected.items():
        if normalized_type(column.data_type) != normalized_type(actual[name].data_type):
            raise SchemaConsistencyError('Tipo observado diverge do schema declarado.')
        if column.decimal_places is not None and actual[name].decimal_places != column.decimal_places:
            raise SchemaConsistencyError('Casas decimais observadas divergem do schema declarado.')
        if column.size is not None:
            if not re.fullmatch(r'[0-9]+', column.size):
                raise SchemaConsistencyError('Tamanho declarado não numérico exige adaptação explícita.')
            if actual[name].size != int(column.size):
                raise SchemaConsistencyError('Tamanho observado diverge do schema declarado.')


def render_bus_matrix(datasets: Sequence[DatasetSpec], profiles: Mapping[str, DatasetProfile] | None = None) -> str:
    """Matriz dos schemas, com preenchimento medido só por perfil de identidade igual."""
    if not datasets or len({dataset.id for dataset in datasets}) != len(datasets):
        raise SchemaConsistencyError('Identificador de conjunto duplicado na matriz.')
    dimensions: set[str] = set()
    for dataset in datasets:
        _validate_document_spec(dataset)
        if isinstance(dataset, QueryDatasetSpec) and profiles and dataset.id in profiles:
            raise SchemaConsistencyError('Consulta contextual não admite perfil físico de linhas.')
        dimensions.update(column.conformed_dimension for column in dataset.columns if column.conformed_dimension)
        dimensions.update(dataset.absent_dimensions)
        if profiles and dataset.id in profiles:
            profile = profiles[dataset.id]
            if profile.dataset_id != dataset.id or profile.schema_sha256 != schema_fingerprint(dataset):
                raise SchemaConsistencyError('Perfil de outra versão do schema não pode alimentar a matriz.')
    ordered = sorted(dimensions)
    out = [
        '# Matriz de barramento',
        '',
        '> Gerada dos schemas declarados. Não editar à mão.',
        '> Preenchimento não medido sem perfil da mesma versão; nulidade declarada não é medição.',
        '',
        '| Conjunto | ' + ' | '.join(_cell(dimension) for dimension in ordered) + ' |',
        '|---|' + '---|' * len(ordered),
    ]
    for dataset in sorted(datasets, key=lambda item: item.id):
        cells = []
        for dimension in ordered:
            columns = [column for column in dataset.columns if column.conformed_dimension == dimension]
            if columns:
                value = '; '.join(
                    f'{column.source_name}: {column.finest_level or "nível não declarado"}; declarado: {column.nullability}; perfil: '
                    + _fill_state(profiles.get(dataset.id) if profiles else None, column.source_name)
                    for column in sorted(columns, key=lambda item: item.source_name)
                )
            else:
                value = dataset.absent_dimensions.get(dimension, 'não declarada')
            cells.append(_cell(value))
        out.append('| ' + _cell(dataset.id) + ' | ' + ' | '.join(cells) + ' |')
    return '\n'.join(out) + '\n'


def observe_dbf_columns(path: Path) -> tuple[ObservedColumn, ...]:
    """Lê descritores reais do cabeçalho DBF/DBC, sem conteúdo de registros."""
    from datasus_gateway_core.dbc import read_dbf_field_descriptors

    return tuple(
        ObservedColumn(name=name, data_type=data_type, size=size, decimal_places=decimals)
        for name, data_type, size, decimals in read_dbf_field_descriptors(path)
    )


def _fill_state(profile: DatasetProfile | None, name: str) -> str:
    if profile is None:
        return 'não medido'
    if name not in profile.columns:
        raise SchemaConsistencyError('Perfil não contém coluna necessária para a matriz.')
    stats = profile.columns[name]
    if stats.filled == 0:
        return 'vazio'
    if not isinstance(stats.filled, int) or not isinstance(profile.rows, int):
        return 'suprimido'
    return 'completo' if stats.filled == profile.rows else 'parcial'
