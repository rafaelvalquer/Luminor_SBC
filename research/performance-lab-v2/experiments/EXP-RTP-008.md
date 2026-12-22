# EXP-RTP-008 — Afinidade e topologia do processador

ID: EXP-RTP-008
Título: Afinidade e topologia do processador (pinning, separação OpenSIPS/RTPengine,
distribuição por CCD, SMT)
Hipótese: Pinning de threads, separação de processos e distribuição de workers por CCD/threads
SMT melhoram escalabilidade e eficiência por vCPU; na Hostinger usar apenas mecanismos
disponíveis e comprovados.
Fundamentação científica: Afinidade e topologia (CCD, domínios de cache L3, SMT) afetam
interferência, migração, contenção e latência.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads, Zen 3) e Hostinger (4 vCPUs, EPYC)
Configuração: perfis experimentais reproduzíveis de afinidade (mesmo CCD, CCDs separados,
núcleos físicos exclusivos, SMT habilitado/desabilitado logicamente).
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: comparar perfis de afinidade com microbenchmarks e benchmarks; medir
migração de threads, contexto, RSS, PPS, latência e eficiência por vCPU.
Resultados: microbenchmark executado em 2026-12-22 (Ryzen 9 5950X, container Linux;
SMT em pares 2-3, 20-21; 5 repetições, medianas): SPSC 1P/1C throughput 154,97 Mops/s em
núcleos físicos distintos (2→20) vs 158,47 em irmãos SMT (2→3); mutex 29,20 vs 29,72.
Latência ping-pong SPSC p50 442 vs 408 ciclos; p99 578 vs 578 (um outlier SMT de 1.666).
Diferenças dentro da variância (~±10%): nenhum ganho reproduzível de emparelhar threads
no mesmo núcleo SMT. Dados em `results/affinity/queue_affinity_raw.csv`.
Ganho de CPU: nenhum ganho reproduzível com SMT; p50 de latência 8% menor (dentro da
variância).
Ganho de capacidade: PENDENTE (benchmark integrado).
Impacto na latência: p50 408 (SMT) vs 442 (distinto) ciclos; p99 equivalente.
Impacto na qualidade: PENDENTE.
Regressões: Nenhuma observada.
Classificação: NEUTRAL
Próxima ação: não emparelhar dois threads quentes de mídia no mesmo núcleo SMT; manter
separação de processos/workers por núcleo físico e validar em carga real.

## Local do experimento

- Diretório: `rtp-fastpath/hybrid-dataplane`
