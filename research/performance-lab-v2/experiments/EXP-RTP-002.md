# EXP-RTP-002 — Redução de chamadas de sistema

ID: EXP-RTP-002
Título: Redução de chamadas de sistema (batching de syscalls)
Hipótese: Agrupar operações de recebimento e transmissão (recvmmsg/sendmmsg, batching
adaptativo com tamanhos 1, 2, 4, 8, 16, 32, 64) reduz o número de syscalls por pacote e por
sessão sem sacrificar latência ou jitter em chamadas de baixa carga.
Fundamentação científica: recvmsg/sendmsg por pacote são custosas; recvmmsg/sendmmsg e
epoll permitem agrupamento. O custo de syscall domina em workloads de baixa PPS; portanto
o batching deve ser limitado também por tempo.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: tamanhos de lote 1, 2, 4, 8, 16, 32, 64; perf counters de syscalls; medir PPS,
ciclos por pacote, syscalls por pacote, latência p99, jitter.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: microbenchmark de syscall por pacote para os tamanhos de lote; benchmark
integrado com as mesmas chamadas do benchmark de capacidade; validar qualidade de áudio e
regressões.

Resultados: microbenchmark executado em 2026-12-22 (container Linux/WSL2, Ryzen 9 5950X,
8 senders em núcleos físicos, 5 repetições de 3 s, medianas): pps 550.813 (lote 1),
789.147 (lote 2), 1.057.412 (lote 4), 1.236.707 (lote 8), 1.401.657 (lote 16),
1.449.555 (lote 32) e 1.473.309 (lote 64). Joelho no lote 8. Análise completa em
`rtp-fastpath/syscall-batching/RESULTS.md`; dados brutos em
`results/syscall-batching/udp_syscall_bench_s8_raw.csv`.
Ganho de CPU: ns/pacote 1.815,50 (lote 1) → 713,44 (lote 16) → 678,74 (lote 64):
redução de ~60,7% no custo por pacote do lote 1 para 16 no microbenchmark.
Ganho de capacidade: +154,5% em pps no lote 16 vs lote 1 (microbenchmark).
Impacto na latência: PENDENTE (microbenchmark não mede latência p99/jitter; benchmark
integrado necessário).
Impacto na qualidade: PENDENTE (benchmark integrado e validação de áudio necessários).
Regressões: PENDENTE.
Classificação: PROMISING
Próxima ação: investigar lotes adaptativos (EXP-RTP-014) entre 8 e 32 e comparar no
benchmark integrado do SBC real; não adotar batching fixo sem validar latência/jitter.

## Local do experimento

- Diretório: `rtp-fastpath/syscall-batching`
