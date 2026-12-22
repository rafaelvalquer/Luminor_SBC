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
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: medir baseline de syscalls antes de implementar batching; descartar tamanhos
que aumentem latência p99 ou jitter em carga baixa.

## Local do experimento

- Diretório: `rtp-fastpath/syscall-batching`
