# EXP-EPOLL-001 · Dimensionamento de pollers

## Protocolo

Hipótese: limitar a disputa pelo epoll compartilhado ou distribuir os sockets de mídia entre epolls reduz a CPU sustentada do RTPengine. Comparar 32/1, 16/1, 8/1, 4/1, 2/1, 32/32, 16/16, 8/8, 4/4 e 2/2 (threads/epolls de mídia). O controle é 32/1.

Bridge PCMA bidirecional, 1.000 chamadas, 10 CAPS, 60 s de janela sustentada, 5 s de estabilização, rampa nominal de 100 s e drenagem separada. Os blocos completos 1–3 usam ordem randomizada com semente 25001. Cada cenário é pareado com o controle no mesmo bloco. As CPUs do SBC são 16,18,20,22 e do gerador 24,26,28,30, com CPU 14 para apoio e captura. As CPUs selecionadas correspondem a cores distintos na topologia do guest.

A primária é system.cpu.rtpengine_process_core_avg_pct, percentual de um núcleo, espelhada em metrics_row.rtpengine_core_avg_pct. O sampler usa a janela sustentada. system_full inclui o período desde o início do sampler até a limpeza, com rampa e drenagem. Registrar os hashes, argv efetivo, threads poller, afinidades e epolls cuja lista de descritores cresceu mais de 32 entre partida e carga.

Excluir pares com FAIL/DEGRADED, falta de dados, topologia divergente, hashes diferentes, menos de 95% de cobertura da CPU sustentada, vários RTPengines, concorrência média ou mínima abaixo de 99% do alvo, sucesso SIP abaixo de 99,9%, setup p99 acima de 200 ms, sessões residuais, erro do relay, steal acima de 5%, CPU SIPp de pelo menos 90% da alocação ou CPU de pelo menos 95% de um núcleo por processo SIPp ou CPU lógica do gerador. A amostra RTP deve indicar 0/0 perda interna estimada, sem descarte pelo coletor, com PCMA nas quatro direções e pelo menos 99% dos pares adjacentes com delta de 160 ticks (20 ms a 8 kHz) em cada uma.

Preservar todas as rodadas e emitir IC bilateral de 95% de Student sobre os deltas pareados por configuração. Os nove intervalos orientam a triagem. Confirmar finalistas em três novos blocos ABBA, seis repetições por braço, com pelo menos 5% de menor CPU média sustentada e IC abaixo de zero. Jitter, perda por sessão, corrupção, disponibilidade de áudio nas duas pernas, SIP p99 e drenagem são gates independentes. Coletar contadores de ciclos, IPC, cache, contexto e migração em rodada instrumentada separada conforme disponibilidade. A carga a c1000 mede eficiência. Capacidade exige nova escada de chamadas sustentadas.
