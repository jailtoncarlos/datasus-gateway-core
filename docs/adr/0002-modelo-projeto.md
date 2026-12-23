# ADR 0002 — Modelo versionado na pasta do core

Estado: proposta implementada parcialmente para revisão — #10.

A pasta `modelo-projeto/` evolui com a versão do core que instala. Não se cria
repositório adicional nem dependência de um serviço externo. O pacote usa
hatchling/src, Python 3.12, uv e pydantic 2; ferramentas e workflow são conferidos
contra o core por testes, sem escolher versões independentes.

Distribuição é um slug com hífens e pacote Python usa sublinhados. Exceção
existente requer alias/migração local rastreável; o modelo não autoriza renomear
consumidores nem publicar detalhes de seus repositórios.

A instalação final exige tag imutável. Falta de tag não autoriza inventar lock,
checksum, credencial ou prova de CI. O renderizador não consulta rede e nunca
sobrescreve projeto não vazio. Autenticação somente em canal externo ao código.

Reuso de workflow por tag é o destino preferido. Até testar acesso e resolução,
a cópia derivada é conferida por igualdade, sem afirmar que a condição de
exceção já foi demonstrada. Nenhum workflow operacional foi modificado.

Pendências: lock por tag, instalação SSH privada, aplicação em projeto vazio e
registro de exceções. Não houve release, mudança de número publicado ou criação
de repositório. A escolha de publicar a tag continua com o responsável.
