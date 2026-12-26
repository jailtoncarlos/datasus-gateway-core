"""Check v2 measurement contracts only with generated or explicitly invented inputs."""

import importlib
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[2] / 'scripts/study'
sys.path.insert(0, str(SCRIPTS))
benchmark = importlib.import_module('benchmark_readers_v2')
runner = importlib.import_module('run_benchmarks_v2')


def test_snapshot_counts_owned_files_without_following_symlinks(tmp_path):
    (tmp_path / 'one').write_bytes(b'123')
    (tmp_path / 'link').symlink_to(tmp_path / 'one')
    result = benchmark.snapshot(tmp_path)
    assert result['logical_bytes'] == 3
    assert result['files'] == 1
    assert result['symlinks_skipped'] == 1


def test_stage_records_clock_deltas_and_error_class_only(tmp_path, monkeypatch):
    walls, cpus = iter([10, 1010]), iter([20, 520])
    monkeypatch.setattr(benchmark.time, 'perf_counter_ns', lambda: next(walls))
    monkeypatch.setattr(benchmark.time, 'process_time_ns', lambda: next(cpus))
    stages = []
    with pytest.raises(ValueError):
        benchmark.stage(
            'invented_failure', lambda: (_ for _ in ()).throw(ValueError('not serialized')), tmp_path, stages
        )
    assert stages[0]['wall_seconds'] == 0.000001
    assert stages[0]['cpu_seconds'] == 0.0000005
    assert stages[0]['error'] == 'ValueError'
    assert 'not serialized' not in str(stages)


def test_sampler_observes_a_file_before_synchronized_deletion(tmp_path):
    path = tmp_path / 'invented'
    path.write_bytes(b'x' * 4096)
    sampler = benchmark.Sampler(tmp_path)
    sampler.start()  # Ready is set only after the file was sampled.
    path.unlink()
    measured = sampler.finish()
    assert measured['sampler_error'] is None
    assert measured['samples'] >= 1
    assert measured['peak_sampled_logical_bytes'] >= 4096
    assert not sampler.process.is_alive()


def test_core_generated_smoke_and_environment_restoration(monkeypatch):
    monkeypatch.setenv('PYSUS_CACHEPATH', 'synthetic-previous-setting')
    result = benchmark.run('core', 2)
    assert result['records'] == 2 and result['normalized_matches_expected']
    assert [s['name'] for s in result['stages']] == ['read_materialize', 'normalized_digest']
    assert result['temporary_peak_bytes'] is None and result['peak_is_lower_bound']
    assert result['peak_observed_logical_bytes'] >= result['input_bytes']
    assert result['sampler']['sampler_error'] is None
    assert result['error'] is None
    assert sum(s['cpu_seconds'] for s in result['stages']) <= result['cpu_seconds']
    import os

    assert os.environ['PYSUS_CACHEPATH'] == 'synthetic-previous-setting'


def test_runner_timeout_kills_monitor_group_and_removes_owned_directory(tmp_path):
    script = tmp_path / 'timeout.py'
    script.write_text(
        'import tempfile,time\nfrom pathlib import Path\n'
        + f'Path({str(tmp_path / "owned-location")!r}).write_text(tempfile.gettempdir())\n'
        + 'time.sleep(10)\n'
    )
    result = runner.attempt(Path(sys.executable), script, 'core', 2, 'none', 0.3)
    assert result['error'] == 'TrialTimeout'
    assert result['process_exit'] is None
    marker = tmp_path / 'owned-location'
    assert marker.exists()
    assert not Path(marker.read_text()).exists()


def test_runner_sanitizes_failed_and_invalid_results(tmp_path):
    script = tmp_path / 'failure.py'
    script.write_text('raise RuntimeError("invented private error should not escape")\n')
    result = runner.attempt(Path(sys.executable), script, 'core', 2, 'none', 5)
    assert result['error'] == 'TrialProcessError'
    assert 'private' not in str(result)
    script.write_text('print("invalid")\n')
    assert runner.attempt(Path(sys.executable), script, 'core', 2, 'none', 5)['error'] == 'InvalidTrialResult'


def test_invalid_instrument_options_are_refused():
    with pytest.raises(ValueError):
        benchmark.run('unknown', 2)
    with pytest.raises(ValueError):
        benchmark.run('core', 0)
    with pytest.raises(ValueError):
        benchmark.Sampler(Path('.'), 0)


@pytest.mark.parametrize('payload', [[], None, 'invented', 7, {}, {'protocol': 'wrong'}])
def test_runner_refuses_structurally_invalid_json_without_aborting(tmp_path, payload):
    script = tmp_path / 'result.py'
    script.write_text(f'print({json.dumps(payload)!r})\n')
    result = runner.attempt(Path(sys.executable), script, 'core', 2, 'none', 5)
    assert result == {'backend': 'core', 'damage': 'none', 'error': 'InvalidTrialResult', 'process_exit': 0}


def test_runner_keeps_later_attempts_after_invalid_result(tmp_path, monkeypatch):
    output = tmp_path / 'aggregate.json'
    monkeypatch.setattr(
        sys,
        'argv',
        [
            'runner',
            '--core-python',
            sys.executable,
            '--pysus-101-python',
            sys.executable,
            '--pysus-current-python',
            sys.executable,
            '--smoke',
            '--output',
            str(output),
        ],
    )
    calls = []

    def invented_attempt(executable, script, backend, rows, damage, timeout):
        calls.append(backend)
        if len(calls) == 1:
            return {'backend': backend, 'damage': damage, 'error': 'InvalidTrialResult', 'process_exit': 0}
        return {'protocol': 'synthetic-readers-v2', 'backend': backend, 'error': None}

    monkeypatch.setattr(runner, 'attempt', invented_attempt)
    runner.main()
    attempts = json.loads(output.read_text())['attempts']
    assert calls == ['core', 'pysus-101', 'pysus-current']
    assert len(attempts) == 3
    assert attempts[0]['error'] == 'InvalidTrialResult' and attempts[0]['process_exit'] == 0
    assert all(a['error'] is None for a in attempts[1:])
