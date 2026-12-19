# Instalador único da v0.1.0 para Debian 13

O instalador reúne os pacotes de sinalização e mídia, PostgreSQL, migrações, API, console estático, CDR e o Diagnostics Toolkit. O SIP Ladder pode ser habilitado explicitamente para cada tronco de entrada autorizado. O comando pressupõe Debian 13 amd64 limpo, systemd como PID 1 e a interface SIP já configurada. A API e o controle NG ficam no loopback.

## Preparar o conjunto distribuível

Use `installer/packages/build-unified-bundle.sh ALPHA_TAR_GZ PACKAGE_DIR OUTPUT_DIR`. O diretório de pacotes deve conter OpenSIPS 3.6, os módulos de autenticação da mesma versão, os cinco pacotes Luminor de configuração, módulos OpenSIPS, RTPengine, CDR e SIP Ladder e os `.deb` oficiais do catálogo [`installer/diagnostics-packages.txt`](../../installer/diagnostics-packages.txt). O manifesto cobre o catálogo e o conteúdo dos `.deb`. A montagem imprime o digest raiz para `--manifest-sha256`. Distribua esse digest por um canal confiável.

Em um host de preparação Debian 13 amd64, atualize os índices APT autenticados e baixe as versões candidatas do Debian a partir da raiz do checkout:

```bash
mapfile -t packages < <(cut -d ' ' -f 1 installer/diagnostics-packages.txt)
(cd "$PACKAGE_DIR" && apt-get download "${packages[@]}")
```

O catálogo mantém `htop` e `sngrep`. `bind9-dnsutils` fornece o pacote virtual `dnsutils` no Debian 13. [Pacote virtual no Debian](https://packages.debian.org/trixie/dnsutils)

O host precisa ter os repositórios Debian Trixie e Debian Security configurados para resolver as dependências. O instalador respeita o pin exato do `rtpengine-daemon` declarado pelo pacote Luminor. Em operação offline, preserve os índices APT e pré-carregue o cache das dependências transitivas para a mesma imagem Debian. Os bundles históricos de sete e nove pacotes continuam aceitos com a cobertura original de diagnósticos. Para o de sete pacotes, inclua `htop` e `sngrep` no cache. O instalador faz o APT rodar sem acesso à rede nessa modalidade.

Para instalações a partir de ISO ou Cloud, a imagem Debian deve entregar o bundle verificado e executar `installer/install-v0.1.sh`. Esse é o mesmo ponto de entrada do script e instala as ferramentas em `/usr/bin`. Os pipelines de ISO e Cloud próprios ainda estão pendentes nesta frente.

## Executar a instalação

Prepare um perfil JSON aceito pelo compilador OpenSIPS e um `rtpengine.conf` com `interface` igual ao endereço já atribuído ao host e `listen-ng = 127.0.0.1:2223`. Então execute, a partir de um checkout confiável ou do diretório distribuído após verificação da origem do artefato.

```bash
sudo bash installer/install-v0.1.sh \
  --release-dir /srv/luminor-release \
  --manifest-sha256 HASH_PUBLICADO \
  --profile /srv/profile.json \
  --media /srv/rtpengine.conf \
  --private-ip 192.168.56.20 \
  --node sbc-01
```

Acrescente `--sip-ladder-trunk pbx` se o tronco `pbx` deve emitir HEP. Repita a opção para outros troncos autorizados. Para habilitar captura, mantenha a dupla OpenSIPS e coletor em um namespace de rede confiável. Use `--offline` quando o cache APT estiver preparado. Use `--validate-input` para conferir o inventário, as dependências fixadas e os hashes antes da instalação.

O instalador recusa uma instalação existente para preservar a configuração e as credenciais. Em uma instalação nova, o usuário administrativo é `admin`. Recupere a senha inicial no host, no arquivo protegido `/etc/luminor/sbc/alpha/initial-admin-password`, e abra `http://127.0.0.1:8080/` por um túnel SSH quando o acesso for remoto. O login e os arquivos de mídia e sinalização ficam no host. Para atualização ou recuperação, use o [fluxo de restauração](restored-clean-debian13.md).

O APT registra as ferramentas do catálogo como instaladas manualmente. Isso preserva os pacotes durante a limpeza automática sem bloquear atualizações do Debian. O instalador preserva versões iguais ou mais recentes já configuradas na imagem base. Para atualizar um SBC já instalado, use o fluxo de atualização e recuperação. Um segundo provisionamento do SBC continua recusado antes de sobrescrever o ambiente existente. Em uma atualização que restaura o SBC em outro host, use o bundle atual. [Diagnóstico e permissões](luminorctl.md#ferramentas-de-suporte-no-host) · [apt-mark](https://manpages.debian.org/trixie/apt/apt-mark.8.en.html)

No bundle do Toolkit, a coleta periódica do `sysstat` fica desativada por debconf e pelos masks das unidades. O `dumpcap` permanece sem privilégios de captura e o helper do `mtr-tiny` é restrito à conta root por override persistente do `dpkg`. Imagens com coleta `sysstat` já habilitada, privilégios de captura preexistentes em `dumpcap` ou overrides e diversões incompatíveis exigem revisão administrativa antes do provisionamento. [sysstat no Debian](https://packages.debian.org/trixie/sysstat) · [tshark no Debian](https://packages.debian.org/trixie/tshark) · [mtr-tiny no Debian](https://packages.debian.org/trixie/mtr-tiny)

## Validação em Debian 13 limpo

Em 14/12/2026, o executor `lab/verify-unified-clean-debian.sh` chamou o instalador uma vez em um guest descartável Debian 13.8 amd64, com systemd como PID 1 e rede privada em systemd-nspawn na Hostinger. A raiz veio do debootstrap, com índices e cache APT pré-carregados para o modo offline. O executor preparou os endereços de teste com iproute2. Antes da execução não havia PostgreSQL, OpenSIPS, RTPengine nem componentes Luminor instalados.

- Um digest incorreto foi recusado antes da instalação. O comando com o digest válido instalou e habilitou as unidades e deixou PostgreSQL, OpenSIPS, RTPengine, API, Node Agent, CDR e SIP Ladder ativos. A segunda execução foi recusada com os hashes da configuração preservados. Os endereços e rotas IPv4 e IPv6 permaneceram iguais.
- SIPp estabeleceu e encerrou uma chamada PCMA pelas duas pernas B2BUA instaladas. O áudio reconstruído da captura teve 200 pacotes por ponta, sem duplicatas nem amostras ausentes. Os dois tons, 880 Hz no UAC e 440 Hz no UAS, passaram em 20 de 20 janelas de cada lado, totalizando quatro segundos por direção. A consulta NG final retornou zero sessões.
- O PostgreSQL armazenou cinco marcos de CDR e dez mensagens Ladder, cinco em cada perna. O Chrome autenticou no console instalado, exibiu as dez linhas do Ladder e três entradas do CDR da mesma chamada e confirmou o logout.
- O guest e o proxy descartáveis foram encerrados. O SBC e o gerador do ensaio de 72 horas continuaram ativos, com os mesmos horários de início.

O bundle validado usou o Alpha de `4d09b71570165d6710b84caa2234456d39fb34f2`, OpenSIPS e módulos de autenticação `3.6.10-1`, módulos Luminor `0.1.0~lab2`, pacotes de RTPengine e configuração `0.1.0~pilot1`, daemon Debian `12.5.1.31-1`, CDR e SIP Ladder `0.1.0~unified1` e PostgreSQL `17.12-0+deb13u1`. A homologação integral ainda depende do conjunto final de pacotes e dos demais itens da [matriz](../../TEST_MATRIX.md#rastreabilidade-da-definition-of-done).

| Arquivo da validação | SHA-256 |
| --- | --- |
| Manifesto raiz | `cf56a45659ebc520a4dfe01c49b85473a57e86e7ea242735c960514972222ad9` |
| Instalador único | `16d9d67e89451a2348a1f14881c01a8b8cfddb627061d9ce0e467de48f1b3499` |
| Alpha instalado | `d7454963d08e9665c83ad63d2499ab19f8da403e856f8868fed77a38e036d8b0` |
| Captura da chamada | `7f4b5e727ca9c23d91f9e97c7e61e066cc217fe5b3a5af998e819769b5c6af26` |
| Captura da tela no Chrome | `f5eaf111527e0f1116703443eab1b70075016a7bbd0525537dd2eacc7c581c79` |
