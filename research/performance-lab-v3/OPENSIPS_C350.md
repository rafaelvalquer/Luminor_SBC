# OpenSIPS c350 na Hostinger

Oito arquivos do ensaio Luminor no commit 3364022 conferem com os manifestos. Foram registrados 18.382 tentativas, 532 estabelecimentos, 182 chamadas concluídas, 90.995 retransmissões de ingresso, 533 offers NG e 182 deletes. A diferença de 351 coincide com as sessões residuais observadas.

O último NG ocorreu às 21:25:29,813Z, aproximadamente 18 s após o primeiro DELETE. O primeiro aviso de b2bl-clean ocorreu às 21:27:53Z. Os avisos tardios podem refletir falta de progresso, sem estabelecer a causa. O prefixo B2B 473 concentrou tanto Luminor como Standard. Standard completou 18.365 chamadas, mas degradou com p99 de 924,874 ms e cinco sessões residuais. As offers NG em Luminor tiveram mediana de 0,267 ms e máximo de 49,396 ms.

O próximo ensaio deve identificar o papel de cada PID, medir filas UDP, tempos NG, steal, CPU e perfil dos workers durante a rampa e início do teardown, e observar a distribuição de buckets com SIP válido. A captura histórica não contém pilhas. A versão de código local mostra inserção em bucket e limpeza sob trava, cuja equivalência com os binários da campanha precisa ser confirmada. Os dois RTPengines estrangeiros no sampler histórico invalidam a atribuição de memória ao daemon da rodada.

O documento Luminor_SBC_Auditoria_Performance_2026-12-25.md não apareceu nas referências ou nos diretórios de pesquisa examinados. Este diagnóstico usa os arquivos brutos e a configuração versionada.

O upstream OpenSIPS 3.6.10 mantém a aquisição da trava no contrato de inserção de registros B2B. A equivalência funcional com os patches da campanha precisa ser verificada no manifesto da build. [OpenSIPS records.c](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/b2b_logic/records.c#L135)

A janela sustentada mostra steal médio de 4,113% no Luminor e 4,225% no Standard. A CPU do processo SIPp mais ocupado foi 2,863% e 14,742% de um núcleo. Esses valores médios não mostram saturação sustentada do gerador. O p99 de setup de 74,630 ms no Luminor é dos estabelecimentos observados e pode esconder a magnitude da falha. A CPU de 195,879% é atribuída aos processos OpenSIPS agrupados pelo sampler, e a CPU e RSS do RTPengine precisam de reanálise por identidade.

A reanálise de 1.800 amostras da janela Luminor identificou o RTPengine da rodada por PID 370923 e start_ticks 131485825. Os dois RTPengines alheios somaram 919,77 MiB em todas as amostras elegíveis. O pico RSS do SBC atribuído à rodada (esse RTPengine e os processos OpenSIPS) foi 261,36 MiB, frente a 1.181,13 MiB no agregado histórico. A média de CPU do RTPengine correto foi 3,680% de um núcleo, calculada pelo delta de ticks com HZ=100 e pelo relógio monotônico. Evidência bruta no commit 3364022.

## Repetição nativa com janela de 60 s

Na rodada hostinger-luminor-c350-w60-r1-853dabfc, foram feitas 1.002 tentativas, com 738 estabelecimentos, 388 chamadas concluídas e 3.065 retransmissões no ingresso. O RTPengine recebeu 739 offers, 738 answers e 388 deletes. O último offer chegou 73,809 s após o primeiro. Restaram 351 sessões NG, também observadas no ensaio histórico. O replay marcou STALL_SUSPECT aos 90,001 s e contou 261 tentativas durante o episódio de 75 a 105 s. O p99 SIP foi de 87,393 ms entre os estabelecimentos observados e o steal médio foi de 1,712%. A rodada foi FAIL. O rótulo automático de limite do gerador decorreu dos códigos de saída 1 dos dois SIPp e não estabelece a origem da falha.

Artefatos em `.work/hostinger-p2-20261225-222442`, origem `/tmp/luminor-codex-p2.LGQ1be`. Os hashes locais de result.json, sampler.jsonl e uac.csv conferiram com o manifesto remoto. A coleta de threads falhou antes da primeira janela por ausência de replay_stall.py no envio. O executor agora extrai os três módulos do observador de um pacote e verifica os imports antes de iniciar a carga. A repetição instrumentada usa `/tmp/luminor-codex-p2.pk28BR`. As 23 fixtures de replay e procfs passaram em Linux antes da rodada inicial.
