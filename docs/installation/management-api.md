# API administrativa e de diagnóstico

O instalador unificado de `43a924bf` provisiona a API, o Node Agent, o Console 2.0 e o banco PostgreSQL. A unidade `luminor-sbc-api.service` usa o binário selecionado por `/opt/luminor/sbc/alpha/current` e escuta em `127.0.0.1:8080`. O systemd entrega `db_url` e `totp_key` a partir dos arquivos protegidos `/etc/luminor/sbc/alpha/db-url` e `/etc/luminor/sbc/alpha/totp-key`. Para administração remota, use o túnel SSH descrito no manual. [Instalação e acesso ao nó](unified-debian13.md#acesso-ao-nó)

No perfil com rede de gestão, a API também serve o Console em HTTPS no IPv4 selecionado. O login inicial recebe `activation_code` além de usuário e senha. A API confere a origem TCP e retorna `password_change_required: true` com uma sessão temporária. Essa sessão permite `POST /api/v1/auth/initial-password` pela estação de ativação e `POST /api/v1/auth/logout`. A troca recebe `{"password":"nova senha do administrador"}` e devolve uma sessão administrativa. Os tokens anteriores ficam revogados. [Provisionamento do perfil de gestão](unified-debian13.md#executar-a-instalação)

## Instalação manual para desenvolvimento

Para compilar fora do pacote distribuído, use a versão Go de `go.mod`:

```bash
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -o luminor-management-api ./apps/management-api
```

Na VM Debian 13, instale o binário em `/opt/luminor/sbc/bin/luminor-management-api` e use a unidade `infrastructure/systemd/luminor-sbc-api.service`. Prepare o [Node Agent](node-agent.md) e o grupo `luminor-control`. A API escuta somente em `127.0.0.1:8080`.

Prepare o [banco de identidade](identity-postgresql.md) e o primeiro administrador. Grave a configuração de conexão da função PostgreSQL da API em `/etc/luminor/sbc/api-db-url`, com permissão 0600 e acesso restrito a root. O systemd entrega o valor ao processo por `LoadCredential`. Para execução manual, informe `-db-url-file`. A credencial de operação anterior deixa de ser aceita.

Use uma função PostgreSQL separada da função de migração. Ela precisa de `CONNECT` no banco, `USAGE` no schema `luminor`, `SELECT` em `users`, `roles`, `role_permissions`, `sessions` e `user_totp`, `INSERT` em `sessions`, `audit_events` e `user_totp`, `INSERT (username, password_hash, role_name)` em `users`, `UPDATE (revoked_at)` em `sessions` e `UPDATE` em `user_totp`.

## Autenticação e consultas administrativas

Envie `{"username":"admin","password":"..."}` em `POST /api/v1/auth/login` usando um cliente que leia a senha por entrada protegida. O retorno inclui `access_token` e `expires_at`. Use o token em `Authorization: Bearer`. A sessão expira em oito horas, armazena no PostgreSQL somente o hash do token e pode ser revogada por `POST /api/v1/auth/logout`. O login limita a taxa e a quantidade de verificações Argon2 concorrentes no processo.

`GET /api/v1/system/status` e `GET /api/v1/system/health` exigem `system:read`. `GET /api/v1/media/sessions` exige `media:read`. O papel viewer tem acesso apenas aos endpoints de sistema. Um token ausente, inválido, expirado ou revogado recebe 401. Um usuário autenticado sem a permissão recebe 403. A API consulta o Node Agent pelo socket Unix e responde 503 quando ele estiver indisponível.

Quando o Node Agent é iniciado com `-standard-ng-port` para uma instalação com dois relays locais, a lista de mídia alterna entre os dois nós até o limite de 64 chamadas. A lista e as métricas de mídia retornam 503 se qualquer um dos nós estiver indisponível. Os indicadores instantâneos somam os dois relays. O Prometheus mantém os contadores separados pelos rótulos `relay="primary"` e `relay="standard"`, pois um relay pode reiniciar independentemente do outro. No formato JSON os contadores primários permanecem nos campos existentes e os do segundo relay ficam em `standard_totals`. A configuração padrão consulta apenas `127.0.0.1:2223` e mantém a exposição anterior.

Nesse modo, `GET /api/v1/system/health` inclui `rtpengine_standard_ng` com estado `pong` ou `unavailable`. A indisponibilidade do Standard também produz HTTP 503 na consulta de saúde.

`GET /api/v1/system/health/history` inclui `standard_media` quando a composição está habilitada e o coletor de histórico está provisionado. A série contém o estado, as observações e os reinícios da unidade `luminor-sbc-media-standard.service`. O instalador dual reserva um diretório privado persistente de estado para o Node Agent.

A migração `00007_network_inventory.sql` concede `network:read` a admin e operator. Com essa permissão, `GET /api/v1/network/interfaces` consulta o inventário IPv4 e IPv6 do namespace em que o Node Agent executa. O viewer continua limitado às permissões de sistema e recebe 403 para o inventário. Consulte os [contratos da Alpha](../development/alpha-workstreams.md).

## Packet Capture

A captura é opcional. A API autentica a sessão e consulta um executor local pelo socket Unix privado `/run/luminor-packet-capture/control.sock`. Provisione o executor e o acesso ao grupo dedicado conforme o [guia do Node Agent](node-agent.md). A API continua sem privilégios de captura. O inventário apresenta o nó local quando o executor está disponível e a sessão tem permissão. Um executor indisponível retorna HTTP 503.

A migração `00017_packet_capture_permissions.sql` concede as operações abaixo ao papel `admin`, exigido também pela API. O executor restringe as operações e o histórico ao proprietário autenticado. Um identificador ausente ou de outro usuário recebe 404. O acesso a RTP, RTCP, SIP com mídia, TCP e UDP genéricos, tráfego geral e `interface: "any"` exige também `packetcapture:full`, concedida explicitamente. Uma concessão por papel alcança todas as contas com aquele papel. Restrinja a ativação a nós cuja administração autoriza a visibilidade sobre o tráfego capturado.

| Operação HTTP | Permissão |
| --- | --- |
| `GET /api/v1/packet-captures/options` | `packetcapture:read` |
| `GET /api/v1/packet-captures/metrics` | `packetcapture:read` e `packetcapture:full` |
| `GET /api/v1/packet-captures` | `packetcapture:read` |
| `GET /api/v1/packet-captures/{id}` | `packetcapture:read` |
| `POST /api/v1/packet-captures` | `packetcapture:start` |
| `POST /api/v1/packet-captures/{id}/stop` | `packetcapture:stop` |
| `GET /api/v1/packet-captures/{id}/download` | `packetcapture:download` |
| `DELETE /api/v1/packet-captures/{id}` | `packetcapture:delete` |

Consulte `options` para saber o identificador do nó, as interfaces autorizadas, as opções de tráfego e os limites efetivos. Exemplo de corpo JSON para solicitar uma captura de SIP com filtro de endereço em qualquer direção:

```json
{
  "node": "sbc-local",
  "interface": "eth0",
  "profile": "sip",
  "duration_seconds": 60,
  "filters": {
    "host_ip": "192.0.2.4"
  }
}
```

Use o valor de `node` e o nome da interface retornados pelo executor. O perfil padrão é SIP. Os outros perfis previstos são `rtp`, `rtcp`, `sip_rtp_rtcp`, `tcp`, `udp`, `icmp` e `general`. Os filtros opcionais são `source_ip`, `destination_ip`, `host_ip`, `cidr`, `source_port`, `destination_port`, `port_from`, `port_to` e `protocol`. A API limita pedidos a 300 segundos e 500.000.000 bytes. O executor pode aplicar limites menores. A criação retorna HTTP 202 e um identificador hexadecimal de 32 caracteres. Consulte o detalhe para acompanhar tamanho, duração, motivo de término e data de expiração. Uma captura continua sob controle do executor quando o navegador é fechado.

O download exige a sessão autorizada e retorna o PCAP como anexo em streaming com `Cache-Control: no-store`. A API não publica um link estático ou reutilizável sem a sessão. A exclusão bem-sucedida retorna HTTP 204. Filtros inválidos são recusados com 422, conflito de estado ou concorrência com 409 e armazenamento insuficiente com 507.

A API registra solicitações, resultados e recusas na tabela de auditoria. O evento guarda o operador, quando conhecido, e o identificador da captura, quando válido. A credencial de serviço da API usa o privilégio de inserção existente em `luminor.audit_events`. O executor audita as transições assíncronas no journal de serviço. Os registros da API não incluem filtros, tokens, caminhos locais ou conteúdo do PCAP.

O endpoint autenticado de métricas devolve até 4 KiB com dados agregados do nó em formato Prometheus. As séries não incluem IDs de captura, usuários ou identificadores de chamada.

## Distribuir o console estático da Alpha

No ambiente de desenvolvimento, execute `npm ci` e `npm run build` em `apps/web-console`. Copie `dist` para um diretório dedicado, como `/opt/luminor/sbc/web`, com os artefatos de build legíveis pelo serviço. Mantenha a escrita restrita ao administrador e configure `-web-root=/opt/luminor/sbc/web` nos argumentos de inicialização de `luminor-management-api`. O binário Go serve o HTML e os assets na mesma origem das rotas da API. O SBC pode ser acessado pelo navegador por um túnel SSH para `127.0.0.1:8080`. O runtime de produção usa o binário Go e os arquivos estáticos.

Com um token de administrador, `GET /api/v1/roles` lista papéis e permissões. `GET /api/v1/users?limit=25` lista usuários sem verificadores de senha. Se houver `next_after` na resposta, informe o valor no parâmetro `after` da próxima consulta. `POST /api/v1/users` recebe um objeto com `username`, `role` e `password`. A senha é enviada pela mesma via protegida do login. O retorno 201 identifica o usuário criado e 409 indica nome duplicado. A criação é gravada junto com o evento de auditoria. As três operações exigem `users:manage`.

## MFA por TOTP

Aplique a migração de TOTP e crie `/etc/luminor/sbc/totp-key` com 32 bytes aleatórios codificados em hexadecimal. O comando abaixo cria o arquivo com permissão 0600 e recusa sobrescrita:

```bash
sudo bash -c 'umask 077; set -C; openssl rand -hex 32 > /etc/luminor/sbc/totp-key'
```

O systemd entrega a chave por `LoadCredential`. Para execução manual, use `-totp-key-file`. Guarde a chave em backup protegido separado do banco. O serviço precisa da mesma chave para verificar contas já inscritas.

1. Com uma sessão autenticada, envie a senha atual a `POST /api/v1/auth/totp/setup`. Importe a URI recebida em um aplicativo autenticador. Ela contém um segredo e deve permanecer privada.
2. Envie `{"otp":"123456"}`, substituindo pelo código do aplicativo, a `POST /api/v1/auth/totp/confirm` dentro de dez minutos. Após cinco códigos inválidos, reinicie o cadastro. A confirmação ativa TOTP e revoga todas as sessões daquele usuário.
3. Faça login novamente com usuário, senha e o próximo código no campo `otp`. O servidor aceita uma janela de 30 segundos antes e depois da atual e recusa a reutilização de um código já aceito.

Valide o login, a revogação, a criação de usuários, os papéis e os códigos HTTP na VM. Para MFA, inclua a rejeição de código inválido, a repetição de código aceito e a revogação das sessões anteriores. O console Alpha aceita OTP no login. O cadastro e a recuperação de MFA pela interface e a edição de contas seguem pendentes. [Chi Router 5.5.0](https://github.com/go-chi/chi/releases/tag/v5.5.0) · [RFC 6238](https://www.rfc-editor.org/rfc/rfc6238)

## Rascunhos de configuração

Em trunks UDP e TCP, `profile.trunks[].address` aceita um FQDN canônico quando `profile.resolved_endpoints` associa esse nome a um IPv4 aprovado. O FQDN usa ASCII minúsculo, pelo menos dois rótulos e nenhum ponto final. Inclua apenas associações usadas pelos trunks ou por seus grupos de origem. A API compila a mesma associação usada na simulação e na validação do executor. Alterar o destino exige novo rascunho e validação. Trunks TLS usam endereço IPv4 literal no perfil.

Para peers públicos com listeners nomeados, declare `profile.allow_public_sip_peers: true`. O destino de cada trunk continua explícito. Em `profile.network_groups`, cada grupo referencia origens IPv4, redes CIDR ou FQDNs fixados em `resolved_endpoints`. Selecione o grupo por `profile.trunks[].source_group` apenas em ingressos. A origem principal do trunk e as origens do grupo seguem a autenticação, a porta UDP e o transporte do listener vinculado. Em TLS, o uso do grupo requer `reuse_tls_flow: true`. Valide o rascunho e confira as origens e os próximos saltos do artefato antes de publicar. [Configuração de IP público direto](unified-debian13.md#ip-público-direto)

A revisão exige que cada grupo tenha um trunk de ingresso. O compilador recusa a sobreposição com outros ingressos, egressos, binds ou aliases em toda a revisão, inclusive quando os listeners têm portas diferentes. O grupo pode incluir o IPv4 principal do próprio trunk. No editor do Console 2.0, o grupo, a associação e os IPv4 aprovados entram no mesmo rascunho.

Aplique a migração `00004_config_drafts.sql` e conceda à conta da API `SELECT` e `INSERT` em `luminor.configuration_revisions`. Instale o compilador no [Node Agent](node-agent.md). Em `POST /api/v1/config/drafts`, envie `description` e `profile`, cujo conteúdo segue o [perfil de trunks](../development/trunks-p1.md). A operação exige `config:write`. O perfil é compilado no agente antes de ser gravado, e um perfil rejeitado recebe 422.

Aplique também `00005_config_validation.sql` e conceda à conta da API `SELECT` e `INSERT` em `luminor.configuration_validations`. Com `config:write`, envie `{"revision_id":1}` a `POST /api/v1/config/validate`, usando o ID da revisão a verificar. A resposta registrada é `approved` (200), `rejected` (422), `artifact_changed` (409) ou `unavailable` (503). Com `config:read`, consulte os 50 resultados mais recentes em `GET /api/v1/config/versions/{id}/validations`. Essa operação executa somente a validação da configuração temporária.

Para revisar o artefato antes de publicar, consulte `GET /api/v1/config/versions/{id}/compare?base={base_id}` com `config:read`. A resposta traz os metadados de ambas as revisões, a primeira linha alterada e o bloco entre o prefixo e o sufixo comuns. Como o compilador atual gera um arquivo completo de inicialização, qualquer diferença nesse arquivo recebe `restart_required: true`.

A migração `00006_config_deployments.sql` habilita o registro de solicitações. Conceda `SELECT` e `INSERT` em `luminor.configuration_deployments` à conta da API. Um administrador pode enviar `{"revision_id":1,"restart_authorized":false}` a `POST /api/v1/config/publish` ou `POST /api/v1/config/rollback`. A validação mais recente da revisão deve estar aprovada. O rollback também exige uma publicação anterior da revisão de destino. A resposta 202 confirma o registro em `pending`. A aplicação é executada no próprio nó pelo serviço descrito abaixo. Em uma VM descartável, verifique a serialização enviando duas solicitações concorrentes para uma revisão aprovada e confirme que apenas uma recebe 202.

Consulte a operação usando seu ID em `GET /api/v1/config/deployments/{id}` com `config:read`. A resposta inclui a revisão anterior conhecida, a validação associada, o estado e, quando disponível, a data de término. A camada de persistência oferece transições auditadas de `pending` para `applying` e de `applying` para `applied`, `failed` ou `recovery_required`. Uma operação interrompida em `applying` fica reservada para reconciliação com o estado da engine.

O rascunho guarda o perfil normalizado, o texto compilado, o SHA-256 de cada um, o autor e a descrição. A gravação inclui um evento de auditoria na mesma operação. `GET /api/v1/config/versions` retorna até 50 versões por página, da mais recente à mais antiga. Para continuar, envie `before` com o menor ID da página. `GET /api/v1/config/versions/{id}` retorna o conteúdo e o artefato. As consultas exigem `config:read`. Esse fluxo prepara rascunhos sem aplicar mudanças às chamadas.

Os perfis fixos PCMA ↔ Opus e os perfis que definem a perna SIP INFO entram no mesmo campo `profile.media_profiles`. A rota referencia o perfil por `media_profile`. [Exemplos de transcodificação e DTMF](unified-debian13.md#perfis-de-transcodificação-e-dtmf)

### Rascunhos RC.2

O campo opcional `profile.media_profiles.<nome>.transcoding_engine` aceita `standard` ou `luminor_optimized`. A omissão usa Standard como política de compatibilidade. Quando nenhum perfil declara o campo, o compilador conserva o artefato legado. Uma escolha explícita gera um rascunho RC.2. O campo fica nos bytes da revisão, com o SHA-256 do perfil e do artefato registrado pelo fluxo existente.

A validação confere o SHA-256 persistido e usa o parser OpenSIPS. Os simuladores legado e V2 informam `decision.requested_transcoding_engine` nas decisões RC.2 com rota selecionada. Esse valor representa a configuração solicitada. Saúde, reserva e engine efetiva dependem da admissão no runtime. A prévia de cabeçalhos mantém os hashes do mesmo rascunho.

`POST /api/v1/config/publish` e `POST /api/v1/config/rollback` devolvem HTTP 409 com `code: rc2_media_draft` para esses artefatos. A operação é recusada antes de entrar na fila. O executor local e o modo `--prepare` do runtime também recusam o marcador de rascunho. [Evidência no PostgreSQL](transcoding-rc2.md#contrato-administrativo-de-rascunho)

### Diagnóstico de instâncias RC.2

`GET /api/v1/media/transcoding/instances` exige `media:read` e retorna o estado das duas instâncias, inclusive quando o serviço está ausente ou parado. O Node Agent usa o estado do systemd e a verificação local NG. Quando confere a evidência de partida da execução atual, o diagnóstico inclui versão, caminho e SHA-256 do ELF mapeado. Os estados distinguem falha na consulta, divergência de namespace, falta de evidência de partida e NG indisponível. [Prova das instâncias](transcoding-rc2.md#diagnóstico-de-partida-e-resposta-ng)

## Executor local de publicação

Instale também `luminor-sbc-deploy-recover@.service`. Em janela de manutenção, para uma operação `applying` ou `recovery_required` com cópia preservada, execute `sudo systemctl start luminor-sbc-deploy-recover@123.service`, substituindo `123` pelo ID da operação. O serviço usa a mesma credencial e o mesmo bloqueio local que a publicação. Depois de restaurar e reiniciar o OpenSIPS, encerra a operação como `failed` com o evento `config.publish.restored_locally` ou `config.rollback.restored_locally`. Se a cópia estiver ausente ou a configuração ativa divergir das versões conhecidas, investigue o arquivo e o journal antes de reconciliar o estado no banco.

Gere o binário com `GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -o luminor-config-deploy ./apps/config-deploy`. Instale-o em `/opt/luminor/sbc/bin/` e instale `luminor-sbc-deploy.service` no systemd. Use uma credencial PostgreSQL separada em `/etc/luminor/sbc/deploy-postgres-dsn`, com permissões de leitura das revisões, validações e operações, atualização de `status` e `finished_at` das operações e inserção na auditoria. Mantenha a credencial e o diretório de configuração sob controle de root. O arquivo ativo deve ser regular e legível pelo serviço de sinalização com usuário dinâmico. Use a mesma configuração de módulos no executor e no Node Agent.

O instalador Alpha provisiona as duas unidades de deploy e recuperação quando o bundle ou o pacote de configuração as fornece. No PostgreSQL local gerenciado, a conta `luminor_alpha_deploy` tem privilégios específicos do executor e autenticação peer vinculada ao usuário root do sistema para a base `luminor_alpha`. A credencial fica em arquivo root com modo `0600`. A reexecução valida o mapeamento e mantém os arquivos existentes. Um DSN personalizado é preservado e deve ser validado pelo administrador antes de usar a publicação. A aplicação continua iniciada manualmente pelo operador com a autorização de reinício registrada.

Após registrar a solicitação, execute `sudo systemctl start luminor-sbc-deploy.service` na janela de manutenção. Alterações no arquivo exigem `restart_authorized: true`. O executor confirma novamente o hash pelo Node Agent, preserva a cópia privada `opensips.cfg.before-ID` e troca apenas o arquivo do OpenSIPS. Para configurações compiladas com o listener de prontidão, o executor também exige resposta SIP 200 a OPTIONS em 127.0.0.1:15060, com o Call-ID esperado. Configurações anteriores sem esse listener usam a verificação do systemd durante a restauração. Na VM Debian 13, consulte o estado da operação, compare os hashes, confira o journal e rode a chamada SIPp antes de considerar a revisão operacional. Uma interrupção pode deixar `applying` e uma falha de compensação pode deixar `recovery_required`. Esses estados impedem nova publicação enquanto o arquivo ativo e a cópia preservada são inspecionados.

A inclusão do listener altera o hash dos artefatos. Para publicar um perfil armazenado antes dessa mudança, crie e valide uma nova revisão com o mesmo perfil. Na VM, use `ss -lun` para conferir que 15060 está vinculada apenas a loopback. Capture o tráfego em `lo` durante a publicação para verificar a troca OPTIONS e compare com o estado da operação.

Para revisões com `observability`, o executor verifica antes da publicação o journal e o replay CDR. Standard exige também Routing Trace. Quando a política declara troncos Ladder, o coletor precisa estar escutando no namespace da sinalização. Após a ativação, o executor verifica as assinaturas de journal e o emissor HEP exigido no runtime preparado. Uma falha nessa etapa restaura a configuração anterior. Ao executar rollback, o executor prioriza a recuperação SIP e registra no journal a degradação de observabilidade. A entrega do Ladder exige a comprovação de uma chamada e de seus registros no banco. [Prova do executor e da compensação](../development/call-health-intelligence.md#prontidão-das-revisões-no-executor)

## Avaliação no Routing Trace

`GET /api/v1/call-intelligence/calls/routing` exige `siptrace:read` e consulta a chamada pela identidade completa do CDR. Em um perfil Standard com `observability.routing_journal_format` igual a `r3`, a primeira tentativa pode trazer `evaluation.excluded_candidates` e `evaluation.passed_admission_checks`. Os descartes identificam o tronco e o motivo observado. As admissões indicam as verificações SIP bem-sucedidas e seus escopos. Cada lista vazia representa uma avaliação registrada sem itens naquela lista. As tentativas legadas e as de retry omitem `evaluation`.

Uma tentativa emitida pela composição dual pode incluir `media_relay_mode` com `standard` ou `w2`. O valor identifica a seleção fixada para o diálogo e aparece também na exportação comercial. O campo histórico `requested_media_engine` mantém o contrato existente. A publicação e o rollback de uma revisão com o emissor r4 exigem a confirmação do leitor ativo no journal.

No Console 2.0, abra a chamada em Call Intelligence, consulte o Routing Trace e expanda **Avaliação de roteamento** na primeira tentativa que oferecer esse detalhe. A ativação exige o coletor compatível com `r3` e a confirmação do arquivo ativo do Routing Trace. Se esse coletor estiver indisponível no início do serviço de sinalização, a publicação no Routing Trace fica suspensa até uma nova ativação com o coletor disponível. [Contrato e guardas de ativação](../development/call-health-intelligence.md#emissão-e-guardas-do-r3)

## Codec recebido por tentativa

`GET /api/v1/call-intelligence/calls/media` exige `siptrace:read` e recebe `node`, `boot` e `logical_call` do CDR. Cada item de `attempts` pode incluir `received_audio_codec` em `ingress` e `egress`, no formato `nome/taxa[/canais]`. O campo descreve o codec predominante recebido na observação terminal. Ele é omitido nas observações legadas e nas pernas sem evidência suficiente.

Para ativar a emissão, publique um perfil Standard com `observability.media_codec_history` igual a `true`. A publicação e o rollback para uma revisão com essa opção exigem um coletor ativo que confirme o formato `m3` no mesmo journal de roteamento. Após a ativação, o executor confere se a configuração em execução manteve o parâmetro de emissão. [Compatibilidade e recuperação](../development/call-health-intelligence.md#codec-de-áudio-recebido-por-perna)

## Recusa de transcodificação por tentativa

Na mesma consulta de mídia, `attempts[].offer_refusal` pode trazer `transcoding_quota` quando a oferta inicial da tentativa é recusada pelo limite de transcodificação do RTPengine. O campo pertence à tentativa identificada por `attempt`. Abra **Mídia** ou **Linha do tempo** em Call Intelligence para ver a causa no Console.

Ative `observability.media_offer_refusal_history` no perfil Standard. A publicação e o rollback para uma revisão com a opção ativa exigem que o spool confirme o formato `mf1` no journal ativo de roteamento. O histórico pode coexistir com `m3` e usa o mesmo armazenamento dedicado. [Contrato e recuperação](../development/call-health-intelligence.md#recusa-inicial-de-transcodificação-no-histórico)
