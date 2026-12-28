"""Confere o instrumento de medição, sem substituir testes das bibliotecas."""

import importlib.util
from pathlib import Path

import pytest

MODULE = Path(__file__).parents[2] / 'scripts/study/benchmark_readers.py'
spec = importlib.util.spec_from_file_location('benchmark_readers', MODULE)
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def test_known_fixture_and_reference():
    raw = benchmark.fixture_bytes(2)
    assert len(raw) == 174
    assert raw[128:130] == b'\r '
    result = benchmark.run('core', 2)
    assert result['records'] == 2
    assert result['normalized_matches_expected']
    assert result['error'] is None
    assert result['network_connections'] == 0


def test_damage_and_deleted_rows():
    raw = benchmark.fixture_bytes(4)
    assert len(raw[:-8]) < 129 + 4 * 22
    assert benchmark.run('core', 4, 'truncated')['input_bytes'] == len(raw) - 8
    result = benchmark.run('core', 4, 'deleted')
    assert result['records'] == 3
    assert result['normalized_matches_expected']


def test_instrument_rejects_unknown_backend_and_invalid_size():
    with pytest.raises(ValueError):
        benchmark.fixture_bytes(0)
    with pytest.raises(ValueError):
        benchmark.run('unknown', 1)
