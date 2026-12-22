# EXP-RTP-007 — Arquitetura de filas

ID: EXP-RTP-007
Título: Arquitetura de filas (SPSC, MPSC, MPMC, ring buffers, batching adaptativo)
Hipótese: Escolha da arquitetura de fila (SPSC/MPSC/MPMC, ring buffers, filas por worker,
lock-free com baixa contenção, batching adaptativo, backpressure) melhora contenção, cache
line bouncing, latência e throughput; não adotar lock-free automaticamente.
Fundamentação científica: Filas lock-free têm custo de alocação e contenção; filas
convencionais podem ser mais eficientes quando a escala é baixa; backpressure deve ser
preservado.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: tipos de fila; medir contenção, cache line bouncing, latência, throughput,
ocupação das filas, segurança de memória.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: microbenchmark de throughput/latência para cada arquitetura; benchmark
integrado; validar segurança de memória e ausência de perda de pacotes.
Resultados: microbenchmark executado em 2026-12-22 (Ryzen 9 5950X, container Linux;
medianas de 5 repetições de 2 s): throughput SPSC 1P/1C 150,53 Mops/s; MPMC CAS 1P/1C
57,86; mutex 1P/1C 29,99; mutex 4P/4C 14,15; MPMC CAS 4P/4C 11,77. Latência ping-pong
1P/1C: SPSC p50 442 / p99 578 ciclos; mutex p50 1.530 / p99 3.808 ciclos. Análise em
`rtp-fastpath/queues/RESULTS-EXP-RTP-007.md`.
Ganho de CPU: SPSC ~5× o mutex em 1P/1C; p99 6,6× menor.
Ganho de capacidade: PENDENTE (benchmark integrado).
Impacto na latência: medido no microbenchmark: p50 442 vs 1.530 ciclos (1P/1C).
Impacto na qualidade: PENDENTE (benchmark integrado).
Regressões: PENDENTE.
Classificação: PROMISING
Próxima ação: comparar custos reais; adotar apenas se houver evidência de ganho e sem
regressões.

## Local do experimento

- Diretório: `rtp-fastpath/queues`
