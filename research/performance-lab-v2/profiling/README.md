# profiling/

Profiling profundo da baseline (Parte IV da missão).

Ferramentas previstas: Linux perf, flamegraph, bpftrace, ftrace, trace-cmd, pidstat, mpstat,
sar, strace (amostras controladas), AMD uProf, Valgrind/Cachegrind, contadores PMU
(perf sched, perf lock, perf c2c).

Observação: o ambiente atual (WSL2 sem distro Linux) não permite execução dessas ferramentas;
limitação registrada em `INTEGRITY_AUDIT.md`.
