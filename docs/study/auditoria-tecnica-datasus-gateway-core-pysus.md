# Auditoria técnica comparativa: Core, PySUS e ExtractSUS

Refs #12. Estudo experimental isolado, 23/12/2026 UTC. Nenhuma alteração de produção ou autorização de arquitetura. [Parecer por capacidade](parecer-arquitetural-datasus-gateway-core-pysus.md).

## Resultado independente e limite de independência

O [resultado independente foi registrado na issue](https://github.com/jailtoncarlos/datasus-gateway-core/issues/12#issuecomment-7976768402) **antes** da apreciação crítica. Um agente separado conduziu o exame em worktree e ambientes próprios, sem preferência arquitetural encomendada. Herdou contexto da sessão: não houve cegamento pleno nem isolamento organizacional. As observações são independentes operacionalmente; não se afirma auditoria externa ou revisão humana concluída.

A evidência não sustenta substituição integral nem superioridade universal. Core preserva originais e oferece contratos estreitos; PySUS atual acrescenta descoberta, conversão e validação DBF úteis, além de muitas funções fora do escopo do Core. A versão 1.0.1 não representa as capacidades atuais. O experimento encontrou truncamento parcial aceito pelo Core e pela 1.0.1 e rejeitado pelo leitor atual; encontrou transformação de códigos na API antiga. Essas observações impedem presumir equivalência. ExtractSUS usa PySUS: não é um terceiro motor de extração independente.

## Baselines fixados e fontes públicas

| Fonte | Identidade fixada | Licença observada |
|---|---|---|
| Core, main | `bbcd66149fef20b6f036fe28f2060d617b568525`, pacote 0.1.0 | Nenhum LICENSE nem declaração de licença no pyproject deste commit; esclarecer antes de redistribuir |
| Core, branch `feat/core-v0.1.0` / head PR #7 | `db2ae0bbb0aaff3e34091ae1ec4025bcac3af399` | Mesma ausência |
| PySUS 1.0.1 | `fda2a296651ebf2e5909af6d96771f14fc4cc1bd` | LICENSE contém GPL v3; pyproject declara GPL |
| PySUS atual observado, 2.12.4 | `471fbed0ab6c847a352bd4a1eb6e60af59600ab6` | LICENSE GPL v3; pyproject declara GPL |
| ExtractSUS | `05288afbbb4722488cb9ef004c0ddbd2af19e5ac`, notebook v1.0 | LICENSE GPL v3; célula 9 explicita GPL v3 ou posterior |

Fontes: [Core](https://github.com/jailtoncarlos/datasus-gateway-core), [PySUS](https://github.com/AlertaDengue/PySUS), [ExtractSUS](https://github.com/zehgobbes/ExtractSUS). Cada referência de arquivo abaixo pertence ao SHA correspondente da tabela, não ao HEAD móvel. Metadados, arquivos examinados e hashes constam em [sources.json](results/sources.json). Não se transplantou código externo.

A consulta ao GitHub mostrou o [PR #7](https://github.com/jailtoncarlos/datasus-gateway-core/pull/7) já integrado, merge `12644289600170191d0bc918e9052318f872dfc8`; a premissa histórica da issue de que estava em revisão está desatualizada. Entre o head do PR e main fixado, só `schema.py`, seu teste e a dependência pydantic diferem em `src/`, `tests/` e pyproject. Transporte, DBF/DBC, ZIP, armazenamento e proveniência são idênticos. Os resultados desses componentes valem para ambos; schema é avaliado somente em main.

Foram lidos AGENTS, README e o snapshot de todas as issues abertas/comentários do Core, com atualização ao vivo da #12 e do PR #7. As propostas #8, #13, #17 e #18 não são capacidades incorporadas ao baseline. Os PRs posteriores não foram fundidos no experimento. Consumidores especialistas não foram auditados individualmente: impactos são derivados dos contratos públicos do Core; equivalência de seus produtos permanece não demonstrada. Nenhum conteúdo de repositório privado integra esta publicação.

## Ambiente e dependências

Python 3.12.14, Linux x86_64/glibc 2.41, cinco CPUs lógicas visíveis; [environment.json](results/environment.json). Máquina compartilhada, sem afinidade de CPU, isolamento de carga ou controle de cache do sistema operacional. Cinco subprocessos por fluxo válido, ordem por implementação, sem aleatorização. Portanto há viés potencial de ordem/carga, e os tempos não permitem alegar causalidade.

Core usa `uv.lock` do baseline, `datasus-dbc==0.1.3`, `dbfread==2.0.7`, pydantic resolvido 2.14.4. PySUS 1.0.1 declara Python >=3.10,<3.14, dbfread 2.0.7, pyreaddbc >=1.1.0, pandas ^2.2.2, numpy >1,<3; foi instalado com numpy 1.26.4. PySUS atual exige Python >=3.11,<3.15, numpy >=2.4.0, pyreaddbc >=2.0.4 e amplia o conjunto de dependências com Arrow, DuckDB, SQLAlchemy, HTTPX e boto3. As versões exatas resolvidas estão em [core-dependencies.txt](results/core-dependencies.txt), [pysus-101-dependencies.txt](results/pysus-101-dependencies.txt) e [pysus-current-dependencies.txt](results/pysus-current-dependencies.txt).

A instalação inicial da 1.0.1 resolveu pyarrow 27, incompatível em importação com numpy 1.26.4 apesar de a resolução aceitar o conjunto. O ensaio utilizou pyarrow **19.0.1** explicitamente; isto é ajuste do ambiente experimental, não correção do projeto externo. O PySUS tenta criar cache na importação; `PYSUS_CACHEPATH` foi direcionado a temporário gravável, sem mudar HOME. O notebook ExtractSUS fixa PySUS 1.0.1/numpy 1.26.4, monta Drive e contém instalação/reinício/remoção de cache: foi lido como JSON, **não executado**. Seu requirements foi inspecionado, mas seu ambiente Colab completo não foi reproduzido.

## Inventário estático rastreável

As referências C pertencem ao Core main fixado, P1 ao PySUS 1.0.1, P2 ao atual e X ao ExtractSUS. Inspeção de componentes relevantes e testes selecionados; não se afirma cobertura integral de todas as APIs ou dos notebooks externos.

| ID | Arquivo e símbolo | Evidência e limite | Testes verificáveis no mesmo SHA |
|---|---|---|---|
| C1 | `src/datasus_gateway_core/transport.py`: `Transport`, `FtpTransport`, `LocalTransport`, `RetryPolicy` | NLST sem wildcard remoto; fnmatch local; MDTM/SIZE; callback de download; REST exato. Só faixa repete no baseline; erros locais OSError podem ser encapsulados como GatewayError. Sem HTTPS/keepalive/retomada de download | `tests/test_transport.py`: `test_listing_filters_and_distinguishes_failure_from_empty`, `test_metadata_reads_mdtm_and_size`, `test_range_returns_exact_bytes_after_short_and_refused_attempts`, `test_missing_file_is_unavailable_and_not_retried` |
| C2 | `dbc.py`: `declared_dbf_size`, `read_dbc`, `read_dbf`, `read_dbf_field_descriptors` | Teto declarado antes de descompactar DBC; temporário limpo; bytes crus e projeção; descritores com decimais. DBF só confere quantidade ao fim, aceita último registro parcial no ensaio. Teto DBC usa declaração e conferência posterior, não orçamento incremental do descompressor | `tests/test_dbc.py`: `test_declared_size_is_bounded_before_decompression_and_named_in_the_error`, `test_corrupted_stream_fails`; `tests/test_dbf_fields.py`: `test_descriptors_preserve_observed_decimals_without_reading_records` |
| C3 | `storage.py`: `FileCache.acquire/cached/acquire_batch`, `atomic_write`, `verify_object`, `extraction_lock` | Original por SHA-256; ponteiro posterior à conferência; fsync; verificação offline; trava POSIX explícita. Acquire não chama a trava automaticamente. Manifesto de lote só ao fim; ponteiros individuais podem mudar antes de falhar o restante | `tests/test_storage.py`: `test_acquire_keeps_immutable_versions_and_offline_checks_hash`, `test_size_announced_by_the_server_must_match`, `test_lock_refuses_a_second_writer`, `test_batch_manifest_is_written_only_after_every_part` |
| C4 | `zipremote.py`: `list_members`, `fetch_member`, `plan_members` | Índice remoto por faixa, métodos 0/8, tamanhos/CRC, limite pela declaração; planejamento por CRC não é identidade criptográfica. ZIP64 recusado; fetch junta saída em memória e abre faixas por bloco | `tests/test_zipremote.py`: `test_index_declares_crc_and_one_member_is_fetched_alone`, `test_crc_mismatch_is_an_error_not_a_warning`, `test_decompression_stops_at_the_declared_size`, `test_zip64_member_is_refused` |
| C5 | `provenance.py`: `SourceFile`, `Listing`, `Batch` | URL/hash/bytes/data UTC/validadores e listagem; sem adaptação F01. CRC está em Member, não SourceFile. Batch.complete compara nomes, não toda a política de publicação | `tests/test_provenance.py`: `test_round_trip_keeps_validators_and_timezone`, `test_batch_is_complete_only_when_listing_and_parts_match` |
| C6 | `schema.py`: `Origin`, `ColumnSpec`, `DatasetSpec` | Pydantic imutável com aliases PT e extra forbid; coleções internas não profundamente congeladas. Fundação declarativa, sem gerador/conferidor/perfilador completo | `tests/test_schema.py`: `test_column_alias_roundtrip_and_immutability`, `test_contract_is_generated_by_pydantic_and_rejects_unknown_fields` |
| P1a | `pysus/ftp/__init__.py`: `File.download`, `async_download`, `Database`; `ftp/databases/*.py` | Catálogos/filtros por sistema; síncrono e aioftp. Cache retorna arquivo/DBF/Parquet existente; download síncrono limpa parcial em exceção; não equivale a edições originais por conteúdo | `pysus/tests/test_ftp.py` (inspeção; não executado, inclui rede) |
| P1b | `pysus/data/__init__.py`: `dbc_to_dbf`, `dbf_to_parquet`, `parse_dftypes`; `data/local.py`: `ParquetSet.to_dataframe` | Conversão DBC via pyreaddbc; DBF em chunks de 30k, Parquet; remoção do original/intermediário; decode latin-1; parse_dftypes converte CODMUNRES e SEXO numéricos em int | Experimento local executou API ParquetSet com fixture sintética; não executou DBC real |
| P2a | `pysus/api/ftp/client.py`: `FTP.connect/download`, `api/ftp/databases.py`: `CNES`, `SIM`, `SINASC`, `SIA`, `SIH` | Descoberta estruturada. FTP usa ftplib e callback; lê SIZE mas download observado não confere igualdade final. Sem evidência de retry decorator/resume HTTP integrados ao FTP | `pysus/tests/api/ftp/test_client.py`, `test_databases.py` (inspeção; não executados) |
| P2b | `api/client.py`: `PySUS.download`, `download_to_parquet`, `LocalFileState`; `api/models.py`: `BaseLocalFile.compute_hash` | Estado persistente e hash local disponível; coluna sha256 existe. Reuso do fluxo download por existência+tamanho; conversão apaga original. Ausência de prova de cache equivalente C3 não significa ausência de hash na biblioteca | `pysus/tests/api/test_client.py`, `test_cache_utils.py` (inspeção, sem execução nesta rodada) |
| P2c | `data/dbf_reader.py`: `validate_dbf`, `read_dbf_fast`, `stream_dbf_fast`, `resolve_encoding`; `api/extensions.py`: `DBF`, `DBC` | Validação estrutural explícita, flags amostradas ou strict; LDID/fallback; vetor/stream; remove NUL e strip. Conversão DBC via pyreaddbc; temporário removido. Não demonstra contrato de teto C2 | `pysus/tests/data/test_dbf_reader{,_parity}.py`, `test_dbf_validation.py`, `test_dbf_encoding.py` executados |
| P2d | `api/retry.py`: `retry`; `api/concurrent.py`: `download_many`; `api/partial.py`: `PartialDownload` | Retry genérico síncrono/async; semáforo; erros retornados na lista; retomada **HTTP** Range. O chamador precisa interpretar falhas parciais; não inferir lote transacional ou retomada FTP | `pysus/tests/api/test_retry.py`, `test_concurrent.py`, `test_partial.py` executados |
| P2e | `api/metadata/{columns,versioning,models}.py`, `api/streaming.py`, `api/extensions.py` | Metadados, versão de schema, Arrow/Parquet e consulta DuckDB complementam materialização tabular. Fingerprint dos nomes não é conferência de todos os tipos/valores reais | `pysus/tests/api/test_metadata_versioning.py`, `test_metadata_columns.py`, `test_streaming.py` (inspeção, não executados) |
| X1 | `ExtractSUS_v1.0.ipynb`, células 5/6/7/8/9 (índice zero): `versao_ok`, `compute_years`, `baixar_dados`; `requirements.txt` | Interface de seleção SIM/SINASC/SINAN/SIA/SIH e exportação CSV/ZIP sobre PySUS 1.0.1. Célula 9 limpa cache fixo e exporta CSV index=True; não é serviço de preservação de originais nem catálogo independente | Sem suíte automatizada identificada no commit; notebook não executado |

## Matriz de equivalência por capacidade

“Superior” restringe-se ao requisito identificado e evidência citada; não pontua a biblioteca inteira. Funcionalidade fora dos arquivos examinados permanece não conclusiva.

| Capacidade/requisito | Core × PySUS 1.0.1 × atual | Classificação e fundamento |
|---|---|---|
| Descoberta por sistema/UF/ano/grupo | Core exige configuração externa; P1/P2 trazem catálogos | Superior no PySUS para conveniência de descoberta (P1a/P2a); complementar aos adaptadores especialistas |
| Transporte substituível local/FTP e faixa exata | Contrato explícito C1; APIs externas distintas | Exclusiva do Core no contrato auditado; equivalência de adaptador não demonstrada |
| Repetição/retomada | C1 repete REST; P2d tem genéricos/HTTP | Complementar; nenhum destes achados prova resiliência FTP completa; #13/#17/#8 seguem relevantes |
| DBC para DBF | datasus-dbc versus pyreaddbc | Sobreposição funcional, equivalência real não conclusiva (E01–E06 bloqueados) |
| Validação DBF truncado | C2/P1b aceitam registro final parcial; P2c rejeita | Superior no atual no requisito estrutural medido; sem inferência sobre todos os tipos DBF |
| Fidelidade de bytes | C2 mantém bytes; P1b/P2c transformam | Superior no Core para preservação de padding/bytes; atual coincide só na projeção normalizada medida; 1.0.1 altera código |
| Original imutável/edições/proveniência | C3/C5 explícitos; P1b e P2b podem remover original | Superior no Core para retenção auditável por conteúdo. SHA local de P2 não basta para declarar mesma política |
| Cache/reexecução | Core confere hash offline; P1 existência/P2 tamanho no download | Superior no Core para integridade offline; custo/benefício de baixar com refresh difere, desempenho inconclusivo |
| ZIP remoto seletivo/CRC | C4 fornece; P2 extensions.Zip é API de arquivo local | Exclusiva do Core no caminho remoto auditado; sem homologação SIGTAP real |
| Concorrência | Trava opt-in C3; P2d semáforo de downloads | Complementar: exclusão de escritor versus paralelismo limitado, requisitos diferentes |
| Parquet, DataFrame e consulta | Core fora de escopo; P1/P2 implementam | Superior no PySUS para conveniência tabular; não substitui preservação Bronze |
| Schema declarado e política analítica | C6 fundação; P2e metadados/versionamento | Complementar; nem um prova schema × dicionário × realidade completo exigido pela #9 |
| Licenciamento/redistribuição | Core sem licença explícita; externos GPL | Não conclusiva a compatibilidade; incorporar depende de esclarecer direitos e distribuição |

## Protocolo e resultados medidos

[benchmark_readers.py](../../scripts/study/benchmark_readers.py) gera DBF exclusivamente sintético, sem aceitar caminho externo. Três campos C (`CODMUNRES`, `LABEL`, `EMPTY`), 10.000 registros, código fictício com zeros, texto latin-1 e espaços. A geração/importações ficam fora de wall/CPU; leitura/conversão e digest JSON normalizado ficam dentro. Saída igual pretendida: sequência ordenada de três strings após latin-1/strip. Não mede leitura pura nem saída Parquet igual em todos. A API 1.0.1 produz Parquet para chegar ao DataFrame; Core e atual não o fazem. O tempo dessa etapa extra é inseparável neste protocolo. O atual materializa DataFrame/lista, enquanto Core itera: também difere o uso de memória.

[run_benchmarks.py](../../scripts/study/run_benchmarks.py) roda processos distintos, cinco repetições válidas e uma por dano/registro excluído. Resultado integral: [readers-synthetic.json](results/readers-synthetic.json), 24 tentativas. O número de chamadas de rede é zero por construção deste ensaio, não instrumentação do FTP real. Nenhum resultado é estimativa de dataset real.

| Pipeline público, fixture 220.130 B | Mediana wall; mínimo–máximo (s) | Resultado normalizado |
|---|---|---|
| Core read_dbf + digest | 0,04980; 0,04391–0,06099 | 10.000; coincide com referência |
| PySUS 1.0.1 ParquetSet → DataFrame + digest | 0,31065; 0,20794–0,44433 | 10.000; diverge, CODMUNRES inteiro |
| PySUS 2.12.4 read_dbf_fast → DataFrame + digest | 0,06926; 0,06390–0,07737 | 10.000; coincide com referência |

Mesma fixture SHA-256 `d63ed6578bf709671cf21b6a5996d145d13d74596460f851f3482ed626b378ff`. Core/atual hash normalizado `1ded9e87e4f837cc052c418d908d20d06e3225ecaa5dec007b3aeecda54ead8a`; antigo `42cd8927c314a275f0c0a2211609cd30942cc22fff5f52c6c633de4f04481111`. Igualdade de hash só é evidência da mesma serialização neste conjunto sintético normalizado, não de registros reais ou dos bytes originais.

CPU por tentativa e RSS máximo do processo estão no JSON. RSS inclui importações e memória anterior ao cronômetro; não é pico incremental do leitor. `retained_bytes_at_end` é tamanho dos arquivos no final, não pico de disco. Pico temporário não foi medido (`null`); CPU por etapa, bytes de rede reais, conexões FTP, decompressão DBC, escalabilidade e manutenção em horas não foram medidos. Não há ranking de tempo/CPU/RAM entre leitores nem extrapolação para SIA volumoso.

### Achados de integridade e fidelidade

1. **Registro final truncado aceito (Core e 1.0.1).** A fixture tem cabeçalho 129 B e registro 22 B; `raw[:-8]` retira EOF e sete bytes finais. `dbfread` ainda produz o último registro e C2 só compara quantidade. No ensaio 10k o hash normalizado permanece igual porque a perda ocorre em padding/vazio; o resultado ilustra por que equivalência normalizada não prova integridade física. Atual: DBFFormatError antes da materialização. Repro mínimo: `--backend core --rows 4 --damage truncated`. Vincular à **#3 CA03**, com teste proposto que corta em cada posição do último registro e exige SourceIntegrityError; preservar EOF opcional conforme formato. Correção deve ser outro trabalho, sem reescrever este baseline.
2. **Terminador danificado.** Byte 128 trocado por NUL. Core levanta UnicodeDecodeError; antigo reporta classe `error` (struct.error); atual DBFFormatError. Proposta adicional à #3: erro de integridade consistente para descritores/terminador inválidos. Nenhum dado truncado deve ser tratado como vazio válido.
3. **Códigos e normalização.** Antigo `parse_dftypes` transforma CODMUNRES em int; atual fast reader entrega strings com strip/NUL removido; Core entrega bytes. Um registro excluído reduz para 9.999 nos três caminhos medidos, com a mesma ressalva de tipos do antigo. Não é cobertura de todos os tipos, memos, LDIDs ou exclusões em arquivos reais.

### E01–E12: estado sem substituir dados reais

| ID | Estado | Evidência e o que falta |
|---|---|---|
| E01 SIM anual menor | Bloqueado real | Catálogos P1/P2 indicam suporte; DNS oficial falhou; nenhum arquivo selecionado/baixado ou hash real |
| E02 SINASC anual | Bloqueado real | Suporte estático; mesma restrição; sem fidelidade anual medida |
| E03 SIA PA volumoso | Bloqueado real | DBF 10k não substitui volume real; falta DBC/tempo/RAM/disco equivalentes |
| E04 SIA APAC Oncologia | Bloqueado real | Grupos AQ/AR no catálogo e notebook; sem aquisição/decodificação real |
| E05 SIH AIH reduzida | Bloqueado real | RD nos catálogos; sem registros reais comparados |
| E06 CNES estabelecimentos | Bloqueado real | CNES ST em P1/P2; notebook X1 não oferece CNES na seleção auditada. Este recorte do notebook é não aplicável, não ausência de suporte PySUS |
| E07 SIGTAP ZIP | Bloqueado real | C4 testado com ZIP sintético. Equivalência de catálogo SIGTAP no PySUS não demonstrada; sem declarar não suporte universal |
| E08 histórico atualizado | Parcial sintético; real bloqueado | `tests/study/test_acquisition_synthetic.py::test_e08_e11_same_size_new_edition_and_offline`: mesmo nome/tamanho, conteúdo novo, duas edições preservadas. Não demonstra republicação histórica DATASUS nem equivalência PySUS |
| E09 truncado/corrompido | Medido sintético DBF | 3 leitores, resultados acima; DBC/ZIP reais permanecem não provados. C4 tem regressões sintéticas próprias |
| E10 conexão interrompida | Parcial sintético | `test_e10_interrupted_download_preserves_pointer_and_cleans_temporary`: callback parcial + TimeoutError preserva anterior e limpa temporário. C1 testa REST falso; P2 selected test_partial é HTTP falso. Sem comparação FTP ponta a ponta |
| E11 reexecução/cache | Parcial sintético | Teste E08/E11 prova refresh=False sem novo download e verificação; C3 suíte cobre hash adulterado. Cache externo inspecionado, sem execução comparativa equivalente |
| E12 aquisição concorrente | Parcial sintético | `test_e12_concurrent_writer_requires_explicit_caller_lock`: dois threads, uma trava aceita/outro recusado. P2 tests/concurrent cobre semáforo/ordem/falha. Não é aquisição concorrente real nem benchmark de throughput |

DNS foi consultado diretamente com timeout, sem contorno: ambos hosts oficiais falharam ([environment.json](results/environment.json)). Bloqueio não é indisponibilidade global do DATASUS. Não se usou espelho como substituto silencioso nem se executou código de mantenedor. A obtenção de arquivos equivalentes e sua publicação segura exige ambiente autorizado com acesso à fonte. Originais devem permanecer fora do Git.

## Testes, reprodução e lacunas

O instrumento tem testes próprios em `tests/study/`; aquisição sintética tem testes separados. Core e instrumento final: consultar [verification.json](results/verification.json). PySUS atual: 132 testes selecionados passaram em 2,78 s, com avisos de configuração pytest e depreciação dateutil; **não** foi executada a suíte upstream integral. Esse resultado não comprova todas as capacidades do PySUS. A seleção de dados usa fixtures locais geradas; não utiliza o DBF real incluído no repositório externo.

Reprodução: [scripts/study/README.md](../../scripts/study/README.md). Use SHAs da tabela, ambientes separados e dependências exatas registradas. O checkout de estudo inclui apenas docs/scripts/testes experimentais. Não instala PySUS como dependência de produção. Uma falha pré-medição é registrada, nunca descartada nem convertida em tempo zero.

CA01–CA03 estão cobertos somente no escopo estático/ambiente declarado; CA04 tem justificativas explícitas; CA05 é parcial, pois faltam arquivos reais e condições equivalentes; CA06/CA07 são análise para revisão; CA08 documenta impacto por contrato, sem auditoria de cada consumidor; CA09 tem registro independente anterior à apreciação e submissão ao responsável, sem aceite presumido. A issue continua aberta. Licença, cegamento pleno, validação real, custo de manutenção e autorização arquitetural permanecem pendentes.

## Apreciação crítica posterior ao resultado independente

A coordenação apreciou o resultado após seu registro. Incorporadas as ressalvas: o antigo inclui Parquet, logo as medianas são de pipelines públicos distintos; normalização deliberada elimina diferenças de bytes; igualdade só vale para a fixture sintética; E01–E08 reais e DBC real continuam não provados; testes upstream selecionados não validam a biblioteca inteira; pico temporário e CPU por etapa faltam. A correção de #3 deve preservar a referência histórica deste estudo. Resultados numéricos foram mantidos sem ajuste para favorecer alternativa. Apreciação técnica do agente coordenador não substitui deliberação de Jailton nem revisão humana independente.
