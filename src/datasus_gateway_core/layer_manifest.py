"""Contrato versionado do manifesto de Silver e Gold de um especialista (#51)."""

import json
import re
from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, Field, model_validator
from pydantic.json_schema import GenerateJsonSchema

from datasus_gateway_core.errors import ManifestError
from datasus_gateway_core.manifest import (
    ContractModel,
    ScopeV2,
    Sha256,
    Specialist,
    TablePart,
    Token,
    _check_model,
    _Generator,
    _whole,
    validate_table_parts,
)
from datasus_gateway_core.object_storage import LayerLayout
from datasus_gateway_core.storage import canonical, sha256_bytes

SCHEMA_NAME = 'layer-manifest-v1.schema.json'
_PART_NAME = re.compile(r'part-(0|[1-9][0-9]*)\.parquet')


def scope_key(scope: ScopeV2) -> str:
    """Representação física canônica de um recorte v2 validado."""
    if not isinstance(scope, ScopeV2):
        raise ManifestError('O recorte precisa ser um ScopeV2.')
    return f'uf={scope.uf}/escopo={scope.escopo}/periodo={scope.competencia}'


class SourceEdition(ContractModel):
    """Referência fixada à camada imediatamente anterior."""

    camada: Literal['bronze', 'silver']
    edicao: Sha256
    manifesto_sha256: Sha256
    geracao_aquisicao: Annotated[int, Field(ge=0), BeforeValidator(_whole)]


class LayerSpecialist(Specialist):
    """Identificação do pacote que produziu a camada."""

    versao: Token


class LayerManifest(ContractModel):
    """Uma tabela de Silver ou de Gold, produzida a partir de uma edição fixada."""

    contract_version: Literal['1.0']
    camada: Literal['silver', 'gold']
    fonte: Token
    familia: Token
    tabela: Token
    recorte: ScopeV2
    schema_version: Token
    edicao: Sha256
    partes: Annotated[list[TablePart], Field(min_length=1)]
    origem: SourceEdition
    estado_observado: Literal['adquirido', 'sem_mudanca', 'vazio_valido']
    especialista: LayerSpecialist

    @model_validator(mode='after')
    def _coherence(self) -> 'LayerManifest':
        if (self.fonte, self.familia) != (self.recorte.fonte, self.recorte.familia):
            raise ValueError('Fonte e família incompatíveis com o recorte.')
        if self.origem.camada != ('bronze' if self.camada == 'silver' else 'silver'):
            raise ValueError('Referência não corresponde à camada anterior.')
        try:
            validate_table_parts([part.model_dump(mode='json') for part in self.partes])
        except ManifestError as exc:
            raise ValueError(str(exc)) from None
        if self.estado_observado == 'vazio_valido' and any(part.linhas for part in self.partes):
            raise ValueError('Recorte vazio com linhas observadas.')
        return self


def _part_number(key: str) -> int:
    match = _PART_NAME.fullmatch(key.rsplit('/', 1)[-1])
    if match is None:
        raise ManifestError('A parte precisa ter um número canônico.')
    return int(match.group(1))


def layer_edition_id(manifest: Mapping[str, Any]) -> str:
    """Calcula a edição lógica antes de inserir a própria edição nas chaves das partes.

    A identidade inclui a origem, a versão do schema e os digests lógicos por número de parte.
    A referência ao manifesto e os hashes físicos são conferidos separadamente.
    """
    parts = sorted(
        (_part_number(part['chave']), part['digest_logico'], _whole(part['linhas'])) for part in manifest['partes']
    )
    identity = {
        'contract_version': manifest['contract_version'],
        'camada': manifest['camada'],
        'fonte': manifest['fonte'],
        'familia': manifest['familia'],
        'tabela': manifest['tabela'],
        'recorte': manifest['recorte'],
        'schema_version': manifest['schema_version'],
        'edicao_origem': manifest['origem']['edicao'],
        'partes': parts,
    }
    return sha256_bytes(canonical(identity).removesuffix(b'\n'))


def validate_layer_manifest(manifest: object) -> None:
    """Valida a forma, as partes, a identidade e a relação entre a chave e a edição."""
    if not isinstance(manifest, dict):
        raise ManifestError('O manifesto precisa ser um objeto JSON.')
    _check_model(LayerManifest, manifest)
    model = LayerManifest.model_validate(manifest)
    data = model.model_dump(mode='json', exclude_unset=True)
    if model.edicao != layer_edition_id(data):
        raise ManifestError('A edição não corresponde às partes e à origem.')
    layout = LayerLayout(model.fonte)
    for part in model.partes:
        expected = layout.part(
            model.camada, model.tabela, model.schema_version, model.recorte, _part_number(part.chave), model.edicao
        )
        if part.chave != expected:
            raise ManifestError('Parte fora da chave canônica da edição.')


def layer_manifest_bytes(manifest: dict[str, Any]) -> bytes:
    """Bytes canônicos do manifesto validado, sem quebra final (contrato Bronze)."""
    validate_layer_manifest(manifest)
    return canonical(manifest).removesuffix(b'\n')


def layer_manifest_identity(manifest: dict[str, Any]) -> tuple[str, str]:
    """Retorna edição lógica e SHA-256 dos bytes canônicos do manifesto validado."""
    data = layer_manifest_bytes(manifest)
    return manifest['edicao'], sha256_bytes(data)


def json_schema() -> str:
    """Texto do JSON Schema versionado para o manifesto da camada."""
    body = LayerManifest.model_json_schema(schema_generator=_Generator)
    body['title'] = 'Manifesto de camada Silver ou Gold v1'
    return json.dumps({'$schema': GenerateJsonSchema.schema_dialect, **body}, ensure_ascii=False, indent=2) + '\n'
