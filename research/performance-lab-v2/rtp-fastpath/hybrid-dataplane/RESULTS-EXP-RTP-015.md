# RESULTS-EXP-RTP-015.md — Protótipo do núcleo do Luminor Media Fast Path

Data: 2026-12-22
Ambiente: container Linux (Debian bookworm) sobre WSL2, Ryzen 9 5950X; 3 repetições de 2 s.

## 1. Desenho

Protótipo em C (`src/fastpath.c`) integrando os componentes com evidência:

- **FastPath**: shard por Call-ID → fila SPSC por par produtor/worker → pool por worker →
  tabela hot/cold → lote adaptativo AIMD (1..32).
- **Ingênuo**: fila única com mutex → tabela AoS global → pool global com mutex → lote fixo 16.

Carga sintética: 2 produtores emitem pacotes (80% de um conjunto quente de 1.024 Call-IDs,
20% uniformes); workers processam sessão (lookup, seq/ts, estatísticas a cada 64).

## 2. Correção (subcomando `test`)

Todos os testes passaram: wrap-around do ring, duas pernas da mesma chamada no mesmo worker,
integridade do pool (esgota e restaura), consistência hot/cold (estatísticas a cada 64) e
limites do lote adaptativo.

Bugs reais encontrados e corrigidos durante o desenvolvimento:
1. Decremento do lote adaptativo podia chegar a 0 (violando o piso 1).
2. Esgotamento do pool quando `POOL_CAP < SESS_CAP` (segfault); invariante fixada em
   `POOL_CAP = SESS_CAP` (1 entrada cold por slot ocupado).

## 3. Throughput (pps, mediana de 3 repetições)

| Workers | Ingênuo | FastPath | Ganho |
| ---: | ---: | ---: | ---: |
| 1 | 7.663.617 | 21.479.366 | **2,8×** |
| 2 | 8.552.144 | 45.184.652 | **5,3×** |
| 4 | 9.163.836 | 72.390.896 | **7,9×** |

- Escalabilidade (4 workers / 1 worker): ingênuo 1,20×; FastPath 3,37×.
- Lote médio adaptativo: 33 (1 worker, no teto), 24,4 (2), 13,9 (4) — o AIMD responde à
  concorrência por worker.
- O ingênuo não escala porque a fila e o pool compartilhados com mutex serializam os
  workers; o FastPath elimina o compartilhamento (shard + SPSC + pool local).

Dados: `../../results/hybrid-dataplane/fastpath_bench_raw.csv`.

## 4. Limitações

- Carga sintética (tabela de sessões + pool + estatísticas), não é RTP real nem o SBC.
- Sem PMU; host compartilhado; 3 repetições.
- O modelo do pool no ingênuo contende o mutex a cada 64 pacotes (escolha de modelagem).
- Ganho combinado não é soma dos ganhos individuais; esta medição é conjunta no mesmo
  protótipo.

## 5. Controle negativo: UDP real com I/O de sockets

Mesmo pipeline, mas com pacotes UDP reais (dispatcher → filas → 4 workers → `sendmmsg`,
4 senders, 5 repetições de 3 s). Três variantes:

| Implementação | pps (mediana) | vs ingênuo |
| --- | ---: | ---: |
| Ingênuo (mutex + AoS + pool global) | 1.057.557 | — |
| FastPath, dispatcher `recvmmsg` | **1.124.371** | **+6,3%** |
| FastPath, dispatcher io_uring | 1.069.251 | +1,1% |

Conclusões:
- Sob I/O de sockets reais, o ganho do pipeline Fast Path é modesto (+6,3%): o kernel domina
  (~83% do custo, conforme o profiling), mascarando as otimizações de fila/sessão/pool.
- io_uring como dispatcher **não** trouxe ganho neste desenho (recvmmsg foi melhor); não
  adotar io_uring apenas por ser moderno. O ganho de io_uring no EXP-RTP-009 ocorreu no
  desenho de recepção com K recvs pré-postados em um único thread, não neste papel.
- Para o RC.1: o maior retorno está em reduzir travessias de kernel no caminho de
  recepção/entrega (batching, desenho de event loop) e em cenários CPU-bound (transcoding),
  onde o layout de filas/sessões importa.

## 6. Conclusão

O protótipo integrado é reproduzível, testado e sustenta ganho conjunto de 2,8× a 7,9×
sobre uma implementação ingênua em carga sintética multicore. Em UDP real o ganho cai para
+6,3% (recvmmsg) e +1,1% (io_uring no dispatcher), pois o kernel domina o I/O.
Classificação: WINNER (protótipo), com validação no SBC real pendente.

Dados UDP real: `../../results/hybrid-dataplane/fastpath_udp_raw.csv`.
