"""Ensaio exclusivamente sintético; não recebe caminhos de dados externos."""

import argparse
import hashlib
import importlib.metadata
import json
import platform
import resource
import struct
import tempfile
import time
from pathlib import Path

FIELDS = ('CODMUNRES', 'LABEL', 'EMPTY')
WIDTHS = (7, 12, 2)


def fixture_bytes(count: int, *, deleted: bool = False) -> bytes:
    """Gera DBF dBASE III com códigos fictícios, acento e espaços significativos."""
    if count < 1:
        raise ValueError('count precisa ser positivo')
    header = bytearray(32)
    header[:4] = bytes((3, 126, 12, 23))
    struct.pack_into('<IHH', header, 4, count, 129, 22)
    fields = []
    for name, width in zip(FIELDS, WIDTHS, strict=True):
        descriptor = bytearray(32)
        descriptor[: len(name)] = name.encode('ascii')
        descriptor[11] = ord('C')
        descriptor[16] = width
        fields.append(bytes(descriptor))
    row = b' ' + b'0000123' + '  a\xe7\xe3o  '.encode('latin-1').ljust(12) + b'  '
    body = b'*' + row[1:] + row * (count - 1) if deleted else row * count
    return bytes(header) + b''.join(fields) + b'\r' + body + b'\x1a'


def digest_rows(rows: object) -> tuple[str, int, dict[str, str]]:
    """Compara representação tabular normalizada; os bytes crus não são equivalentes."""
    digest = hashlib.sha256()
    count = 0
    types = {}
    for row in rows:
        types = {name: type(row[name]).__name__ for name in FIELDS}
        values = [
            row[name].decode('latin-1').strip() if isinstance(row[name], bytes) else str(row[name]).strip()
            for name in FIELDS
        ]
        digest.update(json.dumps(values, ensure_ascii=True, separators=(',', ':')).encode() + b'\n')
        count += 1
    return digest.hexdigest(), count, types


def run(backend: str, count: int, damage: str = 'none') -> dict:
    """Executa uma repetição, sem incluir importações nem geração da fixture no cronômetro."""
    if backend == 'core':
        from datasus_gateway_core.dbc import read_dbf

        def read(path: Path) -> object:
            return read_dbf(path, frozenset(FIELDS))

        package = 'datasus-gateway-core'
    elif backend == 'pysus-current':
        from pysus.data.dbf_reader import read_dbf_fast

        def read(path: Path) -> object:
            return read_dbf_fast(path).to_dict('records')

        package = 'pysus'
    elif backend == 'pysus-101':
        from pysus.data.local import ParquetSet

        def read(path: Path) -> object:
            return ParquetSet(str(path)).to_dataframe().to_dict('records')

        package = 'pysus'
    else:
        raise ValueError(backend)
    raw = fixture_bytes(count, deleted=damage == 'deleted')
    if damage == 'truncated':
        raw = raw[:-8]
    elif damage == 'terminator':
        raw = raw[:128] + b'\x00' + raw[129:]
    expected = digest_rows(
        {name: value for name, value in zip(FIELDS, (b'0000123', b'a\xe7\xe3o', b''), strict=True)}
        for _ in range(count - (damage == 'deleted'))
    )[0]
    with tempfile.TemporaryDirectory(prefix='audit12-') as temporary:
        path = Path(temporary) / 'synthetic.dbf'
        path.write_bytes(raw)
        cpu = time.process_time()
        start = time.perf_counter()
        error = None
        digest, records, types = None, None, None
        try:
            digest, records, types = digest_rows(read(path))
        except Exception as exc:
            error = type(exc).__name__
        elapsed = time.perf_counter() - start
        used_cpu = time.process_time() - cpu
        retained = sum(p.stat().st_size for p in Path(temporary).rglob('*') if p.is_file())
    return {
        'backend': backend,
        'version': importlib.metadata.version(package),
        'python': platform.python_version(),
        'rows_declared': count,
        'damage': damage,
        'fixture_sha256': hashlib.sha256(raw).hexdigest(),
        'input_bytes': len(raw),
        'wall_seconds': elapsed,
        'cpu_seconds': used_cpu,
        'process_peak_rss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        'retained_bytes_at_end': retained,
        'transferred_bytes': 0,
        'network_connections': 0,
        'output_sha256': digest,
        'normalized_matches_expected': digest == expected,
        'records': records,
        'types': types,
        'error': error,
        'temporary_peak_bytes': None,
    }


def main() -> None:
    """Emite apenas estatísticas e hashes da fixture sintética."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', choices=('core', 'pysus-current', 'pysus-101'), required=True)
    parser.add_argument('--rows', type=int, default=10000)
    parser.add_argument('--damage', choices=('none', 'truncated', 'terminator', 'deleted'), default='none')
    options = parser.parse_args()
    print(json.dumps(run(options.backend, options.rows, options.damage), sort_keys=True))


if __name__ == '__main__':
    main()
