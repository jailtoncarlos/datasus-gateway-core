"""CLI de geração/conferência; falhas nunca imprimem valores do arquivo de entrada."""

import argparse
import json
from collections.abc import Iterator, Mapping
from pathlib import Path

from pydantic import ValidationError

from datasus_gateway_core.dictionary import (
    ObservedColumn,
    SchemaConsistencyError,
    check_columns,
    check_dictionary,
    check_query_fields,
    observe_dbf_columns,
    render_bus_matrix,
    render_dictionary,
)
from datasus_gateway_core.errors import GatewayError
from datasus_gateway_core.profile import profile_rows
from datasus_gateway_core.schema import DatasetSpec, ObservedQueryField, QueryDatasetSpec
from datasus_gateway_core.storage import atomic_write, canonical


def _rows(path: Path) -> Iterator[Mapping[str, object]]:
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise SchemaConsistencyError('Entrada JSONL deve conter objetos tabulares.')
            yield row


def _spec(path: Path) -> DatasetSpec:
    raw = path.read_bytes()
    value = json.loads(raw)
    if isinstance(value, dict) and {'query_contract_version', 'key_scope'} & value.keys():
        if value.get('query_contract_version') != 'query-1.0' or value.get('key_scope') != 'query_context':
            raise SchemaConsistencyError('Discriminadores de consulta desconhecidos ou incompletos.')
        return QueryDatasetSpec.model_validate_json(raw)
    return DatasetSpec.model_validate_json(raw)


def main(argv: list[str] | None = None) -> int:
    """Gera artefatos ou confere schema/dicionário/cabeçalho com erro seguro."""
    parser = argparse.ArgumentParser(description='Contrato comum de schema e perfil agregado.')
    parser.add_argument('command', choices=['generate', 'check', 'profile', 'matrix', 'json-schema'])
    parser.add_argument('--schema', type=Path, action='append', default=[])
    parser.add_argument('--source-ref', default=None)
    parser.add_argument('--dictionary', type=Path)
    parser.add_argument('--columns', type=Path)
    parser.add_argument('--query-fields', type=Path)
    parser.add_argument('--dbf', type=Path)
    parser.add_argument('--rows', type=Path)
    parser.add_argument('--cut', action='append', default=[])
    parser.add_argument('--max-rows', type=int, default=1_000_000)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    if args.command != 'check' and args.output is None:
        parser.error('--output é obrigatório para geração.')
    if args.command != 'json-schema' and not args.schema:
        parser.error('--schema é obrigatório.')
    if args.command not in {'matrix', 'json-schema'} and len(args.schema) != 1:
        parser.error('Informe exatamente um schema para esta operação.')
    try:
        specs = [_spec(path) for path in args.schema]
        if args.command == 'json-schema':
            kinds = {isinstance(spec, QueryDatasetSpec) for spec in specs}
            if len(kinds) > 1:
                raise SchemaConsistencyError('JSON Schema exige uma única classe de contrato.')
            model = QueryDatasetSpec if kinds == {True} else DatasetSpec
            result = canonical(model.model_json_schema(by_alias=True))
        elif args.command == 'matrix':
            result = render_bus_matrix(specs).encode()
        else:
            spec = specs[0]
            reference = args.source_ref or args.schema[0].name
            if args.command == 'generate':
                result = render_dictionary(spec, reference).encode()
            elif args.command == 'profile':
                if args.rows is None:
                    parser.error('--rows JSONL é obrigatório para perfil.')
                profile = profile_rows(spec, _rows(args.rows), cuts=args.cut, max_rows=args.max_rows)
                result = canonical(profile.model_dump(mode='json'))
            else:
                if args.dictionary is None:
                    parser.error('Conferência exige --dictionary.')
                check_dictionary(spec, args.dictionary.read_text(), reference)
                if isinstance(spec, QueryDatasetSpec):
                    if args.query_fields is None or args.columns is not None or args.dbf is not None:
                        raise SchemaConsistencyError('Consulta exige somente --query-fields como observação.')
                    fields = tuple(
                        ObservedQueryField.model_validate(item) for item in json.loads(args.query_fields.read_bytes())
                    )
                    check_query_fields(spec, fields)
                    print('Consulta e dicionário conferidos pelos eixos e chaves observados.')
                    return 0
                if args.query_fields is not None or (args.columns is None) == (args.dbf is None):
                    parser.error('Conferência física exige exatamente um de --columns/--dbf.')
                observed = (
                    observe_dbf_columns(args.dbf)
                    if args.dbf
                    else tuple(ObservedColumn.model_validate(item) for item in json.loads(args.columns.read_bytes()))
                )
                check_columns(spec, observed)
                print('Schema, dicionário e descritores observados conferidos.')
                return 0
        atomic_write(args.output, result)
        print('Artefato gerado sem valores de linhas no relatório.')
        return 0
    except (GatewayError, ValidationError, OSError, ValueError, TypeError, KeyError):
        print('Conferência ou geração falhou; nenhum valor de linha é exibido. Verifique os metadados localmente.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
