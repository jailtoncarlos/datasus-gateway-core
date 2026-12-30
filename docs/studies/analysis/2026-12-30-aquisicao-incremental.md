# Aquisição incremental e edição verificada (#54)

Base de integração `9293d71114b544b3f81c796ac925d6feb59535ee`, com #52 e #53. Os recibos de aquisição são persistidos pelo `ObjectStorage` existente e alimentam os especialistas que montam manifestos Bronze e publicam os recortes. As regras de confirmação, procedência, edição e publicação já adotadas no core continuam sendo aplicadas.

## Matriz de mecanismos

As revisões e os caminhos das bibliotecas de referência estão fixados no [estudo HTTP comum #52](2026-12-30-http-comum.md). A comparação usa os mecanismos observados nesses códigos e nos testes do core.

| Referência | Capacidade observada | Decisão do core |
|---|---|---|
| Medication, `ProcessorDownloadMixin` (`5a22cf4`) | Compara data de atualização extraída da página com o arquivo local, deriva nome/data e reaproveita arquivo. | `catalog_revision` e `catalog_date` sinalizam necessidade de reconsulta; `SourceFile.validators` preserva separadamente Last-Modified, MDTM, SIZE, ETag e versão. Hash/tamanho e revalidação atual comprovam o original. |
| Medication `RequestHandler` (`5a22cf4`) e omniutils `RequestHandler` (`43d6ee6`) | Sessão HTTP, retentativas, cache, possível resposta obsoleta em contingência. | Cliente #52 mantém retry limitado e controle de cache de consulta. Aquisição usa a rede, valida 304 forte contra objeto hash-verificado e oferece replay explicitamente offline. |
| TabNet `RequestHandler` (`ac2e855`) | Sessão por thread, pool, cache e opção de `force_refresh`. | `IncrementalPolicy` controla paralelismo, condicionais, periodicidade e limites por fonte; `force_refresh=True` força aquisição dos bytes. POST de leitura e interpretação TabNet continuam com #52 e o especialista. |
| Core `FileCache`, `ObjectStorage`, `SourceFile`, `AcquisitionSources` | Temporário, hash, edição imutável, confirmação e política FTP oficial/espelho. | Reutiliza os contratos, inclusive seleção de origem e confirmação. Espelho anterior à última edição oficial impede atualização corrente, inclusive após perda/troca da raiz de trabalho; lote misto não é promovido. |
| Core `FtpTransport`, `HttpsTransport`, `zipremote`, `RetryPolicy` (#8/#13/#36) | Transferência limitada, REST/faixas, CRC, retentativa de conexão/silêncio. | HTTP retoma com ETag forte, tamanho e versão disponíveis; FTP integral quando há somente MDTM/SIZE. REST de arquivo integral com SHA-256 esperado confiável e conferência final; seleção ZIP pelo mecanismo existente e verificação do índice após a extração. |

## API e política por fonte

```python
from datetime import timedelta
from pathlib import Path

from datasus_gateway_core import (
    HttpClient, HttpPolicy, IncrementalAcquirer, IncrementalPolicy, inventory_items,
)
from datasus_gateway_core.inventory import apache_inventory
from datasus_gateway_core.object_storage import LocalStorage

origin = 'https://dadosabertos.ans.gov.br'
directory = origin + '/FTP/PDA/operadoras_de_plano_de_saude_ativas/'
with HttpClient(HttpPolicy((origin,))) as http:
    page = apache_inventory(http, directory, '*.csv')
    items = inventory_items(page, ['Relatorio_cadop.csv'])
    engine = IncrementalAcquirer(
        LocalStorage(Path('originais')), Path('trabalho'), 'ans', http,
        policy=IncrementalPolicy(max_bytes=1024**2, full_refresh_after=timedelta(days=30)),
    )
    print(engine.plan('cadop', items))
    receipt = engine.acquire('cadop', items)
    print(receipt.complete, receipt.edition_id, receipt.metrics)
    if receipt.complete:
        pinned = engine.replay('cadop')
        # Guarda pinned.receipt_sha256 para reproduzir esta observação.
```

- Fonte e recorte são segmentos canônicos de chave. A seleção é uma sequência explícita de `AcquisitionItem`, com `key` estável por item, nome, URL pública, tamanho mínimo e membro ZIP opcional. Revisão/data do catálogo e hashes do inventário são metadados independentes; o chamador preserva a evidência original da listagem conforme #53. `inventory_items` exige seleção exata e preserva os hashes da página. O especialista pode declarar `available=False` depois de verificar ausência em inventário completo.
- `plan` consulta os recibos persistidos. Os estados `new`, `version_changed`, `requery_required` e `unavailable` indicam o planejamento. `acquire` produz `new`, `version_changed`, `validated_reused`, `unavailable` ou `failed`; o último inclui categoria de diagnóstico. Reutilização significa igualdade do conteúdo comprovada nesta execução, inclusive quando houve nova transferência integral.
- `IncrementalPolicy` tem teto por original de 256 MiB, reaquisição integral em 30 dias, condicionais e retomada habilitadas, faixa de 4 MiB, um trabalhador e seleção de até 5.000 itens. Todos são configuráveis. `conditional=False` ou `force_refresh=True` solicita bytes. `full_refresh_after=timedelta(0)` exige transferência integral em cada execução. `require_confirmed=True` exige `SourceFile.confirmation_valid`, conforme regra de confirmação DATASUS.
- HTTP exige a origem pública previamente autorizada em `HttpPolicy` e `max_redirects=0`. A operação tenta HEAD, usa `If-None-Match` somente com ETag forte e edição anterior elegível, e confere URL, ETag/tamanho/versão informados no 304 e hash/tamanho do objeto local. HEAD 405/501 permite GET integral. ETag fraco, ausência de ETag e nova revisão de catálogo levam a transferência completa. O HTTP legado autorizado explicitamente mantém sua URL.
- FTP conforme o transporte existente usa `FileCache` com reaquisição onde exigida. MDTM/SIZE sinalizam mudança, mas não autorizam reuso em rede. Para DATASUS, forneça `datasus_sources` com modo oficial/espelho e mantenha `workers=1` por coleção. Reuso seguro do espelho exige ETag forte e política de confirmação; ETag fraco ou ausente exige transferência completa. O `FileCache` informa a ocorrência e o tamanho da transferência concluída ao coordenador, inclusive com relógio injetado constante. A última aquisição oficial é recuperada dos originais e recibos persistidos antes do uso do espelho. Uma edição provisória continua identificada como tal no `SourceFile`. ANS FTP e outras fontes públicas podem usar `FtpTransport` explícito e `workers` compatível com a origem.
- Para original longo, HTTP Range exige `Accept-Ranges`, ETag forte e comprimento conhecido. Cada resposta é conferida pelo transporte (#52); sua identidade fixa URL/ETag/versão/tamanho. FTP REST requer `expected_sha256` de fonte confiável e tamanho, além de conferência final dos metadados e SHA-256. Faixa incompatível/diferente reinicia aquisição integral. Em ZIP seletivo, use `AcquisitionItem(member='nome.txt')` com transporte de arquivo; a biblioteca #8 confere cabeçalho, membro, CRC, limites e o índice é revisto. A prova de membro inclui o URL do arquivo ZIP e o CRC do membro; a confirmação formal `SourceFile.confirmation_valid` do original oficial segue a identidade do arquivo completo no contrato existente. Se não houver identidade forte nem CRC de membro verificável, o arquivo deve ser adquirido integralmente.

## Consistência, estado e recuperação

O original é criado em `<source>/raw/objects/<sha256>.<ext>` via `LayerLayout` e `ObjectStorage.create`; antes de referenciá-lo, o core relê o objeto e confere SHA-256/tamanho. Os recibos são JSON canônico versionado, imutáveis, em `<source>/observations/<scope>/receipts/<sha256-do-recibo>.json`. `checkpoint.json` registra progresso depois de cada resultado. `current.json` é trocado só após conferir todos os originais selecionados. Ambos apontam para o hash do recibo, com `edition_id` estável calculado sobre fonte, recorte, chave, artefato, SHA e tamanho. Nova data de observação pode gerar outro recibo da mesma edição. Uma falha deixa o último `current` completo disponível para replay explicitamente offline.

O índice versionado `<source>/observations/<scope>/official.json` associa a identidade de item/URL ao hash do recibo oficial mais recente. A transação usa `official-pending.json` com a identidade e hash previstos antes de gravar o recibo. Depois da criação e conferência do recibo, troca o índice e limpa o marcador; o checkpoint vem por último. A recuperação, sob a trava do recorte, verifica eventual recibo pendente e corrige o índice mesmo quando o anterior já tem entradas. Se a interrupção precedeu o recibo, limpa o marcador. A reconstituição de um índice ausente ou legado lê recibos anteriores, incluindo órfãos da publicação, e ordena observações oficiais por instante de aquisição observado e MDTM válido quando esses instantes empatam; conteúdos com ordem ambígua impedem a atualização. Um marcador recuperável estabelece a ordem causal mesmo com relógio constante. A atualização independe do sucesso dos demais itens. A reutilização da referência confirma a identidade do recibo, a confirmação oficial e o SHA/tamanho do original preservado; `FileCache.restore_official` reconstitui sua base local quando necessário e conserva os critérios DATASUS de recusa de espelho mais antigo e confirmação de bytes iguais. Uma observação posterior do espelho não apaga a referência oficial.

O recorte conserva seleção, resultados e observações UTC, origem efetiva, origem oficial/estado de confirmação quando aplicável, prova da validação, validadores, data de aquisição completa, métricas e existência do objeto. O recibo de observação tem namespace próprio e pode ser associado ao manifesto de lote F01 pela identidade de seu original. A geração de manifestos e o aceite da publicação seguem o contrato existente do especialista.

`replay(scope, receipt_sha256=...)` verifica hash de recibo e todos os originais, sem conexão com a fonte; seu retorno indica `freshness='offline'`. Em aquisição corrente, a revalidação forte é refeita, inclusive se uma versão foi adquirida antes de falha em outro item. Uma mudança de conteúdo com nome e MDTM/SIZE iguais gera SHA/edição novos. O checkpoint parcial nunca substitui a última edição completa; originais já persistidos continuam disponíveis e deduplicados.

O trabalho local usa temporários privados por item. A faixa parcial retém somente o prefixo confirmado por hash/offset, após fsync; identidade alterada ou prefixo corrompido descarta o prefixo. Trabalho interrompido, falha de disco e falha de promoção preservam a edição publicada; reexecução revalida a fonte e reaproveita objetos íntegros. A trava POSIX de recorte serializa escritores com o mesmo `workdir`. Para S3, todos os escritores do recorte precisam compartilhar essa trava ou ter serialização pelo agendador. O contrato atual de `ObjectStorage.replace` publica um ponteiro inteiro; a coordenação entre hosts independentes requer serialização externa. Para lotes maiores, divida explicitamente os recortes conforme o limite e a granularidade de promoção.

`receipt.metrics` agrega seleção, observados, ausentes, falhas, bytes úteis, prefixo retomado, operações lógicas de aquisição, soma dos tempos de item, objetos criados/reutilizados e reutilizações sem transferência útil. `calls` conta chamadas à API dos transportes (HEAD/download/faixa/metadata/índice), inclusive chamadas que falham. `http_requests` e `ftp_sessions` contam requisições HTTP e tentativas de abertura de sessão FTP iniciadas pelos transportes existentes, inclusive retentativas internas. A contagem é ativada apenas durante a aquisição do item e não registra URL, cabeçalhos nem comandos/credenciais. Comandos individuais dentro da mesma sessão FTP não são contados como sessões distintas. Bytes representam corpo integral ou faixas aceitas; ZIP conta conteúdo comprimido do membro. Cabeçalhos, listagem anterior à seleção, tráfego descartado por retry interno e overhead de protocolo não entram no total. O tempo é monotônico por item, inclui gravação/verificação, permite comparar a mesma rotina antes/depois, e sua soma em paralelo pode exceder o tempo de parede. O relatório contém apenas metadados públicos, valores numéricos e hashes; erros persistidos têm categorias estáveis. URLs com credenciais ou parâmetros reconhecidos como sigilosos são barradas na entrada.

## Evidência real (CA-06)

Executado em 30/12/2026 com `python -m scripts.study.verify_incremental /tmp/relatorio.json` em raiz temporária. O [relatório agregado versionado](2026-12-30-aquisicao-incremental-resultados.json) guarda hash, edição, confirmação, validadores, prova, bytes, operações e tempo por observação. ANS usou resolução DNS temporária da origem pública, com hostname/TLS preservados e sem endereço IP fixado no código. O replay de cada observação conferiu objeto e recibo. A segunda execução dos cinco recortes com a contagem de rede instrumentada manteve todos os SHA-256 da primeira. Após a conferência independente, o ensaio CNES foi repetido com workdir frio para a aquisição do espelho, preservando armazenamento e recorte: SHA, validação e confirmação iguais ao oficial. ANS FTP/HTTPS também foram repetidas com os mesmos hashes. A aquisição CNES oficial e espelho frio foi repetida novamente após tornar recuperável a transação do índice oficial, com os mesmos hashes e confirmação. O ZIP foi concluído em ensaio isolado anterior a essa instrumentação; o relatório preserva a falha inicial e a repetição bem-sucedida.

| Fonte e recorte | Bytes úteis inicial → repetição | Operações lógicas | Rede HTTP ou sessões FTP | Tempo inicial → repetição (s) | Observação |
|---|---:|---:|---:|---:|---|
| ANS FTP `Relatorio_cadop.csv` | 344.378 → 344.378 | 1 → 1 | FTP 3 → 3 | 1,662 → 1,657 | Mesmo SHA e objeto reutilizado; FTP reconsultado. |
| ANS HTTPS `Relatorio_cadop.csv` | 344.378 → 0 | 2 → 1 | HTTP 3 → 1 | 0,352 → 0,051 | ETag forte/304, mesma identidade da cópia FTP. |
| DATASUS FTP CNES `STPR0801.dbc` | 728.019 → 728.019 | 1 → 1 | FTP 3 → 3 | 38,353 → 2,774 | Oficial confirmado, nova verificação integral. |
| DATASUS espelho HTTPS CNES | 728.019 → 0 | 1 → 1 | HTTP 2 → 1 | 1,391 → 0,138 | Mesmo SHA da edição oficial confirmada, inclusive em workdir novo; ETag do espelho. |
| IBGE API SIDRA | 234 → 234 | 2 → 2 | HTTP 3 → 3 | 1,017 → 0,598 | Sem ETag, nova consulta e objeto imutável reaproveitado. |
| Vigitel 2006–2024 ZIP CSV | 87.121.523 → 87.121.523 | 2 → 2 | HTTP 3 → 3 | 39,652 → 42,406 | Last-Modified sem ETag, nova aquisição completa. |
| SIGTAP ZIP `tb_procedimento.txt` | 135.007 → 135.007 | 5 → 5 | Não instrumentado nessa rodada | 98,909 → 191,651 | ZIP 2.149.726 B, membro 1.688.986 B; CRC `3857bb6f` e SHA `81cd0882…` iguais à prova E07. Retentativa isolada superou a falha de conexão inicial. |

## Evidência sintética e adoção

`tests/test_incremental.py` testa reuso HTTP forte e republicação, catálogo, renovação periódica, força, ETag fraco, 304 inconsistente, corrupção de original, replay fixado, faixa interrompida/retomada e faixa incompatível, REST com hash confiável e ZIP seletivo, revisão FTP com mesmo SIZE/MDTM, seleção exata/ausência/limite, lote parcial, falha de ponteiro, disco cheio, contagem de tentativas e trava concorrente. As regressões de conferência também exercitam workdir frio, histórico oficial → espelho novo → espelho antigo, reconstituição do índice, falha de checkpoint após observação oficial, falhas na criação do recibo, substituição do índice e limpeza do marcador pendente, índice legado desatualizado, reconstrução com relógio empatado/MDTM, recusa de ordem ambígua, ETag fraco/ausente com mudança de bytes e métrica correta de reuso com relógio constante. Portão final local: Ruff check/format, mypy (26 módulos), pytest 1.182 aprovados, 1 skip (condição S3 real) e 15 testes de rede excluídos do padrão; as fontes reais foram ensaiadas separadamente. Os testes do transporte, dos manifestos F01 e do armazenamento continuam no portão geral. A prova do ZIP remoto anterior à #54 está também no [estudo comparativo real E07](2026-12-30-core-comparacao-real.md).

A adoção nas Tasks dos especialistas da [public-data-analytics#155](https://github.com/jailtoncarlos/public-data-analytics/issues/155) depende da release integrada da Feature [public-data-analytics#31](https://github.com/jailtoncarlos/public-data-analytics/issues/31). `InventoryPage` (#53), `HttpClient` (#52), `IncrementalAcquirer` e os manifestos existentes compõem a aquisição. Cada especialista mantém seleção semântica, normalização e critérios próprios de confirmação/publicação. [public-data-analytics#156](https://github.com/jailtoncarlos/public-data-analytics/issues/156) deve conferir a adoção e remoção da lógica duplicada. Revisão, aceite, release e conferência da adoção permanecem pendentes até os respectivos atos.
