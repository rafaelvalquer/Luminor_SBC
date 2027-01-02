# Firewall do SBC no Debian 13

Defina as redes de sinalização e de mídia separadamente. Para a topologia padrão do laboratório:

```bash
python3 infrastructure/nftables/render-firewall.py --bind 192.168.56.20 \
  --sip-peer 192.168.56.10/32 --sip-peer 192.168.56.30/32 \
  --media-peer 192.168.56.10/32 --media-peer 192.168.56.30/32 \
  --media-ports 20000-20199 --out /tmp/luminor-sbc.nft
```

Se o pacote de configuração estiver instalado, o gerador também fica em `/usr/lib/luminor/sbc/render-firewall.py`. Use o IP local em `--bind`, inclusive em nuvem com NAT 1:1. Informe a faixa efetivamente configurada no RTPengine.

Para validar a política da composição dual em bancada, acrescente `--standard-media-ports 20400-20599` ao comando. Use duas faixas disjuntas para os relays. Com interfaces RTP nomeadas, informe o primeiro endereço local em `--media-bind` e repita `--additional-media-bind` para os demais binds locais. O gerador aplica a mesma lista de peers RTP à união das faixas e protege UDP 2223 e 2224 nos endereços IPv4 do SBC. Os listeners UDP declarados precisam respeitar as reservas de portas. Os sockets NG dos daemons devem ser configurados no loopback.

Revise a tabela gerada com os binds, peers e faixas RTP da instalação. Execute `sudo nft --check --file /tmp/luminor-sbc.nft` antes de aplicar com `sudo nft --file /tmp/luminor-sbc.nft`. O arquivo substitui a tabela `inet luminor_sbc` em uma transação e preserva as outras tabelas. A política aplica bloqueios por origem às portas SIP e RTP no IP indicado. O controle NG continua restrito ao loopback. A política existente também precisa permitir o tráfego dos peers autorizados.

Confirme o acesso SSH, execute uma chamada de um peer autorizado e confira o contador de bloqueio em uma tentativa feita por uma origem de laboratório fora das listas. A execução do gerador não modifica regras no host e o instalador não ativa nem persiste a tabela. Para remover apenas essa política da bancada, use `sudo nft delete table inet luminor_sbc`. [Manual nftables do Debian 13](https://manpages.debian.org/trixie/nftables/nft.8.en.html)

Na implantação definitiva, incorpore o arquivo aprovado à configuração persistente que o host usa para nftables. Valide a configuração completa com `nft --check --file` antes de ativá-la. Use a aplicação transacional da tabela ou o fluxo de recarga vigente no host. A unidade Debian 13 `nftables.service` do pacote avaliado executa `nft flush ruleset` ao parar, por isso a sequência de parada e partida afeta as demais tabelas. Após reboot, confira `nft list table inet luminor_sbc`, os listeners, o SSH e as regras de rede do provedor.

Para distinguir as camadas de proteção, use uma origem de teste bloqueada pela tabela para confirmar o contador de rede. Para confirmar SIP 403, permita o tráfego dessa origem na rede de ensaio e mantenha-a fora dos trunks. Para confirmar SIP 404, use um trunk autorizado com destino fora da política. Nas duas recusas SIP, confira zero INVITEs de egresso.

## Evidência em namespace isolado

Na VM Debian 13.7 com nftables 1.1.3, o arquivo passou em `nft --check` e foi aplicado duas vezes no namespace de teste. Uma tabela de controle permaneceu presente. Os contadores registraram um datagrama descartado na regra SIP/UDP e outro na regra RTP, ambos de origem fora das listas. Uma chamada autorizada completou com 200 pacotes PCMA sem lacunas em cada ponta e áudio correspondente em 20/20 janelas. A política do host antes e depois era vazia e os arquivos de evidência eram idênticos. O acesso SSH permaneceu disponível.

Para reproduzir com `nft` disponível, execute `sudo env LUMINOR_LAB_TEST_FIREWALL=1 bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p3-firewall`. O runner só aplica as regras no namespace e grava os contadores em `firewall-denied.json`. Os artefatos da execução estão em `/var/tmp/luminor-p3-nft.XqEWoK`. O SHA-256 de `run/call.pcap` é `4b180e694b10852e03dd0663838c5aab05f272ad16f25d9087d048531f1604bf`.

### Duas faixas RTP e duas portas NG

Em dois namespaces Linux ligados por veth, nftables 1.1.3 conferiu e aplicou duas vezes a política dual. A tabela de controle permaneceu presente. O contador RTP registrou dois descartes da origem fora da lista, um em cada faixa. A origem autorizada e o datagrama enviado ao intervalo entre as faixas ficaram fora desse contador. A regra NG registrou quatro descartes externos nas portas 2223 e 2224. Os quatro controles inválidos do gerador recusaram a saída antes de criar o arquivo. As cinco regressões unitárias passaram.

Os arquivos em `LuminorP7Recovery:/var/tmp/luminor-dual-firewall.aM0SC7hK` têm SHA-256 `7ae710690881c9fe6533d1a9e3ce0019a3531d6f203391f588416c1773952944` para `dual.nft` e `4214c22e071acc734d3bc16f568aa53a9f059ffb019aa5a14f651fe4ff690ed1` para `input-counters.json`. A prova cobre a tabela gerada em bancada. A validação do pacote dual cobre a associação dessas faixas aos daemons.

### Política gerada pelo pacote 43a924bf

O gerador do `luminor-sbc-config` foi extraído do bundle `43a924bf` após conferir os índices da distribuição e dos pacotes. A execução com os parâmetros do ensaio dual produziu um arquivo idêntico byte a byte ao `dual.nft` aprovado. Os hashes do arquivo e dos contadores históricos conferiram. Isso vincula a política gerada à prova das duas faixas RTP e das portas NG. A aplicação e a persistência no host de destino são etapas da implantação. O índice `LuminorP7Recovery:/root/luminor-p7/v010-43a-firewall-lineage.JQv8WF/SHA256SUMS` tem SHA-256 `11915f0ae583292a8b13f4d72c1c99cf15df423acc7697c481b6a52ece283cb6`.

### Preparação da política na Hostinger

A inspeção da Hostinger ativa em `676f10f1` confirmou o Console em `127.0.0.1:8080`, os cinco serviços ativos e a ausência do pacote e da unidade nftables. A consulta posterior usou o binário extraído dos pacotes Debian `nftables` e `libnftables1` `1.1.3-1`, conferidos com o índice APT. Encontrou uma tabela no kernel e confirmou que `inet luminor_sbc` estava ausente. Essa consulta não avalia as regras do provedor.

O gerador extraído de `43a924bf` produziu a política para o perfil da VM isolada usada na prova externa. A tabela inclui três peers SIP e RTP, UDP 5060, as faixas 20000–20199 e 20200–20399 e a proteção das portas NG. O comando `nft --check` na Hostinger retornou zero. O conjunto de regras, consultado sem contadores dinâmicos, conferiu antes e depois. A simulação APT indicou dois novos pacotes e zero upgrades ou remoções. A instalação efetiva ainda precisa usar o perfil, os peers e as regras de rede definitivos.

| Índice em `/root/luminor-v010-43a-staging.Pf9QpM/destination-firewall-preflight.0xaiYR` | SHA-256 |
| --- | --- |
| `SHA256SUMS` | `1b718e0ff2d77e5b83aa81285707c80099e99022c10be1d996a82a8c97c0d82f` |
| `tooling.fdQ7xq/SHA256SUMS` | `21b64e05bbd455b56900e35b3c2047aecf2cdef6c1c0affd6b462778223d464f` |
| `policy.wM3MM7/SHA256SUMS` | `3bb28a72fa7df1097e684eaa43fdd6889f1a94d370c4513ae2982a04f745d943` |

#### Proposta baseada na revisão ativa

A revisão SIP 6 e os dois arquivos de mídia ativos conferiram com os hashes da preparação. O bind da sinalização e dos dois relays está presente no host. A proposta usa os três peers IPv4 privados da revisão para SIP e as faixas UDP 20000–20199 e 20200–20399 verificadas nos relays. Para a lista RTP, esta proposta usa os mesmos endereços dos peers SIP. As origens reais de RTP precisam ser confirmadas no perfil definitivo antes da aplicação, especialmente se o tronco separar o IP de mídia do IP de sinalização.

O gerador de `43a924bf` e o `nft --check` retornaram zero no kernel da VPS. O ruleset efetivo sem os contadores dinâmicos conferiu antes e depois. O índice restrito em `/root/luminor-v010-43a-staging.Pf9QpM/destination-revision6-firewall.O7CvTo/SHA256SUMS` tem SHA-256 `3b4c997f6696ded0a35e033f32aad334c29198b75be9411d56dd90b9da978b6c`. O aceite da aplicação, da persistência e das regras do provedor permanece no ambiente de destino.

### Proteção local após reboot da Hostinger ativa

A VPS de homologação carrega a tabela `inet luminor_v010_homologacao` pela unidade habilitada `luminor-homologacao-private-bind.service`. A tabela restringe o tráfego do endereço privado do SBC ao loopback e bloqueia o encaminhamento direto aos peers de laboratório por interfaces externas. A chamada de controle usa exceções temporárias restritas ao enlace privado e restaura o ruleset anterior ao final.

O relay Standard passou a exigir e aguardar a mesma unidade que a sinalização e o relay W2 já usam. O ajuste foi aplicado no override da VPS, com `systemctl daemon-reload`, sem reiniciar as engines. Os identificadores de execução, as rotas e o ruleset conferiram antes e depois. O índice em `/root/luminor-v010-43a-staging.Pf9QpM/destination-standard-boot.XcGMRI/SHA256SUMS` tem SHA-256 `d07eff5d49da4ca1f5b804c6dafa302bb61f6739a53a574b9de609f7785f50c3`.

O reboot da VPS com `43a924bf` comprovou a inicialização da proteção antes das três engines, a persistência das regras locais e a restauração da chamada PCMA com a Lightsail. A política proposta para operação com um enlace privado permanente e as regras efetivas do provedor ainda precisam de aceite na topologia definitiva. [Reboot e chamada](v0.1.0-qualification-report.md#reboot-e-proteção-local-na-hostinger-ativa)

O proprietário informou que o firewall gerenciado está ativo e associado à VPS do Luminor. A captura do editor mostra `Accept TCP 22` de qualquer origem e `Drop` para o restante. A associação fica registrada como declaração do proprietário, pois a captura mostra somente o editor de regras. Após a confirmação, uma nova sessão SSH entrou sem multiplexação. A proteção local estava ativa e habilitada, os serviços de sinalização, mídia, API, agente e PostgreSQL estavam em execução, e o Console local respondeu HTTP 200. A sessão SSH verifica a continuidade do acesso permitido. A prova de chamada ainda depende do enlace privado definitivo.

#### WireGuard persistente entre as VPSs

A captura posterior do editor mostra UDP 51820 com origem personalizada de um único IPv4, correspondente à Lightsail de homologação. A Hostinger também limita essa porta localmente ao mesmo peer. A unidade `wg-quick@lum-v010.service` está ativa e habilitada nos dois hosts. O handshake e os pings pelos dois endereços do túnel passaram sem perda. O Console local respondeu HTTP 200 após o ensaio.

Na primeira chamada PCMA pelo novo enlace, o INVITE da Lightsail chegou ao SBC e o gerador recebeu SIP 100. A perna de egresso respondeu SIP 200 na captura, mas o chamador não recebeu o SIP 200 e o ensaio encerrou por timeout antes de validar mídia. As rotas e regras de telefonia adicionadas para o ensaio foram restauradas, e o túnel ponto a ponto permaneceu ativo. O SHA-256 do índice da Hostinger é `8daf764c4443abfa7ff71ca621ff67c77e26994a6c7ae59ae276158afb008e19` em `/root/luminor-v010-w2v5-hostinger/evidence/sec2-persistent-wg-pcma/SHA256SUMS`. O índice da Lightsail em `/var/tmp/luminor-persistent-wg-call.m8WF8I/SHA256SUMS` tem SHA-256 `0acf0b28c73f5a56a3c85046be742cb4aeba0d1991ac88ad0d09e4cba1c0242a`.

##### Chamada PCMA confirmada pelo enlace persistente

Três repetições individuais mantiveram o firewall do provedor habilitado, segundo a confirmação do proprietário. O SIP 200 do INVITE chegou ao chamador e o BYE recebeu SIP 200. A segunda repetição passou sem o rastreio adicional de netfilter. O evento inicial de timeout permanece registrado com causa indeterminada. A candidata e a política persistente permaneceram as mesmas durante as repetições.

Cada direção da terceira chamada apresentou 200 pacotes RTP PCMA, sem duplicação nem lacunas, e quatro segundos do tom esperado em 20 de 20 janelas. O WAV recebido na Lightsail conferiu por SHA-256 com o WAV extraído na Hostinger. A janela SIP da terceira chamada identificou uma sessão comercial, cinco marcos CDR, um Ladder e dez mensagens, mesmo com queda no contador agregado de mensagens. Após os ensaios, a política e as rotas temporárias conferiram com a referência de limpeza, os dois relays ficaram sem sessões, o WireGuard permaneceu ativo e habilitado e o Console respondeu HTTP 200.

| Índice de evidência | SHA-256 |
| --- | --- |
| Hostinger, `/root/luminor-v010-w2v5-hostinger/evidence/sec2-persistent-wg-trace/SHA256SUMS` | `de153df3b99382675ac8f4906d7fcc919d06b59577521feffac67f778c8b6def` |
| Hostinger, `/root/luminor-v010-w2v5-hostinger/evidence/sec2-persistent-wg-confirm/SHA256SUMS` | `7b68c681ce6f8ff93f2de216e0d543a4638a8434d469362f7084bf1a094b6afb` |
| Hostinger, `/root/luminor-v010-w2v5-hostinger/evidence/sec2-persistent-wg-audio/SHA256SUMS` | `5c2cbd05751e9e46db03ac31fd3349f8b25f3102acd15e147cfd7a7cc9cf432b` |
| Lightsail, `/var/tmp/luminor-persistent-wg-call.jeGcbm/SHA256SUMS` | `7600833d99f65b34f14f883706de8a1392912c25845873b17fdcb9b5062fe14e` |

### Persistência em VM isolada da Hostinger

O convidado Debian 13 com `43a924bf` instalou nftables com os pacotes conferidos no preflight. A aplicação e a reaplicação da tabela produziram a mesma política e preservaram a tabela auxiliar. Após o segundo boot, `nftables.service` constava ativo. As duas tabelas foram observadas com o mesmo conteúdo, e os identificadores de boot eram distintos.

O ensaio preliminar registrou a persistência e encerrou com código 3 no segundo boot porque a sonda de serviços correu durante a inicialização da mídia e da sinalização. A repetição aguardou a prontidão dos serviços e passou também as provas de tráfego. Na VM sem NIC QEMU, o veth interno registrou um descarte SIP para a origem fora da lista, com os contadores RTP e NG inalterados nesse controle. A chamada PCMA autorizada confirmou 20 de 20 janelas de tom em cada direção, zero descartes na captura e drenagem dos dois relays. Administração e NG permaneceram em `127.0.0.1`.

Os dois boots e o executor final retornaram zero. Os comparativos do host conferiram antes e depois e o Console da instalação ativa continuou respondendo. A verificação das regras efetivas e do firewall do provedor na implantação definitiva terá evidência própria.

| Índice em `/root/luminor-v010-43a-staging.Pf9QpM/nftables-reboot.43a` | SHA-256 |
| --- | --- |
| `evidence.myvWaY/SHA256SUMS`, ensaio preliminar | `5f651aeeded59a3a85697bc1589aafcb46b6a0acf5e0df0eacbde0b08b5d0568` |
| `evidence.cyV0OS/SHA256SUMS`, ensaio aprovado | `8582c4d5d4bf5fe26297d7d2952e5ba56422b8a861020f1013a0c2771ecdf3d4` |
