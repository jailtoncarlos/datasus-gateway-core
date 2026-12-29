"""Checagens das decisões de arquitetura que cada repositório roda na própria CI.

    python -m datasus_gateway_core.checks configuracao

Sai com 0 se nada foi achado, 1 se há achado e 2 se não havia o que conferir ou o pedido é
inválido. Um repositório vazio, ou uma pasta errada, nunca passa em silêncio.

A checagem lê o texto dos arquivos e não importa nem executa o projeto conferido.
"""

import argparse
import ast
import re
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from datasus_gateway_core.settings import SettingsError, read_toml, secret_fields

_SKIPPED = frozenset({'.git', '.venv', 'venv', 'node_modules', 'build', 'dist', '__pycache__'})


class CheckError(ValueError):
    """Não dá para conferir: pasta errada, sem arquivo Python ou arquivo ilegível."""


@dataclass(frozen=True, order=True)
class Finding:
    """Um desvio da decisão, no arquivo e na linha onde está."""

    path: str
    line: int
    message: str

    def __str__(self) -> str:
        """Formato `arquivo:linha: motivo`, que editores e o GitHub reconhecem."""
        return f'{self.path}:{self.line}: {self.message}'


@dataclass(frozen=True)
class Project:
    """Arquivos de um repositório: os que o Git versiona ou, fora do Git, os da pasta."""

    root: Path
    files: tuple[str, ...]

    @classmethod
    def load(cls, root: Path) -> 'Project':
        """Lista os arquivos do repositório; recusa pasta sem nenhum módulo Python."""
        root = Path(root).resolve()
        if not root.is_dir():
            raise CheckError(f'{root} não é uma pasta.')
        files = tuple(sorted(_versioned(root) or _walk(root)))
        if not any(name.endswith('.py') for name in files):
            raise CheckError(f'{root} não tem arquivo Python: nada foi conferido.')
        return cls(root, files)

    def modules(self) -> Iterator[tuple[str, ast.Module]]:
        """Cada módulo Python e a árvore dele."""
        for name in self.files:
            if name.endswith('.py'):
                try:
                    yield name, ast.parse((self.root / name).read_bytes(), filename=name)
                except (SyntaxError, ValueError, OSError) as exc:
                    raise CheckError(f'{name}: não foi possível ler o módulo.') from exc


def _versioned(root: Path) -> list[str]:
    command = ['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others', '--exclude-standard']
    try:
        output = subprocess.run(command, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return [name for name in output.decode('utf-8', 'surrogateescape').split('\0') if (root / name).is_file()]


def _walk(root: Path) -> list[str]:
    paths = (path.relative_to(root) for path in root.rglob('*') if path.is_file())
    return [path.as_posix() for path in paths if not _SKIPPED & set(path.parts)]


_YAML_SETTINGS = re.compile(r'(?:settings|config(?:uracao)?)\.ya?ml|\bconf(?:ig)?/[\w./-]+\.ya?ml', re.IGNORECASE)
_SETTINGS_FILE = re.compile(r'(?:settings|config(?:uracao)?)(?:[._-][\w.-]+)?\.(?:toml|ya?ml)')
_SETTINGS_FOLDERS = frozenset({'conf', 'config', 'configuracao'})
_TOOL_TOML = frozenset({'pyproject.toml', 'ruff.toml', 'uv.toml'})
_SETTINGS_MODULE = frozenset({'settings', 'config', 'configuration', 'configuracao'})


def check_settings(project: Project) -> list[Finding]:
    """A configuração é TOML, sem segredo no arquivo versionado (#45).

    Olha só a configuração. Um módulo que usa YAML para outra coisa, como os ativos do
    Superset, passa: ele só reprova se citar um arquivo de configuração em YAML ou se for o
    próprio módulo de configuração (`config.py`, `settings.py`).

    Quem lê o TOML não importa: um repositório pode ter leitor próprio, com arquivo de outro
    nome, como `tabnet.toml`. Por isso o segredo é procurado em todo TOML. No de ferramenta, como
    o `pyproject.toml`, conta só o valor, como um endereço com usuário e token.
    """
    found = []
    for name in project.files:
        tool = _is_tool(name)
        if not tool and not _is_settings(name):
            continue
        if not name.lower().endswith('.toml'):
            found.append(Finding(name, 1, 'configuração em YAML; a decisão é TOML'))
            continue
        try:
            secrets = secret_fields(read_toml(project.root / name), only_values=tool)
        except SettingsError as exc:
            raise CheckError(str(exc)) from exc
        found.extend(Finding(name, 1, f'segredo com valor no arquivo versionado: {field}') for field in secrets)
    for name, tree in project.modules():
        imports = [line for node in ast.walk(tree) if (line := _imports(node, 'yaml', 'ruamel'))]
        if not imports:
            continue
        cited = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and _YAML_SETTINGS.search(node.value)
        ]
        if cited or Path(name).stem in _SETTINGS_MODULE:
            found.append(
                Finding(
                    name,
                    imports[0],
                    'lê configuração com YAML; a decisão é TOML, com `load_settings` do core ou leitor próprio',
                )
            )
    return found


def _is_tool(name: str) -> bool:
    *folders, file = name.lower().split('/')
    return file in _TOOL_TOML and 'tests' not in folders


def _is_settings(name: str) -> bool:
    *folders, file = name.lower().split('/')
    if '.github' in folders or not file.endswith(('.toml', '.yaml', '.yml')):
        return False
    if _SETTINGS_FILE.fullmatch(file) or (folders and folders[-1] in _SETTINGS_FOLDERS):
        return True
    return file.endswith('.toml') and file not in _TOOL_TOML and not file.startswith('.') and 'tests' not in folders


def _imports(node: ast.AST, *packages: str) -> int:
    """Linha do nó que importa um dos pacotes, ou zero."""
    if isinstance(node, ast.Import):
        names = [alias.name for alias in node.names]
    elif isinstance(node, ast.ImportFrom) and node.level == 0:
        names = [node.module or '']
    else:
        return 0
    found = any(name == package or name.startswith(package + '.') for name in names for package in packages)
    return node.lineno if found else 0


CHECKS: dict[str, Callable[[Project], list[Finding]]] = {'configuracao': check_settings}


def run_checks(root: Path, names: Sequence[str]) -> list[Finding]:
    """Roda as checagens pedidas e devolve os achados em ordem de arquivo e linha."""
    project = Project.load(root)
    return sorted({finding for name in names for finding in CHECKS[name](project)})


def main(argv: Sequence[str] | None = None) -> int:
    """Linha de comando; devolve o código de saída."""
    parser = argparse.ArgumentParser(prog='python -m datasus_gateway_core.checks', description=__doc__.split('\n')[0])
    parser.add_argument('checagens', nargs='+', choices=sorted(CHECKS), help='o que conferir')
    parser.add_argument('--raiz', type=Path, default=Path(), help='pasta do repositório; o padrão é a corrente')
    args = parser.parse_args(argv)
    try:
        findings = run_checks(args.raiz, args.checagens)
    except CheckError as exc:
        print(exc, file=sys.stderr)
        return 2
    for finding in findings:
        print(finding)
    print(f'{len(findings)} achado(s) em: {", ".join(args.checagens)}.', file=sys.stderr)
    return 1 if findings else 0


if __name__ == '__main__':
    raise SystemExit(main())
