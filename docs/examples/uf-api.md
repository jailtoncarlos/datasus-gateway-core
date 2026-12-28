# UF — exemplo estrutural da API v1

> Gerado de `examples/uf_api.py`. Não editar à mão.
> SHA-256 do schema declarado: `57bd7031ae081c576b8712e334b9149823c7d2e9f20080e257064b9d6b9fc03e`.

## Conjunto

| Atributo | Declaração |
|---|---|
| versao_contrato | 1.0 |
| id | ibge.uf.api.v1.example |
| nome | UF — exemplo estrutural da API v1 |
| fonte | IBGE API de Localidades |
| localizacao | https://servicodados.ibge.gov.br/api/v1/localidades/estados |
| leiaute | Resposta JSON v1 (id, sigla, nome, regiao); conferir edição antes da adoção produtiva. |
| acesso | HTTPS público, sem credencial |
| formato | JSON |
| periodicidade | sob demanda |
| defasagem | não aferida |
| republicacao | nova observação preserva original por hash; não sobrescrever edição histórica |
| grao | Uma linha por UF retornada pelo endpoint; não representa pessoas. |
| chave_candidata | id |
| instrumento | — |
| dimensoes_ausentes | {"tempo":"Endpoint não declara data de evento; aquisição não vira data do fenômeno."} |
| proibicoes | Não juntar informação de pessoa ao exemplo. |
| limites | Exemplo completo da estrutura declarada, não de domínio ou cobertura aferidos.; Tipo e nulidade devem ser reconferidos no contrato oficial versionado antes da produção.; Sem largura física contratada; size=None não afirma conferência de tamanho. |

## Colunas

### id

| Atributo | Declaração |
|---|---|
| nome | id |
| nome_original | id |
| descricao | Código da UF |
| tipo | integer |
| tamanho | — |
| casas_decimais | — |
| nulidade | não aferida |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | Não converter código ausente em zero. |
| papel | identificador_tecnico |
| agregacao | — |
| dimensao_conformada | UF |
| nivel_mais_fino | UF |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"API de Localidades IBGE v1, seção Estados, https://servicodados.ibge.gov.br/api/docs/localidades#api-UFs-estadosGet; reconferência da edição documental pendente nesta execução sem DNS.","tipo":"H"} |

### sigla

| Atributo | Declaração |
|---|---|
| nome | abbreviation |
| nome_original | sigla |
| descricao | Sigla da UF |
| tipo | text |
| tamanho | — |
| casas_decimais | — |
| nulidade | medida no perfil |
| dominio | Domínio oficial da API, ainda não fixado neste exemplo. |
| origem_dominio | API de Localidades IBGE v1, seção Estados, https://servicodados.ibge.gov.br/api/docs/localidades#api-UFs-estadosGet; reconferência da edição documental pendente nesta execução sem DNS. |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | UF |
| nivel_mais_fino | UF |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"API de Localidades IBGE v1, seção Estados, https://servicodados.ibge.gov.br/api/docs/localidades#api-UFs-estadosGet; reconferência da edição documental pendente nesta execução sem DNS.","tipo":"H"} |

### nome

| Atributo | Declaração |
|---|---|
| nome | name |
| nome_original | nome |
| descricao | Nome da UF, não nome de pessoa |
| tipo | text |
| tamanho | — |
| casas_decimais | — |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | atributo |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"API de Localidades IBGE v1, seção Estados, https://servicodados.ibge.gov.br/api/docs/localidades#api-UFs-estadosGet; reconferência da edição documental pendente nesta execução sem DNS.","tipo":"H"} |

### regiao

| Atributo | Declaração |
|---|---|
| nome | region |
| nome_original | regiao |
| descricao | Objeto de região (id, sigla, nome) |
| tipo | json |
| tamanho | — |
| casas_decimais | — |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | regiao |
| nivel_mais_fino | região |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"API de Localidades IBGE v1, seção Estados, https://servicodados.ibge.gov.br/api/docs/localidades#api-UFs-estadosGet; reconferência da edição documental pendente nesta execução sem DNS.","tipo":"H"} |
