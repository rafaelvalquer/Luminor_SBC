# FP-A_SOURCE_ANALYSIS.md — Análise do event loop do RTPengine mr12.5.1.31

Data: 2026-12-23
Fonte: clone da tag `mr12.5.1.31` (mesma versão do runtime do SBC).

## 1. Estrutura observada (`lib/poller.c`, `lib/auxlib.c`)

- Cada poller usa `epoll_create1` + `epoll_wait(p->fd, evs, poller_size, timeout)`.
- `poller-size` (máx. de eventos por iteração) tem padrão **128** — não é lote pequeno.
- Por evento, o loop:
  1. `mutex_lock(&p->lock)`;
  2. para cada evento: `obj_hold`, `mutex_unlock`, callback (`stream_fd_readable` →
     `recvmsg` de **um** pacote), `obj_put`, `mutex_lock` de novo.
- Threads de poller = `num_threads` (padrão = núcleos disponíveis; 4 no SBC).
- `thread_sleep_time` controla o timeout do `epoll_wait`.

## 2. Evidência de profiling (SBC real)

- `do_epoll_wait` ≈ 44% do processo de mídia.
- `__x64_sys_sendmsg` → `udp_sendmsg` ≈ 24%.
- `__mutex_lock_slowpath` ≈ **19,25%** → contenção real do lock do poller
  (não apenas lock/unlock não contendido).
- 1 `recvmsg` por evento (ver `stream_fd_readable`).

## 3. Hipóteses de otimização (FP-A)

| Hipotese | Mecanismo | Risco |
| --- | --- | --- |
| A1: drenar vários pacotes por evento (`recvmmsg`) | reduz epoll_wait/callback por pacote | médio (ordem/integridade, timers) |
| A2: reduzir churn do lock do poller | evita 2 lock/unlock por evento e a contenção | médio-alto (correção de concorrência) |
| A3: separar sockets de media por worker com afinidade | menos migração, melhor cache | alto (arquitetura) |
| A4: ajustar `thread_sleep_time`/scheduling | menos latência de wakeup | baixo |

## 4. Dados já obtidos que orientam

- Batching por socket só ajuda quando o socket acumula fila (EXP-RTP-016: 1,00 pkt/evento
  a 50 pps/socket; +1,9% apenas saturado). A1 tem ganho esperado modesto em Bridge.
- Filas SPSC e pools por worker (EXP-RTP-004/007) sustentam A3 como a direção de maior
  ganho estrutural, porém é a mais invasiva.
- SMT emparelhado sem ganho (EXP-RTP-008): manter workers em núcleos físicos.
- io_uring no poller: rejeitado no SBC real (EXP-RTP-009).

## 5. Próximo candidato mínimo recomendado

A2 + A1 em um patch pequeno e reversível: no `poller_poll`, manter o lock apenas para
localizar/segurar o item e, no callback de media, drenar com `recvmmsg` limitado
(MSG_WAITFORONE) respeitando o orçamento de latência. Medir com o mesmo A/B (binário
patcheado vs atual) no SBC real, 3 repetições, verificando perda/SSRC/sequência.

Critério de aceitação: redução ≥ 5% no CPU do RTPengine sem aumento de perda/jitter;
caso contrário, REJECTED.
