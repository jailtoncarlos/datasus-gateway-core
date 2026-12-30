# Armazenamento das camadas

Cada especialista grava raw, Silver e Gold da própria fonte, e a central lê essas camadas. O
módulo `object_storage` é o único caminho de gravação, em pasta local ou num servidor S3 (#43).

## Chaves

As mesmas nos dois backends. `LayerLayout` monta cada uma.

```text
<fonte>/raw/objects/<sha256>.<ext>                                       não muda
<fonte>/<camada>/<tabela>/schema=<versão>/<recorte>/edicao=<edition_id>/part-<n>.parquet  não muda
<fonte>/manifests/<camada>/<edição>.json                                 não muda
<fonte>/current/<camada>/<nome>/<recorte>.json                           ponteiro, trocado por último
```

O recorte é `uf=<uf>/escopo=<escopo>/periodo=<AAAAMM ou AAAA>`, gerado de `ScopeV2`.
O nome do ponteiro é a tabela de Silver/Gold ou a família do original.

O que não muda é gravado com `create`, que nunca sobrescreve. O ponteiro é trocado com
`replace`, inteiro. Uma edição nova do mesmo recorte grava as partes em outra pasta `edicao=`. Se a chave
final já existe, `create` devolve `False`, e quem grava confere o hash do que está lá.

Para ler uma edição fixada, resolva o ponteiro uma vez e siga pelo manifesto. A troca do
ponteiro no meio da leitura não muda o que já foi escolhido.

## Escolher o backend

Sem configuração, o destino é a pasta local do especialista. Para o S3, basta a configuração:

```toml
[sia]
storage = "s3://camadas"
s3_endpoint = "http://127.0.0.1:8333"
s3_region = "us-east-1"
```

Os mesmos campos aceitam variável de ambiente (`SIA_STORAGE`) e parâmetro. O S3 pede o extra
do pacote: `datasus-gateway-core[s3]`.

O servidor precisa aceitar a gravação condicional (`If-None-Match: *`). É ela que impede dois
processos de gravarem manifestos diferentes na mesma edição. Antes da primeira gravação de cada
execução, uma sonda confere isso, tanto na gravação simples quanto na em partes. Se o servidor
ignora a condição, a gravação para com erro e nada é gravado além da própria sonda.

A sonda é o objeto `<fonte>/.sonda-gravacao-condicional`. O nome começa com ponto, que nenhuma
chave aceita: ela não aparece na listagem da interface nem pode ser lida como edição.

## Credencial por prefixo

A credencial fica nas variáveis de ambiente ou no perfil que o `boto3` lê, nunca no
`settings.toml` nem no endereço do servidor: `http://usuario:senha@servidor` é recusado, venha de
onde vier. São duas famílias de credencial:

| Quem | Lê | Grava |
|---|---|---|
| Especialista `sia` | `sia/` | `sia/` |
| Central | os prefixos dos especialistas que ela usa e `pda/` | `pda/` |

Ninguém recebe permissão de apagar. A raw e a Silver têm microdado: a central só recebe leitura
delas quando um indicador pede, e a Gold é a leitura comum.

Política do especialista, no formato da AWS:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"],
      "Resource": "arn:aws:s3:::camadas/sia/*"
    },
    {
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::camadas",
      "Condition": {"StringLike": {"s3:prefix": "sia/*"}}
    }
  ]
}
```

Na política de leitura da central, `s3:PutObject` sai do prefixo do especialista e só aparece em
`pda/*`. Nem todo servidor S3 aceita política por prefixo. Onde ele só dá permissão por balde,
use um balde por especialista e aponte cada `storage` para o seu.

Na pasta local, a regra é a permissão do sistema de arquivos: os arquivos nascem legíveis só
para quem gravou.

`ScopedStorage(storage, 'sia')` aplica a mesma regra no código, para o engano aparecer cedo. Ele
não substitui a credencial.

## Provar um servidor

A suíte roda contra um servidor de ensaio na própria máquina. Para rodar o mesmo conjunto
contra um servidor de verdade, com um balde só para isso:

```sh
export AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... AWS_DEFAULT_REGION=us-east-1
export DATASUS_S3_TESTE_ENDPOINT=http://127.0.0.1:8333 DATASUS_S3_TESTE_BALDE=ensaio
uv run pytest tests/test_object_storage.py
```

Só ali roda o teste de oito gravações simultâneas da mesma chave: o servidor de ensaio confere a
condição e grava em dois passos, e não serve de prova. Cada teste usa uma pasta nova, e nada é
apagado do balde.
