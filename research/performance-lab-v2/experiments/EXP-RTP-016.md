# EXP-RTP-016 — Luminor MultiSocket RTP Benchmark

ID: EXP-RTP-016
Título: MultiSocket RTP Benchmark (milhares de sockets independentes, baixa taxa por socket)
Hipótese: em milhares de sockets com baixa frequência de pacotes, o batching por socket
(recvmmsg) não traz ganho; o custo dominante é o despacho de eventos (epoll_wait) por
pacote; o batching só ajuda quando o socket acumula fila (regime saturado).
Fundamentação científica: `recvmmsg`/`sendmmsg` operam sobre um mesmo descritor; com 1
pacote por evento não há o que agrupar. Em G.711 20 ms cada socket recebe 50 pps.
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (4 workers em núcleos físicos 2,4,6,8; 2 senders em 20,22)
Configuração: 100 a 10.000 sockets; estratégias epoll1 (recv por evento) e epollmmsg
(recvmmsg por evento); 5 s por configuração; regime realista (50 pps/socket) e saturado
(1.000 sockets a 500 pps)
Afinidade: workers e senders pinados em núcleos físicos distintos
Versão do kernel: 6.6.87.2-microsoft-standard-WSL2
Versão do SBC: baseline 55daf2c (benchmark isolado de I/O, sem RTP parsing)
Metodologia: cada socket UDP próprio com sessão em tabela hot; medir pps processado,
despertares de epoll, eventos por despertar e pacotes por evento.
Resultados: (2026-12-22, CSV em `results/multisocket/multisocket_bench_raw.csv`)
- Regime realista 50 pps/socket: pps igual entre estratégias em todos os tamanhos
  (ex.: 5.000 sockets: 249.996 vs 249.891 pps); pacotes por evento = 1,00 em ambas;
  eventos por despertar ~1,2; 10.000 sockets: 426.228 vs 404.931 pps (limitado pelo
  gerador, 500k alvo).
- Regime saturado (1.000 sockets a 500 pps): epoll1 458.584 pps vs epollmmsg 467.151 pps
  (+1,9%), com pacotes por evento 1,92 no mmsg (o batching finalmente atua) e metade dos
  eventos.
- Pitfall descoberto e corrigido: `recvmmsg` em socket bloqueante espera o lote encher
  sem `MSG_WAITFORONE` (a 50 pps, 320 ms por evento) - correção obrigatória em qualquer
  uso no SBC.
Ganho de CPU: nenhum no regime realista; +1,9% de pps no saturado com mmsg.
Ganho de capacidade: PENDENTE (o teto de 10k sockets foi limitado pelo gerador).
Impacto na latência: não medido diretamente; o atraso do recvmmsg sem MSG_WAITFORONE é
um risco de jitter já eliminado.
Impacto na qualidade: sem perda observada no processamento (contadores internos).
Regressões: Nenhuma.
Classificação: NEUTRAL (com conclusão arquitetural forte)
Próxima ação: redesenhar o event loop por worker (epoll único por worker com muitos
sockets ou io_uring multishot) em vez de batching por socket; medir com gerador externo
para passar de 10k sockets.

## Local do experimento

- Diretório: `rtp-fastpath/multisocket`
