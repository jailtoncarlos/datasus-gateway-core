"""Checagens que os outros repositórios rodam na CI."""

import subprocess
import sys
from pathlib import Path

import pytest

from datasus_gateway_core.checks import CheckError, Project, main, run_checks


@pytest.fixture
def project(tmp_path):
    """Escreve arquivos num repositório de mentira e devolve quem roda a checagem nele."""

    def build(files, *names):
        for name, text in {'src/pacote/__init__.py': '', **files}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return [str(finding) for finding in run_checks(tmp_path, names)]

    return build


def test_toml_settings_without_secret_pass(project):
    files = {
        'settings.toml': '[sia]\ndatasets_dir = "x"\nsenha = ""\n',
        'src/pacote/config.py': 'from datasus_gateway_core.settings import load_settings\n',
        '.github/workflows/config.yml': 'on: push\n',
        '.pre-commit-config.yaml': 'repos: []\n',
    }
    assert project(files, 'configuracao') == []


@pytest.mark.parametrize(
    'name', ['settings.yaml', 'conf/settings.yml', 'config.yaml', 'settings.local.yaml', 'config/tabnet.example.yaml']
)
def test_yaml_settings_file_is_refused(project, name):
    (finding,) = project({name: 'datasets_dir: x\n'}, 'configuracao')
    assert finding.startswith(f'{name}:1: ') and 'TOML' in finding


@pytest.mark.parametrize(
    'name', ['settings.toml', 'settings.example.toml', 'config/config.toml', 'tabnet.toml', 'config/tabnet.toml']
)
def test_versioned_secret_is_refused_without_showing_it(project, name):
    (finding,) = project({name: '[sia]\ntoken = "abc123"\n'}, 'configuracao')
    assert 'sia.token' in finding and 'abc123' not in finding


@pytest.mark.parametrize(
    ('name', 'text'),
    [
        ('src/pacote/config.py', 'import os\nimport yaml\n'),
        ('src/pacote/settings.py', 'from yaml import safe_load\n'),
        ('src/pacote/cli.py', 'from ruamel.yaml import YAML\nPATH = "conf/settings.yaml"\n'),
        ('src/pacote/cli.py', 'import yaml\nPATH = "config/tabnet.yaml"\n'),
    ],
)
def test_reading_settings_with_yaml_is_refused(project, name, text):
    (finding,) = project({name: text}, 'configuracao')
    assert finding.startswith(name) and 'load_settings' in finding


@pytest.mark.parametrize('name', ['pyproject.toml', 'uv.toml', 'pacotes/x/ruff.toml'])
def test_secret_inside_a_value_of_a_tool_file_is_refused(project, name):
    (finding,) = project({name: '[[tool.uv.index]]\nurl = "https://usuario:abc123@servidor/simple"\n'}, 'configuracao')
    assert finding.startswith(f'{name}:1: ') and 'tool.uv.index.url' in finding and 'abc123' not in finding


def test_own_toml_reader_and_yaml_that_is_not_settings_pass(project):
    """Um repositório pode ler o próprio TOML e, à parte, usar YAML num catálogo que não é configuração."""
    files = {
        'tabnet.toml': '[http]\ntimeout = 30\n',
        'pyproject.toml': '[tool.pacote]\ntoken = "abc123"\npacote = "git+ssh://git@github.com/x/y.git@v1"\n',
        'tests/dados/quebrado.toml': '[',
        'docs/evidencia.yaml': 'relatorios: []\n',
        'src/pacote/config.py': 'import tomllib\nDEFAULT_CONFIG_PATH = "tabnet.toml"\n',
        'src/pacote/evidence.py': 'import json\nimport yaml\nSUFFIXES = (".yaml", ".yml")\n',
    }
    assert project(files, 'configuracao') == []


def test_yaml_for_something_else_passes(project):
    """Os ativos do Superset são YAML por formato do próprio Superset."""
    files = {
        'src/pacote/publish.py': 'import yaml\nyaml.safe_load(open("assets/databases/Gold.yaml"))\n',
        'assets/databases/Gold.yaml': 'password: x\n',
    }
    assert project(files, 'configuracao') == []


def test_nothing_to_check_is_an_error_and_not_a_pass(tmp_path, capsys):
    with pytest.raises(CheckError, match='nada foi conferido'):
        Project.load(tmp_path)
    assert main(['configuracao', '--raiz', str(tmp_path / 'falta')]) == 2
    (tmp_path / 'quebrado.py').write_text('def (')
    assert main(['configuracao', '--raiz', str(tmp_path)]) == 2
    (tmp_path / 'quebrado.py').write_text('')
    (tmp_path / 'settings.toml').write_text('[sia')
    assert main(['configuracao', '--raiz', str(tmp_path)]) == 2
    assert 'não foi possível ler o módulo' in capsys.readouterr().err


def test_ignored_files_are_outside_the_check_and_new_ones_are_inside(tmp_path):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / '.gitignore').write_text('settings.yaml\n')
    (tmp_path / 'settings.yaml').write_text('a: 1\n')
    (tmp_path / 'modulo.py').write_text('')
    assert run_checks(tmp_path, ['configuracao']) == []
    (tmp_path / 'settings.yml').write_text('a: 1\n')
    assert [finding.path for finding in run_checks(tmp_path, ['configuracao'])] == ['settings.yml']


def test_command_line_reports_and_exits_with_one(tmp_path):
    (tmp_path / 'modulo.py').write_text('')
    command = [sys.executable, '-m', 'datasus_gateway_core.checks', 'configuracao', '--raiz', str(tmp_path)]
    assert subprocess.run(command, capture_output=True).returncode == 0
    (tmp_path / 'settings.yaml').write_text('a: 1\n')
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 1
    assert result.stdout.startswith('settings.yaml:1: ')


def test_the_core_passes_its_own_settings_check():
    assert run_checks(Path(__file__).resolve().parents[1], ['configuracao']) == []


@pytest.mark.parametrize(
    ('text', 'reason'),
    [
        ("open('x', 'w')", '`open`'),
        ("open('x', mode='ab')", '`open`'),
        ("open('x', modo)", 'só se conhece ao rodar'),
        ("path.open('wb')", '`open`'),
        ("path.open(mode='r+')", '`open`'),
        ("gzip.open('x', 'wt')", '`open`'),
        ("path.write_text('a')", '`write_text`'),
        ("path.write_bytes(b'a')", '`write_bytes`'),
        ('import shutil\nshutil.copyfile(a, b)', '`shutil.copyfile`'),
        ('import shutil as s\ns.move(a, b)', '`shutil.move`'),
        ('from shutil import copy2 as c\nc(a, b)', '`shutil.copy2`'),
        ('os.replace(a, b)', '`rename`'),
        ('temporario.replace(destino)', '`rename`'),
        ('temporario.rename(destino)', '`rename`'),
        ('from datasus_gateway_core import atomic_json', 'cache de originais'),
        ('pq.write_table(t, x)', 'Parquet'),
        ('df.to_parquet(x)', 'Parquet'),
        ('import boto3', 'cliente S3'),
        ('from botocore.client import Config', 'cliente S3'),
    ],
)
def test_direct_write_is_refused(project, text, reason):
    (finding,) = project({'src/pacote/publicar.py': text + '\n'}, 'gravacao')
    assert finding.startswith(f'src/pacote/publicar.py:{text.count(chr(10)) + 1}: ') and reason in finding


@pytest.mark.parametrize(
    'text',
    [
        "open('x')",
        "open('x', 'rb')",
        "path.open('rb')",
        'path.open()',
        "storage.open('sia/raw/x')",
        "texto.replace('a', 'b')",
        'instante.replace(tzinfo=UTC)',
        "tabela.rename({'a': 'b'})",
        'tabela.rename(columns=nomes)',
        'from datasus_gateway_core import FileCache, canonical',
        'import shutil\nshutil.disk_usage(a)',
        "storage.create('sia/x', b'1')",
        'tabular.write_parquet(storage, key, schema, batches)',
        "path.write_text('a')  # fora-do-destino: relatório da execução",
        "open(\n    'x',\n    'w',  # fora-do-destino: temporário\n)",
        'import boto3  # fora-do-destino: baixa do espelho',
    ],
)
def test_reading_the_interface_and_a_declared_exception_pass(project, text):
    assert project({'src/pacote/publicar.py': text + '\n'}, 'gravacao') == []


def test_exception_without_a_reason_does_not_count(project):
    assert len(project({'src/pacote/publicar.py': "path.write_text('a')  # fora-do-destino:\n"}, 'gravacao')) == 1


def test_only_the_package_folder_is_checked_for_writes(project, tmp_path):
    files = {
        'tests/x.py': "path.write_text('a')\n",
        'src/pacote/tests/x.py': "path.write_text('a')\n",
        'scripts/x.py': "open('x', 'w')\n",
    }
    assert project(files, 'gravacao') == []
    assert len(run_checks(tmp_path, ['gravacao'], 'scripts')) == 1
    with pytest.raises(CheckError, match='--codigo'):
        run_checks(tmp_path, ['gravacao'], 'outra')
    assert main(['gravacao', '--raiz', str(tmp_path), '--codigo', 'scripts/']) == 1


_BRONZE_SCHEMA = '{"properties": {"recorte": {}, "originais": {}, "edicao": {}, "cobertura": {}}}'


@pytest.mark.parametrize(
    ('name', 'text', 'reason'),
    [
        ('src/pacote/x.py', 'class Lote(Base):\n    recorte: R\n    originais: list\n    edicao: str\n', 'Lote'),
        (
            'src/pacote/x.py',
            "h = {'contract_version': a, 'recorte': b, 'layout_version': c, 'originais': d}\n",
            'edition_id',
        ),
        ('src/pacote/x.py', 'h = dict(contract_version=a, recorte=b, layout_version=c, originais=d)\n', 'edition_id'),
        ('src/pacote/x.py', "f = ['contract_version', 'layout_version', 'originais', 'recorte']\n", 'edition_id'),
        ('src/pacote/x.py', "f = ('recorte', 'originais', 'layout_version', 'contract_version')\n", 'edition_id'),
        (
            'src/pacote/x.py',
            "f = frozenset({'contract_version', 'layout_version', 'originais', 'recorte'})\n",
            'edition_id',
        ),
        (
            'src/pacote/x.py',
            "h = {k: m[k] for k in ('contract_version', 'recorte', 'layout_version')} | {'originais': p}\n",
            'edition_id',
        ),
        ('tests/fixtures/copia.schema.json', _BRONZE_SCHEMA, 'schema'),
        ('src/pacote/contrato.json', _BRONZE_SCHEMA, 'schema'),
        (
            'src/pacote/camada.py',
            'class Camada(Base):\n    edicao: str\n    partes: list\n    recorte: R\n    camada: str\n    origem: Ref\n',
            'Camada',
        ),
        (
            'docs/layer.schema.json',
            '{"properties": {"edicao":{},"partes":{},"recorte":{},"camada":{},"origem":{}}}',
            'schema',
        ),
    ],
)
def test_own_bronze_contract_is_refused(project, name, text, reason):
    (finding,) = project({name: text}, 'manifesto')
    assert finding.startswith(f'{name}:1: ') and reason in finding


@pytest.mark.parametrize(
    ('name', 'text'),
    [
        ('src/pacote/x.py', 'from datasus_gateway_core.manifest import edition_id\n'),
        (
            'src/pacote/x.py',
            "m = {'contract_version': a, 'recorte': b, 'layout_version': c, 'originais': d, 'cobertura': e}\n",
        ),
        ('src/pacote/x.py', "f = ['contract_version', 'recorte', 'layout_version', 'originais', 'cobertura']\n"),
        ('src/pacote/x.py', "f = ('recorte', 'originais')\nvazia = []\ng = [recorte, originais, a, b]\n"),
        ('src/pacote/x.py', 'class Manifest(TypedDict):\n    files: list\n    generation: str\n'),
        ('tests/test_x.py', "h = {'contract_version': a, 'recorte': b, 'layout_version': c, 'originais': d}\n"),
        ('docs/manifesto.json', '{"recorte": {}, "originais": [], "edicao": "x"}'),
        ('tests/quebrado.json', '{"originais": '),
    ],
)
def test_building_the_manifest_and_other_manifests_pass(project, name, text):
    assert project({name: text}, 'manifesto') == []
