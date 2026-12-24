# NEXT_ACTION.md — Próximos passos imediatos

## Estado

Fase FP-A (otimização do event loop do RTPengine mr12.5.1.31):
- A1 (drenar lote por evento): descartada, já existe upstream.
- A3-config (`--poller-per-thread`): NEUTRAL (266,7% vs 261,0%; não reduz CPU).
- A2 (patch do churn de lock no `poller_poll`): INCONCLUSIVE (PROMISING) —
  r1 238,0%, r2 251,5% vs controles 261,0/255,4% (~5% menor em média, sobreposição de
  faixa) **e com risco de correção na revisão estática** (dupla entrega de eventos no
  mesmo lote pode causar duplo `call_destroy`).
- A2b (revalidação `pdata[fd] == it`): INCONCLUSIVE na Hostinger após 12 pares
  (11 válidos): delta médio −3,87%, IC95 [−10,3%, +2,6%], 7/11 a favor; sem crash e sem
  perda sistemática. A VPS compartilhada (steal até 40%) tem ruído maior que o efeito.
  Na c2000 (4 pares, todos válidos) o critério foi atendido: delta médio −7,59%,
  IC95 [−11,31%, −3,87%], 4/4 a favor; sem crash e sem perda RTP. Porém n=4 e VPS
  compartilhada, a decisão de adoção permanece pendente da bancada Ryzen (Docker do
  host pendente de reboot do Windows). Na rodada local na Ryzen (Docker, n=3) o
  critério **não** se reproduziu (delta médio −0,41%, IC95 [−2,62%, +1,79%],
  cruzando zero) e houve 1 perda reversa estimada no par 1 do A2b; a adoção
  permanece INCONCLUSIVE.

EXP-RTP-002 (batching de syscalls) concluído no microbenchmark: PROMISING
(pps mediano 550.813 no lote 1 → 1.401.657 no lote 16 → 1.473.309 no lote 64; joelho no
lote 8). Ver `rtp-fastpath/syscall-batching/RESULTS.md`.

## Ordem imediata

1. **FP-A2: repetições pareadas** (bloqueado no momento por Docker 500 no host).
   Script pronto: `tools/fp-a2_paired_runs.ps1`. Decidir WINNER (≥5% com IC) ou REJECTED.
2. EXP-RTP-014 (batching adaptativo): prototipar algoritmo determinístico de baixo custo
   que ajuste o lote entre 8 e 32 respeitando orçamento de latência; comparar com lotes
   fixos no microbenchmark.
3. EXP-RTP-007 (filas): microbenchmark SPSC/MPSC/lock-free vs mutex em ring buffers,
   medindo throughput e latência sob contenção.
4. EXP-RTP-005 (cache-aware): microbenchmark AoS vs SoA e hot/cold separation em estruturas
   de sessão sintéticas, medindo ns/pacote.
5. EXP-RTP-009 (io_uring): variante do microbenchmark de recepção com multishot/provided
   buffers, comparando com recvmmsg.
6. EXP-RTP-001 (kernel forwarding): BLOQUEADO até existir ambiente com RTPengine real
   (Hostinger sem binários no PATH; Ryzen sem distro Linux nativa).
7. Benchmark integrado do SBC real: bloqueado até haver ambiente completo (binários,
   codecs e banco) e janela exclusiva de benchmark.

## Dependências

- Nenhuma alteração em branches protegidas.
- Cada resultado deve ser registrado em `results/` e no registro do experimento antes do
  commit e do push.

