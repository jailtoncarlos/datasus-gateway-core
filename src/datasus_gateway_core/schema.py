"""Contrato pydantic do schema declarado, versão 1.0, com aliases públicos estáveis.

Geradores e conferidores usam estes metadados; uma declaração não substitui
a conferência do leiaute oficial e a medição do arquivo real.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AnalyticalRole = Literal['dimensao', 'atributo', 'medida', 'identificador_tecnico', 'parametro_consulta']
PersonalData = Literal['identificador_direto', 'quase_identificador', 'dado_sensivel', 'nao_pessoal']
Aggregation = Literal['soma', 'nao_aditiva', 'condicional']


class SchemaModel(BaseModel):
    """Modelo imutável com nomes internos em inglês e aliases públicos estáveis."""

    model_config = ConfigDict(frozen=True, populate_by_name=True, extra='forbid')


class Origin(SchemaModel):
    """Origem medida, documentada ou hipotética de uma afirmação."""

    kind: Literal['M', 'D', 'H'] = Field(alias='tipo')
    reference: str = Field(alias='referencia')


class ColumnSpec(SchemaModel):
    """Metadados comuns de uma coluna, sem regra específica de uma fonte."""

    name: str = Field(alias='nome')
    source_name: str = Field(alias='nome_original')
    description: str = Field(alias='descricao')
    data_type: str = Field(alias='tipo')
    size: str | None = Field(default=None, alias='tamanho')
    decimal_places: int | None = Field(default=None, ge=0, alias='casas_decimais')
    nullability: str = Field(default='medida no perfil', alias='nulidade')
    domain: str | None = Field(default=None, alias='dominio')
    domain_origin: str | None = Field(default=None, alias='origem_dominio')
    domain_values: tuple[str, ...] = Field(default=(), alias='valores_dominio')
    unit: str | None = Field(default=None, alias='unidade')
    rules: tuple[str, ...] = Field(default=(), alias='regras')
    role: AnalyticalRole = Field(alias='papel')
    aggregation: Aggregation | None = Field(default=None, alias='agregacao')
    conformed_dimension: str | None = Field(default=None, alias='dimensao_conformada')
    finest_level: str | None = Field(default=None, alias='nivel_mais_fino')
    personal_data: PersonalData = Field(default='nao_pessoal', alias='dado_pessoal')
    origin: Origin = Field(alias='origem')


class DatasetSpec(SchemaModel):
    """Metadados comuns de um conjunto; especialistas podem acrescentar campos."""

    contract_version: Literal['1.0'] = Field(default='1.0', alias='versao_contrato')
    id: str
    name: str = Field(alias='nome')
    source: str = Field(alias='fonte')
    location: str = Field(alias='localizacao')
    layout: str = Field(alias='leiaute')
    access: str = Field(alias='acesso')
    format: str = Field(alias='formato')
    periodicity: str = Field(alias='periodicidade')
    lag: str = Field(alias='defasagem')
    republication: str = Field(alias='republicacao')
    grain: str = Field(alias='grao')
    candidate_key: tuple[str, ...] = Field(alias='chave_candidata')
    instrument: str | None = Field(default=None, alias='instrumento')
    columns: tuple[ColumnSpec, ...] = Field(alias='colunas')
    absent_dimensions: dict[str, str] = Field(default_factory=dict, alias='dimensoes_ausentes')
    prohibitions: tuple[str, ...] = Field(default=(), alias='proibicoes')
    limits: tuple[str, ...] = Field(default=(), alias='limites')


QueryAxis = Literal['row', 'column', 'filter', 'measure']


class QueryField(SchemaModel):
    """Campo lógico da consulta e chave original de seu eixo, sem descritor físico."""

    column_name: str = Field(min_length=1)
    source_key: str = Field(min_length=1)
    axis: QueryAxis


class ObservedQueryField(SchemaModel):
    """Somente identidade realmente observada no formulário ou contrato de consulta."""

    source_key: str = Field(min_length=1)
    axis: QueryAxis


class QueryDatasetSpec(DatasetSpec):
    """Schema de consulta contextual; não declara unicidade física de linhas."""

    query_contract_version: Literal['query-1.0'] = 'query-1.0'
    key_scope: Literal['query_context'] = 'query_context'
    candidate_key: tuple[()] = Field(default=(), alias='chave_candidata')
    context_key: tuple[str, ...] = Field(min_length=1)
    query_fields: tuple[QueryField, ...] = Field(min_length=1)
