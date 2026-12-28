# Modelo de projeto especialista — #10

Local decidido: pasta versionada junto com o core. Não é um novo repositório
nem um serviço de catálogo. Renderização não implica instalação por tag nem
aceite; o modelo continua **parcial**, até publicar a tag e testar o lock/acesso.

```sh
python modelo-projeto/render.py example-datasource /tmp/example-datasource
```

Distribuição usa `nome-datasource`; pacote Python usa `nome_datasource`. Os dois
casos antigos, `sia_gateway` e `cnes`, estão registrados no
[ADR 0002](../docs/adr/0002-modelo-projeto.md).

A estrutura traz Python 3.12, hatchling, `src/`, `py.typed`, pydantic 2 pelo core,
metadados comuns, scripts de geração, ruff/mypy/pytest e workflow conferido byte
a byte com o core. Os testes do core geram um projeto e rodam nele ruff e mypy,
com a configuração que ele recebe.

## Adoção

1. Projeto novo: renderizar em pasta nova/vazia, declarar fonte/grão/leiaute
   oficial, substituir o exemplo `H` e registrar rastreabilidade.
2. Aguardar tag imutável contendo as APIs necessárias; não substituir por branch
   flutuante. O core é público: a instalação por `git+https` não pede chave.
3. Resolver `uv lock` contra essa tag, revisar e versionar. Não há lock fabricado
   ou checksum inventado para uma tag que não existe.
4. Rodar sync frozen, lint, formato, tipos e testes; conferir dicionário e
   descritores da fixture/fonte. Rede somente no teste opt-in `network`.
5. Projeto existente: inventariar API/testes/PRs antes; migrar dependências e
   configuração sem apagar implementação do usuário. Só então retirar setup.py,
   requirements*.txt, pylint, black, flake8 e isort que tenham sido substituídos.

## Pendências explícitas

O `uv.lock` só pode ser resolvido depois que a tag do core existir. O workflow é
uma cópia com teste de igualdade; um workflow reutilizável, chamado por tag, pode
substituí-la depois.

O gerador e conferidor da #9 precisa estar contido na tag adotada para executar o
script de dicionário. A importação falha caso não esteja, sem fallback manual.
O modelo ainda não foi aplicado num repositório vazio do ecossistema.
