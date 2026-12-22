# EXP-RTP-005 — Cache-aware RTP processing

ID: EXP-RTP-005
Título: Cache-aware RTP processing (organização de estruturas de sessão)
Hipótese: Hot/cold data separation, Array of Structures (AoS) vs Structure of Arrays (SoA),
alinhamento de cache lines, redução de false sharing e prefetch reduzem acessos à memória
RAM por pacote RTP, com comparação em Zen 3 e EPYC.
Fundamentação científica: A localidade temporal e espacial dos dados da sessão influencia
hits/misses de cache; AoS/SoA e alinhamento de 64 bytes podem reduzir misses por pacote,
mas não há garantia de melhoria universal.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads, Zen 3) e Hostinger (4 vCPUs, EPYC)
Configuração: protótipos com AoS/SoA, hot/cold separation, alinhamento, prefetch; medir
cache misses (PMU/perf), ciclos por pacote, PPS, latência e qualidade.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: microbenchmark de cache misses por pacote para os layouts; benchmark
integrado; validar integridade e regressões.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: medir layouts atuais; comparar Zen 3 e EPYC; adotar apenas se ganho
reproduzível e sem regressões.

## Local do experimento

- Diretório: `rtp-fastpath/cache-aware`
