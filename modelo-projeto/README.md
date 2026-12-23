# Modelo de projeto especialista — #10

Local decidido: pasta versionada junto com o core. Não é um novo repositório
nem um serviço de catálogo. Renderização não implica instalação por tag nem
aceite; o modelo continua **parcial**, até publicar a tag e testar o lock/acesso.

```sh
python modelo-projeto/render.py example-datasource /tmp/example-datasource
```

Distribuição usa `nome-datasource`; pacote Python usa `nome_datasource`. Exceção
legada precisa manter compatibilidade e registrar sua migração no próprio
especialista. Não se renomeia API existente em massa para adotar este modelo.

A estrutura traz Python 3.12, hatchling, `src/`, `py.typed`, pydantic 2 pelo core,
metadados comuns, scripts de geração, ruff/mypy/pytest e workflow conferido byte
a byte com o core. O teste acusa drift das ferramentas/CI. O workflow versionado
real do core não foi alterado por esta entrega.

## Adoção

1. Projeto novo: renderizar em pasta nova/vazia, declarar fonte/grão/leiaute
   oficial, substituir o exemplo `H` e registrar rastreabilidade.
2. Aguardar tag imutável contendo as APIs necessárias; não substituir por branch
   flutuante. Configurar acesso SSH somente de leitura fora do código.
3. Resolver `uv lock` contra essa tag, revisar e versionar. Não há lock fabricado
   ou checksum inventado para uma tag que não existe.
4. Rodar sync frozen, lint, formato, tipos e testes; conferir dicionário e
   descritores da fixture/fonte. Rede somente no teste opt-in `network`.
5. Projeto existente: inventariar API/testes/PRs antes; migrar dependências e
   configuração sem apagar implementação do usuário. Só então retirar setup.py,
   requirements*.txt, pylint, black, flake8 e isort que tenham sido substituídos.

## Pendências explícitas

CA02 é parcial: **uv.lock não pode ser resolvido antes da tag**. CA03/CA06 e
DoD03 dependem da tag/acesso Git+SSH reais. CI reutilizável por tag é preferida,
mas não foi alegada prova entre repositórios; a cópia conferida é uma etapa
revisável, não uma exceção de acesso já homologada (CA05 parcial).

O gerador/confiridor da #9 precisa estar contido na tag adotada para executar o
script de dicionário. A importação falha caso não esteja, sem fallback manual.
A prova de aplicação em repositório vazio (DoD02) ainda não ocorreu: não refazemos
scaffolds existentes nem criamos repositório novo sem autorização específica.
Governança das exceções de pacote precisa de registro pelos responsáveis (CA04).

Nenhuma tag/release foi criada, nenhum segredo foi incluído e nenhum projeto
existente foi sobrescrito. Sem alterar CI global ou instalar chave/credencial.
