"""Referências sintéticas: não são domínio oficial nem regra clínica."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from datasus_gateway_core.domains import (
    DomainError,
    DomainStandard,
    ReferenceRow,
    ReferenceSource,
    ReferenceTable,
    Standardizer,
    age_at_event,
    normalize_competence,
    normalize_iso_date,
    records_digest,
)
from datasus_gateway_core.schema import Origin


@pytest.fixture
def source():
    return ReferenceSource(
        origin=Origin(kind='H', reference='fixture sintética versionada'),
        source_url='https://example.test/reference.csv',
        source_version='synthetic-v1',
        downloaded_at=datetime(2026, 12, 23, tzinfo=UTC),
        source_sha256='a' * 64,
    )


def table(source, dimension, rows, **options):
    rows = tuple(rows)
    return ReferenceTable(dimension=dimension, source=source, rows=rows, records_sha256=records_digest(rows), **options)


def compile_study(*tables):
    return Standardizer(DomainStandard(standard_version='0.1.0-draft', tables=tables), study=True)


def test_hypothesis_reference_is_never_production_default(source):
    reference = table(source, 'sexo', [ReferenceRow(code='0', label='zero sintético')])
    standard = DomainStandard(standard_version='0.1.0-draft', tables=(reference,))
    with pytest.raises(DomainError, match='não aprovada'):
        Standardizer(standard)
    with pytest.raises(ValidationError):
        ReferenceSource(**{**source.model_dump(), 'approved': True})
    with pytest.raises(ValidationError):
        ReferenceSource(**{**source.model_dump(), 'approved': 'true'})


def test_null_and_zero_remain_distinct_and_no_numeric_coercion(source):
    normalizer = compile_study(table(source, 'sexo', [ReferenceRow(code='0', label='zero sintético')]))
    assert normalizer.normalize('sexo', None) is None
    assert normalizer.normalize('sexo', b' ') is None
    assert normalizer.normalize('sexo', '0') == '0'
    with pytest.raises(DomainError):
        normalizer.normalize('sexo', 0)
    with pytest.raises(DomainError):
        normalizer.normalize('sexo', 'not-in-reference')


def test_municipality_six_to_seven_is_lookup_not_guessed_check_digit(source):
    rows = [
        ReferenceRow(code='0000019', label='município sintético A'),
        ReferenceRow(code='0000027', label='município sintético B'),
    ]
    normalizer = compile_study(table(source, 'municipio_ibge', rows))
    assert normalizer.normalize('municipio_ibge', '000001') == '0000019'
    assert normalizer.normalize('municipio_ibge', b'000002 ') == '0000027'
    assert normalizer.normalize('municipio_ibge', '0000019') == '0000019'
    with pytest.raises(DomainError):
        normalizer.normalize('municipio_ibge', '000003')
    with pytest.raises(ValidationError, match='ambígua'):
        table(source, 'municipio_ibge', [*rows, ReferenceRow(code='0000018', label='ambíguo sintético')])


def test_aliases_cannot_identify_two_codes(source):
    with pytest.raises(ValidationError):
        table(
            source,
            'sexo',
            [
                ReferenceRow(code='a', label='A', aliases=('same',)),
                ReferenceRow(code='b', label='B', aliases=('same',)),
            ],
        )


def test_sigtap_requires_exact_competence_no_latest_fallback(source):
    row = ReferenceRow(code='0000000001', label='procedimento sintético')
    ref = table(source, 'procedimento_sigtap', [row], competence='202607')
    normalizer = compile_study(ref)
    assert normalizer.normalize('procedimento_sigtap', row.code, competence='202607') == row.code
    for context in [None, '202606']:
        with pytest.raises(DomainError):
            normalizer.normalize('procedimento_sigtap', row.code, competence=context)
    with pytest.raises(ValidationError):
        table(source, 'procedimento_sigtap', [row])


@pytest.mark.parametrize(
    'dimension,code', [('uf', 'a'), ('cnes', '123'), ('municipio_ibge', '123456'), ('procedimento_sigtap', '123')]
)
def test_canonical_code_shape_is_explicit(source, dimension, code):
    with pytest.raises(ValidationError):
        table(
            source,
            dimension,
            [ReferenceRow(code=code, label='fixture')],
            **({'competence': '202607'} if dimension == 'procedimento_sigtap' else {}),
        )


def test_cbo_path_uses_provided_parent_links_and_five_declared_levels(source):
    levels = ['grande_grupo', 'subgrupo_principal', 'subgrupo', 'familia', 'ocupacao']
    codes = ['1', '12', '123', '1234', '123456']
    rows = [
        ReferenceRow(code=code, label='ocupação sintética', level=level, parent=codes[index - 1] if index else None)
        for index, (code, level) in enumerate(zip(codes, levels, strict=True))
    ]
    normalizer = compile_study(table(source, 'cbo', rows))
    assert [row.code for row in normalizer.cbo_path('123456')] == codes
    assert normalizer.cbo_path(None) is None
    normalizer._tables.clear()  # o percurso usa o índice compilado, sem reler a tabela a cada valor
    assert [row.code for row in normalizer.cbo_path('123456')] == codes
    with pytest.raises(ValidationError):
        table(source, 'cbo', rows[1:])


def test_age_bands_are_supplied_not_embedded_clinical_policy(source):
    rows = [
        ReferenceRow(code='low', label='faixa sintética A', min_age=0, max_age=9),
        ReferenceRow(code='high', label='faixa sintética B', min_age=10),
    ]
    normalizer = compile_study(table(source, 'faixa_etaria', rows))
    assert normalizer.age_band(None) is None
    assert normalizer.age_band(0) == 'low'
    assert normalizer.age_band(10) == 'high'
    with pytest.raises(DomainError):
        normalizer.age_band(True)
    with pytest.raises(ValidationError):
        table(source, 'faixa_etaria', [rows[1], ReferenceRow(code='later', label='sobreposta', min_age=100)])


def test_unrepresented_age_is_error_not_null(source):
    normalizer = compile_study(
        table(source, 'faixa_etaria', [ReferenceRow(code='some', label='faixa sintética', min_age=10, max_age=19)])
    )
    with pytest.raises(DomainError):
        normalizer.age_band(20)


def test_age_is_in_completed_years_at_event_without_today():
    event = date(2026, 6, 30)
    birth = event.replace(year=event.year - 10)
    assert age_at_event(birth, event) == 10
    assert age_at_event(birth + timedelta(days=1), event) == 9
    assert age_at_event(event, event) == 0
    assert age_at_event(None, event) is None
    with pytest.raises(DomainError):
        age_at_event(event + timedelta(days=1), event)
    with pytest.raises(DomainError):
        age_at_event(datetime(2026, 1, 1, tzinfo=UTC), event)


@pytest.mark.parametrize(
    'value,format,result',
    [
        ('2026-12-23', 'iso', '2026-12-23'),
        ('20261223', 'yyyymmdd', '2026-12-23'),
        (b'23122026', 'ddmmyyyy', '2026-12-23'),
        (None, 'iso', None),
        (' ', 'iso', None),
    ],
)
def test_explicit_date_format_and_absence(value, format, result):
    assert normalize_iso_date(value, source_format=format) == result


@pytest.mark.parametrize('value', ['00000000', '23022026', '2026-02-30', '01/02/2026'])
def test_invalid_or_ambiguous_date_not_coerced(value):
    with pytest.raises(DomainError):
        normalize_iso_date(value)


@pytest.mark.parametrize('value', ['202600', '202613', '000001', '0', '  '])
def test_competence_validation_preserves_null_semantics(value):
    if value.strip():
        with pytest.raises(DomainError):
            normalize_competence(value)
    else:
        assert normalize_competence(value) is None
    assert normalize_competence('202607') == '202607'
    assert normalize_competence(None) is None


def test_metadata_is_order_independent_and_bound_to_compiled_standard(source):
    rows = (ReferenceRow(code='0', label='zero'), ReferenceRow(code='1', label='um'))
    a = table(source, 'sexo', rows)
    b = table(source, 'sexo', tuple(reversed(rows)))
    first = compile_study(a)
    second = compile_study(b)
    assert first.metadata() == second.metadata()
    assert first.metadata()['domain_standard_version'] == '0.1.0-draft'
    with pytest.raises(AttributeError):
        first.standard = DomainStandard(standard_version='0.2.0-draft', tables=(a,))
    with pytest.raises(ValidationError):
        ReferenceTable(**{**a.model_dump(), 'records_sha256': 'b' * 64})
    with pytest.raises(ValidationError):
        DomainStandard(standard_version='0.1.0-draft', tables=(a, b))


def test_source_timestamp_is_utc_and_error_does_not_echo_value(source):
    fields = source.model_dump()
    fields['downloaded_at'] = fields['downloaded_at'].astimezone(timezone(timedelta(hours=-3)))
    assert ReferenceSource(**fields).downloaded_at == source.downloaded_at
    marker = 'NEVER_EMIT_SYNTHETIC_VALUE'
    normalizer = compile_study(table(source, 'sexo', [ReferenceRow(code='0', label='zero')]))
    with pytest.raises(DomainError) as error:
        normalizer.normalize('sexo', marker)
    assert marker not in str(error.value)


def test_invalid_date_configuration_and_type_fail_even_with_other_missing_input():
    with pytest.raises(DomainError):
        normalize_iso_date(None, source_format='unknown')
    with pytest.raises(DomainError):
        age_at_event('invalid', None)


def test_reference_competence_metadata_is_canonical(source):
    with pytest.raises(ValidationError):
        table(source, 'procedimento_sigtap', [ReferenceRow(code='0000000001', label='fixture')], competence='202607 ')
    with pytest.raises(ValidationError):
        table(source, 'competencia', [ReferenceRow(code='202613', label='fixture')])


def test_local_reference_artifact_and_source_hash_do_not_approve_hypothesis(source, tmp_path):
    import hashlib

    from datasus_gateway_core.domains import read_standard, verify_source_blob

    raw = tmp_path / 'reference.csv'
    raw.write_bytes(b'CODE,LABEL\n0,synthetic\n')
    source = ReferenceSource(**{**source.model_dump(), 'source_sha256': hashlib.sha256(raw.read_bytes()).hexdigest()})
    reference = table(source, 'sexo', [ReferenceRow(code='0', label='zero sintético')])
    standard = DomainStandard(standard_version='0.1.0-draft', tables=(reference,))
    artifact = tmp_path / 'standard.json'
    artifact.write_text(standard.model_dump_json())
    restored = read_standard(artifact)
    verify_source_blob(restored.tables[0], raw)
    with pytest.raises(DomainError):
        Standardizer(restored)
    raw.write_bytes(b'changed synthetic reference')
    with pytest.raises(DomainError):
        verify_source_blob(reference, raw)
    artifact.write_text('invalid')
    with pytest.raises(DomainError):
        read_standard(artifact)


def test_leap_day_policy_is_explicit_versioned_and_changes_identity(source):
    # Datas inteiramente sintéticas; nenhuma linha de pessoa é lida ou publicada.
    birth = date(2000, 1, 1) + timedelta(days=59)
    event = date(2026, 2, 28)
    with pytest.raises(DomainError, match='política explícita'):
        age_at_event(birth, event)
    assert age_at_event(birth, event, leap_day_policy='feb28') == 26
    assert age_at_event(birth, event, leap_day_policy='mar1') == 25
    ref = table(source, 'sexo', [ReferenceRow(code='0', label='fixture')])
    a = DomainStandard(standard_version='0.1.0-draft', tables=(ref,), leap_day_policy='feb28')
    b = DomainStandard(standard_version='0.1.0-draft', tables=(ref,), leap_day_policy='mar1')
    assert a.metadata()['domain_standard_sha256'] != b.metadata()['domain_standard_sha256']
    assert Standardizer(a, study=True).age_at_event(birth, event) == 26
    assert Standardizer(b, study=True).age_at_event(birth, event) == 25
