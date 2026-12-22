# EXP-RTP-013 — Especialização por arquitetura de CPU

ID: EXP-RTP-013
Título: Especialização por arquitetura de CPU (PGO, LTO, ThinLTO, inlining, branch
prediction, layout de funções/dados, SIMD)
Hipótese: Otimizações de compilação específicas para Zen 3 e EPYC (PGO, LTO, ThinLTO,
inlining, layout) reduzem ciclos por pacote; deve haver seleção de caminhos otimizados em
runtime com fallback genérico, e nenhuma instrução incompatível com CPUs de clientes.
Fundamentação científica: PGO/LTO ajustam otimizações baseadas em perfil; layout de dados
afeta cache; SIMD é específico da arquitetura.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads, Zen 3) e Hostinger (4 vCPUs, EPYC)
Configuração: PGO, LTO, ThinLTO, inlining, layout; fallback genérico; seleção runtime.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: comparar builds com diferentes flags em microbenchmarks e benchmarks; validar
portabilidade (fallback genérico) e regressões.
Resultados: microbenchmark executado em 2026-12-22 (Ryzen 9 5950X, container Linux, SPSC
1P/1C, 5 repetições de 2 s, medianas de Mops/s): base `-O2` 159,48; LTO (`-flto`)
142,27; PGO (`-fprofile-generate` treinado no próprio workload + `-fprofile-use`)
144,77. Nenhum ganho reproduzível; LTO/PGO ficaram ~9-11% abaixo da base (dentro da
variância entre execuções, mas sem benefício). Dados em `results/pgo-lto/queue_pgo_lto_raw.csv`.
Ganho de CPU: nenhum (0%); possível regressão não significativa.
Ganho de capacidade: PENDENTE (benchmark integrado).
Impacto na latência: não medido neste experimento.
Impacto na qualidade: PENDENTE.
Regressões: Nenhuma funcional; desempenho sem ganho.
Classificação: NEUTRAL
Próxima ação: não adotar LTO/PGO sem evidência; repetir com workload representativo do
SBC real (não spin-loop) antes de descartar definitivamente.

## Local do experimento

- Diretório: `rtp-fastpath/hybrid-dataplane`
