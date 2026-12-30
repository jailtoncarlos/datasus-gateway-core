"""Executa em série as 41 tentativas reais de #35 com ordem semeada."""

import argparse
import json
import os
import random
import subprocess
import tempfile
from pathlib import Path

BACKENDS = ('core', 'pysus-current', 'pysus-101')
PLAN = (
    ('DORR2023.dbc', 3, BACKENDS, 'none'),
    ('DNRR2022.dbc', 1, BACKENDS, 'none'),
    ('AQPR2607.dbc', 1, BACKENDS, 'none'),
    ('RDPR0801.dbc', 1, BACKENDS, 'none'),
    ('STPR0801.dbc', 1, BACKENDS, 'none'),
    ('STRR2610.dbc', 1, BACKENDS, 'none'),
    ('LTRR2610.dbc', 1, BACKENDS, 'none'),
    ('DORR2023.dbc', 1, BACKENDS, 'truncated'),
    ('PAPR2607b.dbc', 3, BACKENDS, 'none'),
    ('PAPR2607a.dbc', 1, ('core', 'pysus-current'), 'none'),
)


def main() -> None:
    """Usa os três intérpretes fixados e escreve somente resultados JSONL sanitizados."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core-python', required=True)
    parser.add_argument('--pysus-current-python', required=True)
    parser.add_argument('--pysus-101-python', required=True)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    interpreters = dict(
        zip(BACKENDS, (args.core_python, args.pysus_current_python, args.pysus_101_python), strict=True)
    )
    script = Path(__file__).with_name('benchmark_readers_real.py')
    seed = 35
    randomizer = random.Random(seed)
    plan = (('LTRR2610.dbc', 1, BACKENDS, 'none'),) if args.smoke else PLAN
    with args.output.open('x', encoding='utf-8') as output:
        for name, repeats, backends, damage in plan:
            for repetition in range(1, repeats + 1):
                order = list(backends)
                randomizer.shuffle(order)
                for backend in order:
                    trial = {'file': name, 'backend': backend, 'repeat': repetition, 'damage': damage, 'seed': seed}
                    command = [
                        interpreters[backend],
                        str(script),
                        '--backend',
                        backend,
                        '--data-dir',
                        str(args.data_dir),
                        '--file',
                        name,
                        '--damage',
                        damage,
                    ]
                    try:
                        with tempfile.TemporaryDirectory(prefix='audit35-trial-', dir=args.data_dir) as temporary:
                            process = subprocess.run(
                                [*command, '--work-dir', temporary],
                                capture_output=True,
                                text=True,
                                timeout=900,
                                env={**os.environ, 'PYTHONUNBUFFERED': '1'},
                                check=False,
                            )
                        lines = process.stdout.splitlines()
                        if process.returncode or not lines:
                            result = {**trial, 'error': 'TrialProcessFailed', 'returncode': process.returncode}
                        else:
                            result = {**trial, **json.loads(lines[-1])}
                    except subprocess.TimeoutExpired:
                        result = {**trial, 'error': 'TrialTimeout'}
                    except (OSError, ValueError) as exc:
                        result = {**trial, 'error': type(exc).__name__}
                    output.write(json.dumps(result, sort_keys=True) + '\n')
                    output.flush()


if __name__ == '__main__':
    main()
