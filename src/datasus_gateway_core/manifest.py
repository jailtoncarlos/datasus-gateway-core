"""Contrato do manifesto Bronze, que cada especialista monta e entrega à central (#44).

Traz também a conferência das partes da Silver e da Gold (#46).

O core guarda só o contrato: os modelos, o JSON Schema gerado deles, a identidade da edição e
a conferência do manifesto pronto. A montagem fica no especialista, que conhece o recorte, o
leiaute e a cobertura da fonte. A ingestão e a publicação ficam na central, que também decide
as mudanças do contrato.

Há duas versões válidas ao mesmo tempo, e o manifesto diz qual usa: a v1, só com mês, e a v2,
com mês ou ano. A versão do contrato não é a do pacote.

Os modelos só validam. O que entra na identidade é o dicionário recebido: nenhum valor é
convertido nem preenchido por padrão.
"""

import json
import re
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    ValidationError,
    ValidationInfo,
    field_validator,
)
from pydantic.json_schema import GenerateJsonSchema

from datasus_gateway_core.errors import ManifestError, StorageError
from datasus_gateway_core.object_storage import check_key
from datasus_gateway_core.schema import SchemaModel
from datasus_gateway_core.storage import canonical, sha256_bytes

_TIMESTAMP = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})')


def _instant(value: str) -> str:
    if not _TIMESTAMP.fullmatch(value) or datetime.fromisoformat(value).tzinfo is None:
        raise ValueError('instante sem fuso ou fora do formato ISO 8601')
    return value


def _unique[T](items: list[T]) -> list[T]:
    if any(item in items[:position] for position, item in enumerate(items)):
        raise ValueError('itens repetidos')
    return items


def _whole(value: object) -> object:
    """Aceita `1.0` como inteiro, como manda o JSON Schema; o resto segue estrito."""
    return int(value) if isinstance(value, float) and value.is_integer() else value


_UNIQUE = AfterValidator(_unique)
_UNIQUE_SCHEMA = {'uniqueItems': True}

type Token = Annotated[str, Field(min_length=1, pattern=r'^[A-Za-z0-9_-][A-Za-z0-9._-]*$')]
type Sha256 = Annotated[str, Field(min_length=64, max_length=64, pattern=r'^[0-9a-f]{64}$')]
type Period = Annotated[str, Field(min_length=6, max_length=6, pattern=r'^[0-9]{4}(0[1-9]|1[0-2])$')]
type Text = Annotated[str, Field(min_length=1)]
type Year = Annotated[str, Field(min_length=4, max_length=4, pattern=r'^[0-9]{4}$')]
type Extent = Annotated[str, Field(max_length=17, pattern=r'^(uf|nacional|municipio-[0-9]{7})$')]
type Uf = Literal[
    'BR',
    'AC', 'AL', 'AM', 'AP', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MG', 'MS', 'MT', 'PA',
    'PB', 'PE', 'PI', 'PR', 'RJ', 'RN', 'RO', 'RR', 'RS', 'SC', 'SE', 'SP', 'TO',
]  # fmt: skip

# Os dois primeiros dígitos do código IBGE do município dizem a UF.
_IBGE_UF = {
    '11': 'RO', '12': 'AC', '13': 'AM', '14': 'RR', '15': 'PA', '16': 'AP', '17': 'TO',
    '21': 'MA', '22': 'PI', '23': 'CE', '24': 'RN', '25': 'PB', '26': 'PE', '27': 'AL', '28': 'SE', '29': 'BA',
    '31': 'MG', '32': 'ES', '33': 'RJ', '35': 'SP',
    '41': 'PR', '42': 'SC', '43': 'RS',
    '50': 'MS', '51': 'MT', '52': 'GO', '53': 'DF',
}  # fmt: skip


def _extents() -> list[JsonValue]:
    """Pares de `uf` e `escopo` que o v2 aceita, para o JSON Schema dizer a mesma regra do modelo."""
    pairs: dict[str, tuple[JsonValue, JsonValue]] = {
        'BR': ({'const': 'BR'}, {'const': 'nacional'}),
        'UF': ({'not': {'const': 'BR'}}, {'const': 'uf'}),
    }
    pairs |= {uf: ({'const': uf}, {'pattern': f'^municipio-{code}'}) for code, uf in _IBGE_UF.items()}
    return [{'properties': {'uf': uf, 'escopo': extent}} for uf, extent in pairs.values()]


class ContractModel(SchemaModel):
    """Base dos contratos: a do core, mais o modo estrito."""

    model_config = ConfigDict(strict=True)


class Scope(ContractModel):
    """Recorte: a fatia da fonte que a edição cobre."""

    fonte: Token
    familia: Token
    uf: Annotated[str, Field(pattern=r'^[A-Z]{2}$')]
    escopo: Token
    eixo_temporal: Literal['referencia', 'processamento', 'atendimento']
    competencia: Period


class ScopeV2(ContractModel):
    """Recorte v2: o período é um mês (`AAAAMM`) ou um ano (`AAAA`), conforme o arquivo da fonte.

    `uf` é a abrangência do arquivo: uma das 27 UFs ou `BR`, o arquivo nacional, que não se soma com os delas.
    `escopo` é a parte do arquivo que entrou: `uf` (inteiro de uma UF), `nacional` (inteiro do país,
    com `uf` igual a `BR`) ou `municipio-<código IBGE de 7 dígitos>` (só um município da `uf`).
    `periodo_parcial` marca o período que a fonte ainda não fechou, como o ano corrente.
    `situacao` só existe para a fonte que publica a mesma edição como preliminar e depois definitiva (SIM).
    """

    model_config = ConfigDict(json_schema_extra={'anyOf': _extents()})

    fonte: Token
    familia: Token
    uf: Uf
    escopo: Extent
    eixo_temporal: Literal['referencia', 'processamento', 'atendimento', 'diagnostico', 'obito']
    competencia: Period | Year
    periodo_parcial: bool
    # Pode faltar, mas não pode ser `null`: o padrão só existe para a ausência e não é validado.
    situacao: Literal['preliminar', 'definitivo'] = None  # type: ignore[assignment]

    @field_validator('escopo')
    @classmethod
    def _matches_uf(cls, value: str, info: ValidationInfo) -> str:
        uf = info.data.get('uf')
        if uf is None:  # A `uf` já foi recusada, e o erro é o dela.
            return value
        municipality_uf = _IBGE_UF.get(value.removeprefix('municipio-')[:2])
        if not (value == 'nacional' if uf == 'BR' else value == 'uf' or municipality_uf == uf):
            raise ValueError('escopo não corresponde à UF')
        return value


class Coverage(ContractModel):
    """Inventário esperado, segundo a autoridade e a revisão declaradas."""

    autoridade: Text
    revisao: Text
    esperados: Annotated[list[Token], Field(min_length=1, json_schema_extra=_UNIQUE_SCHEMA), _UNIQUE]


class Original(ContractModel):
    """Uma parte original, identificada pelos bytes."""

    parte: Token
    revisao_verificada: Text
    sha256: Sha256
    bytes: Annotated[int, Field(ge=0), BeforeValidator(_whole)]


class Derivative(ContractModel):
    """Arquivo derivado e as partes de que saiu."""

    nome: Token
    sha256: Sha256
    originais: Annotated[list[Token], Field(min_length=1, json_schema_extra=_UNIQUE_SCHEMA), _UNIQUE]


class Specialist(ContractModel):
    """Repositório, commit e artefato que fizeram a aquisição."""

    repositorio: Text
    commit: Annotated[str, Field(pattern=r'^[0-9a-f]{40}$')]
    artefato_sha256: Sha256


class Provenance(ContractModel):
    """De onde e quando os bytes foram observados."""

    origem: Text
    observado_em: Annotated[str, Field(json_schema_extra={'format': 'date-time'}), AfterValidator(_instant)]
    sintetico: bool
    especialista: Specialist


class BronzeManifest(ContractModel):
    """Manifesto candidato Bronze v1."""

    contract_version: Literal['1.0']
    recorte: Scope
    layout_version: Token
    edicao: Sha256
    # As duas listas opcionais têm padrão só para poderem faltar; `null` é recusado.
    atendimentos_observados: Annotated[list[Period], Field(json_schema_extra=_UNIQUE_SCHEMA), _UNIQUE] = Field(
        default_factory=list
    )
    cobertura: Coverage
    originais: Annotated[list[Original], Field(min_length=1)]
    derivados: list[Derivative] = Field(default_factory=list)
    proveniencia: Provenance


class BronzeManifestV2(ContractModel):
    """Manifesto candidato Bronze v2: igual ao v1, com o recorte v2."""

    contract_version: Literal['2.0']
    recorte: ScopeV2
    layout_version: Token
    edicao: Sha256
    atendimentos_observados: Annotated[list[Period], Field(json_schema_extra=_UNIQUE_SCHEMA), _UNIQUE] = Field(
        default_factory=list
    )
    cobertura: Coverage
    originais: Annotated[list[Original], Field(min_length=1)]
    derivados: list[Derivative] = Field(default_factory=list)
    proveniencia: Provenance


BRONZE_MODELS: dict[str, type[BaseModel]] = {'1.0': BronzeManifest, '2.0': BronzeManifestV2}

SCHEMAS: dict[str, tuple[type[BaseModel], str]] = {
    'bronze-manifest-v1.schema.json': (BronzeManifest, 'Manifesto candidato Bronze v1'),
    'bronze-manifest-v2.schema.json': (BronzeManifestV2, 'Manifesto candidato Bronze v2'),
}


def edition_id(manifest: Mapping[str, Any]) -> str:
    """Identidade da edição: muda com o contrato, o recorte, o leiaute ou os bytes dos originais.

    Não depende da ordem das partes, da tentativa nem de quando ou de onde o arquivo veio. O
    especialista chama antes de preencher `edicao`; os outros campos já precisam estar lá.
    """
    parts = sorted((part['parte'], part['sha256'], part['bytes']) for part in manifest['originais'])
    identity = {
        'contract_version': manifest['contract_version'],
        'recorte': manifest['recorte'],
        'layout_version': manifest['layout_version'],
        'originais': parts,
    }
    # O contrato usa o JSON canônico sem a quebra final que o core acrescenta.
    return sha256_bytes(canonical(identity).removesuffix(b'\n'))


def validate_bronze_manifest(manifest: object) -> None:
    """Recusa manifesto fora do formato ou incoerente, sem alterá-lo.

    O formato é o do modelo da versão declarada. A coerência é o que o JSON Schema não diz.

    Raises:
        ManifestError: Diz o campo ou a regra que falhou, sem repetir o valor.
    """
    if not isinstance(manifest, dict):
        raise ManifestError('O manifesto precisa ser um objeto JSON.')
    version = manifest.get('contract_version')
    model = BRONZE_MODELS.get(version) if isinstance(version, str) else None
    if model is None:
        raise ManifestError(f'contract_version precisa ser uma destas: {", ".join(BRONZE_MODELS)}.')
    _check_model(model, manifest)
    _check_coherence(manifest)


def _check_model(model: type[BaseModel], value: object, *prefix: str) -> None:
    try:
        model.model_validate(value)
    except ValidationError as exc:
        field = '.'.join(map(str, (*prefix, *exc.errors()[0]['loc'])))
        # Sem encadear: a mensagem do pydantic traz o valor recebido.
        raise ManifestError(f'Manifesto inválido em {field}.') from None


def _check_coherence(manifest: dict[str, Any]) -> None:
    coverage, parts = manifest['cobertura'], manifest['originais']
    names = {part['parte'] for part in parts}
    if len(names) != len(parts) or names != set(coverage['esperados']):
        raise ManifestError('Partes repetidas, ausentes ou fora do conjunto esperado.')
    if any(part['revisao_verificada'] != coverage['revisao'] for part in parts):
        raise ManifestError('Originais sem evidência declarada na mesma revisão.')
    if manifest['edicao'] != edition_id(manifest):
        raise ManifestError('A edição não corresponde aos originais.')
    derivatives = manifest.get('derivados', [])
    if len({item['nome'] for item in derivatives}) != len(derivatives):
        raise ManifestError('Derivado repetido.')
    if any(not set(item['originais']) <= names for item in derivatives):
        raise ManifestError('Derivado aponta para parte fora da edição.')


def _object_key(value: str) -> str:
    try:
        check_key(value)
    except StorageError:
        raise ValueError('chave que o armazenamento recusa') from None
    return value


class TablePart(ContractModel):
    """Parte de uma tabela da Silver ou da Gold no manifesto da camada (#46).

    `sha256` prova os bytes do arquivo e `digest_logico` identifica as linhas; o `escritor`
    explica por que os bytes mudam quando as linhas não mudam. A `chave` segue a regra do
    armazenamento: relativa e sem `..`.
    """

    chave: Annotated[str, Field(pattern=r'\.parquet$'), AfterValidator(_object_key)]
    sha256: Sha256
    bytes: Annotated[int, Field(gt=0), BeforeValidator(_whole)]
    linhas: Annotated[int, Field(ge=0), BeforeValidator(_whole)]
    digest_logico: Sha256
    escritor: Annotated[str, Field(pattern=r'^[a-z][a-z0-9_-]* [0-9]+(\.[0-9]+)+$')]


def validate_table_parts(parts: object) -> None:
    """Recusa a lista de partes da Silver ou da Gold que não prova o que foi gravado.

    Cada parte precisa ser `.parquet` e trazer SHA-256, tamanho, linhas, digest lógico e a versão
    do escritor. Tabela sem linhas tem uma parte com zero linhas, e não uma lista vazia.

    Raises:
        ManifestError: Diz a parte e o campo, sem repetir o valor.
    """
    if not isinstance(parts, list) or not parts:
        raise ManifestError('A camada precisa de uma lista com pelo menos uma parte.')
    for position, part in enumerate(parts):
        _check_model(TablePart, part, f'partes.{position}')
    if len({part['chave'] for part in parts}) != len(parts):
        raise ManifestError('Parte repetida na camada.')


class _Generator(GenerateJsonSchema):
    """Sem título automático por campo, que só repetiria o nome em outro formato."""

    def field_title_should_be_set(self, schema: Any) -> bool:  # noqa: ANN401 — assinatura do pydantic
        return False


def json_schema(name: str) -> str:
    """Texto do JSON Schema gerado do modelo, como fica versionado em `docs/contracts/bronze`."""
    model, title = SCHEMAS[name]
    body = model.model_json_schema(schema_generator=_Generator)
    body['title'] = title
    return json.dumps({'$schema': GenerateJsonSchema.schema_dialect, **body}, ensure_ascii=False, indent=2) + '\n'


if __name__ == '__main__':
    for schema_name in SCHEMAS:
        Path(sys.argv[1], schema_name).write_text(json_schema(schema_name), encoding='utf-8')
