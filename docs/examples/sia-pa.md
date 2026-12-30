# SIA PA — produção ambulatorial, edição PR 202607

> Gerado de `examples/sia_pa.py`. Não editar à mão.
> SHA-256 do schema declarado: `309116e7293b0fc790147f319750583ab846521f603bce6aed081183f8ab7540`.

## Conjunto

| Atributo | Declaração |
|---|---|
| versao_contrato | 1.0 |
| id | sia.pa.raw.pr.202607 |
| nome | SIA PA — produção ambulatorial, edição PR 202607 |
| fonte | ftp://ftp.datasus.gov.br/dissemin/publicos/SIASUS/200801_/Dados |
| localizacao | PA{UF}{AAMM}[a-z]?.dbc, recorte PR 202607 |
| leiaute | SIA-LAYOUT-2019-07.txt §2.3 (L156); o arquivo real tem 62 colunas (60 no leiaute e em 2019) |
| acesso | FTP público do DATASUS, sem credencial |
| formato | DBC (DBF compactado) |
| periodicidade | mensal, por mês de processamento e UF; meses grandes vêm em partes |
| defasagem | o processamento traz atendimentos de meses anteriores; ver a defasagem medida no estudo |
| republicacao | o mesmo nome pode ser republicado e as partes (a, b…) trocadas; a biblioteca compara SHA-256 |
| grao | uma linha é um registro de produção processado no mês PA_MVM; o sentido muda com PA_DOCORIG |
| chave_candidata | PA_MVM; PA_AUTORIZ; PA_CMP; PA_PROC_ID; PA_DOCORIG |
| instrumento | PA_DOCORIG |
| dimensoes_ausentes | {"raca_cor":"Código cru não é dimensão conformada; exige conversão da fonte."} |
| proibicoes | Não combinar idade, sexo, residência, CNES e mês no detalhe publicado. |
| limites | Chave candidata mede unicidade no arquivo; exclusiva para APAC P/S em observações anteriores.; BPA-C é produção consolidada, sem paciente. Repetição de linha não é duplicata a remover.; Preenchimento físico não mede coleta clínica: BPA-C traz códigos sentinela em sexo e raça/cor.; Perfil de uma parte física não comprova volume ou cobertura do mês inteiro.; As três colunas derivadas do especialista não integram o cabeçalho DBC físico. |

## Colunas

### PA_CODUNI

| Atributo | Declaração |
|---|---|
| nome | PA_CODUNI |
| nome_original | PA_CODUNI |
| descricao | CNES do estabelecimento executante |
| tipo | C |
| tamanho | 7 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | cnes |
| nivel_mais_fino | estabelecimento (7 dígitos) |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L159","tipo":"D"} |

### PA_GESTAO

| Atributo | Declaração |
|---|---|
| nome | PA_GESTAO |
| nome_original | PA_GESTAO |
| descricao | UF + município IBGE do gestor, ou UF0000 sob gestão estadual |
| tipo | C |
| tamanho | 6 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | município 6 dígitos ou UF |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L161","tipo":"D"} |

### PA_CONDIC

| Atributo | Declaração |
|---|---|
| nome | PA_CONDIC |
| nome_original | PA_CONDIC |
| descricao | Sigla do tipo de gestão em que o estado ou município está habilitado |
| tipo | C |
| tamanho | 2 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L163","tipo":"D"} |

### PA_UFMUN

| Atributo | Declaração |
|---|---|
| nome | PA_UFMUN |
| nome_original | PA_UFMUN |
| descricao | UF + município IBGE onde está o estabelecimento |
| tipo | C |
| tamanho | 6 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | municipio |
| nivel_mais_fino | município, 6 dígitos (sem verificador) |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L164","tipo":"D"} |

### PA_REGCT

| Atributo | Declaração |
|---|---|
| nome | PA_REGCT |
| nome_original | PA_REGCT |
| descricao | Código da regra contratual |
| tipo | C |
| tamanho | 4 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L165","tipo":"D"} |

### PA_INCOUT

| Atributo | Declaração |
|---|---|
| nome | PA_INCOUT |
| nome_original | PA_INCOUT |
| descricao | Incremento outros |
| tipo | C |
| tamanho | 4 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L166","tipo":"D"} |

### PA_INCURG

| Atributo | Declaração |
|---|---|
| nome | PA_INCURG |
| nome_original | PA_INCURG |
| descricao | Incremento urgência |
| tipo | C |
| tamanho | 4 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L167","tipo":"D"} |

### PA_TPUPS

| Atributo | Declaração |
|---|---|
| nome | PA_TPUPS |
| nome_original | PA_TPUPS |
| descricao | Tipo de estabelecimento |
| tipo | C |
| tamanho | 2 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | tipo |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L168","tipo":"D"} |

### PA_TIPPRE

| Atributo | Declaração |
|---|---|
| nome | PA_TIPPRE |
| nome_original | PA_TIPPRE |
| descricao | Tipo de prestador |
| tipo | C |
| tamanho | 2 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L169","tipo":"D"} |

### PA_MN_IND

| Atributo | Declaração |
|---|---|
| nome | PA_MN_IND |
| nome_original | PA_MN_IND |
| descricao | Estabelecimento mantido ou individual |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L170","tipo":"D"} |

### PA_CNPJCPF

| Atributo | Declaração |
|---|---|
| nome | PA_CNPJCPF |
| nome_original | PA_CNPJCPF |
| descricao | CNPJ do estabelecimento executante; o nome do campo admite CPF de prestador individual |
| tipo | C |
| tamanho | 14 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | identificador_tecnico |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | identificador_direto |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L171","tipo":"D"} |

### PA_CNPJMNT

| Atributo | Declaração |
|---|---|
| nome | PA_CNPJMNT |
| nome_original | PA_CNPJMNT |
| descricao | CNPJ da mantenedora, ou zeros |
| tipo | C |
| tamanho | 14 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | identificador_tecnico |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L172","tipo":"D"} |

### PA_CNPJ_CC

| Atributo | Declaração |
|---|---|
| nome | PA_CNPJ_CC |
| nome_original | PA_CNPJ_CC |
| descricao | CNPJ do órgão que recebeu por cessão de crédito, ou zeros |
| tipo | C |
| tamanho | 14 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | identificador_tecnico |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L173","tipo":"D"} |

### PA_MVM

| Atributo | Declaração |
|---|---|
| nome | PA_MVM |
| nome_original | PA_MVM |
| descricao | Mês de processamento (movimento); é o mês do nome do arquivo |
| tipo | C |
| tamanho | 6 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | tempo_processamento |
| nivel_mais_fino | mês (AAAAMM) |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L174","tipo":"D"} |

### PA_CMP

| Atributo | Declaração |
|---|---|
| nome | PA_CMP |
| nome_original | PA_CMP |
| descricao | Mês de realização do atendimento (competência) |
| tipo | C |
| tamanho | 6 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | tempo_atendimento |
| nivel_mais_fino | mês (AAAAMM) |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L175","tipo":"D"} |

### PA_PROC_ID

| Atributo | Declaração |
|---|---|
| nome | PA_PROC_ID |
| nome_original | PA_PROC_ID |
| descricao | Procedimento SIGTAP realizado |
| tipo | C |
| tamanho | 10 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | procedimento_sigtap |
| nivel_mais_fino | procedimento (10 dígitos) |
| dado_pessoal | dado_sensivel |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L176","tipo":"D"} |

### PA_TPFIN

| Atributo | Declaração |
|---|---|
| nome | PA_TPFIN |
| nome_original | PA_TPFIN |
| descricao | Tipo de financiamento da produção |
| tipo | C |
| tamanho | 2 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | tipo |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L177","tipo":"D"} |

### PA_SUBFIN

| Atributo | Declaração |
|---|---|
| nome | PA_SUBFIN |
| nome_original | PA_SUBFIN |
| descricao | Subtipo de financiamento da produção |
| tipo | C |
| tamanho | 4 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L178","tipo":"D"} |

### PA_NIVCPL

| Atributo | Declaração |
|---|---|
| nome | PA_NIVCPL |
| nome_original | PA_NIVCPL |
| descricao | Complexidade do procedimento |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | nível |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L205","tipo":"D"} |

### PA_DOCORIG

| Atributo | Declaração |
|---|---|
| nome | PA_DOCORIG |
| nome_original | PA_DOCORIG |
| descricao | Instrumento de registro que originou a linha; o grão do PA muda com ele |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | {"A": "RAAS – atenção domiciliar", "B": "RAAS – psicossocial", "C": "BPA consolidado (BPA-C)", "I": "BPA individualizado (BPA-I)", "P": "APAC – procedimento principal", "S": "APAC – procedimento secundário"} |
| origem_dominio | SIA-LAYOUT-2019-07.txt (leiaute) |
| valores_dominio | A; B; C; I; P; S |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | instrumento |
| nivel_mais_fino | instrumento |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L206","tipo":"D"} |

### PA_AUTORIZ

| Atributo | Declaração |
|---|---|
| nome | PA_AUTORIZ |
| nome_original | PA_AUTORIZ |
| descricao | Número da APAC ou da autorização do BPA-I (UFAATsssssssd) |
| tipo | C |
| tamanho | 13 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | no BPA-I não é obrigatório nem criticado |
| papel | identificador_tecnico |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | quase_identificador |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L209","tipo":"D"} |

### PA_CNSMED

| Atributo | Declaração |
|---|---|
| nome | PA_CNSMED |
| nome_original | PA_CNSMED |
| descricao | CNS do profissional executante |
| tipo | C |
| tamanho | 15 |
| casas_decimais | 0 |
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
| dado_pessoal | identificador_direto |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L212","tipo":"D"} |

### PA_CBOCOD

| Atributo | Declaração |
|---|---|
| nome | PA_CBOCOD |
| nome_original | PA_CBOCOD |
| descricao | Ocupação do profissional (CBO) |
| tipo | C |
| tamanho | 6 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | CBO 6 |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L213","tipo":"D"} |

### PA_MOTSAI

| Atributo | Declaração |
|---|---|
| nome | PA_MOTSAI |
| nome_original | PA_MOTSAI |
| descricao | Motivo de saída ou permanência, ou zeros |
| tipo | C |
| tamanho | 2 |
| casas_decimais | 0 |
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
| dado_pessoal | dado_sensivel |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L214","tipo":"D"} |

### PA_OBITO

| Atributo | Declaração |
|---|---|
| nome | PA_OBITO |
| nome_original | PA_OBITO |
| descricao | Indicador de óbito (APAC) |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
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
| dado_pessoal | dado_sensivel |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L215","tipo":"D"} |

### PA_ENCERR

| Atributo | Declaração |
|---|---|
| nome | PA_ENCERR |
| nome_original | PA_ENCERR |
| descricao | Indicador de encerramento (APAC) |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L216","tipo":"D"} |

### PA_PERMAN

| Atributo | Declaração |
|---|---|
| nome | PA_PERMAN |
| nome_original | PA_PERMAN |
| descricao | Indicador de permanência (APAC) |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L217","tipo":"D"} |

### PA_ALTA

| Atributo | Declaração |
|---|---|
| nome | PA_ALTA |
| nome_original | PA_ALTA |
| descricao | Indicador de alta (APAC) |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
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
| dado_pessoal | dado_sensivel |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L218","tipo":"D"} |

### PA_TRANSF

| Atributo | Declaração |
|---|---|
| nome | PA_TRANSF |
| nome_original | PA_TRANSF |
| descricao | Indicador de transferência (APAC) |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L219","tipo":"D"} |

### PA_CIDPRI

| Atributo | Declaração |
|---|---|
| nome | PA_CIDPRI |
| nome_original | PA_CIDPRI |
| descricao | CID-10 principal |
| tipo | C |
| tamanho | 4 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | ausência vem como zeros, não como branco |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | cid10 |
| nivel_mais_fino | subcategoria (até 4 caracteres, sem ponto) |
| dado_pessoal | dado_sensivel |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L220","tipo":"D"} |

### PA_CIDSEC

| Atributo | Declaração |
|---|---|
| nome | PA_CIDSEC |
| nome_original | PA_CIDSEC |
| descricao | CID-10 secundário |
| tipo | C |
| tamanho | 4 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | ausência vem como zeros, não como branco |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | cid10 |
| nivel_mais_fino | subcategoria (até 4 caracteres, sem ponto) |
| dado_pessoal | dado_sensivel |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L221","tipo":"D"} |

### PA_CIDCAS

| Atributo | Declaração |
|---|---|
| nome | PA_CIDCAS |
| nome_original | PA_CIDCAS |
| descricao | CID-10 de causas associadas |
| tipo | C |
| tamanho | 4 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | cid10 |
| nivel_mais_fino | subcategoria (até 4 caracteres, sem ponto) |
| dado_pessoal | dado_sensivel |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L222","tipo":"D"} |

### PA_CATEND

| Atributo | Declaração |
|---|---|
| nome | PA_CATEND |
| nome_original | PA_CATEND |
| descricao | Caráter de atendimento |
| tipo | C |
| tamanho | 2 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L223","tipo":"D"} |

### PA_IDADE

| Atributo | Declaração |
|---|---|
| nome | PA_IDADE |
| nome_original | PA_IDADE |
| descricao | Idade do paciente em anos |
| tipo | C |
| tamanho | 3 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | anos |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | idade |
| nivel_mais_fino | idade simples (anos) |
| dado_pessoal | quase_identificador |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L224","tipo":"D"} |

### IDADEMIN

| Atributo | Declaração |
|---|---|
| nome | IDADEMIN |
| nome_original | IDADEMIN |
| descricao | Idade mínima do procedimento no SIGTAP, replicada na linha |
| tipo | C |
| tamanho | 3 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | anos |
| regras | — |
| papel | atributo |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L225","tipo":"D"} |

### IDADEMAX

| Atributo | Declaração |
|---|---|
| nome | IDADEMAX |
| nome_original | IDADEMAX |
| descricao | Idade máxima do procedimento no SIGTAP, replicada na linha |
| tipo | C |
| tamanho | 3 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | anos |
| regras | — |
| papel | atributo |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L226","tipo":"D"} |

### PA_FLIDADE

| Atributo | Declaração |
|---|---|
| nome | PA_FLIDADE |
| nome_original | PA_FLIDADE |
| descricao | Compatibilidade da idade com a faixa do SIGTAP |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | {"0": "idade não exigida", "1": "compatível com o SIGTAP", "2": "fora da faixa do SIGTAP", "3": "idade inexistente", "4": "idade em branco"} |
| origem_dominio | SIA-LAYOUT-2019-07.txt (leiaute) |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | atributo |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L229","tipo":"D"} |

### PA_SEXO

| Atributo | Declaração |
|---|---|
| nome | PA_SEXO |
| nome_original | PA_SEXO |
| descricao | Sexo do paciente |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | sexo |
| nivel_mais_fino | sexo |
| dado_pessoal | quase_identificador |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L232","tipo":"D"} |

### PA_RACACOR

| Atributo | Declaração |
|---|---|
| nome | PA_RACACOR |
| nome_original | PA_RACACOR |
| descricao | Raça/cor do paciente |
| tipo | C |
| tamanho | 2 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | {"01": "Branca", "02": "Preta", "03": "Parda", "04": "Amarela", "05": "Indígena", "99": "Sem informação"} |
| origem_dominio | SIA-LAYOUT-2019-07.txt (leiaute) |
| valores_dominio | — |
| unidade | — |
| regras | 99 (sem informação) vedado a partir de 04/2023 pelas notas oficiais; código só do SIA (no SIM, 3 é Amarela e 4 é Parda): para juntar com outra base, use `RACA_COR_CATEGORIA` |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | dado_sensivel |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L233","tipo":"D"} |

### PA_MUNPCN

| Atributo | Declaração |
|---|---|
| nome | PA_MUNPCN |
| nome_original | PA_MUNPCN |
| descricao | UF + município de residência do paciente; no BPA-C não é residência (não há paciente) |
| tipo | C |
| tamanho | 6 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | dimensao |
| agregacao | — |
| dimensao_conformada | municipio |
| nivel_mais_fino | município, 6 dígitos (sem verificador) |
| dado_pessoal | quase_identificador |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L235","tipo":"D"} |

### PA_QTDPRO

| Atributo | Declaração |
|---|---|
| nome | PA_QTDPRO |
| nome_original | PA_QTDPRO |
| descricao | Quantidade produzida (apresentada) |
| tipo | N |
| tamanho | 11 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | medida |
| agregacao | soma |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L237","tipo":"D"} |

### PA_QTDAPR

| Atributo | Declaração |
|---|---|
| nome | PA_QTDAPR |
| nome_original | PA_QTDAPR |
| descricao | Quantidade aprovada; não é número de pessoas nem de exames |
| tipo | N |
| tamanho | 11 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | medida |
| agregacao | soma |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L238","tipo":"D"} |

### PA_VALPRO

| Atributo | Declaração |
|---|---|
| nome | PA_VALPRO |
| nome_original | PA_VALPRO |
| descricao | Valor produzido (apresentado) |
| tipo | N |
| tamanho | 20 |
| casas_decimais | 2 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | R$ |
| regras | — |
| papel | medida |
| agregacao | soma |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L239","tipo":"D"} |

### PA_VALAPR

| Atributo | Declaração |
|---|---|
| nome | PA_VALAPR |
| nome_original | PA_VALAPR |
| descricao | Valor aprovado |
| tipo | N |
| tamanho | 20 |
| casas_decimais | 2 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | R$ |
| regras | — |
| papel | medida |
| agregacao | soma |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L240","tipo":"D"} |

### PA_UFDIF

| Atributo | Declaração |
|---|---|
| nome | PA_UFDIF |
| nome_original | PA_UFDIF |
| descricao | UF de residência diferente da UF do estabelecimento |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | {"0": "mesma", "1": "diferente"} |
| origem_dominio | SIA-LAYOUT-2019-07.txt (leiaute) |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | atributo |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L242","tipo":"D"} |

### PA_MNDIF

| Atributo | Declaração |
|---|---|
| nome | PA_MNDIF |
| nome_original | PA_MNDIF |
| descricao | Município de residência diferente do município do estabelecimento |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | {"0": "mesma", "1": "diferente"} |
| origem_dominio | SIA-LAYOUT-2019-07.txt (leiaute) |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | atributo |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L245","tipo":"D"} |

### PA_DIF_VAL

| Atributo | Declaração |
|---|---|
| nome | PA_DIF_VAL |
| nome_original | PA_DIF_VAL |
| descricao | Diferença entre valor unitário da tabela e do gestor × quantidade aprovada |
| tipo | N |
| tamanho | 20 |
| casas_decimais | 2 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | R$ |
| regras | — |
| papel | medida |
| agregacao | soma |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L248","tipo":"D"} |

### NU_VPA_TOT

| Atributo | Declaração |
|---|---|
| nome | NU_VPA_TOT |
| nome_original | NU_VPA_TOT |
| descricao | Valor unitário do procedimento na tabela VPA |
| tipo | N |
| tamanho | 20 |
| casas_decimais | 2 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | R$ |
| regras | — |
| papel | medida |
| agregacao | nao_aditiva |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L250","tipo":"D"} |

### NU_PA_TOT

| Atributo | Declaração |
|---|---|
| nome | NU_PA_TOT |
| nome_original | NU_PA_TOT |
| descricao | Valor unitário do procedimento na tabela SIGTAP |
| tipo | N |
| tamanho | 20 |
| casas_decimais | 2 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | R$ |
| regras | — |
| papel | medida |
| agregacao | nao_aditiva |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L251","tipo":"D"} |

### PA_INDICA

| Atributo | Declaração |
|---|---|
| nome | PA_INDICA |
| nome_original | PA_INDICA |
| descricao | Situação da produção |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
| nulidade | medida no perfil |
| dominio | {"0": "não aprovado", "5": "aprovado total", "6": "aprovado parcial"} |
| origem_dominio | SIA-LAYOUT-2019-07.txt (leiaute) |
| valores_dominio | — |
| unidade | — |
| regras | — |
| papel | atributo |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L253","tipo":"D"} |

### PA_CODOCO

| Atributo | Declaração |
|---|---|
| nome | PA_CODOCO |
| nome_original | PA_CODOCO |
| descricao | Código de ocorrência |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L255","tipo":"D"} |

### PA_FLQT

| Atributo | Declaração |
|---|---|
| nome | PA_FLQT |
| nome_original | PA_FLQT |
| descricao | Indicador de erro de quantidade produzida |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L256","tipo":"D"} |

### PA_FLER

| Atributo | Declaração |
|---|---|
| nome | PA_FLER |
| nome_original | PA_FLER |
| descricao | Indicador de erro de corpo da APAC |
| tipo | C |
| tamanho | 1 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L257","tipo":"D"} |

### PA_ETNIA

| Atributo | Declaração |
|---|---|
| nome | PA_ETNIA |
| nome_original | PA_ETNIA |
| descricao | Etnia indígena do paciente |
| tipo | C |
| tamanho | 4 |
| casas_decimais | 0 |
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
| dado_pessoal | dado_sensivel |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L258","tipo":"D"} |

### PA_VL_CF

| Atributo | Declaração |
|---|---|
| nome | PA_VL_CF |
| nome_original | PA_VL_CF |
| descricao | Valor do complemento federal |
| tipo | N |
| tamanho | 20 |
| casas_decimais | 2 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | R$ |
| regras | — |
| papel | medida |
| agregacao | soma |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L259","tipo":"D"} |

### PA_VL_CL

| Atributo | Declaração |
|---|---|
| nome | PA_VL_CL |
| nome_original | PA_VL_CL |
| descricao | Valor do complemento local |
| tipo | N |
| tamanho | 20 |
| casas_decimais | 2 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | R$ |
| regras | — |
| papel | medida |
| agregacao | soma |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L260","tipo":"D"} |

### PA_VL_INC

| Atributo | Declaração |
|---|---|
| nome | PA_VL_INC |
| nome_original | PA_VL_INC |
| descricao | Valor do incremento |
| tipo | N |
| tamanho | 20 |
| casas_decimais | 2 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | R$ |
| regras | — |
| papel | medida |
| agregacao | soma |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L261","tipo":"D"} |

### PA_SRV_C

| Atributo | Declaração |
|---|---|
| nome | PA_SRV_C |
| nome_original | PA_SRV_C |
| descricao | Serviço especializado e classificação (CNES); o leiaute grafa PA_SRC_C |
| tipo | C |
| tamanho | 6 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L262","tipo":"D"} |

### PA_INE

| Atributo | Declaração |
|---|---|
| nome | PA_INE |
| nome_original | PA_INE |
| descricao | Identificador nacional de equipe (INE) |
| tipo | C |
| tamanho | 10 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L264","tipo":"D"} |

### PA_NAT_JUR

| Atributo | Declaração |
|---|---|
| nome | PA_NAT_JUR |
| nome_original | PA_NAT_JUR |
| descricao | Natureza jurídica do estabelecimento |
| tipo | C |
| tamanho | 4 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA-LAYOUT-2019-07.txt L287","tipo":"D"} |

### PA_FNTORC

| Atributo | Declaração |
|---|---|
| nome | PA_FNTORC |
| nome_original | PA_FNTORC |
| descricao | Hipótese: fonte orçamentária; coluna do arquivo real fora do leiaute 2019-07 |
| tipo | C |
| tamanho | 2 |
| casas_decimais | 0 |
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
| origem | {"referencia":"SIA PA, significado não confirmado no leiaute 2019-07; descritor físico medido","tipo":"H"} |

### PA_VL_CRD

| Atributo | Declaração |
|---|---|
| nome | PA_VL_CRD |
| nome_original | PA_VL_CRD |
| descricao | Hipótese: valor de crédito financeiro; coluna do arquivo real fora do leiaute 2019-07 |
| tipo | N |
| tamanho | 20 |
| casas_decimais | 2 |
| nulidade | medida no perfil |
| dominio | — |
| origem_dominio | — |
| valores_dominio | — |
| unidade | — |
| regras | Unidade e agregação dependem de confirmação documental da semântica. |
| papel | medida |
| agregacao | — |
| dimensao_conformada | — |
| nivel_mais_fino | — |
| dado_pessoal | nao_pessoal |
| origem | {"referencia":"SIA PA, significado não confirmado no leiaute 2019-07; descritor físico medido","tipo":"H"} |
