# EXP-EPOLL-001 · Bloco 1

10 rodadas em ordem randomizada. Todos os casos aplicaram a topologia conferida no processo e foram elegíveis na triagem. Cada delta tem um único par neste checkpoint.

| Cenário | Threads/epolls | CPU RTPengine (% núcleo) | Delta | p99 RTP (ms) | p99 SIP (ms) | RSS pico SBC (MiB) | SHA-256 do resultado |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| h | 4/4 | 169.831 | -31.88% | 7.697 | 10.775 | 199.39 | 26368c07c874c19ba379e5a6a73474e754f805e21d61383dd2b8b60361f2b875 |
| d | 2/1 | 151.915 | -39.06% | 2.910 | 39.153 | 196.39 | 49d454c947eecb03dd6ebfb58bfee2aae827daff785aa61582ca91a7ee7ed42a |
| c | 4/1 | 219.474 | -11.97% | 10.620 | 11.135 | 200.64 | f08209ad31622045197f21092bcc17f50df7feed4e443964161f3a5721b1255a |
| i | 2/2 | 151.746 | -39.13% | 9.987 | 5.346 | 199.89 | 621228cea5c182f11b1ccf8fe3362a22dae433df1b2b1f2ebe49fdc6a9b76300 |
| b | 8/1 | 255.424 | +2.45% | 2.540 | 12.030 | 209.39 | e98fe6fe670ff57f12951e92a4f3c8c423046f4ed3a1a09c52aea14c157004a5 |
| control | 32/1 | 249.305 | +0.00% | 2.713 | 14.822 | 262.14 | fc1948a12e5086422aa19655b53aa760ceec3cc686a53c607516306759b64006 |
| a | 16/1 | 225.525 | -9.54% | 2.069 | 14.352 | 228.39 | cb5e7467137bafc593c54c090718da5cd23220a1a42a22fb98870a9f4f799ece |
| f | 16/16 | 214.458 | -13.98% | 0.804 | 8.835 | 225.14 | 0330ecae3426eac0235a676c580aa150f9c803a8d30f6ccb9de604e01ca1b712 |
| e | 32/32 | 222.440 | -10.78% | 3.584 | 10.917 | 260.64 | d336c0f6342f482cf687f929896867dc930ac12583d54ff7459c51af7e33ee87 |
| g | 8/8 | 215.729 | -13.47% | 1.121 | 10.586 | 211.14 | 9e2444b4002c3ad257b9014648bc03b9b0dd2e366a0b7c6986347eec8e5411fe |

D (2/1) apresentou a combinação inicial de menor CPU e p99 RTP abaixo de 5 ms. I (2/2) teve CPU semelhante e p99 RTP de 9,987 ms na amostra. Atribuição de contenção, capacidade e confirmação dependem dos blocos 2 e 3 e dos gates seguintes.

Os resultados brutos estão no diretório expoll-codex-matrix do worktree original da execução. As estimativas de RTP abrangem amostras. Os hashes acima foram conferidos com os manifestos.
