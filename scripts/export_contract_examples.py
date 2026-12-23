"""Gera exemplos sintéticos e confere drift; não consulta fonte ou instância OpenMetadata."""

import argparse
import importlib.util
import json
from collections.abc import Sequence
from pathlib import Path

from datasus_gateway_core.contracts import SilverColumnSpec, SilverTableSpec, contract_fingerprint, render_odcs_json
from datasus_gateway_core.glossary import GlossarySpec, render_glossary_csv
from datasus_gateway_core.storage import sha256_bytes

ROOT = Path(__file__).resolve().parents[1]


def example_specs() -> tuple[SilverTableSpec, GlossarySpec]:
    """Carrega apenas a fonte declarativa pública e local deste exemplo."""
    module_spec = importlib.util.spec_from_file_location('contract_examples_v1', ROOT / 'examples/contracts_v1.py')
    if module_spec is None or module_spec.loader is None:
        raise ValueError('Fonte declarativa do exemplo ausente.')
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module.SILVER, module.GLOSSARY


def rendered_artifacts() -> dict[str, str]:
    """Produz os artefatos somente da única fonte Pydantic sintética."""
    silver, glossary = example_specs()
    odcs, csv_text = render_odcs_json(silver), render_glossary_csv(glossary)
    metadata = {
        'example': 'synthetic_H_not_normative',
        'odcs_version': 'v3.1.0',
        'openmetadata_source': '2.1.0-release@b12eb200c9377e5a340b51dac4a68c82c7fb8d46',
        'source': 'examples/contracts_v1.py',
        'source_sha256': sha256_bytes((ROOT / 'examples/contracts_v1.py').read_bytes()),
        'silver_fingerprint': contract_fingerprint(silver),
        'glossary_version': glossary.version,
        'glossary_declared_metadata': glossary.model_dump(mode='json', serialize_as_any=True),
        'odcs_sha256': sha256_bytes(odcs.encode()),
        'glossary_csv_sha256': sha256_bytes(csv_text.encode()),
        'native_import': 'not_executed',
        'operational_rules': 'not_executed',
    }
    values = {
        'silver.odcs.json': odcs,
        'glossary.csv': csv_text,
        'metadata.json': json.dumps(metadata, ensure_ascii=False, sort_keys=True, indent=2) + '\n',
    }
    for name, model in [
        ('silver-table.schema.json', SilverTableSpec),
        ('silver-column.schema.json', SilverColumnSpec),
        ('glossary.schema.json', GlossarySpec),
    ]:
        values[name] = json.dumps(model.model_json_schema(), ensure_ascii=False, sort_keys=True, indent=2) + '\n'
    return values


def main(argv: Sequence[str] | None = None) -> int:
    """Escreve ou confere os seis arquivos gerados, sem alterar históricos."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    target = ROOT / 'docs/contracts/v1'
    try:
        artifacts = rendered_artifacts()
        if args.check:
            if any(
                not (target / name).is_file() or (target / name).read_bytes() != text.encode()
                for name, text in artifacts.items()
            ):
                print('Exemplos de contrato divergem da fonte declarativa.')
                return 1
        else:
            target.mkdir(parents=True, exist_ok=True)
            for name, text in artifacts.items():
                (target / name).write_text(text, encoding='utf-8')
    except (OSError, ValueError):
        print('Não foi possível gerar/conferir os exemplos de contrato.')
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
