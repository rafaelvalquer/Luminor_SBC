# Registro de experimentos 3.0

| ID | Estado | Evidência e inferência |
| --- | --- | --- |
| P0-ARGS | PASS funcional | Topologia e biblioteca verificadas em canário Hostinger. Qualificação Ryzen 3.0 na fila. |
| P0-REPLAY-FPA2B | INCONCLUSIVE | Três replays históricos reproduzidos e série estrita sem ganho demonstrado. |
| EXP-EPOLL-001 legado | INVALIDATED | 30 rodadas com argumentos ignorados. Referência publicada em d85cc9ad. |
| EXP-EPOLL-001 corrigido | PROMISING para G | 30 rodadas. Oito pollers e oito epolls com −10,28% e cauda abaixo de 5 ms. Seleção exploratória, confirmação pendente. [Triagem](results/EXP-EPOLL-001-RYZEN.md). |
| EXP-OPENSIPS-C350 | INCONCLUSIVE | Stall intermitente reproduzido. A triagem por origens e o replay associam concentração de buckets à falha. [Evidência](OPENSIPS_C350.md). |
| EXP-RTP-001 | PASS funcional | Guest Debian 13 encaminhou PCMA, PCMU e G.729 em kernel nas duas instâncias e preservou RTCP. Capacidade pendente. [Prova QEMU](results/P3-KERNEL-QEMU.md). |
| EXP-RTP-015 | PROMISING sintético | Corrigir invariantes e repetir comparação antes de reutilizar qualquer delta. |
| EXP-RTP-009 integrado | INVALIDATED | Reavaliar com descritores io_uring e mesmo binário em condição equivalente. |
| V3-P7-ABBA-c500 | REJECTED | Dois abortos da configuração testada. O canário io_uring c64 foi funcional. [Evidência](results/P7-IO-URING-ABBA.md). |
| V3-P5-PROCFS | PASS funcional | Quatro grupos completos no canário Linux, sensibilidade a resets testada offline. [Evidência](network/README.md). |
| P9.1 chega RTP | PROMISING | Concentração temporal observada em amostra curta; teste causal pendente. |
