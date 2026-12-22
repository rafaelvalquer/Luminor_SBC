# EXP-RTP-003 — Redução de cópias de memória

ID: EXP-RTP-003
Título: Redução de cópias de memória no caminho RTP
Hipótese: Eliminação de cópias kernel/userspace, cópias intermediárias e cópias entre
threads (zero-copy quando viável e gerenciamento de ownership) reduz custo computacional,
cache misses e latência, preservando a integridade dos dados.
Fundamentação científica: Cada cópia de buffer implica instruções, cache misses e risco de
race condition/temporalidade de vida do buffer; zero-copy só deve ser adotado quando o
custo de gerenciamento não supera o benefício.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: mapeamento de todas as cópias de buffers RTP (kernel/userspace, intermediárias,
entre threads); valgrind/cachegrind quando disponível.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: mapear cópias via strace/valgrind/cachegrind e microbenchmarks; implementar
protótipos; validar integridade dos dados, tempo de vida dos buffers, segurança de memória
e ausência de race conditions.
Resultados: microbenchmark executado em 2026-12-22 (Ryzen 9 5950X, container Linux, 50 M
pacotes de 172 B, 5 repetições, medianas de ns/pacote): 0 cópias 0,51; 1 cópia 2,94;
2 cópias 6,58; 3 cópias 11,63. Custo marginal crescente por cópia (~+2,4, +3,6 e +5,1 ns),
consistente com pressão de cache. Dados em `results/memory-r4/copy_bench_raw.csv`.
Ganho de CPU: eliminar 1 cópia economiza ~2,4-3 ns/pacote, muito abaixo do custo de
syscall observado (~700-2.000 ns/pacote).
Ganho de capacidade: PENDENTE (benchmark integrado).
Impacto na latência: ~2,4 ns por cópia eliminada no microbenchmark.
Impacto na qualidade: PENDENTE.
Regressões: Nenhuma observada.
Classificação: NEUTRAL (baixa prioridade; cópias não são o gargalo dominante)
Próxima ação: priorizar syscalls/filas/sharding; revisitar zero-copy apenas em hardware
real com evidência de ganho.

## Local do experimento

- Diretório: `rtp-fastpath/` (protótipos em andamento; cópias mapeadas por ferramentas de
  profiling)
