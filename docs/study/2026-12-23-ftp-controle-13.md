# Controle FTP após transferências longas — #13

O socket de controle ativa SO_KEEPALIVE. Opções TCP opcionais recebem valores
60 segundos de inatividade, 15 segundos de intervalo e quatro sondagens, quando
suportadas pelo sistema operacional. Isso reduz a ociosidade TCP, mas não garante
que políticas de firewall ou servidor mantenham a sessão.

A implementação escolhe a alternativa de validação explícita da issue, sem
adicionar retomada REST. Um pequeno receptor privado executa TYPE I, RETR e a
leitura do socket até EOF. Somente depois de sair do contexto do socket de dados
chama voidresp; somente TimeoutError nessa última chamada é elegível à recuperação.
Timeout de dados, de comando inicial ou de fechamento do canal de dados não é
convertido em transferência concluída. Um timeout no QUIT, já depois da resposta
final, não desfaz a transferência confirmada: o ftplib o ignora ao fechar.

Antes de RETR, a mesma sessão obtém MDTM/SIZE. Se a resposta final expira, a sessão
antiga é fechada. A aceitação exige SIZE conhecido e exatamente igual ao total,
MDTM conhecido e validadores idênticos numa conexão nova. Mudança observada gera
erro de integridade. Ausência de validador ou tamanho divergente conserva falha
e repetição limitada; não entrega prefixo ao receptor. Também se recusa SIZE
divergente numa resposta final normal. Validação por metadados não prova que
conteúdo republicado com os mesmos metadados permaneceu igual.

Temporário exclusivo por tentativa, teto LimitedReceiver e classificação de erro
local permanecem os mesmos. Não há retomada de ZIP, mudança de fallback de origem
ou nova regra de publicação. read_range continua indicado para cabeçalhos,
índices e pequenas amostras; não para fatiar sequencialmente arquivos grandes.

## Evidências

Os testes usam somente dados sintéticos e socket local sem conexão à rede:
SO_KEEPALIVE é lido por getsockopt. A regressão distingue timeout de voidresp com
200/200 bytes, 100/200 e 201/200; inclui timeout de dados após receber SIZE exato,
MDTM/SIZE ausentes, edição alterada e timeout de QUIT. A suíte anterior continua
verificando descarte de prefixos, teto antes de spool completo e erros locais
sem repetição.

Comandos: `uv sync --frozen --group dev`, `uv run ruff check`,
`uv run ruff format --check`, `uv run mypy`, `uv run pytest -q`.

Em 23/12/2026, tentativa de listagem FTP com timeout de três segundos e uma
única tentativa terminou em SourceConnectionError causado por gaierror (DNS).
Nenhum conteúdo foi baixado. Os testes sintéticos não homologam transferência
real longa nem estimam sua duração ou taxa. Essa homologação permanece pendente
em ambiente com acesso à fonte oficial.
