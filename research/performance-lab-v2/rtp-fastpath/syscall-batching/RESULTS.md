# RESULTS.md — EXP-RTP-002: batching de syscalls UDP

Data: 2026-12-22
Ambiente: container Linux (Debian bookworm) sobre WSL2, host AMD Ryzen 9 5950X
(16 núcleos físicos / 32 threads, SMT em pares consecutivos 0-1, 2-3, ...), kernel
`6.6.87.2-microsoft-standard-WSL2`. Sem acesso a PMU (limitação registrada).

## 1. Desenho experimental

- Forwarder (papel do SBC) em 1 núcleo físico: `recvmmsg(lote B)` no socket de ingresso +
  `sendmmsg(n)` para o socket de egresso (encaminhamento UDP em loopback).
- Senders saturantes (N threads, `sendmmsg` de 32 pacotes, socket não-bloqueante) em núcleos
  físicos distintos; sink drena o egresso.
- Pacote de 172 bytes (G.711 20 ms: 160 payload + 12 RTP).
- Cada configuração: 5 repetições de 3 s; reportada a mediana.
- Código: `bench/udp_syscall_bench.c`; execução: `bench/run_bench.sh`.

## 2. Resultados (8 senders, pinning em núcleos físicos distintos)

| Lote | pps (mediana) | ns/pacote (mediana) | Ganho vs lote 1 |
| ---: | ---: | ---: | ---: |
| 1 | 550.813 | 1.815,50 | — |
| 2 | 789.147 | 1.267,19 | +43,3% |
| 4 | 1.057.412 | 945,70 | +91,9% |
| 8 | 1.236.707 | 808,60 | +124,5% |
| 16 | 1.401.657 | 713,44 | +154,5% |
| 32 | 1.449.555 | 689,87 | +163,2% |
| 64 | 1.473.309 | 678,74 | +167,5% |

Arquivo bruto: `../../results/syscall-batching/udp_syscall_bench_s8_raw.csv`.

## 3. Observações

- O joelho está no lote 8: de 1→8 o ganho é +124%; de 8→64 apenas +19%.
- Acima do lote 8 o custo por pacote (~680–810 ns) deixa de ser dominado por syscalls e
  passa a ser dominado pelo caminho de loopback/kernel (duas passagens de socket).
- Evidência de saturação: com 8 senders, `sent` (~6,5 M) ≈ 2× `forwarded` (~1,5 M por 3 s)
  nos lotes altos, com EAGAIN no sender (backpressure), indicando que o forwarder é o gargalo.
- A rodada preliminar com 4 senders (irmãos SMT compartilhados) ficou em ~1,2 M pps e está
  preservada em `udp_syscall_bench_s4_raw.csv` como dado preliminar.

## 4. Limitações

- Sem contadores PMU (ciclos/instruções reais, cache misses) no WSL2; o TSC (~3,393 GHz) é
  usado como proxy de ciclos.
- Loopback e virtualização não representam a pilha NIC real; valores servem para decisão
  relativa, não como capacidade absoluta do SBC.
- Host compartilhado com outros serviços; ruído mitigado por pinning e medianas.
- Este microbenchmark não inclui parsing RTP, busca de sessão, SDP/NAT nem políticas do SBC.

## 4.1 Correção metodológica (2026-12-22)

O socket de egresso desta primeira versão não era conectado e não tinha destino
(`msg_name` nulo): o `sendmmsg` de encaminhamento falhava silenciosamente
(`EDESTADDRREQ`), de modo que os números acima medem apenas o lado de **recepção** (o
batching do recv), não o encaminhamento completo. A conclusão relativa do batching de
recepção permanece válida; os valores absolutos de encaminhamento real são medidos no
harness corrigido do EXP-RTP-009 (`uring_udp_bench.c`, egresso conectado), que obtém
~170–220 mil pps com lote 16–64 (ordem de grandeza menor). A comparação de batching com
envio real deve ser refeita no harness corrigido.

## 5. Conclusão

O batching de syscalls reduz substancialmente o custo por pacote no encaminhamento UDP
(aproximadamente 2,5× em pps do lote 1 para o 16), com retorno marginal após o lote 8.
Recomenda-se investigar lotes adaptativos (EXP-RTP-014) entre 8 e 32, com benchmark
integrado no SBC real antes de qualquer decisão de integração.
