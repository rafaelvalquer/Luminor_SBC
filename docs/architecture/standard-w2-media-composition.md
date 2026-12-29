# Composição da mídia Standard e W2

Proposta para a candidata seguinte à W2 v5. A [prova atual](../installation/v0.1.0-qualification-report.md#protótipo-standard-e-w2-no-mesmo-opensips) cobre uma renegociação SRTP no protótipo e parte da regressão W2. A instalação da composição ainda precisa ser qualificada.

## Seleção e propriedade da sessão

O OpenSIPS seleciona o modo pela política compilada do diálogo antes de abrir a sessão NG. A decisão usa as exigências das pernas seguras, a admissão direcional e as conversões permitidas. O compilador só admite uma rota com alternativas quando o mesmo modo satisfaz todas as tentativas. Migrar um diálogo entre modos exigiria um novo contrato de encerramento e propriedade por tentativa.

O contexto da sessão mantém modo, set, nó e identidade técnica a partir da primeira oferta, inclusive em respostas, reofertas e encerramento. Uma tentativa anterior precisa passar pelo seu próprio encerramento antes de descartar a referência ao relay. A indisponibilidade do nó produz rejeição controlada para a operação que precisa dele. O relay que permanece saudável continua atendendo os diálogos que possui.

### Compilação do rascunho

`--w2-standard-draft` emite o artefato de laboratório com `--negotiated-v5` e `--ng-context-identity`. A seleção usa o perfil efetivo após o roteamento. Perfis com uma ou duas pernas SDES pedem Standard e precisam declarar os codecs, mantendo o áudio e o DTMF em passagem direta. Perfis RTP preservam W2 para a transcodificação. O retry aciona o relay pelo contexto B2B com set fixado. O marcador `w2-standard-affinity-v1` exige suporte no launcher e nos módulos, ainda pendente no pacote distribuído. As provas em VM precisam cobrir mídia mista e retry por 503 no set original.

A fixture `LuminorP7Recovery:/root/luminor-p7/v010-w2-standard-compiled-profile.yzDds0T9` aplica o renderizador do compilador a partir do perfil publicado e prepara a validação com `opensips -C` e os módulos v3. O índice de scripts tem SHA-256 `80cd9f748cabed80cf67e8e5877f31d36907017c85cd02959a8252f9c980485b`. A VM aguarda a prova de rollback na fila do Ryzen.

## Instalação

O RTPengine oferece sets de forma nativa no OpenSIPS. Propõe-se usar o set padrão para W2 e um set dedicado para Standard, com dois processos do mesmo executável verificado. O daemon W2 exige geração nas ofertas e respostas com admissão direcional. O PREPARE diferido atual atende RTP/AVP e recusa SDES. O daemon Standard usa as operações NG de oferta e resposta para SDES-SRTP, com restrições de codec que impeçam o acesso à transcodificação sujeita à admissão W2. Usar um único daemon exigiria um novo contrato entre admissão e negociação segura, incluindo o ciclo de vida do PREPARE.

Cada processo precisa de unidade própria, configuração verificada, endpoint NG exclusivo em loopback e faixa RTP sem sobreposição. A composição inicial deve provar o caminho USERSPACE existente. O launcher e o instalador precisam verificar manifesto e par de engines antes de ativar os serviços. A prontidão de cada unidade deve vincular o `pong` ao socket do `MAINPID` esperado, seguindo o padrão já usado na unidade de comparação local. O instalador deve verificar a união das duas faixas RTP autorizadas. A faixa de laboratório 20200–20399 está dentro da faixa primária padrão 10000–39999 e exige reserva em outra faixa ou redimensionamento comprovado. As duas portas NG permanecem excluídas da exposição remota.

O Node Agent consulta os dois endpoints quando a composição está ativa, mantém os contadores separados e reporta indisponibilidade de cada relay. A verificação pelo NG complementa o estado das unidades no systemd. O coletor do histórico operacional precisa identificar a unidade e a invocação de cada relay para registrar quedas e reinícios independentes.

Usar dependências de ativação e ordem (`Wants=` e `After=`) e verificar a prontidão dos dois relays na partida da composição. Uma parada posterior de mídia deve preservar a sinalização para o outro relay. O teste deve cobrir a configuração atual de dependências da unidade de sinalização e repetir a falha nos dois sentidos.

O Routing Trace deve registrar o modo efetivo escolhido para o diálogo. O identificador do set pode coincidir com um valor usado na comparação RC.2. O histórico de qualidade deve indicar indisponibilidade quando só houver evidência RTCP no fio. Ladder, CDR e Routing Trace continuam obrigatórios nesse caso. Para publicar qualidade medida por tentativa Standard, a correlação precisa provar sessão, perna, fonte, SSRC e intervalo diante de reoferta e failover. A captura Standard precisa de identidade distinta antes de entrar no coletor. As janelas W2 permanecem vinculadas ao relay e à tentativa que as produziram.

## Gates da candidata instalada

| Gate | Evidência exigida |
| --- | --- |
| QG1, QG2 | Compilador e runtime aplicam a mesma política por diálogo. Rejeitar perfis sem modo comum e conferir modo, sessão e tentativa no Routing Trace. |
| QG3 | Mídia bilateral e RTCP, reofertas SRTP com portas estáveis e alteradas, controle W2 com quotas e teardown no set original. Conferir correlação da qualidade registrada e ausência de atribuição cruzada. |
| QG4, QG5 | Revisão de referências e concorrência no módulo C. Na mesma instância, chamadas simultâneas mantêm afinidade. A limpeza de primeira oferta Standard com resposta perdida usa a identidade original e libera a sessão. |
| QG6 | NG exclusivamente local, faixas distintas, restrições de codec no ramo Standard, proteção contra open relay e preservação das regras de rede do host. |
| QG7 | A instalação funcional identifica os dois relays e mantém as referências de capacidade separadas por topologia. A prova de capacidade usa bancada própria. |
| QG8 | Instalação limpa, reboot, publicação, rollback e restauração. O backup inclui as duas configurações, ou a entrada autenticada para regenerá-las, e as opções de serviço. A falha ou reinício independente de um relay aparece no histórico, e uma chamada no outro mantém mídia e termina normalmente. |
| QG9, QG10 | Revisão independente do contrato, builds identificadas no manifesto, verificação das unidades, e prova da composição pelo pacote instalado. |

## Prova local de prontidão NG

No Debian 13 WSL, o ELF RTPengine W2 v5 `aaffb58e` abriu NG no loopback de um namespace privado. O daemon e a sonda rodaram como processos distintos com o mesmo UID sem privilégios, sem capacidades ambient e com `no-new-privs`. `python3 -B lab/rtpengine_ng.py --owner-pid PID --port PORTA ping` devolveu `pong` nas portas 2223 e 2224 em duas partidas. Em cada rodada, a mesma sonda recusou o PID de um terceiro processo com o daemon ativo e aceitou novamente o PID correto. Os logs do daemon e dos dois negativos estão em `LuminorP7Recovery:/tmp/luminor-ng-startup.zOC5btTD`. `python3 -B lab/test_media_forwarding.py -v` aprovou nove testes, incluindo socket conectado, troca de inode durante o ping e PID sem propriedade do socket.

A revisão exige repetir o controle no `ExecStartPost` com o `MAINPID` antes e depois do reinício da unidade. A primeira fixture offline em `LuminorP7Recovery:/root/luminor-p7/v010-rtpengine-ng-systemd.n5jxAYvo` usou o instalador W2 v5 e preparou um drop-in na VM para conferir duas invocações e recusar o PID de um processo irmão enquanto o daemon responde. O índice `source.sha256` conferiu e tem SHA-256 `6d6a3cec47a923a524f40b9720c7aea9918bbbd0fdccab81d8967a848fa58efa`.

A primeira VM instalou a W2 v5 e parou ao conferir a identidade da unidade. O drop-in instalado de captura RTCP define `DynamicUser=no` e `User=luminor-rtpengine-hep`. O `ExecStartPost` novo ainda não havia sido executado. O índice da execução em `evidence.kqNfQP` conferiu com SHA-256 `ace80b1ab8937bd9224d1adefb864fa638e0c4f9827b3c26e7721010aba65eed`. A fixture corrigida mantém a conta fixa na W2 e usa `DynamicUser=yes` em uma unidade de bancada Standard. Ela testa duas invocações por unidade, a recusa de PID alheio e a identidade da outra unidade durante cada reinício. Os scripts estão em `LuminorP7Recovery:/root/luminor-p7/v010-rtpengine-ng-systemd-r2.BtzjLxOf`, com índice `8035ccfe4195b25b2e14c1294d04724e41c4d076bafddf8bde1d04b6a87678b3`.

A R2 terminou com `NG_SYSTEMD_FIXTURE=PASS`. Duas invocações por unidade passaram em `ExecStartPost` e recusaram o PID de outro processo. Em cada reinício, a outra unidade conservou seu PID. O índice da execução `evidence.mpqBHa` conferiu com SHA-256 `ec90cab33f61390e2abd07fa614cedf1a75c23e3da299e120afdf3f4269b3fbc`.

O pacote pareado inclui o serviço Standard sob `DynamicUser` e um drop-in de prontidão do serviço W2 que verifica o `MAINPID`. A partida Standard verifica o manifesto dos três pacotes, valida os dois arquivos de configuração, passa ao daemon somente as opções Standard aceitas e recusa o ambiente de captura W2. A ativação depende da instalação e da seleção Standard no OpenSIPS. O pacote pareado de bancada, SHA-256 `6dd34454f6218c2b4e9c60feb7f27c983ba4755132e997daebd949152e11df82`, preservou o manifesto dos motores e o serviço primário original. O pacote de controle trouxe o serviço primário original sem o drop-in e sem o serviço Standard. Ambos estão em `LuminorP7Recovery:/var/tmp/luminor-ng-unit-package-final.V81fDdTY`. A primeira prova foi preparada em `LuminorP7Recovery:/root/luminor-p7/v010-rtpengine-ng-packaged.vOqy4PYx`, com índice `057b107022a2df41648e87222631b9324de702198fab09bf2c85065136893b16`.

A VM instalou o `.deb` e confirmou o manifesto. O serviço Standard parou antes de iniciar o daemon porque a fixture criou seu arquivo com modo `0600` sob root. O índice `evidence.S1obmf/SHA256SUMS` conferiu com digest `c1a303ac426125d894e5da15ce690cd6fc1093ac45609dec43339df0dcde84ed`. O arquivo Standard deve ser instalado com modo `0644`, contendo somente as opções de mídia aceitas pelo preflight, para leitura pelo usuário dinâmico. A R2 usa o mesmo `.deb`, registra os modos dos arquivos e está na fila em `LuminorP7Recovery:/root/luminor-p7/v010-rtpengine-ng-packaged-r2.INVqlPUB`, índice `ab138b23e007bd2d09e458bfdcf8f2e884feb16b43ec84dfd863323e745cedd7`.

## Preflight das configurações RTPengine

`python3 -B installer/rtpengine-runtime.py --check-standard-pair rtpengine-standard.conf rtpengine.conf` lê as duas configurações e retorna `media_bind`, `w2_rtp` e `standard_rtp`. O controle exige a admissão W2, NG local em portas distintas, um IPv4 de mídia comum, faixas disjuntas com pares RTP/RTCP suficientes e um conjunto restrito de opções no Standard. Na mesma chamada, `--signaling-config opensips.cfg` verifica os sockets do artefato compilado e devolve `sip_listeners` para o firewall. A checagem de conflitos usa o endereço do socket local e distingue UDP, TCP e TLS. O instalador dual ainda deve verificar se os endereços estão configurados no host. O valor de `delete-delay` segue a configuração efetiva do daemon.

Em Debian 13 WSL, o preflight leu a configuração W2 da fixture R4 e a configuração Standard de bancada. O gerador recebeu do JSON as faixas `20000-20199` e `20200-20399`. Dois processos do ELF W2 v5 `aaffb58e`, em um namespace isolado e com UID sem privilégios, leram aqueles arquivos e retornaram `pong` com os PIDs esperados. `ss` confirmou apenas `127.0.0.1:2223` e `127.0.0.1:2224`. Onze regressões passaram, incluindo faixas sobrepostas e insuficientes, diretiva duplicada, opção inesperada e endereço incompatível.

Os artefatos estão em `LuminorP7Recovery:/var/tmp/luminor-dual-preflight.jaRaEJT5`. O SHA-256 de `resources.json` é `61e80b408b7e397c211f3719de502d18ee75e67e28b002a55abe1071c2e75645`, o de `dual.nft` é `715c1b7706a96dfd1d522059d9bf3c273708b620734f81984d4141f01822c241` e o de `actual-ng-listeners.txt` é `62c3e52fac279b97a0fb566d2c38e23a1c42768de510b4e92eac14d35b601a37`. A prova local cobre configuração e abertura dos sockets. Chamadas, reinício de unidade e restore pertencem aos gates instalados.

O perfil da fixture R4 foi compilado em Debian 13 e o preflight devolveu `udp:192.168.56.20:5060` com as duas faixas RTP. O JSON alimentou o gerador nftables. Um controle colocou o mesmo bind SIP na porta 20200 e o preflight recusou a colisão sem produzir inventário. A suíte também cobriu TLS na mesma faixa numérica, UDP em outro IP, NG reservado, alias inválido e inclusão de arquivo externo. Em `LuminorP7Recovery:/var/tmp/luminor-dual-signaling.sZhWp7zj`, o `opensips.cfg` tem SHA-256 `f2d2b13b2bed7e91547fb0cec3918430863281f93bcda320dd9665b78952d1b3` e `resources.json` tem `35b8db9997137d153e449287d92057d560cc34731a300d8c2b5edaa0b8534769`.
