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


def test_other_offsets_are_normalized_to_utc():
    from datetime import timedelta, timezone

    local = NOW.astimezone(timezone(timedelta(hours=-3)))
    source = SourceFile('PAPR2607.dbc', 'ftp://h/d/PAPR2607.dbc', SHA, local, 1)
    assert source.downloaded_at == NOW
    assert source.downloaded_at.utcoffset() == timedelta(0)
    assert source.to_json()['downloaded_at'] == '2026-12-17 02:46:34.682371+00:00'
    data = {**source.to_json(), 'downloaded_at': '2026-12-16 23:46:34.682371-03:00'}
    assert SourceFile.from_json(data).downloaded_at.tzinfo == UTC
    listing = Listing('ftp://h/d/', local, ('PAPR2607.dbc',), 'PAPR*.dbc')
    assert listing.observed_at.tzinfo == UTC


def official_source():
    return SourceFile(
        'x.dbc',
        'ftp://ftp.datasus.gov.br/d/x.dbc',
        SHA,
        NOW,
        1,
        RemoteValidators('20261217000000', 1),
        origin='oficial',
        official_url='ftp://ftp.datasus.gov.br/d/x.dbc',
        confirmed=True,
        confirmed_at=NOW,
        confirmation_reason='Obtido do oficial.',
    )


def test_official_confirmation_round_trip_and_gate():
    source = official_source()
    assert source.confirmed and source.confirmation_valid
    replay = SourceFile.from_json(source.to_json())
    assert replay == source
    Batch(Listing('ftp://ftp.datasus.gov.br/d/', NOW, ('x.dbc',), '*'), (replay,)).require_confirmed()


@pytest.mark.parametrize(
    'changes',
    [
        {'origin': None},
        {'origin': 'espelho'},
        {'official_url': None},
        {'official_url': 'file:///d/x.dbc'},
        {'official_url': 'ftp://ftp2.datasus.gov.br/d/x.dbc'},
        {'url': 'file:///d/x.dbc'},
        {'url': 'https://official.test/d/x.dbc'},
        {'confirmed_at': None},
        {'confirmation_reason': None},
        {'confirmation_reason': ' '},
        {'confirmed_at': '2026-12-16 00:00:00+00:00'},
        {'validators': {'modified': '20261217000000', 'size': 2}},
    ],
)
def test_incomplete_or_incoherent_confirmation_is_readable_but_not_gold(changes):
    from datasus_gateway_core import SourceIntegrityError

    source = SourceFile.from_json({**official_source().to_json(), **changes})
    assert not source.confirmed
    with pytest.raises(SourceIntegrityError):
        Batch(Listing('u', NOW, ('x.dbc',), '*'), (source,)).require_confirmed()


def test_gate_rechecks_evidence_instead_of_only_flag():
    from datasus_gateway_core import SourceIntegrityError

    source = SourceFile('x.dbc', 'file:///d/x.dbc', SHA, NOW, 1)
    object.__setattr__(source, 'confirmed', True)
    with pytest.raises(SourceIntegrityError):
        Batch(Listing('u', NOW, ('x.dbc',), '*'), (source,)).require_confirmed()


@pytest.mark.parametrize(
    'changes',
    [
        {'confirmation_basis': None},
        {
            'confirmation_basis': {
                'official_url': 'ftp://ftp2.datasus.gov.br/x.dbc',
                'sha256': SHA,
                'byte_size': 1,
                'modified': '20261217000000',
            }
        },
        {
            'confirmation_basis': {
                'official_url': 'ftp://ftp.datasus.gov.br/d/x.dbc',
                'sha256': 'b' * 64,
                'byte_size': 1,
                'modified': '20261217000000',
            }
        },
        {
            'confirmation_basis': {
                'official_url': 'ftp://ftp.datasus.gov.br/d/x.dbc',
                'sha256': SHA,
                'byte_size': 2,
                'modified': '20261217000000',
            }
        },
        {
            'confirmation_basis': {
                'official_url': 'ftp://ftp.datasus.gov.br/d/x.dbc',
                'sha256': SHA,
                'byte_size': 1,
                'modified': '20261216000000',
            }
        },
        {'validators': None},
        {'url': 'file:///d/x.dbc'},
    ],
)
def test_mirror_requires_linked_official_identity(changes):
    from datasus_gateway_core import ConfirmationBasis

    data = official_source().to_json()
    data.update(
        origin='espelho',
        url='https://mirror.test/d/x.dbc',
        confirmation_basis=vars(ConfirmationBasis.from_source(official_source())),
    )
    valid = SourceFile.from_json(data)
    assert valid.confirmation_valid and valid.confirmed
    assert SourceFile.from_json(valid.to_json()) == valid
    invalid = SourceFile.from_json({**data, **changes})
    assert not invalid.confirmed
