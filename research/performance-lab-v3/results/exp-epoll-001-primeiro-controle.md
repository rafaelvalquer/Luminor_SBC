# EXP-EPOLL-001 · Primeiro controle da matriz corrigida

Checkpoint parcial. As seis rodadas abaixo são do primeiro bloco randomizado e passaram na triagem. Há um par por configuração que já encontrou seu controle. Os deltas são observações, sem intervalo de confiança.

| Cenário | CPU RTPengine (% de um núcleo) | SIP p99 (ms) | RSS SBC (MiB) | Del. RTP p99 (ms) | SHA-256 result.json |
| --- | ---: | ---: | ---: | ---: | --- |
| h | 169.831 | 10.775 | 199.39 | 7.697 | 26368c07c874c19ba379e5a6a73474e754f805e21d61383dd2b8b60361f2b875 |
| d | 151.915 | 39.153 | 196.39 | 2.910 | 49d454c947eecb03dd6ebfb58bfee2aae827daff785aa61582ca91a7ee7ed42a |
| c | 219.474 | 11.135 | 200.64 | 10.620 | f08209ad31622045197f21092bcc17f50df7feed4e443964161f3a5721b1255a |
| i | 151.746 | 5.346 | 199.89 | 9.987 | 621228cea5c182f11b1ccf8fe3362a22dae433df1b2b1f2ebe49fdc6a9b76300 |
| b | 255.424 | 12.030 | 209.39 | 2.540 | e98fe6fe670ff57f12951e92a4f3c8c423046f4ed3a1a09c52aea14c157004a5 |
| control | 249.305 | 14.822 | 262.14 | 2.713 | fc1948a12e5086422aa19655b53aa760ceec3cc686a53c607516306759b64006 |

O controle verificou 32 pollers de mídia e um epoll de mídia. D e I verificaram dois pollers, com um e dois epolls, respectivamente. As estimativas de perda RTP cobrem amostras curtas. A comparação confirmatória continua pendente.
