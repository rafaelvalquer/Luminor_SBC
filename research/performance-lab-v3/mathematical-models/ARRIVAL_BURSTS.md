# P9.1 · Concentração temporal de chegada

A prova Bridge c128 corrigida do cenário H tem PCAP com SHA-256 verificável. O analisador arrival_bursts.py conservou 25.183 pacotes de ingresso nas duas direções em 1.966 bins completos de 1 ms. Média 12,809 pacotes/ms, p95 42, p99 62, pico 82 e 55,6% dos bins vazios.

A amostra mede concentração temporal naquele trecho sob loopback e SIPp. O teste causal deve comparar fases iniciais periódicas e aleatórias com a mesma taxa e volume e perfilar também o gerador. Os PCAPs RTP de parte da triagem c1000 excederam o teto de retenção do executor congelado.
