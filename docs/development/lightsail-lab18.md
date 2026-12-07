# Regressões das engines na Lightsail

Em 30/11/2026 foi validado o acesso via `ssh -o BatchMode=yes luminor-sbc-lab` com sudo sem senha. A VM usa Debian 13.7 amd64, kernel `6.12.116+deb13-cloud-amd64`, 2 vCPUs, 939 MiB de RAM e disco de 40 GB. Foram usados os [três pacotes pré-compilados lab18.1](media-p2.md#instalação-e-confirmação-da-filtragem-estrita), OpenSIPS 3.6.10-1 e `rtpengine-daemon` e `rtpengine-kernel-dkms` 12.5.1.31-1. A swap temporária de 2 GiB foi removida após a compilação DKMS. Os resultados são funcionais.

As suítes adquiriram a trava `~/luminor-lab/aws-suite.lock`. As chamadas ocorreram em namespaces isolados. As rotas padrão, a saída de `nft list ruleset` e a de `iptables-save` do host conferiram antes e depois. As unidades padrão dos fornecedores ficaram mascaradas. Ao fim, nenhum namespace de teste, tabela de kernel ou listener SIP, RTP ou NG permaneceu ativo. Os registros estão em `~/luminor-lab/evidence/`.

## Encaminhamento e filtragem

Na oferta sem telephone-event, cada origem enviou sete pacotes PT101. Nenhum chegou aos destinos. Cada destino recebeu 200 pacotes PCMA e a tabela 42 confirmou 200 pacotes PT8 em cada perna. NG listou zero sessões após BYE e a tabela ficou vazia.

Na oferta inicial com telephone-event, os sete pacotes de evento de cada direção chegaram ao destino. O re-INVITE iniciado pelo chamador retirou PT101 do SDP das duas pernas e recebeu 200 e ACK em ambas. A nova emissão de sete pacotes PT101 por origem chegou ao SBC e foi descartada antes dos destinos. Em cada trecho, antes e depois do re-INVITE, os dois endpoints receberam 200 pacotes PCMA sem duplicatas ou lacunas e os tons foram aprovados em 20/20 janelas. Os contadores PT8 do kernel passaram de 200 para 400 nas duas pernas e o RTPengine confirmou a política nas quatro solicitações NG de oferta ou resposta. O BYE esvaziou a lista NG e a tabela de kernel.

A retirada de PT101 também passou na VM em userspace com SIP/TCP e em contêiner com SIP/UDP. No controle em contêiner com a filtragem desativada, os sete pacotes PT101 de cada origem passaram após a retirada do SDP. O verificador recusou esse resultado.

```bash
sudo env LUMINOR_LAB_COLLECT_BASELINE=0 LUMINOR_LAB_P1_NUMBER=7000 \
  LUMINOR_LAB_P2_DTMF=keep LUMINOR_LAB_P2_STRICT_PAYLOADS=1 \
  LUMINOR_LAB_P2_WITHDRAW_EVENT=1 LUMINOR_LAB_TEST_KERNEL=1 \
  LUMINOR_LAB_MODULE_DIR="$HOME/luminor-lab/modules" \
  bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-withdraw-kernel
```

### Retirada de PT101 iniciada pelo tronco

Use o mesmo comando de retirada, acrescentando `LUMINOR_LAB_P2_DTMF_REINVITE_FROM=callee`. O cenário mantém o padrão pelo chamador quando a variável está ausente. O verificador exige a direção correta nos dois diálogos, o 200 e ACK de cada INVITE, a presença de `telephone-event` somente na oferta e resposta iniciais e o BYE final.

Em contêiner, a retirada pelo tronco passou com RTPengine lab25.2. As duas capturas em direções opostas foram rejeitadas quando o verificador recebeu o iniciador errado. Com a política de filtragem desativada, os sete pacotes PT101 por origem chegaram aos destinos depois da retirada e o verificador recusou o caso. O controle de DTMF misto preservou INFO e RFC 4733 e aprovou a recusa 488 seguida de renegociação compatível.

As duas primeiras tentativas Lightsail interromperam a observação do kernel na chamada de controle. A primeira fez a segunda consulta NG depois do BYE. A segunda coletou a amostra inicial enquanto o re-INVITE recriava os fluxos. O cenário agora reserva intervalos para observar os contadores com a chamada ativa, fora da transição. A asserção exige PT8 com 200 pacotes por fluxo antes e 400 após, quando o caso usa kernel.

A repetição na Lightsail usou OpenSIPS 3.6.10-1, daemon lab18.1 e DKMS 12.5.1.31-1. Passaram o tronco com SIP/TCP em userspace, o tronco com SIP/UDP em kernel e o controle do chamador com SIP/UDP em kernel. Nos três casos, os sete eventos PT101 por origem chegaram antes da retirada e zero foram entregues depois. Cada ponta recebeu 200 PCMA em cada trecho, sem duplicatas ou amostras ausentes. O kernel registrou 200 → 400 pacotes PT8 em ambos os fluxos nos dois casos. Cada chamada registrou quatro confirmações NG e terminou com zero sessões. As tabelas de kernel foram removidas, os snapshots do host conferiram e o Alpha permaneceu em HTTP 200.

| Captura em `~/luminor-lab/packages/p2-withdraw-callee-2c8163e/verified.OlAiPQMx` | SHA-256 |
| --- | --- |
| `callee-userspace/call.pcap` | `f004508f2ef5f5a75a458bfae16dc2d425080d37ee7d7e534961dc33031e738e` |
| `callee-kernel/call.pcap` | `643765898ffa341b559d333f5bbd30274879f1a9e9b04eb918af4f205dbc90b3` |
| `caller-kernel/call.pcap` | `6e4cd041fe75236c72507ea6a2689ee2b93853e56eaecd10dbfa73ee4e9eaccb` |

### Retirada de PT101 com SDES nas duas pernas

Execute `LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE=reverse-withdraw bash lab/run-p1-tls-isolated.sh "$out" sdes-both` em fila exclusiva. O cenário negocia PT101 no INVITE inicial e o retira no re-INVITE enviado pelo tronco. Os endpoints exigem SDP sem PT101 nas duas pernas após a troca, ACK no diálogo e áudio PCMA autenticado. A captura verifica os sete números de sequência emitidos por ponta em cada fase. O verificador associa cada resposta NG ao cookie do pedido, ao comando e à mesma sessão do relay.

Passaram o contêiner com lab25.2 e a Lightsail com lab18.1, OpenSIPS 3.6.10-1 e TLS 1.3. Cada ponta enviou sete eventos antes e sete depois. Recebeu sete antes e zero depois. Foram autenticados 200 PCMA por ponta antes e após a renegociação, com 20 de 20 janelas de tom nos quatro trechos. As duas ofertas e as duas respostas ao NG confirmaram a política. O BYE deixou zero sessões. Na VM, interfaces, rota, listeners, regras de firewall e PIDs conferiram, a fila foi liberada e o Alpha respondeu HTTP 200. A verificação adicional consultou o arquivo NG no diretório da suíte após o coletor externo procurar no subdiretório errado. O ensaio usou o perfil padrão em userspace.

No controle do contêiner com o filtro desativado, cada receptor autenticou sete eventos pós-retirada e a fixture recusou o resultado. O controle de DTMF misto com re-INVITE e troca de porta também passou.

| Captura | SHA-256 |
| --- | --- |
| `~/luminor-lab/packages/p2-sdes-withdraw-7151f58/verified.nfp4vtrp/withdraw/call/call.pcap` | `8cf72d82ef597342a15eb33392515201c3f275e7bc10f522aaedec9023da9057` |
| Contêiner `/var/tmp/luminor-sdes-withdraw.5S6y3TOm/verified/call/call.pcap` | `448629031f94b3daccb7d3cde277b1e65968e6bb3c88cfb20cefcbc29762cfe6` |
| Controle sem filtro no contêiner `/var/tmp/luminor-sdes-withdraw.5S6y3TOm/unfiltered/call/call.pcap` | `c86c103a2538d5cc0d0b093a0c8baf95fa6da567689e8ee3ba0ef6f8bdd717db` |

## Systemd e demais regressões

O instalador standalone recusou os 939 MiB pelo mínimo de 3.800 MiB de RAM utilizável. O modo de bancada `LUMINOR_LAB_P3_SERVICES_ONLY=1` instalou diretamente o pacote de configuração verificado e iniciou as duas unidades via systemd com `NetworkNamespacePath`. Cada processo usou o namespace dedicado e o PID de mídia executou o daemon Luminor. Uma chamada em userspace completou INVITE, ACK e BYE com 200 pacotes PCMA sem lacunas por ponta. O ensaio desligou as unidades. Uma unidade transitória com `DynamicUser=yes` e capabilities vazias recusou KERNEL porque `/proc/rtpengine/control` não era gravável.

A fila também aprovou SIP/TLS 1.3, RTP simétrico atrás de NAT, SDES atrás de NAT com re-INVITE do tronco e mudança de porta e chaves, conversão PCMA ↔ G.729, DTMF misto com re-INVITE e failover com reancoragem. O primeiro ensaio SDES parou sem o pacote `python3-pylibsrtp` e a primeira tentativa G.729 parou sem o comando `cc`. Os dois foram repetidos com as dependências instaladas.

| Captura em `~/luminor-lab/evidence/` | SHA-256 |
| --- | --- |
| `lab18.1-verified/withdraw-kernel-udp/call.pcap` | `a8163f121a17e01960dafa7359c27de639af797d809681b11daead77d8610cee` |
| `lab18.1-verified/strip-kernel-udp/call.pcap` | `19401b15c20fcfb68f0446292901656002880193e2182dec01bdd5054da00830` |
| `lab18.1-verified/withdraw-userspace-tcp/call.pcap` | `8a5d85b2abb921fbaf227b639e55c9a6e3708c83aba5150c03693b8a5d620810` |
| `lab18.1-verified/nat-sdes-reverse/sbc.pcap` | `1d5df9c067d968b6dd01d744e28ba1aa73ad58116f59c5ae56b6c2c7374719f4` |
| `lab18.1-verified/recode-g729/call.pcap` | `8da5b7ef108d1c6f73ef8fb080225911a13550242da4d55091f000ce030d2fc6` |
| `p3-services-lab18.1/call/call.pcap` | `c4eed357aef41eac2e3a0b5b5dc38e6049e6163d13b1e4d9fe2a94ffddcbe51b` |

Os contadores e os resultados por cenário ficam junto aos PCAPs. O controle negativo do contêiner está em `/var/tmp/luminor-dtmf-withdraw-control/`, com PCAP SHA-256 `45d6ef440cf099c2521094b3f9fe226cfbddfd1271e4967214b54df890230ef9`.

## Encaminhamento em kernel sob systemd

No Debian 13.7, o grupo `rtpengine` permitiu escrever em `/proc/rtpengine/control`. A consulta nftables só passou com `CAP_NET_ADMIN`. O pacote de configuração lab19 distribui um drop-in opt-in para a consulta. O inicializador e a linha de prontidão usam `setpriv` para descartar as capabilities ambientais e herdáveis antes de executar o daemon e a sonda NG.

O verificador `lab/verify-p3-kernel-systemd.sh` extraiu o pacote de configuração lab19 e executou sua unidade com o daemon instalado lab18.1 em um namespace sem rota padrão. O pacote instalado e a configuração persistente da VM foram preservados.

- Sem regra no namespace, KERNEL recusou a inicialização. AUTO completou a chamada em userspace.
- Com a regra IPv4 e tabela 42, a unidade iniciou em KERNEL. Durante a chamada, a tabela mostrou 198 pacotes PCMA por fluxo e os marcadores NG registraram pacotes do kernel nas duas pernas. Cada ponta recebeu 200 pacotes PCMA sem lacunas no PCAP completo e os dois tons passaram.
- O processo manteve UID dinâmico, o grupo suplementar `rtpengine`, `NoNewPrivs=1` e `CapInh`, `CapPrm`, `CapEff` e `CapAmb` zeradas. A lista NG e os fluxos ficaram vazios após BYE. A tabela foi liberada ao parar o serviço e as regras permaneceram idênticas, exceto pelos contadores.

| Artefato | SHA-256 |
| --- | --- |
| `packages/luminor-sbc-config_0.1.0-lab19_all.deb` | `476883c66b991a62ef31a638fcbbd03353b856923202dd9e14f74ce22ada1fd2` |
| `evidence/kernel-systemd-lab19/AUTO-call/call.pcap` | `e069981e1320a175cbc21e68f77212f25d024816f1d4d61caef57149bc7f742f` |
| `evidence/kernel-systemd-lab19/KERNEL-call/call.pcap` | `ab13011c23fbc3b3d9f25c01cc0fba266fbdda142fdd35f65b99b770af4822f9` |

A repetição em `evidence/kernel-systemd-lab19-verified/` confirmou as quatro extrações sem perdas nem duplicatas. O PCAP KERNEL dessa execução tem SHA-256 `78d721893d11fbb48bf20f26ea00f2f8a4ae0799d6975e563616ec0dd701beda`. O `nft list ruleset` listou a regra com aviso de decodificação do alvo XT. Os contadores do módulo e a consulta NG registraram o encaminhamento.

O teste de mídia em kernel complementa a filtragem estrita validada no runner lab18.1. A validação da instalação completa continua sujeita aos requisitos de produção do plano mestre.

## Admissão SIP e SDES direto

Com os módulos OpenSIPS e o RTPengine Luminor lab18.1 na Lightsail, o ensaio `P2-SIP-CAC-RECOVERY` manteve o limite global de uma sessão. O trunk secundário recebeu um único 503 e enviou ACK para o mesmo Call-ID e CSeq. O único INVITE no egresso pertencia à chamada original, que completou BYE com 200 pacotes PCMA em cada ponta e os tons esperados. O controle NG devolveu `load limit` durante a saturação.

O mesmo trunk secundário iniciou uma nova chamada após o BYE. O PCAP registrou dois diálogos correlacionados pelo cabeçalho `X-Luminor-Inbound-Call-ID`, ACK e BYE, 200 pacotes PCMA sem duplicatas ou lacunas por ponta e os tons em 20/20 janelas. A lista NG ficou vazia. O relay também aceitou uma nova oferta NG e a removeu em 8,02 s sem resposta. O teste cobre o limite global de sessões de mídia.

Para reproduzir, rode na bancada isolada `sudo env LUMINOR_LAB_COLLECT_BASELINE=0 LUMINOR_LAB_MODULE_DIR="$HOME/luminor-lab/modules" LUMINOR_LAB_P2_LIMITS=1 LUMINOR_LAB_P1_NUMBER=7000 bash lab/run-p0-isolated.sh pcma /var/tmp/p2-cac-recovery`. Os arquivos `sip-saturation-ack.tsv`, `sip-saturation-outbound.txt` e `cac-recovery/correlation.txt` registram a ordem do 503 e ACK, a única perna de saída antes da liberação e a correlação bem-sucedida depois.

Na rota direta SDES ↔ SDES, os dois endpoints autenticaram e decifraram 200 pacotes PCMA cada sobre SRTP. A oferta com RTP no ingresso e SDES no egresso também completou com os tons esperados. Uma oferta RTP/AVP no ingresso com SDES obrigatório recebeu 488 e ACK, sem tráfego de saída ou sessão NG. Em dois outros casos negativos, a resposta de saída com RTP/AVP ou chave inválida gerou 488 com ACK no chamador, ACK e BYE no tronco e lista NG vazia. Com NAT e o fluxo TLS original encerrado, a conexão alternativa recebeu 481 e não recebeu a oferta. O tronco confirmou o 503 sem SDP, e a sessão NG expirou.

| Captura em `~/luminor-lab/evidence/` | SHA-256 |
| --- | --- |
| `p2-cac-recovery-lab18/call.pcap` | `7e994b52f4ec1b947d62727d0065cd2cfa1ed115f1f5ed77a9a5895f39df2561` |
| `p2-cac-recovery-lab18/cac-recovery/call.pcap` | `63ebd3880f164840347b4e537d3c8d9905d42818107b57cab0fcd3887ae6408f` |
| `p2-sdes-direct-lab18/valid/call/call.pcap` | `98c764249e989bbc12c80d7c151a2e2ae4c876b560fcf1f0504e1596a2fac12c` |
| `p2-sdes-direct-lab18/rtp-sdes/call/call.pcap` | `a7fdd29082b08943dafead89a6646c5f6b5ddf58cdbffc5b1f6234278776c62c` |
| `p2-sdes-direct-lab18/plain/call/call.pcap` | `b56524325922985a3b3d17ef0a6a069f623235e3caef31b9a7d68f27ccd0ff4e` |
| `p2-sdes-direct-lab18/bad-key/call/call.pcap` | `d41b0f82c3fa704b6f341861946d18fe1526d850597ab414585652e04abb0aa5` |
| `p2-sdes-direct-lab18/offer-plain/rejected-offer.pcap` | `40d13e77caaf9b00b31993b16a15dbb58e192b77776962c3c8b8c65939a6aae8` |
| `p2-nat-flow-closed-lab18/sbc.pcap` | `28e46aa5ba6c4642041950b23102d410df0c582fc0f53fd245ae43d91a5c7d8b` |

### Liberação da vaga por CANCEL

Nos destinos 7000 e 7001, um INVITE ancorado ocupou a única sessão de mídia enquanto aguardava resposta definitiva. Durante a espera, o trunk secundário recebeu 503 e confirmou com ACK. A lista NG preservou a sessão original e apenas o INVITE original saiu para um tronco.

O CANCEL da sessão pendente recebeu 200. O INVITE recebeu 487, seguido de ACK nas duas pernas. A captura NG registrou `delete` com o identificador da sessão anterior e a resposta `ok` com o mesmo cookie. Nas duas execuções, a lista ficou vazia em 4 ms medidos desde o início do INVITE, com timeout de 60 s. Uma nova chamada do trunk secundário recebeu 200 pacotes PCMA sem duplicatas ou lacunas por ponta, completou BYE e voltou a deixar a lista NG vazia.

Para reproduzir no checkout da bancada, use `LUMINOR_LAB_P2_LIMITS=cancel`, `LUMINOR_LAB_COLLECT_BASELINE=0` e `LUMINOR_LAB_P1_NUMBER=7000` ou `7001` com `lab/run-p0-isolated.sh pcma` e um diretório novo. Use o mesmo diretório de módulos lab18.1 da seção anterior. As licenças e as versões das engines permanecem as mesmas. A regressão de liberação por BYE e oferta ociosa e a de CANCEL após failover também passaram na Lightsail.

| Captura em `~/luminor-lab/evidence/` | SHA-256 |
| --- | --- |
| `p2-cancel-lab18/cancel.pcap` | `e94214fbb2d32619dc11b3b9642023c50dfe7df9bae15eb0a7e1c490c91f5968` |
| `p2-cancel-lab18/cancel-recovery/call.pcap` | `0e52b6650c6b5f23e5dcd0bac78fabfa9e2431e63bc33e198f89901f69fd4778` |
| `p2-cancel-7001-lab18/cancel.pcap` | `446d279c695883c48b09e7bbe522c3a2e90382847f532f8e699113578f9d51f5` |
| `p2-cancel-7001-lab18/cancel-recovery/call.pcap` | `98ea9a51a8f517a8a91a211cd8dda737f2ca4cbd0b24ab870c59bc9b3b418402` |
| `p5-cancel-lab18-regression/call/call.pcap` | `2e83a07afc5cdec9ff15b5275df26fcb2660aa8411c008017d40017c7468a7f8` |

### CAPS por trunk de ingresso

O compilador habilitou o módulo nativo `ratelimit.so` do OpenSIPS 3.6.10-1 com dois CAPS para cada um dos dois trunks. Nas rotas 7000 e 7001, o trunk primário enviou dois INVITEs idênticos da primeira transação e um segundo INVITE distinto. As duas transações distintas passaram com apenas dois INVITEs de egresso. A terceira tentativa distinta recebeu 503 local, com ACK. O trunk secundário criou uma perna de saída na mesma janela e a lista NG voltou a ficar vazia após as respostas 486 dos destinos de teste.

Após a janela, uma chamada do trunk primário completou com 200 pacotes PCMA sem lacunas nem duplicatas nos dois sentidos. As ACLs continuaram a rejeitar origem e destino inválidos. Com um CAPS configurado, o failover também entregou mídia pelo tronco alternativo e o cenário de CANCEL durante retry liberou a sessão NG. O teste usa os binários lab18.1 instalados e o compilador atualizado a partir do checkout.

| Captura em `~/luminor-lab/evidence/` | SHA-256 |
| --- | --- |
| `p2-caps-lab18/caps.pcap` | `636bc88590b754163ce9ae57f87d0b50d5eb0aacef75a915f5b0d55267d0bd8e` |
| `p2-caps-7001-lab18/caps.pcap` | `76813f4d0cc4d0bd0ee57269e5b76fe82f6751f04159cadb49bd07eb3bfa973f` |
| `p2-caps-failover-lab18/call/call.pcap` | `0f21179dbd22f487991c6eab8192e0628aae7c62fac5e777d968e2cd2dc09263` |
| `p2-caps-failover-cancel-lab18/call/call.pcap` | `2846b23e96ac748dea27b3fc172dd4763d2153da58f7ebf6eadd15d376f2648e` |

Para reproduzir, use `LUMINOR_LAB_P2_CAPS=1`, `LUMINOR_LAB_P1_NUMBER=7000` ou `7001`, `LUMINOR_LAB_COLLECT_BASELINE=0` e os módulos lab18.1 com `lab/run-p0-isolated.sh pcma`, dentro da fila exclusiva. [Configuração por trunk](trunks-p1.md#limite-de-tentativas-por-trunk)

### Sessões simultâneas por trunk

No OpenSIPS 3.6.10, o `ratelimit` conta tentativas por janela. O módulo `dialog` expõe operações separadas para consultar o tamanho do perfil e inscrever um diálogo, com ciclo de vida distinto do B2BUA. A interface de script do B2BUA oferece rotas para mensagens SIP. O timer interno que destrói a sessão pode atuar sem mensagem de encerramento nos endpoints. O patch foi adicionado ao `b2b_logic` para amarrar a quota ao ciclo de vida da sessão. [RATELIMIT](https://docs.opensips.org/manual/3-6/modules/ratelimit/) · [Perfis de diálogo](https://docs.opensips.org/manual/3-6/modules/dialog/) · [B2B Logic](https://docs.opensips.org/manual/3-6/modules/b2b_logic/)

O manual da série 4.0 também lista rotas de pedidos e respostas para B2B, sem uma operação de reserva de sessão por trunk. [B2B Logic 4.0](https://docs.opensips.org/manual/4-0/modules/b2b_logic/)

O módulo verifica e incrementa o contador compartilhado sob um lock. Ele solta o lock antes de fazer qualquer operação SIP ou de mídia. A reserva nasce no contexto do INVITE e é transferida para a tupla B2BUA quando ela é criada. A marcação terminal limpa o ponteiro antes de devolver a vaga. Os destruidores de contexto cobrem descarte do INVITE e remoção da tupla. Na primeira execução, uma oferta NG recusada deixou a tupla incompleta aguardando limpeza e bloqueou a readmissão. A revisão lab21.1 passou a liberar a vaga nesse retorno de erro.

O build usa OpenSIPS 3.6.10-1, revisão `777caadd07`, com verificação da fonte e o arquivo de licença do pacote OpenSIPS. Os cinco módulos do `.deb` lab21.2 foram extraídos e conferidos pelo manifesto. Os arquivos instalados da VM foram preservados. SHA-256 do pacote `4b16a2c1d2c8829c976b47c127a4a13e41f0cffba44235b1544d5c3146346fe3`. O patch pode ser retirado quando upstream oferecer reserva atômica associada à sessão B2BUA com liberação terminal e em rollback equivalente.

Para repetir com os módulos extraídos, use `LUMINOR_LAB_P2_TRUNK_SESSIONS=1` e `LUMINOR_LAB_P1_NUMBER=7001` com `lab/run-p0-isolated.sh pcma`. Acrescente `LUMINOR_LAB_P2_LIMITS=cancel` para combinar a quota por trunk com o limite global de uma sessão no relay e testar a recusa de oferta.

Com lab21.2, dois trunks ocuparam uma vaga cada. A tentativa excedente no primeiro trunk recebeu 503 sem INVITE de saída. Em uma rajada de dois INVITEs distintos do mesmo trunk, só um foi ancorado. Um 486 final liberou as vagas para ambos. As chamadas após BYE, CANCEL e falha NG tiveram 200 pacotes PCMA íntegros por ponta. O failover completou pelo alternativo com `max_caps` e `max_sessions` ativos. A regressão CAPS também passou.

| Captura em `~/luminor-lab/evidence/trunk-cac-lab21.2-suite/` | SHA-256 |
| --- | --- |
| `selective/trunk-sessions.pcap` | `73429dee17866581abf2fc8a2b58650483dc398614ec8f84e683dfdef8e8e9d0` |
| `selective/trunk-session-after-bye/call.pcap` | `dcc1ca8d592e8b586f35ef75c693ac8e7af6200eeac6a8bf433a883c9a20e6cd` |
| `cancel/cancel.pcap` | `4d15961ac0333dfa04a7f3d31e162c5cdabf3cf32b6ab15dd8e49e66574f7f82` |
| `cancel/failed-offer-recovery/call.pcap` | `8dedcd5b0f11113b9fded9d3b0af76b7285220e2da696ded29b32fddeaa26db0` |
| `failover/call/call.pcap` | `b322b19d19dd8f199ddbec134d4f8d727d60969c4b6732a62bbed826d8eb1fb3` |
| `caps/caps.pcap` | `fb937d1c483f11d68cd9e9845c91e1d50bd2af96a833cce12149c999d852e361` |

#### Timeout e retry com quota por trunk

Com uma vaga por trunk, o destino silencioso manteve a oferta ancorada até o timeout SIP. Antes do timeout, a segunda tentativa recebeu 503 local. O primeiro INVITE terminou com 408 e ACK. O NG ficou vazio em 1,473 s medidos desde o INVITE, com os timeouts de mídia em 60 s. O mesmo trunk completou a chamada seguinte com 200 pacotes PCMA por ponta e encerrou com BYE.

No ensaio de failover, o primário devolveu 503. Depois que o INVITE ancorado chegou ao alternativo, uma nova tentativa do mesmo trunk recebeu `503 Trunk Session Capacity Unavailable` e enviou ACK para o mesmo Call-ID e CSeq. O PCAP não mostrou tentativa de saída correlacionada a esse Call-ID. A sessão NG do alternativo permaneceu até o CANCEL, que recebeu 200 e resultou em 487 e ACK para o INVITE pendente. A lista NG ficou vazia após o CANCEL. A suíte de regressão também aprovou o CANCEL direto e o limite de CAPS.

Para repetir o timeout, use `LUMINOR_LAB_P2_TRUNK_SESSIONS=timeout` e `LUMINOR_LAB_P1_NUMBER=7000` com `lab/run-p0-isolated.sh pcma`. Para repetir a retenção, use `LUMINOR_LAB_P2_TRUNK_SESSIONS=1`, `LUMINOR_LAB_COMPILED=1`, `LUMINOR_LAB_REANCHOR=1` e `LUMINOR_LAB_FAILOVER_CANCEL=1` com `lab/verify-p5-failover.sh`. Ambos usam os módulos lab21.2 extraídos e a fila exclusiva da Lightsail.

| Captura em `~/luminor-lab/evidence/trunk-cac-lifecycle-verified/` | SHA-256 |
| --- | --- |
| `timeout/trunk-timeout.pcap` | `ac889fe6ade2ab53dd17a4a48f8faa8921c451a3e229873802e63bf28004430e` |
| `timeout/call.pcap` | `b34c151390237cc28544434ec253111ddebbb3ebe4c0862cb1feb961e8f241ff` |
| `retry-slot/call/call.pcap` | `61aeda1df255680a74bbc42c73f13b7bad5c1f690259de1228c6a26cd2735401` |

#### CANCEL reconhecido pelo TM antes da ancoragem

O teste atrasou por 500 ms apenas o INVITE indicado pelo cabeçalho de bancada, depois de criar a transação TM e reservar a vaga. O chamador enviou CANCEL após receber 100. No controle com o compilador anterior, o TM respondeu 200 a esse CANCEL, mas o SBC encaminhou o INVITE ao retomar o processamento, sem enviar 487 ao chamador.

O compilador consulta `t_was_cancelled()` antes de acionar a mídia para ingressos com quota de sessões ou CAPS. Quando o TM já marcou o cancelamento, o SBC devolve a reserva provisória quando houver e responde 487 pela transação original. A função está habilitada para `REQUEST_ROUTE` no código da versão 3.6.10. A alteração usa o módulo existente do pacote lab21.2. [Código do TM na versão fixada](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/tm/tm.c)

Nas rotas 7000 e 7001, o PCAP confirmou 200 para CANCEL, 487 e ACK para INVITE, zero INVITEs de saída e zero ofertas NG. Em seguida, o mesmo trunk completou uma chamada com 200 PCMA por ponta e encerrou com BYE. O retry com quota e a regressão de CAPS também passaram. O ensaio cobre o CANCEL já registrado pelo TM. A disputa entre a consulta da flag e a publicação da entidade B2B continua pendente.

Para reproduzir no checkout da bancada, use `LUMINOR_LAB_P2_TRUNK_SESSIONS=early-cancel`, `LUMINOR_LAB_P1_NUMBER=7000` ou `7001` e os módulos lab21.2 com `lab/run-p0-isolated.sh pcma`.

| Captura em `~/luminor-lab/evidence/` | SHA-256 |
| --- | --- |
| `p2-early-cancel-lab21.2/early-cancel.pcap` (controle) | `a2ed73e20d3f95f060eb16e2d3075733c096706d1304d53dd2190a93a00c018f` |
| `p2-early-cancel-tm-guard/early-cancel.pcap` (7000) | `473d1eab375db697615ee317be3966d0a4f39fe57f9fae665b5c55383bfc290e` |
| `early-cancel-regression/early-7001/early-cancel.pcap` | `ed4a44cd92327c9357ff24ceefa9dd193fc3dab750f95fb4c159e5760ecd1cc4` |
| `early-cancel-regression/early-7001/call.pcap` | `36b7724d1b3b5f969bd4ca4fa50d85aff2c9f25c750eb9588cb6cbd00fedcebe` |

### Quota de sessões por IP Group

O perfil pode aplicar `max_sessions` a um IP Group de trunks autorizados. O B2BUA confere e incrementa a quota do grupo e a do trunk sob o mesmo lock. A recusa deixa os dois contadores intactos. A reserva acompanha a sessão e é devolvida no encerramento ou no rollback do INVITE. Os motivos do 503 distinguem qual quota foi atingida.

Na Lightsail Debian 13.7, com OpenSIPS 3.6.10-1 e RTPengine lab18.1, as quatro execuções passaram. Com uma vaga no grupo, dois trunks concorrentes produziram um único INVITE de saída e uma única sessão NG. Um membro recusado recuperou a admissão após 486 e um trunk de fora do grupo foi admitido enquanto o grupo estava cheio. Com duas vagas, a recusa pela quota individual deixou a segunda vaga livre para um membro sujeito somente à quota do grupo. O CANCEL reconhecido pelo TM antes da ancoragem gerou 200 e 487, sem oferta NG ou INVITE de saída, e permitiu nova chamada. As chamadas de recuperação tiveram 200 pacotes PCMA íntegros por ponta. A execução sem IP Group preservou a quota por trunk. A regressão de failover confirmou que o alternativo retém a vaga individual até o CANCEL e termina com a lista NG vazia.

O pacote lab22 foi compilado em contêiner, conferido por SHA-256 `16ee791d70bf2f502069647c00752657038c8350fb1282eb5cf6829f549dbd2b` e extraído na VM. Os cinco módulos foram conferidos pelo manifesto. A rodada válida de failover está em `p5-group-engine-regression-verified/`. A primeira tentativa parou na inicialização porque o comando informou a variável errada para o diretório de módulos. Após a rodada válida, a rota padrão, as regras nftables e iptables e a remoção dos namespaces foram verificadas.

Para repetir a quota compartilhada, use `LUMINOR_LAB_P2_TRUNK_SESSIONS=1`, `LUMINOR_LAB_P2_IP_GROUP_SLOTS=1` e `LUMINOR_LAB_P1_NUMBER=7000` com `lab/run-p0-isolated.sh pcma` e os módulos lab22. Use duas vagas e a rota 7001 para o cenário de quota individual. Use `early-cancel` no parâmetro de sessões por trunk para o CANCEL inicial. A disputa entre a consulta da flag do TM e a publicação da entidade B2B continua pendente.

| Captura em `~/luminor-lab/evidence/ip-group-lab22-verified/` | SHA-256 |
| --- | --- |
| `shared/ip-group.pcap` | `f08956aeacc433619a5cee95d0a9057b33f0f58a1e051fefb499066235d7b9a2` |
| `individual/ip-group.pcap` | `0bcf896722590c23d0b3f082911dd9fab85aab36142c1f78f69c464ca97c04bc` |
| `early/early-cancel.pcap` | `f097ed71949d82baeb74cd4c8b4765db859f5f40aa9f1d555d1e0681618fa1c8` |

### CAPS global no ingresso SIP

A Lightsail executou OpenSIPS 3.6.10-1 com os módulos lab22 e RTPengine lab18.1. Na rota 7000, o limite global de dois CAPS admitiu dois trunks na mesma janela, apesar da retransmissão do primeiro INVITE. Na terceira tentativa única, o chamador recebeu 503 e enviou ACK em 3 ms desde o início do ensaio. Na rota 7001, com CAPS individual, quota por trunk e quota por IP Group, o trunk primário atingiu seu CAPS individual. O secundário ainda foi admitido e a tentativa seguinte recebeu 503 global, com o mesmo conjunto de duas sessões NG em 4 ms desde o início do ensaio.

Cada captura de saturação registrou dois INVITEs de saída e duas ofertas NG. Os 486 encerraram as duas chamadas e esvaziaram a lista de sessões. Após a janela, a nova chamada nas duas rotas apresentou 200 pacotes PCMA íntegros por ponta e deixou a lista NG vazia após BYE. As regressões de CAPS por trunk, quota por IP Group e CANCEL inicial também passaram. No failover com um CAPS global, o 503 do primário levou ao alternativo, que completou a chamada com 200 PCMA por ponta e limpeza de NG. A rota padrão e as regras nftables e iptables permaneceram iguais.

Use `LUMINOR_LAB_P2_GLOBAL_CAPS=1` com `LUMINOR_LAB_P1_NUMBER=7000` e `lab/run-p0-isolated.sh pcma` para o cenário global. Use `mixed` e 7001 para combinar os limites. Para failover, use `LUMINOR_LAB_P2_GLOBAL_CAPS=1`, `LUMINOR_LAB_COMPILED=1`, `LUMINOR_LAB_REANCHOR=1` e `LUMINOR_LAB_P2_TRUNK_SESSIONS=1` com `lab/verify-p5-failover.sh`. Use os módulos lab22 e a fila exclusiva da VM.

| Captura em `~/luminor-lab/evidence/global-caps-final/` | SHA-256 |
| --- | --- |
| `global/global-caps.pcap` | `452394e2a812d968a700ea067bc565d5463df27e4ec2337ecf1582b237283dbf` |
| `mixed/global-caps.pcap` | `2b3a9a88b9ca00aa0bd024a4b6e18ef969d59c92e07a7e9a42dbe8d3e679f676` |
| `global/call.pcap` | `85032121c214d6970ea7df23bcdcf1465f128cfdc80c44910daa76d83b62f738` |
| `mixed/call.pcap` | `c991fb8e45bc242a798f59b3940f23ed0a49546395c4d8a06c16daf8a36ff068` |
| `failover/call/call.pcap` | `d3b9dd850937bac5c9054f0ef5d438a96fa94f7684bf0489f3f4d63c632fd1b2` |

### CAPS por grupo de rotas

Na Lightsail Debian 13.7, o OpenSIPS 3.6.10-1 com módulos lab22 aplicou um CAPS a cada grupo e três CAPS à instância. Nas rotas 7000 e 7001, uma chamada em cada grupo e outra por uma rota direta foram admitidas na mesma janela. Três tentativas receberam 503 do grupo, inclusive uma de outro trunk que selecionou o mesmo grupo. A quarta tentativa elegível recebeu 503 global. A sequência confirmou que os 503 de grupo preservaram a janela global. As sessões pendentes continuaram ativas durante as recusas. A captura de cada rodada registrou três INVITEs de saída e três ofertas NG, incluindo a rota direta.

As chamadas de recuperação receberam 200 pacotes PCMA íntegros por ponta e deixaram a lista NG vazia após BYE. A configuração de failover com um CAPS por grupo e um CAPS global passou. O 503 do primário levou ao alternativo, que entregou áudio PCMA e deixou a lista NG vazia. As regressões com CAPS global combinado com quotas de sessões e CAPS individual por trunk passaram. A rota padrão e as regras nftables e iptables permaneceram iguais, com os namespaces removidos ao final.

Para repetir, use `LUMINOR_LAB_P2_ROUTE_GROUP_CAPS=1`, `LUMINOR_LAB_P1_NUMBER=7000` ou `7001` e os módulos lab22 com `lab/run-p0-isolated.sh pcma`. Para repetir o failover, use `LUMINOR_LAB_P2_ROUTE_GROUP_CAPS=1`, `LUMINOR_LAB_P2_GLOBAL_CAPS=1`, `LUMINOR_LAB_COMPILED=1` e `LUMINOR_LAB_REANCHOR=1` com `lab/verify-p5-failover.sh`. Execute ambos pela fila exclusiva da VM.

| Captura em `~/luminor-lab/evidence/` | SHA-256 |
| --- | --- |
| `route-group-caps-precedence/group-7000/route-group-caps.pcap` | `0302cfcdb0504e427380e99b093120886109999719fac17514fc074882b202d6` |
| `route-group-caps-precedence/group-7001/route-group-caps.pcap` | `19d07e07f767e4a3a4ccd4b0940c05077bf94a462bd56b4d82c9910f8cfc84e5` |
| `route-group-caps-precedence/group-7000/call.pcap` | `8ff1aba9d8e07cbcc4638db0bc05367b7a867a314c60e41c5931926c5e593af3` |
| `route-group-caps-precedence/group-7001/call.pcap` | `5f4e435767f0bd8335fdbf7782874e17bd144865dbfc3aa3eaa60fbe94b2fa8b` |
| `route-group-caps-final/failover/call/call.pcap` | `efbff14880857e6f4e79407f44fb29f427277c5ca2eeb763ddb7ee04de8e8082` |

### Sessões simultâneas por grupo de rotas

O lab23 estende o patch de reserva existente do OpenSIPS 3.6.10-1. Uma operação confere até três quotas sob o mesmo lock e incrementa os contadores somente após as três verificações. A reserva é transferida para a tupla B2BUA com os mesmos pontos de liberação usados pelos limites de trunk e IP Group. A API nativa expõe o contexto B2BUA e a criação das pernas. A retirada do patch depende de uma alternativa upstream com reserva conjunta e devolução no encerramento e no rollback. [B2B Logic do OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/modules/b2b_logic/)

Na primeira execução, a terceira quota recusou a chamada, mas o script devolveu o motivo do trunk porque a primeira comparação sobrescreveu o retorno. Após armazenar o retorno antes das comparações, o ensaio verificou o 503 correto com as três quotas ativas e com apenas a quota do grupo de rotas. Nas rotas 7000 e 7001, o trunk recusado pôde abrir uma sessão em outro grupo, confirmando a disponibilidade das quotas de trunk e IP Group. Um 486 devolveu a vaga para nova admissão no mesmo grupo. Dois INVITEs concorrentes por uma vaga produziram um único INVITE de saída e uma sessão NG. As capturas do ensaio registraram quatro INVITEs e quatro ofertas NG por rodada, incluindo a readmissão e o vencedor da disputa.

As chamadas seguintes entregaram 200 pacotes PCMA por ponta e deixaram a lista NG vazia após BYE. No failover, o grupo reteve a vaga durante o retry. Um novo INVITE recebeu 503 e ACK sem egresso, e o CANCEL chegou ao alternativo. O chamador recebeu 200 para CANCEL e 487 para o INVITE, com a lista NG vazia ao final. As regressões de sessões por IP Group e de CAPS por grupo de rotas passaram. A rota padrão e as regras nftables e iptables foram preservadas.

O pacote lab23 foi compilado em contêiner com a fonte fixada `777caadd07` e a licença do pacote OpenSIPS. O SHA-256 do pacote é `7a5b096dab705cb527b32b80bb5269f9e5d98992c61fc75c2e94dbb5f5da646e`. A VM usou os cinco módulos extraídos e verificados pelo manifesto.

Para reproduzir, use `LUMINOR_LAB_P2_ROUTE_GROUP_SESSIONS=1`, `LUMINOR_LAB_P1_NUMBER=7000` ou `7001` e os módulos lab23 com `lab/run-p0-isolated.sh pcma`. Para failover, use também `LUMINOR_LAB_COMPILED=1`, `LUMINOR_LAB_REANCHOR=1` e `LUMINOR_LAB_FAILOVER_CANCEL=1` com `lab/verify-p5-failover.sh`. Execute ambos pela fila exclusiva.

| Captura em `~/luminor-lab/evidence/route-group-sessions-verified/` | SHA-256 |
| --- | --- |
| `7000/route-group-sessions.pcap` | `5011934d5ed5ced0c2ad13598ded38d8cc655a04b90055349e865b0ea2396c89` |
| `7001/route-group-sessions.pcap` | `727060fdafbf5a4592908dac9ad41816174b2b34121e49cb0578919c3daad64d` |
| `7000/call.pcap` | `77fe6edeb15d118b3171c426c989a81761d08113603ee0560b70e82d6b71d50e` |
| `7001/call.pcap` | `79a380037e2d3a9cc1cf32eba88c7396113657487ba8c8f6ba4ae7f1c7346549` |
| `failover/call/call.pcap` | `8d70f037b96efa9b22724daccee7c1dad52c1113054c56fd0e3683a2ac2b17f4` |

### CAC por direção da chamada

O OpenSIPS 3.6.10-1 lab24 aplica os limites de CAPS e sessões à direção comercial declarada na rota. O compilador reúne as quotas da rota em uma única política, e o B2BUA verifica até quatro contadores sob o mesmo lock. O código fixado suporta os oito argumentos usados para os quatro pares de índice e limite. O pacote foi compilado em contêiner, com fonte `777caadd07`, e extraído na VM após verificação por SHA-256 `2179700c2efc4021cbb379b404f1993d1a2ae472652dd66f16ce2f2a150fde3e`. O manifesto confirmou os cinco módulos.

Em 7000, a quarta quota recusou outro trunk com `503 Direction Session Capacity Unavailable`. A direção oposta abriu uma sessão no mesmo grupo de rotas e, após o 486, o trunk anteriormente recusado abriu uma sessão na direção oposta. Na disputa por uma vaga entre dois trunks da mesma direção, o laboratório observou um INVITE de saída e uma sessão NG. Em 7001, dois INVITEs únicos da mesma direção foram admitidos apesar da retransmissão do primeiro. O próximo recebeu `503 Direction Call Rate Exceeded`, enquanto a outra direção admitiu a chamada na mesma janela. As recuperações após a janela e após o encerramento entregaram 200 pacotes PCMA por ponta, com a lista NG vazia após BYE.

A rodada de failover confirmou que a vaga por direção permaneceu ocupada durante o retry. Um novo INVITE recebeu 503 local e ACK. O CANCEL chegou ao alternativo, produziu 200 e 487 no ingresso e deixou a lista NG vazia. As regressões de quota por grupo de rotas e de CAPS global com quotas de ingresso também passaram na VM. O laboratório manteve a rota padrão e as regras nftables e iptables. A tentativa inicial de transferência teve timeout no SSH e a repetição completou após o acesso voltar.

No contêiner Debian 13.7, com RTPengine Debian 12.5.1.31-1, passaram os dois casos por direção, IP Group, grupo de rotas, CAPS global e failover. O invólucro PowerShell enviado ao Bash retornou erro ao ler um CR residual após a última suíte. Uma inspeção posterior confirmou os resultados individuais, as capturas e a limpeza de NG.

Para repetir na Lightsail com RTPengine lab18.1, use `LUMINOR_LAB_P2_DIRECTION=sessions` com a rota 7000 ou `LUMINOR_LAB_P2_DIRECTION=caps` com a rota 7001 e os módulos lab24 em `lab/run-p0-isolated.sh pcma`. Para failover, use `sessions`, `LUMINOR_LAB_COMPILED=1`, `LUMINOR_LAB_REANCHOR=1` e `LUMINOR_LAB_FAILOVER_CANCEL=1` em `lab/verify-p5-failover.sh`. Os artefatos de contêiner estão em `/var/tmp/luminor-cac-lab24/evidence/`.

| Captura em `~/luminor-lab/evidence/direction-lab24/` | SHA-256 |
| --- | --- |
| `sessions-7000/direction-sessions.pcap` | `fbf01e85949f1c65337a38dfb3cf814f88abeda16ff2dba45fd555320d5b4616` |
| `caps-7001/direction-caps.pcap` | `b760a55316a2b880d84cd5f9ef145c92badb95e772bb4cfb08f016945218bd91` |
| `sessions-7000/call.pcap` | `f02cc722b9f748b42d3b6b67ead16c703663a24919ffcf16d200f485d5da4741` |
| `caps-7001/call.pcap` | `6d170c258713d66b809d3ee84f64ffda963918bdfc2e489fa8d83ebf23361c17` |
| `failover/call/call.pcap` | `9409573a3509f1af59261ebe90e40b50a9a2afbaf4dfe8011dcaac21af594b2f` |
