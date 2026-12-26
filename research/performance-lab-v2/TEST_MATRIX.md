# TEST_MATRIX.md — Matriz de testes da Performance Lab 2.0

## 1. Escada de testes (Parte VII)

Primeiramente, manter 10 CAPS para isolar o custo de mídia.

### Hostinger (Bridge e Pass-through)

- 500, 1000, 1250, 1500, 1750, 2000, 2250, 2500, 3000, patamares superiores quando aprovados.

### Hostinger (Transcoding)

- 100, 250, 350, 500, 550, 600, 750, patamares superiores quando aprovados.

### Ryzen (Bridge e Pass-through)

- 500, 1000, 2000, 3000, 4000, 5000, 7500, 10000, patamares superiores quando aprovados.

### Ryzen (Transcoding)

- 100, 250, 500, 750, 1000, 1500, 2000, patamares superiores quando aprovados.

## 2. Testes adicionais de sinalização

Após identificar ganhos em RTP, executar com:

- 10 CAPS, 25 CAPS, 50 CAPS, 100 CAPS, 200 CAPS, patamares superiores quando aprovados.
- Comparar cenários de baixa e alta concorrência.

## 3. Validação de qualidade de áudio (restrição absoluta)

Para Bridge e Pass-through:

- Comparar payload RTP de entrada e saída.
- Verificar integridade, sequência e timestamps.
- Verificar ausência de perda, corrupção, áudio unilateral, reordenação indevida, duplicação e
  jitter adicional.
- Verificar continuidade da mídia.

Para transcoding:

- Vetores de referência, comparação de sinais decodificados, conformidade, ViSQOL ou
  equivalente; PESQ/POLQA somente com implementação e licença apropriadas.

## 4. Regressão funcional (Parte IV, seção 40)

Validar: estabelecimento SIP, encerramento, CANCEL, BYE, Re-INVITE, renegociação de SDP,
early media, NAT traversal, alteração de endereço RTP, DTMF, RTCP, fallback, retry,
múltiplos trunks, múltiplas interfaces, Bridge, Pass-through, Transcoding,
chamadas simultâneas com modos diferentes, encerramento abrupto, recuperação, limpeza de
sessões, CDR, observabilidade e políticas de segurança.

## 5. Critérios de aprovação por experimento

Um experimento só é classificado como WINNER quando:

1. Ganho reproduzível.
2. Qualidade de áudio preservada.
3. Funcionalidades preservadas.
4. Segurança preservada (anti open relay, validação de origem/destino no Fast Path).
5. Sem instabilidade.
6. Sem crescimento indevido de memória.
7. Sem race conditions.
8. Sem aumento excessivo de latência.
9. Implementação sustentável.
10. Evidência suficiente para reprodução.

Classificações: WINNER, PROMISING, NEUTRAL, REGRESSION, REJECTED, BLOCKED, INCONCLUSIVE.

## 6. Entradas FP-A (event loop do RTPengine)

| Teste | Método | Evidência | Classificação |
| --- | --- | --- | --- |
| A1: drenar lote por evento | Leitura do fonte mr12.5.1.31 (`stream_fd_readable`) | Já drena até EAGAIN upstream | DESCARTADA (já existe) |
| A3-config: `--poller-per-thread` | Bridge c1000 no SBC real, % de 1 núcleo | 266,7% vs 261,0%; jitter 11,3 vs 7,3 ms | NEUTRAL |
| A2: batch-hold no `poller_poll` | Bridge c1000 pareado, mesmo build com/sem patch | A2 238,0/251,5% vs controle 261,0/255,4% | INCONCLUSIVE (n=2) + risco de correção |
| A2b: revalidação `pdata[fd] == it` | Build e A/B pareado (Hostinger c1000/c2000; Ryzen local n=4) | c1000: INCONCLUSIVE (12 pares, 11 válidos); c2000: critério atendido (4 pares, delta médio −7,59%, IC95 [−11,31%, −3,87%]); Ryzen local: INCONCLUSIVE (n=4, IC95 [−1,73%, +1,70%]; perda reversa do par 1 confirmada como flaky no re-teste) | INCONCLUSIVE (c1000; Ryzen local) / critério atendido (c2000, n=4; decisão pendente) |
| Investigação do mutex: `perf record -g` (60 s na janela, rodada `bridge_c1000_w120_mutexcallers2` PASS, 743.626 amostras) + fonte kernel 6.6 `fs/eventpoll.c` | Cadeia `do_epoll_wait → mutex_lock → __mutex_lock_slowpath` 22,02% (irmão `queued_write_lock_slowpath` 14,49%) = **`ep->mtx`** do epoll em `ep_send_events`; 1 epoll único com 32 threads `poller` (default `num_cpu_cores(4)` = 32 no Ryzen) em 4 CPUs; contender (irmãos poller vs `epoll_ctl`) hipótese não medida (nenhum frame `epoll_ctl` no relatório) | IDENTIFICADO (dono); contendente PENDENTE |

Critério do A2/A2b: redução ≥ 5% no CPU do RTPengine sem perda/jitter adicional e sem
corrida introduzida (revisão: dupla entrega de eventos do mesmo lote deve ser descartada).


## Retomada da EXP-EPOLL-001

| Caso | Evidência | Estado |
| --- | --- | --- |
| Recuperação | Trinta manifestos e resumo sanitizado, flags inalcançáveis no código histórico | INCONCLUSIVE para comparação |
| Qualificação | Bridge c128, quatro pollers confirmados, quatro epolls de mídia, 330/330 chamadas e drenagem completa | PASS funcional |
| Matriz serial | Três blocos completos randomizados com CPU sustentada, topologia, hashes e critérios de exclusão | CONCLUÍDA (30 rodadas, 10 cenários, mínimo de 3 repetições) |
| Profiling comparativo | Call graph, epoll_ctl, IRQ/softirq e PMU conforme disponibilidade | Depende da seleção de finalistas |
