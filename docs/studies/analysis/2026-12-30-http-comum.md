# Transporte HTTP(S) comum — Task #52

Data da inspeção e homologação: 30/12/2026. Base da Feature:
`46d1e9d5507da42b540920770610349098a8f94d` (core v0.2.0 e manifesto #50).
Esta entrega da Feature de aquisição unificada acrescenta o cliente de
leitura HTTP a pedido do responsável. O novo módulo utiliza a dependência
`urllib3` que já consta do lock.

## Referências inspecionadas

| Repositório e revisão | Arquivos |
|---|---|
| [medication-data-framework](https://github.com/jailtoncarlos/medication-data-framework) · `5a22cf4069ad93ad3e2140a6a18826a2856e6b83` | `medication_framework/utils/request_handler.py`, `medication_framework/data_processing/common/download_mixin.py` |
| omniutils · `43d6ee6cfbdd0e9b9acdbfeacad9c0bbe101c6d3` (clone de referência local) | `omniutils/request_handler.py` |
| [tabnet-data-framework](https://github.com/jailtoncarlos/tabnet-data-framework) · `ac2e855c1a73c3acb6c5b9c447af8d21c14e41f7` | `tabnet_framework/core/utils/request_handler.py` |
| [datasus-gateway-core](https://github.com/jailtoncarlos/datasus-gateway-core/tree/46d1e9d5507da42b540920770610349098a8f94d) | `https.py`, `transport.py`, `storage.py`, `sources.py` |

## Matriz de decisões (CA-06)

| Mecanismo | Condição e risco observado | Equivalência e decisão na #52 |
|---|---|---|
| Sessão e keep-alive (medication, omniutils, TabNet) | Medication e omniutils mantêm sessão global. TabNet isola sessões por thread e configura pools. Sessão mutável compartilhada pode carregar estado de uma consulta para outra. | `HttpClient` possui pool thread-safe por origem com tamanho e espera limitados, sem jar de cookies, sem cabeçalhos globais mutáveis. Cada chamada fornece seus próprios cabeçalhos. |
| TLS e endpoints (medication, omniutils, TabNet e core) | Medication e omniutils usam `verify=False` por padrão. TabNet usa TLS e troca a URL legada do host TabNet por HTTPS. O core já valida TLS no espelho. | Contexto TLS padrão com verificação de certificado e hostname; origem exata incluindo esquema e porta; redirecionamento opt-in limitado à mesma origem em GET/HEAD. HTTP legado exige autorização por fonte e tem sua URL HTTP registrada. A normalização específica do TabNet continua no especialista. |
| Métodos e retry (todos) | Medication, omniutils e TabNet configuram retry de vários métodos, inclusive PUT/DELETE. Core FTP possui `RetryPolicy`; HTTPS do espelho confia na estratégia externa. Repetir escrita pode duplicar efeitos. | GET, HEAD ou POST explícito de leitura com corpo bytes repetível, limite de tentativas, backoff exponencial e Retry-After segundos/data respeitado até o teto. Não há retry interno do urllib3 em paralelo. Ausência, acesso, TLS e erros locais/integridade terminam a operação. |
| Streaming interrompido (medication, omniutils, core) | Referências de download fazem tentativa novamente após leitura incompleta. Core espelho confere versão e tamanho do objeto, e ZIP remoto pode ler faixa. Misturar blocos de duas tentativas corrompe a edição. | Download integral em temporário exclusivo por tentativa e publicação atômica após SHA-256, tamanho e validação opcional do conteúdo. Fonte sem comprimento ou validador forte pode ser adquirida inteira com grau de verificação explícito. |
| ETag, versão e faixa (core) | Espelho exige ETag, If-Match, tamanho e versão quando publicada. ETag do espelho pode equivaler a MD5 segundo sua regra de infraestrutura; ela não se generaliza para servidores HTTP. | HEAD fixa ETag forte e identidade S3 quando disponíveis. GET condicional confronta metadados, hash e bytes; versão divergente falha. Faixa exige ETag forte, tamanho total e Content-Range, com conferência do corpo. Sem versão forte, usa-se a aquisição completa; repetição reinicia o temporário. |
| Datas e reuso inteligente (medication, omniutils, core) | `htmldate` observa alteração da página; download mixin usa data da página e arquivo local. Core espelho usa x-amz-meta-mtime para a data original FTP. Data da página, Last-Modified do arquivo e data de aquisição significam coisas distintas; coincidência de data/tamanho não prova o conteúdo. | Retorna Last-Modified do arquivo conforme publicado no GET e instante de aquisição UTC. Não converte data de página em data de arquivo nem fabrica validador. Decisão de reuso de original imutável e observações incrementais pertence à #54. |
| Cache HTTP (medication, omniutils, TabNet) | Medication instancia CachedSession, mas atribui requests.Session à sessão; a configuração de cache ali não prova que haverá reuso. Omniutils mantém CachedSession. Ambos ignoram api_key na chave, aceitam erros 400 e permitem stale_if_error; TabNet isola cache e desativa fallback obsoleto por padrão. | Cache HTTP opt-in por chamada, somente pequenos corpos públicos (HTTP 200 e Cache-Control: public), em memória, limitado e isolado por instância. Chave inclui método, URL/query, corpo e todos os cabeçalhos de representação aceitos para o cache; requisições com credenciais, cookies, cabeçalhos não públicos e parâmetros reconhecidos como segredo ficam fora. Resposta privada, Set-Cookie, Vary: *, no-store e diretivas ambíguas são recusadas. |
| Validade e contingência (omniutils, TabNet, core) | Cache-Control/Expires, force_refresh e stale_if_error das referências servem para catálogos; uma consulta expirada não comprova a edição corrente. FileCache mantém originais endereçados por SHA-256. | Respeita max-age, Expires, Age, no-cache e revalidação (ETag ou Last-Modified) com 304. Teto local de TTL e orçamento de entradas. Stale-if-error é desativado por padrão e, quando autorizado, só retorna corpo marcado `stale` após esgotar falha de conexão, respeitando diretivas impeditivas e limite. FileCache/manifestos de originais continuam separados. |

## API pública

`datasus_gateway_core.http` exporta também pela raiz do pacote
`HttpPolicy`, `HttpClient`, `HttpResponse`, `HttpDownload` e
`HttpStatusError`. Os contratos `FtpTransport`, `HttpsTransport`,
`Transport`, `FileCache`, `RetryPolicy`, `datasus_sources` e os
manifestos existentes continuam com seus pontos de entrada.

```python
import json
from pathlib import Path

from datasus_gateway_core import HttpClient, HttpPolicy

policy = HttpPolicy(("https://servicodados.ibge.gov.br",))
with HttpClient(policy) as client:
    response = client.get(
        "https://servicodados.ibge.gov.br/api/v3/agregados/6579/periodos/2024/variaveis/9324",
        params={"localidades": "N1[all]"},
        max_bytes=1024 * 1024,
    )
    aggregate = json.loads(response.body)
    original = client.download(
        response.url,
        Path("resposta.json"),
        max_bytes=1024 * 1024,
        # validadores conhecidos são argumentos opcionais expected_sha256,
        # expected_etag ou expected_version; validate recebe Path temporário.
    )
```

- `request(method, url, *, params, headers, body, read_only, max_bytes,
  refresh, use_cache)` retorna `HttpResponse` de GET ou HEAD
  (atalhos `get` e `head`) e POST de leitura. O chamador codifica
  o corpo bytes com JSON, formulário ou outro formato do especialista e
  fornece Content-Type. Métodos de escrita e POST sem `read_only=True`
  são recusados antes da conexão. A política tem teto padrão de 1 MiB
  para o corpo da consulta e 8 MiB para uma resposta em memória; cada
  chamada pode explicitar seu teto de resposta.
- `HttpResponse` traz `status`, `headers` (nomes minúsculos, somente
  leitura), `body`, `url` final, `fetched_at` (corpo), `validated_at`
  (última confirmação de rede) e `freshness` (`network`, `cache`,
  `revalidated` ou `stale`). O protocolo observado fica na URL. Condição
  GET/HEAD explicitamente fornecida aceita 304 sem corpo; uma revalidação
  interna do cache devolve o corpo anterior e marca a nova confirmação.
- `download(url, destination: Path, *, max_bytes, params, headers,
  expected_sha256, expected_etag, expected_version, validate)` retorna
  `HttpDownload`: caminho, tamanho observado, SHA-256, URL final,
  ETag/Last-Modified/versão tal como disponíveis, verificações efetivamente
  feitas e `fetched_at`. O diretório do destino deve existir. HEAD 405/501
  permite baixar integralmente via GET. O callback opcional `validate`
  lê o temporário e levanta erro se o formato não for válido; seu conteúdo
  permanece bit a bit igual após a validação.
- `HttpDownload.verification` enumera `sha256` (calculado), `content-length`
  (conferido contra resposta), `strong-etag` (If-Match e identidade
  confirmada), `version-id` (identidade S3 conferida), `expected-sha256`
  (comparação contra hash previamente conhecido), `content` (callback
  executado). Um SHA calculado permite reverificar o original; sozinho
  não demonstra que a fonte publicou uma versão diferente ou mais recente.
- `read_range(url, start, end, *, total_size, expected_etag,
  expected_version, params, headers)` devolve bytes entre limites
  inclusivos, somente com ETag forte, 206 e Content-Range exatos.
  O limite em memória continua aplicável. Não concatena tentativas.
- `HttpPolicy` exige `allowed_origins` (origens completas, sem caminho,
  consulta ou credencial). `allow_http=True` autoriza explicitamente
  as origens HTTP da lista. `max_redirects=0` é padrão; um teto positivo
  admite somente GET/HEAD na mesma origem. TLS usa a confiança do sistema
  e a configuração padrão de proxy/NO_PROXY. Não há opção de ignorar TLS.
  A codificação HTTP solicitada é identity para preservar os bytes e
  comparar Content-Length com o que foi gravado.
- Defaults de rede: quatro tentativas, conexão 10 s, leitura 30 s,
  pool de oito conexões por origem e espera de pool limitada ao timeout
  de conexão. Backoff começa em 0,5 s e respeita o teto local de 60 s
  inclusive para Retry-After muito longo.
- Exceções: `SourceConnectionError` (falha transitória esgotada,
  conexão/timeout/EOF/leitura curta, 408/429/5xx transitórios);
  `SourceUnavailableError` (404/410); `HttpStatusError.status` (401/403,
  redirecionamento recusado, método ou resposta terminal);
  `SourceIntegrityError` (TLS, versão 412, tamanho excedido, hash ou
  Content-Range invalidado); `OSError` local permanece erro local.
- O cache é de respostas de leitura sabidamente públicas, com
  `use_cache=True` e `Cache-Control: public` do servidor. O chamador
  fornece apenas consultas públicas, sem segredos no corpo ou endereço.
  Não há persistência, arquivo SQLite ou cookies automáticos. O teto padrão
  é 64 entradas, 512 KiB por corpo e 300 s de validade; TTL depende também
  da diretiva da resposta. Uma nova confirmação pode ser exigida com
  `refresh=True` (revalidação) ou `use_cache=False` (rede sem cache).
  O modo contingência `stale_if_error=N` (segundos após a validade) é
  explícito; em homologação, inventário e publicação se exige resposta
  confirmada. A versão de originais continua no armazenamento por hash.
- O cliente pode ser compartilhado entre threads e precisa ser encerrado
  com `close()` ou por contexto depois de as chamadas terminarem.

## Adoção e limites

Nesta Task, o contrato é disponibilizado e acompanhado por testes para
integração. A #53 consome a resposta de leitura para o inventário físico,
mantendo a validação de diretório/paginação do adaptador. A #54 usa
validadores e resultados de aquisição para decidir a atualização dos
originais. Os especialistas adotam o cliente por meio de
[public-data-analytics#155](https://github.com/jailtoncarlos/public-data-analytics/issues/155)
e suas Tasks (ANS #13, Vigitel #5, IBGE #18, TabNet #104, APS #17 e
verificação da central #156). As consultas de domínio continuam nos
especialistas, incluindo paginação, formulários, decodificação CSV/JSON e
verificações semânticas.

A release semântica deve ser fixada após integração, revisão e aceite
da Feature. O PR Task → Feature registra a evidência desta parcela
(`Refs #52`); o DoD de adoção e release continua ligado à Feature e à
Task central de migração.

## Evidências e reprodução

A suíte sintética `tests/test_http.py` cobre status e repetição, Retry-After,
EOF/truncamento, erros terminais, hosts, redirects, TLS real com CA
temporária, pool concorrente, hash/tamanho/versão, faixa, validação
atômica e separação/validade/revalidação/contingência do cache. Nenhum
payload sintético tem dados individuais.

```bash
uv sync --frozen --python 3.12 --group dev
uv run --frozen ruff check
uv run --frozen ruff format --check
uv run --frozen mypy
uv run --frozen pytest
uv run --frozen pytest -m network -v -s tests/test_http_network.py
```

Em Python 3.12.13, com o lock da Feature: ruff e formatação aprovados,
mypy sem erros em 23 arquivos fonte; 1.106 testes passaram, um teste
preexistente de atomicidade S3 foi saltado por exigir servidor S3 real e
12 testes de rede foram desmarcados pela configuração padrão.
A execução anterior em Python 3.14 não era representativa do portão
oficial (mudança de introspecção `__annotate__` e executáveis ausentes no
ambiente parcial); a repetição na venv exclusiva de Python 3.12 eliminou
essas quatro falhas de ambiente, sem alterações na infraestrutura.


### Reteste da invalidação após 304

A conferência independente de dev3 encontrou uma falha do cache no
SHA `001b523a32a083776bb6904275fd2ff2c6b4f393`. Se a revalidação
304 apresentasse URL, ETag ou comprimento divergentes, a exceção
ocorria fora do bloco que invalida a entrada observada. A correção
executa essas validações no mesmo bloco de tratamento e invalida
somente a entrada lida sob lock, preservando uma resposta mais nova
publicada por outra thread. Quatro regressões exercitam os três tipos
de divergência e a concorrência. A suíte integral no Python 3.12.13
passou novamente (1.106 testes). O caso real SIDRA também foi repetido
em 30/12/2026 às 15:29:55 UTC: 234 bytes, SHA-256
`9550df663694786faa9d126d88fd5d513614f5f397415e9b1019e2acb26537f6`,
teto de 16 bytes recusado. As cinco homologações de aquisição que
antecederam essa correção constam na tabela abaixo; a mudança atua
somente na invalidação de respostas revalidadas em cache.

### Homologação real em 30/12/2026

Os testes de rede são opt-in. O código final repetiu a homologação com
Python 3.12.13: Vigitel, SIDRA, ANS e espelho passaram (4 passed,
1 deselected); o teste TabNet separado também passou (1 passed, 4
deselected). Arquivos ficam em temporários, com
proveniência e hashes registrados abaixo, sem conteúdo de microdados
no Git. O resultado comprova a edição observada na data da execução.

| Fonte / verificação | Resultado observado (UTC) |
|---|---|
| Vigitel ZIP oficial com CSV de 2006–2024 [original](https://svs.aids.gov.br/daent/cgdnt/vigitel/vigitel-2006-2024-peso-rake-csv.zip) | 12:35:07; 87.121.523 bytes; SHA-256 `40139996d11deb2f52730c90f14e2df4bf5e53aba3cf1848fce391c93ff77993`; ETag e Version-ID ausentes; Last-Modified 24/08/2026 11:55:33 GMT; length + ZIP CRC/CSV + SHA. |
| SIDRA API [6579/2024/9324](https://servicodados.ibge.gov.br/api/v3/agregados/6579/periodos/2024/variaveis/9324?localidades=N1%5Ball%5D) | 12:35:08; parâmetro `localidades=N1[all]`, resposta JSON 234 bytes; SHA-256 `9550df663694786faa9d126d88fd5d513614f5f397415e9b1019e2acb26537f6`; consulta com teto de 16 bytes recusada. |
| ANS [CADOP](https://dadosabertos.ans.gov.br/FTP/PDA/operadoras_de_plano_de_saude_ativas/Relatorio_cadop.csv) | 12:35:08; 344.378 bytes; SHA-256 `20ced88fbbbc7ae1bc400f9c02a6450aacfed75373927d608ef7dd5c850c92d1`; ETag forte `"5413a-663d68d74d838"` confirmado por If-Match; Last-Modified 30/12/2026 09:30:07 GMT. Resolução local ANS indisponível; DNS público temporário conforme método abaixo. |
| Espelho DATASUS SIA [PAPR0801.dbc](https://datasus-ftp-mirror.nyc3.digitaloceanspaces.com/SIASUS/200801_/Dados/PAPR0801.dbc) | 12:35:10; 16.627.916 bytes; SHA-256 `49134e90a8921ada74347415e32a31dfa88a0de7ff773cd82ca2ddb9b021cd2c`; ETag `"7182075607c023ffba48871aacb64ec0"`; HttpsTransport legado devolveu exatamente o mesmo SHA, tamanho e ETag. Continua origem espelho, sujeita à conferência FTP da #31. |
| TabNet SIA [formulário](https://tabnet.datasus.gov.br/cgi/deftohtm.exe?sia/cnv/qabr.def) | GET 12:34:28, 200, 1.097.896 bytes, SHA-256 `b09f438e36bbc9904aa92757007c685b40368dd4ce0864e5cc9cb2345d4fc2c5`. POST de leitura em `/cgi/tabcgi.exe?sia/cnv/qabr.def`, região × quantidade aprovada, competência `qabr2401.dbf` e categorias padrão, 12:34:56, 200, 4.242 bytes, SHA-256 `d025510d0bd24d98ffa8b89807f864da96ded096145a804c5e8be9657859c735`. GET do CSV público temporário em `/csv/`, 12:35:22, 200, 985 bytes, SHA-256 `45639aac2e3434d323acceff796dd0c1728705481ac9dd251f4f566ce4f38007`, separador ponto e vírgula. O nome temporário contém identificadores da requisição e não é persistido. |

No TabNet, houve timeouts de conexão em tentativas anteriores. O
resultado final usou o formulário real e uma competência histórica; o
reconhecimento de link considera a extensão CSV além do rótulo HTML.
O caso sintético também verifica HTTP legado autorizado e a presença do
esquema HTTP na URL de proveniência.

Diagnóstico de DNS exclusivo da homologação: a primeira tentativa ANS
falhou com SourceConnectionError, o resolvedor local não retornou A para
o hostname, e a consulta pública `dig @8.8.8.8 +time=5 +tries=1 +short
dadosabertos.ans.gov.br A` retornou 191.238.223.106 em 30/12/2026.
Para reproduzir quando o mesmo problema estiver presente, obtenha o
endereço atual e passe a resolução temporária para o processo:

```bash
CORE_HTTP_NETWORK_DNS='{"dadosabertos.ans.gov.br":"191.238.223.106","tabnet.datasus.gov.br":"189.28.139.31"}' \
  uv run --frozen pytest -m network -v -s tests/test_http_network.py -k 'ans_https or tabnet'
```

Os dois IPs são evidência daquela consulta DNS, sujeitos a mudança. O
fixture de ensaio aplica somente os IPs públicos aos dois hostnames
autorizados no processo de teste; URL, SNI, certificado e verificação
TLS continuam ligados aos nomes oficiais. Não altera configurações de
rede do host. Em rede com DNS funcional, execute sem a variável.
