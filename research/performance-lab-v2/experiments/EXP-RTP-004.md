# EXP-RTP-004 — Memory pools especializados

ID: EXP-RTP-004
Título: Memory pools especializados (pools de buffers RTP)
Hipótese: Pools de buffers RTP (por worker, free lists, slab allocators, ring buffers) reduzem
o custo de malloc/free no caminho crítico, com controle de limites de memória e backpressure.
Fundamentação científica: Alocação por pacote consome tempo de alocação e aumenta fragmentação
e cache misses; reutilização de buffers reduz alocações, mas só é válida se a vida útil,
ownership e backpressure forem preservados.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: pools por worker; métricas de alocações por pacote, ciclos por alocação,
fragmentação, RSS, cache misses e contenção.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: comparar mecanismos atuais (malloc/free padrão) com pools; microbenchmark de
alocação/liberacão; benchmark integrado; validar limites de memória, RSS e latência.
Resultados: microbenchmark executado em 2026-12-22 (Ryzen 9 5950X, container Linux,
5 M operações por thread, 5 repetições, medianas de ns/op): malloc/free 7,76 (1 thread) e
2,08 (4 threads); pool por thread 3,62 (1) e 0,92 (4); pool compartilhado com mutex 11,00
(1) e 58,95 (4); pool compartilhado com atômico 3,54 (1) e 68,45 (4). Dados em
`results/memory-r4/pool_bench_raw.csv`.
Observação: o sumidouro volátil compartilhado entre threads (instrumentação) causou false
sharing e inflou o pool por thread de 0,9 para ~15 ns/op em 4 threads; com thread-local o
efeito desapareceu.
Ganho de CPU: pool por thread é 2,1× mais rápido que malloc em 1 thread e escala com
threads; pool compartilhado (mutex/atômico) não escala (30-70× pior em 4 threads).
Ganho de capacidade: PENDENTE (benchmark integrado).
Impacto na latência: ~4 ns por operação (1 thread) no microbenchmark.
Impacto na qualidade: PENDENTE.
Regressões: Nenhuma.
Classificação: PROMISING
Próxima ação: usar pool por worker no caminho crítico; nunca pool compartilhado com lock;
validar limites de memória, backpressure e RSS no benchmark integrado.

## Local do experimento

- Diretório: `rtp-fastpath/memory-pools`
