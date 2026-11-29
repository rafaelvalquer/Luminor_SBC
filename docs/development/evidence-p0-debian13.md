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
