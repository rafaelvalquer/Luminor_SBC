# Firewall do SBC no Debian 13

Defina as redes de sinalização e de mídia separadamente. Para a topologia padrão do laboratório:

```bash
python3 infrastructure/nftables/render-firewall.py --bind 192.168.56.20 \
  --sip-peer 192.168.56.10/32 --sip-peer 192.168.56.30/32 \
  --media-peer 192.168.56.10/32 --media-peer 192.168.56.30/32 \
  --media-ports 20000-20199 --out /tmp/luminor-sbc.nft
```

Se o pacote de configuração estiver instalado, o gerador também fica em `/usr/lib/luminor/sbc/render-firewall.py`. Use o IP local em `--bind`, inclusive em nuvem com NAT 1:1. Informe a faixa efetivamente configurada no RTPengine.

Para validar a política da composição dual em bancada, acrescente `--standard-media-ports 20400-20599` ao comando. Use duas faixas disjuntas no mesmo IPv4 de mídia. O gerador aplica a mesma lista de peers RTP à união das faixas e protege UDP 2223 e 2224 nos endereços IPv4 do SBC. Os listeners UDP declarados precisam respeitar as reservas de portas. Os sockets NG dos daemons devem ser configurados no loopback.

Revise a tabela gerada. Quando os testes na VM forem retomados, execute `sudo nft --check --file /tmp/luminor-sbc.nft` antes de aplicar com `sudo nft --file /tmp/luminor-sbc.nft`. O arquivo substitui a tabela `inet luminor_sbc` em uma transação e preserva as outras tabelas. A política aplica bloqueios por origem às portas SIP e RTP no IP indicado. O controle NG continua restrito ao loopback. A política existente também precisa permitir o tráfego dos peers autorizados.

Confirme o acesso SSH, execute uma chamada de um peer autorizado e confira o contador de bloqueio em uma tentativa feita por uma origem de laboratório fora das listas. A execução do gerador não modifica regras no host e o instalador não ativa nem persiste a tabela. Para remover apenas essa política da bancada, use `sudo nft delete table inet luminor_sbc`. [Manual nftables do Debian 13](https://manpages.debian.org/trixie/nftables/nft.8.en.html)

## Evidência em namespace isolado

Na VM Debian 13.7 com nftables 1.1.3, o arquivo passou em `nft --check` e foi aplicado duas vezes no namespace de teste. Uma tabela de controle permaneceu presente. Os contadores registraram um datagrama descartado na regra SIP/UDP e outro na regra RTP, ambos de origem fora das listas. Uma chamada autorizada completou com 200 pacotes PCMA sem lacunas em cada ponta e áudio correspondente em 20/20 janelas. A política do host antes e depois era vazia e os arquivos de evidência eram idênticos. O acesso SSH permaneceu disponível.

Para reproduzir com `nft` disponível, execute `sudo env LUMINOR_LAB_TEST_FIREWALL=1 bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p3-firewall`. O runner só aplica as regras no namespace e grava os contadores em `firewall-denied.json`. Os artefatos da execução estão em `/var/tmp/luminor-p3-nft.XqEWoK`. O SHA-256 de `run/call.pcap` é `4b180e694b10852e03dd0663838c5aab05f272ad16f25d9087d048531f1604bf`.

### Duas faixas RTP e duas portas NG

Em dois namespaces Linux ligados por veth, nftables 1.1.3 conferiu e aplicou duas vezes a política dual. A tabela de controle permaneceu presente. O contador RTP registrou dois descartes da origem fora da lista, um em cada faixa. A origem autorizada e o datagrama enviado ao intervalo entre as faixas ficaram fora desse contador. A regra NG registrou quatro descartes externos nas portas 2223 e 2224. Os quatro controles inválidos do gerador recusaram a saída antes de criar o arquivo. As cinco regressões unitárias passaram.

Os arquivos em `LuminorP7Recovery:/var/tmp/luminor-dual-firewall.aM0SC7hK` têm SHA-256 `7ae710690881c9fe6533d1a9e3ce0019a3531d6f203391f588416c1773952944` para `dual.nft` e `4214c22e071acc734d3bc16f568aa53a9f059ffb019aa5a14f651fe4ff690ed1` para `input-counters.json`. A prova cobre a tabela gerada em bancada. A validação do pacote dual cobre a associação dessas faixas aos daemons.

### Política gerada pelo pacote 43a924bf

O gerador do `luminor-sbc-config` foi extraído do bundle `43a924bf` após conferir os índices da distribuição e dos pacotes. A execução com os parâmetros do ensaio dual produziu um arquivo idêntico byte a byte ao `dual.nft` aprovado. Os hashes do arquivo e dos contadores históricos conferiram. Isso vincula a política gerada à prova das duas faixas RTP e das portas NG. A aplicação e a persistência no host de destino são etapas da implantação. O índice `LuminorP7Recovery:/root/luminor-p7/v010-43a-firewall-lineage.JQv8WF/SHA256SUMS` tem SHA-256 `11915f0ae583292a8b13f4d72c1c99cf15df423acc7697c481b6a52ece283cb6`.
