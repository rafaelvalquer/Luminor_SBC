# SIP Ladder

Para atualizar uma instalação com um papel PostgreSQL personalizado para o coletor, conceda `UPDATE (leg, attempt)` em `luminor.sip_trace_message` a esse papel antes de iniciar o coletor novo. A migração `00012` aplica essa concessão ao papel padrão `luminor_sip_trace_writer`, quando ele já existe. A migração `00021` concede `UPDATE (capture_gap)` ao mesmo papel. Em uma instalação atualizada com papel personalizado, conceda também `UPDATE (capture_gap)` em `luminor.sip_trace`. Instalações novas recebem as concessões ao provisionar o serviço.

O console lista as chamadas capturadas e exibe direção, perna, tentativa, método, CSeq, resposta e horário. A identidade do trace permite consultar o desfecho registrado no CDR. A tela usa as mensagens observadas pelo OpenSIPS e apresenta desfechos CDR em separado. O `100 Trying` automático do TM pode sair antes de o tracer B2B iniciar. A captura UDP pode ter lacunas. O estado parcial indica que o coletor identificou uma limitação, como uma perna indeterminada ou o limite de mensagens por chamada.

## Instalação e ativação

1. Aplique as migrações pelo fluxo Goose da instalação, incluindo a 00015 de metadados de diagnóstico e a 00021 de indicação de captura parcial. Aplique a 00021 antes de ativar o coletor atualizado. Provisione a credencial PostgreSQL do coletor com os privilégios de escrita especificados na migração. Conceda os privilégios de leitura listados ali à credencial usada pela Management API. A permissão de aplicação `siptrace:read` é concedida aos papéis `admin` e `operator`.
2. Instale o pacote `luminor-sbc-sip-trace` e coloque a credencial PostgreSQL baseada em socket Unix no arquivo `/etc/luminor/sbc/sip-trace-postgres-dsn`. Em `/etc/luminor/sbc/sip-trace.env`, defina `LUMINOR_SIP_TRACE_NODE` com a mesma identidade de `--cdr-node` e `LUMINOR_SIP_TRACE_LISTENERS` com os bind SIP que o coletor deve reconhecer, separados por vírgula. Use `[endereço]:porta` para IPv6.
3. Isole o OpenSIPS e o coletor juntos em um namespace de rede autorizado, sem processos locais não confiáveis. O coletor recebe UDP de `127.0.0.1:9061` em `127.0.0.1:9060`. O transporte local HEP carrega a mensagem em memória até a extração. Mantenha essas portas privadas e o módulo `sipcapture` fora desse perfil.
4. Inicie o coletor nesse namespace. Gere o artefato OpenSIPS com os mesmos parâmetros de CDR da implantação e acrescente `--sip-ladder-trunk` uma vez para cada tronco de entrada autorizado. Confira com `opensips -C` e publique a configuração pelo fluxo da instalação. Faça uma chamada de controle e abra **SIP Ladder** como operador ou administrador.

O coletor retém os metadados por 24 horas por padrão. Um override de systemd pode ajustar `--retention` de um minuto a sete dias. A captura expirada retorna `410` por mais 24 horas após a remoção. A fila é limitada, os descartes aparecem como contadores agregados no journal e a sinalização continua se o coletor ou o PostgreSQL parar. Após uma gravação sem confirmação, o coletor guarda a identidade do trace em memória por até cinco minutos. Após o retorno do banco, sinaliza como parcial o trace existente. A marca sobrevive à reconciliação de ACK. `gap_markers_dropped` conta marcadores descartados por limite, prazo ou encerramento e `gap_marker_errors` conta consultas de marcação que falharam. [Decisão e limites](../architecture/sip-ladder-capture-gap.md). Para desativar, gere o perfil sem `--sip-ladder-trunk`, publique a revisão e pare o coletor.

## Perfis do coletor

Configure o perfil em `/etc/luminor/sbc/sip-trace.env` e reinicie `luminor-sbc-sip-trace.service`. Os parâmetros equivalentes para execução manual são `--observability-level` e `--diagnostic-until`.

| Perfil | Comportamento |
| --- | --- |
| `essential` | Descarta datagramas da origem HEP autorizada antes de decodificar ou enfileirar. O journal do coletor registra `profile_skipped`. A retenção continua operando sobre o histórico. |
| `standard` | Mantém os metadados SIP existentes. É o padrão compatível do coletor quando a variável é omitida. |
| `diagnostic` | Acrescenta o transporte original (UDP ou TCP) e o tamanho, em bytes, da mensagem SIP observada. A API e o console exibem esses campos com a permissão existente `siptrace:read`. |

Use `LUMINOR_SIP_TRACE_LEVEL=diagnostic` e `LUMINOR_SIP_TRACE_DIAGNOSTIC_UNTIL` com um instante UTC RFC 3339 terminado em `Z`, até 24 horas à frente. O escopo é o nó configurado e a emissão continua restrita aos troncos autorizados na configuração do OpenSIPS. O coletor volta automaticamente ao Standard no prazo e mantém os metadados gravados sujeitos à retenção normal. Confirme o relógio UTC antes de ativar ou reiniciar. Ao concluir o diagnóstico, volte para `standard`, remova a variável de prazo e reinicie o coletor.

O modo Essential atua no recebimento. Para eliminar também o tráfego HEP no OpenSIPS, retire `--sip-ladder-trunk` na próxima revisão. CDR, RTP e a renderização de revisões mantêm seus fluxos atuais.

### Atualização para a migração 00015

Pare o coletor durante a janela de atualização e aplique a migração antes de iniciar a API nova. A validação do `CHECK` pode bloquear a tabela enquanto percorre o histórico. A pausa pode causar lacunas no Ladder durante a janela. Se houver credenciais personalizadas com privilégios por coluna, conceda `SELECT (diagnostic_transport, diagnostic_sip_bytes)` ao leitor e `INSERT (diagnostic_transport, diagnostic_sip_bytes)` ao escritor em `luminor.sip_trace_message`. A atualização mantém registros antigos com ambos os campos nulos.

Para reverter os binários, mantenha a migração aplicada. Um downgrade de schema remove os dois campos e deve ser feito depois de recuar a API e parar o coletor Diagnostic. Preserve um backup se precisar consultar os metadados removidos.

## Política nas revisões de configuração

O objeto opcional `observability` aceita `{"level":"essential"}` ou `{"level":"standard","sip_ladder_trunks":["pbx"]}`. Essential mantém o CDR comercial e seu journal, sem emissão de HEP. Standard acrescenta fatos de tentativas no Routing Trace e emite HEP somente para a lista de troncos de entrada autorizados. A lista pode ser omitida. Diagnostic permanece uma janela operacional do coletor Standard.

O compilador herda o contrato de infraestrutura do Node Agent. Em uma instalação que já provisionou os consumidores e permissões de telemetria, configure as variáveis abaixo em `/etc/luminor/sbc/agent.env`, controlado por root. Reinicie o Node Agent para ler a configuração. As revisões sem o campo mantêm seu artefato anterior.

| Variável | Valor |
| --- | --- |
| `LUMINOR_OBSERVABILITY_NODE` | Identidade de nó usada também pelo spool e pelo coletor |
| `LUMINOR_OBSERVABILITY_GENERATION` | Seed estável de 32 dígitos hexadecimais minúsculos, gerada uma vez por nó |
| `LUMINOR_OBSERVABILITY_CDR_SOCKET` | Socket Unix absoluto provisionado para os eventos CDR |
| `LUMINOR_OBSERVABILITY_CDR_JOURNAL` | Journal absoluto consumido por `LUMINOR_CDR_EVI_JOURNAL` |
| `LUMINOR_OBSERVABILITY_ROUTING_JOURNAL` | Journal absoluto distinto para Standard, consumido por `LUMINOR_CDR_ROUTING_JOURNAL` |

A OpenSIPS usa a seed, o relógio e o PID para derivar a geração efetiva de cada arranque. Preserve a identidade, a seed e os caminhos no backup de uma instalação que precisa revalidar revisões existentes. Alterar um desses parâmetros exige uma nova revisão para o artefato novo. Um rollback para uma revisão sem instrumentação pode interromper a coleta posterior.

O contrato pressupõe os diretórios de escrita e replay do spool, a unidade do coletor para troncos com Ladder e a privacidade do namespace. O parser valida a configuração SIP. As verificações de publicação ainda precisam comprovar a prontidão desses consumidores. [Prova do compilador e limites](../development/call-health-intelligence.md#política-de-observabilidade-nas-revisões)

### Provisionamento com o instalador Debian

Para uma instalação limpa com `observability` no JSON, passe `--observability-storage /caminho/absoluto` ao instalador unificado. Monte previamente um filesystem persistente com limite próprio, separado dos dispositivos de `/` e `/var/lib`. Use um ponto de montagem canônico, de root, sem escrita de grupo ou outros, e com permissão de travessia para os serviços. Preserve o ponto de montagem ao reiniciar a máquina. Para uma montagem no fstab, use `nofail` e um prazo limitado de espera do dispositivo para o boot prosseguir se o volume faltar. O instalador recusa a combinação com `--sip-ladder-trunk`. A lista de troncos fica no próprio perfil.

No modo opt-in o instalador gera a seed uma vez, usa a mesma seed na compilação inicial e grava o contrato em `/etc/luminor/sbc/observability-compiler.env`. O drop-in do Node Agent carrega esse arquivo depois de `agent.env`. O spool mantém estados separados para CDR e Routing Trace, com journals sob `cdr/events.log` e `routing/events.log`. O coletor escuta no loopback com os mesmos nó e listeners SIP. A prontidão inicial exige os endpoints Unix de replay e o socket privado do coletor.

O instalador prepara o volume sem truncar journals existentes. Na ativação com o volume indisponível, a sinalização valida e carrega um runtime temporário com as assinaturas dos journals indisponíveis desativadas. As chamadas, a emissão HEP autorizada e a sinalização permanecem possíveis. A coleta durável retorna depois de remontar o volume e reiniciar consumidor e sinalização. Preserve a cópia do contrato, os journals e os cursores do spool para recuperação. Os limites da fila protegem o spool e o volume separado protege o filesystem do sistema. O uso contínuo requer alarmes de ocupação e rotação coordenada com verificação do cursor, além da validação de capacidade da release. [Evidências do provisionamento](../development/call-health-intelligence.md#provisionamento-persistente-dos-journals)

### Recepção EVI em lote no serviço

Em um nó com journal CDR persistente já provisionado, o operador pode definir `LUMINOR_CDR_EVI_BATCH=true` em `/etc/luminor/sbc/cdr-spool.env`. O spool usa recepção individual quando a chave está ausente ou contém `false`. A opção requer o socket EVI e o journal recuperável com diretório, UID e GID do produtor validados. A flag CLI explícita `--evi-batch=true|false` prevalece. Uma chave com valor inválido ou vazio interrompe o arranque antes da leitura da credencial.

Em janela de manutenção, drene o nó e confirme a fila do spool antes de editar o arquivo como root. Reinicie `luminor-sbc-cdr-spool.service` e confirme a unidade ativa, o socket de métricas e o replay saudável. No arranque em lote, o journal do systemd registra `CDR EVI reception batches enabled` com `max_datagrams=8`. Confirme a projeção após uma chamada de controle. Para voltar à recepção individual, altere a chave para `false` e repita o reinício e as verificações. A alteração usa o mesmo diretório de estado, o mesmo journal e os mesmos cursores.

## Manutenção coordenada dos journals

O comando abaixo se aplica ao perfil durável provisionado pelo instalador Debian com o lock de gravador habilitado. Execute como root em janela de manutenção do nó. Planeje uma montagem separada para os arquivos selados, com controle de acesso e retenção próprios. No modo durável, o MainPID da unidade é o supervisor flock. Para inspecionar os módulos carregados, use o processo filho OpenSIPS do cgroup.

1. Retire o nó de serviço e drene as chamadas. Pare `luminor-sbc-signaling.service` e deixe `luminor-sbc-cdr-spool.service` recuperar o restante. Confirme replay saudável e filas sem pendências pelas métricas do CDR e do Routing Trace.
2. Pare `luminor-sbc-cdr-spool.service`. Execute `/usr/lib/luminor/sbc/journal-maintenance rotate cdr` ou `/usr/lib/luminor/sbc/journal-maintenance rotate routing`. Guarde o campo `id` do JSON. Se a rotação for interrompida, repita o mesmo comando na janela com as duas unidades paradas.
3. Inicie o spool e depois a sinalização. Gere uma observação no fluxo rotacionado. Confirme que o dispositivo e o inode do cursor `.evi-journal-cursor` apontam para o `events.log` ativo. O CDR usa `/var/lib/luminor-cdr-spool` e o Routing Trace usa `/var/lib/luminor-cdr-routing`. Confirme novamente que o replay está saudável e a fila drenou.
4. Em outra janela com o nó drenado e unidades paradas, execute `/usr/lib/luminor/sbc/journal-maintenance archive cdr ID --archive-root /caminho/da/montagem` ou troque `cdr` por `routing`. Substitua `ID` pelo identificador da rotação. Confira o recibo JSON e o SHA-256 do arquivo `.cdr` ou `.r1`. O comando aceita repetição com o mesmo identificador e destino.
5. Inicie o spool e a sinalização e confira as métricas e uma chamada de controle. Preserve o recibo junto ao arquivo. [Expiração agendada do CDR](#expiração-agendada-do-arquivo-cdr).

### Expiração agendada do arquivo de Routing Trace

O pacote de configuração inclui um timer opt-in para os arquivos .r1 do Routing Trace. A rotina verifica recibo, tamanho e hash e protege o identificador da rotação ativa. Ela confere dispositivo e inode dos diretórios e mantém os descritores abertos até concluir a varredura. O prazo começa no arquivamento registrado no recibo. A operação preserva arquivos CDR e recibos de arquivo sem data. Se a política omitir receipt_max_age_seconds, os recibos de expiração também permanecem. OpenSIPS e spool podem continuar ativos durante a varredura.

Configure /etc/luminor/sbc/routing-archive-retention.json como root:root, modo 0600. Declare a montagem de arquivo já usada pelo comando archive routing e um prazo positivo em segundos. A montagem precisa ser canônica, exclusiva dos arquivos, distinta do volume do journal, da raiz e de /var/lib. O subdiretório routing deve existir no mesmo volume com modo 0700 e proprietário root.

~~~json
{"archive_root":"/srv/luminor-archives","max_age_seconds":604800}
~~~

Neste exemplo, o prazo é de sete dias. Use um prazo aprovado para o nó. Se os volumes forem gerenciados pelo systemd, declare RequiresMountsFor com os caminhos do journal e dos arquivos em um drop-in do serviço. O comando CLI `/usr/lib/luminor/sbc/journal-maintenance expire-routing` executa a mesma varredura de forma explícita. Habilite o agendamento com `systemctl enable --now luminor-sbc-routing-archive-retention.timer` após configurar a política. O timer verifica a cada hora, com atraso aleatório de até cinco minutos, e volta ao próximo horário após reboot. Veja o JSON de cada rodada no journal de `luminor-sbc-routing-archive-retention.service`.

Uma disputa com deploy, rotação ou arquivamento encerra a rodada com erro antes de expirar arquivos. A rodada seguinte volta a tentar. Uma montagem inválida, um recibo inconsistente ou um arquivo corrompido também requer diagnóstico pelo journal. Para suspender a agenda, use `systemctl disable --now luminor-sbc-routing-archive-retention.timer`. A capacidade da varredura sob carga permanece em aberto.

Em 15/12/2026, o pacote 0.1.1~p7routingexpiry3 executou no Debian 13 offline em QEMU com systemd PID 1. O timer permaneceu desabilitado na instalação. Um drop-in exclusivo do guest antecipou o disparo para o ensaio. O journal usou /dev/vdc e o arquivo usou /dev/vdd, ambos ext4. O disparo expirou um arquivo sintético vencido e retomou a exclusão de um arquivo com recibo de expiração já gravado. A repetição retornou uma lista vazia. Os hashes conferiram para arquivo vigente, UUID ativo, arquivo legado e CDR. Os cinco controles cobriram política ausente, montagem inválida, arquivo no mesmo dispositivo do journal e disputa pelos locks do deploy e da rotação.

OpenSIPS, RTPengine, spool e PostgreSQL mantiveram os PIDs, InvocationID, perfis e snapshots de rede. A prova desta rodada mediu a convivência do timer com as unidades ativas. As chamadas e a coleta contínua foram verificadas na prova anterior da rotina de expiração. Em Docker, nove testes do componente cobriram também a substituição da pasta no mesmo dispositivo e durante a varredura. Passaram as 93 regressões Python e a revisão independente.

Evidências em .worktrees/p7-routing-archive-retention-vm-identity/evidence/result/. SHA-256 do pacote e8fe6630779085233b870f53c90abaf2444634e3f8cc4791c913021b3e9361dc, do status 354fade332d221cbeebf7f0e04381d47e4b0fe35578bd4f0ab951dba18270ce8 e do log do disparo 394ec80945e48bf65c8254cf125b6211e94239b41a7c65e01064bab0fbff8c77. Os controles da CLI estão em .worktrees/p7-routing-expiry-package/cli.u1PBv9KT/. A retenção dos recibos e o desempenho da agenda sob carga permanecem em aberto.

### Prazo dos recibos de expiração do Routing Trace

Acrescente `receipt_max_age_seconds` à política JSON para limitar o prazo de guarda dos recibos de expiração. Defina um inteiro positivo em segundos. O relógio desse prazo começa depois que o arquivo .r1 é removido e o diretório é sincronizado. Para recibos de expiração antigos cujo arquivo já está ausente, o prazo começa na primeira confirmação feita com a opção habilitada. O carimbo existente é preservado. Os recibos com arquivo ainda presente e carimbo de conclusão são inconsistentes e fazem a rodada falhar para diagnóstico.

O JSON das rodadas com a opção habilitada informa `expired` e `purged_receipts`. Uma tentativa de arquivar de novo o UUID, após o descarte do recibo, retorna erro de arquivo ausente e conserva o journal em uso. Guarde a evidência de auditoria pelo prazo exigido antes de habilitar essa opção. A retenção usa o mesmo lock da rotação e preserva os recibos de CDR e do UUID ativo.

Em 15/12/2026, o pacote 0.1.1~p7receipts1 passou em Debian 13 offline sob QEMU, com systemd PID 1 e dois volumes ext4. O controle sem a opção preservou os recibos e retornou a resposta legada. O timer opt-in descartou um recibo concluído vencido e expirou dois payloads sintéticos, incluindo um cuja remoção havia sido interrompida. Os dois recibos e o legado cujo payload já estava ausente receberam carimbos na janela da execução. A repetição não encontrou novas expirações nem descartes de recibos. Os hashes conferiram para os arquivos vigentes, o UUID da rotação ativa, CDRs, perfis e journals. Os mesmos processos de OpenSIPS, RTPengine, spool e PostgreSQL permaneceram ativos e a rede conferiu.

Os controles recusaram quatro políticas inválidas e um recibo com carimbo e payload ainda presente. As regressões cobriram o prazo inclusivo, a retomada após queda antes da atualização atômica do recibo, o descarte interrompido e a tentativa tardia de arquivar. A revisão independente conferiu os locks, a ordem de sincronização e o comportamento legado. Passaram 11 testes do componente e 95 regressões Python do laboratório.

Evidências em .worktrees/p7-routing-expiration-receipts-vm/evidence/result/. SHA-256 do pacote 75f52767cb23d320b680fe19507e47609cd83965568535c74f4e520d9907b0a4, do status 2eb0373e782100f844970e3d6c067ad41c180e8914ffc8488806b9bbb3be4637 e do journal do disparo 4e1eea6e05c9123ce06a2b59c4534c491ef48087c9f7a9ea7b52752b91b0a61e.

### Expiração agendada do arquivo CDR

O timer CDR vem desabilitado e tem política própria em /etc/luminor/sbc/cdr-archive-retention.json. Use o mesmo esquema da política de Routing Trace, com archive_root apontando para a montagem de arquivo e max_age_seconds definindo o prazo de guarda do payload. O campo receipt_max_age_seconds é opcional. A montagem deve ser distinta do journal ativo e conter o subdiretório cdr já criado pelo arquivador.

O prazo se aplica aos arquivos .cdr normais após o arquivamento. Se houver uma autorização canônica de recuperação, o comando informa cdr-recovery-active e pula a rodada completa. Após concluir o arquivamento da recuperação, o marcador UUID.recovery.json continua protegendo a cópia e os recibos daquele UUID. A varredura conserva essa evidência também quando o marcador está ilegível. Use o procedimento de recuperação para interpretar esses arquivos.

O comando `/usr/lib/luminor/sbc/journal-maintenance expire-cdr` executa a varredura explicitamente. Para agendar, use `systemctl enable --now luminor-sbc-cdr-archive-retention.timer` depois de configurar a política e as montagens. O timer é horário, com atraso aleatório de até cinco minutos. A política e o timer de Routing Trace seguem com seu próprio ciclo.

Em 15/12/2026, o pacote 0.1.1~p7cdrretention1 passou em Debian 13 sob QEMU sem NIC, com systemd PID 1 e discos ext4 separados. O timer veio desabilitado. O disparo da fixture expirou dois payloads CDR e descartou um recibo de expiração. Na repetição, ambas as listas ficaram vazias. Os hashes conferiram para CDR vigente, CDR de recuperação com payload, recibo de recuperação concluída e arquivos do Routing Trace. OpenSIPS, RTPengine, spool e PostgreSQL conservaram seus PIDs e os snapshots dos perfis e da rede conferiram.

Os cinco controles cobriram política ausente, prazo inválido, montagem inadequada, dispositivo compartilhado e autorização ativa. A autorização ativa suspendeu a rodada com e sem o prazo de recibos. Em Docker, os 12 testes de componente incluíram a preservação de marcadores de recuperação danificados e a separação de CDR e Routing Trace. Passaram as 96 regressões Python e a revisão independente dos locks e da seleção por UUID.

Provas em .worktrees/p7-cdr-archive-retention-vm/evidence/result/. SHA-256 do pacote 2bdd503eb0f4683da5334e94f79848f6a4c7473a147b41651ef52212b472c484, do status 2ebb5c9ba9a08266ae853fe5faad8678b34beb891e3a3983b2581629f5e8a1c5 e do journal do disparo 4c32567d58ae3882fcd19365d5a9e210056bee39d66f99c9d6419d8c89a14583.

### Recuperação controlada de CDR

Atualize juntos o pacote de configuração e o binário do spool. Use este fluxo quando o journal CDR legado tiver uma única lacuna e houver evidência independente do primeiro byte do próximo registro íntegro. Por exemplo, use o tamanho registrado após a falha e antes de o gravador voltar a anexar dados. O offset do erro no log identifica o início da lacuna. A posição de retomada vem da evidência externa.

1. Retire o nó de serviço, drene as chamadas e pare o OpenSIPS. Deixe o spool entregar a fila pendente e depois pare-o. Preserve o segmento e calcule o SHA-256 do arquivo original parado.
2. Execute `/usr/lib/luminor/sbc/journal-maintenance recover-cdr --segment-sha256 SHA256 --resume-offset POSICAO`. Use a posição em bytes, com base zero. O preflight recusa o segmento com sufixo inválido. O comando sela a fonte e publica a autorização. Se for interrompido, repita com a mesma evidência antes de retomar os serviços.
3. Inicie o spool e confirme a entrega dos CDRs posteriores e o cursor no sucessor. Retome a sinalização. Faça uma chamada de controle.
4. Em janela coordenada, arquive como na rotação normal usando o identificador retornado. Preserve o `.cdr`, seu recibo de arquivo e o recibo `.recovery.json` com as posições e hashes. O arquivo contém também o fragmento, com o mesmo SHA-256 da fonte original.

Em caso de múltiplas lacunas, fragmento só no fim do segmento ou posição desconhecida, preserve o journal para análise. A recuperação de eventos truncados depende de uma segunda cópia íntegra.

### Leitura de CDR v2

Atualize o spool antes de habilitar qualquer gravador v2. O leitor aceita CDR legado e v2, preserva a trilha de lacunas no cursor e registra a recuperação após confirmar a entrega ao spool. Mantenha esse leitor ao voltar o gravador para legado enquanto houver um segmento v2 ou misto que possa precisar de replay. O procedimento de ativação está na seção seguinte. [Formato e provas](../../DEVELOPMENT_PLAN.md#leitor-versionado-de-cdr)

### Emissão CDR v2

Atualize primeiro o spool e depois o pacote de configuração e o executor de revisões. Para habilitar em um perfil Essential ou Standard provisionado em armazenamento durável, adicione `"cdr_journal_format": "v2"` ao objeto `observability`. Preserve o valor `v1` ou omita a chave para continuar com os mesmos artefatos legados. Compile, valide e publique pela fila normal de revisões.

A publicação exige a confirmação do spool ativo no journal CDR da revisão. No boot, se o spool estiver indisponível ou o arquivo não admitir uma escrita segura, o OpenSIPS mantém SIP e a emissão EVI em datagrama. Depois de corrigir o impedimento, confirme o replay e reinicie a sinalização ou republique a revisão na janela prevista.

Para voltar o gravador a v1, preserve o leitor v2 até drenar os segmentos que o contêm. Se houver uma cauda sem LF, aguarde o replay ou rotacione um segmento já confirmado. O rollback pode restabelecer a sinalização com o journal em disco desabilitado enquanto essa fronteira estiver pendente. [Provas do deploy e rollback](../../DEVELOPMENT_PLAN.md#emissão-cdr-v2-com-ativação-guardada)

## Evidência da primeira entrega

Em OpenSIPS 3.6.10, a comparação independente no loopback registrou 14 mensagens SIP e 13 eventos HEP no failover `503 → 200`, 22 e 20 nas duas chamadas com BYE `481` e 19 e 17 no re-INVITE retransmitido e rejeitado com `488`. As diferenças se limitaram ao `100 Trying` automático das transações ingressantes. RTP, RTCP e a limpeza NG passaram nos cenários aplicáveis. Com o coletor ausente, o failover e o BYE terminaram e o CDR preservou sete marcos.

No laboratório integrado, o coletor Go e o spool CDR persistiram 30 mensagens atribuídas a uma perna e 12 marcos de duas chamadas reais. O Chrome consultou a API com PostgreSQL 17 e mostrou o `503` da primeira tentativa, o `200` da segunda e o `488` do re-INVITE. As regressões de privacidade e RBAC cobriram dados sensíveis sintéticos, `401`, `403`, paginação e expiração. A revisão independente verificou o isolamento, as consultas e a concorrência na retenção.

Em três pares de failover no mesmo laboratório, todos os fluxos tiveram 14 mensagens SIP e sete marcos CDR. A mediana observada entre INVITE e `200 OK` foi 3,70 ms com o Ladder desabilitado e 4,02 ms com ele habilitado. A amostra é funcional em loopback. A capacidade sustentada e a homologação integral da versão permanecem na matriz da release.
