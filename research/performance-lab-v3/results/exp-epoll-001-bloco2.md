# EXP-EPOLL-001 · Segundo bloco no Ryzen

As dez rodadas passaram pelos gates da triagem Bridge PCMA c1000, 10 CAPS, 60 s, com quatro CPUs do SBC. Os hashes de result.json conferiram com cada manifesto. O plano completo tem SHA-256 `b14d6bfdf8f70b7f0f0e80b518003447e8dfcae59723a5f699460fbe4dbb1100`.

| Topologia | CPU RTPengine (% de um núcleo) | p99 SIP (ms) | p99 RTP interno amostral (ms) | RSS pico SBC (MiB) | SHA-256 result.json, prefixo |
| --- | ---: | ---: | ---: | ---: | --- |
| Controle | 234,203 | 10,694 | 1,018 | 263,14 | c5f89a617191 |
| A | 232,492 | 15,011 | 2,046 | 230,64 | 7da98a62e798 |
| B | 227,187 | 8,889 | 0,499 | 212,39 | 98e9b9655231 |
| C | 216,288 | 9,776 | 3,509 | 200,39 | c2c2a229210d |
| D | 135,068 | 17,142 | 1,236 | 195,89 | 719105869a30 |
| E | 216,185 | 9,884 | 0,958 | 259,89 | 3bc68ebaa147 |
| F | 219,644 | 9,608 | 2,660 | 228,14 | 2c7f9c4fbd04 |
| G | 210,932 | 11,135 | 1,264 | 211,89 | 5fda45412d83 |
| H | 202,593 | 7,893 | 0,532 | 199,89 | f58e3484010b |
| I | 138,136 | 3,354 | 1,068 | 194,89 | 3b27f36efb2a |

D usa dois pollers em um epoll. Nos dois blocos, a média dos deltas contra os respectivos controles foi −40,70%, IC95% exploratório de [−61,43%, −19,96%], sem ajuste por comparações múltiplas. I, com dois pollers em dois epolls, apresentou −40,08% [−52,06%, −28,09%]. O p99 RTP de I no primeiro bloco foi 9,987 ms. D ficou abaixo de 5 ms nas duas amostras. A matriz aguarda o terceiro bloco e a confirmação com captura mais abrangente e desenho ABBA.
