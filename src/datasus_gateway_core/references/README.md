# Referências versionadas

O pacote inclui edições documentadas de IBGE, DATASUS, MTE e do contrato de ingestão do integrador. Cada `DomainStandard` contém as versões, datas de observação, SHA-256 dos originais e SHA-256 dos registros projetados. As referências estão em apreciação para uso produtivo.

```python
from datasus_gateway_core.domains import Standardizer
from datasus_gateway_core.references import read_packaged_standard

ibge = Standardizer(read_packaged_standard('ibge-202612'), study=True)
assert ibge.normalize('uf', '41') == 'PR'
assert ibge.normalize('municipio_ibge', '410690') == '4106902'
```

O nome da edição deve ser escolhido explicitamente. `PACKAGED_EDITIONS` enumera as disponíveis. Os arquivos compactados são validados pelo mesmo `DomainStandard` usado pelo leitor de referência local. A compilação produtiva requer referências aprovadas com registro de aprovação.

O estudo [domínios oficiais #40](../../../docs/study/2026-12-30-dominios-oficiais/README.md) registra o procedimento de reprodução, a cobertura e as decisões pendentes. Os artefatos projetados não contêm dados de pacientes. A edição CNES contém somente identificadores públicos de estabelecimentos.
