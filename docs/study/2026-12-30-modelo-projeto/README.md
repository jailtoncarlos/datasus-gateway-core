# Homologação do modelo de projeto — #39

Data: 30/12/2026. Base do core `46d1e9d5507da42b540920770610349098a8f94d`.
O modelo da #10 (merge do PR #27 `b707de1cefb78f32bb2d1c638b8ffeddd472cec7`)
está contido na tag `v0.2.0` (`c2d17a903412a453508db459969e65826fedbb3d`),
confirmado por ancestralidade Git. Essa tag já oferece o gerador e conferidor
do dicionário. O PR #50 ajustou a tag padrão do renderizador para a v0.2.0.

## Lock e projeto novo

Em um diretório novo, Python 3.12.13 e uv 0.12.2 resolveram 21 pacotes a partir do
modelo da base, com cache uv exclusivamente do ensaio, configuração Git global/
sistema desabilitada e prompt de credenciais desabilitado. A instalação limpa
baixou o core público via HTTPS no commit da tag. As dependências de registro
vieram de `pypi.org` e `files.pythonhosted.org`, com hashes e sem credenciais.

O template `uv.lock.in` conserva a resolução real, trocando somente o nome da
raiz editable por `@PROJECT@`. SHA-256 do template
`1b924d7149d77fbaa45c28d00dd1145cd17775701463e7f1ef3b55ff78681566`.
A renderização de `zeta-datasource` em outro diretório produziu `uv.lock` de
SHA-256 `f2265fc7d8f47f6f181f6344ef53b559c98950d701317f37d5a001d95faced3c`.
`uv lock --check --offline` e `uv sync --frozen --offline --group dev`
aprovaram a resolução com o cache preparado. A instalação tem 20 pacotes na
plataforma, incluindo Pydantic 2.14.4, pytest 9.2.0, Ruff 0.17.8 e mypy 1.20.2.
A escolha de outra tag omite o lock padrão e exige resolução explícita.

O roteiro do [modelo](../../../modelo-projeto/README.md) produz a documentação
inicial com o gerador do próprio core. O teste do modelo compara o dicionário
versionado com a declaração Pydantic e lê os descritores de um DBF sintético
criado em temporário, independente do schema. A etapa pytest do workflow já
existente executa esse teste. O arquivo de workflow e as configurações globais
continuam os mesmos.

A execução local no repositório sintético, inicializado com Git sem remoto,
conferiu quatro arquivos Python com Ruff e dois módulos com mypy; os dois testes
passaram com o core instalado da tag. O dicionário gerado para
`zeta_datasource.example` teve SHA-256
`12590931a94835eedb8b9de6cef47ea7dd0694dae7dc32829e768318badd7f9c`.
Duas mutações temporárias distintas foram recusadas: alteração somente de texto
do dicionário retornou `SchemaConsistencyError` por documento divergente; DBF
estruturalmente válido de largura 2 em vez de 3 retornou `SchemaConsistencyError`
por tamanho observado divergente. Restauradas as fixtures, 2 testes passaram.
Nenhum dado real foi empregado.

## Prova histórica de CI privada

Foi consultado o status privado do especialista SIM e as revisões publicadas
para o próprio titular. O PR inicial [#4](https://github.com/jailtoncarlos/sim-sus-datasource/pull/4)
partiu de `6dbcfa959f0e36e75a83b2628916999f0a8795a7`, árvore que continha apenas
`README.md`. Acrescentou pyproject, lock, layout src, marcador py.typed, testes
sintéticos e workflow do modelo. O HEAD `1fd5c23e92eb766f798651bc44cbd98f88cc71a2`
passou instalação, lint, tipos e testes com core público por HTTPS fixado em
commit, antes de existir a tag. [CI da estrutura inicial](https://github.com/jailtoncarlos/sim-sus-datasource/actions/runs/50774118472/job/156683801640).

O mesmo repositório privado adotou a tag v0.2.0 pelo
[PR #17](https://github.com/jailtoncarlos/sim-sus-datasource/pull/17), HEAD
`f13f5bc1a1919ea12da6d57b0766b289055e1286`. Seu lock fixa a tag e o commit
`c2d17a903412a453508db459969e65826fedbb3d`. O workflow tem permissões de leitura
para checkout e instala com `uv sync --frozen --group dev`; não injeta segredo
ou credencial para a dependência pública. A instalação, lint, tipos e testes
foram conferidos como SUCCESS no HEAD. [CI da instalação pela tag](https://github.com/jailtoncarlos/sim-sus-datasource/actions/runs/52579265399/job/162691580882).
Estas duas provas históricas satisfazem a aplicação em repositório inicialmente
vazio de código e a instalação por tag em CI privada. A nova conferência
schema/dicionário/fixture foi executada na prova local acima, com a versão
publicada, e integra a suíte do template atualizado.

## Matriz de aceite

| Item | Evidência |
|---|---|
| CA01 | Template e lock versionados; teste de paridade das ferramentas, `uv lock --check` e instalação frozen. |
| CA02 | Fonte HTTPS, tag/commit e Pydantic 2 fixados; hashes no lock. |
| CA03 | CI privada SIM #17, instalação por tag sem segredo na dependência. |
| CA04 | Teste no pytest já executado pela CI padrão, DBF sintético e dicionário versionado; positivos e negativos verificados localmente. |
| CA05 | ADR e README reescritos com as regras locais; teste de regressão detecta referências a issues externas no README do core, ADR e documentação do modelo. |
| DoD01 | SIM #4 aplicou o modelo num repositório inicialmente apenas com README, CI aprovada; SIM #17 confirmou a tag. |
| DoD02 | Tag v0.2.0 publicada e contém o merge original do modelo #27. A atualização atual requer aceite e nova tag conforme integração. |

Regressão local da contribuição: 1.049 testes aprovados, 1 skip previsto (S3 real)
e 7 network desmarcados; Ruff, formatação e mypy aprovados. A revisão/aceite da
atualização e integração à Feature permanecem sob coordenação do Maestro.
