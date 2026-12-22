# Relatório final — Hostinger

> Status: **HOMOLOGAÇÃO PARCIAL**. Todos os números abaixo são medidos. Cenários sem evidência são marcados como NÃO HOMOLOGADOS, sem extrapolação.

## 1. Ambiente

- VPS Hostinger `luminor-hostinger-vps`: Debian 13, AMD EPYC 9355P, **4 vCPUs sem SMT**, 16 GB RAM.
- SBC: vCPUs `0,1`; gerador SIPp: vCPUs `2,3` (UAC `2`, UAS `3`).
- CAPS agregado: 10 nas rodadas de concorrência.
- SIPp 3.7.9 (`d903da29…`), OpenSIPS `29f2d909…`, RTPengine `702e6f7f…`, RC.2 `d710246a…` (Standard) e `0e681d98…` (Luminor).
- Integridade Git: 0 alterações fora de `benchmarks/capacity-cps10/` (ver `HOSTINGER_INTEGRITY_AUDIT.md`).

## 2. Resultados medidos (2 vCPUs para o SBC)

| Modo | Máx. exploratório PASS | Primeiro DEGRADED/FAIL | Máx. sustentado 30 min |
| --- | ---: | ---: | ---: |
| Bridge | 2500 (60 s, 99,1% das 4 vCPUs) | 2500 em 5 min (FAIL, 99,7%) | **2000 PASS (3/3)** |
| G.711 | 1400 (60 s, 73,4%) | 1450 (DEGRADED, 80,0%) | 1000 PASS (3/3) |
| G.729 | 1500 (60 s, 85,4%) | 1750 (DEGRADED, 93,0%) | 1000 PASS (3/3: r3–r5; r1 DEGRADED, r2 FAIL) |
| Standard | 500 (1 PASS + 1 DEGRADED) | 525 (DEGRADED, RSS 1,27 GB) | 100 PASS (3/3) |
| Luminor | 500 PASS | 525 (FAIL, RSS 1,52 GB) | 100 PASS (3/3) |

Em transcoding c525–600: RSS de pico 990–1521 MB, setup p99 1,6–13,9 s, CPU 83,8–97,5% das 4 vCPUs. O gargalo é latência/memória antes de CPU total.

## 3. Standard versus Luminor

- Economia de CPU (c100, 2 amostras cada): ~21,1% na Hostinger (24,6% → 19,4%) e ~5,7% na Lightsail (58,3% → 55,0%).
- c200 no Ryzen: ~6,3% de economia de CPU; atraso RTP ligeiramente maior no Luminor.
- **Ganho de capacidade: nenhum demonstrado.** Ambas homologaram c100 em 30 min (3/3) e falharam em c600. Em c500 na Hostinger, Luminor PASS e Standard PASS/DEGRADED (1 amostra cada).

## 4. CAPS

**NÃO HOMOLOGADO.** Toda a campanha usou CAPS 10. A campanha de CAPS (10–500) não foi executada; ver `HOSTINGER_CAPS_REPORT.md` para o método pronto.

## 5. 4 vCPUs dedicadas

**NÃO HOMOLOGADO / BLOQUEADO.** Exige gerador externo com rede qualificada; a topologia não foi validada e exigiria alteração de rede/firewall do laboratório, fora do escopo. Não há números de 4 vCPUs; nenhuma extrapolação.

## 6. Tráfego misto e 24 h

**NÃO EXECUTADOS.** O executor atual roda um modo por vez; tráfego misto exige evolução do gerador de benchmark (documentada em `HOSTINGER_MIXED_TRAFFIC_REPORT.md`). Sem misto validado, a janela de 24 h não foi executada (`HOSTINGER_24H_STABILITY.md`).

## 7. Anomalias registradas (sem correção no produto)

- Stall intermitente do OpenSIPS na Lightsail (1 ocorrência de 97,8% de um núcleo, não reproduzida).
- Esgotamento de portas RTP do SIPp em janelas longas (corrigido no executor: `4*C+4000`).
- Teardown do SIPp com `rc=1` ocasional; classificado como DEGRADED com causa `generator`, nunca como falha do SBC.
- Health-check RC.2 do socket não utilizado abortava rodadas Standard/Luminor (corrigido no executor de benchmark: remoção do socket inativo).

## 8. Recomendação comercial preliminar

- Bridge: 1600 chamadas (hipótese com CPU ≤ 70%) é conservadora ante 2000 homologadas; 2000 não atende à meta de CPU média ≤ 70%.
- G.711: 500 homologadas; 1000 ainda não homologadas em 30 min.
- G.729: repetir 500 até 3 PASS.
- Standard/Luminor: 100 homologadas; 350 ainda não homologadas em 30 min.
- Lightsail: usar 500 como piso funcional; a fronteira de Bridge está entre 625 (PASS) e 750 (DEGRADED).

## 9. Conclusão

A Hostinger foi caracterizada com evidência real para Bridge, G.711, G.729 e transcoding Standard/Luminor, incluindo os primeiros patamares sustentados de 30 min com 3/3 repetições. Permanecem NÃO HOMOLOGADOS: CAPS variável, 4 vCPUs dedicadas, tráfego misto, estabilidade de 24 h e os máximos sustentados de pass-through acima de 500. A homologação completa só pode ser declarada quando esses cenários forem efetivamente medidos.
