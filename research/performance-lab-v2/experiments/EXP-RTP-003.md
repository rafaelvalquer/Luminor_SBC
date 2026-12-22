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
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: mapear as cópias atuais; priorizar eliminação de cópias evitáveis; descartar
zero-copy sem evidência.

## Local do experimento

- Diretório: `rtp-fastpath/` (protótipos em andamento; cópias mapeadas por ferramentas de
  profiling)
