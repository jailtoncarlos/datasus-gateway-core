# ADR 0002 — Modelo versionado na pasta do core

Estado: modelo implementado; atualização do lock e da conferência — #39.

A pasta `modelo-projeto/` evolui com a versão do core que instala. Não se cria
repositório adicional nem dependência de um serviço externo. O pacote usa
hatchling/src, Python 3.12, uv e pydantic 2; ferramentas e workflow são conferidos
contra o core por testes, sem escolher versões independentes.

Distribuição é um slug com hífens e pacote Python usa o mesmo nome com sublinhados,
como `sih-sus-datasource` e `sih_sus_datasource`. Use essa convenção para projetos
novos; em migrações, preserve os comandos públicos e documente os nomes antigos.
Dois especialistas nasceram antes dela:

| Pacote antigo | Tratamento | Situação em 28/12/2026 |
|---|---|---|
| `sia_gateway` | corrigido para `sia_sus_datasource` | feito: é o nome usado na `main` do especialista |
| `cnes` | corrigir para `cnes_datasource`, com o comando `cnes` mantido; decisão do responsável em 17/12/2026 | exceção temporária: a `main` ainda usa `cnes` |

O modelo não renomeia projeto existente.

## Alternativa descartada

Um repositório separado só para o modelo. Ele teria versão própria e poderia
divergir das ferramentas e do CI do core sem que nenhum teste acusasse.

## Instalação do core

A instalação final exige tag imutável. Falta de tag não autoriza inventar lock,
checksum ou prova de CI. O core é público desde 17/12/2026, então a instalação é por
`git+https`, sem chave nem token. O renderizador não consulta rede e nunca
sobrescreve projeto não vazio.

## Ferramentas e CI

O `mypy` usa o plugin do pydantic, no core e no modelo. Sem ele, um schema que usa
os nomes internos em inglês reprova no modo estrito, embora funcione.

O workflow do modelo é uma cópia, com teste que acusa diferença em relação ao do
core. Um workflow reutilizável, chamado por tag, pode substituí-la depois que a tag
existir.

O lock do modelo corresponde à tag `v0.2.0` publicada, com commit fixado e
hashes dos pacotes. O renderizador mantém a estrutura e troca o nome da
distribuição. Outra tag exige nova resolução do lock. A CI existente executa
o teste de schema, dicionário versionado e cabeçalho da fixture sintética na
etapa pytest. A publicação de nova tag continua com o responsável.
