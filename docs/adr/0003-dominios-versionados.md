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

Pydantic é a origem única dos modelos deste mecanismo. O contrato ODCS é gerado
dessa origem e nunca editado à mão; dois testes garantem isso. Um reprova o
arquivo versionado que difere do gerado. O outro lê o arquivo, reconstrói o
modelo e compara campos, tipos, obrigatoriedade e domínios. A versão emitida é a
ODCS v3.1.0, descrita abaixo. Falta provar a importação numa instância do
OpenMetadata.

Mudança é proposta pelo responsável da fonte com documento/edição e medição,
revisada tecnicamente e pelo responsável de domínio (inclusive clínico quando
couber) e aprovada pelo mantenedor do padrão. A edição anterior permanece
legível; mudança incompatível requer nova versão principal, mapeamento de
migração, janela de depreciação declarada e impacto nos consumidores. Uma tag
não é movida. O helper metadata registra versão/hash da combinação usada; não
insere campos em manifesto fechado nem recalcula indicador publicado.

## Limites desta entrega

Não estão incluídas tabelas oficiais auditadas, contrato ODCS de uma tabela real,
glossário importado, integração dos manifestos de todos os consumidores ou tag.
Os testes são sintéticos e hipóteses exigem study=True; produção as recusa.
Aprovação é declaração rastreável do processo de governança, não inferida pelo
endereço da URL nem pelo hash. Não se afirma conferência documental/PCDT sem
fonte versionada e revisão pertinente. Referências oficiais, vocabulário dos
estados de ingestão e interoperabilidade permanecem pendentes, sem decisão
silenciosa do implementador.

## Incremento de intercâmbio CA03/CA04 — perfil inicial para revisão

`SilverColumnSpec` e `SilverTableSpec` especializam os modelos comuns sem alterar
seus contratos/fingerprints. A origem única continua sendo Pydantic. Tipo Silver
é explícito (`string`, `integer`, `number`, `boolean`, `date`, `timestamp`), não
inferido de C/N de DBF; nulidade é `required`/`nullable`. O perfil herda a exigência
de chave candidata composta por nomes originais existentes. Essa hipótese não
vira PK automaticamente: somente `declare_primary_key=True` declara a restrição.
PK exige colunas não nulas; PK simples contradiz `unique=False`. Uma chave composta
não torna cada componente individualmente único. `unique=None` é desconhecido,
não `False`. Tipos/aliases dos modelos anteriores permanecem intactos.

A saída fixa **ODCS v3.1.0**, JSON Schema Draft 2019-09 publicado por Bitol
(SHA-256 `2cb7dd6fe43344d2233e0406438622681dc3ebadcf8f0d606a15b40c8f6752c0`).
O código oficial OpenMetadata **2.1.0-release**, commit
`b12eb200c9377e5a340b51dac4a68c82c7fb8d46`, registra esse perfil/default e o valida
antes da conversão nativa. Fontes: `ODCSExportService.java:25`,
`ODCSProfiles.java:25–46`, `DataContractResource.java:1418,1518` nesse commit.
Os schemas/headers locais e licenças/NOTICE estão fixados em
`tests/contracts/provenance.json`; não se consulta o schema latest na rede.

Nome/tipo/nulidade, declaração de unicidade/PK e limites de comprimento de string
usam campos do formato publicado. Isso descreve restrições, não comprova execução
pelo servidor. Domínios, regras em texto livre, larguras físicas e proibições são
preservados no schema original e identificados como documentais no relatório de
mapeamento. Não viram testes OM, enum operacional ou SQL por heurística.
`require_native_rules=True` recusa essas restrições não mapeadas. A classificação
pessoal declarada (inclusive quase-identificador) é conservada literalmente;
não cria tags do catálogo, controle de acesso ou política de sampling/profiling.
Não são emitidos exemplos de valores, e este primeiro perfil recusa listas de
valores de domínio em colunas pessoais. É um limite conservador do exportador,
não uma afirmação de que todo domínio categórico seja um dado pessoal.

O glossário é fonte Pydantic própria, com exportação CSV determinística nos
quinze headers oficiais OM 2.1.0. Só há termos **Draft**; nomes simples, pais e
hierarquia local explícita. `related_terms` não vazio é recusado, inclusive na
fronteira de exportação: o importador pinado exige destino Approved, incompatível
com este perfil exclusivamente Draft. Relações dependem de aprovação externa e
perfil futuro; não são descartadas silenciosamente nem aprovadas automaticamente.
O glossário raiz preexistente, com namespace igual a `GlossarySpec.name`, é
pré-condição da importação; o CSV declara os pais por FQN completo. Nomes com ponto, aspas, ponto-e-vírgula, dois-pontos, barra invertida ou controle
são recusados para não adivinhar escapes de FQN. Descrições suportam
vírgula/aspas/quebras de linha pelo escritor CSV. Listas internas usam o separador
oficial `;`; tokens ambíguos são recusados. Pais são exportados antes dos filhos.
Campos de identidade/tags/domínios/extensões não implementados ficam vazios;
fornecê-los como extras falha em vez de descartá-los. Referências documentais
exigem HTTPS sem credencial/consulta. Não há lookup ou criação de identidade.
Versão/origem/hash ficam no sidecar, sem adicionar headers privados ao CSV.

`examples/contracts_v1.py` é a única fonte do exemplo Silver e dos termos,
inteiramente sintéticos/H. `scripts/export_contract_examples.py --check` e pytest
conferem geração, schema e drift no CI existente. Validade do arquivo publicado
**não** prova a chamada de `/v1/dataContracts/odcs/validate/yaml` contra uma entidade
real, importação CSV com `dryRun=true`, restrições operacionais ou aprovação
normativa. Nenhum desses endpoints foi chamado. Tabelas oficiais, definições
aprovadas, interoperabilidade real e tag permanecem abertos.
