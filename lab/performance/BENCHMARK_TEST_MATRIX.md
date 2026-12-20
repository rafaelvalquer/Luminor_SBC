# Matriz do Performance Lab

| Caso | Escopo pretendido | Ryzen | Hostinger | Lightsail |
| --- | --- | --- | --- | --- |
| INV | CPU, sistema, virtualização, memória, disco, rede e ocupação | Parcial | Parcial | Parcial |
| CAL-PCMA | B2BUA, PCMA bidirecional, tons, drenagem NG e rede do host | Pendente | Exercitado no misto | PASS funcional |
| CAL-ROTA | WireGuard, captura nos dois hosts, RTP PCMA e tons nos quatro sentidos | Pendente | PASS legado a 2, 4 e 8 CAPS e pareado a 4 CAPS | PASS como gerador |
| CAL-ROTA-PAR-8 | Candidato pareado a 8 CAPS, com dois PCAPs | Pendente | INVALID por déficit na entrada capturada | INVALID no ensaio com o par |
| CAL-MIX | Bridge e PCMA ↔ G.729, CDR e tons | Pendente | PASS local, 40 chamadas | Pendente |
| SIP | SIP Only, bypass, UDP, TCP e TLS | SIP Only por UDP IPv4 recebeu 503 nos dois pilotos locais. [Prova](evidence/sip-only-ryzen-probes.json). Demais perfis pendentes | Pendente | SIP Only com o runtime pareado recebeu 503 nas duas sondas. [Prova](evidence/sip-only-lightsail-pareado.json). SIP/TCP e TLS verificados em chamadas funcionais com mídia. [TCP](evidence/sip-tcp-lightsail.json) · [TLS](evidence/secure-media-lightsail.json) |
| BRIDGE | Kernel, Userspace e AUTO com prova de caminho efetivo | Bridge Userspace local verificado em Docker/WSL2. Kernel e AUTO pendentes | PASS exploratório Userspace e AUTO em fallback sem módulo | PASS exploratório Kernel, Userspace e AUTO com encaminhamento kernel |
| HOLD-PCMA-25 | Patamar PCMA, SIP nas duas pernas, janela 60 s | Pendente | PASS exploratório do SBC | PASS como gerador |
| HOLD-PCMA-50 | Patamar PCMA, SIP nas duas pernas, janela 60 s | Pendente | INVALID para capacidade por perda RTP anterior à entrada capturada | INVALID na sessão como gerador devido à divergência entre capturas |
| HOLD-PCMA-10-REV | Topologia invertida, 30 s, áudio e drenagem | Pendente | PASS como gerador | PASS exploratório do SBC |
| HOLD-PCMA-KERNEL-10 | Topologia invertida, 30 s, contadores kernel por porta e PCAPs | Pendente | PASS como gerador na repetição. Primeira tentativa com lacunas no PCAP | PASS exploratório na repetição, 20 portas PCMA verificadas |
| HOLD-PCMA-300 | Patamar externo Bridge Userspace a 10 chamadas e 2 CAPS por 5 min | Pendente | PASS exploratório sem lacunas RTP e com drenagem NG | PASS como gerador externo e com PCAP íntegro |
| RC2-PCMA local Lightsail | ABBA PCMA ↔ G.729 a 10/2 por 60 s | Pendente | Pendente | Quatro rodadas com mídia e drenagem confirmadas. Três p99 internos acima de 5 ms. [Provas](evidence/rc2-local-lightsail-pcma-10-60.json) |
| RC2-PCMU local 60 s | ABBA PCMU ↔ G.729 a 100/20 | Pendente | Quatro rodadas válidas, áudio e NG conferidos. [Dados](evidence/rc2-local-pcmu-100-60.json) | Pendente |
| RC2-PCMA local 160/32 | ABBA PCMA ↔ G.729 por 60 s | Pendente | INVÁLIDO após correção SIP, por continuidade RTP na saída PCMA. [Dados](evidence/rc2-local-pcma-160-60-continuity.json) | Pendente |
| RC2-PCMA local 150/30 | ABBA PCMA ↔ G.729 por 60 s | Pendente | Quatro rodadas válidas. [Prova](evidence/rc2-local-pcma-150-60.json) · [Trânsito por quadro em duas rodadas](evidence/rc2-local-frame-latency-150-60.json) | Pendente |
| RC2-PCMA local 150/30 · 300 s | PCMA ↔ G.729 por 5 min | Pendente | Optimized passou em SIP e mídia. Standard ficou inválida por continuidade. Os dois p99 internos excederam 5 ms. [Prova](evidence/rc2-local-pcma-150-300.json) | Pendente |
| RC2-PCMA local 150/30 · 1.800 s | PCMA Optimized ↔ G.729 por 30 min | Pendente | SIP completou os 30 min. Ensaio inválido por sequência RTP. Drenagem NG confirmada. [Prova](evidence/rc2-local-pcma-150-1800.json) | Pendente |
| RC2-PCMA local 100/8 · 1.800 s | PCMA Optimized ↔ G.729 por 30 min | Pendente | INVÁLIDO por continuidade nas duas saídas. SIP íntegro e p99 interno de 2,284 ms. [Prova](evidence/rc2-local-pcma-100-8-1800.json) | Pendente |
| RC2-PCMA local 200/40 | ABBA PCMA ↔ G.729 por 60 s | Pendente | INVÁLIDO na terceira rodada por descontinuidade nas saídas. [Prova](evidence/rc2-local-pcma-200-60-continuity.json) | Pendente |
| RC2-PCMA local 60 s | ABBA PCMA ↔ G.729 a 100/20 | Pendente | Quatro rodadas válidas, áudio e NG conferidos. [Dados](evidence/rc2-local-pcma-100-60.json) | Pendente |
| RC2-PCMA-1800 | PCMA Optimized ↔ G.729, 10 chamadas e 2 CAPS por 30 min | Pendente | INVÁLIDO por perda entre o gerador e o SBC, com captura sem descartes. [Prova](evidence/rc2-routed-pcma-1800-network.json) | Gerador concluiu a janela SIP de 30 min |
| HOLD-PCMA-1800 | Patamar externo Bridge Userspace a 10 chamadas e 2 CAPS por 30 min | Pendente | PASS exploratório na primeira repetição de 30 min | PASS como gerador externo |
| STRESS-BRIDGE-PCMA | Qualificação isolada e rampa externa a partir de 50/10 | Pendente | SBC a 50/10 com duas rodadas inválidas por rede. Gerador qualificado a 60/12 | Gerador qualificado a 60/12. SBC a 50/10 com duas rodadas inválidas por rede |
| ABBA-PCMA-10 | Mesmo candidato, 2 CAPS e quatro rodadas de 30 s | Pendente | Gerador remoto | Primeira sequência invalidada na rodada Userspace inicial (25 lacunas no gerador). A segunda sequência passou nas quatro rodadas de 10 chamadas por 30 s. |
| HOLD-PCMA-AUTO-10 | Patamar PCMA de 30 s com decisão de partida, prova do caminho e PCAPs | Pendente | PASS AUTO → Userspace, módulo ausente | PASS AUTO → Kernel, tabela 42 e 20 portas |
| PASS | G.711, G.729, Opus, G.722 se confirmado | PCMA local em WSL2 | PCMU com mídia válida até 25/25 em coortes de 4 s. O p99 cumpriu a meta a 10/10. [Provas](evidence/pcmu-load-hostinger.json) | PCMU/PT0, G.729/PT18, G.722/PT9 e Opus/PT96 validados em uma chamada Userspace por codec. [PCMU](evidence/passthrough-pcmu-lightsail.json) · [G.729](evidence/passthrough-g729-lightsail.json) · [G.722](evidence/passthrough-g722-lightsail.json) · [Opus](evidence/passthrough-opus-lightsail.json) |
| STD | PCMA/PCMU ↔ G.729, PCMA ↔ PCMU, G.711 ↔ Opus/G.722 | Comparação RC.2 bidirecional | Comparação RC.2 bidirecional | PCMA ↔ PCMU e PCMA ↔ Opus PASS funcional. G.722 com duas tentativas inválidas por um quadro a menos em cada saída. [Provas](evidence/standard-pairs-lightsail.json) |
| Bridge diagnóstico local | PCMA Userspace, 60 s, 100/20, 200/40, 400/80 e 496/100 | PASS exploratório em Docker/WSL2 com runtime legado. [Dados](evidence/bridge-ryzen-local.json) | PASS exploratório em loopback com quatro pernas e drenagem. [Dados](evidence/bridge-local.json) | Pendente |
| RC2 | ABBA, PCMA e PCMU ↔ G.729, uni/bidirecional, workers e fallback | ABBA local válido até 200/100 com janelas de 4 s. A série de 400/200 ficou incompleta. [Prova](evidence/rc2-ryzen-abba-carga.json) | ABBA local bidirecional até 400/200 com janelas de 4 s. PCMA externo a 10/2 passou por 60 s e uma rodada Optimized de 300 s. [Prova](evidence/rc2-routed-pcma-10-300.json) | ABBA local bidirecional funcional a 10/2 por 60 s e sondas de sentido único em Standard e Optimized. Escala de workers pendente |
| Bridge diagnóstico Lightsail | PCMA Userspace local, 50/10, 100/20, 125/25, 137/28 e 150/29 por 60 s, uma vCPU por lado | Pendente | Pendente | SIP e RTP passaram nos cinco degraus. No refinamento, o p99 passou de 4,490 ms a 125/25 para 14,164 ms a 137/28. Gerador direto qualificado a 180/36. [Provas](evidence/bridge-lightsail-loopback.json) |
| Bridge Ryzen em dois pares | PCMA/UDP local por 60 s | Gerador direto 1.920/386 e Bridge Userspace 1.400/280 validados por 60 s. O refinamento de 1.024/206 passou por 300 s. A 1.500/300 e 1.600/320 com duas CPUs no SBC houve descontinuidade nas saídas. Com quatro CPUs, 1.600/320 passou. [Prova do Bridge](evidence/bridge-ryzen-partitioned.json) | Pendente | Pendente |
| Bridge Ryzen em quatro pares | PCMA Userspace por 60 s com 128 MiB de SHM | SIP e mídia passaram a 2.200/440 e 2.400/480. p99 interno acima de 5 ms nos dois degraus. A 2.600/520 falhou na continuidade da saída PCMA. [Prova](evidence/bridge-ryzen-partitioned.json) | Pendente | Pendente |
| Bridge Ryzen PCMA 30 min | PCMA Userspace a 200/40 com captura integral | SIP e RTP válidos em uma rodada de 30 min. O p99 interno de 18,904 ms excedeu a meta. [Prova](evidence/bridge-ryzen-200-1800.json) | Pendente | Pendente |
| Bridge Ryzen SHM | PCMA/UDP local, controle de 32 e 64 MiB | 610/122 passou por 300 s com 32 MiB. 640/128 falhou por SHM com 32 MiB. 800/160 e 1.200/240 passaram por 60 s com 64 MiB. A 1.400 e 1.600 houve erros SHM e descartes da captura. [Dados](evidence/bridge-ryzen-shm.json) | Pendente | Pendente |
| RC2-ROUTED | ABBA externo, 10/2 por 60 s, identidade ELF, áudio, NG e drenagem | Pendente | PCMA passou quatro rodadas a 10/2 e uma janela Optimized de cinco minutos. PCMA e PCMU registraram perdas de rede a 25/5, e PCMU também a 10/2 | Gerador externo nas duas séries |
| RC2-FB | Fallback Optimized → Standard | Opção recusada no compilador do Core fixado. [Pré-teste](evidence/rc2-fallback-config-preflight.json) | Capacidade e comportamento operacional pendentes | Capacidade e comportamento operacional pendentes |
| RC2-DIR | PCMA/PCMU ↔ G.729 em sentido único | Pendente | Pendente | PASS funcional em oito chamadas, encoder e decoder nos dois codecs e engines. [Standard](evidence/rc2-direction-lightsail-standard.json) · [Optimized](evidence/rc2-direction-lightsail.json) |
| Secure | TLS 1.3 e SDES Userspace, uma chamada por perfil | Pendente | Pendente | PASS funcional em RTP/SRTP, SRTP/RTP e SRTP/SRTP. [Provas](evidence/secure-media-lightsail.json) |
| EXTRA | Forced, Intelligent Media, NAT, failover, renegociação | Pendente | Pendente | NAT, failover e re-INVITE legado funcionais. Forced recusado pelo compilador fixado. Intelligent Media e deferred pendentes. [Pré-teste](evidence/forced-transcoding-config-preflight.json) |
| CPU | Afinidade, escalas de CPU, threads e workers | Um, dois e quatro grupos do guest medidos em Bridge. Seis perfis fixos de 4 a 24 threads passaram SIP/RTP por 60 s a 1.200/240, com todos os p99 acima de 5 ms. Escala dos máximos por perfil pendente. | Bridge local a 400/80 passou SIP e mídia nas quatro rodadas de 1–2–2–1 vCPUs. Os dois p99 de 2 vCPUs ficaram dentro de 5 ms. Uma rodada de 1 vCPU passou e uma excedeu. Escalas de 3 e 4 vCPUs dependem de gerador externo. [ABBA](evidence/hostinger-p5-pcma-400-abba.json) | Pendente |
| RATE | CAPS, CPS, concorrência estável e recuperação | Pendente | Perfil misto a 10 CAPS agregados por 120 s, com SIP, RTP e projeções válidos e relatos EAGAIN no EVI. [Prova](evidence/mixed-caps-120-hostinger.json) | Rampas locais a 36 e 64 chamadas, com oferta e CPS medidos. [Provas](evidence/caps-lightsail-bridge-userspace.json) |
| MIX | Perfis A–F | Pendente | A, B e C passaram em blocos de 100 chamadas. D passou em pilotos de 30 e 60 s com 20 chamadas. D em alta concorrência continua pendente. F completo passou a 22 CAPS por 60 s com p99 interno de 3,791 ms. [A–C](evidence/mixed-profiles-abc-hostinger.json) · [Perfil D](evidence/mixed-profile-d-hostinger.json) · [Perfil F](evidence/observability-full-profile-22-caps-60s-hostinger.json) | E funcional intercalado, com carga e renegociação do perfil E pendentes. [Prova](evidence/contact-center-lightsail.json) |
| OBS | Perfis isolados e combinados a carga fixa | Pendente | EVI individual e lote comparados a carga fixa. PCAP operacional e Health têm controles pareados. API, CLI e Console foram medidos com Health, Ladder, CDR e Prometheus no Perfil F. [EVI](evidence/observability-evi-native-hostinger.json) · [PCAP](evidence/observability-operational-capture-hostinger.json) · [Health](evidence/observability-health-abba-hostinger.json) | Pendente |
| LIMIT | Descoberta, refinamento, 3 repetições sustentadas e verificação da margem | Bridge 48/4 sustentado localmente em três janelas de 30 min. Margem 36/4 também verificada. Rota externa e telemetria térmica pendentes. | RC.2 44/4 verificado em três janelas locais e margem 35/4 validada por 30 min. Rota externa e operação de produção pendentes. | Kernel 36/8 cumpriu 5 ms em uma de duas janelas válidas de 30 min. A 28/4, p99 de 12,983 ms. Telemetria de crédito pendente. |

As linhas de capacidade exigem a qualificação P2 e verificação da disponibilidade de cada modo no candidato. Um modo incompleto recebe `NÃO SUPORTADO` somente após inspeção do candidato. Em função da ocupação do Ryzen, a ordem de ensaio por máquina pode variar dentro da fase.

As calibrações Ryzen de 200 chamadas a 16 e 4 CAPS passaram em SIP e RTP por 60 s. Os p99 internos excederam 5 ms nos dois casos. [Dados](evidence/bridge-ryzen-200-ramp-refinement.json)

A série Ryzen de quatro e oito CPUs a 2.600/520 ficou incompleta. O primeiro teste de quatro CPUs repetiu a falha nas saídas. Os testes de oito CPUs ficaram inválidos por continuidade de entrada e relógio da captura SIP. [Provas](evidence/bridge-ryzen-affinity-2600.json)

A série Ryzen de quatro e oito CPUs a 2.000/400 teve três rodadas com RTP válido. A segunda com oito CPUs ficou inválida por continuidade na entrada. Os quatro p99 internos ficaram acima de 5 ms. [Provas](evidence/bridge-ryzen-affinity-2000.json)

Com uma CPU no Ryzen e SHM de 128 MiB, o Bridge PCMA local passou a 700/140 por 60 s e falhou na continuidade das duas saídas a 752/152 e 800/160. [Provas](evidence/bridge-ryzen-cpu1.json)

O Bridge local Kernel na Lightsail passou a 10/2, 25/5, 36/8, 64/12 e 80/16 por 60 s com a prova das portas do módulo. A 36/8, p99 interno de 4,642 ms. [Provas](evidence/bridge-kernel-lightsail-local.json)

Os ABBA locais da Lightsail passaram em SIP, áudio e drenagem para PCMA e PCMU ↔ G.729 a 10/2 por 60 s. Sete dos oito p99 internos superaram 5 ms. [PCMA](evidence/rc2-local-lightsail-pcma-10-60.json) · [PCMU](evidence/rc2-local-lightsail-pcmu-10-60.json)

A Hostinger concluiu as três janelas RC.2 Optimized 50/4 por 30 min com SIP, áudio e drenagem válidos. Sustentação reprovada na terceira rodada com p99 interno de 11,193 ms. [R1](evidence/rc2-local-pcma-50-4-1800.json) · [R2](evidence/rc2-local-pcma-50-4-1800-r2.json) · [R3](evidence/rc2-local-pcma-50-4-1800-r3.json)

A janela Ryzen Bridge 52/4 por 30 min passou SIP, RTP e p99 interno. O resumo offline recuperou as métricas disponíveis, e o executor original encerrou antes de gerar o arquivo final de sockets. [Prova](evidence/bridge-ryzen-52-4-1800.json)

O Ryzen passou dois ABBA locais de RC.2 a 10/5 com PCMA e PCMU ↔ G.729, quatro segundos de mídia por chamada. [Provas](evidence/rc2-ryzen-abba-10.json)

O ABBA EVI da Hostinger completou quatro blocos de 40 chamadas no mix 50% Bridge PCMA e 50% PCMA ↔ G.729. [Provas](evidence/observability-evi-native-hostinger.json)

O ABBA Ryzen RC.2 a 400/200 ficou inválido no último bloco PCMU Standard. Os dois SIPp completaram 390 de 400 diálogos no bloco, com falhas no encerramento e zero descartes na captura. [Provas](evidence/rc2-ryzen-abba-400-invalid.json)

O Bridge Kernel Lightsail a 15/3 por 300 s passou SIP, continuidade nas quatro pernas e contadores nas 30 portas. O p99 interno de 11,633 ms excedeu a meta. [Prova](evidence/bridge-kernel-lightsail-15-300.json)

A comparação Bridge Kernel e Userspace local 36/8 por 60 s passou as quatro rodadas em SIP, RTP e drenagem. Um p99 interno por modo passou em 5 ms. [Prova](evidence/bridge-kernel-userspace-lightsail-local-abba.json)

Os ensaios funcionais NAT IPv4 e failover 503 → 200 passaram na Lightsail com mídia PCMA nos dois sentidos e drenagem. [NAT](evidence/nat-lightsail-functional.json) · [Failover](evidence/failover-lightsail-functional.json)

O compilador do perfil fixado recusou listener e tronco IPv6 antes de emitir configuração. CANCEL e re-INVITE legado passaram funcionalmente no perfil IPv4 da Lightsail. [IPv6](evidence/sip-ipv6-config-preflight.json) · [CANCEL](evidence/sip-cancel-lightsail-functional.json) · [Re-INVITE](evidence/sip-reinvite-lightsail-functional.json)

O Bridge Ryzen a 40/4 completou a primeira janela de 30 min com SIP e RTP íntegros, p99 interno de 1,940 ms e drenagem. A segunda janela passou com p99 interno de 2,046 ms e a terceira iniciou. [R1](evidence/bridge-ryzen-40-4-1800-r1.json) · [R2](evidence/bridge-ryzen-40-4-1800-r2.json)

O refinamento Bridge Kernel Lightsail a 36/8 por cinco minutos passou SIP, RTP, p99 interno de 2,125 ms e prova das 72 portas. Uma janela a 20/4 por 30 min está em execução. [Prova](evidence/bridge-kernel-lightsail-36-300.json)

A Hostinger completou quatro coortes pass-through PCMU, com prova de bitstream e zero transcoders ativos ou sessões residuais. Uma coorte cumpriu a meta de 5 ms de p99 interno. [Provas](evidence/pcmu-load-hostinger.json)

O Bridge Kernel Lightsail de 30 min a 20/4 passou SIP, RTP, drenagem e verificação nas 40 portas. Reprovou no p99 interno de 10,415 ms. A comparação Userspace a 20/4 está em curso. [Prova Kernel](evidence/bridge-kernel-lightsail-20-1800.json)

A terceira janela Ryzen Bridge 40/4 confirmou p99 interno de 1,995 ms e os mesmos gates das anteriores. As três janelas equivalentes passaram no runtime local, com memória anônima estável e swap crescente durante cada captura. A validação da margem local de 20% progredirá após os controles de afinidade. [R1](evidence/bridge-ryzen-40-4-1800-r1.json) · [R2](evidence/bridge-ryzen-40-4-1800-r2.json) · [R3](evidence/bridge-ryzen-40-4-1800-r3.json) · [Memória](evidence/bridge-ryzen-40-4-memory-series.json)

A segunda janela RC.2 Hostinger a 40/4 passou com p99 interno de 1,892 ms. Na P5, o gerador Ryzen fixo em quatro CPUs foi qualificado a 1.440/288 e a série de seis perfis do SBC está em curso. [Prova Hostinger](evidence/rc2-local-pcma-40-4-1800-r2.json) · [Controle do gerador](evidence/ryzen-p5-generator-1440.json)

Bridge Userspace completou o controle local de 30 min a 20/4 na Lightsail. SIP, RTP e drenagem passaram nos dois modos. O p99 interno excedeu a meta em ambos os blocos, 10,415 ms no Kernel e 10,079 ms no Userspace. [Kernel](evidence/bridge-kernel-lightsail-20-1800.json) · [Userspace](evidence/bridge-userspace-lightsail-20-1800.json) · [Retenção Userspace](evidence/bridge-userspace-lightsail-20-1800-retention.json)

O perfil E na Lightsail também passou dois ensaios com 20 rajadas a cada 500 ms, em 10 s por bloco. Cada bloco registrou 80 tentativas, 40 estabelecimentos e códigos finais conferidos. Capacidade acima dessa cadência e renegociação sob carga mista seguem pendentes. [Provas](evidence/contact-center-paced-lightsail.json)

A série fixa Ryzen P5 completou seis perfis de afinidade a 1.200/240, com gerador dedicado qualificado a 1.440/288. Todos passaram SIP e RTP. O p99 variou entre 15,697 e 33,433 ms. [Provas por perfil](evidence/ryzen-p5-scale-1200.json) · [CSV](evidence/ryzen-p5-scale-1200.csv)

O RC.2 Optimized Hostinger a 40/4 completou três janelas de 30 min com todos os p99 abaixo de 5 ms e zero sessões residuais. A avaliação da margem de 32 chamadas é a próxima janela longa. [R1](evidence/rc2-local-pcma-40-4-1800-r1.json) · [R2](evidence/rc2-local-pcma-40-4-1800-r2.json) · [R3](evidence/rc2-local-pcma-40-4-1800-r3.json) · [Memória](evidence/rc2-local-pcma-40-4-memory-series.json)

A janela Userspace Lightsail 12/4 por 30 min completou SIP e RTP e reprovou por p99 de 10,812 ms. A reanálise observou a maior latência no primeiro INVITE das três janelas de 30 min. As coortes PCMU de 10 e 25 chamadas passaram mídia, com p99 acima da meta. [Prova 12/4](evidence/bridge-userspace-lightsail-12-1800.json) · [Retenção](evidence/bridge-userspace-lightsail-12-1800-retention.json) · [Ordem dos INVITEs e latências](evidence/lightsail-bridge-first-invite-p99.json) · [Provas PCMU](evidence/pcmu-load-lightsail.json)

A margem local Ryzen de 32/4 passou 30 min com SIP, RTP e p99 interno de 1,966 ms. PCMU Userspace na Lightsail passou em mídia até o maior degrau executado de 150, com todos os degraus de 50 a 150 acima da meta de p99. [Prova da margem](evidence/bridge-ryzen-32-4-1800-margin.json) · [Provas](evidence/pcmu-load-lightsail-stress.json)

O ABBA de aquecimento Userspace da Lightsail completou quatro coortes de 12/4 por 60 s. SIP, RTP e drenagem passaram nos quatro blocos. O p99 passou em um bloco frio e excedeu a meta nos dois aquecidos e no outro frio. [Provas por INVITE](evidence/lightsail-bridge-warm-control.json)

| Prova complementar | Resultado e evidência |
| --- | --- |
| Bridge PCMA Kernel Lightsail, 100/20 e 125/25 por 60 s | PASS exploratório, inclusive RTP, Kernel e p99 interno. [Degraus](evidence/bridge-kernel-lightsail-capacity-growth.json) |
| Bridge PCMA Kernel Lightsail, 150/30 por 60 s, FIFO | SIP, RTP e NG validados, zero descartes com a captura integral. Reprovou no p99 de 13,664 ms. [Retenção](evidence/bridge-kernel-lightsail-150-sink-retention.json) |
| Hostinger RC.2 Optimized, margem de 20%, 32/4 por 30 min | SIP, RTP e drenagem aprovados. Reprovou no p99 de 6,286 ms. [Margem](evidence/rc2-local-pcma-32-4-1800-margin.json) |
| Hostinger mix, 20/40 por 60 s e 60 CAPS por 30 s | PASS exploratório em SIP, RTP, NG e projeção CDR. [Mix](evidence/mixed-caps-stress-hostinger.json) |
| Hostinger mix, duas rodadas a 80 CAPS por 30 s | Projeção parcial. Journal integral em ambas. [Mix](evidence/mixed-caps-stress-hostinger.json) |
| Hostinger Journal ABBA, v1/v2 com spool fixado | Quatro blocos aprovados com 500 registros cada. [Journal](evidence/observability-journal-native-hostinger.json) |
| Hostinger Ladder com CDR e Journal v2 | 100 chamadas e 50 traces com 500 mensagens reconciliadas. [Ladder](evidence/observability-ladder-native-hostinger.json) |

| Prova Lightsail | Resultado |
| --- | --- |
| Bridge Userspace 62 e 63, 16 CAPS, 30 s | Mídia válida. p99 interno de 4,779 e 14,815 ms. [Controles](evidence/lightsail-ng-ordinal-threshold.json) |
| Bridge Userspace instrumentado 64/16 por 30 s | SIP, RTP, drenagem e prova de rastreio passaram. O p99 de 23,634 ms descreve a instrumentação. [Rastreio](evidence/lightsail-ng-ordinal-threshold.json) |
| Bridge Kernel 137/27 e repetição 150/30, FIFO, 60 s | SIP, RTP, captura, Kernel e drenagem passaram. p99 de 14,857 e 13,310 ms excederam a meta. [FIFO](evidence/bridge-kernel-lightsail-150-capture-sink.json) |
| Gerador direto 192/40, reserva para ampliar Bridge | FAIL_RESOURCE_LIMIT antes da carga. RAM 202.596/204.800 KiB. [Pré-teste](evidence/lightsail-generator-192-preflight-r2.json) |

| Prova complementar de mídia | Resultado |
| --- | --- |
| Ryzen Bridge PCMU Userspace, coortes de 10 a 150 | PASS exploratório SIP, RTP e NG. p99 interno passou a 10 chamadas e foi excedido de 25 a 150. [Provas](evidence/pcmu-load-ryzen.json) |
| Lightsail Bridge PCMA Kernel, FIFO 100/20, 125/25 e 131/26 por 60 s | SIP, RTP, Kernel e NG passaram. p99 interno de 5,270, 5,266 e 14,528 ms. [Provas](evidence/bridge-kernel-lightsail-150-capture-sink.json) |

| Prova de captura integral | Resultado |
| --- | --- |
| Lightsail Kernel 100/20 por 60 s, duas observações por gravador | SIP, RTP, módulo e drenagem passaram nas quatro. O p99 interno excedeu 5 ms em uma gravação direta e nas duas FIFO. [Controles](evidence/bridge-kernel-lightsail-100-recorder-controls.json) |

| Margem adicional | Resultado |
| --- | --- |
| Hostinger RC.2 Optimized PCMA ↔ G.729, 28/4 por 30 min, redução de 30% | PASS local. p99 interno 1,806 ms. 2.543.800 quadros por perna, zero descartes, swap, OOM e sessões NG residuais. [Prova](evidence/rc2-local-pcma-28-4-1800-margin.json) |

A Hostinger estendeu as coortes de pass-through PCMU a 150 chamadas. SIP, RTP e drenagem passaram em todos os degraus. O p99 passou a 10/10 e excedeu a meta de 25 a 150. [Provas](evidence/pcmu-load-hostinger.json)

| Fronteira do mix local Hostinger | Resultado |
| --- | --- |
| 70 e 74 CAPS durante 30 s | PASS exploratório em SIP, RTP, NG e CDR. O degrau de 74 atingiu 74,026 CAPS e 74,033 CPS observados. [Rodadas](evidence/mixed-caps-stress-hostinger.json) · [Taxas](evidence/mixed-caps-cps-hostinger.json) |
| 76 CAPS durante 30 s | Reprovou no prazo de projeção, com 11.366 de 11.400 marcos. Journal íntegro e gerador com 2.280 chamadas concluídas. [Rodada](evidence/mixed-caps-stress-hostinger.json) |

| Discovery gzip Lightsail Kernel | Resultado |
| --- | --- |
| 100/20 por 60 s | Captura integral, SIP, RTP, Kernel e NG passaram. p99 interno 5,489 ms. [Prova](evidence/discovery-gzip-lightsail.json) |
| 125/25 por 300 s, teto físico 640 MiB | Captura integral e 1.968.750 quadros por perna. p99 interno 6,757 ms. [Prova](evidence/discovery-gzip-lightsail.json) |
| 125/25 por 60 s, controle negativo no teto de 32 MiB | FAIL_CAPTURE com falha comprovada do gravador. Limite de arquivo, drenagem e teardown passaram. [Controle](evidence/discovery-gzip-lightsail.json) |
| Mesmo PCAP real no leitor normal e no leitor gzip | Mesmas métricas RTP, SHA-256 e quadros por perna. As regressões também cobrem perda, duplicação, cadência, conteúdo incorreto, rajada e corrupção do gzip. [Prova](evidence/discovery-gzip-lightsail.json) |

| Observabilidade Hostinger | Resultado |
| --- | --- |
| Prometheus TM no runtime fixado | PASS funcional com PCMA, listener em loopback e transações 0 → 3 → 0. [Prova](evidence/observability-prometheus-hostinger.json) |
| Captura operacional ABCCBA, 20 CAPS por 20 s | Seis blocos válidos, CDR v2 reconciliado e zero descartes nas quatro capturas adicionais. [Prova](evidence/observability-operational-capture-hostinger.json) |
| CDR v2, Routing Trace, SIP Ladder, Prometheus e captura juntos | 200 chamadas, 1.000 marcos, 100 traces, 1.000 mensagens e zero sessões finais. [Prova](evidence/observability-combined-hostinger.json) |
| API autenticada e CLI de mídia durante a carga combinada | Oito amostras, busca paginada, 36 sessões no pico CLI e zero após drenagem. Respostas 401 antes do login e após revogação. [Prova](evidence/observability-management-cli-hostinger.json) |

| Provas combinadas adicionais | Resultado |
| --- | --- |
| Console 2.0 no Chrome headless sobre a API privada, durante o mix Hostinger | Cinco consultas de Call Intelligence e 58 chamadas renderizadas. Login do Console, HTTP 200 nas consultas e HTTP 204 na saída. [Prova](evidence/observability-browser-hostinger.json) |
| Lightsail Kernel Discovery gzip 36/8 por 30 min, R1 | PASS exploratório com p99 de 1,291 ms, mídia íntegra, zero descartes e sessões NG finais zero. [Prova](evidence/discovery-gzip-lightsail.json) |
| Pré-teste Lightsail 36/8 por 30 min, primeira tentativa de R2 | FAIL_RESOURCE_LIMIT antes da carga, recuperado via retenção da captura parcial de 32 MiB. [Prova](evidence/discovery-gzip-lightsail.json) |
| Hostinger Perfil F completo, 10 CAPS em 30 s | PASS exploratório. 300 chamadas, mídia bidirecional, 1.500 marcos e mensagens, três amostras Health sob carga com unidades reais, checkpoints persistidos e teardown verificado. [Prova](evidence/observability-full-profile-hostinger.json) |
| Hostinger Health Intelligence ABBA, 10 CAPS por 30 s | Quatro blocos válidos com as mesmas unidades de SIP e mídia. CPU do slice +9,53% e pico amostrado de memória +9,67% na média com Health. [Prova](evidence/observability-health-abba-hostinger.json) |
| Hostinger Perfil F, 34 e 60 CAPS por 20 s | SIP, RTP, CDR e todas as sondas passaram. p99 interno de 7,187 e 25,116 ms acima da meta. [Latências](evidence/mixed-route-latency-hostinger.json) |
| Hostinger mix individual, correlação do degrau de 74 CAPS | 2.220 diálogos associados via SDP e NG. p99 interno de 6,137 ms acima da meta. [Prova](evidence/mixed-route-latency-hostinger.json) |
| Lightsail Kernel 36/8 por 30 min, segunda janela | INVALID_EVIDENCE por OOM após a captura. A reanálise offline confirmou SIP, RTP e tabela Kernel, com p99 interno de 16,760 ms. A execução permanece fora da série de sustentação. [Prova](evidence/discovery-gzip-lightsail.json) |
| Hostinger Perfil F, refinamento a 22 e 28 CAPS por 20 s | 440 e 560 chamadas completas. p99 interno de 3,190 ms a 22 e de 13,960 ms a 28. [Latências](evidence/mixed-route-latency-hostinger.json) |
| Rota Ryzen Docker/WSL2 → Hostinger, 10/2 e 25/5 por 60 s | FAIL_NETWORK nas duas janelas. Handshake, SIP e drenagem válidos. Perda entre capturas nas duas direções a 25. [Provas](evidence/ryzen-hostinger-routed-pcma.json) |
| Hostinger Perfil F, 22 CAPS por 60 s | PASS exploratório. 1.320 chamadas, 6.600 marcos CDR, drenagem e p99 interno de 3,791 ms. [Prova](evidence/observability-full-profile-22-caps-60s-hostinger.json) |
| Hostinger Perfil F, 22 CAPS por 300 s | PASS refinamento. 6.600 chamadas, 33.000 marcos CDR e 2.640.000 pacotes RTP na captura operacional. p99 interno de 2,178 ms, 30 amostras Health e zero sessões residuais. [Prova](evidence/observability-full-profile-22-caps-300s-hostinger.json) |
| Lightsail Kernel 36/8 por 30 min com sumarizador corrigido | SIP, RTP, tabela Kernel e drenagem válidos. Zero descartes e OOM. p99 de 9,575 ms acima da meta. [Prova comparável](evidence/discovery-gzip-lightsail.json) |
| Hostinger Perfil F, 24 CAPS por 300 s | PASS refinamento, p99 interno 2,546 ms, 7.200 chamadas, mídia, CDR, Health e drenagem verificados. [Prova](evidence/observability-full-profile-24-caps-300s-hostinger.json) |
| Hostinger mix individual, p99 por classe | Maior degrau observado abaixo de 5 ms nas duas classes a 60 CAPS por 30 s. A 70, 4,829 ms no agregado e 5,636 ms no transcoding. [Latências](evidence/mixed-route-latency-hostinger.json) |
| Hostinger Perfil F, 26 CAPS por 300 s | PASS refinamento. 7.800 chamadas, 39.000 marcos CDR e p99 interno de 2,582 ms. [Prova](evidence/observability-full-profile-26-caps-300s-hostinger.json) |
| Hostinger, atribuição temporal do p99 | Correlação SIP/NG confirmou as etapas nos patamares selecionados. O trecho pré-oferta predominou na cauda de 60 CAPS do Perfil F e o trecho NG na de 74 CAPS do mix individual. [Prova](evidence/mixed-route-stages-hostinger.json) |
| RC.2 dinâmico Hostinger, amostragem SIMD | Oito blocos diagnósticos com SIP, áudio e drenagem. Optimized teve 21 amostras em instruções YMM com PCMA e 19 com PCMU. Reference registrou zero. [Prova](evidence/rc2-hostinger-ymm-runtime.json) |
| Ryzen Bridge PCMA, 48/4 por 30 min, R1 | PASS exploratório em SIP, RTP e p99 de 1,445 ms. Captura de 4.023.444.924 bytes verificada na origem Docker após CRC na cópia em D:. Repetição em curso. [Prova](evidence/bridge-ryzen-48-4-1800.json) |
| Hostinger Perfil F, 28 CAPS por 300 s | PASS refinamento. 8.400 chamadas, 42.000 marcos CDR, mídia integral, p99 agregado de 3,279 ms e ambas as classes abaixo de 5 ms. [Prova](evidence/observability-full-profile-28-caps-300s-hostinger.json) |
| Lightsail Kernel Discovery gzip, 28/4 por 30 min | SIP, mídia, 56 portas Kernel e drenagem válidos. Zero descartes. p99 interno de 12,983 ms acima da meta. [Prova](evidence/discovery-gzip-lightsail.json) |
| Hostinger Perfil F, primeira tentativa 30 CAPS por 300 s | INVALID_EVIDENCE por OOM do tshark após a carga. Reanálise confirmou 99.000 pacotes SIP e 3.600.000 de mídia no mesmo teto de 2 GiB. [Prova](evidence/observability-full-profile-30-caps-300s-oom-reanalysis.json) |
| Hostinger Perfil F, repetição de 30 CAPS por 300 s | PASS refinamento. 9.000 chamadas, 45.000 marcos, mídia verificada e p99 interno de 3,849 ms. As duas classes cumpriram 5 ms. [Prova](evidence/observability-full-profile-30-caps-300s-hostinger.json) |
| Ryzen Bridge PCMA, 48/4 por 30 min, R2 | PASS exploratório em SIP, RTP, p99 de 1,278 ms e drenagem. SHA-256 da captura conferiu na origem Docker. [R2](evidence/bridge-ryzen-48-4-1800-r2.json) |
| Hostinger Bridge PCMA Userspace, 400/80 por 300 s e 2 vCPUs para o SBC | SIP, RTP e drenagem válidos. p99 interno de 10,860 ms acima da meta. [Prova](evidence/bridge-hostinger-400-80-300.json) |
| Hostinger Bridge PCMA Userspace, 400/40 por 300 s e 2 vCPUs para o SBC | SIP e mídia válidos. p99 de 5,897 ms acima da meta. Espera de resposta NG foi o maior intervalo em cinco dos seis diálogos acima de 5 ms. [Prova](evidence/bridge-hostinger-400-40-300.json) · [Cauda SIP/NG](evidence/bridge-hostinger-opening-rate-tail.json) |
| Lightsail Kernel Discovery gzip, 28/2 por 30 min | INVALID_EVIDENCE por pausas na mídia observadas nas entradas e saídas. SIP, sequência RTP, contadores Kernel, captura e drenagem íntegros. p99 de 26,967 ms. [Capturas verificadas](evidence/discovery-gzip-lightsail.json) · [Cauda SIP/NG](evidence/bridge-lightsail-opening-rate-tail.json) |
| Lightsail Kernel, ABBA de aquecimento a 28/4 por 60 s | Mídia íntegra nas quatro coortes. P99 de 4,511 e 4,867 ms a frio e de 54,568 e 51,184 ms após a chamada prévia. [Prova ABBA](evidence/lightsail-kernel-warm-abba-28-4-60.json) |
| Hostinger Perfil F, 32 CAPS por 300 s | PASS refinamento. 9.600 chamadas, 48.000 marcos, captura integral e p99 de 4,503 ms. As duas classes cumpriram 5 ms. [Prova](evidence/observability-full-profile-32-caps-300s-hostinger.json) |
| Ryzen Bridge PCMA, 48/4 por 30 min, R3 | PASS sustentação local após três janelas. R3 com p99 de 1,781 ms, mídia e drenagem íntegras. Margem de 36 em verificação. [R1](evidence/bridge-ryzen-48-4-1800.json) · [R2](evidence/bridge-ryzen-48-4-1800-r2.json) · [R3](evidence/bridge-ryzen-48-4-1800-r3.json) |
| Hostinger Perfil F, 34 CAPS por 300 s | FAIL_P99_INTERNO. 10.200 chamadas, 51.000 marcos, mídia e drenagem verificados. P99 agregado de 5,025 ms, Bridge 5,257 ms e transcoding 4,751 ms. [Prova](evidence/observability-full-profile-34-caps-300s-hostinger.json) |
| Lightsail RC.2 PCMA ↔ G.729 local, 50/10 por 60 s | SIP, RTP e drenagem válidos em Standard e Optimized. P99 de 4,985 e 17,399 ms, respectivamente. [Prova](evidence/rc2-local-lightsail-pcma-50-10-60.json) |
| Lightsail RC.2 PCMA ↔ G.729 local, rampa de 60 s | Standard cumpriu p99 a 57/11 e excedeu a 60/12. Optimized preservou mídia a 125/25. Standard a 75 e 100 e Optimized a 150 atingiram o teto do cgroup. [Provas](evidence/rc2-local-lightsail-pcma-capacity.json) · [Gráfico](evidence/rc2-local-lightsail-pcma-capacity.svg) |
| Ryzen Bridge PCMA, margem local de 36/4 por 30 min | PASS margem de 25% sobre 48 chamadas sustentadas. p99 de 1,755 ms e mídia integral. [Prova da margem](evidence/bridge-ryzen-36-4-1800-margin-from-48.json) |
| Hostinger RC.2 Optimized PCMA ↔ G.729 44/4 por 30 min, R1 | PASS exploratório. p99 interno de 2,166 ms, SIP, mídia e drenagem válidos. [R1](evidence/rc2-local-pcma-44-4-1800-r1.json) |
| Lightsail RC.2 Standard PCMA ↔ G.729, 57/11 por 300 s | INVALID_EVIDENCE por continuidade temporal nas duas saídas. SIP completo, p99 de 5,735 ms, zero OOM e captura retida. [Prova](evidence/rc2-local-lightsail-pcma-57-11-300-reference.json) |
| Lightsail RC.2 Standard PCMA ↔ G.729, 50/10 por 300 s | INVALID_EVIDENCE por pausas nas saídas. SIP e sequência RTP íntegros, p99 de 13,729 ms e zero OOM. [Prova](evidence/rc2-local-lightsail-pcma-50-10-300-reference.json) |
| Lightsail RC.2 Standard PCMA ↔ G.729 30/6 por 300 s | SIP, áudio, captura e drenagem válidos. p99 interno de 12,315 ms acima da meta. [Prova](evidence/rc2-local-lightsail-pcma-30-6-300-reference.json) |
| Ryzen RC.2 PCMA/PCMU ↔ G.729, coortes locais de 4 s | Mídia válida em todas as rodadas a 300/150. P99 verificado entre 14 e 15 chamadas com 7 e 8 CAPS. A 350/175, a série ficou incompleta por inversão na captura SIP. [Provas por bloco](evidence/rc2-ryzen-capacity-local.json) · [Métricas CSV](evidence/rc2-ryzen-capacity-local.csv) |
| Lightsail RC.2 Standard PCMA ↔ G.729 20/4 por 300 s | PASS refinamento. SIP, mídia e drenagem válidos, p99 de 4,810 ms. [Prova](evidence/rc2-local-lightsail-pcma-20-4-300-reference.json) |
| Hostinger RC.2 Optimized PCMA ↔ G.729 44/4 por 30 min, R2 | PASS exploratório. p99 interno de 2,090 ms, SIP, mídia e drenagem válidos. [R2](evidence/rc2-local-pcma-44-4-1800-r2.json) |
| Ryzen pass-through PCMU local, coortes de 4 s | 14/14 cumpriu p99 com 1,737 ms. A 15/15 e 17/17, mídia válida com p99 acima de 22 ms. [Prova](evidence/pcmu-load-ryzen-p99-refinement.json) |
| Lightsail RC.2 Standard PCMA ↔ G.729 25/5 por 300 s | SIP e mídia completos, drenagem válida e p99 interno de 8,367 ms acima da meta. [Prova](evidence/rc2-local-lightsail-pcma-25-5-300-reference.json) |
| Ryzen pass-through G.722 local, coortes de 4 s | 14/14 cumpriu p99 com 1,446 ms. A 15/15 e 25/25, áudio íntegro e p99 acima de 5 ms. RTP PT9 e SDP G722/8000 verificados. [Prova](evidence/g722-load-ryzen-p99-refinement.json) |
| Ryzen pass-through G.729 local, coortes de 4 s | 14/14 cumpriu p99 com 1,165 ms. A 15 e 25, mídia íntegra e p99 acima de 5 ms. PT18 e SDP G729/8000 verificados. [Prova](evidence/g729-load-ryzen-p99-refinement.json) |
| Lightsail RC.2 Standard PCMA ↔ G.729 22/4 por 300 s | PASS refinamento. Mídia integral e p99 interno de 4,686 ms. [Prova](evidence/rc2-local-lightsail-pcma-22-4-300-reference.json) |
| Ryzen pass-through Opus local, coortes de 4 s | 14/14 cumpriu p99 com 1,335 ms. A 15/15 e 25/25, áudio íntegro e p99 acima de 5 ms. PT96, Opus/48000/2 e hashes por fluxo verificados. [Prova](evidence/opus-load-ryzen-p99-refinement.json) |
| Lightsail RC.2 Standard PCMA ↔ G.729, 24/5 por 300 s | INVALID_EVIDENCE por continuidade nas saídas, p99 de 4,609 ms dentro da meta. SIP completo e zero OOM. [Prova](evidence/rc2-local-lightsail-pcma-24-5-300-reference.json) |
| Lightsail RC.2 Standard PCMA ↔ G.729 23/4/300 | INVALID_EVIDENCE. p99 19,250 ms, pausas e reordenação nas saídas. Faixa de qualidade local de 22–23; sustentação bloqueada por espaço e telemetria AWS. [23/4](evidence/rc2-local-lightsail-pcma-23-4-300-reference.json) |
| Ryzen pass-through G.722/G.729/Opus 50–150, 4 s | Mídia válida nos nove degraus após repetir G.722 a 150. Todos p99 acima de 5 ms. [Rampa real](evidence/pass-through-ryzen-capacity-growth.json) |
| Hostinger RC.2 Optimized PCMA ↔ G.729 44/4 por 30 min, R1–R3 | PASS de sustentação local. p99 de 1,843 a 2,166 ms. Margem 35/4 em execução. [R1](evidence/rc2-local-pcma-44-4-1800-r1.json) [R2](evidence/rc2-local-pcma-44-4-1800-r2.json) [R3](evidence/rc2-local-pcma-44-4-1800-r3.json) |
| Lightsail pass-through G.722/G.729/Opus 10–50, 4 s | SIP, mídia e drenagem válidos nos nove degraus; p99 acima de 5 ms. Zero OOM. [Coortes Lightsail](evidence/pass-through-lightsail-capacity-growth.json) |
| Ryzen pass-through coortes ampliadas | PCMU e G.729 496, G.722 475, Opus 176 com mídia íntegra e p99 acima de 5 ms. Teto SIPp e cronologia de captura limitam o refinamento; Opus 200 falhou no gerador. [Expansão e capturas](evidence/pass-through-ryzen-capacity-expansion.json) |
| Lightsail pass-through G.722/G.729/Opus 2–150, 4 s | 30 coortes com SIP/RTP/drenagem válidos, todos p99 acima de 5 ms; teto de 150 da bancada e créditos AWS indisponíveis. [30 coortes e retenção](evidence/pass-through-lightsail-capacity-growth.json) |
| Lightsail G.729/Opus duas chamadas com telemetria temporal | Diagnóstico: mídia válida, p99 acima de 5 ms; pressão G.729 após tráfego, Opus durante e após. [Amostras](evidence/lightsail-passthrough-memory-timing.json) |
| Standard PCMA ↔ PCMU/Opus/G.722, coortes 10–50 em Ryzen e Lightsail | Mídia aprovada Ryzen PCMU/Opus 50, Lightsail PCMU 25 e Opus 50. G.722 10 inválido nas duas máquinas por 199/200 nas saídas. [Coortes e diagnósticos](evidence/standard-cohort-capacity-ryzen-lightsail.json) |
| RC.2 unidirecional Ryzen/Lightsail 10 e 25, 4 s | Ryzen 32 blocos ABBA com mídia válida, p99 passou a 10. Lightsail 16 blocos com mídia válida, p99 reprovado em todos. [Coortes ABBA e provas](evidence/rc2-direction-cohort-ryzen-lightsail.json) |
| Hostinger RC.2 Optimized PCMA ↔ G.729 margem 35/4/1800 | PASS local. p99 2,085 ms, mídia e drenagem válidas. Margem 20,45% abaixo de 44. [Margem 35/4](evidence/rc2-local-pcma-35-4-1800-margin-from-44.json) |
| Ryzen Standard PCMA↔PCMU/Opus e RC.2 unidirecional 14/15, 4 s | PASS de p99 nos 18 blocos de 14; FAIL_P99 nos 18 de 15 com mídia íntegra. Cauda NG ordinal 15 em todos. [Refinamento e caudas SIP/NG](evidence/ryzen-standard-direction-p99-refinement.json) |
| Coortes nativas Hostinger e refinamento Lightsail | 48 + 27 rodadas. Hostinger pass-through até 150, Standard PCMU/Opus até 50, direção até 25. Lightsail Standard PCMU a 50 passou na repetição e todos os p99 2–50 falharam. G.722 Standard reproduziu 199/200 nas saídas também na Hostinger. [75 coortes e capturas](evidence/native-cohort-coverage-hostinger-lightsail.json) |
| Ryzen Standard PCMA ↔ PCMU/Opus 100–150, 4 s | PCMU mídia a 150; Opus mídia a 137, saídas inválidas a 143 e 150, faixa 4,38%; p99 acima da meta. [Refinamento Standard e auditorias](evidence/standard-ryzen-media-boundary.json) |
| Hostinger coortes nativas expandidas | PASS mídia PCMU/G.722/G.729 496, Opus 176, Standard PCMU/Opus 150. Direção p99 passa 14, falha 15 com cauda NG ordinal 15. [Expansão nativa verificada](evidence/hostinger-native-expanded-capacity.json) |
| Ryzen Bridge 50/4/60, 4 pares desiguais | PASS exploratório, p99 3,195 ms. Planejador 13/13/12/12. Sustentação 50/4 em execução. [Canário e planejamento](evidence/bridge-ryzen-50-4-60-uneven.json) |
| Contact Center Lightsail, rajadas de quatro classes | PASS a 390 ms, 10,256 tentativas/s, 5,128 estabelecimentos/s. 385 ms falhou por prazo do gerador. [Cadência e prazo do gerador](evidence/contact-center-lightsail-generator-boundary.json) |
| Hostinger Bridge PCMA Userspace 200/4/300 | PASS exploratório, p99 2,288 ms; mídia e drenagem válidas. [Bridge 200/4/300](evidence/bridge-hostinger-200-4-300.json) |
| Bridge TCP Hostinger/Lightsail e mTLS Lightsail, 4 s | TCP mídia até 50 nas duas VPSs, Hostinger p99 aprovado a 14; TLS/RTP Lightsail mídia até 25, p99 interno não mensurável entre proxies. TLS Hostinger bloqueado por módulos ausentes. [Transporte TCP e mTLS](evidence/transport-tcp-tls-native-capacity.json) |
| Disponibilidade SIP Only/Bypass/Intelligent Media e Kernel Ryzen | Contrato de mídia testado recusa os três modos; SIP Only 503 em duas bancadas. Kernel WSL2 bloqueado por ausência de módulo/control/árvore compatível. [Contrato](evidence/media-mode-availability-preflight.json) · [Kernel](evidence/ryzen-kernel-mode-preflight.json) |

### Coortes SDES/mTLS na Lightsail — 20/12/2026

As nove coortes locais de 1, 10 e 25 chamadas por perfil (SDES na entrada, na saída e nas duas pernas) passaram as verificações SIP, NG e PCMA. Total de 108 chamadas, 432 fluxos com 200 quadros cada, 28.800 quadros autenticados por libSRTP, sem descartes de captura, OOM ou sessões NG residuais. TLS 1.3 com autenticação mútua e CA exclusiva efêmera nas duas pernas. As capturas privadas permanecem na Lightsail, com SHA-256 reconferido, e os nove diretórios de PKI foram removidos. A latência SIP foi medida nas pontas dos proxies; o p99 interno permanece indisponível. A Hostinger tem os três módulos TLS ausentes no candidato isolado. A transferência dos binários privados entre VPSs foi bloqueada pela revisão automática e depende de autorização explícita. O launcher TLS puro no Ryzen permanece pendente. [Evidência agregada](evidence/sdes-cohorts-lightsail-dec20.json).

Ryzen Bridge Userspace local, quatro CPUs do SBC, 50 chamadas a 4 CAPS, 1.800 s, primeira repetição passou com p99 interno de 2,539 ms, mídia integral, 50 diálogos e zero OOM. Os quatro pares concluíram 13/13/12/12 chamadas e os sockets finais ficaram vazios. O SHA-256 da captura de 4.193.388.539 bytes foi conferido por fluxo no contêiner encerrado. Faltam duas repetições e a margem operacional para elevar o patamar sustentado. [Prova](evidence/bridge-ryzen-50-4-1800-r1.json)

No Ryzen Docker/WSL2, TCP Bridge PCMA completou mídia e ciclos NG em 1, 10, 14, 15, 25 e 50 chamadas. O p99 interno foi 1,468, 1,408, 1,373, 42,954, 31,068 e 46,188 ms, respectivamente. O primeiro degrau que excedeu 5 ms foi 15/15. SDES/mTLS também passou 1, 10 e 25 chamadas nos três perfis, com 108 chamadas no total, 28.800 quadros SRTP autenticados pela libSRTP, zero descartes e sockets finais vazios. A latência interna SDES continua indisponível. As capturas privadas permanecem nos contêineres encerrados e a PKI efêmera foi mantida em tmpfs. [Resultados agregados](evidence/transport-sdes-ryzen-dec20.json).

Na Hostinger, a primeira repetição Bridge PCMA Userspace local a 200/4 por 1.800 s completou 200 chamadas nas duas pernas, p99 interno de 2,454 ms, RTP integral, zero sessões NG finais e sem OOM. A captura privada tinha 17.113.915.670 bytes e foi compactada no mesmo host com SHA-256 descompactado reconferido. A análise offline levou 199 s. Faltam mais duas repetições equivalentes e a verificação da margem antes de elevar o patamar sustentado local. [Evidência](evidence/bridge-hostinger-200-4-1800-r1.json).

Ryzen Bridge Userspace 50/4/1.800 s passou a segunda repetição independente, com p99 interno de 1,866 ms, 50 diálogos completos, continuidade das quatro pernas, zero OOM e sockets finais vazios. O SHA-256 da captura privada de 4.193.388.432 bytes foi conferido por fluxo no contêiner encerrado. A terceira repetição está em execução. [Prova](evidence/bridge-ryzen-50-4-1800-r2.json)

Ryzen Bridge Userspace 50/4/1.800 s passou a terceira repetição independente, com p99 interno de 2,264 ms, 50 diálogos completos, continuidade das quatro pernas, zero OOM e sockets finais vazios. O SHA-256 da captura privada de 4.193.388.394 bytes foi conferido por fluxo no contêiner encerrado. As três janelas registraram p99 de 2,539, 1,866 e 2,264 ms, confirmando 50 chamadas sustentadas em diagnóstico local. O teste real de margem a 40 chamadas está em execução. [Prova](evidence/bridge-ryzen-50-4-1800-r3.json)

A pendência Hostinger TLS foi resolvida após autorização expressa do usuário. Somente os três módulos TLS privados foram copiados para um runtime isolado, com os hashes conferidos e os binários originais preservados. TLS/mTLS Bridge PCMA passou 1, 10 e 25 chamadas, com p99 entre proxies de 17,752, 8,322 e 24,501 ms. SDES também passou as nove coortes de 1, 10 e 25 nos três perfis, com 108 chamadas, 28.800 quadros SRTP autenticados e 432 fluxos íntegros. Total de 12 capturas privadas com SHA-256 reconferido e diretórios PKI removidos. A bancada usou wheels públicas pinadas e extraídas apenas na rodada, sem instalação global. O p99 interno TLS e SDES permanece indisponível; os resultados são exploratórios de quatro segundos. [Prova agregada](evidence/transport-sdes-hostinger-dec20.json).

Na Hostinger, a segunda repetição Bridge PCMA Userspace local a 200/4 por 1.800 s completou 200 chamadas nas duas pernas, p99 interno de 4,637 ms, RTP integral, zero sessões NG finais e sem OOM. A captura privada tinha 17.113.916.564 bytes e foi compactada no mesmo host com SHA-256 descompactado reconferido. A análise offline foi preservada no relatório. A terceira repetição equivalente está em execução. [Evidência](evidence/bridge-hostinger-200-4-1800-r2.json).

A margem operacional experimental Ryzen Bridge 40/4/1.800 s foi validada com p99 interno de 2,174 ms, 40 chamadas completas, mídia íntegra, zero OOM, sockets finais vazios e SHA-256 reconferido da captura de 3.349.190.680 bytes. O patamar sustentado local de 50/4 passou as três janelas de 1.800 s, e a margem real de 40 corresponde a 20% de redução. [Prova](evidence/bridge-ryzen-40-4-1800-margin-from-50.json).

O Ryzen confirmou AUTO PCMA em 1 e 10 chamadas TCP, utilizando a política real do candidato e tabela dedicada solicitada 42. Como o controle kernel está ausente, o log registra fallback Userspace e o PID pareado confirma --table=-1 antes e após a drenagem. SIP, quatro fluxos RTP por chamada, NG e SHA das capturas passaram; p99 de 1,541 e 1,440 ms. A capacidade Kernel WSL2 segue bloqueada. [Prova](evidence/bridge-auto-ryzen-pareado-dec20.json). A Hostinger reproduziu SIP Only sem m= e com porta zero, com 503 local, erro NG na reescrita SDP e nenhuma oferta ao UAS ou RTP. Sem m= restou uma sessão NG até encerrar a engine isolada; porta zero drenou. As duas capturas privadas foram conferidas, sockets finais vazios e snapshots do host coincidentes. [SIP Only Hostinger](evidence/sip-only-hostinger-pareado.json).

Na Hostinger, a terceira repetição Bridge PCMA Userspace local a 200/4 por 1.800 s completou 200 chamadas nas duas pernas, p99 interno de 2,253 ms, RTP integral, zero sessões NG finais e sem OOM. A captura privada tinha 17.113.916.468 bytes e foi compactada no mesmo host com SHA-256 descompactado reconferido. A análise offline foi preservada no relatório. As três janelas independentes registraram p99 de 2,454, 4,637 e 2,253 ms, confirmando 200 chamadas sustentadas no ensaio local. A margem de 160 chamadas a 4 CAPS está em execução. [Evidência](evidence/bridge-hostinger-200-4-1800-r3.json).

A margem inicial de 20% do Bridge Hostinger, 160 chamadas a 4 CAPS por 1.800 s, completou SIP e mídia, sem OOM e com zero NG final. O p99 interno de 14,364 ms excedeu a meta de 5 ms; p99 de offer NG à resposta foi 13,880 ms, com CPU equivalente a 0,414 núcleo no cgroup observado. A carga fica reprovada para margem operacional. A redução complementar será verificada em outro patamar com CAPS menor. A captura privada de 13.617.532.768 bytes foi compactada e reconferida por SHA-256. [Evidência](evidence/bridge-hostinger-160-4-1800-margin-from-200.json).

Perfil F completo Hostinger, 4 CAPS (2 Bridge + 2 Transcoding) por 1.800 s, uma janela local válida. Houve 7.200 chamadas, 36.000 marcos CDR v2 e 36.000 mensagens SIP Ladder, 2.880.000 pacotes RTP e zero sessões NG residuais. Os p99 internos foram 3,520 ms Bridge, 3,128 ms Transcoding e 3,365 ms agregado. Cada janela de 300 s teve 599–601 ofertas por classe. Health cobriu 180 amostras com processos saudáveis, mesmas InvocationIDs, zero tempo indisponível/desconhecido e intervalo máximo de 10,021 s. API/CLI coletaram 596 amostras, Prometheus 894, e o navegador 34 consultas ao longo de 1.740,119 s relativos à prontidão; HTTP 200 e logout 204. A captura operacional teve 600.472.460 bytes, zero descartes e multiset igual ao PCAP de qualificação. As três capturas foram conferidas por SHA-256 no host e os snapshots coincidiram. O maior degrau de qualidade de cinco minutos permanece 32 CAPS; as 4 CAPS/30 min fornecem uma prova prolongada, sem três repetições equivalentes nem margem ao patamar de 32. [Resultados](evidence/observability-full-profile-4-caps-1800s-hostinger.json).

A margem reduzida Hostinger Bridge 120/2/1.800 s passou com p99 interno de 3,299 ms, 120 diálogos completos nas duas pernas, mídia íntegra, sem OOM e sem sessões NG residuais. A reserva corresponde a 40% de redução de concorrência sobre 200 chamadas sustentadas e 50% de redução na taxa configurada de abertura, após reprovação de 160/4. A captura privada de 10.323.548.448 bytes foi reconferida após compactação. O patamar é uma recomendação local experimental condicionada ao perfil medido e não constitui homologação comercial de enlace externo. [Prova](evidence/bridge-hostinger-120-2-1800-margin-from-200.json).

## Checkpoint consolidado da matriz

A [matriz tabular de capacidade](evidence/capacity-consolidated.csv) contém 118 combinações distintas de máquina e modo, com referência de cada medição ou impedimento. As medidas de mídia exploratória, p99 aprovado, sustentação local e margens ficam em colunas próprias. A homologação comercial dos três ambientes segue pendente pelos [bloqueios técnicos comprovados](CAPACITY_REPORT.md#bloqueios-técnicos-de-homologação).
