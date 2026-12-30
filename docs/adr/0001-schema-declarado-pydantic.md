# ADR 0001 — Pydantic como origem única do contrato e do dicionário

Estado: contrato #9 publicado na tag v0.2.0; adoção e homologação por conjunto acompanhadas na Task #38.

## Decisão

O schema declarado é um modelo pydantic 2 (`DatasetSpec`, `ColumnSpec`, `Origin`).
Aliases públicos em português e identificadores internos em inglês são
preservados. O formato tem `versao_contrato=1.0`; cada relatório registra o
SHA-256 canônico do schema exato. JSON Schema vem de `model_json_schema()`;
não existe gerador paralelo de JSON Schema digitado à mão.

O dicionário e a matriz são derivados determinísticos, com origem e aviso de
arquivo gerado. Nenhuma alteração manual em uma linha do dicionário substitui
mudança no modelo. A conferência compara o arquivo versionado byte a byte e
os descritores reais da fonte com o schema. Tipo desconhecido, largura ambígua,
coluna extra/ausente e divergência falham explicitamente. Nenhum conferidor
copia os descritores do próprio schema para fingir leitura da fonte.

Foi descartado manter metadados separados e manuais por especialista: isso
permite que coluna nova passe sem documentação. Também não se infere regra de
negócio a partir de amostra: medição não vira norma. Origem `H` é hipótese;
`D` exige documento versionado e localização, `M` exige medição rastreável.

## Extensão e compatibilidade

Especialistas podem derivar modelos pydantic com metadados específicos. O
fingerprint usa `serialize_as_any=True` para não perder extensões de coluna.
Para validar JSON de extensões, o especialista declara também o tipo estendido
na anotação de `columns` e usa seu próprio modelo; a CLI genérica valida somente
`DatasetSpec`. Não remove extensões silenciosamente. Nomes da chave candidata
são nomes originais da fonte. Agregação condicional exige regra documentada.

Campos opcionais novos têm padrões; os aliases anteriores são mantidos.
Mudança incompatível exige nova versão do contrato, migração documentada e
regeração rastreável; não altera silenciosamente números já publicados.

## Privacidade e medição

O perfil não emite exemplos de valor. Cortes só usam domínio explícito de coluna
não pessoal; entrada fora do domínio vira rótulo reservado, sem ecoar o valor.
Cardinalidade é publicada por faixa. Chaves e distintos usam HMACs efêmeros em
memória, nunca persistidos ou serializados. Limite de linhas excedido falha sem
relatório parcial.

Se qualquer contagem de 1 a 4 existir no perfil ou em seus cortes, a supressão
complementar conservadora protege todos os totais e marginais positivos: pequenos
viram `<5`, demais viram `suprimido`. Zeros continuam zeros, e nulidade não vira
zero. O estado de unicidade fica desconhecido quando a supressão impede divulgar
a conclusão. Isso evita subtração entre as tabelas do mesmo perfil, ao custo de
maior supressão. Não é garantia contra toda informação externa; publique apenas
saídas revisadas, sem combinar perfis de recortes sobrepostos arbitrariamente.

## Pendências

O exemplo de UF é estrutural, com origem `H`, até reconferir o documento oficial
na rede e fixar sua edição. O [estudo da Task #38](../studies/analysis/2026-12-30-schema-real/README.md)
traz a declaração e o perfil real do arquivo PA PR 202607 parte b, com
descritores físicos conferidos e SHA-256 do original. A matriz gerada do estudo
inclui as declarações compatíveis dos especialistas e mede o preenchimento
apenas quando o perfil é da mesma versão. Lacunas de cobertura e representação
continuam abertas e são apontadas junto da matriz. A tag v0.2.0 contém o PR #24.
