"""Exportação declarativa Silver para ODCS; não executa validações sobre registros."""

import json
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field, field_validator, model_validator

from datasus_gateway_core.dictionary import SchemaConsistencyError, validate_spec
from datasus_gateway_core.schema import ColumnSpec, DatasetSpec
from datasus_gateway_core.storage import canonical, sha256_bytes

ODCS_VERSION = 'v3.1.0'
SilverType = Literal['string', 'integer', 'number', 'boolean', 'date', 'timestamp']


class ContractExportError(ValueError):
    """Pedido fora do perfil de exportação; não inclui valores da entrada."""


class SilverColumnSpec(ColumnSpec):
    """Coluna normalizada declarada; tipos DBF e nulidade livre não são inferidos."""

    model_config = ConfigDict(hide_input_in_errors=True)
    data_type: SilverType = Field(alias='tipo')
    nullability: Literal['required', 'nullable'] = Field(alias='nulidade')
    unique: bool | None = Field(default=None, strict=True)
    min_length: int | None = Field(default=None, ge=0, strict=True)
    max_length: int | None = Field(default=None, ge=0, strict=True)

    @field_validator('name', 'source_name')
    @classmethod
    def declared_name(cls, value: str) -> str:
        """Recusa identidade vazia/ambígua sem alterar a grafia declarada."""
        if not value or value != value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError('Nome de coluna não canônico.')
        return value

    @model_validator(mode='after')
    def coherent_constraints(self) -> 'SilverColumnSpec':
        """Recusa contradições e domínios que poderiam transportar valores pessoais."""
        if (self.min_length is not None or self.max_length is not None) and self.data_type != 'string':
            raise ValueError('Limites de comprimento exigem tipo string.')
        if self.min_length is not None and self.max_length is not None and self.min_length > self.max_length:
            raise ValueError('Limites de comprimento contraditórios.')
        if self.domain_values and self.data_type != 'string':
            raise ValueError('O perfil inicial aceita domínios explícitos apenas de string.')
        if self.domain_values and self.personal_data != 'nao_pessoal':
            raise ValueError('O perfil inicial não exporta valores de domínio de coluna pessoal.')
        if len(set(self.domain_values)) != len(self.domain_values):
            raise ValueError('Domínio contém declarações duplicadas.')
        return self


class SilverTableSpec(DatasetSpec):
    """Especialização aditiva; chave candidata só vira declaração PK por opção explícita."""

    model_config = ConfigDict(hide_input_in_errors=True)
    silver_contract_version: Literal['silver-contract-1.0'] = 'silver-contract-1.0'
    columns: tuple[SilverColumnSpec, ...] = Field(alias='colunas', min_length=1)
    odcs_id: UUID
    odcs_version: str = Field(min_length=1)
    declare_primary_key: bool = Field(default=False, strict=True)

    @field_validator('id', 'name', 'odcs_version')
    @classmethod
    def declared_identity(cls, value: str) -> str:
        """Identidade/versão não são preenchidas por heurística."""
        if not value or value != value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError('Identidade ou versão não canônica.')
        return value

    @model_validator(mode='after')
    def coherent_table(self) -> 'SilverTableSpec':
        """Valida chave e flags sem afirmar unicidade medida ou execução no catálogo."""
        try:
            validate_spec(self)
        except SchemaConsistencyError:
            raise ValueError('Schema Silver incoerente.') from None
        if len(set(self.candidate_key)) != len(self.candidate_key):
            raise ValueError('Chave declarada contém colunas duplicadas.')
        if self.declare_primary_key:
            if not self.candidate_key:
                raise ValueError('Declaração de PK exige chave explícita.')
            by_name = {column.source_name: column for column in self.columns}
            for name in self.candidate_key:
                column = by_name[name]
                if column.nullability != 'required':
                    raise ValueError('Coluna de PK não pode ser nullable.')
                if len(self.candidate_key) == 1 and column.unique is False:
                    raise ValueError('PK simples contradiz unique=false.')
        return self


def contract_fingerprint(spec: SilverTableSpec) -> str:
    """Vincula todos os metadados do subtipo, sem modificar o fingerprint comum."""
    return sha256_bytes(canonical(spec.model_dump(mode='json', by_alias=True, serialize_as_any=True)))


def documentary_constraints(spec: SilverTableSpec) -> list[str]:
    """Lista regras preservadas como documentação, sem equivalência operacional ODCS."""
    items = []
    if spec.prohibitions:
        items.append('dataset.prohibitions')
    for column in spec.columns:
        if column.domain or column.domain_values:
            items.append(f'{column.name}.domain')
        if column.rules:
            items.append(f'{column.name}.rules')
        if column.size is not None or column.decimal_places is not None:
            items.append(f'{column.name}.physical_size')
        if column.personal_data != 'nao_pessoal':
            items.append(f'{column.name}.privacy_policy')
    return items


def render_odcs(spec: SilverTableSpec, *, require_native_rules: bool = False) -> dict[str, object]:
    """Emite ODCS válido no perfil publicado; nenhuma regra é executada nesta função.

    Domínios, regras livres, larguras físicas e políticas pessoais ficam no
    metadado original e no relatório de mapeamento. Quem exige representação
    nativa de todas essas regras recebe erro, em vez de confirmação fictícia.
    """
    if not isinstance(spec, SilverTableSpec):
        raise ContractExportError('Exige SilverTableSpec explícito, não esquema físico/consulta genérico.')
    try:
        spec = SilverTableSpec.model_validate(spec.model_dump(mode='python', serialize_as_any=True))
    except ValueError:
        raise ContractExportError('Contrato declarativo inválido para exportação.') from None
    documentary = documentary_constraints(spec)
    if require_native_rules and documentary:
        raise ContractExportError('Há restrições documentais sem representação estruturada no ODCS neste perfil.')
    properties: list[dict[str, object]] = []
    for column in spec.columns:
        item: dict[str, object] = {
            'name': column.name,
            'description': column.description,
            'logicalType': column.data_type,
            'required': column.nullability == 'required',
            'classification': column.personal_data,
        }
        if column.unique is not None:
            item['unique'] = column.unique
        if column.min_length is not None or column.max_length is not None:
            options = {}
            if column.min_length is not None:
                options['minLength'] = column.min_length
            if column.max_length is not None:
                options['maxLength'] = column.max_length
            item['logicalTypeOptions'] = options
        if spec.declare_primary_key and column.source_name in spec.candidate_key:
            item['primaryKey'] = True
            item['primaryKeyPosition'] = spec.candidate_key.index(column.source_name) + 1
        properties.append(item)
    return {
        'apiVersion': ODCS_VERSION,
        'kind': 'DataContract',
        'id': str(spec.odcs_id),
        'name': spec.name,
        'version': spec.odcs_version,
        'status': 'draft',
        'description': {
            'purpose': 'Contrato declarado, gerado de metadados Pydantic.',
            'limitations': 'Validade de intercâmbio não prova execução ou aprovação normativa.',
        },
        'schema': [{'name': spec.id, 'logicalType': 'object', 'properties': properties}],
        'customProperties': [
            {
                'property': 'datasus.declaredSchema',
                'value': spec.model_dump(mode='json', by_alias=True, serialize_as_any=True),
            },
            {
                'property': 'datasus.mapping',
                'value': {
                    'contractVersion': spec.silver_contract_version,
                    'sourceFingerprint': contract_fingerprint(spec),
                    'documentaryConstraints': documentary,
                    'operationalValidation': 'not_executed',
                    'openMetadataImport': 'not_executed',
                },
            },
        ],
    }


def render_odcs_json(spec: SilverTableSpec, *, require_native_rules: bool = False) -> str:
    """JSON estável, sem instante de geração, rede ou valor de registro."""
    return (
        json.dumps(
            render_odcs(spec, require_native_rules=require_native_rules), ensure_ascii=False, sort_keys=True, indent=2
        )
        + '\n'
    )
