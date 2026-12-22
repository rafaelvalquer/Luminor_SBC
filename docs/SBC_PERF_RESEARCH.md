# SBC_PERF_RESEARCH.md

Estado corrente da pesquisa de performance do SBC. Este arquivo é a memória de continuidade:
deve ser lido antes de cada iteração (inclusive após troca automática de modelo) e atualizado
ao final dela.

## Hipótese atual

O batching de syscalls (recvmmsg/sendmmsg) reduz o custo computacional por pacote no
encaminhamento RTP. Microbenchmark concluído: confirmada redução de custo com joelho no
lote 8. Próxima hipótese: um lote adaptativo (8–32) com orçamento de latência supera lotes
fixos.

## Baseline

| Item | Valor |
| --- | --- |
| Commit baseline | `55daf2c190dffe94be1d90b7129c36ad043c922e` |
| Bridge sustentado (Hostinger, 2 vCPUs SBC) | 2.000 chamadas, 3 rodadas de 30 min aprovadas (histórico) |
| Bridge máximo exploratório (Hostinger) | 2.500, com ressalvas de captura (histórico) |
| Pass-through G.711 (Hostinger) | 1.400 exploratório; **1.000 homologado (3 × 30 min, 52,4% médio das 4 vCPUs)** |
| Pass-through G.729 (Hostinger) | 1.500 exploratório; 1.000 em 30 min com r1 DEGRADED e r2 FAIL (5 pacotes RTP) |
| Transcoding Standard (Hostinger) | 500 marginal; 525 DEGRADED (RSS 1,27 GB) |
| Transcoding Luminor (Hostinger) | 500 PASS; 525 FAIL (RSS 1,52 GB) |
| Ryzen Bridge (4 CPUs lógicas) | 2.500 aprovadas em exploração (histórico) |
| Microbenchmark fwd UDP loopback, lote 1 | 550.813 pps / 1.815 ns por pacote (medido) |
| Microbenchmark fwd UDP loopback, lote 16 | 1.401.657 pps / 713 ns por pacote (medido) |
| Microbenchmark fwd UDP loopback, lote 64 | 1.473.309 pps / 679 ns por pacote (medido) |
| Latência / jitter / CPU / RAM do SBC | A medir no benchmark integrado |

Os valores históricos vêm da campanha `benchmark/capacity-cps10` e da missão de pesquisa;
não substituem a reprodução da baseline no SBC real. Os valores de microbenchmark vêm de
`research/performance-lab-v2/results/syscall-batching/` (branch `research/perf-rtp-fastpath`,
publicada em origin).

## Testes realizados

- EXP-RTP-002 (2026-12-22): microbenchmark C de encaminhamento UDP em loopback, 5 repetições
  de 3 s por lote (1, 2, 4, 8, 16, 32, 64), 4 e 8 senders pinados em núcleos físicos do
  Ryzen 9 5950X (container Linux sobre WSL2, kernel 6.6.87.2). Resultado: PROMISING.
  Limitações: sem PMU, loopback virtualizado, sem parsing RTP/SDP.
- Ambiente: WSL2 sem distro Linux nativa (Docker Desktop disponível); Hostinger acessível por
  SSH (4 vCPUs, Debian 13, kernel 6.12.118) sem binários do SBC no PATH.

## Próximo passo atômico

1. Homologar 30 min de G.729 c1000 na Hostinger (3 repetições) e depois Standard/Luminor c350; em seguida a campanha de CAPS variável (10–500). Capacidade com 4 vCPUs, tráfego misto e 24 h permanecem bloqueados por topologia/executor.
2. EXP-RTP-014: prototipar algoritmo de lote adaptativo (8–32) com orçamento de latência e comparar com lotes fixos no mesmo microbenchmark; em seguida EXP-RTP-007 (filas).

## Registro de iterações

| Data | Iteração | Resultado | Próximo passo |
| --- | --- | --- | --- |
| 2026-12-22 | Configuração do OpenCode (plugin de fallback de modelos) e criação deste arquivo | Concluída | Executar profiling da baseline quando houver Linux |
| 2026-12-22 | EXP-RTP-002: microbenchmark de batching de syscalls UDP (commit `6ee286a` na branch experimental; `03c7d6d` na central) | PROMISING: +154,5% pps (lote 16 vs 1), joelho no lote 8 | EXP-RTP-014 (lote adaptativo) e EXP-RTP-007 (filas) |
| 2026-12-22 | Campanha Hostinger: G.711 c1000 3/3 PASS em 30 min; G.729 c1000 r1 DEGRADED / r2 FAIL (5 pacotes RTP); fronteira de transcoding ~500 (c525 DEGRADED/FAIL, RSS 1,27–1,52 GB) | PARCIAL | G.729 c1000 r3 e Standard/Luminor c350 (30 min) |
