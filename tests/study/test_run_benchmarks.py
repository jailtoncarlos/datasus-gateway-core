"""Confere que o executor v1 guarda toda tentativa, inclusive a que falha."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

MODULE = Path(__file__).parents[2] / 'scripts/study/run_benchmarks.py'
spec = importlib.util.spec_from_file_location('run_benchmarks', MODULE)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def interpreter(path, body):
    """Executável no lugar do intérprete do backend: ignora o script e só faz o que `body` manda."""
    path.write_text(f'#!{sys.executable}\n{body}\n')
    path.chmod(0o755)
    return str(path)


@pytest.mark.parametrize(
    ('body', 'process_exit', 'error'),
    [
        ('import time; time.sleep(60)', None, 'tempo esgotado'),
        ('raise SystemExit(3)', 3, 'falha anterior'),
        ('print("sem json")', 0, 'resultado ilegível'),
        ('pass', 0, 'resultado ilegível'),
    ],
    ids=['trava', 'sai com erro', 'saída sem JSON', 'sem saída'],
)
def test_tentativa_que_falha_e_registrada_e_a_rodada_continua(tmp_path, monkeypatch, body, process_exit, error):
    good = interpreter(tmp_path / 'good', 'print(\'{"error": null}\')')
    bad = interpreter(tmp_path / 'bad', body)
    output = tmp_path / 'out' / 'results.json'
    monkeypatch.setattr(runner, 'TRIAL_TIMEOUT_SECONDS', 0.5 if process_exit is None else 30)
    argv = ['run_benchmarks', '--core-python', good, '--pysus-101-python', bad, '--pysus-current-python', good]
    monkeypatch.setattr(sys, 'argv', [*argv, '--output', str(output)])
    runner.main()
    results = json.loads(output.read_text())
    failed = [r for r in results if r['error']]
    assert len(results) == 24 and len(failed) == 8
    assert {r['backend'] for r in failed} == {'pysus-101'}
    assert all(r['process_exit'] == process_exit and error in r['error'] for r in failed)
