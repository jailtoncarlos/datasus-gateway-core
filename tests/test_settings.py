"""Configuração TOML e precedência (#45)."""

from pathlib import Path

import pytest

from datasus_gateway_core.settings import (
    Option,
    Setting,
    SettingOrigin,
    SettingsError,
    environment_name,
    load_settings,
    local_directory,
    secret_fields,
)

DATA = Option('datasets_dir', default='/fabrica/dados', path=True)
REGION = Option('region')


@pytest.fixture
def file(tmp_path):
    path = tmp_path / 'projeto' / 'settings.toml'
    path.parent.mkdir()
    path.write_text('[sia]\ndatasets_dir = "do-arquivo"\n[outra]\nqualquer = 1\n')
    return path


ENVIRONMENT = {'SIA_DATASETS_DIR': '/do/ambiente'}


def decide(**kwargs):
    kwargs.setdefault('environ', {})
    return load_settings('sia', [DATA, REGION], **kwargs)['datasets_dir']


def test_parameter_wins_over_everything(file):
    result = decide(parameters={'datasets_dir': '/do/parametro'}, environ=ENVIRONMENT, path=file)
    assert result == Setting('/do/parametro', SettingOrigin.PARAMETER)


def test_environment_wins_over_file(file):
    assert decide(environ=ENVIRONMENT, path=file) == Setting('/do/ambiente', SettingOrigin.ENVIRONMENT)


def test_file_wins_over_default(file):
    assert decide(path=file) == Setting(str(file.parent / 'do-arquivo'), SettingOrigin.FILE)


def test_local_directory_is_the_last_level(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert decide() == Setting('/fabrica/dados', SettingOrigin.DEFAULT)


@pytest.mark.parametrize('environ', [{'SIA_DATASETS_DIR': ''}, {'SIA_DATASETS_DIR': '  '}])
def test_absent_values_fall_to_the_next_level(file, environ):
    result = decide(parameters={'datasets_dir': None}, environ=environ, path=file)
    assert result.origin is SettingOrigin.FILE


def test_each_field_is_decided_alone(file):
    settings = load_settings('sia', [DATA, REGION], path=file, environ={'SIA_REGION': 'pr'})
    assert settings['datasets_dir'].origin is SettingOrigin.FILE
    assert settings['region'] == Setting('pr', SettingOrigin.ENVIRONMENT)
    assert load_settings('sia', [REGION], environ={}, parameters={})['region'] == Setting(None, SettingOrigin.DEFAULT)


def test_current_folder_file_is_read_and_process_environment_is_the_default(file, monkeypatch):
    monkeypatch.chdir(file.parent)
    monkeypatch.delenv('SIA_DATASETS_DIR', raising=False)
    assert load_settings('sia', [DATA])['datasets_dir'].origin is SettingOrigin.FILE
    monkeypatch.setenv('SIA_DATASETS_DIR', '/do/ambiente')
    assert load_settings('sia', [DATA])['datasets_dir'].origin is SettingOrigin.ENVIRONMENT


def test_relative_path_follows_the_file_and_not_the_current_folder(file, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert decide(path=Path('projeto/settings.toml')).value == str(tmp_path / 'projeto' / 'do-arquivo')
    assert decide(parameters={'datasets_dir': Path('aqui')}).value == str(tmp_path / 'aqui')
    assert decide(environ={'SIA_DATASETS_DIR': 'aqui'}).value == str(tmp_path / 'aqui')


def test_home_is_expanded_and_an_address_is_kept(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    assert decide(parameters={'datasets_dir': '~/dados'}).value == str(tmp_path / 'dados')
    assert decide(parameters={'datasets_dir': 's3://balde/sia'}).value == 's3://balde/sia'
    assert local_directory('sia', {}) == str(tmp_path / '.local/share/sia')
    assert local_directory('sia', {'XDG_DATA_HOME': '/xdg'}) == '/xdg/sia'
    assert local_directory('sia', {'XDG_DATA_HOME': 'relativo'}) == str(tmp_path / '.local/share/sia')


def test_environment_name_is_the_one_cnes_already_uses():
    assert environment_name('cnes', 'datasets_dir') == 'CNES_DATASETS_DIR'


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('[sia]\ndataset_dir = "x"', 'campo desconhecido'),
        ('[sia]\ndatasets_dir = 3', 'não é texto'),
        ('[sia]\ndatasets_dir = " "', 'vazio'),
        ('sia = 3', 'deveria ser uma tabela'),
        ('[sia', 'TOML inválido'),
        ('[sia]\nregion = "x"\n[outra]\nsenha = "abc123"', r'outra\.senha'),
    ],
)
def test_invalid_file_is_refused(tmp_path, text, message):
    path = tmp_path / 'settings.toml'
    path.write_text(text)
    with pytest.raises(SettingsError, match=message) as error:
        decide(path=path)
    assert 'abc123' not in str(error.value)


def test_requested_file_must_exist_and_be_text(tmp_path):
    with pytest.raises(SettingsError, match='não foi possível ler'):
        decide(path=tmp_path / 'falta.toml')
    (tmp_path / 'latin.toml').write_bytes('[sia]\nregion = "ção"'.encode('latin-1'))
    with pytest.raises(SettingsError, match='UTF-8'):
        decide(path=tmp_path / 'latin.toml')


@pytest.mark.parametrize('parameters', [{'outro': 'x'}, {'datasets_dir': ''}, {'datasets_dir': b'/x'}])
def test_invalid_parameter_is_refused(parameters):
    with pytest.raises(SettingsError):
        decide(parameters=parameters)


@pytest.mark.parametrize(('table', 'options'), [('SIA', [DATA]), ('sia', [Option('Dir')]), ('sia', [DATA, DATA])])
def test_invalid_declaration_is_refused(table, options):
    with pytest.raises(SettingsError, match='nome inválido'):
        load_settings(table, options, environ={})


@pytest.mark.parametrize(
    'name',
    [
        'senha',
        'pass',
        'db_pass',
        'passphrase',
        'db_password',
        'TOKEN',
        'api_key',
        'apiKey',
        'secretAccessKey',
        'chave-de-acesso',
        'credential',
    ],
)
def test_secret_names_are_found_in_any_table(name):
    assert secret_fields({'a': {'b': [{name: 'valor'}]}}) == [f'a.b.{name}']
    assert secret_fields({'a': {name: ''}}) == []


def test_common_fields_are_not_secrets():
    document = {'keyword': 'x', 'monkey': 'x', 'tokenizer': 'x', 'bypass': 'x', 'url': 'https://host/a@b'}
    assert secret_fields(document) == []


@pytest.mark.parametrize('name', ['senha', 'db_password', 'passwd', 'pwd', 'db_pass', 'passphrase'])
def test_number_is_a_secret_when_the_name_is_a_password(name):
    assert secret_fields({name: 1234}) == secret_fields({name: [1234]}) == [name]
    assert secret_fields({name: False}) == []


def test_number_is_not_a_secret_when_the_name_is_ambiguous():
    assert secret_fields({'key_length': 256, 'usa_token': True, 'keys': [1, 2], 'max_tokens': 8, 'token': ' '}) == []
    assert secret_fields({'tokens': ['', 'abc123']}) == ['tokens']


@pytest.mark.parametrize(
    'value',
    [
        'postgresql://user:x@host/db',
        'host=h user=u password=x',
        "host=h senha = 'x'",
        'Server=h;PWD=x;Database=d',
        'postgresql://host/db?user=u&password=x',
    ],
)
def test_secret_inside_a_connection_text_is_found(value):
    assert secret_fields({'conexao': value}) == ['conexao']


@pytest.mark.parametrize('value', ["host=h password='' dbname=d", 'host=h password=', 'bypass=1', 'host=h user=u'])
def test_connection_text_without_the_password_passes(value):
    assert secret_fields({'conexao': value}) == []


@pytest.mark.parametrize(
    ('value', 'found'),
    [
        ('ssh://git@github.com/x/y.git', []),
        ('git+ssh://git@github.com/x/y.git@v1', []),
        ('git+ssh://git:abc123@github.com/x/y.git', ['a']),
        ('git+https://abc123@github.com/x/y.git', ['a']),
        ('git+https://github.com/x/y.git@v1', []),
    ],
)
def test_ssh_user_alone_is_not_a_secret(value, found):
    assert secret_fields({'a': value}) == secret_fields({'a': [value]}, only_values=True) == found


def test_only_values_ignores_the_field_name():
    assert secret_fields({'token': 'abc123', 'senha': 1234}, only_values=True) == []
