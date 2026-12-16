# DATASUS Gateway Core

Pacote comum de aquisição dos dados públicos do DATASUS, usado pelos gateways do ecossistema Public Data Analytics (SIA, SIH, SIM e, depois, CNES), para que nenhum deles mantenha código próprio de transporte e leitura.

## Responsabilidade

O pacote oferece o que é comum aos sistemas do DATASUS:

- transporte FTP parametrizável por servidor e diretório, com limite de bytes, cache por SHA-256 e escrita atômica;
- descompactação DBC e leitura DBF com teto de tamanho e checagem de truncamento;
- manifesto e proveniência (URL, hash, data de aquisição e versão de esquema);
- a Tabela Unificada do SIGTAP, que serve SIA e SIH.

Fica fora o que é de cada sistema: famílias de arquivo, leiautes, modelos, regras de negócio e projeções. O pacote não calcula indicadores.

## Evolução planejada

Na versão 0.2, extrair esse código do sia-sus-gateway com os testes que o cobrem, publicar uma primeira versão por tag e fazer o sia-sus-gateway e o sih-sus-gateway usarem essa versão. O sim-sus-gateway já nasce usando o pacote, e o cnes-datasource adota numa etapa posterior.

## Rastreabilidade

Escopo e critérios de aceite: [public-data-analytics #31](https://github.com/jailtoncarlos/public-data-analytics/issues/31), sob a [issue-âncora do ecossistema](https://github.com/jailtoncarlos/public-data-analytics/issues/1).

**Estado inicial:** proposta.
