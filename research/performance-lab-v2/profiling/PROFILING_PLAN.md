# PROFILING_PLAN.md — Plano de profiling profundo

Base: `55daf2c190dffe94be1d90b7129c36ad043c922e`. Executar antes de qualquer otimização estrutural.
Ambiente previsto: Linux (VM Ryzen ou Hostinger) com permissões de `perf_event_paranoid` adequadas.

## 1. Métricas microarquiteturais (contadores PMU)

```bash
perf stat -e cycles,instructions,branches,branch-misses,cache-references,cache-misses,\
L1-dcache-load-misses,L1-dcache-loads,l2_rqsts.all_demand_miss,\
LLC-load-misses,LLC-loads,dTLB-load-misses,iTLB-load-misses,\
context-switches,cpu-migrations,page-faults -a -- sleep 60
```

- Se o contador não estiver disponível (ambiente virtualizado), registrar a limitação e
  usar métricas alternativas (tempo de CPU, IPC aproximado por ciclos/instruções do PMU
  disponível, contadores de software).
- Repetir para Bridge, Pass-through G.711, Pass-through G.729, Transcoding Standard e
  Transcoding Luminor em baixa, média e alta concorrência.

## 2. Flamegraphs por processo

```bash
perf record -F 999 -g --call-graph dwarf -p <PID> -- sleep 60
perf script | stackcollapse-perf.pl | flamegraph.pl > flamegraphs/<modo>-<carga>.svg
```

- Gerar para OpenSIPS, RTPengine e processos auxiliares (CDR, logs, métricas).
- Comparar perfis por modo e por nível de concorrência.

## 3. Scheduler, locks e migração

```bash
perf sched record -- sleep 60
perf sched latency
perf sched timehist
perf lock record -- sleep 60   # se o lock do kernel for suportado
perf lock report
perf c2c record -- sleep 60    # se PMU suportar (false sharing / HITM)
perf c2c report
```

## 4. Syscalls e cópias

```bash
strace -c -f -p <PID> -- sleep 30           # amostra controlada
strace -f -e trace=recvmsg,sendmsg,recvmmsg,sendmmsg,epoll_wait -c -p <PID> -- sleep 30
perf trace -p <PID> -- sleep 30             # alternativa mais leve que strace
```

- Objetivo: syscalls por pacote e por sessão (EXP-RTP-002).

## 5. bpftrace (quando disponível)

```bash
bpftrace -e 'tracepoint:syscalls:sys_enter_recvmsg,tracepoint:syscalls:sys_enter_sendmsg { @[probe] = count(); }'
bpftrace -e 'kprobe:softirq_entry { @softirq[arg0] = count(); }'
bpftrace -e 'tracepoint:sched:sched_switch { @runq[args->prev_state] = count(); }'
bpftrace -e 'software:runqlat:hist { @ = hist(arg0); }'
```

- Se bpftrace não estiver disponível, usar perf e trace-cmd; registrar a limitação.

## 6. trace-cmd / ftrace

```bash
trace-cmd record -e sched_switch -e irq -e softirq -- sleep 30
trace-cmd report
```

## 7. Valgrind/Cachegrind (microbenchmarks)

```bash
valgrind --tool=cachegrind --cachegrind-out-file=cachegrind.out ./microbench
cg_annotate cachegrind.out
```

- Aplicar a microbenchmarks isolados (não ao SBC inteiro) para mapear misses por linha de código.

## 8. Ferramentas AMD

- AMD uProf: registrar disponibilidade da plataforma; usar quando compatível.
- Contadores EPYC (Hostinger): verificar `perf list` para eventos disponíveis na VM.

## 9. Métricas do sistema

```bash
pidstat -u -w -t 1 60        # CPU, context switches por thread
mpstat -P ALL 1 60          # por CPU
sar -u -r -n DEV 1 60       # histórico de CPU, memória e rede
cat /proc/softirqs /proc/interrupts
```

## 10. Métricas derivadas

- Ciclos por pacote = ciclos / pacotes RTP processados.
- Instruções por pacote = instruções / pacotes.
- IPC = instruções / ciclos.
- Ciclos por sessão e por chamada estabelecida.
- Custo de sinalização vs. encaminhamento vs. transcoding vs. observabilidade.

## 11. Saída esperada

- `flamegraphs/`: SVG por modo e carga.
- `results/profiling/`: dados brutos de perf, bpftrace, strace, trace-cmd.
- `reports/PERFORMANCE_BASELINE_REPORT.md`: consolidação.
- `mathematical-models/`: ajuste do modelo `CPU_total = CPU_fixa + CPU_SIP + CPU_RTP +
  CPU_codec + CPU_kernel + CPU_outros`.

## 12. Limitações registradas

- WSL2 sem distro Linux no host Ryzen: perf/bpftrace/valgrind não executam nativamente;
  contadores PMU em virtualização podem ser limitados.
- Hostinger: registrar contadores disponíveis, steal e limitações de virtualização.
