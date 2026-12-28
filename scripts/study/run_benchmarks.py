"""Orquestra subprocessos isolados; não baixa nem aceita microdados."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

TRIAL_TIMEOUT_SECONDS = 60


def attempt(command: list[str], env: dict[str, str], backend: str, damage: str) -> dict:
    """Uma tentativa isolada; tempo esgotado, saída com erro e resultado ilegível viram registro."""
    failed = {'backend': backend, 'damage': damage}
    try:
        process = subprocess.run(
            command, env=env, capture_output=True, text=True, timeout=TRIAL_TIMEOUT_SECONDS, check=False
        )
    except subprocess.TimeoutExpired:
        return {**failed, 'process_exit': None, 'error': f'tempo esgotado: {TRIAL_TIMEOUT_SECONDS} s'}
    failed['process_exit'] = process.returncode
    if process.returncode:
        return {**failed, 'error': 'falha anterior à medição; conferir ambiente e importações'}
    try:
        result = json.loads(process.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        result = None
    return result if isinstance(result, dict) else {**failed, 'error': 'resultado ilegível'}


def main() -> None:
    """Exige intérpretes explícitos e guarda todas as tentativas, inclusive falhas."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core-python', type=Path, required=True)
    parser.add_argument('--pysus-101-python', type=Path, required=True)
    parser.add_argument('--pysus-current-python', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rows', type=int, default=10000)
    args = parser.parse_args()
    script = Path(__file__).with_name('benchmark_readers.py')
    results = []
    interpreters = {
        'core': args.core_python,
        'pysus-101': args.pysus_101_python,
        'pysus-current': args.pysus_current_python,
    }
    with tempfile.TemporaryDirectory(prefix='audit12-cache-') as cache:
        env = dict(os.environ, PYSUS_CACHEPATH=cache)
        for backend, executable in interpreters.items():
            for damage in ('none', 'truncated', 'terminator', 'deleted'):
                for repeat in range(5 if damage == 'none' else 1):
                    command = [
                        str(executable.absolute()),
                        str(script),
                        '--backend',
                        backend,
                        '--rows',
                        str(args.rows),
                        '--damage',
                        damage,
                    ]
                    result = attempt(command, env, backend, damage)
                    result['repeat'] = repeat + 1
                    results.append(result)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2, ensure_ascii=False) + '\n')
    print(f'{len(results)} tentativas registradas em {args.output}')


if __name__ == '__main__':
    main()
