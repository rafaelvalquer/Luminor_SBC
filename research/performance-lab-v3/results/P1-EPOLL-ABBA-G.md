# P1 · Confirmação ABBA de G no Ryzen

A triagem selecionou G com oito workers e oito epolls. O controle usa 32 workers e um epoll. A série confirmou a topologia em todas as rodadas, com Bridge c1000, 10 CAPS, quatro CPUs para SBC, quatro para SIPp, CPU 14 para captura e três amostras RTP por rodada. Executor a69ecfad. Dados brutos em benchmarks/capacity-cps10/results/profiling/v3-epoll-abba-g-20261225-233603.

| Rodada | Estabelecidas / tentadas | RTPengine em % de um núcleo | RSS SBC MiB | SIP p99 ms | RTP interno p99 ms | Gate pareado |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| block1-control | 1.652 / 1.652 | 141,506 | 263,14 | 15,173 | 5,304 / 4,772 / 6,776 | Excluída por p99 RTP |
| block1-g | 911 / 1.652 | 74,729 | 225,39 | 24,441 | 0,118 / 0,079 / 0,701 | FAIL carga e drenagem |
| block2-g | 1.652 / 1.652 | 230,797 | 210,89 | 9,248 | 4,232 / 2,556 / 0,776 | Elegível |
| block2-control | 1.652 / 1.652 | 196,661 | 265,39 | 24,502 | 4,786 / 3,740 / 4,162 | Elegível |

Na primeira rodada G, 908 diálogos terminaram e chegaram 741 respostas inesperadas 503. A média ativa caiu a 354,289. O OpenSIPS registrou espera por resposta NG a partir de 02:41:27 UTC e desativou o relay 127.0.0.1:2223 às 02:41:36 UTC, antes das três capturas RTP. O namespace acumulou 327.309 RcvbufErrors. Esse total não identifica o socket responsável. A amostra RTP com p99 de 0,118 ms teve 490 SSRCs de ingresso sem par e 3.298 pacotes pareados. A origem da falha permanece unresolved.

Os dois braços do segundo par sustentaram 1.000 chamadas sem sessões NG residuais. G consumiu 17,358% mais CPU nesse par. O jitter médio nas quatro pernas da primeira amostra ficou entre 5,218 e 5,916 ms em G e 3,425 e 4,111 ms no controle. Os dois primeiros ensaios excluem o bloco ABBA do cálculo. Resultado INCONCLUSIVE, 1/6 pares e 0/3 blocos elegíveis. A série foi encerrada após as quatro rodadas completas. O log da quinta registra o início antes da interrupção e fica fora da análise.

Os quatro SHA-256 conferiram em seus manifestos. Na ordem da tabela, prefixos 62786841f0bd, d142f66f6813, 11d050aaf63e e 24119e3ef3aa. A próxima sonda correlacionará cookies NG, filas, descartes por socket e tempo de início dos PIDs dentro do namespace local. A coleta terá finalidade diagnóstica.
