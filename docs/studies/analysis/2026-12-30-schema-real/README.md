# Schema real e matriz de barramento dos especialistas

Entrega de [core#38](https://github.com/jailtoncarlos/datasus-gateway-core/issues/38), vinculada à [Feature #52 da central](https://github.com/jailtoncarlos/public-data-analytics/issues/52). A declaração física, o perfilador e o gerador de matriz usam os contratos pydantic 2 publicados no core. O formato do contrato permanece na versão 1.0.

## Conjunto real SIA PA

O [modelo pydantic](../../../../examples/sia_pa.py), o [schema declarado](../../../../examples/sia_pa.schema.json) e o [dicionário gerado](../../../examples/sia-pa.md) cobrem as 62 colunas físicas. As três colunas derivadas do especialista (raça/cor conformada e indicadores de coleta) ficam fora do cabeçalho físico. A declaração parte do schema do especialista SIA no commit `b6028c7eccd77350cecf2981a4350b05342f8852` (`docs/source-schemas.json`) e do leiaute público SIA de julho de 2019. Os dois campos posteriores ao leiaute tiveram seus descritores conferidos, mas suas descrições semânticas continuam hipóteses, sem regra de agregação presumida.

O perfilador leu o original oficial PAPR2607b.dbc da evidência G1 preservada pelo integrador, no FTP `SIASUS/200801_/Dados`. A identidade registrada no [manifesto Bronze G1](https://github.com/jailtoncarlos/public-data-analytics/blob/87582f29e48db8e35e068871dde7e9be66a1109e/docs/study/evidencias/g1-202607/edicao-2026-12-21/bronze/pa-202607-partes-a193e925d23b.json) coincide com o SHA-256 medido no ensaio.

| Evidência | Identificação |
|---|---|
| Core | `46d1e9d5507da42b540920770610349098a8f94d` |
| Competência física | PR, 202607, parte b |
| SHA-256 do original | `884acd9d2704f831a3448d270fe870489ef0303f063e3796f8664f69b1900cef` |
| Bytes do DBC | 6.765.927 |
| Linhas lidas | 168.345 |
| Teto de linhas | 1.000.000 |
| Colunas conferidas por tipo, largura e decimais | 62/62 |
| Tempo do perfil final | 106,473 s |
| Pico RSS | 40.872 KiB |

A [evidência da execução](sia-pa-evidence.json) registra o tempo, o pico de memória, o commit, o SHA do schema e os limites. O [perfil agregado](sia-pa-profile.json) registra preenchimento, ausência física e cardinalidade em faixas por coluna, inclusive por instrumento. A chave candidata declarada no SIA para APAC P/S não é única neste arquivo misto. O perfil registrou 167.303 repetições da chave e zero chaves fisicamente vazias. A parte b não trouxe instrumentos P/S, de modo que essa observação não avalia a unicidade da APAC.

| Instrumento declarado | Linhas |
|---|---:|
| A — RAAS domiciliar | 0 |
| B — RAAS psicossocial | 3.231 |
| C — BPA-C | 42.525 |
| I — BPA-I | 122.589 |
| P — APAC principal | 0 |
| S — APAC secundária | 0 |

O preenchimento mede o valor físico que consta da coluna, incluindo códigos sentinela. A ausência clínica e a regra de não coleta no BPA-C dependem da semântica do instrumento. Em particular, preenchimento físico de sexo, raça/cor ou autorização não demonstra disponibilidade de paciente nem chave individual.

O perfilador usa somente categorias oficiais de instrumento para formar os cortes. Nenhum valor de registro, identificador, exemplo, HMAC ou distribuição de valores individuais foi incluído nos artefatos. A política de supressão complementar do core permanece ativa.

## Matriz gerada dos especialistas

A [matriz de barramento](matrix.md) é produzida pelo `render_bus_matrix` a partir das declarações válidas, e o [inventário de origens](matrix-sources.json) registra cada commit, conjunto, fingerprint e lacuna. A única medição anexada à matriz é a do perfil da mesma versão do schema PA físico. Nos demais conjuntos o preenchimento fica «não medido» nesta execução, mesmo quando existe uma medição anterior no especialista.

A coleta considera os dez especialistas/frameworks do tópico Public Data em 30/12/2026, excluídos core, portal e dashboards, além dos novos ANS e Vigitel do plano do INCA. Dos doze repositórios, sete têm 67 declarações válidas na matriz. São 66 projeções das declarações dos especialistas e o exemplo físico PA deste PR.
Uma segunda geração reproduziu os bytes da matriz e do inventário de origens integralmente.

| Especialista | Conjuntos na matriz | Lacuna |
|---|---:|---|
| SIA/SIGTAP | 24 | Inclui exemplo PA físico e metadados legados/derivados do SIA |
| SIH | 4 | Adapter `shared_schema`, competência declarada 202610 |
| SIM | 2 | DO PR 2025 final e 2026 preliminar |
| CNES | 16 | Projeção de schema anterior à migração para o core |
| SISCAN TabNet | 9 | Adapter contextual nativo; sem perfil físico |
| APS | 7 | Projeção de declarações Pydantic publicadas |
| IBGE | 5 | Três schemas SIDRA ainda não declaram D2C, componente da chave: [ibge#19](https://github.com/jailtoncarlos/ibge-datasource/issues/19) |
| Painel-Oncologia | 0 | POBR declara ausência de chave observável: [core#61](https://github.com/jailtoncarlos/datasus-gateway-core/issues/61) |
| PNS, ANS, Vigitel, medicamentos | 0 | Nenhuma declaração DatasetSpec localizada no SHA de main examinado; incorporação/migração pendentes |

A matriz usa explicitamente aliases de dimensão para município, CNES, procedimento, CID-10, idade, raça/cor, instrumento e papéis de tempo. O nome e o nível mais fino originais de cada coluna são preservados. Não está autorizada a junção de códigos brutos de raça/cor, sexo, idade ou município sem a transformação exigida na Feature #52. O tempo de atendimento, processamento, liberação e referência permanece em colunas distintas. As chaves de vínculo de profissionais CNES não representam pessoas atendidas.

A projeção dos schemas legados adapta somente o vocabulário comum e as chaves com correspondência explícita ao nome original. As três chaves SIDRA com D2C ausente são recusadas pelo validador, e o POBR não pode entrar no gerador atual com chave física vazia. As dimensões declaradas desses conjuntos ficam registradas separadamente no inventário de origens. Não foram fabricadas chaves nem alterado o modelo do core para esconder as lacunas. O CA03 integral permanece aberto.

## Reprodução

O diretório de saída conserva somente metadados e agregados. O original deve ser fornecido pelo armazenamento autorizado e não é gravado na worktree.

```bash
uv sync --locked --python 3.13
uv run python examples/sia_pa.py
uv run python -m scripts.study.profile_sia_pa \
  ../../.local/ftp-oficial-2026-12-23/PAPR2607b.dbc \
  docs/studies/analysis/2026-12-30-schema-real
```

Para a matriz, use o checkout local dos especialistas contendo as revisões fixadas em `matrix_specialists.py` e um Python do TabNet com as dependências da revisão ac2e855 já instaladas. A coleta usa `git show` e `git archive` para ler as revisões sem alterar os checkouts, executando os adaptadores existentes; não faz consultas de aquisição. O Python TabNet pode ser preparado em diretório temporário a partir daquele commit e seu `uv.lock`.

```bash
uv run python -m scripts.study.matrix_specialists ../.. \
  docs/studies/analysis/2026-12-30-schema-real \
  --tabnet-python /caminho/do/venv-tabnet/bin/python \
  --profile docs/studies/analysis/2026-12-30-schema-real/sia-pa-profile.json
```

## Tag do core

A tag [v0.2.0](https://github.com/jailtoncarlos/datasus-gateway-core/tree/v0.2.0), commit `c2d17a903412a453508db459969e65826fedbb3d`, já contém o merge do PR #24 (`f3ee3078c9306c531730a6accc068f11806321c9`), comprovado por ancestralidade Git. A instalação no ambiente temporário do TabNet usou o pacote v0.2.0, referência Git v0.2.0, commit c2d17a9, confirmado pelo arquivo de metadados da instalação. A tag satisfaz a publicação da fundação requerida em DoD01. A eventual nova tag desta contribuição é decisão de integração do Maestro.
