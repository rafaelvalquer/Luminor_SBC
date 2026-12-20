# Capacidade por máquina

Os degraus exploratórios de Bridge Userspace chegaram a 25 diálogos simultâneos na Hostinger e 10 na Lightsail sob os critérios do executor. A tentativa de 50 na Hostinger conservou o patamar SIP, mas teve perda RTP antes da entrada observada do SBC. Os três limites de capacidade seguem pendentes. [Resultados e escopo](PERFORMANCE_RESULTS.md)

| Modo | Ryzen 5950X | Hostinger 4 vCPUs | Lightsail 2 vCPUs |
| --- | --- | --- | --- |
| SIP Only | Duas sondas UDP IPv4 receberam 503. [Prova](evidence/sip-only-ryzen-probes.json) | Pendente | Duas sondas com o runtime pareado receberam 503. [Prova](evidence/sip-only-lightsail-pareado.json) |
| Bridge Kernel | Pendente | Controle do módulo ausente na leitura | 80 simultâneas a 15,990 CAPS observados por 60 s em diagnóstico local, uma vCPU no SBC. p99 interno de 14,249 ms. A 36/8, o p99 interno passou com 4,642 ms por 60 s e 2,125 ms por 300 s. [Rampa](evidence/bridge-kernel-lightsail-local.json) · [Refinamento](evidence/bridge-kernel-lightsail-36-300.json) |
| Bridge Userspace | 610 a 122 CAPS por 300 s com SHM de 32 MiB e 1.400 a 280 CAPS por 60 s com 96 MiB de SHM e captura em RAM, diagnóstico local Docker/WSL2. 1.024 a 206 CAPS por 300 s com SHM de 96 MiB. Primeira falha de continuidade a 1.500 com duas CPUs para o SBC. Com quatro CPUs, 1.900 a 380 CAPS passaram por 60 s com 96 MiB. Com 128 MiB, o maior degrau exploratório completo foi de 2.400 chamadas a 480,198 CAPS observados por 60 s, com p99 interno de 96,996 ms e meta de 5 ms pendente. A primeira falha da rampa de 128 MiB ocorreu a 2.600 na continuidade da saída PCMA. A 200/40, uma janela de 30 min passou em SIP e mídia com p99 interno de 18,904 ms. [Prova de 30 min](evidence/bridge-ryzen-200-1800.json) [Série SHM](evidence/bridge-ryzen-shm.json) · [Série particionada](evidence/bridge-ryzen-partitioned.json) | 25 simultâneas por 60 s com gerador externo. 496 a 100 CAPS por 60 s em diagnóstico local | 10 simultâneas por 30 s com gerador externo. 150 a 28,987 CAPS por 60 s em diagnóstico local, com uma vCPU para o SBC e p99 interno acima da meta. A 125/25, o p99 interno foi de 4,490 ms, maior degrau observado que cumpriu a meta de 5 ms. [Prova](evidence/bridge-lightsail-loopback.json) |
| Pass-through G.711 | PCMA verificado no Bridge local. PCMU pendente. | PCMA verificado no Bridge externo e local. PCMU em coortes de 4 s até 25/25 com mídia válida. Maior coorte que passou p99 foi 10/10. [Provas](evidence/pcmu-load-hostinger.json) | PCMA verificado no Bridge externo e local. PCMU/PT0 validado em uma chamada. [Prova](evidence/passthrough-pcmu-lightsail.json) |
| Pass-through G.729 | Pendente | Pendente | Uma chamada PT18 em Userspace com payload íntegro nas quatro pernas. [Prova](evidence/passthrough-g729-lightsail.json) |
| Pass-through G.722 e Opus | Pendente | Pendente | Uma chamada por codec em Userspace, com payload e áudio verificados. [G.722](evidence/passthrough-g722-lightsail.json) · [Opus](evidence/passthrough-opus-lightsail.json) |
| Transcoding Standard | PCMA/PCMU ↔ G.729 a 200/100, ABBA local de 4 s. [Provas](evidence/rc2-ryzen-abba-carga.json) | PCMA/PCMU ↔ G.729, 400 a 200 CAPS, ABBA local de 4 s | PCMA/PCMU ↔ G.729, 10 a 2 CAPS por 60 s em ABBA local. [PCMA](evidence/rc2-local-lightsail-pcma-10-60.json) · [PCMU](evidence/rc2-local-lightsail-pcmu-10-60.json) |
| Transcoding Luminor Optimized | PCMA/PCMU ↔ G.729 a 200/100, ABBA local de 4 s. [Provas](evidence/rc2-ryzen-abba-carga.json) | PCMA/PCMU ↔ G.729, 400 a 200 CAPS, ABBA local de 4 s. PCMA ↔ G.729, 150 a 30 CAPS por 300 s em uma janela local. [Prova](evidence/rc2-local-pcma-150-300.json) | PCMA/PCMU ↔ G.729, 10 a 2 CAPS por 60 s em ABBA local. [PCMA](evidence/rc2-local-lightsail-pcma-10-60.json) · [PCMU](evidence/rc2-local-lightsail-pcmu-10-60.json) |
| Forced Transcoding | Configuração bloqueada no compilador fixado. [Pré-teste](evidence/forced-transcoding-config-preflight.json) | Mesmo compilador fixado | Mesmo compilador fixado |
| Standard sem G.729 | Pendente | Pendente | PCMA ↔ PCMU e PCMA ↔ Opus em uma chamada por par. G.722 reproduziu divergência de contagem nas duas saídas. [Provas](evidence/standard-pairs-lightsail.json) |
| Transcoding unidirecional | Pendente | Pendente | Uma chamada por combinação de codec, sentido e engine. [Standard](evidence/rc2-direction-lightsail-standard.json) · [Optimized](evidence/rc2-direction-lightsail.json) |
| Secure Media | Pendente | Pendente | Uma chamada funcional em cada direção RTP/SRTP e em SRTP/SRTP com TLS 1.3. Capacidade pendente. [Provas](evidence/secure-media-lightsail.json) |
| CAPS sustentáveis | Pendente | Pendente | Pendente |

A exportação de limites depende de carga válida, três repetições por degrau sustentado e verificação de margem. O diagnóstico RC.2 apresenta CPU, RSS, latência SIP e jitter por carga. A escala multicore, saturação e faixas operacionais ainda aguardam séries comparáveis. [Gráfico RC.2](evidence/rc2-load.svg) O pico NG da calibração permanece um contador de execução e pode incluir sessões em estabelecimento.

A Hostinger completou uma execução externa de 30 minutos a dez chamadas em Bridge Userspace com gerador Lightsail. A campanha de descoberta iniciada a 50 chamadas e 10 CAPS procura um degrau maior com gerador qualificado. Faltam a atribuição do primeiro limite e as três repetições equivalentes no patamar crítico. [Evidência da primeira janela longa](evidence/pcma-sustentacao.json)

A rampa de stress observou 50 diálogos a 10 CAPS na Hostinger por 60 s nas duas tentativas, com déficit entre a emissão do gerador e a entrada capturada no SBC. Ambos os degraus foram invalidados para capacidade. O gerador da Lightsail passou o controle local a 60 chamadas e 12 CAPS. A topologia inversa também invalidou as duas tentativas de 50/10, com perdas na mesma direção física, Lightsail → Hostinger. [Evidência das duas tentativas](evidence/stress-bridge-hostinger.json)

O gerador da Lightsail sustentou 160 chamadas a 32 CAPS em loopback. Na tentativa a 240/48, a memória disponível ficou abaixo do orçamento de partida de 224 MiB. A rampa no enlace ainda depende de uma rota que preserve o RTP entre os pontos de captura. A guarda de partida do SIPp reserva dois descritores por chamada mais 32 por processo e admite até 496 chamadas no par UAC/UAS atual. Os dois SIPp chegaram a 502 descritores amostrados no degrau de 496. Uma rampa maior depende de qualificação independente com múltiplos processos ou da comprovação de um dimensionamento de descritores mais preciso para esse cenário. [Dados do gerador](evidence/bridge-local.json)

Na Lightsail, a retenção de duas provas antigas em gzip liberou cerca de 564 MiB de disco. Os SHA-256 do conteúdo descompactado conferiram com as capturas originais. O degrau de 200/40 exige aproximadamente 1.767 MiB de disco livre e 204 MiB de RAM disponível na guarda de partida. [Captura do gerador](evidence/bridge-local.json) · [Captura RC.2](evidence/rc2-routed-pcma-1800-network.json)

No Ryzen de uma CPU, o intervalo de transição de continuidade no Bridge PCMA ficou entre 700 e 752 chamadas, largura de 7,43% em relação ao degrau válido. Todos os p99 internos desses ensaios excederam 5 ms. [Provas](evidence/bridge-ryzen-cpu1.json)

## Fronteiras observadas por critério

| Máquina e ensaio | Maior degrau observado de mídia válida | Primeiro limite medido ou bloqueio do ensaio |
| --- | --- | --- |
| Ryzen, Bridge PCMA Userspace, 1 CPU para o SBC | 700/140 por 60 s. p99 interno de 22,435 ms | Falhou em continuidade das duas saídas a 752/152. [Evidências](evidence/bridge-ryzen-cpu1.json) |
| Ryzen, Bridge PCMA Userspace, 2 CPUs e SHM de 96 MiB | 1.400/280 por 60 s. 1.024/206 por 300 s | Falhou em continuidade das saídas a 1.500/300. [Evidências](evidence/bridge-ryzen-partitioned.json) |
| Ryzen, Bridge PCMA Userspace, 4 CPUs e SHM de 128 MiB | 2.400/480 por 60 s. p99 interno de 96,996 ms | Falhou em continuidade da saída PCMA a 2.600/520, com entradas válidas. [Evidências](evidence/bridge-ryzen-partitioned.json) |
| Hostinger, Bridge PCMA Userspace local | 496/100 por 60 s | Limite de descritores do gerador em um par. Nos testes externos, as capturas divergiram no enlace Lightsail → Hostinger. [Evidências locais](evidence/bridge-local.json) · [Enlace](evidence/stress-bridge-hostinger.json) |
| Hostinger, RC.2 Optimized PCMA ↔ G.729 local | 150/30 por 300 s. p99 interno de 14,462 ms | Falhou em continuidade a 160/32 no refinamento curto e a 150/30 e 100/8 nas janelas de 30 min. [160 chamadas](evidence/rc2-local-pcma-160-60-continuity.json) · [150 chamadas](evidence/rc2-local-pcma-150-1800.json) · [100 chamadas](evidence/rc2-local-pcma-100-8-1800.json) |
| Lightsail, Bridge PCMA Userspace local | 150/29 por 60 s. A 125/25, p99 interno de 4,490 ms | 137/28 excedeu 5 ms, com SIP e RTP íntegros. A janela de 30 min a 125/25 exige 12.089.344 KiB livres. [Evidências](evidence/bridge-lightsail-loopback.json) |
| Lightsail, Bridge PCMA Kernel local | 80/16 por 60 s. A 36/8, p99 interno de 4,642 ms | 64/12 e 80/16 superaram 14 ms de p99 com mídia válida. O espaço livre impediu executar uma janela maior. [Evidências](evidence/bridge-kernel-lightsail-local.json) |
| Lightsail, RC.2 PCMA/PCMU ↔ G.729 local | Quatro blocos válidos por codec a 10/2 por 60 s | Sete de oito rodadas registraram p99 interno acima de 5 ms. [PCMA](evidence/rc2-local-lightsail-pcma-10-60.json) · [PCMU](evidence/rc2-local-lightsail-pcmu-10-60.json) |

Os pares nas tabelas indicam chamadas simultâneas e CAPS configurados. Compare variantes a partir da mesma topologia e classe de tráfego. As fronteiras de continuidade e de p99 podem ocorrer em patamares distintos.

A Hostinger completou três janelas de 30 min a 50 chamadas e 4 CAPS de abertura em RC.2 Optimized. SIP, RTP e drenagem passaram nas três. Os p99 internos foram 1,879, 2,203 e 11,193 ms, com reprovação na terceira janela pelo critério de 5 ms. O degrau de 50 chamadas ficou fora da faixa sustentável verificada. [R1](evidence/rc2-local-pcma-50-4-1800.json) · [R2](evidence/rc2-local-pcma-50-4-1800-r2.json) · [R3](evidence/rc2-local-pcma-50-4-1800-r3.json)

Os maiores degraus Bridge com 60 s de SIP e mídia válidos estão reunidos nos formatos [CSV](evidence/bridge-pcma-degraus-observados.csv) e [gráfico](evidence/bridge-pcma-degraus-observados.svg).

O Bridge Userspace no Ryzen passou três janelas locais de 30 min a 40 chamadas e 4 CAPS configurados de abertura. Os p99 internos ficaram entre 1,940 e 2,046 ms. O patamar está demonstrado para o perfil Docker/WSL2 medido. A recomendação operacional depende de margem verificada e de bancada externa qualificada. [R1](evidence/bridge-ryzen-40-4-1800-r1.json) · [R2](evidence/bridge-ryzen-40-4-1800-r2.json) · [R3](evidence/bridge-ryzen-40-4-1800-r3.json) · [Memória](evidence/bridge-ryzen-40-4-memory-series.json)

A série Ryzen a carga fixa de 1.200/240 confirmou mídia para seis afinidades do SBC, de 4 a 24 threads do guest WSL2. Os p99 internos ficaram entre 15,697 e 33,433 ms. A série preserva a caracterização do custo por perfil e ainda deixa pendente a fronteira de capacidade de cada afinidade. [Provas por perfil](evidence/ryzen-p5-scale-1200.json) · [CSV](evidence/ryzen-p5-scale-1200.csv)

A Hostinger completou três janelas locais a 40 chamadas e 4 CAPS configurados de abertura em RC.2 Optimized PCMA ↔ G.729. O p99 interno ficou entre 1,419 e 2,248 ms. O patamar observado é de sustentação local e a recomendação depende da margem a 32 chamadas e da prova externa. [R1](evidence/rc2-local-pcma-40-4-1800-r1.json) · [R2](evidence/rc2-local-pcma-40-4-1800-r2.json) · [R3](evidence/rc2-local-pcma-40-4-1800-r3.json) · [Memória](evidence/rc2-local-pcma-40-4-memory-series.json)

O Bridge PCMA Userspace no Ryzen comprovou margem local a 32 chamadas após três janelas válidas a 40. A janela de margem teve 30 min, com p99 interno de 1,966 ms. Na Lightsail, Bridge PCMU a 150 chamadas preservou mídia em coorte de 4 s e excedeu a meta de p99 interno com 20,777 ms. [Prova da margem](evidence/bridge-ryzen-32-4-1800-margin.json) · [Provas](evidence/pcmu-load-lightsail-stress.json)

### Fronteiras confirmadas nesta etapa

| Ambiente e perfil | Maior degrau válido neste ensaio | Primeiro limite observado neste ensaio |
| --- | --- | --- |
| Lightsail Bridge PCMA Kernel, 1 vCPU SBC | 125 simultâneas, 25 CAPS de abertura, platô de 60 s, p99 4,370 ms | 150 simultâneas a 30 CAPS tiveram RTP íntegro com captura FIFO e p99 13,664 ms. Os créditos de CPU seguem indisponíveis e as janelas de 30 min reprovam por p99. |
| Hostinger mix local individual | 60 CAPS por 30 s, 1.800 chamadas e reconciliação CDR | A 80 CAPS por 30 s, duas projeções incompletas no prazo com journal integral. |
| Hostinger RC.2 Optimized local | 40 simultâneas por 30 min em três janelas válidas | 50 ultrapassaram o p99 em uma de três janelas. A janela de margem de 20% a 32 também excedeu a meta com p99 de 6,286 ms. |

Os degraus curtos e a capacidade sustentada usam janelas e critérios declarados. Os limites são experimentais para as configurações locais. [Kernel](evidence/bridge-kernel-lightsail-capacity-growth.json) · [Captura FIFO](evidence/bridge-kernel-lightsail-150-sink-retention.json) · [Mix](evidence/mixed-caps-stress-hostinger.json) · [Margem 32](evidence/rc2-local-pcma-32-4-1800-margin.json)
