# NEXT_ACTION.md — Próximos passos imediatos

## Estado

EXP-RTP-002 (batching de syscalls) concluído no microbenchmark: PROMISING
(pps mediano 550.813 no lote 1 → 1.401.657 no lote 16 → 1.473.309 no lote 64; joelho no
lote 8). Ver `rtp-fastpath/syscall-batching/RESULTS.md`.

## Ordem imediata

1. EXP-RTP-014 (batching adaptativo): prototipar algoritmo determinístico de baixo custo
   que ajuste o lote entre 8 e 32 respeitando orçamento de latência; comparar com lotes
   fixos no microbenchmark.
2. EXP-RTP-007 (filas): microbenchmark SPSC/MPSC/lock-free vs mutex em ring buffers,
   medindo throughput e latência sob contenção.
3. EXP-RTP-005 (cache-aware): microbenchmark AoS vs SoA e hot/cold separation em estruturas
   de sessão sintéticas, medindo ns/pacote.
4. EXP-RTP-009 (io_uring): variante do microbenchmark de recepção com multishot/provided
   buffers, comparando com recvmmsg.
5. EXP-RTP-001 (kernel forwarding): BLOQUEADO até existir ambiente com RTPengine real
   (Hostinger sem binários no PATH; Ryzen sem distro Linux nativa).
6. Benchmark integrado do SBC real: bloqueado até haver ambiente completo (binários,
   codecs e banco) e janela exclusiva de benchmark.

## Dependências

- Nenhuma alteração em branches protegidas.
- Cada resultado deve ser registrado em `results/` e no registro do experimento antes do
  commit e do push.
