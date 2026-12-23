# Reprodução do estudo #12

Somente dados sintéticos. Execute em checkout isolado do PR de estudo; o Core de produção não recebe PySUS como dependência. Não execute o notebook ExtractSUS nem scripts de mantenedor de espelho.

## Preparação

Use Python 3.12.14/uv e três venvs separados. Instale o Core **do commit** `bbcd66149fef20b6f036fe28f2060d617b568525`; o worktree de estudo tem os mesmos fontes Core. `uv sync --frozen` usa seu lock. Para externos, clone as fontes públicas em diretórios separados e faça checkout detached dos SHAs fixados:

```sh
git clone https://github.com/AlertaDengue/PySUS.git /tmp/audit-pysus-current
git -C /tmp/audit-pysus-current checkout --detach 471fbed0ab6c847a352bd4a1eb6e60af59600ab6
git -C /tmp/audit-pysus-current worktree add --detach /tmp/audit-pysus-101 fda2a296651ebf2e5909af6d96771f14fc4cc1bd
uv venv /tmp/audit-env-current
uv venv /tmp/audit-env-101
uv pip install --python /tmp/audit-env-current/bin/python -r docs/study/results/pysus-current-dependencies.txt
uv pip install --python /tmp/audit-env-current/bin/python --no-deps /tmp/audit-pysus-current
uv pip install --python /tmp/audit-env-101/bin/python -r docs/study/results/pysus-101-dependencies.txt
uv pip install --python /tmp/audit-env-101/bin/python --no-deps /tmp/audit-pysus-101
uv sync --frozen
```

As listas fixam versões resolvidas, não hashes de wheels nem imagem do SO; a reprodução bit a bit do ambiente não está garantida. O PySUS 1.0.1 deste ensaio usa numpy 1.26.4 e pyarrow 19.0.1 por compatibilidade observada de importação. O ensaio não reproduz todo ambiente Colab/ExtractSUS.

## Ensaio e testes

```sh
uv run --frozen python scripts/study/run_benchmarks.py --core-python .venv/bin/python --pysus-101-python /tmp/audit-env-101/bin/python --pysus-current-python /tmp/audit-env-current/bin/python --output /tmp/readers-synthetic.json
uv run --frozen pytest -q tests/study
uv run --frozen pytest -q
uv run --frozen ruff check
uv run --frozen ruff format --check
uv run --frozen mypy
```

O orquestrador define PYSUS_CACHEPATH para temporário, preserva seleção de intérprete venv, usa cinco processos por backend válido e um por dano/exclusão. Um processo com erro antes da medição continua registrado; `null` significa não medido, nunca zero presumido. Timeout individual: 60 s. A saída guarda hashes, tipos e contagens de dados sintéticos, não registros de paciente.

Repro mínimo do truncamento na referência Core (não usar Core corrigido sem registrar outro SHA):

```sh
uv run --frozen python scripts/study/benchmark_readers.py --backend core --rows 4 --damage truncated
```

Resultado observado no baseline: `error=null`, `records=4`, apesar de último registro fisicamente incompleto. O esperado pelo contrato #3 CA03 é rejeição de truncamento. Este script registra a observação; não altera o leitor.

Para repetir a seleção upstream PySUS atual sem rede, no checkout fixado:

```sh
PYSUS_CACHEPATH=/tmp/audit-pysus-cache /tmp/audit-env-current/bin/python -m pytest -q pysus/tests/data/test_dbf_reader.py pysus/tests/data/test_dbf_reader_parity.py pysus/tests/data/test_dbf_validation.py pysus/tests/data/test_dbf_encoding.py pysus/tests/api/test_retry.py pysus/tests/api/test_concurrent.py pysus/tests/api/test_partial.py
```

Não interprete tempos como ranking: 1.0.1 percorre ParquetSet e serializa Parquet; os outros usam saídas em memória distintas. Todos chegam a digest JSON normalizado por latin-1/strip; esse protocolo deliberadamente perde distinções de padding/bytes. RSS é pico do processo incluindo imports; disco no fim não é pico temporário. DNS real bloqueou E01–E08; nenhum substituto sintético encerra esses cenários. Consulte os dois documentos em `docs/study/` para protocolo, matriz, licenças e pendências.
