# FP-A_SOURCE_ANALYSIS.md — Análise do event loop do RTPengine mr12.5.1.31

Data: 2026-12-23
Fonte: clone da tag `mr12.5.1.31` (mesma versão do runtime do SBC).

## 1. Estrutura observada (`lib/poller.c`, `lib/auxlib.c`)

- Cada poller usa `epoll_create1` + `epoll_wait(p->fd, evs, poller_size, timeout)`.
- `poller-size` (máx. de eventos por iteração) tem padrão **128** — não é lote pequeno.
- Por evento, o loop:
  1. `mutex_lock(&p->lock)`;
  2. para cada evento: `obj_hold`, `mutex_unlock`, callback (`stream_fd_readable`),
     `obj_put`, `mutex_lock` de novo.
- Threads de poller = `num_threads` (padrão = núcleos disponíveis; 4 no SBC).
- `thread_sleep_time` controla o timeout do `epoll_wait`.

## 1.1 Correção da análise inicial (2026-12-23)

`stream_fd_readable` (`daemon/media_socket.c`) **já drena** o socket em loop até EAGAIN,
com contador `active_read_events`, limite `MAX_RECV_ITERS` e contabilidade de strikes.
Logo a hipótese A1 (drenar lote por evento) **já está implementada upstream** e não é um
candidato válido. O envio é 1 `sendmsg` por pacote, mas cada fluxo tem socket próprio
(~50 pps), então `sendmmsg` não agruparia pacotes do mesmo socket: a batching de envio
também não é viável no desenho atual.

## 2. Evidência de profiling (SBC real)

- `do_epoll_wait` ≈ 44% do processo de mídia.
- `__x64_sys_sendmsg` → `udp_sendmsg` ≈ 24%.
- `__mutex_lock_slowpath` ≈ **19,25%** → contenção real do lock do poller
  (não apenas lock/unlock não contendido).
- 1 `recvmsg` por evento (ver `stream_fd_readable`).

## 3. Hipóteses de otimização (FP-A)

### 3.1 Origem da contenção confirmada por código (FP-A3)

`daemon/main.c` (mr12.5.1.31): sem `--poller-per-thread`, `num_media_pollers = 1` e
`num_poller_threads = num_threads` → **todas as threads de poller compartilham o mesmo
epoll e o mesmo `p->lock`**. Isso explica a disputa sobre o epoll compartilhado; o lock
medido em `__mutex_lock_slowpath` é o `ep->mtx` do kernel (§4.1). O default de
`num_threads` é `num_cpu_cores(4)` = núcleos online (`lib/auxlib.c`): **32 no Ryzen**
(evidência: 32 tids `poller` no perf.data de 2026-12-25), 4 em VM de 4 vCPUs.
Com `--poller-per-thread`, há um poller por thread (pollers separados, sem compartilhamento).
`--poller-per-thread` é uma opção de linha de comando já existente (PRIORIDADE 1 do teste).
Observação: o io_uring força `poller_per_thread = true` automaticamente.

| Hipotese | Mecanismo | Risco |
| --- | --- | --- |
| A1: drenar vários pacotes por evento (`recvmmsg`) | reduz epoll_wait/callback por pacote | **descartada: já existe upstream** |
| A2: reduzir churn do lock do poller | evita 2 lock/unlock por evento e a contenção | médio-alto (correção de concorrência) |
| A3: `--poller-per-thread` / sockets por worker | elimina lock compartilhado, melhora cache | baixo (config) / alto (arquitetura) |
| A4: ajustar `thread_sleep_time`/scheduling | menos latência de wakeup | baixo |

### 3.2 Resultado A3 (`--poller-per-thread`, Bridge c1000): NEUTRAL

Medido 266,7% de um núcleo vs 261,0% no padrão (dentro da variância de ~12%), com jitter
11,3 ms vs 7,3 ms e p99 0,204 vs 0,166 ms. Eliminar o compartilhamento do poller não
reduziu CPU: a contenção de 19% em `__mutex_lock_slowpath` provavelmente não é o lock do
poller (pode ser o lock do socket no caminho de envio do kernel). Hipótese A3-config
rejeitada como ganho; permanece apenas como opção de isolamento futuro.

### 3.3 Resultado A2 (patch `fp-a-poller-batch.patch`, Bridge c1000): INCONCLUSIVE

Mesmo build (Debian 13, liburing), com e sem o patch:

| Execução | RTPengine (% de 1 núcleo) | Jitter | p99 fwd | Perda RTP |
| --- | ---: | ---: | ---: | --- |
| Controle r1 (sem patch) | 261,0% | 7,3 ms | 0,166 ms | 0 |
| Controle r2 (sem patch) | 255,4% | 14,8 ms máx/fluxo | 24,963 ms (SIP) | 0 |
| A2 r1 | 238,0% | 19,8 ms | 0,554 ms | 0 |
| A2 r2 | 251,5% | 7,6 ms | 0,159 ms | 0 |

- Controles: média 258,2% (261,0; 255,4). A2: média 244,8% (238,0; 251,5) → ~5,2% menor
  em média (no limite do critério de 5%), porém as faixas ainda se sobrepõem:
  **não significativo com n=2 por lado**.

### 3.4 Revisão estática do patch A2 (2026-12-23): RISCO DE CORREÇÃO

O laço original re-consulta `p->items->pdata[fd]` sob o lock após cada callback; se um
callback removeu outro item, o evento pendente daquele item é descartado. O patch A2 faz
todos os `obj_hold` de uma vez e depois invoca os callbacks sem revalidar. Isso muda a
semântica num caso concreto:

- `stream_fd_closed` (`daemon/media_socket.c:1321`) chama `call_destroy(c)` - derruba a
  chamada inteira, fechando **as duas pernas** e removendo os dois itens do poller.
- Se as duas pernas tiverem eventos no mesmo lote (`POLLHUP/POLLERR` simultâneos), o A2
  invoca `closed()` da segunda perna que o original descartaria → segundo
  `call_destroy` sobre a mesma chamada (dupla liberação / uso após liberação) e
  `close(fd)` duplicado.

O upstream master mantém o lock por evento e ainda valida uma geração por item
(`it->item.u.u64 != u64.u64`), ou seja: não há evidência upstream a favor do batch-hold.
O benchmark não travou nas 2 execuções, mas o caminho de erro (`closed`) raramente é
exercitado em teardown limpo - ausência de crash não é evidência de correção.

**Veredito: A2 tal como medido NÃO é adotável.** O ~5% de CPU continua válido como sinal do
custo do churn de lock, mas o patch exige revalidação. Variante proposta (A2b): guardar o
fd no hold e, antes de cada callback, revalidar `p->items->pdata[fd] == it` (carga atômica);
em caso de remoção anterior, `obj_put` e descarte. No caso comum não há lock extra.

A2b implementado em `patches/fp-a-poller-batch-revalidate.patch` (store atômico no
caminho de remoção + revalidação no laço de callbacks). Build e A/B concluídos na
Hostinger (c1000: INCONCLUSIVE; c2000: critério estatístico atendido; ver §3.6).
Cuidado conhecido: a leitura sem lock de `p->items` adiciona exposição apenas no
encerramento (mesma classe da corrida já existente do upstream, que não trava o
`poller_free`).

### 3.5 Resultado A2b na Hostinger (c1000): INCONCLUSIVE

A/B pareado no SBC real da Hostinger (EPYC 9355P, 4 vCPUs; SBC 0,1 / gerador 2,3;
Bridge c1000; CAPS 10; janela 60 s), controle e A2b compilados na mesma máquina
(mr12.5.1.31, mesmas dependências), hash do binário verificado antes de cada rodada:

| Estatística | Valor |
| --- | ---: |
| Pares válidos (concorrência ≥ 90%) | 11 de 12 |
| Delta médio de CPU do RTPengine | −3,87% |
| Mediana | −2,97% |
| IC95 (t, gl=10) | [−10,31%, +2,58%] |
| Pares a favor do A2b | 7 de 11 |

- Sem ganho significativo: o IC cruza zero e o teste de sinal não é significativo.
- Nos pares finais (steal ≈ 40%) o delta some (+2,8, +1,2, −6,7, +11,1): a VPS
  compartilhada tem ruído maior que o efeito procurado (rodadas com o mesmo binário
  variaram 107-141% de núcleo, ±10%).
- Não houve crash nem perda sistemática de RTP com o A2b (1 perda isolada em 2 rodadas,
  dentro do ruído de amostragem).
- Classificação: INCONCLUSIVE (PROMISING). A decisão final exige a bancada Ryzen
  (steal ≈ 0, CPUs dedicadas) quando o Docker do host voltar; a correção de
  concorrência do A2b permanece pré-requisito independentemente do número de CPU.
- Sem perda RTP; jitter instável entre execuções.
- Classificação: INCONCLUSIVE (PROMISING). Próxima ação: 3-5 repetições pareadas
  A2/controle para intervalo de confiança antes de qualquer decisão.

### 3.6 Resultado A2b na Hostinger (c2000): critério estatístico atendido (n=4)

A/B pareado no SBC real da Hostinger (EPYC 9355P, 4 vCPUs; SBC 0,1 / gerador 2,3;
Bridge c2000; CAPS 10; janela 60 s), 4 pares (ctrl-p1..p4 vs a2b-p1..p4), binários
control (sha256 prefixo `3fedb790…`) e A2b (`82f99f5f…`) hash-verificados antes de
cada rodada; runtime restaurado ao original (`702e6f7f…`) ao final. Concorrência
média ≥ 90% do alvo em todos os pares (1993-1999 de 2000).

| Par | ctrl core% | a2b core% | delta% | loss c/a | steal c/a | ativo c/a |
| --- | ---: | ---: | ---: | --- | --- | --- |
| 1 | 144,6 | 132,7 | −8,28 | 0/0 0/0 | 29,7/22,5 | 1999/2000 |
| 2 | 145,7 | 132,4 | −9,17 | 0/0 0/0 | 29,9/19,4 | 1999/1998 |
| 3 | 135,7 | 123,8 | −8,78 | 0/0 0/0 | 33,6/13,5 | 1993/2000 |
| 4 | 125,7 | 120,5 | −4,12 | 0/0 0/0 | 15,0/11,3 | 1999/2000 |

- delta médio = −7,59% (mediana −8,53%, sd 2,34, ep 1,17); IC95 ~ [−11,31%, −3,87%]
  (t gl=3); sinal: 4 de 4 pares favorecem A2b.
- O critério de aceitação (redução ≥ 5% e IC95 inteiro abaixo de 0) foi atendido.
- Sem crash, sem perda RTP (0/0 em todos os pares) e sem dupla entrega (A2b revalida
  `pdata[fd] == it` antes de cada callback).
- Ressalvas: n=4 (muito pequeno para decisão robusta), VPS compartilhada (steal ~15-34%)
  e o efeito não se reproduziu na bancada Ryzen dedicada (ver §3.7); a decisão de
  adoção permanece pendente da bancada Ryzen e exige repetição pareada com mais pares.

### 3.7 Resultado A2b na Ryzen local (Docker, c1000, n=4)

A/B pareado no laboratório local (Docker Desktop no host; imagem
`luminor-sbc-lab:candidate-20261129`), SBC real com afunção nas CPUs 16,18,20,22
(gerador 24,26,28,30), Bridge c1000 (CAPS 10; janela 60 s), 4 pares
(ctrl-p1..p4 vs a2b-p1..p4), binários hash-verificados (controle `3fedb790…`,
A2b `82f99f5f…`). O par 4 é o re-teste do par 1 (`fa?-c1000-p1r2`,
24/12/2026), executado para verificar se a perda reversa do par 1 era flaky.

| Par | ctrl core% | a2b core% | delta% | loss c/a | ativo c/a |
| --- | ---: | ---: | ---: | --- | --- |
| 1 | 159,6 | 158,0 | −1,05 | 0/0 0/1 | 1000/1000 |
| 2 | 162,8 | 163,7 | +0,60 | 0/0 0/0 | 1000/1000 |
| 3 | 170,8 | 169,5 | −0,79 | 0/0 0/0 | 1000/1000 |
| 4 (re-teste p1) | 145,8 | 147,5 | +1,19 | 0/0 0/0 | 1000/1000 |

- delta médio = −0,01% (mediana −0,10%, sd 1,08, ep 0,54); IC95 ~ [−1,73%, +1,70%]
  (t gl=3); sinal: 2 de 4 pares favorecem A2b.
- O critério de aceitação (redução ≥ 5% e IC95 inteiro abaixo de 0) **não** foi
  atendido: o IC cruza zero — INCONCLUSIVE, consistente com o n=3 anterior
  (delta −0,41%, IC95 [−2,62%, +1,79%]).
- Sem ganho reproduzível na bancada Ryzen dedicada: o efeito observado no c2000
  (Hostinger, VPS compartilhada) não se reproduz com steal ≈ 0.
- A perda reversa do par 1 (A2b FAIL 0/1) **não se reproduziu no re-teste**
  (par 4: PASS 0/0 nos dois lados) e é tratada como flaky, não como regressão
  sistemática do A2b.

## 4. Dados já obtidos que orientam

- Batching por socket só ajuda quando o socket acumula fila (EXP-RTP-016: 1,00 pkt/evento
  a 50 pps/socket; +1,9% apenas saturado). A1 tem ganho esperado modesto em Bridge.
- Filas SPSC e pools por worker (EXP-RTP-004/007) sustentam A3 como a direção de maior
  ganho estrutural, porém é a mais invasiva.
- SMT emparelhado sem ganho (EXP-RTP-008): manter workers em núcleos físicos.
- io_uring no poller: rejeitado no SBC real (EXP-RTP-009).

### 4.1 Investigação do mutex do kernel (2026-12-25): dono identificado — `ep->mtx`

**Método**: `perf record -F 999 -g --call-graph dwarf,4096` (60 s, dentro da janela de
medição) na rodada `bridge_c1000_w120_mutexcallers2` (Bridge c1000, PASS, binário
`702e6f7f…` — mesmo da baseline dos 19,25%), método inside (`sbcprof`,
`luminor-sbc-prof:local`, SYS_ADMIN+SYSLOG). 743.626 amostras (3,1 GB), 01:04:59–01:06:00Z,
`record_dwarf_rc=0`, `benchmark_rc=0`. Evidência: `results/profiling/mutex-callers/`.

**Cadeia medida** (% das amostras do processo; 99,9% das amostras — 742.678 de 743.626 —
são dos 32 threads `poller`; 40 tids amostrados no total):

```
poller_loop → poller_poll (inlined) → epoll_wait (libc) → __x64_sys_epoll_wait
  → do_epoll_wait (51,42%)
    → mutex_lock 22,02%
       → __mutex_lock_slowpath 21,84%        <- alvo da investigação
          → __mutex_lock.constprop.0 21,74%
             → mutex_spin_on_owner 11,99% + osq_lock 8,49%  (espera ativa cross-thread)
    → _raw_write_lock_irq 14,61% → queued_write_lock_slowpath 14,49%
    → schedule_hrtimeout_range 10,11% (sono do poller)
    → mutex_unlock 1,34% → wake_up_q 1,11% (acorda quem disputava o mutex)
    → ep_item_poll.isra.0 1,31% | ep_done_scan 0,70% (trabalho real sob o lock)
```

**Identificação do lock** (fonte do kernel 6.6, `fs/eventpoll.c`): o mutex é **`ep->mtx`**,
tomado por `ep_send_events()` no caminho `do_epoll_wait → ep_poll → ep_send_events`
(`ep_poll` e `ep_send_events` são `static` e aparecem inlined — aresta direta coerente na
árvore). O rwlock irmão é **`ep->lock`** (`ep_start_scan`/`ep_done_scan` fazem
`write_lock_irq`), disputado com `ep_poll_callback()`, executado em IRQ/softirq na chegada
de cada pacote RTP. Candidatos anteriores (sk_lock de socket, timers, futex) ficam
descartados: não há frame próprio e a aresta sai diretamente de `do_epoll_wait`.

**Topologia real (correção da §3.1)**: sem `--poller-per-thread`,
`num_media_pollers = 1` (`daemon/main.c` 1963-1965) e `num_threads = num_cpu_cores(4)`
(`lib/auxlib.c`: `sysconf(_SC_NPROCESSORS_ONLN)`, mínimo 4) — no Ryzen o default é **32**,
confirmado por **32 tids distintos com comm `poller` no perf.data** (não 4). As 32 threads
compartilham UM epoll e ficam pinadas em 4 CPUs (16,18,20,22) na rodada, o que amplifica
o spin (`mutex_spin_on_owner` 11,99%).

**Contender (HIPÓTESE — não medida diretamente)**:
1. Os próprios 32 threads poller disputando `ep->mtx` entre si em `ep_send_events`
   (espera cruzada; `wake_up_q` sob `mutex_unlock` prova espera cross-thread).
2. `epoll_ctl` de outras threads (`lib/poller.c`: `poller_add_item`,
   `poller_del_item_callback`, `poller_blocked` chamam `epoll_ctl` de qualquer thread sob
   `p->lock`; `poller_poll` faz `EPOLL_CTL_MOD`).

O relatório **não contém nenhum frame de `do_epoll_ctl`/`ep_insert`/`ep_remove`/`ep_modify`
(limite 0,2%)** — na janela estável (fds=4006, sem churn de ADD/DEL) o lado do `epoll_ctl`
é irrelevante nas amostras, o que pesa a favor da hipótese (1).

**Tensão aberta com §3.2 (A3-config NEUTRAL)**: se a disputa fosse quase toda entre os
irmãos poller no epoll compartilhado, `--poller-per-thread` deveria ter reduzido o CPU de
forma visível e não reduziu. Hipóteses: (a) ruído de ~12% com n=1 mascarou ganho parcial,
(b) o A3 não remove a disputa remanescente com `epoll_ctl`/IRQ, ou (c) a run A3 não
aplicou a flag como esperado. Discriminante: repetir o **perfil** com
`--poller-per-thread` (mesmo script, `LUMINOR_RTPENGINE_EXTRA_ARGS`) e verificar se os
22% + 14,6% persistem; e contar `syscalls:sys_enter_epoll_ctl`.

Decisão mantida: nenhuma cirurgia de A3-arquitetura (sockets por worker) antes de fechar
essa disputa; implementar SO_REUSEPORT sem essa evidência seria especulativo.

## 5. Próximo candidato mínimo recomendado

A1 foi descartada (já existe upstream). A2 (reduzir churn do lock do poller) e A2b
(revalidação `pdata[fd] == it`) atacam `p->lock` — o mutex de **userspace** do poller em
`lib/poller.c` —, que é um **lock distinto** do `ep->mtx` medido no kernel (§4.1): o A2b
não endereça os ~22% (`__mutex_lock_slowpath`) + 14,6% (`queued_write_lock_slowpath`) da
baseline. A2b atendeu o critério estatístico na Hostinger c2000 (ver §3.6), mas não se
reproduziu na bancada Ryzen (ver §3.7; n=4 INCONCLUSIVE, delta −0,01%, IC95
[−1,73%, +1,70%]) — a decisão de adoção permanece pendente.

**Novo candidato mínimo (2026-12-25)**: fechar a disputa do `ep->mtx` antes de qualquer
mudança de código:
1. Repetir o perfil com `--poller-per-thread` (mesmo script de profiling) e contar
   `syscalls:sys_enter_epoll_ctl` para discriminar entre os 32 irmãos poller (hipótese 1
   da §4.1) e o `epoll_ctl` de outras threads (hipótese 2).
2. Se a hipótese (1) se confirmar: `--poller-per-thread` ou `--num-threads` menor voltam a
   candidato de configuração (reavaliar o NEUTRAL do A3 com n≥3 à luz da §4.1).
3. Se a hipótese (2) se confirmar: candidato de código = reduzir o churn de `epoll_ctl`
   (batch/rate-limit em `poller_blocked` e no registro de fds) — exige revisão estática e
   A/B com o critério abaixo antes de adotar.

Critério de aceitação: redução ≥ 5% no CPU do RTPengine sem aumento de perda/jitter;
caso contrário, REJECTED.

**Bloqueio ambiental**: RESOLVIDO — o Docker do host foi restaurado; o A/B pareado do A2b
na Ryzen foi executado (n=4, INCONCLUSIVE, ver §3.7) e publicado em `research/perf-rtp-fastpath`
(commit `96824cc`). Ferramentas de profiling inside também comprovadas (ver §4.1).

## 6. Conclusão da fase de otimização do RTPengine

- O caminho por pacote é dominado pelo kernel (recv/send UDP); o engine já drena eventos
  e não há batching de envio possível no desenho de socket por fluxo.
- Ganhos estruturais exigiriam A3 (sockets por worker/afinidade) ou kernel forwarding -
  ambos bloqueados neste ambiente (A3 requer cirurgia profunda; kernel forwarding requer
  módulo/headers/autorização).
- Candidatos de configuração já medidos: `num-threads` (neutro em CPU; 2 piora jitter) e
  io_uring (REJECTED no SBC real).
- A2b (revalidação atômica) foi a única candidata de baixo risco com sinal no c2000
  (critério atendido na VPS compartilhada, ver §3.6), mas não se reproduziu na
  bancada Ryzen dedicada (ver §3.7); a adoção permanece pendente.
- Estado: otimização incremental do RTPengine; A2b permanece como única candidata de
baixo risco, aguardando bancada Ryzen; registrar e direcionar o esforço para integração
da arquitetura Fast Path quando houver build do SBC.
