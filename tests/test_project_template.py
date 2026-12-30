"""Modelo de projeto: ferramentas, lock da tag e referências locais."""

import ast
import importlib.util
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('project_renderer', ROOT / 'modelo-projeto/render.py')
renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renderer)


def test_template_has_core_tool_parity_and_immutable_tag_reference(tmp_path):
    destination = tmp_path / 'new'
    renderer.render_project(destination, 'example-datasource')
    core = tomllib.loads((ROOT / 'pyproject.toml').read_text())
    output = tomllib.loads((destination / 'pyproject.toml').read_text())
    assert output['project']['requires-python'] == '>=3.12'
    assert output['project']['name'] == 'example-datasource'
    assert output['tool']['ruff'] == core['tool']['ruff']
    assert output['tool']['mypy'] == core['tool']['mypy']
    assert output['tool']['pytest'] == core['tool']['pytest']
    # O modelo leva só as ferramentas comuns; dependência de teste própria do core não passa adiante.
    shared = [item for item in core['dependency-groups']['dev'] if item.startswith(('mypy', 'pytest', 'ruff'))]
    assert len(shared) == 3
    assert output['dependency-groups'] == {'dev': shared}
    assert output['build-system'] == core['build-system']
    assert output['tool']['hatch']['build']['targets']['wheel']['packages'] == ['src/example_datasource']
    # O core é público: instalar por HTTPS dispensa chave no CI do especialista.
    assert (
        'datasus-gateway-core @ git+https://github.com/jailtoncarlos/datasus-gateway-core.git@v0.2.0'
        in output['project']['dependencies']
    )
    assert (destination / '.github/workflows/verificacao.yml').read_bytes() == (
        ROOT / '.github/workflows/verificacao.yml'
    ).read_bytes()
    assert (destination / 'src/example_datasource/py.typed').exists()
    lock = tomllib.loads((destination / 'uv.lock').read_text())
    assert lock['requires-python'] == output['project']['requires-python']
    packages = {entry['name']: entry for entry in lock['package']}
    assert packages['example-datasource']['source'] == {'editable': '.'}
    assert packages['datasus-gateway-core']['source']['git'] == (
        'https://github.com/jailtoncarlos/datasus-gateway-core.git?rev=v0.2.0#c2d17a903412a453508db459969e65826fedbb3d'
    )
    assert packages['pydantic']['version'].startswith('2.')
    assert {'ruff', 'mypy', 'pytest'} <= packages.keys()


def test_another_tag_requires_its_own_lock(tmp_path):
    destination = tmp_path / 'new'
    renderer.render_project(destination, 'example-datasource', core_tag='v0.1.0')
    assert not (destination / 'uv.lock').exists()
    assert 'git@v0.1.0' in (destination / 'pyproject.toml').read_text()


def test_documentation_has_no_issues_from_other_repositories():
    paths = [ROOT / 'README.md', ROOT / 'docs/adr/0002-modelo-projeto.md']
    paths.extend((ROOT / 'modelo-projeto').rglob('*.md'))
    paths.extend((ROOT / 'modelo-projeto').rglob('*.md.in'))
    for path in paths:
        text = path.read_text()
        shorthand = re.findall(r'(?<![\w/-])([\w.-]+(?:/[\w.-]+)?)#\d+', text)
        links = re.findall(r'github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/\d+', text)
        assert set(shorthand) <= {'datasus-gateway-core', 'jailtoncarlos/datasus-gateway-core'}, path
        assert set(links) <= {'jailtoncarlos/datasus-gateway-core'}, path


def test_rendered_python_parses_and_uses_shared_schema(tmp_path):
    destination = tmp_path / 'new'
    renderer.render_project(destination, 'example-datasource')
    for path in destination.rglob('*.py'):
        ast.parse(path.read_text())
    definition = importlib.util.spec_from_file_location(
        'rendered_schema', destination / 'src/example_datasource/schema.py'
    )
    module = importlib.util.module_from_spec(definition)
    definition.loader.exec_module(module)
    schema = module.declared_schema()
    assert schema.columns[0].origin.kind == 'H'
    assert schema.candidate_key == ('CODE',)
    assert schema.model_dump(by_alias=True)['colunas'][0]['nome_original'] == 'CODE'


def test_render_is_deterministic_and_refuses_overwrite(tmp_path):
    a, b = tmp_path / 'a', tmp_path / 'b'
    renderer.render_project(a, 'example-datasource')
    renderer.render_project(b, 'example-datasource')
    snapshot_a = {path.relative_to(a): path.read_bytes() for path in a.rglob('*') if path.is_file()}
    snapshot_b = {path.relative_to(b): path.read_bytes() for path in b.rglob('*') if path.is_file()}
    assert snapshot_a == snapshot_b
    with pytest.raises(ValueError, match='sobrescrito'):
        renderer.render_project(a, 'another-datasource')
    assert snapshot_a == {path.relative_to(a): path.read_bytes() for path in a.rglob('*') if path.is_file()}


@pytest.mark.parametrize(
    'project,package,tag',
    [
        ('../outside', None, 'v0.1.0'),
        ('Bad Name', None, 'v0.1.0'),
        ('valid-name', '../outside', 'v0.1.0'),
        ('valid-name', 'class', 'v0.1.0'),
        ('valid-name', None, 'main'),
        ('valid-name', None, 'v0.1.0;command'),
    ],
)
def test_invalid_input_creates_nothing(tmp_path, project, package, tag):
    target = tmp_path / 'new'
    with pytest.raises(ValueError):
        renderer.render_project(target, project, package=package, core_tag=tag)
    assert not target.exists()


def test_template_does_not_resolve_dependencies_or_touch_source_files(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError('Renderização não executa rede nem ferramentas externas.')

    import subprocess

    monkeypatch.setattr(subprocess, 'run', refuse)
    renderer.render_project(tmp_path / 'new', 'example-datasource')
    assert not any(path.suffix.lower() in {'.def', '.dbc', '.dbf'} for path in (tmp_path / 'new').rglob('*'))


@pytest.mark.parametrize('package', ['example_datasource', 'a' * 64])
def test_rendered_project_passes_its_actual_lint_and_format_configuration(tmp_path, package):
    import subprocess

    destination = tmp_path / 'new'
    renderer.render_project(destination, 'example-datasource', package=package)
    ruff = str(ROOT / '.venv/bin/ruff')
    # O diretório temporário pode herdar um gitignore global; confira os arquivos gerados.
    files = [str(path.relative_to(destination)) for path in destination.rglob('*.py')]
    subprocess.run([ruff, 'check', *files], cwd=destination, check=True, capture_output=True)
    subprocess.run([ruff, 'format', '--check', *files], cwd=destination, check=True, capture_output=True)


def test_rendered_project_passes_its_actual_type_configuration(tmp_path):
    import subprocess

    destination = tmp_path / 'new'
    renderer.render_project(destination, 'example-datasource')
    result = subprocess.run([str(ROOT / '.venv/bin/mypy')], cwd=destination, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout
