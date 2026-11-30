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

## Systemd e demais regressões

O instalador standalone recusou os 939 MiB pelo mínimo de 3.800 MiB de RAM utilizável. O modo de bancada `LUMINOR_LAB_P3_SERVICES_ONLY=1` instalou diretamente o pacote de configuração verificado e iniciou as duas unidades via systemd com `NetworkNamespacePath`. Cada processo usou o namespace dedicado e o PID de mídia executou o daemon Luminor. Uma chamada em userspace completou INVITE, ACK e BYE com 200 pacotes PCMA sem lacunas por ponta. O ensaio desligou as unidades. Uma unidade transitória com `DynamicUser=yes` e capabilities vazias recusou KERNEL porque `/proc/rtpengine/control` não era gravável. A validação desse modo continua pendente sob systemd.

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
