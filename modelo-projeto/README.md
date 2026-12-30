# Modelo de projeto especialista — #10 e #39

A pasta evolui junto com o core. O renderizador cria uma estrutura nova
sem rede, com o lock resolvido para a tag padrão `v0.2.0`
(commit `c2d17a903412a453508db459969e65826fedbb3d`).

```sh
python modelo-projeto/render.py example-datasource /tmp/example-datasource
cd /tmp/example-datasource
uv lock --check
uv sync --frozen --group dev
uv run --frozen python scripts/export_dictionary.py
uv run --frozen ruff check
uv run --frozen ruff format --check
uv run --frozen mypy
uv run --frozen pytest
```

Distribuição usa `nome-datasource`; pacote Python usa `nome_datasource`. Os dois
casos antigos, `sia_gateway` e `cnes`, estão registrados no
[ADR 0002](../docs/adr/0002-modelo-projeto.md).

A estrutura traz Python 3.12, hatchling, `src/`, `py.typed`, pydantic 2 pelo core,
metadados comuns, scripts de geração, ruff/mypy/pytest e workflow conferido byte
a byte com o core. A suíte do projeto compara schema, dicionário versionado e
cabeçalho de uma fixture DBF sintética independente do schema.

## Adoção

1. Projeto novo: renderizar em pasta nova/vazia, declarar fonte/grão/leiaute
   oficial, substituir o exemplo `H` e registrar rastreabilidade.
2. Verificar a tag imutável que contém as APIs necessárias. O core é público:
   a instalação por `git+https` não pede chave.
3. O lock padrão fixa as dependências comuns. Ao optar por outra tag publicada,
   usar `--core-tag vX.Y.Z` e resolver `uv lock` para ela; o renderizador omite
   o lock da tag padrão nesse caso. Para atualizar o modelo padrão, resolver
   o lock a partir de um projeto de referência, trocar apenas o nome editable
   por `@PROJECT@` no template e executar a verificação completa.
4. Gerar e versionar o dicionário e o lock. Executar os comandos de verificação
   acima; a CI já executa a conferência pelo pytest. Rede de fonte somente
   nos testes opt-in `network`.
5. Projeto existente: inventariar API/testes/PRs antes; migrar dependências e
   configuração sem apagar implementação do usuário. Só então retirar setup.py,
   requirements*.txt, pylint, black, flake8 e isort que tenham sido substituídos.

O gerador e conferidor da #9 precisam estar contidos na tag adotada. O estudo de
[homologação da #39](../docs/study/2026-12-30-modelo-projeto/README.md) registra
as provas da tag, do lock e da CI privada. A publicação de nova tag e a adoção
em cada especialista seguem a governança do projeto.
