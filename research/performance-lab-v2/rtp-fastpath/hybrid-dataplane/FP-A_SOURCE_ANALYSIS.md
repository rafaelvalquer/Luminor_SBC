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

### 4.1 Investigação do mutex do kernel (2026-12-23): dono ainda não identificado

Fatos levantados no fonte mr12.5.1.31:
- Com `--poller-per-thread`, `rtpe_get_poller()` distribui as chamadas em round-robin
  por poller (`include/main.h`), ou seja, as duas pernas de uma chamada ficam no mesmo
  thread e cada fd tem um único thread leitor. Nesse modo não há compartilhamento de
  epoll nem de leitor por socket - e ainda assim o CPU não caiu (A3-config NEUTRAL).
- Logo, os 19,25% em `__mutex_lock_slowpath` provavelmente NÃO são o lock do poller
  (userspace) nem a disputa de leitura do mesmo socket; candidatos restantes:
  sk_lock no par recv/send do mesmo socket (envio para a perna oposta), locks de epoll
  internos, ou o subsistema de timers/futex.
- Resolver exige `perf record -g` com call graph no Ryzen e inspeção dos chamadores de
  `__mutex_lock` (kernel), algo bloqueado até o Docker do host voltar.

Decisão: nenhuma cirurgia de A3-arquitetura (sockets por worker) antes de identificar o
dono do mutex; implementar SO_REUSEPORT sem essa evidência seria especulativo.

## 5. Próximo candidato mínimo recomendado

A1 foi descartada (já existe upstream). A2 (reduzir churn do lock do poller) permanece a
única otimização de baixo risco com evidência de contenção (19,25% em slowpath), porém o
ganho esperado é limitado ao overhead de sincronização; A2b (revalidação) é a variante de
baixo risco da correção do A2 e atende o critério estatístico na Hostinger c2000
(ver §3.6); na bancada Ryzen dedicada (ver §3.7) o critério não se reproduziu.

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
- A2b (revalidação atômica) foi a única candidata de baixo risco com sinal no c2000
  (critério atendido na VPS compartilhada, ver §3.6), mas não se reproduziu na
  bancada Ryzen dedicada (ver §3.7); a adoção permanece pendente.
- Estado: otimização incremental do RTPengine; A2b permanece como única candidata de
baixo risco, aguardando bancada Ryzen; registrar e direcionar o esforço para integração
da arquitetura Fast Path quando houver build do SBC.
