# Identidade Bronze histórica — #44 CA02

Data: 30/12/2026. Base Feature `feat/51-manifestos-camadas`
`673e4b3ca3ddf4a9b559621b852329df279e2128`. Contrato do core publicado
na tag `v0.2.0` (`c2d17a903412a453508db459969e65826fedbb3d`).
Prova independente em diretórios temporários a partir dos commits fixados,
com Python 3.12.13, sem consulta de aquisição nem alteração dos consumidores.

## CNES G1 real — edição preservada

O [estudo G1](https://github.com/jailtoncarlos/public-data-analytics/blob/87582f29e48db8e35e068871dde7e9be66a1109e/docs/study/evidencias/g1-202607/cnes/README.md)
registra originalmente o manifesto candidato, a evidência do FTP/HTTPS oficiais,
a referência fixada e os hashes do recorte. O candidato e os objetos estão no
armazenamento local autorizado da central, `.local/g1-202607/cnes/`. Foi
recuperado o original candidato de metadados, preservado em
[`tests/fixtures/bronze/g1-cnes-202607.json`](../../../tests/fixtures/bronze/g1-cnes-202607.json).
A fixture guarda somente campos do contrato, identificação da origem,
identidade e hashes, sem registros do CNES.

| Evidência | Identificação |
|---|---|
| Edição Bronze v1 | `33d03a79b90b0f496585c6bb045abce8c72a0c32d48e168c6962fe254e018457` |
| Manifesto em bytes canônicos, 1.446 bytes | `61864c3244ef50d29468177b5b8fcdd7f51b43c0bce415e8d90d93e5c0b644e2` |
| Original `tbEstabelecimento202607.csv`, 298.709.559 bytes | `877ca79392c283fbee5a913a5c84b07e918a1cf121a3660383bd5252e47238db` |
| Dimensão derivada, 148.651 bytes | `cd4e7602e6f47630f63589a510fd045ba01ea8ed7b3af34c796d99f20c13f93d` |
| Diretório central ZIP observado, 7.825 bytes | `5c98ac529d7dc88a76f2ccdbbcbb6af0250c6d648496bdce169f4c834ebcdca3` |
| Recorte | CNES, cadastro-mensal, referência 202607, PR, `municipio-4106902` |
| Especialista histórico | commit `65cd1b42185eebc6ff1b71cd6c1d451319d1d29f`, wheel `5a99d4c04e4794aeaf3df5c5c967e3b6d5d5a2719e91a587e0548422849ffb82` |

O manifesto em `cnes-f01-candidate.json` tem SHA-256 igual ao valor publicado
em 15/12/2026. O registro histórico em `bronze-linked/manifests/by-edition/`
contém a linha de hash seguida dos mesmos bytes do candidato. O
`cnes-f01-reference.json` fixa ambos os identificadores. Na consulta a esse
registro, `PinnedReader(FileBlobStore(...), ManifestRef(...))` da central
histórica `0f7f7a9f50aa54598832bfe191ba1f6835e620da` leu e conferiu a parte;
o mesmo leitor da adoção do core, `015fdbf67e6a70379fc2abfc87ae95dcd5b7e69f`,
validou o manifesto e reconferiu todos os 298.709.559 bytes por hash/tamanho
com `verify_originals`. Os hashes de dimensão derivada e do diretório do ZIP
foram medidos novamente nos arquivos preservados. A comparação usa a edição
observada, sem alegar que continua sendo a última publicação da fonte.

A identidade armazenada do CNES é igual à calculada pelo `edition_id` da
central histórica, pelo contrato da versão publicada v0.2.0, pelo contrato da
Feature atual e pelo `edition_id` importado pela central atual. O teste de
regressão do core confere os bytes do candidato, valida pelo modelo Bronze
v1 e pelo JSON Schema gerado e verifica a identidade histórica.

## Outros candidatos G0/G1 e adaptadores

Adoção central PR #157 (HEAD `015fdbf67e6a70379fc2abfc87ae95dcd5b7e69f`,
merge `f7354839fe8fdb4f10394670c6e20194774c2740`) já conferiu sete candidatos.
A recomputação independente nesta Feature e na release v0.2.0 validou os
oito manifestos, incluindo o CNES G1 acima. O oráculo de identidade da central
de 15/12 e o atual produziram os mesmos valores em todos os oito.

| Candidato | Edição que permaneceu igual | Natureza |
|---|---|---|
| G0 CNES | `ba1917c8311db387ad05f9258a60ec633fffd58e4f031061fd5177d2c6b73dec` | Sintética |
| G0 SIA | `3b3bccb1cabdb6b947501418cba6eaa7ff86865746bc6a308daaeb9e8f57b5a2` | Sintética |
| G1 CNES Curitiba | `33d03a79b90b0f496585c6bb045abce8c72a0c32d48e168c6962fe254e018457` | Real |
| G1 PA partes | `a193e925d23b4812ef95fe9f347aa9e9d67d8f34e30a92ee13d1d73e9fce9fad` | Real |
| G1 PA atual | `eafe3e7cf4743d58f5d6847fcdddf391c12feae88e787dcf3d2d0afe6f97485d` | Real |
| G1 PA histórica | `b40d4a701d626621d8978bdb6f84dc7265e34113b1a6f9065cdc0b20865cc21f` | Real |
| G1 SIGTAP 202606 | `044e4826193706fa697331bd6cc4e40b71b68fecd267bbb94778efd085ec5916` | Real |
| G1 SIGTAP 202607 | `9e62aa1739c3eed9d668dc217e672a38edd3e45b9f8d1deb2b0b2951a7a41abf` | Real |

A função de identidade do especialista SIA `b6028c7eccd77350cecf2981a4350b05342f8852`
reproduziu os cinco manifestos G1 PA e SIGTAP. Seus 11 testes F01 passaram
contra o core da Feature. Em SIH (`a08d457bd166f5f89ef1624009db250e9de7897b`),
os 21 testes nativos do adaptador passaram; as fixtures oficial e espelho
emitiram a edição `28ea446027e379ea86a3560b163ea723614e56ea564c7351e189612c20595473`
igual ao core e aos dois leitores da central. Em SIM
(`fbaf432132d23a1f6e5161e6f1549ee7c6a74d17`), os 34 testes nativos de manifesto
v1/v2 passaram. A montagem sintética final e preliminar, oficial e espelho,
produziu os mesmos IDs na central histórica (v1) e central atual (v1/v2)
e no core. O contrato v2 distingue final/preliminar sem inventar mês.
SIH e SIM não fazem parte dos oito candidatos históricos G0/G1 examinados;
seus testes acima são de paridade dos adaptadores com as fixtures nativas.

## Critérios independentes e pendências

| Item #44 | Situação nesta prova |
|---|---|
| CA01 | Os schemas v1 e v2 da base central anterior à adoção `6a07c140bfafdb5e2b88bd8ea72f19c112c04225` são iguais byte a byte aos versionados no core: v1 `97d4bba9e6d5cadfd22090393bd0072fa6153bf4eb04a107376f037e1d4e0fa7`, v2 `480788b70240f4e31b4f33677f15600a4547b9c0966829fb97e308f15c834253`. Os testes conferem também a geração dos modelos. |
| CA02 | Oito edições históricas, incluindo CNES real e cinco candidatos SIA/SIGTAP, e paridade dos três adaptadores, conforme evidências acima. |
| CA03/CA04/CA05 | Contratos v1/v2 simultâneos, conferência de partes/revisão/identidade e limite do módulo à validação pura, cobertos em `tests/test_manifest.py`. Nenhuma API estrutural precisou ser alterada. |
| CA06 | As práticas de lote/retomada e quarentena dependem de #54 e da adoção nos especialistas; permanece aberto. |
| CA07 | O core já acusa modelos, schema copiado e identidade própria. Reexecutada a checagem sobre 108 arquivos Python/JSON da central adotada, zero achados. Nos snapshots SIA, SIH e SIM, dois achados em cada: cálculo legado de identidade nos módulos `f01.py`/`manifest.py` e cópia do schema v1 nas fixtures. A adoção dos consumidores e dos workflows permanece pendente. |
| CA08 | Aceito anteriormente no PR central #157. |
| DoD01 | CI central #157 aprovada; revisão e CI desta contribuição pendentes. |
| DoD02 | Manter a publicação/tag da Feature sob coordenação. A fundação Bronze está em v0.2.0; uma nova tag com as demais entregas permanece pendente. |
| DoD-TRACE | Evidência/ADR e aceite da Feature sob coordenação; adoção universal da checagem ainda pendente. |

O core não monta, grava ou lê manifestos de especialistas. Esta contribuição
acrescenta a fixture histórica de metadados, um teste e o presente estudo;
a verificação da parte original usa a leitura fixada da central. As provas do
CA07 foram diagnósticos em snapshots de Git isolados, sem mudanças nos
consumidores nem workflows. O escopo do manifesto de lote do CA06 será
coordenado após a aquisição incremental #54.

Checagens locais na Feature: 214 testes focados de manifesto, camada e
arquitetura, 1.079 testes de regressão aprovados, 1 skip previsto de S3 real,
7 testes network desmarcados. Ruff, formatação, mypy e diff check aprovados.
