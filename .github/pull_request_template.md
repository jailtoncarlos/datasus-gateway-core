## Estado: 🟡 NÃO PRONTO para merge

**Tipo:** Task → Feature | Feature → main | direto → main  
**Feature:**  
**Base de destino:**  
**SHA da base conferida:**  
**SHA do último commit conferido:**  
**Data da conferência:**  

### Checklist de PR pronto para merge

- [ ] **Escopo e destino:** base correta, sem conflito nem dependência bloqueante. Evidência:
- [ ] **CI:** checks aplicáveis verdes no último commit. SHA e links:
- [ ] **Revisão de código:** concluída no último commit, sem achado aberto. Revisor, SHA e link:
- [ ] **Apreciação:** todas as threads de revisão foram apreciadas pela fachada. Evidência da rodada:
- [ ] **Resolução:** todas as threads foram marcadas como resolvidas no GitHub. Evidência:
- [ ] **CA e DoD:** em `Closes`, todas as caixas pré-merge das issues fechadas estão atendidas e marcadas, com evidências listadas. Itens genuinamente pós-merge estão na seção própria e não foram marcados antecipadamente. Em `Refs`, só estão marcados os itens comprovados por este PR.
- [ ] **Conferência independente:** outra sessão conferiu as evidências de CA e DoD no SHA atual. Link:
- [ ] **Aceite final:** registrado pela parte responsável no SHA atual. Responsável e evidência:

### Obrigatório para PR com destino à main

- [ ] Todos os checkboxes pré-merge da issue da Feature estão atendidos e marcados com evidência. Os itens marcados na issue como `(pós-merge)` estão listados na seção própria. Link:
- [ ] Todas as sub-issues de nível Task exigíveis antes do merge da Feature estão fechadas. A conferência posterior tem issue vinculada e não é usada para adiar uma Task pré-merge. Link:

### Conferência final

- [ ] Todos os demais checkboxes do corpo do PR estão atendidos e marcados, inclusive os da main quando ela for o destino.

**Cascata de revisão:** Codex pelo app do GitHub → Copilot nativo do GitHub → Gemini Neon em `high` pelo `agy` → Claude Opus 5.5 em `high` pelo cliente `claude`. Passe ao próximo só se o anterior não puder concluir. Registre o motivo da troca e a revisão no SHA atual. A troca não elimina achados abertos.

**Responsável pelo aceite:** Maestro na branch da Feature; Dot/TPO na revisão final dos PRs para `main`. Parecer favorável não autoriza automaticamente o merge na `main`.

## Antes

<!-- Descreva a situação anterior e o problema que motiva o PR. -->

## Depois

<!-- Descreva o resultado observável e o que ficou fora do escopo. -->

## Como

<!-- Explique a abordagem, as decisões e a compatibilidade. Quando aplicável,
indique fonte, edição, competência, recorte, grão e efeito na publicação. -->

## Issues fechadas e referenciadas

<!-- Closes #N: este merge encerra a issue. Liste todos os checkboxes de CA/DoD
pré-merge, com evidências. Não use Closes para uma issue que ainda depende
 de conferência posterior: use Refs e só a feche após confirmar a evidência.
 Refs #N: o PR apenas contribui;
liste e marque somente os itens comprovados. Os demais ficam abertos. -->

## Evidências dos critérios de aceite

| Issue e vínculo | CA | Resultado observado | Evidência |
|---|---|---|---|
| #… · Closes ou Refs | CA… | … | Link |

## Evidências da definição de pronto

| Issue e vínculo | DoD | Resultado observado | Evidência |
|---|---|---|---|
| #… · Closes ou Refs | DoD… | … | Link |

## Tasks e PRs da Feature

<!-- No PR de integração da Feature, liste as sub-issues e seus PRs. -->

| Task | Issue | PR de integração | Estado e evidência |
|---|---|---|---|
| … | #… | #… | … |

## Conferência pós-merge

<!-- Se não houver itens, escreva "Nenhum". Se houver, liste CA/DoD já
marcados como (pós-merge) na issue, com justificativa verificável. Use
esta seção para atos que dependem do merge de fato (ex.: conferir SHA
mesclado, execução na branch de destino ou encerramento confirmado).
Não mova falhas de CI, revisão, teste ou evidência disponível antes
do merge para cá. As caixas da issue ficam abertas até a conferência.
Após o merge, registre a evidência no item de origem, marque-o e só
encerre a issue quando o restante do CA/DoD também estiver comprovado. -->

| Issue / CA ou DoD | Por que só após o merge | Responsável | Evidência esperada | Evidência obtida / estado |
|---|---|---|---|---|
| #… · CA… ou DoD… | … | … | … | Pendente pós-merge |

## Dependências, riscos e pendências

<!-- Identifique o que bloqueia o merge e o que ficou fora. Para trabalho
postergado, indique issue de destino e motivo. Quando aplicável:
migração, rollback, permissões, privacidade e supressão. -->

## Checagens

| Checagem | SHA | Resultado | Link ou comando para reproduzir |
|---|---|---|---|
| CI, teste local, homologação ou portão da Feature | … | … | … |

<!-- Separe provas sintéticas de homologação real. Em PR de Feature para
main, anexe a conferência da Feature e das tasks. Não inclua credenciais,
microdados ou evidências que exponham dados pessoais ou células protegidas. -->

<!--
Ciclo de prontidão:
1. Abra em draft, como 🟡 NÃO PRONTO para merge.
2. Se só faltar o aceite, use 🟠 VERIFICADO, AGUARDANDO ACEITE.
3. Após todos os itens pré-merge atendidos e o aceite registrado, use
   🟢 PRONTO para merge (conferido em AAAA-MM-DD, SHA XXXXXXX).
   Na mesma conferência, retire o draft e aplique a label pronto-para-merge.
4. Commit novo: volte a 🟡 e draft, remova a label e invalide a evidência que
   depende do head anterior. Se a base mudar, reconfira os itens dependentes.

Se o destino for a branch da Feature, remova somente as seções
"Obrigatório para PR com destino à main" e "Tasks e PRs da Feature".
-->
