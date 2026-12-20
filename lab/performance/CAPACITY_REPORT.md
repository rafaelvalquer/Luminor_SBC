# Capacidade por máquina

Os degraus exploratórios de Bridge Userspace chegaram a 25 diálogos simultâneos na Hostinger e 10 na Lightsail sob os critérios do executor. A tentativa de 50 na Hostinger conservou o patamar SIP, mas teve perda RTP antes da entrada observada do SBC. Os três limites de capacidade seguem pendentes. [Resultados e escopo](PERFORMANCE_RESULTS.md)

| Modo | Ryzen 5950X | Hostinger 4 vCPUs | Lightsail 2 vCPUs |
| --- | --- | --- | --- |
| SIP Only | Pendente | Pendente | Pendente |
| Bridge Kernel | Pendente | Controle do módulo ausente na leitura | 10 simultâneas por 30 s, exploratório |
| Bridge Userspace | 610 a 122 CAPS por 300 s com SHM de 32 MiB e 1.400 a 280 CAPS por 60 s com 96 MiB de SHM e captura em RAM, diagnóstico local Docker/WSL2. 1.024 a 206 CAPS por 300 s com SHM de 96 MiB. Primeira falha de continuidade a 1.500 com duas CPUs para o SBC. Com quatro CPUs, 1.900 a 380 CAPS passaram por 60 s com 96 MiB. Com 128 MiB, o maior degrau exploratório completo foi de 2.400 chamadas a 480,198 CAPS observados por 60 s, com p99 interno de 96,996 ms e meta de 5 ms pendente. A primeira falha da rampa de 128 MiB ocorreu a 2.600 na continuidade da saída PCMA. A 200/40, uma janela de 30 min passou em SIP e mídia com p99 interno de 18,904 ms. [Prova de 30 min](evidence/bridge-ryzen-200-1800.json) [Série SHM](evidence/bridge-ryzen-shm.json) · [Série particionada](evidence/bridge-ryzen-partitioned.json) | 25 simultâneas por 60 s com gerador externo. 496 a 100 CAPS por 60 s em diagnóstico local | 10 simultâneas por 30 s com gerador externo. 150 a 28,987 CAPS por 60 s em diagnóstico local, com uma vCPU para o SBC e p99 interno acima da meta. A 125/25, o p99 interno foi de 4,490 ms, maior degrau observado que cumpriu a meta de 5 ms. [Prova](evidence/bridge-lightsail-loopback.json) |
| Pass-through G.711 | PCMA verificado no Bridge local. PCMU pendente. | PCMA verificado no Bridge externo e local. PCMU pendente. | PCMA verificado no Bridge externo e local. PCMU pendente. |
| Pass-through G.729 | Pendente | Pendente | Pendente |
| Transcoding Standard | Em reserva pelo soak | PCMA/PCMU ↔ G.729, 400 a 200 CAPS, ABBA local de 4 s | Pendente |
| Transcoding Luminor Optimized | Pendente | PCMA/PCMU ↔ G.729, 400 a 200 CAPS, ABBA local de 4 s. PCMA ↔ G.729, 150 a 30 CAPS por 300 s em uma janela local. [Prova](evidence/rc2-local-pcma-150-300.json) | Pendente |
| Forced Transcoding | Pendente | Pendente | Pendente |
| Secure Media | Pendente | Pendente | Uma chamada funcional em cada direção RTP/SRTP e em SRTP/SRTP com TLS 1.3. Capacidade pendente. [Provas](evidence/secure-media-lightsail.json) |
| CAPS sustentáveis | Pendente | Pendente | Pendente |

A exportação de limites depende de carga válida, três repetições por degrau sustentado e verificação de margem. O diagnóstico RC.2 apresenta CPU, RSS, latência SIP e jitter por carga. A escala multicore, saturação e faixas operacionais ainda aguardam séries comparáveis. [Gráfico RC.2](evidence/rc2-load.svg) O pico NG da calibração permanece um contador de execução e pode incluir sessões em estabelecimento.

A Hostinger completou uma execução externa de 30 minutos a dez chamadas em Bridge Userspace com gerador Lightsail. A campanha de descoberta iniciada a 50 chamadas e 10 CAPS procura um degrau maior com gerador qualificado. Faltam a atribuição do primeiro limite e as três repetições equivalentes no patamar crítico. [Evidência da primeira janela longa](evidence/pcma-sustentacao.json)

A rampa de stress observou 50 diálogos a 10 CAPS na Hostinger por 60 s nas duas tentativas, com déficit entre a emissão do gerador e a entrada capturada no SBC. Ambos os degraus foram invalidados para capacidade. O gerador da Lightsail passou o controle local a 60 chamadas e 12 CAPS. A topologia inversa também invalidou as duas tentativas de 50/10, com perdas na mesma direção física, Lightsail → Hostinger. [Evidência das duas tentativas](evidence/stress-bridge-hostinger.json)

O gerador da Lightsail sustentou 160 chamadas a 32 CAPS em loopback. Na tentativa a 240/48, a memória disponível ficou abaixo do orçamento de partida de 224 MiB. A rampa no enlace ainda depende de uma rota que preserve o RTP entre os pontos de captura. A guarda de partida do SIPp reserva dois descritores por chamada mais 32 por processo e admite até 496 chamadas no par UAC/UAS atual. Os dois SIPp chegaram a 502 descritores amostrados no degrau de 496. Uma rampa maior depende de qualificação independente com múltiplos processos ou da comprovação de um dimensionamento de descritores mais preciso para esse cenário. [Dados do gerador](evidence/bridge-local.json)

Na Lightsail, a retenção de duas provas antigas em gzip liberou cerca de 564 MiB de disco. Os SHA-256 do conteúdo descompactado conferiram com as capturas originais. O degrau de 200/40 exige aproximadamente 1.767 MiB de disco livre e 204 MiB de RAM disponível na guarda de partida. [Captura do gerador](evidence/bridge-local.json) · [Captura RC.2](evidence/rc2-routed-pcma-1800-network.json)
