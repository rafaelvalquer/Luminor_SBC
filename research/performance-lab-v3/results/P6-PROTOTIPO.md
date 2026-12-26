# P6.1 · Correção do protótipo Fast Path

O protótipo usa bits distintos de hash para distribuir workers e selecionar slots. O controle AoS protege atualizações concorrentes e tem a mesma capacidade lógica agregada dos shards. Colisões são contabilizadas, os lotes respeitam 32 e a média considera lotes processados. A janela começa após verificar prontidão e afinidade.

A drenagem usa fases dos produtores até o receptor. O experimento distingue tráfego na janela, drenagem, datagramas inválidos, envios parciais e datagramas não observados. O payload sintético é verificado nos dois extremos. A detecção de sequência RTP por chamada depende do ensaio integrado.

GCC Debian 14.2.0-19 compilou fastpath.c com -Wall -Wextra -Werror. O teste focal passou com ASan e UBSan e o teste integrado no binário experimental passou. ThreadSanitizer iniciou após compilar o executável de teste sem PIE e passou nas invariantes concorrentes. O executável padrão do TSan havia falhado com unexpected memory mapping no contêiner. Os testes foram de unidade, sem carga de benchmark, na CPU lógica 0 fora das CPUs dedicadas à matriz. A revisão independente conferiu ownership, filas, cancelamento de CQEs e ordem de encerramento.

Ganho de performance permanece INCONCLUSIVE. Rodadas anteriores usam código, contadores e capacidade de tabela diferentes. Novas comparações dependem de benchmark real, com validação de sequência, qualidade na carga e ordem balanceada.
