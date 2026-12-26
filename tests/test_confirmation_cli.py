"""O comando só registra confirmação; nunca grava Gold."""

import json

import pytest
from test_fallback import Remote

from datasus_gateway_core import confirm
from datasus_gateway_core.errors import SourceConnectionError


@pytest.mark.parametrize('same,expected', [(True, 0), (False, 1)])
def test_command_compares_official_and_returns_result(tmp_path, monkeypatch, same, expected, capsys):
    from test_fallback import NOW, part_of

    from datasus_gateway_core import AcquisitionSources, FileCache

    official, mirror = Remote('oficial'), Remote('espelho')
    sources = AcquisitionSources(official, mirror, mode='espelho')
    store = FileCache(tmp_path, sources, now=lambda: NOW)
    store.acquire_batch('batch.json', 'X*.dbc', part_of)
    if not same:
        official.files['X.dbc'] = b'different'
    monkeypatch.setattr(confirm, 'datasus_sources', lambda *a, **k: AcquisitionSources(official, None, mode='oficial'))
    assert (
        confirm.main(['--cache', str(tmp_path), '--manifest', 'batch.json', '--directory', '/x', '--max-bytes', '1024'])
        == expected
    )
    assert ('confirmado' if same else 'divergente') in capsys.readouterr().out
    record = json.loads((tmp_path / 'batch.json').read_text())[0]['source']
    assert record['origin'] == 'espelho'
    assert record['confirmed'] is same


def test_command_error_does_not_expose_arbitrary_exception(tmp_path, monkeypatch, capsys):
    (tmp_path / 'batch.json').write_text('[]')

    def fail(*a, **k):
        raise SourceConnectionError('arbitrary private diagnostic')

    monkeypatch.setattr(confirm, 'datasus_sources', fail)
    assert (
        confirm.main(['--cache', str(tmp_path), '--manifest', 'batch.json', '--directory', '/x', '--max-bytes', '10'])
        == 2
    )
    assert 'arbitrary private diagnostic' not in capsys.readouterr().out


def test_confirmation_manifest_cannot_escape_cache(tmp_path):
    with pytest.raises(SystemExit):
        confirm.main(['--cache', str(tmp_path), '--manifest', '../x', '--directory', '/x', '--max-bytes', '10'])
