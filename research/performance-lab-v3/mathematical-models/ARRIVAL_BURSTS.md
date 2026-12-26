# P9.1 · Concentração temporal de chegada

A prova Bridge c128 corrigida do cenário H tem PCAP com SHA-256 verificável. O analisador arrival_bursts.py conservou 25.183 pacotes de ingresso nas duas direções em 1.966 bins completos de 1 ms. Média 12,809 pacotes/ms, p95 42, p99 62, pico 82 e 55,6% dos bins vazios.

A amostra mede concentração temporal naquele trecho sob loopback e SIPp. O teste causal deve comparar fases iniciais periódicas e aleatórias com a mesma taxa e volume e perfilar também o gerador. Os PCAPs RTP de parte da triagem c1000 excederam o teto de retenção do executor congelado.

## Amostras da confirmação de G

Os 12 arquivos RTP mantidos na série a69ecfad passaram na validação de tamanho, SHA-256 e descarte de captura. O par elegível teve ingestão média de 99,68 a 100,48 pacotes por ms, compatível com 1.000 chamadas bidirecionais a 20 ms. No controle, os três p99 de chegada foram 346, 365 e 355 pacotes por ms. Em G, foram 227, 211 e 206. O controle teve 27% a 30% de bins vazios nesse par. Em G, as três amostras ficaram abaixo de 0,1%. Antes dos gates excluírem o primeiro par, o controle manteve 100,09 a 100,58 pacotes por ms e G ficou entre 25,93 e 57,14 devido à falha de estabelecimento.

A distribuição observada no loopback muda junto com a carga do gerador, o ritmo de agendamento e a configuração do relay. O ensaio não isola qual desses fatores reduz os bursts. Fixe os braços de SBC e altere somente as fases iniciais numa próxima comparação causal. [Resultados por amostra](../results/p9-chegadas-abba-g.csv)
