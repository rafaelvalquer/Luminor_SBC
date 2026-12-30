# Luminor SBC

O Luminor SBC é um controlador de borda de sessões SIP para interligar PABXs e operadoras. A versão 0.1.0 reúne sinalização, mídia, roteamento, administração e diagnóstico em um nó Debian sem ambiente gráfico. O Ryzen validou a base Standard/W2 `91ac0f0b` e a variante `be0404a1` com a correção dos modos DTMF no Console 2.0. O manifesto `12762952` corrige o instalador Alpha e passou a instalação limpa e o ciclo de atualização e retorno no Ryzen. A W2 v5, manifesto `53499f7a`, é a referência instalada na Hostinger. Consulte a matriz para saber em qual manifesto e topologia cada recurso foi verificado. [Instalador corrigido](docs/installation/v0.1.0-qualification-report.md#atualização-do-alpha-com-observabilidade-standard) · [Candidata do Console](docs/installation/v0.1.0-qualification-report.md#candidata-standardw2-com-modos-dtmf-no-console) · [Base Standard/W2](docs/installation/v0.1.0-qualification-report.md#candidata-standardw2-com-routing-manager-v2) · [W2 v5 na Hostinger](docs/installation/v0.1.0-qualification-report.md#instalação-e-chamadas-da-w2-v5-na-hostinger) · [Matriz de aceite](TEST_MATRIX.md#rastreabilidade-da-definition-of-done-v010)

## Arquitetura

- O **OpenSIPS 3.6 LTS** termina as pernas SIP no B2BUA, aplica as políticas de troncos e roteamento e coordena o failover.
- O **RTPengine** encaminha RTP e RTCP e aplica os perfis de mídia e transcodificação. SIP e RTP são processados localmente pelas engines.
- A **Management API**, o **Node Agent**, o **Console 2.0** e o **luminorctl** operam configuração, publicação, rollback e diagnóstico. O **PostgreSQL** armazena revisões, identidade e histórico. CDR, SIP Ladder e Routing Trace permitem consultar uma chamada e suas tentativas.

## Instalação inicial

Use Debian 13 amd64 limpo, com systemd como PID 1 e acesso administrativo por SSH. Provisione interfaces, endereços SIP e de mídia e regras do firewall antes da instalação. Restrinja as origens e destinos a troncos autorizados. Para o perfil Standard com RTCP W2, disponibilize um filesystem ext4 persistente e separado de `/` e `/var/lib`, conforme o manual.

1. Obtenha a distribuição interna pelo canal autorizado e confira o SHA-256 do arquivo e o digest do manifesto antes da instalação. [Verificação da Standard/W2](docs/installation/unified-debian13.md#verificar-a-candidata-standardw2) · [Verificação da W2 v5](docs/installation/unified-debian13.md#verificar-a-candidata-w2-v5)
2. Adapte o perfil de troncos e a configuração de mídia aos endereços da bancada. Os exemplos indicam os campos exigidos. [Perfil de troncos](engines/opensips/templates/p1-trunks.example.json) · [Configuração RTPengine](engines/rtpengine/templates/p0.conf)
3. Execute o instalador primeiro com `--validate-input`. Depois que o preflight passar, execute novamente com os mesmos parâmetros e sem essa opção. O manual descreve o cache APT para instalação offline e os requisitos para NAT, IP direto e listeners nomeados. [Comandos de instalação](docs/installation/unified-debian13.md#executar-a-instalação) · [Ativação de RTCP W2](docs/installation/unified-debian13.md#habilitar-rtcp-w2-em-uma-instalação-limpa)

## Primeira chamada e acesso administrativo

Abra um túnel SSH para a API no loopback do SBC e acesse o Console pela estação de administração. O usuário inicial é `admin`. Leia a credencial inicial no próprio nó, no arquivo protegido indicado pelo manual, e use contas individuais com papéis e TOTP para a operação. [Acesso ao nó](docs/installation/unified-debian13.md#acesso-ao-nó) · [Papéis e MFA](docs/installation/management-api.md#mfa-por-totp)

Em uma bancada isolada, confirme a rota com o simulador. Faça a chamada a partir da origem autorizada e atenda no tronco de destino. Confira áudio nos dois sentidos, encerre pelo BYE e consulte o CDR e o Routing Trace. Se o tronco tiver SIP Ladder habilitado, compare as mensagens das duas pernas. Use `luminorctl health`, `luminorctl sip status` e `luminorctl media sessions` para verificar a prontidão e a drenagem. A captura PCAP é opcional e exige política específica e volume dedicado. [Captura e download](docs/installation/packet-capture.md) [Publicação e rollback](docs/installation/unified-debian13.md#publicação-e-rollback) · [Diagnóstico](docs/installation/unified-debian13.md#diagnóstico-de-chamadas-e-recuperação) · [Recuperação](docs/installation/restored-clean-debian13.md)

## Limites da candidata

O aceite comercial depende da homologação na topologia de destino. A persistência externa, os critérios residuais de SIP e mídia e os controles de segurança externos permanecem registrados na matriz. A variante experimental de ordenação RTP e os artefatos RC.2 têm condições próprias de promoção e distribuição. Os comprovantes de licença e os SBOMs são identificados por manifesto. [Qualificação e limites](docs/installation/v0.1.0-qualification-report.md) · [Licenças e entregáveis](docs/development/v0.1.0-finalization.md#referências-da-candidata-interna-atual)
