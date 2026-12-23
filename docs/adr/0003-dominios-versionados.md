# ADR 0003 — Padrão de valores no pacote, catálogo como leitor

Estado: mecanismo implementado parcialmente para revisão — #11.

A decisão da issue coloca o padrão de valores e suas tabelas versionadas no
core. Especialistas gravam a Silver com a edição fixada; o catálogo observa e
não é dependência de execução. Não se cria serviço de consulta de domínio nem
se desloca a normalização para o agregador.

`DomainStandard`, `ReferenceTable`, `ReferenceSource` e `ReferenceRow` são modelos
pydantic 2. JSON Schema sai dos modelos. O normalizador compila índices uma vez
por edição e usa apenas tabelas locais. Dados aprovados não são escolhidos por
um ponteiro latest: SIGTAP exige competência exata. Cada edição registra origem,
versão, instante UTC, hash do original e hash canônico dos registros. Verificar
bytes não concede sozinho aprovação normativa.

A conversão de município de 6 para 7 dígitos usa a ponte formada pelos códigos de
7 dígitos da tabela efetiva; não calcula um dígito para adivinhar município que
não existe. Aliases ambíguos são recusados. Códigos permanecem texto; zero não
vira nulo nem nulo vira zero. Datas têm formato de entrada explícito; idade usa
a data do evento, sem relógio do processo. Hierarquia CBO usa os pais/níveis
fornecidos, e faixas etárias são dados de referência, sem corte clínico embutido. O caso de aniversário de 29/02 exige política
explícita na edição do padrão, com efeito no hash, em vez de escolher fevereiro
ou março silenciosamente.

## Origem única, governança e versões

Pydantic é a origem única dos modelos deste mecanismo. O futuro contrato ODCS
será gerado dessa origem e deverá ter teste de equivalência, em vez de manter
dois schemas manuais. A versão exata do ODCS deve ser a que a instância alvo do
OpenMetadata efetivamente importa, comprovada por teste; não é inventada aqui.

Mudança é proposta pelo responsável da fonte com documento/edição e medição,
revisada tecnicamente e pelo responsável de domínio (inclusive clínico quando
couber) e aprovada pelo mantenedor do padrão. A edição anterior permanece
legível; mudança incompatível requer nova versão principal, mapeamento de
migração, janela de depreciação declarada e impacto nos consumidores. Uma tag
não é movida. O helper metadata registra versão/hash da combinação usada; não
insere campos em manifesto fechado nem recalcula indicador publicado.

## Limites desta entrega

Não estão incluídas tabelas oficiais auditadas, contrato ODCS homologado,
glossário importado, integração dos manifestos de todos os consumidores ou tag.
Os testes são sintéticos e hipóteses exigem study=True; produção as recusa.
Aprovação é declaração rastreável do processo de governança, não inferida pelo
endereço da URL nem pelo hash. Não se afirma conferência documental/PCDT sem
fonte versionada e revisão pertinente. Referências oficiais, vocabulário dos
estados de ingestão e interoperabilidade permanecem pendentes, sem decisão
silenciosa do implementador.
