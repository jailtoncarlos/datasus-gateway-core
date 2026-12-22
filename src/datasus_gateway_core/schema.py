"""Fundação pydantic do schema declarado; parte inicial da issue #9.

Os aliases preservam o contrato publicado em português. Geradores, perfiladores e
conferidores compartilhados e o exemplo completo da issue #9 permanecem pendentes.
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
    nullability: str = Field(default='medida no perfil', alias='nulidade')
    domain: str | None = Field(default=None, alias='dominio')
    domain_origin: str | None = Field(default=None, alias='origem_dominio')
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
