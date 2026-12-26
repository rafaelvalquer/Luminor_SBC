# P7 · Triagem Bridge c500

O canário c64 confirmou io_uring ativo no mesmo RTPengine do controle. A série c500 encerrou com seis rodadas e dois SIGABRT. Ambas registraram a mesma asserção em __uring_sendmsg, sqe != NULL (uring.c:74). Isso mostra indisponibilidade de SQE no ponto de envio. A dinâmica da fila ainda exige análise.

| Rodada | Resultado bruto | Observação |
| --- | --- | --- |
| 1-1 epoll | ENVIRONMENT_LIMITED | Steal de 6,652% |
| 1-2 io_uring | PASS | Topologia validada |
| 1-3 io_uring | FAIL | SIGABRT, 654/1.152 chamadas concluídas |
| 1-4 epoll | PASS | Drain completo |
| 2-1 epoll | PASS no executor | Reprovado no gate RTP do analisador |
| 2-2 io_uring | INVALID_CONFIGURATION | SIGABRT antes da confirmação sustentada |

**REJECTED para c500 io_uring com quatro workers em duas vCPUs e buffer 512**, por estabilidade. Comparação quantitativa INCONCLUSIVE com 0/3 blocos ABBA elegíveis. O runner agora interrompe futuras séries ao primeiro encerramento do RTPengine durante a carga.

Os hashes dos seis resultados e dos dois logs foram conferidos contra os manifestos. Artefatos em .work/hostinger-uring-abba-20261225-221718, brutos em /tmp/luminor-codex-uring.ySgpSQ. O crash precoce motivou o ajuste P0.5 de a69ecfad. O executor atual prioriza FAIL quando há encerramento comprovado de uma engine e conserva a topologia incompleta na evidência.

## Limite da evidência sobre a fila

No código 12.5.1.31, cada thread inicializa seu próprio rtpe_uring com io_uring_buffers. A função __uring_sendmsg tenta obter uma SQE e aborta quando a biblioteca devolve NULL. O loop chama io_uring_submit_and_get_events e percorre completions. O retorno da submissão não é conservado nesse caminho. Callbacks de completions podem emitir novos envios antes da próxima iteração de submissão. Esses caminhos são consistentes com pressão local no ring, mas os ensaios não coletaram profundidade, idade das entradas ou retorno de submissão. O número de buffers da configuração, isoladamente, não distingue as causas.

A próxima versão experimental deve registrar por thread a disponibilidade de SQEs antes dos envios, o máximo de entradas pendentes, retornos de submissão e completions consumidas por iteração. Preserve a ordem das operações, o ownership dos objetos e a contabilização de qualquer envio degradado. Qualifique primeiro com volume baixo e laboratório isolado antes de uma nova comparação com epoll. A configuração que abortou permanece fora da matriz de qualificação.
