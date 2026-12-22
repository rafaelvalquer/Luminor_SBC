# RESEARCH_STATUS.md — Status do Luminor SBC Performance Lab 2.0

Data: 2026-12-22

## Estado geral

A primeira linha tecnológica (**Luminor Media Fast Path — High Performance RTP Dataplane**)
está em fase de **setup e planejamento**. Nenhum experimento foi executado ainda; os
resultados pendentes são explicitamente registrados como pendentes.

## Concluído

- Auditoria do repositório (branches, worktrees, alterações locais).
- Congelamento da baseline em `55daf2c190dffe94be1d90b7129c36ad043c922e`.
- Criação da branch central `research/performance-lab-v2` (worktree
  `D:\Projetos\Luminor_SBC_Performance_Lab`).
- Criação da branch experimental `research/perf-rtp-fastpath` (worktree
  `D:\Projetos\Luminor_SBC_RTP_Lab`).
- Criação da estrutura do laboratório em `research/performance-lab-v2/`.
- Inventário parcial do Ryzen (Ryzen 9 5950X, 16 núcleos / 32 threads, Zen 3, AVX2) e da
  Hostinger (4 vCPUs, 15 GiB, Debian 13, kernel 6.12.118, AVX2/AVX-512).
- Modelo matemático de processamento (`mathematical-models/MODEL.md`) e resumo da leitura
  dos benchmarks (`benchmarks/README.md`).
- Registro de limites do ambiente (WSL2 sem distro Linux; profiling Linux bloqueado no
  host local).

## Em andamento

- Leitura da arquitetura atual do SBC e dos benchmarks existentes.
- Definição dos experimentos EXP-RTP-001 a EXP-RTP-015 e do registro
  (`EXPERIMENT_REGISTRY.md`).

## Bloqueios conhecidos

- WSL2 sem distro Linux no host de desenvolvimento: profiling Linux (perf, bpftrace,
  valgrind), contadores PMU e afinidade exigem ambiente Linux autorizado.
- XDP, AF_XDP, DPDK e eBPF: avaliar apenas se os experimentos anteriores demonstrarem
  gargalo de rede; caso contrário, classificar como BLOCKED/INCONCLUSIVE.
- Hostinger acessível via SSH; não há evidência de contagem de créditos de processamento.

## Próximo passo

Ver `NEXT_ACTION.md`.

## Checkpoints

| Data | Checkpoint | Commit | Próximo passo | Evidências |
| --- | --- | --- | --- | --- |
| 2026-12-22 | Auditoria do repositório, baseline congelada em `55daf2c`, branches e worktrees de pesquisa criados | baseline `55daf2c` | Concluir leitura da arquitetura e dos benchmarks | `INTEGRITY_AUDIT.md`, `BASELINE.md`, `BASELINE_MANIFEST.json` |
| 2026-12-22 | Estrutura do laboratório criada em `research/performance-lab-v2/` (AGENTS, MASTER_RESEARCH_PLAN, BASELINE, EXPERIMENT_REGISTRY, RESEARCH_REFERENCES, TEST_MATRIX, INTEGRITY_AUDIT, 15 experimentos EXP-RTP-001..015, diretórios profiling/mathematical-models/rtp-fastpath/tools/benchmarks/experiments/results/flamegraphs/reports/regression-tests/integration) | ver `BASELINE_MANIFEST.json` | Execução dos experimentos | 46 arquivos, 1211 linhas |

