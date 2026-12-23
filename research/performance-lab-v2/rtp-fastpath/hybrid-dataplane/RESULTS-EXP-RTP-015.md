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

Mesmo pipeline, mas com pacotes UDP reais (dispatcher `recvmmsg(16)` → filas → 4 workers →
`sendmmsg`, 4 senders, 5 repetições de 3 s):

| Implementação | pps (mediana) |
| --- | ---: |
| Ingênuo | 1.076.064 |
| FastPath | 1.082.025 |

Ganho de +0,5% (dentro do ruído). Conclusão importante: quando o I/O de sockets reais domina
(83% do custo no kernel, conforme o profiling), as otimizações de fila/sessão/pool ficam
mascaradas. Para o RC.1 isso significa: o ganho real vem de reduzir travessias de kernel
(io_uring +21-22%, batching), enquanto o layout de filas/sessões importa quando o CPU de
userspace é o gargalo (ex.: transcoding).

## 6. Conclusão

O protótipo integrado é reproduzível, testado e sustenta ganho conjunto de 2,8× a 7,9×
sobre uma implementação ingênua em carga sintética multicore. Em UDP real o ganho
desaparece (+0,5%), pois o kernel domina o I/O. Classificação: WINNER (protótipo), com
validação no SBC real pendente.

Dados UDP real: `../../results/hybrid-dataplane/fastpath_udp_raw.csv`.
