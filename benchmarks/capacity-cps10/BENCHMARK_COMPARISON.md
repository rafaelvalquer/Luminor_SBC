# Comparação entre Máquinas e Modos

> Documento vivo. Preenchido somente com resultados oficiais homologados (rodadas `qualification=false`, janelas oficiais e repetições aplicáveis). A qualificação funcional está registrada em `BENCHMARK_RESULTS.md` e não entra nesta comparação de capacidade.

## 1. Tabela consolidada (máquina × modo)

| Máquina | Modo | Capacidade estável (chamadas) | Limite/fronteira | Margem recomendada | CPU/vCPU por 1k chamadas | SIP p99 no limite (ms) | RTP perda/delay p99 | Observações |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Ryzen 9 5950X | Bridge | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Ryzen 9 5950X | Pass-through G.711 | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Ryzen 9 5950X | Pass-through G.729 | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Ryzen 9 5950X | Transcoding padrão | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Ryzen 9 5950X | Luminor Engine | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Hostinger 4 vCPU | Bridge | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Hostinger 4 vCPU | Pass-through G.711 | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Hostinger 4 vCPU | Pass-through G.729 | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Hostinger 4 vCPU | Transcoding padrão | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Hostinger 4 vCPU | Luminor Engine | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Lightsail 2 vCPU/1 GB | Bridge | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | Reinstalação exige autorização |
| Lightsail 2 vCPU/1 GB | Pass-through G.711 | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Lightsail 2 vCPU/1 GB | Pass-through G.729 | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Lightsail 2 vCPU/1 GB | Transcoding padrão | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |
| Lightsail 2 vCPU/1 GB | Luminor Engine | Pendente | Pendente | Pendente | Pendente | Pendente | Pendente | |

### Exploração Ryzen (não homologada; janela 60 s)

| Concorrência | CAPS obs. | Chamadas criadas | Falhas | RTP perda fwd/rev | RTPengine (% de núcleo) | SIP p99 (ms) | FDs pico/processo | Classe |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 500 (Bridge) | 10,0 | 1112 | 0 | 0/0 | 146,0 | 5,689 | 3378/2006 | PASS |
| 500 (G.711) | 10,0 | 1112 | 0 | 0/0 | 142,6 | 8,373 | 3378/2006 | PASS |
| 500 (G.729) | 10,0 | 1112 | 0 | 0/0 | 143,0 | 3,842 | 3378/2006 | PASS |
| 1000 | 10,0 | 1612 | 0 | 0/0 | 274,8 | 22,97 | 6393/4006 | PASS |
| 2000 | 10,017 | 2612 | 0 | 0/0 | 321,3 | 46,678 | 12407/8006 | PASS |
| 2500 | 10,0 | 3112 | 0 | 0/0 | 351,6 | 76,92 | 10010 | PASS |
| 3000 | 10,0 | 3612 | 3292 | 4/3 (captura) | 384,1 | 154,118 | 12022 | FAIL |

## 2. Comparação entre modos (mesma máquina)

Pendente de dados oficiais. Critérios planejados:
- Custo de CPU por chamada e por 1k chamadas em cada modo.
- Modo mais caro em CPU (esperado: transcoding, com comparação Standard × Luminor Engine).
- Ganho percentual do Luminor Engine sobre o Standard em capacidade e CPU/chamada.
- Efeito do codec em pass-through G.711 × G.729 (banda/pacotes vs CPU).

## 3. Comparação entre máquinas

Pendente de dados oficiais. Critérios planejados:
- Capacidade por vCPU e por GB de RAM.
- Diferença de ambiente: Ryzen dedicado/parcialmente compartilhado, Hostinger 4 vCPU EPYC, Lightsail 2 vCPU/1 GB com possível burst/throttling sem telemetria.
- Gargalos: CPU, memória/SHM, descritores, portas, disco, rede, gerador.

## 4. Referência histórica (não homologa a campanha atual)

A campanha anterior em `lab/performance/` usou CAPS de abertura/coortes de 4 s e outra topologia; seus números estão listados em `lab/performance/PERFORMANCE_RESULTS.md` apenas como referência metodológica e de comparação qualitativa, não entram nesta tabela.
