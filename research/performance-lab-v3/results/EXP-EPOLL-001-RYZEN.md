# EXP-EPOLL-001 · Três blocos Ryzen

As 30 rodadas da triagem terminaram com topologia verificada, sucesso SIP de 100% e zero sessões residuais. O analisador conferiu cada result.json com o manifesto. O ensaio usou Bridge PCMA c1000, 10 CAPS, janela sustentada de 60 s, quatro CPUs lógicas para o SBC e quatro CPUs separadas para SIPp. O controle usou 32 pollers e um epoll.

| Cenário | Pollers × epolls | Delta médio de CPU RTPengine | IC95% exploratório | Maior p99 interno RTP amostral (ms) |
| --- | ---: | ---: | ---: | ---: |
| Controle | 32 × 1 | referência | — | 2,713 |
| A | 16 × 1 | −0,82% | [−22,38%, +20,74%] | 2,069 |
| B | 8 × 1 | +3,58% | [−14,31%, +21,46%] | 2,540 |
| C | 4 × 1 | −8,15% | [−17,06%, +0,75%] | 10,620 |
| D | 2 × 1 | −38,60% | [−48,48%, −28,72%] | 27,407 |
| E | 32 × 32 | −7,31% | [−16,44%, +1,83%] | 3,584 |
| F | 16 × 16 | −7,83% | [−21,53%, +5,86%] | 2,660 |
| G | 8 × 8 | −10,28% | [−17,82%, −2,74%] | 1,264 |
| H | 4 × 4 | −18,25% | [−48,01%, +11,50%] | 7,697 |
| I | 2 × 2 | −38,53% | [−45,58%, −31,48%] | 13,086 |

Cada delta é calculado contra o controle do próprio bloco. Os intervalos usam três pares por configuração, sem ajuste por comparações múltiplas. A seleção foi exploratória. G segue para ABBA por ter a maior redução média entre as configurações com p99 abaixo de 5 ms nas três rodadas. As amostras de G ficaram em 1,121, 1,264 e 0,791 ms. A CPU média foi 211,582% de um núcleo, frente a 236,096% no controle. O RSS de pico médio do SBC foi 211,223 MiB, frente a 262,807 MiB. Os valores medem a carga especificada em loopback.

D e I ficam na investigação de cauda. No terceiro bloco, D teve p99 de 27,407 ms e I de 13,086 ms, com 2,498 ms no controle. C e H também ultrapassaram 5 ms em pelo menos uma amostra. O protocolo de confirmação exige três amostras de cada rodada dentro do limite antes de promover qualquer configuração.

Os brutos do ensaio estão em `perf-epoll-codex/benchmarks/capacity-cps10/results/profiling/expoll-codex-matrix`. Os 30 PCAPs SIP foram preservados. O executor congelado removeu os PCAPs RTP após produzir os resumos, por causa do teto de 20 MiB. A confirmação usa o executor 3.0, que retém as três capturas RTP solicitadas. [Dados por rodada e SHA-256](exp-epoll-001-ryzen.csv) · [Método e gates](../METHODOLOGY.md)

[Gráfico de CPU e p99 de encaminhamento por rodada](exp-epoll-001-ryzen.svg) · [Script Matplotlib](plot_epoll_screen.py)

## Confirmação de F no Debian local

O desenho mantém 10 CAPS, c1000, janela sustentada de 60 s, CPUs lógicas 16,18,20,22 para SBC, 24,26,28,30 para SIPp e 14 para captura. Os dois braços usam `-nostdin` e preservam SIP, NG e três janelas RTP. A comparação muda 32 pollers em um epoll para 16 pollers em 16 epolls. A campanha usa três blocos ABBA, cada um com dois pares. Um par isolado serve para verificar o executor e a qualidade na configuração proposta.

```bash
python3 -B research/performance-lab-v3/capacity/run_local_epoll_abba.py \
  --runtime /lab/runtime --out /lab/evidence/p1-f --pairs 1
python3 -B research/performance-lab-v3/capacity/audit_epoll_abba.py /lab/evidence/p1-f
```

Para continuar no mesmo diretório, informe o total desejado em `--pairs`, até seis. O plano completo persiste desde o primeiro par. A retomada revalida as capturas SIP, RTP e NG e os critérios do Bridge. O auditor verifica ordem, igualdade de build, configuração e ambiente, três amostras RTP abaixo do limite em cada direção e zero resíduos NG. A decisão de ganho exige os seis pares, redução média de pelo menos 5% e IC95 bilateral inteiramente abaixo de zero, calculado sobre os três blocos. Uma execução local sob WSL permanece evidência diagnóstica até haver uma reserva de bancada qualificada.

### Primeiro par AB

Os dois braços sustentaram 1.000 chamadas, completaram 1.652/1.652 a 10 CAPS e confirmaram 1.652 respostas ao DELETE NG, com zero resíduos. O auditor revalidou as três capturas por braço e classificou ambos como PASS_EXPLORATORIO.

| Braço | CPU RTPengine (% de uma CPU) | p99 SIP (ms) | Maior p99 RTP interno (ms) |
| --- | ---: | ---: | ---: |
| Controle 32/1 | 203,305 | 4,215 | 0,721 |
| F 16/16 | 179,694 | 3,721 | 0,901 |

O delta de CPU foi de −11,61% nesse par. O replay conferiu 428.754 pares de payload PCMA no controle e 437.728 em F, sem alteração de bytes ou lacunas internas nas amostras. A campanha permanece `INCONCLUSIVE` com 1/6 pares elegíveis, sem IC95 por bloco.

Dados em `.work/wsl-p1-abba-f-20261226-030013`. SHA-256 de `block1-control/bridge/result.json` `c647d88c23a45e5bba47d200e9a81e4aac95b5ea50439e0e23e43e5495a8d73d`, de `block1-f/bridge/result.json` `57d712c6d0ccdaf1be8d5805f0b1cf149dca8a6d049ab68922f9ce5164b6518b` e de `abba-audit-updated.json` `bb4875caac82a4d24f836ba417be3e3e49ebfdfda45b652f93247799072a0900`.

Na próxima execução, retome com `--pairs 2` para executar BA e fechar o primeiro bloco. O primeiro par ocupou cerca de 443 MiB em evidências. Ao final havia cerca de 3,54 GiB livres no destino, e a disponibilidade precisa ser conferida antes de iniciar os pares restantes.

### Retomada do par BA

A primeira tentativa de F no par inverso encerrou sem oferecer chamadas. O OpenSIPS não confirmou o listener em 15 s, apesar de o RTPengine responder ao ping inicial. O diretório `attempts/block2-f-listener-20261226-031254` preserva o resultado original, de SHA-256 `99f094b550f126570e363757b3abfdb53d67a4dd20410c429343265e8ec447cf`, e o log do lançador. A tentativa pré-carga fica fora da comparação.

O lançador c1000 passou a admitir até 45 s para a confirmação do listener, com tempo observado registrado antes de iniciar o tráfego. A retomada confirmou a prontidão de F em 0,1 s. O novo prazo preserva a evidência de partidas lentas. O motivo da primeira falha de prontidão ainda não está identificado.

Vinte PCAPs RTP de rodadas encerradas foram compactados pelo NTFS no local. Os hashes de conteúdo conferiram antes e depois e o espaço livre em D: aumentou 811.892.736 bytes durante a operação. A verificação está em `.work/wsl-p1-abba-f-20261226-030013/capture-storage-ntfs.json`. A sondagem antes da retomada registrou `/dev/shm` vazio e zero bytes de swap usado.

### Primeiro bloco ABBA

Os dois braços do par inverso sustentaram c1000 a 10 CAPS e concluíram 1.652/1.652 chamadas cada. O PCAP NG confirmou 1.652 respostas ao DELETE por braço. Ambos terminaram com zero sessões residuais, com prontidão do listener observada em 0,1 s.

| Braço na ordem BA | CPU RTPengine (% de uma CPU) | p99 SIP (ms) | Maior p99 RTP interno (ms) |
| --- | ---: | ---: | ---: |
| F 16/16 | 198,898 | 2,227 | 0,729 |
| Controle 32/1 | 215,322 | 2,032 | 0,459 |

O delta de CPU no par BA foi −7,63%. A média do bloco ABBA foi −9,62%. O auditor registrou 2/6 pares elegíveis e 1/3 blocos completos. A campanha segue `INCONCLUSIVE`, sem intervalo de confiança até completar os seis pares.

O replay verificou 431.537 pares de payload PCMA em F e 429.045 no controle, sem divergências de bytes. Em F, a terceira amostra teve um pacote de entrada sem par dentro da janela do mesmo SSRC, no sentido reverso do segundo shard. A observação não permite distinguir perda no encaminhamento de perda na medição. O controlador de cobertura e latência manteve a amostra elegível para a comparação exploratória.

Os seis PCAPs RTP do par BA também foram compactados no NTFS e revalidados por SHA-256. O espaço livre em D: aumentou 285.532.160 bytes durante a operação. O registro está em `capture-storage-ntfs-block2.json` na campanha.

SHA-256 de `block2-f/bridge/result.json` `86e37ec541015ce819fe0e457112dfe850f75009c83e9eb8cf3d80a6bfec6137`, de `block2-control/bridge/result.json` `3bb756cd40066a75243f00a19b062d252e214b4ff3d2ab81e8d919af1dc29873` e de `abba-audit-block1.json` `02967d3db0bafa73e3fa0ce1d40b3eb3780e67307593cd4e9d820a2a776f76c7`.

A próxima rodada começa o segundo bloco com `--pairs 3`. A reserva do Ryzen e o espaço em C: e D: devem ser conferidos antes da carga.

#### Reconciliação do RTP no primeiro bloco

A terceira amostra de F no par BA contém o pacote PCMA de sequência 4323 e SSRC 184063088 no quadro 51, de `192.168.56.151:27854` para `192.168.56.20:16862`. A saída esperada seria de `192.168.56.20:16372` para `192.168.56.101:21754`. Os quadros 14/42 e 8798/8805 registraram a entrada e a saída dos pacotes imediatamente anterior e posterior. O SHA-256 do PCAP é `2441ed7e7a089ac6febc631ae661e0a61b84a892682783b4927f525c49179370`.

O offer e o answer NG nos quadros 3189–3192 associam as duas portas à sessão `568.377`. O DELETE nos quadros 8487/8488 registra 4.999 pacotes na entrada e na saída desse SSRC, sem erros, com o mesmo último número de sequência e timestamp RTP. Os contadores agregados do RTPengine não identificam o destino de um pacote específico. A lacuna do PCAP segue registrada.

O replay dos quatro braços conciliou os contadores de entrada e saída por direção em 6.608 sessões. O RTPengine registrou 66.074.940 pacotes em cada lado e zero erros nos contadores de stream.

| Braço | Sessões | Pacotes de entrada | Pacotes de saída |
| --- | ---: | ---: | ---: |
| AB, controle | 1.652 | 16.518.448 | 16.518.448 |
| AB, F | 1.652 | 16.518.978 | 16.518.978 |
| BA, F | 1.652 | 16.518.829 | 16.518.829 |
| BA, controle | 1.652 | 16.518.685 | 16.518.685 |

Para reproduzir a análise de cada braço com as capturas NG e seus manifestos locais:

```bash
python3 -B research/performance-lab-v3/network/audit_ng_rtp_counters.py \
  .work/wsl-p1-abba-f-20261226-030013/block2-f/ng --expected-calls 1652
```

### Primeira tentativa do terceiro par

O controle 32/1 sustentou c1000 a 10 CAPS, completou 1.652/1.652 chamadas e chegou a zero sessões residuais. O p99 SIP foi 2,631 ms, o maior p99 RTP interno foi 0,679 ms e a CPU do RTPengine foi de 229,562% de uma CPU. O tcpdump NG registrou 10.471 datagramas e zero descartes de captura.

Durante a saída de um processo, o arquivo `/proc/242/stat` desapareceu entre a checagem de existência e a leitura. O observador detectou o stderr e encerrou antes de produzir o manifesto NG. O auditor marcou o braço como `REVISAR` e excluiu a rodada da comparação. O coletor agora registra a saída do PID e continua a amostragem quando o diretório do processo desapareceu. Erros de leitura com processo ainda presente continuam invalidando a coleta.

A tentativa fica em `attempts/block3-control-ng-stat-20261226-033704`, com o log do lançador e as capturas originais. SHA-256 de `bridge/result.json` `a9f2d432e5fd54280cf9e7f929315eebdd8f2db36ef64008d3c3c8bc2c95496a` e de `ng/ng.pcap` `775d34caa397a18905bf4841a98d918be4ae569b2bb9f0092a0119b189141d0a`.

### Terceiro par AB

Na repetição, os dois braços sustentaram c1000 a 10 CAPS, concluíram 1.652/1.652 chamadas e confirmaram 1.652 DELETEs NG por braço, com zero resíduos. O manifesto NG foi produzido nos dois braços, ambos com stderr vazio. Nenhuma saída de PID durante uma leitura de `stat` ocorreu nesta repetição.

| Braço | CPU RTPengine (% de uma CPU) | p99 SIP (ms) | Maior p99 RTP interno (ms) | Pico de RSS SBC (MiB) |
| --- | ---: | ---: | ---: | ---: |
| Controle 32/1 | 215,085 | 1,987 | 0,490 | 250,41 |
| F 16/16 | 198,729 | 3,475 | 0,801 | 211,41 |

O delta de CPU foi −7,60%. O replay dos três trechos por braço conferiu 429.252 pares PCMA no controle e 440.298 em F, sem alteração de payload ou pacotes sem par dentro das janelas por SSRC. As respostas ao DELETE registraram 16.518.683 pacotes de entrada e saída no controle e 16.518.414 em F, com os contadores por direção conciliados e zero erros em ambos.

A campanha segue `INCONCLUSIVE`, com 3/6 pares e 1/3 blocos elegíveis. A próxima execução usa `--pairs 4` para completar o segundo bloco na ordem F → controle.

SHA-256 de `block3-control/bridge/result.json` `d277a204ccd6e94064c9750d5ba8d56f3fd9f77d9fb3f203f674fa23bf8241dd`, de `block3-f/bridge/result.json` `344e844ab6162c0574c9bf6d0d04a3c377577854951374373ea06e0d54781356` e de `abba-audit-pair3.json` `85313bb7bfec7ae3c069d4efc87beac04fa35c7ecc8f1b9e9bf492967a92fe4a`.

A compactação NTFS dos nove PCAPs RTP das três rodadas do terceiro par preservou os hashes e recuperou 431.800.320 bytes durante a operação. O registro local `capture-storage-ntfs-pair3.json` informa cerca de 1,86 GiB livres no destino ao final.

### Segundo bloco ABBA

No quarto par, os dois braços sustentaram c1000 a 10 CAPS, completaram 1.652/1.652 chamadas e confirmaram 1.652 DELETEs NG. Encerraram com zero sessões residuais.

| Braço na ordem BA | CPU RTPengine (% de uma CPU) | p99 SIP (ms) | Maior p99 RTP interno (ms) | Pico de RSS SBC (MiB) |
| --- | ---: | ---: | ---: | ---: |
| F 16/16 | 180,305 | 3,445 | 0,753 | 211,41 |
| Controle 32/1 | 204,119 | 3,912 | 0,942 | 253,41 |

O delta do quarto par foi −11,67%. A média do segundo bloco foi −9,64%, ante −9,62% no primeiro. A campanha segue `INCONCLUSIVE` com 4/6 pares e 2/3 blocos elegíveis. O intervalo de confiança depende do terceiro bloco.

Foram verificados 436.942 pares PCMA em F e 432.585 no controle, sem divergência de payload ou pacotes sem par dentro das janelas por SSRC. Os DELETEs reportaram contadores de entrada e saída iguais por direção e SSRC em todas as sessões, com 16.518.946 pacotes por lado em F e 16.518.450 no controle, sem erros nos contadores do RTPengine.

O teste isolado do trecho de leitura de `/proc` no Debian confirmou o registro de um PID ausente, a rejeição de erro de leitura para um PID presente e a preservação de uma leitura bem-sucedida. O script e o log locais da verificação têm SHA-256 `77455c5627dcb0844a07c4853e6c74bb59c53372d813c2e713982b0fe4792cbf` e `e7ecc69567984a2035b277c00d5325ff358e757ea30f30b01dbc720cf27a2560`.

SHA-256 de `block4-f/bridge/result.json` `81f100b5066238948e92e2cf668bc66fa6e69ddb38d412d7fc8fbcd1b60f2b1f`, de `block4-control/bridge/result.json` `341dfb17da7777f437ede70e224bec8f271927516995ea98f24b9b6723e4ed25` e de `abba-audit-pair4.json` `077995a328380e99ad77f8d11c26981583241cbdaf53deb59738ab1dab08c86c`.

A compactação NTFS dos seis PCAPs RTP do quarto par preservou os hashes e recuperou 285.896.704 bytes durante a operação. O registro local `capture-storage-ntfs-pair4.json` informa 1.810.296.832 bytes livres ao final. O terceiro bloco pode ser iniciado com `--pairs 6` após conferir novamente a janela e o espaço.

### Variação de CPU no quinto par

O quinto par sustentou c1000 a 10 CAPS nos dois braços. Cada braço concluiu 1.652 chamadas e confirmou todos os DELETEs NG. A diferença de CPU foi +32,48% para F. A janela útil do sampler foi de 59 s em ambos os braços.

| Rodada | CPU RTPengine (% de uma CPU) | CPU do SIPp por `schedstat` (s) | Espera acumulada do SIPp em fila (s) | Pacotes RTP encaminhados na janela do sampler | Maior p99 RTP interno (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Par 4, controle | 204,119 | 130,272 | 109,410 | 5.898.700 | 0,942 |
| Par 5, controle | 148,475 | 86,057 | 190,761 | 5.899.409 | 3,488 |
| Par 5, F | 196,695 | 132,487 | 125,212 | 5.898.707 | 0,705 |

O tempo de CPU do gerador obtido em `/proc/<pid>/stat` ficou a menos de 0,04 s do tempo por thread em `schedstat` nas três rodadas. No controle do quinto par, as trocas de contexto do guest caíram a 126.963/s, ante 266.224/s no controle anterior e 268.816/s no braço F seguinte. Os pollers do controle permaneceram nas mesmas quatro CPUs lógicas. Os dados evidenciam variação nas condições de escalonamento durante a coleta. A origem e a contribuição dessa variação para a diferença de CPU ainda precisam de bancada dedicada.

O par permanece na análise com os critérios originais. O registro `block5-cpu-context.json` guarda os números e os hashes dos três resultados. SHA-256 de `block5-control/bridge/result.json` `e1ac2dc1cb0676044e3fdcb3a6dd0fefa9aa719a14cfeec0243128db66d0e23c` e de `block5-f/bridge/result.json` `dc43371073c016511c64faa1185911825300af9627df44325603b175fe36599e`.

O auditor `capacity/analyze_sipp_tasks.py` revalidou as mesmas 108 threads nas bordas de cada janela e a afinidade por thread. Os totais de CPU reproduzidos diferem em até 0,006 s da soma dos deltas sem arredondamento da tabela. Os tempos em fila coincidem na precisão mostrada.

### Resultado dos seis pares

O sexto par BA completou 1.652 chamadas e DELETEs NG em cada braço a 10 CAPS, com zero sessões residuais. F e controle usaram 198,796% e 216,915% de uma CPU, respectivamente. O delta foi −8,35%.

| Bloco | Delta AB (%) | Delta BA (%) | Média de bloco (%) |
| --- | ---: | ---: | ---: |
| 1 | −11,61 | −7,63 | −9,62 |
| 2 | −7,60 | −11,67 | −9,64 |
| 3 | +32,48 | −8,35 | +12,06 |

Os seis pares passaram nos gates exploratórios. O delta médio dos três blocos foi **−2,40%**, com IC95% t bilateral de **−33,51% a +28,71%**. O auditor retornou `NO_CONFIRMED_GAIN` porque a redução média ficou abaixo de 5% e o intervalo inclui zero. O controle 32/1 permanece a referência de pesquisa. A configuração F fica sem promoção para a RC.1 com a evidência deste ensaio.

As 19.824 chamadas foram concluídas, com a mesma contagem de respostas a DELETE NG e zero resíduos por rodada. Nas amostras, o p99 SIP máximo foi 5,853 ms, e o p99 RTP interno máximo foi 3,488 ms. A auditoria PCMA confirmou 5.208.695 pares de payload sem alteração de bytes. Ficou registrada uma lacuna interna de um pacote de entrada em F no par 2. Os contadores de stream do RTPengine conciliam 198.224.456 pacotes em cada lado, sem erros, nas respostas NG da campanha.

A grade fixa de CPUs, o gerador e o pareamento temporal foram mantidos. A mudança de escalonamento no controle do quinto par mostra que a reserva WSL2 ainda é sensível ao ambiente. A nova comparação de CPU para eventual promoção de F requer uma bancada dedicada, com observação concomitante da reserva. A campanha atual permanece registrada com todos os pares.

SHA-256 de `block6-f/bridge/result.json` `365d9146238d4bf0733f206f224c3e45d433f10c485bb5c8ff361ecb148a081e`, de `block6-control/bridge/result.json` `1cae10386820ea3ca0f08e3c5c49eccae3f78d241b0ea52d886c63717ae5e41b` e de `abba-audit.json` `5920fa86b2110a4ba509307bff2dead964276e647433b1ad58e51c9af5579d75`.

A compactação NTFS dos 12 PCAPs RTP do terceiro bloco preservou os hashes e recuperou 572.391.424 bytes durante a operação. Os recibos ficam em `capture-storage-ntfs-block3.json` no diretório da campanha.

[Gráfico dos seis pares](exp-epoll-001-abba.svg) · [Dados normalizados](exp-epoll-001-abba-summary.json) · [Script Matplotlib](plot_epoll_confirmation.py)
