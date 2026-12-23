"""Stage instrumentation on generated DBF only; v2 materializes Core rows explicitly."""

import argparse
import hashlib
import importlib.metadata
import json
import multiprocessing
import os
import platform
import resource
import tempfile
import time
from pathlib import Path

from benchmark_readers import FIELDS, digest_rows, fixture_bytes


def snapshot(root: Path) -> dict:
    """Measure regular files under the owned root without following symlinks."""
    logical, allocated, files, skipped = 0, 0, 0, 0
    for path in root.rglob('*'):
        try:
            if path.is_symlink():
                skipped += 1
            elif path.is_file():
                stat = path.stat()
                logical += stat.st_size
                allocated += stat.st_blocks * 512
                files += 1
        except FileNotFoundError:
            continue  # A file may disappear between directory enumeration and stat.
    return {'logical_bytes': logical, 'allocated_bytes': allocated, 'files': files, 'symlinks_skipped': skipped}


def watch(root: Path, interval: float, stop: object, ready: object, output: object) -> None:
    """Sample in a separate process; observations are lower bounds, never exact peaks."""
    peak, allocated, count, skipped = 0, 0, 0, 0
    try:
        while True:
            measured = snapshot(root)
            peak = max(peak, measured['logical_bytes'])
            allocated = max(allocated, measured['allocated_bytes'])
            skipped += measured['symlinks_skipped']
            count += 1
            ready.set()
            if stop.wait(interval):
                break
        output.put(
            {
                'peak_sampled_logical_bytes': peak,
                'peak_sampled_allocated_bytes': allocated,
                'samples': count,
                'symlinks_skipped': skipped,
                'sampler_error': None,
            }
        )
    except Exception as exc:
        ready.set()
        output.put({'sampler_error': type(exc).__name__})


class Sampler:
    """Own and reliably stop a short-lived monitoring process."""

    def __init__(self, root: Path, interval: float = 0.002) -> None:
        """Prepare synchronization without starting measurement."""
        if interval <= 0:
            raise ValueError('sampling interval must be positive')
        context = multiprocessing.get_context('spawn')
        self.stop = context.Event()
        self.ready = context.Event()
        self.output = context.Queue()
        self.process = context.Process(target=watch, args=(root, interval, self.stop, self.ready, self.output))

    def start(self) -> None:
        """Wait until the first observation, outside the pipeline measurement."""
        self.process.start()
        if not self.ready.wait(15):
            self.finish()
            raise RuntimeError('sampler startup timeout')

    def finish(self) -> dict:
        """Stop and join even after a pipeline failure; discard no recorded error."""
        self.stop.set()
        self.process.join(15)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join()
            result = {'sampler_error': 'SamplerTimeout'}
        elif self.process.exitcode:
            result = {'sampler_error': 'SamplerProcessError'}
        else:
            try:
                result = self.output.get(timeout=2)
            except Exception:
                result = {'sampler_error': 'SamplerResultMissing'}
        self.output.close()
        self.output.join_thread()
        return result


def stage(name: str, function: object, root: Path, measurements: list) -> object:
    """Record pipeline-process CPU (including native threads), wall and endpoint bytes."""
    before = snapshot(root)
    usage = resource.getrusage(resource.RUSAGE_SELF)
    cpu, wall = time.process_time_ns(), time.perf_counter_ns()
    error = None
    try:
        return function()
    except Exception as exc:
        error = type(exc).__name__
        raise
    finally:
        elapsed, used = time.perf_counter_ns() - wall, time.process_time_ns() - cpu
        after_usage = resource.getrusage(resource.RUSAGE_SELF)
        measurements.append(
            {
                'name': name,
                'wall_seconds': elapsed / 1e9,
                'cpu_seconds': used / 1e9,
                'user_seconds': after_usage.ru_utime - usage.ru_utime,
                'system_seconds': after_usage.ru_stime - usage.ru_stime,
                'storage_before': before,
                'storage_after': snapshot(root),
                'error': error,
            }
        )


def _run_owned(backend: str, count: int, damage: str, interval: float, root: Path) -> dict:
    """Execute v2 separately from historic v1; inputs cannot reference external data."""
    if backend == 'core':
        from datasus_gateway_core.dbc import read_dbf

        package = 'datasus-gateway-core'
    elif backend == 'pysus-current':
        from pysus.data.dbf_reader import read_dbf_fast

        package = 'pysus'
    elif backend == 'pysus-101':
        from pysus.data.local import ParquetSet

        package = 'pysus'
    else:
        raise ValueError('unknown backend')
    if damage not in ('none', 'truncated', 'terminator', 'deleted'):
        raise ValueError('unknown damage')
    raw = fixture_bytes(count, deleted=damage == 'deleted')
    if damage == 'truncated':
        raw = raw[:-8]
    elif damage == 'terminator':
        raw = raw[:128] + b'\x00' + raw[129:]
    expected = digest_rows(
        dict(zip(FIELDS, (b'0000123', b'a\xe7\xe3o', b''), strict=True)) for _ in range(count - (damage == 'deleted'))
    )[0]
    stages, error = [], None
    digest, records, types = None, None, None
    path = root / 'synthetic.dbf'
    path.write_bytes(raw)
    sampler = Sampler(root, interval)
    sampler.start()
    cpu, wall = time.process_time_ns(), time.perf_counter_ns()
    try:
        if backend == 'core':
            rows = stage('read_materialize', lambda: list(read_dbf(path, frozenset(FIELDS))), root, stages)
        elif backend == 'pysus-current':
            frame = stage('read_dataframe', lambda: read_dbf_fast(path), root, stages)
            rows = stage('dataframe_to_records', lambda: frame.to_dict('records'), root, stages)
        else:
            parquet = stage('dbf_to_parquet_constructor', lambda: ParquetSet(str(path)), root, stages)
            frame = stage('parquet_to_dataframe_and_type_parse', parquet.to_dataframe, root, stages)
            rows = stage('dataframe_to_records', lambda: frame.to_dict('records'), root, stages)
        digest, records, types = stage('normalized_digest', lambda: digest_rows(rows), root, stages)
    except Exception as exc:
        error = type(exc).__name__
    finally:
        elapsed, used = time.perf_counter_ns() - wall, time.process_time_ns() - cpu
        observed = sampler.finish()
    final = snapshot(root)
    endpoint_peak = max(
        [len(raw), final['logical_bytes']]
        + [s[k]['logical_bytes'] for s in stages for k in ('storage_before', 'storage_after')]
    )
    sampled_peak = observed.get('peak_sampled_logical_bytes')
    peak = None if sampled_peak is None else max(endpoint_peak, sampled_peak)
    return {
        'protocol': 'synthetic-readers-v2',
        'backend': backend,
        'version': importlib.metadata.version(package),
        'python': platform.python_version(),
        'rows_declared': count,
        'damage': damage,
        'fixture_sha256': hashlib.sha256(raw).hexdigest(),
        'input_bytes': len(raw),
        'wall_seconds': elapsed / 1e9,
        'cpu_seconds': used / 1e9,
        'stages': stages,
        'error': error,
        'output_sha256': digest,
        'records': records,
        'types': types,
        'normalized_matches_expected': digest == expected,
        'process_peak_rss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        'temporary_peak_bytes': None,
        'peak_is_lower_bound': True,
        'peak_observed_logical_bytes': peak,
        'peak_observed_additional_bytes': None if peak is None else max(0, peak - len(raw)),
        'retained_bytes_at_end': final['logical_bytes'],
        'sampler': observed,
        'sampling_interval_seconds': interval,
        'transferred_bytes': 0,
        'network_connections': 0,
        'core_rows_materialized': backend == 'core',
    }


def run(backend: str, count: int, damage: str = 'none', interval: float = 0.002) -> dict:
    """Own all temporary/cache paths before backend imports; restore caller configuration."""
    keys = ('TMPDIR', 'TMP', 'TEMP', 'PYSUS_CACHEPATH')
    previous = {key: os.environ.get(key) for key in keys}
    previous_temp = tempfile.tempdir
    with tempfile.TemporaryDirectory(prefix='audit12-v2-') as temporary:
        root = Path(temporary)
        try:
            for key in keys:
                os.environ[key] = str(root)
            tempfile.tempdir = str(root)
            return _run_owned(backend, count, damage, interval, root)
        finally:
            tempfile.tempdir = previous_temp
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def main() -> None:
    """Emit sanitized aggregate measurements only."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', choices=('core', 'pysus-current', 'pysus-101'), required=True)
    parser.add_argument('--rows', type=int, default=10000)
    parser.add_argument('--damage', choices=('none', 'truncated', 'terminator', 'deleted'), default='none')
    options = parser.parse_args()
    print(json.dumps(run(options.backend, options.rows, options.damage), sort_keys=True))


if __name__ == '__main__':
    main()
