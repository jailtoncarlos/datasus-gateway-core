from datetime import UTC, datetime

import pytest

from datasus_gateway_core import Batch, Listing, RemoteValidators, SourceFile

SHA = 'a' * 64
NOW = datetime(2026, 12, 17, 2, 46, 34, 682371, tzinfo=UTC)


def test_round_trip_keeps_validators_and_timezone():
    source = SourceFile(
        'PAPR2607.dbc', 'ftp://h/d/PAPR2607.dbc', SHA, NOW, 157472099, RemoteValidators('20261119184909', 157472099)
    )
    data = source.to_json()
    assert data['downloaded_at'] == '2026-12-17 02:46:34.682371+00:00'
    assert SourceFile.from_json(data) == source


@pytest.mark.parametrize(
    'change',
    [
        {'sha256': 'A' * 64},
        {'byte_size': -1},
        {'filename': ''},
        {'downloaded_at': datetime(2026, 12, 17)},
    ],
)
def test_invalid_provenance_is_refused(change):
    fields = {
        'filename': 'x.dbc',
        'url': 'ftp://h/d/x.dbc',
        'sha256': SHA,
        'downloaded_at': NOW,
        'byte_size': 1,
        **change,
    }
    with pytest.raises(ValueError):
        SourceFile(**fields)


def test_naive_instant_in_json_is_refused():
    with pytest.raises(ValueError):
        SourceFile.from_json(
            {'filename': 'x', 'url': 'u', 'sha256': SHA, 'downloaded_at': '2026-12-17 02:46:34', 'byte_size': 1}
        )


def test_batch_is_complete_only_when_listing_and_parts_match():
    listing = Listing('ftp://h/d/', NOW, ('PAPR2605a.dbc', 'PAPR2605b.dbc'), 'PAPR2605*.dbc')
    a = SourceFile('PAPR2605a.dbc', 'u', SHA, NOW, 1)
    b = SourceFile('PAPR2605b.dbc', 'u', 'b' * 64, NOW, 1)
    assert Batch(listing, (a, b)).complete
    assert not Batch(listing, (a,)).complete
    with pytest.raises(ValueError):
        Listing('ftp://h/d/', datetime(2026, 12, 17), (), '*')
