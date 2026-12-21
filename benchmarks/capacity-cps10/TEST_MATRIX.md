# Matriz de Testes — Campanha CAPS 10

Legenda: PASS / DEGRADED / FAIL conforme metodologia; `QUALIF` indica smoke funcional (não homologa capacidade); `PENDENTE`; `BLOCKED` (depende de autorização externa).

## 1. Qualificação funcional (Ryzen local, CAPS 10)

| Teste | Modo | Alvo | D (s) | Janela | SIP | RTP 4 pernas | Transc./NG | Drenagem | Resultado | Evidência |
| --- | --- | ---: | ---: | ---: | --- | --- | --- | --- | --- | --- |
| QUAL-RYZEN-BRIDGE-C10 | bridge | 10 | 1,0 | 15 s | 192/192 PASS, CAPS 10,0 | 27 fluxos/perna, perda 0, atraso p99 0,112 ms | NG sem transcoding | 0 restantes | QUALIF PASS | `results/qualification/local_bridge_q1/` |
| QUAL-RYZEN-PT-G711-C5 | passthrough_g711 | 5 | 0,5 | 12 s | 157/157 PASS, CAPS 10,0 | 22 fluxos/perna, perda 0, atraso p99 0,112 ms | payload PCMU (0) | 0 restantes | QUALIF PASS | `results/qualification/local_passthrough_g711_q1/` |
| QUAL-RYZEN-PT-G729-C5 | passthrough_g729 | 5 | 0,5 | 12 s | 157/157 PASS, CAPS 10,0 | 21–22 fluxos/perna, perda 0, atraso p99 0,112 ms | payload G.729 (18) | 0 restantes | QUALIF PASS | `results/qualification/local_passthrough_g729_q1/` |
| QUAL-RYZEN-STD-C5 | standard | 5 | 0,5 | 12 s | 157/157 PASS, CAPS 10,0 | 22 fluxos/perna, perda 0, atraso p99 20,054 ms | 10 pernas transcodificadas PCMA↔G.729 | 0 restantes | QUALIF PASS | `results/qualification/local_standard_q1/` |
| QUAL-RYZEN-LUM-C5 | luminor | 5 | 0,5 | 12 s | 157/157 PASS, CAPS 10,0 | 22 fluxos/perna, perda 0, atraso p99 20,084 ms | 10 pernas transcodificadas PCMA↔G.729 | 0 restantes | QUALIF PASS | `results/qualification/local_luminor_q1/` |

## 2. Gerador (qualificação e limite)

| Teste | Máquina | Alvo | Janela | Resultado | Evidência |
| --- | --- | ---: | ---: | --- | --- |
| GEN-QUAL-DIRECT | Ryzen | — | — | PENDENTE | |
| GEN-QUAL-HOSTINGER | Hostinger | — | — | PENDENTE | |

## 3. Patamares de capacidade (janelas oficiais)

Preenchimento incremental conforme execução. Colunas: `PASS/DEGRADED/FAIL`, janela real, nº repetições, evidência.

### Ryzen 9 5950X

| Modo | 100 | 250 | 500 | 750 | 1000 | 1500 | 2000 | 3000 | 4000 | 5000 | 7500 | 10000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Bridge | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| Pass-through G.711 | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| Pass-through G.729 | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| Transcoding padrão | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| Luminor Engine | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |

### Hostinger (4 vCPU)

| Modo | 100 | 250 | 500 | 750 | 1000 | 1500 | 2000 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Bridge | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| Pass-through G.711 | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| Pass-through G.729 | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| Transcoding padrão | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| Luminor Engine | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE | PENDENTE |

### Lightsail (2 vCPU / 1 GB)

| Modo | 100 | 250 | 500 | Observação |
| --- | --- | --- | --- | --- |
| Bridge | BLOCKED | BLOCKED | BLOCKED | Reinstalação exige backup + autorização explícita |
| Pass-through G.711 | BLOCKED | BLOCKED | BLOCKED | |
| Pass-through G.729 | BLOCKED | BLOCKED | BLOCKED | |
| Transcoding padrão | BLOCKED | BLOCKED | BLOCKED | |
| Luminor Engine | BLOCKED | BLOCKED | BLOCKED | |

## 4. Sustentado (≥ 30 min), repetições e margem

| Teste | Máquina/Modo | Alvo | Duração | Repetições | Resultado | Evidência |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Sustentado Ryzen Bridge | Ryzen/Bridge | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Ryzen pass-through | Ryzen/passthrough | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Ryzen Standard | Ryzen/standard | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Ryzen Luminor | Ryzen/luminor | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Hostinger | Hostinger/* | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Lightsail | Lightsail/* | BLOCKED | ≥ 30 min | 3 | BLOCKED | |
