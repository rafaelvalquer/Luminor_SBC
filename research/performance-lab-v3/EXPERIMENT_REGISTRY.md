# Registro de experimentos 3.0

| ID | Estado | Evidência e inferência |
| --- | --- | --- |
| P0-ARGS | PASS funcional | Topologia e biblioteca verificadas no canário Hostinger e no [canário Ryzen 3.0](results/P0-CANARIO-RYZEN.md). |
| P0-REPLAY-FPA2B | INCONCLUSIVE | Três replays históricos reproduzidos e série estrita sem ganho demonstrado. |
| EXP-EPOLL-001 legado | INVALIDATED | 30 rodadas com argumentos ignorados. Referência publicada em d85cc9ad. |
| EXP-EPOLL-001 corrigido | INCONCLUSIVE para G | 30 rodadas de triagem com redução exploratória de 10,28%. A confirmação ABBA excluiu um par e o par elegível mostrou aumento de 17,358% de CPU. [Triagem](results/EXP-EPOLL-001-RYZEN.md) · [Confirmação](results/P1-EPOLL-ABBA-G.md). |
| EXP-EPOLL-001 F c1000 | NO_CONFIRMED_GAIN | 6/6 pares elegíveis e 3/3 blocos. Delta médio de −2,40% e IC95% [−33,51%, +28,71%] no WSL2. Todos os braços drenaram o NG. [Confirmação](results/EXP-EPOLL-001-RYZEN.md#resultado-dos-seis-pares) |
| P1.2 poller-size | Triagem c128 PASS exploratório, CPU INCONCLUSIVE | Limites 16/32/64/128/256 exercitados com 32 pollers. Houve dois lotes cheios no limite 16. Falta verificar efeito sob carga c1000. [Triagem](profiling/epoll-observer/README.md#triagem-dos-cinco-tamanhos-no-c128) |
| EXP-OPENSIPS-C350 | INCONCLUSIVE | Stall intermitente reproduzido. A triagem por origens e o replay associam concentração de buckets à falha. [Evidência](OPENSIPS_C350.md). |
| EXP-RTP-001 | PASS funcional | Guest Debian 13 encaminhou PCMA, PCMU e G.729 em kernel nas duas instâncias e preservou RTCP. Capacidade pendente. [Prova QEMU](results/P3-KERNEL-QEMU.md). |
| EXP-RTP-015 | PROMISING sintético | Corrigir invariantes e repetir comparação antes de reutilizar qualquer delta. |
| EXP-RTP-009 integrado | INVALIDATED | Reavaliar com descritores io_uring e mesmo binário em condição equivalente. |
| V3-P7-ABBA-c500 | REJECTED | Dois abortos da configuração testada. O canário io_uring c64 foi funcional. [Evidência](results/P7-IO-URING-ABBA.md). |
| V3-P5-PROCFS | PASS funcional | Quatro grupos completos no canário Linux, sensibilidade a resets testada offline. [Evidência](network/README.md). |
| P9.1 chega RTP | PROMISING | Concentração temporal observada em amostra curta; teste causal pendente. |
| V3-P4-Bridge | PASS funcional | 1×4, 2×2 e 4×1 comprovaram afinidade NG e mídia sobrevivente com o mesmo perfil de quatro diálogos. O c128 requer extensão de carga multi-instância. [Prova](results/P4-BRIDGE-DUAL.md). |
| V3-P8-RC2 c10 | PASS exploratório | Oito coortes, 80/80 chamadas e zero sessões residuais no Ryzen. [Prova](results/P8-RC2-ABI.md). |
| V3-P10-Bridge | INCONCLUSIVE para capacidade | c1000 passou exploratoriamente. c1250 teve falha de drenagem e repetição instrumentada aprovada. c1125 perdeu a primeira amostra RTP e excedeu o gate SIP. [Resultados](capacity/README.md). |
| ENGINE-CANDIDATE-001 | PASS funcional e ganho exploratório em P4 c100 | Sete canários dos cinco modos e controles P4. Bridge de referência c100/c250 PASS em 30 s. Em c100, dois pares P4 elegíveis registraram −27,03% e −35,89% de CPU por pacote em 2×2, com mais memória e maior SIP p99. [Candidata](candidate/README.md) |
| ENGINE-CANDIDATE-P4-c252 | Dois pares exploratórios elegíveis | Quatro braços de 604 chamadas a 10 CAPS. CPU por pacote de 2×2 caiu 37,11% e 3,18%, com maior RSS. [Medições](candidate/README.md#bridge-p4-em-c252) |
| ENGINE-CANDIDATE-P4-c500 | Dois pares exploratórios elegíveis | Quatro braços de 852 chamadas a 10 CAPS, 892.834 pares PCMA íntegros. CPU por pacote de 2×2 caiu 35,10% e 33,69%. [Medições](candidate/README.md#bridge-p4-em-c500) |
| ENGINE-CANDIDATE-P4-DOCKER-c500-w300 | FAIL de mídia no braço 2×2 | Cinco ingressos sem egresso no replay contínuo. O resultado não é elegível para validar qualidade ou capacidade. [Auditoria](candidate/README.md#bridge-docker-c500-em-cinco-minutos) |
| ENGINE-CANDIDATE-P4-DOCKER-c500-w300-i1 | FAIL de mídia no controle 1×4 | Um ingresso sem egresso no replay contínuo de 35.516.347 registros com gzip. Usar para diagnóstico da transição. [Auditoria](candidate/README.md#bridge-docker-c500-em-cinco-minutos) |
| ENGINE-CANDIDATE-P4-DOCKER-c500-w60-quiet160 | PROMISING no gate de encerramento | 11.520.002 registros aprovados, com 192 direções completas e intervalo mínimo de 145,203 ms até BYE. [Auditoria](candidate/README.md#bridge-docker-c50060-s-com-intervalo-pré-bye) |
| ENGINE-CANDIDATE-P4-DOCKER-c500-w300-quiet160 | PROMISING em um par exploratório | Dois braços aprovados. Ordem 2×2 → 1×4 com diferença de CPU por pacote de −29,23% e 34,27 MiB de RSS adicional no 2×2. Ordem inversa pendente. [Auditoria](candidate/README.md#bridge-docker-c500300-s-com-intervalo-pré-bye) |
| ENGINE-CANDIDATE-P4-DOCKER-c500-w300-quiet160-reverse | INCONCLUSIVE na primeira tentativa | Cabeçalhos aprovados no 1×4. Duas inversões de timestamp invalidaram o recorte, com payload coincidente e confirmação cruzada no gravador contínuo. [Auditoria](candidate/README.md#bridge-docker-c500300-s-com-intervalo-pré-bye) |
| ENGINE-CANDIDATE-STANDARD-DOCKER-c150-poller-size | PROMISING em um par exploratório | Poller 16 reduziu CPU por pacote em 6,89% no par direto. Ambos passaram com áudio e drenagem. [Resultados](candidate/README.md#standard-rc2-c150-no-docker-tamanho-de-poller) |
| ENGINE-CANDIDATE-LUMINOR-DOCKER-c150-poller128 | PASS exploratório | 502 chamadas, Optimized mapeada e áudio aprovado. CPU por pacote próxima à do Standard 128, com RTP p99 maior no Luminor. [Resultados](candidate/README.md#luminor-rc2-c150-no-docker-poller-128) |
| ENGINE-CANDIDATE-P4-DOCKER-PCMU-G729-c100-wire | PASS exploratório | 452 chamadas por codec, 903.220 registros PCMU e 902.866 G.729, zero ingressos sem par e zero resíduos. [Auditoria](candidate/README.md#pass-through-docker-c100-com-captura-contínua) |
| ENGINE-CANDIDATE-P4-c752, tentativa 1 | Medição inválida | QEMU concorrente em quatro amostras do braço 1×4. Repetir o par inteiro com bancada exclusiva. [Diretório](EXECUTION_STATE.json) |
| ENGINE-CANDIDATE-MIXED | PASS funcional | 80 chamadas em duas classes. Egresso RTP nas quatro pernas em 117 intervalos de 100 ms. [Prova](candidate/README.md#canário-misto-em-loopback) |
| ENGINE-CANDIDATE-P4-c752, repetição | Dois pares exploratórios elegíveis | 4.416 chamadas, 1.352.174 pares PCMA íntegros e redução de 6,81% e 11,10% de CPU por pacote em 2×2. [Prova](candidate/README.md#bridge-p4-em-c752) |
| ENGINE-CANDIDATE-P4-CODEC-c16 | PASS funcional | Três modos, 438 chamadas, 19.706 pares RTP auditados e zero sessões residuais. [Prova](candidate/README.md#p4-em-pass-through) |
| ENGINE-CANDIDATE-P4-c1000 | Dois pares elegíveis. Eficiência inconclusiva | 5.408 chamadas, 1.795.668 pares PCMA e deltas de +2,94% e −18,53% de CPU por pacote em 2×2. [Prova](candidate/README.md#bridge-p4-em-c1000) |
| ENGINE-CANDIDATE-P4-c1000-w60, tentativa 1 | Medição inválida | QEMU durante a drenagem do controle. A fila interrompeu o bloco. [Diretório](EXECUTION_STATE.json) |
| ENGINE-CANDIDATE-P4-c1000-w60, repetição | Dois pares elegíveis. Eficiência inconclusiva | 6.608 chamadas, 1.754.700 pares PCMA e deltas +4,16% e −7,69% em 2×2. Contadores internos conciliados nos quatro braços. [Prova](candidate/README.md#bridge-p4-em-c1000-com-60-s) |
| ENGINE-CANDIDATE-P4-CODEC-DELETE-COUNTERS | PASS interno | Contabilidade por diálogo em todos os DELETEs elegíveis PCMU/G.729 c100. [Prova](candidate/README.md#g729-p4-em-c100) |
| ENGINE-CANDIDATE-P4-DELETE-COUNTERS | PASS interno | Contadores por diálogo em todos os DELETEs Bridge c1000/30 s. [Prova](candidate/README.md#bridge-p4-em-c1000) |
| ENGINE-CANDIDATE-MIXED-RC2 | PASS funcional | Standard e Luminor com biblioteca efetiva distinta e a mesma fixture G.729. [Prova](candidate/README.md#canário-misto-em-loopback) |
| ENGINE-CANDIDATE-STANDARD-c150-POLLERS | Dois pares elegíveis. Eficiência inconclusiva | 2.008 chamadas e deltas +3,54% e −19,22% ao usar dois pollers. RTP p99 de ida caiu nas duas ordens. [Prova](candidate/README.md#pollers-em-standard-c150) |
| ENGINE-CANDIDATE-STANDARD-c150-POLLER-SIZE, tentativa 1 | Medição inválida | QEMU iniciou durante a janela do controle 128. O ensaio foi interrompido antes do braço 16. [Diretórios](EXECUTION_STATE.json) |
| ENGINE-CANDIDATE-DOCKER-STANDARD-c16 | PASS funcional | Ryzen Docker WSL2 isolado por contêiner. 158 chamadas, áudio amostral aprovado e zero sessões residuais. [Diretório](EXECUTION_STATE.json) |
| ENGINE-CANDIDATE-DOCKER-BRIDGE-c100 | PASS exploratório | Controle 1×4 com 452 chamadas a 10 CAPS e auditoria RTP amostral e de contadores internos. [Diretório](EXECUTION_STATE.json) |
| ENGINE-CANDIDATE-DOCKER-BRIDGE-c252-w60 | Dois pares exploratórios elegíveis | 3.616 chamadas, 446.231 pares PCMA e reduções de 31,13% e 24,45% no custo de CPU por pacote em 2×2. Uma tentativa inversa foi invalidada e preservada. [Diretório](EXECUTION_STATE.json) |
| ENGINE-CANDIDATE-DOCKER-BRIDGE-c500-w60 | 1 par exploratório elegível | 2.304 chamadas e 447.976 pares PCMA com ordem 2×2 → 1×4. O 2×2 custou 3,38% menos CPU por pacote. Controle anterior inválido foi preservado. [Diretório](EXECUTION_STATE.json) |
| ENGINE-CANDIDATE-DOCKER-BRIDGE-WIRE-c100 | PASS exploratório | Cobertura contínua validada por marcadores e 903.784 registros com zero descartes. Replay por diálogo sem perdas observadas. [Diretório](EXECUTION_STATE.json) |
| ENGINE-CANDIDATE-DOCKER-BRIDGE-WIRE-c252-w60 | PASS exploratório | 4.556.104 registros, cobertura contínua validada e zero perdas observadas ou descartes. [Diretório](EXECUTION_STATE.json) |
| ENGINE-CANDIDATE-P4-PCMU-c100 | Dois pares exploratórios elegíveis | 1.808 chamadas, 175.377 pares PCMU e reduções de 27,01% e 34,67% de CPU por pacote em 2×2. [Prova](candidate/README.md#pcmu-p4-em-c100) |
| ENGINE-CANDIDATE-P4-G729-c100 | Dois pares exploratórios elegíveis | 1.808 chamadas, 176.057 pares G.729 e reduções de 14,01% e 32,70% de CPU por pacote em 2×2. Uma tentativa inversa inválida. [Prova](candidate/README.md#g729-p4-em-c100) |
