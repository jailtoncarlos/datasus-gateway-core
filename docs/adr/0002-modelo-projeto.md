# ADR 0002 — Modelo versionado na pasta do core

Estado: proposta implementada parcialmente para revisão — #10.

A pasta `modelo-projeto/` evolui com a versão do core que instala. Não se cria
repositório adicional nem dependência de um serviço externo. O pacote usa
hatchling/src, Python 3.12, uv e pydantic 2; ferramentas e workflow são conferidos
contra o core por testes, sem escolher versões independentes.

Distribuição é um slug com hífens e pacote Python usa o mesmo nome com sublinhados,
como `sih-sus-datasource` e `sih_sus_datasource`. A regra vem da
public-data-analytics#39, revista pela public-data-analytics#56. Dois especialistas
nasceram antes dela:

| Pacote antigo | Tratamento | Situação em 28/12/2026 |
|---|---|---|
| `sia_gateway` | corrigido para `sia_sus_datasource` | feito: é o nome usado na `main` do especialista |
| `cnes` | corrigir para `cnes_datasource`, com o comando `cnes` mantido; decisão do responsável em 17/12/2026 | exceção temporária: a `main` ainda usa `cnes`, e a troca está na public-data-analytics#56 |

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

Pendências: lock contra a tag e aplicação em projeto vazio. Não houve release, mudança de número publicado ou criação
de repositório. A escolha de publicar a tag continua com o responsável.
