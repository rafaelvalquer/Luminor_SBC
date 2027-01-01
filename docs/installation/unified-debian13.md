# Instalador único da v0.1.0 para Debian 13

O instalador reúne os pacotes de sinalização e mídia, PostgreSQL, migrações, API, console estático, CLI, CDR e o Diagnostics Toolkit. O SIP Ladder pode ser habilitado explicitamente para cada tronco de entrada autorizado. O comando pressupõe Debian 13 amd64 limpo, systemd como PID 1 e a interface SIP já configurada. O controle NG e os coletores administrativos usam os listeners locais. Para disponibilizar o Console ao cliente, configure a interface de gestão durante a instalação.

Em novas instalações, o banner azul do Luminor SBC aparece após a autenticação no console local e no SSH em shells interativos de login. O terminal precisa suportar cores para exibir o azul. Para desativar o banner, defina ENABLED=no em /etc/luminor/sbc/banner.conf. Comandos SSH automatizados e transferências de arquivos continuam com a saída normal.

A instalação limpa de 96c86f9 em Debian 13 QEMU sem NIC conferiu o azul no console de teste e no OpenSSH interativo. Comandos SSH com e sem TTY e uma transferência SCP passaram. A opção ENABLED=no suprimiu o banner no próximo login. O SHA-256 do índice de evidências é 5315e79cbca80eb30ad18e441c883f0684d36d32e76a5c288348c58d9e3252a2.

A regressão ampliada na mesma VM ficou pendente. O instalador registrou a inicialização do serviço de SSH de suporte, mas a checagem seguinte encontrou ssh.service inativo. A contraprova reproduziu o estado antes de iniciar o ensaio do banner. O SHA-256 do índice da contraprova é 8d66b5cb4452961651a6e363cc11fbd52da570d89322b318b83f5468a22d2dc6.

## Requisitos de hardware

O preflight de produção exige ao menos 2 vCPUs, 3.800 MiB de RAM utilizável e 10 GiB livres no filesystem que contém `/opt`. Para RTCP W2, prepare também a montagem ext4 persistente em dispositivo distinto de `/` e de `/var/lib`. Dimensione a retenção de observabilidade e de capturas no volume dedicado de acordo com a instalação. As medições de capacidade permanecem vinculadas às cargas e topologias ensaiadas. [Preflight](../../installer/preflight.sh) · [Volume W2](#habilitar-rtcp-w2-em-uma-instalação-limpa) · [Referências de capacidade](../development/v0.1.0-finalization.md#evidências-de-limite-funcional-e-carga-histórica)

## Administração e operação

### Acesso ao nó

Em um nó provisionado com rede de gestão, abra `https://IP_DO_SBC:8080`. Confira a impressão digital e a confiança no certificado entregue pela equipe instaladora. A estação de ativação usa `admin`, a senha inicial `luminor` e o código por instalação no campo **Primeiro acesso**. O Console abre somente a troca da senha. Após a troca, o acesso pela rede de gestão usa a nova senha. Mantenha a porta 8080 acessível apenas às redes de administração autorizadas.

Para um nó provisionado em loopback com a senha inicial aleatória, abra um túnel SSH da estação administrativa para a API. Substitua o usuário e o host pelos valores provisionados e confira a chave do host conforme a política de acesso.

```bash
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:8080:127.0.0.1:8080 operador@sbc.exemplo
```

Com o túnel aberto, acesse `http://127.0.0.1:8080/`. O administrador provisiona contas individuais com o papel adequado. A API verifica permissões em cada operação. Conta `viewer` pode consultar a saúde. Inventário e mídia exigem as permissões correspondentes. Publicação exige `config:deploy`. Use o procedimento de inscrição TOTP da API para proteger as sessões administrativas. [Papéis e MFA](management-api.md#mfa-por-totp)

### Publicação e rollback

1. Confira o inventário de interfaces e anote os IDs da revisão e da implantação ativas. Crie o rascunho, compare o artefato gerado com a revisão atual, simule a rota e valide a revisão.
2. Na janela de mudança, registre a publicação com autorização de reinício e a implantação ativa esperada. Use o Console com deploy habilitado no build, a API ou `luminorctl config apply --restart --expected-active ID_ATIVO ID_REVISAO`. O retorno da solicitação indica `pending`.
3. No SBC, execute `sudo systemctl start luminor-sbc-deploy.service`. Consulte `luminorctl config deployment ID_OPERACAO` até `applied` ou falha. Confirme o hash da revisão aplicada e faça uma chamada de teste até o BYE. Confira áudio nos dois sentidos, rota, mídia e o registro da chamada.
4. Para reverter, selecione a revisão anterior no histórico do Console com deploy habilitado ou use `luminorctl config rollback --restart --expected-active ID_ATIVO ID_REVISAO_ANTERIOR`. Execute e acompanhe o serviço da mesma forma. Para `applying` interrompido ou `recovery_required`, siga o procedimento de recuperação da operação pelo ID.

Os IDs de revisão e de operação são distintos. `config deployment --current` retorna a operação ativa e a mais recente. Os comandos autenticados da CLI exigem o token em arquivo privado de modo 0600. [Console 2.0](../development/console-v2/ENTREGA.md) · [Configuração pela CLI](luminorctl.md#configuração) · [Executor e recuperação](management-api.md#executor-local-de-publicação)

Se a publicação ou o rollback falhar, consulte a operação pelo ID e confira se a implantação ativa ainda corresponde à revisão registrada antes da tentativa. No caso de HTTP 503 na validação, correlacione o log do executor com o do Node Agent na janela da operação. O Node Agent registra a etapa `compile_profile` ou `check_opensips`, o motivo e a duração da etapa. O executor que recebe a recusa da validação encerra a operação antes de ativar o artefato. [Evidência do HTTP 503](v0.1.0-qualification-report.md#continuidade-administrativa-no-bundle-43a924bf)

```bash
sudo journalctl -u luminor-sbc-deploy.service -u luminor-sbc-agent.service \
  --since '10 minutes ago' --no-pager
```

Em `sip_listeners`, declare cada endereço local, porta e transporte. Se o trunk usa NAT, registre também o endereço e a porta anunciados nesse listener. Selecione o listener pelo campo `listener` do trunk e mantenha o bind principal no `listener` do perfil. Provisione os endereços e VLANs no Debian antes de publicar. O Node Agent informa o inventário observado do host. Para trunks UDP ou TCP com FQDN, confirme o IPv4 aprovado no rascunho e registre a associação em `resolved_endpoints`. Siga os requisitos de [IP público direto](#ip-público-direto) para trunk com IPv4 público. Mudanças de associação passam por uma nova revisão. [Contrato da revisão](../development/v0.1.0-finalization.md#gates-de-promoção)

Use uma rota por transporte SIP. O listener de cada trunk e as duas pernas da rota devem usar o mesmo transporte. Quando a rota aponta para um grupo de operadoras, todos os destinos do grupo seguem o transporte da origem. Um mesmo nó pode atender rotas TCP e UDP em listeners distintos.

### Perfis de transcodificação e DTMF

No rascunho, declare os perfis em `media_profiles` e vincule cada rota ao perfil desejado pelo campo `media_profile`. Para uma conversão fixa, `allowed_codecs` indica o codec aceito no ingresso e `transcode_to` indica o codec oferecido no egresso. Os perfis abaixo usam RTP/AVP nos dois lados. Uma rota com a orientação oposta usa o perfil inverso.

```json
{
  "media_profiles": {
    "pcma-opus": {
      "caller": "rtp",
      "callee": "rtp",
      "allowed_codecs": ["PCMA"],
      "transcode_to": "opus",
      "telephone_event": false
    },
    "opus-pcma": {
      "caller": "rtp",
      "callee": "rtp",
      "allowed_codecs": ["opus"],
      "transcode_to": "PCMA",
      "telephone_event": false
    },
    "dtmf-info-no-chamador": {
      "caller": "rtp",
      "callee": "rtp",
      "allowed_codecs": ["PCMA"],
      "telephone_event": true,
      "dtmf_info_leg": "caller"
    },
    "dtmf-info-no-tronco": {
      "caller": "rtp",
      "callee": "rtp",
      "allowed_codecs": ["PCMA"],
      "telephone_event": true,
      "dtmf_info_leg": "callee"
    }
  }
}
```

Em perfis com `dtmf_info_leg`, escolha a perna que usa SIP INFO. A outra perna negocia `telephone-event` pelo RTP. Sinalização SIP mTLS pode ser usada com RTP/AVP. A conversão SIP INFO ↔ RFC 4733 na composição Standard/W2 exige RTP/AVP. Use perfis separados para as rotas que precisam de DTMF e para as que usam conversão fixa de codec.

Simule a rota, valide o rascunho e siga o procedimento de publicação. Confira oferta e resposta SDP de cada perna, áudio nos dois sentidos e os dígitos nos perfis DTMF. Para Opus, associe o tipo de payload ao `a=rtpmap` do SDP da chamada, pois o número é dinâmico. [Publicação e rollback](#publicação-e-rollback)

Os quatro perfis do exemplo compilaram com o pacote `luminor-sbc-config` do manifesto `676f10f1`, em um perfil de bancada com quatro rotas e a composição Standard/W2. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-676f10f1-codecs.TVStjb/manual.BnK1NC/SHA256SUMS` conferiu com SHA-256 `913512ac4a567efb69d19f1016d7b5b7604c2522864308417907e23d5544923e`.

### Atualização do plano administrativo

Use a atualização isolada do Alpha quando a mudança se limitar ao plano administrativo e os pacotes Debian e as migrações do destino e do retorno forem compatíveis. Verifique os dois bundles com `luminorctl upgrade --check` e guarde a configuração e o backup coordenado antes da mudança. A partir da raiz extraída do arquivo verificado, extraia `bundle/alpha.tar.gz` em um diretório privado. Leia o commit completo em `COMMIT` dentro do Alpha extraído e execute `sudo bash bundle/lab/install-alpha-console.sh COMMIT_COMPLETO DIRETÓRIO_DO_ALPHA_EXTRAÍDO`. Avise os operadores da janela de indisponibilidade da API, do Agent e do PostgreSQL.

A CLI com o executor empacotado oferece a atualização do Alpha sobre o trio Debian instalado. O comando compara o conteúdo do trio, as unidades e as migrações do Alpha, e exige que a base já tenha todas as migrações esperadas. Em instalação com REGISTER gerenciado, o PostgreSQL da sinalização mantém a identidade, o socket e o processo durante a troca administrativa.

```bash
sudo luminorctl upgrade --apply --alpha-only \
  --release-dir /mnt/release/bundle --manifest-sha256 SHA256_DO_MANIFESTO
```

Para voltar a uma revisão Alpha compatível, aponte o mesmo comando para o bundle autenticado daquela revisão. O modo `--check` continua disponível para verificar integridade antes da janela.

Para uma instalação anterior do REGISTER que ainda não guarda o perfil de instalação em `/etc/luminor/sbc/registrant-profile.json`, a atualização verifica o perfil da revisão publicada correspondente ao artefato ativo. Se a configuração ainda estiver na revisão inicial do instalador, publique um perfil compatível com os endpoints registrados antes da atualização.

O trio de ensaio `alphaupgrade1+w2deferred5` foi montado e conferido em Debian 13. O pacote de configuração entrega `upgrade-alpha.sh` e `install-alpha-console.sh` como arquivos regulares em `/usr/lib/luminor/sbc/recovery/`, com proprietário `root:root`, modo 0644 e hashes idênticos aos do código-fonte. O índice `LuminorP7Recovery:/root/luminor-p7/v010-alpha-upgrade-candidate-h30f2s7j/SHA256SUMS` tem SHA-256 `625dad03ca1fa6f78e7b957f4df47ffbbb4e0696381b7e3d399632cd6b18b231`.

O destino de ensaio `462a4d3bfa1babee073eaf801e5ecaea7f81f0dba9c836d26f42d0a69ac40b8b` produziu duas cópias idênticas do arquivo de distribuição e do SBOM CycloneDX 1.5. O SBOM tem 139 componentes e cobre os 35 pacotes Debian com evidência de licença. O arquivo de laboratório tem SHA-256 `538dc964ddb09c0cf722a064ca353876f1faf9a180dd2376e83c31844bc6d092` e o SBOM tem SHA-256 `d53aa8206bd6567fe58328790217b1e98a6a2a4f9bff716c79c0d3555855b53b`. O índice `LuminorP7Recovery:/root/luminor-p7/v010-alpha-upgrade-e2e-qyy22d14/distribution-462a4d3b/SHA256SUMS` conferiu com SHA-256 `bca7330f2510be2e38bdd234e3b3072c11f830d42bc781ba0a42108e9598a038`.

A primeira execução instalou a revisão de referência e confirmou a leitura da base do registrante por socket Unix. A janela de oito segundos terminou sem um pacote REGISTER na captura. A etapa de atualização ainda não havia começado. O índice `LuminorP7Recovery:/root/luminor-p7/v010-alpha-upgrade-e2e-qyy22d14/evidence.XtE6Yt/SHA256SUMS` tem SHA-256 `6bc05cc657defa77e9880c460df614af295dbbf36657f27875aafdf264dbf3b7`. A repetição usa os mesmos bundles e uma janela maior para a inscrição inicial.

A segunda execução recebeu SIP 401 e 200 do registrador. O controle com o ledger Goose alterado retornou 69 e manteve a revisão de referência e os PIDs. O executor voltou a retornar 69 após a restauração do ledger. O índice `LuminorP7Recovery:/root/luminor-p7/v010-alpha-upgrade-e2e-r2.qNvCfY/evidence.JNJH8q/SHA256SUMS` tem SHA-256 `c7e790648c29d9648c3ecad19f9f1abded657989c21c20092194a1ccc9404424`.

O diagnóstico seguinte identificou a comparação da documentação que o `dpkg` da imagem Debian slim exclui. A comparação dos arquivos instalados agora cobre o conteúdo operacional sob `/usr` e o compilador de reserva em `/opt/luminor/sbc/lib`, com exceção de `/usr/share/doc`. O SHA-256 do bundle continua autenticando o pacote completo. A revisão independente, a sintaxe de Bash e a comparação dos payloads recompostos passaram. O índice do diagnóstico `LuminorP7Recovery:/root/luminor-p7/v010-alpha-upgrade-e2e-r3.7QnIpo/evidence.qEN65G/SHA256SUMS` tem SHA-256 `38edad79ad85039b50ff6053aa0aa9c9969c7cadbcda393e46038a1b05ea6f8a`. O ensaio corrigido usa `df4ad03f` e `04a1fa65` em `LuminorP7Recovery:/root/luminor-p7/v010-alpha-upgrade-e2e-r4.C7QKIm/evidence.E9eIZJ`.

O arquivo de distribuição de `04a1fa65` tem SHA-256 `7f2cf71bfe0643d4b350b314bba40c10ef72228bedce4a4f5d4853f3f1a0f5c8`. O SBOM CycloneDX 1.5 foi reproduzido byte a byte com SHA-256 `6c50f6a12ce2b68ff8f65d789dc95ac7cbe2e0f67ff8232266d57ee5f6d0c323`. O índice `LuminorP7Recovery:/root/luminor-p7/v010-alpha-upgrade-e2e-r4.C7QKIm/distribution/SHA256SUMS` conferiu com SHA-256 `8c9574a2a4d2cf9da2391e09f909169e421993668e9052f7265417fc2f136a20`.

O ensaio de `04a1fa65` chegou à validação do launcher com REGISTER ativo. O launcher exige que o artefato tenha o mesmo modo REGISTER da instalação. O instalador Alpha agora verifica o artefato ativo como `opensips`, com as opções de mídia e observabilidade da unidade de sinalização. A revisão independente testou a seleção do artefato, a lista de variáveis e a propagação de erro do systemd. O índice da execução anterior tem SHA-256 `0bee874bf406024f7cf3990e60e27d47dd68e8e790f25c7d05fe10b92c658e4a`. O novo ensaio usa `56ab8ff9` e `ccd5d126` em `LuminorP7Recovery:/root/luminor-p7/v010-alpha-upgrade-e2e-r6.FnFjEI/evidence.6Dwwai`.

#### Prova da atualização Alpha instalada

Em Debian 13 QEMU isolado no Ryzen, a CLI instalada atualizou o Alpha de `528c849d` para `135b56d2` e voltou a `528c849d`. O processo da Management API usou o executável de cada revisão selecionada. Os dois comandos retornaram zero. Um template operacional divergente e um ledger Goose alterado receberam código 69. Os PIDs do OpenSIPS, dos dois relays e do PostgreSQL permaneceram iguais nos controles, na atualização e no retorno. O registrador sintético respondeu aos dois ciclos SIP 401 → 200, com renovação em 59,94 s e zero descartes no kernel. Host e guest retornaram zero.

O índice `LuminorP7Recovery:/root/luminor-p7/v010-alpha-upgrade-e2e-r6.FnFjEI/evidence.6Dwwai/SHA256SUMS` tem SHA-256 `9b1ae6960dfec6da61767a564c63ba0f343726eb20fb862dcb6b3e840635ac63`. O manifesto interno do destino é `ccd5d12628662ea90fbe2b355e169de27266aa5adda96a86c00bfbcb74c668a0`.

A cópia interna em `D:/Projetos/Luminor_SBC/.worktrees/v010-release-alpha-ccd5d126` contém o arquivo de distribuição, o SBOM CycloneDX 1.5, os avisos de licença e a procedência dos schemas. As duas gerações do arquivo e do SBOM foram idênticas. O arquivo tem SHA-256 `da92b521e788166f074f73c482662926fc42c290ddb743be7cd0ce1a4b93635c`, o SBOM tem `b2334d59927a99960aa80f74ca12589510ed353d6c1ed3026bbd011f7a01200e` e o índice local tem `2281d768a3bf3737facfcede4f7671f6bf1cb4f15e28ec7d921c6d0da17d97e6`.

Para retornar no par verificado, use o instalador corrigido e indique o commit e o diretório extraído do Alpha anterior. Confira o HTTP local, a revisão no Console e a projeção das chamadas no histórico. A compatibilidade da atualização e do retorno entre `91ac0f0b` e `12762952` foi verificada com o mesmo schema e uma chamada PCMA ativa. [Ciclo instalado e resultados](v0.1.0-qualification-report.md#atualização-do-alpha-com-observabilidade-standard)

#### Compatibilidade do Alpha na candidata 43a924bf

O comparativo entre os dois bundles do ensaio anterior e `43a924bf` confirmou as mesmas 23 migrações e cinco unidades Alpha por caminho, permissões e SHA-256. Os executores `upgrade-alpha.sh` e `install-alpha-console.sh` do destino verificado `ccd5d126` conferiram com os da candidata. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-43a-alpha-upgrade-contract.bKMgSR/SHA256SUMS` tem SHA-256 `86daad10bc36ecb7b892e3514a4caa5f338af833f43a0821e58f540083f02714`.

Em uma VM Debian 13 sem NIC no Ryzen, o ensaio instalado usou o trio Debian de `43a924bf` nas duas operações. A CLI trocou o Alpha `d6c2bf96` por `135b56d2` pelo bundle de laboratório `a3176c08`, com os mesmos pacotes Debian. Em seguida, a CLI voltou ao Alpha `d6c2bf96` usando o arquivo de entrega já identificado no manifesto. Os dois comandos retornaram zero e a Management API executou o binário da revisão selecionada em cada etapa.

Um template operacional alterado e um ledger Goose incompleto foram recusados com código 69. Os PIDs do OpenSIPS, dos relays Standard e W2 e do PostgreSQL permaneceram iguais após as recusas, a troca e o retorno. O registrador respondeu SIP 401 e 200 nos dois ciclos e renovou em 50,02 s. A captura registrou zero descartes no kernel. O convidado e o executor retornaram zero. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-sec2-alpha-return.59diPh/evidence.xTQHa4/SHA256SUMS` tem SHA-256 `ad52873f1c818b415675f52fee5ec8d62b429a5623090ba762f1b8ee5d1f4554`.

### Atualização dos pacotes W2

Em uma janela de manutenção, valide o bundle de destino e o de retorno com `luminorctl upgrade --check --release-dir DIRETÓRIO --manifest-sha256 SHA256_DO_MANIFESTO`. Guarde os pacotes anteriores e verifique o backup da configuração, do PostgreSQL e dos journals. Registre as versões instaladas e confira com `luminorctl --json media sessions` que a mídia drenou antes de parar as engines.

Simule com `apt-get -s install`, passando na mesma operação os caminhos absolutos dos três arquivos do bundle para `luminor-sbc-config`, `luminor-sbc-opensips-modules` e `luminor-sbc-rtpengine`. Confira que o APT selecionou as versões do manifesto e que a transação cabe na janela. Pare a sinalização, depois a mídia. Aplique a transação com os mesmos arquivos, execute `systemctl daemon-reload` e inicie mídia e sinalização. Confira as versões dos três pacotes, a saúde, os registros já persistidos e uma nova chamada.

Para retornar à versão anterior, drene as sessões e repita a sequência com os três pacotes de retorno e a opção `--allow-downgrades` do APT. A alteração de revisão de roteamento continua disponível em [Publicação e rollback](#publicação-e-rollback). [Prova do upgrade e do rollback W2](v0.1.0-qualification-report.md#upgrade-pareado-e-rollback-de-fdc94b59)

O perfil W2 verificado no bundle `97215e6d` usa envio síncrono em PCMU ↔ G.729, com `io-uring` desabilitado. A instalação unificada provisiona o socket e as permissões do inventário SIP quando o pacote declara essa capacidade. O procedimento de troca do trio pressupõe o provisionamento correspondente no destino. [Perfil ensaiado e hashes](v0.1.0-qualification-report.md#correção-de-ordenação-rtp-no-bundle-97215e6d)

Para preparar a migração de `676f10f1` para `43a924bf`, verifique os dois manifestos com o `luminorctl` extraído e autenticado da candidata. A CLI anterior espera o inventário de manifesto da sua geração. O APT precisa resolver em conjunto o OpenSIPS 3.6.11, seus módulos, o trio Luminor e a revisão Debian do RTPengine. Preserve a revisão SIP publicada e confira os arquivos de mídia antes de validar o perfil com o instalador. O inventário SIP exige o Node Agent do Alpha correspondente, os grupos e o diretório de socket provisionados e um artefato de sinalização recompilado com a capacidade. Os resultados verificados de preparação e os índices de ida e retorno estão no relatório. [Preparação na Hostinger](v0.1.0-qualification-report.md#revisão-ativa-e-pacotes-de-ida-e-retorno)

#### Sequência validada para 676f10f1 e 43a924bf

1. Confira a instalação de origem, a revisão SIP, os hashes de sinalização e mídia, o acesso administrativo e os planos APT de ida e retorno. Prepare a recuperação da versão de origem e confirme a drenagem dos relays antes de parar sinalização e mídia.
2. Aplique os pacotes Debian da candidata em conjunto e confira `dpkg --audit`. Use o executor guardado de atualização Alpha, com `upgrade --apply --alpha-only`, o diretório extraído de `43a924bf` e o digest conferido. Provisionar o inventário SIP exige o helper de telemetria do pacote com os parâmetros do nó.
3. Preserve a identidade e a geração do nó, o ID de captura W2, a montagem dos journals e os ajustes locais de bind. Use a lista de listeners do SIP Ladder observada no destino. Na VPS Hostinger, ela inclui UDP 5060 no bind principal e UDP 15060 em loopback. Depois de iniciar as unidades, recompile o mesmo perfil, valide a nova revisão e publique por meio do executor. Confira a versão dos processos, a saúde, o histórico preservado, a chamada autorizada e a drenagem após BYE.
4. Se precisar retornar, use o executor da candidata para aplicar o rollback da revisão SIP enquanto o Alpha e as engines da candidata ainda estiverem ativos. Depois de confirmar o hash da revisão anterior, pare as engines e os coletores, faça o downgrade com os pacotes de retorno verificados e restaure o Alpha e os ajustes de serviço da origem. Inicie as unidades e confira os hashes, o histórico e uma chamada de controle.

Essa sequência completou a ida e o retorno operacional na VM isolada da Hostinger. O checkpoint frio e os endereços da bancada pertencem à VM. Para recuperar por snapshot da instalação anterior, use os utilitários autenticados de `676f10f1` com a revisão Alpha correspondente, no ambiente offline indicado pelo procedimento de captura e restore. [Ensaio de ida e retorno](v0.1.0-qualification-report.md#ensaio-isolado-de-migração-e-retorno) · [Recuperação de 676f10f1](restored-clean-debian13.md#restauração-e-reboot-em-676f10f1)

### Diagnóstico de chamadas e recuperação

No SBC, confira as engines, a resposta NG e as sessões de mídia observadas no momento do incidente.

```bash
ctl=/opt/luminor/sbc/bin/luminorctl
"$ctl" --json health
"$ctl" sip status
"$ctl" --json media sessions
"$ctl" logs --service opensips --lines 25 --hours 2 --priority 4
```

No Call Intelligence, localize o Call-ID e compare as tentativas do Routing Trace com o SIP Ladder. Confira os destinos e a causa final no CDR. Se houver suspeita de mídia, compare o codec observado pela CLI com o SDP no Ladder. Para coletar um PCAP, delimite interface, endpoints e duração no executor habilitado. Guarde o arquivo no armazenamento privado de suporte. [CLI](../development/cli-v2/CLI_REFERENCE.md) · [Diagnósticos](../development/cli-v2/DIAGNOSTICS.md) · [Operação da captura](packet-capture.md#operação-da-captura)

Para registrar o codec recebido por perna, habilite `observability.media_codec_history` no perfil Standard e publique a revisão com o coletor compatível ativo. Encerre uma chamada de teste e confira os codecs na observação de mídia da tentativa no Call Intelligence. Se a guarda desabilitar a emissão na partida, restabeleça a saúde do coletor e execute uma nova ativação na janela de manutenção. [Contrato do histórico](management-api.md#codec-recebido-por-tentativa)

Para diagnosticar uma recusa por limite de transcodificação, habilite `observability.media_offer_refusal_history` no perfil Standard. Confira se os pacotes de configuração, módulos OpenSIPS e spool declaram suporte a `mf1`. Uma vez ativo o perfil, consulte a causa na tentativa correspondente no Call Intelligence. Use o procedimento com armazenamento dedicado ao recuperar um backup que contenha esse histórico. [API e Console](management-api.md#recusa-de-transcodificação-por-tentativa) · [Restauração coordenada](restored-clean-debian13.md#captura-coordenada-da-observabilidade)

Se a API, o Node Agent ou o PostgreSQL estiverem indisponíveis, use os diagnósticos locais para verificar sinalização e mídia separadamente. Após retomar a administração, confira a saúde do coletor e se CDR, Routing Trace e Ladder voltaram a refletir as chamadas. Para recuperação em outro Debian, valide os manifestos do bundle e do backup, prepare armazenamento dedicado e credenciais no destino e confira os arquivos, a chamada e o histórico após restaurar. [Restauração em Debian limpo](restored-clean-debian13.md)

## Preparar o conjunto distribuível

Use `installer/packages/build-unified-bundle.sh ALPHA_TAR_GZ PACKAGE_DIR OUTPUT_DIR`. O diretório de pacotes deve conter OpenSIPS 3.6, os módulos de autenticação da mesma versão, os cinco pacotes Luminor de configuração, módulos OpenSIPS, RTPengine, CDR e SIP Ladder e os `.deb` oficiais do catálogo [`installer/diagnostics-packages.txt`](../../installer/diagnostics-packages.txt). O manifesto cobre o catálogo e o conteúdo dos `.deb`. A montagem imprime o digest raiz para `--manifest-sha256`. Distribua esse digest por um canal confiável.

Para distribuir o bundle com os utilitários de recuperação em Debian/QEMU offline, execute `bash installer/packages/archive-unified-release.sh BUNDLE_DIR MANIFEST_SHA256 NOVO_ARQUIVO.tar.gz` a partir da revisão selecionada. A montagem confere o bundle e reúne `bundle/`, `recovery/` e `SHA256SUMS` no arquivo final. Entregue também o SHA-256 do arquivo final por um canal confiável. Depois de conferir esse hash e extrair o arquivo, execute `sha256sum --strict -c SHA256SUMS` na raiz extraída e `sha256sum --strict -c SHA256SUMS` em `recovery/`. Use `bundle/` no instalador ou no `luminorctl upgrade --check`, com o digest interno publicado. Execute os utilitários de captura e restauração com `python3` no ambiente offline indicado no [procedimento de recuperação](restored-clean-debian13.md#captura-coordenada-da-observabilidade).

Para perfis com SIP sobre TLS, inclua também `opensips-tls-module`, `opensips-tlsmgm-module` e `opensips-tls-openssl-module` do repositório oficial, todos para Debian 13 amd64 e com a versão Debian exata do core. O instalador exige o conjunto completo e confere os módulos no diretório Debian que o OpenSIPS carrega. Prepare no host os caminhos de certificado, chave e CAs declarados no perfil e disponibilize-os para as unidades de sinalização e do Node Agent. Os arquivos do perfil ficam no host. [Repositório APT oficial do OpenSIPS](https://apt.opensips.org/).

### REGISTER de saída por socket Unix

O bundle opcional do REGISTER reúne `opensips-postgres-module` na versão do OpenSIPS, `postgresql-client`, `libnss-systemd` na versão do systemd da imagem e os dois schemas SQL do OpenSIPS 3.6.10. Para montá-lo, passe ao `build-unified-bundle.sh` o tarball upstream verificado como quarto argumento. Use um Alpha e um pacote de configuração com suporte a `registrant-unix-v1`.

Em Debian limpo, prepare um arquivo JSON próprio, pertencente a root, com modo 0400 ou 0600. Passe seu caminho ao instalador por `--registrant-config ARQUIVO`. Cada item de `registrations` requer `trunk`, `aor`, `username`, `password` e `expiry`, de 60 a 3.600 segundos. Use um tronco de saída UDP explícito do perfil. O instalador deriva o registrador e o Contact dos endpoints IPv4 aprovados. O arquivo fica sob controle do operador. As credenciais são gravadas na base local dedicada e o serviço de sinalização a lê por autenticação peer no socket Unix.

O Node Agent preserva os endpoints dos troncos registrados ao compilar e simular novos perfis. Alterações de endereço, porta ou listener desses troncos exigem um procedimento de migração do registro. O instalador confere a identidade estática `opensips` da unidade integrada após a configuração da telemetria e autoriza somente essa identidade no mapa peer. Se a instalação falhar após ativar o modo, o instalador tenta parar a sinalização e preserva a base para diagnóstico. [Recuperação do REGISTER](restored-clean-debian13.md#recuperação-do-register-gerenciado)

Em um host de preparação Debian 13 amd64, atualize os índices APT autenticados e baixe as versões candidatas do Debian a partir da raiz do checkout.

```bash
mapfile -t packages < <(cut -d ' ' -f 1 installer/diagnostics-packages.txt)
(cd "$PACKAGE_DIR" && apt-get download "${packages[@]}")
```

O catálogo mantém `htop` e `sngrep`. `bind9-dnsutils` fornece o pacote virtual `dnsutils` no Debian 13. [Pacote virtual no Debian](https://packages.debian.org/trixie/dnsutils)

Prepare os índices autenticados Debian Trixie, Debian Security e Trixie Updates para resolver as dependências. O instalador respeita o pin exato do `rtpengine-daemon` declarado pelo pacote Luminor. Em modo `--offline`, preserve os índices e pré-carregue o cache APT das dependências transitivas para a mesma imagem Debian. Bundles históricos sem catálogo instalam os diagnósticos quando trazem o par de pacotes `htop` e `sngrep`. [Preparação testada na integração](../development/unified-integration/INSTALLATION_GUIDE.md)

Para sinalização e mídia em IPv4 locais distintos, passe o bind SIP primário em `--private-ip` e o bind RTPengine em `--media-ip`. O valor de `interface` no arquivo de mídia deve usar o mesmo bind RTPengine, seguido de `!IPv4-anunciado` quando necessário. A instalação verifica os endereços provisionados no Linux. Se omitir `--media-ip`, o instalador usa `--private-ip` como referência de validação. O gerador de regras nftables aceita `--media-bind` para esse mesmo endereço e `--sip-listener TRANSPORTE:IPv4:PORTA` para enumerar os sockets SIP da política. Ele gera um arquivo para revisão da administração da rede.

Para publicar uma revisão com SIP Ladder e listeners nomeados, instale primeiro o coletor com suporte a b2 e depois o launcher e o plano administrativo correspondentes. O coletor atualizado também aceita o formato b1 em uso. Antes de voltar para um coletor que entende somente b1, aplique uma revisão b1. Em candidatas locais anteriores ao b2, recrie e valide rascunhos com Ladder e listeners nomeados após a troca de compilador, pois o hash do artefato muda com o novo requisito de contexto.

Para instalações a partir de ISO ou Cloud, a imagem Debian deve entregar o bundle verificado e usar `installer/install-v0.1.sh` como ponto de entrada. Os pipelines específicos de ISO e Cloud seguem pendentes.

### IP público direto

Provisione os endereços públicos locais do SBC na interface do Debian e vincule o listener SIP e a interface do RTPengine a esses endereços. Quando o peer também usa um endereço público, habilite `allow_public_sip_peers` no perfil com listeners nomeados. Limite os destinos de egresso aos endereços aprovados em cada trunk. Se houver failover, configure os destinos alternativos como membros explícitos do grupo de rotas.

O exemplo usa endereços reservados para documentação. Substitua os endpoints pelo inventário aprovado e aplique a política do firewall do host com os peers SIP e RTP previstos na topologia. Use `--private-ip` para indicar o bind SIP primário já provisionado e `--media-ip` se a mídia usar outro endereço local. O Console mostra o bind, a porta e o anúncio de cada listener configurado.

```json
{
  "listener": "198.51.100.20",
  "allow_public_sip_peers": true,
  "sip_listeners": {
    "acesso": {"bind": "198.51.100.20", "transport": "udp", "port": 5062},
    "operadora": {"bind": "198.51.100.21", "transport": "udp", "port": 5072}
  },
  "resolved_endpoints": {"filial.invalid": "198.51.100.16"},
  "network_groups": {"filiais": ["198.51.100.13", "198.51.100.64/29", "filial.invalid"]},
  "trunks": [
    {"id": "pbx", "direction": "inbound", "address": "198.51.100.10", "port": 5060, "listener": "acesso", "source_group": "filiais"},
    {"id": "operadora", "direction": "outbound", "address": "198.51.100.30", "port": 5060, "listener": "operadora"}
  ],
  "routes": [{"inbound": "pbx", "number": "7000", "outbound": "operadora"}]
}
```

Em IP público direto, mantenha os endereços anunciados iguais aos binds locais. Use um alias explícito no listener ou na mídia quando a topologia exigir tradução. Separe as redes de administração, sinalização e mídia conforme o plano de interfaces do nó, mantenha a API e o controle NG em loopback e aplique as regras do host após revisar o arquivo gerado.

### Inventário dos artefatos distribuídos

Em Debian com `dpkg-deb` e a toolchain Go do projeto, execute `bash installer/packages/inventory-unified-bundle.sh BUNDLE MANIFEST_SHA256 NOVO_DIRETORIO`. O comando verifica o manifesto esperado, os arquivos cobertos e a lista exata de `.deb`. Registra a revisão Alpha, campos de dependências dos pacotes, arquivos de licença entregues e metadados efetivamente embutidos nos binários Go. O manifesto de saída permite revalidar cada arquivo gerado.

Com o inventário gerado e um conjunto local de schemas CycloneDX 1.5, use `python3 installer/packages/consolidate-bundle-sbom.py BUNDLE MANIFEST_SHA256 INVENTARIO SCHEMA_DIR SAIDA.cdx.json`. O comando requer `jsonschema` e `referencing`. Ele valida a saída e recusa um arquivo de destino já existente. Cada pacote Debian distribuído precisa de pelo menos um documento de licença no índice do inventário. O gerador registra os hashes e caminhos dos documentos e recusa a geração se algum pacote estiver sem evidência. [SBOM e escopo da prova](v0.1.0-qualification-report.md#sbom-do-bundle-opus)

Para `0.1.0~ngid8defer7+w2deferred1`, o inventário offline em `luminor-p8-w2-defer4:/w2branch-final/inventory-verified` registrou sete pacotes, oito binários Go e quatro arquivos de licença. Seu manifesto tem SHA-256 `372ed783f7ea815b53cfbe886a5e0d49a06dde94604c915e1a26bed80cab8131`. O controle com digest incorreto recusou o bundle antes de criar o diretório de saída. O inventário cobre os artefatos entregues. A árvore de dependências do Debian instalado, os componentes do frontend e a consolidação do SBOM da release têm evidências próprias.

O clone de diagnóstico da P7 registrou, separadamente, os 464 pacotes efetivamente instalados. `luminor-p8-w2-defer4:/w2branch-final/p7-ladder-diagnosis/evidence/debian-installed.tsv` contém nome, versão, arquitetura e estado Debian. SHA-256 `ecf3a5d502fa8efcc0c2d8b30b7d225823c12b73916088ded25701366262d424`.

Para reconstruir os pacotes Go precompilados do spool CDR e do SIP Ladder, use o mesmo Go do binário e mantenha no cache as versões de módulos ligadas à compilação. O empacotador extrai os textos do cache local e verifica as somas declaradas nos binários antes de incluí-los no aviso Debian. [Auditoria dos avisos da distribuição](v0.1.0-qualification-report.md#avisos-nos-pacotes-próprios)

#### Inventário npm do Console

O empacotador Alpha executa `npm sbom --sbom-format=cyclonedx --omit=dev` após `npm ci` e o build do Console. O arquivo `sbom/console-npm.cdx.json` entra no manifesto do tarball, ao lado dos hashes dos assets estáticos. O inventário offline copia o CycloneDX quando ele está presente e inclui o arquivo no manifesto de evidências. Arquivos Alpha antigos continuam aceitos.

O recorte usa a árvore npm instalada de produção, com versões, licenças e relações declaradas pelo npm. A análise de composição dos chunks, ferramentas de build e a consolidação com Debian e Go são gates próprios. Para o Console da revisão `e9acd910`, Node 22.17.0, npm 10.9.2 e Vite 7.3.8 geraram o frontend e o CycloneDX 1.5 com React 19.2.9, React DOM 19.2.9 e Scheduler 0.27.0.

A prova local do empacotador usou binários Go sintéticos e o build real do Console. O arquivo em `.worktrees/p7-frontend-sbom-test/alpha-test/build/release/sbom/console-npm.cdx.json` tem SHA-256 `2d13709938c957fe2a14edd7abdc8d27a5c447c0e60b1dbf029cd91099cd79a2`. A execução do inventário com pacote Debian sintético conferiu arquivo e manifesto, aceitou o tarball legado e recusou digest incorreto antes de criar o diretório de saída. O manifesto de `inventory-test.Bwo88L/with-sbom-inventory` tem SHA-256 `b4f81393430ef7a9f2cb0348453c0fb95cf9cdf29992380fef2767806079aa4f`. A instalação de uma candidata que inclua esse CycloneDX ainda precisa ser verificada em Debian 13.

Para o bundle defer7 recuperado, o build do Console com Node 22.17.0, `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0` reproduziu byte a byte os três assets do Alpha `d09edc0`. O diretório `.worktrees/p7-defer7-offline-recovery/console-defer7` guarda o CycloneDX npm de produção, o SHA-256 do lockfile, os hashes dos assets e o vínculo com a revisão e o manifesto original. O SHA-256 de seu manifesto é `c59fee452f00faa99929beaac199ca20307e9ae8603dad28d8c0195eaae36efa`. Esse inventário acompanha o bundle externamente.

### Alpha com paridade W2 em 6e5b0e17

`installer/packages/build-alpha-admin-bundle.ps1 -Revision 6e5b0e17 -OutputDirectory <diretório-novo> -WslDistribution LuminorP7Debian13` usa Node no Windows e Go Linux 1.26.12 na distribuição indicada. O build Docker continua sendo o padrão. Os dois caminhos usam os mesmos comandos, a mesma versão do Goose e alvo Linux amd64 sem CGO. O Go Linux foi conferido pelo SHA-256 `625e6b3f7170876645a980a9c5813c1bba8b3182ba2d06f002b8dcbb599b9f1f`. [Checksum oficial](https://go.dev/dl/).

O ensaio compilou com `VITE_ROUTING_V2=1`, `VITE_ROUTING_V2_DEPLOY=0`, cache npm e o cache Go local como proxy de arquivos. A primeira tentativa encontrou timeout TLS no WSL. O cache obtido pelo Windows permitiu concluir sem depender da rede do WSL. O Goose requer a consulta de versões para verificar descontinuação do módulo, atendida pelo proxy de arquivos.

O Alpha tem SHA-256 `1581d12932a1178be83bc335d5eccd1f7c1bfd2e32f114ea1296804272686cf0`. Os sete `.deb` e os três assets do Console coincidem com o defer7. O inventário offline conferiu oito binários Go e o CycloneDX npm incorporado. O bundle e as evidências ficam em `.worktrees/p7-defer7-offline-recovery/parity-6e5b0e17`.

| Artefato | SHA-256 |
| --- | --- |
| `luminor-sbc-v0.1.0-debian13-amd64-w2-parity-6e5b0e17.tar.gz` | `031ad036d0798684609a3625472d7576a4bb80b17ebe28941f2aea0f6c8215ec` |
| `bundle/SHA256SUMS` | `210732ab2e77fc2bfaf911aca53cecc338d79bbf7b68916485653fa47e34214b` |
| `inventory/SHA256SUMS` | `58ee98dc0dc77e47ce3c855779aaba733ee4c9ddb87aff4bbe55f4321f5ebce2` |
| `inventory/sbom/console-npm.cdx.json` | `9c970df9fd5ed63284f5158a14f4f22f44e9d7444b48310400b072c17b3732df` |

#### Primeiro boot e ajuste da captura na P7

Em QEMU 10.0.13 sem NIC, o primeiro boot de `210732ab` instalou o Alpha, passou `R2_QEMU_PREPARE=PASS` e produziu 11 itens offline conferidos pelos hashes. O serial tem SHA-256 `a13ad35536efd13f46533e94f64257aeecb61f52062b6f375f84d4ede0e4b268`. No segundo boot, o log registrou replay e reentrega com duas sessões, 14 CDRs e quatro tentativas. A fixture registrou `R2_VALIDATION_FAIL line=184 status=1` antes de iniciar a chamada após reboot. A confirmação de escuta do tcpdump apareceu depois do prazo de prontidão.

Ao encerrar, a execução gravou código 0 e o host antigo emitiu `R2_QEMU_CHECK=PASS`. A conferência do disco desligado detectou que os marcadores de reboot e downgrade estavam ausentes, o PCAP continha apenas o cabeçalho e o log terminou em `Terminated`. O resultado da fase é FAIL. O manifesto da evidência original em `wsl-evidence-6e5b0e17` tem SHA-256 `83e6162836ee938fea1a0554e024ef51a48608e927c04241a8dede2cb1a76c0b`.

O verificador passa a aguardar a confirmação de prontidão por até 30 s e usa SIGTERM para obter o resumo da captura. O encerramento tem prazo de 10 s e retorno 124 quando é preciso sinalizar SIGKILL. Os critérios de SIP, mídia, perda de captura, Ladder e downgrade permanecem os mesmos. O controle em namespace de rede Debian no WSL usou o tcpdump real com partida atrasada em 7 s e conferiu um datagrama na captura sem descartes. Um substituto que ignorou SIGTERM ativou o limite de encerramento. Ambos passaram em `/root/luminor-p7/capture-smoke.xLcSX2`.

Os executores guest exigem conclusão explícita e preservam código de erro quando recebem sinais. O host verifica os marcadores de cada fase no log do disco desligado, além dos códigos de saída. O controle em `/root/luminor-p7/boot-status-smoke.430JkX` recusou a evidência de falso zero deste bundle, aceitou os dois boots válidos do defer7 anterior e conferiu EOF prematuro, SIGTERM e conclusão normal nos dois scripts guest.

A repetição iniciou com o mesmo manifesto e com a fixture nova `/root/luminor-p7/parity-6e5b0e17/fixture-capture`, cujo `input.sha256` tem SHA-256 `23955ad90a9a9972070482b28b88f8df5addae812099d2183b2989d2e0ad6552`. O executor está em `.worktrees/p7-defer7-offline-recovery/run-wsl-parity-capture.sh` e exporta os resultados em `wsl-evidence-6e5b0e17-capture`.

#### Repetição dos dois boots no Alpha com paridade W2

O comando executado na distribuição Debian 13 `LuminorP7Debian13` foi `unshare --mount --propagation private bash run-wsl-parity-capture.sh`, com a fixture `fixture-capture` e o manifesto `210732ab`. O executor chamou `lab/run-p7-w2-deferred-reboot-qemu.sh` nas fases `prepare --routing-r2` e `check --routing-r2`. QEMU 10.0.13 usou discos ext4 dedicados e permaneceu sem interface de rede além do loopback do guest.

Os dois probes de credenciais nativas systemd registraram `NATIVE_CREDENTIAL_PROBE=PASS`. O primeiro boot guardou sete CDRs e quatro registros de roteamento pendentes, conferidos offline nos 11 itens. O segundo conferiu o mesmo total em dois passos de replay e reentrega, com duas sessões, 14 CDRs e quatro tentativas. A chamada pós-reboot elevou a três sessões, 21 CDRs e seis tentativas. O tcpdump registrou 321, 323 e 323 pacotes nas capturas online, offline e pós-reboot, todas com zero descartes pelo kernel. Os dois status de host, os dois status de guest e o status do executor foram zero.

A conferência com `sha256sum --check --strict --quiet SHA256SUMS` validou a exportação em `.worktrees/p7-defer7-offline-recovery/wsl-evidence-6e5b0e17-capture`. O `check.log` contém `R2_PERSISTENT_REBOOT=PASS` e `R2_PERSISTENT_DOWNGRADE=PASS sessions=6 cdr=42 routing=12 pending=0`. O ciclo r2 → r1 → r2 reconciliou os 42 eventos CDR e 42 marcos com os journals nativos.

| Artefato | SHA-256 |
| --- | --- |
| `SHA256SUMS` da evidência | `9d653c047cfa174fbc27e6b10c5c719e4f58e06dadd03a9e50f8b122739230b8` |
| `prepare.log` | `0e2cbb0e3fa53401ae099b837d82320eb300d894d07ce7c72534207ce4c95c44` |
| `check.log` | `b46aa8ea0e8d2a9b9d332531955a3ac6794b8ed86a6b3a7d5831986e15c81813` |

Este resultado cobre a persistência em VM descartável. A repetição com armazenamento dedicado no laboratório autorizado, a comparação QG7, o cenário integral e o soak de 72 horas permanecem pendentes.

### Inventário consolidado do manifesto 210732ab

A auditoria leu `/var/lib/dpkg/status` do disco desligado do destino P8 com `debugfs -R 'dump /var/lib/dpkg/status …'`, sem montar ou alterar o disco. `dpkg-query --admindir` confirmou 464 pacotes instalados. Os sete distribuídos pelo manifesto conferiram por nome, versão e arquitetura. O inventário e o hash do disco estão em `/root/luminor-p7/sbom-installed-6e5b0e17.RBuc9l` no Debian WSL. O SHA-256 de `SHA256SUMS` é `b51bb25660cb18d86d226ff504a08d91da0536d09cbaa4507e640750ac8b8527`.

Em um checkout de arquivos da revisão `6e5b0e17`, `npm ci --offline --no-audit --no-fund` e `npm run build -- --sourcemap hidden` usaram Node 22.17.0, npm 10.9.2, TypeScript 5.9.3, Vite 7.3.8 e as flags `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0`. Os três arquivos de produção foram comparados com os bytes extraídos do `alpha.tar.gz` verificado. O mapa de fontes do JavaScript idêntico confirmou React 19.2.9, React DOM 19.2.9 e Scheduler 0.27.0. `npm sbom --sbom-format=cyclonedx` registrou 24 componentes instalados, incluindo as ferramentas de build e teste. Os mapas e a árvore de build permanecem na área local de evidências.

A consolidação `consolidate-inventory.py` validou o manifesto do inventário original dos oito binários Go, integrou 16 módulos Go versionados, os 464 pacotes Debian, os 24 componentes npm e os três arquivos do Console. O documento tem 517 componentes e 38 entradas de dependências observadas. A validação do JSON usou `jsonschema 4.25.1` com o schema oficial CycloneDX 1.5. A composição declarada no SBOM é incompleta. A seção seguinte registra a expansão das relações Debian e a cobertura de documentos. A interpretação das licenças e a evidência de build das engines ainda precisam ser concluídas. [Referência CycloneDX 1.5](https://cyclonedx.org/docs/1.5/json/).

Os arquivos ficam em `.worktrees/p7-defer7-offline-recovery/console-composition-6e5b0e17`. Em `consolidation-controls`, uma segunda geração reproduziu o mesmo SHA-256 e o manifesto incorreto retornou 1 antes de produzir um SBOM.

| Artefato | SHA-256 |
| --- | --- |
| `composition.json` | `467ab6a1587286e7b25d55224f7a47d7f2e84c6010a8d006e89d93ada054d0d6` |
| `npm-all.cdx.json` | `314487b6471e08ad11c165432bb5cd182c64dd30a3be9c65bc33dbec5291bf31` |
| `luminor-sbc-210732ab.cdx.json` | `44bb2e1b4154a97d69061fc1ac835603a1ff1cf84b91d2dde662281d639e13a8` |

#### Dependências Debian e cobertura de evidências de licença

A simulação `apt-get --simulate check` usou o status dpkg extraído do guest P8, com cache e listas de repositórios desabilitados. O APT concluiu sem inconsistências e `apt-cache --installed --important depends` produziu 464 blocos e 1.521 linhas de dependência. `dpkg-query` preservou as declarações originais. O resolver aceitou 1.478 vínculos diretos únicos entre pacotes instalados por nome e versão, com comparação do `dpkg`, e manteve outras 46 cláusulas explícitas para alternativas, qualificadores ou provedores não expandidos. O manifesto em `/root/luminor-p7/sbom-debian-graph-210732ab` tem SHA-256 `b233e16f2942e6b3f03e58b89fc2ca8bb97c34141c75b308b39b6460551537c9`. O JSON de relações tem `dff18665c3ef5298e8eb57b4e8cea7f6015d7dd18eae76618dd1c44d1f074eac`.

A extração em leitura de `/usr/share/doc` mapeou arquivos `copyright` a 460 dos 464 pacotes. Desses, 351 têm cabeçalho DEP-5 1.0 e 109 permanecem sem classificação de formato. A coleta ficou sem documento mapeado para `luminor-sbc-cdr-spool`, `luminor-sbc-config`, `luminor-sbc-rtpengine` e `luminor-sbc-sip-trace`. O arquivo `license-evidence-coverage.json` tem SHA-256 `93c3869d930498117131329983e931ec8beb0e0f1abb6059bf56c89baec04d61`. A classificação registra presença e procedência dos documentos. A interpretação das licenças e a comprovação das ferramentas de build das engines ainda estão abertas.

Em `console-composition-6e5b0e17`, `merge-debian-graph.py` e `merge-license-evidence.py` geraram `luminor-sbc-210732ab-v3.cdx.json`, com 517 componentes e 462 blocos de dependência. A validação pelo schema CycloneDX 1.5 e a reprodução byte a byte passaram. O SHA-256 é `e4c4bf517d8b222203ca8daa97a0acbfbf71fb9b3f79815fc02ed41c97963711`. A composição do SBOM permanece marcada como incompleta.

### Candidata completa com a marca do SIP Ladder

O empacotador `installer/packages/build-alpha-admin-bundle.ps1 -Revision 5bd5a8c5 -OutputDirectory <diretório-novo> -WslDistribution LuminorP7Debian13` gerou o Alpha completo com Go Linux 1.26.12, Node 22.17.0, npm 10.9.2 e Vite 7.3.8. O cache npm foi usado offline, com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0`. O Console manteve os três arquivos byte a byte. Os manifestos do Alpha e do inventário offline passaram.

`assemble-and-verify-p7-v2.sh`, em `.worktrees/p7-defer7-offline-recovery/release-capture-gap-5bd5a8c5`, recompilou o coletor duas vezes com `CGO_ENABLED=0 go build -trimpath -buildvcs=false` a partir da fonte exportada para o Alpha. Os dois binários conferiram. A primeira montagem parou ao exigir o hash do coletor do ensaio derivado. A montagem seguinte fixou o binário recompilado no manifesto da revisão publicada. A migração `00021` é a mesma nos insumos do coletor, no Alpha e na árvore exportada para o ensaio. Os seis demais pacotes conferiram byte a byte com o manifesto anterior.

O arquivo de distribuição inclui os helpers de captura e restore da mesma revisão em `bundle/recovery`, com manifesto próprio. Confira primeiro o hash do arquivo completo e, após a extração, os manifestos `bundle/SHA256SUMS` e `bundle/recovery/SHA256SUMS`. O inventário de distribuição verificou oito binários Go, sete pacotes Debian e o CycloneDX npm. O SBOM consolidado da instalação anterior continua vinculado ao manifesto `210732ab`.

| Artefato | SHA-256 |
| --- | --- |
| `luminor-sbc-v0.1.0-debian13-amd64-5bd5a8c5.tar.gz` | `2e0f790c46fe48a28e5d7936423910759c24702de4a3d26b534be0b79c05f507` |
| `bundle/SHA256SUMS` | `7275913dc581d5faf1edda1f65fb5c56dad09e6555b7b27d8d2e4a5a2eacec97` |
| Alpha | `fd92f10ceded27fe740bb5c0697f73178a5c61aa1959a4793ba1ce5f035f9ff4` |
| Coletor Linux amd64 | `6a270552eab80d325e81189d3f5386d797b7a59d6168a345e2cccbc2f245ffc7` |
| `luminor-sbc-sip-trace_0.1.0~unified2+capturegap1_amd64.deb` | `dc6b2a795f085cdf8cab9e3d1f66e8e007cecb0c8d1a140ab7e51765bee3cb6f` |
| `inventory/SHA256SUMS` | `b1774a708107d440f7c22da74ef145d2062d99439e8f125a4dffad6f93d7a476` |
| `inventory/sbom/console-npm.cdx.json` | `bc5472f9caecb8b627d1ea000dc80556e571674b12de27988120862b61f2aa1a` |
| `bundle/recovery/SHA256SUMS` | `c07bdc60fbe472425c37e17dd6446db7bfee31980a3d0b36f6d6acd8910edb58` |

O pacote e o inventário ficam em `/root/luminor-p7/candidate-capture-gap-5bd5a8c5-v2` no WSL. A aprovação da montagem cobre a distribuição e o vínculo com a revisão. Os resultados de execução da candidata são registrados separadamente.

#### Persistência P7 na candidata 7275913d

O executor `assemble-and-verify-p7-v2.sh` criou discos ext4 em tmpfs e executou `lab/run-p7-w2-deferred-reboot-qemu.sh` nas fases `prepare --routing-r2` e `check --routing-r2`, no QEMU 10.0.13 sem NIC. O pacote, o kernel e a raiz de origem tiveram seus hashes conferidos. As duas sondas de credenciais nativas passaram. Com o primeiro guest desligado, o host verificou os 11 itens de fila e os journals. O replay e a reentrega conservaram duas sessões, 14 CDRs e quatro tentativas. A chamada pós-reboot ampliou o total para três sessões, 21 CDRs e seis tentativas.

O ciclo r2 → r1 → r2 conferiu seis sessões, 42 CDRs, 12 tentativas e zero pendências. Os quatro códigos de saída de host e guest foram zero, e o `check.log` registrou os marcadores `R2_PERSISTENT_REBOOT=PASS` e `R2_PERSISTENT_DOWNGRADE=PASS`. A exportação `/root/luminor-p7/candidate-capture-gap-5bd5a8c5-v2/p7` passou em `sha256sum --check --strict --quiet SHA256SUMS`.

| Artefato P7 | SHA-256 |
| --- | --- |
| `SHA256SUMS` | `f0ad1027aebcb7ec62f47bc8921cdb36f80041cb390bf7c1ae2b862795fe6cbf` |
| `check.log` | `e9da6c9dbed9df48f283666f073d8bcd791d44fa118225de303b7227180bd97a` |
| `input.sha256` | `da055db9446b37c41b8e8947934889a16b7d53b1ae5713f07ac5d60aae7759d2` |

A prova externa da P7 exige armazenamento ext4 separado. A capacidade e a estabilidade têm gates próprios de bancada.

#### Composição do Console entregue

O build offline da mesma árvore com `vite build --sourcemap hidden` reproduziu os hashes dos três assets extraídos do Alpha `fd92f10c`. O mapa isolado do JavaScript confirmou React 19.2.9, React DOM 19.2.9 e Scheduler 0.27.0. O CycloneDX npm completo registrou 24 componentes na árvore instalada de build. Em `release-capture-gap-5bd5a8c5/console-evidence`, `composition.json` tem SHA-256 `050690073da5685c25c7bcdcaad2c0394ed08529aaf33d12a233bf25d1d6a36b` e `npm-all.cdx.json` tem `fc3ff1ad93fac7d6e077800fba7eab7e5c5609b385e13bae39bf1cf2b46de603`.

#### Inventário Debian instalado no manifesto 7275913d

O status dpkg foi extraído em leitura do disco desligado da origem P8. A simulação `apt-get --simulate check` sem listas externas confirmou consistência. A consulta conferiu os sete pacotes distribuídos por nome, versão e arquitetura entre os 464 instalados. A comparação de `go version -m` preservou as dependências dos oito executáveis em relação ao manifesto anterior.

A consolidação CycloneDX 1.5 combinou a instalação Debian, os oito binários Go e os componentes npm medidos no manifesto `7275913d`. A revisão com o grafo Debian preservou 517 componentes e 462 blocos de dependência, incluindo 1.478 vínculos Debian diretos. A revisão v2 deixou 46 cláusulas de resolução para a auditoria a seguir.

`release-capture-gap-5bd5a8c5/console-evidence/luminor-sbc-7275913d-v2.cdx.json` passou na validação de schema e tem SHA-256 `55f892274beaa66ee5dc2476f7bc08a821bee6bcdae1abbef6ca44dabbf15219`. O grafo Debian em `/root/luminor-p7/candidate-capture-gap-5bd5a8c5-v2/sbom-debian-graph/installed-debian-graph.json` tem SHA-256 `f00dad30769d56036655d675fdb7240b48db52e09c387b9686f8eb2ec089d13a`.

##### Resolução das cláusulas Debian restantes

Sobre o status dpkg congelado da P8, `python3 -B resolve-remaining-debian-relations.py <inventário> installed-debian-graph-v3.json` cruzou nome, arquitetura, `Depends`, `Pre-Depends`, `Provides` e versões. O APT simulou cada alternativa com `apt-get --simulate --no-remove satisfy`, usando apenas esse status e sem listas externas. As 46 cláusulas foram classificadas. Quarenta e quatro tinham um único pacote instalado compatível e produziram 37 vínculos novos únicos. Dois casos tinham dois provedores instalados. O APT admite `base-passwd` ou `adduser` para a primeira cláusula e `adduser` ou `systemd` para a cláusula de `dbus-system-bus-common`. O SBOM registra as duas opções de cada caso como propriedade. Os controles para pacote inexistente e versão virtual incompatível foram recusados.

`python -B merge-debian-graph-v3.py <console-evidence> luminor-sbc-7275913d-v3.cdx.json` gerou o CycloneDX 1.5 com 517 componentes, 468 blocos de dependências e 1.515 vínculos Debian observados. Duas gerações iguais foram validadas com jsonschema 4.25.1 e o schema local CycloneDX. A composição permanece incompleta até a revisão de licenças e da procedência das ferramentas de build das engines.

| Evidência em `.worktrees/p7-defer7-offline-recovery/release-capture-gap-5bd5a8c5/console-evidence` | SHA-256 |
| --- | --- |
| `SHA256SUMS.debian-v3` | `5edd4541415b02c6dedd02366d5a67f4f3e687937ca868896fc271fa7ac5d1ab` |
| `installed-debian-graph-v3.json` | `12a2414da768090164d54c6fa84a3c375db422fb7ba61432b14d803703307ade` |
| `luminor-sbc-7275913d-v3.cdx.json` | `ea55bd4b84c8c4b33454a699a9747c7cabe0b2328b6099556ab346b8922d4a7b` |

##### Documentos de licença nos pacotes distribuídos

No inventário verificado do manifesto `7275913d`, `bash verify-distributed-license-evidence.sh > distributed-license-evidence.tsv` cruzou os sete pacotes por nome, versão e arquitetura e verificou os hashes dos documentos. Foram encontrados quatro documentos. Os três pacotes OpenSIPS entregam arquivos `copyright` idênticos. O pacote `luminor-sbc-rtpengine` entrega `usr/share/doc/luminor-sbc-rtpengine/LICENSE` com o texto GPL versão 3, em um caminho que a auditoria anterior por nome `copyright` não mapeava.

`luminor-sbc-cdr-spool`, `luminor-sbc-config` e `luminor-sbc-sip-trace` ainda precisam de uma declaração de distribuição do projeto e de evidência de empacotamento. A coleta verificou a presença e o conteúdo dos documentos. A revisão das obrigações de distribuição e a procedência das ferramentas de build das engines seguem pendentes.

| Evidência em `.worktrees/p7-defer7-offline-recovery/release-capture-gap-5bd5a8c5/console-evidence` | SHA-256 |
| --- | --- |
| `verify-distributed-license-evidence.sh` | `63f277f1119d280757bf8b566e572867b922b0330af1f3c6aef11fa5de967681` |
| `distributed-license-evidence.tsv` | `feeba23a41ceccd975a8e09d99c26eb8e438065f15368e42ad29467d6c25600f` |

##### Identificadores de compilação das engines distribuídas

A execução local `unshare --mount --propagation private bash engine-build-evidence/run.sh` extraiu os pacotes do manifesto `7275913d` em tmpfs. Conferiu o manifesto externo, os sete pacotes e os hashes internos do RTPengine e dos cinco módulos OpenSIPS do Luminor. O `readelf` Binutils 2.44 registrou Build ID e as bibliotecas ELF declaradas para os sete arquivos amd64. Os cinco módulos e o daemon RTPengine identificaram GCC 14.2.0, pacote Debian 14.2.0-19, na seção `.comment`. O executável OpenSIPS do fornecedor apresentou Build ID e seu ELF veio sem essa seção.

`python -B merge-elf-evidence.py <evidência> <SBOM-v3> <SBOM-v4>` ligou os hashes, identificadores e bibliotecas aos três pacotes do CycloneDX. Duas gerações passaram no schema CycloneDX 1.5 e produziram os mesmos bytes. O inventário registra os metadados presentes nos ELF. Os logs de build, as versões completas das ferramentas de link e as dependências usadas na compilação ainda precisam de comprovação.

| Artefato | SHA-256 |
| --- | --- |
| `/root/luminor-p7/candidate-capture-gap-5bd5a8c5-v2/engine-build-evidence/SHA256SUMS` | `78b3eee87c612415033d1a9c86b2bdb50c9c597287f30743571f724c3a6633cc` |
| `engine-build-evidence/run.sh` | `bfa54f9c88fea6cb16834bb9cfafc0fc8d25ff2b16a161f695e731479ad2a08e` |
| `engine-build-evidence/merge-elf-evidence.py` | `b82e8b1a52bfee062b6eba063a4fccc2f199ff5e8e2e1bfef3e53eadee9e25f1` |
| `console-evidence/luminor-sbc-7275913d-v4.cdx.json` | `f8dafd116b487d08411d8196e14c36a48b0f588fa0c24a1286144c81a1ce6bbb` |

Os scripts e o SBOM ficam em `.worktrees/p7-defer7-offline-recovery/release-capture-gap-5bd5a8c5`.

### Candidata integral com admissão Standard/r2

O manifesto `ca5c15c84581d49b5cc06a00eacad88fc1cee842a183c45a1b622ccf7189f6cd` foi gerado de `e3d4fd363d9c07b62b738fb16037bfa7edf532d4` com Go 1.26.12 e cache de módulos local. O Alpha, o spool `0.1.0~r2lab2` e o coletor SIP Ladder `0.1.0~unified2+capturegap2` foram recompilados. Os arquivos do Console e o CycloneDX npm empacotado conferiram byte a byte com a versão anterior. A árvore frontend e o lockfile permaneceram iguais entre as revisões.

A configuração, os módulos OpenSIPS e o daemon RTPengine usam a versão pareada `0.1.0~ngid8defer8+w2deferred1`. A primeira montagem detectou que reempacotar a árvore extraída alterava o tar de dados. `unshare --mount --propagation private bash assemble-v2.sh` preservou diretamente o membro de dados original dos dois pacotes de engine e alterou apenas seu controle Debian. A comparação dos fluxos de dados descompactados passou nos dois casos. O builder oficial recompôs o pacote de configuração e as dependências exatas das engines, incluindo a declaração `X-Luminor-Routing-Admission: a1`. O inventário offline conferiu sete pacotes e oito executáveis Go.

| Evidência em `/root/luminor-p7/candidate-admission-e3d4fd36-v2` | SHA-256 |
| --- | --- |
| `luminor-sbc-v0.1.0-debian13-amd64-e3d4fd36.tar.gz` | `a09e7e3173209be942f57c4d8603339e6ac6a2f0e647d72e32a31eeb74eba385` |
| `bundle/SHA256SUMS` | `ca5c15c84581d49b5cc06a00eacad88fc1cee842a183c45a1b622ccf7189f6cd` |
| `inventory/SHA256SUMS` | `e647b85c0dbf2d8496af0fb5bd97d052e1a7d05388fb4663ec5139b3fbf5915f` |
| `recovery.sha256` | `c07bdc60fbe472425c37e17dd6446db7bfee31980a3d0b36f6d6acd8910edb58` |
| `go-buildinfo.txt` | `03570f102a93625805a30a7f30da1edf621e601e238438b2e4a131e7ead33c18` |
| `console-assets.sha256` | `210797f8a6ae54446796611e781307ac6d14059624f9886008ee0cb4973d1e53` |

Os scripts e o snapshot de compilação ficam em `.worktrees/p7-defer7-offline-recovery/release-admission-e3d4fd36`.

#### Persistência P7 e SBOM na candidata ca5c15c8

Em `LuminorP7Recovery`, `bash run-p7.sh` usou a fixture de `e3d4fd36` e instalou o manifesto `ca5c15c8` com o perfil Standard/r2 padrão. `lab/build-p7-w2-deferred-reboot-fixture.sh` criou discos ext4 distintos para raiz, entrada, journal e evidência. `lab/run-p7-w2-deferred-reboot-qemu.sh` executou `prepare` e `check` com `--routing-r2`. Ambos os boots passaram a prova de credenciais nativas do systemd. Os IDs foram `b6f3e927-cbaf-470a-b4bb-03526c6f81fb` e `a98d0e11-868a-4d9f-9b31-1740bf868e34`. A leitura offline conferiu 11 itens. Reboot, replay e ciclo r2 → r1 → r2 passaram com seis sessões, 42 CDRs, 12 tentativas e zero pendências. A repetição externa ainda exige um dispositivo ext4 distinto de `/` e `/var/lib`.

`bash sbom/collect-installed-graph.sh` verificou o manifesto da captura P8 e usou o status dpkg dessa instalação. O grafo offline contém 464 pacotes e 1.515 relações. O APT classificou 46 cláusulas inicialmente abertas, com 44 de provedor único e duas de provedores alternativos. `carry-console-composition.py` confirmou os hashes dos arquivos do Console antes de vincular sua composição à candidata. `consolidate-inventory.py` e `merge-debian-graph-v3.py` validaram 517 componentes e 468 entradas de dependência pelo schema CycloneDX 1.5. Um hash de inventário adulterado retornou 1 antes da emissão.

Os sete ELF das engines foram lidos do próprio pacote da candidata com `unshare --mount --propagation private bash sbom/extract-engine-elf.sh` e vinculados por `merge-elf-evidence.py`. A versão final passou no schema e foi gerada duas vezes com o mesmo hash. A composição segue incompleta enquanto faltarem a declaração de distribuição dos pacotes próprios e os registros completos de compilação das engines.

| Evidência | SHA-256 |
| --- | --- |
| `p7/SHA256SUMS` | `a7e1b2bcfaf8ccd2358607e79113213cf6a4f718d1458686ed5ed154c8d1872e` |
| `p8-admission/capture/evidence.sha256` | `76b3745f80d77530af431983e4de0c0a6e20e80a448a1930f0f6c8bda2b0e9fc` |
| `sbom/installed-debian-graph-v3.json` | `fd8b8f5ea947564575ee5a895240f615fc804003248f6762401e68d1948b9a1f` |
| `sbom/engine-build-evidence/SHA256SUMS` | `b799cb2fb09c8952c29463b4a6a933074fca06aaee40090bbb7a225ad0225107` |
| `sbom/luminor-sbc-ca5c15c8-v4.cdx.json` | `ec6615bcd4d9ad0c1274ce890e15990c27beac2e8debd46e0da3f493ada60fdf` |

Os logs P7 e P8 ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-admission-e3d4fd36-v2`. Os runners e o CycloneDX ficam em `.worktrees/p7-defer7-offline-recovery/release-admission-e3d4fd36`.

#### SBOM com o executável OpenSIPS pareado

A regressão G.729 identificou que o CycloneDX v4 registrava o OpenSIPS Debian, os cinco módulos Luminor e o daemon RTPengine, com o executável OpenSIPS pareado ausente das evidências ELF. A extração `unshare --mount --propagation private bash sbom/extract-engine-elf-v2.sh` conferiu o manifesto `runtime-sha256.txt` do pacote de engine contra o manifesto `opensips-runtime-v1.sha256` do pacote de configuração. O executável e os cinco módulos passaram na verificação. O ELF pareado tem SHA-256 `1ac19cb89336682c1775a59733d5bb52dcef716bdf7d2270e1f06e1613981583`, Build ID `d09abb9fb6956f16646e70e7faeccff7f1437ff8` e GCC Debian 14.2.0-19. [Regressão com o binário pareado](v0.1.0-debian13-validation.md#codecs-e-acl-em-bancada-isolada-com-a-candidata-ca5c15c8).

`merge-elf-evidence-v2.py` adicionou o registro ao componente Debian `luminor-sbc-opensips-modules`. O documento resultante cobre oito ELF e passou no schema CycloneDX 1.5, com duas gerações de bytes idênticos. Os registros completos do build e as licenças dos pacotes próprios seguem pendentes.

| Evidência em `sbom/` | SHA-256 |
| --- | --- |
| `engine-build-evidence-v2/SHA256SUMS` | `167ab511b18d3cf80d9da6d7a3a8180041b7854fcdc83f4854cb5de04c4c2f01` |
| `luminor-sbc-ca5c15c8-v5.cdx.json` | `04435668759b94d3ac2f6d89ad230730f58158dead3881fd14d43c02a017f927` |

### Candidata ec6c1daa com sessões individuais no Console

O pacote `ec6c1daa` inclui o frontend de `3d69e0d95ffe91649b32d7da4409f1934a26721a`. Desde `e3d4fd36`, o diff de código contém mudanças apenas no frontend e na sua regressão Playwright. A montagem em `E:/Luminor-SBC-console-3d69e0d9` reproduziu os três arquivos do frontend anterior com Node 22.17.0, Vite 7.3.8, `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0`. O build novo usou as mesmas opções e o mesmo lockfile. A suíte Playwright com essas opções aprovou 42 casos. Cinco exigiam fixtures externas e três exigiam o opt-in de publicação.

`unshare --mount --propagation private bash assemble-v2.sh` atualizou os três arquivos web e a identificação do Alpha e refez os manifestos. Os hashes dos 19 arquivos externos ao Alpha e dos 46 arquivos internos preservados conferiram. Isso inclui os sete pacotes Debian, executáveis Go, configuração, helpers de recuperação e CycloneDX npm. O inventário do novo bundle passou. A primeira tentativa de montagem retornou 1 no controle de entrada por um dígito ausente na constante do digest esperado. A repetição usou o digest completo e conferiu os mesmos artefatos.

| Artefato | SHA-256 |
| --- | --- |
| `luminor-sbc-v0.1.0-debian13-amd64-3d69e0d9.tar.gz` | `a7078f5a55e28f7d44c4746f0c9fbb9011cf6ce839e40b771b5052fbe7032380` |
| `bundle/SHA256SUMS` | `ec6c1daa60c70d07e830f11b31e732446d00d9265902024e1ed990cfd18f6f6c` |
| `inventory/SHA256SUMS` | `239662a5f36c4f7b9066533178b70d09b11d207efe91e0e17e515a0ace3623d4` |
| `bundle-unchanged.sha256` | `97d8ba983dceedc4ca1df019470504ae0abf3d82c0c34b5c154a8c29a2a80eea` |
| `alpha-unchanged.sha256` | `08247553348da5659856fe9f5f03a9a15923655b541571abe56d7c6c45016` |
| `web/assets/index-DN4zJGj3.js` | `dc2a12f49c8f24d5df6a95a4a8f436c3a9aa1904d083650a045b0bbb34dba4b3` |

A cópia local da distribuição fica em `E:/Luminor-SBC-console-3d69e0d9`. O inventário e os logs da montagem ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-active-console-3d69e0d9-v2`. O SBOM de `ca5c15c8` continua disponível para as evidências daquele manifesto. A seção seguinte identifica o SBOM consolidado de `ec6c1daa`.

#### Persistência P7 na candidata ec6c1daa

`unshare --mount --propagation private bash qualification/run-p7.sh` executou as fases `prepare` e `check` de `lab/run-p7-w2-deferred-reboot-qemu.sh --routing-r2`. O Debian 13 amd64 usou kernel 6.12.122, 2 vCPUs, 1 GiB, rede desabilitada e discos ext4 distintos para raiz, entrada, evidência e journal. As credenciais nativas do systemd passaram nos boots `282573be-1fbb-4b7f-9cab-25c6d797b636` e `a1729c6c-a3e4-4dcc-b616-e469512ff5a8`.

A prova de leitura offline conferiu 11 itens. O replay e a reentrega foram reconciliados na consulta SQL. A chamada pós-reboot completou e o ciclo coordenado r2 → r1 → r2 encerrou com seis sessões, 42 CDRs, 12 tentativas e zero itens pendentes. O manifesto das evidências tem SHA-256 `08893d21f5e34230462e9a553d40f8be10516e614eeaa611252de3f1e2aa75a7`. Os logs ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-active-console-3d69e0d9-v2/p7`, com o runner em `E:/Luminor-SBC-console-3d69e0d9/qualification`. A P7 externa continua pendente do volume ext4 separado no laboratório autorizado.

#### SBOM consolidado da candidata ec6c1daa

`collect-installed-graph.sh` verificou o manifesto da captura P8, extraiu o status dpkg do guest e reconstruiu o grafo APT offline. Dos 464 pacotes instalados, o grafo registrou 1.515 relações. Foram classificadas 46 cláusulas restantes, com um provedor instalado em 44 e duas alternativas instaladas em dois casos. O inventário do pacote associa os oito executáveis Go ao release. A leitura ELF confirmou oito arquivos, incluindo o OpenSIPS pareado e o RTPengine. Os manifestos da engine e da configuração concordaram nos seis hashes do OpenSIPS pareado.

O build com mapa oculto reproduziu byte a byte os três arquivos web distribuídos. `report-composition.mjs` verificou as versões presentes nos chunks e identificou React 19.2.9, React DOM 19.2.9 e Scheduler 0.27.0 entre os 24 componentes npm instalados para compilação e execução. O CycloneDX npm de produção empacotado manteve o mesmo hash do manifesto anterior. O mapa ficou fora da distribuição.

`consolidate-inventory.py`, `merge-debian-graph-v3.py` e `merge-elf-evidence-v2.py` produziram o CycloneDX 1.5 v5. O schema aceitou 517 componentes e 468 entradas de dependências. Duas gerações conferiram byte a byte. `verify-consolidated.py` confirmou a ligação ao manifesto da candidata e à captura P8. Alterar um hash do inventário fez a consolidação retornar 1 antes de criar o documento. A composição permanece marcada como incompleta enquanto faltarem os registros de build e as declarações de distribuição dos pacotes próprios.

| Evidência | SHA-256 |
| --- | --- |
| `p8-admission/capture/evidence.sha256` | `5cd5260f601fbcfda7f0248e3ea075d4899e867a03e9c11146405d773b3633bf` |
| `composition.json` | `7ad3063dfc9170895cf54a1f5679a3b324aebb724485d40ecfc4079735b8e483` |
| `installed-debian-graph-v3.json` | `0c177ebc17a117d781392e8dd0e68092bbf1cbf8d2bf7a751df108da379425a0` |
| `inventory/SHA256SUMS` | `239662a5f36c4f7b9066533178b70d09b11d207efe91e0e17e515a0ace3623d4` |
| `engine-build-evidence-v2/SHA256SUMS` | `92ea09071a52e149b3329cdeeb5abcaefe5019ef9c6bbf00ba4642efae34af60` |
| `luminor-sbc-ec6c1daa-v5.cdx.json` | `7be048dca060986d38b06863708729a6e776b1558fa13deae145976d0a92fb21` |

O SBOM, as provas de extração e o controle negativo ficam em `E:/Luminor-SBC-console-3d69e0d9/qualification/sbom`. O inventário dpkg e a saída do APT ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-active-console-3d69e0d9-v2/sbom-debian-graph`.

### Candidata 1b420a3f com perfil G.711 e G.729

A montagem local parte de `ec6c1daa` e do código `c7f5f5212dfc81920b8f4436e50facc5c172a2b4`. Os pacotes de configuração, OpenSIPS e RTPengine usam a versão pareada `0.1.0~ngid8defer9+w2deferred1`. O módulo `b2b_logic.so` foi compilado e validado em bancada antes de entrar no pacote. Os cinco demais ELF do runtime OpenSIPS e todos os bytes do payload RTPengine foram conferidos contra a candidata anterior. No Alpha, apenas o compilador, o identificador da revisão e o manifesto interno mudaram. A montagem executou os scripts de configuração, distribuição e inventário do repositório.

O módulo novo tem Build ID `3374bb3325c9d47453f7c8799ce1eabd734f03dd` e GCC Debian 14.2.0-19. O pacote inclui o patch e mantém o copyright da edição Debian do OpenSIPS. A fonte usada foi a tag 3.6.10 com SHA-256 `3c1efc45ba181eda6a4e65cb9fb74eb9d9b12872f29ef95ffa615b05dd83dbce`.

| Artefato | SHA-256 |
| --- | --- |
| `luminor-sbc-v0.1.0-debian13-amd64-c7f5f521.tar.gz` | `84c7cc1ee4e8af5222ecddbeb2741980d7f1f8a91435a14f094837376072df96` |
| `bundle/SHA256SUMS` | `1b420a3f1bcf5f942d546742634707db58124344542528f820e76594e0dcb241` |
| `inventory/SHA256SUMS` | `0d36a735d3283ecffe37c769eb8a0b9314a2c6baecf7e530e7c0a24af1c37375` |

A distribuição foi copiada e verificada em `E:/Luminor-SBC-transcode-c7f5f521`. A montagem e o inventário ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-transcode-c7f5f521-v1`. O roteiro `assemble-codec-v1.sh` fica em `E:/Luminor-SBC-console-3d69e0d9/qualification/codec-perfil-base`.

#### Persistência P7 na candidata 1b420a3f

`unshare --mount --propagation private bash qualification/codec-c7f5f521-vm/run-p7.sh` passou as fases `prepare` e `check` da fixture Debian 13. Os boots `bbde5150-726f-4456-835f-420f4e214ade` e `da2f2289-472d-450d-9f4f-cd2d426acfb8` usaram systemd nativo, NIC desabilitada e volumes ext4 separados. O host verificou 11 arquivos da fila offline. O segundo boot confirmou a persistência e reconciliou seis sessões, 42 CDRs e 12 tentativas depois de replay e r2 → r1 → r2. A fila ficou vazia.

O manifesto de evidências `p7/SHA256SUMS` tem SHA-256 `8cf53971e52cd1ef5b8348b219360bc308bb2a84e25b98076a3477057179b1c5`. A prova usou o perfil de P7 sem a conversão fixa. A publicação desse perfil de conversão em ensaio separado revelou uma falha do re-INVITE W2 diferido. O laboratório externo, QG7 e o soak continuam pendentes. [Diagnóstico do perfil fixo](../development/media-p2.md#publicação-e-reoffer-no-modo-w2-diferido).

#### Persistência P7 na candidata 289a6fc3

O manifesto `289a6fc3f4ce890bc2a0452d20626945e4c6209de9abbe53854152f734df2dab` passou a P7 Standard/r2 no Debian 13 QEMU sem NIC, com systemd nativo e volumes ext4 separados. Os dois boot IDs foram registrados e `NATIVE_CREDENTIAL_PROBE=PASS` apareceu nos dois boots. A verificação offline conferiu 11 arquivos. O segundo boot recuperou a fila sem duplicar eventos, estabeleceu nova chamada e passou o ciclo r2 → r1 → r2. A reconciliação final conferiu seis sessões, 42 CDRs, 12 tentativas e fila vazia.

O roteiro `recipes/run-p7-candidate.sh` usa `lab/build-p7-w2-deferred-reboot-fixture.sh` com `--routing-r2` e chama `lab/run-p7-w2-deferred-reboot-qemu.sh` primeiro com `prepare` e depois com `check`, ambos com `--routing-r2`. A execução saiu com status 0. As evidências ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-projection-e444050e-v3/p7`.

| Evidência | SHA-256 |
| --- | --- |
| `SHA256SUMS` | `a9f1c4157b0c4e966774d2cf25ac2cdc0286332fa62e49d1c342d3505c8c0c45` |
| `check.log` | `f29f0aeec7097ddf00d9cbc4965ad1287edaba7c9bd4f7fa6647cad9a814ddd1` |
| `queue-offline.log` | `1f9978001eef6473a2aecfc5a1811461a0f9f93b38308875ba9f35853c105b57` |

A cópia local em `E:/Luminor-SBC-w2-projection-289a6fc3` passou a conferência de SHA-256. O mesmo bundle passou a publicação e a renegociação W2 em outra VM. As duas execuções do Quality First passaram no commit da ativação. A P7 externa depende de ext4 dedicado em um Debian 13 autorizado. [Prova W2](../development/media-p2.md#bundle-com-ativação-do-perfil-fixo) · [Execução 1](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/51959536915) · [Execução 2](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/51959536930).

#### Persistência P7 na candidata fffaabeb

O manifesto `fffaabebb23c8031ae1d8fdd5bd06794185c9cb5e9302a68fb7f7ba573cfc5df` passou dois boots em QEMU Debian 13 sem NIC e com ext4 dedicado. A fixture verificou credenciais carregadas pelo systemd nos dois boots, 11 arquivos offline, replay e uma chamada nova. O ciclo de proveniência de roteamento r2 → r1 → r2 terminou com seis sessões, 42 CDRs, 12 tentativas e fila vazia.

A execução chamou `lab/build-p7-w2-deferred-reboot-fixture.sh ... --routing-r2` e `lab/run-p7-w2-deferred-reboot-qemu.sh "$fixture" prepare|check --routing-r2` em namespace privado. O wrapper, o manifesto, os logs e `SHA256SUMS` estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v1`, com a prova de reboot no diretório `p7`. O mesmo manifesto expôs uma falha de quota durante failover no ensaio de mídia. [Diagnóstico](config-deb.md#failover-confiável-com-limite-de-uma-sessão-de-transcodificação).

#### Persistência P7 na candidata 213a9e3e

O manifesto corrigido `213a9e3e3714de674b0c56dc1637092c1cf241ae48fecc767627c9090efa4a2a` passou dois boots em QEMU Debian 13 sem NIC com systemd e ext4 dedicado. A prova verificou credenciais nativas nos dois boots, hash dos 11 arquivos offline, replay, chamada pós-reboot e downgrade r2 → r1 → r2. O banco terminou com seis sessões, 42 CDRs, 12 tentativas e fila vazia.

O wrapper `run-p7.sh`, os logs `p7/{prepare,check}.log` e o índice `p7/SHA256SUMS` estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4`. Execute o wrapper com `unshare --net --mount --propagation private bash run-p7.sh` no ambiente de recuperação com a raiz Debian verificada. Para a repetição externa, confirme com `findmnt` e `lsblk` que a montagem ext4 de observabilidade usa um dispositivo distinto de `/` e `/var/lib`, sob a fila exclusiva da Lightsail. Use então o mesmo manifesto. [Preflight externo](../development/call-health-intelligence.md#preflight-externo-de-213a9e3e).

#### SBOM consolidado da candidata 213a9e3e

O inventário do manifesto `213a9e3e` foi produzido com `installer/packages/inventory-unified-bundle.sh`, os metadados ELF foram extraídos dos .deb verificados e o grafo Debian foi calculado offline a partir do dpkg exportado pela captura P8. O inventário registra 464 pacotes instalados e 1.515 relações. Das 46 cláusulas que exigiram consulta ao APT e ao dpkg, 44 tiveram um provedor instalado e duas tiveram múltiplos provedores. Os seis hashes do runtime OpenSIPS coincidiram entre o pacote de módulos e o de configuração. O SBOM registra oito ELF.

Os três assets web e o SBOM npm de produção coincidiram byte a byte com a candidata `ec6c1daa`. A composição registra a origem dessa evidência. O CycloneDX 1.5 validado pelo schema contém 517 componentes e 468 entradas de dependências. Duas execuções completas da consolidação produziram os mesmos bytes. O controle com um hash do inventário alterado retornou 1 antes de gerar o SBOM.

O inventário confirmou quatro documentos de licença entre os sete .deb. A composição continua marcada como incompleta enquanto faltarem declarações de distribuição para `luminor-sbc-cdr-spool`, `luminor-sbc-config` e `luminor-sbc-sip-trace`, e os registros de compilação das engines.

Os roteiros `build-consolidated.sh` e `resume-consolidated.sh`, entradas e controles ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/sbom`. O arquivo `luminor-sbc-213a9e3e-v5.cdx.json` tem SHA-256 `15912506314aaa62d5f372c8bd5a2b67d3e5102ced7f7d3e387044f015c2e4fd`.

#### Vínculos de origem dos ELF em 213a9e3e

A auditoria `provenance-audit/verify.py` extraiu os .deb com `dpkg-deb -x` e conferiu oito ELF por SHA-256 e Build ID. O OpenSIPS Debian, o executável OpenSIPS pareado e `tm.so` coincidiram com a distribuição anterior. `b2b_entities.so` e `b2b_logic.so` coincidiram com as saídas preservadas junto ao log do build B2BUA. Os módulos `rtp_relay.so` e `rtpengine.so` coincidiram com as saídas usadas pela receita de montagem. O daemon RTPengine coincidiu com o hash registrado no build incremental. A auditoria também vinculou a lista de pacotes do ambiente de compilação RTPengine e os logs preservados. A substituição de `b2b_logic.so` por outro ELF foi recusada.

Dos sete .deb da distribuição, quatro coincidiram com a candidata anterior. A montagem trocou o trio de configuração e engines. Os dois arquivos Alpha têm os mesmos 51 caminhos. Os hashes de 49 arquivos coincidiram, incluindo os seis executáveis Go. A montagem alterou `COMMIT` e `SHA256SUMS`. O `go version -m` confirmou Go 1.26.12 nos seis executáveis, sem revisão VCS embutida. O campo `COMMIT` identifica a montagem do Alpha.

O script `provenance-audit/annotate.py`, com Python 3.13.5 do Debian e jsonschema 4.19.2, vinculou as origens verificadas ao CycloneDX 1.5. Duas gerações do v6 foram idênticas e um hash ELF adulterado impediu a emissão. O v6 é um artefato de auditoria separado do bundle já testado. Os vínculos de arquivos preservados deixam em aberto a reprodução integral dos builds, o inventário completo dos ambientes que geraram o core e os módulos e as declarações de distribuição dos três pacotes Luminor. A composição do SBOM permanece `incomplete`.

Os arquivos ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/provenance-audit`. O SHA-256 de `luminor-sbc-213a9e3e-v6.cdx.json` é `42f8635ca675f057dbde39cfd445d45e83e571cc7ef398955aa2b663959776dc`. O índice `sbom-provenance.sha256` tem SHA-256 `15ebbada883b0d72f0d9efdbdfbbd13819224895f754863fb559dffcc7e90787`.

#### Reprodução incremental do RTPengine em 213a9e3e

O script `provenance-audit/replay-rtp-incremental-v2.sh` usou o ambiente Debian preservado em overlay, com a árvore original montada somente leitura e sem rede. Ele copiou a árvore-base `sdp-projection-v3` com seus objetos compilados e aplicou o patch de liberação de quota. O patch do build e a versão no repositório diferem no preâmbulo e no contexto do diff. Ambos foram aplicados com `patch -F0 -p1` e produziram arquivos `daemon/call.c` idênticos entre si e ao arquivo preservado no build histórico.

O comando `make -C /build/w2-quota-release-a028dac2-v1/daemon -j1 RTPENGINE_VERSION=12.5.1.31 with_transcoding=yes rtpengine` recompilou `call.o` e fez um link. O binário foi idêntico byte a byte ao daemon distribuído, com SHA-256 `7f67b35ec0015d6b759d5cbdbff95d6c51cf424e2f5f51e3591a6a554107238b` e Build ID `d0a02263befdcc801c92505505adb3fbe9670750`. O resultado cobre a etapa incremental e parte de objetos preservados. A compilação limpa de todas as dependências e os builds do core e dos módulos OpenSIPS ainda precisam de evidência própria.

O índice `provenance-audit/rtp-incremental-replay.sha256` registra o script, o log de compilação, o resultado e o índice do SBOM. Seu SHA-256 é `01023fed7104d16aaf618f8ca50805a44f0ced3239aa56661924d13fe37fd624`.

#### Reconstrução limpa de cinco ELF em 213a9e3e

Os ensaios usaram as árvores de fontes preservadas, com os originais montados somente para leitura e a compilação em overlay sem rede. Os roteiros e logs estão em `provenance-audit` na raiz de evidências do manifesto `213a9e3e`.

No RTPengine, `make clean` removeu os objetos, o daemon e os fontes gerados. O roteiro removeu o `config.mk` da cópia, regenerou as opções, recompilou 63 objetos e refez o link no caminho histórico. O daemon-base conferiu byte a byte com o preservado. Em seguida, aplicou o patch de quota, recompilou `call.o` e refez o link. Em duas execuções, o daemon final coincidiu com o extraído do .deb. SHA-256 `7f67b35ec0015d6b759d5cbdbff95d6c51cf424e2f5f51e3591a6a554107238b`, Build ID `d0a02263befdcc801c92505505adb3fbe9670750`.

A primeira execução retornou 1 na comparação adicional dos objetos. Em ambas, 58 dos 63 objetos tiveram hashes distintos dos históricos. A segunda confirmou a igualdade da seção `.text` de `call.o` e observou nomes diferentes nas seções LTO. O critério de igualdade byte a byte passou para o ELF entregue. A divergência dos objetos intermediários ficou registrada.

Para OpenSIPS, os roteiros removeram `.o`, `.d` e `.so` das cópias e executaram `make -j1 modules`. Foram 14 compilações e dois links para `b2b_entities.so` e `b2b_logic.so`, e 11 compilações e dois links para `rtp_relay.so` e `rtpengine.so`. Os quatro módulos conferiram byte a byte com o .deb. O core pareado, `tm.so` e o OpenSIPS Debian continuam cobertos pela comparação com pacotes herdados. As bibliotecas Debian usadas na compilação foram preservadas no ambiente.

O índice `engine-clean-replay.sha256` tem SHA-256 `9592792163062aa92cad042d9aa0b82431a992d5dee4fefb75b7ae14534e3619`. O CycloneDX v7 vincula os cinco ELF, mantém a composição incompleta e passou no esquema 1.5 em duas gerações idênticas. O SHA-256 de `luminor-sbc-213a9e3e-v7.cdx.json` é `cb847b4490916fa2bcbc37c4c2e61cf4e5e4f8ba21c68cd940f21ea38c9c9955`. O índice `sbom-clean-replay.sha256` tem SHA-256 `b563ec00357ef2cd628a32d8b09a709813e5c45bcfff15592ca27e116b48c45c`.

#### Reconstrução do core pareado e origem APT em 213a9e3e

O roteiro em `provenance-audit/opensips-core-clean` retomou a receita e os patches de `e3d4fd36` com o tarball OpenSIPS 3.6.10 de SHA-256 `3c1efc45ba181eda6a4e65cb9fb74eb9d9b12872f29ef95ffa615b05dd83dbce`. O pacote OpenSIPS base foi extraído em tmpfs como insumo, mantendo seus arquivos de produção fora do build. A receita aplicou os patches da candidata, usou o caminho histórico e fixou `SOURCE_DATE_EPOCH` a partir do horário exibido pelo binário de referência. A compilação executou em Debian sem rede com `make -j2 opensips` e `make -j2 modules`. O core pareado e `tm.so` conferiram byte a byte com os ELF extraídos do .deb de `213a9e3e`.

| ELF | SHA-256 | Build ID |
| --- | --- | --- |
| Core OpenSIPS pareado | `1ac19cb89336682c1775a59733d5bb52dcef716bdf7d2270e1f06e1613981583` | `d09abb9fb6956f16646e70e7faeccff7f1437ff8` |
| `tm.so` | `70628ca521e2765efcf9392f97e338ea80b2a404dfee93cf7cb0fbb1e244fbd2` | `5b53b6cc5ef368babead9a47069f18c623496963` |

Em `provenance-audit/opensips-apt-origin`, `sqv --cleartext` verificou offline o `InRelease` do repositório OpenSIPS Trixie de 24/12/2026 com a chave registrada `6173E83AE3161724CC8A73F781CE21E7049AD65B`. O SHA-256 e o tamanho do índice `3.6-releases/binary-amd64/Packages` conferiram com o conteúdo assinado. As entradas de `opensips` e `opensips-auth-modules` 3.6.10-1 amd64 conferiram com os dois .deb distribuídos. Alterar o campo `Origin` fez a verificação da assinatura falhar. Esta evidência autentica os pacotes de terceiros pelos bytes recebidos. A reconstrução do .deb do fornecedor depende de suas fontes e ambiente de empacotamento.

O CycloneDX v8 registra sete ELF locais reconstruídos e os dois pacotes OpenSIPS autenticados. Passou no schema 1.5 em duas gerações idênticas. O artefato separado `luminor-sbc-213a9e3e-v8.cdx.json` tem SHA-256 `37057b6ab9d2b7efa4e9f6263ada389e442633ecf438d4d2f019509aa0bb0b29`. O índice `sbom-opensips-origin.sha256` tem SHA-256 `b8478add75a6722987f89ce71ec36b847ace2824b4ea5e157bc7e23afa4f1501`. O bundle testado é o mesmo `213a9e3e`. A composição segue incompleta enquanto houver lacunas de procedência e declarações de distribuição em aberto.

#### Reprodução dos oito executáveis Go em 213a9e3e

O build em `provenance-audit/go-clean-v2/replay.sh` usou a fonte exportada de `e3d4fd363d9c07b62b738fb16037bfa7edf532d4`. O SHA-256 do arquivo de trabalho `qualification-go-e3d4fd36.tar` é `9ed6004b2fa33284253d94e93cc34d329cc8b146a48538e59848ea5029323735`. A prova usou Go 1.26.12, cache de compilação vazio em tmpfs, `CGO_ENABLED=0`, Linux amd64 v1 e `go build -trimpath`. A rede estava desativada e os módulos vinham do cache preservado. Após `go mod verify`, os sete binários próprios conferiram byte a byte com os cinco do Alpha e os dois .deb de CDR e SIP Ladder extraídos do bundle `213a9e3e`. A listagem de todo o grafo transitivo encontrou metadados ausentes no cache. O log preserva essa limitação.

O Goose usa a fonte de `github.com/pressly/goose/v3@v3.30.2` e as sete tags de exclusão da receita original. A primeira tentativa offline sem proxy falhou na consulta de versões. A tentativa com proxy local encontrou um fragmento do SumDB ausente no estado inicial. A execução final montou o proxy de arquivos somente leitura, restaurou o estado assinado preservado do SumDB em um `GOPATH` descartável e concluiu `go install -trimpath` com rede desativada e verificação padrão. O executável coincidiu byte a byte com o distribuído, SHA-256 `5570e97c43be3c5c7277002308d8c314ac94c234386d8628db8825bd41446aa4`.

O índice `go-clean-provenance.sha256` tem SHA-256 `e1f00dc517edf70af765859f023f28014771fef3ddfe7514ea06d10cf1ef5183` e inclui o TSV com os oito pares de hashes. O CycloneDX v9 vincula os executáveis às respectivas entradas de build, passou no schema 1.5 e teve duas gerações idênticas. Seu SHA-256 é `c97ec84124367d48e8ff224df17d5798b378e6ff6ce45dd1473f936f91aa5230`. O índice `sbom-go-replay.sha256` tem SHA-256 `34feb849ba1cbb8ebb4db45453fc545d9c48c9279f6bbb5369a26b62843adcfc`. Os arquivos ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/provenance-audit`. O bundle de instalação preserva o manifesto já testado.

#### Grafos de origem e módulos vinculados ao Go em 213a9e3e

A coleta de `provenance-audit/go-graph/collect.sh` usou o snapshot `e3d4fd36` para Luminor e o módulo `github.com/pressly/goose/v3@v3.30.2` para Goose. O comando `go list -mod=readonly -m -json all` resolveu os metadados restantes pelo proxy público com SumDB ativo e cache separado. `go mod graph` registrou as arestas entre versões e `go mod verify` verificou os módulos em cache. Os hashes de `go.mod` e `go.sum` permaneceram iguais em cada árvore.

| Origem | Módulos selecionados além do principal | Arestas do grafo | Módulos distintos nos registros dos executáveis |
| --- | --- | --- | --- |
| Luminor | 20 | 50 | 9 nos sete executáveis |
| Goose | 208 | 933 | 10 no executável |

`verify-linked.py` comparou caminhos, versões e checksums de todos os registros `dep` de `go version -m` nos oito binários. A versão de teste adulterada para `github.com/go-chi/chi/v5` foi recusada. Os grafos incluem requisitos de origem que não aparecem nos registros dos executáveis compilados para Linux amd64. O SBOM v10 anexa o resumo e os índices dessa evidência e preserva o inventário dos módulos observados nos binários.

Duas gerações do CycloneDX 1.5 foram idênticas. O índice `go-graph/SHA256SUMS` tem SHA-256 `5febccc746a86b74477e992638c32c20f673cb01a97d3f9c4ef267a2f937452e`. O SHA-256 de `luminor-sbc-213a9e3e-v10.cdx.json` é `2a9bdb3b995c510984718c94b2c091fe83d50095e671f43be9cafec2a1b97608`. O índice `sbom-go-graph.sha256` tem SHA-256 `3283e2abfc243af44a886ccb891171be6ca43a217fa8b1fa8f48686abeb6c11b`. Os arquivos estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/provenance-audit`. A composição segue incompleta enquanto houver declarações de distribuição e outros itens de procedência em aberto.

#### Distribuição 21ecd5d2 com a guarda W2

A distribuição da revisão de código `cac2f99090e4c2c1f880c1074142ef499cf50c9c` mantém os executáveis de mídia de `1b420a3f`, acrescenta a proteção do launcher e o marcador do compilador e usa os pacotes pareados `0.1.0~ngid8defer10+w2deferred1`. O resultado instalado cobre o preflight, a recusa pela API e o RTP/RTCP do perfil ativo. A prova P7 de dois boots registrada acima pertence ao manifesto anterior. [Recusa instalada](../development/media-p2.md#recusa-instalada-em-21ecd5d2).

| Artefato | SHA-256 |
| --- | --- |
| `luminor-sbc-v0.1.0-debian13-amd64-cac2f990.tar.gz` | `ad231558b9917b65cdd229195acd084d501e6a108d49651a00e7749ed32412e9` |
| `bundle/SHA256SUMS` | `21ecd5d2ecaac8e9d82efd2c6667e6b7558a066266ea0d7553801625f81e931b` |
| `inventory/SHA256SUMS` | `59506d82819ef99a3ab2145e9efc7b76e0c341254ca58877c1423e0c14034cd7` |

A cópia verificada fica em `E:/Luminor-SBC-transcode-guard-cac2f990`.

## Verificar a candidata W2 v5

Obtenha o arquivo `luminor-sbc-v0.1.0-internal-w2v5.tar.gz` pelo canal autorizado. No diretório que contém o arquivo, verifique o SHA-256, extraia em um diretório novo e confira o manifesto que será entregue ao instalador. [Arquivo, SBOM e hashes](v0.1.0-qualification-report.md#arquivo-de-distribuição-interna-w2-v5)

```bash
(
  set -euo pipefail
  arquivo=luminor-sbc-v0.1.0-internal-w2v5.tar.gz
  destino=luminor-w2-v5
  printf '%s  %s\n' \
    b11aa75d70126eec3cc4dfcc3bc40c22dc164331174de5a4a579e62699d5b2d3 "$arquivo" |
    sha256sum --strict -c -
  mkdir -- "$destino"
  tar -xzf "$arquivo" -C "$destino"
  cd "$destino"
  sha256sum --strict --quiet -c SHA256SUMS
  printf '%s  %s\n' \
    53499f7a75fa76c5f324b57b13960f966296e6eaf7ab0951ae4ed413c7d1568f bundle/SHA256SUMS |
    sha256sum --strict -c -
  (cd bundle && sha256sum --strict --quiet -c SHA256SUMS)
  (cd bundle/packages && sha256sum --strict --quiet -c SHA256SUMS)
  (cd recovery && sha256sum --strict --quiet -c SHA256SUMS)
)
```

Use o caminho absoluto de `luminor-w2-v5/bundle` em `--release-dir` e o segundo digest em `--manifest-sha256`. Para instalação com o perfil Standard e RTCP W2, siga também os parâmetros de armazenamento e mídia do perfil. [RTCP W2 em instalação limpa](#habilitar-rtcp-w2-em-uma-instalação-limpa)

## Verificar a candidata Standard/W2

A candidata `676f10f1` contém os 32 pacotes Debian, a correção de reoferta PCMU ↔ G.729 e os utilitários de recuperação. Os SBOMs CycloneDX de distribuição e da instalação na Hostinger acompanham o arquivo. Obtenha o pacote e os digests pelo canal autorizado e execute a verificação no diretório que contém o arquivo. [Candidata, hashes e evidências](v0.1.0-qualification-report.md#reofertas-com-nome-sdp-alterado-na-composição-676f10f1)

```bash
(
  set -euo pipefail
  arquivo=luminor-sbc-v0.1.0-sdpname-lab.tar.gz
  destino=luminor-standard-w2
  manifesto=676f10f11916bda58617233d8b8fb2780c8c25028fbed2a19dab2bcd06b4c63b
  printf '%s  %s\n' \
    2621a6f75b6ee5774b5cc0096f64705ed16c125c676d90e015c199231d287134 "$arquivo" |
    sha256sum --strict -c -
  mkdir -- "$destino"
  tar -xzf "$arquivo" -C "$destino"
  cd "$destino"
  sha256sum --strict --quiet -c SHA256SUMS
  printf '%s  bundle/SHA256SUMS\n' "$manifesto" | sha256sum --strict -c -
  (cd bundle && sha256sum --strict --quiet -c SHA256SUMS)
  (cd bundle/packages && sha256sum --strict --quiet -c SHA256SUMS)
  (cd recovery && sha256sum --strict --quiet -c SHA256SUMS)
)
```

O bloco acima conferiu `676f10f1` e recusou um arquivo inválido com código 1 antes de criar o destino. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-676f10f1-guide.hrlLlo/SHA256SUMS` tem SHA-256 `62b9d06c4eeca56f211bee1647f7a3c67b68549f88e1bdf9f366c68004ff4d24`.

Para verificar `43a924bf` com OpenSIPS 3.6.11 e RTPengine da revisão Debian de segurança, use `arquivo=release.tar.gz`, `manifesto=43a924bfd4b8d2d187772c16bd705b49749bf673b0d733a787ce01e18df34c89` e SHA-256 do arquivo `34988d1946d5ff8814033a2ab6e9c68ac87b6565c33c6f2a6f1a47974bfebe34`. O ensaio conferiu os índices e recusou o arquivo inválido com código 1 sem criar o destino. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-43a-guide.tN7YiC/SHA256SUMS` tem SHA-256 `6ada83f2e582f961fc8e0f37080a08f998ae95d76cc184ba2b4410bc060a6247`. [Composição, fontes e SBOM](v0.1.0-qualification-report.md#composição-43a924bf-com-opensips-3611)

Para verificar `66e10c64`, use o mesmo bloco com `arquivo=release.tar.gz`, `manifesto=66e10c64e585588b34b2cf64c80478892ee6da82baa942f7a02ec3b65f558296` e SHA-256 `c25428da22445d0cfc31c203146f81f4e177001491a6ce451eea52f600bab4da`. A instalação requer o pacote Debian `rtpengine-daemon=12.5.1.31-1+deb13u1` e bibliotecas FFmpeg a partir de 7.1.6. O bloco conferiu os índices e recusou o arquivo inválido com código 1 antes de criar o destino. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-66e-guide.Up9qeJ/SHA256SUMS` conferiu com SHA-256 `af15124ce1f4bd4db5a20780b6c1d94ed1a2d2156ef026b9adc9b81f8dc0e3d7`. [Composição, origem e SBOM](v0.1.0-qualification-report.md#base-de-segurança-debian-no-bundle-66e10c64)

Para verificar o bundle congelado `97215e6d`, use o mesmo bloco com `arquivo=release.tar.gz`, `manifesto=97215e6d8bf03765e4ab41e64c3eb3f8957562475dfe8df0d4f927b7f6fdeb76` e SHA-256 do arquivo `5d8889084470305f485e2c89d80e30283c58a9d7ae54b4a83b9a4a47dbac605b`. O bloco conferiu os quatro índices e recusou o arquivo inválido com código 1 antes de criar o destino. O índice do ensaio em `LuminorP7Recovery:/root/luminor-p7/v010-972-guide.GcHkxb/SHA256SUMS` conferiu com SHA-256 `83d8ac9170e8b725744667d6226b51243551b4b84624ca92f49c24ebabd4d1f4`. [Distribuição e SBOM](v0.1.0-qualification-report.md#correção-de-ordenação-rtp-no-bundle-97215e6d)

Para verificar `eae1ce39`, use `arquivo=luminor-sbc-v0.1.0-lab.tar.gz`, `manifesto=eae1ce390b28283e4d9fc85c347a58e23507e9dcf8eed3e105014156fe56253b` e SHA-256 do arquivo `456289b0fee68f1e73991edd4e5e1df548670d93a0615735ada1faea49029b53`. O ensaio conferiu o arquivo e recusou o controle inválido antes de criar o destino. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-eae1ce39-guide.YD2sTM/SHA256SUMS` tem SHA-256 `7d5cca31b89f5c4654c1a1c52816e346ada33981d50e4bd516a8bd04d15dd316`.

Para o pacote anterior `b84b7053`, use `manifesto=b84b70534db88d48b737f28a7a780f889f2c9efb0b11d15e76e5be385e38ec79` e SHA-256 do arquivo `df0cb68af04779e8b9804f6539f3cea6585bcd44cea8be0f26a0b74339f82670`. O ensaio conferiu a candidata e recusou um arquivo inválido antes de criar o destino. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-b84b-guide.dxB4gq/SHA256SUMS` tem SHA-256 `94d9c50e16478452e54ee0788f67598093baa2ce29b159d5a462b113937d633d`.

Para a candidata anterior `91ac0f0b`, use `manifesto=91ac0f0b3b03d0e7a8d2bdc9c006cd1dc4e498a16909bbb6965570e8ea21c217` e SHA-256 do arquivo `557433c6644fce8de869b1f6c2d6a8b10e1c42dc34f7886422ff4c46a4897556`. O índice da prova anterior em `LuminorP7Recovery:/root/luminor-p7/v010-dual-91ac0f0b-guide.9M10i74p/SHA256SUMS` tem digest `beed475fa5d0726263e52acb3d17358e0749cee28109fe17829aaa87b41aea59`.

Para verificar a candidata `be0404a1` com a correção do Console, use o mesmo bloco no diretório desse arquivo. Substitua `manifesto` por `be0404a1a2c3c1bfc117ef9d4ddb25e9dbcb53271205285777c2bc1c453ee8f2` e o SHA-256 de `"$arquivo"` por `7ea956397e4764da31583ffcbdcba01d4931ef369951b7624b047f6d09fc20cf`. A execução com esses valores conferiu os índices e recusou um arquivo inválido antes de extrair. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-dual-be0404a1-guide.3EuzE9/SHA256SUMS` tem SHA-256 `78cd869f54f449c8a2eebc40680f47f1d6790ec820619811a0a071ad5005508c`. [Candidata do Console](v0.1.0-qualification-report.md#candidata-standardw2-com-modos-dtmf-no-console)

Para verificar o pacote `12762952`, que corrige a sonda de atualização do Alpha, use o mesmo bloco com `manifesto=12762952d1b540c1c61ab2316a8c24b03f7bcf1f9bbb2e39e8fe4ffb39df8440` e SHA-256 do arquivo `f340c0c4726a96c101a0197a21f3e6952b57c310a6f697c98440b29a0737440a`. A conferência passou com o arquivo correto e recusou o controle inválido antes da extração. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-dual-12762952-guide.Mx1dGo/SHA256SUMS` tem SHA-256 `68f50c3c544bcbba4adee610e4a971dff1992100f174b9a390c0f0825a0cc6d1`. [Pacote e preflight](v0.1.0-qualification-report.md#atualização-do-alpha-com-observabilidade-standard)

Para verificar o pacote `a83325aa`, que acrescenta o diagnóstico de recusa no executor, use o mesmo bloco com `manifesto=a83325aa3bc76cc905db612a4301f389a731b16c34e3c218b42a303234880d0a` e SHA-256 do arquivo `c380db6ec8bec639c24d1b828a1f9f2d9d973a5c31a467adbe55980ac20da783`. O bloco conferiu os índices no arquivo correto e recusou o controle inválido antes da extração. No diretório original da entrega, `sha256sum --strict -c SHA256SUMS` confere também os dois SBOMs e o inventário instalado. O índice da prova em `LuminorP7Recovery:/root/luminor-p7/v010-dual-a83325aa-guide.AveqAz/SHA256SUMS` tem SHA-256 `60e2de98c9e12be3fea505332de248027391c5cf69d2f0d64d6ab980847ddff3`. [Hashes e evidências](v0.1.0-qualification-report.md#diagnóstico-de-validação-de-publicação-em-a83325aa)

Para verificar `b6216561`, use o mesmo bloco com `manifesto=b62165617d03e4382e8798dde481f3e1c47f7159dc198ec007b6dcaf338e5d9e` e o SHA-256 do arquivo `0aaf03b6435ea3d316c579f09ba30b12aa42aece2784f82e69ae1bbc34af0e82`. O controle com arquivo inválido retornou código 1 antes da extração. O índice da prova em `LuminorP7Recovery:/root/luminor-p7/v010-dual-b6216561-guide.4kvsd1/SHA256SUMS` tem SHA-256 `edef28b3e59aebcbd94ec8a36639a79a7bc5e59270128baed9e80c7796219ed1`. [Composição e evidências](v0.1.0-qualification-report.md#composição-standardw2-b6216561)

Para verificar a candidata PCMA2, use `arquivo=w2-pcma-prototype.tar.gz`, `manifesto=096f7a680370e0d073159fd8e48a7654124290097f05891098f43cb6a0475bca` e SHA-256 do arquivo `a8b2b94bc94cf03f8f1d713091a20ecc97b7e81d44ec49ae86c8a9bf5c0f6dd2`. A conferência aprovou os quatro índices e recusou o arquivo inválido antes de criar o destino. O índice da prova em `LuminorP7Recovery:/root/luminor-p7/v010-w2-pcma2-guide.IzlTey/SHA256SUMS` tem SHA-256 `6a0552bda3ee47c0f39924969f06f398fe2d761ad61dc05da6e1bb3d618c997d`. [Pacote PCMA2 e SBOM](v0.1.0-qualification-report.md#troca-de-portas-no-trio-recompilado)

Para verificar `c2c15fee`, use `arquivo=luminor-sbc-v0.1.0-lab.tar.gz`, `manifesto=c2c15fee4d89de2418312d8c2dbd691ae5cbb2240d707811f124c77b3b721190` e SHA-256 do arquivo `fa0bce01c9258ab87054116e245971f9478755f949aef4fdb009deeab0c1f059`. O pacote conferiu em Debian e na cópia Windows, com 47 arquivos, quatro índices internos e os hashes dos 32 pacotes nos dois SBOMs. O arquivo de controle inválido recebeu código 1 antes da extração. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-pcma2-cli-release.Z0jS2g/guide.dzi3G5/SHA256SUMS` tem SHA-256 `7465a745cad5762c876d6140e7aa5970982d3c75895724ccb1a3468d47714c82`. [Arquivo e evidências](v0.1.0-qualification-report.md#candidata-c2c15fee-com-inventário-dual-da-cli)

Use o caminho absoluto de `luminor-standard-w2/bundle` em `--release-dir` e o digest de `bundle/SHA256SUMS` em `--manifest-sha256`. Execute o preflight com os arquivos de perfil e mídia do destino, conforme as opções da composição dual. [Instalação Standard/W2](#composição-standard-e-w2) · [Recuperação Standard/W2](restored-clean-debian13.md#restauração-da-composição-standardw2)

## Pacote de recuperação do bundle 43a924bf

O arquivo `luminor-sbc-v0.1.0-recuperacao-43a924bf.tar.gz` contém os utilitários verificados e o vínculo com o manifesto da instalação. Seu SHA-256 é `dc3fe06b9a67546d5d702d729b8d1580f7cb61e2f1c0f64fd8043b4ed817575b`. Após a extração, confira os dois índices conforme `LEIA-ME.md`. Para restaurar um snapshot da CLI que inclua REGISTER, use a instalação do mesmo manifesto e siga o procedimento da CLI. [Restauração em Debian limpo](restored-clean-debian13.md)

Os arquivos de instalação, recuperação, fontes e SBOMs ficam em `LuminorP7Recovery:/root/luminor-p7/v010-sec2-composition.lPeKtb`. O índice `DELIVERY.SHA256SUMS` vincula os índices da distribuição e do SBOM instalado ao pacote de recuperação. O SHA-256 desse índice é `e9c2bdf2d58662f608f7e5bf063aa50e204baddabacfa4379dd100fae8f93702`.

## Executar a instalação

Prepare um perfil JSON aceito pelo compilador OpenSIPS e um `rtpengine.conf` com `interface` igual ao endereço já atribuído ao host e `listen-ng = 127.0.0.1:2223`. Para uma instalação com um relay, execute a partir da raiz extraída do arquivo verificado. Para a candidata Standard/W2, use a composição descrita abaixo.

```bash
sudo bash bundle/installer/install-v0.1.sh \
  --release-dir "$PWD/bundle" \
  --manifest-sha256 HASH_PUBLICADO \
  --profile /srv/profile.json \
  --media /srv/rtpengine.conf \
  --private-ip 192.168.56.20 \
  --node sbc-01
```

Acrescente `--sip-ladder-trunk pbx` se o tronco `pbx` deve emitir HEP. Repita a opção para outros troncos autorizados e mantenha o OpenSIPS e o coletor HEP em um namespace de rede confiável. Use `--offline` quando o cache APT estiver preparado. Com Python 3 já disponível no host, use `--validate-input` para conferir o inventário, as dependências fixadas, os hashes, a compilação do perfil e a coerência dos endereços SIP e NG antes da instalação. Essa verificação dispensa o IP local já atribuído e termina antes do APT e da ativação de serviços.

Para uma instalação nova com acesso direto pela rede do cliente, use a mesma linha de instalação começando por:

```bash
sudo env LUMINOR_ALPHA_MANAGEMENT_ADDRESS=192.168.56.20 \
  bash bundle/installer/install-v0.1.sh
```

Acrescente todos os argumentos da composição escolhida. Informe em `LUMINOR_ALPHA_MANAGEMENT_ADDRESS` o IPv4 atribuído à interface de gestão do SBC. Em uma instalação nova com um único IPv4 público atribuído a uma interface ativa, o instalador detecta esse endereço e abre o Console em `https://IP_PUBLICO:8080`. Com múltiplos IPv4 públicos, selecione o endereço explicitamente. Autorize TCP 8080 no firewall do provedor e no firewall do host conforme a topologia.

Em rede com NAT ou proxy TCP, configure o IPv4 privado de gestão, o encaminhamento de TCP 8080 e o certificado do endereço externo. Sem configuração explícita e sem IPv4 público local, a instalação mantém o acesso de bancada em loopback com senha aleatória em `/etc/luminor/sbc/alpha/initial-admin-password`. Atualizações preservam a configuração de gestão existente.

No bundle com suporte SSH, informe também `LUMINOR_SUPPORT_SSH_MANAGEMENT_ADDRESS=192.168.56.20` e `LUMINOR_SUPPORT_SSH_ALLOWED_SOURCE=192.168.56.50/32` no mesmo `sudo env`, adequando os endereços à rede do cliente. O SBC instala a CA pública e o módulo de autenticação, valida a política efetiva e ativa o SSH na porta 22. Para um destino limpo de recuperação, use o endereço e a origem autorizada do destino. Consulte [a ferramenta local de contrachave](luminor-support-access.md#ferramenta-local-em-windows).

Na instalação com rede de gestão, o instalador gera um certificado HTTPS local para o IP. Entregue o certificado público `/etc/luminor/sbc/alpha/management-cert.pem` e confira seu SHA-256 por um canal confiável. Abra o painel em HTTPS e entre com `admin` e `luminor`. Qualquer IP que alcance o painel pode fazer esse login. Troque a senha imediatamente para liberar o painel e invalidar a senha inicial.

Conclua a troca inicial de senha antes de criar o primeiro backup operacional. Na restauração, configure a interface de gestão e a confiança TLS para os endereços do destino. A conta restaurada usa a senha do backup.

O instalador unificado recusa uma instalação existente para preservar configuração e credenciais. A atualização isolada do Alpha exige o mesmo esquema nas duas revisões. A transição para a migração 24 usa o procedimento administrativo de migração em janela de manutenção, com backup PostgreSQL verificado e o auxiliar `lab/install-alpha-console.sh` da composição autenticada. Use o checkout do pacote correspondente e teste a restauração antes da mudança no nó. O auxiliar cria uma cópia do banco antes de trocar a revisão ativa. Contas existentes mantêm as próprias senhas e o estado da troca inicial. Para recuperação, use o [fluxo de restauração](restored-clean-debian13.md).

Para atualizar uma instalação anterior que exigia código, use o auxiliar da nova composição verificada. O auxiliar instalado nas versões anteriores pode falhar na transição. Siga a [verificação e extração do Alpha](#atualização-do-plano-administrativo). Depois, execute a troca com a revisão anterior fixada.

```bash
anterior=$(readlink /opt/luminor/sbc/alpha/current)
sudo env LUMINOR_ALPHA_EXPECT_CURRENT="$anterior" \
  bash bundle/lab/install-alpha-console.sh COMMIT_COMPLETO DIRETÓRIO_DO_ALPHA_EXTRAÍDO
```

O auxiliar retira a dependência do arquivo legado na unidade de gestão e preserva as senhas já escolhidas. Se o arquivo protegido e a origem da configuração antiga estiverem presentes, o auxiliar pode restaurar a referência ao voltar a uma revisão que exige código. Uma instalação limpa só pode retornar a revisões compatíveis com o fluxo sem código de ativação.

### Composição Standard e W2

Na raiz extraída da candidata Standard/W2, use o procedimento abaixo. Ajuste os arquivos, o endereço e o nome do nó ao seu ambiente. Use um perfil Standard com observabilidade e declare no perfil quais troncos emitem SIP Ladder. Prepare a montagem dedicada de journals e os dois arquivos de mídia. Vincule o controle NG em `127.0.0.1:2223` para W2 e em `127.0.0.1:2224` para Standard. As faixas RTP devem ser disjuntas.

```bash
bundle="$PWD/bundle"
manifesto=676f10f11916bda58617233d8b8fb2780c8c25028fbed2a19dab2bcd06b4c63b
profile=/srv/profile.json
media_w2=/srv/rtpengine.conf
media_standard=/srv/rtpengine-standard.conf
ip_sip=192.168.56.20
no=sbc-01
journal=/var/lib/luminor-observability

sudo bash "$bundle/installer/install-v0.1.sh" \
  --release-dir "$bundle" --manifest-sha256 "$manifesto" \
  --profile "$profile" --media "$media_w2" --private-ip "$ip_sip" --node "$no" \
  --observability-storage "$journal" --rtcp-w2-capture-id 271 \
  --rtcp-w2-deferred --rtcp-w2-standard-config "$media_standard" --validate-input
```

Se o bind RTP usar outro IPv4 local, acrescente `--media-ip`. O preflight deve confirmar `Standard/W2 affinity, package pair and media bindings verified` e listar as duas faixas RTP e os listeners SIP. Confira esses valores com a política de rede e execute com os mesmos argumentos, retirando `--validate-input`, no Debian limpo destinado à instalação.

Na Hostinger, o preflight conferiu `676f10f1` com os arquivos do nó. A ausência de identificador de captura e montagem foi recusada com código 1. Os hashes da configuração e as invocações dos três serviços conferiram antes e depois. O índice em `/root/luminor-v010-w2v5-hostinger/release-sdpname.820gOI/runbook.wZCobE/SHA256SUMS` tem SHA-256 `0d8802dc28dd51f7f824dc26216940fa8d911a3b3fffb9d1dee61438f728cbab`.

Na Hostinger, o exemplo passou com a candidata `eae1ce39` e os arquivos do nó. A CLI instalada também confirmou o manifesto com `upgrade --check`. O controle sem identificador de captura e montagem recusou o preflight com código 1. Os hashes da configuração, as invocações das engines e a implantação 44 na revisão 6 permaneceram iguais. O índice em `luminor-hostinger-vps:/root/luminor-v010-w2v5-hostinger/evidence/eae1-runbook.Nls22z/SHA256SUMS` tem SHA-256 `f72c44926cbe461ca57891c563c25b2069f37ab8c282888a4ffa10573477fc40`.

O serviço Standard usa as rotas com uma ou duas pernas SDES e passagem direta dos codecs declarados. O W2 atende os perfis RTP. A instalação e publicação normais foram verificadas no Ryzen. O teste de continuidade iniciou uma chamada em cada relay, parou o relay oposto durante o diálogo e verificou a renegociação e o áudio nas duas pontas. Consulte o histórico de saúde do componente correspondente no Console e confirme o modo da tentativa no Routing Trace ao diagnosticar essa composição. [Composição Standard/W2](../architecture/standard-w2-media-composition.md#instalação) · [Continuidade e evidências](v0.1.0-qualification-report.md#continuidade-de-diálogos-standardw2)

Para a candidata de bancada com Routing Manager V2, use o digest do arquivo para validar o tar e o digest do manifesto para `--manifest-sha256`. Após extrair, confira o índice do arquivo, os índices do bundle e de pacotes e o índice dos utilitários em `recovery/`. Execute o instalador do bundle com os mesmos arquivos de perfil e mídia da instalação e `--validate-input`. Confirme a linha `Standard/W2 affinity, package pair and media bindings verified` e as duas faixas RTP retornadas. [Candidata de bancada e SHA-256](v0.1.0-qualification-report.md#candidata-standardw2-com-routing-manager-v2)

### CLI e Console 2.0

O bundle administrativo publica a CLI em `/opt/luminor/sbc/bin/luminorctl`. Execute `/opt/luminor/sbc/bin/luminorctl version` para conferir a versão instalada. A seleção do Console 2.0 usa o arquivo `frontend.env` coberto pelo manifesto do tar administrativo. A interface selecionada usa o endereço da API indicado acima. [Comandos e diagnóstico](luminorctl.md) · [Guia da integração](../development/unified-integration/INSTALLATION_GUIDE.md)

### Diagnostics Toolkit e captura PCAP

O APT registra as ferramentas do catálogo como instaladas manualmente. Isso preserva os pacotes durante a limpeza automática sem bloquear atualizações do Debian. O instalador preserva versões iguais ou mais recentes já configuradas na imagem base. Em uma recuperação em outro host, use o bundle correspondente ao fluxo de restauração. [Diagnóstico e permissões](luminorctl.md#ferramentas-de-suporte-no-host) · [apt-mark](https://manpages.debian.org/trixie/apt/apt-mark.8.en.html)

No bundle do Toolkit, a coleta periódica do `sysstat` fica desativada por debconf e pelos masks das unidades. O `dumpcap` permanece sem privilégios de captura e o helper do `mtr-tiny` é restrito à conta root por override persistente do `dpkg`. Imagens com coleta `sysstat` já habilitada, privilégios de captura preexistentes em `dumpcap` ou overrides e diversões incompatíveis exigem revisão administrativa antes do provisionamento. [sysstat no Debian](https://packages.debian.org/trixie/sysstat) · [tshark no Debian](https://packages.debian.org/trixie/tshark) · [mtr-tiny no Debian](https://packages.debian.org/trixie/mtr-tiny)

O Packet Capture do Console 2.0 depende do executor presente no bundle administrativo, de um volume dedicado e de configuração explícita do nó. Em um banco persistente, preserve o backup anterior à atualização e use o fluxo de migração do bundle para chegar ao schema 23 e conservar o histórico de auditoria e as permissões legadas. Após atualizar o banco, siga o procedimento de provisionamento do serviço e das interfaces autorizadas. [Packet Capture](packet-capture.md)

Na integração anterior, o Toolkit de 22 pacotes passou em Debian 13 offline com uma chamada PCMA. Na revisão `6122fba9`, os ensaios da API e da interface de captura passaram com PostgreSQL, Chromium e `tcpdump` em contêineres isolados. O executor dessa revisão também concluiu a captura durante o reinício do Node Agent em uma VM Debian 13. No bundle W2 da candidata, o ensaio instalado no Ryzen confirmou a captura autenticada, o download pela API e a auditoria. [Matriz de integração](../development/unified-integration/TEST_MATRIX.md#diagnostics-toolkit-e-packet-capture) · [Prova instalada](v0.1.0-qualification-report.md#bundle-com-os-avisos-de-distribuição)

## Habilitar proveniência de roteamento r2

Em uma instalação com observabilidade Standard, declare `observability.routing_journal_format: "r2"` e forneça a montagem dedicada com `--observability-storage`. Use o bundle com os pacotes de configuração e spool que declaram `X-Luminor-Routing-Journal: r2`. Execute primeiro com `--validate-input`. O instalador compila o perfil e verifica as capacidades declaradas antes de instalar os pacotes, inclusive quando RTCP W2 não foi selecionado. Consulte os [critérios de ativação e downgrade](../development/call-health-intelligence.md#ativação-explícita-da-proveniência-r2) para a validação operacional.

## Habilitar avaliação de roteamento r3

No perfil com `observability.level` igual a `standard`, escolha `observability.routing_journal_format` igual a `r3`. Preserve a montagem dedicada em `--observability-storage`. Use os pacotes de configuração e spool com `X-Luminor-Routing-Journal: r2` e `X-Luminor-Routing-Evaluation: r3`. Execute o instalador primeiro com `--validate-input` e o digest do manifesto da candidata. O preflight recusa um coletor anterior antes de modificar o sistema.

Após a instalação, confira o coletor com `sudo /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-routing-r3 /var/lib/luminor-observability/routing/events.log`. Ajuste o caminho ao valor escolhido em `--observability-storage`. Faça uma chamada pelos troncos autorizados e verifique **Avaliação de roteamento** na primeira tentativa do Routing Trace. Para o perfil W2 com transações de codec, use oferta SDP no INVITE inicial. [Consulta pela API e pelo Console](management-api.md#avaliação-no-routing-trace) · [Manifesto e inventários](v0.1.0-qualification-report.md#candidata-com-avaliação-de-routing-trace)

## Habilitar RTCP W2 em uma instalação limpa

Use um perfil com `observability.level=standard` e acrescente `--observability-storage /var/lib/luminor-observability --rtcp-w2-capture-id 271` ao comando. A montagem de journals deve ser dedicada, persistente e gravável apenas por root no diretório raiz. Os serviços precisam atravessar a raiz para chegar aos subdiretórios de journals. O modo `0711` na raiz permite a travessia e reserva a escrita e a listagem a root. O validador recusa `0700` antes de instalar. Se usar permissões de grupo ou ACLs, confira a travessia pelos usuários dos serviços em todo o caminho. O identificador de captura deve estar entre 1 e 2147483647. Use o RTPengine construído com `--rtcp-w2`, os módulos OpenSIPS W2, o pacote de configuração correspondente e o Alpha com migrações até a 20 e Node Agent W2. A verificação com `--validate-input` usa Python 3 e recusa bundles incompatíveis, perfis RC.2 e configurações que exigem codec-defer. Configure exclusivamente o controle NG local no RTPengine. O instalador controla as opções Homer desse perfil.

O OpenSIPS escreve em `rtcp-window/events.log` na montagem provisionada. O RTPengine usa a identidade dedicada `luminor-rtpengine-hep` e envia HEP para `/run/luminor-rtcp-ingress/hep.sock`. A captura W2 é iniciada por dependência da mídia e conserva a fila durante indisponibilidade da admissão PostgreSQL. O Node Agent recompila com observações de mídia, e a publicação verifica as diretivas W2 renderizadas. A manutenção do journal usa [rotação e arquivo W2](../development/call-health-intelligence.md#rotação-e-arquivo-do-journal-rtcp-w2). O [backup no formato 2](restored-clean-debian13.md#backup-e-restauração-do-rtcp-w2) inclui o journal, o cursor histórico e as filas W2.

Para o perfil com recibos de re-INVITE adiado, use o [par de pacotes candidatos e a seleção explícita](config-deb.md#ativação-explícita-dos-recibos-w2-de-re-invite). O perfil acrescenta `--rtcp-w2-deferred` e exige limites explícitos de direção de codec. O fluxo sem essa opção preserva a configuração W2 anterior.

O manifesto raiz da prova foi `607fa25e94caf25cb0b74813cc0750e1aac593340371c26861f4044d9560dd0e`. O bundle de laboratório reutilizou o frontend Alpha `4d09b71570165d6710b84caa2234456d39fb34f2`, com os binários Go recompilados, os módulos, o launcher e as migrações atualizados. O Debian 13 descartável iniciou systemd como PID 1, sem interfaces externas, com 1 GB de RAM, duas CPUs e uma montagem separada para os journals. As recusas de captura sem montagem e ID fora da faixa ocorreram antes do APT. A instalação aplicou a migração 20, manteve o console em HTTP 200 e recompilou o perfil instalado. O perfil padrão também instalou com HTTP 200, manteve o RTPengine dinâmico e deixou as unidades W2 inativas.

Com `lab/verify-installed-rtcp-w2.sh <mount> <profile> <capture-id>`, o Node Agent aprovou a configuração, e duas chamadas passaram por failover e re-INVITE nos dois sentidos. Durante a parada da admissão, 28 relatórios ficaram na fila e o PID do OpenSIPS permaneceu estável. O reinício da captura retomou a admissão e o PostgreSQL recebeu 20 relatórios, com oito rejeições e fila final vazia. Após reiniciar o contêiner, hashes de configuração, inode do journal e as 20 linhas persistiram. A segunda rodada repetiu os resultados e terminou sem sessões NG, com 40 relatórios persistidos no total. Este foi um restart do systemd no contêiner. A homologação por reboot de VM permanece aberta.

A regressão de manutenção confirmou que o lock exclusivo impede a renderização antes da inicialização do daemon. A revisão independente levou à checagem da configuração W2 em staging e à aquisição antecipada do lock. Na primeira instalação local, uma prova com credencial pública confirmou que as credenciais systemd exigiam propagação de montagens dentro do contêiner. Com essa propagação confinada ao contêiner, o teste revelou e corrigiu a ordem de inicialização do lock no launcher. Go vet, Race Detector e os testes do deploy, Node Agent e spool passaram.

Na Lightsail, `--validate-input` passou sob a fila exclusiva e em namespaces privados. O arquivo transportado tem SHA-256 `22cbbbe8cefc582a4b8dac1152f6411d5aaa5e6b94f9dc19c57f2a6c2f08dde9` e está em `~/luminor-lab/packages/p7-w2-install-preflight-22cbbbe8cefc`. A primeira execução consultou o sysfs herdado e encerrou antes do preflight. A repetição consultou as interfaces do namespace de rede ativo. Interfaces, rotas, firewall e listeners do host permaneceram iguais e o console respondeu HTTP 200. Os logs locais estão em `.worktrees/p7-w2-integrated-installer/`.

### Retenção dos arquivos RTCP W2

Depois de arquivar um predecessor com `journal-maintenance archive rtcp-window`, configure `/etc/luminor/sbc/rtcp-window-archive-retention.json` com proprietário `root:root` e modo `0600`. Aponte `archive_root` para a montagem dedicada dos arquivos, separada do journal ativo, com o subdiretório `rtcp-window` criado pelo arquivador. Escolha os prazos em segundos conforme a política do nó.

```json
{
  "archive_root": "/var/lib/luminor-journal-archive",
  "max_age_seconds": 604800
}
```

O campo opcional `receipt_max_age_seconds` define o prazo de guarda dos recibos a partir da conclusão da expiração. Sem esse campo, os recibos são preservados. Execute `sudo /usr/lib/luminor/sbc/journal-maintenance expire-rtcp-window` para uma varredura explícita. Para agendar, habilite `luminor-sbc-rtcp-window-archive-retention.timer` após configurar as montagens e a política. O timer vem desabilitado, é horário e tem atraso aleatório de até cinco minutos. Durante uma restauração pendente, o serviço é pulado e a CLI recusa a varredura. Use o [formato 2 para backup e restauração W2](restored-clean-debian13.md#backup-e-restauração-do-rtcp-w2).

Em Debian offline, o pacote de teste `luminor-sbc-config_0.1.0+rotationlab_all.deb` com SHA-256 `7cc8e2aad50204960a68da5e04d2e099685a2790f848c2270e06133aa9cd3784` passou pela verificação das unidades e pelo ensaio `lab/verify-journal-maintenance-isolated.sh`. O ensaio cobriu política ausente, arquivo na mesma montagem, lock ocupado, restauração pendente e hash incorreto. Expirou o arquivo antigo, preservou o recente, repetiu a varredura sem efeitos e purgou o recibo quando o prazo venceu. Conferiu os hashes de CDR e Routing Trace e os hashes e inodes do journal ativo e do cursor W2. A primeira execução offline precisou extrair os módulos OpenSIPS oficiais para a fixture.

Em outro contêiner Debian, com systemd como PID 1, o timer iniciou desabilitado no pacote e apresentou o próximo horário após a ativação de teste. O serviço foi iniciado manualmente. Ele pulou execuções sem política e durante restauração, e depois expirou um arquivo com política válida. O journal ativo e o cursor mantiveram os hashes.

A Lightsail executou a mesma suíte isolada sob a fila exclusiva com o bundle em `~/luminor-lab/packages/p7-w2-retention-530d4f077b22`. SHA-256 do manifesto `530d4f077b22c1ea4233d797f2203542608261a81fb35cc207dcad2f90960879`. Interfaces, rotas, firewall e listeners foram preservados e o console respondeu HTTP 200. A revisão independente confirmou o escopo opt-in e as travas. Os logs estão em `.worktrees/p7-w2-retention/`.

#### Disparo agendado após reboot

O ensaio usou uma cópia offline do Debian QEMU restaurado, com seus volumes ext4 independentes e o arquivo frio W2 de 2.111 bytes. No primeiro boot, o timer estava desabilitado. A preparação instalou a política de teste `root:root` com modo `0600`, prazo de um segundo e habilitou o timer para o próximo boot. A fixture preservou `OnCalendar=hourly` e usou apenas `RandomizedDelaySec=0` e `AccuracySec=1s` no drop-in de laboratório. O RTC do segundo guest foi iniciado às 05:59:05 UTC para observar o próximo horário. O relógio do host e as unidades distribuídas foram preservados.

Na tentativa intermediária, o timer disparou e a CLI antiga da imagem rejeitou a ação W2. A repetição extraiu CLI, helper e unidades do mesmo pacote `luminor-sbc-config_0.1.0+rotationlab_all.deb` e conferiu a montagem ext4 e o modo executável antes do boot. Depois de confirmar outro ID de boot, o systemd disparou a unidade às 06:00:00 UTC e ela terminou com sucesso às 06:00:01. A única carga expirada foi `49b55d457ff54875babc7c36489d4730`. O recibo de expiração ficou presente e os hashes dos três journals ativos e das 36 entradas nas filas W2 permaneceram iguais.

Seriais em `.worktrees/p8-w2-qemu/retention-r5/` no worktree da P7. SHA-256 da preparação `c3582672d52d455d787bf9195069f400501d8c266ca4c6508eeb5b78c1f13f2f` e do reboot `2f8ea74c80e6b7db1477c51b8686b739ef0ddf508b5cc46cc87d6a7430028d83`.

## Validação em Debian 13 limpo

Em 14/12/2026, o executor `lab/verify-unified-clean-debian.sh` chamou o instalador uma vez em um guest descartável Debian 13.8 amd64, com systemd como PID 1 e rede privada em systemd-nspawn na Hostinger. A raiz veio do debootstrap, com índices e cache APT pré-carregados para o modo offline. O executor preparou os endereços de teste com iproute2. Antes da execução não havia PostgreSQL, OpenSIPS, RTPengine nem componentes Luminor instalados.

- Um digest incorreto foi recusado antes da instalação. O comando com o digest válido instalou e habilitou as unidades e deixou PostgreSQL, OpenSIPS, RTPengine, API, Node Agent, CDR e SIP Ladder ativos. A segunda execução foi recusada com os hashes da configuração preservados. Os endereços e rotas IPv4 e IPv6 permaneceram iguais.
- SIPp estabeleceu e encerrou uma chamada PCMA pelas duas pernas B2BUA instaladas. O áudio reconstruído da captura teve 200 pacotes por ponta, sem duplicatas nem amostras ausentes. Os dois tons, 880 Hz no UAC e 440 Hz no UAS, passaram em 20 de 20 janelas de cada lado, totalizando quatro segundos por direção. A consulta NG final retornou zero sessões.
- O PostgreSQL armazenou cinco marcos de CDR e dez mensagens Ladder, cinco em cada perna. O Chrome autenticou no console instalado, exibiu as dez linhas do Ladder e três entradas do CDR da mesma chamada e confirmou o logout.
- O guest e o proxy descartáveis foram encerrados. O SBC e o gerador do ensaio de 72 horas continuaram ativos, com os mesmos horários de início.

O bundle validado usou o Alpha de `4d09b71570165d6710b84caa2234456d39fb34f2`, OpenSIPS e módulos de autenticação `3.6.10-1`, módulos Luminor `0.1.0~lab2`, pacotes de RTPengine e configuração `0.1.0~pilot1`, daemon Debian `12.5.1.31-1`, CDR e SIP Ladder `0.1.0~unified1` e PostgreSQL `17.12-0+deb13u1`. A homologação integral ainda depende do conjunto final de pacotes e dos demais itens da [matriz](../../TEST_MATRIX.md#rastreabilidade-da-definition-of-done-v010).

| Arquivo da validação | SHA-256 |
| --- | --- |
| Manifesto raiz | `cf56a45659ebc520a4dfe01c49b85473a57e86e7ea242735c960514972222ad9` |
| Instalador único | `16d9d67e89451a2348a1f14881c01a8b8cfddb627061d9ce0e467de48f1b3499` |
| Alpha instalado | `d7454963d08e9665c83ad63d2499ab19f8da403e856f8868fed77a38e036d8b0` |
| Captura da chamada | `7f4b5e727ca9c23d91f9e97c7e61e066cc217fe5b3a5af998e819769b5c6af26` |
| Captura da tela no Chrome | `f5eaf111527e0f1116703443eab1b70075016a7bbd0525537dd2eacc7c581c79` |

### Reparo da inicialização do HTTPS legado

A instalação padrão abre o HTTPS na porta 8080 diretamente pela Management API. Algumas instalações usam um socket separado do systemd, chamado `luminor-external-web.socket`, para encaminhar o acesso público a um IP interno. Se o journal mostrar `deleted to break ordering cycle` para esse socket, execute o utilitário incluído no Alpha do instalador unificado.

```bash
sudo bash /opt/luminor/sbc/alpha/current/installer/repair-external-web-boot.sh
```

O utilitário reconhece a unidade legada, exige que o firewall já esteja ativo, preserva o endereço público e grava uma cópia da configuração anterior. A unidade passa a iniciar em `multi-user.target`, depois do firewall e da rede. O reparo ativa o socket existente sem reiniciar a máquina. Em instalações com HTTPS direto, o utilitário apenas informa a ausência do socket legado. Depois da execução, confira o acesso público e o log de boot.
