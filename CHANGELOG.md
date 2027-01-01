# Histórico de versões

## Em desenvolvimento · acesso administrativo e suporte

- Redesenha Chamadas e CDRs e adiciona busca por origem e destino recebidos, filtros no servidor e catálogo de nós históricos. [Operação](docs/development/console-v2/operacao.md#chamadas-e-cdrs)

- Redesenha a Visão Geral do Console 2.0 com seis indicadores, saúde por componente, SIP Trunks e histórico de uma hora coletado no servidor. [Operação](docs/development/console-v2/operacao.md#visão-geral-operacional)

- Remove o código de ativação web. O Console 2.0 aceita o primeiro login por HTTPS com usuário e senha inicial e exige a troca antes de liberar os recursos administrativos.
- Adiciona autenticação SSH de suporte com desafio de sessão, verificador offline no SBC, aplicativo Windows e portal para a equipe. A distribuição assinada e o Netlify de produção seguem em homologação. [Operação e evidências](docs/installation/luminor-support-access.md)

## v0.1.0 · correções em homologação

A candidata `43a924bf` reúne os pacotes de instalação e recuperação para Debian 13 amd64, os SBOMs e os avisos de licenciamento conferidos. A publicação depende do aceite do cenário combinado da P5 e do relatório final. [Manifesto e hashes](docs/installation/v0.1.0-qualification-report.md#composição-43a924bf-com-opensips-3611) · [Pacote de recuperação](docs/installation/unified-debian13.md#pacote-de-recuperação-do-bundle-43a924bf) · [Condições de aceite](docs/installation/v0.1.0-qualification-report.md#condições-de-aceite-da-candidata)

- Atualiza o OpenSIPS para 3.6.11 LTS e compatibiliza os módulos Luminor e o instalador. A candidata `43a924bf` passou instalação, HMR, publicação e rollback em Debian 13. [Composição](docs/installation/v0.1.0-qualification-report.md#composição-43a924bf-com-opensips-3611) · [HMR e rollback](docs/installation/v0.1.0-qualification-report.md#hmr-publicação-e-rollback-no-bundle-43a924bf)
- Atualiza a base Debian do RTPengine para `12.5.1.31-1+deb13u1` e incorpora a correção oficial do CVE-2025-53399 ao executável usado pelos dois relays. [Pacote e fontes](docs/installation/v0.1.0-qualification-report.md#base-de-segurança-debian-no-bundle-66e10c64)
- O inventário SIP instalado confirma estado, rota e próximo salto das pernas ativas. A chamada PCMA W2 e a drenagem passaram na instalação e após reboot em Debian 13. [Inventário e reboot](docs/installation/v0.1.0-qualification-report.md#bundle-de-bancada-d6c2bf96-com-inventário-sip)
- Corrige a ultrapassagem de pacotes na fila de envio temporizado do W2 no perfil síncrono. A regressão instalada confirmou PCMU ↔ G.729, duas reofertas, ordem dos quatro fluxos, áudio, RTCP e rollback. [Correção e prova instalada](docs/installation/v0.1.0-qualification-report.md#correção-de-ordenação-rtp-no-bundle-97215e6d)
- O backup e a restauração instalados no bundle `43a924bf` preservaram a configuração do REGISTER, a telefonia PCMA W2 e a consulta ao inventário após restore e reboot. [Recuperação e provas](docs/installation/restored-clean-debian13.md#recuperação-com-inventário-sip-no-bundle-43a924bf)
- Confirma a política SIP de origem e destino em `43a924bf` entre a VM isolada da Hostinger e a Lightsail. Uma chamada autorizada passou com áudio, CDR e Ladder e as recusas 403 e 404 tiveram zero egresso. [Política e telefonia externas](docs/installation/v0.1.0-qualification-report.md#política-sip-e-chamada-externa-no-bundle-43a924bf)
- Ativa `43a924bf` na VPS Hostinger e confirma reboot, proteção local e a chamada PCMA pós-reboot. As recusas SIP 403 e 404 também passaram na instalação ativa, sem INVITE de egresso. [Ativação e chamada](docs/installation/v0.1.0-qualification-report.md#ativação-da-candidata-na-hostinger) · [Reboot](docs/installation/v0.1.0-qualification-report.md#reboot-e-proteção-local-na-hostinger-ativa)
- Conclui a homologação de rede Hostinger–Lightsail no WireGuard persistente. As chamadas PCMA confirmaram SIP 200, áudio nos dois sentidos, CDR, Ladder e zero sessões residuais. [Provas de rede](docs/installation/firewall-debian13.md#chamada-pcma-confirmada-pelo-enlace-persistente)
- Confirma no Chromium o acesso à API instalada, CDR, Routing Trace, SIP Ladder e revogação. O Ryzen também aprovou Opus, G.722, DTMF e o primeiro rollback após a retomada administrativa no mesmo manifesto. [Console](docs/installation/v0.1.0-qualification-report.md#console-20-no-bundle-43a924bf) · [Mídia](docs/installation/v0.1.0-qualification-report.md#opus-e-g722-no-bundle-43a924bf) · [Continuidade](docs/installation/v0.1.0-qualification-report.md#continuidade-administrativa-no-bundle-43a924bf)

## v0.1.0 · candidata Standard/W2 676f10f1

- Corrige a recusa de reofertas PCMU ↔ G.729 quando muda apenas o nome da sessão SDP. Na Hostinger, PCMA ↔ G.729 e PCMU ↔ G.729 passaram failover SIP 503, duas reofertas, áudio bilateral e rollback. [Reofertas e provas](docs/installation/v0.1.0-qualification-report.md#reofertas-com-nome-sdp-alterado-na-composição-676f10f1)
- Confirma publicação e rollback de manipulação numérica e HMR. O enlace entre VPSs também manteve a telefonia durante a parada da API, do Node Agent e do PostgreSQL. [Roteamento e rollback](docs/installation/v0.1.0-qualification-report.md#hmr-e-rollback-na-composição-676f10f1) · [Continuidade](docs/installation/v0.1.0-qualification-report.md#continuidade-sem-backend-na-composição-676f10f1)
- Valida Console 2.0, CDR, SIP Ladder, Routing Trace, RBAC, TOTP, revogação, Packet Capture e o pacote de suporte da CLI na Hostinger. [Console e acesso](docs/installation/v0.1.0-qualification-report.md#console-e-administração-na-composição-676f10f1) · [Packet Capture](docs/installation/v0.1.0-qualification-report.md#packet-capture-no-console-da-composição-676f10f1) · [Diagnostics](docs/installation/v0.1.0-qualification-report.md#diagnostics-toolkit-e-suporte-na-composição-676f10f1)
- Confirma backup, restauração em Debian limpo e reboot no Ryzen. A distribuição, a Hostinger e a VM restaurada têm SBOMs verificados. [Recuperação](docs/installation/restored-clean-debian13.md#restauração-e-reboot-em-676f10f1) · [Arquivo e índices](docs/installation/v0.1.0-qualification-report.md#reofertas-com-nome-sdp-alterado-na-composição-676f10f1)
- Confirma PCMA ↔ Opus nas duas orientações no Ryzen, com oito reofertas, mídia bilateral, RTCP e rollback. [Opus e evidências](docs/installation/v0.1.0-qualification-report.md#pcma-e-opus-na-composição-676f10f1)
- Confirma conversão SIP INFO ↔ RFC 4733 com INFO nas duas orientações, mídia PCMA e rollback. [DTMF e evidências](docs/installation/v0.1.0-qualification-report.md#conversão-dtmf-na-composição-676f10f1)
- Confirma os quatro pares G.722 ↔ PCMA/PCMU, oito reofertas, RTCP e recuperação após interrupção controlada. [G.722 e evidências](docs/installation/v0.1.0-qualification-report.md#g722-e-recuperação-da-configuração-na-composição-676f10f1)
- Verifica quota de uma sessão W2 com recusa SIP 503, diagnóstico por tentativa e readmissão após BYE. [Quota e evidências](docs/installation/v0.1.0-qualification-report.md#quota-e-readmissão-na-composição-676f10f1)

## v0.1.0 · candidata Standard/W2 eae1ce39

- Alinha o Doctor ao escopo de RC.2. A VPS completou atualização, rollback, reaplicação e uma chamada W2 com a revisão dual 6 preservada. [Pacote, SBOMs e ativação](docs/installation/v0.1.0-qualification-report.md#candidata-eae1ce39-com-a-correção-do-doctor)

## v0.1.0 · candidata Standard/W2 b84b7053

- Corrige a classificação de instâncias opcionais RC.2 desligadas e preserva o histórico no novo checkpoint. A Hostinger manteve a revisão 6 e as engines durante a atualização do Alpha. A chamada PCMA de controle passou. [Pacote, SBOMs e ativação](docs/installation/v0.1.0-qualification-report.md#composição-b84b7053-com-a-correção-do-health-intelligence)

## v0.1.0 · candidata Standard/W2 c2c15fee

- Inclui NG Standard e os caminhos Alpha no inventário da CLI. Passou instalação limpa no Ryzen e atualização do Alpha na Hostinger, com as engines e a revisão dual preservadas. [Arquivo, SBOMs e verificação](docs/installation/v0.1.0-qualification-report.md#candidata-c2c15fee-com-inventário-dual-da-cli)

## v0.1.0 · candidata de bancada Standard/W2 096f7a68

- Empacota a troca de portas remotas RTP e RTCP para o perfil W2 de PCMA restrito na revisão Debian `+w2pcma2+w2deferred5`. A VM no Ryzen confirmou áudio nas portas novas, preservação dos sockets locais e encerramento das sessões. [Instalação e capturas](docs/installation/v0.1.0-qualification-report.md#troca-de-portas-no-trio-recompilado)
- Reproduz o SBOM CycloneDX com 136 componentes e os hashes e avisos de licença dos 32 pacotes Debian. [Distribuição](docs/installation/v0.1.0-qualification-report.md#troca-de-portas-no-trio-recompilado)
- Confirma as portas RTCP explícitas anunciadas no SDP e o mesmo recibo na repetição do COMMIT. [PCAP e auditoria](docs/installation/v0.1.0-qualification-report.md#rtcp-explícito-e-repetição-do-commit-no-pcma2)
- Passa backup, restauração em Debian 13 limpo e reboot, com chamadas Standard SRTP e W2 PCMU ↔ G.729. [Recuperação](docs/installation/restored-clean-debian13.md#restauração-e-reboot-em-096f7a68)
- Reproduz o SBOM a partir das 509 identidades Debian da VM instalada por SSH e confere os avisos dos três pacotes próprios. [Arquivo e inventário](docs/installation/v0.1.0-qualification-report.md#arquivo-de-distribuição-e-inventário-instalado-do-pcma2)
- Confirma no pacote instalado por SSH a publicação de HMR, a chamada ativa no Console e o rollback para a revisão 1. [Console e rollback](docs/installation/v0.1.0-qualification-report.md#instalação-por-ssh-console-e-rollback-no-pcma2)
- Confirma a troca de portas iniciada pelo tronco e a preservação de RTP e RTCP após recusa SIP 488. [Troca iniciada pelo tronco](docs/installation/v0.1.0-qualification-report.md#troca-iniciada-pelo-tronco-no-pcma2) · [Prova de recusa](docs/installation/v0.1.0-qualification-report.md#recusa-488-e-preservação-da-mídia-no-pcma2)
- Qualifica na Hostinger a atualização conjunta, as chamadas W2 e Standard SRTP, o rollback de perfil e a persistência após reboot. [Provas na VPS](docs/installation/v0.1.0-qualification-report.md#standardw2-e-reboot-na-hostinger)

## v0.1.0 · candidata de bancada Standard/W2 b6216561

- Inclui o diagnóstico de prazo do Node Agent, com registro distinto para compilação e checagem OpenSIPS. Mantém os 32 pacotes Debian da candidata `a83325aa`. [Composição](docs/installation/v0.1.0-qualification-report.md#composição-standardw2-b6216561)
- Passou instalação por SSH, navegação no Console, chamada ativa, reescrita numérica e rollback. Os dois SBOMs foram reproduzidos, com 509 pacotes identificados na instalação por SSH. [Console e inventário](docs/installation/v0.1.0-qualification-report.md#console-instalado-e-chamada-ativa-em-b6216561)
- Passou backup, restauração em Debian limpo e reboot com chamadas Standard SRTP e W2 PCMU ↔ G.729. [Recuperação](docs/installation/restored-clean-debian13.md#restauração-e-reboot-em-b6216561)

## v0.1.0 · candidata de bancada Standard/W2 a83325aa

- Registra implantação, revisão e motivo da recusa no executor de publicação. A validação em Debian 13 confirmou HTTP 409, continuidade da chamada, preservação da configuração ativa e recuperação no rollback seguinte. [Prova instalada](docs/installation/v0.1.0-qualification-report.md#diagnóstico-de-validação-de-publicação-em-a83325aa)
- Confirma backup, restauração em destino limpo e partida após reboot com chamadas Standard SRTP e W2 PCMU ↔ G.729. [Recuperação](docs/installation/restored-clean-debian13.md#restauração-e-reboot-em-a83325aa)
- Vincula os 32 pacotes de distribuição e os 501 pacotes instalados aos dois SBOMs. Os três avisos próprios conferiram com os arquivos nos pacotes Debian. [Auditoria do pacote](docs/installation/v0.1.0-qualification-report.md#auditoria-do-arquivo-e-dos-sboms-de-a83325aa)

## v0.1.0 · candidata de bancada Standard/W2 12762952

- Corrige a sonda de compatibilidade do instalador Alpha em instalações com observabilidade Standard e confirma atualização e retorno durante uma chamada ativa. [Ciclo de atualização](docs/installation/v0.1.0-qualification-report.md#atualização-do-alpha-com-observabilidade-standard)

## v0.1.0 · candidata de bancada Standard/W2 be0404a1

- Exibe a política DTMF do perfil no Console 2.0, incluindo SIP INFO por perna, conversão direcional, RFC 4733 e desabilitação. [Pacote e verificação](docs/installation/v0.1.0-qualification-report.md#candidata-standardw2-com-modos-dtmf-no-console)

## v0.1.0 · candidata de bancada Standard/W2 91ac0f0b

- Integra a seleção do relay por diálogo e registra Standard ou W2 no Routing Trace. A instalação no Ryzen confirmou renegociação e áudio com o relay oposto parado. O Console 2.0 exibiu os dois modos recuperados do backup. [Instalação e Console](docs/installation/v0.1.0-qualification-report.md#candidata-standardw2-com-routing-manager-v2)
- Recupera os arquivos dos dois relays e a sinalização pelo snapshot formato 3. Os cenários de corte validaram rollback, retomada do rollback e recuperação do estado confirmado pelo PostgreSQL. [Recuperação](docs/installation/restored-clean-debian13.md#cortes-e-retomada-da-candidata-91ac0f0b)
- Empacota os 32 pacotes Debian e os utilitários de recuperação. Os SBOMs CycloneDX identificam a distribuição e os 501 pacotes da instalação ensaiada. [Verificação do pacote](docs/installation/unified-debian13.md#verificar-a-candidata-standardw2)
- Publica e reverte o listener SIP mTLS com SIP Ladder completo. A prova no Ryzen confirmou TLS 1.3 nas duas pernas antes e depois da mudança de endereço. [Listener mTLS](docs/installation/v0.1.0-qualification-report.md#listener-mtls-no-manifesto-91ac0f0b)
- Valida PCMA e PCMU ↔ G.722 nas quatro orientações, com oito reofertas, RTCP bilateral e rollback para ponte PCMA. [G.722 e recuperação](docs/installation/v0.1.0-qualification-report.md#g722-no-manifesto-91ac0f0b)

## v0.1.0 · distribuição interna W2 v5

- Integra a conversão fixa G.722 ↔ PCMA/PCMU com o trio W2 v5. A prova instalada no Ryzen confirmou oito reofertas, áudio e RTCP bilaterais, recuperação do perfil misto com Opus e rollback com chamada PCMA. [Prova instalada](docs/installation/v0.1.0-qualification-report.md#publicação-recuperação-e-rollback-da-conversão-fixa-instalada)
- Gera o arquivo interno com os 32 pacotes Debian, os utilitários de recuperação e o SBOM CycloneDX reproduzível. O manifesto `53499f7a` identifica o pacote em qualificação. [Arquivo e hashes](docs/installation/v0.1.0-qualification-report.md#arquivo-de-distribuição-interna-w2-v5)

## v0.1.0 · distribuição interna bb730d8d

- Inclui o diagnóstico da porta do PostgreSQL no instalador do Console. A montagem reutiliza o Alpha e os 32 pacotes Debian de `fdc94b59`. O arquivo com recuperação e o SBOM são reproduzíveis.
- Passou instalação limpa em Debian 13 no Ryzen, verificação de 40 arquivos pela CLI e chamada PCMA sobre VLAN com RTP e RTCP nos dois sentidos. A prova externa permanece na matriz. [Distribuição e evidências](docs/installation/v0.1.0-qualification-report.md#distribuição-interna-com-diagnóstico-postgresql)
- Restaurou o snapshot de `fdc94b59` em uma VM limpa, preservando configuração e histórico. A chamada de controle passou com failover SIP 503 → 200. O SBOM do destino vincula 501 pacotes Debian instalados. [Restauração e SBOM instalado](docs/installation/restored-clean-debian13.md#restauração-de-fdc94b59-em-bb730d8d)

- Confirmou persistência do snapshot após reboot e nova chamada PCMA com RTP e RTCP. A mesma distribuição completou chamadas em listeners TCP e UDP distintos e registrou os dois diálogos no SIP Ladder Standard. [Reboot](docs/installation/restored-clean-debian13.md#reboot-do-destino-restaurado-em-bb730d8d) · [Listeners](docs/installation/v0.1.0-qualification-report.md#listeners-tcp-e-udp-na-distribuição-bb730d8d)

## v0.1.0 · candidata interna fdc94b59

### Telefonia e mídia

- Integra OpenSIPS 3.6 LTS com B2BUA, RTPengine e políticas de roteamento publicadas pelo plano administrativo. O ensaio integrado confirmou manipulação de números, failover após SIP 503, rollback e continuidade de uma chamada durante a parada da API, do Node Agent e do PostgreSQL. [Ensaio integrado](docs/installation/v0.1.0-qualification-report.md#ssh-console-política-e-recuperação-em-fdc94b59)
- Valida PCMA e PCMU com transcodificação fixa para G.729, RTP e RTCP bidirecionais e retorno à ponte G.711 após rollback. Na chamada PCMU com re-INVITE de cada ponta, os quatro fluxos RTP mantiveram a ordem após a segunda renegociação. [Oferta inicial](docs/installation/v0.1.0-qualification-report.md#conversão-g711-e-g729-em-fdc94b59) · [Renegociação](docs/installation/v0.1.0-qualification-report.md#renegociação-do-perfil-fixo-pcmu-e-g729-em-fdc94b59)
- Valida PCMA ↔ Opus nas duas orientações, com renegociação, RTP, RTCP e associação de listeners nomeados ao SIP Ladder. [Chamadas e ciclo de rollback](docs/installation/v0.1.0-qualification-report.md#pcma-e-opus-com-listeners-nomeados-em-fdc94b59)
- Valida SIP mTLS e mídia RTP em endereços separados após restauração e reboot. A chamada de controle confirmou TLS 1.3 nas duas pernas SIP, RTP bilateral e SIP Ladder. [Prova em duas VMs](docs/installation/restored-clean-debian13.md#restauração-mtls-e-endereços-sip-e-rtp-em-fdc94b59)
- Confirma SIP e RTP/RTCP em endereços separados na VLAN 802.1Q 173 de uma VM Debian 13, com quadros marcados em ambos os sentidos e rede preservada pelo instalador. [Prova no Ryzen](docs/installation/v0.1.0-qualification-report.md#instalação-da-candidata-fdc94b59-na-vlan-do-ryzen)
- Corrige a conversão DTMF SIP INFO ↔ RFC 4733 no W2. O ensaio confirmou dígitos e duração com SIP INFO em cada perna, áudio PCMA autenticado sobre SRTP e remoção da sessão depois do BYE. [Prova instalada](docs/installation/v0.1.0-qualification-report.md#conversão-dtmf-instalada-no-manifesto-fdc94b59)

### Administração e observabilidade

- Integra Management API, Node Agent, Console 2.0 e `luminorctl`. A CLI consulta o estado do cluster PostgreSQL efetivo. A validação local confirmou RBAC, TOTP e revogação de sessões. [API](docs/installation/management-api.md) · [CLI](docs/installation/luminorctl.md) · [Console](docs/development/console-v2/ENTREGA.md)
- Integra CDR, SIP Ladder e Routing Trace. O snapshot integral conserva configurações, journals, filas e o histórico no PostgreSQL. O destino limpo conciliou três arquivos e dez tabelas do ensaio integrado e completou uma nova chamada. [Recuperação do ensaio integrado](docs/installation/restored-clean-debian13.md#restauração-do-ensaio-integrado-em-fdc94b59)
- Preserva o histórico de saúde durante o reinício do Node Agent e distingue a perda da telemetria SIP de uma parada da sinalização. A prova do exportador confirmou uma chamada PCMA durante a perda de telemetria. [Histórico de saúde](docs/installation/v0.1.0-qualification-report.md#histórico-de-saúde-após-falha-e-reinício-em-fdc94b59) · [Sonda SIP](docs/installation/v0.1.0-qualification-report.md#sonda-do-exportador-sip-instalada-em-fdc94b59)

### Instalação e distribuição

- O manifesto `fdc94b59329df1f1bbcebfc90c5783b53daeee7b5c191dd34f3205226e3f7893` identifica o arquivo interno com SHA-256 `79bcda79923b75ac3ba7cd2ee63769b026a6e51e4d9f9be955bb99d78ae3f898`. [Arquivo e SBOM da distribuição](docs/installation/v0.1.0-qualification-report.md#conversão-dtmf-instalada-no-manifesto-fdc94b59)
- Empacota a instalação offline para Debian 13 amd64 com 32 pacotes Debian, os utilitários de recuperação e os inventários de licenças. Valida a atualização e o retorno dos três pacotes W2 preservando a configuração e o histórico. [Guia de instalação e operação](docs/installation/unified-debian13.md) · [Upgrade e rollback](docs/installation/v0.1.0-qualification-report.md#upgrade-pareado-e-rollback-de-fdc94b59)
- Vincula o SBOM da instalação a 501 pacotes verificados nas duas VMs da P8. Os nove binários Go conferiram com os hashes das entradas da varredura histórica, com a revisão do catálogo registrada. [SBOM instalado](docs/installation/v0.1.0-qualification-report.md#sbom-da-instalação-de-fdc94b59) · [Identidade dos binários](docs/installation/v0.1.0-qualification-report.md#identidade-dos-executáveis-go-em-fdc94b59)

### Critérios pendentes de homologação

Esta candidata destina-se à validação interna. A entrega comercial exige concluir o cenário na topologia candidata, os critérios residuais de SIP e mídia e os controles externos previstos na matriz. A distribuição da RC.2 usa autorização própria. A etapa de 72 horas está dispensada e as medições históricas de capacidade continuam vinculadas às topologias e aos manifestos em que foram realizadas. [Matriz de aceite](TEST_MATRIX.md#rastreabilidade-da-definition-of-done-v010) · [Procedência da RC.2](docs/installation/transcoding-rc2.md)
