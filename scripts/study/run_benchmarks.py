"""Orquestra subprocessos isolados; não baixa nem aceita microdados."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path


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
                    process = subprocess.run(command, env=env, capture_output=True, text=True, timeout=60, check=False)
                    if process.returncode:
                        result = {
                            'backend': backend,
                            'damage': damage,
                            'process_exit': process.returncode,
                            'error': 'falha anterior à medição; conferir ambiente e importações',
                        }
                    else:
                        result = json.loads(process.stdout.strip().splitlines()[-1])
                    result['repeat'] = repeat + 1
                    results.append(result)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2, ensure_ascii=False) + '\n')
    print(f'{len(results)} tentativas registradas em {args.output}')


if __name__ == '__main__':
    main()
