# Pacote Debian de configuração das engines

Em um host Linux de build com `dpkg-deb`, execute a partir da raiz do repositório:

```bash
bash installer/packages/build-config-deb.sh 0.1.0~dev1 /tmp/luminor-config-deb
```

O diretório deve ser novo. O build gera `luminor-sbc-config_0.1.0~dev1_all.deb` e `SHA256SUMS`. O pacote contém o preflight, a sonda NG, exemplos de configuração e unidades systemd. A versão de desenvolvimento abrange as engines SIP e RTP. API, agente e interface administrativa ainda dependem dos seus pacotes.

Na VM Debian 13 amd64 dedicada, configure o APT oficial da série OpenSIPS 3.6. Confirme que a instalação fornece `b2b_logic.so`, `rtp_relay.so` e `rtpengine.so`. Antes de ativar as unidades Luminor, libere as portas da bancada de serviços padrão que possam ter sido iniciados pelos pacotes de dependência.

```bash
cd /tmp/luminor-config-deb
sha256sum -c SHA256SUMS
sudo apt install ./luminor-sbc-config_0.1.0~dev1_all.deb
```

O pacote deixa os exemplos em `/usr/share/luminor/sbc/examples/`. Prepare a configuração com os endereços da bancada e coloque os arquivos em `/etc/luminor/sbc/opensips.cfg` e `/etc/luminor/sbc/rtpengine.conf`. Ajuste `mpath` para o diretório em que os módulos foram instalados. Use configurações legíveis pelos serviços e mantenha segredos fora dos exemplos. Para o primeiro ciclo, use o perfil PCMA sem Digest ou TLS. Os perfis com credenciais e certificados ainda precisam de validação sob as unidades systemd.

```bash
sudo systemctl daemon-reload
sudo systemctl start luminor-sbc-signaling.service
sudo journalctl -u luminor-sbc-media.service -u luminor-sbc-signaling.service --no-pager
```

O serviço SIP aguarda a sonda NG do RTPengine e valida seu arquivo com `opensips -C`. A mídia é iniciada em userspace. Na validação, confirme os dois serviços ativos, execute a chamada PCMA, verifique áudio e consulte os logs. Ao remover o pacote, pare as duas unidades antes de desinstalar. Os arquivos colocados manualmente em `/etc/luminor/sbc/` ficam fora do conteúdo do pacote.

## Instalar pelo script da P3

Na VM, instale previamente as dependências Debian indicadas acima e deixe livres as portas das engines. Prepare um diretório com `opensips.cfg` e `rtpengine.conf` de laboratório, incluindo o `mpath` correto. Use um SHA-256 obtido de uma fonte confiável e separada do arquivo que será instalado.

```bash
sudo bash installer/install.sh --profile standalone --non-interactive \
  --package /tmp/luminor-config-deb/luminor-sbc-config_0.1.0~dev1_all.deb \
  --sha256 "$EXPECTED_SHA256" --config-dir /tmp/luminor-p0-config \
  --private-ip 192.168.56.20 --start
```

O script verifica o pacote, executa o preflight na primeira configuração e instala as duas configurações juntas. Uma segunda execução com a mesma versão e o mesmo conteúdo preserva os arquivos. Se a configuração local divergir ou a versão instalada for outra, o script encerra sem substituí-las. `--start` pede inicialização imediata, sem habilitar os serviços no boot. O script instala somente o pacote de configuração das engines. A instalação de dependências, a atualização de versões e os demais componentes do produto ainda exigem seus próprios fluxos.

[APT do OpenSIPS](https://apt.opensips.org/) · [Arquivos do pacote RTPengine no Debian 13](https://packages.debian.org/trixie/amd64/rtpengine-daemon/filelist)
