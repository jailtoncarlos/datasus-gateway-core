"""Run generated v2 trials in independent processes; never read external datasets."""

import argparse
import hashlib
import json
import os
import signal
import subprocess
import tempfile
from pathlib import Path


def attempt(executable: Path, script: Path, backend: str, rows: int, damage: str, timeout: float) -> dict:
    """Keep failures without logging arbitrary stdout, stderr or exception messages."""
    command = [str(executable.absolute()), str(script), '--backend', backend, '--rows', str(rows), '--damage', damage]
    with tempfile.TemporaryDirectory(prefix='audit12-v2-trial-') as owned:
        environment = dict(os.environ, TMPDIR=owned, TMP=owned, TEMP=owned, PYSUS_CACHEPATH=owned)
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=environment, start_new_session=True
        ) as process:
            try:
                stdout, _ = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                return {'backend': backend, 'damage': damage, 'error': 'TrialTimeout', 'process_exit': None}
    if process.returncode:
        return {'backend': backend, 'damage': damage, 'error': 'TrialProcessError', 'process_exit': process.returncode}
    try:
        result = json.loads(stdout.strip().splitlines()[-1])
        if not isinstance(result, dict) or result.get('protocol') != 'synthetic-readers-v2':
            raise ValueError('unexpected protocol')
        return result
    except (ValueError, IndexError, KeyError):
        return {'backend': backend, 'damage': damage, 'error': 'InvalidTrialResult', 'process_exit': 0}


def main() -> None:
    """Run three selected interpreters; the output path accepts measurements, never input data."""
    parser = argparse.ArgumentParser(description=__doc__)
    for backend in ('core', 'pysus-101', 'pysus-current'):
        parser.add_argument('--' + backend + '-python', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rows', type=int, default=10000)
    parser.add_argument('--repeats', type=int, default=5)
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    if args.rows < 1 or args.repeats < 1:
        parser.error('rows and repeats must be positive')
    script = Path(__file__).with_name('benchmark_readers_v2.py')
    results = []
    for backend in ('core', 'pysus-101', 'pysus-current'):
        executable = getattr(args, backend.replace('-', '_') + '_python')
        for damage in ('none',) if args.smoke else ('none', 'truncated', 'terminator', 'deleted'):
            for repeat in range(1 if args.smoke or damage != 'none' else args.repeats):
                result = attempt(executable, script, backend, args.rows, damage, 60)
                result['repeat'] = repeat + 1
                results.append(result)
    document = {
        'protocol': 'synthetic-readers-v2',
        'instrument_sha256': hashlib.sha256(script.read_bytes()).hexdigest(),
        'limitations': [
            'materialized pipelines differ from v1',
            'sampled disk is a lower bound',
            'RSS includes imports',
            'no real acquisition or backend ranking',
        ],
        'attempts': results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, indent=2, sort_keys=True) + '\n')
    print(f'{len(results)} synthetic trials recorded')


if __name__ == '__main__':
    main()
