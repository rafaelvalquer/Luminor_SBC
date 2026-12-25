# mutex-callers — Investigação do dono de `__mutex_lock_slowpath` (2026-12-25)

Objetivo: identificar quem disputa o mutex de kernel que responde por ~19-22% das
amostras do RTPengine (`__mutex_lock_slowpath`), registrado como "dono não
identificado" desde 2026-12-23 (ver `../PROFILING_RESULTS.md` §2 e
`FP-A_SOURCE_ANALYSIS.md` §4.1).

## Método

- **Rodada perfilada:** `benchmarks/capacity-cps10/results/profiling/bridge_c1000_w120_mutexcallers2`
  (Bridge, 1.000 chamadas, CAPS 10, janela 120 s, CPUs SBC 16,18,20,22;
  classificação **PASS**, 0 perda RTP nos dois sentidos; binário rtpengine
  `702e6f7f…` do volume `luminor-ngfix-assets` — mesmo binário da baseline de
  22/12 que mostrou os 19,25%).
- **Método "inside":** container único `sbcprof` = imagem derivada
  `luminor-sbc-prof:local` (candidate-20261129 + linux-perf 6.12.122) com
  `--network none --cap-add NET_ADMIN --cap-add SYS_ADMIN --cap-add SYSLOG`,
  mounts `${Lab}:/repo` + `luminor-ngfix-assets:/assets:ro`. O script
  `tools/profile_mutex_callers.sh` executa a rodada como wrapper, espera a
  rampa terminar (fds do rtpengine estáveis ≥ 10 s) **e** carga ativa
  (≥ 500 ticks/5 s), grava 60 s de `perf record -F 999 -g --call-graph dwarf,4096`
  no próprio namespace do SBC e gera os relatórios.
- **Timing do record:** início 01:04:59Z, fim 01:06:00Z — dentro da janela de
  medição (rampa concluída: `carga_ativa=1 fd_estavel=2 fds=4006`).
- **Resultado do record:** 743.626 amostras (3,1 GB), `record_dwarf_rc=0`,
  `benchmark_rc=0`; 5.148 amostras perdidas (0,7%) por I/O durante a gravação.

## Resultado — cadeia do mutex (percentuais = % das amostras do processo; 99,9% delas vêm dos 32 threads `poller`)

```
poller_loop 99,60%
  -> poller_poll (inlined) 98,73%
    -> epoll_wait (libc) 53,42%
      -> __x64_sys_epoll_wait 52,10%
        -> do_epoll_wait 51,42%
          -> mutex_lock 22,02%
             -> __mutex_lock_slowpath 21,84%   <- alvo da investigação
                -> __mutex_lock.constprop.0 21,74%
                   -> mutex_spin_on_owner 11,99%
                   -> osq_lock 8,49%
          -> _raw_write_lock_irq 14,61%
             -> queued_write_lock_slowpath 14,49%
          -> schedule_hrtimeout_range 10,11%   (sono do poller)
          -> mutex_unlock 1,34% (-> wake_up_q 1,11%: acorda quem disputava)
          -> ep_item_poll.isra.0 1,31% | ep_done_scan 0,70%  (trabalho real)
```

Interpretação: dentro do `epoll_wait` (51,4% das amostras), ~37 pontos percentuais
são **espera por locks internos do epoll** (22% no mutex + 14,9% no rwlock) contra
~2 pontos de trabalho efetivo de varredura de eventos. `mutex_spin_on_owner`
(11,99%) + `osq_lock` (8,49%) provam contenção real (espera ativa por outro CPU),
e `wake_up_q` sob `mutex_unlock` prova que havia thread esperando na liberação.

## Identificação do lock (fonte do kernel 6.6, `fs/eventpoll.c`)

- **Mutex = `ep->mtx`** (mutex da instância de epoll). Único caminho de
  `mutex_lock` a partir de `do_epoll_wait`: `ep_poll → ep_send_events →
  mutex_lock(&ep->mtx)` — `ep_poll` e `ep_send_events` são `static` e
  aparecem inlined (sem frame próprio na árvore), coerente com a aresta direta
  `do_epoll_wait → mutex_lock`. `ep_send_events` segura `ep->mtx` durante a
  transferência de eventos (varredura da ready list + `ep_item_poll` + cópia
  para userspace).
- **rwlock = `ep->lock`** (`ep_start_scan`/`ep_done_scan` fazem
  `write_lock_irq(&ep->lock)`); disputado com `ep_poll_callback()`, executado
  em IRQ/softirq na chegada de cada pacote RTP (~50 kHz nesta rodada).
- **Topologia da run:** sem `--poller-per-thread`, `num_media_pollers = 1`
  (`daemon/main.c` 1963-1965) e `num_threads = num_cpu_cores(4)` = **32 núcleos online
  no Ryzen** → **32 threads `poller` compartilham UM epoll**, todas pinadas em 4 CPUs
  (16,18,20,22). Confirmado nos dados: 32 tids distintos com comm `poller` no perf.data
  (40 tids amostrados no total; 742.678 de 743.626 amostras = 99,9% `poller`).
- **Quem disputa `ep->mtx` (HIPÓTESES — não medidas):**
  1. os próprios 32 threads poller em `ep_send_events` (espera cruzada — `wake_up_q`
     sob `mutex_unlock` prova que havia thread esperando na liberação);
  2. `epoll_ctl` de outras threads (`lib/poller.c`: `poller_add_item`,
     `poller_del_item_callback` e `poller_blocked` chamam `epoll_ctl(ADD/DEL/MOD)`
     de qualquer thread, sob `p->lock` de userspace).
  O relatório **não contém nenhum frame de `do_epoll_ctl`/`ep_insert`/`ep_remove`/
  `ep_modify`** (limite 0,2%) e os fds estavam estáveis (4006) durante o record —
  sem churn de ADD/DEL na janela —, o que pesa para a hipótese (1). Discriminante:
  repetir o perfil com `--poller-per-thread` e contar
  `syscalls:sys_enter_epoll_ctl` (próximo passo).

## Consequências para a fase FP-A

- A2/A2b atacam `p->lock` (mutex de userspace do poller, `lib/poller.c`) —
  **lock distinto** do `ep->mtx` medido aqui; o resultado do A/B do A2b não é
  invalidado, mas o A2b **não** endereça os ~22% do kernel.
- `--poller-per-thread` (A3-config, NEUTRAL em §3.2 da análise) criou **tensão** com a
  hipótese (1): se a disputa fosse quase toda entre os irmãos poller, isolar um epoll
  por thread deveria ter reduzido o CPU. Reavaliar com n≥3 (o NEUTRAL foi n=1, variância
  ~12%) ou verificar se a run A3 aplicou a flag — ver `FP-A_SOURCE_ANALYSIS.md` §4.1/§5.
- Candidato novo (hipótese, sem A/B): reduzir o churn de `epoll_ctl`
  (batch/rate-limit de `poller_blocked` e do registro de fds) — registre em
  `FP-A_SOURCE_ANALYSIS.md` §5 antes de qualquer implementação.

## Limitações

- **Escopo do record:** `perf record -p 30` cobriu o **grupo de threads** do rtpengine —
  40 tids amostrados (32 `poller` = 99,9% das amostras + 8 threads de baixa atividade:
  `media player`, `codec timer`, `kill calls`, `call stats`, `ICE slow`, `release socks`,
  `ICE`, `signals`). Os ~22% são, portanto, a disputa vista do lado de quem espera em
  `ep_send_events` (os frames de `epoll_ctl` dos demais threads ficam abaixo do limite
  de 0,2% do relatório).
- 1 rodada, host WSL2 compartilhado; valores indicativos, não capacidade.
- `perf.data` (3,1 GB, com dwarf) **não é versionado**; regenerável com
  `tools/profile_mutex_callers.sh`. Evidência derivada: `full-report.txt`
  (árvore completa) e `mutex-subtree.txt` (extrato focalizado).
- `mutex-callers.txt` (filtro `perf report -S __mutex_lock`) saiu vazio — quirk
  do perf com `--call-graph=caller` + `-S`; a cadeia está em `full-report.txt`.
- **Tentativa 1 (método anexado `--pid=container:`) falhou**: o `perf record`
  morreu ~2 s após iniciar (`perf.data` com "data size field 0"). Evidência
  preservada em `attempt1-attached/`. Testes isolados provaram que `dwarf` e
  `fp` funcionam neste ambiente; o problema é específico da topologia anexada.
  O método **inside** (usado na baseline de 22/12) é o comprovado.

## Arquivos

| Arquivo | Conteúdo |
| --- | --- |
| `exec.log` | linha temporal do wrapper (rampa, record, relatórios, rc) |
| `bench.log` | saída do harness da rodada perfilada |
| `full-report.txt` | `perf report --stdio --call-graph=caller --percent-limit 0.2` (evidência bruta) |
| `mutex-subtree.txt` | extrato das linhas 1-156 com a cadeia do mutex (leitura focalizada) |
| `mutex-callers.txt` | saída do filtro `-S __mutex_lock` (vazio; ver Limitações) |
| `attempt1-attached/` | saídas da tentativa 1 (método anexado), preservadas como evidência da falha |
