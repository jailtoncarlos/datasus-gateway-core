# Instrumentação sintética dos leitores — protocolo v2

Refs #12. Incremento experimental isolado: não altera o parecer arquitetural, o código de produção ou os resultados v1. Todos os arquivos de entrada foram gerados do zero; nenhum dado real foi lido.

## Protocolo e rastreabilidade

São 24 tentativas em processos novos: cinco repetições válidas de 10.000 registros por backend e uma tentativa de cada variante truncada, terminador alterado e registro excluído. A fixture válida tem 220.130 bytes; seu SHA-256 é `d63ed6578bf709671cf21b6a5996d145d13d74596460f851f3482ed626b378ff`. A ordem dos backends é fixa, sem aleatorização, controle de cache frio/quente ou isolamento do custo de instrumentação.

Fontes e versões: [proveniência v2](results/readers-synthetic-v2-provenance.json). Evidência integral, somente métricas, hashes, tipos e classes de erro: [24 tentativas](results/readers-synthetic-v2.json). O instrumento tem SHA-256 `65c40ec2851a303dd66a4cdc13b0dd17a11102466a4ef7e2e642b59c110c4409`. O runner recebeu depois da coleta apenas a guarda contra resultado JSON estruturalmente inválido; os hashes dos dois runners estão registrados. A coleta válida não foi repetida ou atribuída a outro instrumento.

O Core usa o código histórico `bbcd66149fef20b6f036fe28f2060d617b568525`, medido quando a branch de auditoria ainda o continha; para repetir, use um checkout separado desse commit, como em `scripts/study/README.md`. Correções posteriores da leitura DBF são outro trabalho: sua ausência neste experimento não é regressão nova do código atual. PySUS 1.0.1 e 2.12.4 permanecem nos commits fixados no inventário original. Metadados de ambiente foram conferidos novamente, sem resolver dependências nem garantir reprodutibilidade binária.

## CPU e tempo observado

A CPU é do processo do pipeline, incluindo suas threads nativas, e exclui o processo monitor. O total inclui a instrumentação entre etapas; não é a soma idealizada de custos puros. Importações, geração da fixture e digest de referência ficam fora do relógio do pipeline. Cada linha abaixo resume somente suas cinco tentativas válidas, em segundos. MAD é a mediana dos desvios absolutos em relação à mediana. As medianas das etapas são calculadas separadamente e não devem ser somadas para reproduzir a mediana do total. Não se calculou teste de superioridade ou ranking.

| Pipeline / medida | Mediana (s) | MAD (s) | Mínimo (s) | Máximo (s) |
|---|---:|---:|---:|---:|
| core · CPU total | 0.067245 | 0.005925 | 0.058912 | 0.099053 |
| core · tempo total | 0.071041 | 0.007311 | 0.061414 | 0.099059 |
| core · CPU read_materialize | 0.031736 | 0.003022 | 0.017476 | 0.054888 |
| core · CPU normalized_digest | 0.037394 | 0.005858 | 0.029103 | 0.045525 |
| pysus-101 · CPU total | 0.174872 | 0.016840 | 0.158032 | 0.272309 |
| pysus-101 · tempo total | 0.187299 | 0.029314 | 0.157986 | 0.271818 |
| pysus-101 · CPU dbf_to_parquet_constructor | 0.073622 | 0.014017 | 0.059605 | 0.144592 |
| pysus-101 · CPU parquet_to_dataframe_and_type_parse | 0.045840 | 0.004981 | 0.037403 | 0.051908 |
| pysus-101 · CPU dataframe_to_records | 0.024567 | 0.001594 | 0.021591 | 0.026514 |
| pysus-101 · CPU normalized_digest | 0.033795 | 0.001006 | 0.032789 | 0.045855 |
| pysus-current · CPU total | 0.068510 | 0.003035 | 0.065475 | 0.087036 |
| pysus-current · tempo total | 0.071962 | 0.006489 | 0.065473 | 0.087031 |
| pysus-current · CPU read_dataframe | 0.012087 | 0.002295 | 0.008758 | 0.020789 |
| pysus-current · CPU dataframe_to_records | 0.024852 | 0.003538 | 0.021119 | 0.037337 |
| pysus-current · CPU normalized_digest | 0.033231 | 0.000051 | 0.032070 | 0.033523 |

As APIs são distintas: Core materializa uma lista de bytes antes de normalizar; PySUS atual lê DataFrame e o converte em registros; PySUS 1.0.1 constrói Parquet, relê e converte tipos antes de normalizar. A materialização do Core muda o perfil de memória em relação ao streaming v1. Comparar estes tempos como leitores intercambiáveis ou com as medianas históricas v1 seria incorreto.

## Armazenamento temporário e memória

O monitor observa somente a árvore temporária própria de cada tentativa, com intervalo nominal de 2 ms e observações nos extremos de cada etapa. Não houve amostragem global do disco. O máximo lógico observado inclui o arquivo de entrada; o campo adicional é apenas esse máximo menos o tamanho original, limitado a zero. Ele não conta todos os arquivos temporários possíveis quando o original é removido. O máximo de blocos alocados amostrado tem semântica do sistema de arquivos e não é somado ao lógico.

`temporary_peak_bytes` permanece `null` em todas as tentativas: arquivos transitórios podem nascer e desaparecer entre amostras. Os valores observados são limites inferiores, não picos exatos. A observação não prova ausência de efeitos externos de bibliotecas fora da árvore configurada. RSS é o máximo global do processo, incluindo importações; não é pico por etapa ou memória incremental. O monitor pode afetar I/O e escalonamento mesmo com sua CPU fora do processo medido.

| Backend · cinco válidas | Máximo lógico observado: mediana (bytes) | Faixa observada (bytes) | RSS global: mediana (KiB) |
|---|---:|---:|---:|
| core | 220130 | 220130–220130 | 23692 |
| pysus-101 | 220217 | 220134–220389 | 132420 |
| pysus-current | 220130 | 220130–220130 | 203852 |

## Fidelidade e falhas mantidas

Core e PySUS atual entregaram 10.000 registros e o digest normalizado esperado nas cinco válidas. Isso só compara a representação após latin-1/strip: não prova equivalência dos bytes crus, tipos ou dados reais. PySUS 1.0.1 continuou transformando o código sintético em inteiro; suas cinco saídas têm digest diferente. O resultado foi mantido como diferença observada, sem corrigir fonte ou forçar igualdade.

| Backend | Variante | Classe de erro | Registros observados |
|---|---|---|---:|
| core | truncated | nenhuma | 10000 |
| core | terminator | UnicodeDecodeError | não medido |
| core | deleted | nenhuma | 9999 |
| pysus-101 | truncated | nenhuma | 10000 |
| pysus-101 | terminator | error | não medido |
| pysus-101 | deleted | nenhuma | 9999 |
| pysus-current | truncated | DBFFormatError | não medido |
| pysus-current | terminator | DBFFormatError | não medido |
| pysus-current | deleted | nenhuma | 9999 |

Erros são classes, sem mensagens arbitrárias, stdout/stderr ou variáveis do ambiente. `error` é o nome da classe `struct.error`, não um diagnóstico específico inventado. As tentativas truncadas aceitas pelo Core histórico e pela API antiga permanecem no arquivo; nenhuma evidência foi descartada para obter sucesso.

## Limites e critérios abertos

Esta entrega cobre instrumentação e recursos de um DBF sintético, não DBC, transporte, arquivos DATASUS, concorrência produtiva ou os cenários E01–E08 reais. Não houve nova consulta DNS/FTP nem mudança da decisão de licenciamento/arquitetura. A parte de CA05 sobre recursos ganhou evidência; o CA completo, cenários reais, apreciação do responsável e aceite final continuam abertos. Não há autorização de merge, tag ou release.

Para repetir, siga a seção v2 de [scripts/study/README.md](../../scripts/study/README.md). Os scripts/resultados v1 permanecem intactos e não são substituídos por esta versão.
