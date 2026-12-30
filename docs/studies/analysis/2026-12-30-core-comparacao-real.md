# Auditoria comparativa real do Core, PySUS e ExtractSUS — #35

**30/12/2026. Resultado independente para apreciação pelo Maestro e decisão de Jailton.** Este estudo acrescenta a observação real solicitada na [Task #35](https://github.com/jailtoncarlos/datasus-gateway-core/issues/35). A [auditoria de 23/12](../../study/auditoria-tecnica-datasus-gateway-core-pysus.md), seu [parecer](../../study/parecer-arquitetural-datasus-gateway-core-pysus.md) e resultados sintéticos permanecem como baselines históricos. [Resultados agregados, origens e hashes](2026-12-30-core-comparacao-real-resultados.json).

O Core e o PySUS atual expandiram os mesmos bytes e produziram a mesma projeção normalizada ordenada de 4.799.730 registros da PA de julho de 2026. Na execução volumosa o Core mediu 50,22 s de expansão e 97,54 s de leitura/digest em fluxo, com pico de processo de 46,8 MiB. PySUS atual mediu 4,50 s e 34,40 s, materializando a projeção e alcançando 4.924,1 MiB de pico de processo. As diferenças de memória e operação importam na escolha de uma implementação. Há ainda duas evidências de integridade: o Core corrigido e PySUS atual rejeitam um registro final cortado, e o PySUS antigo o aceita. O descompressor usado por ambas as versões de PySUS normaliza um byte do cabeçalho ST atual do CNES; a escolha do tratamento explícito no Core continua em #34.

## 1. Revisões, fontes e protocolo

| Código auditado | Revisão fixa | Referências verificadas |
|---|---|---|
| Core v0.2.0 pós #50 | `46d1e9d5507da42b540920770610349098a8f94d` | `transport.py`, `dbc.py`, `storage.py`, `provenance.py`, `zipremote.py`, `manifest.py`, `tabular.py`, `checks.py`; testes de aquisição, validação, cache e ZIP. |
| [PySUS 2.12.4](https://github.com/AlertaDengue/PySUS/tree/471fbed0ab6c847a352bd4a1eb6e60af59600ab6) | `471fbed0ab6c847a352bd4a1eb6e60af59600ab6` | `pysus/data/dbf_reader.py` (`read_dbf_fast`, `validate_dbf`), `pysus/api/extensions.py` (DBC via `pyreaddbc`), `pysus/api/client.py` (`download`, `download_to_parquet`, `LocalFileState`), `pysus/api/ftp/client.py`. |
| [PySUS 1.0.1](https://github.com/AlertaDengue/PySUS/tree/fda2a296651ebf2e5909af6d96771f14fc4cc1bd) | `fda2a296651ebf2e5909af6d96771f14fc4cc1bd` | `pysus/ftp/__init__.py` (`File.download/async_download`), `pysus/data/__init__.py` (`dbc_to_dbf`, `dbf_to_parquet`, `parse_dftypes`), `pysus/data/local.py` (`ParquetSet`). |
| [ExtractSUS](https://github.com/zehgobbes/ExtractSUS/tree/05288afbbb4722488cb9ef004c0ddbd2af19e5ac) | `05288afbbb4722488cb9ef004c0ddbd2af19e5ac` | `ExtractSUS_v1.0.ipynb` lido como JSON. Célula 6 fixa PySUS 1.0.1/numpy 1.26.4; 8 monta Drive; 9 chama PySUS, `to_dataframe`, CSV e limpeza de cache. É interface sobre a versão antiga, com ambiente Colab próprio. A execução foi restrita aos leitores e APIs fixados em venvs de estudo. |

Três ambientes Python 3.12.13 separados, dependências externas das listas resolvidas do estudo anterior e lock do Core no SHA acima. Os decomressores foram `datasus-dbc==0.1.3` no Core e `pyreaddbc==2.0.4` nas duas versões de PySUS. As licenças declaradas do PySUS e ExtractSUS estão nos respectivos arquivos `LICENSE` públicos. A compatibilidade de redistribuição e dependências transitivas requer deliberação específica caso haja adoção. O Core foi medido antes das novas entregas HTTP/inventário/incremental da Feature; as homologações delas são acompanhadas em #52/#53/#54.

O estudo foi conduzido na sessão dev3, em checkout e ambientes isolados dos autores, com acesso ao estudo histórico e aos resultados de tarefas correlatas. Independência operacional, com contexto compartilhado. Nenhum resultado é um parecer externo cego.

Cada tentativa recebe o mesmo DBC fixado pelo SHA-256 e usa área temporária própria. A aquisição fica fora do cronômetro de leitura. São 41 tentativas seriadas, com ordem dos backends aleatorizada por semente 35, três repetições para SIM e PA parte b, uma para os demais casos. A parte a de PA foi comparada somente entre Core e PySUS atual, pois o pipeline 1.0.1 materializa todos os campos via Parquet e a parte b já permite observar esse caminho sob menor carga. Para a parte a foi explicitado o teto de expansão de 2.500 MiB, superior ao padrão de 1 GiB do Core. A amostra contém 4.799.730 registros e DBF declarado de 2.011.088.887 bytes. Não extrapolamos o pipeline antigo da parte b à parte a.

Há duas etapas cronometradas: expansão do DBC para DBF e leitura com projeção de três campos, normalização e digest. As duas últimas versões de PySUS usam o mesmo descompressor; o backend antigo converte o DBF em Parquet e materializa DataFrame antes de projetar, portanto seu tempo inclui trabalho adicional. O Core usa seu leitor DBF em fluxo, com conferência de tamanho expandido, e o PySUS atual materializa a projeção no DataFrame. O digest normaliza texto latino, espaços periféricos e valores numéricos matematicamente equivalentes, guarda a ordem e também um digest de multiconjunto (frequências), e registra tipos/contagens agregadas. O hash físico do DBF é separado dos digests lógicos. Hash igual de projeção é uma prova circunscrita aos campos escolhidos e à normalização declarada.

RSS é o pico do processo incluindo importações. Espaço temporário é o maior valor observado nos endpoints de expansão e pipeline, limite inferior; pico exato não medido. Sem reiniciar cache de SO, sem isolamento da máquina compartilhada e sem determinar diferenças de desempenho por causalidade. As falhas conservam classe/etapa, valores não medidos permanecem ausentes. Nenhuma linha, identificador individual, corpo de microdado ou tabela intermediária integra o estudo versionado.

## 2. E01–E12, evidências e limites

Originais obtidos do FTP oficial em 30/12 ou reusados por hash de originais oficiais da conferência de 23/12, com procedência explícita no JSON. O SINASC 2023 não apareceu no inventário de DNRES; o ano 2022 foi selecionado da lista oficial. Todas as amostras recebidas nesta execução tiveram SIZE/MDTM estáveis e hash computado. A aquisição e a reconstrução das versões históricas são operações distintas.

| Caso | Arquivo/observação | Conclusão observada |
|---|---|---|
| E01 SIM anual | `DORR2023.dbc`, 288.798 bytes, oficial 30/12 | 3.311 registros, DBF físico e projeção ordenada iguais nos três backends; PySUS 1.0.1 converte `CODMUNRES` e `SEXO` em inteiro. |
| E02 SINASC anual | `DNRR2022.dbc`, 641.046 bytes, oficial 30/12 | 13.091 registros, DBF físico e projeção ordenada iguais; mesma transformação de tipo no antigo. |
| E03 SIA PA | `PAPR2607a.dbc` 175.148.807 B e `PAPR2607b.dbc` 6.765.927 B, originais oficiais de 23/12 | Parte a: 4.799.730 registros, DBF e projeção ordenada iguais no Core e PySUS atual. Parte b: 168.345, DBF e multiconjunto iguais nos três; ordem do antigo variou nas repetições devido ao pipeline Parquet. O conjunto de partes foi medido separadamente, não constitui validação semântica da produção PA do período. |
| E04 SIA APAC Oncologia | `AQPR2607.dbc` 2.598.877 B, oficial 23/12 | 34.842 registros, DBF e projeção ordenada iguais nos três. Projeção `AP_CMP/AP_PRIPAL/AQ_ESTADI`; cobertura restrita à amostra AQ. |
| E05 SIH AIH reduzida | `RDPR0801.dbc` 3.206.594 B, oficial 30/12, hash igual à #31 | 51.180 registros, DBF e projeção ordenada iguais. |
| E06 CNES | `STPR0801.dbc` 728.019 B e `STRR2610.dbc` 60.290 B, oficiais 30/12; `LTRR2610.dbc` fixture #34 | ST histórico: 15.996 registros e hashes de projeção iguais. ST recente: 1.437 registros no PySUS, recusa do Core (análise abaixo). LT: 131 registros, hashes físicos e lógicos iguais. |
| E07 SIGTAP | `TabelaUnificada_202607_v2612221837.zip` oficial, 2.149.726 B | ZIP local fixado, 87 membros; `tb_procedimento.txt` 1.688.986 B, CRC `3857bb6f`, SHA igual no Core/`zipfile`. FTP2 real confirmou edição, índice em 37,26 s e membro em 1,32 s com mesmo hash. O caminho de ZIP local PySUS é identificado no código; equivalência de seleção remota não foi demonstrada. |
| E08 republicação histórica | [#31](https://github.com/jailtoncarlos/datasus-gateway-core/issues/31#issuecomment-8220781609), `SPPR2310.dbc` | Espelho e oficial com mesmo tamanho e datas/hashes divergentes, portão de confirmação recusou espelho. Core preserva edições por SHA; caches externos foram inspecionados, sem atribuir a eles a confirmação do core. |
| E09 truncamento/corrupção | Copia de DBF real `DORR2023`, corte controlado dos 8 bytes finais | Core e PySUS atual recusaram; PySUS 1.0.1 retornou 3.311 linhas e digest de projeção igual ao original. A projeção não prova integridade física. ST real documenta variante de terminador, sem alterar original. |
| E10 interrupção | [#36](https://github.com/jailtoncarlos/datasus-gateway-core/issues/36#issuecomment-8220921543) + suítes controladas | Real 307,09 s de transferência longa, resposta final normal; ZIP CNES com quatro esperas de índice, membro sem retentativa. Core em testes locais preserva ponteiro e limpa temporários após falha, recupera controle sob condições explícitas e retoma faixa fixa. Os testes PySUS selecionados de retry/partial passam; falta confronto de interrupção FTP equivalente nas três APIs. |
| E11 cache/reexecução | `LTRR2610.dbc` real em áreas temporárias controladas | Core: uma aquisição local, replay offline sem segundo download, adulteração controlada de cache recusada. Antigo: após ParquetSet, a cópia DBC foi removida; segunda cópia com mutação sintética de mesmo tamanho foi removida, Parquet existente reutilizado. Atual `PySUS.download` reutiliza existência+tamanho na leitura de código; validação comparativa de downloads reais em cache ainda não executada. |
| E12 concorrência | Suítes locais Core/PySUS | Core `extraction_lock` recusa o segundo escritor simultâneo; PySUS atual testes de concorrência e falhas passam. Trava de escrita e controle de paralelismo são capacidades complementares. Sem teste de carga concorrente controlada no servidor oficial. |

## 3. Fidelidade, desempenho e custo de recursos

A tabela usa mediana das três repetições quando houver; nos demais casos, uma medição. A primeira dupla é **expansão + pipeline de leitura/projeção/digest em segundos**. O valor entre parênteses é RSS do processo em MiB, mediana ou única observação. CPU por etapa, tipos observados, bytes e todos os hashes estão no JSON. Não se usou dano em medições de desempenho. Ausência de tempo representa recusa ou cenário não executado.

| DBC (registros) | Core | PySUS atual | PySUS 1.0.1 |
|---|---:|---:|---:|
| DORR2023 (3.311) | 0,076 + 0,079 (26,9) | 0,006 + 0,022 (194,8) | 0,006 + 0,326 (181,3) |
| DNRR2022 (13.091) | 0,171 + 0,236 (26,6) | 0,013 + 0,074 (198,7) | 0,013 + 0,824 (260,0) |
| PAPR2607b (168.345) | 1,889 + 3,377 (29,3) | 0,162 + 1,159 (356,9) | 0,158 + 11,440 (662,6) |
| PAPR2607a (4.799.730) | 50,218 + 97,538 (46,8) | 4,497 + 34,402 (4.924,1) | não executado |
| AQPR2607 (34.842) | 0,676 + 0,710 (26,9) | 0,050 + 0,205 (221,3) | 0,054 + 2,794 (518,5) |
| RDPR0801 (51.180) | 0,901 + 1,330 (31,3) | 0,076 + 0,383 (250,2) | 0,074 + 5,440 (764,4) |
| STPR0801 (15.996) | 0,212 + 0,679 (26,7) | 0,017 + 0,098 (209,0) | 0,016 + 2,972 (613,0) |
| STRR2610 (1.437) | 0,015 + recusa | 0,001 + 0,011 (193,6) | 0,001 + 0,362 (171,0) |
| LTRR2610 (131) | 0,001 + 0,002 (26,7) | <0,001 + 0,003 (192,0) | <0,001 + 0,042 (135,7) |

As amostras válidas de todos os backends comparados possuem hash físico de DBF coincidente, exceto a variante recente do ST cuja diferença foi explicada. Para a projeção da PA parte a, o SHA-256 físico do DBF foi `967e2f4d2ce45b54ca4f8df59f3be2f1a2585532b5b7921bdca2c22ae1d34ad2` e o digest lógico de multiconjunto foi `e9d5e04b468134eb8584863789184bec64ff696fefd1ae9476d989040c713a19` nos dois leitores. A etapa de expansão do PySUS atual foi rápida com `pyreaddbc`; o elevado RSS da leitura vetorizada é compatível com o código que carrega a área bruta do DBF, filtra registros e materializa colunas (`read_dbf_fast`). O Core materializa temporário de aproximadamente 1.917,9 MiB nessa amostra e itera as linhas, mantendo RSS baixo. O tempo do pipeline antigo inclui geração e leitura Parquet e conversão de tipos. O seu multiconjunto igual e a ordem não estável da PA b evidenciam a necessidade de especificar semântica da ordem quando ela fizer parte do contrato.

### Integridade real do ST e truncamento

O ST recente `STRR2610.dbc` (SHA `2572226a43a79368585f58ea0e6a1ff51d9231a9c424b5b1a5046b94d1136aac`) produz DBF de 723.753 bytes pelos dois descompressores. O comparativo byte a byte registrou uma diferença no offset 6.688, último byte do cabeçalho declarado de 6.689: original e `datasus-dbc` retornam `0x00`; `pyreaddbc` retorna `0x0D`. Nenhuma diferença na área física de registros. O Core recusa a variante; os dois PySUS leem 1.437 linhas e digests iguais entre si. [Evidência para CA02/03 da #34](https://github.com/jailtoncarlos/datasus-gateway-core/issues/34#issuecomment-8225992597). A escolha do tratamento permanece pendente. A correção do truncamento da #3 foi demonstrada em DBF derivado de original real; o estudo histórico de 23/12 preserva o achado anterior à correção.

## 4. Auditoria dos consumidores (CA01)

Consulta independente às revisões locais de `origin/main` e aos SHAs de trabalho indicados, procurando importações e pontos de entrada/testes. A cobertura é dos contratos de aquisição, leitura e proveniência; a validação semântica de indicadores segue as Tasks dos especialistas. O código de ANS, Vigitel e PNS/IBGE nos SHAs de trabalho abaixo é identificado separadamente do conteúdo observado em main.

| Consumidor, revisão observada | Uso efetivo e evidência de teste | Pendência/relação |
|---|---|---|
| SIA `b6028c7eccd7` | `source.py` subclass de `FtpTransport`, `datasus_sources`, `reader.py` reexporta `read_dbc`, `catalog.py` usa FTP core, `extractor/acquisition.py`; `test_extractor`, `test_confirmed_lot`, `test_download_limit` | Domínio PA/APAC/SIGTAP, deduplicação e recorte nos especialistas; #37/#91/#92 e Feature aquisição. |
| SIH `a08d457bd166` | `source.py` usa `datasus_sources`, `acquire.py` `FileCache`, `layout.py` descritores, `manifest.py` proveniência; `test_acquire_profile`, `test_fallback`, `test_confirmation_coherence` | AIH domínio e projeção, #22. |
| SIM `fbaf432132d2` | `source.py` usa `FileCache` e fallback, `manifest.py` contrato Bronze/edição v2; `test_manifest_annual`, `test_confirmation_coherence`, `test_network` | Recorte anual, edição preliminar/definitiva, #12/#19. |
| CNES `65c2944d214f` | `cnes/bulk.py` e `extractor/acquisition.py` ainda usam `ftplib`; `rest.py` urllib; core no estudo | #47 migração de aquisição; #34 decisão ST; #65 fonte INCA. |
| Painel-Oncologia `9fefcbb0b24d` | `acquire.py` FileCache, `reader.py` read_dbc, `source.py` FTP, `manifest.py` v2; `test_acquire`, `test_reader`, `test_manifest` | Domínio de caso e tratamento, #26. |
| APS `a506d25e04c6` | `source.py` declara vocabulário de consulta/município; estudos/testes referenciam core | Adaptador e migração #17, fonte #16. |
| IBGE `cfbf64134d02` | `source.py` declara séries e código municipal; estudos/testes referenciam core | PNS migrado em trabalho `e61de6ca7c72`: `ibge_datasource.pns` usa manifesto/armazenamento core; SIDRA `client.py` urllib. #18 migração HTTP. |
| TabNet `ac2e855c1a73` | schema, snapshots e proveniência core; `tabnet_framework/core/utils/request_handler.py` requests/requests-cache/Retry próprios | #104 adoção cliente HTTP; #103 matriz de consultas INCA. |
| Vigitel trabalho `afc8e812187e` | `acquisition.py` urllib para rede, armazenamento/trava/hash core, `compare.py` | #5 adoção HTTP e #4 cobertura. |
| ANS trabalho `c58a5805fa4d` | `acquisition.py` transportes HTTP/FTP core, `catalog.py` urllib, `ftp.py` FTP próprio para listagem | #13 adoção unificada, #3 denominadores SIB. |
| Central `87582f29e48d` | `oficial.py` FTP/faixa ZIP core, urllib para conferência HTTPS; `contracts.py` schema core; `test_contracts_v2/test_gold/test_site_oficial` | PR #157 adota manifesto Bronze; #156 transporte HTTP, #126 manifestação de camada. |
| Medication `5a22cf4069ad` | cliente de rede requests/cache próprio; domínio Anvisa/CMED | Referência de método para #52, fora da comparação direta de DBC do DATASUS. |

## 5. Respostas atualizadas Q01–Q12 e deliberação por capacidade

| Questão | Resultado atualizado e limite |
|---|---|
| Q01 | Core medido oferece aquisição/fallback com SHA, metadados, validação de original/edição, ZIP remoto em fluxo e contrato Bronze/tabular. #31/#36 homologaram FTP/espelho; as entregas HTTP/inventário/incremental futuras são separadas. |
| Q02 | PySUS fornece catálogos, aquisição, conversão DBC e leitura tabular; versão atual tem leitura vetorizada, filtros, SQLite de estado e orquestração. ExtractSUS utiliza o pipeline antigo e interface de seleção/exportação. |
| Q03 | Foram verificadas capacidades do Core e externas em código e testes: 75 focados Core, 132 selecionados PySUS atual, 41 ensaios reais. Amostra de contratos, sem cobertura integral upstream. |
| Q04 | As garantias Bronze são fortes no Core, e a expansão/projeção vetorizada atual foi mais rápida nos caminhos medidos, com RSS maior. A escolha depende da preservação, forma de saída e orçamento de memória de cada componente. |
| Q05 | Faltam deliberação ST, avaliação de dependências/licença em eventual adoção, prova de aquisição FTP concorrente e interrupção equivalente e conferência de domínios completos. |
| Q06 | DBFs válidos da amostra tiveram igualdade física entre descompressores, salvo ST explicado. Projeções comparadas tiveram multiconjuntos iguais; tipos e ordem podem diferir. O contrato cru preserva bytes, os pipelines tabulares interpretam valores. |
| Q07 | Medições da seção 3 registram tempo/CPU/RSS/disco mínimo, fidelidade, truncamento e cache. As diferenças de pipeline e a carga compartilhada limitam inferência geral. |
| Q08 | Piloto candidato de expansão/leitura externa em ambiente de estudo, com testes diferenciais de hash/limite/terminador e adaptação explícita das falhas; aquisição/proveniência e contratos continuam governados pela Feature. |
| Q09 | Manutenção própria exige acompanhar formatos/FTP e validar casos reais; adoção externa agrega pinagem, compatibilidade de tipos, adaptação de guarda de originais e dependências. O ajuste histórico de Arrow/Numpy 1.0.1 continua um exemplo concreto. Horas de manutenção não foram medidas. |
| Q10 | Matriz abaixo apresenta propostas por componente para o titular. A correção de truncamento do Core já se verificou no ensaio real. |
| Q11 | Os consumidores auditados usam contratos distintos e versões fixadas. A adoção de aquisição unificada está em #155 e suas Tasks; mudanças de leitura requerem validação por recorte e metadados, com reprodutibilidade e rollback. |
| Q12 | A alternativa A05 (referência diferencial) já mostrou valor prático. A03/A04 merecem estudo delimitado nos componentes de expansão e leitura, condicionado a decisão explícita e obrigações de distribuição. A02 integral segue sem prova de equivalência dos contratos de preservação. |

| Componente | Proposta para deliberação do responsável |
|---|---|
| FTP/HTTP e fallback | Conservar o contrato de origem/integração/teste homologado em #31/#36. A adoção HTTP/unificação segue #52–#54/#155. |
| Catálogo e seleção | Reuso seletivo das capacidades físicas após conferência do especialista; seleção e completude de domínio continuam no adaptador. |
| Descompressão DBC | Avaliar piloto restrito de desempenho e memória com `pyreaddbc` mantendo hash do DBC original e validando bytes/tamanho/terminador. O caso ST prova transformação real; tolerância requer escolha #34. |
| Leitura DBF/Parquet | Core cru em fluxo para aquisição fiel e baixo RSS. PySUS atual para piloto de materialização/projeção tabular se o orçamento de memória e o contrato de códigos permitirem; manter referência diferencial. |
| Reexecução/edição | Preservar origem e verificação por SHA, distinção de tamanho/edição e atomicidade. A existência do arquivo e seu tamanho isolados não demonstram conteúdo confirmado. |
| ZIP remoto | Manter seleção por índice/faixa, CRC e versão já homologada. APIs ZIP locais são complementares. |
| Concorrência | Combinar controle de paralelismo com exclusão de escritor e manifesto de commit; medir cargas em ambiente controlado antes de dimensionar acesso público. |
| Schema, publicação, interface | Contratos e política semântica do ecossistema permanecem na governança de domínio. ExtractSUS serve de referência de interface; execução integral Colab não foi medida. |

## 6. Reprodução e situação de aceite

Preparar os três intérpretes no SHA e dependências acima, conforme [reprodução histórica](../../../scripts/study/README.md). Os arquivos indicados no [JSON](2026-12-30-core-comparacao-real-resultados.json) devem ser fornecidos em diretório local autorizado, com SHA exato. As origens oficiais de 30/12 foram obtidas com `FtpTransport` (timeout 30, três tentativas), SIZE/MDTM antes/depois e `LimitedReceiver`; os históricos de 23/12 foram copiados do acervo local com hash verificado. Os instrumentos versionados validam o hash da amostra antes de decodificar, e escrevem somente metadados e agregados do experimento.

```sh
python scripts/study/run_benchmarks_real.py \
  --core-python /caminho/core-46d1e9d/.venv/bin/python \
  --pysus-current-python /caminho/pysus-current-env/bin/python \
  --pysus-101-python /caminho/pysus-101-env/bin/python \
  --data-dir /caminho/autorizado/originais \
  --output /tmp/audit35-real.jsonl
```

O modo `--smoke` repetiu a fixture LT nos três ambientes e confirmou 131 linhas, SHA de projeção igual ao ensaio real. Os 41 resultados foram obtidos com a mesma lógica de expansão/projeção/digest; o instrumento publicado acrescenta a verificação prévia do SHA conhecido e a limpeza da raiz do subprocesso. A prova E07 usou `LocalTransport` e `FtpTransport('ftp2.datasus.gov.br', '/public/sistemas/tup/downloads')`, `list_members`, `fetch_member_into` e comparação com `zipfile.ZipFile.open('tb_procedimento.txt')`. Os controles E11 usaram `FileCache.acquire(refresh=False)` após remover a cópia-fonte temporária e `ParquetSet` em diretório temporário exclusivo.

CA01 tem inspeção independente de fontes, consumidores e testes com revisões fixadas. CA02/CA03 têm dados reais, comparações e justificativas dos cenários não equivalentes/impedidos. CA04 apresenta respostas e propostas para apreciação, com as decisões do titular em aberto. CA05 registra o resultado independente para apreciação do Maestro. DoD01 e aceite final requerem deliberação expressa do responsável. A issue #35 permanece aberta. O estudo aditivo não altera leitores, transporte, contratos, configuração ou infraestrutura de produção.
