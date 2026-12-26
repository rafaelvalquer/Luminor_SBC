# P1 · Sonda do canal NG no Ryzen

O contêiner luminor-v3-ng-diag-20261225-235906 executou G em Bridge c128 e c1000, a 10 CAPS, com observação na CPU 14 e as mesmas quatro CPUs dedicadas a cada grupo de carga da confirmação. A sonda observa o loopback privado. Registra UDP para a porta NG 2223 no PCAP e amostra ss, identificação de processo, filas, skmem e contadores UDP da netns a cada intervalo de 250 ms mais o tempo de leitura. Pings e estatísticas do próprio executor também aparecem no PCAP.

| Alvo | Chamadas concluídas | PCAP NG | offer / answer / delete respondidos | p99 NG offer / answer / delete ms | Pico observado da fila NG | Descartes NG observados |
| ---: | ---: | ---: | --- | --- | ---: | ---: |
| 128 | 380/380 | 2.408 datagramas | 380 / 380 / 380 | 18,631 / 0,253 / 0,627 | 0 bytes | 0 |
| 1.000 | 1.652/1.652 | 10.468 datagramas | 1.652 / 1.652 / 1.652 | 2,986 / 0,488 / 0,891 | 896 bytes | 0 |

As duas capturas reportaram zero descartes e nenhum cookie de resposta sem requisição. O c1000 sustentou 1.000 chamadas, teve 11,473 ms de p99 SIP e 0,889 / 0,983 / 3,981 ms de p99 interno RTP nas três amostras. A CPU do RTPengine ficou em 211,507% de um núcleo com 207,14 MiB de RSS de pico do SBC. Nenhum diálogo ficou no NG após drenagem. O teste não repetiu o episódio de 503. Filas mais curtas que o intervalo de amostragem podem escapar da observação, e o efeito do observador sobre a CPU ainda exige controle.

Dados em .work/p1-ng-diag-20261225-235906, incluindo os manifestos de cinco arquivos por captura, todos conferidos. SHA-256 de ng.pcap c128 35e06f9480f5fa70e34b0edbf7f220095cb7af0d652ab6b08168f879a108ee77. SHA-256 de ng.pcap c1000 39b5e2bb7dcfe469c0b9971ad181a1882c850bde25d2a76d4cd03bf7105d2159. A hipótese de saturação ou atraso de socket NG no episódio anterior permanece por verificar.
