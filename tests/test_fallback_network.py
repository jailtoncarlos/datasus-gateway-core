"""Homologação opt-in: tráfego público pequeno, sem publicar bytes nem microdados."""

import fnmatch
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

import pytest

from datasus_gateway_core import FileCache, HttpsTransport, RetryPolicy, datasus_sources, sha256_file
from datasus_gateway_core.errors import SourceIntegrityError


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.names = set()

    def handle_starttag(self, tag, attrs):
        if tag != 'a':
            return
        href = dict(attrs).get('href')
        if href:
            parsed = urlsplit(href)
            if not parsed.scheme and not parsed.netloc and '/' not in parsed.path.strip('/'):
                self.names.add(unquote(PurePosixPath(parsed.path).name))


class _IbgeInventory(HttpsTransport):
    """Fonte com inventário HTML próprio, reutilizando o transporte HTTPS do core."""

    def list_names(self, pattern):
        response = self._request('GET', self.base_url + '/')
        try:
            raw = response.read(4 * 1024**2 + 1)
            if len(raw) > 4 * 1024**2:
                raise SourceIntegrityError('Inventário IBGE acima do limite.')
            links = _Links()
            links.feed(raw.decode('latin-1'))  # a página do IBGE não é UTF-8
            return sorted(name for name in links.names if fnmatch.fnmatchcase(name, pattern))
        finally:
            self._release(response)


@pytest.mark.network
def test_public_ibge_file_with_own_endpoint_and_inventory(tmp_path):
    source = _IbgeInventory(
        'https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/malhas_municipais/municipio_2024/Brasil',
        timeout=10,
    )
    assert 'BR_UF_2024.zip' in source.list_names('BR_UF_2024.zip')
    path, record = FileCache(tmp_path, source, max_bytes=64 * 1024**2).acquire('BR_UF_2024.zip')
    assert path.stat().st_size > 0 and record.sha256 == sha256_file(path)
    assert not record.confirmed  # IBGE não se torna uma confirmação FTP DATASUS.


@pytest.mark.network
@pytest.mark.parametrize(
    'directory,name',
    [
        ('/dissemin/publicos/SIASUS/200801_/Dados', 'PAPR0801.dbc'),
        ('/dissemin/publicos/SIHSUS/200801_/Dados', 'RDPR0801.dbc'),
        ('/dissemin/publicos/SIM/CID10/DORES', 'DOPR2000.dbc'),
        ('/dissemin/publicos/CNES/200508_/Dados/ST', 'STPR0801.dbc'),
    ],
)
def test_one_public_archive_per_source_then_official_confirmation(tmp_path, directory, name):
    sources = datasus_sources('ftp.datasus.gov.br', directory, retry=RetryPolicy(attempts=3), timeout=30)
    store = FileCache(tmp_path, sources, max_bytes=64 * 1024**2)

    def part_of(item):
        return '' if item == name else None

    batch, paths = store.acquire_batch('sample.json', name, part_of)
    assert batch.complete and paths[0].stat().st_size > 0
    # Se o FTP está disponível, testa o espelho explicitamente, sem relaxar rede/TLS.
    if batch.files[0].origin == 'oficial':
        sources.mode = 'espelho'
        batch, _ = store.acquire_batch('sample.json', name, part_of)
    assert batch.files[0].origin == 'espelho'
    print(name, 'espelho SHA-256', batch.files[0].sha256)
    result = store.confirm_batch('sample.json', part_of)
    print(name, 'oficial confere', result.confirmed)
    result.require_confirmed()


@pytest.mark.network
def test_sppr2310_known_stale_mirror_against_current_official(tmp_path):
    sources = datasus_sources(
        'ftp.datasus.gov.br',
        '/dissemin/publicos/SIHSUS/200801_/Dados',
        mode='espelho',
        retry=RetryPolicy(attempts=3),
        timeout=30,
    )
    store = FileCache(tmp_path, sources, max_bytes=64 * 1024**2)

    def part_of(name):
        return '' if name == 'SPPR2310.dbc' else None

    store.acquire_batch('stale.json', 'SPPR2310.dbc', part_of)
    batch = store.confirm_batch('stale.json', part_of)
    # Caso real observado em 22/12/2026; se espelho atualizou, requer novo exame da evidência.
    assert not batch.confirmed, 'Espelho pode ter sido atualizado; reexaminar caso histórico sem inventar divergência.'
