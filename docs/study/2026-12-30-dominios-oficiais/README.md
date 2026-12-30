# #40 — Edições observadas das referências oficiais

## Escopo e resultado

O mecanismo de domínios entregue no PR #28 valida 10 edições locais e 18 tabelas, abrangendo as 12 dimensões declaradas no core. Cada edição é distribuída no wheel como JSON comprimido, com SHA-256 do original, SHA-256 dos registros, origem documental, versão e data da observação. A carga funciona sem rede e o `Standardizer` exige `study=True` até o aceite rastreável da referência.

| Edição empacotada | Dimensão e quantidade de códigos | Fonte |
|---|---|---|
| `ibge-202612` | UF 27, município 5.571 | API Localidades [estados](https://servicodados.ibge.gov.br/api/v1/localidades/estados) e [municípios](https://servicodados.ibge.gov.br/api/v1/localidades/municipios) observadas em 30/12 e 17/12/2026 |
| `sigtap-202607` | Procedimento 4.997, CID-10 14.242 | TabelaUnificada_202607_v2612221837, arquivo oficial no [catálogo SIGTAP](ftp://ftp2.datasus.gov.br/public/sistemas/tup/downloads/), obtido em 23/12/2026 |
| `competencias-sigtap-20261230` | Competência 228 | Edições AAAAMM presentes na listagem oficial FTP observada em 30/12/2026, evidência [PR #57](https://github.com/jailtoncarlos/datasus-gateway-core/pull/57) |
| `cnes-202607` | CNES 631.973 | Membro `tbEstabelecimento202607.csv` da edição [CNES 202607](ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202607.ZIP), observado em 15/12/2026 |
| `cbo-20261230` | CBO 3.574 | [Estrutura CBO2002](https://www.gov.br/trabalho-e-emprego/pt-br/assuntos/cbo/servicos/downloads/estrutura-cbo.zip) observada em 30/12/2026 |
| `sia-20261230` | Raça/cor 6, instrumento 6, sexo 3 | [Informe técnico julho/2019](ftp://ftp.datasus.gov.br/dissemin/publicos/SIASUS/200801_/Doc/Informe_Tecnico_SIASUS_2019_07.pdf) obtido em 15/09/2026 e [sexo.cnv](https://tabnet.datasus.gov.br/cgi/sia/cnv/sexo.cnv) obtido em 30/12/2026 |
| `sih-20261230` | Raça/cor 6, sexo 3 | `CNV/RACACOR.CNV` e `CNV/SEXO.CNV` em [TAB_SIH.zip](ftp://ftp.datasus.gov.br/dissemin/publicos/SIHSUS/200801_/Auxiliar/TAB_SIH.zip), obtido em 30/12/2026 |
| `sim-20261230` | Raça/cor 6, sexo 3 | [racacor.cnv](https://tabnet.datasus.gov.br/cgi/sim/cnv/racacor.cnv) e [sexo.cnv](https://tabnet.datasus.gov.br/cgi/sim/cnv/sexo.cnv) obtidos em 30/12/2026 |
| `siscan-20261230` | Faixa etária 16, raça/cor 6, sexo 2 | [fetaria.cnv](https://tabnet.datasus.gov.br/cgi/siscan/fetaria.cnv), [Racacor.CNV](https://tabnet.datasus.gov.br/cgi/siscan/Racacor.CNV) e [Sexo.CNV](https://tabnet.datasus.gov.br/cgi/siscan/Sexo.CNV) obtidos em 30/12/2026 |
| `ingestao-g0-20261212` | Estado de ingestão 7 | [Contrato de ingestão G0](https://github.com/jailtoncarlos/public-data-analytics/blob/0f7f7a9f50aa54598832bfe191ba1f6835e620da/docs/contrato-ingestao-v1.md), edição interna normativa do ecossistema observada em 30/12/2026 |

### Semântica da projeção

- UF mantém as siglas canônicas com aliases numéricos do IBGE. Município preserva o código de sete posições e usa a ponte de seis posições já implementada pelo core.
- Procedimento e CID usam os respectivos layouts fixos do arquivo SIGTAP 202607. O CID reflete o catálogo distribuído pelo SIGTAP. A tabela de competência registra as edições de SIGTAP encontradas no catálogo físico. A validação sintática de um período AAAAMM genérico continua disponível no mecanismo.
- O CNES projeta exclusivamente as sete posições de `CO_CNES`. Foram observados 631.973 códigos distintos, nenhum registro sem código canônico. Não há nome de estabelecimento ou pessoa, endereço ou outras colunas. O hash `877ca79392c283fbee5a913a5c84b07e918a1cf121a3660383bd5252e47238db` refere-se aos 298.709.559 bytes do membro CSV; os metadados oficiais da aquisição registraram o ZIP com 734.778.904 bytes, tamanho e MDTM estáveis, CRC32 `51b3d521` para o membro. O recorte é um cadastro da edição, cuja situação operacional em outra data exige consulta temporal apropriada.
- CBO usa os cinco arquivos de hierarquia da estrutura CBO2002, com os pais validados pelo core. Zeros à esquerda são preservados.
- Raça/cor e sexo usam uma edição explícita por sistema. Para raça/cor, `03` no SIA e SIH significa Parda e no SISCAN significa Amarela; `3` no SIM significa Amarela. SIM `9` (Ignorado) é projetado como Sem informação, conforme proposta de conformação das categorias da [Feature #52](https://github.com/jailtoncarlos/public-data-analytics/issues/52). As abreviaturas SIM `Masc`, `Fem` e `Ign` são expandidas. SIH e SIM preservam o alcance dos intervalos explicitamente enumerados em seus CNV. Valores ausentes continuam ausentes. O `Else` aberto do CNV de sexo SISCAN fica fora do domínio explícito; códigos desconhecidos são erros. As adaptações específicas de BPA-C e outras famílias cabem aos especialistas.
- Instrumento corresponde aos seis códigos de origem do manual SIA PA, com rótulo documentado.
- Faixa etária é a tabela de tabulação observada no SISCAN, de 0 a 120 anos. A política para aniversário em 29/02 permanece pendente. Regras clínicas e indicadores de mama requerem aprovação metodológica própria de acordo com o PCDT aplicável.
- Estado de ingestão é uma dimensão do contrato G0 do próprio projeto. `vazio_valido` exige contagem observada zero e aquisição completa. `nao_publicado` representa a situação documental correspondente.

## Reprodução

O script `scripts/study/generate_official_domains.py` contém o registro fixo das origens, o nome esperado de cada original, o instante da observação e o SHA-256 exato. Organize os originais públicos nessas entradas. O membro CNES pode ser obtido do ZIP por extração local. A entrada `datasus-ftp.original` vem da evidência do PR #57. O documento G0 vem do commit fixado acima. O gerador recusa qualquer divergência de bytes antes de projetar a respectiva fonte.

```sh
python scripts/study/generate_official_domains.py /pasta/originais /tmp/domains-replay
for path in src/datasus_gateway_core/references/*.json.gz; do
  cmp "$path" "/tmp/domains-replay/$(basename "$path")"
done
python -m pytest tests/test_packaged_references.py tests/test_domains.py tests/test_glossary.py
```

As entradas comprimidas `.json.gz` são o dado de pacote. `SHA256SUMS` registra os hashes dos artefatos e o conteúdo inclui os hashes dos originais e das linhas canônicas. A aprovação por fonte/edição permanece explícita no próprio contrato.

## Verificação executada

- Replay a partir dos originais conferidos reproduziu as dez edições byte a byte.
- O wheel local contém as dez edições com bytes idênticos. O teste de importação pelo wheel carregou IBGE e resolveu UF por código oficial.
- Testes de domínios, referências empacotadas e glossário: 85 aprovados. Regressão integral offline com sockets localhost habilitados: 1.070 aprovados, um skip previsto do S3 e sete testes de rede excluídos. Ruff e mypy aprovados.

## CA03 — Proposta para apreciação do titular

[Glossário declarativo](glossario-proposta.json) e [CSV OpenMetadata 2.1.0](glossario-openmetadata.csv). Os 18 termos partem do contrato G0, documentação de arquitetura, MVP, schema e tarefas de camadas e domínios. Todos estão com `glossaryStatus=Draft`, à espera da apreciação do responsável. O CSV é reproduzido por `render_glossary_csv` a partir do JSON. A importação remota está fora do escopo.

## CA04 e definição de pronto

A adoção do padrão nas gravações Silver e o registro nos manifestos dependem da coordenação da evolução do manifesto (#51). As referências ainda precisam de aprovação explícita para uso produtivo e de homologação pelos especialistas em suas famílias/fontes. A tag `v0.2.0` aponta para `c2d17a903412a453508db459969e65826fedbb3d` e contém a merge commit `f76a4358a03ae7128027f073ecdbeffc7ef88eaf` do [PR #28](https://github.com/jailtoncarlos/datasus-gateway-core/pull/28), conferida por `git merge-base --is-ancestor`.

## #65 — Representação gzip reproduzível entre versões Python

Em 30/12/2026, a conferência do PR #64 observou divergência do byte OS
(posição 10 do cabeçalho) em `gzip.compress(payload, mtime=0)`. O Python 3.12
pode delegar essa chamada diretamente ao zlib, que grava OS=3 no Linux;
os Python 3.13/3.14 registraram OS=255. O JSON, inclusive a proveniência,
e todos os demais bytes do gzip já eram idênticos.

A geração utiliza `gzip.GzipFile` em memória, com filename vazio, mtime=0,
modo `wb` e nível de compressão 9. Essa API grava o cabeçalho gzip com OS=255,
sem nome de arquivo e sem data de geração. Preserva os bytes da representação
publicada pelo PR #64. Os artefatos e [SHA256SUMS](SHA256SUMS) existentes
continuam correspondendo às dez referências.

| Python | zlib runtime | Geração anterior igual aos arquivos do pacote | OS anterior | Nova geração igual aos arquivos do pacote | OS novo |
|---|---|---:|---:|---:|---:|
| 3.12.13 | 1.2.11 | 0/10 | 3 | 10/10 | 255 |
| 3.13.14 | 1.2.11 | 10/10 | 255 | 10/10 | 255 |
| 3.14.6 | 1.2.11 | 10/10 | 255 | 10/10 | 255 |

Para reproduzir a divergência anterior, descomprimir cada edição publicada e
aplicar `gzip.compress(payload, mtime=0)` no runtime testado. A comparação
dos bytes com a edição publicada, retirando apenas o byte OS, é idêntica
nas dez referências dos três runtimes.

A nova geração foi executada integralmente a partir dos originais locais
hash-verificados, em três diretórios de saída e ambientes com dependências
congeladas (Pydantic 2.14.4). A comparação `cmp` de 30 arquivos regenerados
com os dez artefatos existentes foi aprovada, bem como os SHA-256 de
`SHA256SUMS`. O JSON descomprimido, hashes de origem/registro, versões,
conteúdo e estados de aprovação são os mesmos. Não houve alteração de hash
físico dos artefatos publicados. O ensaio caracteriza o zlib 1.2.11 nos três
Python testados; o teste de igualdade byte a byte também acusa eventual
mudança futura de implementação da compressão.

O novo teste `test_official_reference_generator_reproduces_packaged_gzip`
carrega e valida cada uma das dez referências e chama o gerador real com
suas tabelas; exige OS=255 e igualdade de bytes com o recurso empacotado.
O conjunto focal de referências/domínios/glossário teve 86 testes verdes
em 3.13 e 3.14. A regressão integral em 3.12 (inclui o conjunto focal) teve
1.074 aprovados, um skip previsto e sete testes network desmarcados.
Ruff, formato e mypy aprovados. Um wheel construído localmente contém os
dez recursos byte a byte iguais; importação a partir do próprio wheel
carregou e validou todas as edições com `study=True`, mantendo
`source.approved=False` em todas as tabelas. O uso produtivo e a aprovação
metodológica continuam sujeitos à #40.
