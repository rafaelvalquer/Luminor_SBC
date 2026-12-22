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
| GEN-QUAL-DIRECT-C100 | Ryzen | 100 | 30 s | PASS (432 chamadas, CAPS 10) | `results/qualification/generator_direct/bridge_c100_w30_explore1/` |
| GEN-QUAL-DIRECT-C500 | Ryzen | 500 | 30 s | PASS (832 chamadas, CAPS 10) | `results/qualification/generator_direct/bridge_c500_w30_explore1/` |
| GEN-QUAL-DIRECT-C1000 | Ryzen | 1000 | 30 s | PASS (1332 chamadas, CAPS 10) | `results/qualification/generator_direct/bridge_c1000_w30_explore1/` |
| GEN-QUAL-DIRECT-C1500 | Ryzen | 1500 | 30 s | FAIL (FD_SETSIZE ~1014/processo) | `results/qualification/generator_direct/bridge_c1500_w30_explore1/` |
| GEN-QUAL-DIRECT-C2000-SHARDS3 | Ryzen | 2000 | 5 s | PASS (2062 chamadas, 3 shards, 674 FDs/processo) | `results/qualification/generator_direct/bridge_c2000_w5_q1/` |
| GEN-QUAL-HOSTINGER-C1000 | Hostinger | 1000 | 30 s | PASS (1332 chamadas, CAPS 10) | `results/qualification/generator_direct/hostinger_bridge_c1000_w30_q1/` |
| GEN-QUAL-HOSTINGER-C1500 | Hostinger | 1500 | 30 s | FAIL (FD_SETSIZE ~1014/processo) | `results/qualification/generator_direct/hostinger_bridge_c1500_w30_q1/` |
| GEN-QUAL-LIGHTSAIL | Lightsail | 20 | 10 s | QUALIF PASS via SBC (smoke Bridge, namespace isolado) | `results/qualification/lightsail_bridge_c20_w10_smoke/` |

## 3. Patamares de capacidade (janelas oficiais)

Preenchimento incremental conforme execução. Colunas: `PASS/DEGRADED/FAIL`, janela real, nº repetições, evidência.

> Exploração Ryzen (CAPS 10, janela 60 s, não homologa): Bridge c500–c2500 PASS e c3000 FAIL por saturação do SBC; G.711 e G.729 c500 PASS. Detalhes em `BENCHMARK_RESULTS.md`.
> Patamar oficial de 300 s: c2500 PASS com o SBC a 97,5% das 4 CPUs (janela oficial mais alta até agora), sem coluna própria na tabela acima.
> Hostinger e Lightsail têm apenas explorações de 60 s (100/50 chamadas, três modos simples) e smoke; não são patamares oficiais.

### Ryzen 9 5950X

| Modo | 100 | 250 | 500 | 750 | 1000 | 1500 | 2000 | 3000 | 4000 | 5000 | 7500 | 10000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Bridge | PENDENTE | PENDENTE | PASS (3/3) | PENDENTE | PASS (2/3 limpas; 2 inconclusivas) | PENDENTE | PASS (1 rep) | FAIL (SBC 99,4%) | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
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
| Bridge | PENDENTE | PENDENTE | PENDENTE | Reinstalada limpa; smoke c20 PASS; campanha pendente |
| Pass-through G.711 | PENDENTE | PENDENTE | PENDENTE | |
| Pass-through G.729 | PENDENTE | PENDENTE | PENDENTE | |
| Transcoding padrão | PENDENTE | PENDENTE | PENDENTE | |
| Luminor Engine | PENDENTE | PENDENTE | PENDENTE | |

## 4. Sustentado (≥ 30 min), repetições e margem

| Teste | Máquina/Modo | Alvo | Duração | Repetições | Resultado | Evidência |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Sustentado Ryzen Bridge | Ryzen/Bridge | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Ryzen pass-through | Ryzen/passthrough | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Ryzen Standard | Ryzen/standard | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Ryzen Luminor | Ryzen/luminor | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Hostinger | Hostinger/* | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
| Sustentado Lightsail | Lightsail/* | PENDENTE | ≥ 30 min | 3 | PENDENTE | |
