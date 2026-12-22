# RESULTS.md — EXP-RTP-007: arquiteturas de fila

Data: 2026-12-22
Ambiente: container Linux sobre WSL2, Ryzen 9 5950X (SMT em pares consecutivos), kernel
`6.6.87.2-microsoft-standard-WSL2`. Sem PMU (limitação).

## 1. Desenho experimental

Filas comparadas (todas com 4096 slots):
- `mutex`: ring protegido por `pthread_mutex` com spin de retry.
- `spsc`: ring lock-free single-producer/single-consumer (acquire/release).
- `mpmc`: ring bounded MPMC com sequência por slot (algoritmo de Vyukov, CAS no head/tail).

Topologias: 1P/1C e 4P/4C (produtores em CPUs 2,4,... e consumidores em 20,22,...; núcleos
físicos distintos). Cada configuração: 5 repetições de 2 s (mediana). Latência ping-pong
(1P/1C): 200.000 amostras por repetição, p50/p99 em ciclos TSC (~3,393 GHz).

Código: `bench/queue_bench.c`; execução: `bench/run_queue_bench.sh`.
Dados brutos: `../../results/queues/queue_bench_raw.csv`.

## 2. Throughput (Mops/s, mediana)

| Fila | P/C | Mops/s |
| --- | --- | ---: |
| spsc | 1/1 | 150,53 |
| mpmc | 1/1 | 57,86 |
| mutex | 1/1 | 29,99 |
| mutex | 4/4 | 14,15 |
| mpmc | 4/4 | 11,77 |

## 3. Latência ping-pong 1P/1C (ciclos TSC, mediana)

| Fila | p50 | p99 |
| --- | ---: | ---: |
| spsc | 442 | 578 |
| mutex | 1.530 | 3.808 |

## 4. Observações

- SPSC lock-free é ~5× mais rápido que mutex (1P/1C) e tem p50 3,5× menor e p99 6,6× menor.
- MPMC com CAS é ~2× mais rápido que mutex em 1P/1C, mas **perde** para o mutex em 4P/4C
  (11,77 vs 14,15 Mops/s): sob alta contenção, o bouncing das linhas de head/tail e as
  falhas de CAS custam mais que a serialização por mutex.
- Não adotar lock-free automaticamente: a evidência favorece SPSC/sharding (uma fila por
  par produtor-consumidor) em vez de uma fila MPMC compartilhada.

## 5. Limitações

- Sem PMU; TSC como proxy de ciclos.
- Virtualização e host compartilhado; valores relativos, não absolutos.
- Filas de benchmark não incluem gestão de memória de pacotes nem parsing RTP.

## 6. Conclusão

Para o dataplane do SBC, a evidência apoia filas SPSC por worker/par de fluxos (ou sharding
que reduza a topologia efetiva a 1P/1C por fila) em vez de MPMC compartilhado. Classificação
do experimento: PROMISING.
