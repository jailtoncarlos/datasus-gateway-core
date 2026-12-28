"""CLI real e artefatos conferidos pela mesma API pública."""

import json
from pathlib import Path

import pytest
from conftest import write_dbf
from test_dictionary import make_spec

from datasus_gateway_core import dictionary_cli
from datasus_gateway_core.dictionary import SchemaConsistencyError, render_bus_matrix
from datasus_gateway_core.profile import profile_rows


@pytest.fixture
def inputs(tmp_path):
    spec = make_spec()
    schema = tmp_path / 'schema.json'
    schema.write_text(spec.model_dump_json(by_alias=True))
    dbf = tmp_path / 'synthetic.dbf'
    write_dbf(dbf, [{'CODE': b'001', 'COUNT': b'12'}])
    return spec, schema, dbf


def test_cli_generate_and_check_real_fixture_header(inputs, tmp_path):
    _, schema, dbf = inputs
    dictionary = tmp_path / 'dictionary.md'
    assert dictionary_cli.main(['generate', '--schema', str(schema), '--output', str(dictionary)]) == 0
    args = ['check', '--schema', str(schema), '--dictionary', str(dictionary), '--dbf', str(dbf)]
    assert dictionary_cli.main(args) == 0
    dictionary.write_text(dictionary.read_text() + 'drift\n')
    assert dictionary_cli.main(args) == 1


def test_cli_json_schema_is_from_pydantic(tmp_path):
    from datasus_gateway_core.schema import DatasetSpec

    target = tmp_path / 'contract.json'
    assert dictionary_cli.main(['json-schema', '--output', str(target)]) == 0
    assert json.loads(target.read_bytes()) == DatasetSpec.model_json_schema(by_alias=True)


def test_cli_profile_writes_safe_aggregate_and_failed_profile_preserves_previous(inputs, tmp_path, capsys):
    _, schema, _ = inputs
    sample = tmp_path / 'rows.jsonl'
    marker = 'NEVER_EMIT_SYNTHETIC_VALUE'
    sample.write_text('\n'.join(json.dumps({'CODE': str(index), 'COUNT': marker}) for index in range(10)))
    target = tmp_path / 'profile.json'
    args = ['profile', '--schema', str(schema), '--rows', str(sample), '--output', str(target)]
    assert dictionary_cli.main(args) == 0
    original = target.read_bytes()
    assert marker not in original.decode()
    assert dictionary_cli.main(args + ['--max-rows', '1']) == 1
    assert target.read_bytes() == original
    assert marker not in capsys.readouterr().out


def test_cli_input_error_hides_untrusted_values(inputs, tmp_path, capsys):
    _, schema, _ = inputs
    marker = 'NEVER_EMIT_SYNTHETIC_VALUE'
    invalid = tmp_path / 'invalid.jsonl'
    invalid.write_text(json.dumps({'EXTRA': marker}))
    target = tmp_path / 'profile.json'
    assert (
        dictionary_cli.main(['profile', '--schema', str(schema), '--rows', str(invalid), '--output', str(target)]) == 1
    )
    assert not target.exists()
    assert marker not in capsys.readouterr().out


def test_matrix_rejects_profile_from_other_schema_and_uses_safe_fill_states():
    spec = make_spec()
    rows = [{'CODE': f'{index:03}', 'COUNT': '10'} for index in range(10)]
    profile = profile_rows(spec, rows)
    matrix = render_bus_matrix([spec], {spec.id: profile})
    assert 'perfil: completo' in matrix
    changed = spec.model_copy(update={'layout': 'other version'})
    with pytest.raises(SchemaConsistencyError, match='outra versão'):
        render_bus_matrix([changed], {changed.id: profile})


def test_versioned_example_artifacts_match_generator():
    import importlib.util

    root = Path(__file__).resolve().parents[1]
    definition = importlib.util.spec_from_file_location('uf_example', root / 'examples/uf_api.py')
    module = importlib.util.module_from_spec(definition)
    definition.loader.exec_module(module)
    spec = module.build_spec()
    from datasus_gateway_core.dictionary import check_dictionary
    from datasus_gateway_core.schema import DatasetSpec
    from datasus_gateway_core.storage import canonical

    check_dictionary(spec, (root / 'docs/examples/uf-api.md').read_text(), 'examples/uf_api.py')
    assert (root / 'examples/uf_api.schema.json').read_bytes() == canonical(spec.model_dump(mode='json', by_alias=True))
    assert (root / 'docs/dataset-spec.schema.json').read_bytes() == canonical(
        DatasetSpec.model_json_schema(by_alias=True)
    )
    assert (root / 'docs/examples/matriz.md').read_text() == render_bus_matrix([spec])
