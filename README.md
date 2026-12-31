# Luminor SBC

O Luminor SBC é um controlador de borda de sessões SIP para interligar PABXs e operadoras. A versão 0.1.0 reúne sinalização, mídia, roteamento, administração e diagnóstico em um nó Debian sem ambiente gráfico. A candidata `43a924bf` inclui as correções de segurança do OpenSIPS e do RTPengine, o inventário SIP e a fila W2 ordenada. A chamada TLS/SRTP da Standard, a transcodificação PCMU ↔ G.729 no W2 e o REGISTER passaram no Ryzen. A candidata também passou a chamada PCMA e os controles de origem e destino SIP entre uma VM isolada da Hostinger e a Lightsail. A instalação ativa da Hostinger usa `676f10f1`. [Manifesto e SBOM](docs/installation/v0.1.0-qualification-report.md#composição-43a924bf-com-opensips-3611) · [Chamada externa da candidata](docs/installation/v0.1.0-qualification-report.md#política-sip-e-chamada-externa-no-bundle-43a924bf)

## Arquitetura

- O **OpenSIPS 3.6 LTS** termina as pernas SIP no B2BUA, aplica as políticas de troncos e roteamento e coordena o failover.
- O **RTPengine** encaminha RTP e RTCP e aplica os perfis de mídia e transcodificação. SIP e RTP são processados localmente pelas engines.
- A **Management API**, o **Node Agent**, o **Console 2.0** e o **luminorctl** operam configuração, publicação, rollback e diagnóstico. O **PostgreSQL** armazena revisões, identidade e histórico. CDR, SIP Ladder e Routing Trace permitem consultar uma chamada e suas tentativas.

## Instalação inicial

Use Debian 13 amd64 limpo, com systemd como PID 1 e acesso administrativo por SSH. Provisione interfaces, endereços SIP e de mídia e regras do firewall antes da instalação. Restrinja as origens e destinos a troncos autorizados. Para o perfil Standard com RTCP W2, disponibilize um filesystem ext4 persistente e separado de `/` e `/var/lib`, conforme o manual. [Requisitos de hardware](docs/installation/unified-debian13.md#requisitos-de-hardware)

1. Obtenha a distribuição interna pelo canal autorizado e confira o SHA-256 do arquivo e o digest do manifesto antes da instalação. [Verificação da Standard/W2](docs/installation/unified-debian13.md#verificar-a-candidata-standardw2) · [Verificação da W2 v5](docs/installation/unified-debian13.md#verificar-a-candidata-w2-v5)
2. Adapte o perfil de troncos e a configuração de mídia aos endereços da bancada. Os exemplos indicam os campos exigidos. [Perfil de troncos](engines/opensips/templates/p1-trunks.example.json) · [Configuração RTPengine](engines/rtpengine/templates/p0.conf)
3. Execute o instalador primeiro com `--validate-input`. Depois que o preflight passar, execute novamente com os mesmos parâmetros e sem essa opção. O manual descreve o cache APT para instalação offline e os requisitos para NAT, IP direto e listeners nomeados. [Comandos de instalação](docs/installation/unified-debian13.md#executar-a-instalação) · [Ativação de RTCP W2](docs/installation/unified-debian13.md#habilitar-rtcp-w2-em-uma-instalação-limpa)

## Primeira chamada e acesso administrativo

Abra um túnel SSH para a API no loopback do SBC e acesse o Console pela estação de administração. O usuário inicial é `admin`. Leia a credencial inicial no próprio nó, no arquivo protegido indicado pelo manual, e use contas individuais com papéis e TOTP para a operação. [Acesso ao nó](docs/installation/unified-debian13.md#acesso-ao-nó) · [Papéis e MFA](docs/installation/management-api.md#mfa-por-totp)

Em uma bancada isolada, confirme a rota com o simulador. Faça a chamada a partir da origem autorizada e atenda no tronco de destino. Confira áudio nos dois sentidos, encerre pelo BYE e consulte o CDR e o Routing Trace. Se o tronco tiver SIP Ladder habilitado, compare as mensagens das duas pernas. Use `luminorctl health`, `luminorctl sip status` e `luminorctl media sessions` para verificar a prontidão e a drenagem. A captura PCAP é opcional e exige política específica e volume dedicado. [Captura e download](docs/installation/packet-capture.md) [Publicação e rollback](docs/installation/unified-debian13.md#publicação-e-rollback) · [Diagnóstico](docs/installation/unified-debian13.md#diagnóstico-de-chamadas-e-recuperação) · [Recuperação](docs/installation/restored-clean-debian13.md)

## Limites da candidata

O aceite comercial depende da homologação na topologia de destino. A prova da ordenação RTP usa o perfil síncrono da W2. O caso combinado da P5 e os controles externos pendentes estão na matriz. Os comprovantes de licença e os SBOMs são identificados por manifesto. [Matriz de aceite](TEST_MATRIX.md#rastreabilidade-da-definition-of-done-v010) · [Gates e limites](docs/development/v0.1.0-finalization.md#congelamento-de-funcionalidades-da-v010)

## Referências de operação

- [Instalação, hardware e atualização](docs/installation/unified-debian13.md) · [Arquitetura Standard/W2](docs/architecture/standard-w2-media-composition.md)
- [Administração e controle de acesso](docs/installation/management-api.md) · [Troncos SIP](docs/development/trunks-p1.md) · [Configuração de codecs](docs/installation/unified-debian13.md#perfis-de-transcodificação-e-dtmf)
- [CLI](docs/development/cli-v2/CLI_REFERENCE.md) · [Diagnóstico](docs/development/cli-v2/DIAGNOSTICS.md) · [Firewall](docs/installation/firewall-debian13.md)
- [Backup e restore](docs/installation/restored-clean-debian13.md#recuperação-com-inventário-sip-no-bundle-43a924bf) · [Publicação e rollback](docs/installation/unified-debian13.md#publicação-e-rollback)
- [Relatório de homologação](docs/installation/v0.1.0-qualification-report.md#síntese-da-candidata-43a924bf) · [Licenciamento](docs/installation/v0.1.0-qualification-report.md#licenciamento-e-procedência-g729-do-bundle-43a924bf) · [Changelog](CHANGELOG.md) · [Status](PROJECT_STATUS.md)
