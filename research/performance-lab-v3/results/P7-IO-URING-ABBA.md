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

Os hashes dos seis resultados e dos dois logs foram conferidos contra os manifestos. Artefatos em .work/hostinger-uring-abba-20261225-221718, brutos em /tmp/luminor-codex-uring.ySgpSQ. O crash precoce expôs um ajuste ainda necessário em P0.5: priorizar FAIL por processo encerrado, com a prova de topologia registrada como incompleta.
