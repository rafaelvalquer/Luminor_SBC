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
Resultados: microbenchmark executado em 2026-12-22 (Ryzen 9 5950X, container Linux, 1
núcleo pinado, 20 M pacotes por execução, 5 repetições, medianas de ns/pacote): 4K sessões
(cabe em L2) AoS 4,61 / hot-cold 4,42 / SoA 4,60; 64K sessões AoS 7,14 / hot-cold 4,47 /
SoA 4,69; 1M sessões (L3/RAM) AoS 16,51 / hot-cold 13,19 / SoA 15,01. Estruturas: AoS 64 B,
hot 24 B + cold 32 B. Dados brutos em `results/cache-aware/cache_bench_raw.csv`.
Ganho de CPU: hot-cold reduz 37% vs AoS em 64K sessões e 20% em 1M; SoA não supera
hot-cold (TLB/múltiplos fluxos).
Ganho de capacidade: PENDENTE (benchmark integrado).
Impacto na latência: PENDENTE (microbenchmark mede custo por pacote).
Impacto na qualidade: PENDENTE.
Regressões: Nenhuma observada no microbenchmark.
Classificação: PROMISING
Próxima ação: adotar hot/cold como hipótese favorita para a tabela de sessões e validar no
benchmark integrado; manter AoS quando a tabela cabe em L2 (sem ganho).

## Local do experimento

- Diretório: `rtp-fastpath/cache-aware`
