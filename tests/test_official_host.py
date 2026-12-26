"""Só o host oficial exato do DATASUS, e não um nome parecido, autoriza a Gold."""

import pytest
from test_fallback import NOW, Remote, part_of

from datasus_gateway_core import (
    AcquisitionSources,
    Batch,
    ConfirmationBasis,
    FileCache,
    Listing,
    RemoteValidators,
    SourceFile,
    SourceIntegrityError,
    confirm,
)

LOOKALIKES = {
    'sufixo': 'ftp.datasus.gov.br.example.test',
    'prefixo': 'xftp.datasus.gov.br',
    'subdominio': 'a.ftp.datasus.gov.br',
    'hifen': 'ftp-datasus.example.test',
    'maiusculas': 'FTP.DATASUS.GOV.BR',
    'maiusculas-com-sufixo': 'FTP.DATASUS.GOV.BR.example.test',
    'porta-padrao': 'ftp.datasus.gov.br:21',
    'outra-porta': 'ftp.datasus.gov.br:2121',
    'porta-vazia': 'ftp.datasus.gov.br:',
    'usuario-oficial': 'ftp.datasus.gov.br@example.test',
    'usuario': 'user@ftp.datasus.gov.br',
    'usuario-e-senha': 'user:x@ftp.datasus.gov.br',
    'usuario-vazio': '@ftp.datasus.gov.br',
    'ponto-final': 'ftp.datasus.gov.br.',
    'letra-cirilica': 'ftp.d\u0430tasus.gov.br',
    'quebra-de-linha': 'ftp.datasus\n.gov.br',
    'barra-invertida': 'ftp.datasus.gov.br\\@example.test',
}
lookalike = pytest.mark.parametrize('host', LOOKALIKES.values(), ids=LOOKALIKES.keys())


def official(host, scheme='ftp'):
    url = f'{scheme}://{host}/d/x.dbc'
    return SourceFile(
        'x.dbc',
        url,
        'a' * 64,
        NOW,
        1,
        RemoteValidators('20261217000000', 1),
        origin='oficial',
        official_url=url,
        confirmed=True,
        confirmed_at=NOW,
        confirmation_reason='Obtido do oficial.',
    )


def mirrored(host):
    url = f'ftp://{host}/d/x.dbc'
    return SourceFile(
        'x.dbc',
        'https://mirror.example.test/d/x.dbc',
        'a' * 64,
        NOW,
        1,
        RemoteValidators('20261217000000', 1),
        origin='espelho',
        official_url=url,
        confirmed=True,
        confirmed_at=NOW,
        confirmation_reason='Data, tamanho e SHA-256 iguais.',
        confirmation_basis=ConfirmationBasis(url, 'a' * 64, 1, '20261217000000'),
    )


def gate(source):
    Batch(Listing('u', NOW, ('x.dbc',), '*'), (source,)).require_confirmed()


@pytest.mark.parametrize('build', [official, mirrored])
@pytest.mark.parametrize('host', ['ftp.datasus.gov.br', 'ftp2.datasus.gov.br'])
def test_exact_official_hosts_pass_the_gate(build, host):
    source = build(host)
    assert source.confirmed
    gate(source)
    gate(SourceFile.from_json(source.to_json()))


@pytest.mark.parametrize('build', [official, mirrored])
@lookalike
def test_lookalike_host_never_passes_the_gate(build, host):
    source = build(host)
    assert not source.confirmed and not source.confirmation_valid
    for candidate in (source, SourceFile.from_json({**source.to_json(), 'confirmed': True})):
        with pytest.raises(SourceIntegrityError, match='Gold recusada'):
            gate(candidate)


def test_uppercase_scheme_is_not_the_canonical_official_url():
    with pytest.raises(SourceIntegrityError):
        gate(official('ftp.datasus.gov.br', scheme='FTP'))


@lookalike
def test_lookalike_acquisition_is_a_basis_for_nothing(host):
    with pytest.raises(ValueError):
        ConfirmationBasis.from_source(official(host))


class Lookalike(Remote):
    def url(self, name):
        return 'ftp://ftp.datasus.gov.br.example.test/' + name


def test_cache_does_not_confirm_nor_claim_official_from_lookalike(tmp_path):
    impostor, mirror = Lookalike('oficial'), Remote('espelho')
    sources = AcquisitionSources(impostor, mirror)
    cache = FileCache(tmp_path, sources, now=lambda: NOW)
    batch, _ = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert not batch.confirmed
    assert 'fora da lista oficial' in batch.files[0].confirmation_reason
    with pytest.raises(SourceIntegrityError):
        batch.require_confirmed()
    # A cópia do host parecido também não serve de base para o espelho.
    sources.mode = 'espelho'
    mirrored_batch, _ = cache.acquire_batch('batch.json', 'X*.dbc', part_of)
    assert mirrored_batch.files[0].origin == 'espelho' and not mirrored_batch.confirmed
    with pytest.raises(SourceIntegrityError):
        cache.confirm_batch('batch.json', part_of).require_confirmed()


@lookalike
def test_confirmation_command_refuses_lookalike_before_any_access(tmp_path, monkeypatch, host):
    monkeypatch.setattr(confirm, 'datasus_sources', lambda *a, **k: pytest.fail('não deveria acessar a fonte'))
    arguments = ['--cache', str(tmp_path), '--manifest', 'batch.json', '--directory', '/x', '--max-bytes', '10']
    with pytest.raises(SystemExit) as error:
        confirm.main([*arguments, '--host', host])
    assert error.value.code == 2
