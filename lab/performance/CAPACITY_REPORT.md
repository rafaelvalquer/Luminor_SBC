# Capacidade por máquina

Os degraus exploratórios de Bridge Userspace chegaram a 25 diálogos simultâneos na Hostinger e 10 na Lightsail sob os critérios do executor. A tentativa de 50 na Hostinger conservou o patamar SIP, mas teve perda RTP antes da entrada observada do SBC. Os três limites de capacidade seguem pendentes. [Resultados e escopo](PERFORMANCE_RESULTS.md)

| Modo | Ryzen 5950X | Hostinger 4 vCPUs | Lightsail 2 vCPUs |
| --- | --- | --- | --- |
| SIP Only | Pendente | Pendente | Pendente |
| Bridge Kernel | Pendente | Controle do módulo ausente na leitura | 10 simultâneas por 30 s, exploratório |
| Bridge Userspace | Pendente | 25 simultâneas por 60 s, exploratório | 10 simultâneas por 30 s, exploratório |
| Pass-through G.711 | Pendente | Pendente | Pendente |
| Pass-through G.729 | Pendente | Pendente | Pendente |
| Transcoding Standard | Pendente | Calibração PCMA ↔ G.729 no misto | Pendente |
| Transcoding Luminor Optimized | Pendente | Pendente | Pendente |
| Forced Transcoding | Pendente | Pendente | Pendente |
| Secure Media | Pendente | Pendente | Pendente |
| CAPS sustentáveis | Pendente | Pendente | Pendente |

A exportação de limites depende de carga válida, três repetições por degrau sustentado e verificação de margem. Os gráficos de concorrência, ganhos, CPU, memória, latência, jitter, perda, observabilidade, captura, modos e faixas operacionais aguardam séries comparáveis. O pico NG da calibração permanece um contador de execução e pode incluir sessões em estabelecimento.

A Hostinger completou uma execução externa de 30 minutos a dez chamadas em Bridge Userspace com gerador Lightsail. A campanha de descoberta iniciada a 50 chamadas e 10 CAPS procura um degrau maior com gerador qualificado. Faltam a atribuição do primeiro limite e as três repetições equivalentes no patamar crítico. [Evidência da primeira janela longa](evidence/pcma-sustentacao.json)

A rampa de stress observou 50 diálogos a 10 CAPS na Hostinger por 60 s nas duas tentativas, com déficit entre a emissão do gerador e a entrada capturada no SBC. Ambos os degraus foram invalidados para capacidade. O gerador da Lightsail passou o controle local a 60 chamadas e 12 CAPS. A topologia inversa também invalidou as duas tentativas de 50/10, com perdas na mesma direção física, Lightsail → Hostinger. [Evidência das duas tentativas](evidence/stress-bridge-hostinger.json)
