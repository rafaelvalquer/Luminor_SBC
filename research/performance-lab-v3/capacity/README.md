# P10 · Fronteira exploratória Bridge PCMA

O controle usa RTPengine com 32 pollers, um epoll, duas partições SIPp, 10 CAPS e 60 segundos de janela sustentada. As afinidades 16,18,20,22 e 24,26,28,30 preservam o orçamento visto no WSL2 para SBC e gerador. A CPU 14 fica com captura e controle. O WSL2 expõe grupos SMT, mas o vínculo com os domínios L3 físicos do Windows segue sem evidência.

Execute no Docker local com a imagem e o volume da triagem e a trava exclusiva compartilhada com as demais campanhas.

~~~powershell
pwsh -NoProfile -File research/performance-lab-v3/capacity/run_bridge_bracket.ps1
~~~

A primeira sequência é c1000, c1250 e c1500. O executor avança somente após aprovação exploratória do degrau anterior. As durações planejadas de rampa, janela e drenagem são 265,1, 315,1 e 365,1 segundos. A margem do executor adiciona 60 segundos ao timeout. Os dois controles históricos em c1000 duraram 271,370 e 278,952 segundos de parede e cobriram cerca de 59 segundos da janela de CPU.

Cada degrau preserva os três PCAPs e audita tamanho, SHA-256, duração, quatro pernas PCMA, ptime, descartes, p99 RTP por direção, atividade SIP e drenagem. A auditoria lê os JSONs e manifestos produzidos pelo executor. O teste offline do primeiro controle c1000 reprovou por p99 RTP, embora o executor o tenha marcado PASS. O segundo foi elegível. Sessões sem par e bordas de amostra aparecem na auditoria para limitar a interpretação à mídia observada.

As classes de ambiente, captura e gerador exigem correção ou repetição antes de atribuir uma falha ao SBC. Uma falha elegível delimita o próximo degrau a testar. Um PASS no maior degrau estabelece um piso exploratório. A decisão sobre capacidade exige verificação per-sessão, janelas mais longas, série independente de CAPS, cargas mistas e estabilidade previstas no plano.

## Primeiro degrau

O controle c1000 terminou em PASS_EXPLORATORIO com 1.652/1.652 chamadas, 10 CAPS, zero sessões NG residuais e 271,218 segundos de parede. RTPengine em 241,593% de um núcleo e RSS de pico SBC de 263,64 MiB. O SIP p99 ficou em 17,450 ms. O p99 RTP interno por sentido nas três amostras foi 1,835/1,697, 3,012/3,060 e 4,371/4,994 ms. A última amostra incluiu 331/293 pacotes sem par na borda e não estabelece continuidade integral. O processo SIPp mais ocupado usou 60,847% de um núcleo. O degrau c1250 segue na fila.

Dados em benchmarks/capacity-cps10/results/profiling/v3-p10-bridge-20261226-001543. SHA-256 de c1000.audit.json 61a5d0144afbcb7d6ee4eef29ba2481724babba6ebc45894cab7c3fb43f12eb. SHA-256 de result.json 95083b08e8bc9ac12c3bf6210cc34b9b446b5485c8a69f7697272cec51fc68e3.

## Falha de drenagem em c1250

O runtime original terminou a rodada c1250 em 321,127 s. Estabeleceu 1.902/1.902 chamadas a 10 CAPS, manteve 1.249,843 ativas em média, SIP p99 de 150,607 ms e p99 RTP interno entre 2,666 e 4,516 ms por direção. O RTPengine consumiu 261,187% de um núcleo e o SBC atingiu RSS de 283,14 MiB. O SIPp mais ocupado registrou 65,848% de um núcleo.

A consulta final listou 674 sessões. O RTPengine recebeu 1.902 offers, 1.902 answers e só 1.228 deletes. O log do relay teve intervalo de 8,123 s sem registrar requisição NG entre 03:25:49,942 e 03:25:58,065 UTC. O OpenSIPS registrou timeout às 03:25:54 e desabilitou o relay às 03:25:58. O PCAP registrou 82 BYEs e 82 respostas 200 por perna durante o intervalo, e 592 BYEs e 592 respostas 200 por perna depois. Os contadores UDP observados na netns durante as bordas ficaram com zero RcvbufErrors. Os dados mostram que SIP continuou concluindo diálogos durante o episódio. A causa da lacuna no NG segue unresolved.

O JSON original preserva INCONCLUSIVE. Após corrigir P0.5 para classificar o resíduo positivo como FAIL, o replay do mesmo JSON reprova por 674 sessões observadas. A correção mantém INCONCLUSIVE se a drenagem estiver ausente e a rotina de replay conserva o artefato original. A carga permanece fora da qualificação. A repetição instrumentada em c1250 mede filas NG por socket e cronologia de cookies antes de qualquer subida para c1500.

Dados originais em benchmarks/capacity-cps10/results/profiling/v3-p10-bridge-20261226-002112. SHA-256 de result.json 7d068558f3b93eb0296d91981e5dc51af8e4b9e8bbb85165d858a563390f4ce5. SHA-256 de c1250.audit.json 99b48251add5c5dee70473f887265aa26c4f0366d449ac28ec060d2f08079363.

## Repetição instrumentada em c1250

A segunda rodada teve PASS_EXPLORATORIO, 1.902/1.902 a 10 CAPS, média ativa 1.250,017, zero sessões residuais e 321,413 s de parede. RTPengine em 278,424% de um núcleo, RSS SBC de 280,89 MiB, SIP p99 de 49,926 ms e p99 RTP interno até 3,073 ms por direção. Os três PCAPs RTP e o PCAP SIP passaram na auditoria de hashes, janela, cadência e descartes. A carga de instrumentação impede uma comparação de eficiência direta com a primeira rodada.

A captura NG tem 12.068 datagramas, 1.902 offers, answers e deletes com resposta, zero descartes do tcpdump e nenhuma resposta sem cookie correspondente. O p99 de offer, answer e delete foi 42,141 / 1,776 / 63,296 ms. O delete mais lento teve 389,642 ms. O maior Recv-Q observado no socket NG do relay foi de 1.280 bytes em amostras de aproximadamente 250 ms, com buffer de 212.992 e zero descartes observados. A falha de drenagem continua intermitente, com um FAIL e um PASS exploratório no patamar. O próximo ensaio usa c1125 para medir a região entre c1000 estável nas rodadas elegíveis e c1250 intermitente.

Dados em .work/p10-c1250-ng-20261226-002952. Os cinco hashes do observador conferiram. SHA-256 de ng.pcap 3f1d4f03eae4dbc4874c8922dc46baa5a3771e5f92b98532c6564bd1929d4086. SHA-256 de result.json 8a23e00ab4033acba7acaa14fe31ae15f72cc003dc8b057da3b43b6baf41c303.

## Correlação dos BYEs com NG em c1250

O [replay SIP/NG](../opensips/audit_sip_ng_teardown.py) confirmou os vínculos recíprocos das pernas pelo cabeçalho `X-Luminor-Inbound-Call-ID`. Associou o diálogo ao ID NG usando as duas tuplas de IP e porta do peer e porta local do relay, extraídas dos SDPs e dos eventos `Confirmed peer address`. Restringiu os eventos à vida do diálogo e deduplicou retransmissões pelo identificador da transação. As duas capturas conferiram com os hashes registrados e o tcpdump reportou zero descartes.

| Rodada | Diálogos com BYE/200 nas duas pernas | Vínculos NG únicos | Com DELETE recebido pelo RTPengine | Sem DELETE recebido |
| --- | ---: | ---: | ---: | ---: |
| Falha | 1.902 | 1.902 | 1.228 | 674 |
| Repetição instrumentada | 1.902 | 1.902 | 1.902 | 0 |

Na falha, 82 das 674 sessões tiveram o primeiro BYE durante a lacuna NG de 8,123 s e 592 após ela. O hash desses 674 IDs coincide com o conjunto com answer e sem delete no log. Na repetição, a captura NG também confirmou as 1.902 respostas de delete. A rodada com falha guarda a captura SIP e o log do receptor NG, de modo que o replay localiza a lacuna antes da recepção pelo RTPengine. A origem do timeout inicial e o destino de eventuais datagramas do OpenSIPS exigem captura NG na reprodução.

Na falha, os quadros SIP 8597 e 8599 ligam um diálogo residual e os quadros 18233/18440 e 18276/18303 confirmam BYE/200 nas duas pernas. Os relatórios em `.work/c1250-fail-sip-ng-teardown.json` e `.work/c1250-control-sip-ng-teardown.json` têm SHA-256 `a8027f4a63b7bad9ce2d88fd967ae75b33f27f3049d599f3ef567dada4be140b` e `900d6da0eacf6166a4eed5373dfca78d55e634fa820ad3ffb8cda116254e421b`.

### Janela de desativação e preparo da captura

Na falha c1250, o OpenSIPS registrou timeout às 03:25:54 UTC e desativação às 03:25:58, com resolução de um segundo. O último BYE entrou às 03:26:57,250927, cerca de 58–59 s após a desativação. O arquivo efetivo de configuração define o socket NG e omite `rtpengine_disable_tout`. A cópia local do fonte 3.6.10 define 60 s. Esse valor é compatível com a ausência de DELETE até o fim da drenagem. O resultado histórico guardou o hash do executável OpenSIPS e deixou o módulo carregado sem identificação. As consultas de ping e inventário ao fim vieram de portas diferentes das que enviaram DELETEs durante a carga e não demonstram reativação pelo OpenSIPS.

O executor agora registra o SHA-256 do `rtpengine.so` depois de conferir caminho, dispositivo e inode do mapeamento do processo. No canário WSL2 o módulo mapeado teve SHA-256 `bd7c0905ff968eda013a856676ab2d81fd2b45a914dd1f21bc758dd5e11fd116`. Identificar esse módulo no canário não retroage ao ensaio histórico.

O canário Bridge c16 valida a captura simultânea com namespaces privados, saídas temporárias em RAM e cópia final para o volume de evidências. Na rodada inicial, 46/46 chamadas completaram as duas pernas e receberam 46 respostas de DELETE, sem sessões residuais. A classificação foi `GENERATOR_LIMITED` com SIPp compartilhando uma CPU lógica. As capturas SIP e NG reportaram zero descartes. O primeiro ensaio de preparação parou antes de gerar chamadas porque o tcpdump não conseguiu alterar o dono do PCAP no disco montado do Windows.

Os dados estão em `.work/wsl-bridge-diagnostic-20261226-020112`. O replay correlacionou os 46 IDs às duas pernas SIP e a captura NG verificou 328 datagramas sem respostas órfãs. O próximo teste do gerador precisa separar CPUs lógicas por papel e comprovar margem antes de repetir c1250 nesse ambiente.

O modo `split` repetiu c16 e 4 CAPS com UAC nas CPUs lógicas 1–2, UAS nas 3–4 e captura na 5. Os 46 diálogos e DELETEs foram verificados e não houve descartes no PCAP NG nem sessões residuais. A média agregada caiu para 50,499% da reserva de quatro CPUs, mas cada processo SIPp usou 100,999% de uma CPU, acima do gate de 95%. As CPUs lógicas 1 e 3 ficaram em 100%, enquanto 2 e 4 ficaram abaixo de 2%. O resultado segue `GENERATOR_LIMITED`. Esta rodada mudou também a reserva e a CPU de captura. Uma comparação causal da separação exige manter a mesma reserva e a mesma CPU de captura nas duas configurações.

A repetição `split` com amostragem por thread confirmou 46/46 chamadas e DELETEs. Em cinco amostras cobrindo 4,0 dos 5 s planejados, as threads líderes do UAC e UAS usaram aproximadamente 100% de uma CPU cada. As auxiliares usaram 0,988% e 0,930%, respectivamente. As máscaras efetivas por thread corresponderam ao plano. O maior delta de espera registrado foi 0,094 ms. O diagnóstico localiza o custo nas threads líderes do SIPp. Para confirmar o caminho quente, falta perfil por função ou syscall. Os artefatos estão em `.work/wsl-bridge-split-20261226-021146` e `.work/wsl-bridge-sipp-tasks-20261226-021545`.

Nas janelas sustentadas históricas c1250, a CPU agregada do SIPp foi 64,233% da reserva na falha e 67,017% na repetição. As maiores médias por processo foram 65,848% e 68,881% de uma CPU. O intervalo do sampler que cobre 8,108 s em torno da lacuna NG da falha registrou 43,755% da reserva e 44,279% no maior processo. A baixa resolução de amostragem nesse trecho limita a avaliação de picos dentro do intervalo.

```bash
bash research/performance-lab-v3/capacity/run_local_bridge_diagnostic.sh /lab/runtime /lab/evidence/c16
bash research/performance-lab-v3/capacity/run_local_bridge_diagnostic.sh /lab/runtime /lab/evidence/c16-split split
python3 -B research/performance-lab-v3/capacity/analyze_sipp_tasks.py /lab/evidence/c16-split/bridge
```

### Entrada interativa do SIPp no WSL2

O cenário direto c16 manteve as afinidades, os codecs, 4 CAPS e a mesma build SIPp v3.7.3 da prova Bridge. Mesmo sem OpenSIPS ou RTPengine, as threads líderes do UAC e UAS consumiram aproximadamente uma CPU cada. O teste direto concluiu 46/46 chamadas, com `limit_cause=generator` apesar do PASS funcional.

Ao adicionar apenas `-nostdin` ao SIPp do mesmo cenário, o maior processo passou de 100,754% para 1,750% de uma CPU no direto e de 101,001% para 1,750% no Bridge. A janela observada teve 4,0 s em ambos os pares. As rodadas com a opção preservaram 16 chamadas ativas e 46/46 completadas. O Bridge obteve PASS do executor, 46 DELETEs com resposta, zero sessões residuais e zero descartes nas capturas. A opção é explícita e mantém a configuração histórica dos demais executores.

O diagnóstico separado com `strace -f -c` contou 209.665/215.306 chamadas a `epoll_wait` no UAC/UAS com stdin e 13.483/14.015 com `-nostdin`. O trace agrega threads e a vida inteira de cada processo e altera o escalonamento. A redução de CPU vem das execuções sem tracer. O fonte dessa versão registra stdin no polling quando a entrada interativa está habilitada. A comparação demonstra o efeito da opção neste canário WSL2. [Fonte SIPp v3.7.3](https://raw.githubusercontent.com/SIPp/sipp/v3.7.3/src/socket.cpp)

Evidências nas pastas `.work/wsl-sipp-direct-20261226-022018`, `.work/wsl-sipp-split-no-stdin-20261226-022354` e `.work/wsl-sipp-direct-no-stdin-20261226-022354`. Os resumos de syscall estão em `.work/wsl-sipp-syscalls-20261226-022224/direct` e `.work/wsl-sipp-direct-syscalls-no-stdin-20261226-022354/direct`. O tracer Debian 6.13 e libunwind8 foram extraídos no workspace e conferidos pelos SHA-256 oficiais. [strace amd64](https://packages.debian.org/trixie/amd64/strace/download) · [libunwind8 amd64](https://packages.debian.org/trixie/amd64/libunwind8/download)

### c128 com captura simultânea no WSL2

O gerador direto e o Bridge usaram SIPp com `-nostdin`, 10 CAPS, um shard, PCMA e 20 s sustentados, com 19 s cobertos pelas amostras de CPU. As duas rodadas estabeleceram e completaram 380/380 chamadas, com 128 ativas na janela e sem retransmissão SIP. O maior processo SIPp usou 6,895% de uma CPU no direto e 7,632% no Bridge. O Bridge usou quatro pollers em um epoll e uma CPU lógica para o SBC.

O p99 SIP foi de 0,345 ms no direto e 14,859 ms no Bridge. O p99 interno RTP amostral do Bridge foi de 0,287 ms na ida e 0,283 ms na volta. O replay do PCAP RTP encontrou 18.960 pares PCMA com payload idêntico e oito ocorrências sem par nas bordas. O PCAP NG teve 2.410 datagramas, com 380 DELETEs respondidos e zero descartes de captura. O replay SIP/NG vinculou as 380 sessões e confirmou BYE/200 nas duas pernas, com zero sessões residuais.

```bash
bash research/performance-lab-v3/capacity/run_local_bridge_diagnostic.sh /lab/runtime /lab/evidence/c128-direct direct-no-stdin c128
bash research/performance-lab-v3/capacity/run_local_bridge_diagnostic.sh /lab/runtime /lab/evidence/c128-bridge split-no-stdin c128
```

Os relatórios estão em `.work/wsl-c128-direct-20261226-022739/direct/result.json` e `.work/wsl-c128-bridge-20261226-022739/bridge/result.json`, com SHA-256 `e646bb6fd8c221ced90767c25cdaa3ed5cd4aa50ef86ebbb7daa4665b17f05ca` e `5e16abb2f792551d8ef21ef9458eafff7660ee8d3ede73d3222cd865a9a84dca`.

O resultado verifica o caminho de instrumentação local até c128. O diagnóstico c1250 exige quatro CPUs lógicas para o SBC, quatro para o gerador, dois shards, configuração RTPengine 32/1, três amostras RTP e capturas SIP e NG completas na mesma execução. Reserve pelo menos 400 MiB tanto no tmpfs quanto no destino e preserve os artefatos mesmo quando a rodada atingir o timeout externo.

### Diagnóstico c1250 no WSL2

O perfil `c1250` confere o cpuset e registra os grupos SMT das CPUs lógicas. Usa `16,18,20,22` para o SBC, `24,26,28,30` como reserva comum dos dois papéis SIPp e `14` para a captura. O supervisor externo copia a saída do tmpfs mesmo quando o namespace de teste sai com erro ou timeout. O prazo de cada execução é de 660 s.

O gerador direto completou 1.902/1.902 chamadas com 1.250 ativas a 10 CAPS. O maior SIPp atingiu 48,797% de uma CPU, e o conjunto consumiu 48,246% das quatro CPUs reservadas. O SIPp UAS do shard 0 retornou o aviso interno de mídia `rc=-3`. O PCAP RTP de 34.893.554 bytes foi analisado pelo executor e descartado pelo limite de retenção de 20 MiB. O relatório conserva 75.474/76.237 pacotes PCMA na amostra e a captura reportou zero descartes. A limitação impede reauditar a amostra direta. O Bridge preserva suas três amostras RTP.

```bash
bash research/performance-lab-v3/capacity/run_local_bridge_diagnostic.sh /lab/runtime /lab/evidence/c1250-direct direct-no-stdin c1250
bash research/performance-lab-v3/capacity/run_local_bridge_diagnostic.sh /lab/runtime /lab/evidence/c1250-bridge bridge-no-stdin c1250
```

Relatório direto em `.work/wsl-c1250-direct-20261226-023317/direct/result.json`, SHA-256 `41528d6aa7b2db790e1280ef4bca14f64d22338785ae0d03f7f33ec1db50db0c`.

O Bridge completou 1.902/1.902 chamadas a 10 CAPS, sustentou 1.250 simultâneas na janela de 60 s e terminou sem sessões residuais. O executor e o auditor do bracket classificaram a rodada como PASS e PASS_EXPLORATORIO, respectivamente. Em 59 s medidos, SIPp usou 48,030% da reserva e o RTPengine consumiu 198,933% de uma CPU lógica. RSS de pico do SBC de 270,41 MiB, p99 SIP de 7,530 ms e p99 RTP interno de 1,810/1,660, 2,092/1,761 e 1,913/1,758 ms nas três janelas, em ida/volta. O aviso interno de mídia também apareceu no Bridge.

A captura NG reteve 12.071 datagramas e zero descartes. Os 1.902 offers, answers e deletes receberam resposta, sem tentativas adicionais de delete. O p99 do delete foi de 0,344 ms. Cinco sondas ping sem resposta ocorreram antes ou depois da carga. A fila NG máxima observada no relay foi de 896 bytes, com zero descartes por socket. O replay SIP/NG confirmou BYE/200 nas duas pernas de todos os 1.902 diálogos. A auditoria independente dos três PCAPs RTP verificou 543.202 pares PCMA com payload idêntico, sem lacunas entre os pares observados. Das 576 ocorrências sem par, 140 ficaram nas bordas e 436 em SSRCs sem par verificado.

Artefatos em `.work/wsl-c1250-bridge-20261226-024119`. SHA-256 de `bridge/result.json` `0ec2ef7092653802e5bdb66393803647b27b5b4d0c6eefdcb9a3d86268c60c61`, de `bracket-audited.json` `23875feb2dfce44f682fd6a7e87209d1c2aaf2f3a1a03e4a28f574d51b2ee7c9` e de `ng/ng.pcap` `96763cce3f27d46c03d0adc0933e1a4d1235430d5673aa44203c8389ac3724b5`. A falha histórica segue intermitente e não reapareceu nesta rodada. A comparação de eficiência com a rodada histórica exige execução pareada no mesmo ambiente e com as mesmas opções do gerador.

### Repetição com a mesma configuração

A repetição manteve os argumentos, as afinidades, os hashes dos binários, o módulo `rtpengine.so` carregado e a configuração OpenSIPS. O bracket voltou a classificar como `PASS_EXPLORATORIO`. Foram 1.902/1.902 chamadas a 10 CAPS durante o ciclo completo, 1.250 simultâneas na janela e zero resíduos na drenagem. Os 1.902 DELETEs receberam resposta sem novas tentativas. O p99 de DELETE foi 0,424 ms e o SIP p99 de 6,723 ms. As três amostras RTP deram p99 interno de 0,537/0,541, 1,042/1,071 e 0,526/0,573 ms em ida/volta. A auditoria confirmou 542.673 pares PCMA sem alteração de payload e nenhuma lacuna interior na amostra, com 45 ocorrências de borda e 295 em SSRCs sem par.

Em 59 s cobertos por rodada, o RTPengine passou de 198,933% para 248,186% de uma CPU lógica, aumento relativo de 24,76% sem alteração deliberada no ensaio. O SIPp também passou de 48,030% para 61,296% da reserva, e o contador de trocas de contexto da máquina virtual passou de 192.392 para 271.450 por segundo. A frequência visível no WSL saiu idêntica. Os contadores disponíveis não permitem atribuir a variação a uma causa. As duas rodadas verificam a drenagem nessa configuração, e a falha histórica segue intermitente.

Artefatos em `.work/wsl-c1250-repeat-20261226-025000`. SHA-256 de `bridge/result.json` `733e7cb7ddf5e20ac08a0094755a7c202637ac3e57c07ae912e0570dfbbf50e6`, de `ng/ng.pcap` `e3c98f2e33c87e22c0bab7ede9c79a3797920c947081848a18e1eaa60b1ee730` e de `bracket-audited.json` `6a871fb5c2874f41c0a1ed53c48cfa8a9a8b5a7808f75bc1acd24703cc4139b9`.

## Degrau intermediário c1125

O controle c1125 concluiu 1.777/1.777, com 10 CAPS, média ativa de 1.124,777 e zero sessões residuais. O SIP p99 foi 415,429 ms, acima de 200 ms, com zero descartes do PCAP SIP. RTPengine em 205,661% de um núcleo e RSS SBC de 274,14 MiB. A primeira captura RTP não confirmou prontidão em três segundos e o executor registrou INVALID_MEASUREMENT. Entre as duas amostras conservadas, a segunda da janela teve p99 interno de 9,075 ms no pior sentido e a terceira de 4,907 ms. O degrau segue fora da faixa qualificada.

Dados em benchmarks/capacity-cps10/results/profiling/v3-p10-bridge-20261226-003823. O log vazio da primeira captura deixa a causa da falha de prontidão em aberto. O reensaio deve registrar o estado do coletor, sua hora de início e a prontidão antes da janela, preservando os mesmos gates de carga e qualidade.

### Decomposição do setup SIP

O replay conciliou 1.652 diálogos c1000 e 1.777 c1125 com as duas pernas SIP, BYE/200 e eventos NG. O vínculo SIP usa o cabeçalho recíproco `X-Luminor-Inbound-Call-ID`. O vínculo ao log NG usa as tuplas SDP das duas pernas e a identidade do relay durante a vida do diálogo. Os PCAPs conferiram com o SHA-256 publicado e com o registro de zero descartes do tcpdump.

| Perfil | SIP p99 completo | SIP p99 sustentado | INVITE de entrada → INVITE de saída p99 sustentado | INVITE de saída → 200 do destino p99 sustentado | Primeiro `100 Trying` p99 completo |
| --- | ---: | ---: | ---: | ---: | ---: |
| c1000 | 17,450 ms | 17,450 ms | 10,177 ms | 0,777 ms | 3,974 ms |
| c1125 | 415,429 ms | 446,410 ms | 443,704 ms | 1,005 ms | 343,781 ms |

No c1125, 41 chamadas passaram de 200 ms, das quais 29 entre os 600 INVITEs da janela sustentada. Em 39 das 41, o maior intervalo SIP foi anterior ao INVITE de saída. Com os eventos NG da mesma chamada, o maior intervalo foi anterior ao recebimento do OFFER em 29, entre o recebimento e a resposta do OFFER em dez e entre o recebimento e a resposta do ANSWER em duas. Esses intervalos descrevem eventos registrados. O tempo entre eventos NG inclui esperas de processamento e escalonamento.

Na chamada mais lenta, quadros SIP 7887, 7933, 7935 e 8004, o setup levou 1.304,110 ms. O primeiro `100 Trying` saiu aos 1.293,259 ms. O RTPengine registrou o recebimento do OFFER aos 1.293,613 ms e sua resposta 0,335 ms depois. Quinze das 41 chamadas acima de 200 ms já haviam terminado o setup antes da primeira solicitação de captura RTP. O reensaio deve alinhar o PCAP SIP/NG, a espera de escalonamento dos threads OpenSIPS e RTPengine e a prontidão do coletor na mesma janela.

Replay em `E:/Luminor-SBC-evidence/P10-SIP-setup.Gzq4qkIy`, SHA-256 de `manifest.sha256` `5bafc9f9f08d2f1307c3db7539baffb235fb7bf46f3567a6c7bd7adb57e04c8c`. As 206 regressões existentes passaram. O estado de medição RTP c1125 segue inválido pela amostra ausente e o gate SIP segue reprovado.

### Início da drenagem e espera de setup

As 41 chamadas c1125 acima de 200 ms começaram após o primeiro BYE confirmado pelo replay e após o primeiro recebimento de DELETE no log NG. No controle c1000, a primeira resposta a DELETE ocorreu 0,225 ms após seu recebimento. No c1125, esse intervalo foi 1.381,232 ms, com pedido e resposta do mesmo Call-ID.

O pior INVITE c1125 chegou 88,504 ms depois de o RTPengine registrar o primeiro DELETE. Nos 1.293,259 ms até o primeiro `100 Trying` dessa chamada, a captura viu 14 pedidos BYE pareados em uma ou outra perna, com os respectivos 200 OK fora desse intervalo. O log não registrou novo OFFER, ANSWER ou DELETE no intervalo. Dois pedidos `statistics` receberam resposta e a única resposta a DELETE foi a do primeiro comando, 0,531 ms antes do SIP 100. A posição do DELETE e a espera SIP coincidem. Falta provar se o processamento síncrono do teardown atrasou o atendimento dos INVITEs.

No mesmo Call-ID do DELETE, a última linha de estatísticas finais de porta precedeu a resposta NG em 1.082,767 ms. O próximo diagnóstico deve distinguir a espera do thread NG depois das estatísticas finais da espera do OpenSIPS pela resposta, além de preservar o tráfego SIP e os registros NG. A comparação usa os mesmos binários OpenSIPS e RTPengine observados no c1125 posterior que completou as três capturas e teve SIP p99 de 7,153 ms. Os hashes coincidiram.

Replay em `E:/Luminor-SBC-evidence/P10-SIP-setup.ZIz05L6f`, SHA-256 de `manifest.sha256` `37cb65e6f79cdf0256f3f6ff2bd8dc21cda7ecb81ec1ddb454a9eb2921d05f8a`. As 214 regressões passaram.

#### Primeiro DELETE e as duas pernas SIP

O replay uniu o primeiro DELETE ao diálogo pelas duas tuplas SDP, as confirmações de endereço e porta no RTPengine, o OFFER e o ANSWER. As transações UDP SIP na porta 5060 foram conciliadas por Call-ID, CSeq, branch, tags e direção. Os marcos do RTPengine pertencem ao mesmo Call-ID e estão entre o recebimento e a resposta NG. As quatro linhas de porta de cada braço incluem RTP e RTCP. O filtro exige blocos únicos de exclusão e de estatísticas finais.

| Braço | Quadros BYE/200 na perna de entrada | Quadros BYE/200 na perna de saída | DELETE até resposta NG | `Deleting entire call` até `Final packet stats` | Última linha de porta até resposta NG |
| --- | --- | --- | ---: | ---: | ---: |
| c1000 histórico | 7008 / 7011 | 7009 / 7010 | 0,225 ms | 0,028 ms | 0,037 ms |
| c1125 com cauda | 7883 / 7886 | 7884 / 7885 | 1.381,232 ms | 298,271 ms | 1.082,767 ms |
| c1125 com recorte tracefs | 7883 / 7886 | 7884 / 7885 | 0,124 ms | 0,019 ms | 0,039 ms |

Em todos os braços, as duas respostas SIP 200 antecederam o recebimento NG do primeiro DELETE. No c1125 com cauda, o último SIP 200 desse diálogo saiu 0,109 ms antes do DELETE. Os 14 BYEs observados durante a pior espera pelo `100 Trying` pertencem ao tráfego subsequente. O intervalo após a última linha de porta respondeu por 78,4% do tempo do primeiro DELETE histórico. Os marcos de log delimitam o intervalo, mas a rotina executada ou a espera dentro dele ainda precisam ser identificadas. Se a cauda reaparecer, registre entrada e retorno da chamada NG no worker OpenSIPS e separe as etapas após as estatísticas finais no thread RTPengine, com o mesmo relógio e Call-ID.

Replay offline no Debian WSL2 sobre `5d79afa0`, em `E:/Luminor-SBC-evidence/P10-SIP-setup.7oLjz0aU`. O `inputs.sha256` identifica os três manifestos de origem. O SHA-256 de `manifest.sha256` do replay é `3a10d289d682a4c59c31c0ad4aa959219916431d87bda968b97089aae1a629b6`. As 216 regressões passaram.

### CPU durante a espera pelo primeiro SIP 100

O replay alinhou os três intervalos do sampler que se sobrepõem à espera de 1.293,259 ms pelo primeiro `100 Trying` no c1125. As amostras verificam a identidade de cada processo por PID, geração e árvore da rodada. Os deltas são sempre do intervalo completo da amostra, sem rateio pela sobreposição.

| Duração da sobreposição | Ticks OpenSIPS | Ticks do processo OpenSIPS mais ativo | Ticks RTPengine | CPUs SBC ocupadas |
| ---: | ---: | ---: | ---: | --- |
| 186,852 ms | 19 | 18 | 177 | 37,3–53,3% |
| 1.000,016 ms | 96 | 95 | 154 | 100,0% na CPU 16; 42,4–45,1% nas demais |
| 106,391 ms | 13 | 12 | 173 | 39,5–48,4% |

No intervalo totalmente contido na espera pelo SIP 100, 95 dos 96 ticks de OpenSIPS vieram de um processo. O RTPengine continuou acumulando CPU e os contadores do namespace registraram 224.941 datagramas UDP recebidos, com zero incremento de erro de buffer. A amostragem de um segundo deixa em aberto qual rotina do OpenSIPS ocupou a CPU e quanto tempo o processo passou pronto para rodar. A chamada mais lenta do c1000 esperou 4,182 ms pelo primeiro SIP 100, cobertos por uma única amostra de cerca de um segundo. Esse intervalo serve de verificação da cronologia, com resolução insuficiente para comparar o custo das duas chamadas individuais.

Artefatos em `E:/Luminor-SBC-evidence/P10-SIP-sampler.5xYVnWzJ`, SHA-256 de `manifest.sha256` `ec9656c0e1a66efee34297756ded22b9b24843db16aa16974a2a675a2984779f`.

### Canário de escalonamento das duas engines

O coletor do Bridge usa a árvore registrada no executor, mapeia TIDs para o kernel antes das chamadas e instala os filtros em uma instância tracefs exclusiva. As âncoras de relógio permitem cruzar eventos de escalonamento com a janela de captura. A leitura final reconcilia os TIDs e verifica descartes. O wrapper remove a instância específica da rodada após timeout.

O c16 passou funcionalmente com oito processos OpenSIPS e 24 threads RTPengine mapeados. O replay examinou 26.703 eventos, confirmou atividade de ambas as engines na janela e aprovou os contadores de perda. O primeiro canário registrou somente o líder OpenSIPS e foi substituído pelo recorte da árvore completa. Evidências em `E:/Luminor-SBC-evidence/P10-Bridge-sched.XY2Adk1t`, SHA-256 de `verification.sha256` `17005a81f58b5c813e042e892a5f0e7498a3afdbc21f92de2f7abb19b89ba281`.

### Repetição diagnóstica c1125

A primeira partida com 32 pollers terminou antes do tráfego porque a configuração da coleta retornou `EINVAL`. A repetição reduziu os predicados do filtro com faixas contíguas de TIDs, mantendo exatamente o conjunto de identidades verificadas. A execução mapeou oito processos OpenSIPS e 136 threads RTPengine.

O Bridge aprovou 1.777 de 1.777 chamadas, com 10 CAPS, média de 1.125 chamadas simultâneas, zero sessões residuais e três amostras RTP válidas. O p99 SIP foi 7,153 ms em toda a rodada e 6,539 ms na janela sustentada. A chamada mais lenta levou 30,115 ms. A cauda histórica acima de 200 ms ficou ausente neste braço. O RTP p99 observado foi 2,807 ms, o jitter máximo amostral foi 9,736 ms, a CPU média do RTPengine foi 163,763% de um núcleo e o RSS SBC atingiu 265,16 MiB.

O verificador registrou 25.288.287 sobrescritas nos buffers tracefs em oito CPUs. O gate de escalonamento rejeitou a trilha. Os resultados SIP, NG e RTP amostrais foram preservados, junto com o estado da coleta e o registro de ausência de concorrência monitorada. O próximo diagnóstico deve limitar a duração da captura de escalonamento ou drenar seus eventos durante a execução. Esse braço instrumentado é uma prova funcional e a capacidade comparável ainda exige controle sem observador e repetição.

Evidência em `E:/Luminor-SBC-evidence/P10-Bridge-sched.3E1bxBAN`, SHA-256 de `verification.sha256` `93d762676daa2f75835f7bb73bfc7dfd211238ae0ecafc45bfc8c8037852a95`. As 208 regressões passaram, incluindo testes que verificam a compactação de TIDs sem incluir lacunas.

### Recorte de escalonamento relativo ao SIPp

O primeiro INVITE da pior chamada c1125 histórica ocorreu 112,806 s após a referência de lançamento do SIPp. Seu primeiro `100 Trying` saiu aos 114,099 s dessa referência. O próximo diagnóstico agenda sete segundos de trace a partir de 109 s. Os PCAPs e o sampler mantêm a cobertura da rodada.

O coletor registra a referência monotônica de lançamento, o alvo, a ativação observada e a conclusão do prazo. O auditor rejeita o plano interrompido, limita os intervalos às âncoras dentro do trace e sinaliza quando a pior espera SIP fica fora desse recorte. Mantém a rejeição de sobrescritas. As medições de CPU do coletor se referem à thread Python que registra as âncoras.

O canário c16 iniciou 0,144 ms após o alvo de dois segundos, completou o recorte de três segundos e teve 5.009 eventos validados sem perda, para as duas engines. Os testes cobriram offset divergente e encerramento antecipado. As 211 regressões passaram. Evidência em `E:/Luminor-SBC-evidence/P10-Bridge-sched.3FcEDTvo`, SHA-256 de `verification.sha256` `c8e29100402042c4bc453a8a6ad3c9f525d973abe466e6f7ee92ac9544b00866`.

Na primeira repetição c1125, QEMU iniciou cerca de 26 s após a partida. O Bridge completou 1.777 de 1.777 chamadas a 10 CAPS, com as três capturas RTP e zero sessões residuais. O p99 SIP foi 5,854 ms, o maior p99 RTP amostral foi 1,746 ms e o primeiro DELETE respondeu em 0,284 ms. O recorte começou 0,182 ms depois do alvo e completou sete segundos. Com 8 MiB por CPU solicitados, o kernel reteve 755.312 eventos e sobrescreveu 784.377. O auditor rejeitou o trace. Evidência em `E:/Luminor-SBC-evidence/P10-Bridge-sched.YnXtWs4v`, SHA-256 de `verification.sha256` `6ebaa6abc212b8cfafef424e00a6e646f7d1fddac10a871b3dd80d7f0c2aff9`.

O executor permite configurar o buffer por CPU no modo tracefs e registra o tamanho efetivo alocado pelo kernel. Com 32.768 KiB solicitados, o novo canário c16 recebeu 32.771 KiB por CPU, manteve sete segundos e validou 11.777 eventos sem perda. As 214 regressões passaram. Evidência em `E:/Luminor-SBC-evidence/P10-Bridge-sched.BACuAVuc`, SHA-256 de `verification.sha256` `ee3d51a61fa42b2fcbc14d807c8a57acc28f803a42e662acdd76f4506310d4d9`.

Com o buffer maior, c1125 repetiu 1.777 de 1.777 chamadas a 10 CAPS, com zero sessões residuais e três amostras RTP válidas. O replay encontrou SIP p99 de 2,943 ms na rodada e 2,599 ms na janela sustentada, máximo de 35,195 ms e zero setups acima de 200 ms. O maior p99 direcional RTP foi 0,527 ms e o maior jitter amostral foi 9,321 ms. A CPU média do RTPengine atingiu 251,068% de um núcleo e o RSS de pico do SBC foi 265,41 MiB. As 319 verificações de ocupação ficaram sem QEMU, `apt-get` ou `dpkg` observados.

O recorte começou 0,156 ms após o alvo e registrou 1.943.441 eventos em 7,004 s, sem sobrescritas ou descartes. O replay observou execução de sete dos oito processos OpenSIPS e 36 dos 136 threads RTPengine mapeados. O primeiro DELETE ocorreu dentro do recorte e recebeu resposta em 0,124 ms. O `100 Trying` da chamada com maior setup deste braço ocorreu fora da janela. Este resultado qualifica a captura de escalonamento no início da drenagem. A causa da cauda histórica e a capacidade sem observador continuam em aberto.

Evidência em `E:/Luminor-SBC-evidence/P10-Bridge-sched.aAsJgZT3`, SHA-256 de `verification.sha256` `9148c6412551c78bdf9ad9bc6da3a894e815357d49140603080b505ed122bd93`. As 214 regressões passaram.

### Elegibilidade do controle

O auditor da fronteira Bridge verifica os marcadores de tracefs das duas engines e de recepção em lote. O replay do c1000 sem observador manteve `PASS_EXPLORATORIO`. O c1125 instrumentado manteve o `PASS` funcional registrado pelo executor e recebeu `REVISAR` na fronteira de capacidade por causa do modo diagnóstico. Os dois artefatos de origem e o replay conferiram com seus manifestos. As 211 regressões passaram. Evidências em `E:/Luminor-SBC-evidence/P10-bracket-controls.YbvzDV6M`, SHA-256 de `manifest.sha256` `51c76ceed4be15686e24cbb1f0664d8d78264fa72f3c6f1d4a089edfe3a4fc4e`.

A fila para o c1125 com recorte registrou o mesmo QEMU nas 37 verificações ao longo de 180,328 s e terminou com status de bancada ocupada. Nenhum braço foi iniciado. Log em `E:/Luminor-SBC-evidence/P10-slice-queue.giJuPFpL/queue.log`, SHA-256 `d3a595716f292a3a15612f98b9c7bab5bdb3cd47d3e43ae343a33128f2f7dd1c`.

#### Comparação entre dois patamares

Para resultados do runner WSL2, passe os diretórios internos `bridge` das rodadas ao auditor. A comparação exige aprovação individual, igualdade dos hashes da build, do módulo RTPengine carregado pelo OpenSIPS e da configuração, além de ambiente, perfil de captura e argumentos efetivos equivalentes. Os intervalos de execução devem ser distintos e sem sobreposição. O auditor rejeita tracefs diagnóstico e o interpositor epoll. O status `PAR_EXPLORATORIO` cobre a comparação dos artefatos. A reserva do Ryzen e a repetição da carga seguem como evidências próprias.

```bash
python3 -B research/performance-lab-v3/capacity/bridge_bracket.py "$c1000/bridge" 1000 1125 \
    --audit-existing --compare-with "$c1125/bridge"
```

O replay offline no Debian WSL2 sobre `11cc3025` conferiu os manifestos de três rodadas e rejeitou os dois pares. O c1000 histórico preservou `PASS_EXPLORATORIO` individual e carece de prova de módulo e `-nostdin` para o par. O c1125 histórico falhou nos gates SIP/RTP e tinha cobertura RTP parcial. O c1125 com recorte permaneceu inelegível para capacidade pelo tracefs. A regressão com fixtures confirmou aceitação de dois braços equivalentes e recusa com argumentos divergentes ou sobreposição. As 217 regressões passaram. Evidência em `E:/Luminor-SBC-evidence/P10-bracket-pair.164INl3w`, SHA-256 de `manifest.sha256` `a4e04b85f0e077c002d19c2bb4ee032d3edd328d9dce375b5833f571ac588dab`.

#### Execução local do par

No Debian WSL2, use um diretório de evidência novo em E:. A opção `--preflight-only` registra volumes e processos, verifica a trava e confere o runtime quando a bancada está livre. A execução completa mantém a trava compartilhada com as outras campanhas, chama o runner de namespaces para cada patamar e registra processos concorrentes a cada segundo. A amostragem é feita na CPU lógica 4, fora das reservas de SIP, mídia, gerador e captura. Se outro processo monitorado aparecer durante o primeiro braço, o executor preserva esse braço e impede o segundo. Os arquivos `status`, `occupancy.log`, os códigos de saída e `pair.json` documentam o resultado.

```bash
bash research/performance-lab-v3/capacity/run_local_bridge_pair.sh "$runtime" "$saida_nova"
```

A fixture de orquestração validou os caminhos de bancada ocupada, pré-teste sem carga, par exploratório, concorrência entre braços e reprovação do auditor. As 217 regressões passaram. Evidência em `E:/Luminor-SBC-evidence/P10-local-pair-check.yp7kg3cB`, SHA-256 de `manifest.sha256` `caa9bd39357323b5d5520ab1f8c1e64e6c6e9cbe75bbaf58ff678083990839b6`.

O primeiro par sem observador executou os dois patamares no Debian WSL2 sobre `f62b76fe`. As 584 amostras de ocupação ficaram sem processos concorrentes monitorados. Cada braço sustentou 10 CAPS, entregou três capturas RTP válidas e terminou sem sessões NG residuais.

| Braço | Chamadas concluídas | p99 SIP | Maior p99 direcional RTP amostral | Maior jitter amostral | CPU média RTPengine em um núcleo | RSS pico SBC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c1000 | 1.652/1.652 | 16,367 ms | 3,474 ms | 8,138 ms | 207,424% | 254,41 MiB |
| c1125 | 1.777/1.777 | 14,298 ms | 2,169 ms | 9,175 ms | 243,322% | 263,91 MiB |

Os dois braços passaram individualmente. O gate do par retornou `REVISAR` pela diferença no dimensionamento automático. O c1000 iniciou com 512 MiB de memória compartilhada do OpenSIPS, portas RTP até 18.000 e timeouts do RTPengine de 445/505 s. O c1125 usou 2.048 MiB, portas até 18.500 e timeouts de 470/530 s. A configuração OpenSIPS, os binários, o módulo carregado e o ambiente conferiram. Os valores de CPU permanecem observações individuais; o experimento pareado ainda requer a repetição sob o mesmo dimensionamento.

O executor passa a fixar os recursos dos dois braços para c1125, com 2.048 MiB no OpenSIPS e portas e timeouts dimensionados para 1.125 chamadas no RTPengine. A oferta de tráfego e o tempo de execução de cada braço seguem seu próprio patamar. Evidência da primeira execução em `E:/Luminor-SBC-evidence/P10-local-pair-f62b76fe`, SHA-256 de `pair-evidence.sha256` `e80e5ef4de22d83eb24e6c9d6ffe35eee881804b9eb7eb89b4fde7b045e4fc05`.

O replay SIP do c1125 sem observador registrou zero setups acima de 200 ms, p99 sustentado de 7,183 ms e máximo de 36,501 ms. O primeiro DELETE respondeu em 0,224 ms. Evidência em `E:/Luminor-SBC-evidence/P10-SIP-setup.vvcoobZ8`, SHA-256 de `manifest.sha256` `8cd6949bf7c6cd6664b4378dd0445bd0da0f9d58f7debc3810440ff9c983ca4e`. A fixture que exige o dimensionamento comum e as 217 regressões passaram, com manifesto `b466fbe55560b3fba9704cfc7a0008533110c77825270ef86aedfb4d400c9268` em `E:/Luminor-SBC-evidence/P10-local-pair-check.TiGlpydt`. A rodada de carga com os recursos igualados permanece pendente.

#### Resultado com recursos iguais

Sobre `ff8926d6`, o par sem instrumentação das engines recebeu `PAR_EXPLORATORIO`. Os dois braços usaram 2.048 MiB de memória compartilhada OpenSIPS, portas RTP de 12.000 a 18.500, timeouts de 470/530 s, os mesmos binários e módulo, e os mesmos argumentos efetivos do RTPengine. Foram 587 amostras de ocupação sem os processos concorrentes monitorados. Os dois patamares sustentaram 10 CAPS, com três amostras RTP válidas por braço e zero sessões residuais.

| Braço | Chamadas concluídas | p99 SIP | Maior p99 direcional RTP amostral | Maior jitter amostral | CPU média RTPengine em um núcleo | RSS pico SBC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c1000 | 1.652/1.652 | 6,987 ms | 0,911 ms | 8,033 ms | 222,559% | 250,66 MiB |
| c1125 | 1.777/1.777 | 3,203 ms | 0,968 ms | 13,427 ms | 253,859% | 265,91 MiB |

O p99 SIP ficou abaixo de 7 ms nos dois braços e nenhum setup passou de 200 ms. A média de chamadas ativas aumentou 12,5%, de 1.000 para 1.125, e a CPU do RTPengine aumentou 14,06%. As observações equivalem a 449,3 e 443,2 chamadas ativas por núcleo equivalente de CPU do RTPengine. Este é um par exploratório em ordem fixa. Falta repetição para estimar capacidade com margem e confirmar o próximo patamar.

Os manifestos SIP, RTP e NG dos dois braços conferiram. Evidência em `E:/Luminor-SBC-evidence/P10-local-pair-ff8926d6`, SHA-256 de `pair-evidence.sha256` `f1dfa9c997551b2133a8e4df987cf8db917d191a835bd839fcccf551c5648bb7`. O Windows reportou `0x80070070` ao tentar abrir novos processos durante o ensaio. A execução WSL já iniciada terminou com código zero, o relatório foi verificado e C: tinha zero bytes livres ao final. A próxima carga depende de recuperar espaço no volume do sistema.

#### Integridade PCMA e controle NG do par

O replay offline sobre `9b32e5f8` verificou o manifesto do par e o SHA-256 de cada uma das seis capturas RTP. A correspondência usa os endereços do gerador e do SBC, direção, shard, SSRC, sequência e timestamp RTP. O auditor comparou os 160 bytes PCMA de cada par e mediu o atraso entre ingresso e egresso.

| Braço | Pares com payload idêntico | Pacotes sem par dentro do trecho pareado | Pacotes sem par nas bordas | Pacotes em SSRC sem par | DELETEs recebidos e respondidos | p99 de DELETE no fio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c1000 | 433.593 | 0 | 125 | 288 | 1.652/1.652 | 0,685 ms |
| c1125 | 489.556 | 0 | 117 | 436 | 1.777/1.777 | 1,081 ms |

O maior p99 dos p95 internos por SSRC foi 0,633 ms no c1000 e 0,733 ms no c1125. Nos 12.818 registros de SSRC por amostra, shard e direção com pelo menos 20 pares, nenhum p95 interno passou de 5 ms. A identidade do payload e a ausência de lacunas se referem aos trechos pareados. A continuidade dos pacotes de borda e dos SSRCs sem par permanece indeterminada.

O PCAP NG confirmou também 3.429 `OFFER` e 3.429 `ANSWER` respondidos, sem retransmissões nesses comandos ou em `DELETE`, sem respostas órfãs e sem aumento de descartes nos sockets observados. Cinco pings por braço ficaram sem resposta fora das respectivas janelas sustentadas. No c1125, o replay SIP encontrou p99 sustentado de 2,600 ms, zero setups acima de 200 ms e o primeiro DELETE em 0,139 ms no log do daemon.

Os relatórios RTP/NG e as 217 regressões estão em `E:/Luminor-SBC-evidence/P10-pair-media.1WbrRjKb`, SHA-256 de `manifest.sha256` `d8a2dc2627ab9d027e8f634cd543a957bfd781054f4df50a5006a6d973454774`. O replay SIP está em `E:/Luminor-SBC-evidence/P10-SIP-setup.qJiwHnbq`, SHA-256 de `manifest.sha256` `62f581673873f8b38e0a592e59d0670d50590b996cd7b1b56112fa0720675b22`.

#### Extensão até c1250

`--frontier` seleciona c1125/c1250 e fixa nos dois braços o dimensionamento do relay para 1.250 chamadas, OpenSIPS com 2.048 MiB de memória compartilhada e timeout de partida de 45 s. `--reverse` troca a ordem de execução e o auditor continua identificando os resultados pelo patamar. O padrão continua c1000 seguido de c1125. O arquivo `plan.txt` registra os dois patamares e a ordem antes do pré-teste.

```bash
bash research/performance-lab-v3/capacity/run_local_bridge_pair.sh "$runtime" "$saida_nova" --frontier
bash research/performance-lab-v3/capacity/run_local_bridge_pair.sh "$runtime" "$outra_saida" --frontier --reverse
```

O preflight retorna `VOLUME_SISTEMA_CHEIO` quando o sistema de arquivos de C: informa zero bytes disponíveis. A tentativa `--frontier --reverse --preflight-only` registrou esse estado sem criar diretórios de rodada, em `E:/Luminor-SBC-evidence/P10-frontier-preflight-88a959bd`. O ensaio histórico c1250 conserva seus resultados exploratórios individuais. A comparação de c1250 com c1125 sob recursos comuns aguarda a carga.

As fixtures passaram nas duas ordens da extensão, no fluxo padrão e nos casos de interferência, recusa do auditor e volume cheio. As 217 regressões passaram. Evidência em `E:/Luminor-SBC-evidence/P10-local-pair-check.C5UwNeR6`, SHA-256 de `manifest.sha256` `5536c39db510ba8dec151f8c2aab7707f646d8d2bd4791a069d3f82ccd4e1411`.

#### Primeiro par com c1250

Sobre `d0241095`, c1125 seguido de c1250 obteve `PAR_EXPLORATORIO`. Os argumentos efetivos conferiram, incluindo portas de 12.000 a 19.000, timeouts de 495/555 s e 2.048 MiB de memória compartilhada OpenSIPS. As 636 verificações de ocupação ficaram sem processos concorrentes monitorados. Ambos sustentaram 10 CAPS, com três amostras RTP válidas por braço e zero sessões NG residuais.

| Braço | Chamadas concluídas | p99 SIP | Maior p99 direcional RTP amostral | Maior jitter amostral | CPU média RTPengine em um núcleo | RSS pico SBC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c1125 | 1.777/1.777 | 15,270 ms | 2,763 ms | 9,667 ms | 204,983% | 260,41 MiB |
| c1250 | 1.902/1.902 | 6,547 ms | 2,055 ms | 9,873 ms | 248,598% | 272,16 MiB |

Nenhum setup passou de 200 ms. O c1125 deste par registrou p99 SIP de 15,270 ms, frente a 3,203 ms no par anterior, que usava outro dimensionamento. A comparação c1125/c1250 ainda exige repetição em ordem inversa para avaliar a variabilidade do resultado.

Evidência em `E:/Luminor-SBC-evidence/P10-frontier-d0241095`, SHA-256 de `pair-evidence.sha256` `5459f68fb8ac51fb9d3cbe565b5d502868e55c6bddd8a91d0f14f01671a9c8ef`.

O replay verificou 493.148 pares PCMA em c1125 e 550.574 em c1250, todos com payload idêntico, sem ocorrências sem par no interior observado. Nas bordas, houve 158/316 ocorrências e 295/445 em SSRCs sem pares, com continuidade indeterminada. O PCAP NG confirmou 3.679 `OFFER`, 3.679 `ANSWER` e 3.679 `DELETE` respondidos. Os DELETEs tiveram zero retransmissões e p99 de 0,583/0,442 ms. As 217 regressões passaram. Evidência do replay em `E:/Luminor-SBC-evidence/P10-pair-media.XEDSe73t`, SHA-256 de `manifest.sha256` `dd0177963e5068ccc11fb18b7b36ada626008b9bd5e5a88eb6cadc5d0d134096`. [Custo por pacote](../mathematical-models/MODEL.md#orçamento-do-par-c1125c1250)

#### Repetição em ordem inversa

A execução c1250 seguida de c1125, sobre `94be8076`, completou 3.679/3.679 chamadas a 10 CAPS, seis capturas RTP válidas e zero resíduos. O c1250 terminou às 20:30:00,335 UTC antes da primeira presença do QEMU. O PID 28263 apareceu 51,7 s depois e estava presente 81,0 s antes do início da janela sustentada do c1125. Foram 238 registros com QEMU em 634 verificações. O `pair.json` passou nos gates dos artefatos, enquanto o executor registrou `BANCADA_COMPARTILHADA_OU_SEM_AMOSTRAS` pela ocupação durante o segundo braço.

| Braço | Chamadas concluídas | p99 SIP | Maior p99 direcional RTP amostral | Maior jitter amostral | Pares PCMA idênticos | DELETEs NG respondidos |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c1250 antes do QEMU | 1.902/1.902 | 2,474 ms | 1,140 ms | 9,463 ms | 545.472 | 1.902/1.902 |
| c1125 com QEMU | 1.777/1.777 | 2,813 ms | 1,513 ms | 8,768 ms | 488.766 | 1.777/1.777 |

O replay encontrou zero ocorrências sem par dentro dos trechos pareados e zero retransmissões de DELETE. O c1250 preserva a repetição individual e registrou 19,312 µs de CPU RTPengine por pacote. O par invertido fica fora da comparação de custo devido à concorrência no c1125. O comparador confirmou a recusa do par pela ocupação.

### Repetição direta após o reinício

O par c1125/c1250 completou 1.777/1.902 chamadas a 10 CAPS, com zero sessões residuais. O replay das seis capturas verificou 481.491/537.872 pares PCMA sem alteração de bytes ou quadro sem par no interior dos trechos observados. As duas capturas NG confirmaram 1.777/1.902 DELETEs sem retransmissão. Passaram 217 regressões gerais.

O monitor detectou o QEMU em 275 de 634 amostras. A primeira observação ocorreu 79,285 s antes da janela sustentada c1250 e a atividade monitorada atravessou essa janela. O executor registrou `BANCADA_COMPARTILHADA_OU_SEM_AMOSTRAS`. O c1125 terminou antes da presença observada do QEMU e registrou 19,362 µs de CPU RTPengine por pacote no replay de 60 amostras. O par inteiro fica fora da série de custo.

A evidência está em `E:/Luminor-SBC-evidence/P10-frontier-forward-queue.9ycsvZi1/pair`, com SHA-256 do manifesto `60ba442017551270e2b65d15a5f1a3746edecf333607f4ff12c6d1995c7e137c`. O replay de mídia está em `E:/Luminor-SBC-evidence/P10-pair-media.nO7MoFaa`, com SHA-256 do manifesto `41be9ff04c4fd048e9cfab24a3f2f32b0fc41477794efbda96a46464eb5e8828`.

### Segunda repetição direta

O par concluiu 3.679 chamadas a 10 CAPS e 3.679 DELETEs, com zero sessões NG residuais e sem retransmissões de DELETE. O replay de seis capturas comparou 1.040.690 pares PCMA sem alteração de payload ou quadro sem par no interior dos trechos observados. Passaram 217 regressões gerais.

O monitor encontrou QEMU em 264 de 635 amostras. A primeira observação ocorreu 67,371 s antes da janela sustentada c1250 e a atividade atravessou toda essa janela. O par recebeu `BANCADA_COMPARTILHADA_OU_SEM_AMOSTRAS`. O c1125 individual encerrou antes da atividade observada e registrou 16,897 µs de CPU RTPengine por pacote em 60 amostras.

A evidência está em `E:/Luminor-SBC-evidence/P10-frontier-forward-queue.OiUu4GyF/pair`, com SHA-256 do manifesto `c429f1b0b38ccb27e3dc0453c44d1b6d18c8c359288e90f55708ea93500ce2d6`. O replay de mídia está em `E:/Luminor-SBC-evidence/P10-pair-media.BYS0Az08`, com SHA-256 do manifesto `a66693042e02684ab7359783d5a306ca60b5484acc37493a903133486e8c1d7d`.

### Calibração da telemetria do host Windows

Em PowerShell no host, o coletor registra o inventário de CPUs lógicas, os contadores CIM e a duração de cada consulta em UTC e no relógio monotônico. Ele seleciona a consulta WSL mais curta de três tentativas em cada fronteira. A primeira sondagem usou uma única consulta e registrou 2,29 s na âncora inicial, que excede o limite de 250 ms do auditor.

```powershell
./research/performance-lab-v3/capacity/sample_windows_cpu.ps1 `
    -Distribution LuminorP7Recovery -OutputPath E:/evidencias/host.jsonl -Count 22 -IntervalMs 2000
```

O replay recebe a trilha do host e o `sampler.jsonl` do guest.

```bash
python3 -B research/performance-lab-v3/capacity/audit_host_cpu_alignment.py host.jsonl sampler.jsonl
```

Sem carga SIP, a cadência de dois segundos alinhou 42 amostras de guest a 22 consultas do host com 32 CPUs lógicas. A incerteza estimada do offset foi de 38 ms, o maior limite de alinhamento das consultas foi de 948 ms e a consulta mais longa durou 702 ms. O PowerShell consumiu 1,797 s de CPU em 42,275 s de coleta, cerca de 4,25% de uma CPU lógica. Esse valor cobre o processo PowerShell. As consultas WMI e as chamadas de âncora têm custos próprios. O Windows retornou os timestamps do provedor como nulos. O auditor trabalha na interseção das duas trilhas e estima a proximidade dos horários de consulta. Um benchmark ainda exige cobertura da janela sustentada e um controle pareado de interferência. Os índices de CPU do Windows ficam independentes dos índices WSL.

A evidência está em `E:/Luminor-SBC-evidence/P10-host-alignment-8a5b00eeaa124913944bfe6d751907c0`. O SHA-256 de `alignment.json` é `6129934b8b90f9c21328fa7fa4c5493ecc964aa1a986bfe57dc7bdd8868707aa`. Passaram 14 testes da suíte de capacidade, incluindo quatro controles de alinhamento.

### Controle c16 da coleta Windows

O perfil `c16-host-cpu` mantém 16 chamadas Bridge PCMA a 4 CAPS, com janela sustentada de 30 s e três capturas de RTP. O plano foi desligado/ligado/ligado/desligado. Os dois primeiros braços completaram 146 chamadas e DELETEs cada, sem retransmissões ou sessões residuais. O replay verificou 6.675 e 6.448 pares PCMA sem divergência de payload ou quadro sem par no interior dos trechos observados.

O auditor com `--result result.json` confirmou a janela sustentada do braço ligado com 30 amostras WSL e 16 consultas Windows distintas. O maior limite estimado de alinhamento das consultas foi 1.185 ms. O PowerShell consumiu 2,250 s de CPU em 76,280 s de coleta, incluindo o período fora da janela sustentada. A consulta mais longa durou 846 ms.

O controle registrou `dpkg` antes da janela sustentada. O braço ligado registrou QEMU dentro da janela. O pré-teste recusou o terceiro braço por QEMU ativo e o quarto ficou pendente. Os custos observados de 14,690 e 16,146 µs de CPU RTPengine por pacote são dados diagnósticos de dois braços compartilhados. A comparação exige repetir o bloco completo em uma reserva contínua.

As evidências estão em `E:/Luminor-SBC-evidence/P10-host-c16-e0920dae4df9471fa1f70d6aefca61d7`. O replay de mídia, orçamento e alinhamento está em `E:/Luminor-SBC-evidence/P10-host-c16-audit.bBh2wja7`. O manifesto SHA-256 é `3238202d3e7e9360ed21f9521a633920f188c29f9f0a3633002360846775c1a4`. Passaram 15 testes da suíte de capacidade.

Evidência em `E:/Luminor-SBC-evidence/P10-frontier-reverse-94be8076`, SHA-256 de `pair-evidence.sha256` `b45ed93308db40380fefbf085d1f80b0c803e077b0108bd8257d7eab914162c5`. Replay de mídia em `E:/Luminor-SBC-evidence/P10-pair-media.BdaEPKUV`, SHA-256 de `manifest.sha256` `ccd1f2e576f156d8a80bafe7876a0aa5f3d3100466a09fcde1a6d57e32d49dea`. As 217 regressões passaram.

#### Ordem inversa em bancada livre

Sobre `b82d64ca`, a fila aguardou a saída de QEMU e registrou três verificações livres antes da partida. O executor registrou 633 amostras sem concorrência monitorada durante o par e retornou `PAR_EXPLORATORIO`. A comparação das duas ordens confirmou os mesmos binários, módulo, configuração OpenSIPS, ambiente, argumentos RTPengine e afinidades.

| Braço em ordem de execução | Chamadas concluídas | p99 SIP | Maior p99 direcional RTP amostral | Maior jitter amostral | CPU média RTPengine em um núcleo | RSS pico SBC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c1250 | 1.902/1.902 | 5,850 ms | 0,976 ms | 8,278 ms | 231,881% | 269,41 MiB |
| c1125 | 1.777/1.777 | 2,830 ms | 1,043 ms | 8,581 ms | 220,237% | 265,66 MiB |

Os dois braços sustentaram 10 CAPS e terminaram sem sessões NG residuais. O replay confirmou 1.036.244 pares PCMA idênticos nas seis capturas e zero pacotes observados sem par no interior dos trechos pareados. Houve 116 ocorrências nas bordas e 735 em SSRCs sem pares, onde a continuidade permanece indeterminada. Os 3.679 DELETEs receberam resposta sem retransmissão, com p99 de 0,372 ms em c1250 e 1,220 ms em c1125. As 217 regressões passaram.

O par está em `E:/Luminor-SBC-evidence/P10-frontier-queue.5VzhqQSD/pair`, SHA-256 de `pair-evidence.sha256` `38ecc9ec4a670dcd6dd38adb418a57cb8787c2c33a657ebfd98a46cf0c86f56e`. O replay de mídia está em `E:/Luminor-SBC-evidence/P10-pair-media.nYHaT6sY`, SHA-256 de `manifest.sha256` `65dd7177d0aafbc3ebccf119f61c5e00a7a265616373e2c864fb7f9e8db2da87`. [Comparação de CPU por pacote](../mathematical-models/MODEL.md#comparação-em-ambas-as-ordens)

## Auditoria PCMA dos trechos capturados

O auditor verificou o SHA-256 de oito PCAPs e comparou os bytes dos pares por shard, direção, SSRC, sequência e timestamp RTP. A posição dos pacotes sem par foi calculada em cada lado, entre o primeiro e o último pacote pareado do mesmo SSRC.

| Rodada | Amostras | Pares com payload idêntico | Sem par no interior | Sem par nas bordas ou fora do trecho | Pacotes de SSRC sem pares |
| --- | ---: | ---: | ---: | ---: | ---: |
| Canário c128 | 3 | 84.469 | 0 | 14 | 0 |
| P10 c1000 | 3 | 477.733 | 0 | 843 | 316 |
| P10 c1125 | 2 | 373.995 | 0 | 116 | 160 |

As três últimas colunas somam ocorrências nos dois lados da captura. Os pares confirmam a integridade do payload observado. Os pacotes sem par nas bordas e os SSRCs sem pares ficam indeterminados quanto à continuidade. O c1125 continua com uma janela RTP ausente e p99 SIP acima do limite.
