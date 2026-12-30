"""Exercita o leitor com um DBC oficial de cadastro de leitos do CNES (#34)."""

import json
from pathlib import Path

import pytest

from datasus_gateway_core import (
    SourceIntegrityError,
    declared_dbf_size,
    read_dbc,
    read_dbf_field_descriptors,
    sha256_file,
)

FIXTURE = Path(__file__).parent / 'fixtures' / 'LTRR2610.dbc'
METADATA = json.loads(FIXTURE.with_suffix('.json').read_text(encoding='utf-8'))
BED_FIELDS = frozenset(METADATA['totais_leitos'])


def test_real_dbc_fixture_matches_official_identity_and_layout():
    assert FIXTURE.stat().st_size == METADATA['bytes']
    assert sha256_file(FIXTURE) == METADATA['sha256']
    assert declared_dbf_size(FIXTURE) == METADATA['bytes_dbf_declarados']
    descriptors = read_dbf_field_descriptors(FIXTURE)
    assert len(descriptors) == METADATA['descritores']
    assert {(field, 'N', 4, 0) for field in BED_FIELDS} <= set(descriptors)


def test_real_dbc_reads_only_requested_fields_and_preserves_count_and_values():
    rows = list(read_dbc(FIXTURE, BED_FIELDS, max_dbf_bytes=METADATA['bytes_dbf_declarados']))
    assert len(rows) == METADATA['linhas']
    assert all(row.keys() == BED_FIELDS for row in rows)
    assert all(isinstance(value, bytes) for row in rows for value in row.values())
    totals = {field: sum(int(row[field].strip() or b'0') for row in rows) for field in BED_FIELDS}
    assert totals == METADATA['totais_leitos']


def test_real_dbc_fixture_has_only_legal_entities_and_cnpj_format():
    rows = read_dbc(FIXTURE, frozenset({'PF_PJ', 'CPF_CNPJ', 'CNPJ_MAN'}))
    non_legal_entities = 0
    invalid_identifiers = 0
    nonempty_identifiers = 0
    for row in rows:
        if row['PF_PJ'].strip() != b'3':
            non_legal_entities += 1
        for field in ('CPF_CNPJ', 'CNPJ_MAN'):
            value = row[field].strip()
            if not value or not value.strip(b'0'):
                continue
            nonempty_identifiers += 1
            if len(value) != 14 or not value.isdigit():
                invalid_identifiers += 1
    # Apenas contagens aparecem em eventual falha; o teste não expõe identificadores.
    assert non_legal_entities == 0
    assert invalid_identifiers == 0
    assert nonempty_identifiers == METADATA['verificacao']['cnpj_validos']


def test_real_dbc_rejects_too_small_expansion_limit_before_iteration():
    with pytest.raises(SourceIntegrityError, match='acima do teto'):
        read_dbc(FIXTURE, BED_FIELDS, max_dbf_bytes=METADATA['bytes_dbf_declarados'] - 1)


def test_real_dbc_rejects_corrupted_compressed_stream(tmp_path):
    damaged = tmp_path / 'truncated.dbc'
    damaged.write_bytes(FIXTURE.read_bytes()[:-12])
    with pytest.raises(SourceIntegrityError):
        list(read_dbc(damaged, BED_FIELDS))
