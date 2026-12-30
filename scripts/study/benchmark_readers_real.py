"""Compare projeções de DBCs públicos fixados, emitindo somente estatísticas (#35)."""

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import resource
import struct
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal
from functools import partial
from pathlib import Path

type Fields = tuple[tuple[str, str], ...]
CASES: dict[str, Fields] = {
    'DORR2023.dbc': (('CODMUNRES', 'C'), ('SEXO', 'C'), ('CAUSABAS', 'C')),
    'DNRR2022.dbc': (('CODMUNRES', 'C'), ('SEXO', 'C'), ('GESTACAO', 'C')),
    'PAPR2607a.dbc': (('PA_UFMUN', 'C'), ('PA_PROC_ID', 'C'), ('PA_QTDAPR', 'N')),
    'PAPR2607b.dbc': (('PA_UFMUN', 'C'), ('PA_PROC_ID', 'C'), ('PA_QTDAPR', 'N')),
    'AQPR2607.dbc': (('AP_CMP', 'C'), ('AP_PRIPAL', 'C'), ('AQ_ESTADI', 'C')),
    'RDPR0801.dbc': (('MUNIC_RES', 'C'), ('PROC_REA', 'C'), ('DIAS_PERM', 'N')),
    'STPR0801.dbc': (('CODUFMUN', 'C'), ('TP_UNID', 'C'), ('VINC_SUS', 'C')),
    'STRR2610.dbc': (('CODUFMUN', 'C'), ('TP_UNID', 'C'), ('VINC_SUS', 'C')),
    'LTRR2610.dbc': (('TP_LEITO', 'C'), ('CODLEITO', 'C'), ('QT_EXIST', 'N')),
}
EXPECTED_SHA256 = {
    'AQPR2607.dbc': '1c456f9e73d60e66818db4ce3862ba1345e91889096b29765cb680421163f5d4',
    'DNRR2022.dbc': '55edaa6508cb58cc35e8ce7a74d5950198d91dd3c5c4c64d9e0c8199667601db',
    'DORR2023.dbc': '15b5203507161b7c35f9c69a52c955bdac133629549099b85a88e03a9a45baf0',
    'LTRR2610.dbc': '0b46aa4bbcef886dca7c4cbf22bb4dc7806e8ce3acbeb9546d41c284ab631d28',
    'PAPR2607a.dbc': '5267a881aa56dc4992b25de80fd6b76a2b1d77ff44aca301525936a0dc1269dd',
    'PAPR2607b.dbc': '884acd9d2704f831a3448d270fe870489ef0303f063e3796f8664f69b1900cef',
    'RDPR0801.dbc': 'be9aec235d3ffd2481cb482a832dd3fa71e8b156352f95fdcc64e9b5574cf825',
    'STPR0801.dbc': 'd59c93983e99c7528287d6e51d09482a02c5a99252de49b243a3381bb0e378c3',
    'STRR2610.dbc': '2572226a43a79368585f58ea0e6a1ff51d9231a9c424b5b1a5046b94d1136aac',
}
MAX_DBF_BYTES = 2500 * 1024**2


def file_sha(path: Path) -> str:
    """Calcula o hash físico sem expor ou reter o conteúdo."""
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def timed[T](function: Callable[[], T]) -> tuple[T, dict[str, float]]:
    """Mede wall time e CPU do processo, fora das importações."""
    start, cpu = time.perf_counter(), time.process_time()
    result = function()
    return result, {'wall_seconds': time.perf_counter() - start, 'cpu_seconds': time.process_time() - cpu}


def normalize(value: object, kind: str) -> str | None:
    """Normalização explícita de códigos e números para comparação, não para Bronze."""
    if value is None or type(value).__name__ in {'NAType', 'NaTType'} or isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, bytes):
        value = value.decode('latin-1')
    text = str(value).strip(' \x00')
    if kind == 'N':
        if not text:
            return None
        numeric = Decimal(text)
        if not numeric.is_finite():
            return None
        return format(numeric.normalize(), 'f') if numeric else '0'
    return text


def digest_rows(rows: Iterable[Sequence[object]], fields: Fields) -> dict[str, object]:
    """Hash de sequência e multiconjunto, contagens e tipos; não emite valores individuais."""
    ordered = hashlib.sha256()
    frequency: Counter[bytes] = Counter()
    types: list[set[str]] = [set() for _ in fields]
    nulls = [0 for _ in fields]
    leading_zero = [0 for _ in fields]
    count = 0
    for row in rows:
        count += 1
        normalized = []
        for index, (value, (_, kind)) in enumerate(zip(row, fields, strict=True)):
            types[index].add(type(value).__name__)
            result = normalize(value, kind)
            nulls[index] += int(result is None)
            leading_zero[index] += int(
                kind == 'C' and isinstance(result, str) and len(result) > 1 and result.startswith('0')
            )
            normalized.append(result)
        encoded = json.dumps(normalized, ensure_ascii=True, separators=(',', ':')).encode()
        ordered.update(encoded + b'\n')
        frequency[encoded] += 1
    unordered = hashlib.sha256()
    for key, occurrences in sorted(frequency.items()):
        unordered.update(len(key).to_bytes(8, 'big') + key + occurrences.to_bytes(8, 'big'))
    return {
        'rows': count,
        'order_sha256': ordered.hexdigest(),
        'multiset_sha256': unordered.hexdigest(),
        'types': {name: sorted(types[i]) for i, (name, _) in enumerate(fields)},
        'null_counts': {name: nulls[i] for i, (name, _) in enumerate(fields)},
        'leading_zero_counts': {name: leading_zero[i] for i, (name, _) in enumerate(fields)},
    }


def execute(backend: str, path: Path, fields: Fields, damage: str, work_dir: Path | None = None) -> dict[str, object]:
    """Mede expansão e pipeline de leitura. As áreas temporárias são exclusivas."""
    output: dict[str, object] = {
        'backend': backend,
        'name': path.name,
        'damage': damage,
        'fields': [name for name, _ in fields],
        'original_bytes': path.stat().st_size,
        'original_sha256': file_sha(path),
        'error': None,
    }
    if output['original_sha256'] != EXPECTED_SHA256[path.name]:
        output.update(error='OriginalHashMismatch', failed_stage='preflight')
        return output
    with path.open('rb') as stream:
        header = stream.read(32)
    count, header_size, record_size = struct.unpack_from('<IHH', header, 4)
    declared = header_size + count * record_size
    output.update(declared_rows=count, declared_dbf_bytes=declared)
    if declared > MAX_DBF_BYTES or header_size < 33 or record_size < 1:
        output.update(error='DeclaredSizeLimit', failed_stage='preflight')
        return output
    with tempfile.TemporaryDirectory(prefix='audit35-', dir=work_dir or path.parent) as tmp:
        root = Path(tmp)
        os.environ['PYSUS_CACHEPATH'] = str(root / 'cache')
        dbf = root / 'input.dbf'
        stage = 'imports'
        expanded_bytes = 0
        try:
            if backend == 'core':
                import datasus_dbc

                from datasus_gateway_core.dbc import read_dbf

                expand = partial(datasus_dbc.decompress, str(path), str(dbf))
            else:
                from pyreaddbc import dbc2dbf

                expand = partial(dbc2dbf, str(path), str(dbf))
                if backend == 'pysus-current':
                    from pysus.data.dbf_reader import read_dbf_fast
                else:
                    from pysus.data.local import ParquetSet
            output['version'] = importlib.metadata.version('datasus-gateway-core' if backend == 'core' else 'pysus')
            stage = 'decompress'
            _, output['decompress'] = timed(expand)
            expanded_bytes = dbf.stat().st_size
            output['dbf_bytes'] = expanded_bytes
            output['dbf_sha256'] = file_sha(dbf)
            output['declared_size_matches'] = declared <= expanded_bytes <= declared + 1
            if not output['declared_size_matches']:
                raise ValueError('Tamanho expandido divergente.')
            if damage == 'truncated':
                with dbf.open('r+b') as handle:
                    handle.truncate(expanded_bytes - 8)
            names = [name for name, _ in fields]

            def pipeline() -> dict[str, object]:
                if backend == 'core':
                    rows = (tuple(row[name] for name in names) for row in read_dbf(dbf, frozenset(names)))
                elif backend == 'pysus-current':
                    frame = read_dbf_fast(dbf, columns=names)
                    rows = frame[names].itertuples(index=False, name=None)
                else:
                    frame = ParquetSet(str(dbf)).to_dataframe()
                    rows = frame[names].itertuples(index=False, name=None)
                return digest_rows(rows, fields)

            stage = 'read_projection_digest'
            output['result'], output['read_projection_digest'] = timed(pipeline)
        except Exception as exc:
            # Mensagens de bibliotecas externas podem conter valores individuais.
            output.update(error=type(exc).__name__, failed_stage=stage)
        output['process_peak_rss_kib'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        retained = sum(item.stat().st_size for item in root.rglob('*') if item.is_file())
        output['temp_endpoint_bytes'] = retained
        output['temp_peak_lower_bound_bytes'] = max(expanded_bytes, retained)
    return output


def main() -> None:
    """Aceita somente os nomes de amostras declarados no protocolo #35."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', choices=('core', 'pysus-current', 'pysus-101'), required=True)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--file', choices=tuple(CASES), required=True)
    parser.add_argument('--damage', choices=('none', 'truncated'), default='none')
    parser.add_argument('--work-dir', type=Path)
    args = parser.parse_args()
    result = execute(args.backend, args.data_dir / args.file, CASES[args.file], args.damage, args.work_dir)
    print(json.dumps(result, sort_keys=True), flush=True)


if __name__ == '__main__':
    main()
