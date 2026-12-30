"""Checagens das decisões de arquitetura que cada repositório roda na própria CI.

    python -m datasus_gateway_core.checks configuracao gravacao manifesto

Sai com 0 se nada foi achado, 1 se há achado e 2 se não havia o que conferir ou o pedido é
inválido. Um repositório vazio, ou uma pasta errada, nunca passa em silêncio.

A checagem lê o texto dos arquivos e não importa nem executa o projeto conferido.
"""

import argparse
import ast
import json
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
    code: str = 'src'

    @classmethod
    def load(cls, root: Path, code: str = 'src') -> 'Project':
        """Lista os arquivos do repositório; recusa pasta sem nenhum módulo Python.

        `code` é a pasta do pacote, onde vale a regra de gravação.
        """
        root = Path(root).resolve()
        if not root.is_dir():
            raise CheckError(f'{root} não é uma pasta.')
        files = tuple(sorted(_versioned(root) or _walk(root)))
        if not any(name.endswith('.py') for name in files):
            raise CheckError(f'{root} não tem arquivo Python: nada foi conferido.')
        return cls(root, files, code.strip('/'))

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


_CLIENTS = ('boto3', 'botocore', 'aioboto3', 's3fs')
_SHUTIL_WRITES = frozenset({'copy', 'copy2', 'copyfile', 'copyfileobj', 'copytree', 'move'})
_PARQUET_WRITES = frozenset({'ParquetWriter', 'sink_parquet', 'to_parquet', 'write_table', 'write_to_dataset'})
_MODE = re.compile(r'[rwaxbt+U]{1,4}')
_WAIVER = re.compile(r'#\s*fora-do-destino:\s*\S')


def check_writes(project: Project) -> list[Finding]:
    """O pacote só grava a camada publicada pela interface de armazenamento do core (#43).

    Acusa, no código do pacote, cliente S3 direto, cópia com `shutil`, `open` para gravar,
    `write_text`, `write_bytes`, a troca de nome que põe um temporário no lugar final, Parquet
    gravado por outra biblioteca (#46) e o uso
    de `atomic_write` e `atomic_json` do core, que só servem ao cache de originais. A leitura do código não sabe para onde o caminho aponta:
    gravação que não é da camada, como temporário ou relatório, leva na linha o comentário
    `# fora-do-destino: <motivo>`, que o revisor lê.
    """
    folder = f'{project.code}/'
    modules = [
        (name, tree) for name, tree in project.modules() if name.startswith(folder) and 'tests' not in name.split('/')
    ]
    if not modules:
        raise CheckError(f'Não há módulo Python em {folder}: informe a pasta do pacote em `--codigo`.')
    found = []
    for name, tree in modules:
        lines = (project.root / name).read_text(encoding='utf-8').split('\n')
        shutil = _shutil_names(tree)
        for node in ast.walk(tree):
            if line := _imports(node, *_CLIENTS):
                reason, last = 'usa cliente S3 direto', line
            elif isinstance(node, ast.ImportFrom) and _imports_atomic(node):
                reason, line, last = 'usa a gravação do cache de originais', node.lineno, node.end_lineno or node.lineno
            elif isinstance(node, ast.Call) and (reason := _direct_write(node, shutil)):
                line, last = node.lineno, node.end_lineno or node.lineno
            else:
                continue
            if not any(_WAIVER.search(text) for text in lines[line - 1 : last]):
                found.append(Finding(name, line, f'{reason}; grave pela interface de armazenamento do core'))
    return found


def _imports_atomic(node: ast.ImportFrom) -> bool:
    from_core = node.module in {'datasus_gateway_core', 'datasus_gateway_core.storage'}
    return from_core and any(alias.name in {'atomic_write', 'atomic_json'} for alias in node.names)


def _shutil_names(tree: ast.Module) -> dict[str, str]:
    """Nome usado no módulo e a função do `shutil` que ele chama."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [alias.asname or alias.name for alias in node.names if alias.name == 'shutil']
            names.update({f'{module}.{function}': function for module in modules for function in _SHUTIL_WRITES})
        elif isinstance(node, ast.ImportFrom) and node.module == 'shutil':
            names.update({alias.asname or alias.name: alias.name for alias in node.names})
    return {used: function for used, function in names.items() if function in _SHUTIL_WRITES}


def _direct_write(node: ast.Call, shutil: dict[str, str]) -> str:
    called = ast.unparse(node.func)
    method = node.func.attr if isinstance(node.func, ast.Attribute) else ''
    if called in shutil:
        return f'copia arquivo com `shutil.{shutil[called]}`'
    if method in _PARQUET_WRITES or called in _PARQUET_WRITES:
        return 'grava Parquet sem o escritor fixado do core'
    if method in {'write_text', 'write_bytes'}:
        return f'grava arquivo com `{method}`'
    if called in {'os.replace', 'os.rename', 'os.renames', 'os.link'} or _renames_path(node, method):
        return 'põe arquivo no lugar final com `rename`'
    if called in {'open', 'io.open'} or method == 'open':
        return _opens_to_write(node, method=method == 'open' and called != 'io.open')
    return ''


def _renames_path(node: ast.Call, method: str) -> bool:
    """`Path.replace` tem um argumento e o de texto tem dois; `rename` de tabela recebe dicionário ou nome."""
    single = len(node.args) == 1 and not node.keywords
    return single and method in {'replace', 'rename', 'hardlink_to'} and not isinstance(node.args[0], ast.Dict)


def _opens_to_write(node: ast.Call, *, method: bool) -> str:
    """`open(caminho, modo)` ou `caminho.open(modo)`; no método, o modo pode vir em segundo."""
    named = [keyword.value for keyword in node.keywords if keyword.arg == 'mode']
    candidates = named or (node.args[:2] if method else node.args[1:2])
    for mode in candidates:
        if isinstance(mode, ast.Constant):
            if isinstance(mode.value, str) and _MODE.fullmatch(mode.value) and set(mode.value) & set('wax+'):
                return 'grava arquivo com `open`'
        elif named or not method:
            return 'abre arquivo com `open` num modo que só se conhece ao rodar'
    return ''


_MANIFEST_FIELDS = frozenset({'edicao', 'originais', 'recorte'})
_LAYER_MANIFEST_FIELDS = frozenset({'edicao', 'partes', 'recorte', 'camada', 'origem'})
_EDITION_FIELDS = frozenset({'contract_version', 'layout_version', 'originais', 'recorte'})
# Quem monta o dicionário a partir de uma lista pode deixar `originais` de fora, para ordenar as partes.
_EDITION_LISTS = (_EDITION_FIELDS, _EDITION_FIELDS - {'originais'})


def check_manifest(project: Project) -> list[Finding]:
    """Os contratos Bronze e de camada são os do core (#44 e #51).

    Acusa cópia do JSON Schema em qualquer pasta e, fora dos testes, classe com os campos do
    manifesto e cálculo próprio da identidade da edição. Montar o manifesto é do especialista
    e passa. Reconhece pelos campos, não pelo nome: outro tipo de manifesto não é acusado.
    """
    found = []
    for name in project.files:
        if name.endswith('.json') and (kind := _manifest_schema_kind(project.root / name)):
            found.append(Finding(name, 1, f'cópia do schema do manifesto {kind}; use o do core'))
    for name, tree in project.modules():
        if 'tests' in name.split('/'):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                kind = _manifest_kind(_annotated(node))
                if kind:
                    found.append(
                        Finding(name, node.lineno, f'modelo próprio do manifesto {kind}: {node.name}; use o do core')
                    )
            elif isinstance(node, ast.expr) and _lists_edition(node):
                found.append(
                    Finding(name, node.lineno, 'cálculo próprio da identidade da edição; use `edition_id` do core')
                )
    return found


def _manifest_kind(fields: set[str]) -> str | None:
    if fields >= _MANIFEST_FIELDS:
        return 'Bronze'
    if fields >= _LAYER_MANIFEST_FIELDS:
        return 'da camada'
    return None


def _manifest_schema_kind(path: Path) -> str | None:
    try:
        text = path.read_bytes()
        content = json.loads(text) if b'"edicao"' in text else None
    except (OSError, ValueError):
        return None
    fields = content.get('properties') if isinstance(content, dict) else None
    return _manifest_kind(set(fields)) if isinstance(fields, dict) else None


def _annotated(node: ast.ClassDef) -> set[str]:
    return {
        item.target.id for item in node.body if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
    }


def _lists_edition(node: ast.expr) -> bool:
    if isinstance(node, ast.List | ast.Tuple | ast.Set):
        return {item.value if isinstance(item, ast.Constant) else None for item in node.elts} in _EDITION_LISTS
    return _literal_keys(node) == _EDITION_FIELDS


def _literal_keys(node: ast.expr) -> set[object]:
    """Chaves de um dicionário escrito no código, com `{...}` ou `dict(...)`."""
    if isinstance(node, ast.Dict):
        return {key.value if isinstance(key, ast.Constant) else None for key in node.keys}
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'dict' and not node.args:
        return {keyword.arg for keyword in node.keywords}
    return set()


CHECKS: dict[str, Callable[[Project], list[Finding]]] = {
    'configuracao': check_settings,
    'gravacao': check_writes,
    'manifesto': check_manifest,
}


def run_checks(root: Path, names: Sequence[str], code: str = 'src') -> list[Finding]:
    """Roda as checagens pedidas e devolve os achados em ordem de arquivo e linha."""
    project = Project.load(root, code)
    return sorted({finding for name in names for finding in CHECKS[name](project)})


def main(argv: Sequence[str] | None = None) -> int:
    """Linha de comando; devolve o código de saída."""
    parser = argparse.ArgumentParser(prog='python -m datasus_gateway_core.checks', description=__doc__.split('\n')[0])
    parser.add_argument('checagens', nargs='+', choices=sorted(CHECKS), help='o que conferir')
    parser.add_argument('--raiz', type=Path, default=Path(), help='pasta do repositório; o padrão é a corrente')
    parser.add_argument('--codigo', default='src', help='pasta do pacote, para a gravação; o padrão é src')
    args = parser.parse_args(argv)
    try:
        findings = run_checks(args.raiz, args.checagens, args.codigo)
    except CheckError as exc:
        print(exc, file=sys.stderr)
        return 2
    for finding in findings:
        print(finding)
    print(f'{len(findings)} achado(s) em: {", ".join(args.checagens)}.', file=sys.stderr)
    return 1 if findings else 0


if __name__ == '__main__':
    raise SystemExit(main())
