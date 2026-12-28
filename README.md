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
| `transport` | `FtpTransport(host, directory, allowed=…)` com listagem, download, `MDTM`/`SIZE` e leitura por faixa com repetição; `LocalTransport` com o mesmo contrato | `source.py` e `catalog.py` do sia-sus-datasource (na época sia-sus-gateway); `bulk.py` e `extractor/acquisition.py` do cnes-datasource (na época cnes-gateway) |
| `dbc` | `read_dbc` e `read_dbf` com teto explícito do DBF expandido e checagem de truncamento; `read_dbf_fields` entrega nome, tipo e tamanho dos campos de DBF/DBC sem ler registros; `read_dbf_field_descriptors` inclui também as casas decimais observadas | `reader.py` do sia-sus-datasource (na época sia-sus-gateway) |
| `storage` | JSON canônico, escrita atômica, trava, `verify_object` e `FileCache` (original por SHA-256, ponteiro `current.json` e manifesto de lote) | `extractor/storage.py` e `source.py` do sia-sus-datasource (na época sia-sus-gateway); `store.py` do cnes-datasource (na época cnes-gateway) |
| `zipremote` | índice do ZIP remoto, CRC-32 por membro, busca de um membro e plano por CRC | `bulk.py` e `extractor/acquisition.py` do cnes-datasource (na época cnes-gateway) |
| `provenance` | `SourceFile`, `Listing` e `Batch`: o que um adaptador F01 precisa, sem o F01 | `Provenance` do sia-sus-datasource (na época sia-sus-gateway) |

O pacote não monta o manifesto F01: cada gateway tem um adaptador fino que faz isso com o que o core entrega.

### Cache de original e objeto derivado

- **Cache de original** (`FileCache`): os bytes do arquivo como a fonte os entregou, gravados como `<sha256><extensão>`, com o ponteiro `current.json` escrito só depois do hash conferido. Nada nele é recalculável: perder o cache é perder a edição observada, e a leitura offline confere tamanho e hash antes de usar.
- **Objeto derivado** (`verify_object`, `atomic_json`): o que se calcula a partir de um original (um DBF expandido, um recorte, um manifesto de lote). Pode ser refeito a partir do original, e o registro guarda caminho, tamanho e hash para conferência estrita.

**Quando baixar de novo.** Com `refresh=True`, `FileCache.acquire` sempre baixa. Como o original é gravado com o nome do seu hash, conteúdo igual cai no mesmo arquivo, e só o ponteiro registra a nova observação. Ele não pula o download quando `MDTM` e `SIZE` coincidem com o ponteiro atual, porque esses validadores iguais não provam que o conteúdo é o mesmo: só o hash prova, e o DATASUS já republicou o mesmo nome com outros bytes (public-data-analytics#19). Pular o download por esses validadores é decisão de cada gateway, que pode consultar `metadata` antes de chamar `acquire`.

## ZIP em fluxo e retomada (#8, versão planejada v0.1.1)

`fetch_member_into(transport, name, member, destination, max_member_bytes=...)`
exige teto explícito de expansão. `destination` recebe um Path ou callback. Os
bytes expandidos ficam num temporário e só são entregues após validar tamanho,
fim do DEFLATE e CRC-32 disponível. Um Path é substituído atomicamente; um
callback recebe blocos já verificados, mas seus próprios efeitos parciais se
falhar durante a entrega final são responsabilidade do chamador. Erro local não
repete a aquisição. `fetch_member` continua devolvendo bytes para membros pequenos;
`chunk_bytes` continua aceito como tamanho de bloco nos transportes por faixa.

Para FTP, uma sessão RETR começa no cabeçalho local e lê cabeçalho, nome/extras e
payload em blocos limitados. O retorno validado do receptor determina o próximo
comprimento; há teto total de 30 + 2×65535 + compressed_size bytes. Sem queda,
é **uma conexão por membro**, incluindo o cabeçalho e a consulta de validadores.
Não se abre uma conexão por bloco nem se guarda todo o comprimido em memória.

Se houver queda, REST aponta para o primeiro byte ainda não aceito, preservando
o estado do descompressor e o temporário provisório. MDTM/SIZE conhecidos são
comparados em cada sessão de retomada; ausência ou mudança impede concatenar
edições. A política RetryPolicy limita tentativas e esperas. O canal de dados é
fechado sem QUIT ao completar a faixa, pois o restante do ZIP não é pedido.
Não há fallback dentro do transporte. Integridade e erros locais não se repetem.
A validação de cabeçalho local, tamanho e CRC do membro não prova que o ZIP inteiro
é a edição oficial mais recente.

Em outros transportes, a leitura usa faixas de até 64 KiB e confere validadores
antes/depois. O nome local precisa coincidir com o índice, e conteúdo criptografado
não é aceito. Esta implementação suporta métodos stored e deflate, sem ZIP64.

Os testes sintéticos contam uma sessão no sucesso e duas com uma queda após
123 bytes comprimidos, verificando o REST exato. Uma expansão stored de 8 MB
mantém pico de memória rastreada por tracemalloc abaixo de 1 MB durante o fetch,
com a fixture já construída; isso não mede RSS total do processo. Não houve medição de tempo no
FTP real: DoD02 permanece pendente. A entrega continua planejada para v0.1.1,
sem criar tag/release. CA06 requer PR separado apenas de texto: a renomeação
histórica permanece pendente, sem abrir PR duplicado para esta issue.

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

Na versão 0.2, extrair esse código do sia-sus-datasource com os testes que o cobrem, publicar uma primeira versão por tag e fazer o sia-sus-datasource e o sih-sus-datasource usarem essa versão. O sim-sus-datasource já nasce usando o pacote, e o cnes-datasource adota numa etapa posterior.

## Rastreabilidade

Escopo e critérios de aceite: [public-data-analytics #31](https://github.com/jailtoncarlos/public-data-analytics/issues/31), sob a [issue-âncora do ecossistema](https://github.com/jailtoncarlos/public-data-analytics/issues/1).

**Estado inicial:** proposta.

## Fundação do schema declarado (#9)

`datasus_gateway_core.schema` fornece `Origin`, `ColumnSpec` e `DatasetSpec` em pydantic 2. Os identificadores internos são ingleses; `model_dump(by_alias=True)` e `model_json_schema(by_alias=True)` preservam aliases públicos em português. Um especialista importa os tipos comuns e pode estender `DatasetSpec` somente com metadados específicos da fonte. Os modelos rejeitam campos extras; a configuração é imutável (coleções internas não são cópias profundamente congeladas).

Esta entrega é apenas a fundação da #9. Gerador de dicionário, conferidor de tipos/tamanhos, perfilador agregado, exemplo real completo, matriz integrada e ADR continuam pendentes. Não encerra a issue nem seus critérios de aceite. A condição de agregação deve ser descrita nas regras quando `aggregation='condicional'`; esse metadado não executa nem autoriza uma soma.

## Repetição e classificação de falhas (#17)

`RetryPolicy` controla tentativas e esperas de `list_names`, `metadata`, `download`
e `read_range`. DNS, conexão recusada, timeout, acesso recusado e transferência
interrompida geram `SourceConnectionError`, subclasse de `GatewayError`, após as
tentativas. O 550 ao entrar no diretório também é repetido, mas termina como erro
de configuração, sem autorizar troca de origem. Listagem vazia continua vazia.

`SourceUnavailableError` mantém seu significado anterior: arquivo não publicado
ou cópia offline ausente. Não se repete ausência confirmada pela listagem, nome
inválido, limite de bytes, formato de validador inválido ou erro local. MDTM/SIZE
não suportados continuam como validadores ausentes. Erros de disco/permissão
conservam sua exceção local. Quem captura `GatewayError` permanece compatível.
Nome inválido é a exceção: `metadata`, como `download` e `read_range`, confere o
nome antes de consultar a fonte e levanta `ValueError`, sem repetir.

O download usa um temporário novo por tentativa e só entrega os bytes ao receptor
após a transferência completa. Isso evita misturar prefixos e mantém o hash do
cache restrito à tentativa que terminou. Esse isolamento exige espaço temporário
para o arquivo, além do espaço do cache; falha local não provoca repetição.
`LimitedReceiver(receive, max_bytes)` permite impor o teto antes de gravar o
bloco no temporário. `FileCache` sempre o utiliza com seu limite configurado;
receptores simples continuam aceitos, sem teto implícito no transporte.

`retry_call(operation, policy)` é público para operações idempotentes do chamador.
A operação deve recriar temporários e hashes em cada chamada e converter somente
falha de conexão em `SourceConnectionError`; não converta `OSError` local nela.
A função não repete `SourceUnavailableError`, `SourceIntegrityError` nem `ValueError`.

## Origem provisória HTTPS e confirmação (#18)

O padrão de `datasus_sources(...)` é **FTP oficial primeiro**. Só
`SourceConnectionError`, após as tentativas de `RetryPolicy`, autoriza o espelho.
Arquivo ausente no inventário oficial, diretório incorreto, nome inválido, limite
de bytes, integridade e falha local **não** autorizam troca. `DATASUS_ORIGEM`
aceita `auto` (padrão), `oficial` e `espelho`; os dois últimos não alternam.
Após uma queda, a instância de `AcquisitionSources` mantém o espelho durante
`cooldown` segundos (300 por padrão) e depois volta a tentar o oficial.

```python
from pathlib import Path
from datasus_gateway_core import FileCache, datasus_sources

sources = datasus_sources(
    'ftp.datasus.gov.br', '/dissemin/publicos/SIHSUS/200801_/Dados',
    allowed=r'RD[A-Z]{2}[0-9]{4}[a-z]?\.dbc',
)
cache = FileCache(Path('cache'), sources, max_bytes=512 * 1024**2)
path, source = cache.acquire('RDPR2607.dbc')
print(source.origin, source.confirmed)  # sem imprimir conteúdo do arquivo
```

A troca pertence ao `FileCache` e à aquisição do lote; **não** está dentro de
`FtpTransport` nem de `HttpsTransport`. `AcquisitionSources` não é um transporte.
Para uma consulta isolada, use `sources.run(lambda selected:
selected.transport.list_names(pattern))`. Operações relacionadas devem ficar na
mesma chamada a `run`, e a função não deve publicar estado parcial.

### Configuração do endpoint e proxy

`datasus_sources(..., mirror_endpoint='https://mirror.example.test')` aceita um
endpoint explícito. Sem esse parâmetro, lê `DATASUS_ESPELHO_URL`; sem a variável,
conserva o endpoint padrão. A URL exige HTTPS sem credenciais, consulta ou
fragmento. O caminho relativo ao diretório FTP é preservado. A configuração é
explícita: um 401/403 não provoca busca de outro host ou tentativa direta.

`HttpsTransport` respeita `HTTPS_PROXY`/`https_proxy` e `NO_PROXY`/`no_proxy`
configurados no processo, inclusive quando a listagem tem origem diferente dos
objetos. As formas minúsculas seguem a precedência da biblioteca padrão Python.
O contexto TLS verificado lê `SSL_CERT_FILE`, também para um proxy HTTPS; não há
opção de ignorar certificado. A configuração é lida ao construir o transporte;
o core não altera o ambiente nem registra os endereços de proxy.

A proveniência guarda a URL real do endpoint escolhido. Trocar o endpoint não
reaproveita offline a identidade de versão ou a confirmação de outro endpoint.
Uma nova aquisição pode ser confirmada somente pela evidência oficial aplicável,
com as mesmas comparações de data, tamanho e hash. Endpoint alternativo, inclusive
com cache intermediário, não prova atualidade; ETag/versionId fixam apenas a
versão observada e a confirmação posterior continua obrigatória.

### Inventário e integridade HTTPS

`HttpsTransport` usa `urllib3` com contexto TLS verificado, sem opção de desligar a
verificação. Não segue redirecionamento, não faz login e encerra 401/403. A listagem
S3 usa prefixo e percorre todas as páginas. HEAD fixa ETag e, quando disponível,
versionId; GET usa a mesma identidade com `If-Match`. Mudança de versão falha.
O download confere tamanho e MD5 de ETag simples de 32 hexadecimais. ETag de
multipart ou opaco **não é apresentado como MD5**: registra `size_only` em
`validators.integrity_method`. Isso não substitui confirmação com o oficial.

O endpoint, prefixo e a listagem podem ser próprios de outra fonte HTTPS; uma
subclasse pode implementar seu inventário e reutilizar download, metadados e
faixas. Os testes locais verificam certificado não confiável e CA confiável,
sem desligar TLS. Homologação pública de um arquivo IBGE está pendente quando
a rede da execução não alcança a fonte; teste simulado não a substitui.

A fábrica só mapeia diretórios publicados em SIA, SIH, SIM e CNES sob
`/dissemin/publicos/`; preserva integralmente o restante do caminho, incluindo
final/preliminar. Não inventa mapeamento para SIGTAP, Painel de Oncologia, SISCAN,
população ou ZIP nacional do CNES. Falha oficial sem cobertura no espelho é erro
explícito, nunca inventário vazio. O endpoint e a estrutura são descritos na
[documentação pública do espelho](https://rfsaldanha.github.io/data-projects/s3-datasus-ftp-mirror.html).
Não se executa código do mantenedor.

### Lote, cache e proveniência

Listagem e partes de um lote usam uma origem só. Se o FTP cai durante a aquisição,
o lote recomeça do inventário do espelho e baixa todas as partes necessárias.
`current.json` e o manifesto só são publicados após aquisição integral; objetos
imutáveis já obtidos podem ficar no cache, sem autorizar publicação parcial.
Arquivo único e partes `a`/`b` juntos são ambíguos e recusados; a mudança de único
para partes substitui o inventário, sem somar as duas representações.

Se `x-amz-meta-mtime` do espelho é anterior à edição oficial local, conserva-se a
cópia oficial e registra-se aviso. **Last-Modified não é a data original.** Um lote
não mistura parte oficial preservada com parte do espelho: reutiliza o lote
oficial anterior completo ou falha. Sem data original ou edição oficial local,
não é possível detectar retrocesso; o espelho permanece não confirmado.

O FTP com `refresh=True` baixa novamente. Uma identidade de versão HTTPS já
registrada e íntegra não é baixada de novo, mesmo com `refresh=True`. O cache
confere o objeto e reavalia confirmação contra a última edição oficial registrada;
um hash oficial histórico não confirma outra edição. A identidade fica num
registro de versão e a última observação oficial fica em `official-latest.json`.

Cada `SourceFile` preserva nome, bytes, SHA-256, data de download UTC e validadores,
e acrescenta `origin` (`oficial`/`espelho`), `fallback_reason`, URL real (`url`),
`official_url`, `confirmed`, `confirmed_at` e `confirmation_reason`. A data da
fonte fica em `validators.modified`; ETag, versionId e método de integridade são
separados. O campo opcional `confirmation_basis` vincula a confirmação de um
espelho à URL, SHA-256, tamanho e data da edição oficial usada na comparação.
A origem original **não muda** quando a confirmação posterior passa.
Registros antigos continuam legíveis; confirmação desconhecida não é convertida
em aprovação. Um registro incompleto com `confirmed=true` é lido como não
conferido, inclusive um espelho legado sem a base oficial vinculada; uma nova
conferência oficial pode produzir a evidência necessária. Arquivo local e HTTPS
genérico não se tornam oficiais por padrão.

### Gold: só com conferido

Um arquivo do espelho nasce **não conferido**, exceto quando data, tamanho e
SHA-256 coincidem com a **última edição oficial registrada**. Para conferência
posterior, o core baixa a edição oficial novamente, compara data, tamanho e
SHA-256 e registra resultado. Tamanho igual não basta. Exemplo de comando:

```sh
uv run python -m datasus_gateway_core.confirm \
  --cache cache --manifest RDPR2607.month.json \
  --host ftp.datasus.gov.br --directory /dissemin/publicos/SIHSUS/200801_/Dados \
  --max-bytes 536870912
```

Saídas: 0 para lote confirmado, 1 para divergência, 2 para confirmação não
concluída. Nenhuma delas publica Gold. Antes de **qualquer escrita Gold**, o
publicador deve chamar `batch.require_confirmed()`. A função levanta
`SourceIntegrityError` para lote incompleto ou qualquer arquivo não confirmado;
um teste de publicador prova que a saída não é gravada nesse caso. O core não
pode impedir uma aplicação externa de ignorar esse contrato. Dados não
confirmados servem somente a desenvolvimento e estudo.

O portão revalida a coerência da evidência: aquisição oficial exige origem
`oficial`, URL FTP igual à URL oficial, nome, instante e motivo de confirmação;
espelho exige URL HTTPS e identidade oficial vinculada que coincida com os bytes
e validadores registrados. A flag isolada não basta. A URL oficial precisa ser de
um dos hosts de `provenance.OFFICIAL_HOSTS` (`ftp.datasus.gov.br` e
`ftp2.datasus.gov.br`), comparado **exatamente** como o core o grava: host apenas
parecido, com sufixo ou prefixo, em maiúsculas, com porta ou com usuário na URL é
recusado, e a aquisição dele fica não confirmada. Isso detecta estados
incompletos ou incoerentes; o cache continua sendo armazenamento local confiável,
sem assinatura ou autenticação contra reescrita deliberada de toda a evidência.
Na leitura pelo `FileCache`, tamanho e SHA-256 dos bytes também são conferidos.
O reuso vincula cada origem conhecida às URLs oficial e real configuradas. Trocar
host, diretório ou endpoint não transfere confirmação de outra fonte: o reuso
offline estrangeiro é recusado, e uma aquisição nova exige evidência da fonte
atual. Datas de fontes distintas não são comparadas para preservar uma edição
mais nova. Originais e recibos `receipt-<hash-do-registro>.json` permanecem no
cache quando ponteiros são atualizados; legado sem origem continua apenas Bronze.

O uso do espelho é **provisório**: encerra-se quando houver canal oficial HTTPS
adequado ou por pedido do mantenedor. Divergência sem explicação na confirmação
abre revisão do uso; não se transforma divergência em confirmação automática.
Evite downloads repetidos e desnecessários: armazenamento e tráfego têm custo
para o mantenedor. Não há contorno de bloqueio, captcha, autenticação ou política
de rede. Testes reais ficam com `network`, fora da suíte padrão.

## Canal de controle FTP em transferências longas (#13)

O socket de controle habilita `SO_KEEPALIVE`; quando suportado, também configura
`TCP_KEEPIDLE=60`, `TCP_KEEPINTVL=15` e `TCP_KEEPCNT=4`. Ajustes TCP opcionais não
substituem os timeouts da aplicação nem garantem que todo firewall preserve a sessão.

O download distingue EOF limpo dos dados de timeout na resposta final do controle.
Somente um timeout de `voidresp` **depois** de ler EOF e fechar o canal de dados
pode ser aceito: o total precisa coincidir com `SIZE`, e `MDTM`/`SIZE` conhecidos
antes do RETR precisam continuar iguais numa conexão nova. A sessão antiga é
fechada e há aviso explícito. Validador ausente, tamanho divergente, mudança de
edição ou timeout no canal de dados nunca autoriza essa aceitação. A consulta
adicional de validadores aumenta o número de comandos; os limites de repetição
e de bytes temporários continuam vigentes. Igualdade de validadores não prova
imutabilidade de conteúdo republicado sob os mesmos validadores.

Use `read_range` para cabeçalhos, índices ZIP e amostras pequenas. Evite substituir
um RETR sequencial de centenas de MiB por muitas faixas grandes: seus abortos
podem provocar indisponibilidade temporária no IIS FTP. Esta entrega não adiciona
retomada REST de download nem altera o contrato de seleção de origens.

A coerência da confirmação e o vínculo do cache às URLs configuradas acompanham
o fix público da [issue #18](https://github.com/jailtoncarlos/datasus-gateway-core/issues/18),
commit `ee08ccd7cbf14462fc3ef0960cec9143c81c1c95`. Os recursos específicos desta
branch são preservados e cobertos pela suíte completa offline.
