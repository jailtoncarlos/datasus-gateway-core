"""Configuração de um especialista em TOML, com uma ordem de precedência só (#45).

Do mais forte ao mais fraco: parâmetro, variável de ambiente, arquivo e padrão. O padrão
de um caminho é uma pasta local, para o pacote funcionar sozinho.

Caminho relativo no arquivo vale a partir da pasta do arquivo, e não de onde o comando
roda. Segredo não mora no arquivo: a leitura recusa campo de senha, token ou chave com valor.
"""

import os
import re
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

SETTINGS_FILE = 'settings.toml'
_NAME = re.compile(r'[a-z][a-z0-9_]*')
# Nome sem ambiguidade: até número é segredo. Nos outros, `key_length = 256` é configuração comum.
_PASSWORD_WORDS = frozenset({'senha', 'senhas', 'password', 'passwords', 'passwd', 'pwd', 'pass', 'passphrase'})
_SECRET_WORDS = _PASSWORD_WORDS | {
    *('segredo', 'segredos', 'secret', 'secrets', 'token', 'tokens', 'chave', 'chaves', 'key', 'keys', 'apikey'),
    *('credencial', 'credenciais', 'credential', 'credentials'),
}
# Segredo dentro do valor: usuário no endereço, ou o par `password=…` de uma conexão.
_SECRET_IN_VALUE = re.compile(
    # `ssh://git@servidor` é só o usuário; a chave não está no endereço.
    r'[A-Za-z][A-Za-z0-9+.-]*(?<!ssh)://[^/\s@]+@|ssh://[^/\s@:]*:[^/\s@]+@'
    r'|(?<![A-Za-z])(?i:password|passwd|passphrase|pwd|pass|senha)\s*=\s*(?!(["\'])\1)[^\s;&]'
)


class SettingsError(ValueError):
    """Configuração inválida; a mensagem diz o arquivo e o campo, nunca o valor."""


class SettingOrigin(StrEnum):
    """Nível da precedência que decidiu o valor."""

    PARAMETER = 'parametro'
    ENVIRONMENT = 'ambiente'
    FILE = 'arquivo'
    DEFAULT = 'padrao'


@dataclass(frozen=True)
class Option:
    """Um campo que o especialista aceita na própria tabela do arquivo.

    Attributes:
        key: Nome do campo, em minúsculas com sublinhado.
        default: Valor quando nada foi configurado; `None` deixa o campo sem valor.
        path: O valor é um caminho: `~` é expandido e o relativo fica absoluto. Um endereço
            com esquema, como `s3://`, passa sem mudança.
    """

    key: str
    default: str | None = None
    path: bool = False


@dataclass(frozen=True)
class Setting:
    """Valor decidido e o nível que o decidiu; sem valor, a origem é o padrão."""

    value: str | None
    origin: SettingOrigin


def environment_name(table: str, key: str) -> str:
    """Nome da variável de ambiente de um campo: `cnes` e `datasets_dir` dão `CNES_DATASETS_DIR`."""
    return f'{table}_{key}'.upper()


def local_directory(name: str, environ: Mapping[str, str] | None = None) -> str:
    """Pasta local de fábrica, absoluta: `$XDG_DATA_HOME/<name>` ou `~/.local/share/<name>`."""
    base = (os.environ if environ is None else environ).get('XDG_DATA_HOME', '').strip()
    # A convenção XDG manda ignorar valor relativo.
    root = Path(base) if base and Path(base).is_absolute() else Path.home() / '.local' / 'share'
    return str(root / name)


def load_settings(
    table: str,
    options: Sequence[Option],
    *,
    parameters: Mapping[str, str | os.PathLike[str] | None] | None = None,
    path: str | os.PathLike[str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Setting]:
    """Decide cada campo pela precedência parâmetro, ambiente, arquivo e padrão.

    Args:
        table: Tabela TOML do especialista, como `sia`; é também o prefixo das variáveis.
            Outras tabelas do mesmo arquivo são ignoradas.
        options: Campos aceitos. Campo desconhecido na tabela é erro.
        parameters: Valores dados por quem chama; `None` conta como não informado.
        path: Arquivo TOML. Informado, precisa existir; sem ele, `settings.toml` da pasta
            corrente é lido se existir.
        environ: Variáveis de ambiente; o padrão é o do processo. Variável vazia não conta.

    Raises:
        SettingsError: Nome, arquivo, tipo ou campo inválido, ou segredo no arquivo.
    """
    keys = [option.key for option in options]
    if not _NAME.fullmatch(table) or not all(map(_NAME.fullmatch, keys)) or len(set(keys)) != len(keys):
        raise SettingsError('Tabela ou campo com nome inválido ou repetido.')
    given = {key: value for key, value in (parameters or {}).items() if value is not None}
    if unknown := sorted(given.keys() - set(keys)):
        raise SettingsError(f'Parâmetro desconhecido: {", ".join(unknown)}.')
    environment = os.environ if environ is None else environ
    file = Path(SETTINGS_FILE if path is None else path)
    stored = _read_table(file, table, set(keys), required=path is not None)

    def decide(option: Option) -> Setting:
        key = option.key
        if key in given:
            value = os.fspath(given[key])
            if not isinstance(value, str) or not value.strip():
                raise SettingsError(f'O parâmetro {key} está vazio ou não é texto.')
            return Setting(_resolve(option, value, Path.cwd()), SettingOrigin.PARAMETER)
        if value := environment.get(environment_name(table, key), '').strip():
            return Setting(_resolve(option, value, Path.cwd()), SettingOrigin.ENVIRONMENT)
        if key in stored:
            return Setting(_resolve(option, stored[key], file.absolute().parent), SettingOrigin.FILE)
        default = option.default
        return Setting(default and _resolve(option, default, Path.cwd()), SettingOrigin.DEFAULT)

    return {option.key: decide(option) for option in options}


def secret_fields(document: Mapping[str, object], *, only_values: bool = False) -> list[str]:
    """Campos do documento TOML que guardam segredo com valor, pelo caminho pontuado.

    Conta o texto, sozinho ou em lista, de campo cujo nome tem a palavra senha, token, chave
    ou equivalente em inglês, e o valor que é endereço com usuário ou conexão com
    `password=`. Número só conta nos nomes de senha. Verdadeiro ou falso e texto vazio, que
    serve de modelo, não contam.

    `only_values` ignora o nome do campo e olha só o valor. Serve ao `pyproject.toml` e aos
    outros arquivos de ferramenta, onde `token` ou `key` costuma ser opção, e não segredo.
    """
    return sorted({name for name, value in _leaves(document) if _is_secret('' if only_values else name, value)})


def _is_secret(name: str, value: object) -> bool:
    words = {word.lower() for word in re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+', name)}
    if isinstance(value, str) and value.strip():
        return bool(words & _SECRET_WORDS) or _SECRET_IN_VALUE.search(value) is not None
    return isinstance(value, int | float) and not isinstance(value, bool) and bool(words & _PASSWORD_WORDS)


def _leaves(value: object, name: str = '') -> Iterator[tuple[str, object]]:
    if isinstance(value, Mapping):
        for key, child in value.items():
            yield from _leaves(child, f'{name}.{key}' if name else str(key))
    elif isinstance(value, list):
        for child in value:
            yield from _leaves(child, name)
    else:
        yield name, value


def read_toml(path: Path) -> dict[str, object]:
    """Lê um TOML; o erro diz onde o arquivo quebra, sem repetir o conteúdo."""
    try:
        with Path(path).open('rb') as stream:
            return tomllib.load(stream)
    except UnicodeDecodeError as exc:
        raise SettingsError(f'{path}: o arquivo não é UTF-8.') from exc
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f'{path}: TOML inválido: {exc}') from exc
    except OSError as exc:
        raise SettingsError(f'{path}: não foi possível ler: {exc.strerror}.') from exc


def _read_table(path: Path, table: str, keys: set[str], *, required: bool) -> dict[str, str]:
    if not path.exists() and not required:
        return {}
    document = read_toml(path)
    if secrets := secret_fields(document):
        raise SettingsError(f'{path}: segredo não fica no arquivo de configuração: {", ".join(secrets)}.')
    values = document.get(table, {})
    if not isinstance(values, dict):
        raise SettingsError(f'{path}: [{table}] deveria ser uma tabela.')
    if unknown := sorted(values.keys() - keys):
        raise SettingsError(f'{path}: campo desconhecido em [{table}]: {", ".join(unknown)}.')
    for key, value in values.items():
        if not isinstance(value, str) or not value.strip():
            raise SettingsError(f'{path}: {table}.{key} está vazio ou não é texto.')
    return values


def _resolve(option: Option, value: str, base: Path) -> str:
    value = value.strip()
    if not option.path or '://' in value:
        return value
    try:
        return str((base / Path(value).expanduser()).resolve())
    except RuntimeError as exc:
        raise SettingsError(f'{option.key}: a pasta de usuário do caminho não existe.') from exc
