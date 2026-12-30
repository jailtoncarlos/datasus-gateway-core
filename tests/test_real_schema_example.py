"""Regressão dos artefatos de esquema e perfil público da Task #38."""

import importlib.util
import json
from pathlib import Path

from datasus_gateway_core.dictionary import check_dictionary, schema_fingerprint, validate_spec
from datasus_gateway_core.profile import DatasetProfile
from datasus_gateway_core.storage import canonical

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / 'docs/studies/analysis/2026-12-30-schema-real'


def example():
    module_spec = importlib.util.spec_from_file_location('sia_pa_example', ROOT / 'examples/sia_pa.py')
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module.build_spec()


def test_real_sia_pa_schema_and_generated_dictionary():
    spec = example()
    validate_spec(spec)
    assert len(spec.columns) == 62
    assert spec.instrument == 'PA_DOCORIG'
    assert spec.candidate_key == ('PA_MVM', 'PA_AUTORIZ', 'PA_CMP', 'PA_PROC_ID', 'PA_DOCORIG')
    assert (ROOT / 'examples/sia_pa.schema.json').read_bytes() == canonical(spec.model_dump(mode='json', by_alias=True))
    check_dictionary(spec, (ROOT / 'docs/examples/sia-pa.md').read_text(), 'examples/sia_pa.py')


def test_public_profile_matches_schema_and_documented_original():
    spec = example()
    evidence = json.loads((STUDY / 'sia-pa-evidence.json').read_text())
    profile = DatasetProfile.model_validate_json((STUDY / 'sia-pa-profile.json').read_bytes())
    assert evidence['schema_sha256'] == schema_fingerprint(spec) == profile.schema_sha256
    assert evidence['sha256'] == '884acd9d2704f831a3448d270fe870489ef0303f063e3796f8664f69b1900cef'
    assert evidence['physical_columns_checked'] == 62
    assert set(profile.columns) == {column.source_name for column in spec.columns}
    assert profile.cuts == ('PA_DOCORIG',)
    assert not profile.complementary_suppression
    assert profile.rows == 168345
    assert profile.candidate_key_unique is False
    assert sum(group.rows for group in profile.groups) == profile.rows
    instrument = next(column for column in spec.columns if column.source_name == 'PA_DOCORIG')
    assert {group.declared_values[0] for group in profile.groups} == {
        *instrument.domain_values,
        '__ausente__',
        '__fora_dominio__',
    }


def test_matrix_covers_only_validated_specs_and_records_gaps():
    evidence = json.loads((STUDY / 'matrix-sources.json').read_text())
    rendered = (STUDY / 'matrix.md').read_text()
    ids = [item['id'] for repo in evidence['repositories'].values() for item in repo['datasets']]
    assert len(ids) == len(set(ids)) == evidence['dataset_count']
    assert set(ids) == {
        line.split('|')[1].strip()
        for line in rendered.splitlines()
        if line.startswith('| ') and not line.startswith('| Conjunto')
    }
    assert evidence['profiled'] == [example().id]
    assert len(evidence['repositories']) == 12
    assert evidence['repositories']['painel-oncologia-datasource']['gaps'][0]['dataset'] == 'POBR'
    assert 'core#61' in evidence['repositories']['painel-oncologia-datasource']['gaps'][0]['reason']
    assert evidence['gaps'] == sum(len(repo['gaps']) for repo in evidence['repositories'].values())
