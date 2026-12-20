# Comparação Standard e Luminor Optimized

Planeje três séries alternadas Standard → Optimized → Optimized → Standard para cada par de codecs, nas mesmas CPUs e afinidades. Use o mesmo binário de RTPengine, OpenSIPS, SDP, packetization, tom, janela, carga, rede, coleta e condições térmicas. Registre hash do artefato licenciado e as bibliotecas efetivamente carregadas. A seleção no console precisa ser corroborada por contadores de processamento, SDP, RTP e áudio em ambas as pernas. Identifique direção, worker e fallback.

Calcule ganho de capacidade como `(capacidade Optimized / capacidade Standard - 1) × 100`. Calcule economia de CPU como `(1 - CPU por chamada Optimized / CPU por chamada Standard) × 100`. Compare CPU a carga fixa. Compare capacidade entre séries que atingiram os mesmos critérios de qualidade e em ambientes equivalentes.

O comparativo de capacidade ainda está pendente. As duas bibliotecas ELF e as três fontes compartilhadas de áudio já foram preparadas em pacote privado, com checksums individuais e SHA-256 `913ebd60f34d67898d384ef97335b2df58b27ef58f09da22c5c38c7315b4f900`. G.711 tem quatro segundos em PCMA ou PCMU e a fixture G.729 é usada com RTP de 20 ms. A prova existente de quatro conversões oferece os hashes de referência e os critérios de contagem NG. O primeiro comparativo medirá a ABI dinâmica de quadros. A API em lote pertence ao arquivo estático e exige outra prova para medir a ocupação dos lotes. A verificação preliminar reconferiu em 15/12/2026 o SHA-256 do tarball privado RC.2 (`63792ebdd7a6df3b4a11950c7d03f15eba1016529cc35256ed5a72769f104f50`) e o registro de verificação anterior (`43f2a17bbb434875a9520363964fa320e1b4c87924f989114c579e86a0629719`). Os controles prévios do Core demonstram identidade de payload nas duas variantes em laboratório e fornecem os hashes dos artefatos, com distribuição interna. [Provas RC.2](../../docs/installation/transcoding-rc2.md)

## Hostinger · ABBA exploratório

A série principal `655b4bab8a9c` teve três sequências ABBA por codec, com dez chamadas a 5 CAPS em cada rodada e quatro segundos de áudio por chamada. OpenSIPS e RTPengine usaram as mesmas CPUs 0–1 nas duas variantes. SIPp e a captura usaram as CPUs 2–3. Tudo rodou no mesmo host, em namespace exclusivo com loopback. A prova fixou a revisão do Core e as duas bibliotecas da versão 1.0.0-rc.2. Standard corresponde à biblioteca Reference. Cada rodada registrou o ELF efetivamente mapeado e a configuração SIP usada.

| Codec | Standard, ms CPU/chamada | Optimized, ms CPU/chamada | Diferença relativa nas médias |
| --- | ---: | ---: | ---: |
| PCMA ↔ G.729 | 31,67 | 30,17 | 4,74% menor com Optimized |
| PCMU ↔ G.729 | 30,17 | 29,00 | 3,87% menor com Optimized |

A CPU vem dos ticks acumulados dos threads do RTPengine durante a coorte, da partida do UAC até o encerramento dos SIPp. A resolução é de 10 ms por rodada, equivalente a 1 ms por chamada na coorte de dez. As faixas por rodada se sobrepuseram. Em PCMA, Standard variou de 28 a 41 ms de CPU por chamada e Optimized de 28 a 34 ms. Em PCMU, Standard variou de 28 a 33 ms e Optimized de 27 a 31 ms. O pico de RSS do RTPengine ficou entre 65,6 e 70,2 MiB no conjunto das rodadas. O processo apresentou 24 threads em todas elas. Os números caracterizam a ABI dinâmica nessa carga exploratória. A capacidade sustentável, o dimensionamento por worker e a atividade da API estática em lote permanecem pendentes.

Cada rodada comprovou 2.000 pacotes e 320.000 amostras processadas em cada cadeia, com 200 pacotes válidos por fluxo, 2,19 a 2,26 s de sobreposição de áudio e zero sessões residuais. Os hashes de áudio de saída foram iguais aos das referências históricas e coincidiram entre as duas variantes. O maior p99 INVITE → 200 observado foi 4,495 ms no ponto de captura. A meta do p99 interno de roteamento requer instrumentação da engine. O maior jitter RTP medido foi 5,29 ms.

A tentativa `9399140af36f` foi invalidada porque o PCAP registrou sete encerramentos SIP, apesar de os dois SIPp registrarem dez chamadas completas e os contadores NG fecharem em ambas as direções. A repetição `adcd8abbc7a7` passou as oito rodadas em captura imediata. Os checkpoints dessa repetição e da série principal foram conferidos por SHA-256 após o teardown. Os PCAPs, os logs e os snapshots do host permanecem em `/var/tmp/luminor-rc2-load-<id>`. [JSON com proveniência e hashes](evidence/rc2-abba.json) · [CSV por rodada](evidence/rc2-abba.csv)

O caminho roteado RC.2 recebeu seleção de variante, verificação do ELF nas duas extremidades do intervalo de execução, validação do SDP e contadores NG pela duração real. O parser contínuo foi exercitado offline em quatro capturas históricas de PCMA/PCMU, Reference e Optimized, convertidas para linktype RAW. As quatro pernas e os hashes de referência conferiram. As amostras WAV preservadas passaram as 20 janelas de tom em cada sentido. A execução RC.2 externa e a comparação ABBA perto do limite continuam pendentes.

## Hostinger · diagnóstico a 100 chamadas e 50 CAPS

A tentativa 970fe7cb7faa foi interrompida na terceira rodada após o contador do tcpdump registrar 32 descartes do capturador. As duas primeiras rodadas PCMA passaram. A repetição 47745cb20fe3 usou captura em buffer e passou uma sequência ABBA completa por codec. Cada rodada validou as 100 chamadas, 20.000 quadros de transcoding em cada direção, 2,04 a 2,08 s de áudio simultâneo, os hashes de saída e zero sessões residuais.

| Codec | Standard, ms CPU/chamada | Optimized, ms CPU/chamada | Variação da média da Optimized |
| --- | ---: | ---: | ---: |
| PCMA ↔ G.729 | 15,30 | 15,90 | +3,92% |
| PCMU ↔ G.729 | 16,05 | 16,00 | −0,31% |

As faixas por rodada se sobrepuseram nos dois codecs. O maior p99 INVITE → 200 OK foi 19,64 ms no PCAP, e o maior jitter RTP foi 6,88 ms. A janela de mídia por chamada foi de quatro segundos, com o gerador e o SBC no mesmo host. Esta série caracteriza o comparativo local de CPU a carga fixa. [JSON com hashes](evidence/rc2-abba-100.json) · [CSV por rodada](evidence/rc2-abba-100.csv)

## Hostinger · diagnóstico a 200 chamadas e 100 CAPS

A série 9032bd50f9b7 passou oito rodadas, com as mesmas afinidades, quatro segundos de mídia por chamada, captura integral em buffer e 40.000 quadros transcodificados por direção em cada rodada. A taxa observada ficou entre 99,88 e 99,93 CAPS, com 2,00 a 2,08 s de sobreposição de áudio. O maior p99 INVITE → 200 OK foi 30,26 ms e o maior jitter foi 6,94 ms. Os hashes de áudio e a drenagem foram confirmados nas oito rodadas.

| Codec | Standard, ms CPU/chamada | Optimized, ms CPU/chamada | Economia média de CPU |
| --- | ---: | ---: | ---: |
| PCMA ↔ G.729 | 15,00 | 13,63 | 9,17% |
| PCMU ↔ G.729 | 14,28 | 14,03 | 1,75% |

Em PCMA, as duas rodadas Optimized ficaram abaixo das duas Standard. Em PCMU, as faixas se sobrepuseram. Trata-se de uma sequência ABBA por codec, em loopback na Hostinger. A medição de CPU cobre toda a coorte, com a mesma janela entre variantes do mesmo patamar. [JSON e hashes](evidence/rc2-abba-200.json) · [CSV por rodada](evidence/rc2-abba-200.csv) · [Gráfico por carga](evidence/rc2-load.svg)

No degrau local de 400 chamadas e 200 CAPS, a primeira tentativa, 3b00443390be, reprovou no verificador SIP após uma inversão de 1 µs entre dois diálogos independentes. O capturador marcou zero descartes nessa tentativa. A validação local passou a aceitar esse desvio entre diálogos, com contagem explícita e ordem estrita de cada diálogo. A tentativa 6506c80655f2 foi invalidada após 138.885 descartes do capturador.

A repetição 8b3a21490671 passou as oito rodadas com 400 chamadas a 200 CAPS. O teto da unidade foi de 1 GiB, com buffer de captura de 64 MiB. Cada rodada comprovou 80.000 quadros em cada direção, zero sessões residuais e 1,75 a 2,07 s de sobreposição nas quatro pernas. Nenhuma inversão SIP foi registrada na repetição.

| Codec | Standard, ms CPU/chamada | Optimized, ms CPU/chamada | Economia média de CPU |
| --- | ---: | ---: | ---: |
| PCMA ↔ G.729 | 14,06 | 13,38 | 4,89% |
| PCMU ↔ G.729 | 13,49 | 12,13 | 10,10% |

O maior p99 INVITE → 200 OK subiu de 30,26 ms no degrau de 200 para 458,27 ms no degrau de 400, com alta variação entre rodadas. O pico apareceu em PCMU Standard. O maior p99 foi 167,62 ms na PCMA Standard e 55,99 ms na PCMA Optimized. O maior jitter foi 9,13 ms. Esses picos marcam degradação observada na sinalização local. A atribuição da causa exige separar gerador, sinalização e mídia e repetir o degrau. [JSON com hashes](evidence/rc2-abba-400.json) · [CSV](evidence/rc2-abba-400.csv) · [Gráfico por carga](evidence/rc2-load.svg)

## SIMD e ABI no pacote RC.2

A auditoria estática conferiu o tarball autenticado, as duas bibliotecas dinâmicas e os dois arquivos estáticos. As duas bibliotecas dinâmicas exportam as mesmas sete funções G.729. Os símbolos globais de decodificação em lote estão nos arquivos estáticos. A Optimized contém 103 instruções com operandos YMM no ELF dinâmico, incluindo operações AVX2, e 212 no arquivo estático. A Reference contém instruções com operandos XMM e nenhuma com YMM ou ZMM. O executor ABBA carrega os ELFs dinâmicos e confirma sua identidade durante cada rodada. A ocupação dos lotes não se aplica à ABI dinâmica exercitada. A contagem estática não mede instruções executadas, fallback, latência por quadro nem deadlines. Esses pontos exigem perfil dinâmico. [Símbolos, hashes e contagem](evidence/rc2-static-abi.json)

## Série externa na Hostinger com gerador Lightsail

O ABBA PCMA passou a 10 chamadas e 2 CAPS, com 60 s de patamar e 75 s de mídia por chamada. Os quatro pares de capturas confirmaram 37.500 quadros por perna, igualdade integral dos hashes de saída nas duas variantes, ambas as cadeias NG e zero sessões residuais. A inspeção do host confirmou o mesmo SHA-256 do índice do runtime nas quatro rodadas e uma única diferença entre as configurações SIP, a seleção do conjunto Optimized. O validador localizou o tom em 3.570 de 3.750 janelas PCMA e em 3.750 de 3.750 janelas G.729, com contagens idênticas nas variantes.

| Variante | CPU média do RTPengine, núcleos equivalentes | CPU média por chamada, fração de núcleo |
| --- | ---: | ---: |
| Standard | 0,06932 | 0,006932 |
| Optimized | 0,06679 | 0,006679 |

A diferença média foi de 3,65% a favor da Optimized na carga fixa. As medições se sobrepuseram. O maior p99 INVITE → 200 OK foi 13,809 ms na ponta geradora. O maior jitter foi 12,39 ms. A série explora custo de CPU em processamento contínuo e deixa em aberto o ganho de capacidade. [JSON e hashes](evidence/rc2-routed-pcma-10.json) · [CSV](evidence/rc2-routed-pcma-10.csv)

As duas tentativas PCMU Reference a 10/2 foram invalidadas. Cada perna de origem emitiu 37.500 quadros. Faltaram 8 e 3 quadros antes da entrada capturada no SBC na primeira tentativa, e 3 e 5 na segunda. As duas pernas de saída conferiram entre capturas e com a quantidade que chegou à direção correspondente de entrada. Os capturadores reportaram zero descartes e a consulta NG confirmou zero sessões residuais. A rodada diagnóstica a 25 chamadas e 5 CAPS também foi invalidada. O novo relatório preservou automaticamente os dois lados e localizou o déficit de 6 entre 93.750 quadros G.729 na entrada do SBC, com snapshots preservados e teardown em ambas as pontas. O ABBA PCMU permanece pendente devido à perda no caminho Lightsail → Hostinger. [Contagens por perna e hashes](evidence/rc2-routed-pcmu-10-network.json)

A tentativa PCMA Optimized a 25 chamadas e 5 CAPS encontrou déficit de 6 quadros PCMA e 48 quadros G.729 entre o gerador e a entrada do SBC. As duas saídas conferiram entre os PCAPs, com zero sessões residuais. A rodada foi invalidada para comparação de capacidade. [Contagens e hashes do degrau 25/5](evidence/rc2-routed-pcma-25-network.json)

### PCMA Optimized por cinco minutos

O job d6ffc5d709ac passou a 10 chamadas e 2 CAPS com 300 s de patamar e 315 s de mídia por chamada. As duas capturas e os contadores NG conferiram 157.500 quadros por perna, o validador confirmou áudio nas duas direções e o SBC terminou com zero sessões NG. O p99 INVITE → 200 OK foi 12,092 ms e o pior jitter observado foi 10,181 ms. O RTPengine consumiu em média 0,0615 núcleo equivalente na janela amostrada. [JSON e hashes](evidence/rc2-routed-pcma-10-300.json) · [CSV](evidence/rc2-routed-pcma-10-300.csv)

Na primeira tentativa de 30 minutos, as duas unidades encerraram após a desconexão do controlador às 22h15 UTC, antes do relatório SIP/RTP final. O capturador registrou zero descartes nos dois hosts até o encerramento. O PCAP parcial ficou preservado e a rodada não conta como sustentação. Para liberar 691 MiB na Lightsail, a captura antiga de Bridge foi compactada separadamente e o SHA-256 do conteúdo descompactado conferiu antes da substituição do arquivo. [Evidências do encerramento e da compactação](evidence/rc2-routed-pcma-1800-interrompido.json)

### PCMA Optimized por 30 minutos

A repetição 29c4d323d190 concluiu os dez diálogos e confirmou o patamar SIP de 1.800 s. A Lightsail emitiu 907.500 quadros G.729 e 907.495 chegaram à entrada capturada da Hostinger. O RTPengine processou 907.495 quadros na conversão G.729 → PCMA, com a mesma contagem PCMA na saída capturada nas duas pontas. As outras duas pernas tiveram 907.500 quadros em ambos os pontos. Os capturadores registraram zero descartes, os snapshots conferiram e a drenagem terminou com zero sessões NG. A rodada foi invalidada para sustentação por perda entre os pontos de captura. [Contagens, proveniência e hashes](evidence/rc2-routed-pcma-1800-network.json)

## ABBA local de 60 segundos na Hostinger

A série PCMA ↔ G.729 passou a 100 chamadas e 20 CAPS. Cada rodada sustentou 60 s de patamar com 75 s de mídia por chamada, totalizando 375.000 quadros por perna. As quatro pernas conferiram com o SDP. Os áudios de saída coincidiram entre variantes, os contadores NG conferiram e todas as sessões foram drenadas. As quatro unidades encerraram com os snapshots do host preservados e a trava livre. A configuração SIP da variante Optimized acrescentou somente a seleção do conjunto 44 para o perfil de voz.

| Variante | CPU média do RTPengine em núcleos equivalentes | Faixa das duas rodadas |
| --- | ---: | ---: |
| Standard | 0,42905 | 0,42612 a 0,43197 |
| Optimized | 0,43275 | 0,41678 a 0,44872 |

A diferença observada foi de 0,86% a mais de CPU na Optimized, com sobreposição das faixas. O maior p99 INVITE → 200 OK foi 27,227 ms e o pior jitter foi 12,410 ms. A série mede custo em carga fixa no namespace local da Hostinger. [JSON e hashes](evidence/rc2-local-pcma-100-60.json) · [CSV das rodadas](evidence/rc2-local-pcma-100-60.csv)

A série local PCMU ↔ G.729 também passou as quatro rodadas a 100 chamadas e 20 CAPS por 60 s, com 375.000 quadros em cada perna, áudio verificado e zero sessões NG residuais. Os snapshots de rede conferiram e a trava foi liberada.

| Variante | CPU média do RTPengine em núcleos equivalentes | Faixa das duas rodadas |
| --- | ---: | ---: |
| Standard | 0,42841 | 0,42282 a 0,43400 |
| Optimized | 0,42590 | 0,42582 a 0,42597 |

A diferença média favoreceu a Optimized em 0,59%, com sobreposição das faixas. O maior p99 INVITE → 200 OK foi 4,375 ms. [JSON e hashes](evidence/rc2-local-pcmu-100-60.json) · [CSV](evidence/rc2-local-pcmu-100-60.csv)

A série local PCMA a 200 chamadas e 40 CAPS teve duas rodadas válidas. Na terceira, Optimized, completaram-se 200 diálogos e contaram-se 750.000 quadros em cada perna, com captura sem descartes e contadores NG conferidos. As entradas tiveram intervalos máximos de 79,578 e 78,998 ms. Nas saídas, os máximos chegaram a 507,445 ms em PCMA e 510,833 ms em G.729, acima do teto de 250 ms. A terceira rodada invalidou o ABBA. As unidades encerraram com snapshots conferidos e zero sessões NG. [Diagnóstico por direção e hashes](evidence/rc2-local-pcma-200-60-continuity.json)

O refinamento local PCMA ↔ G.729 passou as quatro rodadas a 150 chamadas e 30 CAPS por 60 s. Cada rodada comprovou 562.500 quadros por perna, áudio das duas saídas, zero descartes e zero sessões NG. O RTPengine usou em média 0,64755 núcleo equivalente na Standard e 0,57797 na Optimized. A diferença média foi de 10,74% a favor da Optimized nesse patamar. As duas medições Optimized ficaram abaixo das duas Standard. Os snapshots de rede conferiram e a trava ficou livre. [JSON](evidence/rc2-local-pcma-150-60.json) · [CSV](evidence/rc2-local-pcma-150-60.csv)

A série de 175 chamadas a 35 CAPS passou na rodada Standard e foi invalidada na primeira Optimized. Os 175 diálogos concluíram e as quatro pernas tiveram 656.250 quadros cada. As entradas ficaram abaixo do limite de 250 ms. As saídas registraram intervalos máximos de 453,089 ms em PCMA e 594,699 ms em G.729. Houve zero descartes da captura e zero sessões NG residuais. O ABBA completo mais alto com prova de mídia ficou em 150 chamadas. [Contagens e intervalos por direção](evidence/rc2-local-pcma-175-60-continuity.json)

O primeiro ABBA de 160 chamadas foi interrompido na variante Optimized. O PCAP confirmou INVITE, 200 e ACK para os 160 diálogos. Cinco BYEs ficaram sem 200 e os cinco casos coincidiram com ACK repetido no UAS. A consulta NG da rodada reprovou por sessões residuais, e a unidade encerrou com snapshot de rede preservado. A repetição recebeu o ACK redundante no cenário local sem avançar a etapa. [Prova SIP](evidence/rc2-local-pcma-160-ack.json)

A repetição a 160/32 com o cenário SIP ajustado comprovou os 160 diálogos completos e zero sessões NG finais. A primeira rodada Standard passou. Na primeira Optimized, a captura teve 600.000 quadros em cada perna e zero descartes. A saída PCMA teve mínimo de 2.997 quadros por fluxo dentro dos 60 s, um abaixo do critério. O intervalo entre a série ABBA válida de 150 e a primeira descontinuidade comprovada a 160 foi de 6,67% nesse perfil local. [Contagens, proveniência e snapshots](evidence/rc2-local-pcma-160-60-continuity.json)

Em uma janela local de cinco minutos, a Optimized completou 150 chamadas a 29,99 CAPS. A rodada verificou 2.362.500 quadros por perna, p99 INVITE → 200 OK de 15,035 ms, jitter máximo de 13,989 ms, 0,5343 núcleo equivalente no RTPengine e zero sessões NG. A unidade encerrou com os snapshots de rede iguais e a trava liberada. O p99 interno de 14,462 ms excedeu a meta de 5 ms. Na Standard, 150 diálogos completaram e as quatro pernas acumularam 2.362.500 quadros cada, com zero descartes e zero sessões NG. O validador encontrou áudio RTP insuficiente na janela SIP, o que inviabilizou a comparação pareada de qualidade. O p99 interno da Standard foi de 21,603 ms. [Dados e hashes das duas rodadas](evidence/rc2-local-pcma-150-300.json)

A Optimized completou SIP a **150 chamadas por 30 min** na Hostinger local. Cada perna registrou 13.612.500 quadros e a captura ficou sem descartes. O NG confirmou 2.178.000.000 amostras em cada cadeia e zero sessões finais. A janela foi invalidada pelo validador RTP devido a uma lacuna acima da margem de reordenação. [Prova provisória e contagens](evidence/rc2-local-pcma-150-1800.json)

A leitura completa da janela Optimized de 30 min encontrou os quadros após reordenação, sem perdas de sequência ou duplicatas. A saída G.729 teve 316 quadros reordenados em 32 posições ou mais, com deslocamento máximo de 57. Os maiores intervalos foram de 262,150 ms na entrada PCMA, 1.402,592 ms na saída PCMA e 1.382,415 ms na saída G.729. A Standard de cinco minutos teve fluxo G.729 de saída com 14.997 quadros dentro da janela, um abaixo do critério, apesar de contagem integral da captura. [Janela longa](evidence/rc2-local-pcma-150-1800.json) · [Janela Standard de cinco minutos](evidence/rc2-local-pcma-150-300.json)

### Trânsito de quadros no RC.2 local

Uma rodada válida de cada variante do mesmo ABBA foi reanalisada a 150 chamadas e 30 CAPS. O tempo de trânsito vai da chegada do quadro à saída correspondente no PCAP local. Inclui filas e agendamento da engine. As capturas integrais confirmaram 562.500 pares por sentido e variante. Os percentis usam apenas quadros que chegaram dentro da janela SIP de 60 s.

| Engine | Sentido | Quadros na janela | p50 | p95 | p99 |
| --- | --- | ---: | ---: | ---: | ---: |
| Standard | PCMA → G.729 | 450.000 | 40,541 ms | 49,306 ms | 59,327 ms |
| Standard | G.729 → PCMA | 449.970 | 43,070 ms | 48,152 ms | 60,812 ms |
| Optimized | PCMA → G.729 | 450.000 | 7,289 ms | 45,599 ms | 48,955 ms |
| Optimized | G.729 → PCMA | 450.000 | 5,124 ms | 40,514 ms | 43,702 ms |

A Optimized teve menor p99 nos dois sentidos nessas amostras. Falta repetir a medição para caracterizar a variabilidade entre rodadas. [Dados e hashes](evidence/rc2-local-frame-latency-150-60.json)

Nas calibrações locais Optimized com 100 chamadas, a mídia passou por 60 s a 16 e 8 CAPS. O p99 interno foi de 5,076 ms a 16 CAPS e 2,916 ms a 8 CAPS. A segunda rampa foi usada para a próxima janela de 30 min. [Dados](evidence/rc2-local-pcma-100-caps-refinement.json)

### PCMA ↔ G.729 na Lightsail

As quatro rodadas ABBA locais completaram 10 chamadas a 2 CAPS por 60 s. Cada perna comprovou 37.500 quadros, com tom nas duas saídas, zero descartes e zero sessões NG finais. A Optimized usou em média 7,91% menos CPU do RTPengine nessa série. O p99 interno foi de 18,900 e 4,762 ms nas duas Standard e de 7,153 e 21,343 ms nas duas Optimized. Três rodadas excederam 5 ms.

A primeira tentativa teve OOM na análise posterior à captura. A prova NG passou a ser colhida antes do encerramento das engines, e a análise rodou em seguida sob o mesmo cgroup. As quatro medições válidas confirmaram zero eventos OOM até o fim, com snapshots de rede preservados. Uma tentativa entre as rodadas foi recusada pela fila antes da carga. [Provas, CPU e hashes](evidence/rc2-local-lightsail-pcma-10-60.json)

### PCMU ↔ G.729 na Lightsail

As quatro rodadas ABBA locais de 10 chamadas a 2 CAPS e 60 s completaram SIP, áudio e drenagem. A Optimized usou 4,14% menos CPU em média nesse ABBA. Os p99 internos em ordem de execução foram 7,368, 7,549, 5,029 e 24,252 ms. [Métricas, provas e hashes](evidence/rc2-local-lightsail-pcmu-10-60.json)

### PCMA ↔ G.729 por 30 minutos a 100 chamadas na Hostinger

A Optimized completou os 100 diálogos a 8 CAPS e registrou p99 interno de 2,284 ms. A captura sem descartes contabilizou 9.115.000 quadros nas quatro pernas. As duas saídas ultrapassaram o limite de 250 ms entre quadros, com máximos de 425,683 ms em PCMA e 433,135 ms em G.729. Os máximos nas entradas foram 68,547 e 56,661 ms. A rodada reprovou a continuidade de áudio. [Contagens e prova de latência](evidence/rc2-local-pcma-100-8-1800.json)

### Ryzen · runtime pareado no Docker/WSL2

Dois ABBA locais executaram dez chamadas a 5 CAPS por bloco, com quatro segundos de mídia por chamada e os mesmos ELF das variantes usados nos ensaios VPS. Nas 80 chamadas, SIP, mídia bidirecional, contadores das duas cadeias G.729 e drenagem passaram. O tempo médio de CPU do RTPengine por chamada foi 0,0370 s Standard e 0,0365 s Optimized em PCMA, e 0,0375 s e 0,0370 s em PCMU. A resolução do contador foi 0,01 s por processo em cada rodada, com duas amostras por engine e codec. [Evidências](evidence/rc2-ryzen-abba-10.json)

A comparação inicial parou antes da carga porque o OverlayFS apresentou o dispositivo virtual do arquivo em `stat` e o dispositivo subjacente em `/proc/maps`. A repetição verificou o mapeamento nos dois processos, exigiu igualdade de caminho, dispositivo e inode e conferiu o hash da biblioteca carregada.

Na Hostinger, a primeira prova a 50 chamadas e 4 CAPS por 30 min completou 4.557.500 quadros por perna. O p99 interno foi de 1,879 ms, e os intervalos máximos nas saídas PCMA e G.729 foram 37,115 ms e 46,975 ms. [Evidência](evidence/rc2-local-pcma-50-4-1800.json)

### Ryzen · ABBA de 100 e 200 chamadas

| Chamadas | CAPS | Codec | CPU Standard por chamada | CPU Optimized por chamada | Redução observada |
| ---: | ---: | --- | ---: | ---: | ---: |
| 100 | 50 | PCMA ↔ G.729 | 21,60 ms | 22,45 ms | −3,94% |
| 100 | 50 | PCMU ↔ G.729 | 22,30 ms | 21,10 ms | 5,38% |
| 200 | 100 | PCMA ↔ G.729 | 18,85 ms | 17,93 ms | 4,91% |
| 200 | 100 | PCMU ↔ G.729 | 18,73 ms | 18,13 ms | 3,20% |

Os 16 blocos passaram em SIP, mídia e drenagem. Cada bloco usou quatro segundos de mídia por chamada, com as mesmas CPUs para cada variante. As proporções descrevem essa carga e a dispersão das repetições ainda precisa ser caracterizada para operação sustentada. [JSON](evidence/rc2-ryzen-abba-carga.json) · [CSV](evidence/rc2-ryzen-abba-carga.csv)

A 400 chamadas e 200 CAPS no Ryzen, sete dos oito blocos passaram. O último bloco PCMU Standard teve 390 conclusões e 10 falhas após 400 respostas 200 ao INVITE. As falhas ocorreram no encerramento SIP. A captura registrou zero descartes. A causa ainda precisa de repetição e correlação dos diálogos. [Prova](evidence/rc2-ryzen-abba-400-invalid.json)

A análise da primeira rodada inválida PCMU Standard Ryzen a 400/200 encontrou dois ACKs e quatro BYEs sem resposta em todos os dez diálogos que falharam. Os 390 diálogos que passaram receberam um ACK. A fixture da repetição passa a aceitar o ACK redundante durante a espera pelo BYE. [Prova de correlação](evidence/rc2-ryzen-abba-400-invalid.json)

Na repetição a 400/200, os quatro blocos PCMA passaram. No primeiro PCMU Standard, os dois SIPp contabilizaram 400 diálogos concluídos, porém o processo UAS expirou e interrompeu a série antes da validação de mídia e NG. Esse resultado preserva a qualificação de 200/100 para os dois codecs e deixa o limite de 400/200 inconclusivo. [Provas](evidence/rc2-ryzen-abba-400-invalid.json)

A análise pareada de Bridge PCMA local na Lightsail encontrou a maior latência no 63º INVITE tanto no Kernel quanto no Userspace nos degraus de 100 e 125. A maior parcela foi o intervalo entre oferta e resposta NG. No Kernel os p99 foram 4,653 e 4,370 ms. No Userspace os p99 foram 3,549 e 4,490 ms. São janelas curtas com a mesma separação de vCPU entre SBC e gerador. [Kernel](evidence/bridge-kernel-lightsail-capacity-growth.json) · [Userspace](evidence/lightsail-bridge-userspace-ingress-order-100-125.json)

O diagnóstico Userspace do RTPengine associou a espera NG dos INVITEs 15, 31 e 63 às operações socket() que retornaram os descritores 64, 128 e 256. Os degraus Kernel e Userspace compartilham a queda observada no 63º INVITE. O diagnóstico traça somente o processo Userspace e não inclui coleta de função interna do kernel. [Diagnóstico](evidence/lightsail-ng-ordinal-threshold.json) · [Gráfico](evidence/lightsail-ng-ordinal.svg)

### Hostinger · SIMD observado na ABI dinâmica

A série diagnóstica repetiu a ordem Reference–Optimized–Optimized–Reference em PCMA e PCMU, com 100 chamadas a 50 CAPS por bloco e quatro segundos de mídia. O RTPengine carregou os ELFs fixados e passou os mesmos controles de SDP, RTP, áudio, contadores NG e drenagem. A coleta usou o evento de software `cpu-clock:u` do perf a 997 Hz. Os endereços amostrados foram associados ao segmento executável do ELF carregado e à instrução desassemblada. [Método de amostragem](https://docs.kernel.org/admin-guide/workload-tracing.html)

| Codec | Variante | Amostras no codec | Amostras em endereços de instruções com YMM |
| --- | --- | ---: | ---: |
| PCMA ↔ G.729 | Reference | 1.401 | 0 |
| PCMA ↔ G.729 | Optimized | 1.189 | 21 |
| PCMU ↔ G.729 | Reference | 1.505 | 0 |
| PCMU ↔ G.729 | Optimized | 1.225 | 19 |

As amostras confirmam o caminho vetorizado da ABI dinâmica na Optimized nos dois codecs. A unidade da tabela é amostra de tempo de CPU. O uso e a ocupação da API estática em lote exigem uma integração que exercite essa interface. [Amostras por rodada, hashes e pacotes](evidence/rc2-hostinger-ymm-runtime.json)

No mesmo ABBA da Hostinger, os offsets de perf foram associados aos mnemônicos no ELF exato. A versão Optimized registrou sete amostras PCMA e seis PCMU na instrução AVX2 VPADDD de 256 bits, dentro das 21 e 19 observações YMM, respectivamente. O dado confirma execução do caminho vetorizado durante as chamadas do ensaio. [Amostras](evidence/rc2-hostinger-ymm-runtime.json) · [Referência AVX2](https://www.intel.com/content/dam/develop/external/us/en/documents/cpp_compiler_classic.pdf#page=1412)

No par exploratório Lightsail de 50 chamadas PCMA ↔ G.729 por 60 s, as duas engines passaram SIP, áudio e drenagem. Optimized usou 0,275 núcleo equivalente com p99 interno de 17,399 ms. Standard usou 0,292 com p99 de 4,985 ms. A amostra cobre uma janela em cada variante. [Prova](evidence/rc2-local-lightsail-pcma-50-10-60.json)

O Standard na Lightsail cumpriu a meta de p99 a 57 chamadas por 60 s e excedeu a 60. Optimized completou 125 chamadas por 60 s com mídia íntegra e p99 de 135,140 ms. Standard a 75 e 100 e Optimized a 150 atingiram os tetos efetivos das unidades, que variaram com a RAM disponível na partida. [Provas](evidence/rc2-local-lightsail-pcma-capacity.json) · [Gráfico](evidence/rc2-local-lightsail-pcma-capacity.svg)

Na topologia Ryzen Docker/WSL2 de duas CPUs reservadas ao SBC, Standard e Optimized passaram mídia a 300/150 em PCMA e PCMU ↔ G.729. A duração de mídia por chamada foi de quatro segundos. A fronteira de p99 ocorreu entre 14 e 15 chamadas nos controles com 7 e 8 CAPS, para os dois codecs e as duas variantes. [Provas por bloco](evidence/rc2-ryzen-capacity-local.json) · [Métricas CSV](evidence/rc2-ryzen-capacity-local.csv)

## RC.2 unidirecional no Ryzen, ABBA de quatro segundos

Em Ryzen, 32 rodadas ABBA unidirecionais cobriram PCMA e PCMU ↔ G.729, encoder e decoder, Standard e Optimized. Todas passaram SIP, mídia ativa, ausência de RTP no sentido silencioso e drenagem. A 10 chamadas, todos os p99 passaram, de 1,333 a 2,784 ms. A 25, todos excederam 5 ms, de 14,066 a 46,792 ms. Na Lightsail, 16 degraus válidos de 10 e 25 também preservaram mídia e isolamento; todos os p99 excederam 5 ms. Uma primeira rodada PCMA encoder Optimized a 25 ficou inválida na janela RTP e passou mídia na repetição, com p99 de 17,105 ms. As capturas de ambas máquinas foram preservadas. A comparação é exploratória em quatro segundos. [Coortes ABBA e provas](evidence/rc2-direction-cohort-ryzen-lightsail.json)

| Codec | Sentido G.729 | Chamadas/CAPS | Standard p99 min–máx (ms) | Optimized p99 min–máx (ms) | CPU RTPengine Standard/Optimized média (s) |
| --- | --- | --- | --- | --- | --- |
| PCMA | encoder | 10/10 | 1,427–1,793 | 1,333–2,784 | 0,240 / 0,215 |
| PCMA | encoder | 25/25 | 14,361–46,792 | 22,241–38,671 | 0,475 / 0,445 |
| PCMA | decoder | 10/10 | 1,796–1,904 | 1,469–1,476 | 0,160 / 0,190 |
| PCMA | decoder | 25/25 | 14,856–34,161 | 26,525–38,612 | 0,345 / 0,340 |
| PCMU | encoder | 10/10 | 1,380–1,530 | 1,898–2,157 | 0,250 / 0,220 |
| PCMU | encoder | 25/25 | 14,066–42,785 | 30,200–34,427 | 0,455 / 0,440 |
| PCMU | decoder | 10/10 | 1,540–1,621 | 1,494–1,527 | 0,170 / 0,175 |
| PCMU | decoder | 25/25 | 30,606–38,749 | 18,782–39,112 | 0,345 / 0,330 |

No Ryzen, a fronteira exploratória de uma chamada foi reproduzida em 36 coortes Standard PCMA ↔ PCMU/Opus e RC.2 unidirecional Standard/Optimized. As 18 rodadas de 14 chamadas cumpriram p99 de 1,313 a 4,773 ms, as 18 de 15 preservaram mídia e excederam a meta, de 14,063 a 38,247 ms. Todas as 18 capturas de 15 identificaram um único atraso acima de 5 ms no ordinal 15; em cada uma o maior intervalo desse diálogo foi da oferta NG à resposta. A resolução da fronteira é uma chamada, 7,14% de 14. O fenômeno ocorreu em codecs sem G.729, encoder e decoder e ambas engines. As otimizações de codec não eliminam essa espera de sinalização no cenário medido. [Refinamento e caudas SIP/NG](evidence/ryzen-standard-direction-p99-refinement.json)

O launcher nativo executou 48 rodadas Hostinger e 27 rodadas Lightsail. Na Hostinger, G.722/G.729/Opus preservaram mídia a 150 chamadas e tiveram p99 aprovado a 14, reprovado a 15. A 15, o único atraso acima da meta nos três pass-through e Standard PCMU ocorreu no ordinal 15 com maior espera NG; no Standard Opus houve também atrasos nos ordinais 13 e 14. Standard PCMA ↔ PCMU e Opus preservaram mídia até 50; G.722 reproduziu 199 quadros nas 20 saídas e 200 nas entradas, sem descarte. Os oito perfis direcionais Hostinger passaram a 10 e preservaram mídia a 25 com p99 acima da meta. Na Lightsail, todos os 27 refinamentos preservaram mídia, inclusive Standard PCMU a 50 na repetição da tentativa inválida e os oito perfis direcionais a 2 e 5. Todos os p99 Lightsail excederam 5 ms. O primeiro limite consistente de continuidade PCMU Standard Lightsail permanece indefinido. As 75 capturas tiveram SHA-256 conferido e os snapshots de rede coincidiram. [75 coortes e capturas](evidence/native-cohort-coverage-hostinger-lightsail.json)

A Hostinger completou 35 coortes adicionais sob o launcher com guardas dinâmicas. PCMU, G.722 e G.729 preservaram mídia a 496 chamadas (p99 24,962, 38,194 e 53,636 ms), o teto do par SIPp. Opus preservou mídia a 176 (21,118 ms), o teto de tarefas reservado. Standard PCMA ↔ PCMU e Opus passaram mídia a 150, com p99 de 24,214 e 48,005 ms. Os oito perfis direcionais e PCMU passaram p99 a 14, excederam a 15 e preservaram mídia. Nas nove capturas de 15, o único atraso acima de 5 ms ocorreu no ordinal 15 e o maior intervalo foi offer → resposta NG. Todos os testes terminaram sem OOM nem eventos de limite de memória ou PIDs. As capturas foram retidas com SHA-256 e os snapshots coincidiram. Os maiores degraus de mídia são coortes de quatro segundos limitadas pelo gerador e não comprovam sustentação. [Expansão nativa verificada](evidence/hostinger-native-expanded-capacity.json)

## Comparação gráfica da CPU a carga fixa

O ABBA Hostinger de 100, 200 e 400 chamadas registra uma economia de CPU variável por codec e carga. Em PCMU a 400, a média caiu 10,10%; em PCMA a 100, aumentou 3,92%. Ganho de capacidade sustentada não pode ser calculado sem limites equivalentes das duas variantes. [Gráfico com dados medidos](evidence/rc2-abba-cpu-economy.svg).
