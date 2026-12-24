# Validação do fallback HTTPS — #18

## Escopo e protocolo

Implementação na branch `overnight/issue-18`, sobre o commit `ab22ce631a291cc797eb31a13ac5b644e20a4d5d`
da #17. Python 3.12.14, uv, dependências fixadas em `uv.lock`. Sem mudança de
indicador, tag, release ou publicação Gold.

Os testes padrão são offline. `tests/test_https.py` usa respostas roteirizadas e
um servidor TLS real em localhost: certificado não confiável é rejeitado; a CA
local explicitamente confiada permite comunicação sem desativar validação.
`tests/test_fallback.py` usa apenas bytes sintéticos, sem dados de pessoa.

Comandos de conferência:

```sh
uv sync --frozen --group dev
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -q
uv run pytest -m network -q tests/test_fallback_network.py --tb=short
```

## Evidência offline

Suíte completa: **237 passed, 7 deselected**. Ruff, formato e mypy aprovados.

- Inventário S3 com prefixo e paginação completa; erro de inventário não é vazio.
- HEAD e GET condicionais da mesma versão; tamanho, MD5 de ETag simples e registro
  explícito de conferência apenas por tamanho para ETag multipart/opaco.
- Falhas 401/403 encerram; não há redirecionamento, login ou TLS desligado.
- Falha de conexão oficial permite recomeçar; ausência, configuração, limite,
  integridade e erro local não permitem. Prazo de recuperação e modos explícitos.
- Queda na segunda parte recomeça listagem e todas as partes na mesma origem,
  mantendo ponteiros antigos até completar a aquisição.
- Arquivo único, partes contíguas, mudança de representação e ambiguidade.
- Edição oficial local mais nova preservada; lote não mistura origens.
- ETag já em cache não causa novo download com refresh; FTP continua baixando.
- Proveniência e cache antigos legíveis; origem e confirmação desconhecidas não
  se tornam oficiais automaticamente.
- Confirmação compara data, tamanho e SHA-256. Hash igual a edição oficial antiga
  não autoriza confirmação da edição atual.
- Publicador sintético chama `require_confirmed` antes da escrita e não produz
  saída Gold para lote não confirmado.
- Comando de confirmação retorna 0/1/2 conforme resultado, sem publicar dados.

A revisão independente identificou e motivou regressões adicionais: objeto da
comparação oficial precisa existir no cache principal; edição oficial instável
não pode fundamentar confirmação imediata; mínimo de bytes deve valer na
reutilização; reconferência invalida manifestos e a base oficial anterior antes
de consultar a rede. Falha posterior não pode reativar aprovação antiga.

## Tentativa com fontes públicas — 23/12/2026 UTC

`uv run pytest -m network -q tests/test_fallback_network.py --tb=short`:
**6 failed em 25,98 segundos**. Falha de resolução DNS (`socket.gaierror`,
`Temporary failure in name resolution`), convertida em `SourceConnectionError`.

Foram tentados: inventário/arquivo público IBGE; um arquivo de SIA, SIH, SIM e
CNES; e confirmação do caso `SPPR2310.dbc`. Não chegaram bytes dessas fontes e
nenhum hash real foi produzido por esta execução. Nenhuma tentativa contornou a
política de rede; não houve relaxamento de TLS nem uso de outra fonte para fingir
confirmação oficial.

Portanto, **não atendidos** nesta execução: CA16 (download real do IBGE), DoD02
(quatro arquivos por fallback e confirmação oficial) e DoD03 (resultado real do
caso desatualizado). O teste histórico de SPPR2310 avisa se o espelho tiver sido
atualizado; atualização não deve ser apresentada como divergência atual.

## Arquivo público do IBGE — 23/12/2026 UTC, depois do suporte a proxy

O teste do IBGE passou num ambiente que só sai por HTTPS via proxy. A falha anterior
por DNS escondia dois erros do próprio teste: o diretório terminava em `/BR`, que não
existe (404), e a página de listagem não é UTF-8.

- Arquivo: `BR_UF_2024.zip`, da malha municipal de 2024, com 14.674.008 bytes.
- SHA-256: `be61a1e11bf86b265098b5a0b02eb836237421ad73354b1f0892fb6be4598866`, igual
  ao da cópia baixada por `curl` no mesmo dia. O ZIP abre e a conferência interna passa.
- Registro: `integrity_method` é `size_only`, porque o ETag não é MD5, e o arquivo fica
  não confirmado, porque o IBGE não confirma o FTP do DATASUS.

Isso é evidência para o CA16. DoD02 e DoD03 continuam dependendo do FTP oficial.

## Limites e pendências

- Executar os testes `network` num ambiente que alcance FTP e HTTPS, registrar
  somente hashes e metadados não pessoais e verificar mapeamentos reais.
- Validar adoções consumidoras e registrar a versão exata adotada no rastreamento
  correspondente; isso não é substituído pelo teste do core.
- CI precisa ser conferido no último SHA do PR; resultados anteriores não valem
  automaticamente para commits novos.
- Escritas de ponteiros são atômicas por arquivo; depois da aquisição integral,
  uma falha local durante a publicação dos ponteiros pode exigir reexecução. O
  manifesto de lote só é substituído após todos os ponteiros, e é a autoridade
  para leitura offline do lote. Não há transação de filesystem entre diretórios.
- Temporários FTP exigem espaço adicional até o teto. Não há retomada de ZIP nem
  solução de keepalive nesta issue.
- O portão Gold é uma API a ser chamada pelo publicador; um programa que a ignore
  não é controlado pelo core. Lote não confirmado permanece restrito a estudo.

Estado: **NÃO PRONTO**, em rascunho, até completar a evidência e a revisão externa.
