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
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: medir alocações/ciclos de alocação na baseline; implementar pools apenas se
benefício comprovado; manter backpressure.

## Local do experimento

- Diretório: `rtp-fastpath/memory-pools`
