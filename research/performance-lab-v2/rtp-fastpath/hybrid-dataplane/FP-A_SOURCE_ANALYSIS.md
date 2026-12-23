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
`num_poller_threads = num_threads` (4 no SBC) → **quatro threads de poller compartilham o
mesmo epoll e o mesmo `p->lock`**. Isso explica os 19,25% em `__mutex_lock_slowpath`.
Com `--poller-per-thread`, há um poller por thread (4 pollers, sem compartilhamento).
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
| Controle (sem patch) | 261,0% | 7,3 ms | 0,166 ms | 0 |
| A2 r1 | 238,0% | 19,8 ms | 0,554 ms | 0 |
| A2 r2 | 251,5% | 7,6 ms | 0,159 ms | 0 |

- Média A2 ≈ 244,8% vs ~261% do controle: ~6% menor em média (acima do critério de 5%),
  porém a r2 (251,5%) se sobrepõe à faixa do controle (251,7-283,4% em rodadas da
  baseline): **não significativo com n=2**.
- Sem perda RTP; jitter instável entre execuções.
- Classificação: INCONCLUSIVE (PROMISING). Próxima ação: 3-5 repetições pareadas
  A2/controle para intervalo de confiança antes de qualquer decisão.

## 4. Dados já obtidos que orientam

- Batching por socket só ajuda quando o socket acumula fila (EXP-RTP-016: 1,00 pkt/evento
  a 50 pps/socket; +1,9% apenas saturado). A1 tem ganho esperado modesto em Bridge.
- Filas SPSC e pools por worker (EXP-RTP-004/007) sustentam A3 como a direção de maior
  ganho estrutural, porém é a mais invasiva.
- SMT emparelhado sem ganho (EXP-RTP-008): manter workers em núcleos físicos.
- io_uring no poller: rejeitado no SBC real (EXP-RTP-009).

## 5. Próximo candidato mínimo recomendado

A1 foi descartada (já existe upstream). A2 (reduzir churn do lock do poller) permanece a
única otimização de baixo risco com evidência de contenção (19,25% em slowpath), porém o
ganho esperado é limitado ao overhead de sincronização.

Critério de aceitação: redução ≥ 5% no CPU do RTPengine sem aumento de perda/jitter;
caso contrário, REJECTED.

**Bloqueio ambiental**: benchmark integrado no SBC real requer container Docker com
acesso NET_ADMIN e binários patcheados. O motor Docker do host Windows ficou indisponível
(HTTP 500) durante as repetições pareadas. Próximo passo: com o Docker restaurado,
executar 3-5 repetições pareadas A2/controle (script pronto em
`research/performance-lab-v2/tools/fp-a2_paired_runs.ps1`) antes de decidir WINNER vs
REJECTED.

## 6. Conclusão da fase de otimização do RTPengine

- O caminho por pacote é dominado pelo kernel (recv/send UDP); o engine já drena eventos
  e não há batching de envio possível no desenho de socket por fluxo.
- Ganhos estruturais exigiriam A3 (sockets por worker/afinidade) ou kernel forwarding -
  ambos bloqueados neste ambiente (A3 requer cirurgia profunda; kernel forwarding requer
  módulo/headers/autorização).
- Candidatos de configuração já medidos: `num-threads` (neutro em CPU; 2 piora jitter) e
  io_uring (REJECTED no SBC real).
- Estado: otimização incremental do RTPengine sem candidato de baixo risco restante;
  registrar e direcionar o esforço para integração da arquitetura Fast Path quando houver
  build do SBC.
