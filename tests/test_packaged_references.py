import importlib.util
from datetime import date
from functools import cache
from pathlib import Path

import pytest

from datasus_gateway_core.domains import DomainError, Standardizer
from datasus_gateway_core.references import PACKAGED_EDITIONS, read_packaged_standard


@cache
def _standardizer(edition):
    return Standardizer(read_packaged_standard(edition), study=True)


def test_all_packaged_editions_have_real_provenance_and_cover_the_declared_dimensions():
    dimensions = set()
    for edition in PACKAGED_EDITIONS:
        normalizer = _standardizer(edition)
        standard = normalizer.standard
        assert standard.standard_version == f'1.0.0-{edition}'
        with pytest.raises(DomainError, match='não aprovada'):
            Standardizer(standard)
        for table in standard.tables:
            dimensions.add(table.dimension)
            assert table.source.origin.kind == 'D'
            assert table.source.downloaded_at.tzinfo is not None
            assert table.source.approved is False
    assert dimensions == {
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
    }


@pytest.mark.parametrize(
    ('edition', 'dimension', 'value', 'expected', 'competence'),
    [
        ('ibge-202612', 'uf', '41', 'PR', None),
        ('ibge-202612', 'municipio_ibge', '410690', '4106902', None),
        ('sigtap-202607', 'cid10', 'C509', 'C509', None),
        ('sigtap-202607', 'procedimento_sigtap', '0101010010', '0101010010', '202607'),
        ('cnes-202607', 'cnes', '0000019', '0000019', None),
        ('competencias-sigtap-20261230', 'competencia', '202607', '202607', None),
        ('cbo-20261230', 'cbo', '010105', '010105', None),
        ('sia-20261230', 'raca_cor', '03', 'Parda', None),
        ('sih-20261230', 'raca_cor', '03', 'Parda', None),
        ('sim-20261230', 'raca_cor', '3', 'Amarela', None),
        ('siscan-20261230', 'raca_cor', '03', 'Amarela', None),
        ('sia-20261230', 'sexo', 'M', 'Masculino', None),
        ('sih-20261230', 'sexo', '3', 'Feminino', None),
        ('sim-20261230', 'sexo', '2', 'Feminino', None),
        ('siscan-20261230', 'sexo', 'M', 'Masculino', None),
        ('sia-20261230', 'instrumento_registro', 'P', 'P', None),
        ('ingestao-g0-20261212', 'estado_ingestao', 'vazio_valido', 'vazio_valido', None),
    ],
)
def test_real_reference_normalization_and_missing_values(edition, dimension, value, expected, competence):
    standardizer = _standardizer(edition)
    assert standardizer.normalize(dimension, value, competence=competence) == expected
    assert standardizer.normalize(dimension, f' {value} ', competence=competence) == expected
    for absent in (None, '', ' ', b''):
        assert standardizer.normalize(dimension, absent, competence=competence) is None
    for invalid in ('INVALIDO', 0):
        with pytest.raises(DomainError):
            standardizer.normalize(dimension, invalid, competence=competence)


def test_explicit_ignored_and_absent_are_distinct():
    assert _standardizer('sia-20261230').normalize('sexo', '0') == 'Não informado/não exigido'
    assert _standardizer('sih-20261230').normalize('raca_cor', '00') == 'Sem informação'
    assert _standardizer('sim-20261230').normalize('raca_cor', '9') == 'Sem informação'
    with pytest.raises(DomainError):
        _standardizer('sia-20261230').normalize('raca_cor', '00')
    with pytest.raises(DomainError):
        _standardizer('siscan-20261230').normalize('sexo', '0')


def test_real_sigtap_context_and_national_cnes_count():
    with pytest.raises(DomainError):
        _standardizer('sigtap-202607').normalize('procedimento_sigtap', '0101010010', competence='202608')
    reference = _standardizer('cnes-202607').standard.tables[0]
    assert len(reference.rows) == 631973
    assert all(row.label == row.code and not row.aliases for row in reference.rows)
    with pytest.raises(DomainError):
        _standardizer('cnes-202607').normalize('cnes', '0000000')


def test_real_age_bands_and_cbo_hierarchy():
    standardizer = _standardizer('siscan-20261230')
    assert standardizer.age_band(None) is None
    assert standardizer.age_band(0) == '1'
    assert standardizer.age_band(9) == '1'
    assert standardizer.age_band(10) == '2'
    assert standardizer.age_band(120) == '16'
    for invalid in (-1, 121, '0'):
        with pytest.raises(DomainError):
            standardizer.age_band(invalid)
    with pytest.raises(DomainError):
        standardizer.age_at_event(date(2000, 2, 29), date(2026, 2, 28))
    path = _standardizer('cbo-20261230').cbo_path('010105')
    assert path is not None
    assert [row.code for row in path] == ['0', '01', '010', '0101', '010105']


def test_unknown_edition_rejected():
    with pytest.raises(DomainError, match='desconhecida'):
        read_packaged_standard('../domains')


def test_official_reference_generator_reproduces_packaged_gzip(tmp_path):
    root = Path(__file__).resolve().parents[1]
    script = root / 'scripts/study/generate_official_domains.py'
    spec = importlib.util.spec_from_file_location('generate_official_domains', script)
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)

    for edition in PACKAGED_EDITIONS:
        standard = _standardizer(edition).standard
        generator.write(tmp_path, edition, list(standard.tables))
        name = f'{edition}.json.gz'
        generated = (tmp_path / name).read_bytes()
        committed = (root / 'src/datasus_gateway_core/references' / name).read_bytes()
        assert generated[9] == 255
        assert generated == committed


def test_real_glossary_draft_csv_is_reproducible():
    from datasus_gateway_core.glossary import GlossarySpec, render_glossary_csv

    directory = Path(__file__).resolve().parents[1] / 'docs/study/2026-12-30-dominios-oficiais'
    spec = GlossarySpec.model_validate_json((directory / 'glossario-proposta.json').read_bytes())
    assert len(spec.terms) == 18
    assert all(term.status == 'Draft' for term in spec.terms)
    assert render_glossary_csv(spec) == (directory / 'glossario-openmetadata.csv').read_text(encoding='utf-8')
