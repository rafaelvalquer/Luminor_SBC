# Resultados preliminares

As provas locais utilizaram os scripts P0/P7 extraídos de `9ce3c1744d85bc00feae68e2681fae94373be468`. Os binários de cada host já existiam. A ligação integral desses binários com o commit permanece sem manifesto completo. Nas provas locais o gerador compartilhou a máquina do SBC.

| Máquina | Prova | Chamadas | RTP, áudio e drenagem | Outros contadores |
| --- | --- | ---: | --- | --- |
| Lightsail | Uma chamada PCMA/UDP, Bridge Userspace, em loopback de namespace | 1 | 200 pacotes em cada direção, sem duplicatas nem lacunas, 20/20 janelas por tom e zero sessões NG finais | Cgroup transitório com 9,427 s, 1,903 CPU-s e pico de 124 M reportado pelo systemd |
| Hostinger | 10 s a 2 CAPS por classe, SBC, endpoints e PostgreSQL separados por namespace ou cgroup | 40 | 20 Bridge e 20 PCMA ↔ G.729, 2.000 pacotes por direção e classe, zero duplicatas, tons amostrados 10/10 e zero sessões NG finais | 14 sessões NG no pico amostrado, 200 marcos CDR, 40 sessões, 40 tentativas, CPU 1,160247 CPU-s e pico 85.389.312 bytes do cgroup do SBC |

Na Hostinger o p99 INVITE → 200 OK foi 16,504 ms no PCMA e 16,274 ms no PCMA ↔ G.729. A oferta medida foi de 2,0 CAPS por classe. O p99 interno de roteamento permanece sem medição nessa prova. O primeiro arranque parou na resolução do script pela unidade transitória. Uma segunda etapa identificou o subdiretório correto do runtime PostgreSQL. A execução com ambos os caminhos corrigidos concluiu com código zero nas duas pontas, sem descarte no capturador.

Na Lightsail, a chamada passou em OpenSIPS 3.6.10, RTPengine 12.5.1.31 e SIPp 3.7.3. O coletor pós-teste encerrou com código 123 ao procurar o arquivo `proto_udp.so` no diretório de módulos da distribuição. A análise funcional, o estado NG 0 → 1 → 0 e a comparação da rede e do Alpha já tinham passado. A identidade dessa declaração fica pendente no manifesto. A confirmação posterior encontrou a unidade transitória removida e a trava disponível.

Na calibração roteada `758c1660`, a Lightsail gerou as chamadas e a Hostinger executou o SBC em namespaces com WireGuard e sem rota padrão. A chamada inicial e o bloco de 4 CAPS por 60 s completaram. O bloco teve 240 chamadas, uma retransmissão no UAC e zero falhas SIPp. Em ambos os PCAPs, cada um dos quatro sentidos teve 240 fluxos de 100 pacotes PCMA, sem duplicatas nem lacunas de sequência e com tom amostral conferido em 10/10 janelas. A captura do SBC teve zero descarte, a lista NG pós-carga retornou zero e as duas travas foram liberadas. O RTPengine utilizado nesta prova tem hash diferente daquele da calibração mista.

A versão integrada repetiu o teste em `4844eaffb10b` a 2 CAPS durante 60 s. Foram 120 chamadas completas por ponta, zero falhas ou retransmissões, 12.000 quadros PCMA nos quatro sentidos e zero sessões NG residuais. O analisador conferiu sequência e igualdade do conteúdo por fluxo com os tons de referência. As duas unidades confirmaram remoção das interfaces temporárias e igualdade dos snapshots. Duas tentativas anteriores do executor foram invalidadas na limpeza. As reservas e os recursos descartáveis foram conferidos após cada correção.

O novo executor Linux também repetiu o smoke da Lightsail no diretório privado `smoke.uxndYsYB`. O código de saída foi zero, a unidade foi coletada e os hashes do estado do host conferiram antes e depois. O resumo `smoke.json` tem SHA-256 `3b3a994fd6af02965e406645cb0fe0e02932f5e4f684799e9fc2d0a7a45e9e5d`.

A primeira rodada de 8 CAPS, `bfa11628d6cf`, concluiu 480 chamadas em cada ponta. O analisador original comparava o conteúdo na ordem de chegada e rejeitou o bloco. A análise offline, ordenada pela sequência RTP após verificar cadência e duplicatas, encontrou 48.000 quadros em cada sentido nos dois PCAPs e zero fluxos com conteúdo divergente. Houve reordenação em oito fluxos por direção na captura do SBC e em oito fluxos de cada sentido descendente na captura do gerador. A rodada original permanece inválida para inferência de capacidade porque o anteparo de mídia encerrou a série antes da consulta de drenagem. A repetição corrigida, `2e5daf5fe53a`, completou 480 chamadas por ponta, 48.000 quadros em cada sentido e zero sessões NG após os BYEs. Ambas as unidades confirmaram teardown. Continua sendo uma calibração de 60 s com runtime legado.

## Candidato pareado

Na Lightsail foi gerado o pacote de configuração de `9ce3c17` a partir da suíte arquivada. As engines pareadas vieram do bundle de referência, com hashes conferidos e os insumos de build correspondentes por comparação no Git. Os dois workflows Quality First desse commit passaram no GitHub sem disponibilizar pacotes. [Execução 49606619042](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49606619042) · [Execução 49606619247](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49606619247)

| Componente da composição isolada | SHA-256 |
| --- | --- |
| Configuração do candidato | `72cccc30d113e0dabdface36eab337e9b758a79c778eff6f874a92e75096152c` |
| OpenSIPS pareado e módulos | `0a467cc0d188db9dba83af366c959ab6311818209f38f5bb390cef5c5cbd51f3` |
| RTPengine | `ed99c71cf7a2411f4283e146d39c88d4deec80bd4e478fb170ae6231f1adfa17` |

A suíte `verify-p7-paired-opensips-lightsail.sh` passou com a projeção desses pacotes em unidades transitórias. O `invariants.diff` veio vazio e o Alpha permaneceu acessível. A composição e a evidência foram preservadas em `candidate.E7uI9dn3`, sob o diretório privado do piloto da Lightsail. Os pacotes foram verificados e extraídos em diretório privado na Hostinger, sem instalação. O binário OpenSIPS pareado, o RTPengine e o perfil PCMA conferiram antes do piloto no Core fixado. O parser aprovou o perfil no namespace isolado.

Na rodada pareada a 8 CAPS, `37859db87e7a`, os dois SIPp concluíram 480 chamadas. A direção UAC → SBC teve 48.000 quadros na captura da Lightsail e 47.982 na Hostinger. A direção SBC → UAS teve 47.982 nas duas capturas. O déficit correspondeu a 18 fluxos com 99 quadros cada e apareceu antes do encaminhamento pelo SBC. Os dois capturadores reportaram zero descarte. A rodada ficou inválida para capacidade e a série parou antes da consulta NG final. O [gráfico do déficit RTP](evidence/deficit-rtp-pareado.svg) compara as duas janelas pareadas. As unidades foram removidas e os snapshots dos hosts conferiram. No degrau de 4 CAPS, `8466227eb7b4`, o candidato completou 240 chamadas por ponta, sem falhas nem retransmissões. Os quatro sentidos entregaram 24.000 quadros cada, com conteúdo verificado e zero sessões NG após os BYEs. Os pilotos roteados anteriores usaram um runtime legado e continuam identificados separadamente.

O Ryzen está reservado pelo soak de 72 horas. Nenhuma carga desta bancada foi iniciada nele.

## Evidências privadas

| Máquina | Artefato | SHA-256 |
| --- | --- | --- |
| Hostinger | Resumo analisado | `ddf476ab594b96c76680c9476e15f2ee25b4af097397e8a7d170fd220ce0e6b6` |
| Hostinger | PCAP | `e8de7beeb95e0891a00a8759b406ccd8841d2a1267a7265b9d24ce2eda4e5279` |
| Hostinger | Resultados SBC | `bfec609de509c231e7c32ec52baf9a72c38b5d2a087fc27af8a72072cbf8406b` |
| Hostinger | Resultados do gerador e áudio | `4d01aff53e35607de3b02e91cbf75f61b0e009f3cba875e880d6a3dc1ce894e0` |
| Lightsail | PCAP | `bafcc1d56ba081e4ac8b872bb7520e4c72f17ef56cb1d568e3144d2f1220b929` |
| Lightsail | Tons | `9d85663783413a9a35b54af15055adff80446f5470d2371e0488a7627608f7fe` |
| Hostinger, piloto roteado | PCAP no SBC | `a1a2897fe951f76787a59de7e64a837a4efb82a14871e2ac5099a278aeb7a9d5` |
| Lightsail, piloto roteado | PCAP no gerador | `87ff7b3f74fd3b398dc498b246b57bd06b03e9d154b80de42eef2e887bd2cd53` |
| Hostinger, candidato a 4 CAPS | PCAP no SBC | `55c8bf3ce5bbc0ac2b8185b8f3845621a8cc5b5787d6f5dff2da632e39633757` |
| Lightsail, candidato a 4 CAPS | PCAP no gerador | `5fd12f76b9c2384bad06457b9c145c3807cd6bfb2287e4a0bfa02488c03ef824` |
| Hostinger, candidato a 4 CAPS | Resumo RTP e áudio | `f36d3693e4bfb004ee84bed7dd6841f375a0a0d80fe551b2826f2c9244731af9` |
| Lightsail, candidato a 4 CAPS | Resumo RTP e áudio | `cdb47b6098fc085ef20cfadc332d8fabe6ddd8450d6814fa22bcd56dfe591ea4` |
| Hostinger, candidato a 8 CAPS | PCAP no SBC | `968b781790d78f9ed11a2ce5c78248dd76785cccde0634d9e137816586157153` |
| Lightsail, candidato a 8 CAPS | PCAP no gerador | `d44c591f1af791fc4c25526254856c91db4803579e27e6cb82866b17c4abef13` |
| Hostinger, candidato a 8 CAPS | Contagens RTP | `83394883272917831abec9ea8df123fd4a7091ecef0b622b813a3cc306bdc366` |
| Lightsail, candidato a 8 CAPS | Contagens RTP | `91ca3d63929e4b17395b9627cb91f93f1630d445a29ed528d942aa837c56f3a9` |
| Hostinger, repetição de 8 CAPS | Resumo RTP e áudio | `b7f52cad8e5f72503e1d7373947c13f4f57027c858155e46461c460ca6a11db9` |
| Lightsail, repetição de 8 CAPS | PCAP no gerador | `2a6bfe6dbef707b0ab1514f75030f223016a752a75adc9bd2b6c2ed18ae9f34a` |
| Lightsail, repetição de 8 CAPS | Resumo RTP e áudio | `146495b2be70ffc341c9b4913353656be32626a4b99e2303497ceb3e1368acb9` |
| Hostinger, primeira rodada de 8 CAPS | PCAP no SBC | `fb5e5f5ccb41aec39bc46cda2d4e52be449241c96e98a2cf06e5d1a9c72cc9ad` |
| Lightsail, primeira rodada de 8 CAPS | PCAP no gerador | `0b85c8e002da1b09580a04d20cdba4d981b819f0713360543e4ab2c3c6ba7472` |
| Hostinger, primeira rodada de 8 CAPS | Diagnóstico RTP | `66436cf17e1ef3c2b221a3906469c0f1f08f554b3c4acd6c1366be05b83554c0` |
| Lightsail, primeira rodada de 8 CAPS | Diagnóstico RTP | `43addc3e2578d4e1ba786cd5befbcd228038ed34a111c85b84ecc4ed298b1d5b` |
| Hostinger, 2 CAPS | PCAP no SBC | `39532b8d5b47a8a381f6f5cb344eaadfd22972575b809d2a2d4bc61f4047cb28` |
| Hostinger, 2 CAPS | Resumo RTP e áudio | `186fae2d18b8519c4cce34cc4287e9e95cc4425481cedc3712783d15f67c7e11` |
| Lightsail, 2 CAPS | PCAP no gerador | `938baaf3cd46a63c9894353e0d346880fc770a50d08b5cbb99432f1476d3b913` |
| Lightsail, 2 CAPS | Resumo RTP e áudio | `85f9ba4daf99000d6c90ccd676c90e9ea9e798d1678b4a97e5e12e528ee0de0d` |
| Hostinger, piloto roteado | Resumo RTP e áudio | `e1bed727f0521dbb1094fae25b981508523cbf4d968cb45025a59d6238eecfbb` |
| Lightsail, piloto roteado | Resumo RTP e áudio | `fdd8a2bc1a7243028867800a3a1a45b78b39639e7064b9868bb78fabeed329c7` |
| Lightsail | NG pós-BYE | `6ca855a97cb88f5944aca10d214a1d73d64d42c1b783701f7481f1d5ce18f593` |

A Hostinger preservou a rodada privada `luminor-p7-native.P5FGp4Z7` em `/var/tmp`. A Lightsail preservou `performance.3u8w3x0Y` em `~/luminor-lab`. Os inventários de runtime e hashes públicos estão em [JSON](evidence/pilotos.json), com métricas principais em [CSV](evidence/pilotos.csv). Os PCAPs permanecem nesses ambientes. As capturas roteadas ficaram em `/tmp/luminor-routed-758c1660` e `/tmp/luminor-routed-4844eaffb10b` nos dois hosts. As seis capturas roteadas, incluindo os dois degraus do candidato e as rodadas invalidadas, foram copiadas com verificação de conteúdo para `pcaps-roteados` sob os diretórios privados dos dois hosts. Cada diretório contém `SHA256SUMS`.

## Rampa exploratória com o candidato pareado

As duas VPSs executaram o mesmo par de OpenSIPS e RTPengine. Nas medições da Hostinger, o gerador ficou na Lightsail. Na topologia invertida, a Hostinger manteve a âncora WireGuard e passou a executar os dois endpoints SIPp. O relay operou em Bridge Userspace com tabela `-1`. Os índices privados conferiram os executáveis do candidato e os perfis PCMA.

| SBC | Diálogos na janela | Janela | CAPS observados | p95 / p99 INVITE → 200 no gerador | CPU cgroup do SBC | Memória cgroup SBC, máximo amostrado | Resultado |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Hostinger | 25 | 60 s | 4,000 | 12,000 / 12,002 ms | 0,053 núcleo | 133.890.048 bytes | PASS exploratório |
| Hostinger | 50 | 60 s | 3,999 | 11,705 / 11,782 ms | 0,091 núcleo | 206.737.408 bytes | INVALID para capacidade, déficit RTP antes do SBC |
| Lightsail | 10 | 30 s | 2,000 | 12,467 / 12,467 ms | 0,036 núcleo | 78.110.720 bytes | PASS exploratório |

Os três degraus da tabela comprovaram o patamar pelas duas pernas SIP e encerraram com zero sessões RTPengine. A Hostinger a 25 e a Lightsail a 10 preservaram o conteúdo PCMA e as sequências nas duas capturas. Na tentativa final de 50, o gerador emitiu 207.500 quadros no sentido UAS → SBC. A captura de entrada da Hostinger registrou 207.499, mesma contagem vista no encaminhamento SBC → UAC e na recepção do gerador. Os capturadores reportaram zero descartes. Esse degrau identifica uma limitação da topologia medida sem demonstrar saturação do SBC.

As tentativas anteriores de 50 também foram mantidas. `75ac44f5dc5f` perdeu um quadro antes da entrada no sentido UAC → SBC e a captura comprovou apenas 49 encerramentos SIP. `8cb6a9751360` comprovou o patamar no gerador, mas a dissecação do PCAP no cgroup do SBC atingiu o teto de memória depois da carga. A revisão passou a separar a captura SIP e encerrar as engines após a drenagem NG, antes da análise offline. A tentativa `1a11c9e33e50` completou a coleta dos dois hosts com esse desenho.

O orquestrador retomável executou `c5a74849dd3c` para o degrau de 25. A reexecução do mesmo checkpoint manteve uma única tentativa e verificou o hash do resultado. A CPU do cgroup inclui captura e amostragem. O pico de memória do cgroup inclui cache de captura. A latência INVITE → 200 é de sinalização no ponto observado e o p99 interno ainda depende da instrumentação de roteamento.

As capturas permanecem privadas nos diretórios `/var/tmp/luminor-routed-<id>` dos dois hosts. [Dados JSON e hashes](evidence/concorrencia-pcma.json) · [Tabela CSV](evidence/concorrencia-pcma.csv)

## Bridge Kernel exploratório na Lightsail

O ensaio usou a Lightsail como SBC, a Hostinger como gerador e as engines pareadas do Core. O modo Kernel usou a tabela 42 e uma regra limitada às portas RTP do namespace isolado. A coleta cruzou cada porta de ingresso no SBC com sua entrada PCMA na tabela. As rodadas encerraram com zero sessões NG. A remoção da tabela, a conferência das rotas e a comparação dos listeners e do firewall do host integraram a checagem de encerramento.

O piloto `86b948e862dd` confirmou 28.070 pacotes PCMA em 20 portas na janela amostrada. A captura no SBC tem 22.500 quadros em cada uma das quatro pernas. O gerador registrou 22.490 na perna SBC → UAC, com uma lacuna em cada fluxo. A rodada ficou inválida pelo controle de integridade, com a divergência localizada entre os dois pontos de captura.

Na repetição `d96c3f3cb3d8`, as dez chamadas a 2 CAPS se mantiveram na janela de 30 s. As duas capturas confirmaram os 22.500 quadros esperados em cada perna, com sequências e conteúdo PCMA íntegros. As 20 portas tiveram avanço de 1.403 pacotes em aproximadamente 28,07 s entre amostras internas à janela SIP. A menor cadência calculada foi 49,99 pacotes/s por porta. O p99 INVITE → 200 no gerador foi 14,62 ms. O cgroup do SBC utilizou 0,00634 núcleo equivalente. A CPU do guest, que inclui softirq e serviços concorrentes, registrou 1,63% de execução e 0,036% de steal. A janela qualifica o caminho de mídia e seu patamar exploratório.

### Comparação de encaminhamento ABBA

A sequência A foi interrompida em `2e4aef34070b`. O SBC capturou 22.500 quadros em cada perna, e o gerador registrou 20 lacunas em SBC → UAC e cinco em SBC → UAS. A comparação excluiu a rodada e preservou o checkpoint. A repetição B partiu do mesmo índice de runtime e das mesmas condições configuradas.

A correlação offline por porta, SSRC, sequência e timestamp RTP encontrou quatro grupos de quadros presentes somente na saída capturada do SBC, agrupados por intervalos de até 2 ms. No piloto Kernel foram 10 quadros em SBC → UAC aos 24,991 s desde o primeiro RTP. No controle Userspace foram dois grupos de 10 quadros em SBC → UAC aos 27,024 s e 42,545 s e um grupo de cinco quadros em SBC → UAS aos 43,559 s. O ponto exato da perda entre as capturas segue indeterminado.

| Ordem | Rodada | Modo | Resultado | CPU cgroup SBC (núcleos) | CPU do amostrador (núcleos) | CPU guest | Steal guest |
| ---: | --- | --- | --- | ---: | ---: | ---: | ---: |
| 1 | `d70b9ba11d3a` | userspace | PASS_EXPLORATORIO | 0,03322 | 0,00178 | 2,95% | 0,054% |
| 2 | `5c10637fff9e` | kernel | PASS_EXPLORATORIO | 0,00648 | 0,00214 | 1,91% | 0,036% |
| 3 | `ea81c825ffcf` | kernel | PASS_EXPLORATORIO | 0,00652 | 0,00214 | 1,63% | 0,018% |
| 4 | `4ede250c8d35` | userspace | PASS_EXPLORATORIO | 0,03439 | 0,00214 | 2,91% | 0,393% |

Média de 0,03381 núcleo no cgroup em Userspace e 0,00650 em Kernel, delta relativo de -80,8%. A CPU de execução do guest inteiro foi 2,93% em Userspace e 1,77% em Kernel. São medidas de escopos distintos. O cgroup inclui capturador e amostrador, que consulta a tabela somente no Kernel. O guest inclui softirq e serviços concorrentes. A carga fixa exploratória sustenta somente a comparação das janelas observadas.

As duas sequências preservaram os logs e PCAPs nos diretórios privados da bancada. [Dados JSON, proveniência e hashes](evidence/encaminhamento-pcma.json) · [Métricas por rodada em CSV](evidence/encaminhamento-pcma.csv) · [Gráfico Kernel e Userspace](evidence/bridge-shm-kernel-comparison.svg)

## Bridge AUTO nas duas VPSs

O executor reutilizou a política AUTO do candidato com os binários verificados dos dois runtimes. Cada rodada sustentou 10 chamadas a 2 CAPS por 30 s. Os PCAPs coincidiram nas sequências RTP dos dois lados e confirmaram 22.500 quadros PCMA por perna ao longo da chamada completa. As duas rodadas terminaram com zero sessões NG e a comparação do estado do host passou.

| SBC | Rodada | Caminho efetivo | Evidência na janela SIP |
| --- | --- | --- | --- |
| Lightsail | `a573805205d9` | Kernel | 20 portas PCMA na tabela 42, 28.100 pacotes e cadência mínima de 50,01 pacotes/s por porta |
| Hostinger | `28cce97b5ff0` | Userspace por fallback | Controle do módulo ausente, tabela -1 no processo e 29.040 datagramas UDP recebidos e 29.040 enviados no namespace do SBC |

A primeira tentativa na Hostinger encontrou ausência de `nft`. A comparação passou a usar `iptables-save` e `ip6tables-save`, já presentes nesse host. A tentativa `e546a654bcfa` comprovou o plano de mídia, mas encerrou com o listener UDP 51820 da própria rodada ainda transitório no snapshot. A comparação foi repetida depois de o executor passar a aguardar por até dois segundos a liberação do socket. Localmente, o pacote do executor passou a seguir pela entrada SSH para evitar o limite de tamanho da linha de comando do Windows. A verificação de SHA-256 continua aplicada antes da extração.

A Lightsail repetiu a prova na rodada `eed5b39812bb`. O contador confirmou 28.070 pacotes PCMA e a verificação do estado final incluiu o socket UDP 51820 também na Hostinger como gerador.

Os registros brutos estão em `/var/tmp/luminor-routed-<id>` nos dois hosts. [Dados JSON e hashes](evidence/auto-pcma.json) · [Tabela CSV](evidence/auto-pcma.csv)

## Transcoding RC.2 exploratório na Hostinger

As 24 rodadas da série principal confirmaram 240 chamadas, áudio bidirecional sintético e zero sessões residuais. Cada comparação manteve a mesma carga e a mesma afinidade entre variantes. A diferença observada na CPU média por chamada foi de 4,74% em PCMA ↔ G.729 e 3,87% em PCMU ↔ G.729, com faixas sobrepostas. [Metodologia, limitações e evidências](ENGINE_COMPARISON.md#hostinger--abba-exploratório)

## Bridge Userspace · refinamento de cinco minutos

A Hostinger executou o SBC e a Lightsail gerou a carga da rodada `8d164ad77065`. As duas pernas SIP mantiveram dez diálogos simultâneos por 300 s a 2 CAPS e encerraram com zero sessões NG. Ao longo dos 315 s de áudio por fluxo, cada captura registrou 157.500 quadros PCMA em cada uma das quatro pernas. As sequências e o conteúdo corresponderam entre os hosts, sem lacunas. O maior jitter observado foi de 9,18 ms, e o p99 INVITE → 200 no gerador foi de 11,678 ms.

| Host | Função | CPU do cgroup | Pico de memória do cgroup | Reanálise do PCAP |
| --- | --- | ---: | ---: | ---: |
| Hostinger | SBC | 0,0292 núcleo | 172,2 MiB | 1,56 s |
| Lightsail | Gerador | 0,0429 núcleo | 249,7 MiB | 3,43 s |

Cada PCAP ocupou 136.128.766 bytes. A reanálise reproduziu os resumos RTP originais. O pico de memória inclui páginas de arquivo da captura e a preparação da rodada. As duas unidades encerraram com a comparação final do host aprovada. Em testes separados, o fechamento do canal SSH parou as unidades descartáveis nas duas VPSs. O patamar de cinco minutos é uma prova em carga fixa, abaixo dos degraus anteriores de concorrência da Hostinger.

A primeira rodada de 30 min a 10 chamadas foi concluída em `1a87dd1bc36b`. A medição está descrita abaixo. [Dados e hashes](evidence/pcma-refinamento.json) · [Tabela CSV](evidence/pcma-refinamento.csv)

## Bridge Userspace · primeira sustentação de 30 minutos

A Hostinger sustentou dez chamadas PCMA a 2 CAPS na rodada `1a87dd1bc36b`, com SIPp na Lightsail. Cada perna de cada PCAP registrou 907.500 quadros durante os 1.815 s de áudio por fluxo. As capturas preservaram conteúdo e sequência, sem lacunas, duplicação ou OOM. A Hostinger registrou 14 quadros reordenados e a Lightsail sete. A drenagem terminou com zero sessões NG. O p99 INVITE → 200 no gerador foi 11,293 ms.

| Host | CPU do cgroup | Pico do cgroup | Anônima máxima | Arquivos máximos | Análise RTP |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hostinger | 0,0291 núcleo | 275,0 MiB | 38,6 MiB | 226,8 MiB | 8 s |
| Lightsail | 0,0434 núcleo | 244,6 MiB | 44,1 MiB | 165,9 MiB | 21 s |

Cada captura ocupou 784.128.768 bytes. Esta foi uma repetição válida em carga fixa e não determina o degrau máximo nem o limite recomendado. [JSON e hashes](evidence/pcma-sustentacao.json) · [CSV](evidence/pcma-sustentacao.csv)

## Descoberta de stress · 50 chamadas a 10 CAPS

A qualificação em loopback da Lightsail manteve 60 chamadas a 12 CAPS por 60 s, com aproximadamente 6.001 datagramas UDP/s por sentido. O maior descritor SIPp observado foi 66 e a CPU do núcleo mais ocupado ficou abaixo de 4,5% nas duas qualificações. Isso comprova a oferta local do gerador nessa carga. A verificação entre hosts foi feita separadamente.

| Rodada | UAC → SBC, ausentes na entrada | UAS → SBC, ausentes na entrada | Resultado |
| --- | ---: | ---: | --- |
| `bf3204b69422` | 3 | 3 | FAIL_NETWORK |
| `3b2084e3fc6e` | 0 | 2 | FAIL_NETWORK |

O gerador emitiu os 187.500 quadros esperados em cada perna de ingresso nos dois ensaios. Os capturadores registraram zero descartes, e os déficits apareceram antes da entrada observada no SBC. Os dois patamares SIP atingiram 50 chamadas e encerraram com zero sessões NG. A CPU do cgroup do SBC foi 0,088 e 0,096 núcleo equivalente. O primeiro limite do processamento do SBC segue indeterminado. A topologia inversa foi executada após a liberação das travas. [JSON e hashes](evidence/stress-bridge-hostinger.json) · [CSV](evidence/stress-bridge-hostinger.csv)

### Topologia inversa de stress

Com a Lightsail como SBC e a Hostinger como gerador, o PCAP da Lightsail registrou 187.500 quadros em cada perna de saída nas duas rodadas. Na primeira, faltaram 16 e 12 quadros nas respectivas pernas na Hostinger. Na repetição, faltaram 43 e 37. A Hostinger passou a qualificação local a 60 chamadas e 12 CAPS nas duas tentativas. A inversão trocou o papel do SBC, e a divergência permaneceu na direção física Lightsail → Hostinger. O trecho inclui o transporte WireGuard e a rede entre as duas capturas. As quatro rodadas de stress drenaram as sessões NG. [Dados da topologia inversa em JSON](evidence/stress-bridge-lightsail.json) · [CSV](evidence/stress-bridge-lightsail.csv)

### RC.2 em carga local crescente

A Hostinger validou 100 chamadas a 50 CAPS e 200 a 100 CAPS, com oito rodadas ABBA em cada degrau de quatro segundos de mídia por chamada. A 200, o máximo observado foi 30,26 ms de p99 INVITE → 200 OK e 6,94 ms de jitter RTP. O RTPengine atingiu de 98,2 a 114,2 MiB de RSS de pico, com 24 threads. Em PCMA, Optimized consumiu em média 9,17% menos CPU por chamada a 200. A mesma vantagem média não apareceu no degrau de 100. [Comparativo por variante](ENGINE_COMPARISON.md)

### Bridge local na Hostinger

O Bridge PCMA Userspace passou 100 chamadas a 20 CAPS e 200 a 40 CAPS, cada degrau com 60 s de sobreposição. As quatro pernas de cada rodada tiveram zero lacunas, e a lista NG esvaziou. A 200, os 750.000 quadros por perna foram integralmente validados. O maior jitter foi 9,28 ms, o p99 INVITE → 200 OK foi 1,969 ms e a CPU do cgroup compartilhado foi 0,471 núcleo equivalente. A captura integral de 691.907.758 bytes pressionou o teto de memória do cgroup sem OOM. A primeira tentativa de 400 chamadas a 80 CAPS descartou 249.747 pacotes no capturador. A repetição com 1 GiB no cgroup passou, com 1,5 milhão de quadros por perna, zero lacunas, zero sessões NG finais e PCAP de 1.383.820.304 bytes. O p99 SIP foi 15,191 ms e a CPU do cgroup compartilhado foi 1,031 núcleo equivalente. O gerador da Lightsail passou em loopback a 160 chamadas e 32 CAPS, com pico médio por núcleo de 8,52% durante o patamar. A guarda encerrou o degrau de 240/48 antes da oferta. [JSON com hashes](evidence/bridge-local.json) · [CSV](evidence/bridge-local.csv)

A repetição RC.2 a 400 chamadas e 200 CAPS validou oito rodadas de quatro segundos. Em PCMA, Optimized consumiu em média 4,89% menos CPU por chamada. Em PCMU, a diferença foi 10,10%. O p99 INVITE → 200 OK variou entre 23,39 e 458,27 ms. O pior ponto ocorreu em PCMU Standard. O jitter máximo ficou em 9,13 ms. [Evidência ABBA](evidence/rc2-abba-400.json)

### Afinidade de CPU no Bridge local a 400/80

| vCPUs do SBC | CAPS observados | p99 SIP (ms) | Maior jitter RTP (ms) | CPU equivalente do RTPengine | CPU equivalente do cgroup |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 80,00 | 14,442 | 11,92 | 0,356 | 0,786 |
| 2 | 79,98 | 15,191 | 7,97 | 0,512 | 1,031 |

As duas rodadas sustentaram 400 chamadas por 60 s, com RTP íntegro e zero sessões NG finais. SIPp e a captura usaram CPUs 2–3. Cada configuração tem uma rodada válida nesse patamar. A medição de eficiência de escala exige o limite sustentável de cada configuração. [Dados e hashes](evidence/bridge-affinity.json)

A Hostinger passou o degrau Bridge de 496 chamadas a 100 CAPS com duas vCPUs para o SBC. A janela de 60 s registrou 99,96 CAPS e 1,86 milhão de quadros por perna, com zero lacunas, duplicatas e sessões residuais. O p99 SIP foi 19,014 ms, o maior jitter foi 10,69 ms e o cgroup compartilhado usou 1,361 núcleo equivalente. Os dois SIPp atingiram 502 descritores amostrados por processo. O patamar de 496 alcança o orçamento conservador de partida do executor. [Dados Bridge](evidence/bridge-local.json)

### RC.2 com gerador externo

A Hostinger e a Lightsail concluíram quatro rodadas ABBA PCMA a 10 chamadas e 2 CAPS com 60 s de patamar. As variantes convergiram nos hashes de áudio, nos 37.500 quadros por perna e em zero sessões residuais. A Optimized usou em média 3,65% menos CPU do RTPengine na carga. As duas tentativas PCMU foram invalidadas por perdas anteriores à entrada do SBC. [Resultados e diagnóstico](ENGINE_COMPARISON.md)

### Bridge local no Ryzen

O Ryzen passou 100/20, 200/40, 400/80 e 496/100 em quatro janelas independentes de 60 s de Bridge PCMA Userspace. O ambiente foi Docker Desktop/WSL2 com kernel 6.6.87.2, runtime legado separado do pareado das VPSs, contêiner sem rede e CPUs lógicas 16 e 18 para o SBC, 20 e 22 para SIPp e captura. O guest informou um par SMT distinto para cada CPU escolhida. No degrau de 496, o RTPengine usou 1,37 núcleo e o cgroup completo usou 2,74 núcleos equivalentes. O p99 SIP foi 32,16 ms e o jitter máximo foi 14,08 ms. As quatro pernas tiveram 1,86 milhão de quadros cada, zero lacunas e duplicatas. Houve zero sessões NG residuais. O launcher confirmou teardown e liberou a trava nativa após a prova. [JSON e hashes](evidence/bridge-ryzen-local.json) · [CSV](evidence/bridge-ryzen-local.csv) · [Gráfico](evidence/bridge-ryzen-load.svg)

### Ryzen · limite observado da memória compartilhada do OpenSIPS

| SHM | Chamadas e CAPS oferecidos | Janela-alvo | Estabelecidas | Resultado |
| ---: | ---: | ---: | ---: | --- |
| 32 MiB | 580/116 | 60 s | 580 | PASS exploratório |
| 32 MiB | 640/128 | 60 s | 614 | FAIL_SBC por alocação SHM |
| 64 MiB | 640/128 | 60 s | 640 | PASS exploratório |

As três rodadas usaram o mesmo binário do SBC, versão do SIPp, cgroup de 2 GiB, CPUs e captura integral em Docker sem rede. A falha a 640 com 32 MiB deixou 40 bytes livres no alocador do OpenSIPS e registrou 61 erros de criação de contexto do RTP relay. A captura teve zero descartes e a lista NG terminou vazia. A primeira falha fica atribuída ao pool configurado da aplicação. O Docker não registrou OOM do cgroup.

Com 64 MiB, a repetição entregou 2,4 milhões de quadros em cada uma das quatro pernas e drenou a zero. A oferta observada foi de 127,89 CAPS e o p99 INVITE → 200 OK foi 51,686 ms. Os dois SIPp ficaram abaixo da guarda de descritores. Com 32 MiB a 580, os picos foram de 587 e 587, com p99 SIP de 86,173 ms. A opção -m do OpenSIPS configura o pool SHM e foi aplicada apenas neste contêiner de benchmark. [Evidência e hashes](evidence/bridge-ryzen-shm.json) · [OpenSIPS 3.6.10](https://github.com/OpenSIPS/opensips/blob/3.6.10/main.c#L392-L406)

O refinamento a 610 chamadas e 122 CAPS por 300 s com SHM de 32 MiB completou os 610 diálogos e não registrou falta de SHM. A rodada foi invalidada por 1.589.016 descartes do tcpdump e hiato de 4,750 s na telemetria. O cgroup registrou 46.886 eventos no teto de memória e zero OOM. A lista NG retornou vazia. Esse degrau não fecha o intervalo de capacidade com qualidade validada. [Dados e hashes](evidence/bridge-ryzen-shm.json)

O controle direto do gerador Ryzen sem SBC confirmou 960 chamadas a 192 CAPS por 60 s. Cada perna teve 3,6 milhões de quadros, com zero lacunas e captura completa. As CPUs 20 e 22 registraram ocupações de 80,34% e 80,11%, os dois processos chegaram a 967 descritores amostrados e os contadores UDP de erro ficaram em zero. O controle comprova oferta de 120% para um degrau de 800 chamadas a 160 CAPS e não mede capacidade do SBC. [Dados do gerador](evidence/ryzen-generator-960.json)

A 800 chamadas e 160 CAPS com SHM de 64 MiB, os 800 diálogos foram estabelecidos e drenaram a zero. O capturador descartou 1.148.549 pacotes, enquanto o gravador registrou uma sincronização de 9,741 s. A qualidade de mídia integral ficou sem evidência nesse degrau. A telemetria cobriu 144 threads do OpenSIPS e do RTPengine ao longo do patamar e foi preservada para diagnóstico, sem validar capacidade. [Resultados por thread e evidência da invalidação](evidence/bridge-ryzen-shm.json)

Em novo refinamento com o gravador assíncrono e oito lotes pendentes, o Ryzen completou 610 chamadas a 122 CAPS por 300 s. Os descartes do capturador caíram de 1.589.016 para quatro, com zero eventos no limite de memória do cgroup e zero sessões NG finais. O controle ainda ficou inválido para capacidade por falta de uma captura integral sem descartes. [Contagens da repetição](evidence/bridge-ryzen-shm.json)

Com o buffer de captura de 128 MiB, o Ryzen validou **610 chamadas por 300 s** com SHM de 32 MiB. O patamar mediu 121,99 CAPS e p99 SIP de 47,928 ms. A captura integral registrou 9.607.500 quadros por perna, zero lacunas, duplicatas ou descartes e áudio PCMA compatível com a fonte em todos os fluxos. Os SIPp chegaram a 617 descritores cada e a lista NG terminou vazia. O intervalo observado com SHM de 32 MiB ficou entre o último sucesso a 610 e a falha de alocação a 640. A largura do intervalo foi 4,9% sobre o último sucesso. [Prova do patamar](evidence/bridge-ryzen-shm.json)

Com SHM de 64 MiB e o buffer de 128 MiB, o Ryzen validou **800 chamadas Bridge Userspace por 60 s**, a 159,940 CAPS, com p99 SIP de 77,089 ms. As quatro pernas tiveram 3.000.000 quadros cada, sem lacunas, duplicatas ou descartes do tcpdump. O RTPengine usou 1,244 núcleos equivalentes nas duas CPUs reservadas ao SBC. A lista NG e os sockets de teste foram drenados. A carga é o maior patamar exploratório validado desse perfil; o limite superior com 64 MiB permanece em investigação. [Prova da rodada](evidence/bridge-ryzen-shm.json)

O controle direto com dois pares SIPp em quatro CPUs validou 1.152 chamadas por 60 s a **232,04 CAPS** pela medida que desconta as bordas dos pares. Cada uma das duas direções teve 4.320.000 quadros PCMA e todas as portas conferiram com o SDP. Os quatro processos chegaram a 583 descritores cada, com zero descartes da captura. O controle qualifica a oferta de 120% para o próximo degrau local com SBC, de 960 chamadas a 192 CAPS. [Prova do controle](evidence/ryzen-generator-1152.json)

Com a oferta qualificada, o Ryzen validou **960 chamadas Bridge PCMA por 60 s**. A taxa conjunta medida entre os pares foi 191,90 CAPS e o p99 INVITE → 200 OK foi 33,232 ms. As quatro pernas tiveram 3.600.000 quadros cada, sem lacunas, duplicatas ou desvios das associações de portas do SDP. A captura teve zero descartes, os quatro SIPp chegaram a 487 descritores cada e a drenagem deixou zero sessões NG. O RTPengine usou 1,475 núcleo equivalente nas CPUs do SBC. [SIP, SDP, RTP e telemetria](evidence/bridge-ryzen-partitioned.json)

O controle seguinte validou 1.440 chamadas por 60 s e 289,89 CAPS medidos entre os pares. As duas direções reproduziram 5.400.000 quadros PCMA cada e conferiram com o SDP, sem descartes do capturador. Os quatro SIPp chegaram a 727 descritores. A oferta atingiu 120% de 1.200 chamadas e 240 CAPS. [Controle do gerador](evidence/bridge-ryzen-partitioned.json) · [CPU e latência dos patamares validados](evidence/bridge-ryzen-stress.svg)

O Bridge PCMA validou **1.200 chamadas por 60 s** a 240,02 CAPS medidos entre os pares. O p99 INVITE → 200 OK foi 36,896 ms. As quatro pernas registraram 4.500.000 quadros cada, com continuidade na janela comum, portas conferidas com o SDP e zero descartes da captura. O RTPengine usou 1,659 núcleo equivalente. A drenagem terminou sem sessões NG ou sockets residuais. [Prova do Bridge](evidence/bridge-ryzen-partitioned.json)

O primeiro controle direto a 1.920 chamadas e 386 CAPS foi invalidado por um intervalo de chegada de 255,431 ms numa direção RTP durante o patamar. O teto do validador é de 250 ms. Todos os 7.200.000 quadros de cada direção estavam presentes, com portas conferidas, zero lacunas de sequência e zero descartes de captura. A repetição mantém a mesma afinidade e os mesmos critérios. [Diagnóstico do gerador](evidence/bridge-ryzen-partitioned.json)

A repetição a 1.920 chamadas passou com 386,034 CAPS medidos entre os pares e intervalo máximo de chegada de 93,108 ms durante a janela comum. As duas direções conferiram novamente com o SDP. A repetição qualifica a oferta para explorar 1.600 chamadas a 320 CAPS e a primeira rodada preserva a variação observada na cadência. [Duas rodadas do controle](evidence/bridge-ryzen-partitioned.json)

No degrau de 1.600 chamadas a 320 CAPS com pool de 64 MiB, o OpenSIPS registrou 14 erros de alocação SHM e nove falhas na criação de contexto do relay. Os UACs reportaram 1.393 cenários concluídos e 207 falhos. O Docker registrou zero OOM e zero eventos no teto de memória. O capturador descartou 7.574.711 pacotes e o gravador registrou uma sincronização de 11,615 s. A escassez de SHM está comprovada no log da engine e a qualidade RTP ficou indeterminada nessa captura. A lista NG terminou vazia. [Evidências do degrau e do controle do gerador](evidence/bridge-ryzen-partitioned.json)

No refinamento com SHM de 64 MiB, o OpenSIPS registrou 76 erros de alocação a 1.400 chamadas e 280 CAPS. A captura descartou 12.585.795 pacotes, com uma sincronização de 16,306 s. A 1.300 chamadas e 260 CAPS, houve 19 cenários SIPp não concluídos nos UACs e 2.302.826 descartes da captura. A engine ficou sem registros de falta de SHM nessa rodada. As duas listas NG terminaram vazias. Para 64 MiB, o último patamar com mídia validada é 1.200 e a primeira carga com evidência de esgotamento do pool é 1.400. [Controles e tentativas de refinamento](evidence/bridge-ryzen-partitioned.json)

Na repetição de 1.600/320 com SHM de 96 MiB, cgroup de 3 GiB e fila de 16 lotes, houve zero descartes da captura e zero erros de alocação SHM. A captura comprovou INVITE, 200, ACK e BYE para os 1.600 diálogos nas duas pernas. Cada UAS respondeu a 764 de 800 BYEs. Os 72 diálogos sem resposta tiveram ACK repetido na perna UAS, enquanto os 1.528 diálogos com ACK único fecharam. O cenário SIPp foi ajustado para receber o ACK repetido sem avançar o estado ou reiniciar a mídia. [Evidências da sinalização](evidence/bridge-ryzen-partitioned.json) · [RFC 3261](https://www.rfc-editor.org/rfc/rfc3261#section-13.2.2.4) · [Implementação SIPp 3.7.3](https://github.com/SIPp/sipp/blob/v3.7.3/src/call.cpp#L5234-L5255)

A repetição de 1.300/260 com SHM de 64 MiB, cgroup de 3 GiB e fila ampliada comprovou 1.300 diálogos completos no PCAP SIP. O capturador registrou 4.758.554 descartes de pacotes e faltou uma amostra de telemetria junto à borda da janela. A rodada permaneceu inválida para qualidade RTP e capacidade. [Evidências do refinamento](evidence/bridge-ryzen-partitioned.json)

O cenário corrigido concluiu os 1.600 diálogos SIP a 319,82 CAPS. A inspeção da captura encontrou uma única inversão de 1 µs entre diálogos distintos, compatível com a resolução do PCAP de loopback. A verificação continua exigindo ordem estrita dentro de cada diálogo. A rodada ficou inválida para mídia por 7.242.299 descartes de captura e uma sincronização de 21,540 s. O próximo ensaio separa a captura em tmpfs da gravação em disco. [Relatório e revalidação SIP](evidence/bridge-ryzen-partitioned.json)

Com SHM de 96 MiB e captura em RAM, o Ryzen validou **1.400 chamadas por 60 s** a 279,75 CAPS. As quatro pernas registraram 5.250.000 quadros cada, com portas conformes ao SDP e zero descartes, lacunas ou duplicatas. O p99 INVITE → 200 OK foi 352,807 ms. A drenagem deixou zero sessões NG e zero sockets de teste. [SIP, SDP, mídia e recursos](evidence/bridge-ryzen-partitioned.json)

A rodada de 1.600/320 a 96 MiB com captura em RAM foi revalidada offline do PCAP original. Houve zero descartes e as quatro pernas tiveram 6.000.000 quadros cada, com portas SDP, cadência e conteúdo corretos. As entradas do SBC passaram na continuidade. As duas saídas apresentaram intervalos máximos de 380,466 e 382,001 ms, acima do teto de 250 ms. Todos os 1.600 diálogos SIP completaram com taxa agregada de 319,80 CAPS, p99 de 1.259,351 ms e zero sessões NG residuais. O RTPengine usou 1,944 dos dois núcleos equivalentes reservados ao SBC. As CPUs 16 e 18 registraram 97,69% e 97,39% de ocupação. O intervalo atual entre o último patamar com mídia validada e o primeiro limite de continuidade comprovado nesse perfil vai de 1.400 a 1.600 chamadas. [Prova integral e cadeia de revalidação](evidence/bridge-ryzen-partitioned.json)

Na mesma configuração de 96 MiB e captura em RAM, o patamar de 1.300 chamadas a 259,79 CAPS passou por 60 s. Foram 4.875.000 quadros por perna, zero descartes, zero sessões NG finais e p99 INVITE → 200 OK de 250,727 ms. O p99 interno medido posteriormente no mesmo PCAP foi de 152,405 ms. [Medição interna e hashes](evidence/bridge-ryzen-routing-latency.json) Junto com os degraus de 1.400 e 1.600, a rodada mostra a subida de latência SIP antes de falhar a continuidade RTP nas saídas. [Tabela de stress](evidence/bridge-ryzen-stress.csv) · [Gráfico](evidence/bridge-ryzen-stress.svg)

O refinamento a **1.500 chamadas e 300,07 CAPS** fechou todos os diálogos. As quatro pernas somaram 5.625.000 quadros cada, sem lacunas de sequência nem descartes de captura. Dentro dos 60 s de patamar, os mínimos por fluxo nas duas saídas foram 2.997 e 2.995 quadros, abaixo do mínimo de 2.998. As entradas passaram. O p99 INVITE → 200 OK foi 831,652 ms e cada CPU do SBC ficou em cerca de 98,2% de ocupação. A faixa observada nessa configuração vai de **1.400 chamadas com mídia validada a 1.500 com falha de continuidade**, diferença de 7,14% sobre o último patamar válido. [Quadros, latência e recursos do refinamento](evidence/bridge-ryzen-partitioned.json)

O refinamento com SHM de 96 MiB validou **1.024 chamadas PCMA por cinco minutos**, a 206,10 CAPS medidos entre os pares e p99 INVITE → 200 OK de 37,380 ms. As quatro pernas tiveram 16.128.000 quadros cada, com áudio e portas conferidos, zero lacunas, duplicatas ou descartes. A lista NG e os sockets ficaram vazios. O PCAP integral de 14,85 GB foi persistido após a medição. [Evidência do refinamento](evidence/bridge-ryzen-partitioned.json)

Com **quatro CPUs reservadas ao SBC**, o Ryzen validou **1.600 chamadas por 60 s**, a 319,83 CAPS. Mantiveram-se o runtime, a configuração SIP, o pool de 96 MiB, as CPUs do gerador e a captura em RAM. As quatro pernas RTP tiveram 6.000.000 quadros cada, com SDP, áudio e continuidade conferidos, zero descartes e drenagem completa. O p99 INVITE → 200 OK passou de 1.259,351 ms na rodada de duas CPUs para 80,829 ms com quatro. As oito CPUs usadas tinham pares SMT distintos segundo o guest. [Medições pareadas por afinidade](evidence/bridge-ryzen-partitioned.json)

O controle direto em quatro pares SIPp validou **2.400 chamadas por 60 s** a 484,18 CAPS. As duas direções tiveram 9.000.000 quadros cada, com SDP e continuidade válidos, zero descartes e oito processos abaixo do teto de descritores. A oferta comprovada qualifica a margem de 120% para o degrau de 2.000 chamadas a 400 CAPS. [Prova do gerador](evidence/bridge-ryzen-partitioned.json)

Com quatro CPUs no SBC e SHM de 96 MiB, o degrau de 2.000 chamadas a 400 CAPS registrou 39 erros de alocação no OpenSIPS. Os UACs reportaram 1.961 cenários completos e 39 falhos. Houve zero descartes da captura, zero eventos de OOM do cgroup e zero sessões NG residuais. A falha do pool está comprovada nos logs. A qualidade RTP do patamar integral ficou sem prova porque a coorte SIP não completou. [Contadores e logs](evidence/bridge-ryzen-partitioned.json)

Com quatro CPUs no SBC e quatro pares SIPp, o Ryzen validou **1.800 chamadas por 60 s**, a 359,71 CAPS, com p99 INVITE → 200 OK de 136,641 ms. As quatro pernas tiveram 6.750.000 quadros cada e passaram na verificação de áudio, continuidade e SDP. Houve zero descartes e drenagem completa. [Prova do degrau de 1.800](evidence/bridge-ryzen-partitioned.json)

O refinamento validou **1.900 chamadas por 60 s** com quatro CPUs para o SBC e 96 MiB de SHM. A oferta medida foi de 379,84 CAPS, e o p99 INVITE → 200 OK foi de 33,945 ms. Cada perna RTP teve 7.125.000 quadros, com áudio, continuidade e portas SDP conferidos. Nenhum descarte foi registrado e a drenagem terminou completa. No mesmo perfil, o intervalo entre o último patamar válido e a primeira falha de SHM foi de 1.900 a 2.000, ou 5,26% sobre o último válido. [Evidência e intervalo](evidence/bridge-ryzen-partitioned.json)

A correlação offline de SIP e NG mediu o tempo interno de 1.600 INVITEs na rodada de duas CPUs. O p99 foi 450,565 ms entre o INVITE recebido e o emitido pelo SBC. Por trecho, os p99 foram 446,156 ms até o pedido NG, 13,347 ms até a resposta NG e 10,561 ms da resposta NG até o INVITE de saída. A correlação preservou os tempos da captura original e confirmou todos os diálogos. [Tempos internos e hashes](evidence/bridge-ryzen-routing-latency.json)

A repetição com **128 MiB de SHM validou 2.000 chamadas por 60 s**, a 399,48 CAPS e p99 INVITE → 200 OK de 79,856 ms. Com a mesma afinidade, configuração SIP, binários e captura em RAM da rodada de 96 MiB, a prova completou os 2.000 diálogos sem erros SHM. As quatro pernas tiveram 7.500.000 quadros cada, sem lacunas, duplicatas ou descartes. O áudio e o SDP passaram e a drenagem deixou zero sessões NG e sockets. [Contraste entre 96 e 128 MiB](evidence/bridge-ryzen-partitioned.json)

Na rodada de 1.400 chamadas com duas CPUs, a mídia passou no patamar e o p99 interno INVITE → INVITE foi 204,175 ms, acima da meta de 5 ms do plano mestre. O patamar permanece uma evidência exploratória de continuidade de mídia. [Latência interna e proveniência](evidence/bridge-ryzen-routing-latency.json)

A medição interna também cobriu as 1.900 chamadas na configuração de quatro CPUs, com p99 de 20,570 ms entre os INVITEs de entrada e saída. A mídia passou e o tempo de roteamento ficou acima da meta de 5 ms. [Timestamps e hashes da captura](evidence/bridge-ryzen-routing-latency.json)

O primeiro controle de 2.640 chamadas a 532 CAPS, com quatro CPUs no gerador, completou a sinalização a 529,36 CAPS e preservou 9.900.000 quadros em cada direção. A saída UAS teve intervalo de 325,715 ms dentro da janela e invalidou a qualificação. A captura registrou zero descartes. O controle foi repetido com seis CPUs reservadas ao gerador. [Prova da invalidação](evidence/bridge-ryzen-partitioned.json)

Com seis CPUs no gerador, a repetição de **2.640 chamadas por 60 s** passou a 531,79 CAPS. As duas direções comprovaram 9.900.000 quadros cada, continuidade, as portas SDP esperadas e zero descartes. O controle qualifica a oferta de 120% para 2.200 chamadas a 440 CAPS. [Prova do gerador em seis CPUs](evidence/bridge-ryzen-partitioned.json)

Na comparação pareada a 1.600 chamadas, o p99 interno INVITE → INVITE passou de 450,565 ms com duas CPUs do SBC para 45,079 ms com quatro. A continuidade RTP também passou com quatro CPUs. O tempo interno medido ficou acima da meta de 5 ms nos dois perfis. [Correlação de todos os INVITEs via NG](evidence/bridge-ryzen-routing-latency.json)

Com quatro CPUs para o SBC, 128 MiB de SHM e gerador qualificado em seis CPUs, a carga de **2.200 chamadas a 440 CAPS** ultrapassou o critério de sinalização. Os UACs reportaram 2.077 cenários concluídos e 123 falhos. O medidor interno correlacionou os 2.200 INVITEs e mostrou p99 de 8.633,646 ms entre entrada e saída. O p99 até o pedido NG foi de 8.585,541 ms, enquanto a resposta NG teve p99 de 55,143 ms. Houve zero descartes da captura, zero erros SHM e zero sessões NG ao final. O patamar RTP integral ficou sem validação porque o teste SIP reprovou. [Relatório, tempos internos e hashes](evidence/bridge-ryzen-partitioned.json)

Na rodada inicial de 2.200 chamadas, uma extração offline também usou a CPU 12, que fazia parte da afinidade do gerador. A carga de 2.100/420 iniciada enquanto a extração ainda rodava concluiu os 2.100 cenários SIPp. O validador rejeitou uma inversão de 14 µs entre diálogos independentes na perna UAS do par 5061, acima da tolerância de 10 µs. A mídia ficou sem validação. Essas duas rodadas ficam como diagnóstico da bancada.

A repetição exclusiva com quatro CPUs para o SBC, seis para o gerador e 128 MiB de SHM completou **2.200 chamadas por 60 s**, com 439,89 CAPS entre os pares e p99 INVITE → 200 OK de 109,067 ms. As quatro pernas tiveram 8.250.000 quadros cada, jitter máximo de 19,692 ms, zero descartes da captura e zero sessões NG finais. O RTPengine usou 3,356 núcleos equivalentes. O p99 de roteamento foi de 55,838 ms para o limite de 5 ms. A carga amplia o máximo exploratório de SIP e mídia nesse perfil. O primeiro limite acima de 2.200 segue em aberto. [Dados e hashes](evidence/bridge-ryzen-partitioned.json) · [CSV](evidence/bridge-ryzen-stress.csv) · [CPU e latência](evidence/bridge-ryzen-stress.svg) · [RSS e jitter](evidence/bridge-ryzen-memory-jitter.svg)

### Bridge local na Lightsail

O gerador direto completou 180 chamadas por 60 s a 35,98 CAPS observados, com 675.000 quadros por direção e zero descartes. No mesmo host, o Bridge PCMA Userspace com CPU 0 para o SBC e CPU 1 para SIPp e captura passou a 50 chamadas por 60 s. Foram 187.500 quadros por perna, jitter máximo de 16,310 ms e zero descartes ou sessões residuais. O p99 INVITE → 200 OK foi de 69,255 ms e o p99 interno de 26,806 ms excedeu a meta de 5 ms. A captura e os snapshots foram conferidos. Este patamar mede o caminho local, enquanto o enlace externo conserva as perdas observadas anteriormente. [Provas e hashes](evidence/bridge-lightsail-loopback.json)

Com as mesmas afinidades e o mesmo runtime, o degrau de **100 chamadas por 60 s** passou na Lightsail a 19,995 CAPS observados. Foram 375.000 quadros em cada uma das quatro pernas, jitter máximo de 14,936 ms e zero descartes ou sessões residuais. O p99 INVITE → 200 OK foi de 5,253 ms e o p99 interno de 3,549 ms ficou dentro da meta de 5 ms nessa medição. [Prova do degrau e comparação com 50](evidence/bridge-lightsail-loopback.json)

O degrau de **150 chamadas a 28,987 CAPS** também passou em SIP e mídia por 60 s na Lightsail. Foram 570.000 quadros por perna, jitter máximo de 14,127 ms, zero descartes e zero sessões residuais. O p99 interno de 14,355 ms excedeu a meta de 5 ms, com p99 de 13,406 ms no segmento entre oferta NG e resposta. [Provas por degrau](evidence/bridge-lightsail-loopback.json)

O refinamento a **125 chamadas e 24,999 CAPS** completou 60 s com 468.750 quadros por perna, jitter máximo de 14,209 ms, zero descartes e zero sessões residuais. O p99 SIP foi de 5,351 ms e o p99 interno de 4,490 ms cumpriu a meta. Os degraus de 125 e 150 são observações locais de 60 s sob taxas diferentes. [Provas e hashes](evidence/bridge-lightsail-loopback.json)

### Primeira janela Ryzen de 30 minutos

O Bridge PCMA Userspace completou **200 chamadas por 30 min**, a 40,033 CAPS observados, com 18.150.000 quadros por perna e zero sessões residuais. A captura integral de 16.699.957.248 bytes registrou 72.603.400 pacotes e zero descartes. O p99 INVITE → 200 OK foi de 31,333 ms. O p99 interno de 18,904 ms excedeu a meta de 5 ms, com p99 de 17,913 ms no segmento entre oferta e resposta NG. A janela comprova sinalização e qualidade de mídia nessa carga. [Prova integral e hashes](evidence/bridge-ryzen-200-1800.json)

Na Lightsail, **137 chamadas a 27,989 CAPS** completaram 60 s com 513.750 quadros por perna, jitter máximo de 12,272 ms, zero descartes e zero sessões residuais. O p99 interno de 14,164 ms excedeu a meta. No refinamento de 125/25 a 137/28, a diferença foi de 9,6% em concorrência. A amostra anterior de 50 chamadas também excedeu 5 ms e mostra que o resultado de uma janela curta depende da cauda de latência. [Provas e hashes](evidence/bridge-lightsail-loopback.json)

O controle direto Ryzen completou 2.880 chamadas por 60 s a 578,856 CAPS, com 10.800.000 quadros por direção e zero descartes. A medição confirmou a oferta mínima para o ensaio de 2.400 chamadas a 480 CAPS. [Controle e hashes](evidence/bridge-ryzen-partitioned.json)

### Pilotos SIP Only no Ryzen

O runtime usado no Bridge foi testado com um INVITE oferecendo SDP sem linhas de mídia e com um INVITE oferecendo áudio na porta zero. Nos dois casos, o OpenSIPS devolveu 503 ao UAC após o RTPengine responder `Error rewriting SDP` à oferta NG. O UAS ficou sem INVITE e não houve pacotes RTP. A consulta antes do encerramento encontrou uma sessão NG na primeira sonda e zero na segunda. O resultado caracteriza o comportamento desse runtime pelo caminho padrão. [PCAPs e fixtures por hash](evidence/sip-only-ryzen-probes.json)

Com a oferta qualificada, o Bridge no Ryzen completou **2.400 chamadas por 60 s** a 480,198 CAPS, com 9.000.000 quadros por perna, zero descartes e zero sessões residuais. O p99 SIP foi de 186,143 ms e o p99 interno de 96,996 ms excedeu a meta. [Dados e hashes](evidence/bridge-ryzen-partitioned.json) · [CSV](evidence/bridge-ryzen-stress.csv)

O controle direto de 3.120 chamadas passou a 627,162 CAPS e qualificou a oferta para 2.600/520 no Ryzen. Nesse degrau, 2.600 diálogos completaram, com 9.750.000 quadros em cada perna, zero descartes e zero sessões residuais. As entradas passaram e a saída PCMA para o UAC registrou intervalo de 278,099 ms, acima de 250 ms. O RTPengine usou 3,701 núcleos equivalentes e as quatro CPUs do SBC ficaram entre 92,71% e 93,03%. Não houve falhas de SHM ou OOM. O p99 interno foi de 294,262 ms. A primeira falha de continuidade na rampa de quatro CPUs e 128 MiB ficou entre 2.400 e 2.600 chamadas, faixa de 8,33%. [Provas e controle do gerador](evidence/bridge-ryzen-partitioned.json) · [CSV](evidence/bridge-ryzen-stress.csv) · [Gráfico do refinamento](evidence/bridge-ryzen-refinement.svg)

As duas calibrações Ryzen mantiveram 200 chamadas e variaram a rampa por 60 s. SIP e mídia passaram em ambos os casos. O p99 interno foi de 30,388 ms a 16 CAPS e 14,320 ms a 4 CAPS, acima da meta de 5 ms. O maior p99 segmentado foi entre a oferta NG e a resposta. [Dados e hashes](evidence/bridge-ryzen-200-ramp-refinement.json)

### Interoperabilidade TLS/SRTP na Lightsail

O runtime pareado do OpenSIPS e o RTPengine com SHA-256 coincidente com o candidato completaram uma chamada por perfil com TLS mútuo 1.3 nas duas pernas. Passaram SRTP nas duas pernas, SRTP no ingresso com RTP no egresso e RTP no ingresso com SRTP no egresso. Cada perna SRTP autenticou 200 quadros PCMA. As três chamadas terminaram com zero sessões NG e zero descartes da captura. Os cenários rejeitaram a ausência de certificado de cliente e uma CA de cliente não confiável. A tentativa inicial usou os módulos instalados e parou na validação da configuração SDES. As medições são funcionais. [Provas e hashes](evidence/secure-media-lightsail.json)

### Comparação de afinidade Ryzen a 2.600 chamadas

A primeira rodada com quatro CPUs repetiu a falha nas saídas RTP, com entradas válidas. Na rodada com oito CPUs, o p99 interno observado caiu de 411,639 para 87,403 ms. As entradas também excederam o limite de continuidade, com intervalos de até 625,436 ms, e a rodada ficou inválida para atribuição de capacidade do SBC. A terceira rodada, novamente com oito CPUs, foi interrompida pela validação do relógio SIP. A série ABBA ficou incompleta após três tentativas. As três confirmaram as máscaras dos processos e não perderam pacotes na captura. [Resultados e proveniência](evidence/bridge-ryzen-affinity-2600.json)

### Ryzen · Bridge PCMA com uma CPU para o SBC

| Chamadas | CAPS configurados | p99 interno | Intervalo máximo saída UAC/UAS | Continuidade RTP |
| ---: | ---: | ---: | --- | --- |
| 700 | 140 | 22,435 ms | 193,780 / 187,639 ms | PASS |
| 752 | 152 | 27,563 ms | 346,820 / 290,824 ms | FALHA |
| 800 | 160 | 28,930 ms | 515,310 / 492,165 ms | FALHA |

Cada rodada estabeleceu todos os diálogos, com quatro pares SIPp em seis CPUs separadas, 128 MiB de memória compartilhada no OpenSIPS, zero descartes de captura e zero sessões NG remanescentes. As quatro pernas registraram as contagens integrais. As entradas tiveram continuidade válida nas três rodadas. [Evidências](evidence/bridge-ryzen-cpu1.json)

A série ABBA a 2.000/400 executou quatro rodadas com quatro e oito CPUs para o SBC. Três tiveram RTP válido. Na segunda rodada com oito CPUs, uma perna de entrada apresentou 2.992 quadros na janela, abaixo do mínimo de 2.998. Os p99 internos em ordem de execução foram 22,191, 23,099, 24,650 e 26,201 ms. A falha de entrada impede calcular eficiência multicore para a série completa. [Evidências](evidence/bridge-ryzen-affinity-2000.json)

### Lightsail · Bridge Kernel local

Com uma vCPU para o SBC, as rodadas de 10, 25, 36, 64 e 80 chamadas passaram 60 s com SIP e mídia completos. Cada porta RTP de entrada negociada apareceu nos contadores da tabela de ensaio, com taxa mínima de 49,989 pacotes/s na série. A 36/8, o p99 interno cumpriu 5 ms e o de INVITE → 200 OK foi de 5,520 ms. Os snapshots antes e depois conferiram e as capturas foram arquivadas sem perdas. Aos 64 e 80, os p99 internos atingiram 14,272 e 14,249 ms. A primeira falha de SIP ou mídia permanece indeterminada. [Evidências](evidence/bridge-kernel-lightsail-local.json) · [CSV](evidence/bridge-kernel-lightsail-local.csv) · [Gráfico](evidence/bridge-kernel-lightsail-local.svg)

### Lightsail · pass-through PCMU

Uma chamada PCMU/PT0 em Bridge Userspace completou as duas pernas SIP. Cada perna RTP teve 200 quadros com payload idêntico à fonte do seu sentido. As duas saídas decodificadas passaram nas 20 janelas de tom, com 440 Hz e 880 Hz em sentidos opostos. A prova do RTPengine confirmou zero transcoders e zero sessões residuais. [Evidências](evidence/passthrough-pcmu-lightsail.json)

### Lightsail · pass-through G.729

Uma chamada em Bridge Userspace negociou PT18 e 20 ms por pacote nos dois diálogos. Cada perna RTP confirmou 200 pacotes com 20 bytes de payload e as duas saídas preservaram os hashes de suas fontes. Cada saída passou nas 20 janelas de tom. O RTPengine encerrou com zero transcoders e zero sessões. A geração do tom de 880 Hz reproduziu o SHA-256 da fixture Standard existente. [Evidências](evidence/passthrough-g729-lightsail.json)

### Lightsail · pass-through G.722

Uma chamada em Userspace negociou G.722/PT9 com clock RTP de 8 kHz e payload de 160 bytes por pacote. Cada perna confirmou 200 pacotes. Os hashes de payload conferiram com as duas fontes codificadas a 16 kHz. Ambas as saídas decodificadas passaram nas 20 janelas de tom. A drenagem confirmou zero sessões e zero transcoders. [Evidências](evidence/passthrough-g722-lightsail.json)

### Ryzen · calibração de 52 chamadas para sustentação

O piloto de Bridge Userspace com quatro CPUs reservadas registrou p99 interno de 2,057 ms a 52 chamadas e 4 CAPS. SIP e as quatro pernas RTP passaram a janela de 60 s. A carga foi selecionada para a primeira execução de 30 min nesse perfil. [Evidência](evidence/bridge-ryzen-52-4-pilot.json)

### Lightsail · pass-through Opus

O Bridge Userspace negociou Opus/PT96 com clock RTP de 48 kHz nas duas pernas SIP. As duas fontes geraram pacotes de 80 bytes por 20 ms. As quatro pernas confirmaram 200 pacotes com payload idêntico às fontes por sentido e as saídas passaram nas 20 janelas de áudio. A prova NG registrou uma sessão ativa e zero transcoders dentro da janela das quatro pernas, seguida de zero sessões após BYE. A primeira tentativa parou antes da carga porque o SIPp 3.7.3 devolve código 99 ao imprimir sua versão com suporte a PCAP. A repetição manteve as guardas e confirmou a mídia. [Evidência](evidence/passthrough-opus-lightsail.json)

### Janelas de 30 min a 50 e 52 chamadas

| Máquina e perfil | Chamadas | p99 interno | Quadros por perna | Estado da prova |
| --- | ---: | ---: | ---: | --- |
| Hostinger, RC.2 Optimized PCMA ↔ G.729 | 50 | 1,879 ms | 4.557.500 | SIP e RTP válidos, captura sem descartes e zero sessões NG. Primeira repetição. [Evidência](evidence/rc2-local-pcma-50-4-1800.json) |
| Ryzen Docker/WSL2, Bridge PCMA, quatro CPUs no SBC | 52 | 3,574 ms | 4.739.800 | SIP, RTP e drenagem NG válidos. Telemetria reprocessada, com I/O indisponível e sem o arquivo final de sockets do executor original. [Evidência](evidence/bridge-ryzen-52-4-1800.json) |

No Ryzen, uma linha do dispositivo 8:32 em `io.stat` apareceu sem contadores. O resumo abortou depois de validar SIP, RTP e p99 interno. O reprocessamento usou o mesmo conjunto de amostras e gerou CPU, memória e rede. O cgroup e o contêiner terminaram sem OOM. [Interface de I/O do cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html#io-interface-files)

### Lightsail · SIP sobre TCP

Uma chamada no runtime pareado passou em SIP sobre TCP e Bridge PCMA bidirecional. O PCAP confirmou INVITE, 200 OK, ACK e BYE nos dois diálogos. As pontas receberam quatro segundos de áudio e passaram nas 20 janelas de tom por direção, com zero descartes na captura e zero sessões NG após BYE. A primeira tentativa parou na reserva de disco. Dois PCAPs Kernel foram realocados para retenção privada após conferência dos hashes comprimidos e descomprimidos, liberando espaço para a repetição. [Prova TCP](evidence/sip-tcp-lightsail.json) · [Manifesto de retenção](evidence/bridge-kernel-lightsail-local.json)

### Lightsail · Bridge Kernel por cinco minutos

Depois da realocação com conferência dos PCAPs, 15 chamadas a 3 CAPS completaram a janela de 300 s. As quatro pernas registraram 236.250 quadros cada, com zero descartes e drenagem NG. Os contadores das 30 portas RTP negociadas avançaram à taxa mínima de 50 pacotes/s. O p99 interno foi de 11,633 ms em 15 diálogos e excedeu a meta. [Prova](evidence/bridge-kernel-lightsail-15-300.json)

### Lightsail · comparação local Kernel e Userspace a 36 chamadas

O ABBA Userspace → Kernel → Kernel → Userspace executou 36 chamadas a 8 CAPS por 60 s, com uma vCPU para o SBC e uma para SIPp e captura. As quatro rodadas confirmaram 135.000 quadros por perna, sem descartes e com zero sessões residuais. A vCPU do SBC usou, na ordem dos blocos, 6,80%, 3,19%, 3,44% e 6,77%. O p99 interno foi de 7,911, 7,375, 4,510 e 4,559 ms. Uma tentativa antes do terceiro bloco foi recusada pela guarda de disco e repetida após realocar capturas sem perdas. [Evidência](evidence/bridge-kernel-userspace-lightsail-local-abba.json)

### Lightsail · NAT e failover

O ensaio NAT IPv4 traduziu o RTP do cliente a partir da porta 21000 para a porta 41000 do roteador isolado. A captura verificou 200 pacotes em cada sentido na ponta, sem duplicatas, com 20 janelas de tom válidas em cada saída. O runtime registrou dois fluxos Userspace durante a chamada. [NAT](evidence/nat-lightsail-functional.json)

No failover local, o destino primário respondeu 503. O SBC abriu o destino alternativo, que respondeu 200. A captura confirmou 200 pacotes em cada sentido, áudio decodificado e zero pacotes de mídia direta entre as pontas. As duas sondas terminaram com zero sessões NG e snapshots do host iguais. [Failover](evidence/failover-lightsail-functional.json)

### Hostinger · perfis mistos A, B e C

Cada perfil ofereceu 100 chamadas em 10 s com os mesmos binários e CPUs. As contagens SIP e os fluxos RTP recebidos conferiram, com um tom decodificado por perna. A captura NG conciliou offer, answer e delete por classe, e o PostgreSQL reconciliou cinco marcos CDR por chamada.

| Perfil | Bridge / transcoding | CPU do cgroup do SBC | Pico de memória | p99 INVITE → 200 OK, Bridge / transcoding |
| --- | --- | ---: | ---: | --- |
| A | 80 / 20 | 1,922 s | 85,97 MB | 21,577 / 24,597 ms |
| B | 20 / 80 | 2,533 s | 84,47 MB | 19,032 / 24,245 ms |
| C | 50 / 50 | 2,040 s | 86,43 MB | 23,481 / 22,406 ms |

A carga é exploratória, com um bloco por perfil. A CPU inclui a captura NG no cgroup e a instrumentação desta série mede a latência SIP INVITE → 200 OK. [Provas](evidence/mixed-profiles-abc-hostinger.json) · [CSV](evidence/mixed-profiles-abc-hostinger.csv)

O diagnóstico local Userspace passou a medir o p99 interno automaticamente. O primeiro piloto confirmou SIP e RTP e exigiu extração do fluxo de controle do PCAP porque o analisador estava ausente do pacote remoto. A repetição com o pacote corrigido confirmou p99 de 3,559 ms a 15/3 por 60 s. [Prova](evidence/bridge-userspace-lightsail-15-auto-p99.json)

### Lightsail · oferta e CPS a concorrência fixa

| Concorrência | CAPS configurados | CAPS observados | CPS estabelecidos | Janela | p99 interno |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 36 | 16 | 16,000 | 16,029 | 60 s | 3,553 ms |
| 36 | 24 | 23,971 | 24,039 | 60 s | 3,663 ms |
| 36 | 36 | 35,873 | 36,038 | 60 s | 3,929 ms |
| 64 | 32 | 31,960 | 32,139 | 30 s | 14,168 ms |
| 64 | 64 | 63,820 | 64,164 | 30 s | 14,795 ms |

O Bridge PCMA Userspace passou em SIP, mídia e drenagem nas cinco rodadas, com uma vCPU para o SBC. As métricas de taxa descrevem a abertura da coorte de chamadas. Nas duas rodadas com 64 chamadas, o p99 de oferta NG até resposta foi de 13,677 ms a 32 CAPS e 14,278 ms a 64 CAPS. A vCPU do SBC registrou cerca de 12% de uso médio e menos de 0,04% de steal observado. A parcela NG indica onde a cauda aumentou nas capturas e os dados ainda não identificam sua causa física. [Provas](evidence/caps-lightsail-bridge-userspace.json)

### CANCEL, renegociação e IPv6

A Lightsail confirmou CANCEL no destino alternativo com resposta 200 para CANCEL e 487 para INVITE. Três casos de re-INVITE em modo legado recuperaram RTP bilateral após rejeição, hold e resume, com RTCP bilateral e zero sessões residuais. O modo deferred parou antes do tráfego porque o RTPengine pareado rejeitou a opção `--codec-direction-limits`. [CANCEL](evidence/sip-cancel-lightsail-functional.json) · [Re-INVITE](evidence/sip-reinvite-lightsail-functional.json)

No compilador do Core fixado, o perfil IPv4 foi emitido e os perfis com listener ou tronco IPv6 foram recusados na validação de endereços. [Pré-teste](evidence/sip-ipv6-config-preflight.json)

### SIP Only, Forced Transcoding e sentido único

As duas sondas SIP Only da Lightsail, sem linha de mídia no SDP e com porta de áudio zero, receberam 503 com ACK. Nenhuma chegou ao UAS ou produziu RTP/RTCP. O RTPengine retornou erro de reescrita SDP e registrou uma sessão após cada tentativa. A sonda de porta zero drenou em até 20 s. A sonda sem linha de mídia ainda tinha uma sessão no fim desse intervalo e a engine isolada foi encerrada. A primeira captura curta não chegou a persistir os pacotes. A repetição com gravação imediata confirmou os resultados e preservou os snapshots do host. [Ryzen](evidence/sip-only-ryzen-probes.json) · [Lightsail](evidence/sip-only-lightsail-pareado.json)

O compilador do candidato fixado aceitou Standard e Optimized e recusou tanto o valor de engine quanto a opção adicional para Forced Transcoding, antes de emitir configuração. O bloqueio vale para a configuração ensaiada. [Pré-teste](evidence/forced-transcoding-config-preflight.json)

Standard e Optimized completaram, cada uma, quatro chamadas de sentido único na Lightsail. PCMA e PCMU foram testados tanto no encoder quanto no decoder G.729. Cada chamada teve quatro segundos de mídia, 200 pacotes em cada trecho ativo, zero pacotes no sentido inativo, áudio verificado, a biblioteca pareada identificada em memória e zero sessões NG após o BYE. São sondas funcionais individuais. [Standard](evidence/rc2-direction-lightsail-standard.json) · [Optimized](evidence/rc2-direction-lightsail.json)

### Hostinger · três janelas RC.2 Optimized a 50 chamadas

PCMA ↔ G.729 completou SIP e áudio nas três janelas locais de 30 min, a 4 CAPS de abertura. Cada janela registrou 4.557.500 pacotes em cada uma das quatro pernas, zero descartes na captura e zero sessões NG no fim. Os p99 internos foram 1,879, 2,203 e 11,193 ms. A terceira janela excedeu a meta de 5 ms, com p99 de 7,663 ms na etapa de espera da resposta NG. O degrau fica fora da faixa sustentável verificada. [R1](evidence/rc2-local-pcma-50-4-1800.json) · [R2](evidence/rc2-local-pcma-50-4-1800-r2.json) · [R3](evidence/rc2-local-pcma-50-4-1800-r3.json)

Nas três janelas, a memória total do cgroup atingiu 1 GiB com a captura integral e a memória anônima amostrada ficou abaixo de 90 MB. Houve eventos de pressão no limite de memória, com zero OOM e zero swap observados. Os dados registram o custo do ensaio e não identificam a causa específica da cauda da terceira rodada. [R1](evidence/rc2-local-pcma-50-4-1800.json) · [R2](evidence/rc2-local-pcma-50-4-1800-r2.json) · [R3](evidence/rc2-local-pcma-50-4-1800-r3.json)

### Hostinger · mídia longa no perfil misto D

Dois blocos locais ofereceram 1 CAPS de Bridge PCMA e 1 CAPS de transcoding PCMA ↔ G.729 por dez segundos. Os dois atingiram 20 sessões e reconciliaram 100 marcos CDR por bloco. A duração SIP ACK → BYE ficou entre 31,604 e 31,607 s na sonda de 30 s de mídia e entre 61,604 e 61,611 s na sonda de 60 s. Cada perna e classe registrou 15.000 e 30.000 pacotes, respectivamente. O p99 SIP INVITE → 200 OK de Bridge / transcoding mediu 10,755 / 10,850 ms no primeiro bloco e 23,398 / 23,341 ms no segundo. O pico de 20 sessões cobre o piloto de mídia longa. A alta concorrência ainda depende de ensaio próprio.

Na primeira tentativa de 30 s, o PCAP omitiu os dois BYEs finais, suas transmissões nas pernas de saída e as respectivas respostas. O capturador registrou 120.220 pacotes recebidos pelo filtro, 120.212 persistidos e zero descartes do kernel. A captura imediata nas rodadas longas permitiu verificar todos os intervalos ACK → BYE. [Perfil D](evidence/mixed-profile-d-hostinger.json)

### Lightsail · Standard sem G.729

PCMA ↔ PCMU passou numa chamada Standard de quatro segundos. Foram 200 pacotes por perna, áudio nos dois sentidos, duas cadeias NG verificadas e zero sessões residuais. Na primeira chamada PCMA ↔ G.722, entraram 200 pacotes em cada perna e saíram 199 em cada direção, em sequência contínua. Na primeira chamada PCMA ↔ Opus, cada perna teve 200 pacotes. A saída PCMA registrou um primeiro passo de timestamp de 1.120 ticks, seguido dos 198 passos esperados de 160 ticks. Ambas as capturas registraram zero descartes. Na repetição, iniciar o RTP Opus da fonte em 48.000 ticks manteve o mesmo critério e confirmou 200 pacotes por perna, cadência íntegra, áudio bilateral e zero sessões NG. G.722 reproduziu 199 pacotes de saída nos dois sentidos. O gate de contagem permaneceu ativo e a causa da diferença ainda está em investigação. [Provas](evidence/standard-pairs-lightsail.json)

### Hostinger · oferta contínua do perfil misto C

Bridge PCMA e transcoding PCMA ↔ G.729 ofereceram 5,000 CAPS observados por classe durante 120 s. As 1.200 chamadas completaram SIP e RTP, com pico de 38 sessões observadas, 6.000 marcos CDR conciliados e zero sessões NG ao final. O p99 de INVITE → 200 OK foi de 5,487 ms em Bridge e 5,847 ms em transcoding. O EVI individual registrou 15 ocorrências de EAGAIN. A latência medida inclui o estabelecimento SIP da bancada. O ensaio comprova dois minutos de oferta a taxa fixa e ainda deixa pendente a fronteira de CAPS em sustentação. [Prova](evidence/mixed-caps-120-hostinger.json)

### Lightsail · Contact Center intercalado

Dois ensaios independentes de três blocos confirmaram, por ensaio, 12 tentativas e seis chamadas estabelecidas. Cada bloco manteve uma chamada direta e outra pelo destino alternativo, após 503 do primário. Com as duas chamadas ativas, o terceiro fluxo recebeu 486 e o quarto completou CANCEL com respostas 200 e 487. As chamadas aceitas passaram RTP bidirecional, RTCP e término por BYE. O teste acompanhou os conjuntos de sessões NG durante os encerramentos e confirmou zero sessões ao final. A repetição com o executor revisado preservou os três hashes do candidato, o PCAP com zero descartes, a consulta NG final e os snapshots do host. A taxa de estabelecimento do perfil E permanece pendente. [Prova](evidence/contact-center-lightsail.json)

O compilador fixado emitiu o perfil Optimized com encaminhamento ao conjunto NG 44. O mesmo perfil com `allow_standard_fallback` explícito, tanto falso como verdadeiro, foi recusado antes de emitir configuração. O resultado cobre a compilação do candidato e deixa a política de fallback operacional pendente. [Pré-teste](evidence/rc2-fallback-config-preflight.json)

### Ryzen · primeira janela Bridge Userspace a 40 chamadas

A primeira janela de 30 min manteve 40 chamadas PCMA a 4 CAPS configurados, em Docker/WSL2. Foram quatro CPUs do SBC, seis no gerador e capturador, quatro pares SIPp e 128 MiB de SHM. O p99 interno foi de 1,940 ms. As quatro pernas tiveram 3.640.000 quadros cada, com zero descartes da captura e zero sessões NG. O executor saiu com código zero, nenhum socket residual e nenhum OOM. A memória do cgroup atingiu 3,435 GB com 3,181 GB de arquivos e 252 MB de swap observados. A primeira janela cumpre os gates SIP, RTP e p99. Duas repetições equivalentes completam a avaliação do patamar. [Prova](evidence/bridge-ryzen-40-4-1800-r1.json)

### Lightsail · refinamento Bridge Kernel a 36 chamadas

A janela de cinco minutos a 36 chamadas e 8 CAPS estabeleceu a coorte completa, com 7,999 CAPS observados e 8,003 CPS de estabelecimento. Os quatro trechos da captura tiveram 567.000 quadros cada e zero descartes. A menor taxa nas 72 portas Kernel foi de 49,998 pacotes/s, verificada em 298 amostras. O p99 interno mediu 2,125 ms e a CPU 0 do SBC registrou 2,919% de execução média ao longo da janela. A prova local usou uma vCPU para o SBC e outra para SIPp e captura. [Prova](evidence/bridge-kernel-lightsail-36-300.json)

### Hostinger · primeira janela RC.2 a 40 chamadas

PCMA ↔ G.729 na Optimized completou a primeira janela local de 30 min, a 4 CAPS de abertura e com p99 interno de 2,248 ms. As quatro pernas RTP tiveram 3.640.000 pacotes cada. A prova confirmou áudio, drenagem NG, limpeza, zero descartes, zero OOM e zero swap. O cgroup registrou 5.358 eventos do limite de memória com a captura integral. Duas repetições no mesmo patamar permanecem pendentes. [Prova](evidence/rc2-local-pcma-40-4-1800-r1.json)

### Hostinger · coortes pass-through PCMU

Quatro coortes Bridge Userspace com quatro segundos de áudio passaram em SIP, integridade de payload e drenagem. Cada fluxo teve 200 pacotes PT0 com o mesmo hash da fonte de sua direção. Em cada coorte, a consulta NG com a mídia ativa conferiu a quantidade de sessões com zero transcoders. O p99 interno passou a 10 chamadas e 10 CAPS com 1,772 ms. A 18/18, mediu 20,196 ms. As duas rodadas de 25/25 registraram 16,115 e 20,070 ms. Esses valores são do estabelecimento inicial de coortes curtas e delimitam o que foi observado nesse arranjo. [Provas](evidence/pcmu-load-hostinger.json)

A segunda janela Ryzen de 40/4 por 30 min repetiu a prova SIP, RTP, drenagem e limpeza de sockets. O p99 interno foi de 2,046 ms, com os mesmos hashes de runtime e 72,27 MB de swap amostrados. A terceira janela está em execução. [Prova](evidence/bridge-ryzen-40-4-1800-r2.json)

A Hostinger completou o ABBA de publicação EVI a 10 CAPS por 120 s por bloco. Os 4.800 diálogos reconciliaram 24.000 marcos CDR e deixaram zero sessões de mídia. Os quatro blocos registraram zero EAGAIN. [Provas](evidence/observability-evi-native-hostinger-c120.json)

### Lightsail · primeira janela Kernel de 30 minutos

Bridge PCMA Kernel manteve 20 chamadas por 30 min a 4 CAPS de abertura, com 1.815.000 quadros em cada perna, sem descartes na captura, 40 portas verificadas no módulo e zero sessões NG finais. O p99 interno foi de 10,415 ms e excedeu a meta de 5 ms. O p99 de entrada até a oferta NG foi de 8,138 ms. A medição cumpriu os critérios de SIP e mídia e reprovou em latência interna. [Prova Kernel](evidence/bridge-kernel-lightsail-20-1800.json)

A captura de 1.669.990.357 bytes foi retida com tamanho e hash conferidos após descompressão. Uma captura histórica adicional de 92.032.270 bytes foi transferida da mesma forma. O espaço livre de 2.917.380 KiB permitiu iniciar a janela Userspace de 20/4, mantendo a guarda de 2.842.624 KiB. [Retenção](evidence/bridge-kernel-lightsail-20-1800-retention.json) · [Reserva para Userspace](evidence/bridge-userspace-lightsail-20-1800-prep-retention.json)

O painel de janelas de 30 minutos reúne nove resultados de p99 interno até o checkpoint `5f5634e`. Cada ponto remete ao JSON original e a rodada Ryzen com telemetria incompleta recebe marca própria. [Painel](evidence/long-window-p99.svg)

### Ryzen · três janelas Bridge Userspace a 40 chamadas

As três janelas de 30 min atenderam os gates de mídia, SIP e latência interna no mesmo runtime Docker/WSL2, com quatro CPUs lógicas do SBC. Os p99 foram 1,940, 2,046 e 1,995 ms. Cada janela confirmou 3.640.000 quadros por perna, zero descartes, zero OOM, zero sessões NG e nenhum socket residual.

A mediana de memória anônima por intervalo de cinco minutos variou de 226,92 a 227,74 MB entre as três janelas. O aumento do primeiro para o último intervalo ficou abaixo de 0,7 MB em cada janela. Houve swap de até 252,01, 72,27 e 66,13 MB, respectivamente. Essa é a sustentação observada no perfil local. A margem de 20% depende da execução a 32 chamadas, e a temperatura física, o gerador externo e a carga contínua de CAPS seguem sem comprovação nesse patamar. [R1](evidence/bridge-ryzen-40-4-1800-r1.json) · [R2](evidence/bridge-ryzen-40-4-1800-r2.json) · [R3](evidence/bridge-ryzen-40-4-1800-r3.json) · [Memória](evidence/bridge-ryzen-40-4-memory-series.json)

A segunda janela Hostinger Optimized 40/4 de 30 min repetiu a prova de SIP, áudio e drenagem, com p99 interno de 1,892 ms. A terceira está em execução com o mesmo runtime e a mesma carga. [Prova Hostinger](evidence/rc2-local-pcma-40-4-1800-r2.json)

O controle direto do gerador P5 do Ryzen passou a 1.440 chamadas por 60 s e 287,874 CAPS agregados, sem erros UDP. Os oito endpoints atingiram 367 descritores cada e a maior ocupação média das quatro CPUs do gerador foi de 46,79%. A série comparável de afinidades foi iniciada a 1.200/240, com as mesmas CPUs do gerador. [Controle do gerador](evidence/ryzen-p5-generator-1440.json)

### Lightsail · Kernel e Userspace a 20/4 por 30 minutos

Com uma vCPU no SBC e uma no gerador, as duas janelas PCMA de 20 chamadas mantiveram 1.815.000 quadros em cada perna, zero descartes e zero sessões finais. O p99 interno ficou em 10,415 ms no Kernel e 10,079 ms no Userspace. O p99 de entrada até a oferta NG ficou em 8,138 e 7,710 ms, respectivamente. A CPU executou em média 2,885% da vCPU do SBC no bloco Userspace. Ambas as janelas excederam a meta de p99. Um bloco por modo caracteriza apenas esses ensaios, e o histórico de créditos da Lightsail permanece indisponível. [Kernel](evidence/bridge-kernel-lightsail-20-1800.json) · [Userspace](evidence/bridge-userspace-lightsail-20-1800.json) · [Retenção Userspace](evidence/bridge-userspace-lightsail-20-1800-retention.json)

### Lightsail · Contact Center com cadência

Duas execuções de 10 s ofereceram 20 rajadas de quatro tentativas a intervalos de 500 ms. Cada execução completou 80 tentativas e 40 estabelecimentos, equivalentes a 8,000 tentativas/s e 4,000 CPS estabelecidos. O PCAP confirmou 40 respostas finais 200, 20 respostas 486 e 20 respostas 487 nas pernas de entrada. As chamadas aceitas incluíram 20 diretas e 20 por failover, com verificação de mídia e zero sessões residuais. As maiores durações de rajada foram 460,059 e 484,238 ms e os maiores atrasos de início foram 1,967 e 3,373 ms. A medição usa rajadas periódicas de quatro, e renegociação foi verificada em uma sonda própria. [Provas](evidence/contact-center-paced-lightsail.json)

### Ryzen · afinidades em carga fixa de 1.200 chamadas

As seis rodadas verificaram SIP, SDP e 4.500.000 quadros por perna durante 60 s de Bridge local, com 128 MiB de SHM, quatro pares SIPp nas mesmas CPUs e zero descartes, zero OOM e zero sessões NG residuais. Os seis p99 internos excederam 5 ms.

| Grupos SMT / threads do SBC | p99 interno | CPU do RTPengine em núcleos equivalentes | vCPU mais ocupada do gerador |
| --- | ---: | ---: | ---: |
| 4 / 4 | 16,311 ms | 2,164 | 49,78% |
| 4 / 8 | 27,331 ms | 4,620 | 65,22% |
| 8 / 8 | 15,697 ms | 4,502 | 59,39% |
| 8 / 16 | 20,290 ms | 11,040 | 81,35% |
| 12 / 12 | 18,201 ms | 7,419 | 75,49% |
| 12 / 24 | 33,433 ms | 18,097 | 90,25% |

O caso de 24 threads levou uma vCPU do gerador a 90,25% apesar da mídia válida. O controle direto anterior a 1.440/288 registrou até 46,79%. O ensaio descreve um bloco por afinidade na topologia WSL2 apresentada e evidencia mudança no custo e na latência com carga fixa. Faltam repetições comparáveis, controles de isolamento físico e rampas perto do limite de cada afinidade para medir eficiência e escala de capacidade. [Provas por perfil](evidence/ryzen-p5-scale-1200.json) · [CSV](evidence/ryzen-p5-scale-1200.csv)

### Hostinger · três janelas RC.2 Optimized a 40 chamadas

As três janelas locais de 30 min em PCMA ↔ G.729, a 4 CAPS configurados de abertura, cumpriram SIP, RTP, drenagem e p99 interno. Os valores de p99 foram 2,248, 1,892 e 1,419 ms. Cada janela registrou 3.640.000 quadros por perna, zero descartes da captura, zero OOM e zero swap. A mediana da memória anônima em blocos de cinco minutos ficou entre 82,48 e 86,27 MB. Seu aumento entre o primeiro e o último intervalo de cada janela foi inferior a 1 MB. Os contadores de limite do cgroup cresceram com a captura integral ativa e permaneceram sem eventos OOM.

A sustentação observada vale para o perfil local com duas vCPUs do SBC. A janela de margem de 20% a 32 excedeu o p99, e a redução de 30% a 28 passou. O enlace externo continua condicionado à qualificação de entrega RTP e as aberturas dessas coortes não medem CAPS contínuos. [R1](evidence/rc2-local-pcma-40-4-1800-r1.json) · [R2](evidence/rc2-local-pcma-40-4-1800-r2.json) · [R3](evidence/rc2-local-pcma-40-4-1800-r3.json) · [Memória](evidence/rc2-local-pcma-40-4-memory-series.json)

### Lightsail · primeira admissão e janela Userspace a 12 chamadas

A janela Userspace de 30 min a 12/4 manteve SIP, mídia e drenagem íntegros e teve p99 interno de 10,812 ms. A etapa de entrada até oferta NG mediu 10,256 ms no pior estabelecimento. O PCAP bruto foi preservado na retenção privada com hash conferido. [Prova 12/4](evidence/bridge-userspace-lightsail-12-1800.json) · [Retenção](evidence/bridge-userspace-lightsail-12-1800-retention.json)

A reanálise SIP/NG confirmou os percentis originais e a ordem de ingresso de cada INVITE. O primeiro foi o mais lento nos quatro ensaios. Entre as chamadas seguintes de cada uma das três janelas de 30 min, a maior latência interna variou de 1,019 a 1,197 ms. O primeiro INVITE de cada uma dessas janelas ficou entre 10,079 e 10,812 ms. O resultado localiza a diferença na abertura da coorte e a maior parcela medida antes da oferta NG, sem determinar uma causa física. [Ordem dos INVITEs e latências](evidence/lightsail-bridge-first-invite-p99.json)

Na Lightsail, as coortes PCMU de 10 e 25 chamadas completaram quatro segundos de mídia com 200 quadros por fluxo, payload íntegro e zero transcoders durante a chamada. Não houve sessões residuais. Os p99 internos foram 13,532 e 16,231 ms. [Provas PCMU](evidence/pcmu-load-lightsail.json)

### Ryzen · margem local de 20%

A janela de 30 min a 32 chamadas e 4 CAPS de abertura completou com p99 interno de 1,966 ms, 2.908.800 quadros por perna, zero descartes, zero OOM e zero sessões residuais. O mesmo runtime, afinidade e captura integral das três janelas a 40 foram preservados. Foram observados 31,81 MB de swap no guest. A faixa local com margem fica comprovada a 32 chamadas no perfil Docker/WSL2. A aplicação comercial exige qualificação da rede e do gerador externo, além da confirmação térmica. [Prova da margem](evidence/bridge-ryzen-32-4-1800-margin.json)

Na Lightsail, as coortes pass-through PCMU a 50, 75, 100, 125 e 150 chamadas passaram SIP, áudio e drenagem. Cada fluxo de quatro segundos conservou 200 pacotes PT0 com payload íntegro e zero transcoders ativos. Os p99 internos ficaram entre 16,118 e 20,777 ms nesses cinco degraus. O degrau de 150 foi o maior executado nessa série. [Provas](evidence/pcmu-load-lightsail-stress.json)

### Lightsail · controle de aquecimento

O ABBA local Userspace a 12 chamadas e 4 CAPS manteve janelas de 60 s, os mesmos instrumentos de captura e a mesma afinidade. Nas rodadas aquecidas, uma chamada PCMA anterior passou a prova de SIP e áudio e drenou a sessão NG antes da coorte. O p99 na ordem aquecido, frio, frio e aquecido foi de 46,407, 4,378, 9,891 e 19,491 ms. Cada coorte validou mídia e limpeza. O primeiro INVITE continuou como o mais lento nas quatro rodadas. Os dois blocos aquecidos ficaram acima da meta de 5 ms. A medição vale para uma chamada prévia e as condições do guest observadas. [Provas por INVITE](evidence/lightsail-bridge-warm-control.json)

### Hostinger · margem e limite do cenário misto

A janela de margem de 20% em RC.2 Optimized a 32 chamadas simultâneas, 4 CAPS de abertura e 30 min terminou com 2.908.800 quadros por perna, zero descarte de captura, zero OOM e zero sessões residuais. O p99 interno de 6,286 ms excedeu a meta e o degrau reprovou. A janela posterior verificou margem de 30% a 28 chamadas no mesmo perfil. [Prova 32/4](evidence/rc2-local-pcma-32-4-1800-margin.json)

O mix em partes iguais de Bridge PCMA e PCMA ↔ G.729 passou os degraus de 20, 40 e 60 CAPS, com 1.200, 2.400 e 1.800 chamadas completas, respectivamente. Os máximos amostrados de sessões NG foram 74, 146 e 218. Houve 0, 547 e 285 relatos de EAGAIN, com reconciliação final dos registros nos três degraus. A 80 CAPS, ambas as rodadas completaram 2.400 chamadas e gravaram 12.000 registros no journal. O PostgreSQL projetou 11.963 e 11.936 registros no prazo. A incapacidade de reconciliar 37 e 64 registros, respectivamente, invalida o degrau para o perfil completo. As capturas do gerador e NG registraram zero descartes. O prazo da projeção interrompeu a validação final do perfil. [Provas do mix](evidence/mixed-caps-stress-hostinger.json)

### Lightsail · rampa Kernel e captura integral

O Bridge PCMA Kernel local cumpriu as verificações de SIP, RTP, NG e p99 interno em janelas de 60 s a 100/20 e 125/25, com p99 de 4,653 e 4,370 ms. A primeira tentativa a 125/25 teve 8.612 descartes na captura. As duas tentativas originais a 150/30 tiveram 21.909 e 21.955 descartes. O caminho FIFO com oito blocos de 8 MiB e escrita sincronizada validou a mídia a 150/30 por 60 s, incluindo 562.500 pacotes por perna, 300 portas Kernel e 518.926.560 bytes capturados e verificados. O cgroup registrou 40 eventos de limite, zero OOM e zero descarte da captura. O p99 de 13,664 ms reprovou o degrau. [Rampa e perdas](evidence/bridge-kernel-lightsail-capacity-growth.json) · [Retenção FIFO](evidence/bridge-kernel-lightsail-150-sink-retention.json)

O 63º INVITE concentrou o maior tempo de roteamento nos degraus Kernel de 64, 80, 100 e 125 e nos controles Userspace de 100 e 125. As maiores latências individuais ocorreram entre a oferta NG e sua resposta. Com 100 ou mais amostras, o p99 por posto mais próximo pode excluir a maior latência. [Kernel 64/80](evidence/lightsail-bridge-kernel-ingress-order-64-80.json) · [Kernel 100/125](evidence/bridge-kernel-lightsail-capacity-growth.json) · [Userspace 100/125](evidence/lightsail-bridge-userspace-ingress-order-100-125.json)

### Lightsail · diagnóstico dos descritores do RTPengine

Nos controles Userspace a 16 CAPS, o p99 interno passou a 62 chamadas com 4,779 ms. A 63 chamadas o p99 mediu 14,815 ms, com a maior observação no 63º INVITE. Ambas as coortes preservaram todos os fluxos RTP e drenaram as sessões. No diagnóstico separado a 64 chamadas, o rastreio de socket, bind e epoll_ctl do processo RTPengine isolado capturou as três alocações seguintes dentro do intervalo NG de cada INVITE.

| INVITE por ordem de ingresso | Descritor do socket | Duração de socket() | Oferta até resposta NG |
| --- | ---: | ---: | ---: |
| 15 | 64 | 12,857 ms | 15,088 ms |
| 31 | 128 | 16,156 ms | 18,864 ms |
| 63 | 256 | 20,004 ms | 23,133 ms |

O FDSize passou de 64 na partida a 512 antes do encerramento. O tempo de socket explica a maior parcela das três esperas NG no ensaio rastreado. As durações incluem efeitos de instrumentação e escalonamento do guest. O mecanismo interno do kernel não foi isolado. [Prova por INVITE](evidence/lightsail-ng-ordinal-threshold.json) · [Gráfico](evidence/lightsail-ng-ordinal.svg) · [Retenção](evidence/lightsail-ng-ordinal-retention.json)

A segunda rodada Kernel a 150/30 com FIFO confirmou SIP, mídia e drenagem, incluindo 562.500 pacotes por perna e 300 portas Kernel. O cgroup registrou 24 eventos de limite e zero OOM. A captura integral teve 518.925.937 bytes e zero descartes. O p99 de 13,310 ms voltou a exceder a meta. O degrau intermediário de 137/27 por 60 s também preservou mídia com FIFO e excedeu o p99 com 14,857 ms. [Provas da captura FIFO](evidence/bridge-kernel-lightsail-150-capture-sink.json) · [Retenção 150 R2](evidence/bridge-kernel-lightsail-150-sink-r2-retention.json) · [Retenção 137](evidence/bridge-kernel-lightsail-137-sink-retention.json)

### Ryzen · pass-through PCMU

Cinco coortes em Docker/WSL2 de 10, 25, 50, 100 e 150 chamadas passaram SIP, RTP e drenagem. Todos os fluxos tiveram 200 pacotes PT0 com o payload idêntico à fonte de cada direção e zero transcoders ativos. No maior degrau houve 149,653 CAPS de abertura e 149,641 CPS estabelecidos. O p99 interno foi de 1,318 ms a 10 chamadas e superou 5 ms nos degraus de 25 a 150, com 34,957 ms no último. Cada coorte manteve quatro segundos de mídia. As engines usaram as CPUs 16 e 18. SIPp e captura usaram 20 e 22. A tentativa inicial foi interrompida antes do tráfego pela ausência dos templates no pacote de ensaio, posteriormente incluídos sem alteração nas engines. [Provas Ryzen](evidence/pcmu-load-ryzen.json) · [Gráfico das bancadas](evidence/pcmu-load-compare.svg) · [CSV](evidence/pcmu-load-compare.csv)

Na Lightsail Kernel, o degrau de 131/26 preservou RTP e registrou p99 de 14,528 ms. Com FIFO, as repetições a 125/25 e 100/20 mantiveram RTP íntegro com p99 de 5,266 e 5,270 ms. Ambos tinham passado em uma rodada anterior de gravação direta. As repetições registram variação perto da meta, e 125 segue como o maior degrau pontual válido no ensaio de 60 s. [Provas FIFO](evidence/bridge-kernel-lightsail-150-capture-sink.json) · [Retenção 131](evidence/bridge-kernel-lightsail-131-sink-retention.json) · [Retenção 125](evidence/bridge-kernel-lightsail-125-sink-retention.json) · [Retenção 100](evidence/bridge-kernel-lightsail-100-sink-retention.json)

As quatro observações de 100/20 na Lightsail Kernel mantiveram mídia e drenagem. O FIFO registrou 16 e 5 eventos do limite de memória do cgroup, e a gravação direta registrou 1.064 e 1.067. A nova gravação direta registrou 6,641 ms de p99 interno, o maior das quatro observações. [Controles de captura](evidence/bridge-kernel-lightsail-100-recorder-controls.json)

### Hostinger · margem local confirmada a 28 chamadas

A janela de 30 min a 28 chamadas simultâneas, com 4 CAPS de abertura e RC.2 Optimized PCMA ↔ G.729, registrou p99 interno de 1,806 ms. As quatro pernas ficaram com 2.543.800 quadros cada. A prova confirmou SIP, áudio, captura integral, zero descartes, zero OOM, zero swap, drenagem NG e teardown. O degrau corresponde à redução de 30% sobre as 40 chamadas sustentadas em três janelas. A faixa local comprovada com margem é 28 chamadas. A qualificação de produção depende do enlace e do gerador externo e da execução com a observabilidade completa. [Prova da margem](evidence/rc2-local-pcma-28-4-1800-margin.json)

Os pares INVITE/200 do PCAP dos três blocos válidos confirmaram 20,017/20,017, 40,016/40,017 e 60,032/60,037 em CAPS ofertados e CPS estabelecidos, respectivamente. O mesmo Call-ID e CSeq foram conferidos em ambos os sentidos da perna de entrada antes do cálculo. [Taxas e hashes dos PCAPs](evidence/mixed-caps-cps-hostinger.json)

A Hostinger também validou PCMU até 150 chamadas em coortes de quatro segundos. O maior degrau registrou 149,609 CAPS de abertura, 149,702 CPS de estabelecimento e 24,071 ms de p99 interno. Os degraus de 25, 50, 100 e 150 excederam a meta de 5 ms. A 10 chamadas, o p99 foi de 1,772 ms. Nenhum transcoder esteve ativo nas amostras de mídia. [Provas Hostinger](evidence/pcmu-load-hostinger.json) · [Gráfico das três bancadas](evidence/pcmu-load-compare.svg)

### Hostinger · fronteira do mix refinada entre 74 e 76 CAPS

Os degraus de 70 e 74 CAPS passaram SIP, mídia, drenagem NG e reconciliação. A 74, foram 74,026 CAPS observados, 74,033 CPS estabelecidos, 2.220 chamadas, 270 sessões NG no pico amostrado, 1.182 relatos de EAGAIN e 11.100 marcos CDR reconciliados. A 76, SIPp concluiu 2.280 chamadas e o journal conservou os 11.400 marcos. O PostgreSQL projetou 11.366 no prazo, e as capturas do gerador e do NG registraram zero descartes. A fronteira do cenário misto com publicação individual fica entre 74 e 76 CAPS nas janelas de 30 s. A reanálise posterior mediu p99 interno de 6,137 ms a 74 CAPS, acima da meta. [Correlação SIP e NG](evidence/mixed-route-latency-hostinger.json) [Prova das rodadas](evidence/mixed-caps-stress-hostinger.json) · [CAPS e CPS no PCAP](evidence/mixed-caps-cps-hostinger.json)

### Lightsail · Discovery com gzip

O Bridge PCMA Kernel a 100/20 por 60 s e 125/25 por 300 s validou todos os fluxos, a sinalização, as portas do módulo e a drenagem. A rodada de cinco minutos preservou 1.968.750 quadros em cada uma das quatro pernas, zero descartes e zero OOM. A captura de 1.812.440.229 bytes ocupou 168.908.652 bytes no teto físico de 640 MiB, com tamanho e SHA-256 do original conferidos após descompactação. O p99 interno foi de 5,489 ms a 100/20 e 6,757 ms a 125/25. Ambos excederam a meta de 5 ms.

A reanálise local do mesmo PCAP real de 100 chamadas produziu métricas idênticas entre a forma original e gzip. O controle de teto de 32 MiB encerrou com falha do gravador, captura inválida e prova independente de drenagem NG e teardown. As três provas usaram a fila e o namespace descartável da Lightsail. [Provas e hashes](evidence/discovery-gzip-lightsail.json)

A primeira janela Kernel de 30 min a 36 chamadas e 8 CAPS concluiu com p99 interno de 1,291 ms. Cada perna preservou 3.267.000 quadros e zero descartes. O PCAP de 3.005.982.675 bytes ocupou 277.551.982 bytes compactados. A primeira tentativa de repetir foi barrada no pré-teste por 12.880 KiB de disco abaixo do mínimo. A retenção conferida da captura truncada de teste liberou a reserva para a repetição com o mesmo teto de 640 MiB. [Prova e pré-teste](evidence/discovery-gzip-lightsail.json)

### Hostinger · p99 interno do perfil misto e da operação completa

A análise relacionou cada INVITE de entrada ao INVITE de saída pelos SDPs da troca NG. Foram conferidos os hashes das duas capturas, o destino por classe, a cronologia dos quatro eventos e a cobertura integral. O cálculo mede a travessia desde o INVITE recebido até o INVITE encaminhado, incluindo a oferta NG. O p99 INVITE → 200 OK continua registrado como métrica de estabelecimento.

| Configuração | CAPS e janela | Chamadas e marcos CDR | p99 de roteamento |
| --- | --- | ---: | ---: |
| Perfil F completo | 10 por 30 s | 300 / 1.500 | 2,571 ms |
| Perfil F completo | 34 por 20 s | 680 / 3.400 | 7,187 ms |
| Perfil F completo | 60 por 20 s | 1.200 / 6.000 | 25,116 ms |
| Mix com publicação individual | 74 por 30 s | 2.220 / 11.100 | 6,137 ms |

No degrau de 60 CAPS, o pico medido pelo NG foi de 222 sessões e a captura operacional comparou 480.000 pacotes RTP com a captura de qualificação. O SIP Ladder armazenou 6.000 mensagens e o Health registrou duas observações em mídia ativa. O segundo ensaio de 60 CAPS usou o mesmo produto com o leitor da CLI corrigido. A primeira tentativa encerrou por tratar como erro o teto de 64 itens da listagem. A repetição preservou a indicação de teto e confirmou zero sessões após a drenagem mediante NG e CLI. [34 CAPS](evidence/observability-full-profile-34-caps-hostinger.json) · [60 CAPS](evidence/observability-full-profile-60-caps-hostinger.json) · [Latências](evidence/mixed-route-latency-hostinger.json)

A tentativa Kernel de repetição a 36/8 por 30 min registrou 16,760 ms de p99 interno. O sumário original sofreu OOM após a captura, com 82.669.801 bytes de amostras brutas e um limite de cgroup de 123.158.528 bytes. O leitor projetado conseguiu analisar as mesmas 1.791 amostras no Linux sob limite de espaço virtual equivalente. A análise posterior conferiu os SDPs, as 72 portas Kernel e os 3.267.000 quadros por perna. O incidente mantém a rodada inválida para sustentação. [Captura e hashes](evidence/discovery-gzip-lightsail.json)

O refinamento curto do Perfil F a 22 e 28 CAPS registrou p99 interno de 3,190 e 13,960 ms. Os dois degraus preservaram SIP, RTP, CDR, saúde, API e Console. A série inclui p99 de 7,187 ms a 34 e de 25,116 ms a 60. A variabilidade entre degraus impede supor uma curva monotônica. [Dados](evidence/mixed-route-latency-hostinger.csv) · [Gráfico](evidence/mixed-route-latency-hostinger.svg)

O Ryzen com Docker/WSL2 estabeleceu o túnel privado para a Hostinger e completou a sinalização a 10/2 e 25/5 por 60 s. A 10/2, o Ryzen deixou de receber 25 e 10 quadros presentes nas duas saídas capturadas da Hostinger. A 25/5, houve ainda 18 e 23 quadros ausentes na entrada da Hostinger, e 106 e 80 ausentes entre a saída da Hostinger e a recepção no Ryzen. As duas capturas ficaram sem descartes e o NG drenou. Essa rota permanece inapta para atribuir capacidade ao SBC. [Provas](evidence/ryzen-hostinger-routed-pcma.json)

A repetição do Perfil F de 22 CAPS por 60 s completou 1.320 chamadas e 6.600 marcos CDR. O p99 interno foi de 3,791 ms. O NG atingiu 80 sessões no pico e drenou a zero. A captura operacional preservou 528.000 pacotes RTP e ocupou 110.058.669 bytes. A rodada também registrou seis observações Health sob mídia ativa e zero relatos de contrapressão EVI. [Prova de 60 s](evidence/observability-full-profile-22-caps-60s-hostinger.json) · [Latência por classe](evidence/mixed-route-latency-hostinger.json)

### Hostinger · Bridge PCMA a 400 chamadas com uma e duas vCPUs

O gerador isolado verificou 480/96 por 60 s nas vCPUs 2–3, com margem de 20% sobre a oferta testada no SBC. A comparação manteve os mesmos binários e executou 400/80 por 60 s nas quatro rodadas de 1–2–2–1 vCPUs. Todos os diálogos completaram, as quatro pernas tiveram 1.500.000 quadros cada, e a drenagem e os snapshots passaram.

| vCPUs para o SBC | p99 internos | CPU média do cgroup da rodada |
| --- | --- | ---: |
| 1 | 5,895 e 3,245 ms | 0,725 núcleo |
| 2 | 3,358 e 2,598 ms | 0,873 núcleo |

O cgroup inclui o gerador, a captura e os coletores. O p99 ficou dentro da meta nas duas rodadas com 2 vCPUs. O máximo e a eficiência de escalabilidade permanecem em aberto. As duas outras vCPUs do host permaneceram reservadas para o gerador e a captura. [Resultados, afinidades e hashes](evidence/hostinger-p5-pcma-400-abba.json)

O Perfil F da Hostinger completou 6.600 chamadas a 22 CAPS por cinco minutos. O p99 interno foi de 2,178 ms. SIP, mídia, as 33.000 projeções CDR e as 33.000 mensagens do SIP Ladder conferiram. O Health registrou 30 amostras com mídia ativa, o NG drenou e a captura operacional de 550.427.847 bytes preservou 2.640.000 pacotes RTP. O teto operacional configurado foi de 768 MiB. [Prova do bloco](evidence/observability-full-profile-22-caps-300s-hostinger.json) · [Gráfico e latências](evidence/mixed-route-latency-hostinger.svg)

Após corrigir o sumarizador, a Lightsail repetiu Kernel 36/8 por 30 min e completou todas as provas de mídia, sem OOM. Cada perna manteve 3.267.000 quadros, a captura gzip ficou em 280.357.469 bytes e o p99 interno foi de 9,575 ms. A primeira execução da mesma carga havia medido 1,291 ms. A diferença entre janelas impede classificar 36 chamadas como sustentadas dentro da meta. [Evidência comparável e retenção](evidence/discovery-gzip-lightsail.json)

A Hostinger passou 24 CAPS por cinco minutos no Perfil F completo. A rodada estabeleceu 7.200 chamadas, reconciliou 36.000 marcos CDR, registrou 30 amostras Health e mediu p99 interno de 2,546 ms. A captura operacional armazenou 600.473.119 bytes e conferiu com a captura de qualificação. [Perfil F a 24 CAPS](evidence/observability-full-profile-24-caps-300s-hostinger.json)

A reanálise do mix individual mediu p99 agregados de 4,642 ms a 20 CAPS, 10,640 ms a 40, 3,591 ms a 60, 4,829 ms a 70 e 6,137 ms a 74. Os blocos de 20 e 40 duraram 60 s, e os de 60 a 74 duraram 30 s. A 60, o p99 passou em ambas as classes. A 70, o p99 da classe PCMA ↔ G.729 chegou a 5,636 ms. A rodada de 70 observou 70,033 CAPS e 70,041 CPS. [Latência](evidence/mixed-route-latency-hostinger.json) · [CAPS e CPS](evidence/mixed-caps-cps-hostinger.json) · [Gráfico](evidence/mixed-route-latency-hostinger.svg)

A Hostinger passou 26 CAPS por cinco minutos com o Perfil F completo. Os 7.800 diálogos reconciliaram 39.000 marcos CDR e 39.000 mensagens do SIP Ladder. A captura SIP e mídia ocupou 650.516.236 bytes e o Health confirmou 30 observações sob mídia ativa. O p99 interno de 2,582 ms cumpriu a meta. [Rodada](evidence/observability-full-profile-26-caps-300s-hostinger.json)

No Perfil F a 60 CAPS, a espera entre o INVITE de entrada e a oferta NG foi o maior dos três intervalos em 10 das 12 chamadas do 1% mais lento. No mix individual a 74 CAPS, a espera pela resposta NG foi o maior intervalo em 14 das 23 chamadas mais lentas. As etapas identificam onde o tempo se acumulou em cada perfil. A função responsável dentro de cada etapa requer rastreio próprio. [Decomposição e hashes](evidence/mixed-route-stages-hostinger.json)

### Ryzen · primeira janela de 30 minutos a 48 chamadas

A configuração local Docker/WSL2 de quatro CPUs para o SBC, quatro pares SIPp e SHM de 128 MiB sustentou 48 chamadas a 4 CAPS de abertura por 30 min. O p99 interno foi de 1,445 ms. Cada perna preservou 4.372.800 quadros e a drenagem terminou com zero sessões NG e sockets residuais. O cgroup mediu 153 MB de swap no fim e crescimento de 6,68 MB de memória anônima. O crescimento de memória de arquivos acompanhou o PCAP em tmpfs. Houve zero OOM.

O Windows retornou CRC na releitura da cópia de PCAP feita no volume D:. A captura original de 4.023.444.924 bytes ficou retida no contêiner encerrado e foi conferida por SHA-256 em fluxo. Restam duas repetições válidas para revisar o patamar sustentado local. [Prova e hashes](evidence/bridge-ryzen-48-4-1800.json)

O refinamento repetiu 28 CAPS na Hostinger por cinco minutos no Perfil F. Foram 8.400 chamadas, 42.000 marcos CDR e 30 observações Health sob mídia ativa. O p99 interno foi de 3,279 ms no total, 3,475 ms no Bridge e 2,946 ms no transcoding. A captura operacional de 700.560.040 bytes conferiu com a captura de qualificação. A janela anterior de 20 s na mesma carga havia registrado p99 de 13,960 ms. [28 CAPS por cinco minutos](evidence/observability-full-profile-28-caps-300s-hostinger.json) · [Comparação das janelas](evidence/mixed-route-latency-hostinger.json)

A Lightsail Kernel completou a janela de 30 min a 28/4 com SIP, mídia e contadores Kernel íntegros. O p99 interno foi de 12,983 ms. A captura de 2.340.562.479 bytes foi retida com 206.676.475 bytes em gzip e SHA-256 conferido. O trecho anterior à oferta NG teve p99 de 8,435 ms neste ensaio. [Prova](evidence/discovery-gzip-lightsail.json)

Na primeira janela do Perfil F a 30 CAPS por cinco minutos, o teto de 2 GiB encerrou o tshark na comparação das capturas depois de terminar o SIPp. A reanálise verificou os 3.699.000 pacotes e seus hashes sob o mesmo teto. O verificador passou a reduzir as contagens do índice de referência a cada ocorrência conciliada. A janela original ficou sem a prova final de todas as projeções e não qualifica capacidade. [Prova](evidence/observability-full-profile-30-caps-300s-oom-reanalysis.json)

O Perfil F completo atingiu 30 CAPS por cinco minutos na Hostinger. A repetição confirmou 9.000 chamadas, 45.000 marcos CDR, 30 amostras Health e drenagem sem sessões NG residuais. O p99 interno foi de 3,849 ms no agregado, 3,761 ms em Bridge e 3,975 ms em transcoding. A maior latência individual foi de 131,125 ms. Em 56 dos 90 diálogos do 1% mais lento, o intervalo anterior à oferta NG foi o mais longo dos três. A primeira janela ficou inválida após OOM do verificador. [Prova](evidence/observability-full-profile-30-caps-300s-hostinger.json) · [Latências](evidence/mixed-route-latency-hostinger.json)

A repetição Ryzen Bridge a 48/4 por 30 min manteve as quatro pernas íntegras e p99 interno de 1,278 ms. A memória anônima do cgroup aumentou 17.776.640 bytes e o swap chegou a 170.283.008 bytes. A memória de arquivos acompanhou a captura em tmpfs. Houve zero OOM. A segunda janela usou o mesmo bundle, imagem, afinidade e fixtures da primeira. [R2](evidence/bridge-ryzen-48-4-1800-r2.json)

O refinamento de 400 chamadas a 80 CAPS de abertura na Hostinger teve SIP íntegro, 6.300.000 quadros por perna, zero descartes e zero sessões NG. A taxa observada foi de 79,983 CAPS e 80,009 CPS de estabelecimento. O p99 interno chegou a 10,860 ms. A captura integral ocupou 5.799.830.520 bytes. O cgroup de 1 GiB atingiu o teto durante a rodada, com amostras de memória de arquivos de até 944.672.768 bytes e zero OOM. A medição inclui o gerador e a captura. [Prova](evidence/bridge-hostinger-400-80-300.json)

As duas janelas Hostinger Bridge de 400 chamadas preservaram mídia e drenagem a 80 e 40 CAPS de abertura. A 40, foram 400 diálogos, 6.400.000 quadros por perna, 39,997 CAPS e 39,989 CPS observados. O p99 interno foi de 5,897 ms, com seis diálogos acima da meta. Em cinco deles, o maior intervalo foi a espera pela resposta NG. A 80 CAPS, houve cinco diálogos acima da meta, dos quais três tiveram a espera NG como maior intervalo. [Prova](evidence/bridge-hostinger-400-40-300.json) · [Cauda SIP/NG](evidence/bridge-hostinger-opening-rate-tail.json)

A redução para 2 CAPS de abertura no Bridge PCMA Kernel da Lightsail manteve as 28 chamadas estabelecidas. A captura preservou 2.553.600 quadros por perna e registrou pausas de até 583,790 ms já na entrada do UAS ao SBC, com as mesmas pausas nas saídas correspondentes e zero lacunas de sequência. A continuidade temporal foi reprovada. O primeiro INVITE foi o único acima de 5 ms nas janelas de 2 e 4 CAPS. Antes da oferta NG, ele levou 21,026 ms a 2 CAPS e 8,435 ms a 4 CAPS. [Capturas verificadas](evidence/discovery-gzip-lightsail.json) · [Cauda SIP/NG](evidence/bridge-lightsail-opening-rate-tail.json)

O controle ABBA na Lightsail manteve a mesma topologia Kernel a 28/4 por 60 s. A chamada prévia percorreu o SBC com mídia e drenagem verificadas. Seu p99 foi de 11,927 e 9,928 ms nos dois blocos aquecidos. As quatro coortes medidas tiveram p99 de 4,511, 54,568, 51,184 e 4,867 ms na ordem frio, aquecido, aquecido e frio. SIP, mídia e tabela Kernel passaram nos quatro blocos. A chamada prévia não resolveu a cauda de latência. [Prova ABBA](evidence/lightsail-kernel-warm-abba-28-4-60.json)

O Perfil F local da Hostinger confirmou 32 CAPS por cinco minutos com 9.600 chamadas e 48.000 marcos CDR. Houve 30 amostras Health durante mídia ativa, zero sessões NG após a drenagem e 800.648.501 bytes na captura operacional conferida. Os p99 internos foram 4,503 ms no agregado, 4,639 ms em Bridge e 4,486 ms em transcoding. Em 64 dos 96 diálogos do 1% mais lento, o maior intervalo foi anterior à oferta NG. [Prova](evidence/observability-full-profile-32-caps-300s-hostinger.json) · [Latências](evidence/mixed-route-latency-hostinger.json)

A terceira janela do Ryzen Bridge a 48/4 por 30 min teve p99 interno de 1,781 ms e 4.372.800 quadros por perna. A série mediu p99 de 1,445, 1,278 e 1,781 ms com a mesma imagem, bundle, áudio e afinidade. A memória anônima cresceu de 6.684.672 a 17.776.640 bytes e o swap ao fim variou de 152.997.888 a 170.283.008 bytes, com zero OOM. A captura em tmpfs respondeu pela maior parte do crescimento de memória de arquivos. [R1](evidence/bridge-ryzen-48-4-1800.json) · [R2](evidence/bridge-ryzen-48-4-1800-r2.json) · [R3](evidence/bridge-ryzen-48-4-1800-r3.json)

A janela Hostinger Perfil F a 34 CAPS por 300 s confirmou 10.200 chamadas, 51.000 marcos CDR, 30 amostras Health, zero sessões NG residuais e captura de 850.691.569 bytes. O p99 interno foi de 5,025 ms no agregado, 5,257 ms em Bridge e 4,751 ms no transcoding. No 1% mais lento, o intervalo anterior à oferta NG foi o maior em 54 de 102 diálogos e a espera NG em 41. A janela de 32 CAPS por cinco minutos manteve o p99 abaixo de 5 ms nas duas classes. [Prova](evidence/observability-full-profile-34-caps-300s-hostinger.json) · [Latências](evidence/mixed-route-latency-hostinger.json)

As duas rodadas RC.2 na Lightsail a 50/10 por 60 s preservaram 187.500 quadros por perna e áudio com os mesmos hashes por codec. O p99 interno foi de 4,985 ms no Standard e 17,399 ms no Optimized. A CPU média do RTPengine foi de 0,292 e 0,275 núcleo equivalente, respectivamente, com uma vCPU reservada à engine. Houve uma janela por variante. [Prova](evidence/rc2-local-lightsail-pcma-50-10-60.json)

O Standard cumpriu a meta de p99 a 57 chamadas por 60 s, com 4,785 ms. A 60/12, o p99 foi de 5,836 ms, com mídia válida. No Optimized, 100/20 e 125/25 preservaram SIP, mídia e drenagem e tiveram p99 de 99,898 e 135,140 ms. A 125, o intervalo anterior à oferta NG foi o maior em 23 dos 32 diálogos acima de 5 ms. A 150 houve OOM no cgroup de 126.087.168 bytes. Os controles Standard a 75 e 100 tiveram tetos efetivos de 134.311.936 e 103.636.992 bytes. [Provas](evidence/rc2-local-lightsail-pcma-capacity.json) · [Gráfico](evidence/rc2-local-lightsail-pcma-capacity.svg)

Quatro pares SIPp geraram nove chamadas cada no controle da margem Ryzen. Houve mídia íntegra em 36 chamadas por 30 min, p99 interno de 1,755 ms e 3.274.200 quadros por perna. O cgroup terminou com 52.170.752 bytes de swap e zero OOM. O SHA-256 dos 3.012.615.456 bytes foi verificado no contêiner encerrado. [Prova da margem](evidence/bridge-ryzen-36-4-1800-margin-from-48.json)

A Hostinger completou a primeira janela de 44 chamadas PCMA ↔ G.729 com RC.2 Optimized por 30 min. O p99 interno foi de 2,166 ms, com mídia íntegra e zero sessões NG residuais. A classificação de sustentação depende das duas repetições. [R1](evidence/rc2-local-pcma-44-4-1800-r1.json)

No Standard Lightsail a 57/11 por 300 s, os 57 diálogos SIP completaram e a captura preservou 900.600 quadros por perna. Os máximos na entrada foram 57,532 ms em G.711 e 52,514 ms em G.729. As saídas tiveram pausas de 428,542 e 480,273 ms e reordenaram 68 e 36 quadros, respectivamente. O p99 interno foi de 5,735 ms. O PCAP de 576.960.915 bytes foi verificado e ficou na retenção privada. [Prova](evidence/rc2-local-lightsail-pcma-57-11-300-reference.json)

A 50/10 por 300 s, o Standard Lightsail preservou 787.500 quadros por perna, sem lacunas de sequência. Os maiores intervalos foram 54,759 e 60,980 ms nas entradas e 165,504 e 201,613 ms nas saídas. Houve 90 e 62 quadros reordenados nas saídas G.711 e G.729. O p99 interno foi de 13,729 ms. A diferença de cadência apareceu depois das entradas capturadas. [Prova](evidence/rc2-local-lightsail-pcma-50-10-300-reference.json)

Na Lightsail Standard, 30 chamadas a 6 CAPS de abertura preservaram SIP, mídia e drenagem por 300 s, com p99 interno de 12,315 ms. As janelas anteriores a 50 e 57 chamadas já apresentavam pausas nas saídas. [Prova](evidence/rc2-local-lightsail-pcma-30-6-300-reference.json)

No Ryzen Docker/WSL2, Standard e Optimized preservaram áudio nas quatro pernas nos oito blocos de 300/150, com p99 interno variando de 23,668 a 38,941 ms. A série de 350/175 ficou incompleta após uma inversão de 13 µs entre diálogos na captura do terceiro bloco. A 14 chamadas, os p99 chegaram a 1,759 ms com 7 CAPS e a 1,543 ms com 8 CAPS. A 15 chamadas, os p99 variaram de 10,738 a 46,846 ms nas duas taxas. Todos os atrasos acima de 5 ms a 15 ocorreram no último INVITE do respectivo bloco, com espera NG como maior intervalo. [Provas por bloco](evidence/rc2-ryzen-capacity-local.json) · [Métricas CSV](evidence/rc2-ryzen-capacity-local.csv)

A Lightsail confirmou o primeiro refinamento Standard PCMA ↔ G.729 com SIP, áudio e p99 dentro da meta em cinco minutos. O degrau foi de 20 chamadas com abertura de 4 CAPS, p99 de 4,810 ms e zero sessões NG residuais. [Prova](evidence/rc2-local-lightsail-pcma-20-4-300-reference.json)

A Hostinger completou a segunda janela de 44 chamadas PCMA ↔ G.729 com RC.2 Optimized por 30 min. O p99 interno foi de 2,090 ms, com mídia íntegra e zero sessões NG residuais. A classificação de sustentação depende da terceira repetição. [R2](evidence/rc2-local-pcma-44-4-1800-r2.json)

No pass-through PCMU local, os degraus 13/13 e 14/14 tiveram p99 de 1,160 e 1,737 ms. A 15/15 e 17/17, o p99 foi de 22,437 e 22,383 ms. A captura e o NG confirmaram mídia ancorada com zero transcoders. Nos dois degraus reprovados, só o INVITE de ordem 15 excedeu 5 ms, com espera NG como maior intervalo. [Prova](evidence/pcmu-load-ryzen-p99-refinement.json)

A janela Standard a 25/5 por 300 s passou mídia e drenagem na Lightsail. O p99 interno de 8,367 ms ficou acima da meta de 5 ms, após a aprovação de 20/4 na mesma duração. [Prova](evidence/rc2-local-lightsail-pcma-25-5-300-reference.json)

O G.722 pass-through local no Ryzen preservou áudio nos degraus de 10, 14, 15 e 25 chamadas a taxas de abertura iguais à concorrência. As coortes de quatro segundos tiveram p99 interno de 1,491, 1,446, 22,962 e 14,874 ms. Todas as ofertas e respostas capturadas declararam PT9 e G722/8000. A 15 e 25 chamadas, o único INVITE fora da meta foi o 15º, com predominância da espera NG. [Prova](evidence/g722-load-ryzen-p99-refinement.json)

O G.729 pass-through local no Ryzen preservou áudio, PT18, zero transcoders e drenagem nos degraus de 10, 14, 15 e 25 chamadas. Os p99 internos foram 1,167, 1,165, 14,639 e 30,583 ms. Nas duas janelas acima da meta, somente o INVITE de ordem 15 excedeu 5 ms e o maior intervalo foi a espera NG. [Prova](evidence/g729-load-ryzen-p99-refinement.json)

O Standard na Lightsail confirmou 22 chamadas por cinco minutos a 4 CAPS de abertura, p99 de 4,686 ms e áudio íntegro. A janela de 25/5 já havia excedido a meta de 5 ms. A captura a 22/4 foi preservada na retenção privada. [Prova](evidence/rc2-local-lightsail-pcma-22-4-300-reference.json)

Opus pass-through local no Ryzen completou as quatro coortes com áudio íntegro, zero transcoders e portas negociadas por chamada. O p99 interno foi de 1,258, 1,335, 14,163 e 30,262 ms a 10, 14, 15 e 25 chamadas. Nas duas cargas acima da meta, somente o INVITE de ordem 15 excedeu 5 ms na espera NG. PCMU, G.722, G.729 e Opus reproduziram a mesma transição entre 14 e 15 chamadas neste perfil. [Prova](evidence/opus-load-ryzen-p99-refinement.json)

A janela Standard Lightsail a 24/5 por 300 s apresentou 378.000 quadros por perna, sem lacunas de sequência. As entradas tiveram máximos de 48,244 e 52,040 ms entre quadros. As saídas chegaram a 112,422 e 129,756 ms e reordenaram 27 e 10 quadros. O p99 interno cumpriu 5 ms, com 4,609 ms. A falha temporal mantém a janela inválida. [Prova](evidence/rc2-local-lightsail-pcma-24-5-300-reference.json)

O refinamento Standard Lightsail delimitou a faixa local de cinco minutos em 22–23 chamadas a 4 CAPS, com largura de 4,55%. A 22 o p99 foi de 4,686 ms e a mídia passou. A 23 o p99 chegou a 19,250 ms e as saídas registraram pausas máximas de 103,473/109,942 ms e 18/14 quadros reordenados, com entradas íntegras. A rodada de 23 segue INVALID_EVIDENCE. A janela de 30 min no degrau de 22 exige 2.869.248 KiB livres e havia 1.563.168 KiB após a retenção verificada. A telemetria de créditos AWS permanece indisponível. [23/4](evidence/rc2-local-lightsail-pcma-23-4-300-reference.json)

No Ryzen em Docker/WSL2, G.722, G.729 e Opus preservaram as quatro pernas RTP a 50, 100 e 150 chamadas em coortes de 4 s, com o p99 acima de 5 ms. A primeira rodada G.722 de 150 teve regressão temporal SIP na captura e permaneceu inválida. A repetição passou mídia, com p99 de 26,537 ms; G.729 e Opus a 150 mediram 31,643 e 43,008 ms. A referência curta de qualidade permanece em 14/14. [Rampa real](evidence/pass-through-ryzen-capacity-growth.json)

A Hostinger concluiu três janelas de 30 min a 44 chamadas e 4 CAPS com RC.2 Optimized PCMA ↔ G.729. Os p99 internos foram 2,166, 2,090 e 1,843 ms, com SIP, mídia e drenagem válidos. O novo patamar sustentável local é 44. A margem de 35 chamadas (20,45%) iniciou uma janela real de 30 min. [R1](evidence/rc2-local-pcma-44-4-1800-r1.json) [R2](evidence/rc2-local-pcma-44-4-1800-r2.json) [R3](evidence/rc2-local-pcma-44-4-1800-r3.json)

A Lightsail local confirmou quatro pernas RTP, SIP e drenagem a 10, 25 e 50 chamadas nos três codecs G.722, G.729 e Opus em coortes de 4 s. Todos os p99 ultrapassaram 5 ms; a 50 foram 16,343, 20,181 e 16,472 ms respectivamente. O cgroup registrou pressão no teto de memória, zero OOM e zero falhas pelo teto de tarefas. SNAPSHOT da rede, firewall e estado ativo do Alpha coincidiu antes e depois. [Coortes Lightsail](evidence/pass-through-lightsail-capacity-growth.json)

A expansão revisada do Ryzen em Docker/WSL2 confirmou mídia em PCMU e G.729 a 496 chamadas (p99 de 56,395 e 42,473 ms), G.722 a 475 (47,336 ms) e Opus a 176 (38,412 ms), em coortes de 4 s. O teto de 496 deriva dos descritores do par SIPp. A tentativa Opus de 200 falhou na criação de threads do gerador; a guarda corrigida reserva 160 tarefas diante de 136 threads do RTPengine medido. Duas rodadas G.722 a 496 ficaram inválidas por captura: uma com delta NG→SIP de −705 µs apesar da ordem crescente dos quadros e outra com desvio SIP de 17 µs. A tolerância existente de 1 µs por perna permitiu repetir outros degraus, mantendo a exigência temporal intradiálogo. O maior degrau curto com p99 aprovado continua sendo 14/14. Não foi encontrada a saturação de processamento sustentada destes quatro codecs. [Expansão e capturas](evidence/pass-through-ryzen-capacity-expansion.json)

A Lightsail completou 30 coortes locais de quatro segundos entre 2 e 150 chamadas, dez por codec G.722, G.729 e Opus. Todas preservaram SIP, quatro pernas RTP e drenagem. Todos os p99 internos ficaram acima de 5 ms, inclusive a 2 chamadas, com 12,392, 11,370 e 10,439 ms respectivamente. A 150, os p99 foram 24,473, 19,383 e 51,110 ms. O cgroup registrou eventos no teto de memória de 119–130 MiB ao longo da rodada completa, zero OOM e zero recusas pelo teto de tarefas. Esses contadores incluem a análise da captura e não isolam a causa da latência durante o tráfego. O teto nativo de 150 protege a bancada; a capacidade sustentável e a condição de créditos AWS ficam pendentes. As 30 capturas foram retidas em arquivos privados com cada SHA-256 conferido. O Alpha e o snapshot de rede permaneceram íntegros. [30 coortes e retenção](evidence/pass-through-lightsail-capacity-growth.json)

O diagnóstico Lightsail a duas chamadas capturou os contadores do cgroup a cada 100 ms. Em G.729, p99 de 13,395 ms, os eventos memory.max permaneceram em zero até o fim do patamar SIP; os 2.413 eventos acumularam-se após o tráfego. Em Opus, p99 de 10,880 ms, já havia eventos no teto antes da abertura completa e o contador continuou aumentando durante a mídia. O monitor e a análise pertencem à unidade transitória. O p99 do G.729 elevado com zero eventos de teto durante SIP/RTP evidencia que o teto de memória por si só não explica todos os atrasos. A condição de créditos AWS permanece indisponível. [Amostras](evidence/lightsail-passthrough-memory-timing.json)

Nos primeiros degraus Standard de quatro segundos, o Ryzen preservou mídia para PCMA ↔ PCMU e PCMA ↔ Opus a 50 chamadas, com p99 de 51,048 e 54,934 ms. A 10, ambos cumpriram a meta, com 1,500 e 1,630 ms. A Lightsail preservou PCMA ↔ PCMU a 25 e PCMA ↔ Opus a 50 (p99 de 16,240 e 44,587 ms). PCMU a 50 ficou inválido por saltos em 19 e 18 fluxos de saída, com entradas sem saltos, 200 quadros em cada fluxo e zero descartes da captura. Em G.722, ambas máquinas reproduziram 200 quadros por fluxo nas entradas e 199 em todas as 20 saídas a 10 chamadas, sem lacunas de sequência nem descarte da captura. A falha G.722 também ocorreu nas sondas anteriores de uma chamada. A capacidade fica pendente nesses perfis; a prova NG agora liga as três transações de cada CID às duas pernas. [Coortes e diagnósticos](evidence/standard-cohort-capacity-ryzen-lightsail.json)

Em Ryzen, 32 rodadas ABBA unidirecionais cobriram PCMA e PCMU ↔ G.729, encoder e decoder, Standard e Optimized. Todas passaram SIP, mídia ativa, ausência de RTP no sentido silencioso e drenagem. A 10 chamadas, todos os p99 passaram, de 1,333 a 2,784 ms. A 25, todos excederam 5 ms, de 14,066 a 46,792 ms. Na Lightsail, 16 degraus válidos de 10 e 25 também preservaram mídia e isolamento; todos os p99 excederam 5 ms. Uma primeira rodada PCMA encoder Optimized a 25 ficou inválida na janela RTP e passou mídia na repetição, com p99 de 17,105 ms. As capturas de ambas máquinas foram preservadas. A comparação é exploratória em quatro segundos. [Coortes ABBA e provas](evidence/rc2-direction-cohort-ryzen-lightsail.json)

A Hostinger validou a margem de 35 chamadas em RC.2 Optimized PCMA ↔ G.729 por 30 min, com 4 CAPS de abertura, p99 interno de 2,085 ms, áudio íntegro, SIP completo, zero OOM e drenagem NG. A margem é de 20,45% abaixo das 44 chamadas sustentadas em três janelas. O patamar recomendado local é 35 para esse perfil. A qualificação comercial continua dependente do enlace e gerador externos. [Margem 35/4](evidence/rc2-local-pcma-35-4-1800-margin-from-44.json)

No Ryzen, a fronteira exploratória de uma chamada foi reproduzida em 36 coortes Standard PCMA ↔ PCMU/Opus e RC.2 unidirecional Standard/Optimized. As 18 rodadas de 14 chamadas cumpriram p99 de 1,313 a 4,773 ms, as 18 de 15 preservaram mídia e excederam a meta, de 14,063 a 38,247 ms. Todas as 18 capturas de 15 identificaram um único atraso acima de 5 ms no ordinal 15; em cada uma o maior intervalo desse diálogo foi da oferta NG à resposta. A resolução da fronteira é uma chamada, 7,14% de 14. O fenômeno ocorreu em codecs sem G.729, encoder e decoder e ambas engines. As otimizações de codec não eliminam essa espera de sinalização no cenário medido. [Refinamento e caudas SIP/NG](evidence/ryzen-standard-direction-p99-refinement.json)

O launcher nativo executou 48 rodadas Hostinger e 27 rodadas Lightsail. Na Hostinger, G.722/G.729/Opus preservaram mídia a 150 chamadas e tiveram p99 aprovado a 14, reprovado a 15. A 15, o único atraso acima da meta nos três pass-through e Standard PCMU ocorreu no ordinal 15 com maior espera NG; no Standard Opus houve também atrasos nos ordinais 13 e 14. Standard PCMA ↔ PCMU e Opus preservaram mídia até 50; G.722 reproduziu 199 quadros nas 20 saídas e 200 nas entradas, sem descarte. Os oito perfis direcionais Hostinger passaram a 10 e preservaram mídia a 25 com p99 acima da meta. Na Lightsail, todos os 27 refinamentos preservaram mídia, inclusive Standard PCMU a 50 na repetição da tentativa inválida e os oito perfis direcionais a 2 e 5. Todos os p99 Lightsail excederam 5 ms. O primeiro limite consistente de continuidade PCMU Standard Lightsail permanece indefinido. As 75 capturas tiveram SHA-256 conferido e os snapshots de rede coincidiram. [75 coortes e capturas](evidence/native-cohort-coverage-hostinger-lightsail.json)

No Ryzen, Standard PCMA ↔ PCMU preservou mídia a 150 chamadas em quatro segundos, p99 de 31,849 ms. PCMA ↔ Opus preservou mídia a 100, 125 e 137, com p99 de 34,391, 47,581 e 52,663 ms. A 143, as duas saídas tiveram 60/30 saltos de sequência em ordem de chegada, com 200 quadros por fluxo e entradas sem saltos. A 150, as saídas tiveram 50/15 saltos e 38 fluxos na direção Opus com contagem insuficiente na janela. Ambas as capturas tiveram zero descartes. A primeira faixa observada de falha de continuidade fica entre 137 e 143 chamadas (4,38% de 137), mantendo ambas as rodadas inválidas para qualidade. O p99 havia ultrapassado 5 ms já a 15 chamadas. [Refinamento Standard e auditorias](evidence/standard-ryzen-media-boundary.json)

A Hostinger completou 35 coortes adicionais sob o launcher com guardas dinâmicas. PCMU, G.722 e G.729 preservaram mídia a 496 chamadas (p99 24,962, 38,194 e 53,636 ms), o teto do par SIPp. Opus preservou mídia a 176 (21,118 ms), o teto de tarefas reservado. Standard PCMA ↔ PCMU e Opus passaram mídia a 150, com p99 de 24,214 e 48,005 ms. Os oito perfis direcionais e PCMU passaram p99 a 14, excederam a 15 e preservaram mídia. Nas nove capturas de 15, o único atraso acima de 5 ms ocorreu no ordinal 15 e o maior intervalo foi offer → resposta NG. Todos os testes terminaram sem OOM nem eventos de limite de memória ou PIDs. As capturas foram retidas com SHA-256 e os snapshots coincidiram. Os maiores degraus de mídia são coortes de quatro segundos limitadas pelo gerador e não comprovam sustentação. [Expansão nativa verificada](evidence/hostinger-native-expanded-capacity.json)

O refinamento Bridge Ryzen de 50/4 parou inicialmente antes da carga porque o planejador exigia divisão uniforme em quatro pares. O ajuste revisado distribuiu 13/13/12/12 chamadas, mantendo 1 CAPS por par, portas disjuntas e 13 s de rampa. O canário de 60 s passou SIP, continuidade de mídia, p99 de 3,195 ms e limpeza. A taxa normalizada foi de 3,99884 CAPS; a taxa entre primeira e última oferta dos pares, sem normalização, foi 3,83228 CAPS, com a métrica agregada original também preservada. A captura foi retida. A primeira janela de 30 min de 50 chamadas está em execução. [Canário e planejamento](evidence/bridge-ryzen-50-4-60-uneven.json)

No Contact Center Lightsail, quatro tentativas por rajada passaram em períodos de 475, 450, 400 e 390 ms. O último degrau válido executou 104 tentativas, 52 estabelecimentos, 26 rejeições e 26 cancelamentos em 10,14 s, com 10,256 tentativas/s e 5,128 estabelecimentos/s. A 385 ms, a primeira rajada terminou após seu prazo. A faixa de 390–385 ms identifica uma limitação do gerador sequencial, sem atribuir saturação ao SBC. A janela válida usa quatro classes intercaladas, com mídia curta e sessões NG finais vazias. As provas e a captura foram retidas; o Alpha e o snapshot da rede permaneceram íntegros. [Cadência e prazo do gerador](evidence/contact-center-lightsail-generator-boundary.json)

O Bridge PCMA Userspace local da Hostinger passou o refinamento de 200 chamadas e 4 CAPS de abertura por cinco minutos, com p99 interno de 2,288 ms, 3,6 milhões de quadros em cada perna, zero sessões NG finais e teardown comprovado. O maior patamar exploratório de mídia anterior era 400 por cinco minutos, com o p99 acima de 5 ms. A redução de taxa de abertura e concorrência habilitou o degrau de 200, que segue para sustentação de 30 minutos. [Bridge 200/4/300](evidence/bridge-hostinger-200-4-300.json)

No Bridge PCMA sobre SIP/TCP em uma conexão SIPp t1, Hostinger preservou mídia até 50 chamadas. A 14, p99 entre as mensagens INVITE completas foi 1,744 ms e a 15 foi 28,120 ms. Na Lightsail, os degraus 1, 10, 25 e 50 preservaram mídia, com p99 de 9,455, 7,878, 16,785 e 20,209 ms. A primeira tentativa de 50 na Lightsail ficou inválida com 62 descartes kernel da captura; a repetição com buffer registrou zero. O mTLS Bridge PCMA/RTP Lightsail passou mídia a 1, 10 e 25 chamadas com TLS1.3, verificação CA/certificado e drenagem; a latência p99 entre proxies foi 17,146, 29,230 e 16,458 ms. O p99 interno permanece indisponível nesse mediador. As três PKIs foram removidas e os arquivos de prova excluem material privado. O candidato Hostinger não contém os três módulos TLS, e o ensaio de TLS nessa máquina parou antes da carga. A atualização do pacote privado desse ambiente exige autorização específica e prova dos módulos. [Transporte TCP e mTLS](evidence/transport-tcp-tls-native-capacity.json)

O compilador fixado (mesmo SHA do pré-teste Forced/Fallback) aceita os transportes RTP e SDES e recusou as opções testadas de SIP Only, Media Bypass e Intelligent Media; o perfil padrão emitido aciona o relay RTP. Os pilotos SIP Only sem mídia receberam 503 no Ryzen e na Lightsail. O contrato avaliado não fornece um perfil operacional de bypass/intelligent para medir. No Ryzen WSL2, o kernel 6.6.87.2-microsoft-standard-WSL2 não apresentou controle RTPengine, módulo carregado ou árvore de módulos correspondente. Bridge Kernel fica bloqueado por ambiente. [Contrato](evidence/media-mode-availability-preflight.json) · [Kernel WSL2](evidence/ryzen-kernel-mode-preflight.json)

Ryzen Bridge Userspace local, quatro CPUs do SBC, 50 chamadas a 4 CAPS, 1.800 s, primeira repetição passou com p99 interno de 2,539 ms, mídia integral, 50 diálogos e zero OOM. Os quatro pares concluíram 13/13/12/12 chamadas e os sockets finais ficaram vazios. O SHA-256 da captura de 4.193.388.539 bytes foi conferido por fluxo no contêiner encerrado. Faltam duas repetições e a margem operacional para elevar o patamar sustentado. [Prova](evidence/bridge-ryzen-50-4-1800-r1.json)

No Ryzen Docker/WSL2, TCP Bridge PCMA completou mídia e ciclos NG em 1, 10, 14, 15, 25 e 50 chamadas. O p99 interno foi 1,468, 1,408, 1,373, 42,954, 31,068 e 46,188 ms, respectivamente. O primeiro degrau que excedeu 5 ms foi 15/15. SDES/mTLS também passou 1, 10 e 25 chamadas nos três perfis, com 108 chamadas no total, 28.800 quadros SRTP autenticados pela libSRTP, zero descartes e sockets finais vazios. A latência interna SDES continua indisponível. As capturas privadas permanecem nos contêineres encerrados e a PKI efêmera foi mantida em tmpfs. [Resultados agregados](evidence/transport-sdes-ryzen-dec20.json).

Na Hostinger, a primeira repetição Bridge PCMA Userspace local a 200/4 por 1.800 s completou 200 chamadas nas duas pernas, p99 interno de 2,454 ms, RTP integral, zero sessões NG finais e sem OOM. A captura privada tinha 17.113.915.670 bytes e foi compactada no mesmo host com SHA-256 descompactado reconferido. A análise offline levou 199 s. Faltam mais duas repetições equivalentes e a verificação da margem antes de elevar o patamar sustentado local. [Evidência](evidence/bridge-hostinger-200-4-1800-r1.json).

Ryzen Bridge Userspace 50/4/1.800 s passou a segunda repetição independente, com p99 interno de 1,866 ms, 50 diálogos completos, continuidade das quatro pernas, zero OOM e sockets finais vazios. O SHA-256 da captura privada de 4.193.388.432 bytes foi conferido por fluxo no contêiner encerrado. A terceira repetição está em execução. [Prova](evidence/bridge-ryzen-50-4-1800-r2.json)

Ryzen Bridge Userspace 50/4/1.800 s passou a terceira repetição independente, com p99 interno de 2,264 ms, 50 diálogos completos, continuidade das quatro pernas, zero OOM e sockets finais vazios. O SHA-256 da captura privada de 4.193.388.394 bytes foi conferido por fluxo no contêiner encerrado. As três janelas registraram p99 de 2,539, 1,866 e 2,264 ms, confirmando 50 chamadas sustentadas em diagnóstico local. O teste real de margem a 40 chamadas está em execução. [Prova](evidence/bridge-ryzen-50-4-1800-r3.json)

A pendência Hostinger TLS foi resolvida após autorização expressa do usuário. Somente os três módulos TLS privados foram copiados para um runtime isolado, com os hashes conferidos e os binários originais preservados. TLS/mTLS Bridge PCMA passou 1, 10 e 25 chamadas, com p99 entre proxies de 17,752, 8,322 e 24,501 ms. SDES também passou as nove coortes de 1, 10 e 25 nos três perfis, com 108 chamadas, 28.800 quadros SRTP autenticados e 432 fluxos íntegros. Total de 12 capturas privadas com SHA-256 reconferido e diretórios PKI removidos. A bancada usou wheels públicas pinadas e extraídas apenas na rodada, sem instalação global. O p99 interno TLS e SDES permanece indisponível; os resultados são exploratórios de quatro segundos. [Prova agregada](evidence/transport-sdes-hostinger-dec20.json).

Na Hostinger, a segunda repetição Bridge PCMA Userspace local a 200/4 por 1.800 s completou 200 chamadas nas duas pernas, p99 interno de 4,637 ms, RTP integral, zero sessões NG finais e sem OOM. A captura privada tinha 17.113.916.564 bytes e foi compactada no mesmo host com SHA-256 descompactado reconferido. A análise offline foi preservada no relatório. A terceira repetição equivalente está em execução. [Evidência](evidence/bridge-hostinger-200-4-1800-r2.json).

A margem operacional experimental Ryzen Bridge 40/4/1.800 s foi validada com p99 interno de 2,174 ms, 40 chamadas completas, mídia íntegra, zero OOM, sockets finais vazios e SHA-256 reconferido da captura de 3.349.190.680 bytes. O patamar sustentado local de 50/4 passou as três janelas de 1.800 s, e a margem real de 40 corresponde a 20% de redução. [Prova](evidence/bridge-ryzen-40-4-1800-margin-from-50.json).

O Ryzen confirmou AUTO PCMA em 1 e 10 chamadas TCP, utilizando a política real do candidato e tabela dedicada solicitada 42. Como o controle kernel está ausente, o log registra fallback Userspace e o PID pareado confirma --table=-1 antes e após a drenagem. SIP, quatro fluxos RTP por chamada, NG e SHA das capturas passaram; p99 de 1,541 e 1,440 ms. A capacidade Kernel WSL2 segue bloqueada. [Prova](evidence/bridge-auto-ryzen-pareado-dec20.json). A Hostinger reproduziu SIP Only sem m= e com porta zero, com 503 local, erro NG na reescrita SDP e nenhuma oferta ao UAS ou RTP. Sem m= restou uma sessão NG até encerrar a engine isolada; porta zero drenou. As duas capturas privadas foram conferidas, sockets finais vazios e snapshots do host coincidentes. [SIP Only Hostinger](evidence/sip-only-hostinger-pareado.json).

Na Hostinger, a terceira repetição Bridge PCMA Userspace local a 200/4 por 1.800 s completou 200 chamadas nas duas pernas, p99 interno de 2,253 ms, RTP integral, zero sessões NG finais e sem OOM. A captura privada tinha 17.113.916.468 bytes e foi compactada no mesmo host com SHA-256 descompactado reconferido. A análise offline foi preservada no relatório. As três janelas independentes registraram p99 de 2,454, 4,637 e 2,253 ms, confirmando 200 chamadas sustentadas no ensaio local. A margem de 160 chamadas a 4 CAPS está em execução. [Evidência](evidence/bridge-hostinger-200-4-1800-r3.json).

A margem inicial de 20% do Bridge Hostinger, 160 chamadas a 4 CAPS por 1.800 s, completou SIP e mídia, sem OOM e com zero NG final. O p99 interno de 14,364 ms excedeu a meta de 5 ms; p99 de offer NG à resposta foi 13,880 ms, com CPU equivalente a 0,414 núcleo no cgroup observado. A carga fica reprovada para margem operacional. A redução complementar será verificada em outro patamar com CAPS menor. A captura privada de 13.617.532.768 bytes foi compactada e reconferida por SHA-256. [Evidência](evidence/bridge-hostinger-160-4-1800-margin-from-200.json).

Perfil F completo Hostinger, 4 CAPS (2 Bridge + 2 Transcoding) por 1.800 s, uma janela local válida. Houve 7.200 chamadas, 36.000 marcos CDR v2 e 36.000 mensagens SIP Ladder, 2.880.000 pacotes RTP e zero sessões NG residuais. Os p99 internos foram 3,520 ms Bridge, 3,128 ms Transcoding e 3,365 ms agregado. Cada janela de 300 s teve 599–601 ofertas por classe. Health cobriu 180 amostras com processos saudáveis, mesmas InvocationIDs, zero tempo indisponível/desconhecido e intervalo máximo de 10,021 s. API/CLI coletaram 596 amostras, Prometheus 894, e o navegador 34 consultas ao longo de 1.740,119 s relativos à prontidão; HTTP 200 e logout 204. A captura operacional teve 600.472.460 bytes, zero descartes e multiset igual ao PCAP de qualificação. As três capturas foram conferidas por SHA-256 no host e os snapshots coincidiram. O maior degrau de qualidade de cinco minutos permanece 32 CAPS; as 4 CAPS/30 min fornecem uma prova prolongada, sem três repetições equivalentes nem margem ao patamar de 32. [Resultados](evidence/observability-full-profile-4-caps-1800s-hostinger.json).

A margem reduzida Hostinger Bridge 120/2/1.800 s passou com p99 interno de 3,299 ms, 120 diálogos completos nas duas pernas, mídia íntegra, sem OOM e sem sessões NG residuais. A reserva corresponde a 40% de redução de concorrência sobre 200 chamadas sustentadas e 50% de redução na taxa configurada de abertura, após reprovação de 160/4. A captura privada de 10.323.548.448 bytes foi reconferida após compactação. O patamar é uma recomendação local experimental condicionada ao perfil medido e não constitui homologação comercial de enlace externo. [Prova](evidence/bridge-hostinger-120-2-1800-margin-from-200.json).
