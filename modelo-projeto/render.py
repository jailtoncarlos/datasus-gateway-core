"""Renderizador local determinístico; usa o lock da tag homologada."""

import argparse
import keyword
import re
from pathlib import Path

_PROJECT = re.compile(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*')
_PACKAGE = re.compile(r'[a-z][a-z0-9_]{0,63}')
_TAG = re.compile(r'v[0-9]+\.[0-9]+\.[0-9]+')
# Avança junto com a tag do core: o projeto novo nasce na última publicada.
CORE_TAG = 'v0.2.0'


def render_project(
    destination: Path, project: str, *, package: str | None = None, core_tag: str = CORE_TAG
) -> tuple[Path, ...]:
    """Cria somente uma pasta nova/vazia com nomes validados e tag explícita.

    Não altera projeto existente, configuração global, credenciais ou repositório
    remoto. O lock versionado corresponde à tag padrão. Outra tag exige
    resolução explícita de suas dependências.
    """
    package = package or project.replace('-', '_')
    if (
        not _PROJECT.fullmatch(project)
        or not _PACKAGE.fullmatch(package)
        or keyword.iskeyword(package)
        or package.startswith('_')
        or not _TAG.fullmatch(core_tag)
    ):
        raise ValueError('Nome de distribuição, pacote ou tag inválido.')
    destination = Path(destination)
    if destination.is_symlink():
        raise ValueError('Destino não pode ser um link simbólico.')
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise ValueError('O destino precisa ser novo ou vazio; nada será sobrescrito.')
    root = Path(__file__).with_name('templates')
    replacements = {'@PROJECT@': project, '@PACKAGE@': package, '@CORE_TAG@': core_tag}
    planned: list[tuple[Path, bytes]] = []
    for source in sorted(root.rglob('*.in')):
        if source.name == 'uv.lock.in' and core_tag != CORE_TAG:
            continue
        relative = str(source.relative_to(root))[:-3].replace('PACKAGE', package)
        text = source.read_text()
        for marker, value in replacements.items():
            text = text.replace(marker, value)
        planned.append((destination / relative, text.encode()))
    destination.mkdir(parents=True, exist_ok=True)
    for path, payload in planned:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(payload)
    return tuple(path for path, _ in planned)


def main() -> None:
    """Renderiza sem resolver dependências ou habilitar publicação."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project')
    parser.add_argument('destination', type=Path)
    parser.add_argument('--package')
    parser.add_argument('--core-tag', default=CORE_TAG)
    args = parser.parse_args()
    render_project(args.destination, args.project, package=args.package, core_tag=args.core_tag)
    print('Modelo renderizado. Siga o README para instalar, gerar o dicionário e verificar o projeto.')


if __name__ == '__main__':
    main()
