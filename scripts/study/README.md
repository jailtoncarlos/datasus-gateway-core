# Reprodução do estudo #12

Somente dados sintéticos. Execute em checkout isolado do PR de estudo; o Core de produção não recebe PySUS como dependência. Não execute o notebook ExtractSUS nem scripts de mantenedor de espelho.

## Preparação

Use Python 3.12.14/uv e três venvs separados. Os fontes do Core medidos são os do commit `bbcd66149fef20b6f036fe28f2060d617b568525`, instalados num checkout separado com o lock dele. Não use o ambiente deste diretório como Core: ele acompanha a `main` e já tem correções posteriores, então mediria outro código. Para externos, clone as fontes públicas em diretórios separados e faça checkout detached dos SHAs fixados:

```sh
git worktree add --detach /tmp/audit-core bbcd66149fef20b6f036fe28f2060d617b568525
uv sync --frozen --directory /tmp/audit-core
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
uv run --frozen python scripts/study/run_benchmarks.py --core-python /tmp/audit-core/.venv/bin/python --pysus-101-python /tmp/audit-env-101/bin/python --pysus-current-python /tmp/audit-env-current/bin/python --output /tmp/readers-synthetic.json
uv run --frozen pytest -q tests/study
uv run --frozen pytest -q
uv run --frozen ruff check
uv run --frozen ruff format --check
uv run --frozen mypy
```

O orquestrador define PYSUS_CACHEPATH para temporário, preserva seleção de intérprete venv, usa cinco processos por backend válido e um por dano/exclusão. Um processo com erro antes da medição continua registrado; `null` significa não medido, nunca zero presumido. Timeout individual: 60 s. A saída guarda hashes, tipos e contagens de dados sintéticos, não registros de paciente.

Repro mínimo do truncamento na referência Core (não usar Core corrigido sem registrar outro SHA):

```sh
/tmp/audit-core/.venv/bin/python scripts/study/benchmark_readers.py --backend core --rows 4 --damage truncated
```

Resultado observado no baseline: `error=null`, `records=4`, apesar de último registro fisicamente incompleto. O esperado pelo contrato #3 CA03 é rejeição de truncamento. Este script registra a observação; não altera o leitor.

Para repetir a seleção upstream PySUS atual sem rede, no checkout fixado:

```sh
PYSUS_CACHEPATH=/tmp/audit-pysus-cache /tmp/audit-env-current/bin/python -m pytest -q pysus/tests/data/test_dbf_reader.py pysus/tests/data/test_dbf_reader_parity.py pysus/tests/data/test_dbf_validation.py pysus/tests/data/test_dbf_encoding.py pysus/tests/api/test_retry.py pysus/tests/api/test_concurrent.py pysus/tests/api/test_partial.py
```

Não interprete tempos como ranking: 1.0.1 percorre ParquetSet e serializa Parquet; os outros usam saídas em memória distintas. Todos chegam a digest JSON normalizado por latin-1/strip; esse protocolo deliberadamente perde distinções de padding/bytes. RSS é pico do processo incluindo imports; disco no fim não é pico temporário. DNS real bloqueou E01–E08; nenhum substituto sintético encerra esses cenários. Consulte os dois documentos em `docs/study/` para protocolo, matriz, licenças e pendências.

## Experimental instrumentation v2 (generated DBF only)

The additive `benchmark_readers_v2.py` / `run_benchmarks_v2.py` protocol separates
process CPU, user/system CPU and wall time at public API boundaries. It materializes
Core rows before normalization; this deliberately differs from the streaming v1
pipeline. The old results and scripts remain the historical baseline. These are
three different public pipelines, not a ranking of interchangeable readers.

V2 stages are Core read/materialize then normalized digest; current PySUS
read-to-DataFrame, records conversion then digest; and PySUS1.0.1 ParquetSet
construction (DBF-to-Parquet), Parquet/DataFrame/type conversion, records conversion
then digest. Imports and generated fixture/reference preparation are outside the
pipeline clock. RSS remains the process high-water including imports, not a stage
peak. Normalized digest still discards padding/byte distinctions; the older
pipeline's conversion of the synthetic code to integer remains an observed mismatch.

A separate monitoring process samples only a fresh owned temporary/cache tree and
stage endpoints. `peak_observed_logical_bytes` is a **sampled lower bound**, including
the input and derived files; `peak_observed_additional_bytes` subtracts the original
input size. The independently sampled allocated-byte high-water has filesystem
block semantics. Files may grow and disappear between samples. Therefore
`temporary_peak_bytes` stays `null` and `peak_is_lower_bound` stays true: this is not
an exact temporary peak. The monitor CPU is outside pipeline processCPU, but its
I/O and scheduling can affect wall time. Each trial has its own process group and
temporary root; the runner kills the group on timeout and removes only that root.
No proxy, network, production dataset or external input-data path is needed.

```sh
.venv/bin/python scripts/study/run_benchmarks_v2.py --core-python /tmp/audit-core/.venv/bin/python --pysus-101-python /path/to/env-101/bin/python --pysus-current-python /path/to/env-current/bin/python --rows 100 --smoke --output /tmp/readers-v2-smoke.json
.venv/bin/python scripts/study/run_benchmarks_v2.py --core-python /tmp/audit-core/.venv/bin/python --pysus-101-python /path/to/env-101/bin/python --pysus-current-python /path/to/env-current/bin/python --rows 10000 --repeats 5 --output /tmp/readers-v2.json
.venv/bin/python -m pytest -q tests/study/test_benchmark_readers_v2.py
```

Failures retain only error classes/statuses, never arbitrary backend error text.
A failed or unmeasured value is not zero. V2 does not resolve E01–E08 real-source
coverage, equivalent native representations, licensing, architecture or acceptance.

The runner currently uses a fixed backend order and does not randomize trials.
OS caches are not reset: cold-cache equivalence is not demonstrated. Measurement
and monitoring overhead have not been isolated from these observations.
