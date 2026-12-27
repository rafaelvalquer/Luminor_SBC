# P4 · Bridge B2BUA com duas instâncias RTPengine

Os braços 1×4 e 2×2 passaram no Ryzen em contêiner local com rede desabilitada. Cada braço manteve um OpenSIPS B2BUA, quatro CPUs lógicas do SBC, quatro workers de mídia e 200 portas RTP/RTCP no total. Cada lado abriu duas chamadas PCMA simultâneas. O 1×4 colocou ambas no set 43. O 2×2 usou o set 43 para a primeira e o 44 para a segunda, em faixas de portas distintas.

| Braço | PCMA pareado chamada 1, nos dois sentidos | PCMA pareado chamada 2, nos dois sentidos | Pacotes da chamada 2 após o primeiro delete |
| --- | --- | --- | --- |
| 1×4 | 295 / 295 | 695 / 695 | 400 / 400 |
| 2×2 | 295 / 295 | 695 / 696 | 400 / 401 |

As chamadas tiveram ACK e BYE nas duas pernas, um ciclo NG confirmado por diálogo na instância designada e ptime de 20 ms. Os testes de ACL receberam 403 para origem recusada e 404 para destino ausente, sem egress SIP, operações de sessão NG ou sessões residuais. Zero descartes nas duas capturas, quatro códigos 0 do SIPp em cada braço e zero processos residuais no namespace ao publicar o resultado.

A primeira captura de cada braço terminou antes do segundo BYE. O primeiro reteste com captura imediata e marcador pós-drenagem comprovou 2×2, mas o 1×4 acumulou 596 descartes de captura gravando no volume do Windows. O reteste final gravou dentro do contêiner e copiou as evidências completas após cada rodada. Os 17 testes offline passaram.

Dados finais em .work/p4-bridge-tmp-20261226-000759. Os SHA-256 dos PCAPs conferiram com result.json. 1×4 4acf711a47c981005ca5b92002ac9245080e315cb02dce7bef959ebb088dc908. 2×2 4c59f72d70fb0d62b4642826a61c30f9acc49a0a3c2f3be321bb4bcf1ac99da5.

A prova fecha o roteamento funcional Bridge com duas chamadas e o isolamento nos casos exercitados. Carga comparativa, health check durante falha, CANCEL, renegociação, RTCP e controle de afinidade em configuração de produção seguem com gates próprios.

## Extensão da prova funcional 4×1

O novo braço mantém quatro workers de mídia, quatro CPUs lógicas e 200 portas de relay no total. Cada instância usa uma CPU, um set entre 43 e 46, um socket NG local entre 22230 e 22233 e 50 portas consecutivas exclusivamente suas. O perfil cria quatro pares UAC/UAS e quatro destinos. A configuração derivada do compilador aplica a ACL e a rota antes de selecionar o set, com a seleção retida no contexto B2BUA.

Os gates verificam quatro conjuntos de SDP e tuplas PCMA distintos, com mídia simultânea nas oito direções, um ciclo offer/answer/delete confirmado por diálogo e mídia dos três sobreviventes após a confirmação do primeiro DELETE. O controle ACL inclui um destino válido associado a outro tronco e verifica as quatro portas NG. A prova registra a afinidade efetiva de cada daemon e de seus pollers. O marcador de captura vem depois da drenagem, e o resultado exige namespace de PID vazio.

A configuração compilou offline nas três topologias. A suíte multi-instance passou 35 testes, incluindo desvio de set da quarta chamada, ausência de seu DELETE, operação indevida em uma nova porta NG durante uma recusa SIP e um pacote em trânsito entre a requisição e a confirmação do DELETE. A sobrevivência exige que o ingresso e o egresso ocorram depois da confirmação do primeiro DELETE. O replay dos dois PCAPs históricos preservou as identidades, as contagens pareadas e as contagens após o primeiro DELETE.

### Resultado no Debian WSL2

O braço 4×1 passou em namespace privado, no mesmo bundle OpenSIPS 3.6.10 e RTPengine 12.5.1.31 da pesquisa. Os quatro daemons usaram, respectivamente, as CPUs lógicas 16, 18, 20 e 22. A prova mediu as máscaras efetivas dos quatro processos e de seus pollers. Cada chamada usou um ciclo NG e as duas portas SDP de seu próprio set.

| Set | Socket NG | Portas RTP no SDP de oferta e resposta | PCMA pareado nos dois sentidos | PCMA após o primeiro DELETE confirmado |
| --- | ---: | --- | --- | --- |
| 43 | 22230 | 30042 / 30032 | 295 / 295 | 0 / 0 |
| 44 | 22231 | 30060 / 30074 | 695 / 695 | 400 / 400 |
| 45 | 22232 | 30100 / 30124 | 695 / 695 | 400 / 400 |
| 46 | 22233 | 30198 / 30196 | 695 / 695 | 400 / 400 |

Os controles retornaram 404 para destino ausente, 403 para origem recusada e 404 para destino associado a outro tronco. Nenhum controle abriu perna de egresso ou sessão NG. Os oito processos SIPp encerraram com código zero. A captura registrou 9.816 pacotes sem descartes, e o namespace de PID ficou vazio. O replay independente reproduziu integralmente as quatro entradas de mídia e sessão do resultado.

Evidências em `.work/wsl-p4-bridge-4x1-20261226/arm`. SHA-256 de `result.json` `9e9cfbab1459ce0307d4b791f6e93f9ef2151e804204d08f289076e4db836048`, de `bridge.pcap` `9beec26bcae0cae72dd3666df6aade93f42c907cf1c8f4e0d010c1098ae9d5a8` e de `media-affinity.json` `9c2cba0a26f390d777ce29ed7b36aad873ae8c1e7d04f152e071e760acbf7ba2`.

A prova fecha o braço funcional 4×1 com quatro chamadas. A comparação de capacidade exige a mesma concorrência, perfis de chamada, gerador e margem entre 1×4, 2×2 e 4×1. Os validadores de falha ativa, CANCEL, renegociação e RTCP permanecem em etapas próprias.

### Quatro diálogos em cada topologia

O argumento `--dialogs 4` exercita o mesmo perfil nas três topologias. A prova preserva os defaults históricos de dois diálogos em 1×4 e 2×2 e quatro em 4×1. Nas três rodadas WSL2, o perfil compilado antes do overlay, os binários OpenSIPS/RTPengine/SIPp e o orçamento agregado de CPUs e portas conferiram.

| Topologia | Sessões por set na sobreposição | Sessões por set após o primeiro DELETE | Pares PCMA nas oito direções | Pares nas seis direções sobreviventes |
| --- | --- | --- | ---: | ---: |
| 1×4 | 4 | 3 | 4.764 | 2.400 |
| 2×2 | 2 + 2 | 1 + 2 | 4.762 | 2.398 |
| 4×1 | 1 + 1 + 1 + 1 | 0 + 1 + 1 + 1 | 4.764 | 2.400 |

Em 1×4 e 2×2, chamadas ativas no mesmo daemon da chamada encerrada mantiveram mídia. Os três braços passaram os controles de destino e origem, associaram cada diálogo ao set previsto e terminaram com oito códigos SIPp zero, sem sessões NG ou processos residuais. O replay independente conferiu hashes, máscaras de CPU, ciclos NG e contagens de mídia.

Os dados estão em `.work/wsl-p4-bridge-equal4-20261226`. Os SHA-256 de `result.json` são `c76b914009edfb1fcbee62a77f7bfed23b19e73867de25d8198badbaaee3531b` em 1×4, `f463501bfac1661903d2f3bef0b9602032a6b5bf57f21a3ee12cc861ce7283bb` em 2×2 e `5917b31b2d41bfa3e11cd1947567850aa4a4d93612779508e6832db7b312ff13` em 4×1.

O degrau de carga c128 usa quatro shards SIPp, atribuição de trunk a set e coleta por socket NG e por identidade de processo. O planejador reserva 640 portas com margem de 25% para 128 chamadas, em pools de 640, 320 + 320 ou 160 × 4. [Triagem c128](P4-BRIDGE-C128.md)

## CANCEL e re-INVITE

O modo `--lifecycle` exercita quatro trunks em um namespace descartável.
Cada trunk estabelece uma chamada PCMA. Uma segunda chamada no mesmo
trunk chega a 180 sem SDP, com sessão NG já alocada. O driver cancela essa
tentativa, confirma sua remoção no NG e verifica RTP e RTCP das chamadas
sobreviventes. Cada sobrevivente recebe um re-INVITE PCMA com nova
versão de SDP, seguido de BYE. A geração da sessão e o socket do processo
precisam permanecer estáveis até o encerramento.

O auditor cruza as duas pernas SIP com os ciclos NG da captura.
O CANCEL precisa produzir 200, 487 e ACK não-2xx, seguidos de DELETE
confirmado no daemon previsto dentro da janela observada. O re-INVITE
precisa preservar o diálogo, concluir 200/ACK e confirmar offer/answer
no mesmo socket e Call-ID NG. O inventário final vazio complementa
a evidência dos DELETEs em fio.

~~~bash
python3 -B research/performance-lab-v3/multi-instance/run_bridge.py \
  --arm 2x2 --lifecycle --runtime "$runtime" --cpus 16,18,20,22 \
  --gen-cpus 24,26,28,30 --userns --out "$out"
~~~

Repita com `--arm 4x1` em outro diretório. O runner conserva o PCAP,
as identidades do NG, as amostras de mídia e a prova de teardown.
Os dois braços passaram no Debian WSL2. Cada um confirmou quatro
CANCEL iniciais e quatro re-INVITE preservando os diálogos
sobreviventes. São 28 operações NG confirmadas por braço, com
448 pacotes RTP PCMA verificados no receptor correto e 56
observações de RTCP. Cada namespace terminou vazio.

| Braço | CANCEL até DELETE confirmado | SHA-256 de result.json | SHA-256 de bridge.pcap |
| --- | --- | --- | --- |
| 2×2 | 2,263–2,378 ms | `8dca73a1fb0548373e001ddb046ad4d83f7c1e49a5c3e449364def2779e89cff` | `bd1a00327daf2b48a12598fbde320c48af79da71b1b04f3491127501a4408b2f` |
| 4×1 | 2,290–2,579 ms | `31ea68e75c70b7d0ea0009c9c4b14d24e291c4c960fa8069880080197146bca4` | `9aef534a9509643f646acefa64395f9d429ceab4e8804769f68a7dbe851945b5` |

Artefatos em `.work/wsl-p4-lifecycle-live-retry-20261226/2x2` e
`.work/wsl-p4-lifecycle-4x1-nodrop-20261226`. O primeiro 2×2 após
a retomada da VM excedeu o prazo de prontidão NG antes dos SIPs.
A primeira captura 4×1 registrou um descarte e foi excluída. A
repetição elevou o buffer do tcpdump para 8.192 KiB e registrou
1.608 datagramas com zero descartes. A prova mede correção do
ciclo funcional com reoferta PCMA. Capacidade e mudança de
codec permanecem em ensaios próprios.

A revisão independente levou à recusa imediata de inventário que perde ou move sobreviventes, ao vínculo do endereço e da porta SDP ao pool do daemon e à verificação do inventário final antes de selar o resultado. As 56 regressões multi-instância passaram. Entre 139 testes Windows de rede, capacidade, SIP, OpenSIPS e RC.2, 138 passaram e o caso de descritores de /proc requer Linux.
## Perda de um daemon no perfil 2×2

Em Docker no Ryzen, a prova opt-in iniciou dois RTPengines dentro do namespace privado do ensaio e abriu uma chamada por set. O executor enviou SIGKILL somente ao filho do set 43, identificado por pidfd, PID, horário de início, inode NG e namespace. Após o encerramento, as duas pontas enviaram sondas RTP e RTCP à chamada afetada e ficaram sem retorno. O replay confirmou a entrada das sondas e a ausência de egresso.

O set 44 preservou a mesma geração da sessão e recebeu uma nova chamada. Os sockets das pontas validaram sequências, SSRC, payload PCMA e RTCP antes e depois da intervenção. O INVITE destinado ao set perdido recebeu 503 com ACK confirmado. O replay verificou ausência de INVITE para o destino recusado e de OFFER, ANSWER ou DELETE no set saudável durante essa tentativa. Os dois diálogos saudáveis encerraram com BYE seguido de DELETE NG e inventário final vazio. A captura teve 341 registros e zero descartes. O teardown deixou o namespace vazio. A prova verifica isolamento do set e admissão no set saudável. Migração entre sets e encerramento individual do diálogo SIP afetado no OpenSIPS continuam pendentes.

O resultado final está em `E:/Luminor-SBC-evidence/docker-p4-daemon-failure.f43575c6/proof`. SHA-256 do resultado `2cea524f9f36261fcbaa3cd5ee62367f98d0f41f49fde1dc43b75d42b0567faf` e do PCAP `d482966dc04b83bf28d943cfd04fc8093ae3aad33b4e39f2df7dc528df20e781`. A regressão Docker de CANCEL e re-INVITE passou com 1.472 registros e zero descartes em `E:/Luminor-SBC-evidence/docker-p4-lifecycle-regression.eb784226/proof`. As 86 regressões offline de multi-instance passaram. A atividade QEMU de outra frente foi registrada no host. Estes ensaios são funcionais. [Reprodução](../multi-instance/FUNCTIONAL_BRIDGE.md#perda-de-um-daemon-no-p4-22)

### Encerramento SIP do diálogo afetado

A extensão MI usa socket UNIX da fixture e lista entidades e tuplas do OpenSIPS antes e depois do BYE da chamada afetada. Na primeira tentativa, os dois BYE receberam 200, e o cliente descartou uma resposta MI acima de 4.096 bytes por truncamento. O braço repetido leu as respostas até o teto de 65.536 bytes com o cliente de laboratório, que valida credenciais locais e ID JSON-RPC. A prova confirmou BYE/200 nas duas pernas e a remoção dos dois Call-IDs e da tupla correspondente. O inventário passou de oito para seis entidades e de quatro para três tuplas durante essa transição. Os diálogos saudáveis mantiveram suas entradas. O teardown terminou com o namespace vazio e a captura reteve 345 registros com zero descartes. [B2B_ENTITIES 3.6](https://docs.opensips.org/manual/3-6/modules/b2b_entities/) · [B2B_LOGIC 3.6](https://docs.opensips.org/manual/3-6/modules/b2b_logic/) · [MI_DATAGRAM 3.6](https://docs.opensips.org/manual/3-6/modules/mi_datagram/)

O resultado repetido está em `E:/Luminor-SBC-evidence/docker-p4-sip-cleanup.0b6c6445/proof`, SHA-256 `1ec7d8a877c7d75f4238117156a04c9d5c0b4e8650531b13160311dcec56e892`. O módulo `mi_datagram.so` da mesma versão e flags de build foi montado somente para leitura e verificado no `opensips -C` e em execução. SHA-256 do módulo `e69da45f00689508dcab569fc2888eebcd2a66a5e2a05a50e7a030adc42a67b2`. [Reprodução](../multi-instance/FUNCTIONAL_BRIDGE.md#encerramento-sip-com-inventário-mi)

### DTMF RFC 4733 nos dois sets

O canário opt-in negociou PCMA/PT8 e telephone-event/PT101 nas duas pernas de cada chamada. Os sets 43 e 44 encaminharam os dígitos 5/9 e 3/7 nos dois sentidos, respectivamente. Cada sentido entregou 16 pacotes PCMA em torno de um evento de 100 ms com sete pacotes e três relatórios finais. O replay confirmou SDP, associação NG, tuplas, payload, sequência e ausência de tráfego cruzado. Ambas as chamadas concluíram BYE/200 e DELETE, com inventário NG vazio e teardown completo. O tcpdump registrou 335 pacotes e zero descartes. A prova cobre pass-through RFC 4733 negociado.

Resultado em `E:/Luminor-SBC-evidence/docker-p4-rfc4733.f6ab475b/proof`, SHA-256 `1e6dd405310484cd5ba5d99f064c783a344c9400f987510a1eeb0700bb0b670d`. As 97 regressões offline de multi-instance passaram. [Reprodução](../multi-instance/FUNCTIONAL_BRIDGE.md#dtmf-rfc-4733-nos-dois-sets)

Após integrar as duas opções, a repetição do modo anterior de CANCEL e re-INVITE passou em `E:/Luminor-SBC-evidence/docker-p4-lifecycle-regression.800fb55d/proof`. SHA-256 do resultado `7872a30e7c914c79fdff8e29b0bfe0e14dd403cc2ad57f60c056bda93d2ae814`.
