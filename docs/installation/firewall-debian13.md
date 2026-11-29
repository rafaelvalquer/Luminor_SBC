# Firewall do SBC no Debian 13

Defina as redes de sinalização e de mídia separadamente. Para a topologia padrão do laboratório:

```bash
python3 infrastructure/nftables/render-firewall.py --bind 192.168.56.20 \
  --sip-peer 192.168.56.10/32 --sip-peer 192.168.56.30/32 \
  --media-peer 192.168.56.10/32 --media-peer 192.168.56.30/32 \
  --media-ports 20000-20199 --out /tmp/luminor-sbc.nft
```

Se o pacote de configuração estiver instalado, o gerador também fica em `/usr/lib/luminor/sbc/render-firewall.py`. Use o IP local em `--bind`, inclusive em nuvem com NAT 1:1. Informe a faixa efetivamente configurada no RTPengine.

Revise a tabela gerada. Quando os testes na VM forem retomados, execute `sudo nft --check --file /tmp/luminor-sbc.nft` antes de aplicar com `sudo nft --file /tmp/luminor-sbc.nft`. O arquivo substitui a tabela `inet luminor_sbc` em uma transação e preserva as outras tabelas. A política aplica bloqueios por origem às portas SIP e RTP no IP indicado. O controle NG continua restrito ao loopback. A política existente também precisa permitir o tráfego dos peers autorizados.

Confirme o acesso SSH, execute uma chamada de um peer autorizado e confira o contador de bloqueio em uma tentativa feita por uma origem de laboratório fora das listas. A execução do gerador não modifica regras no host e o instalador não ativa nem persiste a tabela. Para remover apenas essa política da bancada, use `sudo nft delete table inet luminor_sbc`. [Manual nftables do Debian 13](https://manpages.debian.org/trixie/nftables/nft.8.en.html)

## Evidência em namespace isolado

Na VM Debian 13.7 com nftables 1.1.3, o arquivo passou em `nft --check` e foi aplicado duas vezes no namespace de teste. Uma tabela de controle permaneceu presente. Os contadores registraram um datagrama descartado na regra SIP/UDP e outro na regra RTP, ambos de origem fora das listas. Uma chamada autorizada completou com 200 pacotes PCMA sem lacunas em cada ponta e áudio correspondente em 20/20 janelas. A política do host antes e depois era vazia e os arquivos de evidência eram idênticos. O acesso SSH permaneceu disponível.

Para reproduzir com `nft` disponível, execute `sudo env LUMINOR_LAB_TEST_FIREWALL=1 bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p3-firewall`. O runner só aplica as regras no namespace e grava os contadores em `firewall-denied.json`. Os artefatos da execução estão em `/var/tmp/luminor-p3-nft.XqEWoK`. O SHA-256 de `run/call.pcap` é `4b180e694b10852e03dd0663838c5aab05f272ad16f25d9087d048531f1604bf`.
