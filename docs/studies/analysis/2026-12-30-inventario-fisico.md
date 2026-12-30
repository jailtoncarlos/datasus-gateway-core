# Inventário físico FTP e HTTP(S)

Task [#53](https://github.com/jailtoncarlos/datasus-gateway-core/issues/53) da aquisição unificada. O contrato vive em `datasus_gateway_core.inventory` e usa as conexões, configuração e erros dos transportes existentes. Os clientes de domínio continuam responsáveis pela definição das coleções oficiais, famílias, competência, UF, grão e semântica dos arquivos.

## API

| Operação | Fonte e limites |
|---|---|
| `ftp_inventory(transport, pattern, *, max_entries=1000, max_bytes=4194304, formats=('mlsd', 'list'))` | Um diretório configurado em `FtpTransport`. MLSD e LIST Unix/DOS. NLST é opt-in e seus nomes têm tipo desconhecido, salvo garantia explícita da fonte de que a lista contém somente arquivos. |
| `apache_inventory(transport, directory_url, pattern, *, max_entries=1000, max_bytes=4194304, encoding='utf-8', allowed=None)` | Um índice Apache, usando `HttpsTransport` ou `HttpClient` da Task #52. Para o segundo, a política precisa recusar redirecionamentos. |
| `s3_inventory(transport, pattern, *, page_size=1000, max_pages=1, max_bytes=4194304, continuation_token=None)` | ListObjectsV2 com prefixo e delimitador de diretório. Consulta uma página por padrão, com limite explícito de páginas adicionais e cursor opaco para continuar. |
| `parse_ftp_listing(evidence)` e `parse_apache_index(evidence)` | Reprocessamento offline dos bytes preservados, com codificação declarada. |

Cada resultado é um `InventoryPage` com entradas ordenadas, evidências originais e cursor S3 quando aplicável. `ListingEvidence` traz URL, método, parâmetros de consulta, cabeçalhos pertinentes, resposta em bytes, SHA-256 e endereço de conexão FTP observado. `InventoryEntry` contém nome, caminho físico absoluto, URL escapada, tipo, validadores disponíveis e fatos textuais. Datas sem fuso na listagem e tamanhos Apache arredondados ficam como fatos textuais. A data LastModified de S3 representa a edição no armazenamento, enquanto a data de origem do objeto continua a ser obtida pela regra de metadados do transporte.

Os filtros `fnmatch` e `allowed` permitem ao especialista selecionar os recortes no nome físico, sem lógica de domínio no core. As listagens não seguem diretórios automaticamente. Um nome conflituoso no mesmo diretório ou entre as páginas consultadas gera erro, e entradas repetidas idênticas são deduplicadas. Para continuar uma consulta S3 em outra chamada, preserve o cursor e as evidências de cada página e confira as chaves repetidas ao consolidar o catálogo. FTP e HTML retornam erro ao exceder o teto, permitindo restringir o padrão ou a coleção.

O inventário nunca inicia download de objetos. A aquisição começa por uma escolha exata comprovada e pelos validadores atuais do transporte.

```python
from datasus_gateway_core.inventory import ftp_inventory
from datasus_gateway_core.transport import FtpTransport

transport = FtpTransport(
    "ftp.dadosabertos.ans.gov.br",
    "/FTP/PDA/operadoras_de_plano_de_saude_ativas",
    allowed=r"Relatorio_cadop\.csv",
)
page = ftp_inventory(transport, "*.csv", max_entries=10)
entry = page.select_file("Relatorio_cadop.csv")
validators = transport.metadata(entry.name)
# O consumidor pode agora adquirir somente entry.name com o mesmo transport.
# Conserve page.evidence[0].payload e page.evidence[0].sha256 na proveniência.
```

Para HTTP genérico, a mesma instância de `HttpClient` com origens homologadas e `max_redirects=0` consulta o índice e adquire a URL selecionada.

```python
from datasus_gateway_core.http import HttpClient, HttpPolicy
from datasus_gateway_core.inventory import apache_inventory

directory = "https://dadosabertos.ans.gov.br/FTP/PDA/operadoras_de_plano_de_saude_ativas/"
client = HttpClient(HttpPolicy(allowed_origins=("https://dadosabertos.ans.gov.br",)))
page = apache_inventory(client, directory, "*.csv", max_entries=10)
entry = page.select_file("Relatorio_cadop.csv")
# client.download(entry.url, destino, max_bytes=limite_aprovado)
```

A interface estrutural do cliente HTTP segue o contrato da Task #52. A prova integrada com a implementação final de #52 será registrada após os dois PRs estarem disponíveis na Feature. O HTTPS já existente continua homologado e mantém a listagem S3 e a aquisição com seus validadores.

## Homologação em 30/12/2026

Os originais de inventário e os metadados de captura estão em [research/2026-12-30-inventario-fisico](../research/2026-12-30-inventario-fisico/). Os três ensaios consultaram apenas uma coleção cada. Todos os SHA-256 foram reconferidos e a seleção é testada offline com o parser novo.

| Fonte oficial | Seleção real | Evidência |
|---|---|---|
| [ANS FTP CADOP](ftp://ftp.dadosabertos.ans.gov.br/FTP/PDA/operadoras_de_plano_de_saude_ativas/) | 1 CSV, `Relatorio_cadop.csv`, 344.378 bytes; LIST e SIZE coincidem, MDTM disponível | [ans-ftp.json](../research/2026-12-30-inventario-fisico/ans-ftp.json), [resposta original](../research/2026-12-30-inventario-fisico/ans-ftp.original) |
| [ANS HTTPS CADOP](https://dadosabertos.ans.gov.br/FTP/PDA/operadoras_de_plano_de_saude_ativas/) | 1 CSV, mesmo nome; índice Apache com data e tamanho exibidos | [ans-https.json](../research/2026-12-30-inventario-fisico/ans-https.json), [resposta original](../research/2026-12-30-inventario-fisico/ans-https.original) |
| [DATASUS FTP SIGTAP](ftp://ftp2.datasus.gov.br/public/sistemas/tup/downloads/) | 228 ZIP, `TabelaUnificada_202612_v2612291926.zip` com 2.186.580 bytes e MDTM | [datasus-ftp.json](../research/2026-12-30-inventario-fisico/datasus-ftp.json), [resposta original](../research/2026-12-30-inventario-fisico/datasus-ftp.original) |

O DNS local falhou para os dois hostnames ANS. Uma consulta DNS pública de 30/12/2026 retornou o endereço temporário observado nos metadados da pesquisa. O teste FTP usou a opção `connection_address` do mesmo transporte e conservou a URL do hostname oficial original. O teste HTTPS aplicou a resolução somente ao hostname original no processo de teste, com SNI e validação TLS intactos. Nenhum IP está fixado na configuração do código.

```bash
uv sync --locked --python 3.13
export ANS_INVENTORY_FTP_ADDRESS="$(dig @8.8.8.8 +time=5 +tries=1 +short ftp.dadosabertos.ans.gov.br A)"
export ANS_INVENTORY_HTTPS_ADDRESS="$(dig @8.8.8.8 +time=5 +tries=1 +short dadosabertos.ans.gov.br A)"
uv run pytest -q -s -m network tests/test_inventory.py
```

Para preservar uma nova edição das respostas em pasta escolhida pelo operador, informe `INVENTORY_EVIDENCE_DIR`. Os endereços opcionais são dispensáveis quando a resolução normal funciona. A prova de paginação S3 usa respostas sintéticas XML, incluindo cursor repetido, prefixo divergente, duplicatas conflitantes e diretórios. A suíte existente do transporte HTTPS fornece as provas locais de TLS e identidade de edição. A disponibilidade de fontes HTTP com catálogos que não são índices Apache nem S3 depende dos adaptadores semânticos dos especialistas.

### Replay de aquisições ANS anteriores

A ANS já preserva as listagens de 23 originais adquiridos pelo PR [ans-datasource#12](https://github.com/jailtoncarlos/ans-datasource/pull/12), SHA `c58a5805fa4ddd82527d4c02881082aa328853a4`. Reprocessamos as 15 listagens arquivadas e verificamos, para todos os 23 originais das nove famílias, o hash do catálogo, a identidade URL/nome, o tipo arquivo e a igualdade entre tamanho LIST, tamanho SIZE e bytes registrados. Total 609.012.410 bytes. Os objetos adquiridos pelo especialista não foram reabertos ou publicados por este replay.

O resultado versionado é [2026-12-30-inventario-ans-replay.json](2026-12-30-inventario-ans-replay.json). Para reproduzir a partir da raiz desta worktree, com os caminhos históricos disponíveis no workspace:

```bash
uv run python scripts/study/replay_ftp_inventory.py \
  ../../ans-datasource/docs/studies/evidencia-ftp-ans-2026-12-30.json \
  ../../.local/ans-ftp/ans/raw/objects
```

A migração rastreada em [ans-datasource#13](https://github.com/jailtoncarlos/ans-datasource/issues/13) substitui os parsers e o fetch de listagem em `ans_datasource.ftp` e `ans_datasource.catalog` pelas funções do core. A origem canônica e o armazenamento imutável das evidências continuam no manifesto do especialista. A posição de `Entry.path` relativo à coleção é derivada do caminho físico absoluto, sem mudar os recortes. Os hashes das listagens históricas são preservados na forma em que foram arquivados (LF); a nova listagem FTP preserva os bytes do canal de dados (CRLF) e gera identidade de evidência própria. A migração deve verificar replay desses manifestos, os originais, cache e evidências, além de atualizar os consumidores. A Task #54 trata a política incremental. A release versionada e o aceite serão coordenados na Feature.
