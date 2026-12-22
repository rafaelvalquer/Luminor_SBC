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
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: comparar custos reais; adotar apenas se houver evidência de ganho e sem
regressões.

## Local do experimento

- Diretório: `rtp-fastpath/queues`
