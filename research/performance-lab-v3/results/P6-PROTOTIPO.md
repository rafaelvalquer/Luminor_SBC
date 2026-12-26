# P6.1 · Correção do protótipo Fast Path

O protótipo usa bits distintos de hash para distribuir workers e selecionar slots. O controle AoS protege atualizações concorrentes e tem a mesma capacidade lógica agregada dos shards. Colisões são contabilizadas, os lotes respeitam 32 e a média considera lotes processados. A janela começa após verificar prontidão e afinidade.

A drenagem usa fases dos produtores até o receptor. O experimento distingue tráfego na janela, drenagem, datagramas inválidos, envios parciais e datagramas não observados. O payload sintético é verificado nos dois extremos. A detecção de sequência RTP por chamada depende do ensaio integrado.

GCC Debian 14.2.0-19 compilou fastpath.c com -Wall -Wextra -Werror. O teste focal passou com ASan e UBSan e o teste integrado no binário experimental passou. ThreadSanitizer iniciou após compilar o executável de teste sem PIE e passou nas invariantes concorrentes. O executável padrão do TSan havia falhado com unexpected memory mapping no contêiner. Os testes foram de unidade, sem carga de benchmark, na CPU lógica 0 fora das CPUs dedicadas à matriz. A revisão independente conferiu ownership, filas, cancelamento de CQEs e ordem de encerramento.

Ganho de performance permanece INCONCLUSIVE. Rodadas anteriores usam código, contadores e capacidade de tabela diferentes. Novas comparações dependem de benchmark real, com validação de sequência, qualidade na carga e ordem balanceada.

A fixture determinística adicional verifica duas pernas, wrap de sequência 65535→0 e colisão de sessão no mesmo shard. Os controles negativos cobrem duplicação, reordenação, perda na cauda, ausência de uma perna e corrupção. GCC no Windows e ASan/UBSan em Linux passaram. Na repetição ampliada, ThreadSanitizer abortou antes do teste com unexpected memory mapping mesmo no executável sem PIE. O PASS anterior permanece associado à versão anterior do teste. A sequência ainda precisa ser confirmada no tráfego real.

O reteste da fixture ampliada passou na primeira tentativa no Debian WSL2 de recuperação, kernel 6.6.87.2 e GCC 14.2.0-19, com `vm.mmap_rnd_bits=32`. O binário sem PIE rodou isolado da carga, com `TSAN_OPTIONS=halt_on_error=1`, e confirmou as invariantes com código 0 e stderr vazio. Os 11 arquivos conferiram. Artefatos em `E:/Luminor-SBC-evidence/P6-fastpath-tsan.EMVAM9Dr` e SHA-256 do manifesto `94edc975690fdb4eeb4d572b069589118fba0c7e28a53021b7f95cffb48ff819`.

## Pré-flight UDP

O comando `fastpath udp 3` com a build GCC `-O2`, em loopback no mesmo Debian WSL2, confirmou afinidade, inicialização de io_uring e nove braços completos de três segundos. O executor aceitou os datagramas sintéticos observados e contabilizou tráfego ausente nos dois extremos. A oferta variou entre 3.280.256 e 3.852.000 datagramas por braço. O replay das capturas P5 ocorreu em paralelo.

| Variante | Braços | Ingressos não observados | Egressos não observados |
| --- | ---: | ---: | ---: |
| naive | 3 | 1.471.992 | 193.165 |
| fastpath-mmsg | 3 | 770.176 | 755.678 |
| fastpath-uring | 3 | 364.381 | 376.218 |

As contagens por etapa somam os três braços de cada variante. Houve zero datagramas inválidos observados. A oferta variável e os datagramas ausentes tornam a comparação de desempenho inconclusiva. Artefatos em `E:/Luminor-SBC-evidence/P6-fastpath-udp-preflight.b5GOUuI4` e SHA-256 do manifesto `71084473347c6526dc69bffedc91a565819ba06fbd425a95e124a28cc448d658`.

O próximo passo é usar oferta UDP finita, cadência idêntica e inventário completo por sessão, com precedência balanceada entre variantes. Estresse pós-correção e continuidade RTP em tráfego real por chamada e perna seguem pendentes.
