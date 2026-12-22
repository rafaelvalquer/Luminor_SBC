# EXP-RTP-014 — Batching adaptativo inteligente

ID: EXP-RTP-014
Título: Batching adaptativo inteligente (algoritmo próprio)
Hipótese: O tamanho ideal dos lotes varia conforme PPS, ocupação das filas, CPU disponível,
latência observada e jitter; um algoritmo determinístico de baixo custo pode reduzir
custo computacional por pacote sem aumentar latência p99 ou jitter.
Fundamentação científica: Batching tem custo de atraso (latência) e benefício de redução de
syscalls/custo por pacote; o tamanho ideal é função do load e deve respeitar um orçamento
máximo de latência.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: modelo matemático simples e determinístico; orçamento máximo de latência.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: comparar tamanhos fixos (1, 2, 4, 8, 16, 32, 64) com o algoritmo adaptativo;
medir ciclos por pacote, syscalls por pacote, PPS, latência p50/p95/p99, jitter.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: medir custo do algoritmo; garantir que ele consuma menos recursos do que
economiza; validar em baixa e alta carga.

## Local do experimento

- Diretório: `rtp-fastpath/queues`
