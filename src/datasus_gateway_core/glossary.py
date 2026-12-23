"""CSV de termos Draft no perfil público OpenMetadata 2.1.0, sem importação remota."""

import csv
import io
from typing import Literal
from urllib.parse import urlsplit

from pydantic import ConfigDict, Field, field_validator, model_validator

from datasus_gateway_core.schema import Origin, SchemaModel

GLOSSARY_HEADERS = (
    'parent',
    'name',
    'displayName',
    'description',
    'synonyms',
    'relatedTerms',
    'references',
    'tags',
    'reviewers',
    'owner',
    'glossaryStatus',
    'color',
    'iconURL',
    'domains',
    'extension',
)


def _name(value: str) -> str:
    if (
        not value
        or value != value.strip()
        or (any(char in value for char in '.;":\\') or any(ord(char) < 32 or ord(char) == 127 for char in value))
    ):
        raise ValueError('Nome fora do perfil de termos simples.')
    return value


def _token(value: str) -> str:
    if (
        not value
        or value != value.strip()
        or (';' in value or any(ord(char) < 32 or ord(char) == 127 for char in value))
    ):
        raise ValueError('Referência fora do perfil de separadores suportados.')
    return value


class GlossaryReference(SchemaModel):
    """Referência documental HTTPS estável; não guarda credencial ou corpo remoto."""

    model_config = ConfigDict(hide_input_in_errors=True)
    name: str
    url: str

    @field_validator('name')
    @classmethod
    def reference_name(cls, value: str) -> str:
        """Recusa separador interno ambíguo, sem imprimir entrada."""
        return _token(value)

    @field_validator('url')
    @classmethod
    def reference_url(cls, value: str) -> str:
        """Aceita só URL estável; vírgulas ficam a cargo do escritor CSV."""
        _token(value)
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError:
            raise ValueError('URL documental inválida.') from None
        if (
            parsed.scheme != 'https'
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or '?' in value
            or port == 0
            or any(ord(c) <= 32 for c in value)
        ):
            raise ValueError('Exige referência HTTPS sem credencial ou consulta.')
        return value


class GlossaryTermSpec(SchemaModel):
    """Termo de negócio declarado; não é tabela de referência nem aprovação normativa."""

    model_config = ConfigDict(hide_input_in_errors=True)
    name: str
    display_name: str = ''
    description: str = ''
    parent: str | None = None
    synonyms: tuple[str, ...] = ()
    related_terms: tuple[str, ...] = Field(default=(), max_length=0)
    references: tuple[GlossaryReference, ...] = ()
    status: Literal['Draft'] = 'Draft'
    origin: Origin

    @field_validator('name')
    @classmethod
    def term_name(cls, value: str) -> str:
        """Perfil inicial não adivinha escapes de FQN."""
        return _name(value)

    @model_validator(mode='after')
    def coherent_tokens(self) -> 'GlossaryTermSpec':
        """Recusa listas ambíguas; sinônimo não se torna relação automaticamente."""
        if self.parent is not None:
            _token(self.parent)
        for sequence in (self.synonyms, self.related_terms):
            if len(set(sequence)) != len(sequence):
                raise ValueError('Referência textual duplicada.')
            for token in sequence:
                _token(token)
        return self


class GlossarySpec(SchemaModel):
    """Fonte única dos termos e da edição; campos não suportados falham como extras."""

    model_config = ConfigDict(hide_input_in_errors=True)
    name: str
    version: str = Field(min_length=1)
    terms: tuple[GlossaryTermSpec, ...] = Field(min_length=1)

    @field_validator('name')
    @classmethod
    def glossary_name(cls, value: str) -> str:
        """Mantém um namespace explícito sem heurística de qualificação."""
        return _name(value)

    @field_validator('version')
    @classmethod
    def glossary_version(cls, value: str) -> str:
        """Versão vem da fonte, sem clock ou preenchimento silencioso."""
        return _token(value)

    def term_fqn(self, term: GlossaryTermSpec) -> str:
        """Identidade local, com pai declarado por FQN completo."""
        return f'{term.parent or self.name}.{term.name}'

    @model_validator(mode='after')
    def coherent_hierarchy(self) -> 'GlossarySpec':
        """Exige pais locais declarados; não consulta catálogo externo."""
        names = [self.term_fqn(term) for term in self.terms]
        if len(set(names)) != len(names):
            raise ValueError('Termo duplicado no mesmo caminho.')
        known = set(names)
        for term in self.terms:
            if term.parent is not None and (not term.parent.startswith(self.name + '.') or term.parent not in known):
                raise ValueError('Pai ausente, cíclico ou fora deste glossário.')
            if any(reference not in known for reference in term.related_terms):
                raise ValueError('Relação ausente ou externa ao perfil local.')
            if self.term_fqn(term) in term.related_terms:
                raise ValueError('Termo não pode relacionar consigo mesmo.')
        return self


def render_glossary_csv(spec: GlossarySpec) -> str:
    """Emite quinze colunas oficiais; identidades/tags/domínios não são inventados."""
    if not isinstance(spec, GlossarySpec):
        raise ValueError('Exige GlossarySpec explícito.')
    try:
        spec = GlossarySpec.model_validate(spec.model_dump(mode='python', serialize_as_any=True))
    except ValueError:
        raise ValueError('Glossário declarativo inválido para exportação.') from None
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerow(GLOSSARY_HEADERS)
    for term in sorted(spec.terms, key=lambda item: (spec.term_fqn(item).count('.'), spec.term_fqn(item))):
        references = [part for reference in term.references for part in (reference.name, reference.url)]
        writer.writerow(
            [
                term.parent or '',
                term.name,
                term.display_name,
                term.description,
                ';'.join(sorted(term.synonyms)),
                ';'.join(sorted(term.related_terms)),
                ';'.join(references),
                '',
                '',
                '',
                term.status,
                '',
                '',
                '',
                '',
            ]
        )
    return stream.getvalue()
