# Interrupção da sonda NG e reinício do ensaio de 72 horas

## Primeira execução

Em 15/12/2026, o SBC encerrou às 07h57min23s de Brasília, com código 1 e sem OOM, após 13h35min34s. A última lista NG válida, às 07h56min35s, tinha 28 sessões. O subprocesso da sonda excedeu seis segundos. Seu cliente UDP tinha prazo de um segundo, e o log da exceção externa só identifica que o subprocesso excedeu o prazo. Entre 07h57min05s e 07h57min15s cada UAC ainda completou 40 chamadas, sem falhas novas nesse intervalo. O supervisor encerrou as engines quando o coletor saiu. A drenagem dessa execução ficou sem evidência.

No último registro dos UACs anterior à saída, havia 390.981 chamadas concluídas, 65 falhas e 166 retransmissões somadas nas duas classes. O gerador órfão foi encerrado antes do novo piloto e seus arquivos foram preservados. O pico amostrado de memória foi 371,66 MiB, a CPU média foi 0,1628 vCPU e os contadores de OOM e throttling ficaram em zero.

## Diagnóstico e correção

No piloto de comparação, com os binários originais, observou-se o RTPengine em estado de espera de disco `D`, com `wchan=p9_client_rpc`, enquanto o socket NG ainda recusava conexões. Isso comprova um bloqueio no compartilhamento 9P durante a partida nesse controle. Para a execução anterior, faltam o estado do processo e a captura NG no instante da falha. A origem do atraso histórico permanece indeterminada, e as chamadas concluídas até perto do encerramento enfraquecem a hipótese de indisponibilidade geral da mídia antes do teardown.

O executor usa o cliente UDP em processo único. Uma falha isolada registra o erro do `list`, o resultado do `ping` e o estado dos processos, e deixa a carga continuar. Três falhas consecutivas geram resultado explícito `ng_unavailable`. Depois que o gerador encerra, somente uma lista NG nova e vazia confirma a drenagem. O runtime, os scripts e as evidências da nova execução usam volumes Linux nativos do Docker. Os binários foram reaproveitados com os hashes originais.

- RTPengine SHA-256 `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8`.
- OpenSIPS SHA-256 `29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087`.
- Coletor SHA-256 `0b589cbf01be019aea64e0660898ae20f892cc5382bff6bd606d08bb3b0fe29d`.

## Validação e nova janela

Os quatro testes do coletor passaram em contêiner sem rede, cobrindo timeout com ping disponível, recuperação, falha persistente e recusa de zero obtido antes da drenagem. No piloto em volume nativo, o SBC ficou pronto em cerca de dois segundos. A carga a 8 CPS concluiu 240 chamadas PCMA e 240 PCMA ↔ G.729, sem falhas nem retransmissões. Houve 24.000 pacotes RTP por fluxo nos quatro fluxos, com tom esperado em 10 de 10 janelas por fluxo. A lista NG final retornou zero e os dois contêineres saíram com 0.

| Evidência do piloto | SHA-256 |
| --- | --- |
| Captura SIP/RTP | `58fed8c6031b37923ac1e65fff11e6019a136b4f80bdc70c8ce9bdb180a967e1` |
| Resultado agregado da drenagem | `e20d62a84ce01368d26ed8681b7cc4aa65903edbd6ee4875f22f77f5b8081fc9` |
| Tons decodificados | `aacfa81b8ccdbd4d192576e4973c5d0f573dc9d130fcbbb96719c7e4fe57a618` |

A nova janela começou em 15/12/2026 às **13h54min06s de Brasília**, com 4 CPS PCMA e 4 CPS PCMA ↔ G.729, na rede Docker interna `luminor-mixed-a094`. O SBC usa 8 vCPUs e limite de 16 GiB e o gerador usa 4 vCPUs e 2 GiB. Os contêineres são `luminor-ngfix-native-soak-sbc` e `luminor-ngfix-native-soak-generator`. As evidências locais estão nos volumes de mesmo nome com sufixo `-evidence`. O resultado integral permanece pendente até a conclusão e a drenagem. A homologação de capacidade em bancada com gerador externo tem critérios próprios.

## Encerramento antecipado em 15/12/2026

Por solicitação do operador, às 18h08min52s de Brasília, o SIPp parou de abrir novas chamadas por encerramento suave. A carga durou 4h14min46s a partir de 13h54min06s. Às 18h08min56s, uma consulta `list` ainda com o RTPengine ativo retornou zero sessões NG. O resumo posterior do SBC também registrou zero. Os receptores SIPp foram encerrados após a confirmação da drenagem.

| Medição | Resultado |
| --- | --- |
| Chamadas concluídas | 61.148 em ponte PCMA e 61.148 com transcodificação PCMA ↔ G.729, confirmadas em UAC e UAS |
| Falhas e retransmissões SIPp | Zero nos quatro contadores |
| Áudio amostrado no encerramento | Tom esperado em 10/10 janelas em cada um dos quatro fluxos PCMA e G.729, selecionando um fluxo completo por perna. Zero descartes no capturador |
| Recursos amostrados do SBC | 512 amostras, CPU média de 0,2113 vCPU, pico de 326,09 MiB e zero OOM ou throttling |
| Controle NG | Pico amostrado de 30 sessões, zero erros de sonda e zero sessões após a drenagem |

O validador do gerador retornou 1 porque os 61.148 completamentos por classe ficaram abaixo da meta de 1.036.800 exigida pela janela completa. O coletor registrou `generator_failed`, com `traffic_seconds` zerado pelo tratamento de saída diferente de zero. A duração acima foi calculada pelos horários gravados pelo gerador. A execução foi encerrada e analisada. O critério de 72 horas segue pendente.

| Evidência local | SHA-256 |
| --- | --- |
| Captura RTP | `72471e5d7877eb962d583db0d3e252cfc76f2484a51c8a023eb839612c21db7c` |
| Tons decodificados | `aacfa81b8ccdbd4d192576e4973c5d0f573dc9d130fcbbb96719c7e4fe57a618` |
| Consulta NG após a drenagem | `6ca855a97cb88f5944aca10d214a1d73d64d42c1b783701f7481f1d5ce18f593` |
| Amostras do SBC | `35d6e22773ad8f6facb301429eb76cea1b1ad60c9b8fb943d991a40ee7da98b7` |

Os arquivos brutos permanecem em `.worktrees/soak-ng-recovery-evidence/early-close` no workspace do laboratório.

## Duração preservada nos encerramentos do gerador

O coletor calcula `traffic_seconds` a partir dos horários registrados de início e fim quando o gerador sinaliza sua saída. O código de saída diferente de zero conserva `generator_failed`. Uma duração sem os dois horários válidos fica como `null`. Se o gerador retorna zero sem horários válidos, o coletor registra `generator_timing_unavailable` e reprova a execução. O resultado aprovado continua condicionado à duração configurada, a uma lista NG nova e vazia e aos contadores de OOM.

A reaplicação aos dados originais de 15/12 leu início às 16:54:06 UTC e encerramento do gerador às 21:09:08 UTC. O novo resultado registra 15.302 segundos. A parada da oferta às 21:08:52 UTC consta de um registro separado e mede 15.286 segundos desde o início. A reprodução preservou código 1, `generator_failed`, zero sessões da consulta NG arquivada e `passed=false`. Nenhum desses dados substitui a janela de 72 horas.

Os oito testes passaram com `PYTHONPATH=lab python3 -B -m unittest discover -s lab/soak -p 'test_*.py'`. A primeira execução no WSL obteve erro ao ler `memory.current`. Os testes e a reaplicação usam uma leitura simulada ou arquivada, e a execução real continua lendo cgroup. O CI executa explicitamente a suíte `lab/soak`. O índice `soak-timing-regression/SHA256SUMS` tem SHA-256 `e18c1e52913e9d5ff64775241e98b295754b2174bdd930ae0e3eff7bfe267681`. Os logs e os hashes dos insumos estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/soak-timing-regression`.

As suítes offline também passaram 127 testes de laboratório, cinco de SIPp e quatro do contrato POSIX de roteamento. O índice complementar `regressions.sha256` tem SHA-256 `ff175f39e5501c5ce25bd851af1fe82acc685c6d6b30f7cb78c2c229d203241a`.

## Encerramento coordenado do gerador

Quando o launcher do SBC sai com erro e executa a rotina de saída, ele publica atomicamente o código em `sbc-failed.exit`. Para habilitar a parada coordenada, use diretórios de evidência novos por execução. Monte no gerador o volume de evidências do SBC com `-v VOLUME_SBC:/sbc-results:ro` e defina `SOAK_SBC_RESULTS=/sbc-results`. O launcher exige `sbc-ready` e rejeita um marcador de falha anterior. Durante a carga, consulta o marcador a cada segundo. Ao detectá-lo, sinaliza seus quatro processos SIPp e a captura local, aguarda a saída e grava código 75. O coletor registra `generator_failed` e usa `traffic_seconds=null` se não houver horário final válido. SIGKILL ou perda do host continuam sob responsabilidade do supervisor externo.

A revisão independente do ciclo de vida foi seguida de `bash -n` nos dois launchers, 12 testes em `PYTHONPATH=lab python3 -B -m unittest discover -s lab/soak -p test_*.py -v` e 127 regressões offline de laboratório. Quatro casos exercitam os launchers com processos simulados. A falha injetada no OpenSIPS deixou o código do SBC no marcador, encerrou os quatro processos de carga e deixou o grupo de processos vazio. Também passaram a rejeição de marcador antigo, os encerramentos normais com e sem o opt-in e a publicação de falha durante a preparação. O índice `final-evidence.sha256` tem SHA-256 `f8d2dbd6b360b9082eaec53c56856ab68b2278bbe03ff75fed966df6b62e5e11`. Os logs estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/soak-peer-exit`.

O servidor Docker local excedeu o limite de 10 s na consulta de versão. Em 26/12/2026 às 21:02:56 UTC, o inventário Lightsail em leitura sob `flock -n` confirmou que `findmnt` identifica o mesmo ext4 `259:4` para `/` e `/var/lib`, que `/var/lib/luminor-observability` está ausente e que `lsblk` lista apenas o disco de 40 GiB da VM. O arquivo `lightsail-storage-preflight.log` tem SHA-256 `366096ee4414091c751e69d833168648da4e9bac69b729c26b56b92f39c3288d`. A prova externa da P7 ainda requer ext4 dedicado. O próximo gate do soak é um piloto com os dois launchers e o volume em leitura numa bancada funcional com gerador independente, seguido da janela de 72 horas após validar o piloto.


## SIPp sem entrada interativa no soak

O commit `c14fbbc5` aplica `-nostdin` aos dois UACs e aos dois UASs do gerador Docker. A mudança usa o controle anterior de CPU do SIPp como referência. [Controle do gerador](media-p2.md#comparação-g729-com-folga-no-gerador).

Passaram a sintaxe dos dois launchers e os 13 testes de `lab/soak` no Linux. A regressão conferiu uma ocorrência de `-nostdin` em cada um dos quatro comandos. O launcher anterior falhou nessa mesma regressão pela ausência da opção. Os controles de falha do SBC, rejeição de marcador antigo e encerramento dos processos continuaram aprovados.

O piloto de 60 segundos com os dois launchers e o volume histórico em modo somente leitura aguarda a liberação da bancada local. A primeira tentativa parou antes de iniciar os contêineres ao detectar outra campanha. A nova espera está vinculada ao encerramento dos contêineres ativos e verifica a reserva e a rede interna antes de iniciar. O piloto ainda requer tráfego, captura de áudio e drenagem observados. A estabilidade de 72 horas segue pendente.


## Conferência do resumo antes da aprovação

O gerador escreve `summary.json` antes de publicar por rename o marcador `run-exit-code.txt`. Antes de aceitar uma saída zero, o coletor confere os quatro contadores de conclusão em Bridge e transcodificação. Cada perna deve registrar `4 × duração em segundos` chamadas, zero falhas e uma contagem inteira não negativa de retransmissões. Os campos adicionais do piloto, como o hash do PCAP e as contagens RTP, passam ao resultado. A aprovação também exige duração válida e uma consulta NG nova com zero sessões.

Resumo ausente ou ilegível produz `generator_summary_unavailable`. Resumo com pernas incompletas ou contagens divergentes produz `generator_summary_invalid`. Esses resultados preservam o código de saída, o tempo observado e a amostra NG daquele instante. Havendo sessões nessa amostra, o resultado conserva a contagem e reprova a execução.

A revisão independente confirmou a ordem de publicação entre os launchers e a manutenção da drenagem no caminho de sucesso. Passaram 18 testes de `lab/soak` em Linux. Eles cobrem resumo ausente, JSON inválido, pernas incompletas, contagem divergente, falha SIP, preservação de metadados do PCAP e a meta de 1.036.800 chamadas por perna em 72 horas. O controle com a versão anterior confirmou que um resumo incompleto podia receber aprovação indevida. O piloto segue na fila da bancada.


A reaplicação offline usou o resumo arquivado do piloto nativo, SHA-256 `e20d62a84ce01368d26ed8681b7cc4aa65903edbd6ee4875f22f77f5b8081fc9`, com relógio e NG simulados. O coletor aceitou 240 chamadas por perna, preservou os 64 segundos e os metadados do PCAP. Alterar apenas o UAS de transcodificação para 239 chamadas produziu `generator_summary_invalid`, apesar de saída zero e amostra NG vazia. O artefato `LuminorP7Recovery:/root/luminor-p7/soak-summary-replay.2q4d_cdn/results.json` tem SHA-256 `c630cd6ee0e813bc9523b017adb793812e2eaefb9e909e58b716ebfcf59f5c4b`.


## Falha de uma perna SIPp durante a oferta

A regressão encerrou a última perna SIPp com código 9 e manteve as outras três em execução. O launcher anterior ficou bloqueado na espera da primeira perna e excedeu o limite de quatro segundos do teste. O gerador agora consulta a tabela de jobs a cada segundo e recolhe o código de cada PID próprio já encerrado. A inspeção após a partida dos UAS permite interromper a preparação quando um deles já falhou. Depois de iniciada a oferta, uma falha passa a encerrar as demais pernas e publicar o código original.

A limpeza usa uma única leitura dos estados ativos ou parados e confere cada PID com os jobs do gerador. Ela envia TERM e depois CONT para que um filho suspenso possa processar o sinal. O controle com SIGSTOP confirmou a suspensão antes de derrubar outra perna, verificou o código 9 no marcador e conferiu o fim do grupo. Passaram também a falha antes de iniciar os UAC, as quatro saídas normais e o encerramento com código 75 quando o SBC sinaliza falha. A revisão independente conferiu a seleção dos jobs e a limpeza. A suíte passou 21 testes na imagem Debian offline do piloto. O intervalo de um segundo é a cadência de inspeção; o teste de falha tem limite de quatro segundos.


## Cobertura RTP por fluxo no piloto

O piloto de 60 s grava um PCAP. O verificador de tons lê a captura no diretório atual e aceita `--output` para gravar o JSON em outro filesystem. A opção permite montar a captura em leitura e preserva o caminho padrão `decoded-tones.json` para os usos existentes. O controle anterior reproduziu `Read-only file system` após decodificar o áudio. Com a opção, o PCAP arquivado conservou o hash e as quatro direções passaram as 10 janelas de tom por perna. As duas formas de saída produziram o mesmo conteúdo. O índice `LuminorP7Recovery:/root/luminor-p7/soak-audio-readonly.2AE3IQ/validated.sha256` tem SHA-256 `a7329c820c4a2a4df2c9a2842c98d03fd4a1a740b14a9e0e3144d0814c14da21`.

O resumo do piloto exige que cada perna tenha a quantidade esperada de fluxos RTP, identificados por porta e SSRC. A fixture usa pacotes de áudio de 20 ms, 160 bytes em PCMA e 20 em G.729. Cada fluxo deve apresentar pelo menos 95 pacotes válidos numa extensão de até 100 posições de sequência. O oráculo recusa repetição, inversão, cabeçalho sem áudio, tamanho incompatível e timestamp fora da cadência de 20 ms. O soak longo sem PCAP mantém o resumo SIPp por perna.

O replay do PCAP arquivado `fdac808e8fa8d1dbffa19bfecab4c6333c66bfb4c35f0c81175c7e7a86099e6b` confirmou 240 fluxos por perna, com 100 pacotes por fluxo e 24.000 RTP por perna. O índice `LuminorP7Recovery:/root/luminor-p7/soak-flow-coverage.qZfEOD/validated.sha256` tem SHA-256 `d63149356443928ddd46a46206c75629388f59d51098c114bd8a729d7d766ab8`. A suíte Linux passou 28 testes, incluindo a virada de sequência e timestamp, fluxo incompleto, duplicação e cadência divergente.


## Piloto ao vivo com os dois launchers

Em 28/12/2026 UTC, os launchers de SBC e gerador da revisão `d169fdc1` passaram no mesmo host Docker, em contêineres separados, rede interna e reserva exclusiva da bancada. O volume histórico `luminor-ngfix-assets` foi montado em leitura. A tentativa anterior parou antes de iniciar o SBC, porque `sipp -v` do SIPp 3.7.3 da imagem `luminor-sbc-lab:candidate-20261129` retornou 99 após exibir a versão. O runner local passou a aceitar esse retorno somente com a versão esperada e conferiu os hashes dos dois binários antes da repetição.

Foram ofertados 4 CPS de Bridge PCMA e 4 CPS de PCMA ↔ G.729 durante 60 s. Os dois contêineres saíram com código zero. O SIPp contou 240 chamadas em cada classe, sem falhas ou retransmissões. Cada uma das quatro pernas teve 240 fluxos, com 100 pacotes RTP por fluxo. A captura registrou 197.280 pacotes e zero descartes do kernel. O verificador aprovou 10 de 10 janelas de tom em cada perna. O supervisor registrou `drained`, 64 s observados, zero erros NG e zero sessões na consulta final. O pico amostrado foi de 28 sessões e 363.212.800 bytes de memória no cgroup do SBC. As quatro amostras mostraram zero OOM e zero throttling.

O manifesto `LuminorP7Recovery:/root/luminor-p7/soak-headless-pilot.ftqWMw/validated.sha256` foi conferido com `sha256sum --strict --quiet -c validated.sha256` e tem SHA-256 `445d23540cc806fd6cfd9106e81bb86e872d9db53b1b92a48084b01c08625a65`. O PCAP tem SHA-256 `5cd380beb230383774316a8a7cf0f0e83ca0c77dd76377f70b5890b6fa1258c1`. O manifesto inclui versões e hashes do runtime, resumos dos dois launchers, logs, amostras e relatório de tons.

O escopo aprovado é o piloto funcional no runtime histórico. A campanha de 72 horas requer reserva de bancada, gerador em outro host e espaço para os artefatos. A prova P7 externa segue condicionada a ext4 dedicado. QG7 requer séries comparáveis no hardware de referência.


## Endereços configuráveis na bancada

Defina o mesmo mapa IPv4 nos dois launchers com `SOAK_SBC_IP`, `SOAK_UAC_IP`, `SOAK_BRIDGE_UAS_IP` e `SOAK_TRANSCODE_UAS_IP`. Os defaults são `192.168.56.20`, `192.168.56.10`, `192.168.56.30` e `192.168.56.31`. As quatro funções precisam de endereços distintos. O IPv4 do SBC alimenta o filtro RTP da captura. Exporte o mesmo mapa ao reaplicar o verificador de tons. Registre o mapa usado junto aos artefatos.

No gerador, `SOAK_GENERATOR_INTERFACE` seleciona a interface de captura e dos aliases UAS, com default `eth0`. O IP UAC precisa estar configurado e roteado no enlace reservado antes de iniciar. Use `SOAK_UAS_PRECONFIGURED=1` quando os IPs UAS já estiverem na interface. O launcher confirma a presença dos dois. O comportamento padrão adiciona os aliases /32 na interface do contêiner de bancada. O IP do SBC precisa estar vinculado à interface privada desse host.

O piloto em dois contêineres repetiu a oferta de 4 CPS por classe por 60 s em uma rede interna `172.29.211.0/24`, com os quatro endereços terminados em .20, .10, .30 e .31. Os launchers saíram com zero e a drenagem foi observada aos 64 s. As 480 chamadas completaram sem falhas ou retransmissões. Cada perna teve 240 fluxos de 100 RTP e o verificador confirmou 40 de 40 janelas de tom. O `tshark` confirmou 480 INVITEs e 48.000 datagramas de mídia de `172.29.211.10` para `172.29.211.20`. A captura registrou zero descartes e a consulta NG final retornou zero sessões.

Em Debian offline, `PYTHONPATH=/lab python3 -B -m unittest discover -s /lab/soak` passou 30 testes. As regressões novas verificam os argumentos das quatro pernas com IPs preparados e a recusa de IP duplicado antes do SIPp. A revisão independente conferiu a compatibilidade dos defaults e a substituição dos endereços na configuração. O manifesto verificado `LuminorP7Recovery:/root/luminor-p7/soak-topology-pilot.ry0uCp/validated.sha256` tem SHA-256 `9c994b49b6f94ca91c71e281a1df2ee6a2f23de9222fa85eaf2237805fea0cb5`. O PCAP tem SHA-256 `2fd5d96a548c71824a6198ff57f6a04629795feffaba4504ada4cebc6cd85afd`.

O piloto usou os volumes locais de estado. A prova entre hosts requer a entrega de `sbc-ready` e `sbc-failed.exit` ao gerador e, no retorno, do resumo e timestamps antes de publicar `run-exit-code.txt` para o SBC. O próximo ensaio deve verificar a ordem de publicação e a interrupção coordenada antes de reservar as 72 horas.

## Repasse de estado com diretórios independentes

Os launchers continuam sendo a fonte de estado. O repasse usa dois fluxos de texto independentes, com os comandos `send` e `receive` de `lab/soak/soak_status_relay.py`. O sentido SBC → gerador entrega prontidão e falha. A confirmação normal desse sentido depende de `sbc-run-exit-code.txt`, publicado pelo launcher após recolher os filhos. A falha publicada em `sbc-failed.exit` pode ser entregue antes da limpeza. A revisão identificou que o relatório `soak-result.json` sai antes da arbitragem de encerramento do launcher. A regressão com relatório aprovado seguido de código 124 verifica que o relay aguarda a decisão do launcher.

No sentido gerador → SBC, o relay só lê os arquivos depois de aparecer `run-exit-code.txt` na origem. O receptor instala horários e resumo por rename no filesystem de destino e publica o código por último. Para código zero, os três arquivos precisam estar presentes. Uma falha do gerador pode chegar sem resumo ou horário final. Um registro truncado ou uma desconexão retorna erro de transporte ao controlador. A reentrega aceita arquivos idênticos e recusa conflitos. Use diretórios exclusivos por execução e um receptor ativo por diretório.

Para o piloto entre hosts, use os comandos pelos canais SSH administrativos existentes. Cada ponta monta seu diretório de evidência em `/evidence`. O SBC monta a caixa de entrada em `/generator-results` em leitura. O gerador monta sua caixa de entrada em leitura e aponta `SOAK_SBC_RESULTS` para ela. Inicie os dois fluxos antes do SBC e só inicie o gerador quando sua caixa de entrada receber `sbc-ready` sem o marcador de falha. Confira o retorno dos dois fluxos, os códigos reais dos launchers e a drenagem NG.

Fixe um prazo externo para cada pipeline inteiro, incluindo startup, envio dos resultados e drenagem. O argumento `--timeout` do emissor limita a espera em disco. O prazo externo também cobre a leitura ou escrita bloqueada no canal. O runner do piloto usou `timeout 170s` nos pipelines e `--timeout 155` nos emissores. Um canal aberto sem bytes atingiu o prazo de controle de 2 s, retornou 124, encerrou os dois processos e deixou `run-exit-code.txt` ausente.

A suíte Debian offline passou 39 testes, incluindo falha do launcher após relatório aprovado, interrupção durante a cópia, reenvio idêntico, conflito, registro truncado e parada dos quatro processos SIPp simulados quando a falha do SBC chegou pelo fluxo.

A repetição ao vivo usou dois contêineres na rede alternativa do mesmo host. A caixa de entrada de cada ponta recebeu arquivos exclusivamente do relay local. As 480 chamadas passaram sem falhas ou retransmissões, as quatro pernas tiveram 240 fluxos de 100 pacotes, os tons passaram nas 40 janelas e a captura registrou zero descartes. Em 64 s observados houve drenagem a zero. O resumo, os dois timestamps e o código do gerador coincidiram byte a byte com a caixa de entrada do SBC. Os dois pipelines, os dois launchers e o marcador terminal do SBC retornaram zero. O manifesto verificado `LuminorP7Recovery:/root/luminor-p7/soak-status-pilot.sW3sG7/validated.sha256` tem SHA-256 `81832207697876bf45ab165d3b4f64874ca6a01145826f8926438a6da9bb202a` e o PCAP tem SHA-256 `107b947751609bb6420cf99d4061e12f65fee44b5499a6d2df19745c67c13500`. O próximo gate usa o repasse por SSH e um enlace SIP/RTP privado entre hosts distintos antes da janela de 72 horas.


## Preflight SSH entre hosts

Em 28/12/2026, `python -B lab/soak/verify-soak-status-ssh.py luminor-hostinger-vps luminor-sbc-lab` passou pelo SSH cadastrado, em BatchMode e sob a trava exclusiva da Lightsail. O preflight abriu um diretório temporário por ponta e usou os fluxos do relay versionado. No caso normal, o gerador recebeu prontidão, a Hostinger recebeu os dois horários e o resumo sintético e os dois papéis confirmaram a conclusão. No controle de falha, a Lightsail recebeu o código 124 do SBC e a Hostinger recebeu o código 75 do gerador sem um resumo. As quatro confirmações foram verificadas no controlador. O ensaio abriu somente os canais SSH e a suíte Debian offline repetiu as 39 regressões.

O inventário em leitura encontrou 4 CPUs, 16.381.236 KiB de RAM e 4.276.456 KiB livres na Hostinger, e 2 CPUs, 962.276 KiB de RAM e 2.155.372 KiB livres na Lightsail. Docker, OpenSIPS e RTPengine estavam ausentes no PATH dos dois hosts. SIPp, FFmpeg e tcpdump estavam disponíveis na Lightsail. A consulta encontrou zero interfaces WireGuard no namespace raiz e zero namespaces nomeados nas duas pontas. O launcher atual do SBC exige pelo menos 8 CPUs e o volume do runtime de contêiner. O piloto SIP/RTP externo ainda precisa de um host SBC compatível, do runtime pareado e de um enlace privado preparado. O ponto dedicado `/var/lib/luminor-observability` seguia ausente na Lightsail, cujo `/var/lib` continuava no ext4 `259:4` da raiz.

O arquivo de evidências `.worktrees/p5-sip-prototype-input/soak-ssh-preflight-20261228T030312Z/SHA256SUMS` foi conferido e tem SHA-256 `81c9e4679b8a5c90fee70154676726278e6dcba290933886131d1d276cdd2692`. Ele inclui o resultado JSON, os inventários e as fontes exatas usadas na rodada. O piloto com mídia e a janela de 72 horas seguem pendentes.
