"""CRC observado pertence ao arquivo adquirido, nunca implicitamente ao ZIP."""

import zlib
from datetime import UTC, datetime

import pytest

from datasus_gateway_core import (
    AcquisitionSources,
    FileCache,
    LocalTransport,
    RemoteValidators,
    SourceFile,
    SourceIntegrityError,
)


@pytest.mark.parametrize('crc', [-1, 2**32, True, 1.2, '0'])
def test_crc_invalido_e_recusado(crc):
    with pytest.raises(ValueError):
        RemoteValidators(crc32=crc)


@pytest.mark.parametrize('crc', [None, 0, 0xFFFFFFFF])
def test_serializacao_crc_e_legado(crc):
    source = SourceFile('X.dbc', 'file:///X.dbc', 'a' * 64, datetime.now(UTC), 1, RemoteValidators(crc32=crc))
    assert SourceFile.from_json(source.to_json()) == source
    legacy = source.to_json()
    legacy['validators'].pop('crc32', None)
    assert SourceFile.from_json(legacy).validators.crc32 is None


@pytest.mark.parametrize('payload', [b'', b'conteudo sintetico'])
def test_cache_confere_crc_observado_e_preserva_proveniencia(tmp_path, payload):
    root = tmp_path / 'origin'
    root.mkdir()
    (root / 'X.dbc').write_bytes(payload)

    class Checked(LocalTransport):
        def metadata(self, name):
            original = super().metadata(name)
            return RemoteValidators(size=original.size, crc32=zlib.crc32(payload))

    cache = FileCache(tmp_path / 'cache', Checked(root))
    path, source = cache.acquire('X.dbc', min_bytes=0)
    assert path.read_bytes() == payload
    assert source.validators.crc32 == zlib.crc32(payload)
    assert cache.cached('X.dbc')[1] == source


def test_crc_divergente_nao_publica_nem_alterna_origem(tmp_path):
    root = tmp_path / 'origin'
    root.mkdir()
    (root / 'X.dbc').write_bytes(b'conteudo sintetico')
    mirror_calls = []

    class Wrong(LocalTransport):
        def metadata(self, name):
            return RemoteValidators(size=18, crc32=0)

    class Mirror(LocalTransport):
        def metadata(self, name):
            mirror_calls.append(name)
            return super().metadata(name)

    cache = FileCache(tmp_path / 'cache', AcquisitionSources(Wrong(root), Mirror(root)))
    with pytest.raises(SourceIntegrityError, match='CRC-32'):
        cache.acquire('X.dbc')
    assert mirror_calls == []
    assert not list((tmp_path / 'cache').rglob('current.json'))
    assert not list((tmp_path / 'cache' / 'X.dbc').iterdir())


def test_cache_versionado_nao_ignora_novo_crc_e_preserva_ponteiro(tmp_path):
    root = tmp_path / 'origin'
    root.mkdir()
    payload = b'conteudo sintetico'
    (root / 'X.dbc').write_bytes(payload)
    observed = {'crc': zlib.crc32(payload)}

    class Versioned(LocalTransport):
        def metadata(self, name):
            return RemoteValidators(size=len(payload), etag='opaque-version', crc32=observed['crc'])

    sources = AcquisitionSources(LocalTransport(root), Versioned(root), mode='espelho')
    cache = FileCache(tmp_path / 'cache', sources)
    cache.acquire('X.dbc')
    pointer = tmp_path / 'cache' / 'X.dbc' / 'current.json'
    before = pointer.read_bytes()
    observed['crc'] = 0
    with pytest.raises(SourceIntegrityError, match='CRC-32'):
        cache.acquire('X.dbc')
    assert pointer.read_bytes() == before
