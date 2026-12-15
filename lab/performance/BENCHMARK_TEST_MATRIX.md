# Matriz do Performance Lab

| Caso | Escopo pretendido | Ryzen | Hostinger | Lightsail |
| --- | --- | --- | --- | --- |
| INV | CPU, sistema, virtualização, memória, disco, rede e ocupação | Parcial | Parcial | Parcial |
| CAL-PCMA | B2BUA, PCMA bidirecional, tons, drenagem NG e rede do host | Reserva ativa | Exercitado no misto | PASS funcional |
| CAL-ROTA | WireGuard, captura nos dois hosts, RTP PCMA e tons nos quatro sentidos | Reserva ativa | PASS legado a 2, 4 e 8 CAPS e pareado a 4 CAPS | PASS como gerador |
| CAL-ROTA-PAR-8 | Candidato pareado a 8 CAPS, com dois PCAPs | Reserva ativa | INVALID por déficit na entrada capturada | INVALID no ensaio com o par |
| CAL-MIX | Bridge e PCMA ↔ G.729, CDR e tons | Reserva ativa | PASS local, 40 chamadas | Pendente |
| SIP | SIP Only, bypass, UDP, TCP e TLS | Pendente | Pendente | Pendente |
| BRIDGE | Kernel, Userspace e AUTO com prova de caminho efetivo | Reserva ativa | PASS exploratório Userspace e AUTO em fallback sem módulo | PASS exploratório Kernel, Userspace e AUTO com encaminhamento kernel |
| HOLD-PCMA-25 | Patamar PCMA, SIP nas duas pernas, janela 60 s | Reserva ativa | PASS exploratório do SBC | PASS como gerador |
| HOLD-PCMA-50 | Patamar PCMA, SIP nas duas pernas, janela 60 s | Reserva ativa | INVALID para capacidade por perda RTP anterior à entrada capturada | INVALID na sessão como gerador devido à divergência entre capturas |
| HOLD-PCMA-10-REV | Topologia invertida, 30 s, áudio e drenagem | Reserva ativa | PASS como gerador | PASS exploratório do SBC |
| HOLD-PCMA-KERNEL-10 | Topologia invertida, 30 s, contadores kernel por porta e PCAPs | Reserva ativa | PASS como gerador na repetição. Primeira tentativa com lacunas no PCAP | PASS exploratório na repetição, 20 portas PCMA verificadas |
| HOLD-PCMA-300 | Patamar externo Bridge Userspace a 10 chamadas e 2 CAPS por 5 min | Reserva ativa | PASS exploratório sem lacunas RTP e com drenagem NG | PASS como gerador externo e com PCAP íntegro |
| HOLD-PCMA-1800 | Patamar externo Bridge Userspace a 10 chamadas e 2 CAPS por 30 min | Reserva ativa | PASS exploratório na primeira repetição de 30 min | PASS como gerador externo |
| STRESS-BRIDGE-PCMA | Qualificação isolada e rampa externa a partir de 50/10 | Reserva ativa | SBC a 50/10 com duas rodadas inválidas por rede. Gerador qualificado a 60/12 | Gerador qualificado a 60/12. SBC a 50/10 com duas rodadas inválidas por rede |
| ABBA-PCMA-10 | Mesmo candidato, 2 CAPS e quatro rodadas de 30 s | Reserva ativa | Gerador remoto | Primeira sequência invalidada na rodada Userspace inicial (25 lacunas no gerador). A segunda sequência passou nas quatro rodadas de 10 chamadas por 30 s. |
| HOLD-PCMA-AUTO-10 | Patamar PCMA de 30 s com decisão de partida, prova do caminho e PCAPs | Reserva ativa | PASS AUTO → Userspace, módulo ausente | PASS AUTO → Kernel, tabela 42 e 20 portas |
| PASS | G.711, G.729, Opus, G.722 se confirmado | Pendente | Pendente | Pendente |
| STD | PCMA/PCMU ↔ G.729, PCMA ↔ PCMU, G.711 ↔ Opus/G.722 | Pendente | Pendente | Pendente |
| Bridge diagnóstico local | PCMA Userspace, 60 s, 100/20, 200/40, 400/80 e 496/100 | Reserva ativa | PASS exploratório em loopback com quatro pernas e drenagem. [Dados](evidence/bridge-local.json) | Pendente |
| RC2 | ABBA, PCMA e PCMU ↔ G.729, uni/bidirecional, workers e fallback | Reserva ativa | PASS exploratório local bidirecional, três séries de quatro rodadas por codec a 10 chamadas e uma série por codec a 100 chamadas e 50 CAPS e duas adicionais a 200/100 e 400/200. Carga externa, direção única, escalas de workers e fallback pendentes | Pendente |
| EXTRA | Forced, Secure, RTP/SRTP, SRTP/SRTP, Intelligent Media, NAT, failover, renegociação | Pendente | Pendente | Pendente |
| CPU | Afinidade, escalas de CPU, threads e workers | Reserva ativa | Bridge local a 400/80 passou com 1 e 2 vCPUs do SBC. Escala dos demais modos e eficiência multicore pendentes. [Dados](evidence/bridge-affinity.json) | Pendente |
| RATE | CAPS, CPS, concorrência estável e recuperação | Pendente | Pendente | Pendente |
| MIX | Perfis A–F | Pendente | Pendente | Pendente |
| OBS | Perfis isolados e combinados a carga fixa | Pendente | Pendente | Pendente |
| LIMIT | Descoberta, refinamento, 3 repetições sustentadas e verificação da margem | Pendente | Pendente | Pendente |

As linhas de capacidade exigem a qualificação P2 e verificação da disponibilidade de cada modo no candidato. Um modo incompleto recebe `NÃO SUPORTADO` somente após inspeção do candidato. Em função da ocupação do Ryzen, a ordem de ensaio por máquina pode variar dentro da fase.
