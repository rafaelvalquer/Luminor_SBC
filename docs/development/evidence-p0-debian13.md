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
