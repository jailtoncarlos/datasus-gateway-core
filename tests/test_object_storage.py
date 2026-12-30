"""Armazenamento das camadas: o mesmo conjunto de testes para a pasta local e o S3 (#43).

O S3 da suíte é um servidor de ensaio na própria máquina. Para rodar contra um servidor de
verdade, informe `DATASUS_S3_TESTE_ENDPOINT` e `DATASUS_S3_TESTE_BALDE`, com a credencial nas
variáveis do boto3. Cada teste grava numa pasta nova do balde, e nada é apagado.
"""

import hashlib
import json
import os
import sys
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import boto3
import pytest
from botocore.exceptions import ClientError, IncompleteReadError
from moto.server import ThreadedMotoServer

from datasus_gateway_core.errors import GatewayError, ObjectNotFoundError, StorageError
from datasus_gateway_core.manifest import ScopeV2
from datasus_gateway_core.object_storage import (
    LayerLayout,
    LocalStorage,
    S3Storage,
    ScopedStorage,
    StoredObject,
    open_storage,
    storage_options,
)
from datasus_gateway_core.settings import load_settings

SCOPE = ScopeV2(
    fonte='sia',
    familia='pa',
    uf='PR',
    escopo='uf',
    eixo_temporal='referencia',
    competencia='202607',
    periodo_parcial=False,
)

MIB = 1024 * 1024
REAL_ENDPOINT = os.environ.get('DATASUS_S3_TESTE_ENDPOINT')
REAL_BUCKET = os.environ.get('DATASUS_S3_TESTE_BALDE', '')


@pytest.fixture(scope='module')
def server():
    """Endereço e balde do S3: o informado, ou o de ensaio."""
    with pytest.MonkeyPatch.context() as patch:
        if REAL_ENDPOINT:
            yield REAL_ENDPOINT, REAL_BUCKET
            return
        for name, value in {
            'AWS_ACCESS_KEY_ID': 'ensaio',
            'AWS_SECRET_ACCESS_KEY': 'ensaio',
            'AWS_DEFAULT_REGION': 'us-east-1',
            'NO_PROXY': '127.0.0.1',
            # Página de dois itens: a listagem tem de pedir as seguintes.
            'MOTO_S3_DEFAULT_MAX_KEYS': '2',
        }.items():
            patch.setenv(name, value)
        fake = ThreadedMotoServer(ip_address='127.0.0.1', port=0, verbose=False)
        fake.start()
        host, port = fake.get_host_and_port()
        boto3.client('s3', endpoint_url=f'http://{host}:{port}').create_bucket(Bucket='camadas')
        yield f'http://{host}:{port}', 'camadas'
        fake.stop()


@pytest.fixture
def s3(server):
    endpoint, bucket = server
    return S3Storage(bucket, f'teste-{uuid.uuid4().hex}', endpoint_url=endpoint, part_bytes=5 * MIB)


@pytest.fixture(params=['local', 's3'])
def storage(request, tmp_path):
    return LocalStorage(tmp_path / 'dados') if request.param == 'local' else request.getfixturevalue('s3')


# Contrato comum


def test_object_is_created_once_and_never_overwritten(storage):
    assert storage.create('sia/raw/objects/a.dbc', b'primeiro') is True
    assert storage.create('sia/raw/objects/a.dbc', b'segundo') is False
    assert storage.read('sia/raw/objects/a.dbc') == b'primeiro'
    assert storage.stat('sia/raw/objects/a.dbc') == StoredObject('sia/raw/objects/a.dbc', 8)


def test_empty_object_is_an_object(storage):
    assert storage.create('sia/vazio', b'')
    assert storage.stat('sia/vazio') == StoredObject('sia/vazio', 0)
    assert storage.read('sia/vazio') == b''


def test_current_pointer_is_replaced_and_an_open_reader_keeps_its_version(storage):
    storage.replace('sia/current/raw/PR/202607.json', b'edicao A')
    with storage.open('sia/current/raw/PR/202607.json') as reader:
        storage.replace('sia/current/raw/PR/202607.json', b'edicao B, maior')
        assert reader.read() == b'edicao A'
    assert storage.read('sia/current/raw/PR/202607.json') == b'edicao B, maior'
    assert len(list(storage.list_objects())) == 1


def test_listing_by_prefix_is_ordered_and_complete(storage):
    keys = [
        'cnes/raw/x',
        'sia/current/raw/a.json',
        'sia/gold/t/part-0',
        'sia/gold/t/part-1',
        'sia/gold/t.json',
        'sia2/x',
    ]
    for key in reversed(keys):
        storage.create(key, key.encode())
    assert [item.key for item in storage.list_objects()] == sorted(keys)
    assert [item.key for item in storage.list_objects('sia/')] == sorted(k for k in keys if k.startswith('sia/'))
    assert [item.key for item in storage.list_objects('sia/gold/t')] == [
        'sia/gold/t.json',
        'sia/gold/t/part-0',
        'sia/gold/t/part-1',
    ]
    assert list(storage.list_objects('sia/gold/t/part-1')) == [StoredObject('sia/gold/t/part-1', 17)]
    assert list(storage.list_objects('nada/')) == list(storage.list_objects('sia/gold/t.json/')) == []


def test_large_file_goes_in_parts_and_keeps_its_hash(storage, tmp_path):
    source = tmp_path / 'grande.bin'
    source.write_bytes(os.urandom(MIB) * 11 + b'fim')
    assert storage.create('sia/raw/objects/grande.bin', source) is True
    assert storage.create('sia/raw/objects/grande.bin', source) is False
    assert storage.stat('sia/raw/objects/grande.bin').size == 11 * MIB + 3
    received = hashlib.sha256()
    with storage.open('sia/raw/objects/grande.bin') as stream:
        while block := stream.read(777_777):
            received.update(block)
    assert received.hexdigest() == hashlib.sha256(source.read_bytes()).hexdigest()


def test_small_file_is_accepted_as_a_path(storage, tmp_path):
    (tmp_path / 'p').write_bytes(b'pequeno')
    assert storage.create('sia/p', tmp_path / 'p')
    assert storage.read('sia/p') == b'pequeno'
    with pytest.raises(StorageError):
        storage.create('sia/q', tmp_path / 'falta')
    assert storage.stat('sia/q') is None


def publish(storage, layout, content):
    """O que um especialista faz: parte, manifesto e, por último, o ponteiro."""
    sha = hashlib.sha256(content).hexdigest()
    storage.create(layout.original(sha, 'dbc'), content)
    manifest = json.dumps({'originais': [sha]}).encode()
    edition = hashlib.sha256(manifest).hexdigest()
    storage.create(layout.manifest('raw', edition), manifest)
    storage.replace(layout.current('raw', 'pa', SCOPE), edition.encode())
    return edition


def test_reading_pinned_by_edition_ignores_a_later_pointer(storage):
    layout = LayerLayout('sia')
    first = publish(storage, layout, b'edicao A')
    pinned = storage.read(layout.current('raw', 'pa', SCOPE)).decode()
    second = publish(storage, layout, b'edicao B')
    assert pinned == first != second == storage.read(layout.current('raw', 'pa', SCOPE)).decode()
    (sha,) = json.loads(storage.read(layout.manifest('raw', pinned)))['originais']
    assert storage.read(layout.original(sha, 'dbc')) == b'edicao A'


def test_absent_object_has_its_own_error(storage):
    assert storage.stat('sia/falta') is None
    with pytest.raises(ObjectNotFoundError, match='sia/falta') as error:
        storage.open('sia/falta')
    assert isinstance(error.value, GatewayError) and isinstance(error.value, FileNotFoundError)


@pytest.mark.parametrize(
    'key',
    ['', '/sia', 'sia/', 'sia//x', '../x', 'sia/../x', 'sia/./x', 'sia/.oculto', 'sia/ção', 'sia/a b', 'a\n', 'a\\b'],
)
def test_non_canonical_key_is_refused(storage, key):
    for operation in (lambda: storage.create(key, b''), lambda: storage.replace(key, b''), lambda: storage.open(key)):
        with pytest.raises(StorageError, match='inválida'):
            operation()
    with pytest.raises(StorageError):
        storage.stat(key)


@pytest.mark.parametrize('prefix', ['/', '../', '/sia/', 'sia/../x'])
def test_listing_does_not_leave_the_root(storage, prefix):
    with pytest.raises(StorageError):
        list(storage.list_objects(prefix))


def test_only_one_writer_creates_the_edition(storage):
    if isinstance(storage, S3Storage) and not REAL_ENDPOINT:
        pytest.skip('O servidor de ensaio confere a condição e grava em dois passos; só um S3 de verdade prova isto.')
    start = Barrier(8, timeout=20)

    def write(number):
        start.wait()
        return storage.create('sia/manifests/raw/e.json', f'escritor {number}'.encode())

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(write, range(8)))
    assert results.count(True) == 1
    assert storage.read('sia/manifests/raw/e.json') == f'escritor {results.index(True)}'.encode()


# Só da pasta local


def test_interrupted_local_write_leaves_nothing(tmp_path, monkeypatch):
    storage = LocalStorage(tmp_path)
    storage.replace('sia/current/raw/r.json', b'A')
    monkeypatch.setattr(os, 'fsync', lambda _: (_ for _ in ()).throw(OSError(28, 'Sem espaço')))
    for write in (storage.create, storage.replace):
        with pytest.raises(StorageError, match='Sem espaço'):
            write('sia/current/raw/r.json' if write == storage.replace else 'sia/x', b'B')
    assert storage.read('sia/current/raw/r.json') == b'A'
    assert [path.name for path in tmp_path.rglob('*') if path.is_file()] == ['r.json']


def test_partial_file_is_not_listed(tmp_path):
    storage = LocalStorage(tmp_path)
    storage.create('sia/x', b'1')
    (tmp_path / 'sia' / '.parcial-abc').write_bytes(b'metade')
    assert [item.key for item in storage.list_objects()] == ['sia/x']


# Só do S3


class Failing:
    """Cliente que falha numa operação e registra as chamadas."""

    def __init__(self, client, operation, error):
        self._client, self._operation, self._error, self.calls = client, operation, error, []

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append(name)
            if name == self._operation:
                raise self._error
            return getattr(self._client, name)(*args, **kwargs)

        return call


def client_error(code, status):
    return ClientError({'Error': {'Code': code}, 'ResponseMetadata': {'HTTPStatusCode': status}}, 'PutObject')


def test_failed_part_aborts_the_upload(server, tmp_path):
    endpoint, bucket = server
    client = boto3.client('s3', endpoint_url=endpoint)
    failing = Failing(client, 'upload_part', client_error('SlowDown', 503))
    storage = S3Storage(bucket, f'teste-{uuid.uuid4().hex}', part_bytes=5 * MIB, client=failing)
    (tmp_path / 'g').write_bytes(bytes(6 * MIB))
    with pytest.raises(StorageError, match='SlowDown'):
        storage.create('sia/g', tmp_path / 'g')
    assert failing.calls[-1] == 'abort_multipart_upload'
    assert storage.stat('sia/g') is None


@pytest.mark.parametrize('operation', ['put_object', 'complete_multipart_upload'])
def test_creation_asks_the_server_for_the_condition(server, tmp_path, operation):
    """Sem a condição no pedido, dois processos sobrescreveriam a mesma edição em silêncio."""
    endpoint, bucket = server
    asked = {}
    client = boto3.client('s3', endpoint_url=endpoint)
    client.meta.events.register(
        'provide-client-params.s3.*', lambda params, model, **_: asked.update({model.name: params})
    )
    (tmp_path / 'g').write_bytes(bytes(6 * MIB if operation == 'complete_multipart_upload' else 1))
    storage = S3Storage(bucket, f'teste-{uuid.uuid4().hex}', part_bytes=5 * MIB, client=client)
    storage.create('sia/g', tmp_path / 'g')
    name = ''.join(word.capitalize() for word in operation.split('_'))
    assert asked[name]['IfNoneMatch'] == '*'


def test_conflict_is_retried_and_then_reported(server):
    failing = Failing(None, 'put_object', client_error('ConditionalRequestConflict', 409))
    with pytest.raises(StorageError, match='simultâneas'):
        S3Storage('camadas', client=failing).create('sia/x', b'1')
    assert failing.calls == ['put_object'] * 4  # a sonda e três tentativas


class Careless(Failing):
    """Servidor que aceita o pedido e ignora a condição, sem avisar."""

    def __init__(self, client):
        super().__init__(client, None, None)

    def __getattr__(self, name):
        call = super().__getattr__(name)
        return lambda *args, **kwargs: call(
            *args, **{key: value for key, value in kwargs.items() if key != 'IfNoneMatch'}
        )


@pytest.mark.parametrize('write', ['create', 'replace', 'em partes'])
def test_server_that_ignores_the_condition_is_refused_before_any_write(server, tmp_path, write):
    endpoint, bucket = server
    client, folder = boto3.client('s3', endpoint_url=endpoint), f'teste-{uuid.uuid4().hex}'
    storage = S3Storage(bucket, folder, part_bytes=5 * MIB, client=Careless(client))
    content = b'A'
    if write == 'em partes':
        content = tmp_path / 'g'
        content.write_bytes(bytes(6 * MIB))
    for _ in range(2):
        with pytest.raises(StorageError, match='ignora a gravação condicional'):
            (storage.replace if write == 'replace' else storage.create)('sia/manifests/raw/e.json', content)
    assert storage.stat('sia/manifests/raw/e.json') is None
    assert list(storage.list_objects()) == []


def test_probe_runs_once_inside_the_source_folder_and_is_invisible(server, tmp_path):
    endpoint, bucket = server
    client, folder = boto3.client('s3', endpoint_url=endpoint), f'teste-{uuid.uuid4().hex}'
    counting = Failing(client, None, None)
    storage = S3Storage(bucket, folder, part_bytes=5 * MIB, client=counting)
    storage.create('sia/a', b'1')
    assert counting.calls == ['put_object'] * 3
    storage.create('sia/b', b'1')
    storage.replace('sia/c', b'1')
    assert counting.calls == ['put_object'] * 5
    # Outra execução encontra a sonda pronta: basta uma recusa.
    again = Failing(client, None, None)
    S3Storage(bucket, folder, client=again).create('sia/d', b'1')
    assert again.calls == ['put_object'] * 2
    assert [item.key for item in storage.list_objects()] == ['sia/a', 'sia/b', 'sia/c', 'sia/d']
    hidden = [item['Key'] for item in client.list_objects_v2(Bucket=bucket, Prefix=f'{folder}/sia/.')['Contents']]
    assert hidden == [f'{folder}/sia/.sonda-gravacao-condicional']
    with pytest.raises(StorageError, match='inválida'):
        storage.read('sia/.sonda-gravacao-condicional')


def test_connection_lost_while_reading_is_an_error_and_not_the_end(server):
    class Body:
        blocks = [b'comeco']

        def read(self, _):
            if self.blocks:
                return self.blocks.pop()
            raise IncompleteReadError(actual_bytes=6, expected_bytes=10)

        def close(self):
            pass

    class Client:
        def get_object(self, **_):
            return {'Body': Body()}

    with (
        S3Storage('camadas', client=Client()).open('sia/x') as stream,
        pytest.raises(StorageError, match='não completou'),
    ):
        stream.read()


def test_missing_bucket_and_server_down_are_not_an_absent_object(server):
    endpoint, _ = server
    for storage in (
        S3Storage('nao-existe', endpoint_url=endpoint),
        S3Storage('camadas', client=Failing(None, 'get_object', client_error('AccessDenied', 403))),
    ):
        with pytest.raises(StorageError) as error:
            storage.open('sia/x')
        assert not isinstance(error.value, ObjectNotFoundError)


def test_invalid_s3_destination_is_refused():
    with pytest.raises(StorageError, match='balde'):
        S3Storage('', client=object())
    with pytest.raises(StorageError, match='5 MiB'):
        S3Storage('camadas', part_bytes=1, client=object())
    with pytest.raises(StorageError, match='inválida'):
        S3Storage('camadas', '../x', client=object())


# Escolha pela configuração


def publish_from_settings(**kwargs):
    """O código do especialista: não sabe em que backend grava."""
    storage = open_storage(load_settings('sia', storage_options('sia-sus-datasource'), **kwargs))
    storage.replace('sia/current/raw/r.json', b'A')
    return storage


def test_local_folder_is_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path))
    assert isinstance(publish_from_settings(environ={}), LocalStorage)
    assert (tmp_path / 'sia-sus-datasource/sia/current/raw/r.json').read_bytes() == b'A'


def test_configuration_file_chooses_s3_without_changing_the_code(server, tmp_path):
    endpoint, bucket = server
    folder = f'teste-{uuid.uuid4().hex}'
    file = tmp_path / 'settings.toml'
    file.write_text(
        f'[sia]\nstorage = "s3://{bucket}/{folder}/"\ns3_endpoint = "{endpoint}"\ns3_region = "us-east-1"\n'
    )
    assert isinstance(publish_from_settings(path=file, environ={}), S3Storage)
    assert S3Storage(bucket, folder, endpoint_url=endpoint).read('sia/current/raw/r.json') == b'A'
    local = publish_from_settings(path=file, environ={}, parameters={'storage': tmp_path / 'dados'})
    assert isinstance(local, LocalStorage)


@pytest.mark.parametrize('target', ['ftp://servidor/x', 's3://', 's3:///pasta'])
def test_unknown_destination_is_refused(target):
    settings = load_settings('sia', storage_options('sia'), environ={}, parameters={'storage': target})
    with pytest.raises(StorageError):
        open_storage(settings)


@pytest.mark.parametrize('origin', ['ambiente', 'parametro'])
@pytest.mark.parametrize(
    'endpoint',
    ['http://user:abc123@host:8333', 'http://abc123@host', 'host-abc123', 'http://host/?token=abc123', 'ftp://abc123'],
)
def test_endpoint_with_a_credential_is_refused_without_showing_it(origin, endpoint):
    given = {'storage': 's3://camadas'} | ({'s3_endpoint': endpoint} if origin == 'parametro' else {})
    environ = {'SIA_S3_ENDPOINT': endpoint} if origin == 'ambiente' else {}
    settings = load_settings('sia', storage_options('sia'), environ=environ, parameters=given)
    with pytest.raises(StorageError, match='sem usuário nem senha') as error:
        open_storage(settings)
    assert 'abc123' not in ''.join(traceback.format_exception(error.value))


def test_bucket_with_a_credential_is_refused_without_showing_it():
    settings = load_settings('sia', storage_options('sia'), environ={'SIA_STORAGE': 's3://user:abc123@camadas/sia'})
    with pytest.raises(StorageError) as error:
        open_storage(settings)
    assert 'abc123' not in ''.join(traceback.format_exception(error.value))


# Prefixo de gravação e chaves


def test_specialist_writes_only_in_its_prefix_and_the_central_only_reads(storage):
    sia, central = ScopedStorage(storage, 'sia'), ScopedStorage(storage, 'pda')
    assert sia.create('sia/raw/objects/a', b'1')
    sia.replace('sia/current/raw/r.json', b'2')
    assert central.read('sia/raw/objects/a') == b'1'
    assert central.stat('sia/raw/objects/a').size == 1
    assert len(list(central.list_objects('sia/'))) == 2
    for scoped in (central, ScopedStorage(storage, None), ScopedStorage(storage, 'si')):
        for write in (scoped.create, scoped.replace):
            with pytest.raises(StorageError, match='prefixo permitido'):
                write('sia/current/raw/r.json', b'x')
    assert storage.read('sia/current/raw/r.json') == b'2'


def test_layout_keys():
    layout = LayerLayout('sia')
    assert layout.original('a' * 64, 'dbc') == f'sia/raw/objects/{"a" * 64}.dbc'
    assert layout.part('silver', 'pa', '1.0', SCOPE, 0, 'a' * 64) == (
        f'sia/silver/pa/schema=1.0/uf=PR/escopo=uf/periodo=202607/edicao={"a" * 64}/part-0.parquet'
    )
    assert layout.manifest('gold', 'b' * 64) == f'sia/manifests/gold/{"b" * 64}.json'
    assert layout.current('silver', 'pa', SCOPE) == 'sia/current/silver/pa/uf=PR/escopo=uf/periodo=202607.json'
    with pytest.raises(StorageError):
        LayerLayout('sia').current('raw', '../x', SCOPE)


def test_missing_extra_says_what_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, 'boto3', None)
    with pytest.raises(StorageError, match='extra `s3`'):
        S3Storage('camadas')
