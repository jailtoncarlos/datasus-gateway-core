# DATASUS Gateway Core

Pacote comum de aquisição dos dados públicos do DATASUS, usado pelos gateways do ecossistema Public Data Analytics (SIA, SIH, SIM e, depois, CNES), para que nenhum deles mantenha código próprio de transporte e leitura.

## Responsabilidade

O pacote oferece o que é comum aos sistemas do DATASUS:

- transporte FTP parametrizável por servidor e diretório, com limite de bytes, cache por SHA-256 e escrita atômica;
- descompactação DBC e leitura DBF com teto de tamanho e checagem de truncamento;
- manifesto e proveniência (URL, hash, data de aquisição e versão de esquema);
- a Tabela Unificada do SIGTAP, que serve SIA e SIH.

Fica fora o que é de cada sistema: famílias de arquivo, leiautes, modelos, regras de negócio e projeções. O pacote não calcula indicadores.

## Módulos (v0.1.0)

| Módulo | O que entrega | Origem |
|---|---|---|
| `transport` | `FtpTransport(host, directory, allowed=…)` com listagem, download, `MDTM`/`SIZE` e leitura por faixa com repetição; `LocalTransport` com o mesmo contrato | `source.py` e `catalog.py` do sia-sus-gateway; `bulk.py` e `extractor/acquisition.py` do cnes-gateway |
| `dbc` | `read_dbc` e `read_dbf` com teto explícito do DBF expandido e checagem de truncamento; `read_dbf_fields` entrega nome, tipo e tamanho dos campos de DBF/DBC sem ler registros; `read_dbf_field_descriptors` inclui também as casas decimais observadas | `reader.py` do sia-sus-gateway |
| `storage` | JSON canônico, escrita atômica, trava, `verify_object` e `FileCache` (original por SHA-256, ponteiro `current.json` e manifesto de lote) | `extractor/storage.py` e `source.py` do sia-sus-gateway; `store.py` do cnes-gateway |
| `zipremote` | índice do ZIP remoto, CRC-32 por membro, busca de um membro e plano por CRC | `bulk.py` e `extractor/acquisition.py` do cnes-gateway |
| `provenance` | `SourceFile`, `Listing` e `Batch`: o que um adaptador F01 precisa, sem o F01 | `Provenance` do sia-sus-gateway |

O pacote não monta o manifesto F01: cada gateway tem um adaptador fino que faz isso com o que o core entrega.

### Cache de original e objeto derivado

- **Cache de original** (`FileCache`): os bytes do arquivo como a fonte os entregou, gravados como `<sha256><extensão>`, com o ponteiro `current.json` escrito só depois do hash conferido. Nada nele é recalculável: perder o cache é perder a edição observada, e a leitura offline confere tamanho e hash antes de usar.
- **Objeto derivado** (`verify_object`, `atomic_json`): o que se calcula a partir de um original (um DBF expandido, um recorte, um manifesto de lote). Pode ser refeito a partir do original, e o registro guarda caminho, tamanho e hash para conferência estrita.

**Quando baixar de novo.** Com `refresh=True`, `FileCache.acquire` sempre baixa. Como o original é gravado com o nome do seu hash, conteúdo igual cai no mesmo arquivo, e só o ponteiro registra a nova observação. Ele não pula o download quando `MDTM` e `SIZE` coincidem com o ponteiro atual, porque esses validadores iguais não provam que o conteúdo é o mesmo: só o hash prova, e o DATASUS já republicou o mesmo nome com outros bytes (public-data-analytics#19). Pular o download por esses validadores é decisão de cada gateway, que pode consultar `metadata` antes de chamar `acquire`.

## Instalação

Por tag, sem índice de pacotes:

```toml
dependencies = ["datasus-gateway-core @ git+ssh://git@github.com/jailtoncarlos/datasus-gateway-core.git@v0.1.0"]
```

Versão em SemVer. Uma tag publicada nunca é movida.

## Testes

```sh
uv run pytest            # sem rede
uv run pytest -m network # consulta o FTP real do DATASUS
```

## Evolução planejada

Na versão 0.2, extrair esse código do sia-sus-gateway com os testes que o cobrem, publicar uma primeira versão por tag e fazer o sia-sus-gateway e o sih-sus-gateway usarem essa versão. O sim-sus-gateway já nasce usando o pacote, e o cnes-gateway adota numa etapa posterior.

## Rastreabilidade

Escopo e critérios de aceite: [public-data-analytics #31](https://github.com/jailtoncarlos/public-data-analytics/issues/31), sob a [issue-âncora do ecossistema](https://github.com/jailtoncarlos/public-data-analytics/issues/1).

**Estado inicial:** proposta.

## Fundação do schema declarado (#9)

`datasus_gateway_core.schema` fornece `Origin`, `ColumnSpec` e `DatasetSpec` em pydantic 2. Os identificadores internos são ingleses; `model_dump(by_alias=True)` e `model_json_schema(by_alias=True)` preservam aliases públicos em português. Um especialista importa os tipos comuns e pode estender `DatasetSpec` somente com metadados específicos da fonte. Os modelos rejeitam campos extras; a configuração é imutável (coleções internas não são cópias profundamente congeladas).

Esta entrega é apenas a fundação da #9. Gerador de dicionário, conferidor de tipos/tamanhos, perfilador agregado, exemplo real completo, matriz integrada e ADR continuam pendentes. Não encerra a issue nem seus critérios de aceite. A condição de agregação deve ser descrita nas regras quando `aggregation='condicional'`; esse metadado não executa nem autoriza uma soma.

## Integridade física do DBF (#3)

Antes de entregar qualquer registro, `read_dbf` confere o terminador do cabeçalho
e exige a área física declarada: `header_size + numrecords * record_size` bytes.
O byte EOF final é opcional. Registros excluídos ocupam a mesma área física,
mesmo sem aparecer na saída. Contar dicionários não basta: o parser pode produzir
um dicionário parcial quando o último registro está incompleto. A verificação
de contagem permanece como defesa adicional. Bytes crus, projeção, memo e teto
de expansão DBC conservam seus contratos anteriores. Os testes novos são
sintéticos; não atendem à fixture real exigida no CA-05 da #3.

A largura declarada de cada registro também deve ser igual a um byte de exclusão
mais a soma das larguras dos descritores interpretados pelo `dbfread==2.0.7`.
A conferência ocorre antes de entregar linhas ou descritores e vale inclusive
para tabelas sem registros. Campos C acima de 255 bytes usam o byte alto
interpretado pelo parser; descritores de flags de nulidade também entram na soma.
Isso não declara suporte a todas as variantes DBF: mantém a interpretação do parser
fixado e não lê memo nem registros ao consultar apenas os descritores.
