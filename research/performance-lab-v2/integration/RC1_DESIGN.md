# RC1_DESIGN.md — Luminor Media Fast Path RC.1 (proposta de consolidação)

Status: proposta (EXP-RTP-015). Nenhuma integração definitiva sem aprovação manual.
Branch de consolidação prevista: `research/perf-consolidation`.

## 1. Arquitetura proposta (somente componentes com evidência)

```
RTP ingress
  └─ shard por Call-ID (EXP-RTP-006: WINNER - nunca shardar por 5-tuple de pacote)
       └─ fila SPSC por worker (EXP-RTP-007: SPSC ~5x mutex; MPMC CAS perde em 4P/4C)
            └─ pool de buffers por worker (EXP-RTP-004: 2,1x malloc; compartilhado nao escala)
                 └─ tabela de sessoes hot/cold (EXP-RTP-005: -37% ns/pacote em 64K sessoes)
                      └─ batching adaptativo com orcamento de latencia (EXP-RTP-014)
                           └─ recepcao via epoll/recvmmsg (io_uring REJEITADO no SBC real:
                              +6,5% CPU, p99 7x, perda; revalidar so em bare metal)
```

## 2. Evidências por componente

| Componente | Experimento | Classificação | Evidência |
| --- | --- | --- | --- |
| Shard por Call-ID | EXP-RTP-006 | WINNER | 0% de separação de pernas vs 50-93,7% no naive; chi² abaixo do crítico |
| Fila SPSC por par | EXP-RTP-007 | PROMISING | 150,53 vs 29,99 Mops/s (mutex); p99 578 vs 3.808 ciclos |
| Pool por worker | EXP-RTP-004 | PROMISING | 3,62 vs 7,76 ns/op; 0,92 vs 58,95-68,45 (4 threads) |
| Sessões hot/cold | EXP-RTP-005 | PROMISING | 4,47 vs 7,14 ns/pacote (64K); 13,19 vs 16,51 (1M) |
| Batching adaptativo | EXP-RTP-014 | PROMISING | Lote médio 16 a 50k pps vs 32 saturado |
| io_uring | EXP-RTP-009 | PROMISING | 205.161 vs 168.888 pps (K=16) |

Componentes descartados/adiados: LTO/PGO (NEUTRAL), SMT emparelhado (NEUTRAL),
eliminação de cópias como prioridade (NEUTRAL - baixo ganho), XDP/AF_XDP/DPDK (BLOCKED).

## 2.1 Atualização 2026-12-22 (upstream e MultiSocket)

- **io_uring já existe no RTPengine upstream** (mr12.5.1.31: `uring_poller_loop`,
  `--io-uring-buffers`); o runtime do SBC foi compilado sem liburing. FP-E = habilitar e
  medir, não inventar. Não reivindicar como inovação.
- **Kernel forwarding já existe upstream** (`kernel-module/xt_RTPENGINE.c`); bloqueado por
  headers/ambiente e por exigir autorização para carregar módulo.
- **MultiSocket (EXP-RTP-016):** em milhares de sockets a 50 pps, `recvmmsg` por socket não
  traz ganho (1,00 pacote/evento); o custo é o despacho de eventos. Priorizar event loop por
  worker (epoll único ou io_uring multishot) sobre batching por socket. Pitfall: `recvmmsg`
  sem `MSG_WAITFORONE` espera o lote encher em socket bloqueante.

## 3. Riscos de integração

- Interações entre sharding e renegociação/NAT: validar re-INVITE, alteração de endereço,
  DTMF, RTCP e encerramento.
- Orçamento de latência do batching: medir p99 do atraso real (pendente de NIC real).
- io_uring: indisponível com seccomp padrão; manter caminho epoll/recvmmsg como fallback.
- Pools: preservar limites de memória e backpressure.
- Não somar ganhos individuais: medir cada otimização isolada e combinada.

## 4. Critério de saída do RC.1

- Microbenchmark + teste funcional + benchmark de 60 s e 5 min.
- Três repetições de 30 min.
- Estabilidade prolongada (24 h quando a infraestrutura permitir).
- Validação em Ryzen e Hostinger.
- Qualidade de áudio preservada (comparação de payload e vetores de referência).
- Aprovação manual antes de qualquer integração ao produto.
