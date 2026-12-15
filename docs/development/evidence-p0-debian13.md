# Evidências funcionais da P0 no Debian 13

Execução em 29/11/2026 na VM Lightsail Debian 13.7 amd64, kernel `6.12.116+deb13-cloud-amd64`, 2 vCPUs, 3862 MiB de RAM utilizável e 74 GiB livres no momento do preflight. O cenário foi executado em namespace com somente loopback e sem rota padrão. As unidades padrão das engines permaneceram mascaradas. O namespace principal manteve SSH ativo e não apresentou listeners SIP ou RTP nas portas da bancada.

| Componente | Versão observada |
| --- | --- |
| OpenSIPS | `3.6.10-1` |
| RTPengine | `12.5.1.31-1` |
| SIPp | `1:3.7.3-2` |
| FFmpeg | `7:7.1.5-0+deb13u1` |
| TShark | `4.4.19-0+deb13u1` |
| sysstat | `12.7.5-2` |

O preflight e os quatro testes de regressão dos utilitários de captura passaram. A validação OpenSIPS e o ping NG passaram antes das chamadas. Nos dois cenários, os SIPp concluíram a chamada. A captura confirmou INVITE, ACK e BYE com respostas correspondentes e Call-IDs diferentes nas duas pernas. O RTPengine reportou zero, uma e zero sessões antes, durante e após a chamada.

| Cenário | Evidência |
| --- | --- |
| PCMA | 200 pacotes recebidos por ponta, sem duplicatas ou lacunas. Áudio de 4,00 s, com 880 Hz no UAC e 440 Hz no UAS em 20/20 janelas de cada lado. |
| PCMA ↔ G.729 | SDP com PCMA 8 na perna UAC e G.729 18 na perna UAS. Cada fluxo recebido teve 200 pacotes, um SSRC e sequência contínua. Os dois WAVs de 4,00 s passaram na análise de tons. |
| ACL | Origem não autorizada recebeu 403 e número sem rota recebeu 404. A captura de ambos os casos não mostrou INVITE do SBC ao UAS. |
| Baseline funcional | `sar` e `pidstat` retornaram zero com seis amostras ociosas e oito durante a execução PCMA. O `sar` mostrou 99,75% de CPU ociosa no intervalo sem chamada e 97,30% na janela da chamada. O `pidstat` registrou CPU e RSS das engines. Gerador, captura e engines dividiram a mesma VM. |

Os artefatos brutos permanecem na VM em `/var/tmp/luminor-p0-pcma-03` e `/var/tmp/luminor-p0-g729-03`. Na tentativa PCMA anterior, o SIPp terminou com sucesso, mas o PCAP ficou sem o BYE final. O launcher passou a usar `tcpdump --immediate-mode` e aguardar o escoamento antes de encerrá-lo. A execução final passou com a captura completa.

| Captura | SHA-256 |
| --- | --- |
| `luminor-p0-pcma-03/call.pcap` | `82207602feeae1cb8babb2d1912d45da728dee32ec802c836b4249dcc0e6982b` |
| `luminor-p0-pcma-03/acl.pcap` | `9b313d1418dfc3e0ef376ce85afaf4b9b3fa5a3b34e159c1a84aabdcde6e0531` |
| `luminor-p0-g729-03/call.pcap` | `1c319f2feee074dace02e5f6346e61de49555ca54479aebb0f710b61ed1eb86f` |

A campanha de capacidade com geradores externos, observação de créditos de CPU e carga sustentada permanece pendente.

## Verificações adicionais do launcher e da topologia

No diretório `/var/tmp/luminor-p0-checks.nVmRTH`, gerei a configuração para UAC `10.70.0.10`, SBC `10.70.0.20` e UAS `10.70.0.30`. O OpenSIPS abriu `10.70.0.20:5060` e o controle NG permaneceu em `127.0.0.1:2223`. O gerador rejeitou endereços repetidos e o endereço fora de RFC 1918 `203.0.113.10`. Uma segunda execução do launcher no mesmo namespace foi recusada com porta UDP NG ocupada. Enviei SIGTERM ao primeiro launcher, aguardei sua saída e confirmei que `ss -H -lntu` ficou vazio. Os logs e o inventário final ficaram no mesmo diretório de evidências.

## Piloto PCMA entre dois hosts

Em 14/12/2026, a Hostinger, com 4 vCPUs e 16 GB, executou OpenSIPS 3.6.10 e RTPengine 12.5.1.31 em userspace. A Lightsail, com 2 vCPUs e aproximadamente 1 GB, executou UAC, UAS e captura com SIPp 3.7.3, sob a trava exclusiva do laboratório. O binário do piloto veio do pacote de laboratório preparado sobre `2f6d866`. Os processos usaram namespaces somente com loopback e sem rota padrão. Um adaptador transportou os datagramas SIP e RTP em conexões SSH, com endereços e portas fixos da topologia de teste. Os tons sintéticos de 440 e 880 Hz foram enviados por dois segundos em PCMA, com cerca de 3,6 s de chamada estabelecida.

Cada degrau compara as chamadas concluídas nos dois SIPp, os pacotes recebidos por perna, a contagem de descartes do `tcpdump` e a lista de sessões NG após o encerramento. A série de referência usou cinco vagas e 60 chamadas a 1 CPS. Os dois SIPp concluíram 60 chamadas sem falhas ou retransmissões. O `tcpdump` registrou zero descartes, chegaram os 6.000 pacotes esperados por perna e o RTPengine voltou a zero sessões.

| CPS configurado | Chamadas concluídas | RTP recebido por perna | Pico amostrado no UAS | SHA-256 da captura |
| --- | ---: | ---: | ---: | --- |
| 1 | 60 | 6.000 / 6.000 | 4 | `921eaa2a873e6caf5659cc83a33a406a9ec60717f25741375dfb20bdafe9e87c` |
| 2 | 120 | 12.000 / 12.000 | 8 | `cd526512f586e1cf798b583c313fe4cf3f07fa243e9a51f9d10bef30be4588b6` |

O intervalo entre o INVITE do UAC e seu 200 OK na captura teve p50 de 153,77 ms e p99 de 236,62 ms a 1 CPS. A 2 CPS, o p50 foi de 162,49 ms e o p99 de 261,19 ms. Os horários dos INVITEs confirmaram as taxas de 1,000 e 2,000 CPS, respectivamente. A latência inclui o túnel e o processamento dos dois endpoints.

Sete amostras de um segundo durante o degrau de 2 CPS mostraram de 97% a 99% de CPU ociosa na Hostinger. Na Lightsail, a faixa foi de 71% a 96%, com até 21% de tempo de CPU tomado pelo hipervisor (`steal`). Essas amostras descrevem os hosts durante a janela observada.

O primeiro degrau a 4 CPS concluiu 240 chamadas nos dois SIPp, sem falhas. A captura inicial da Lightsail descartou 106 pacotes no kernel, o que impediu validar a contagem de mídia desse degrau. A repetição com buffer de captura de 16 MiB encontrou timeouts de SSH durante a preparação. A rampa parou antes dos 8 CPS.

Na retomada, cada host usou uma sessão SSH persistente para transferir e verificar o pacote do ensaio, iniciar o namespace e transportar os datagramas. O cliente usou keepalive de cinco segundos e permitiu uma nova tentativa antes de enviar chamadas. O `tcpdump` passou a usar um buffer de 16 MiB e escrita agrupada. Uma tentativa intermediária ainda encontrou timeout na abertura do SSH da Lightsail. Nas duas tentativas que chegaram a gerar tráfego, as conexões permaneceram abertas até o timeout de 80 s do SIPp e a captura registrou zero descartes no kernel.

| Execução a 4 CPS | Iniciadas no UAC | Concluídas no UAC / UAS | Falhas no UAC / UAS | SHA-256 da captura |
| --- | ---: | ---: | ---: | --- |
| Sessões persistentes | 71 | 36 / 0 | 15 / 51 | `1a19a4aaea78e99870dba0f2175f6738f89fcd3ee6acaad443d7b6849948761e` |
| Sessões persistentes com envio agrupado no controlador | 189 | 119 / 133 | 50 / 39 | `da6e662ab57dddc6c8fe5d1e98eed4ff86f78542c7a7ab37f9eecc678e536663` |

Cada execução previa 240 chamadas. Ainda havia chamadas em andamento quando o SIPp encerrou, por isso o número de chamadas concluídas e falhas fica abaixo do número iniciado. O anteparo para 8 CPS exigia concluir as 240 chamadas em ambas as pernas, receber todo o RTP esperado e confirmar zero sessões NG após os BYEs. A rampa ficou em 4 CPS. Os namespaces do SBC foram encerrados e a trava da Lightsail foi liberada. Os dois hosts ficaram sem listeners UDP de teste nas portas SIP e NG.

A capacidade do túnel e o escalonamento das VMs fazem parte do resultado. A homologação AME-PERF segue pendente em rede de teste roteada, na referência do plano mestre de 8 vCPUs, 16 GB e 1 Gbps. Nessa topologia ainda precisam ser medidos o tráfego misto, a transcodificação, a latência e a estabilidade sustentada.

## Piloto PCMA em rede privada WireGuard

O laboratório roteou SIP e RTP/UDP por WireGuard diretamente entre a Hostinger e a Lightsail. As interfaces temporárias e as rotas privadas `/32` ficaram nos namespaces do ensaio, sem rota padrão. O WireGuard abriu o UDP criptografado pelo namespace de origem. O SSH serviu para orquestração e as chaves privadas foram geradas localmente em cada host. A primeira tentativa de sondagem terminou antes do handshake. Com uma janela maior, o peer confirmou o handshake e a sonda recebeu cinco respostas ICMP. [Integração WireGuard com namespaces](https://www.wireguard.com/netns/)

O SBC executou OpenSIPS 3.6.10 e RTPengine 12.5.1.31 em userspace. A Lightsail executou o SIPp 3.7.3 nas duas pontas e capturou mídia e sinalização na interface WireGuard do namespace. Cada chamada usou PCMA com 100 pacotes RTP esperados por perna. A captura usou buffer de 16 MiB e a fila exclusiva da Lightsail permaneceu em uso durante os ensaios.

| Caso | Chamadas completas por ponta | RTP no UAC / UAS | Pico amostrado no UAS | SHA-256 da captura |
| --- | ---: | ---: | ---: | --- |
| Chamada piloto | 1 | 100 / 100 | — | `a6729f4bc027c186122454a3c3616ea47253a4a74b71c5d0599f9d3971883823` |
| 4 CPS por 60 s | 240 | 24.000 / 24.000 | 15 | `57be26cb88272b328c42fce60ab6962d1ea7bc23bf60a068bef7a9fab1702c13` |
| 8 CPS por 60 s, primeira execução | 480 | 47.999 / 47.996 | 29 | `f28f1fdac895d54a081c648a41363e5f9814d5a8a198343e7f48df28107a19a9` |
| 8 CPS por 60 s, repetição com captura dos dois lados | 480 | 48.000 / 48.000 | 29 | `384e7e0eb283de6829ae469a0013b611e72c8a5f0ad10962cbf6d83d8e7f4c5a` |

A chamada inicial e o degrau de 4 CPS passaram com zero falhas SIPp, retransmissões, descartes da captura ou sessões NG restantes após os BYEs. Em sete amostras de um segundo durante a execução a 4 CPS, a CPU ociosa oscilou entre 98% e 99% na Hostinger e entre 93% e 96% na Lightsail.

Os horários dos INVITEs confirmaram 4,000 e 7,999 CPS na primeira rampa. O p99 entre INVITE e 200 OK visto pelo UAC foi de 17,74 ms e 13,03 ms, respectivamente. A métrica inclui o caminho de rede e os endpoints do piloto.

A primeira execução a 8 CPS concluiu todas as chamadas, esvaziou a lista NG e ficou cinco pacotes abaixo da contagem de mídia esperada, apesar de registrar zero descartes no `tcpdump`. Na Lightsail, a captura preservou os 48.000 pacotes de origem de cada ponta. Na repetição, os dois PCAPs confirmaram 48.000 pacotes em cada um dos quatro sentidos e zero descartes da captura. O PCAP do SBC tem SHA-256 `6646d1b06c6698797cfed3b6472172184072db428aea4d8cd0a3d868f5b3747d`. A repetição teve zero falhas ou retransmissões SIP e registrou 481 respostas NG a DELETE, incluindo a chamada piloto. A consulta final de sessões da repetição foi interrompida na coleta do controlador local. Os namespaces foram removidos e o RTPengine temporário encerrou. A Hostinger preservou suas rotas padrão IPv4 e IPv6.

O ensaio comprova o caminho roteado e uma janela de 60 s a 8 CPS com contagem completa na repetição. A perda da primeira execução permanece sem localização porque aquela captura foi feita só na Lightsail. A homologação de capacidade permanece pendente em hardware de referência, com tráfego misto, transcodificação, carga sustentada e 72 horas de estabilidade.

### Confirmação de encerramento NG a 8 CPS

A repetição `74656c36` executou 480 chamadas PCMA em 60 s. O UAC e o UAS concluíram todas, com zero falhas ou retransmissões. Na Hostinger, a captura registrou 48.000 pacotes RTP em cada um dos quatro sentidos. A Lightsail recebeu 48.000 pacotes por ponta. As duas capturas registraram zero descartes no kernel. A consulta NG `list` retornou zero sessões depois dos BYEs e antes de encerrar a captura do SBC e desmontar a rede.

| Captura | SHA-256 |
| --- | --- |
| Lightsail | `1eae0cd7398cdacd36a0c0fee8391de16d41ca47b5f08a3e472ea35e8c9839e0` |
| Hostinger | `2e160a6e1e85f3cf3fc62926be83c3923d64923bafa440a2d3d0b4e241a95ee1` |

Os dois namespaces foram removidos, a trava da Lightsail foi liberada e as rotas padrão permaneceram com os mesmos próximos saltos e interfaces. O cheque original de teardown comparou também o contador de expiração da rota IPv6 anunciada pelo roteador e retornou erro. A verificação posterior confirmou as rotas com esse contador excluído.

## Carga mista e estabilidade no Docker

O SBC Debian 13 ficou restrito às 8 CPUs lógicas `0–7`, com limite de 16 GiB e swap desabilitado. O gerador usou as CPUs `8–11`, limite de 2 GiB e a mesma rede Docker interna, sem portas publicadas. Os contêineres compartilham o host físico. A rede virtual não mede uma interface física de 1 Gbps nem reproduz um gerador em máquina externa.

O piloto de 60 s executou duas classes simultâneas a 4 CPS cada. Os dois SIPp de cada classe completaram 240 chamadas, sem falhas ou retransmissões. Após o tráfego, `list` devolveu zero sessões NG. O `tcpdump` não reportou descartes no kernel. A contagem RTP recebida foi de 23.897 / 23.898 pacotes na ponte PCMA e 23.899 / 24.000 na transcodificação PCMA ↔ G.729, em UAC / UAS. A captura confirmou payload 8 (PCMA) na ponte e nos lados G.711, e payload 18 (G.729) no destino da transcodificação. Uma amostra por fluxo foi decodificada, com os tons de 440 e 880 Hz presentes nas 10 de 10 janelas verificadas em cada direção. A captura tem SHA-256 `85dbc993fb38e9ebc353a1a8b898cb4e77055924fb02fe95a03e5ce09ef07d4f`.

A primeira execução foi interrompida e o ensaio foi reiniciado em volume Linux nativo após a correção do supervisor. [Diagnóstico, piloto e nova janela](soak-ng-recovery.md)

O ensaio de 72 horas começou em 14/12/2026 às 18h21min49s, horário de Brasília. A carga mantém 4 CPS em ponte PCMA e 4 CPS em transcodificação PCMA ↔ G.729. O gerador registra contadores SIPp por classe, e o SBC amostra CPU, memória, eventos de OOM e sessões NG a cada 30 s. O acompanhamento registra o código de saída do gerador, as chamadas concluídas e a consulta NG final em `soak-result.json`. O resultado permanece pendente até a janela completa e a drenagem das chamadas. A homologação de capacidade também depende da bancada com gerador externo e das metas de concorrência e CPS do plano mestre.

Na leitura intermediária de 15/12/2026, após 8h03min55s de carga no CSV, cada classe registrava 116.111 chamadas concluídas no UAC e no UAS. O contador de falhas no UAC subiu de zero para dois em ambas as classes na mesma amostra cumulativa, em 6h28min14s. Os quatro erros foram classificados como timeout de recepção pelo SIPp. Os UASs registravam zero falhas. Nas amostras de 30 s próximas da mudança, o RTPengine registrou 28, 42 e 30 sessões. O cgroup registrou zero OOM e zero throttling de CPU nessas amostras. As contagens localizam a janela, mas a causa dos timeouts continua em investigação. Os dois contêineres permaneciam ativos.

O registro intermediário está em `.worktrees/routing-qg7/sustained-pcma/soak-interim.json`, SHA-256 `c0edebe51b47b2b202054ae0fc6b68644bb5ecfa3fc472c058267d62df228b2d`.

Na segunda leitura, após 10h45min36s, os UACs registraram 154.898 chamadas PCMA e 154.899 PCMA ↔ G.729 concluídas. Cada UAC tinha três timeouts de recepção. O terceiro timeout apareceu nas duas classes na mesma amostra, em 9h14min05s de execução (15/12/2026 às 06h35min55s UTC). Os UASs registraram zero falhas. As três amostras de cgroup mais próximas do segundo evento mantiveram zero OOM e zero throttling, com 28, 34 e 28 sessões NG. A causa comum permanece em investigação. Os dois contêineres continuaram ativos, sem reinícios.

O segundo registro está em `.worktrees/routing-qg7/sustained-pcma/soak-interim-104536.json`, SHA-256 `beca47a21ac45b3600a4e85b49a0a3e3c497f336a739b81feabc98cb1d9e219e`.
