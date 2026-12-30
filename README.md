# DATASUS Gateway Core

Pacote comum de aquisição dos dados públicos do DATASUS, feito para os especialistas do ecossistema Public Data Analytics, para que nenhum deles mantenha código próprio de transporte e leitura.

## Responsabilidade

O pacote oferece o que é comum aos sistemas do DATASUS:

- transporte FTP parametrizável por servidor e diretório, com limite de bytes, cache por SHA-256 e escrita atômica;
- descompactação DBC e leitura DBF com teto de tamanho e checagem de truncamento;
- manifesto e proveniência (URL, hash, data de aquisição e versão de esquema);
- schema declarado, dicionário, perfil agregado, domínios versionados e contratos.

Fica fora o que é de cada sistema: famílias de arquivo, leiautes, modelos, regras de negócio e projeções. O pacote não calcula indicadores.

## Módulos

| Módulo | O que entrega | Origem |
|---|---|---|
| `transport` | `FtpTransport(host, directory, allowed=…)` com listagem, download, `MDTM`/`SIZE` e leitura por faixa com repetição; `LocalTransport` com o mesmo contrato | `source.py` e `catalog.py` do sia-sus-datasource (na época sia-sus-gateway); `bulk.py` e `extractor/acquisition.py` do cnes-datasource (na época cnes-gateway) |
| `dbc` | `read_dbc` e `read_dbf` com teto explícito do DBF expandido e checagem de truncamento; `read_dbf_fields` entrega nome, tipo e tamanho dos campos de DBF/DBC sem ler registros; `read_dbf_field_descriptors` inclui também as casas decimais observadas | `reader.py` do sia-sus-datasource (na época sia-sus-gateway) |
| `storage` | JSON canônico, escrita atômica, trava, `verify_object` e `FileCache` (original por SHA-256, ponteiro `current.json` e manifesto de lote) | `extractor/storage.py` e `source.py` do sia-sus-datasource (na época sia-sus-gateway); `store.py` do cnes-datasource (na época cnes-gateway) |
| `zipremote` | índice do ZIP remoto, CRC-32 por membro, busca de um membro e plano por CRC | `bulk.py` e `extractor/acquisition.py` do cnes-datasource (na época cnes-gateway) |
| `provenance` | `SourceFile`, `Listing` e `Batch`: o que o adaptador de cada gateway precisa para montar o manifesto | `Provenance` do sia-sus-datasource (na época sia-sus-gateway) |
| `https`, `sources`, `confirm` | origem provisória por HTTPS quando o FTP oficial cai, e a confirmação posterior contra o FTP | próprio do core |
| `schema`, `dictionary`, `dictionary_cli`, `profile` | schema declarado em pydantic, dicionário gerado e conferido (também por linha de comando) e perfil agregado | próprio do core |
| `domains`, `contracts`, `glossary` | busca em tabela de referência versionada, contrato ODCS e glossário para o OpenMetadata; nenhuma tabela oficial vem no pacote | próprio do core |
| `object_storage` (v0.2.0) | armazenamento das camadas em pasta local ou S3, com a mesma interface e as mesmas chaves | próprio do core |
| `layer_manifest` | contrato do manifesto Silver/Gold, recorte e edição lógica | especialistas e central |
| `manifest` (v0.2.0) | contrato do manifesto Bronze: modelos v1 e v2, JSON Schema, identidade da edição e conferência; conferência das partes da Silver e da Gold | `contracts.py` e `bronze.py` da central |
| `tabular` (v0.2.0) | gravação em Parquet com o escritor fixado e digest lógico das linhas | próprio do core |
| `settings` (v0.2.0) | configuração em TOML com a precedência parâmetro, ambiente, arquivo e pasta local | `config.py` do cnes-datasource |
| `checks` (v0.2.0) | checagens que cada repositório roda na própria CI | próprio do core |
| `errors` | erros que separam falha de conexão, arquivo ausente, integridade e leiaute | próprio do core |

O pacote define o contrato do manifesto Bronze e não monta nenhum: cada gateway tem um adaptador fino que faz isso com o que o core entrega.

### Cache de original e objeto derivado

- **Cache de original** (`FileCache`): os bytes do arquivo como a fonte os entregou, gravados como `<sha256><extensão>`, com o ponteiro `current.json` escrito só depois do hash conferido. Nada nele é recalculável: perder o cache é perder a edição observada, e a leitura offline confere tamanho e hash antes de usar.
- **Objeto derivado** (`verify_object`, `atomic_json`): o que se calcula a partir de um original (um DBF expandido, um recorte, um manifesto de lote). Pode ser refeito a partir do original, e o registro guarda caminho, tamanho e hash para conferência estrita.

**Quando baixar de novo.** Com `refresh=True`, `FileCache.acquire` sempre baixa. Como o original é gravado com o nome do seu hash, conteúdo igual cai no mesmo arquivo, e só o ponteiro registra a nova observação. Ele não pula o download quando `MDTM` e `SIZE` coincidem com o ponteiro atual, porque esses validadores iguais não provam que o conteúdo é o mesmo: só o hash prova, e o DATASUS já republicou o mesmo nome com outros bytes. Pular o download por esses validadores é decisão de cada gateway, que pode consultar `metadata` antes de chamar `acquire`.

## ZIP em fluxo e retomada (#8)

`fetch_member_into(transport, name, member, destination, max_member_bytes=...)`
exige teto explícito de expansão. `destination` recebe um Path ou callback. Os
bytes expandidos ficam num temporário e só são entregues após validar tamanho,
fim do DEFLATE e CRC-32 disponível. Um Path é substituído atomicamente; um
callback recebe blocos já verificados, mas seus próprios efeitos parciais se
falhar durante a entrega final são responsabilidade do chamador. Erro local não
repete a aquisição. `fetch_member` continua devolvendo bytes para membros pequenos.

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

Em outros transportes, `chunk_bytes` define cada faixa, com padrão de 2.000.000 de
bytes. Além das faixas de dados, há duas pequenas, para o cabeçalho e o nome. Os
validadores são conferidos antes e depois do membro; o transporte HTTPS também os
consulta a cada faixa, para não juntar bytes de edições diferentes. O nome local
precisa coincidir com o índice, e conteúdo criptografado não é aceito. Os métodos
aceitos são stored e deflate, sem ZIP64.

## Instalação

Por tag, sem índice de pacotes:

```toml
dependencies = ["datasus-gateway-core @ git+https://github.com/jailtoncarlos/datasus-gateway-core.git@v0.2.0"]
```

Versão em SemVer. Uma tag publicada nunca é movida.

## Configuração em TOML (#45)

Cada especialista declara os campos que aceita e lê todos pela mesma função:

```python
from datasus_gateway_core.settings import Option, load_settings, local_directory

settings = load_settings(
    'cnes',
    [Option('datasets_dir', default=local_directory('cnes-datasource'), path=True)],
    parameters={'datasets_dir': None},  # o que veio da linha de comando
)
settings['datasets_dir'].value   # caminho absoluto
settings['datasets_dir'].origin  # parametro, ambiente, arquivo ou padrao
```

Cada campo é decidido sozinho, do mais forte ao mais fraco:

1. **Parâmetro** de quem chama.
2. **Variável de ambiente**, com o nome da tabela e do campo: `CNES_DATASETS_DIR`.
3. **Arquivo**: a tabela `[cnes]` do `settings.toml` da pasta corrente, ou do arquivo pedido.
4. **Padrão**: a pasta local.

Caminho relativo no arquivo vale a partir da pasta do arquivo. Campo desconhecido,
valor vazio e arquivo pedido que não existe são erros. O arquivo não guarda segredo:
campo de senha, token ou chave com valor é recusado na leitura e na checagem da CI.

## Armazenamento das camadas (#43)

`object_storage` grava e lê raw, Silver e Gold em pasta local ou num servidor S3. O padrão
é a pasta local, e o S3 entra só pela configuração:

```python
from datasus_gateway_core.manifest import ScopeV2
from datasus_gateway_core.object_storage import LayerLayout, open_storage, storage_options
from datasus_gateway_core.settings import load_settings

storage = open_storage(load_settings('sia', storage_options('sia-sus-datasource')))
layout = LayerLayout('sia')
storage.create(layout.original(sha256, 'dbc'), path)      # grava uma vez, nunca sobrescreve
scope = ScopeV2(fonte='sia', familia='pa', uf='PR', escopo='uf',
                eixo_temporal='referencia', competencia='202607', periodo_parcial=False)
storage.replace(layout.current('raw', 'pa', scope), data)  # troca o ponteiro inteiro
key = layout.part('silver', 'pa', '1.0', scope, 0, 'a' * 64)
# sia/silver/pa/schema=1.0/uf=PR/escopo=uf/periodo=202607/edicao={edition_id}/part-0.parquet
```

O endereço do servidor S3 não leva caminho: `https://servidor/s3`, como o de um proxy, é recusado.

Chaves, credencial por prefixo e como provar um servidor: [docs/armazenamento.md](docs/armazenamento.md).

## Contrato do manifesto Bronze (#44)

O especialista monta o manifesto, pede a identidade da edição e confere antes de entregar:

```python
from datasus_gateway_core.manifest import edition_id, validate_bronze_manifest

manifest['edicao'] = edition_id(manifest)
validate_bronze_manifest(manifest)  # ManifestError diz o campo ou a regra
```

| Fica no core | Fica fora |
|---|---|
| modelos v1 (mês) e v2 (mês ou ano) e o [JSON Schema](docs/contracts/bronze) gerado deles | montagem: recorte, leiaute e cobertura, no especialista |
| identidade da edição | gravação, leitura fixada, ingestão e publicação, na central |
| conferência do que o schema não diz: partes, revisão, edição e derivados | mudança do contrato, decidida na central |

No v2, `escopo` tem três valores: `uf` (o arquivo inteiro de uma UF), `nacional` (o arquivo do país,
com `uf` igual a `BR`) e `municipio-<código IBGE de 7 dígitos>` (só um município, da mesma `uf`). O
modelo e o schema recusam outro valor ou um que não combine com a `uf`. O v1 não tem essa lista, para
as edições já gravadas continuarem válidas. A `uf` do v2 é uma das 27 UFs ou `BR`.

As duas versões valem ao mesmo tempo, e o manifesto diz qual usa. A conferência não altera o
manifesto. Depois de mudar um modelo, regrave os schemas com
`uv run python -m datasus_gateway_core.manifest docs/contracts/bronze`.

## Manifesto da Silver e Gold de uma fonte (#51)

O `LayerManifest` descreve uma tabela de uma edição com recorte v2, versão do schema,
partes Parquet, estado observado, pacote responsável e referência fixada da camada anterior.
A Silver aponta ao Bronze; a Gold aponta à Silver. O modelo e o schema ficam no core.

A edição lógica usa SHA-256 do JSON canônico da identidade, incluindo o recorte, a edição
anterior e os digests lógicos por número de parte. O caminho final da parte contém essa
edição; o especialista pode calcular a identidade com os nomes provisórios `part-0.parquet`,
`part-1.parquet` e assim por diante, antes de gravar os objetos nas chaves finais. O SHA-256
físico e o tamanho de cada arquivo ficam no manifesto para conferência de bytes. A ordem da
lista de partes não muda a edição. A referência fixada usa a edição e o SHA-256 do manifesto
canônico. Quando o escritor muda, preserve os objetos antigos e confira os digests antes de
promover qualquer republicação.

```python
from datasus_gateway_core.layer_manifest import layer_edition_id, layer_manifest_bytes, layer_manifest_identity

manifest['edicao'] = layer_edition_id(manifest)
# Preencher as chaves definitivas com LayerLayout.part, antes da validação final.
reference = layer_manifest_identity(manifest)
content = layer_manifest_bytes(manifest)  # bytes que correspondem à referência
```

[Schema versionado](docs/contracts/layers/layer-manifest-v1.schema.json). Para atualizá-lo,
rode `uv run python -c "from datasus_gateway_core.layer_manifest import json_schema; print(json_schema(), end='')"`
e grave o resultado no arquivo do contrato. A montagem e gravação do manifesto são do
especialista; a central decide quais referências entram na publicação.

## Parquet e digest lógico (#46)

A Silver e a Gold são Parquet. Os bytes do arquivo mudam com a versão do escritor, então cada
parte leva dois números: o SHA-256 do arquivo, para a integridade, e o digest lógico, para a
identidade. O digest só muda se as linhas mudarem.

```python
import pyarrow as pa
from datasus_gateway_core.tabular import batches_from_rows, write_parquet

schema = pa.schema([('cnes', pa.string()), ('quantidade', pa.int64())])
key = layout.part('silver', 'pa', '1.0', 'PR/202607', 0)
part = write_parquet(storage, key, schema, batches_from_rows(schema, rows))
entry = part.manifest_entry()  # chave, sha256, bytes, linhas, digest_logico e escritor
```

Quem já tem lotes do Arrow, como a saída do DuckDB, passa os lotes direto. O módulo pede o
extra `parquet`, com o pyarrow numa versão só. Trocar essa versão muda o SHA-256 de arquivos
novos e não muda o digest lógico: os testes provam as duas coisas.

Gravar de novo na mesma chave só é aceito com o mesmo SHA-256. As mesmas linhas em outra ordem dão
outro arquivo e são recusadas, embora o digest lógico seja igual.

A descrição do digest, no começo de `tabular.py`, basta para refazê-lo em outra linguagem.
`validate_table_parts`, em `manifest`, recusa a parte de Silver ou Gold sem os dois números, sem o
escritor ou fora de `.parquet`. O contrato do manifesto inteiro dessas camadas ainda não existe:
aqui está só a lista de partes que ele vai ter.

## Checagens para a CI dos repositórios

```sh
uv run python -m datasus_gateway_core.checks configuracao gravacao manifesto
```

| Checagem | O que reprova |
|---|---|
| `configuracao` | `settings.yaml` e equivalentes, módulo que lê configuração com YAML e segredo com valor em TOML versionado. No `pyproject.toml`, `ruff.toml` e `uv.toml`, conta só o segredo dentro do valor. Leitor próprio de TOML passa, e YAML para outro fim também. |
| `gravacao` | gravação direta no código do pacote: `open` para gravar, `shutil`, `write_text`, `rename`, `boto3` e Parquet por outra biblioteca. O que não é da camada leva `# fora-do-destino: <motivo>` na linha. |
| `manifesto` | cópia do schema do manifesto Bronze, modelo próprio e cálculo próprio da identidade da edição. Reconhece pelos campos, então outro tipo de manifesto passa. |

A checagem lê os arquivos que o Git versiona, sem importar o projeto. Sai com 1 se achar
desvio e com 2 se não houver o que conferir, para uma pasta errada não passar em silêncio.

## Modelo de projeto (#10)

A pasta [modelo-projeto](modelo-projeto/README.md) renderiza um especialista
Python 3.12/uv/hatchling/src com ferramentas e workflow conferidos contra o core.
A decisão de localização e seus limites estão no [ADR 0002](docs/adr/0002-modelo-projeto.md).
A renderização não sobrescreve projeto existente, não consulta rede e não inventa
`uv.lock`. O projeto gerado passa em ruff e mypy com a configuração que recebe. Um
projeto gerado já instalou o core e passou em todas as verificações, em ambiente
limpo. Falta gerar o `uv.lock` contra a tag e aplicar o modelo a um repositório do
ecossistema (#39).

## Testes

```sh
uv run pytest            # sem rede; o S3 é um servidor de ensaio local
uv run pytest -m network # consulta o FTP real do DATASUS
```

## Evolução planejada

O que falta está em issues:

- #31: homologar a origem provisória contra o FTP oficial e registrar a adoção.
- #33: escolher e aplicar a licença do repositório.
- #34: arquivo DBC real nos testes e leitura do ST do CNES sem o byte final.
- #35: auditoria comparativa com arquivos reais e decisão do parecer.
- #36: medir no FTP oficial o download longo e a busca de membro do ZIP.
- #37: montar o manifesto Bronze fora do core, só com a proveniência.
- #38: schema de um conjunto real e matriz de todos os especialistas.
- #39: fixar o modelo de projeto na tag e aplicá-lo a um repositório.
- #40: tabelas oficiais de domínio, glossário real e uso na Silver.

Os especialistas trocam o commit fixado do core pela tag em cada repositório.

## Mecanismo de domínios versionados (#11)

`datasus_gateway_core.domains` fornece modelos pydantic 2 para tabela/edição de
referência e `Standardizer` para normalização local por lookup. Esta é uma
**entrega parcial do mecanismo**, sem tabelas oficiais fabricadas. Produção
recusa qualquer referência não aprovada; hipóteses só funcionam com `study=True`.
Ver [referências pendentes](src/datasus_gateway_core/references/README.md) e
[ADR 0003](docs/adr/0003-dominios-versionados.md).

- Município de 6 para 7 dígitos vem do código de 7 da tabela fixada, sem adivinhação.
- UF, sexo, raça/cor, CID-10, CNES, SIGTAP e instrumento usam códigos/aliases da
  edição fornecida. Rótulos Unicode são texto decodificado pelo adaptador; bytes
  de códigos são ASCII, sem inferir codificação. Zero é preservado quando está
  no domínio, nunca usado para preencher ausência.
- SIGTAP exige competência exata; não busca outra versão para fazer o valor passar.
- CBO percorre os cinco níveis/pais declarados. Faixas etárias são intervalos da
  referência e não há corte de PCDT inventado no código.
- Datas usam formato explícito; idade é em anos completos na data do evento,
  com objetos date (não timestamps). Aniversário de 29/02 em ano não bissexto
  exige política explícita (`feb28`/`mar1`) fixada no padrão e incluída em seu hash;
  não há escolha clínica implícita. Ausência e valor inválido têm resultados distintos.

`read_standard(path)` lê um artefato local versionado, sem serviço em runtime.
`verify_source_blob(table, path)` confere o original por hash, sem aprová-lo.
`standardizer.metadata()` identifica a mesma combinação de tabelas usada nos
índices, para o adaptador registrar no contrato Silver apropriado. Não escreve
manifestos de outro contrato nem altera número já publicado.

**Ainda não há:** tabelas oficiais por dimensão, vocabulário dos estados de ingestão
e integração com os especialistas. Os testes usam só tabelas sintéticas.

### Como adotar o padrão

1. Fixe a versão do core e o arquivo do padrão (`DomainStandard` em JSON) usados pela
   sua Silver. Leia-o com `read_standard(path)`.
2. Confira o original de cada tabela com `verify_source_blob(table, path)`.
3. Crie um `Standardizer(standard)` e passe cada código por
   `normalize(dimensao, valor, competence=...)`. Ausência volta como `None`, e código
   fora da tabela gera erro. Não troque o erro por nulo nem por zero.
4. Converta datas com `normalize_iso_date` e calcule a idade com
   `standardizer.age_at_event(nascimento, evento)`.
5. Grave `standardizer.metadata()` no manifesto da Silver. É o que diz com qual
   edição cada linha foi padronizada.
6. Declare a tabela com `SilverTableSpec` e gere o contrato com `render_odcs_json`.

### Como mudar uma tabela de referência

1. Acrescente a edição nova, com origem, versão, data e hashes. Não altere a anterior.
2. Publique um `DomainStandard` com `standard_version` novo. Código retirado ou com
   outro sentido pede versão principal nova e o mapeamento do antigo para o novo.
3. Lance uma versão nova do core. Quem está fixado na anterior continua lendo a
   edição antiga, com o mesmo resultado.
4. Cada especialista atualiza quando puder, regrava a Silver e registra a versão nova
   no manifesto. Compare as contagens das duas edições antes de trocar.

## Contratos Silver e glossário (#11)

`datasus_gateway_core.contracts` exporta uma declaração Silver explícita para
ODCS **v3.1.0**. `SilverTableSpec`/`SilverColumnSpec` especializam os modelos
Pydantic existentes, sem interpretar DBF como tipo SQL nem promover uma chave
candidata a PK sem a opção explícita. `datasus_gateway_core.glossary` exporta
termos **Draft** no CSV de quinze headers do OpenMetadata **2.1.0-release**,
commit `b12eb200c9377e5a340b51dac4a68c82c7fb8d46`.

```sh
uv run python scripts/export_contract_examples.py
uv run python scripts/export_contract_examples.py --check
```

A fonte única é `examples/contracts_v1.py`; as saídas versionadas ficam em
`docs/contracts/v1/`. São somente metadados sintéticos/H, sem registros, domínios
normativos ou aprovação clínica. Oráculos públicos/licenças/NOTICE e hashes
estão em `tests/contracts/`. O validador JSON Schema é dependência de desenvolvimento,
não do runtime de exportação.

Domínios/regras livres/proibições e classificação pessoal são preservados com
seu alcance declarado: custom properties não equivalem a regras executadas no
OM. `require_native_rules=True` recusa restrições sem representação estruturada no ODCS.
No perfil Draft, `related_terms` deve ser vazio: o importador OM exige destinos
Approved, aprovação que este gerador não inventa. O glossário raiz deve existir
previamente com namespace igual a `GlossarySpec.name`; pais usam FQN explícito.
Não são criadas tags/identidades do catálogo, nem exemplos de valores pessoais.
Consulte o [ADR e os limites do perfil](docs/adr/0003-dominios-versionados.md).
Ainda não houve importação no OpenMetadata nem aprovação dos termos.

## Rastreabilidade

Critérios de aceite da versão: [#6](https://github.com/jailtoncarlos/datasus-gateway-core/issues/6). O que falta: [issues abertas](https://github.com/jailtoncarlos/datasus-gateway-core/issues).

## Schema, dicionário e perfil (#9)

`datasus_gateway_core.schema` fornece `Origin`, `ColumnSpec` e `DatasetSpec` em
pydantic 2. Identificadores internos são ingleses; aliases públicos são portugueses.
`versao_contrato=1.0` identifica o formato. JSON Schema é gerado exclusivamente
por `model_json_schema()`. Especialistas derivam os tipos comuns para metadados
próprios, anotando o tipo estendido das colunas para poder validá-lo depois.
Coleções do modelo não são cópias profundamente congeladas.

`dictionary.render_dictionary(spec, source_ref)` gera Markdown determinístico de
todos os campos, com referência e SHA-256 canônico do schema. Extensões de coluna
entram no fingerprint e no documento. `check_dictionary` acusa qualquer drift;
`check_columns` confere nomes originais, tipos, largura física e casas decimais
quando declaradas. Tipos desconhecidos e tamanhos descritivos ambíguos falham,
exigindo adaptação explícita. Largura `None` significa não contratada, sem falsa
alegação de validação. `observe_dbf_columns(path)` lê descritores reais de DBF/DBC,
sem carregar registros nem descompactar o arquivo.

A chave candidata declara nomes originais existentes. Medida de agregação
condicional exige regra documentada. Preserve a versão/vigência do leiaute ao
montar o schema a conferir; não compare arquivo antigo com todas as colunas de
uma edição nova. O core não escolhe sozinho regras clínicas ou de uma fonte.

```sh
uv run python examples/uf_api.py  # regenera somente os artefatos do exemplo
uv run python -m datasus_gateway_core.dictionary_cli json-schema --output contrato.json
uv run python -m datasus_gateway_core.dictionary_cli generate \
  --schema schema-do-especialista.json --output dicionario.md
uv run python -m datasus_gateway_core.dictionary_cli check \
  --schema schema-do-especialista.json --dictionary dicionario.md --dbf original.dbc
```

A CLI também aceita `--columns descritores-observados.json` no lugar de `--dbf`.
Esses descritores devem vir da fonte real, nunca de uma cópia do próprio schema.
A CLI genérica valida `DatasetSpec`; modelos estendidos usam a API Python com
seu tipo próprio. Os testes da suíte padrão fazem a conferência sobre uma fixture
DBF sintética real e acusam coluna extra/ausente, tipo e largura divergentes.
Artefatos gerados versionados do exemplo também são conferidos pela suíte.

`profile.profile_rows(spec, rows, cuts=..., max_rows=...)` mede preenchimento,
cardinalidade em faixas e unicidade exata da chave nas linhas fornecidas. Zero e
`False` são preenchidos, distintos de ausência. Não altera os valores originais nem infere
que a fonte inteira está coberta. Unicidade e cardinalidade usam representação
tipada, sem coerção entre texto, número e binário. Cortes reconhecem rótulos
ASCII acolchoados de DBF sem emitir os bytes originais. Cortes só usam coluna não pessoal com
`domain_values` e `domain_origin`; valor fora do domínio nunca vira rótulo bruto.
Chaves/distintos são HMACs efêmeros em memória, sem serializar segredo, hash de
linha ou exemplo. Cardinalidade satura na faixa `1000+`. Limite de linhas
excedido falha sem produzir relatório parcial (padrão explícito: um milhão).

Contagens de 1 a 4 viram `<5`. Se houver uma delas em qualquer partição, a
supressão complementar conservadora protege também todos os totais e marginais
positivos do perfil (`suprimido`), evitando recuperação por subtração entre suas
tabelas. Unicidade fica desconhecida quando protegida. A política é deliberadamente
mais restritiva que suprimir uma célula isolada; não promete proteção contra
qualquer combinação externa de recortes. Não publique perfis sobrepostos sem revisão.

```sh
uv run python -m datasus_gateway_core.dictionary_cli profile \
  --schema schema-do-especialista.json --rows linhas.jsonl --output perfil.json
uv run python -m datasus_gateway_core.dictionary_cli matrix \
  --schema primeiro.json --schema segundo.json --output matriz.md
```

`render_bus_matrix(schemas, profiles=None)` ordena conjuntos/dimensões e mostra o
nível mais fino. Sem perfil, preenchimento é explicitamente não medido. Com perfil,
a identidade do schema deve coincidir; somente então entram estados completo,
parcial, vazio ou suprimido. Uma declaração de nulidade não é medição.

O [ADR](docs/adr/0001-schema-declarado-pydantic.md) registra a fonte única e a regra
de origem versionada. O [exemplo de UF](docs/examples/uf-api.md) é estrutural,
com origem `H`: a reconferência da edição oficial permanece pendente por acesso
à rede. Não é apresentado como conjunto real homologado, nem encerra o CA01.
Matriz integrada de todos os consumidores, tag e rastreio de adoção permanecem
pendentes. Nenhum indicador publicado foi recalculado nesta entrega.

### Como um especialista adota

1. Declare um `DatasetSpec` por conjunto de dados, a partir do leiaute oficial da
   fonte: grão, chave candidata, medidas e, em cada coluna, tipo, tamanho, domínio,
   papel, classificação de dado pessoal e a origem do campo.
2. Gere o dicionário com `render_dictionary` ou com o comando `generate`, e versione
   os dois arquivos no mesmo commit.
3. No CI, rode `check` contra uma fixture pequena. No computador que tem o arquivo
   real, rode `check --dbf original.dbc`.
4. Meça preenchimento, cardinalidade e unicidade com `profile_rows` no arquivo real.
   O padrão para em um milhão de linhas; informe `max_rows` para arquivos maiores.
5. Entregue o schema à central, que gera a matriz de barramento com todos.

Mudou o leiaute? Mude o schema e gere de novo. O dicionário nunca é editado à mão.

As regras vêm do que falhou num projeto anterior com dicionário extenso:

| O que acontecia | O que este modelo faz |
|---|---|
| O dicionário era escrito à mão a partir dos modelos do banco | O dicionário inteiro sai do schema |
| Só rótulos e valores de domínio eram gerados, com origem | Todo campo tem origem declarada: documento, medição ou hipótese |
| O CI só conferia se o nome da tabela aparecia; coluna nova passava sem documentação | O conferidor recusa coluna a mais, coluna a menos, tipo ou tamanho diferente e dicionário desatualizado |
| Dado pessoal, unidade, regras de qualidade e exemplos não eram sistemáticos | São campos do schema; o modelo não guarda exemplo de valor pessoal |
| Uma regra exigia fonte versionada, mas dependia de alguém lembrar | A referência e o SHA-256 do schema vão no documento, e o teste os confere |

## Esquema de consulta contextual (#9)

`schema.QueryDatasetSpec` descreve campos lógicos de uma consulta, sem declarar
um cabeçalho físico ou unicidade de registros. Somente esse modelo acrescenta
`query_contract_version="query-1.0"` e `key_scope="query_context"`; sua
`candidate_key` é obrigatoriamente vazia. `DatasetSpec` continua exigindo chave
física no validador existente, com a mesma serialização e identidade anteriores.

`context_key` nomeia componentes externos de metadados que identificam o contexto
ou a célula consultada. Deve ser não vazia, única e sem componentes em branco;
esses nomes não precisam existir em `columns`. Não se criam colunas fictícias
para descrever os componentes de contexto. `columns` contém apenas campos
lógicos declarados, inclusive medidas quando houver, não cabeçalhos DBF inferidos.

Cada `QueryField(column_name, source_key, axis)` relaciona uma coluna canônica
existente à chave real no eixo `row`, `column`, `filter` ou `measure`. O par
eixo/chave é único; nenhuma linha de consulta é obrigatória genericamente.
`dictionary.validate_query_spec` confere esse contrato sem relaxar
`validate_spec` para esquemas físicos. `ObservedQueryField` contém somente
`axis` e `source_key` lidos da observação independente; `check_query_fields`
rejeita campos novos, ausentes, em outro eixo ou duplicados. O adaptador deve
observar as chaves reais, nunca construir a observação a partir do esperado.

Dicionário, conferência do dicionário e matriz de barramento escolhem o validador
pelo tipo do esquema. Fingerprints continuam incluindo extensões do especialista.
`check_columns` e `profile_rows` recusam consultas contextuais; a matriz também
recusa associar a elas um perfil físico. Não há medição de preenchimento,
cardinalidade ou unicidade de linhas a partir de opções de consulta. Qualquer
perfil contextual futuro exige contrato próprio. Os exemplos e testes desta
extensão são exclusivamente sintéticos e não homologam uma fonte real.
A CLI reconhece consultas JSON somente com os dois discriminadores exatos
`query_contract_version="query-1.0"` e `key_scope="query_context"`. Tag
incompleta ou desconhecida é recusada, sem inferir consulta de uma chave vazia.
`generate` e `matrix` usam os mesmos renderizadores; `check` exige
`--query-fields observados.json`, com objetos contendo apenas `axis` e
`source_key`, em vez de `--columns`/`--dbf`. `profile` continua recusando consulta.
Sem discriminadores, o carregamento físico anterior é preservado. O comando
`json-schema` gera o contrato contextual quando os esquemas selecionados são
consultas explícitas; sem seleção ou somente com esquemas físicos mantém o
contrato anterior. Misturar contratos físicos e contextuais nessa operação é
recusado, sem inferir qual classe deve prevalecer.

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
podem provocar indisponibilidade temporária no IIS FTP. O download
completo não é retomado do meio.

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

### CRC-32 observado do arquivo adquirido (#5)

`RemoteValidators.crc32` é opcional, inteiro unsigned de 32 bits (zero é válido).
`SourceFile` conserva esse validador na serialização; registros legados continuam
legíveis e o campo ausente conserva o formato padrão anterior. O escopo são os
bytes integrais adquiridos pelo FileCache: CRC de membro ZIP não é CRC do arquivo
ZIP e não é promovido automaticamente à proveniência do arquivo inteiro.

Quando informado por um transporte, o cache compara o CRC com os bytes recebidos
antes de publicar objeto/ponteiro. A divergência é integridade, não autoriza
fallback, e também é verificada ao reutilizar objeto em cache. CRC não substitui
SHA-256 nem confirmação oficial.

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

## Integridade física do DBF (#3)

Antes de entregar qualquer registro, `read_dbf` confere o terminador do cabeçalho
e exige a área física declarada: `header_size + numrecords * record_size` bytes.
O byte EOF final é opcional. `read_dbf` tolera bytes além dele; `read_dbc` recusa
o DBF expandido com mais de um byte além do declarado. Registros excluídos ocupam a mesma área física,
mesmo sem aparecer na saída. Contar dicionários não basta: o parser pode produzir
um dicionário parcial quando o último registro está incompleto. A verificação
de contagem permanece como defesa adicional. Bytes crus, projeção, memo e teto
de expansão DBC conservam seus contratos anteriores. Os testes novos são
sintéticos; não atendem à fixture real exigida no CA-05 da #3.

O terminador (0x0D) precisa estar no último byte do cabeçalho. No Visual FoxPro
(versões 0x30, 0x31 e 0x32), ele também pode vir antes dos 263 bytes de vínculo
com o banco, como na família ABO do SIA. Um cabeçalho com outro byte nessa posição
é recusado por `read_dbf`, `read_dbc` e `read_dbf_field_descriptors`, com a mesma
mensagem. É o caso do ST do CNES desde 202010, que tem 0x00 ali e que o `dbfread`
também não lê sozinho.

A largura declarada de cada registro também deve ser igual a um byte de exclusão
mais a soma das larguras dos descritores interpretados pelo `dbfread==2.0.7`.
A conferência ocorre antes de entregar linhas ou descritores e vale inclusive
para tabelas sem registros. Campos C acima de 255 bytes usam o byte alto
interpretado pelo parser; descritores de flags de nulidade também entram na soma.
Isso não declara suporte a todas as variantes DBF: mantém a interpretação do parser
fixado e não lê memo nem registros ao consultar apenas os descritores.
