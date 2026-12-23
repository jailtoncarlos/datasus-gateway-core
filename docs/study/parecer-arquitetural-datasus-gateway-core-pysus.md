# Parecer arquitetural por capacidade — para deliberação

Refs #12. 23/12/2026 UTC. **Proposta técnica, decisão de Jailton pendente.** Não autoriza alteração do Core, dos especialistas, tags, releases ou merge. Baselines, resultados e referências C1–C6/P1a–P2e/X1: [auditoria técnica](auditoria-tecnica-datasus-gateway-core-pysus.md).

O resultado independente foi [registrado antes da apreciação crítica](https://github.com/jailtoncarlos/datasus-gateway-core/issues/12#issuecomment-7976768402). A evidência disponível não escolhe uma alternativa única para todo o Data Lake. Há contratos de aquisição/preservação e capacidades tabulares com necessidades distintas. A comparação real E01–E08 está bloqueada por DNS; desempenho real, equivalência DBC e manutenção em horas não estão demonstrados. O estudo tem isolamento operacional, sem cegamento pleno.

## Respostas Q01–Q12

| ID | Resposta fundamentada | Certeza e limite |
|---|---|---|
| Q01 | Core implementa Transport local/FTP com faixas e metadados, DBC/DBF cru, ZIP remoto/CRC, cache por SHA-256/atomicidade, proveniência e fundação pydantic (C1–C6) | Estático + suíte local. Não implementa integralmente #8/#9/#11/#13/#17/#18 no baseline; truncamento DBF parcial demonstrado |
| Q02 | PySUS tem aquisição FTP, descoberta por sistema, DBC/DBF/Parquet; atual acrescenta leitor vetorizado/stream validado, metadados e orquestração (P1/P2) | Sobreposição de finalidade não equivale ao contrato completo Core |
| Q03 | Catálogos/filtros, conversão em chunks, DataFrame/Arrow/Parquet e ferramentas de consulta já existem; atual tem validação DBF estrutural, concorrência, retry genérico e retomada HTTP | Estático e 132 testes selecionados. Presença não prova ligação de retry/resume ao FTP ou política Bronze |
| Q04 | Core demonstra preservação de bytes/edições e verificação offline; PySUS atual demonstra rejeição de truncamento que Core aceita e oferece conversão/descoberta pronta | Vantagens por requisito. Pipeline 10k não dá ranking de leitores; não há vencedor global |
| Q05 | Faltam homologação real equivalente, schema × dicionário × colunas completo, política de domínio e publicação, tratamento integral de resiliência e decisão/licença de distribuição | Lacunas Core issues #3/#8/#9/#11/#13/#17/#18. Não declarar ausente em toda biblioteca externa o que não foi investigado |
| Q06 | Só Core e leitor atual coincidem na projeção **normalizada da fixture sintética**. 1.0.1 converte CODMUNRES em int; bytes, padding e tipos diferem | Equivalência real não conclusiva; dados clínicos/anuais/DBC não foram comparados |
| Q07 | Medidos tempos/CPU total do pipeline e RSS de processo, 5 execuções válidas/fluxo. Core e 1.0.1 aceitam registro final parcial; atual rejeita | RAM inclui imports; disco é final, não pico; rede/CPU por etapa/escala/DBC reais ausentes. Sem conclusão geral de confiabilidade ou eficiência |
| Q08 | Dependências comuns e interfaces externas de conversão/descoberta são candidatas; adaptar exige contrato de bytes, originais imutáveis, hashes, limites, falhas, lotes e origem | Reuso proposto, não aprovado. datasus-dbc e pyreaddbc não foram declarados intercambiáveis; avaliar licença de cada distribuição |
| Q09 | Próprio exige manter FTP/formatos/casos reais; externo reduz autoria de catálogos/conversão mas acrescenta dependências, adaptação, compatibilidade e atualização; híbrido mantém duas fronteiras | Direções qualitativas, não horas/custo monetário medido. PySUS 1.0.1 + numpy 1.26 precisou pin Arrow para importar: evidência concreta de manutenção de ambiente |
| Q10 | Recomendações por componente abaixo; corrigir truncamento independentemente da opção. Não descartar PySUS por avaliar só 1.0.1 nem descartar contratos Core por conveniência da API | Decisão final por Jailton; experimentos reais pendentes podem alterar recomendação |
| Q11 | PR #7 já integrado: nenhuma modificação retroativa. Especialistas só mudariam após adaptador/versão e teste de contrato; Bronze precisa reter original e Silver deve tratar códigos/tipos explicitamente | Nenhum consumidor auditado individualmente ou migrado; este PR não publica versão |
| Q12 | O Data Lake precisa de preservação verificável e materialização tabular. A04/A03 merecem pilotos delimitados, A05 serve como referência diferencial; A02 integral não está justificada pela evidência atual | Não é escolha arquitetural definitiva nem endosso de implementação própria. E01–E08/licenças e contratos podem mudar a avaliação |

## A01–A05: alternativas examinadas sem escore arbitrário

| ID | Benefício potencial | Custo/risco concreto | Evidência e condição antes de decidir |
|---|---|---|---|
| A01 própria integral | Controle de contrato, original e falha | Manter catálogo/conversão/formatos já disponíveis; aceitação de DBF parcial requer correção | C1–C6 e E09; não há medida de horas nem prova que reimplementar tudo compense |
| A02 substituição por PySUS | Catálogos, materialização e ecossistema externo prontos | API/cache/tipos/preservação diferem; GPL e licença Core sem resolução; importar pipeline atual não produz automaticamente manifesto Bronze | P1/P2 + diferenças medidas; bloquear adoção integral até provar todos os contratos, E01–E08 e caminho de migração |
| A03 contratos Core com PySUS interno | Preserva API e permite usar conversão/descoberta externa | Adaptador precisa proteger originais, limitar expansão, traduzir falhas e tornar transformações explícitas; dupla manutenção | C/P mostram fronteiras viáveis em princípio; falta protótipo de conformidade/licença e fidelidade real |
| A04 reuso seletivo | Adota capacidade demonstrada sem exigir equivalência total | Copiar código GPL e depender de pacote exigem análise adequada; submódulos podem depender do conjunto amplo/importação com efeitos | Validação DBF/stream/catálogo são candidatos; provar cada fronteira em teste diferencial e avaliar distribuições transitivas |
| A05 próprio + PySUS como referência | Oráculo diferencial útil: já revelou lacuna de truncamento e conversão de códigos | Referência não é verdade única; normalização pode esconder perda; duas cadeias de dependência/versões | Ensaio sintético demonstra valor para testes; falta comparação de arquivos reais e adjudicação pelo formato oficial |

A05 é função de verificação e pode coexistir com A03/A04. O estudo não presume que elas sejam exclusivas. Conveniência de análise DataFrame e preservação de original respondem a requisitos diferentes; ambos devem ser testados em suas fronteiras.

## Matriz de recomendações por componente

“Manter” significa conservar o contrato como baseline até deliberação, não declarar código isento de defeitos. Todas as decisões propostas abaixo aguardam autorização expressa.

| Componente | Evidência estática | Experimental | Recomendação proposta | Justificativa e impacto |
|---|---|---|---|---|
| Transporte/erros | C1, P2a/P2d | Testes falsos locais; real bloqueado | Manter contrato substituível; avaliar cliente externo somente com adaptador | REST exato/local/erro ausente são contratos concretos. Retry genérico e HTTP resume não provam equivalência FTP; evolução #8/#13/#17/#18 segue separada |
| Catálogo e seleção por sistema | P1a/P2a/X1 | Sem arquivo real | Avaliar reuso seletivo A04 | Evitar manutenção duplicada de nomes/famílias quando compatíveis; especialista continua dono da seleção/grão; lote único/partes exige validação própria |
| DBC/descompressor | C2/P1b/P2c | Apenas testes sintéticos existentes Core; sem ensaio DBC entre motores | Não substituir ainda; piloto A03/A04 | Exigir bytes/tamanho/CRC/limite/temp iguais e preservação do comprimido; dependências e licenças precisam ser avaliadas individualmente |
| DBF/fidelidade | C2/P2c | E09 truncado e código sintético | Corrigir Core #3; avaliar validação/leitor atual e usar referência A05 | O atual detecta defeito estrutural que passou no Core; sua saída transforma bytes. Adaptador precisa preservar contrato ou declarar nova camada |
| Cache/edições/proveniência | C3/C5/P2b | E08/E10/E11 sintéticos Core | Preservar contrato; complementar quando houver prova | Existência+tamanho não substitui hash de edição. PySUS tem hash local, mas fluxo observado não retém todas as edições; novo caminho não pode apagar original |
| ZIP seletivo remoto | C4, P2 extensions.Zip | Suíte ZIP sintética; real bloqueado | Manter capacidade especializada; avaliar evolução #8 | Busca local Zip não demonstra índice/faixa remotos equivalentes; falta streaming de saída/retomada eficiente no baseline |
| Concorrência | C3/P2d | Trava entre threads + teste upstream semáforo | Complementar, sem confundir funções | Trava opt-in não é agendamento; semáforo não é commit atômico de lote. Não compartilhar sessão FTP sem prova de segurança |
| Parquet/Arrow/consulta | P1b/P2c/P2e | Pipeline antigo medido, sem Parquet igual nos três | Candidato A03/A04 para camada tabular | Não faz parte do Core cru; exigir schema/tipos/códigos explícitos e conservar Bronze. Não introduzir transformação automática de códigos na aquisição |
| Schema e domínio | C6/P2e | Testes pydantic locais | Complementar sob #9/#11 | Metadados externos podem ajudar; não substituir governança de grão, domínio, dado pessoal e agregação por inferência DataFrame |
| Interface ExtractSUS | X1 | Não executado | Referência metodológica/interface, sem incorporar notebook a produção | Seleção orientada ao usuário é útil; Drive, limpeza de cache e CSV indexado exigiriam adaptação deliberada. Não é motor independente |

## Licenciamento, segurança e manutenção

Licenças GPL v3 foram observadas nos arquivos externos; o Core não oferece licença explícita no baseline. Dependência, cópia de código e distribuição integrada precisam de avaliação da forma de uso e das obrigações concretas antes da incorporação. Este parecer não declara compatibilidade jurídica nem propõe copiar código sem essa resolução. Dependências atuais compartilhadas já existem; isso não dispensa inventário de suas licenças/versões. A auditoria de licenças transitivas completa permanece pendente.

Nenhum dado de paciente, segredo ou conteúdo de .def foi usado. Fixtures são geradas, originais reais não foram obtidos, scripts não aceitam arquivos externos. Exportações/profiling prontos na biblioteca externa não provam supressão de células protegidas exigida para publicação. Segurança de caminhos, limites e falhas exige contrato por operação; não foi feita auditoria de vulnerabilidades de todas as dependências. Persistência de hash comprova edição observada, não autoria ou autenticidade da fonte FTP.

Custo de manutenção foi examinado como responsabilidades: código próprio, atualização de catálogos, adaptação de versão, testes diferenciais, licenças e plataforma. Nenhum valor de horas, disponibilidade futura, tamanho de comunidade ou taxa de defeitos foi estimado como resultado medido. Os arquivos de dependências registram a diferença de superfície, não uma pontuação de qualidade.

## Condições para deliberação e pendências de aceite

1. Executar E01–E08 reais em rede autorizada, mesmos originais fixados por hash, sem publicar microdados. Separar aquisição, expansão, leitura e serialização; repetir ordem aleatorizada com cache frio/quente explicitado, CPU/RSS/disco temporário medidos e saídas equivalentes.
2. Converter o achado E09 em correção/regressão da #3 CA03 fora desta branch. Acrescentar proposta de erro de integridade estável para terminador/descritor inválido. Preservar os resultados históricos no baseline auditado.
3. Provar adaptação por capacidade, incluindo zeros, padding, NUL, LDID, exclusões, nulos, tipos/decimais, lotes/partes, versões e falhas parciais. Referência externa não é oráculo infalível.
4. Resolver licença do Core e compatibilidade de uso/distribuição externa; fixar versões de cada piloto; medir esforço real de migração/rollback por um especialista antes de generalizar.
5. Submeter a Jailton a decisão por componente e a versão futura. Este estudo não marca aceite, não encerra #12, não reescreve PR #7 e não cria tag.

A apreciação crítica posterior confirmou as limitações de pipelines distintos, normalização e testes selecionados; nenhuma mediana foi alterada. A decisão final e o aceite dos CA/DoD continuam pendentes.
