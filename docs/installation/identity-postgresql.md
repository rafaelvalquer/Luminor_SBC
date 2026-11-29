# Banco de identidade da P4

Provisione um banco PostgreSQL dedicado para o plano administrativo e uma conta de migração com permissão para criar o schema. O banco de identidade é independente do registrant da sinalização.

No host de build com Go 1.24 ou compatível:

```bash
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -o luminor-admin-bootstrap ./apps/admin-bootstrap
```

Na VM Debian, aplique a migração pelo Goose usando um perfil PostgreSQL local previamente configurado. O exemplo usa um serviço libpq registrado no host e mantém a senha do banco fora da linha de comando:

```bash
goose -dir database/migrations postgres 'service=luminor_migrate' up
```

Para provisionar o primeiro administrador, use o mesmo serviço PostgreSQL, ou outro com permissão para inserir em `users` e `audit_events`:

```bash
read -rs bootstrap_password
printf '%s\n' "$bootstrap_password" |
  PGSERVICE=luminor_migrate ./luminor-admin-bootstrap --username admin
unset bootstrap_password
```

O comando recebe a senha pela entrada padrão e armazena um verificador Argon2id com salt aleatório. Use uma senha exclusiva de 15 a 256 bytes. A criação e o registro de auditoria usam a mesma transação e o comando recusa uma segunda criação depois que houver qualquer conta no banco.

Na validação futura, confirme que a migração cria os papéis admin, operator e viewer e que a primeira execução insere uma conta e um evento de auditoria. Repita a execução para verificar a recusa e confirme a integridade das linhas existentes. Em seguida, configure a [API administrativa](management-api.md) para usar o banco de identidade. [pgx 5.7.6](https://github.com/jackc/pgx/tree/v5.7.6)

## Evidência de migração, identidade e API local

Na VM Debian 13.7, o Goose v3.24.3 aplicou as seis migrações em um cluster PostgreSQL 17 temporário, dentro do namespace isolado usado na P3. O bootstrap criou um administrador com Argon2id e um evento de auditoria. A segunda tentativa foi recusada. A API usou uma conta separada, com permissões limitadas no schema.

A API retornou 401 sem token e com senha incorreta. Com login válido, a consulta de saúde obteve diagnóstico real do Node Agent. O socket Unix tinha modo 0660 e recusou acesso a nobody. A criação de viewer retornou 201, a duplicata retornou 409 e a listagem paginada omitiu hashes. O viewer consultou saúde, mas recebeu 403 ao consultar mídia ou usuários. A sessão expirada e o token revogado após logout retornaram 401. Depois do encerramento do agente, a API retornou 503. As credenciais e os tokens não foram impressos.

Para reproduzir, compile os binários luminor-admin-bootstrap, luminor-node-agent e luminor-management-api em um diretório junto com o Goose v3.24.3. Na VM dedicada com as unidades P3 configuradas para o namespace luminor-p3-acceptance, execute `sudo bash lab/verify-p4-identity.sh DIRETORIO_DOS_BINARIOS /var/tmp/luminor-p4-novo`. Se o diretório de saída ficar dentro de outro diretório temporário, o usuário postgres precisa conseguir atravessar seus pais. Resultados em /var/tmp/luminor-p4-identity.QRZaDK/run. O cluster temporário e as engines foram encerrados ao fim do ensaio. TOTP, tráfego durante uma chamada e publicação continuam na matriz de testes.

### MFA por TOTP na VM Debian 13

Em 29/11/2026, `lab/verify-p4-identity.sh` executou a regressão em namespace de rede isolado com PostgreSQL temporário. O cadastro recusou senha incorreta (401), gerou a URI de configuração (201) e confirmou o código (204). A confirmação revogou a sessão anterior (401). O login exigiu o segundo fator, aceitou um código novo (200) e recusou sua repetição (401). Outra tentativa de cadastro retornou 409. A base registrou o segredo selado com 48 bytes e um evento `auth.totp.enable`. A regressão de identidade e RBAC também passou.

Os resultados ficam em `/var/tmp/luminor-p4-totp.kzh4Gu/run/http-results.txt` e `/var/tmp/luminor-p4-totp.kzh4Gu/run/audit.txt` na VM.

### Rascunhos e validação de configuração

Em 29/11/2026, a regressão isolada compilou os binários e empacotou o compilador de trunks com seu template. Com o PostgreSQL temporário, o administrador criou uma revisão (201), um perfil inválido retornou 422 e uma tentativa do viewer retornou 403. A consulta retornou uma única revisão, com os dois hashes SHA-256 conferidos independentemente.

O OpenSIPS aprovou a revisão (200). A divergência simulada no banco temporário retornou 409 e a interrupção do Node Agent retornou 503. Os três resultados constam no histórico e na auditoria. O SHA-256 da configuração ativa permaneceu `5553bf2ef70304b8f541658f9c6d920367027b64bb2063b44df0d5a970769bd4`. A rejeição pelo parser nativo ainda precisa ser exercitada.

Os registros ficam em `/var/tmp/luminor-p4-config.G7eXa6/run/http-results.txt` e `/var/tmp/luminor-p4-config.G7eXa6/run/audit.txt` na VM.

Em uma segunda execução isolada, o teste comparou uma revisão consigo mesma e obteve listas vazias, sem indicação de reinício. Depois alterou o número de uma rota de 7000 para 7002 e verificou que o bloco retornado reconstruía exatamente o artefato da segunda revisão. A API indicou reinício e retornou 400 para ID inválido, 404 para revisão ausente e 403 para o papel `viewer`. A regressão de identidade e validação da configuração também passou. Os registros ficam em `/var/tmp/luminor-p4-compare.mL39pF/run/http-results.txt` e `/var/tmp/luminor-p4-compare.mL39pF/run/audit.txt` na VM.

No teste da fila, dois pedidos concorrentes para a revisão aprovada retornaram 202 e 409. A consulta recuperou a operação em `pending` e o PostgreSQL registrou um evento `config.publish.requested`. Publicação sem aprovação e rollback sem publicação anterior retornaram 409. Pedidos de publicação e consultas pelo perfil `viewer` retornaram 403. A execução cobriu o registro da solicitação. Ativação, rollback e recuperação no executor têm testes próprios. Os registros ficam em `/var/tmp/luminor-p4-request.r0S7J9/run/http-results.txt` e `/var/tmp/luminor-p4-request.r0S7J9/run/audit.txt` na VM.

`TestDeploymentTransitions` exercitou a camada PostgreSQL utilizada pelo executor. Duas reservas simultâneas produziram um vencedor. O estado `applying` persistiu após fechar as conexões e impediu nova reserva. A conclusão em `failed` gravou a data e a segunda conclusão foi recusada. A auditoria registrou um evento `config.publish.applying` e um `config.publish.failed`. Ainda falta interromper o binário durante uma ativação e verificar a recuperação no host.

Para repetir, compile `go test -c -o "$bin/configuration-acceptance.test" ./internal/configuration` antes de executar `lab/verify-p4-identity.sh`, com `$bin` apontando para o diretório que contém Goose, API e agente. A execução de 29/11/2026 gravou `deployment-state.txt` e `audit.txt` em `/var/tmp/luminor-p4-state.6TX2Wn/run/` na VM.

O executor passou a persistir os bytes exatos da revisão compilada. O inicializador do OpenSIPS acrescenta o caminho dos módulos verificados antes do caminho dos módulos da distribuição. Em Debian 13, `go test ./...` e a compilação do executor passaram. Em namespace sem acesso à rede externa, `opensips-runtime.sh --prepare` aprovou a configuração e `cmp` confirmou que o restante do arquivo, após as duas linhas `mpath`, era idêntico ao artefato. O SHA-256 do artefato foi `462cad7af44343db3d2b13e0694db7fc62ef444eec77218af2f91e9df1f0a1ee`. O log está em `/var/tmp/luminor-p4-artifact.PZAFk8/validation.log` na VM.

Para exercitar a ativação na VM de laboratório, use `LUMINOR_LAB_APPLY=1` com o executor compilado no diretório de binários e as unidades de SIP e mídia previamente isoladas conforme o ensaio P3. Em 29/11/2026, a operação autorizada reiniciou o OpenSIPS e o executor só gravou `applied` após receber OPTIONS 200 com Call-ID correspondente no socket local. O teste conferiu os bytes da configuração publicada e a auditoria. Ao encerrar, o laboratório restaurou a configuração original e `cmp` confirmou a restauração. Os registros ficam em `/var/tmp/luminor-p4-apply.XPq1lC/run/` na VM.

Na repetição, o executor recusou reiniciar o serviço sem autorização explícita, gravou `failed` e preservou o arquivo ativo. Com autorização, publicou a segunda revisão e executou rollback para a primeira. Após cada transição, os bytes ativos corresponderam ao artefato esperado e o executor confirmou OPTIONS antes de gravar `applied`. A auditoria registrou duas publicações aplicadas, uma recusada e um rollback aplicado. O ensaio restaurou a configuração inicial da VM, verificada com `cmp`. Os registros estão em `/var/tmp/luminor-p4-rollback.tijAC4/run/`.

A revisão com listener privado ausente passou no parser, mas falhou no bind durante a ativação. Na primeira execução, o limite de partidas do systemd impediu reativar o arquivo restaurado. Corrigido o executor, a repetição confirmou a falha de bind e o limite no journal, a reativação da revisão anterior com OPTIONS, a igualdade dos bytes e o estado terminal `failed` auditado. `go test ./...` passou. O ensaio ainda precisa exercitar falha da própria restauração. Evidências em `/var/tmp/luminor-p4-compensation.IOu7Tc/` na VM.

Para forçar falha também na restauração, o ensaio removeu um alias do loopback do namespace isolado. O executor gravou `recovery_required` e outro pedido de publicação retornou 409. Com o alias de volta, a recuperação recusou a ausência do backup. Após repor o backup, o comando `recover` restaurou a revisão exata, confirmou a prontidão por OPTIONS e encerrou a operação em `failed`, com o evento `config.publish.restored_locally`. O arquivo original do laboratório foi restaurado e conferido com `cmp`. Os registros da execução ficam em `/var/tmp/luminor-p4-recovery.MM1Mdf/` na VM.

Em outro ensaio, a recuperação recusou o arquivo ativo divergente e preservou seus bytes. Também recusou a operação quando outro processo detinha o bloqueio do executor. Depois de um SIGKILL aplicado ao executor de teste após a troca do arquivo, a API ainda mostrou `applying` e recusou nova publicação com 409. O comando `recover` restaurou os bytes anteriores, confirmou a prontidão e encerrou a operação com auditoria. O ensaio confirmou a restauração da configuração inicial com `cmp`. Evidências em `/var/tmp/luminor-p4-interruption.TrCtGd/` na VM.

O ensaio integrado encerrou com uma chamada SIPp para 7000 pela revisão publicada e restaurada durante os testes. As duas pernas B2BUA completaram INVITE, ACK e BYE com Call-IDs distintos. A captura mostrou 200 pacotes PCMA em cada direção, zero duplicatas e zero amostras faltantes. O UAC recebeu 880 Hz e o UAS recebeu 440 Hz, ambos aprovados em 20 de 20 janelas por ponta. O ensaio confirmou a restauração da configuração original com `cmp`. Evidências em `/var/tmp/luminor-p4-call.uSrtZv/run/call/` na VM, com PCAP, hash, WAVs e relatórios.

O teste independente da sonda confirmou que UDP 15060 escuta somente em 127.0.0.1. OPTIONS inicial retornou 200. MESSAGE e OPTIONS com To-tag retornaram 403. Os três Call-IDs corresponderam às solicitações. A regressão integrada concluiu novamente uma chamada com áudio PCMA bidirecional e restaurou a configuração inicial. Ainda falta exercitar a compensação quando o OpenSIPS inicia, mas a sonda não recebe uma resposta válida. Evidências em `/var/tmp/luminor-p4-readiness.1Xwh7n/run/` na VM.

A regressão da sonda também verificou o caso de timeout com o OpenSIPS ativo. Uma tabela nftables temporária, confinada ao namespace isolado, descartou UDP para 127.0.0.1:15060. O teste confirmou que a nova instância abriu o listener e que o contador da regra registrou pacotes descartados. O executor repôs o artefato anterior, a regra foi removida e a restauração concluiu com OPTIONS válido e estado `failed` para a publicação. A chamada SIPp e a restauração da configuração inicial passaram. O modo `LUMINOR_LAB_APPLY=1` agora usa `nft` disponível no PATH. O ensaio reutilizou os binários extraídos na P3, sem instalar pacotes. Evidências em `/var/tmp/luminor-p4-probe-timeout.QqjBvW/run/` na VM.

A validação da CLI compilou `luminorctl` na VM Debian 13 e executou os comandos contra a API do laboratório. O operador listou revisões com cursor. O administrador validou uma revisão, solicitou publicação e rollback e consultou os estados retornados após execução real. Token inválido e falta de permissão retornaram código 1. ID inválido retornou código 2. A automação verificou que a CLI não imprimiu o token. Para repetir com `LUMINOR_LAB_APPLY=1`, inclua `luminorctl` no diretório de binários. A regressão integrada, incluindo SIPp e restauração da configuração original, passou. Evidências em `/var/tmp/luminor-p4-cli.BNrNDe/run/` na VM.

Durante a chamada SIPp, a API consultou o Node Agent e observou zero sessões antes da chamada, uma durante a chamada e zero após BYE. A primeira execução mostrou que o identificador de mídia da API é a chave usada pelo RTPengine. O teste foi ajustado para comparar essa chave com o campo `call-id` da oferta NG capturada. A repetição confirmou a correspondência, o áudio PCMA nas duas direções, acesso recusado fora do grupo do socket e 503 após encerrar o Node Agent. Evidências em `/var/tmp/luminor-p4-live-media.kIUg5e/run/` na VM.

A regressão de rejeição nativa montou uma cópia temporária do template com sintaxe inválida em namespace privado de montagem. O compilador criou o rascunho, e `opensips -C` rejeitou o artefato. A API retornou 422 e registrou `rejected` no histórico e na auditoria. O artefato ativo permaneceu idêntico byte a byte, e a regressão SIPp passou. Evidências em `/var/tmp/luminor-p4-parser.bf4rvR/run/` na VM.

### Simulação de roteamento da P5 pela API

Na VM Debian 13 isolada, `POST /api/v1/routing/simulate` resolveu o número 7000 do trunk `pbx` para `operator_a` e retornou `sip:7000@192.168.56.30:5060`. O teste conferiu o identificador da revisão e os SHA-256 do perfil e do artefato. O número 7999 retornou decisão sem rota. O viewer recebeu 403, revisão inexistente 404, artefato divergente 409 e Node Agent indisponível 503. A regressão da P4 passou no mesmo ensaio e o hash ativo permaneceu igual. Evidências em `/var/tmp/luminor-p5-simulate.sAoRey/run/http-results.txt` na VM.
