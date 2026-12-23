"""CSV public-header conformance; no assertion of a real OpenMetadata import."""

import csv
import importlib.util
import io
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from datasus_gateway_core.glossary import (
    GLOSSARY_HEADERS,
    GlossaryReference,
    GlossarySpec,
    GlossaryTermSpec,
    render_glossary_csv,
)
from datasus_gateway_core.schema import Origin

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = Origin(kind='H', reference='fixture sintética sem dado de pessoa')


def example():
    module_spec = importlib.util.spec_from_file_location('glossary_examples', ROOT / 'examples/contracts_v1.py')
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module.GLOSSARY


def test_exact_official_headers_draft_and_parent_order():
    oracle = json.loads((ROOT / 'tests/contracts/openmetadata-2.1.0/glossaryCsvDocumentation.json').read_text())
    assert list(GLOSSARY_HEADERS) == [h['name'] for h in oracle['headers']]
    assert [h['name'] for h in oracle['headers'] if h['required']] == ['name']
    rows = list(csv.reader(io.StringIO(render_glossary_csv(example()))))
    assert all(len(row) == 15 for row in rows)
    assert rows[1][1] == 'Examples' and rows[2][0] == 'Synthetic.Examples'
    assert all(row[10] == 'Draft' for row in rows[1:])
    assert all(row[5] == '' for row in rows[1:])
    assert all(all(row[i] == '' for i in [7, 8, 9, 11, 12, 13, 14]) for row in rows[1:])
    assert rows[2][3] == 'Termo fictício, com vírgula e "aspas".\nNão é referência normativa.'
    assert rows[1][6] == 'fonte sintética;https://example.invalid/metadata'


def test_deterministic_under_term_and_synonym_order():
    spec = example()
    raw = spec.model_dump(mode='python')
    raw['terms'] = tuple(reversed(raw['terms']))
    assert render_glossary_csv(GlossarySpec.model_validate(raw)) == render_glossary_csv(spec)
    term = GlossaryTermSpec(name='Exemplo', synonyms=('b', 'a'), origin=ORIGIN)
    reversed_term = GlossaryTermSpec(name='Exemplo', synonyms=('a', 'b'), origin=ORIGIN)
    assert render_glossary_csv(GlossarySpec(name='Test', version='1', terms=(term,))) == render_glossary_csv(
        GlossarySpec(name='Test', version='1', terms=(reversed_term,))
    )


@pytest.mark.parametrize(
    'options',
    [
        {'name': ''},
        {'name': ' Parent'},
        {'name': 'Parent.Child'},
        {'name': 'A;B'},
        {'name': 'X', 'status': 'Approved'},
        {'name': 'X', 'owner': 'PERSONAL_SENTINEL'},
        {'name': 'X', 'synonyms': ('A;B',)},
        {'name': 'X', 'synonyms': ('A', 'A')},
    ],
)
def test_unsupported_or_ambiguous_term_rejected_without_echo(options):
    with pytest.raises(ValidationError) as error:
        GlossaryTermSpec(**options, origin=ORIGIN)
    assert 'PERSONAL_SENTINEL' not in str(error.value)


@pytest.mark.parametrize(
    'terms',
    [
        [dict(name='A'), dict(name='A')],
        [dict(name='A', parent='Other.B')],
        [dict(name='A', parent='Test.A')],
        [dict(name='A', parent='Test.B'), dict(name='B', parent='Test.A')],
        [dict(name='A', related_terms=('Test.Missing',))],
        [dict(name='A', related_terms=('Test.A',))],
    ],
)
def test_duplicate_cycles_missing_and_external_references_fail(terms):
    with pytest.raises(ValidationError):
        GlossarySpec(name='Test', version='1', terms=tuple(GlossaryTermSpec(**term, origin=ORIGIN) for term in terms))


@pytest.mark.parametrize(
    'url',
    [
        'http://example.test',
        'https://@example.test',
        'https://user:PERSONAL_SENTINEL@example.test',
        'https://example.test?token=PERSONAL_SENTINEL',
        'https://example.test/x;y',
        'https://example.test:bad',
    ],
)
def test_document_reference_never_embeds_credentials_or_ambiguous_tokens(url):
    with pytest.raises(ValidationError) as error:
        GlossaryReference(name='source', url=url)
    assert 'PERSONAL_SENTINEL' not in str(error.value)


def test_export_boundary_revalidates_status_and_schema_has_no_extra_fields():
    spec = example()
    bad = spec.model_copy(update={'terms': (spec.terms[0].model_copy(update={'status': 'Approved'}),)})
    with pytest.raises(ValueError):
        render_glossary_csv(bad)
    assert GlossarySpec.model_json_schema()['additionalProperties'] is False


@pytest.mark.parametrize('name', ['A:B', 'A\\B', 'A\x00B', 'A\tB'])
def test_unsupported_fqn_components_are_rejected(name):
    with pytest.raises(ValidationError):
        GlossaryTermSpec(name=name, origin=ORIGIN)


def test_two_levels_and_homonymous_siblings_preserve_fqn_identity():
    terms = (
        GlossaryTermSpec(name='RootA', display_name='Display only', origin=ORIGIN),
        GlossaryTermSpec(name='RootB', origin=ORIGIN),
        GlossaryTermSpec(name='Child', parent='Test.RootA', origin=ORIGIN),
        GlossaryTermSpec(name='Child', parent='Test.RootB', origin=ORIGIN),
        GlossaryTermSpec(name='Grandchild', parent='Test.RootA.Child', origin=ORIGIN),
    )
    spec = GlossarySpec(name='Test', version='1', terms=tuple(reversed(terms)))
    rows = list(csv.DictReader(io.StringIO(render_glossary_csv(spec))))
    assert [(r['parent'], r['name']) for r in rows] == [
        ('', 'RootA'),
        ('', 'RootB'),
        ('Test.RootA', 'Child'),
        ('Test.RootB', 'Child'),
        ('Test.RootA.Child', 'Grandchild'),
    ]
    raw = spec.model_dump(mode='python')
    child = next(t for t in raw['terms'] if t['name'] == 'Child' and t['parent'] == 'Test.RootA')
    child['parent'] = 'Display only'
    with pytest.raises(ValidationError):
        GlossarySpec.model_validate(raw)


def test_local_draft_related_target_is_rejected_at_model_and_export_boundary():
    spec = example()
    raw = spec.model_dump(mode='python')
    child = next(term for term in raw['terms'] if term['name'] == 'ExampleCode')
    assert child['parent'] == 'Synthetic.Examples'
    assert child['parent'] + '.' + child['name'] != 'Synthetic.Examples'
    child['related_terms'] = ('Synthetic.Examples',)
    with pytest.raises(ValidationError):
        GlossarySpec.model_validate(raw)
    original_child = next(term for term in spec.terms if term.name == 'ExampleCode')
    forged_child = original_child.model_copy(update={'related_terms': ('Synthetic.Examples',)})
    forged = spec.model_copy(
        update={'terms': tuple(forged_child if term.name == 'ExampleCode' else term for term in spec.terms)}
    )
    with pytest.raises(ValueError, match='Glossário declarativo inválido'):
        render_glossary_csv(forged)
    field = GlossarySpec.model_json_schema()['$defs']['GlossaryTermSpec']['properties']['related_terms']
    assert field['maxItems'] == 0
