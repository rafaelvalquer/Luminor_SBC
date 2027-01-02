# Encerramento SIP na repetição do Luminor RC.2

Análise offline de engenharia convencional da rodada do Perfil F de 14+14 CAPS por 300 s. O controle aprovado para áudio e carga está descrito no [relatório do SBC completo](SBC-COMPLETO.md#standard-rc2-e-luminor-rc2).

## Evidência e pareamento

As capturas permanecem em `/var/tmp/lf.JpamTISq/luminor-p7-native.QssUPiIX/1-individual` na Hostinger. SHA-256 de `generator/mixed.pcap` `884daf95ae9d07bc455524c01bff2f4846eac3493105640d801ef93bce799994`. SHA-256 de `state/ng.pcap` `08c866e7da8cb22ec7a94afb7a000202d3b0d202a9578637933125e62d7846d7`. As duas capturas registraram zero descartes pelo kernel.

A extração SIP usou `sip.CSeq.method == "BYE"` para localizar os 408 destinados aos originadores e `sip.CSeq.method == "INVITE" || sip.Method == "ACK"` para auditar o estabelecimento. O fluxo NG foi filtrado com `udp.port == 2223`. A junção seguiu os endereços e portas de áudio do SDP, na ordem INVITE de ingresso, oferta NG, resposta NG e INVITE de saída. A resposta NG foi associada à requisição pelo par porta/cookie. O pareamento exigiu uma única oferta NG e um único INVITE de saída entre a resposta e o próximo uso da porta de relay. Os três identificadores SIP/NG de cada diálogo são distintos.

| Classe | INVITE SIP ingresso/saída | BYE SIP ingresso/saída | Atraso de encaminhamento | SIP 408 ao originador | Oferta / resposta / deleção NG |
| --- | --- | --- | ---: | --- | --- |
| Bridge | 1553387 / 1554205 | 1597484 / 1597486 | 0,164 ms | 1944521 em 30,148 s | 23299–23300 / 23318–23321 / 29191–29192 |
| Bridge | 1554106 / 1555447 | 1598636 / 1598637 | 0,234 ms | 1944523 em 30,053 s | 23313–23316 / 23335–23336 / 29195–29196 |
| Transcoding | 1553650 / 1554401 | 1597612 / 1597613 | 0,079 ms | 1944522 em 30,145 s | 23301–23303 / 23325–23326 / 29193–29194 |

Em cada diálogo, a captura contém cinco envios do BYE pelo originador e dez envios do BYE pelo SBC em direção ao receptor. A perna de saída ficou sem resposta ao BYE na captura. Os três retornos SIP 408 precederam os pedidos NG `delete` por 0,019–0,175 ms. O RTPengine respondeu `ok` às três deleções em 0,155–0,230 ms. A falha observada ocorreu na transação SIP da perna de saída. A deleção NG respondeu após o timeout SIP.

## Reprodução do receptor SIPp

Antes dos BYEs, os três receptores retransmitiram o 200 do INVITE e viram dois ACKs. Os pares de quadros foram 1558819/1560274, 1560173/1561305 e 1559607/1560397. Call-ID, CSeq e tags permaneceram iguais em cada par. A branch Via mudou. Dois controles próximos do mesmo PCAP, um Bridge e um transcoding, tiveram um ACK na perna de saída e devolveram SIP 200 ao BYE.

O mesmo binário SIPp 3.7.7 da campanha foi executado sob a trava do laboratório, em namespace com apenas loopback. Cada tentativa criou um diálogo com a fixture retida e enviou INVITE, ACK, uma segunda mensagem quando aplicável, e BYE. A segunda mensagem foi enviada 90 ms depois do ACK e 200 ms antes do BYE. Os cenários originais foram identificados pelos hashes `643631b9bd1eb4a69d7116ce01457b98358b20e75d5d6f931eaed218139df9ba` (PCMA) e `f402724bdc4915aa58d527cae185c7d834443a8d3421e654c1bd3f315e42f5a6` (G.729).

| Sequência após INVITE/200 | PCMA original | G.729 original | Cenário ajustado, ambas as classes |
| --- | --- | --- | --- |
| ACK único, BYE | SIP 200 ao BYE | — | SIP 200 ao BYE |
| Dois ACKs com a mesma branch, BYE | SIP 200 ao BYE | — | SIP 200 ao BYE |
| Dois ACKs com branches distintas, BYE | SIPp 1, sem resposta ao BYE | SIPp 1, sem resposta ao BYE | SIP 200 ao BYE |
| ACK, OPTIONS inesperado, BYE | — | — | SIPp 1, sem resposta ao BYE |

O gerador misto passa a inserir `<recv request="ACK" optional="true" advance_state="false"/>` antes do BYE obrigatório nas duas cópias UAS. O ACK inicial segue obrigatório. O mesmo mecanismo já consta nas fixtures da campanha legada. Os hashes do ajuste testado são `b2f5cd6a194d6349d99d218ab759aa6d37b30712f308190750b988a75ded6091` (PCMA) e `6175d6ac52e1c4b5c993d21b318650ab8b992e84f7915d0dac23d85c8a4852e5` (G.729).

A reprodução sustenta a explicação de uma limitação do cenário receptor para os três timeouts. A rodada histórica permanece reprovada, inclusive pelos pacotes de mídia ausentes. Ainda é preciso qualificar, com a fixture ajustada e telemetria de bancada, a equivalência de carga RC.2 a 28 CAPS.

## Canários no Perfil F corrigido

A suíte instrumental foi reproduzida em `/var/tmp/lf-a.baMAFgox/reference`. O SHA-256 de `MANIFEST.sha256` é `ca2312b5fe1d7f56574a8350eeb319a4da22732bc3f6ecbc48a8741d972a1725`. As únicas mudanças de conteúdo da suíte foram as linhas de ACK opcional nos dois XMLs.

| Perfil, 1+1 CAPS por 10 s | Diretório da rodada | SHA-256 de `result.json` | Resultado |
| --- | --- | --- | --- |
| Standard RC.2 | `/var/tmp/lf.fwUR2sl8/luminor-p7-native.okpY0kLU/1-individual` | `b07d61d841e11c8beec219e9178a060f9f1d1f536e45680a8a0b33f5e3ba97fd` | 20 chamadas, zero falhas e zero sessões residuais |
| Luminor RC.2 | `/var/tmp/lf.uJBqeI2u/luminor-p7-native.d1jeI12w/1-individual` | `efee7673b9f0235260282625ec3356be7a8b198bdc71c55c28914234d3bf3c7d` | 20 chamadas, zero falhas e zero sessões residuais |

O executor verificou os mapeamentos da biblioteca selecionada, mídia bidirecional e observabilidade nos dois canários.

## Controle corrigido a 28 CAPS

O Standard RC.2 corrigido concluiu 8.400 chamadas, registrou 42.000 marcos CDR e mensagens Ladder, e drenou as sessões após 300 s a 14+14 CAPS. Foram observados 3.360.000 pacotes de mídia sem descartes. A auditoria contou 4.200 diálogos com ACK e 4.200 respostas 200 a BYE na perna de saída por classe. A captura dessa rodada teve zero diálogos com ACKs de branches Via distintas. A reprodução forçada em loopback é a evidência do cenário corrigido com ACK repetido.

A auditoria interna correlacionou 8.400 chamadas e mediu p50 de 1,298 ms, p95 de 3,855 ms e p99 de 23,497 ms. O p99 foi 22,419 ms em Bridge e 23,646 ms em transcoding. A rodada reprovou no gate de 5 ms. CPU do slice de 198,441 s, 991.965.184 bytes de pico, 110 sessões no pico NG amostrado, zero throttling e 4.345 relatos EAGAIN no emissor de eventos. O SHA-256 de `result.json` é `1133d83b5c243e25023845e6b7b99883dd405fe22085d5d5e6a61477129dcc23`.

| Intervalo UTC | Steal vCPU 0 / 1 do SBC | Iowait vCPU 2 do PostgreSQL | Uso vCPU 3 do gerador |
| --- | ---: | ---: | ---: |
| 20:57:24–20:58:24 | 3,1 / 3,1% | 21,2% | 16,2% |
| 20:58:24–20:59:25 | 7,7 / 7,7% | 27,7% | 16,4% |
| 20:59:25–21:00:25 | 22,4 / 22,2% | 32,4% | 13,6% |

A rodada está em `/var/tmp/lf.1meL68l9/luminor-p7-native.fdPQjZle/1-individual`. As capturas têm hashes `98835d17c53b24c3f9913042b4e28393bd5090cccfe16b2ad2ba698cc3a6d249` (SIP/RTP) e `6e700a6237dc5f432904bbb3e13650a157afa3631b3744a7b993a53539caf984` (NG). As amostras de `/proc/stat` e RSS foram preservadas em `.work/profile-f-ack-fdPQjZle-cpu.txt`. A variação de agendamento e I/O impede usar este resultado como controle de eficiência. O Luminor corrigido permanece qualificado no canário. O braço de carga aguarda um controle corrigido que cumpra o gate.

### Segunda janela corrigida a 28 CAPS

Em 27/12/2026, o preflight conferiu o kernel `6.12.118+deb13-amd64`, quatro vCPUs, 8.958 MiB disponíveis e 7,55 GiB livres em disco. A bancada usou a suíte selada da fixture corrigida, o Standard RC.2 com mapeamento conferido na partida e na saída e o gerador retido. A observação anterior à carga mostrou steal abaixo de 1% nas vCPUs 0 e 1.

A repetição completou 4.200 chamadas Bridge e 4.200 de transcoding a 14+14 CAPS em 300 s, com pico NG amostrado de 102 sessões. O executor verificou 3.360.000 pacotes de mídia, zero descartes de captura, zero duplicações nas recepções, 40 janelas tonais aprovadas, 42.000 marcos CDR e mensagens Ladder e zero sessões residuais. O slice consumiu 197,020 s de CPU, com pico de 991.256.576 bytes e zero throttling. O journal recebeu 41.831 eventos com mídia ativa.

| Latência interna | p50, ms | p95, ms | p99, ms |
| --- | ---: | ---: | ---: |
| Bridge | 1,392 | 3,093 | 5,837 |
| Transcoding | 1,280 | 2,691 | 5,135 |
| Total | 1,330 | 2,911 | 5,424 |

O p99 excedeu o limite de 5 ms em ambas as classes e no agregado. O custo fica fora da comparação de eficiência. Entre 23:09:02 e 23:13:52 UTC, 28 intervalos completos tiveram steal médio de 8,08% e 8,04% nas vCPUs das engines, com máximos de 14,34% e 14,02%. O iowait médio na CPU do PostgreSQL foi 26,98%, com máximo de 32,53%. A CPU do gerador usou 17,98% em média no mesmo trecho, excluídos idle, iowait e steal. A rodada fica reprovada em latência e o braço Luminor de carga corrigido aguarda um controle aprovado com telemetria equivalente. [Caminhos e hashes](../EXECUTION_STATE.json)

A auditoria de cabeçalhos mediu p99 INVITE→200 de 9,215 ms em Bridge e 8,515 ms em transcoding. Nos três recortes RTP, os fluxos completos não tiveram perda de sequência, duplicação ou reordenação. O maior p99 de jitter por fluxo foi de 5,102 ms no ingresso e 5,132 ms no egresso de Bridge, e 6,548 ms no ingresso e 1,759 ms no egresso de transcoding. O atraso de encaminhamento Bridge p99 foi de 0,619 ms no sentido do chamador e 0,448 ms no sentido do receptor, usando a direção de origem do pacote como referência. [Relatório de cabeçalhos](../EXECUTION_STATE.json)

### Preflight de retomada

Em 28/12/2026 às 02:17 UTC, o preflight sem carga aprovou os hashes da suíte Standard RC.2 corrigida e o orçamento do executor para 14+14 CAPS por 300 s. O host tinha kernel `6.12.118+deb13-amd64`, quatro vCPUs, 8.952 MiB de RAM disponível e 5,86 GiB livres em `/var/tmp` com o volume a 97% de uso. Após a drenagem da janela Bridge no Ryzen, o canário Standard em 1+1 CAPS por 10 s passou no executor. O controle de 300 s iniciou às 02:50 UTC com coleta passiva de CPU por vCPU. A aprovação depende de mídia, latência, CDR, drenagem e margem do gerador. [Evidências](../EXECUTION_STATE.json)

### Terceira janela corrigida a 28 CAPS

O controle Standard RC.2 manteve a biblioteca Reference no início e no fim. Completou 4.200 chamadas Bridge e 4.200 de transcoding a 14+14 CAPS em 300 s, com 102 sessões no pico NG amostrado e drenagem a zero. O executor confirmou 3.360.000 registros de mídia sem descartes, 40 janelas tonais aprovadas e 42.000 marcos CDR. O slice consumiu 189,491 s de CPU e atingiu 988.106.752 bytes de memória, com zero throttling. [Artefatos](../EXECUTION_STATE.json)

| Latência interna | p50, ms | p95, ms | p99, ms |
| --- | ---: | ---: | ---: |
| Bridge | 1,296 | 2,707 | 4,979 |
| Transcoding | 1,176 | 2,576 | 5,049 |
| Total | 1,230 | 2,660 | 5,047 |

O transcoding e o total excederam o gate de 5 ms. Os 29 intervalos completos de CPU entre 02:50:33 e 02:55:23 UTC registraram steal médio de 6,36% e 6,43% nas vCPUs do SBC, com máximos de 17,05% e 17,28%. A CPU do PostgreSQL registrou 24,66% de iowait médio. O gerador usou 18,45% da sua vCPU em média, excluídos idle, iowait e steal. A comparação de eficiência continua pendente de um controle que passe no mesmo orçamento e no mesmo limite de qualidade. [Artefatos](../EXECUTION_STATE.json)

O replay de cabeçalhos verificou p99 INVITE→200 de 7,445 ms em Bridge e 7,292 ms em transcoding. Nos fluxos completos dos três recortes, não houve perda de sequência, duplicação ou reordenação. O maior p99 de jitter por fluxo em Bridge foi de 9,129 ms no ingresso e 9,922 ms no egresso. Em transcoding, foi de 10,865 ms no ingresso e 3,616 ms no egresso. O atraso de encaminhamento Bridge teve p99 de 2,668 ms na ida e 1,206 ms na volta. [Artefatos](../EXECUTION_STATE.json)

O refinamento em 13+13 CAPS passou no preflight sem carga às 03:01 UTC. A Hostinger tinha 4,08 GiB livres em `/var/tmp` e 8.026 MiB de RAM disponível. A execução Standard neste degrau e uma eventual rodada Luminor devem conferir novamente o orçamento de disco. [Evidências](../EXECUTION_STATE.json)

### Controle corrigido a 26 CAPS

O Standard RC.2 passou em 13+13 CAPS por 300 s. Completou 3.900 chamadas por classe, com pico NG de 98 sessões e drenagem a zero. O slice consumiu 160,302 s de CPU e atingiu 879,16 MiB de memória, com zero throttling. A biblioteca Reference `d710246a…` foi observada no início e no fim. Houve 3.120.000 registros de mídia, zero descartes de captura, 40 janelas tonais verificadas e 39.000 marcos CDR. O gerador registrou zero falhas e retransmissões.

| Latência interna | p50, ms | p95, ms | p99, ms |
| --- | ---: | ---: | ---: |
| Bridge | 1,155 | 2,412 | 4,640 |
| Transcoding | 0,978 | 2,100 | 4,635 |
| Total | 1,074 | 2,307 | 4,640 |

Em 29 intervalos completos ancorados no primeiro pacote da captura, o steal médio foi de 7,21% e 7,28% nas vCPUs do SBC, com máximos de 26,44% e 26,03%. A CPU do PostgreSQL registrou 22,72% de iowait em média. A vCPU do gerador registrou 14,46% de tempo em execução em média, excluídos idle, steal e iowait. O preflight do segundo braço passou às 03:16 UTC com 2.627.692 KiB livres em disco e 8.940 MiB de RAM disponível. [Hashes e resultados](../EXECUTION_STATE.json)

### Luminor corrigido na mesma oferta de 26 CAPS

O Luminor RC.2 completou 3.900 chamadas por classe, com pico NG de 96 sessões, 3.120.000 registros de mídia, 40 janelas tonais aprovadas, 39.000 marcos CDR, zero descartes de captura e zero resíduos. O processo manteve o executável RTPengine `79c51373…` e mapeou a biblioteca Optimized `0e681d98…` no início e no fim. O campo de variante do executor permaneceu como `reference` porque a campanha reutilizou a mesma suíte. O mapa de memória identifica a biblioteca efetivamente carregada.

| Latência interna | p50, ms | p95, ms | p99, ms |
| --- | ---: | ---: | ---: |
| Bridge | 1,235 | 2,733 | 8,561 |
| Transcoding | 1,110 | 2,590 | 10,207 |
| Total | 1,179 | 2,665 | 9,373 |

O resultado reprovou o gate de p99 em ambas as classes e no agregado. O slice registrou 173,362 s de CPU e 880,08 MiB de memória, com zero throttling. O consumo de CPU foi 8,15% maior que o Standard nessa ordem, como observação diagnóstica. O steal médio nas CPUs do SBC subiu para 8,32% e 8,45%, com máximos de 28,70% e 28,57%. O iowait médio da CPU do PostgreSQL foi de 25,96%, e a CPU do gerador ficou em 15,79% de execução, excluídos idle, steal e iowait. As duas janelas estabeleceram a mesma taxa e o segundo braço perdeu elegibilidade pela latência. O disco chegou a 986.788 KiB livres. Para as 7.800 chamadas, o preflight usa 512 MiB de margem, 1.039 MiB para a carga e 768 MiB para a captura, totalizando 2.319 MiB. A ordem inversa fica pendente de espaço para preservar a nova captura. [Hashes e resultados](../EXECUTION_STATE.json)

O replay de cabeçalhos verificou zero perda de sequência, duplicação e reordenação nos fluxos completos de ambos os braços. As latências de encaminhamento RTP são diagnósticas do Perfil F e usaram três recortes. Os p99 do RTP Bridge no Standard chegaram a 18,800 e 18,427 ms, com p95 abaixo de 1,2 ms. O p99 interno aprovado do Standard mede sinalização no percurso do SBC. A cauda de mídia amostral deve constar na avaliação de estabilidade.

| Métrica da captura | Standard Reference | Luminor Optimized |
| --- | ---: | ---: |
| SIP INVITE→200 p50/p95/p99 Bridge | 1,890 / 3,979 / 7,455 ms | 2,012 / 4,575 / 14,204 ms |
| SIP INVITE→200 p50/p95/p99 transcoding | 1,583 / 3,510 / 7,028 ms | 1,808 / 4,006 / 13,589 ms |
| RTP Bridge ida p50/p95/p99 | 0,044 / 0,889 / 18,800 ms | 0,034 / 0,162 / 0,361 ms |
| RTP Bridge volta p50/p95/p99 | 0,045 / 1,168 / 18,427 ms | 0,040 / 0,184 / 0,449 ms |
| Maior jitter p99 por fluxo em Bridge, ingresso / egresso | 11,959 / 16,626 ms | 7,539 / 7,536 ms |
| Maior jitter p99 por fluxo em transcoding, ingresso / egresso | 12,490 / 11,064 ms | 7,254 / 1,429 ms |

Após a drenagem, às 03:29 UTC, o volume tinha 962.380 KiB livres. Aguardam espaço a ordem inversa e a comparação prolongada. Os artefatos da rodada permanecem preservados.

### Repetição Optimized com steal elevado

Em 28/12, quatro PCAPs históricos foram arquivados em E: com SHA-256 verificado em ambos os lados. A remoção autorizada dos quatro arquivos remotos liberou 2.638.836 KiB, deixando 3.610.908 KiB livres. O primeiro braço da ordem inversa foi executado na mesma suíte corrigida, com Luminor RC.2 Optimized, 13+13 CAPS e janela de 300 s. A verificação do executor cobriu o mapeamento da biblioteca no processo no início e no fim.

O SBC completo concluiu 3.900 chamadas por classe, sem falhas registradas pelo gerador. Houve pico de 99 sessões, 39.000 marcos CDR, drenagem a zero e 3.120.000 registros de mídia com zero descartes de captura. A CPU acumulada do slice foi de 248,168 s, com 922,77 MiB de memória de pico e zero throttling. Os 29 intervalos completos registraram steal médio de 23,68% e 23,67% nas duas vCPUs do SBC e máximos de 42,01% e 41,66%. A vCPU do PostgreSQL apresentou iowait médio de 31,16%.

| Métrica | Bridge | Transcoding |
| --- | ---: | ---: |
| Latência SIP/NG interna p50/p95/p99 | 1,850 / 7,178 / 18,551 ms | 1,714 / 7,038 / 18,181 ms |
| Latência SIP INVITE→200 p50/p95/p99 | 3,306 / 12,972 / 29,193 ms | 3,051 / 11,575 / 29,015 ms |
| Maior jitter p99 por fluxo, ingresso / egresso | 7,864 / 7,877 ms | 6,210 / 2,301 ms |

O replay amostral encontrou zero perda de sequência, duplicação e reordenação nos fluxos completos em ambas as direções. Os p99 de encaminhamento do Bridge ficaram em 2,275 e 3,788 ms. O gate suplementar de 5 ms para o p99 interno reprovou ambas as classes e o agregado de 18,307 ms. A reprovação pertence à rodada observada. O steal do SBC, acima dos 7,21% e 7,28% do Standard histórico, impede atribuir o delta à engine. O controle da ordem inversa foi bloqueado pelo preflight de disco com 1.945.000 KiB livres frente aos 2.319 MiB exigidos. [Manifestos e hashes](../EXECUTION_STATE.json)

### Controle Standard na ordem inversa

A autorização seguinte permitiu arquivar o PCAP Optimized recém-gerado e retirar apenas esse arquivo remoto depois da verificação do SHA-256 nos dois lados. O espaço disponível subiu de 1.945.000 para 2.580.272 KiB. O preflight oficial passou e o Standard Reference rodou no mesmo Perfil F corrigido, com 13+13 CAPS durante 300 s, o mesmo orçamento de duas vCPUs do SBC e a biblioteca Reference verificada pelo executor.

O Standard concluiu 3.900 chamadas por classe, sem falhas registradas pelo gerador. O pico foi de 98 sessões, com zero resíduos e 39.000 marcos CDR. Os 3.120.000 registros de mídia foram capturados sem descarte no kernel. O slice acumulou 205,058 s de CPU e 891,89 MiB de memória de pico, sem throttling.

| Métrica | Optimized | Standard na ordem inversa |
| --- | ---: | ---: |
| SIP/NG p99 Bridge | 18,551 ms | 10,630 ms |
| SIP/NG p99 transcoding | 18,181 ms | 8,329 ms |
| SIP/NG p99 total | 18,307 ms | 9,322 ms |
| SIP INVITE→200 p99 Bridge / transcoding | 29,193 / 29,015 ms | 16,573 / 13,635 ms |
| RTP Bridge p99 ida / volta | 2,275 / 3,788 ms | 0,945 / 0,861 ms |
| Jitter p99 máximo Bridge, ingresso / egresso | 7,864 / 7,877 ms | 6,710 / 6,761 ms |
| Jitter p99 máximo transcoding, ingresso / egresso | 6,210 / 2,301 ms | 7,980 / 1,686 ms |
| Steal médio nas vCPUs do SBC | 23,68% / 23,67% | 16,04% / 16,00% |
| Iowait médio na vCPU do PostgreSQL | 31,16% | 31,04% |

O replay amostral do Standard confirmou zero perda de sequência, duplicação e reordenação nos fluxos completos. Ambos os braços da ordem inversa reprovaram o limite interno de 5 ms. O steal foi elevado e variou entre os braços. A ordem inversa é inconclusiva para atribuição de diferença à engine e fica fora do ranking de eficiência. O Standard permanece como referência aprovada da primeira ordem nesse perfil de oferta. A Hostinger ficou com 914.736 KiB livres após a drenagem. [Manifestos e hashes](../EXECUTION_STATE.json)

### Concentração da latência SIP na repetição Optimized

O [replay](../capacity/audit_profile_f_sip_steal.py) verificou o SHA-256 do PCAP privado e reproduziu a contagem de 3.900 chamadas por classe na perna de ingresso. O filtro aceita INVITE e sua resposta final 200 e associa a primeira ocorrência pelo Call-ID, CSeq e origem de laboratório. O p99 da captura foi de 29,194 ms em Bridge e 29,017 ms em transcoding. A diferença para a análise histórica ficou abaixo de 0,003 ms.

A junção por época atribuiu cada chamada ao intervalo de CPU que continha seu INVITE. As 29 janelas completas de cerca de 10 s cobriram 3.773 de 3.900 chamadas por classe, ou 96,7%. A cauda foi mais alta nas janelas de maior steal. Na tabela, cada p99 é calculado por janela e a coluna mostra a mediana dos sete p99 de cada grupo.

| Grupo | Mediana de steal do SBC | SIP p99 Bridge | SIP p99 transcoding |
| --- | ---: | ---: | ---: |
| Sete janelas de menor steal | 13,827% | 6,637 ms | 5,474 ms |
| Sete janelas de maior steal | 35,727% | 38,876 ms | 34,368 ms |
| Janela de maior steal | 41,836% | 124,120 ms | 154,532 ms |

A correlação de Pearson do steal com o p99 por janela foi de 0,729 em Bridge e 0,679 em transcoding. A correlação entre os p99 foi de 0,993. Excluir a janela de maior steal preservou a associação, com 0,692, 0,634 e 0,992, respectivamente. O iowait da CPU do PostgreSQL também acompanhou o steal, com correlação de 0,850. As séries são observacionais e não isolam o efeito do escalonamento, do I/O ou da engine.

O diagnóstico aponta pressão compartilhada no caminho SIP durante essa rodada. O p99 aqui é INVITE→200 na perna de ingresso. O gate interno SIP/NG de 5 ms continua sendo aplicado aos resultados da campanha. O braço Optimized permanece reprovado e a comparação de eficiência da ordem inversa permanece inconclusiva. Para decidir sobre a engine, é necessário um par no mesmo Perfil F com telemetria de host comparável e gates aprovados. [Agregados e hashes](hostinger-rc2-reverse-sip-steal.json)
