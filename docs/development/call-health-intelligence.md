# Call Intelligence e Health Intelligence

## Estado verificado

O inventário parte do checkpoint `ae2c6eb` e dos contratos integrados no plano mestre da P7. Os dois módulos ampliam diagnóstico e observação. As engines continuam executando sinalização e mídia localmente.

| Fonte | Recurso existente | Lacuna para os módulos |
| --- | --- | --- |
| CDR e spool | Sessão comercial, marcos, resposta SIP final da sessão, tentativas de egresso, idempotência e recuperação local em `00008_cdr_spool.sql` | Busca de chamadas independente da captura SIP, detalhe de todas as tentativas e política de retenção integrada |
| OpenSIPS e SIP Ladder | Chave de chamada propagada para CDR e coletor HEP, metadados SIP e leitura autorizada em `00009_sip_trace.sql` e `siptrace:read` | Ligação a partir do CDR sem exigir Ladder, vínculo a diálogo e transação, filtro de tentativa, detalhes SIP/SDP sob policy de redação |
| Roteamento | Compilador, simulador, decisão no OpenSIPS e retry observados nos ensaios P5 e CDR | Publicar os estágios e decisões observados na chamada. Simulador continua servindo à simulação de perfis |
| RTPengine | Adaptador NG, ping, sessões e estatísticas agregadas; perfis e diagnóstico de mídia | Correlação de sessões NG por perna e tentativa, mídia final persistida e procedência RTP/RTCP por direção |
| AME/CAC | Decisões, reservas e liberações das dimensões existentes; ensaios funcionais de recuperação | Eventos só de leitura sobre pedido, recusa e liberação, correlacionados com a chave da chamada |
| Transcoding RC.2 | Instâncias standard e optimized, diagnóstico de partida por configuração, identidade systemd e ping NG, afinidade verificada e provas de G.711 ↔ G.729 | Identificar a instância efetiva por tentativa e validar a disponibilidade de métricas de worker, latência e deadlines na versão instalada. Algoritmos e contrato NG permanecem no escopo já existente |
| Node Agent e Prometheus | Socket privado, leitura systemd, ping NG, inventário Linux, estatísticas OpenSIPS e métricas de coleta e CDR | Execução independente de requisições, checkpoint persistente, histórico de estados, reinicializações, incidentes e ligação temporal às chamadas |
| Console e Management API | React/TypeScript, permissões, clientes Unix e telas de SIP Ladder, engines e observabilidade | Busca e detalhe Call Intelligence e histórico Health Intelligence, mantendo o mesmo sistema de autenticação e componentes |

## Contrato de correlação e tempo

A chave externa inicial contém os três campos `node`, `boot` e `logical_call` já presentes no CDR. O campo `boot` representa a geração do OpenSIPS nesse contrato. Health usa identidade de boot Linux e identidade de invocação systemd em campos próprios. Capture a identidade no produtor e vincule HEP e CDR pela chave completa. Uma tentativa de egresso tem índice na sessão, distinto da perna, do diálogo SIP (Call-ID e tags, quando disponíveis), da transação e da sessão NG. Retransmissões compartilham a tentativa existente e permanecem observáveis no Ladder.

Persista UTC e converta o horário na apresentação. Calcule durações apenas entre marcos compatíveis. PDD exige o INVITE inicial no ingresso e a primeira resposta 180/183 observada nessa transação. Sem esses marcos, o valor fica indisponível. Causas Q.850, lado de encerramento, sessão de mídia e medidas estimadas exigem fonte explícita. Separe a origem do dado entre observação local, relato RTCP, estimativa com metodologia e ausência de medição. A correlação de incidentes por node, componente e intervalo é temporal até existir evidência causal direta.

## Sequência de integração

1. **Fundação Call Intelligence.** Projeção de leitura por chave completa sobre as tabelas existentes, com overview, marcos da sessão e tentativas. Integrar à captura existente quando houver vínculo exato e permitir leitura sem captura. Evoluir pesquisa temporal com índice e paginação por chave, depois adicionar filtros somente quando a fonte existir. Preservar RBAC e limites de resposta.
2. **Eventos nativos e diagnóstico.** Incorporar os fatos observados pelo roteamento e pelo B2BUA, preservando a chave nas renegociações. Usar pipeline assíncrono e limitado. Correlacionar RTPengine, RTP/RTCP, reservas e RC.2 com evidências por perna e direção. Regras explicáveis citam fatos observados e devolvem evidência insuficiente quando necessário.
3. **Fundação Health Intelligence.** Estender Node Agent com coleta periódica de systemd, NG, MI habilitada, RC.2 e Linux. Probes com timeout, sem sobreposição e limitados em concorrência. Persistir checkpoint e transições fora do atendimento HTTP. Expor processo e função separadamente. Usar identidade de invocação/boot para detectar reinícios entre scrapes. Registrar lacunas de observação.
4. **Histórico, incidentes e APIs.** Consolidar estados Healthy, Degraded, Unavailable e Unknown. Configurar janelas, falhas/sucessos, histerese e validade sem esconder reinicializações. Agrupar incidentes com evidências, duração observada e estado aberto/resolvido. Correlacionar intervalos a chamadas. Versionar migrações e contratos de histórico e retenção.
5. **Console e políticas.** Evoluir o Ladder e inserir Call Intelligence e Health Intelligence no console existente. Busca, abas, timeline, indicadores acessíveis por texto, integração com CDR e navegação por incidente. Redação antes da persistência de mensagens ou SDP. Essential, Standard e Diagnostic com prazo de expiração, limites, saturação e séries agregadas de descartes. Sem armazenar áudio ou dados por pacote/frame.
6. **Consolidação.** Ensaios funcionais isolados e carga em bancada dedicada. Registrar cada gate no status e na matriz, publicar apenas fatias verificadas e documentar versão, configuração, migrações, retenção e rollback.

Em cada integração, reutilizar armazenamento existente quando o mesmo dado já tiver proveniência e política de retenção adequadas. Duplicação em projeção só é indicada quando necessária para consulta mensurável e após documentar o contrato. Histórico Health não depende de o operador abrir o console. Transições mecânicas e armazenamento não executam no caminho de SIP/RTP.

## Aceitação por evidência

Os grupos abaixo preservam o escopo da especificação de Call Intelligence e Health Intelligence de 14/12/2026. Os testes já realizados nos componentes são baselines para as provas integradas, com resultados ausentes mantidos como pendentes.

| Grupo | Cobertura exigida |
| --- | --- |
| Call · ciclo SIP e roteamento | Atendida, rejeição, CANCEL, sem atendimento, 503 com fallback, múltiplas tentativas, retransmissão sem tentativa extra e encerramento por pernas diferentes |
| Call · mídia e recursos | Bridge, pass-through, G.711/G.729 padrão e optimized, falha de transcoding/NG, recusa/liberação de quota, renegociação, hold/resume quando suportados, ausência de mídia, áudio unidirecional, perda e RTCP ausente |
| Call · persistência e UX | Duplicatas, chegada fora de ordem, armazenamento indisponível, busca autorizada, ausência de captura, detalhes correlacionados, exportação/retensão e redaction |
| Health · processo e função | Todos saudáveis, OpenSIPS parado, MI indisponível com processo ativo, reinício entre consultas, RTPengine parado e NG mudo com daemon ativo, reinício do RTPengine |
| Health · recursos e história | Engine indisponível, worker inativo, quota saturada, latência de transcoding, CPU, memória, disco, interface de rede, métrica ausente/expirada, reinício de agente/SO, recuperação e flapping |
| Health · incidência e UX | Linha temporal persistente, distinção de Unknown nos períodos, incidência por node/componente, correlação sem presumir causalidade, permissões e interface |
| Performance | Mesmo gerador e ambiente, Bridge, pass-through, transcoding padrão e optimized. Comparar baseline, Essential, Standard e Diagnostic em CPS, sessões, CPU/memória, latências SIP e transcoding, deadlines, perda/throughput RTP, disco e custo do agente. Metas de redução de capacidade abaixo de 2% e 5% para Essential e Standard, com Diagnostic mensurado e limitado |

A primeira entrega de código usa as tabelas de CDR para consulta exata por chave e prova funções em condições reais antes de ampliar filtros ou instrumentar as engines. O programa completo permanece aberto até validação integrada dos dois módulos.

## Exportação CSV da página de busca

No Call Intelligence, pesquise um período e, nos resultados, selecione **Exportar página CSV**. O download `luminor-chamadas-pagina.csv` contém a página corrente na ordem exibida. A ação usa exclusivamente os dados já recebidos por `GET /api/v1/call-intelligence/calls` com a permissão existente `siptrace:read`. Carregamento, resultado vazio e recusa de acesso não disponibilizam o botão. A ação não pagina automaticamente nem solicita detalhes SIP, mídia ou payloads.

O arquivo UTF-8 usa vírgulas como separadores, CRLF entre registros e aspas duplicadas dentro de campos textuais. As colunas são `node`, `boot`, `logical_call`, `search_started_utc`, `state`, `started_utc`, `progressed_utc`, `answered_utc`, `ended_utc`, `observation_lost_utc`, `setup_us`, `total_us`, `billable_us`, `pdd_us`, `answer_sip_code` e `final_sip_code`. Os horários são UTC com seis casas decimais, as durações preservam a unidade em microssegundos e as células ausentes saem vazias. Um zero observado permanece zero. O prefixo de apóstrofo protege campos textuais com início interpretável como fórmula de planilha. Caso o navegador não represente um inteiro com precisão segura, o console informa o erro e não gera o arquivo. Alterar para uma página ou busca válida permite exportar novamente.

Em 20/12/2026, `npm run build` passou no worktree `codex/p7-call-export-page`. O SHA-256 do artefato JavaScript `index-B2WrOkw6.js` é `4eb3c45e50329a1beb74955c769513dc449f8e4d6f76f503978a79b534ec36eb`. Com Chrome local, `npm test -- tests/console.spec.ts --reporter=line` aprovou os 20 casos em 21,9 s. Os dois novos casos verificaram conteúdo byte a byte, escape, horários, null e zero, paginação, ausência de requisições adicionais para download, recusa de acesso, ausência de botão em carregamento/resultado vazio, recusa de timestamp e duração imprecisos antes de criar ObjectURL e retomada do download com filtro seguro. A revisão independente encontrou a perda potencial de precisão e aprovou a correção após a repetição dos testes. Os resultados usam a API simulada. O backend e as permissões não tiveram alterações. A exportação observada do período e de trace retido foi validada em incrementos posteriores. Os fatos comerciais ainda não persistidos e o conteúdo SIP/SDP permanecem no backlog da P7.

QG1, QG2, QG6, QG8, QG9 e QG10 têm evidência para o recorte de UI. O download funciona no navegador sobre uma página limitada e não solicita trabalho adicional às engines ou ao banco. A homologação de capacidade do plano mestre permanece aberta.

### Prova integrada da exportação CSV

A fixture `luminor-timeline-20261220143301` reutilizou o runner de failover `lab/verify-call-timeline-live.sh`, com os pacotes lab18.1 já verificados e os binários Go compilados da revisão `e835ae2` com `GOPROXY=off` e Go 1.26.12. O Debian 13 foi limitado a duas CPUs e 1 GiB, sem rede externa. Uma chamada de laboratório gerou sete CDRs, duas tentativas de roteamento e nenhuma observação de mídia nesta fixture. As 20 migrações do PostgreSQL passaram. O adaptador da fixture usa sessões de teste privadas e a autorização real da API. O navegador recebe a resposta autenticada através do proxy local do teste.

Com a fixture em `TIMELINE FIXTURE READY`, use `LUMINOR_CALL_TIMELINE_BROWSER_CONTAINER=luminor-timeline-20261220143301` e execute `npm test -- tests/call-timeline-live.spec.ts tests/call-export-live.spec.ts --reporter=line`, com Chrome local. A prova de busca usou o nó e o minuto de início da chamada real. A API recusou a busca anônima e a do papel viewer com 401 e 403 e aceitou a consulta do operador com 200. O download gerou uma linha, 16 colunas e 491 bytes. A identidade completa, horários UTC até o microssegundo, valores de duração e respostas SIP coincidiram com o resumo da API e a consulta de detalhe. Uma única busca ocorreu no navegador e a exportação não fez outra requisição. Os dois testes passaram em 11,7 s.

| Artefato | SHA-256 |
| --- | --- |
| `luminor-management-api` | `ddcdcfcd1173cf9bbceb8b9b60b7861bb9c6ce8dc3dc5ea3aabe200ac62e4fd8` |
| `luminor-cdr-spool` | `115c1b0537210d2ee56907b8855a8caca332c5fc1e38bd808a6fe04b8e28be9d` |
| `projections.txt` | `723b102d4d5f01897cd11d4a7fc32146df63da445cae96e7cf4482daa0070af1` |
| `api-search.json` | `cbe265ab17ee6b8011c3ac23ee15ef2a6d11e630a3a9395382a3a43cbffeb46f` |
| `exported-calls.csv` | `644f4093a4ae78855fb519f414da9f9de8913333825c0b2283f6ab5bd397c3bb` |

Evidências locais em `.worktrees/call-export-live-e835ae2` no worktree dedicado. O contêiner de prova foi encerrado ao finalizar. As sessões de teste permaneceram dentro da fixture. O recorte de exportação da página passa QG10 de integração funcional local. A exportação integral de CDR/trace e a homologação comercial da P7 seguem abertas.

## Exportação JSON da captura SIP

Em SIP Ladder, abra uma captura e selecione **Exportar captura JSON**. A ação inicia uma consulta autenticada `GET /api/v1/sip-traces/{id}/export`, sem parâmetros, com o ID da captura selecionada e a permissão existente `siptrace:read`. O download `luminor-sip-trace.json` contém o mesmo esquema de metadados autorizado pelo detalhe (`trace`, `messages`, `milestones`, `next` vazio), inclusive `partial`, perna, sentido, tentativa, CSeq, códigos SIP e diagnóstico permitido. O esquema exclui conteúdo bruto SIP/SDP, chaves internas de transação e diálogo e credenciais. A cobertura da captura depende da retenção e das perdas HEP, e o indicador de parcialidade permanece disponível.

O servidor usa a mesma transação PostgreSQL read-only Repeatable Read do detalhe, com timeout de dois segundos, limite de 1.000 mensagens e 256 marcos e leitura de um item adicional por conjunto para detectar excesso. O retorno é HTTP 413 sem arquivo se qualquer limite for ultrapassado. A paginação do detalhe conserva 100 mensagens e 64 marcos. ID inválido ou ausente retorna 404, captura expirada 410, consulta indisponível 503 e parâmetros não vazios 400. A autorização devolve 401/403. O console conserva os bytes da resposta sem parse/re-serialização, de modo que os inteiros `int64` são preservados; erros não geram download e a requisição pendente é cancelada na troca de captura, atualização ou desmontagem. O nome do arquivo é fixo e nenhuma consulta de exportação é disparada sem ação do operador.

### Verificação de limites e concorrência

O backend foi validado com `go vet ./apps/management-api`, `go test -race ./apps/management-api` e o binário de testes Linux amd64 com Race Detector em PostgreSQL 17 local isolado, com as 20 migrações. O conjunto `TestTraceCursor`, `TestSIPTraceExportUnavailable`, `TestSIPTracePostgresAuthorizationAndPagination` e `TestSIPTraceExportConsistentSnapshot` passou em três repetições. Os controles incluem autorização, retenção, entrada inválida, indisponibilidade, esquema permitido, equivalência de páginas, 1.000/1.001 mensagens, 256/257 marcos, ordenação e preservação da paginação. A prova concorrente observou pelo PostgreSQL que a consulta estava bloqueada depois de adquirir seu snapshot. Após o writer acrescentar uma mensagem e atualizar `last_us`, a exportação pendente devolveu a visão anterior (uma mensagem) e a próxima devolveu os dados confirmados (duas mensagens). A revisão independente aprovou o backend e o console. Binário de testes SHA-256 `76b84d5dd18133d6c6dd2f789fae1aa202113f2918218fca457d488c9e45e984` em `.worktrees/trace-export-postgres-7067ba6` do worktree `codex/p7-trace-export-api`.

### Prova integrada

Compile com Go 1.26.12 e verificação offline dos módulos os binários `luminor-management-api`, `luminor-cdr-spool` e `luminor-sip-trace-collector`. Prepare `/proof` com os binários, Goose, os dois pacotes lab18.1 de engines já verificados e `binaries.sha256`. Em um contêiner Debian 13 descartável, monte o repositório somente leitura em `/src`, `/proof` gravável, com `--network none --cap-add NET_ADMIN --cap-add NET_RAW --memory 1g --cpus 2`. Execute `bash /src/lab/verify-sip-trace-export-live.sh`. O runner restringe a rede a loopback, usa roles PostgreSQL peer distintos e mantém a credencial sintética de browser no guest. Aguarde `TRACE EXPORT FIXTURE READY` e defina `LUMINOR_SIP_LADDER_BROWSER_CONTAINER` para o contêiner `luminor-ladder-*` e `LUMINOR_SIP_LADDER_BROWSER_EXPORT=1`. Execute `npm test -- tests/console.spec.ts tests/sip-ladder-live.spec.ts --reporter=line` no console com Chrome local.

A primeira execução passou 25/25 testes em 26,4 s, incluindo controles da UI com API simulada e o download usando o backend real da fixture. A repetição da fixture final exigiu a contagem `2|30|2|12` (traces, mensagens HEP, sessões comerciais e eventos CDR), dois vínculos comerciais exatos e 13/17 mensagens por captura. A chamada failover 503→200 e o re-INVITE rejeitado com 488 passaram, sem sessões NG residuais. O teste Playwright integrado repetiu em 10,1 s e comparou os bytes do download com o corpo real da API e os metadados da tela. A exportação do failover teve 13 mensagens, cinco marcos, 2.267 bytes e uma única consulta de exportação. Não houve alteração nas engines nem exposição de listeners externos. Os contêineres de teste foram encerrados, e os dados de sessão permaneceram no guest.

| Artefato | SHA-256 |
| --- | --- |
| API candidata | `153484c0d6e56f2b33fc1f7cedbb8f2d94231e9fc666d2764a462181c32fa453` |
| Coletor SIP | `815b7a32337b8264c6b8a92a0909a9e6196d48e9220971575f98744d6c3699dc` |
| Console `index-B_4eIbuq.js` | `b31fab4a0601dff39e22490b42399bdd6b2aaf714e1f581a2aef2fbe3aacb4f5` |
| Projeções finais | `2c8c5e247a851e86c2624592f10a905d08f5ba7d0ff26ba55a9ac8a2c11cc167` |
| JSON exportado final | `e4c02099e2e66eb1e601e11a7ac4caf5066841c0eb291c37de5e56109aa88c6b` |
| Playwright final | `59e58e11834450212f16e646af24fb783b56c62ddec715b2f3911d6d8cc3477c` |

Evidências locais nos diretórios `.worktrees/sip-trace-export-live-7067ba6` e `.worktrees/sip-trace-export-live-7067ba6-final` do worktree de integração. QG1/QG2 cobrem o contrato e os controles; QG3 a chamada com failover/re-INVITE e zero sessões residuais; QG5 o snapshot concorrente; QG6 RBAC, limites e lista de campos; QG8 regressões; QG9 reuso e manutenção; QG10 revisão e integração local. QG4 não se aplica a código nativo nesta mudança e o impacto administrativo em carga sustentada (QG7) segue pendente. A prova é funcional local e a captura de SIP/SDP integral com política de redação, diffs e capacidade permanecem abertas.

## Exportação comercial observada por período

Em Call Intelligence, selecione **Exportar período CSV** após submeter a pesquisa. O console mantém o CSV de página como opção independente. A exportação de período consulta `GET /api/v1/call-intelligence/calls/export` com os filtros submetidos `from`, `to`, `node` e `final_sip_code`, sem cursor, e conserva a permissão `siptrace:read`, a janela máxima de 31 dias, a ordenação e o intervalo semiaberto da busca. O arquivo `luminor-cdr-periodo.csv` reúne todas as sessões correspondentes até 1.000 registros, inclusive uma busca vazia (cabeçalho). A API detecta a sessão adicional e retorna HTTP 413 sem arquivo, sem truncar o período. O cliente cancela exportação obsoleta, faz download dos bytes originais e informa falhas; não há consultas automáticas de exportação. A consulta reutiliza o CTE indexado da busca, com uma consulta adicional agrupada de fatos dentro de um único snapshot read-only Repeatable Read e timeout de dois segundos. O CSV usa UTF-8, separador vírgula, LF entre registros para preservar CR/LF embutidos, escape padrão CSV e proteção defensiva de células textuais interpretáveis como fórmulas. Inteiros e horários preservam a precisão da origem. Valores indisponíveis ficam vazios, zero observado permanece zero.

O cabeçalho mantém as 16 colunas da exportação de página (`node`, `boot`, `logical_call`, `search_started_utc`, `state`, `started_utc`, `progressed_utc`, `answered_utc`, `ended_utc`, `observation_lost_utc`, `setup_us`, `total_us`, `billable_us`, `pdd_us`, `answer_sip_code`, `final_sip_code`), seguidas de 21 colunas observáveis:

| Grupo | Colunas e procedência |
| --- | --- |
| Tentativas | `observed_egress_attempts`, `successful_egress_attempt_count`, `successful_egress_attempt`. A contagem observa marcos CDR de egresso com tentativa positiva. O sucesso de egresso é o terminal `cdr.ended` do INVITE inicial com código SIP 2xx, distinto do marco de atendimento da sessão comercial. Só uma tentativa 2xx inequívoca é identificada individualmente. |
| Roteamento | `routing_basis`, `routing_attempt`, `ingress_trunk`, `route_rule`, `route_group`, `routing_strategy`, `next_hop_host`, `next_hop_port`, `media_profile`, `requested_media_engine`, `routing_retry_sip_code`. Usa observação retida da tentativa 2xx única (`successful_egress`). Na ausência de 2xx, usa a decisão mais recente observada (`latest_observed`). Em caso de ambiguidade ou fato ausente, deixa a seleção vazia. Próximo salto e engine solicitada não comprovam tronco ou engine efetivos. |
| Mídia | `media_attempt`, `ingress_mos_tenths`, `ingress_loss_percent`, `ingress_jitter_ms`, `egress_mos_tenths`, `egress_loss_percent`, `egress_jitter_ms`. Observações finais retidas da mesma tentativa 2xx única, com direção e unidades da fonte. Sem agregação entre tentativas ou preenchimento de relatórios ausentes. |

Os fatos ainda não persistidos com a semântica comercial exigida no plano mestre, inclusive Call-IDs das pernas, números originais/normalizados, tronco de egresso efetivo, revisão de configuração efetiva, codecs e transcoding efetivos e causa específica de desconexão, permanecem no backlog da captura/projeção CDR. A quantidade observada de tentativas e o código de retry conservam suas origens e não representam informação ausente sobre tentativas perdidas. Sessões sem início observado permanecem acessíveis pela identidade e fora da busca temporal existente. A exportação não inventa horário de encerramento, causa ou métricas ausentes.

### Verificações do backend e console

Go vet e a suíte da Management API com Race Detector passaram. No PostgreSQL 17 offline com migrações v20, os testes `TestCall(Export|Search|Intelligence)` foram repetidos três vezes com sucesso, incluindo o limite exato 1000/1001, filtros, autorização, representação de texto com novos registros/aspas e fórmulas, microssegundos, zeros, tentativas terminais 2xx únicas/ambíguas, qualidade vinculada e snapshot concorrente. A prova concorrente observou o leitor após iniciar o snapshot e antes de gravar fatos novos, validando a visão anterior e a subsequente. O binário `commercial-cdr.test` SHA-256 `881a2b6567bd3e527ead9bbc125ae57985e400c761fd18505ab6693786800c75` e o log `postgres-race.log` SHA-256 `b16e3274c88254cc2817834edb0510d047975a77e72fa0e6d69eabafa9a3fad2` estão em `.worktrees/commercial-cdr-postgres-7f41168` do worktree de backend. Uma invocação local com argumento parcialmente interpretado pelo PowerShell encerrou antes dos testes (código 2). Foi preservada em `postgres-race-arg-failure.log` e a execução com os argumentos delimitados passou. A revisão independente confirmou o contrato, o reuso e os controles.

O console passou build TypeScript/Vite e 28 testes Playwright locais, com quatro novos casos de filtros submetidos, página posterior, arquivo com cabeçalho, bytes LF e inteiros além da precisão do JS, MIME incorreto, erros de autorização/limites e cancelamento. A validação integrada combinada repetiu os 28 casos e acrescentou três provas com backend real (31/31 em 32,5 s), incluindo exportação de página, timeline e exportação de período. O replay de qualidade repetiu duas provas (2/2 em 12,8 s).

### Provas integradas do failover e replay RTCP

As duas fixtures usaram os binários Go 1.26.12 compilados com módulos offline da revisão candidata e PostgreSQL 17. A primeira repetiu chamada sintética de failover 503→200 em Debian 13 offline de 1 GiB/2 CPUs com as engines de bancada lab18.1. O spool projetou `7|2|0` (eventos CDR, decisões de rota, observações de mídia). A segunda reutilizou os cinco artefatos do capture local `p7-rtcp-native-m2-20261215/e2e/capture`, com o manifesto original inteiramente verificado. O replay atual projetou `14|4|4`, com quatro observações de tentativa e qualidade medida nas duas tentativas 2xx. Esta é uma prova de replay de captura sintética, sem gerar novo tráfego no segundo contêiner.

Para reproduzir, siga `lab/verify-call-timeline-live.sh` com `--network none` no contêiner Debian descartável, binários e Goose em `/proof`, repositório somente leitura em `/src`. Use os dois pacotes lab18.1 aprovados no ensaio normal e, no replay, os artefatos do capture no diretório `/proof/capture` e `LUMINOR_CALL_TIMELINE_REPLAY_QUALITY=1`. Ao receber `TIMELINE FIXTURE READY`, defina `LUMINOR_CALL_TIMELINE_BROWSER_CONTAINER` para o contêiner `luminor-timeline-YYYYMMDDHHMMSS` e execute `npm test -- tests/call-commercial-export-live.spec.ts --reporter=line` com Chrome local. No replay defina `LUMINOR_CALL_TIMELINE_BROWSER_QUALITY=1`. A fixture usa sessões sintéticas privadas e o navegador recebe a resposta atual do backend via proxy de teste. A exportação de período utiliza uma única consulta após a busca. As consultas reais anonimato/viewer/operador confirmaram 401/403/200 e ambos os CSVs baixados foram idênticos aos bytes da API; 37 colunas e uma ou duas sessões conforme a fixture, com nulidade conservada sem mídia no primeiro caso e seis indicadores RTCP por sessão no replay.

| Artefato | SHA-256 |
| --- | --- |
| API candidata | `6070b9ac22e5bd3c42edf3592e5272a8a6fcc5337e070a378f1520ced93975b6` |
| Spool | `115c1b0537210d2ee56907b8855a8caca332c5fc1e38bd808a6fe04b8e28be9d` |
| Console `index-Ckxvpohv.js` | `ca76ea02c71aa664fadc46111c116bc934f88d690afd3d892ec9795c4f7422c1` |
| CSV failover, 915 bytes | `651fff85600db762b3b37705ace21d5f704c32602c76a96acecbe36505e4cf9b` |
| CSV replay, 1307 bytes | `417586a2623f78b5ba6653fa74cb192b179cecbfaa2d5179a2bd3f53442a5bb1` |
| API de qualidade replay | `6063ed29def91f852713331a50d7f33ed1eddbfa57183765410f549d1e53c356` |
| Playwright failover e regressões | `d40b4fc7b4640b353f5dceea120726101f8dca5b7c25a3ef332e113c989282ef` |
| Playwright replay | `4afa834bed618f20b4060e903d171ae8642948da28f6c075cefcc4119aae2a0c` |

Evidências locais em `.worktrees/commercial-cdr-live-7f41168-regular` e `.worktrees/commercial-cdr-live-7f41168-quality` no worktree de integração; todos os contêineres foram encerrados e nenhum listener externo foi aberto. QG1/QG2 cobrem contrato, precisão e limites; QG3 cobre o failover funcional e procedência do replay; QG5 o snapshot; QG6 autorização, campos e limites; QG8 regressões; QG9 reuso; QG10 revisão e integração. QG4 não se aplica a código nativo nesta alteração. QG7 de capacidade administrativa em carga sustentada permanece pendente, assim como a captura dos demais fatos comerciais previstos.

## Ativação explícita da proveniência r2

No perfil `standard`, `observability.routing_journal_format` aceita `r1` (padrão) ou `r2`. A declaração r2 no perfil Essential, valores desconhecidos e a combinação da política declarada com o flag de laboratório são recusados. O r1 explícito conserva o mesmo artefato do padrão. O r2 conserva o hash dos bytes de origem do perfil, mesmo quando o launcher acrescenta propriedades do runtime. A instalação verifica a declaração `X-Luminor-Routing-Journal: r2` dos pacotes de spool e configuração selecionados antes do APT. O builder do spool exige que `routing-journal-formats` retorne status zero e `r1 r2` para incluir o metadado.

O launcher aceita `--check` com o emissor marcado e sua assinatura canônica. A ativação exige o modo `--activate`, o lock do escritor, o arquivo canônico no mount dedicado e a confirmação de `verify-active-routing-r2`. Este comando consulta o socket Unix privado `/run/luminor-cdr-metrics/metrics.sock` em `/journal/routing-provenance-r2`, com resposta `r2 <device>:<inode>` e sem cache. A resposta exige um worker de importação ativo e recente, com UID, GID, caminho físico, diretório e inode conferidos. Durante a passagem de um segmento selado para o ativo, inclusive se o ativo está vazio, a capacidade permanece indisponível até a leitura do próprio ativo. A entrega ao PostgreSQL ocorre separadamente. No início degradado, somente as publicações afetadas são suspensas, mantendo a sinalização. Se o journal de routing estiver fisicamente inadequado ou com cauda parcial, o launcher também desativa suas subscriptions de mídia e admissão para preservar os bytes. O deploy exige a capacidade no preflight e confirma a subscription e o formato em runtime após a ativação. O rollback conserva a possibilidade operacional de restaurar a sinalização com observabilidade degradada e registra essa condição.

O gate protege a partida do escritor. Uma troca posterior não coordenada do executável ou pacote do coletor exige intervenção operacional. Um leitor anterior pode rejeitar r2 já gravado, e apontá-lo ao mesmo estado pode comprometer a continuidade de entrega. Para manutenção ou downgrade, drene as chamadas, pare o escritor antes do coletor e obtenha o lock exclusivo de manutenção. Preserve integralmente o conjunto do journal de routing, segmentos selados, cursor e fila do leitor. Escolha um segmento r1 limpo e um diretório de estado independente, configurados junto ao perfil r1 e ao coletor compatível. Mantenha os demais dados CDR e o PostgreSQL. Para retornar ao r2, pare novamente o escritor e o leitor legado, preserve o segmento legado e reative o par original de journal/estado com o coletor r2. Confirme a capacidade, a importação e a entrega antes de reativar o writer. Não é necessário alterar os bytes históricos nem apagar a fila pendente. A instalação e o rollback persistentes em serviços reais ainda serão homologados.

### Evidência local

Em 20/12/2026, passaram 75 testes Python do compilador e Go vet/Race Detector sem cache em `internal/cdrspool`, `internal/routingtrace`, `apps/config-deploy` e `apps/cdr-spool`. A revisão independente identificou três correções, concluídas com regressão e nova revisão: ler efetivamente o sucessor após a passagem do cursor, desativar também a mídia quando a cauda do journal r2 está truncada e exigir o status de saída da sonda do empacotador. Os testes reais do launcher com o par W2 de core e módulos, em contêiner sem rede, passaram na ativação com leitor real e nos casos de leitor ausente, lock ausente, caminho divergente, cauda parcial, cauda parcial com mídia e mount ausente. Os primeiros ensaios combinados com lab18.1 e lab26 encontraram módulos sem `media_observations`; a repetição com o par aprovado passou. O teste do launcher foi por processo no contêiner, com mount tmpfs dedicado à fixture. A persistência após reboot e as identidades de serviços systemd continuam pendentes.

O ensaio `lab/run-routing-r2-pending-downgrade.sh` usa PostgreSQL 17 local, socket Unix e os executáveis Go reais, atual e anterior (`8b35b8a`). A indisponibilidade da base deixou uma entrada r2 na fila e uma ainda por importar devido ao limite de uma entrada. Após parar o coletor, foi mantido o journal, seu inode, seu cursor e a fila, com hashes idênticos durante a importação de uma entrada r1 num par separado pelo coletor antigo. O retorno ao candidato, com a base disponível, entregou as duas entradas r2. Um novo restart preservou o cursor e as três projeções únicas, com os campos de proveniência presentes apenas nas duas r2. A primeira execução encontrou a espera incompleta da fixture antes de parar o processo reiniciado. A espera pelo descritor de admissão corrigiu a falha, e duas repetições passaram, inclusive com o binário final.

| Artefato | SHA-256 |
| --- | --- |
| Coletor final | `0d957c633cde98dc0e911336d4bfe93dd7b359b0eb88ce08f7df0cb5093aa492` |
| Coletor anterior | `46036948ad31b8f79bbc3a05575a2bc0d4e44ff29b89b230c6e06dd4cfaa19a3` |
| Go race final | `c7ff158d920e432f906f95d8a0ba8826d17c8fbbf6ba215affbb5e37d4649c74` |
| Launcher pareado | `464bd5287a73d730878a052da2dd028cb7cfed3aeca36a63c5c342c121c260b6` |
| Downgrade final | `6cec4df6539681032f7318ed632bfc00b42101104893c86123bcd0715304c984` |
| Pacote spool r2 | `16eb79631c10749610e7f9b7f4f12023f87565a0ca9333019ed529e771ca3415` |
| Pacote spool legado | `20a6e074090cf9fdf40bf553e2668d23943e15220ef47cbf740506267e5039ad` |
| Pacote configuração de teste pareado | `7ef1c252874933116797eb486201a3d7b6f76d3eb8c0c57a4155cea09ce613f9` |

Evidências em `.worktrees/routing-r2-activation-proof` do worktree de integração e nos worktrees dos dois responsáveis pelas partes de compilador e leitor. QG1/QG2 e QG9 cobrem contrato, compatibilidade e seleção explícita. QG3 cobre a partida real do OpenSIPS e a continuidade da sinalização nas degradações. QG5 cobre cursor, estado pendente, concorrência do leitor e replay. QG6 cobre os controles de caminho, acesso e publicação. QG8 cobre regressões e QG10 a revisão independente e evidências. Não houve alteração de C ou DSP nesta etapa (QG4). O QG7 de capacidade e a homologação integral do bundle, reboot, rollback persistente e Lightsail estão pendentes. Nenhum resultado remoto foi atribuído a esta execução.

### Preflight do bundle r2

Na retomada de `bf9f255`, a inspeção do instalador mostrou que `--validate-input` sem W2 terminava antes da compilação do perfil. A verificação agora usa o compilador do Alpha para todos os perfis e valida os bindings SIP e NG antes do APT. Python 3 deve estar disponível para executar o preflight. A revisão independente aprovou o contrato e os caminhos de recusa.

O bundle Alpha foi construído de `bf9f255` com React/Vite e os seis binários Linux amd64. SHA-256 do arquivo Alpha `a60c651346a9a52a4bdfc932a4ad8216a415cff3848184b33e8e657a6a8b7999`. Foram montados três bundles completos com sete pacotes cada, usando o par W2 já verificado e os pacotes r2 do ensaio anterior. Em Docker Debian 13 offline (`luminor-cli-v2-vm-tls:7807c4d`), com 1 GiB, 2 CPUs e mount tmpfs dedicado, execute:

```bash
bash lab/verify-p7-routing-r2-bundle-preflight.sh \
  /out/current /out/legacy-spool /out/legacy-config /journal /out/evidence
```

| Manifesto do bundle | SHA-256 |
| --- | --- |
| Atual | `5d60609f4aab82823cfb612142c4bdad44bd5cb8c2a88a3823c31b3ec12f9d86` |
| Spool histórico | `caa198770d61445c8196f74350b603758c0f77c26524073e0d55b70b7c0d6193` |
| Configuração histórica | `0c1392861b2127ad53d13151b8f82260873ad0dc614aeedd04e51d31a89b365a` |

Passaram 11 cenários: legado sem e com SIP Ladder, Standard padrão e r1 explícito, r2 com os pacotes atuais, cinco recusas (spool antigo, configuração antiga, montagem ausente, binding divergente e digest incorreto) e W2 base. O inventário `dpkg-query -W` permaneceu idêntico e o diretório temporário foi removido após cada execução. A regressão adicional executou o preflight W2 deferred com o bundle histórico `w2-deferred-activation-bundle-v6`, retornando código 0 e `RTCP W2 deferred package pair and selected input verified`.

Os artefatos e logs locais estão em `.worktrees/routing-r2-bundle-preflight` do worktree de integração. SHA-256 de `result-final.log` é `34c8ef5e9bc74c626058675c59d565e2b82a3bfb449edfdc53c283bfb0a28def` e de `evidence/w2-deferred-regression.log` é `e62b8a9420f41361fc23235fa3f4df9ffcdf04b517766ab0193fa366eec06bb2`. QG1, QG2, QG6, QG8, QG9 e QG10 cobrem a verificação do contrato, recusas, regressões, documentação e revisão neste recorte. A etapa só verifica os artefatos e entradas do instalador. A instalação persistente, as identidades dos serviços, o reboot, o rollback e a homologação de chamadas na Lightsail permanecem pendentes, assim como os gates de desempenho e de integração das engines.

### Identidades e recuperação do leitor r2

Na retomada de `51a2d9a`, a fixture `lab/verify-p7-routing-r2-service-identities.sh SPOOL_DEB GOOSE EVIDENCE` executou o pacote r2 de SHA-256 `16eb79631c10749610e7f9b7f4f12023f87565a0ca9333019ed529e771ca3415` em Docker Debian 13 sem rede externa, com 1 GiB, 2 CPUs e mount tmpfs `/journal` de 8 MiB. Os processos foram iniciados com `setpriv` e grupos equivalentes aos drop-ins do instalador. A identidade de sinalização `opensips` tinha UID 101, GID 102 e grupos suplementares EVI 991 e métricas 997. O spool `luminor_cdr_writer` tinha UID 999, GID 997 e grupo suplementar EVI 991. O UID e GID efetivos do processo coletor foram conferidos em `/proc`, e o publicador verificou a capacidade do journal ativo pelo socket Unix privado. O diretório de métricas tornou-se 0750 e o socket 0660, ambos pertencentes ao UID e grupo do coletor.

O PostgreSQL 17 local usou autenticação peer e as migrações do projeto. Após interromper o PostgreSQL da fixture, o publicador acrescentou uma observação sintética r2. O coletor persistiu uma entrada na fila e o cursor correspondeu ao device, inode e tamanho do journal. O coletor foi encerrado, o PostgreSQL iniciado e a fila drenada por outro processo do mesmo UID. O segundo evento foi entregue, e um terceiro início confirmou o cursor no EOF, fila vazia e duas projeções únicas com tronco e hash de perfil iguais aos eventos. A revisão independente solicitou o reforço do oráculo de cursor e a recusa de montagem preexistente. Três repetições passaram, e a tentativa final de reutilização da montagem foi recusada com hash do journal preservado.

Evidência local em `.worktrees/routing-r2-service-identities-reviewed` do worktree de integração. SHA-256 de `result.log` é `0de84113a585542ff7c5f8abd404ef2d79c1552568c345c868228e852e9afe91`, de `facts.txt` é `104d923933310b7d105b952b491a5e6b071a80557e3c6f06bcaa937a4a5dd5aa` e de `pending.sha256` é `afb205c14f1f931723091f7bee7d8dd76bd2ab0ea66275d73b0910da406d0f6e`. QG2, QG5, QG6, QG8 e QG10 documentam as pós-condições, a recuperação, as identidades, a regressão e a revisão neste recorte. O teste usa registros sintéticos e reinícios de processo. A instalação pelo systemd com suas credenciais nativas, o reboot, a validação de chamadas e a capacidade comercial permanecem pendentes.

O preflight posterior em QEMU restaurou a detecção do guest como VM e confirmou três casos de entrega nativa de credenciais, inclusive UID distinto com isolamento da API. A fixture v4, com `delete-delay=0` do P0, passou instalação, duas fases de boot, reentrega e downgrade coordenado, reconciliando seis sessões e doze tentativas. O par deve ser revalidado na candidata após corrigir os FAILs de origem RTP e identidade NG com atraso padrão. [Procedimento e evidências da persistência](../installation/config-deb.md#persistência-e-downgrade-r2-na-fixture-v4).

## Proveniência comercial de roteamento r2

A variante experimental usa `--routing-trace-provenance` junto com `--routing-trace`, `--cdr-journal` e as opções CDR existentes. O formato `r2` contém 18 campos. Os 15 campos após a versão preservam o layout de `r1`, seguidos de `egress_trunk` (identificador explícito selecionado, ou `-` quando ausente) e `profile_sha256` (SHA-256 lowercase de 64 caracteres dos bytes originais do perfil compilado). A compilação sem a opção conserva o formato e os bytes r1 anteriores. As políticas Standard declaradas continuam emitindo r1. O candidato r2 inclui o marcador `# luminor-requires: routing-provenance-v2`, que o launcher publicado ainda recusa.

A seleção direta e os grupos estáticos usam o tronco da decisão inicial. Weighted, tarifas, probe e as políticas V2 registram o identificador no mesmo ramo que fixa o destino. A fila paralela de IDs segue as mesmas inclusões da fila SIP e é consumida junto ao próximo destino de failover, sem alterar URI, transporte, caller ID, regras ou estado da mídia. Ausência, valor inválido ou divergência detectada entre o término das filas de metadados e URIs suprime a atribuição do tronco no fato r2; a seleção SIP segue seu caminho existente. O hash representa o perfil de origem no compilador, independente do arquivo runtime modificado pelo launcher. A revisão numérica do Control Plane exige evidência adicional de ativação ligada ao artefato e ao rollback. A igualdade de hashes de perfis não resolve uma possível associação a múltiplas revisões.

O leitor aceita r1/16 e r2/18, valida o novo identificador e hash, conserva a mesma identidade e sequência por tentativa e mantém a primeira observação JSONB imutável. Replays idênticos de r2 são idempotentes. R1→r2, r2→r1 ou alteração de tronco/hash na mesma identidade geram conflito, preservando o fato original. A tabela existente não exige migração. A Management API apresenta os campos opcionais `egress_trunk` e `profile_sha256` no Routing Trace já autorizado. O CSV comercial acrescenta `selected_egress_trunk` e `configuration_profile_sha256` ao final do cabeçalho (39 colunas), usando exclusivamente a mesma rota selecionada nos demais campos. Registros históricos r1 e seleções ambíguas mantêm as novas células vazias. O console exibe o tronco e o hash do perfil de origem por tentativa.

### Verificações do produtor e leitor

Passaram 53 testes Python no Debian offline com o compilador candidato, incluindo seis casos de provenance: direct, prioridade/retry, probe, weighted, tariff, V2, hash e negativas do flag. O teste golden confirmou a compilação direta r1 byte a byte com a revisão `8b35b8a` (SHA-256 `a70220a73c8aea99bf9266c6aa3216467aad2e1ebcbfb9838f33000a9040ed21`). O compiler candidato tem SHA-256 `782c6a3ea53a28f1db9f51da77dece0746f2a665e718d42bc77215262248e228`. Go vet e Race Detector passaram em `./internal/routingtrace ./internal/cdrspool ./apps/management-api`, inclusive regressões completas em PostgreSQL do spool e Call Intelligence. O teste inicial do spool recusou o cluster descartável sem a configuração exigida. Após ajustar somente esse contêiner para `luminor-cdr-proof`, `listen_addresses` vazio e `fsync` ligado, a prova PostgreSQL passou. Os testes RTCP do spool completo requerem CWD de `internal/cdrspool` e os arquivos de migração, que foram preparados na área de evidências local. Os recortes finais de routing/replay e CallExport passaram 4/4 e 3/3, com Race Detector, incluindo rejeição de campos inválidos, imutabilidade de r1/r2 e exportação. A revisão independente de produtor/leitor confirmou o contrato e a preservação do fluxo de seleção e dos controles.

### Prova local de sinalização e exportação

Use o runner `lab/verify-call-timeline-live.sh` com o bundle de bancada lab18.1, binários Go e Goose em `/proof`, repositório somente leitura em `/src` e `LUMINOR_CALL_TIMELINE_ROUTING_PROVENANCE=1`. O contêiner descartável usa 1 GiB, duas CPUs, `--network none --cap-add NET_ADMIN --cap-add NET_RAW`. O runner valida a recusa pelo launcher anterior (`Unsupported Luminor OpenSIPS capability`, status 69) antes da execução experimental no ambiente isolado. O failover sintético apresentou 503 da primeira tentativa, 200 da segunda, BYE 200, sete CDRs, duas decisões e zero sessões NG residuais. O journal de 18 campos trouxe `operator_a` e `operator_b`, com hash de origem `d3c8a48b42eb154baa942b8e7090b23832d0f86406b29f13ba8a44c4085d574c`, conferido independentemente pelo runner. Os mesmos campos passaram pelo spool e API. Ao receber `TIMELINE FIXTURE READY`, defina `LUMINOR_CALL_TIMELINE_BROWSER_CONTAINER` e `LUMINOR_CALL_TIMELINE_BROWSER_PROVENANCE=1` e execute os testes de Call Intelligence com Chrome local. A exportação do período trouxe 39 colunas e 1.042 bytes idênticos à API, incluindo `operator_b` e o hash. 31/31 Playwright passaram (34,9 s).

A rota direta usando `lab/verify-sip-ladder-native.sh` com `LUMINOR_LADDER_ROUTING_PROVENANCE=1`, cenário `reinvite` e diretório novo de saída em `/run`, gerou cinco CDRs, 17 mensagens HEP, uma tentativa r2 e zero sessões NG residuais. O re-INVITE recebeu 488, a mídia original foi preservada e o hash do perfil direto foi `df5d9d39446c0f586ebe725567321c5a505aadbf4a02642e37d2000c11fae190`. A repetição do failover Standard sem o flag gerou 7 CDRs, duas decisões r1 e CSV de 39 colunas com as duas últimas ausentes (968 bytes). O build final e 31/31 Playwright (33,4 s) passaram também com o leitor novo e r1.

| Artefato | SHA-256 |
| --- | --- |
| Binário Management API | `3559ecdd8dccbae5a3de2ec8ab1216663fb2a72c40822d844020b7d62eacb9a4` |
| Binário spool | `edb461476ac95c0ce04ba8cb6960e063e4661575f8fc9e29b9607fc7afebbac2` |
| Testes Race spool/API | `69b93fddf54c1489076aef00fa26d17f796f6bf9c67f20b1452b794bf503a3ec` / `8842c6e27c42211c399210e15a601bcd76d6aebcc2293c2623678921fdbc4f2a` |
| Log PostgreSQL routing r2 | `a6bf43b138f8c6852ef32e5bdbe338cb68da7227358b84361baa717912bbe51f` |
| Console final `index-CHMLrh4i.js` | `4e12a4100f60c116e1b83c5b7b82a77438772969e70f1ca6d5a76bb0ee37f46b` |
| Journal r2 failover | `d6dbd40d0da1ad0bfb8cc8ba2eb446491daa7a39a2520ee79dd6d8f77f02493e` |
| CSV r2 failover | `760c4ccd11824dd371c2784f75557d8d71bbecc327c959701bb4b6fc9a26e8bb` |
| Journal r2 direto | `8ba9dc291936a99c6552af993746cbfb7845ffdb6dd71b31a5b93e788e6824e6` |
| Journal compatibilidade r1 | `f204f7de7b280c7458f49b3222af53d62d4663486f5091dc0c413ef25c858787` |
| CSV compatibilidade r1 | `d2d4ad91e420871b3211eab54d7857bcd39be61433052ea46cf323919764aa0b` |

Evidências locais em `.worktrees/routing-r2-live-8b35b8a`, `.worktrees/routing-r2-direct-8b35b8a` e `.worktrees/routing-r1-compat-8b35b8a`; os testes PostgreSQL e logs estão em `.worktrees/routing-r2-postgres-8b35b8a` do worktree reader. QG1/QG2 cobrem contrato e controles de origem; QG3 o failover e re-INVITE da bancada; QG5 replay/conflict; QG6 campos limitados, autorização e marcador; QG8 regressões; QG9 compatibilidade e reuso; QG10 revisão e evidências locais. QG4 não altera código nativo; QG7 de capacidade e as provas de todas as estratégias em runtime permanecem pendentes. O leitor antigo recusa r2. Para habilitar o writer persistentemente, a próxima etapa deve verificar a capacidade do consumidor, atualizar os oráculos de routing que filtram somente r1, testar downgrade com registros pendentes e integrar o launcher, sem ativação automática em Standard. Os novos campos não resolvem ainda a revisão numérica efetiva, os Call-IDs originais, números e codecs efetivos do plano mestre.

## Fundação verificada

### Call Intelligence

O endpoint autenticado `GET /api/v1/call-intelligence/calls/detail` recebe `node`, `boot` e `logical_call` como parâmetros obrigatórios. O cursor `after` é opcional e pagina grupos inteiros de pernas e tentativas. A resposta contém `identity`, `overview`, `milestones`, `legs`, `attempts`, `sip_trace` e `next`. A leitura exige `siptrace:read` e a sessão pode existir sem captura. Use `null` como informação indisponível. O estado é o último observado no CDR. Um 481 sem marco de atendimento conserva o encerramento registrado com o código observado. O código de atendimento e o do encerramento aparecem em campos distintos.

A tela Call Intelligence oferece consulta exata por chave, marcos, tentativas, duração observada e abertura do SIP Ladder quando há captura ligada à chave completa. A permissão PostgreSQL adicional do instalador é somente `SELECT (node,boot,logical_call) ON luminor.commercial_session` para `luminor_alpha_api`. Em instalação existente, aplique esse mesmo grant ao papel de leitura da API. As tabelas e migrações atuais atendem esta etapa.

Na Lightsail, `~/luminor-lab/packages/p7-call-intelligence-8db223c-v2` completou uma chamada nativa com failover 503 → 200, sete eventos e uma sessão no PostgreSQL. A API autenticada retornou as duas tentativas, três marcos da chamada e tempos calculados, com PDD e SIP Ladder indisponíveis. As consultas sem credencial, com papel de leitura e com nó divergente retornaram 401, 403 e 404. Passaram `journal-metrics`, a comparação de snapshots e o Alpha HTTP 200. A prova PostgreSQL 17 offline cobriu também chave textual igual em outros nós/gerações, vínculo opcional do Ladder, paginação de 66 tentativas e CDR sem marcos. Playwright local verificou a apresentação e a chave histórica literal com uma resposta de teste. O teste de navegador já existente do Ladder com backend vivo ficou fora desta execução local. A API de Call Intelligence foi verificada com SIP e autenticação reais na Lightsail.

| Artefato | SHA-256 |
| --- | --- |
| `source.tar` | `2dbabf0ce9e14b13cade34023d5639f10ab8066f8c39eed1fad5f5fe90b7b68e` |
| `bundle.tar` | `12e04d578e799d6a6a043862b580cdae7710fd5378b466e9ef9db92dc04dd3ac` |
| `call-intelligence/verified/call-intelligence.json` | `4b15b7db39645fe435c28add9b373fc5c1483ad0f473c9b383b0ce01224e0cf9` |
| `call-intelligence/verified/cdr.json` | `5cecda55a8f377e14877c0e439418ca9e7f34c3068aaa5b9e418556cc5ab5a42` |

### Health Intelligence

O Node Agent amostra os serviços fixos de sinalização e mídia, reaproveita a leitura de estados do systemd e faz ping NG quando a unidade de mídia está ativa. A amostra é tentada a cada dez segundos, com timeouts e uma execução por vez. A informação funcional do OpenSIPS permanece desconhecida quando a prova MI estiver ausente. O snapshot conserva estados de processo e função, motivo, horários e duração da verificação. Observações com mais de 30 segundos são tratadas como expiradas.

A coleta opt-in usa `LUMINOR_SBC_HEALTH_STATE_DIR` para gravar o checkpoint e até 128 transições. O snapshot lê o último checkpoint válido, distingue lacuna do agente e detecta mudanças de boot ou invocação por evidência. `GET /v1/health/history` é local ao socket Unix do Node Agent e o endpoint legado conserva seu contrato. Para exercício em systemd, provisione diretório dedicado com o UID do agente e modo 0700, por exemplo com um drop-in que use `StateDirectory=luminor-sbc-health`, `StateDirectoryMode=0700` e `Environment=LUMINOR_SBC_HEALTH_STATE_DIR=/var/lib/luminor-sbc-health`.

Em Docker offline, `lab/verify-health-history.sh` iniciou o binário Linux amd64 com UID não privilegiado, observou o checkpoint antes de consultar a API, reiniciou o agente e confirmou `observation_gap/agent_resumed` sobre o mesmo diretório. O teste confirmou `Unknown` funcional quando systemd estava ausente. Os controles unitários recarregaram o checkpoint entre leituras de boot e confirmaram detecção de reinício de unidade e nó após uma lacuna. `go vet ./...` e `go test -race ./...` passaram no conjunto integrado. O SHA-256 de `health-history/checkpoint-first.json` foi `eda5681e4ef97fa982e8ff9d127c9d71538628d71d298a6d327a50c10beb4bae` e o de `health-history/history.json` foi `9c594097a804cce16a75516bd4389acc21de569389cfc8e5e3faaa9789c09388`, no diretório local `.worktrees/rtpengine-planner-source/p7-call-intelligence-bundle`.

A próxima integração Health requer ensaio com systemd e engines reais, MI, RC.2, persistência de incidentes, política de classificação completa, API administrativa e console. Em Call Intelligence, faltam a pesquisa por período e filtros, eventos nativos de roteamento, mídia, quotas e transcoding, diagnóstico, histórico unificado e navegação nas duas direções. A correlação entre os módulos e os benchmarks de níveis seguem nos critérios de consolidação.

## Consultas operacionais iniciais

### Histórico Health no console

`GET /api/v1/system/health/history` usa a permissão `system:read` e consulta o Node Agent pelo socket Unix. O endpoint devolve a última observação e até 128 eventos já mantidos pelo agente. A API valida as unidades e a coerência de processo, função, idade e histórico. Uma amostra expirada conserva o histórico e mostra o estado atual como desconhecido. A indisponibilidade do agente retorna HTTP 503. O endpoint legado de saúde mantém o contrato.

No console, a página Health Intelligence separa processo e função nos componentes e mostra transições, reinicializações e lacunas. Os filtros de uma hora, 24 horas, sete e 30 dias usam o intervalo coberto pela última observação e preservam o aviso de retenção. Os estados funcionais desconhecidos aparecem por texto.

Na Lightsail, o lote `~/luminor-lab/packages/p7-intelligence-search-health-d23884d-v2` confirmou leitura autenticada por operador e viewer, HTTP 401 sem sessão e 503 durante a parada do Node Agent. A unidade systemd descartável mudou do PID 337939 para 337967, preservou as observações anteriores e acrescentou a lacuna `agent_resumed`. Ambas as engines ficaram desconhecidas com `systemd_query_failed`, conforme esperado com os sockets do systemd e do D-Bus do host inacessíveis. A primeira execução identificou uma quebra de linha Windows na unidade de teste; após normalizar a unidade antes de configurar o socket, passou a prova de reinício. Snapshots e Alpha HTTP 200 conferiram. SHA-256 da prova `health-intelligence/verified/scrape.json` `d9ba539f708694a57eab7abf1be175af48ec75ae4cb33d9d777076a3e4d9bdfd`.

O resultado cobre o reinício do agente e a travessia da autenticação e API. A prova de reinício de OpenSIPS/RTPengine, a classificação de função com engines ativas, MI, RC.2 e os incidentes permanecem etapas próprias.

### Histórico de saúde por componente

O seletor **Componente do histórico** restringe as transições à unidade escolhida. Lacunas gerais do nó permanecem visíveis, e as exclusivas de RC.2 aparecem nas instâncias RC.2. Lacunas iguais vindas das duas fontes aparecem uma vez. O período continua ancorado na última observação do Node Agent. Ao atualizar, a tela conserva os filtros e sinaliza quando o componente selecionado deixa de aparecer no histórico recebido. O filtro opera sobre o snapshot já carregado. Incidentes e totais de disponibilidade conservam seus próprios escopos.

A revisão independente conferiu a identidade das unidades, a deduplicação e a atualização. A regressão Chrome em Windows confirmou RTPengine e RC.2 Optimized, período de uma hora e reapresentação sem RC.2. O build V2 com publicação e 33 testes Playwright passaram. Dois testes com fixtures externas ficaram fora desse lote. O log .worktrees/p7-health-component-history-20261215/playwright.log tem SHA-256 bbad3ab6fa4d4205dc68b93b963d63d7a2bda2acf90fec5f29a79b89c862b372. O recorte administrativo cobre QG1, QG2, QG8, QG9 e QG10, sem alterações no contrato, nas permissões ou nas sondas.

### Pesquisa cronológica Call Intelligence

`GET /api/v1/call-intelligence/calls?from=RFC3339&to=RFC3339` consulta uma janela de até 31 dias, com início inclusivo e fim exclusivo. Os filtros opcionais são `node` e `final_sip_code`, e `after` é o cursor opaco vinculado à combinação de período e filtros. A resposta contém `calls` e `next`. Cada chamada tem `identity`, `overview` e `search_started_us`. A consulta usa a permissão `siptrace:read`. A ausência de marco de início mantém a consulta exata disponível. A busca por período inclui chamadas cujo início de pesquisa cai na janela e o filtro de resposta SIP usa o marco final da sessão.

`00010_call_intelligence_search.sql` adiciona a âncora nullable e fixa o primeiro início persistido na criação do marco. Em um marco histórico sem âncora, o primeiro ajuste do horário conserva o início anterior para pesquisa. A consulta usa a mesma âncora no filtro, na ordem e no cursor, e desempata pela identidade completa. O detalhe continua apresentando o início observado corrigido. O console mostra o horário usado na busca e abre o detalhe pela chave completa.

`00011_call_intelligence_search.sql` constrói os índices temporais e por nó concorrentemente. Em PostgreSQL descartável, a aplicação, a reversão para 9 e a reaplicação preservaram os CDRs. Se o Goose identificar um índice inválido após interrupção da criação concorrente, confirme seu estado no catálogo e remova o índice inválido concorrentemente antes de repetir a migração. A criação da coluna nullable evita uma reescrita de toda a tabela. O produtor manteve os grants anteriores.

A regressão PostgreSQL 17.12 offline paginou 68 inícios com o mesmo timestamp. A correção de um início já entregue na primeira página preservou a âncora, manteve a chave única no percurso e apareceu no horário do detalhe. RBAC, captura ausente, limites temporais e filtro de resposta final também passaram. Em 50.001 candidatos sintéticos no mesmo ambiente, o plano leu 65 inícios na consulta temporal e fez 65 buscas de término no filtro por nó e código presente. O código ausente exigiu 50.001 buscas de término e levou cerca de 181 ms. A medição caracteriza o plano na massa sintética e fica separada da prova de carga operacional.

### Validação integrada

Na Lightsail, o lote `~/luminor-lab/packages/p7-intelligence-search-health-caa8b63` aplicou 00010 e 00011 em bancos descartáveis novos. Uma chamada real com failover gerou sete eventos em uma sessão. A pesquisa retornou a tentativa bem-sucedida no detalhe, incluiu a chamada ao filtrar o código final 200, excluiu ao filtrar 503 e respeitou o fim exclusivo da janela. O registro de saúde atravessou outro reinício real do Node Agent sob systemd, do PID 338308 para 338335, e preservou a lacuna autenticada pela API. A regressão Prometheus passou, os snapshots conferiram, a fila foi liberada e o Alpha respondeu HTTP 200.

| Artefato | SHA-256 |
| --- | --- |
| `source.tar` | `31ed6c0a1adeac9d61cf78e666536d0713b9ac0d2916e4cd4c823cb94633878e` |
| `bundle.tar` | `7a777d32466d24592993f5dffc3b947ee1bc1a9bc074793c80fb55e0cdad2c23` |
| `call-intelligence/verified/call-search.json` | `9ae85e6cbd4c74c38153d50903f31a6871ecc150987e7cca59d8af414e7f75c3` |
| `health-intelligence/verified/scrape.json` | `2bb6285609ff6f1bc0906689e52551913c23472b6079bf4c5717a7baa23faa05` |
| `journal-metrics/verified/scrape.json` | `b64b481ed15334843732615f2edb17abc790fb5a3a23431d8d18c10f082fec1a` |

Passaram `go vet ./...` e `go test -race ./...` no conjunto integrado. Cinco regressões Playwright locais com respostas de teste passaram, incluindo busca, detalhe, Ladder, permissões e visualização da lacuna Health. O ensaio opt-in de Ladder com backend vivo não foi executado nesse lote de navegador. As próximas provas incluem engines e MI ativas, classificação e incidentes, instrumentação de Routing Trace e mídia e carga integrada.

### Provas periódicas de sinalização e mídia

Com `LUMINOR_SBC_SIP_METRICS=1` no Node Agent e no ambiente da sinalização, a amostra de Health consulta o exportador nativo na porta local `18888`. Reusa o cliente de leitura SIP que valida o tipo, o tamanho e as séries do TM. A sonda usa o mesmo limite de um segundo da verificação NG, executa em série e mantém a frequência de dez segundos. O processo do OpenSIPS em execução pode aparecer como saudável com a evidência `sip_metrics_ok`, que comprova a resposta do exportador. A cobertura dos workers SIP, do MI e de chamadas depende de verificações próprias. Erros de telefonia de terceiros não entram nessa classificação.

Uma leitura inválida ou expirada do exportador produz `sip_metrics_probe_failed` e estado funcional desconhecido, mantendo o processo em execução. Quando o opt-in está ausente, o motivo continua `functional_probe_unavailable`. O RTPengine usa ping NG e a falta de resposta dá `ng_probe_failed` no estado funcional. Os dois caminhos registram paradas e reinícios por estado e identidade observada do systemd.

Na Lightsail, `lab/verify-health-engines-systemd.sh` executou sob a fila exclusiva com OpenSIPS `3.6.10-1`, RTPengine `0.1.0-lab18.1` e Node Agent compilado com Go 1.26.12. As três unidades temporárias usaram o mesmo namespace de loopback com rota padrão ausente. O adaptador do ensaio traduziu os nomes fixos das engines para os nomes das unidades descartáveis somente no namespace de montagens do Node Agent. Os pacotes do exportador foram extraídos em diretório descartável, sem instalação global. Os lotes preliminares identificaram a ausência dos módulos no perfil do host, a montagem de `/run` sem execução e a necessidade de carregar `proto_udp` na configuração mínima. A quarta execução passou.

Sem opt-in, o processo de sinalização em execução ficou desconhecido. Com a opção ligada, ambas as sondas passaram. O RTPengine ficou em execução e sem resposta NG durante a suspensão, recuperou após retomada, apareceu parado e registrou o reinício. O OpenSIPS apareceu parado e registrou reinício. Sem exportador, a função apareceu desconhecida enquanto a engine respondeu `SIP/2.0 200 OK` a OPTIONS. Com o exportador restaurado, as duas sondas voltaram a responder. Rotas, links, listeners e namespaces conferiram antes e depois, a fila foi liberada e o Alpha respondeu HTTP 200.

Evidência em `~/luminor-lab/packages/p7-health-engines-978458e/run4`. O manifesto `SHA256SUMS` inclui o Node Agent `b2da550ecf16a0f16f9aee7b79de33fa5ada3eee40900b2635c8bf98c4b76e62`, `sip-without-exporter.json` `dfbb7eafb281b893565f89cb66912a3b991844acba42dc4fd0c36a0dfe5ba271`, `silent-ng.json` `6316bd128d0557f1609143d5db6802d1f84f4c600090ba687ae2b81ef61c4af1` e `recovered.json` `844802092307561ef91276ab57fd8849af176cb505478298563e7e55451fa03a`.

QG1, QG2, QG5, QG6, QG8 e QG9 cobertos pela reutilização do cliente local, pela revisão independente, pelas regressões Go com vet e race e pelos positivos, negativos e limpeza da Lightsail. O build do console e 15 testes Playwright passaram, incluindo a evidência de exportador ausente na tela. Dezessete testes opt-in sem os ambientes configurados ficaram fora desse lote. QG3, QG4 e QG7 ficam fora da avaliação desta alteração administrativa, que não modifica sinalização, mídia ou código C e não insere trabalho no caminho das chamadas. QG10 vincula o manifesto e a matriz à revisão publicada. A prova direta de MI, a RC.2 e a política de degradação sustentada permanecem pendentes.

### Saúde e histórico da RC.2

O coletor periódico habilitado por `LUMINOR_SBC_HEALTH_STATE_DIR` observa Standard e Luminor Optimized. Cada sonda tem orçamento de dois segundos e reusa a verificação de biblioteca na partida, identidade de execução, namespace, resposta NG e uma segunda leitura do systemd. Uma leitura indisponível deixa o estado desconhecido. Uma diferença entre leituras registra a evidência de que a unidade mudou durante a sonda. NG e biblioteca verificada cobrem disponibilidade de controle. A verificação de codecs, workers, sessões e latência requer evidências próprias.

O campo opcional `transcoding` tem dois componentes e até 128 eventos RC.2. A API legada pode consumir os campos base do Node Agent atualizado. Uma API atual aceita o snapshot sem o campo opcional quando consulta um agente anterior. O arquivo `health-rc2-checkpoint.json`, no mesmo diretório privado e protegido pelo mesmo lock, mantém o histórico ao executar o Node Agent anterior. Se o arquivo RC.2 estiver inválido na abertura, seus bytes são preservados e o histórico base continua operando. A interface informa a falha de persistência da RC.2. Corrija a causa e reinicie o agente para reativar a gravação.

O ensaio Lightsail `~/luminor-lab/packages/p7-health-rc2-574b231/systemd-run1.log` passou sob fila exclusiva no Debian 13, com Standard e Optimized descartáveis em systemd e namespace sem rota padrão. As sondas responderam nas duas variantes. As paradas foram detectadas em separado. O binário anterior `574b231` fez uma observação e regravou o checkpoint base, enquanto o SHA-256 do arquivo RC.2 permaneceu igual. O binário novo retomou o histórico, preservou a mesma identidade Standard e registrou dois reinícios Optimized, incluindo um ocorrido durante o rollback. A prova sob demanda de outro namespace retornou `network_namespace_mismatch`. O ensaio confirmou limpeza, snapshots de rede e firewall, fila livre e Alpha HTTP 200.

| Artefato | SHA-256 |
| --- | --- |
| Node Agent Linux amd64 | `c81f53d9a803dd58f2a7e4ed6dca3f2d0bad4899445e21bc725de7ede08770b9` |
| `verify-rc2-systemd.sh` | `a984e1687e9b201e9fca5bf5981222609643fdf441720ce0de8d6e3700bdff17` |
| `systemd-run1.log` | `9a3f8c72f73cff84ce431af2add4be703ae1e901cfe472984f16304b5d90faf9` |

QG1, QG2, QG5, QG6, QG8, QG9 e QG10 têm evidência na revisão independente, no rollback, no isolamento, nos gates Go e nas regressões. `go vet ./...` e `go test -race ./...` passaram em Docker offline. O build React e 28 Playwright com Routing V2 passaram. Quatro casos opt-in de backend ficaram fora do lote. A prova de RC.2 real consultou diretamente o Node Agent e os testes da API e do navegador cobriram o contrato com fixtures. QG3, QG4 e QG7 ficam fora do escopo desta alteração administrativa sem mudanças no SIP, no DSP ou no caminho crítico. A medição comparativa do monitoramento continua pendente na consolidação.

### Política temporal de saúde

O Node Agent avalia as amostras de dez em dez segundos quando a coleta persistente está habilitada. Os padrões são três falhas consecutivas para confirmar falha sustentada, dois sucessos consecutivos para confirmar recuperação e uma janela de 45 segundos. Configure `LUMINOR_SBC_HEALTH_FAILURE_SAMPLES` e `LUMINOR_SBC_HEALTH_RECOVERY_SAMPLES` entre dois e seis, e `LUMINOR_SBC_HEALTH_WINDOW_SECONDS` entre 20 e 120. A janela deve comportar dez segundos por amostra do maior limiar. Uma configuração inválida registra o erro e mantém as sondas e o histórico bruto disponíveis.

O campo `functional` expõe o resultado da última sonda e `assessment` expõe a classificação e a fase. Uma parada confirmada pelo systemd aparece imediatamente como indisponível. Falhas iniciais de sonda aparecem como transitórias. A perda sustentada de NG confirma indisponibilidade de controle. A perda sustentada do exportador SIP confirma degradação da telemetria, enquanto a função de sinalização permanece desconhecida. Uma ausência de medição ou amostra expirada mantém a observação desconhecida. Esses estados usam sondas reais e estado do processo. Uso elevado de CPU ou respostas SIP externas isoladas ficam fora desta decisão.

Uma falha confirmada conserva a severidade durante uma tentativa incompleta de recuperação e uma recaída na mesma sequência. Lacunas, reinícios e mudanças de identidade interrompem a sequência sem apagar a falta de confirmação de recuperação. O checkpoint conserva a recuperação pendente entre reinícios do agente atual. Uma versão anterior pode regravar o arquivo sem os campos calculados, preservando as evidências brutas. A versão atual volta a observar o componente ao retornar desse rollback. O histórico registra transições brutas, mudanças na avaliação e reinícios. A classificação atual expira junto do snapshot. A duração de incidentes e a disponibilidade calculada ainda exigem a camada de incidentes e a correlação com intervalos observados.

Em 14/12/2026 no horário de São Paulo, `lab/verify-health-engines-systemd.sh` passou na Lightsail com OpenSIPS 3.6.10-1 e RTPengine lab18.1 em unidades e namespace descartáveis. Às 00:03:01 UTC do dia 15 o NG falhou e a avaliação ficou transitória. Às 00:03:21, na terceira falha, ficou indisponível. O primeiro PONG às 00:03:30 manteve a indisponibilidade em recuperação e o segundo, às 00:03:40, confirmou saúde. A parada da unidade foi classificada na primeira amostra. Sem exportador, a sinalização manteve função desconhecida, passou de degradação transitória a sustentada e continuou respondendo `SIP/2.0 200 OK` a OPTIONS. Os reinícios foram registrados, a fila ficou livre e os snapshots de interfaces, rotas, namespaces e listeners conferiram. O Alpha respondeu HTTP 200.

Evidências em `~/luminor-lab/packages/p7-health-policy-7f3ee33/run1`. O Node Agent Linux amd64 tem SHA-256 `95456fe09c3a3411226552c12f3d2091b92d989dca54134d0aa5b9ec72755166`. O manifesto das observações tem SHA-256 `1a77bcc17bfd4413e275cb0152e98e24a532964717468c6c50f189d7284efb5c`.

QG1, QG2, QG5, QG6, QG8, QG9 e QG10 cobertos nesta etapa pela revisão independente, por testes Go que exercitam recaída, lacuna, janela e expiração, pelo detector de corridas, pela regressão offline do checkpoint e pelo ensaio com engines reais. A API verificou a coerência da classificação com a última sonda. O console passou 28 cenários Playwright em build Routing V2 com fixtures. Quatro casos opt-in de backend ficaram fora do lote. QG3, QG4 e QG7 não se aplicam ao classificador administrativo, sem alteração de SIP, RTP ou código C. O benchmark de observabilidade e a classificação por capacidade funcional da RC.2 seguem na consolidação.

### Incidentes e disponibilidade observada

Para habilitar o histórico operacional, configure `LUMINOR_SBC_HEALTH_NODE` no ambiente do Node Agent que já usa `LUMINOR_SBC_HEALTH_STATE_DIR`. Use o mesmo identificador estável configurado em `LUMINOR_CDR_NODE` para o nó. Sem essa vinculação, a API continua fornecendo o histórico de sondas e o campo `operations` fica ausente.

Uma parada confirmada ou falha sustentada abre um incidente por componente. A severidade pode subir de alerta para crítica, e novas falhas atualizam a última ocorrência. Somente uma recuperação confirmada encerra o incidente. O registro mantém a identidade, os estados, os horários de abertura, ocorrência e recuperação, a duração efetivamente amostrada da falha e os códigos de evidência inicial e mais recente. O início representa a confirmação observada. As falhas transitórias anteriores permanecem no histórico de sondas. O agente conserva até 32 resoluções por horário de recuperação, além dos incidentes abertos, e expõe o recorte retido na API administrativa.

Dois resultados consecutivos e coerentes delimitam os intervalos disponíveis ou indisponíveis da sonda. Mudanças de estado, identidade, boot, retomadas do agente e lacunas entram no tempo desconhecido. Um recuo do relógio interrompe a continuidade e impede a contagem de tempo sobreposto. Nenhum tempo é extrapolado após a última amostra. A cobertura é acumulada por componente desde a primeira observação retida. O console calcula o percentual sobre a soma dos períodos disponíveis e indisponíveis e exibe o tempo desconhecido à parte. O resultado mede a sonda correspondente. A cobertura comercial das chamadas, a latência e a capacidade continuam em avaliações próprias.

O agente grava o ledger operacional no diretório privado, sob o mesmo lock do histórico, com atualização atômica. A abertura, a escalada e a resolução forçam a gravação. A atualização normal de cobertura usa o checkpoint de até 30 segundos. Ao retomar o agente, o intervalo desde a última observação durável fica desconhecido. Versões anteriores podem atualizar os checkpoints base e RC.2 sem apagar o arquivo operacional. Ao voltar à versão atual, os incidentes abertos mantêm a exigência de confirmação da recuperação. Um arquivo incompatível ou de outro nó é preservado e a interface sinaliza a indisponibilidade da persistência operacional.

Duas execuções de `lab/verify-health-engines-systemd.sh` passaram na fila exclusiva da Lightsail, com OpenSIPS 3.6.10-1 e RTPengine lab18.1 em namespace descartável. A primeira falha NG permaneceu transitória. A falha sustentada abriu um incidente crítico, ainda aberto no primeiro PONG e resolvido no segundo. Um novo incidente pela parada do RTPengine manteve a identidade após reiniciar o Node Agent. A cobertura desconhecida do RTPengine passou de 30.393 para 30.735 ms, enquanto a indisponível permaneceu em 19.999 ms. A sinalização continuou respondendo OPTIONS 200 durante a perda do exportador. Os três incidentes apareceram resolvidos após recuperar as engines. Na última amostra, a cobertura do RTPengine registrou 69.973 ms disponíveis, 19.999 ms indisponíveis e 40.742 ms desconhecidos. Interfaces, rotas, namespaces e listeners conferiram. O Alpha respondeu HTTP 200.

Evidências finais em `~/luminor-lab/packages/p7-health-operations-5d2efb1-final/verified`. O Node Agent Linux amd64 tem SHA-256 `343da772831b55e0a097ae07fe1eecb0ef3957dfe5460e8953698e1cefd95e29`, o verificador `2c87c994bf6709ece2de239db0d83f8610be9dc0a69950dc986972e21ce6f0e1` e o manifesto de observações `feabca9837ba15db5d59a122af6597c1433111ae35b3199ebfc92e91705ef526`.

QG1, QG2, QG5, QG6, QG8, QG9 e QG10 cobertos pela revisão independente, pelos gates Go offline, pelo teste de recuo do relógio, pela retenção de uma resolução tardia, pelo contexto de outro nó e pelo reinício na Lightsail. A API administrativa foi verificada com fixture de Node Agent. O console passou 28 regressões Playwright no build Routing V2 e quatro cenários opt-in ficaram fora do lote. A execução funcional consultou o Node Agent pelo socket local. QG3, QG4 e QG7 ficam fora da alteração administrativa, que preserva os caminhos SIP, RTP e C. O ensaio integral com API autenticada, a correlação com chamadas e o benchmark de observabilidade seguem no plano.

### Incidentes no período da chamada

`GET /api/v1/call-intelligence/calls/incidents` usa a chave completa do CDR e exige `siptrace:read` e `system:read`. A consulta é opcional no detalhe. A indisponibilidade do Node Agent afeta apenas o painel de incidentes e o histórico de saúde. O endpoint não abre sessões nem consulta as engines diretamente.

A consulta compara o nó do CDR com o nó exato do histórico operacional. Usa os marcos observados de estabelecimento, atendimento e encerramento. Quando falta um limite, conserva os pontos disponíveis e informa cobertura parcial. A janela de mídia depende do atendimento registrado e a janela de encerramento usa o ponto observado. Uma perda de observação ou um marco incoerente impede estender a janela por inferência.

A relação exige que o início, a última ocorrência ou um trecho observado da falha coincida com a fase. O ledger mantém até quatro trechos observados por incidente. As lacunas entre eles não são preenchidas. Registros anteriores sem trechos usam os pontos confirmados. O painel mostra possíveis relações temporais. OpenSIPS é identificado pelo CDR de sinalização. RTPengine aparece como a engine de mídia do nó, com participação na chamada ainda por confirmar, inclusive no estabelecimento. A atribuição à variante RC.2 depende dos eventos de mídia por chamada.

A API indica ausência de cobertura local, falta de evidência da chamada e consulta parcial. Os valores agregados de tempo desconhecido sinalizam cobertura parcial, pois eles não localizam cada lacuna da janela consultada. O painel preserva a leitura dos marcos e do SIP Ladder quando o serviço de histórico está indisponível.

Na Lightsail, o lote `~/luminor-lab/packages/p7-call-health-relation-da0d8ed/call-intelligence` executou uma chamada SIP real em namespace descartável, com failover 503 → 200, BYE 200, sete eventos CDR e uma sessão. A API e o Node Agent foram reais. As ocorrências do ledger foram preparadas a partir dos horários medidos do CDR para verificar a consulta, as fases e um incidente que atravessava toda a chamada sem amostras de falha dentro dela. Apareceu apenas a coincidência sustentada por trechos observados em estabelecimento, período atendido e encerramento. A consulta anônima recebeu 401. Viewer e operador sem `system:read` receberam 403. A indisponibilidade deliberada do agente retornou 503 na correlação enquanto o detalhe da chamada continuou retornando 200. A suíte preservou rede, firewall e listeners e o Alpha respondeu HTTP 200.

| Artefato | SHA-256 |
| --- | --- |
| `source.tar` | `6c1c86d8b63d654b1dae0e180eccf10fecaee8695e62b28153ea55fe95165d0c` |
| `bundle.tar` | `ea71f01642fcfe0aa11c95c38ba3d21307232c6489583882483e3abeaed66eef` |
| `verified/cdr.json` | `44e3ffac64626be34d27e66016c143a49bb98f5adeb9d86da5499facbebf2303` |
| `verified/call-incidents.json` | `456ac848f90573895375731f98e12aec3760c5f95c2d91285441726c08902341` |

Passaram `go vet ./...` e `go test -race ./...` em Docker offline. Os casos de fronteira incluem nós distintos, perda de observação, marcos incoerentes, recuperação posterior, registros legados e limite de resposta do agente. Passaram 28 testes Playwright em build com Routing V2. Quatro casos opt-in de backend ficaram fora desse lote de navegador.

Um segundo lote da Lightsail, `~/luminor-lab/packages/p7-call-health-native-da0d8ed/verified`, usou as sondas reais de NG e do exportador. O Node Agent conservou um trecho de falha do exportador de 19.999 ms delimitado por amostras consecutivas, com reinício e recuperação registrados no ledger. O SHA-256 de `recovered.json` é `b1e3cb79c1fb8a6499cdb242dadf96b7335138160cee5c3028c35f243bfb676c`. Os snapshots conferiram, a fila foi liberada e o Alpha respondeu HTTP 200.

QG1, QG2, QG3, QG5, QG6, QG8, QG9 e QG10 cobertos nesta etapa pela revisão independente, pelo controle de volume e limites, pelas permissões verificadas e pelas provas SIP e Health na Lightsail. A prova da correlação combinou telefonia real com um ledger preparado para os controles determinísticos. A geração do ledger por sondas foi comprovada em ensaio separado. QG4 e QG7 ficam fora do escopo da consulta, que roda no plano administrativo e não muda o caminho das engines. Atribuição de causa, participação efetiva da RC.2 por chamada e carga integrada continuam no plano.

### Routing Trace das tentativas de saída

#### Integridade da tentativa consultada

O identificador público da tentativa e seu horário devem coincidir com as colunas `attempt` e `observed_us` da linha persistida. Routing Trace e exportação comercial usam a mesma verificação. Uma chamada sem observações retorna a lista vazia. A presença de um registro inconsistente retorna HTTP 503 antes de entregar os fatos da chamada.

No Ryzen, a fixture PostgreSQL 17.12 com schema 23 reproduziu a resposta HTTP 200 indevida ao executar os leitores de `9d736721` com os testes atuais. A correção passou `TestCallExportPostgres`, a suíte dos pacotes `apps/management-api` e `internal/routingtrace`, o vet e a repetição do caso integrado com o detector de corridas. A revisão independente conferiu a junção para chamadas sem fatos e o tratamento uniforme das divergências. O log `LuminorP7Recovery:/root/luminor-p7/p7-route-identity.ICznIZ/run.log` tem SHA-256 `185daa115d3174a09dd7a52a9f48e51be4912c43396fefad551ebef7ef7dbcb5`.

#### Contrato proposto para descartes e admissão da chamada

A próxima revisão deve registrar as decisões executadas na engine sob a identidade de nó, geração, chamada lógica e primeira tentativa já usada pelo CDR. Um descarte exige a execução do ramo que excluiu o candidato. Isso inclui o probe que o tornou inelegível ou a regra de transformação que invalidou um alternativo avaliado. Membros elegíveis que perderam na escolha e regras cuja avaliação foi interrompida ficam fora da lista de descartes. A disponibilidade do trunk é registrada a partir do resultado que a engine usou. A gravação evita uma segunda leitura da disponibilidade, que poderia observar outro estado.

Registre as verificações de taxa que passaram e a reserva atômica de sessão que retornou sucesso. A observação usa o resultado da chamada existente a `rl_check` ou à reserva, sem repetir as operações. O resultado descreve as verificações SIP realizadas, com escopos de admissão enumerados. As recusas anteriores a um diálogo conservam o fluxo `a1` e a identidade da transação. A quota de transcoding do RTPengine e seus erros pertencem à observação de mídia.

O formato proposto `r3` estende os fatos da primeira tentativa. Identificadores e motivos têm tamanho e valores limitados. A lista respeita os 32 membros máximos do grupo. A admissão comporta quatro checagens de taxa e até cinco categorias de sessão. O registro inteiro deve caber no limite de 4.096 bytes do journal. A projeção mantém a chave imutável existente. Uma lista observada vazia tem representação própria. Uma tentativa histórica ou uma transferência de contexto sem evidência mantém a avaliação ausente. O mesmo fato tem uma linha por tentativa, inclusive após failover e replay.

O leitor `r3` mantém os 18 campos iniciais de `r2`, com o prefixo de versão atualizado, e lê dois campos finais. O primeiro contém até 31 descartes em pares `tronco:motivo` separados por espaço. O segundo contém checagens aprovadas em pares `política:escopo`, também separados por espaço. O leitor continua aceitando as vírgulas usadas no protótipo. Em cada campo, `-` representa lista observada vazia. Os motivos reconhecidos são `probe_ineligible` e `number_policy`. O segundo é restrito a estratégias com avaliação de alternativos. Quotas de engine exigem o mesmo tipo de engine declarado na tentativa. O coletor projeta as listas em `evaluation.excluded_candidates` e `evaluation.passed_admission_checks`. O leitor preserva os bytes dos registros legados e recusa reentregas divergentes sob a mesma identidade.

No Ryzen, o leitor recebeu linhas de fixture e verificou decodificação, rejeição de combinações incompatíveis, persistência, replay e consulta autenticada no PostgreSQL 17.12 com schema 23. Passaram as suítes da API, do spool CDR e de Routing Trace, o vet e os casos integrados com detector de corridas. O log `LuminorP7Recovery:/root/luminor-p7/p7-route-identity.t6eDsv/run.log` tem SHA-256 `0ddd9e5aacb0207ab260dbf8ac3987471cde2b4ac3cacf3bf1a75e6cc29479ab`. A prova de emissão pelo OpenSIPS permanece vinculada à implementação do escritor.

A ativação exige capacidade explícita no compilador, launcher, instalador e coletor ativo. O preflight e a publicação devem recusar a revisão antes da troca do ativo quando faltar a capacidade do leitor. Os perfis legados mantêm o artefato e as linhas `r1` e `r2`. O downgrade preserva journal, cursor e fila e usa o fluxo de retomada compatível.

#### Emissão e guardas do r3

No Ryzen, o OpenSIPS 3.6.10 pareado confirmou dois cenários SIP sem SDP no namespace de loopback. No primeiro, `operator_a` recebeu o INVITE, `operator_b` foi excluído pela regra de numeração e `operator_c` pelo probe. No segundo, a falha SIP 503 de `operator_a` produziu uma nova tentativa a `operator_b`. A primeira linha foi `r3` e o retry foi `r2`, sob a mesma identidade de chamada. As primeiras tentativas registraram oito checagens de admissão SIP bem-sucedidas. A captura, os logs e o índice `f9f2039aafaefc4bb29f31ef3228a63599c58d0d8f14c2e5cc4e2d05ce18a83e` estão em `LuminorP7Recovery:/root/luminor-p7/p7-routing-r3-wire.2eC50h`.

O launcher aceitou a revisão com marcadores e emissores canônicos e recusou variações com marcador ausente ou campos diferentes. O coletor usa a rota privada `/journal/routing-evaluation-r3` para confirmar capacidade no inode do journal. A publicação exige essa prova. A restauração confere a capacidade do launcher antes de substituir o arquivo ativo. Passaram 26 regressões do compilador CDR, as suítes de publicação e coletor, o vet, os casos selecionados com detector de corridas e a verificação do metadado no pacote do coletor. O log `LuminorP7Recovery:/root/luminor-p7/p7-route-activation.L73vRn/run.log` tem SHA-256 `18f13dc8caa3146e137420098dca151cc6f1b0a3f1cd9205dd43b129c4977a13`. A prova de instalação, ativação e recuperação do bundle completo segue na matriz.

#### Avaliação r3 no Console e na candidata Debian

O Alpha e o Console 2.0 passaram o build com as opções `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=1` a partir de `c28b6889`. Os cinco testes de monitoramento passaram no Chrome, incluindo a avaliação da primeira tentativa, o histórico e o rollback opt-in. Eles usam respostas controladas da API. A revisão independente verificou que a apresentação preserva os registros anteriores e distingue listas vazias de avaliação ausente. Os dois workflows Quality First desse commit passaram.

A composição `ecb3679a9942574d8e8a202bfcdc84d462801dcfd9e0c282403aae80edaffb33` inclui esses frontends, com o mesmo inventário Debian da composição `04950bd6`. O CycloneDX foi gerado duas vezes, validado e comparado byte a byte. Reúne 136 componentes, com evidências de licença para os 32 pacotes Debian. O arquivo `LuminorP7Recovery:/root/luminor-p7/p7-r3-sbom.Uv7vvQ/first.cdx.json` tem SHA-256 `47c32f0be6ba9162849ba18a93edf854a4b25555063c0faca4458ffb2df9b4c0`. As duas chamadas em namespace isolado passaram com os pacotes exatos da composição nova. O índice é `9f0b0baea213b44305e532379514fbfc90a88ad82ad392d20f7871c0eedc8f0b` em `LuminorP7Recovery:/root/luminor-p7/p7-routing-r3-wire.JPWIiV`.

Na primeira prova da instalação completa, `04950bd6`, o coletor confirmou o inode do journal e o OpenSIPS ativou a assinatura de Routing Trace. O INVITE sem SDP recebeu SIP 503 do SBC antes do egresso, após os três probes atingirem o estado esperado. O journal do systemd registra falha na criação do cliente B2BUA. A captura tem SHA-256 `700b5e0627b87ff69f8527bb60f9fc0b51f0e41f03035b24637c3050ca1ad52f` em `LuminorP7Recovery:/root/luminor-p7/p7-r3-installed.VgvsLb/evidence/evidence/call.pcap`.

O namespace reproduziu o SIP 503 ao acrescentar os parâmetros que o launcher W2 aplica no runtime, inclusive `codec_transactions=1`. O callback de transações de codec exige SDP no INVITE inicial e bloqueia o egresso quando a oferta está ausente. O teste instalado passou a enviar uma oferta PCMA no INVITE para exercitar o fluxo suportado por esse modo. A recusa sem SDP fica registrada no índice `c2ba8b9df5052d3b3158b1232b914a6fdd2441aeaf706c40916f1c3520405b5a` em `LuminorP7Recovery:/root/luminor-p7/p7-routing-r3-wire.dNeWpk`. [Escopo do INVITE inicial](media-codec-transitions.md)

Com oferta PCMA, a instalação limpa de `ecb3679a` no Ryzen passou as duas chamadas, o failover, a projeção das três tentativas no PostgreSQL e a consulta autenticada. A prova cotejou cada tentativa com a linha correspondente do journal e confirmou zero sessões NG ao final. O PCAP e a resposta da API têm SHA-256 `d81e5f7e3664cf49b92fdea8a3dba0fda29f7a890f11b28aeff3fa4cb75c087e` e `8f3a012e551a3e8029808822a418c57c472401b6b78e2d7bd9697da756002606` em `LuminorP7Recovery:/root/luminor-p7/p7-r3-installed.AFpDCM/evidence/evidence`.

A repetição instalou o mesmo manifesto por SSH em Debian 13 limpo, com encaminhamento local restrito. Ao parar o coletor, o comando de verificação recusou a capacidade. Após o restart, o OpenSIPS respondeu SIP 200 a OPTIONS e manteve a assinatura do Routing Trace desativada. Com o coletor de volta, o launcher confirmou o inode e retomou a assinatura. A API preservou as três tentativas byte a byte, com SHA-256 `abd8eb93bb7a2a9012e520801f8a9bb5f167ded2ba52e4c77249b6811492c1c8`. O Chromium autenticou, consultou as duas chamadas, conferiu os descartes, os escopos de admissão, o SIP 503 da primária e fez logout. As duas inspeções da configuração aguardaram prontidão SIP. O índice `4c59e616acba22a6b1fb03fef1e314e2d9cde6434b0f5806eb37adb8a999252e` e o resultado do Chromium `e402c8ce47e7bd80fc643d30d4992b322a0f2953da599400c875d400c0e6e660` estão em `LuminorP7Recovery:/root/luminor-p7/p7-r3-browser.zv12r8`.

**Gates da implementação.** QG1 cobre o contrato e a revisão de arquitetura. QG2 e QG8 exigem casos positivos, lista observada vazia, contexto ausente, fatos malformados, registros legados e replay. QG3 e QG5 exigem observar seleção, reserva, egressos, failover, áudio e drenagem em chamadas funcionais no Ryzen. QG6 verifica os limites e a ausência de números, credenciais, SDP e cabeçalhos na nova projeção. QG7 exige demonstrar paridade do artefato com o recurso desativado e escrita limitada no modo ativo, dentro do escopo funcional. QG9 e QG10 cobrem revisão independente e capacidade na instalação, publicação e recuperação. Esses gates pertencem à implementação e ao pacote que emitirem o novo formato.

#### Projeção das tentativas em r1 e r2

O compilador OpenSIPS aceita `--routing-trace` junto com `--cdr-journal` e os demais parâmetros CDR. O gancho do INVITE local registra a política aplicada, rota ou ordinal do perfil legado, grupo, tronco de ingresso, próximo salto preparado, perfil de mídia e set solicitado quando disponível. Uma tentativa de retry leva a resposta SIP que acionou o callback do B2BUA. A captura lê o domínio e a porta da URI de destino quando ela existe e, no outro caso, usa a Request-URI local. O registro local é uma evidência da preparação da tentativa. O PCAP da homologação confirma quais INVITEs saíram. URI completa, número, credenciais, cabeçalhos e SDP ficam fora do journal. [Variáveis de destino do OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/script-corevar/#domain-of-destination-uri---dd)

O arquivo `<journal-cdr>.routing` usa linhas `r1` com campos limitados. O coletor usa `--routing-state-dir` ou `LUMINOR_CDR_ROUTING_STATE_DIR` para uma pasta própria, com modo 0700 e UID do serviço. Journal, cursor e fila de Routing Trace são independentes do CDR comercial. O coletor confirma a gravação em PostgreSQL e deduplica pela chave nó, geração, chamada lógica e tentativa. Uma reentrega divergente conserva a primeira observação e retém a entrada divergente na fila. A migração `00013` cria a projeção e o instalador aplica os grants para papéis criados no bootstrap.

`GET /api/v1/call-intelligence/calls/routing` usa a chave completa do CDR, exige `siptrace:read` e consulta até 64 tentativas na ordem observada. A chamada sem dados de roteamento continua disponível com uma lista vazia. O painel Routing Trace é aberto sob demanda no detalhe da chamada. Ele usa a evidência gravada pelo B2BUA.

O opt-in foi exercitado em laboratório. A fila tem limite de 1.024 registros e 4 MiB. Os candidatos rejeitados, detalhes de manipulação numérica, critérios de disponibilidade e quotas efetivamente avaliadas ainda precisam de instrumentação. A engine de mídia exibida nesta etapa representa a escolha solicitada.

Na Lightsail, `~/luminor-lab/packages/p7-routing-trace-407abdd/call-intelligence-v2` passou na fila exclusiva com OpenSIPS 3.6, SIPp, RTPengine, Node Agent, API e PostgreSQL descartáveis. A primeira tentativa recebeu SIP 503 e a segunda recebeu SIP 200. A projeção manteve sete eventos CDR e uma sessão. O Trace mostrou os saltos `192.168.56.30:5060` e `192.168.56.31:5060` e a razão 503 para o retry, em concordância com os quadros 3 e 6 do PCAP. O cursor de roteamento foi reiniciado em uma unidade descartável e o journal foi reprocessado até o fim, com as mesmas duas observações. O snapshot do host conferiu, a fila foi liberada e o Alpha respondeu HTTP 200.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `24ac979cb60bd099df6d8ad863b989b84a55ab1231822dd82976ea107b72c46f` |
| `bundle.tar` | `3519a879832cfa00f52a3e1fb482f718044cea85b3fd93578674de89dd7c453d` |
| `verified/call-routing.json` | `8eb053c04e84cb3188e74328002eaf29d2665bebc863738d61ddab4ee0a5bc0c` |
| `verified/calls/call.pcap` | `a708b13fe8d3e7ce45a000e4d747fd088ece464addda69faa6640a29d1474cf2` |

Também passaram sete regressões Python, `go vet ./...`, `go test -race ./...` e 28 testes Playwright. Em PostgreSQL offline, a reentrega idêntica foi aceita e a divergente preservou a primeira observação. O compilador extraído do pacote Debian `0.1.0~p7routing` gerou o artefato opt-in com o template embarcado. A revisão independente verificou os pontos de captura e a separação do CDR. A primeira execução recusou a configuração porque o marcador aparecia também no B2B primário. Depois de limitar a instrumentação ao callback de retry, o parser e a chamada passaram. QG1, QG2, QG3, QG5, QG6, QG8, QG9 e QG10 têm evidência neste recorte. QG4 fica fora deste código em Go e no compilador, sem patch em C. QG7 permanece pendente para habilitação contínua por causa da escrita adicional no caminho SIP.

#### Journal e métricas de Routing Trace

Para dar um limite próprio ao journal de roteamento, provisione um volume persistente separado com capacidade dimensionada e espaço para o segmento ativo e o selado. Configure o mesmo caminho absoluto em `--routing-trace-journal` no compilador e em `LUMINOR_CDR_ROUTING_JOURNAL` ou `--routing-journal` no spool. Conserve o diretório com modo 0750 e os arquivos com modo 0640, ambos com o UID do OpenSIPS e o GID EVI. O spool exige também um estado próprio com modo 0700. A instalação anterior pode continuar usando o nome derivado do journal comercial.

Prometheus pode usar `/api/v1/cdr/routing/metrics` com a credencial de scrape CDR já configurada, pelo mesmo listener da API. A rota também aceita uma sessão com `system:read`. Ela informa os bytes pendentes e retidos, a capacidade disponível do filesystem, os limites e a ocupação da fila, o último checkpoint e a saúde da importação e entrega. Os contadores de passagens bloqueadas ou com erro medem tentativas do coletor e reiniciam com o processo. Eles não quantificam eventos perdidos antes da escrita. O endpoint comercial continua em `/api/v1/cdr/metrics`.

Para rotação coordenada, retire o nó de serviço, pare o OpenSIPS gravador e aguarde o checkpoint do Routing Trace atingir o tamanho do arquivo ativo. Pare o spool e verifique se o segmento `.sealed` está ausente. Renomeie o ativo para `<journal>.sealed`, crie um ativo novo com o mesmo proprietário e modo, e sincronize o arquivo e o diretório. Retome o spool e o OpenSIPS. Depois de uma observação nova, confira que o cursor passou ao dispositivo e inode do sucessor e que a fila foi drenada. Com as unidades novamente paradas, arquive o selado em armazenamento com retenção própria, verifique e sincronize a cópia antes de remover o segmento local. Retome as unidades e confirme as métricas. O comando de rotação a quente do OpenSIPS reabre arquivos em uso. Este procedimento usa a parada coordenada e mantém a rotação global do módulo desativada. [OpenSIPS 3.6 event_flatstore](https://docs.opensips.org/manual/3-6/modules/event_flatstore/)

Na Lightsail, o lote `~/luminor-lab/packages/p7-routing-ops-23607c9/rotation-v2` usou um filesystem temporário de 4 MiB para o Trace e o journal comercial em outro dispositivo. O failover real retornou SIP 503 → 200, seguido de BYE 200. A API devolveu 401 sem credencial. Durante a falha de leitura do Trace, ambos os jobs permaneceram em `up=1` por três scrapes consecutivos de um segundo. O replay do Trace passou de 1 para 0 e voltou a 1 após restaurar o acesso, com incremento do contador de passagens bloqueadas observado pelo Prometheus. A rotação com escritor parado reentregou uma tentativa já registrada no sucessor. O cursor avançou ao novo inode e a fila drenou sem falhas de entrega. O espaço retido pelo journal caiu de 583 para 195 bytes após o arquivamento. O journal comercial manteve os mesmos 1.613 bytes, e o PostgreSQL conservou sete eventos CDR, uma sessão e duas tentativas. O snapshot do host conferiu, a fila foi liberada e o Alpha respondeu HTTP 200.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `475ddb2b4be8fe5f1837b0ea9286cdaecdfc0ac5528cbeb6fa6208901540428b` |
| `bundle.tar` | `bf44593eee65c5954d66149d8a7ee32bb5c8511c8a43ba686d237b228fdb4e20` |
| `verified/routing-journal-scrape.json` | `8789ff75283ac60470bae85afbd96eec0a6cc31e7151053a2dc54921f0f16305` |
| `verified/calls/call.pcap` | `f6e234eaedc09256d7ffcd7b592c3e8d49d402a6f11b628e8b0d9afa7541962a` |

O lote `~/luminor-lab/packages/p7-routing-ops-23607c9/cdr-intake-v1` também originou uma chamada nova durante a falha. No journal isolado, a alteração de modo de 0640 para 0600 preservou a escrita pelo OpenSIPS e impediu o leitor de aceitar o arquivo. O segundo failover retornou SIP 503 → 200 e BYE 200. Durante a falha, ambos os jobs do Prometheus tiveram três amostras consecutivas com `up=1`. O PostgreSQL passou de sete para 14 eventos comerciais e de uma para duas sessões, enquanto a projeção de Routing Trace ficou em duas tentativas. Depois de restaurar o modo, as duas observações acumuladas elevaram o total para quatro. A rotação posterior manteve 14 eventos, duas sessões comerciais e quatro tentativas, com fila drenada. O RTPengine retornou zero sessões ao final da segunda chamada. O snapshot conferiu, a fila foi liberada e o Alpha respondeu HTTP 200.

| Evidência da segunda chamada | SHA-256 |
| --- | --- |
| `source.tar` | `89a3e2d93134f235f7d58957889e080ab3fff5d6b6625aba141d109dc38a0d90` |
| `bundle.tar` | `4b7b480b907022196174c4ee6b46b3e541241e809a7f8e62fb74c60bb3ed869b` |
| `verified/routing-journal-scrape.json` | `a01d301f6f2cbf461af444d304cd3e8bce969c011cfd534f11e83522fceb7641` |
| `verified/calls-during-routing-fault/call.pcap` | `35da78462311791b1aa426a7a5e96982fb9a3c62d60b7951863f72e7aa0f24df` |

Revisão independente, `go vet ./...`, `go test -race ./...`, sete regressões Python e as provas na Lightsail sustentam QG1, QG2, QG3, QG5, QG6, QG8, QG9 e QG10 neste recorte. QG4 fica fora da alteração em Go, no compilador de configuração e no roteiro de teste. QG7 para coleta contínua e a retenção em volume persistente seguem pendentes.

##### Rotação com OpenSIPS ativo

O importador trata `<journal>.pending` como uma troca em andamento. Abre o ativo antes de verificar o marcador e pausa a importação desse journal, inclusive com cursor ausente. O journal comercial e a entrega dos eventos já enfileirados seguem seus ciclos. Durante a troca, as métricas do Trace incluem espaço ativo e em transição, com `replay_up=0`. O importador volta a ler pelo predecessor imutável quando ele passa a `.sealed`. Depois de alcançar o sucessor, o segmento selado contribui para bytes retidos e os bytes pendentes passam a refletir apenas o ativo. Os testes Go verificaram cursor existente, cursor ausente, ordem de leitura e a métrica depois da troca.

A prova usa `LUMINOR_LAB_ROUTING_OPERATIONS=live` na suíte CDR isolada. Cria o arquivo `.pending` com os mesmos UID, GID e modo do journal, sincroniza os dados e o diretório e troca os nomes atomicamente no mesmo filesystem. O comando `evi_flat_rotate` passa por um socket Unix MI privado. A resposta confirma o pedido. O ensaio só publica `.sealed` depois de verificar os PIDs do OpenSIPS e a ausência de descritores no inode anterior. Se houver falha na reabertura, os dois arquivos precisam permanecer preservados até confirmar a retirada dos escritores. O ensaio usa um worker UDP para reproduzir a escrita tardia no mesmo processo. Retenção em volume persistente e rotação sob carga com vários workers ainda exigem validação antes de um procedimento persistente. [OpenSIPS 3.6 event_flatstore](https://docs.opensips.org/manual/3-6/modules/event_flatstore/)

Na Lightsail, o lote `~/luminor-lab/packages/p7-routing-active-6bc30cd/v3` gerou uma chamada antes da troca, outra entre a troca e o MI e uma terceira após o selamento. As três passaram pelo failover 503 → 200 e BYE 200. A chamada intermediária acrescentou dois registros ao predecessor. Após o MI, todos os descritores do inode anterior foram liberados sem trocar os PIDs observados. O spool manteve a mesma invocação, importou o selado e chegou ao offset 388 no novo inode, sem bytes pendentes. Os oito registros do selado e os dois do sucessor conferiram com as identidades, destinos e códigos de retry no PostgreSQL. O banco terminou com 35 CDRs, cinco sessões e dez tentativas. Durante a pausa do Trace, o replay comercial permaneceu saudável. A série do Prometheus mostrou quatro scrapes CDR e cinco do Trace com `up=1` durante a janela observada. Ao final, houve zero sessões RTP, snapshots iguais, namespace removido, fila liberada e Alpha HTTP 200.

Na primeira execução, um worker que ainda não tinha aberto o journal passou a escrever no sucessor antes do MI. A fixture seguinte fixou a chamada no worker que já mantinha o descritor anterior. A segunda execução confirmou a escrita tardia e identificou que o MI usa um socket distinto para responder. O cliente final aceitou a resposta por datagrama Unix e verificou UID e PID do remetente.

O controle `coordinated-control` repetiu o procedimento anterior com o mesmo spool novo. O relatório de scrapes e retenção reproduziu o SHA-256 `a01d301f6f2cbf461af444d304cd3e8bce969c011cfd534f11e83522fceb7641` do lote coordenado. O importador passou `go vet` e os testes com detector de corrida em Docker offline.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `90b0c7bf8b56b917f573ab057c6dd5c73ede81b46befccdf48b732c61a1ac690` |
| `bundle.tar` | `f4ae3da071805600a1839f329dbb926de90d981b08103ec347abe36d6608ba1e` |
| `verified/routing-journal-scrape.json` | `53f1a74e13740c8abec3cdb58c8f14f596f4dd8303007258913307333a4b4636` |
| `verified/live-rotation/events.sealed` | `613045908e7a580e0e0691160365e7bec5ea9b71e35db6dd3a8bd6272cf13616` |
| `verified/live-rotation/events.active` | `47ef28071b06abd300d195a4f4927e83a6424ada9e202f654910a2c0ef46ad78` |
| `verified/live-rotation/call.pcap` | `eacf60e6170ff70f974d9666bb99ef4b4c36fc5390deb055352c0dde55ba3dc6` |

##### Retomada após interrupção do controlador

O modo `LUMINOR_LAB_ROUTING_OPERATIONS=recover` usa a mesma suíte com um diretório privado no filesystem de disco da Lightsail. O arquivo novo recebe proprietário, grupo e permissões antes de ser publicado como `.next`. Um manifesto sincronizado registra o dispositivo e inode do ativo e do sucessor, além da identidade de início do escritor. O controlador usa lock exclusivo por journal e reconcilia os nomes por identidade. Os estados aceitos cobrem o sucessor preparado, `.pending` antes e depois da troca e o predecessor publicado como `.sealed`. A retomada conserva os dois arquivos se os inodes divergirem ou se o predecessor terminar com registro incompleto. Depois da troca, pode repetir o MI com um socket de cliente exclusivo. Só publica o selo após a barreira dos descritores e a sincronização do predecessor.

O lote `~/luminor-lab/packages/p7-routing-recovery-f8e3327/v2` registrou seis saídas `-9`, com um subprocesso retomando de cada checkpoint seguinte na mesma rotação. Os cortes ocorreram após publicar o manifesto, após publicar `.pending`, após trocar os nomes, depois de enviar o MI sem esperar a resposta, depois de receber o MI e confirmar a liberação dos descritores, e após o selo. Uma chamada completou com duas tentativas escritas no predecessor após a troca. Outra escreveu duas no sucessor antes do selo, sem liberação antecipada do cursor. Uma terceira chamada confirmou a entrega após a retomada final. O spool chegou ao offset 776 do sucessor, e as 12 tentativas e seus fatos conferiram no PostgreSQL, com 42 CDRs e seis sessões. O OpenSIPS conservou os mesmos PIDs e o spool conservou a mesma invocação. Ambos os jobs do Prometheus tiveram oito amostras `up=1` na janela de rotação. A fila foi liberada, os snapshots do host conferiram, o namespace foi removido e o Alpha respondeu HTTP 200.

Três regressões Docker offline cobriram lock exclusivo, rejeição de inode inesperado e de registro parcial, reaproveitamento de sucessor em preparação e retomada após o selo. O lote `live-control` repetiu a rotação em tmpfs com as mesmas contagens da prova anterior e o relatório SHA-256 `1a3ffd634c7f5a27ec1f18f5b59599d532440d45579a18b4e72de97b32c77cfe`. O ensaio comprova interrupção do controlador em ext4 com o OpenSIPS e o spool ativos. Reinício da VM, perda de energia, ciclo de retenção e homologação de carga continuam pendentes.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `8c29c8508c71536e5fda86976ee1d0c1888032e9d639427d020613490fee82a1` |
| `bundle.tar` | `f4ae3da071805600a1839f329dbb926de90d981b08103ec347abe36d6608ba1e` |
| `verified/routing-journal-scrape.json` | `ee9044e3a18025d508ba8abfe2f8a53c1c8324779a4ee889ed0e5039f5b3a5ad` |
| `verified/live-rotation/handoff.json` | `549e6c2dff9fa4be34c8a6381b3dea6542619b514758bd9d9340dfd425e198b2` |
| `verified/live-rotation/events.sealed` | `85e97ba2f6e88271f5c51908d0f7030d52e8646b6dda0af5a762dd319cbb9569` |
| `verified/live-rotation/events.active` | `5920c2404e110822269475c28e32313031c0cef6f9fafa5dae658931f3204d3f` |
| `verified/live-rotation/call.pcap` | `440489e8d3fe29dd44689abada839e07ccc3c37ce2d0cf7da9bada7fded3b4c5` |

##### Arquivamento após o checkpoint e segunda rotação

O modo `LUMINOR_LAB_ROUTING_OPERATIONS=retain` executa duas rotações no mesmo journal em ext4. O arquivador usa o lock da rotação e exige que o checkpoint identifique o sucessor, com offset válido. Sincroniza o diretório do cursor e publica uma cópia e um recibo com tamanho e SHA-256, usando o UUID da rotação e nomes livres de sobrescrita. Valida os dois artefatos e sincroniza o destino antes de remover `.sealed`. Só remove o manifesto do journal depois de sincronizar essa remoção. Se o predecessor já tiver sido removido e o arquivo ou o recibo estiver ausente ou divergente, preserva o manifesto. Uma requisição atrasada consulta o recibo do próprio UUID e conserva o selo do ciclo atual.

O lote `~/luminor-lab/packages/p7-routing-retention-dfa3dbf/v2` recusou um checkpoint controlado que ainda identificava o predecessor. Na primeira rotação, o arquivador foi interrompido por `SIGKILL` após publicar a cópia, após publicar o recibo e após remover o selo. Os três subprocessos saíram com `-9` e a retomada concluiu cada etapa preservando os bytes. A segunda rotação reutilizou um inode do primeiro ciclo, com UUID próprio. Uma requisição atrasada do primeiro arquivamento preservou o segundo selo. Os dois arquivos e o journal ativo conferiram com as identidades, próximos saltos e códigos de retry das 14 tentativas no PostgreSQL. O banco terminou com 49 CDRs e sete sessões. O cursor chegou ao offset 388 no último ativo.

OpenSIPS e spool conservaram os mesmos processos e ambos os jobs Prometheus tiveram 11 amostras `up=1` na janela observada. Os bytes retidos no journal vivo passaram de 2.328 para 776 após o primeiro arquivamento e para 388 após o segundo. Os arquivos permaneceram no mesmo volume. A suíte verificou o espaço lógico do journal e a integridade dos arquivos retidos. Cinco testes Docker offline cobriram também arquivo ausente após remover o selo, recibo de UUID anterior e corrupção da cópia. O snapshot do host conferiu, a fila foi liberada e o Alpha respondeu HTTP 200. Expiração automática, destino persistente dedicado, recuperação após perda de energia e desempenho em bancada continuam pendentes.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `2fa26187acbc7547f4b4474e14968e76fb938abe34cf8a902cd771d6634582e8` |
| `bundle.tar` | `f4ae3da071805600a1839f329dbb926de90d981b08103ec347abe36d6608ba1e` |
| `verified/routing-journal-scrape.json` | `b3485296cbbfd5031e1b3099acf4dde6aef2af1a290c84693a7cf41cd22790ab` |
| Primeiro arquivo r1 | `3f815bb5dbb58addb6a1a43d7d50e413cc9d5056a0fb51ceb9fb060da3c31151` |
| Segundo arquivo r1 | `fa9c5922a832c7bcd39a43753476eb0c0364e31247f474528d9d779f1a3d07aa` |
| Primeiro recibo | `f72515b0ce2d4fc36b8216d82d3eae354d5806f4dc39053e9957cac83935eda3` |
| Segundo recibo | `f42a12eea53aa592fadbb89400bd53dcc69259806a1985b778dedcbad45de5b7` |
| Ativo final | `cd956002128908c400104ba54226c497123b2fccd662dec8acad6594deada43b` |
| PCAP | `908706a9efa94e517a606911a291e619ae7004fcbb09aeba50dd1bcca769ca8b` |

##### Expiração em filesystem de arquivo separado

O executor de retenção registra o horário do arquivamento no recibo e preserva recibos legados sem data. A varredura usa o mesmo lock do journal, preserva o UUID da rotação ativa e inclui o limite de idade no corte. Para um arquivo vencido, confere o tamanho e SHA-256, promove o recibo a `.expired.json` sem sobrescrever e sincroniza o diretório antes de remover os dados. Uma retomada conserva a decisão de expiração, verifica os dados se ainda existirem e sincroniza a remoção. Uma solicitação atrasada do arquivador recebe a indicação de expiração para aquele UUID.

O lote `~/luminor-lab/packages/p7-routing-expiry-a4eb8d4/v3` executou `LUMINOR_LAB_ROUTING_OPERATIONS=expire`. O destino foi uma imagem ext4 de 32 MiB no SSD existente da Lightsail, montada por loop em namespace privado. O relógio da fixture simulou uma hora de retenção. A primeira cópia foi preservada até um nanossegundo antes do limite, expirada no limite e ficou com o recibo de expiração. A segunda cópia permaneceu íntegra. O controlador saiu com `-9` após promover o recibo e novamente após o unlink, antes da sincronização. A retomada confirmou a remoção e liberou 2.048 bytes de blocos dentro da imagem ext4.

O spool manteve o cursor durante a expiração. Um novo failover 503 → 200 com BYE 200 depois da varredura levou o PostgreSQL a 56 CDRs, oito sessões e 16 tentativas conferidas. Os dois scrapes permaneceram em `up=1` em 11 amostras da janela. O contraste offline cobriu idade exata, UUID ativo protegido, corrupção de dados e tombstone inválido. O primeiro lote ajustou a asserção de diretório inicial para considerar `lost+found`. Na execução final, `e2fsck -fn` aprovou a imagem desmontada. Nenhum dispositivo loop permaneceu associado, o namespace foi removido, a fila foi liberada e o Alpha respondeu HTTP 200.

Este ensaio comprova o comportamento da política em filesystem separado no laboratório. A agenda opt-in passou no systemd com dois volumes ext4 em QEMU. A retenção opt-in dos recibos passou no systemd com volumes ext4 em QEMU. Um destino de produção dedicado e a prova sob carga continuam pendentes. [Prazo dos recibos](../installation/sip-ladder.md#prazo-dos-recibos-de-expiração-do-routing-trace) [Agenda do Routing Trace](../installation/sip-ladder.md#expiração-agendada-do-arquivo-de-routing-trace)

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `c84997a0133af696b9634f3b4303ac8d6f84fa8aa840d6db5065df70abd34b37` |
| `bundle.tar` | `f4ae3da071805600a1839f329dbb926de90d981b08103ec347abe36d6608ba1e` |
| `verified/routing-journal-scrape.json` | `0ccf2820bd7be28c6d93df3783df502e684cd97bcd73724d470450a71c32edac` |
| `verified/live-rotation/archive.ext4` | `465bb19a2e17be04de3612f1912eb84e8fd830c32578b6df6640f176fa0fa502` |
| `verified/live-rotation/events.active` | `f7e30fc3a80dae1a7d1a46ecd5a6967d7a2f613576ccbf79f8d312f7ac0e09f2` |
| `verified/live-rotation/call.pcap` | `e3222bd813b02a626d8d0f749b126634339b7ee7d3142bcb32a3926889dc9fc8` |

##### Custo da varredura de recibos de expiração

A revisão identificou uma sincronização de diretório por recibo legado cujo payload já havia sido removido. O controlador agora confirma essas ausências com um único checkpoint por rodada sob o lock. Os checkpoints da remoção de payload, da publicação do carimbo e do descarte do recibo continuam na ordem anterior. Quando a política permite descartar recibos, a sincronização inicial também confirma um unlink interrompido em diretório vazio.

Em 15/12/2026, o contêiner Debian offline executou oito blocos ABBAABBA para 4.096 tombstones válidos sem payload, com o prazo opcional de recibos desabilitado. O baseline fa5ebbe e o candidato varreram o mesmo diretório em overlayfs nas CPUs 4 e 6. A mediana de parede passou de 943,877 ms para 609,108 ms. As medianas de CPU foram 581,163 e 598,470 ms e o tempo de CPU variou entre blocos. Os recibos mantiveram o mesmo inventário, com SHA-256 05974035207ea5bfce51d4b31f703c9f4c410d9521a683af8eff7678e80de905.

A contagem no limite da função passou de 4.096 fsync para uma em cada bloco. Um controle separado com strace 6.13 contou 20.480 chamadas fsync no baseline e cinco no candidato, considerando uma passagem de aquecimento e quatro medidas por build. Nenhuma chamada retornou erro. A regressão simulou falha do checkpoint inicial e confirmou que os recibos mantiveram as mesmas entradas e bytes. Passaram 13 testes de componente, 97 testes Python do laboratório e a revisão independente. O ensaio mede o custo da varredura de recibos sem payload. A capacidade sob carga sustentada com gerador independente e armazenamento dedicado permanece aberta no QG7.

Evidências em .worktrees/p7-expiry-qg7/. SHA-256 da comparação 4c4cef0a818b0155629335323c2df180ffd52d5f6ba5a258bcfe9c842e3e7d4e, strace do baseline 5c7b4ee3de484dcec3122b6991a01b194013d9666a81f1c47eae0c6a17392807 e do candidato 35d9c442ea86eeac353c52e0bb417d7293a9980f8240e70016b21cd3dc9c45a5.

##### Coexistência da retenção com RTP e coleta

Em 15/12/2026, o Debian 13 offline em QEMU executou o pacote 0.1.1~p7sweepqg7 com ext4 dedicado aos journals e arquivos. O OpenSIPS e o RTPengine atenderam em namespace isolado, e o perfil Standard projetou os eventos no spool e PostgreSQL reais. A série ABBA usou duas chamadas por bloco, com intervalos de lançamento entre 19,688 e 19,773 s. Os blocos A deixaram os timers parados. Cada bloco B acionou CDR na primeira chamada e Routing Trace na segunda. Cada varredura expirou 24 arquivos sintéticos e descartou 16 recibos.

As oito chamadas preservaram 400 pacotes PCMA por ponta, sem amostras perdidas ou duplicadas. A análise confirmou oito segundos de áudio com tons de 880 e 440 Hz, zero sessões RTPengine residuais e snapshots iguais de serviços, perfis e rede. O PostgreSQL registrou oito sessões, oito tentativas e 40 marcos. Os journals continham 40 registros CDR e oito Routing Trace.

A conversão dos tempos ExecMain por âncoras monotônicas e realtime teve incerteza de até 4,004 ms. Os quatro processos iniciaram entre o primeiro e o último RTP em ambas as pernas. Nas interseções garantidas das quatro execuções houve 223/223, 200/200, 220/220 e 222/221 pacotes por ponta. As durações das varreduras variaram de 4,001 a 4,735 s. A sonda amostrou os dois endpoints compatíveis com Prometheus no socket Unix do spool. Foram 368 pares HTTP 200 com replay_up=1, dos quais 32 dentro da execução comprovada das unidades. O maior intervalo entre pares foi de 1.002,057 ms.

A mediana de estabelecimento foi de 87,431 ms no controle e 91,577 ms com varredura programada depois do estabelecimento. A mediana dos maiores intervalos RTP por chamada foi de 49,749 ms em A e 71,801 ms em B. São dados descritivos com quatro chamadas por grupo. O ensaio comprova coexistência funcional na carga fixa, com homologação de capacidade QG7 ainda pendente.

A primeira tentativa parou por atraso na preparação da chamada. Mover a análise de PCAP para depois da coleta corrigiu a cadência, mas a unidade foi descarregada antes de registrar os horários ExecMain da segunda tentativa. Na terceira, a leitura pelos serviços D-Bus falhou no guest. A prova final manteve a unidade até consultar o systemd pelo socket privado e capturou âncoras de relógio em cada intervalo. A análise foi executada fora do guest, no mesmo contêiner Debian offline.

As evidências finais estão em .worktrees/p7-archive-retention-coexistence-vm-clock/evidence/result/. SHA-256 de comparison.json 84a07dd435fe823ffdfe720c27744e55ff7578d7b28faa3630dc8fbb2edc0ebf, telemetria c17b809c0c967af8dcf958c1cf8ca84fe7018705092f4dd14bd6d77bfdc73cd4 e status 43e4d546f158306c7b4279b746929ab7fb07612614edfad7a015b3076769b897. PCAP B1/1 b9496521703e8ef13ad47c340306f27ae583c278d060494de44e267cfc456535.

##### Retenção em carga mista sustentada

Em 15/12/2026, o Docker Debian offline executou uma série ABBA de 60 s por bloco, com 4 CPS em PCMA e 4 CPS em PCMA–G.729. O perfil Standard usou CDR v2 e EVI em lote. O SBC ficou nas CPUs 20 e 22, o gerador SIPp 3.8.0 nas CPUs 26 e 28 e o PostgreSQL 17.12 na CPU 24. O gerador compartilhou o loopback do namespace privado do SBC e o PostgreSQL usou socket Unix com durabilidade ativa. Os journals, o estado e o banco usaram volumes Linux, com statfs da família ext. O bind Windows recebeu os artefatos.

O roteiro prepara o mesmo inventário sintético em A e B: 128 payloads de 32 KiB e 64 recibos concluídos por fluxo. A opção --retention-fixture sweep inicia um subprocesso de varredura cerca de 15 s depois de observar mídia ativa. A opção control prepara os mesmos arquivos e mantém o controle sem varredura. O subprocesso usa a rotina de retenção do produto sobre o diretório de fixture e entra na CPU agregada do SBC. Os timers e as guardas de montagem já foram verificados no ensaio em QEMU.

| Bloco | p95 SIP PCMA | p95 SIP PCMA–G.729 | CPU agregada do SBC |
| --- | ---: | ---: | ---: |
| A1 | 5,301 ms | 5,406 ms | 21,467 s |
| B1 | 5,002 ms | 5,146 ms | 21,992 s |
| B2 | 4,821 ms | 5,154 ms | 21,623 s |
| A2 | 5,225 ms | 5,158 ms | 20,781 s |

Os quatro blocos completaram 1.920 chamadas e 3.840 fluxos RTP, com tons verificados, zero duplicatas, zero falhas SIPp e zero sessões RTPengine residuais. O PostgreSQL reconciliou 9.600 marcos CDR, 1.920 sessões e 1.920 tentativas. A coleta projetou de 2.366 a 2.376 marcos enquanto havia mídia ativa em cada bloco. A CPU agregada passou de 42,248 s em A para 43,615 s em B, diferença observada de 3,24%. Os dois blocos por condição e a carga fixa limitam a interpretação da diferença.

O verificador inspect-archive-sweep-window.py confere o SHA-256 do PCAP e cruza as janelas do processo com SIP e RTP. As quatro varreduras duraram de 1,408 a 1,610 s. Dentro de cada janela, o PCAP registrou RTP nos dois sentidos nas quatro pontas e seis pares INVITE/200 de cada classe. Isso confirma 48 novos diálogos atendidos durante as varreduras. O controle de supervisão aceitou a saída zero do subprocesso de execução única e rejeitou a saída antecipada de um daemon. Passaram as 97 regressões Python do laboratório.

A série usa gerador no mesmo host, em CPUs separadas. A medição de capacidade com gerador externo e armazenamento de referência segue pendente. A revisão automática recusou a transferência do bundle e a execução na Hostinger antes de qualquer envio, por falta de autorização explícita de destino e exportação. O pré-inventário não confirmou um enlace UDP privado ativo entre os dois hosts.

Evidências em .worktrees/p7-retention-local-abba/run-20261215-145845/. SHA-256 de lifecycle-summary.json 43c3def30a7af87666a48c24a561e141af266f36c95caefe46f830e8480a1899, block-exits.json 8b2574f9c39523d6d817b40d0a4afef7db03e5b70020042105083061c071072e e das janelas B1/B2 5dabe71b59dc477ba1df97b399cacba0f23d0bcd22e9cbb920703ca0bb2784e6 e a491597a42a23cb66a3923808c5eb946191cb55c6931fb9f153f3d47258a42da. A transcrição da revisão automática está em .worktrees/p7-retention-local-abba/hostinger-auto-review.txt.

#### Recusas de admissão antes do B2BUA

O compilador aceita `--routing-trace-admission` com `--routing-trace` e um `--routing-trace-journal` explícito. Ele registra a decisão local após a tentativa de resposta 503 nas recusas por taxa e reserva que já usam uma transação TM, antes de alocar mídia ou criar o diálogo B2BUA. O registro identifica nó, geração e digest da transação, junto com tronco de ingresso, rota, grupo quando presente, política, escopo e causa observada. O primeiro retorno de erro da reserva também pode representar falha interna e aparece como `reservation_denied`. Os retornos que identificam saturação em outro slot registram `quota_exhausted`. Uma negativa do limitador de taxa aparece como `check_denied`. A resposta original permanece a evidência local, e o PCAP comprova sua transmissão no ensaio. [OpenSIPS 3.6 TM](https://docs.opensips.org/manual/3-6/modules/tm/#t_newtran)

O evento `a1` é projetado em `luminor.routing_admission`. A API exige `siptrace:read` em `GET /api/v1/call-intelligence/routing-admissions`, com parâmetros `from` e `to` em RFC 3339 e filtro `node` opcional. Ela usa o mesmo limite de 31 dias da busca de chamadas, retorna até 64 decisões mais recentes e indica truncamento. Recusas pré-B2BUA não criam tentativas de egresso, CDRs ou sessões comerciais.

No console, pesquise um período em **Call Intelligence** e abra **Consultar recusas do período**. O painel consulta a API sob demanda e mostra horário, nó, entrada, rota, política, escopo, motivo e resposta SIP. Usa o período e o nó da busca, enquanto o filtro de código SIP final vale para a lista de chamadas. A tela distingue quota atingida de reserva recusada com causa indeterminada. Em resultado truncado, sinaliza as 64 recusas mais recentes e permite refinar o período pela pesquisa existente.

O build React com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=1` passou 32 testes Playwright no Chrome, com respostas de teste da API. O ensaio opt-in do SIP Ladder com backend real ficou fora desse lote. O novo caso verificou abertura sob demanda, parâmetros, consulta vazia, HTTP 403, truncamento e o rótulo de resposta SIP local. A revisão independente confirmou a separação entre os dados de admissão e a busca comercial. O JavaScript da build testada, `index-CqxsZA9o.js`, tem SHA-256 `f65b58ff0a2af183f43f5d103959627ea17a99e9d0408f4a16fa40d398924852`.

O lote `~/luminor-lab/packages/p7-routing-admission-4f41bda/browser-v3` serviu a build do console com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=0` pela API descartável, na fila exclusiva da Lightsail. O Chrome local entrou por túnel SSH ligado a um socket Unix de modo 0600 pertencente ao usuário do SSH. A conta de teste foi criada no PostgreSQL descartável. O login retornou 200, a tela exibiu seis decisões reais, duas de cada causa, e o logout retornou 204. O mesmo token obteve 200 antes e 401 depois do logout. A ponte, o diretório temporário e o namespace foram removidos. O snapshot conferiu e o Alpha persistente respondeu HTTP 200. A primeira tentativa que enviou a senha sintética com CRLF foi rejeitada antes de criar a ponte. A execução aprovada usou LF.

Para repetir, inclua `web/index.html`, `web/assets/` e `bin/luminor-admin-bootstrap` no bundle da suíte CDR. Execute com `LUMINOR_LAB_ADMISSION_BROWSER=1` junto às opções da matriz de admissão, passando pela entrada padrão uma senha descartável de 48 caracteres hexadecimais terminada em LF. A suíte imprime `BROWSER_SOCKET` quando o socket fica disponível. Use `ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:<porta-local>:<socket-da-suíte> luminor-sbc-lab` em um segundo processo. Execute `node lab/verify-routing-admission-browser.cjs <porta-local>` com a mesma senha pela entrada padrão. Envie `PASS` à suíte apenas após a saída bem-sucedida do verificador do Chrome. Encerre o túnel depois do teste.

| Evidência do navegador com backend real | SHA-256 |
| --- | --- |
| `source.tar` | `33a95b861ec65cfd3b69dac09e64cd33cdac6a9636e9b9c95cb114d9f4befc69` |
| `bundle.tar` | `16e300ec76e7debd56fedb00ad2a1cf3eff4176b768746793ce5badb65eaf021` |
| `web.tar` | `b9645c25e2d00ded4ab36670354275f2a33535ccfc202d2bb364c451f52cb559` |
| `verified/admission/admissions.json` | `52400a820fc2a55e345a18f139afd488d053e4c9712a95b8f490c433231a6c83` |

Na implantação, aplique a migração `00014` e atualize o coletor antes de ativar a opção no OpenSIPS. Use um caminho novo para o journal com `a1` e preserve a pasta e o segmento da versão anterior. Para voltar ao coletor anterior, pare o gravador, aguarde a drenagem pelo coletor atualizado, arquive o journal misto e reative apenas a configuração `r1` com seu caminho e cursor compatíveis. O coletor anterior interrompe o replay quando encontra `a1`.

Na Lightsail, o lote `~/luminor-lab/packages/p7-routing-admission-4f41bda/quota-v3` iniciou com a regressão de failover SIP 503 → 200. O segundo perfil tinha duas vagas no tronco e uma no grupo. Uma chamada ocupou a vaga do grupo. Dois outros INVITEs e suas retransmissões antes do ACK receberam quatro respostas 503 no total. O PCAP mostrou apenas dois INVITEs de saída nessa etapa, da primeira chamada admitida e da readmissão após o BYE. O RTPengine preservou a primeira sessão durante as recusas e terminou vazio. PostgreSQL manteve três sessões comerciais e quatro tentativas de egresso no lote completo. A API devolveu 401 anônimo, 403 para viewer, 400 para cursor fora do contrato e duas decisões para o operador. Os digests TM foram distintos. A reimportação integral do journal misto manteve a resposta da API byte a byte.

O primeiro lote passou o failover, mas o parser padrão da VM recusou o perfil com CAC local, pois o módulo instalado não tinha `local_session_buckets` e `b2b_reserve_session`. Os lotes seguintes usaram os módulos lab23 previamente validados, copiados apenas para o diretório temporário do ensaio. O snapshot do host conferiu, a fila foi liberada e o Alpha respondeu HTTP 200.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `7254279c8863cd513dd4f6c77863ae61c40fd42eb8c2357e6a74d7694e2a2889` |
| `bundle.tar` | `e209164c9311e8b95686d678054c4687891469dedf263ccc59185e8f480ed934` |
| `verified/admission/call.pcap` | `05855fb05c68424469d3ce6ecc606c3d48559eb2ce0144a099c7563cb5f6583f` |
| `verified/admission/admissions.json` | `f2c30a6545e38be3a2df3090e3168942612cd21c33c7fec5c7dff320fb354840` |
| `verified/admission-modules.sha256` | `5c9013f3aa0d453684b9c5975457fc6010ee6cdced12fc24b6912606cda5f83f` |

O lote `~/luminor-lab/packages/p7-routing-admission-4f41bda/admission-matrix-v1` repetiu a quota de grupo e acrescentou dois perfis. O primeiro tinha uma vaga no tronco e duas no grupo e classificou a recusa como `reservation_denied` em `trunk`. O segundo usava taxa global de uma chamada por segundo e registrou `check_denied` em `global`. Em cada cenário, o PCAP confirmou seis INVITEs no ingresso, quatro respostas 503 e dois INVITEs no egresso, das chamadas admitidas antes e depois das recusas. A readmissão por taxa também aguardou a janela vencer. O RTPengine preservou a sessão ativa durante a recusa e ficou vazio ao final de cada perfil. As três projeções somaram seis decisões distintas, oito tentativas de egresso e sete sessões comerciais, incluindo a regressão inicial de failover. A API devolveu as mesmas decisões após o replay misto. O snapshot conferiu, a fila foi liberada e o Alpha respondeu HTTP 200.

| Evidência do lote completo | SHA-256 |
| --- | --- |
| `source.tar` | `dc45e8493c5981b3dc1631a50bf42add21d05ea1b795bceee19338f7650ea621` |
| `bundle.tar` | `f88330ecc2833fcb9aa541ae4abb6d7fd7b71f5762cce3057242aeba47636770` |
| `verified/admission/call.pcap` | `65b5e6d094dfde89f09baa826b0f91c6dccdcacb9ce570869a4640b02788fb5f` |
| `verified/admission-first-slot/call.pcap` | `9a947a900ca9526f44bbce162b230ac5e83b8edd1d96079d6c93ced064894457` |
| `verified/admission-rate/call.pcap` | `bb955cca926ac01d2b778e1a39db53797469fb7c9136b537563cf45a748d9d34` |
| `verified/admission/admissions.json` | `f591bcc3acca036ba98cdf9942c2781e5eafc174d56ca160b529b4063a04f755` |

Passaram `go vet ./...`, `go test -race ./...`, 15 testes dos compiladores e a inclusão do template no pacote Debian. A revisão independente confirmou a saída idêntica no perfil de referência com a opção desligada. QG1, QG2, QG3, QG5, QG6, QG8, QG9 e QG10 têm evidência para os cenários de admissão exercitados. QG4 fica fora da alteração, que reutiliza os módulos sem patch C novo. QG7 continua pendente.

##### Opt-in de recusas no perfil Standard com Routing Trace r2

O campo JSON `observability.routing_admission` aceita um booleano. O valor `true` exige nível `standard` e `routing_journal_format: "r2"`. Ausência ou `false` conserva a emissão anterior. Em r2, editar o JSON do perfil altera seu SHA de procedência, mesmo quando a emissão é igual.

O compilador reutiliza o evento a1 para negativas de taxa e reserva antes do B2BUA e vincula a subscrição ao mesmo journal das tentativas r2. O instalador e a publicação exigem o pacote de configuração com `X-Luminor-Routing-Admission: a1`. O launcher exige uma subscrição de admissão no caminho r2 canônico. Sem confirmação do leitor r2, a ativação mantém a telefonia e suprime as duas subscrições de Routing Trace. A decisão a1 continua acessível na consulta de recusas por período, identificada pelo digest da transação TM. A avaliação de quotas e o descarte de candidatos dentro de uma chamada admitida ainda exigem evidência por `logical_call`.

Antes de reinstalar um leitor sem a1 ou r2, drene com o leitor atual e preserve juntos o journal misto, a fila e o cursor. Use um journal r1 e seu cursor compatível no retorno. O dump PostgreSQL inclui `routing_admission`. A conferência explícita dessas linhas no backup e no replay da candidata continua pendente.

Passaram 25 testes de `test_cdr_event_compiler.py`, as suítes Go focadas de `config-deploy`, `cdrspool` e `routingtrace`, `go vet ./...`, a sintaxe Bash e os cinco controles do guardião AWK com artefatos compilados. Os controles verificaram subscrição válida, ausente, duplicada, divergente e sem guarda r2. A revisão independente passou no contrato e no diff. A prova no pacote instalado foi interrompida por `SIGBUS` no QEMU e erros de E/S no WSL. O detector de corrida em `cdrspool` também perdeu acesso a `/tmp`. A suíte Python ampla exige ambiente POSIX e a tentativa nesse Debian parou com o mesmo erro de E/S.

A evidência local está em `.worktrees/p7-defer7-offline-recovery/release-capture-gap-5bd5a8c5/routing-admission`. `awk-guard.log` tem SHA-256 `ac8296dfead471b1c09cd52673049fd158bda4b482008357d3b34033aef8845e` e `go-regressions.log` tem `203c1e580815ff9c0cd8bd5c44800f64b12e15d399212f603a0dd6426ff56fc3`. Após restaurar o laboratório, executar `unshare --mount --propagation private bash routing-admission-v2/run.sh` para confirmar quota ocupada, retransmissão, ausência de tentativa na recusa, readmissão e a consulta da API. Reempacotar e repetir a prova com o pacote final antes da homologação.

###### Prova funcional de quota e replay de a1 com r2

A cópia do VHDX do laboratório em `E:/Luminor_SBC-lab-recovery/ext4.vhdx` conferiu com o original antes de ser registrada como `LuminorP7Recovery`. SHA-256 da cópia antes do primeiro boot `05dd748a7fec2ca57df57226e20f5086d12f0becdc6f645c4c42c692b5d2cf6a`. O ext4 montou em leitura e escrita. Passaram os 124 testes Python no Debian, `go vet ./...` e o detector de corrida em `config-deploy`, `cdrspool` e `routingtrace`. Os logs em `routing-admission-recovery` têm SHA-256 `4e252a7e50866bdca0f25696a7f8b1548395fba1555290e39b52065c5123b055` (Python) e `55e87d8163bb8faa8a55f3d1c62e9f10226a7119ed1acca9a75a65844ee8556a` (Go).

A primeira execução recuperada provou o fail-open sem leitor e as quatro respostas 503 esperadas. O verificador encerrou com falha após esperar dois segundos pela remoção da mídia, apesar do comando NG `delete` confirmado e do prazo padrão de 30 segundos. O `runner.log` dessa tentativa tem SHA-256 `2e65bdff81558c31c08a040e2ff51c57b0ffdb95cdc5e8647b495d6c19916a19`.

A repetição via `unshare --mount --propagation private bash routing-admission-recovery-v2/run.sh` usou Debian 13 QEMU sem NIC, base `7275913d` e o compilador e launcher de `2b50ada4`. O teste manteve o perfil de mídia e esperou até 40 segundos pelo encerramento observado. O launcher anterior recusou o marcador novo e o atual recusou uma subscrição em journal diferente. Com o leitor r2 mascarado, o SIP ficou disponível e as duas subscrições foram suprimidas. Com o leitor ativo, o PCAP confirmou seis INVITEs de entrada, quatro respostas 503 para duas transações e dois INVITEs de saída das chamadas admitidas. As amostras da chamada mantida após as recusas e da readmissão entregaram oito pacotes RTP por direção. As sessões de mídia chegaram a zero após cerca de 30 segundos em cada chamada.

A API respondeu 401 à consulta anônima, retornou duas recusas com digests distintos e revogou a sessão após logout 204. PostgreSQL manteve duas sessões comerciais, duas tentativas r2 e duas recusas a1. Com OpenSIPS parado, o replay reconstruiu o cursor até o EOF, esvaziou a fila, conservou o hash do journal e devolveu o mesmo resultado da API.

O empacotador produziu um `.deb` de configuração de prova, SHA-256 `b7c5f777f05c6975412d0ef895c17fd9311fad3d3cbb5af31d222711bede7d67`. Em um namespace isolado, `verify-installer-preflight.sh` rejeitou o pacote antigo sem capacidade a1 e aceitou o novo com W2 diferido. O inventário dpkg anterior e posterior conferiu. O manifesto desse preflight tem SHA-256 `ef625a4c21195fcb59e273639589731deeeabb137480470d2a7d87133c3cc199`. O pacote de prova reutiliza a versão Debian original somente para exercitar o pareamento W2. A geração e o teste da candidata integral com nova versão coordenada continuam pendentes.

| Artefato no WSL em `/root/luminor-p7/candidate-capture-gap-5bd5a8c5-v2/routing-admission-trial-recovery-v2` | SHA-256 |
| --- | --- |
| `evidence.sha256` | `ce562fb72b105ffb0ae957057d3663fc90f8b27a54d3591c7043d348d8623eb2` |
| `harness.sha256` | `d081a03171b8923e1696396a7f8efbb80760ca3c90cba8d7ebe09904c2d9e08f` |
| `evidence/quota.pcap` | `84435cdadfd33007d5fd9bad3d4ec634c2c5a117984683a8e9b33447f729efa1` |
| `evidence/api.json` | `5df5b12c7083ddb9850217ac49e82ee0812e0718a53875a5d2dfa71c02cf6816` |
| `evidence/cursor-after-replay.json` | `175741a9f5a49148df42627e52135c55dc3000f750929e453a8ff71257b2467f` |

#### Rollback coordenado do Routing Trace

O lote `~/luminor-lab/packages/p7-routing-admission-4f41bda/rollback-v2` alternou o coletor atualizado, o coletor da prova anterior à admissão e o atualizado de novo. Os módulos OpenSIPS e o banco permaneceram os mesmos. Cada troca ocorreu com o gravador encerrado e o spool drenado. O procedimento preservou o journal misto e seu cursor, entregou ao coletor anterior um arquivo separado com registros `r1` e restaurou o par de journal e cursor original na retomada. O ensaio verificou o digest esperado do coletor anterior, o executável em execução e os cursores de ambos os fluxos no EOF com filas vazias.

Durante o rollback, uma nova chamada com failover SIP 503 → 200 e BYE 200 gerou sete CDRs e duas tentativas `r1`. Ao reativar o coletor atual, duas novas chamadas e duas recusas acrescentaram dez CDRs, duas tentativas e dois registros `a1`. As seis decisões anteriores retornaram com o mesmo conteúdo da API. As linhas existentes de CDR, sessões e tentativas permaneceram idênticas no PostgreSQL. Os arquivos preservaram os bytes anteriores, e o segmento legado ficou intacto na retomada do misto.

Para reproduzir, use o modo da matriz de admissão na fila exclusiva com `LUMINOR_LAB_ROUTING_ROLLBACK=1` e `LUMINOR_LAB_ROUTING_ROLLBACK_SHA256` igual ao digest do binário anterior aprovado. Inclua esse executável no bundle em `bin/luminor-cdr-spool-trace-rollback`. As duas versões usam o mesmo schema na prova. O snapshot do host conferiu, o namespace foi descartado, a fila foi liberada e o Alpha respondeu HTTP 200. Interrupção abrupta entre as operações de troca e rollback de schema continuam fora deste ensaio.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `df98b23c2888102d7681a599f8a3c5b873a0a6b0eb7deb51e3d0fdbbc8adfa80` |
| `bundle.tar` | `a5f60dc61d85b11ff5939d80e41a87d79b50c486aa3c5241d690fba1469f6e14` |
| `verified/routing-rollback.json` | `bb13c93f8a80cd2d7aa45c592c04394656e2c30cebfd60e25d0790a761dafb91` |
| `verified/trace-rollback-binaries.sha256` | `d3601d683dbbb5fd486390ec91d349dc42396bbdea31d8a75c86b895c315d4b4` |
| PCAP com coletor anterior | `1ea220505180b09633dc9a2c64775ced576daaf84263aa9fced75d95d2404b25` |
| PCAP após retomada | `d33cd258596c98b4e272c96b36187d8be09b720da867593526ed5451fce2d9b0` |

#### Descarte de INVITE sem rota

`--routing-trace-unmatched` requer `--routing-trace-admission` e um journal explícito. O compilador registra `a2` somente após o 404 do fallback de seleção para INVITE inicial com tronco autorizado e após a etapa de autenticação configurada. O registro guarda nó, geração, horário, tronco e causa. O digest combina o tronco, hashes de Call-ID, From-tag, branch e sent-by do primeiro Via e o CSeq. O journal guarda o digest e omite os campos SIP brutos, a rota e o grupo. INVITEs que falham nos controles de domínio ou origem ficam fora do a2. Pedidos sem os campos mínimos da chave continuam recebendo a resposta original. [Transformações Via no OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/script-tran/#via-branch)

Cada ocorrência observada recebe uma sequência durável no spool. O PostgreSQL reúne as retransmissões da mesma chave em uma decisão e conserva o horário da primeira ocorrência entregue. O leitor compara todos os demais fatos e rejeita divergências. A API de admissões mantém `siptrace:read` e devolve 404 como SIP local da decisão, sem campo de rota. O console mostra **Nenhuma rota correspondente**. Atualize o leitor primeiro e use um segmento explícito novo antes de ativar `a2`. Volte a um segmento compatível com o leitor anterior em um downgrade, preservando o segmento misto e seu cursor.

Na Lightsail, o lote `~/luminor-lab/packages/p7-routing-admission-4f41bda/unmatched-v2` enviou o mesmo Call-ID e CSeq em duas branches Via. Cada INVITE e sua retransmissão receberam 404. O PostgreSQL manteve duas decisões a partir de quatro ocorrências, e o replay integral devolveu as mesmas decisões e horários. O domínio incorreto recebeu 404 e o tronco não autorizado recebeu 403, ambos fora do journal. O PCAP confirmou zero INVITEs de egresso nesta etapa, sem sessão RTP nem CDR adicional. O snapshot do host conferiu, a fila exclusiva foi liberada e o Alpha respondeu HTTP 200.

Passaram `go vet ./...`, `go test -race ./...`, 16 testes dos compiladores e 32 testes Playwright com respostas de teste da API. O PostgreSQL offline comprovou a retenção da primeira observação entregue e a rejeição de fatos divergentes com o mesmo digest. O pacote Debian incluiu o template. A revisão independente comparou os artefatos CDR, r1 e a1 com a opção desligada e encontrou bytes idênticos ao checkpoint anterior. A execução remota comprovou os controles de domínio e origem por IP. QG7 continua pendente.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `0f290a0aa2e4dfd550b44b954714c362f8a1cc01df7a1d8f4f799a24a7a01ef5` |
| `bundle.tar` | `01ad0857b32875aef69dd0f8dbc4bf574ff1e56a650ea990828561aacf9d8edb` |
| `verified/unmatched/call.pcap` | `f92f6f2137580259b85ef446dde7b21d536b1b7ab186bcc3278aa119eafc8313` |
| `verified/unmatched/unmatched.json` | `b524cfef6e8190a00aee50910559a899a3559050d4760c7cd0d434f96522eb58` |

##### Rollback coordenado com descartes sem rota

O lote `~/luminor-lab/packages/p7-routing-admission-4f41bda/unmatched-rollback-v2` executou o [rollback coordenado](#rollback-coordenado-do-routing-trace) com `LUMINOR_LAB_ROUTING_UNMATCHED=1`. Antes da troca, o journal misto continha oito registros r1, seis a1 e quatro ocorrências a2, deduplicadas em duas decisões de descarte. Enquanto o coletor anterior importou uma chamada com failover 503 → 200 e BYE 200 no segmento r1, os bytes do journal misto e do cursor permaneceram iguais. O PostgreSQL e os oito resultados anteriores da API foram preservados.

Ao restaurar o coletor atual, as contagens de CDRs, sessões comerciais, tentativas e decisões passaram de 44/8/10/8 para 54/10/12/10. Novos descartes 404 produziram quatro ocorrências a2 e duas decisões, elevando o último total a 12. Essas decisões conferiram com o trecho recém-gravado do journal. Nesse passo, os registros comerciais ficaram iguais e o SIP de teste confirmou zero INVITEs de egresso e zero sessões RTP residuais. O namespace foi removido, a fila foi liberada, o snapshot do host conferiu e o Alpha respondeu HTTP 200. O primeiro ensaio parou por falta do caminho dos módulos CAC no ambiente de execução. A repetição usou os módulos lab23 já verificados.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `4c9fb513bd08cd3f3ae1d3fca2bf23b33193c66cccea453d896d8be00adb60e7` |
| `bundle.tar` | `872c8a1b0997c111f427eaab5fe1a4454ccbf915aae05bdc248f3e5105844797` |
| `verified/routing-rollback.json` | `0f8b381ad8ba99de75e3b4ea2e56b155d2755400feb41053bd6c3039c454d997` |
| `verified/routing-rollback/current-unmatched/call.pcap` | `deae16bb84961c80fdcdc8d1cc0c217c723881dc1f0af35483b63fa41d909e17` |

##### Autenticação Digest no descarte sem rota

O lote `~/luminor-lab/packages/p7-routing-admission-4f41bda/unmatched-digest-v3` configurou Digest SHA-256 no tronco de entrada e gerou uma credencial temporária. Foram observados três desafios 407 e outro 407 após uma tentativa com senha incorreta. Um processo iniciado sem o segredo respondeu 503. Só os dois INVITEs com credencial válida chegaram ao seletor e receberam 404. O cliente calculou o digest esperado de cada um, e a consulta autenticada retornou exatamente essas duas novas decisões a2. Os 37 eventos CDR, as sete sessões comerciais e as oito tentativas de egresso ficaram estáveis. O RTPengine terminou sem sessões.

Para repetir, ative `LUMINOR_LAB_ROUTING_UNMATCHED_DIGEST=1` junto aos modos de admissão e destino sem rota da suíte CDR. O capturador envia os pacotes por um FIFO privado ao TShark, que grava apenas IPs, método e status. Uma tentativa intermediária falhou ao tentar gravar a captura em diretório privado após a redução de privilégios do capturador. A execução aprovada usou o FIFO e removeu esse diretório. Os artefatos Digest ficaram sem PCAP bruto. O snapshot do host conferiu, a fila foi liberada e o Alpha respondeu HTTP 200.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `55455ad576e7bd9620c3617943e4a86c308ee2162254b50eeac3aed59e9a47d3` |
| `bundle.tar` | `872c8a1b0997c111f427eaab5fe1a4454ccbf915aae05bdc248f3e5105844797` |
| `verified/unmatched-digest/sip-headers.tsv` | `7f60f3c1d6c6a7b97a6234220cc8bc2920be2c0585babad4e88055006e19138e` |
| `verified/unmatched-digest-missing/sip-headers.tsv` | `84286c4ad91011a6f85f368fb51e385fffa81706bf1d5ebb9d0b2116cd92fb61` |
| `verified/unmatched-digest/digest-decisions.json` | `b311f6ce1f97a52e68415d99b817f44eb86fe776c761374d909ffd3287f1a2d9` |

#### Recusa de grupo sem tronco elegível

`--routing-trace-availability` requer `--routing-trace-admission` e journal explícito. Depois da resposta local existente `503 No Healthy Trunk`, o compilador registra `a3` para seleção por prioridade, peso ou tarifa quando nenhum membro do grupo tem estado de probe elegível. Esse estado inclui o intervalo anterior à primeira resposta da sonda. A observação usa rota e grupo selecionados, incluindo o identificador legado ou V2, e fica fora do CDR comercial. O digest tem domínio próprio e usa tronco de entrada, rota e grupo, hashes dos identificadores SIP, primeiro Via e CSeq. Retransmissões na mesma rota e grupo preservam a primeira observação entregue. Uma mudança de rota ou grupo entre duas retransmissões produz outra decisão.

A tabela de admissões existente armazena os novos fatos sem migração. Para ativar, atualize **o coletor e a Management API** antes do escritor e inicie um segmento explícito novo. A API anterior rejeita uma consulta cujo resultado inclua fatos `a3`. Para reverter o coletor, preserve journal e cursor do segmento novo e use um segmento compatível, com a API ainda no leitor atual. Para reverter a API, disponibilize um leitor compatível com os fatos que permanecerem consultáveis. O console exibe **Nenhum tronco elegível pelas sondas**.

O lote `~/luminor-lab/packages/p7-routing-availability-1a51cb9` verificou os três seletores com OpenSIPS e RTPengine em namespaces loopback. Cada estratégia produziu quatro respostas 503 e quatro ocorrências com dois digests calculados pelo cliente. As recusas ficaram sem INVITE de egresso e sem sessão RTP. Quando só um membro respondeu às sondas, recebeu a chamada de controle. Após a recuperação, o membro preferido voltou a receber chamadas. A imagem Docker anterior não carregou a rota de failover de prioridade com o módulo padrão de mídia. Peso e tarifa passaram offline. Os três casos passaram na Lightsail com módulos lab23.

Na prova `end-to-end-v3` em fila exclusiva, a janela dos quatro INVITEs recusados deixou os journals comerciais e de tentativas do próprio produtor iguais. A suíte copiou apenas as quatro linhas `a3` emitidas para o segmento do spool em execução. A API devolveu os dois digests esperados, manteve as seis admissões anteriores e retornou 401 sem sessão e 403 para viewer. Um replay desde o início retornou a mesma resposta e preservou 37 CDRs, sete sessões comerciais e oito tentativas. O primeiro executor não localizou o bundle Alpha devido à profundidade do diretório. A segunda tentativa excedeu o comprimento permitido para o socket Unix. A execução final usou o diretório temporário curto do laboratório e conservou as evidências. O namespace foi removido, a fila foi liberada, os snapshots conferiram e o Alpha respondeu HTTP 200.

Passaram 10 testes do compilador CDR, 26 testes do Routing V2, `go vet ./...`, regressões Go com detector de corrida nos componentes alterados, deduplicação e conflito a2/a3 com PostgreSQL 17 offline, regressão Playwright do painel e inclusão do template no pacote Debian. A revisão independente incluiu as três guardas e a compatibilidade dos leitores. O rollout persistente e QG7 com coleta ativa em bancada dedicada seguem pendentes.

| Evidência | SHA-256 |
| --- | --- |
| `priority/availability.json` | `be9ae8d9acc0341e9a5c30c7113948c6d97d33c884a03843288e380b14eb496e` |
| `weighted/availability.json` | `f1ffbc5f7e9630cc41781feaeacbcca9412519855f99761c9c0f2435a7e0bc17` |
| `tariff/availability.json` | `3e5183fab38d8fb71104e6e8b907be4e5b759a1a8850645050c05d25e4b23c` |
| `end-to-end-v3/source.tar` | `62592aa3f7d03affd8b3e159398a3ac048648bebbd56ee42f92c74d7fb6cb575` |
| `end-to-end-v3/bundle.tar` | `1efacfcaf0a7050114f20d70789b428ea8d1a53584fba84ad4afbf71a1c49f28` |
| `end-to-end-v3/verified/availability/a3.log` | `493ee70a400c5a11d374b8d1c3685c44b9b00766ead7138cf9e48d88aa41678a` |
| `end-to-end-v3/verified/availability/initial.json` | `f9753ee189d1711f731e3e6de20fd078beceea50d8de106781d6c4d8bfbb6d40` |

##### Escrita direta no journal com rota V2 dinâmica

O lote `~/luminor-lab/packages/p7-routing-availability-1a51cb9/live-v2-v3` executou `LUMINOR_LAB_ROUTING_AVAILABILITY=v2` no modo da matriz de admissão. O OpenSIPS rodou com seu UID e grupo de laboratório e escreveu diretamente no mesmo journal do spool systemd, no namespace compartilhado da suíte. O controle com apenas o tronco B elegível encaminhou para `sip:837000@192.168.56.31:5060`. Depois de os dois troncos voltarem a responder às sondas, o controle encaminhou para `sip:827000@192.168.56.30:5060`. O PCAP confirmou ambas as R-URIs e as respostas 486 dos destinos sintéticos.

Entre os controles, as quatro respostas locais `503 No Healthy Trunk` geraram quatro registros a3 e duas decisões para `probe-dynamic` e `operators`. Os journals comercial e de tentativas mantiveram os mesmos registros durante as recusas, sem INVITE de egresso ou sessão RTP. Os dois controles elevaram as contagens de CDR, sessões e tentativas de 37/7/8 para 45/9/10. O spool chegou ao EOF de ambos os journals. A API manteve as seis decisões anteriores, devolveu as duas novas com os digests calculados pelo cliente e preservou os mesmos resultados após reprocessar o segmento. Os controles 401 e 403 passaram.

A execução inicial identificou campos obrigatórios ausentes no perfil de teste. A segunda expôs que o B2BUA gera um From tag próprio. A repetição usou o estado das sondas para rotular os pedidos e conferiu as duas URIs completas. Também houve dois avisos `setting PV failed` na reposição dos flags do RTP relay nos controles 486. A prova cobre a sinalização, o journal e a projeção. A correção e a verificação com SDP e áudio ficam registradas na [dívida técnica](technical-debt.md). Os snapshots de rede e firewall conferiram, as unidades e o namespace descartáveis foram removidos, a fila foi liberada e o Alpha respondeu HTTP 200.

| Evidência | SHA-256 |
| --- | --- |
| `source.tar` | `c9ce2863dedaefc76b183401e3d887b19232b69ef299bbf6474d43c6635e457b` |
| `bundle.tar` | `1efacfcaf0a7050114f20d70789b428ea8d1a53584fba84ad4afbf71a1c49f28` |
| `verified/availability/availability.json` | `08aad07c48b332d1da34d3dcc348897c903f5266f4667b3da2a13c05130b905e` |
| `verified/availability/initial.json` | `381c4ae63f0a9ebe25917885dd89b848b39e0ef83c9fe6713821548f6c3ad25f` |
| `verified/availability/call.pcap` | `9fddeb6c0001473d2b44064deb60e30509ff32e9cfcbd4638efc5822b29fd590` |

#### Custo do Routing Trace no caminho SIP

O roteiro `lab/benchmark-routing-admission.py` compara CDR ativo com CDR mais os registros `r1` (tentativa) e `a1` (recusa). Cada bloco faz uma chamada PCMA com verificação de áudio bidirecional após uma recusa de quota no aquecimento. A amostra mede, para cada chamada estabelecida, o tempo do cliente até o ACK nas duas pernas e a inspeção NG. A recusa mede duas trocas INVITE/503, incluindo retransmissão, e o envio do ACK. A latência no fio exige medição própria. O roteiro verifica cinco datagramas e cinco linhas comerciais por chamada, dois registros de trace por par de chamada e recusa no modo ligado, ausência de egresso adicional e zero sessões NG ao final.

As rodadas `comparison-v2` e `comparison-v3` usaram a mesma imagem local `luminor-sbc-lab:candidate-20261129` (`691f8c48405a`), OpenSIPS 3.6.10, módulos CAC lab23, RTPengine 12.5.1.31-1 em userspace, cota de duas CPUs com 32 CPUs na máscara de afinidade e journal em overlayfs. Cada rodada repetiu a ordem ABBA duas vezes, com 500 chamadas aceitas e 500 recusas por bloco. A primeira tentativa grande com 32 MiB de SHM esgotou memória no baseline durante a criação de uma transação TM. As duas rodadas válidas tiveram 128 MiB de SHM nos dois modos. A CPU soma ticks a 100 Hz do processo de sinalização e seus filhos, durante o bloco.

| Rodada | p50 estabelecimento em ms | p95 estabelecimento em ms | p95 recusa em ms | CPU da sinalização em s | Trace adicional |
| --- | ---: | ---: | ---: | ---: | ---: |
| `comparison-v2`, desligado → ligado | 1,448 → 1,512 | 2,004 → 2,976 | 0,421 → 0,538 | 2,87 → 3,29 | 775.561 bytes |
| `comparison-v3`, desligado → ligado | 1,564 → 1,541 | 2,246 → 2,151 | 0,455 → 0,433 | 3,14 → 3,15 | 775.494 bytes |

O p95 e o delta de CPU variaram entre rodadas. Cada par de chamada estabelecida e recusa acrescentou cerca de 388 bytes ao journal. Os resultados dão evidência parcial ao QG7. A homologação requer separar o custo de cada tipo de registro e repetir com carga concorrente, armazenamento persistente, spool e PostgreSQL ativos e gerador independente. A Lightsail ficou fora da medição de desempenho.

Para repetir, monte o repositório somente para leitura em um contêiner `--network none --cap-add NET_ADMIN --cpus 2` e sobreponha os cinco módulos lab23 à pasta normal de módulos OpenSIPS. Rode `python3 -B lab/benchmark-routing-admission.py <módulos> <diretório-novo> --calls 500` com o diretório de execução no overlayfs. Copie as evidências para o host depois de concluir a medição. Os JSONs da bancada local estão em `.worktrees/routing-qg7/`, com amostras por bloco, hashes dos executáveis e módulos e parâmetros do ambiente.

| Relatório | SHA-256 |
| --- | --- |
| `comparison-v2/result.json` | `990c140e2863d15e8db56650df9efe153ea22c56e702d47eeff1524de8bbb6b4` |
| `comparison-v3/result.json` | `60a9281a2ad380a17b72c808af3fbd3fdd73a8ce2dbab58218583e4625a8e179` |

##### Matriz de custo por tipo de registro

A opção `--matrix` mede CDR sozinho, CDR com tentativas `r1` e CDR com tentativas e recusas `a1`. As seis ordens possíveis dão a cada condição duas passagens em cada posição. Cada ordem forma uma rodada pareada de três blocos. Os relatórios registram latências individuais, deltas dos p95 por ordem e bytes por tipo. O teste usa os mesmos binários, perfil e geração de tráfego em todos os blocos.

As duas execuções na bancada local reservaram as CPUs lógicas 2 e 4 e usaram a mesma imagem, os mesmos módulos lab23 e 128 MiB de SHM. Cada execução completou 18 blocos de 250 chamadas aceitas e 250 recusas. Os três modos registraram, cada um, 7.500 datagramas CDR por execução. O modo intermediário produziu somente `r1`, e o modo completo produziu os dois tipos. O cgroup v2 registrou zero microssegundos de throttling nos blocos medidos.

| Execução | p95 de estabelecimento CDR / tentativas / tentativas e recusas em ms | Mediana do delta pareado ao habilitar tentativas / recusas em µs | CPU de sinalização nos três modos em s |
| --- | --- | --- | --- |
| `cost-matrix-v1` | 2,145 / 2,020 / 1,872 | −454,5 / −20,3 | 2,16 / 2,08 / 2,11 |
| `cost-matrix-v2` | 1,824 / 1,990 / 1,811 | +134,8 / −40,6 | 2,00 / 2,06 / 2,04 |

Cada tentativa acrescentou aproximadamente 193 bytes e cada recusa aproximadamente 195 bytes. Os deltas de tempo e CPU continuam sujeitos a variação. A aparente redução no p95 após habilitar recusas precisa de confirmação em carga concorrente, com o coletor ativo e numa bancada dedicada. QG7 continua parcial.

Para repetir, acrescente `--matrix --calls 250` ao roteiro acima e use `--cpuset-cpus 2,4 --cpus 2` no Docker quando essas CPUs estiverem disponíveis. As evidências ficam em `.worktrees/routing-qg7/`.

| Relatório | SHA-256 |
| --- | --- |
| `cost-matrix-v1/result.json` | `ed42294a851cf045bf8b1a43ede9f22ddc8d695e45ebdd9deb2c6691265c7cd7` |
| `cost-matrix-v2/result.json` | `cba9ab97b595d4919b8471dbb5d7d51b9c700fdb33320f815e04cc17b8b5e8f5` |

##### Matriz com spool e PostgreSQL ativos

Use dois contêineres descartáveis com `--network none` e um volume exclusivo para o socket Unix. No PostgreSQL 17, deixe `listen_addresses` vazio, use `cluster_name=luminor-routing-benchmark` e mantenha `fsync` e `synchronous_commit` ativos. Inicialize o schema de `routing_bench_template` com as migrações do checkout em um cluster vazio. Monte o volume do socket do PostgreSQL em `/bench-pg` no contêiner de medição e use um cliente `psql` com bibliotecas compatíveis. O cluster usa dados sintéticos e deve ser destruído ao final do ensaio. A ferramenta cria um banco a partir do template a cada bloco.

Compile `./apps/cdr-spool` para Linux amd64 com o Go fixado pelo projeto. No contêiner das engines, monte o repositório somente para leitura, use `NET_ADMIN` para o loopback privado e mantenha o diretório de saída no filesystem Linux local. O roteiro executa o OpenSIPS com o UID dedicado e o spool em outro UID. Com os mesmos cinco módulos candidatos disponíveis no diretório escolhido, execute `python3 -B lab/benchmark-routing-admission.py <módulos> <diretório-novo> --matrix --calls 200 --collector-bin <binário-do-spool> --psql <cliente>`. Reserve CPUs distintas para o PostgreSQL e para o contêiner das engines. Copie o JSON antes de remover os contêineres, o cluster e o volume de socket.

O relatório separa latências SIP, CPU da sinalização, bytes de journal, CPU do spool, delta de WAL do cluster e tempo de drenagem residual. Este último inclui polling e consulta ao banco após a verificação NG. A comparação SQL valida os marcos comerciais e seus códigos SIP, as chaves das tentativas e as chaves, causas e códigos das recusas. Ela verifica a projeção resultante das duas fontes do coletor. A contagem de datagramas originais permanece indisponível nesse modo.

A execução local partiu de `73f62b9`, com OpenSIPS 3.6.10, módulos do pacote `0.1.0-lab-context-clear`, RTPengine em userspace e PostgreSQL 17.12. A sinalização, a mídia, o spool e o gerador local compartilharam as CPUs 2 e 4. O banco usou a CPU 6 e um volume descartável. A verificação posterior do Docker confirmou que o SBC do ensaio de estabilidade de 72 horas ocupava simultaneamente a faixa 0–7. O cgroup do benchmark pode registrar zero throttling mesmo com essa concorrência por CPU. A matriz usou overlayfs e 128 MiB de SHM. Houve áudio PCMA bidirecional no aquecimento dos 18 blocos e o RTPengine terminou cada bloco sem sessões. A medição completou 3.600 chamadas e 3.600 recusas, além do aquecimento.

| Modo | p95 de estabelecimento / recusa (ms) | CPU da sinalização / spool (s) | Mediana de drenagem residual (s) | WAL observado (bytes) | CDRs / sessões / tentativas / recusas no banco |
| --- | ---: | ---: | ---: | ---: | ---: |
| Só CDR | 2,249 / 0,453 | 1,83 / 8,62 | 7,84 | 9.505.848 | 6.000 / 1.200 / 0 / 0 |
| CDR e `r1` | 2,539 / 0,490 | 1,90 / 9,42 | 8,05 | 10.660.488 | 6.000 / 1.200 / 1.200 / 0 |
| CDR, `r1` e `a1` | 2,272 / 0,465 | 1,89 / 10,86 | 7,98 | 11.642.584 | 6.000 / 1.200 / 1.200 / 1.200 |

A mediana do delta pareado do p95 de estabelecimento foi +342 µs ao acrescentar `r1` e −212 µs ao acrescentar `a1`. Os deltas descrevem esta execução serial e precisam ser repetidos antes de atribuir efeito ao Trace. A CPU do spool inclui a drenagem. O WAL é o delta global do cluster isolado durante cada bloco. O cgroup do contêiner das engines registrou zero throttling durante as janelas SIP. Todos os cursores aplicáveis atingiram o EOF, as filas drenaram e a projeção SQL conferiu com os journals.

A repetição em `78e6dd6` usou exatamente os mesmos binários e mais 18 blocos de 200 chamadas e recusas. As engines, o spool e o gerador usaram as CPUs 20 e 22. O PostgreSQL usou a CPU 24. A topologia do Docker confirmou núcleos distintos entre essas CPUs e as faixas 0–7 e 8–11 usadas pelo ensaio de 72 horas. Os demais serviços do host e o armazenamento continuaram compartilhados. Os mesmos totais SQL e as verificações de identidade, áudio, drenagem e limpeza NG passaram novamente, com zero throttling observado no cgroup do contêiner das engines.

| Modo na repetição | p95 de estabelecimento / recusa (ms) | CPU da sinalização / spool (s) | Mediana de drenagem residual (s) | WAL observado (bytes) |
| --- | ---: | ---: | ---: | ---: |
| Só CDR | 2,048 / 0,413 | 1,75 / 8,22 | 8,28 | 9.460.360 |
| CDR e `r1` | 2,269 / 0,456 | 1,83 / 9,20 | 8,06 | 10.538.744 |
| CDR, `r1` e `a1` | 2,309 / 0,458 | 1,87 / 10,58 | 8,26 | 11.613.032 |

Na repetição, os deltas pareados medianos do p95 foram +120 µs com `r1` e +280 µs com `a1`. A mudança de sinal entre execuções ao acrescentar `a1` impede uma conclusão sobre a magnitude desse efeito. A drenagem residual das duas execuções ficou entre 7,84 e 8,28 s nas medianas por modo.

Os JSONs estão em `.worktrees/routing-qg7/`. A fumaça de 180 chamadas e 180 recusas passou antes da inclusão da comparação de identidades. A matriz final passou com essa comparação e com prontidão do spool confirmada pelo descritor de admissão. A regressão do modo anterior confirmou 400 datagramas em 80 chamadas, com 80 recusas. Os sete testes Python do compilador de rotas passaram.

| Relatório | SHA-256 |
| --- | --- |
| `cost-matrix-collector-smoke/result.json` | `72f161eb9709c4703eba6bf8539c42b2d8a0a2a3df6745fd87fe394c7946ac6f` |
| `cost-matrix-collector-v1/result.json` | `b13bf3f2e0d8b0f8ed351edbd4456740c65c98f8b4da10c75f05b0f1e7ea0f83` |
| `cost-matrix-collector-v1/result-legacy.json` | `5eb949af534c1ffe6d91eca2818af58d5abc90b1d868570eeaacc7ec0dc1e3c8` |
| `cost-matrix-collector-v2/result.json` | `99f50301b47d046e569057da8982a29e16997d276012edc4a0e6249298c40531` |

Para o QG7, a campanha seguinte precisa usar carga concorrente com gerador independente, em bancada dedicada e com armazenamento persistente. A matriz serial isola `r1` e `a1`. A comparação completa deve exercitar os perfis Essential, Standard e Diagnostic com os cenários de bridge, pass-through e transcoding e verificar as metas de capacidade de cada perfil aplicável.

##### Matriz SIP em ondas simultâneas

A opção `--parallel N` requer o spool real, PostgreSQL e um número de chamadas por bloco divisível por `N`. Use `--matrix --calls 80 --parallel 8` para repetir a matriz de oito chamadas. Cada pista usa endereços de origem e destino próprios e um grupo com uma vaga. A onda conclui todos os estabelecimentos antes de enviar uma recusa por grupo. A lista do RTPengine comprova a quantidade de sessões coexistentes, preserva os IDs durante as recusas e volta a zero após os BYEs. O aquecimento verifica PCMA em ambas as direções de cada pista, com áudio concorrente na versão final do roteiro.

As latências por chamada começam dentro de cada tarefa e vão até os ACKs, com a consulta NG feita separadamente por onda. A duração do bloco inclui a coordenação das ondas. Compare os três modos dentro da mesma execução. A largura da onda altera o perfil de endereços e grupos, e o roteiro cronometra SIP com alocação de mídia. A carga RTP fica no aquecimento. Use um gerador em outro host e mídia sustentada para o teste de capacidade.

O contador `evi_backpressure_reports` usa as ocorrências de `EAGAIN` reportadas pelo OpenSIPS no envio de datagramas durante o bloco. A reconciliação com os journals verifica integridade no PostgreSQL, sem separar por qual canal cada marco foi admitido.

Os testes no Docker offline partiram de `4dc935c` e usaram o mesmo pacote de engines e PostgreSQL 17.12 da matriz serial. Engines, gerador e spool usaram as CPUs 20 e 22, com o PostgreSQL na CPU 24. O piloto da revisão intermediária fechou 18 blocos de 40 chamadas em ondas de quatro, com journal em overlayfs. A revisão final fechou 18 blocos de 80 chamadas em ondas de oito, com journal e spool em volume Linux dedicado, identificado por `stat -f` como `ext2/ext3`. O volume foi descartado após a coleta das evidências. O Docker não registrou throttling no contêiner das engines durante as janelas SIP.

| Matriz | Chamadas aceitas e recusas | CDRs / sessões / tentativas / decisões | p95 de estabelecimento CDR / r1 / r1+a1 (ms) | Relatos EAGAIN |
| --- | ---: | ---: | ---: | ---: |
| Piloto N=4 | 720 de cada | 3.600 / 720 / 480 / 240 | 3,873 / 3,844 / 4,026 | 2.694 |
| Final N=8 | 1.440 de cada | 7.200 / 1.440 / 960 / 480 | 6,456 / 7,235 / 7,070 | 5.975 |

Na matriz final, as medianas de drenagem residual ficaram entre 4,75 e 4,85 s. Os cursores atingiram EOF e todos os marcos, códigos e chaves previstos conferiram no PostgreSQL. O delta pareado mediano do p95 foi +743 µs ao ativar tentativas e −303 µs ao acrescentar recusas. Ainda é necessária uma campanha de capacidade para atribuir diferenças ao Trace. A contrapressão apareceu nos três modos, com 1.979 / 1.998 / 1.998 ocorrências na matriz final. O próximo diagnóstico é medir onde o recebimento EVI passa a esperar pela persistência durável antes de propor mudanças nessa disciplina.

Os sete testes do compilador passaram. A regressão do modo serial confirmou 80 chamadas, 80 recusas e 400 datagramas. A linha de comando recusou três pistas com dez chamadas por bloco sem o coletor real. Os relatórios ficam em `.worktrees/routing-qg7/cost-matrix-parallel/`.

| Relatório | SHA-256 |
| --- | --- |
| `parallel-4.json` | `6cbe670a6c61bd499a65accdcfcbea760d4256346637ef9155d55bc2bdfe6f46` |
| `parallel-8.json` | `ab2410b08626f5b5ceda687a74c9a8abca315e0944231b36ea479cdc8ae5a932` |
| `serial-regression.json` | `b91c4342e7f03a43217c7e464492fd82f5a793d64b326ef8ac273c6d63ff43e1` |

##### Diagnóstico da contrapressão EVI

O relatório registra `unix_dgram_queue_limit` a partir de `/proc/sys/net/unix/max_dgram_qlen`. Para comparar os limites 10 e 128, execute duas matrizes de oito pistas com `--matrix --calls 40 --parallel 8`, spool real e um volume Linux exclusivo para os journals e filas. Use `--network none --sysctl net.unix.max_dgram_qlen=<limite>` somente no contêiner das engines. Mantenha as CPUs, binários, configuração SIP, PostgreSQL, armazenamento e tamanho das ondas equivalentes entre as duas condições. Compare as ocorrências reportadas por modo e valide a projeção SQL completa antes de interpretar latência ou drenagem.

O ensaio partiu de `1c30d1f` e usou as CPUs 20 e 22 para engines, spool e gerador, com PostgreSQL na CPU 24. Cada condição completou 18 blocos, 720 chamadas e 720 recusas. O PostgreSQL confirmou por condição 3.600 CDRs, 720 sessões, 480 tentativas e 240 decisões, com identidades e códigos conferidos contra os journals, cursores no EOF e zero sessões RTP residuais. O volume local foi recriado para cada condição.

| Limite | Relatos de EAGAIN CDR / r1 / r1+a1 | p95 de estabelecimento CDR / r1 / r1+a1 (ms) | Mediana de drenagem residual CDR / r1 / r1+a1 (s) |
| ---: | ---: | ---: | ---: |
| 10 | 1.016 / 958 / 1.000 | 7,776 / 7,454 / 6,963 | 3,19 / 3,01 / 2,95 |
| 128 | 286 / 282 / 212 | 6,101 / 6,045 / 6,153 | 3,10 / 3,02 / 3,18 |

O total de relatos caiu de 2.974 para 780, cerca de 74%, com a fila maior. A drenagem ficou próxima de três segundos nos dois ensaios. As latências variaram entre rodadas e a ordem das duas condições foi fixa. A evidência demonstra maior absorção de rajadas nessa bancada. O ajuste ficou restrito ao namespace descartável.

O diagnóstico separado executou oito blocos de 16 chamadas e recusas na condição de fila 10. No primeiro bloco, só CDR, um overlay do Go 1.26.12 chamou `runtime/trace.Start` antes de abrir o serviço do spool e gravou o trace fora do diretório da fila. O encerramento normal fechou o trace. Extraímos os perfis com `go tool trace -pprof=syscall` e `-pprof=sync` e aplicamos `go tool pprof -top -cum -focus=eviReceiver`. Essa build foi usada somente para localização das esperas.

Na goroutine receptora, o perfil registrou 135,71 ms de espera em syscalls, 135,40 ms sob `Spool.Put` e 130,35 ms em `fsync`. A espera sob `writeStaged` foi de 75,24 ms, incluindo a sincronização do arquivo. A amostra de sincronização Go registrou cerca de 0,02 ms no leitor e não apontou o mutex do spool como custo dominante nessa execução. Os tempos são cumulativos por stack e descrevem um bloco instrumentado. A próxima comparação deve medir publicação durável em lote e verificar falhas de sincronização, retomada e idempotência antes de adotar qualquer mudança.

Os artefatos estão em `.worktrees/routing-qg7/evi-datagram-queue/`.

| Artefato | SHA-256 |
| --- | --- |
| `queue-10.json` | `fd130378bd2c7552b002465dc52caeaffb1865e6b1561d65b0bfbf2713c71e68` |
| `queue-128.json` | `2a143cbff9543ec9de7cd759a2c419f713eba5d1e13a1a50af5bbde500cd5c02` |
| `evi-spool.trace` | `341e32df06b200131b5162f79674cf68b450de60635add7c78af7b48060baa66` |
| `syscall.pb.gz` | `6427b2fb3d8ddfa7faf8c300b562e6618baeb72c641052685fc6a58017c076a4` |
| `sync.pb.gz` | `4d0233f930f234278b6a9730e6f0bdbf6455665585d6b89ff289565d1060033a` |

##### Publicação durável em lote no replay

O spool publica até oito eventos do journal comercial ou de Routing Trace por lote. Cada arquivo é sincronizado e renomeado antes da sincronização do diretório. O publicador retorna somente o prefixo confirmado por essa barreira. O cursor tem uma sincronização separada e avança até o fim do prefixo confirmado. O segmento selado só cede ao sucessor após EOF verificado. Em caso de cancelamento, os registros já lidos podem ser publicados, com limite de oito no lote corrente. A passagem para o sucessor aguarda uma nova execução. A admissão por datagrama EVI e o ACK no socket unixpacket continuam usando a publicação individual.

Passaram `go vet ./...` e `go test -race -count=1 ./...` no Linux offline. Os testes exercitaram conflito e duplicata no mesmo lote, limite de fila, erro na sincronização do diretório, falha posterior no checkpoint, reabertura sem duplicatas, retorno de sucesso com lote incompleto e retomada do segmento selado sob fila cheia. A falha de sincronização foi simulada com um descritor fechado, preservando o flock até o encerramento controlado.

O microbenchmark com Go 1.26.12 usou 128 registros por passagem, `GOMAXPROCS=1` e CPU lógica 24. Em cinco repetições de dez passagens com o mesmo parser e armazenamento Linux, as medianas foram 366,30 ms com publicação individual e 227,33 ms com publicação em lotes, uma redução de 38%. O microbenchmark foi medido antes do endurecimento final da verificação do retorno do publicador. As medições foram agrupadas por modo e descrevem o replay local.

O candidato final repetiu a matriz integrada offline com as mesmas oito pistas, limite 10 no socket Unix e PostgreSQL 17.12. Os 18 blocos completaram 720 chamadas e 720 recusas. Todos os 3.600 CDRs, 720 sessões, 480 tentativas e 240 decisões conferiram com os journals, os cursores atingiram EOF e o RTPengine terminou os blocos sem sessões. As medianas de drenagem ficaram entre 3,023 e 3,026 s nos três modos. Foram observados 2.972 relatos de `EAGAIN`, ante 2.974 no controle anterior. A publicação em lote acelera o replay local nessa bancada. A contrapressão de datagramas observada na matriz integrada permanece.

Os resultados estão em `.worktrees/routing-qg7/cdr-durable-publication/`.

| Artefato | SHA-256 |
| --- | --- |
| `publication-bench.txt` | `727f4107e62aea9592b8ded81f08d5a00059927259a32d6e7173a64c6d9ce0ec` |
| `matrix.json` | `299b889916ea358107e54946846ac66cb45801b2040ee96a24e6109f7b2b39d9` |

##### Recepção EVI em ondas limitadas

O spool aceita `--evi-batch` quando o produtor grava os eventos no journal comercial configurado em `--evi-journal`. A opção vem desativada e requer o socket EVI e o diretório de journal compatível com o UID e GID do produtor. A primeira leitura espera um datagrama. As sete leituras seguintes drenam apenas o que já está disponível, contando mensagens rejeitadas no limite de oito. Cada mensagem passa pelas verificações de credenciais, truncamento e formato. Descritores auxiliares recebidos são fechados no descarte.

O receptor publica a onda recebida antes de retornar um erro de leitura. Em caso de erro parcial de gravação, tenta individualmente os eventos após o prefixo durável. A recuperação do datagrama que falta depende do registro correspondente ter sido gravado no journal. A confirmação ao produtor unixpacket segue depois da publicação durável individual.

Para repetir a comparação, use a mesma build do spool e a configuração da matriz SIP com oito pistas. Execute `--matrix --calls 40 --parallel 8` primeiro com a recepção individual e depois com `--evi-batch` no roteiro. Mantenha `net.unix.max_dgram_qlen=10` no namespace de medição. O JSON registra `evi_batch` para identificar a condição.

O ensaio partiu de `8f44edd` e usou o mesmo binário Go nas duas condições (`85514777ece6c799647c543d6f9f30e213c3f6639cbb13225233de1f6ad0a6cc`). Cada condição executou 18 blocos, 720 chamadas e 720 recusas, com PostgreSQL 17.12, volume Linux dedicado e áudio PCMA no aquecimento. Por condição, o PostgreSQL confirmou 3.600 CDRs, 720 sessões, 480 tentativas e 240 decisões. O conteúdo conferiu com os journals, os cursores chegaram ao EOF e o RTPengine terminou os blocos com zero sessões.

| Recepção | Relatos EAGAIN CDR / r1 / r1+a1 | p95 de estabelecimento CDR / r1 / r1+a1 (ms) | Mediana de drenagem residual CDR / r1 / r1+a1 (s) |
| --- | ---: | ---: | ---: |
| Individual | 998 / 978 / 989 | 6,998 / 8,343 / 6,707 | 3,12 / 3,03 / 3,02 |
| Onda de até oito | 917 / 900 / 910 | 6,207 / 6,582 / 7,005 | 3,11 / 3,02 / 3,11 |

O total de relatos caiu de 2.965 para 2.727, cerca de 8%. A drenagem permaneceu em torno de três segundos. A ordem entre condições foi fixa e a carga consistiu em ondas curtas. O QG7 segue pendente para carga sustentada com gerador independente e armazenamento de referência.

Passaram `go vet ./...` e `go test -race -count=1 ./...` em Linux. Os testes cobriram o UID do produtor nos dois modos, payload truncado, fechamento de descritores auxiliares com e sem truncamento, recusa de configuração sem journal apropriado, limite de oito por onda, erro por conflito no meio do lote e persistência da última onda parcial no fechamento. A revisão independente verificou a validação por datagrama e a ordem entre publicação e encerramento do leitor.

O trace Go separado, com a opção ativa no primeiro bloco sem Routing Trace, confirmou `serveEVIDatagrams → persistEVIWave → Spool.putBatch`. O perfil somou 80,45 ms de espera em syscalls nessa stack, dentro dos 93,06 ms em `persistEVIWave`. O trace confirma o caminho executado e foi coletado fora do comparativo de desempenho.

Os artefatos estão em `.worktrees/routing-qg7/evi-batches/`.

| Artefato | SHA-256 |
| --- | --- |
| `single.json` | `6d8db5b4f1f5fad11a8459924f04d808c7011c35b4fc9ced229a48bc414b2490` |
| `batch.json` | `034039be66c60843720cce35321c1be01a27d0e65034c46c363b58907c65beea` |
| `evi-spool.trace` | `ebe512fc5128e0f547155f0033ef6292819a0692aa24834329fde40046de2c21` |
| `syscall.pb.gz` | `c2431a38ac36df692df58a82bfe0a1a3e83035c85ee0ad2b1df6d0ad284e0664` |

##### PCMA durante as recusas SIP

A opção `--rtp-frames` do benchmark envia PCMA sintético durante cada onda medida. Use `--matrix --calls 24 --parallel 8 --rtp-frames 50` com spool real, PostgreSQL e volume Linux local. São três ondas por bloco, com oito chamadas ativas e 50 quadros PCMA de 20 ms por direção a cada chamada. Na metade da onda, o gerador envia as recusas pelos mesmos ingressos autorizados. O teste exige que todas terminem antes do último envio RTP, verifica que nenhuma chegou ao egresso e confere a mesma lista de sessões do RTPengine antes e depois das recusas.

O gerador compara origem, SSRC, sequência, timestamp, payload e duplicatas de cada fluxo. O relatório distingue pacotes recebidos durante o envio e no período final de até 250 ms, registra o maior intervalo entre envios e exige todos os pacotes esperados. O aquecimento continua verificando RTP e RTCP. O cenário mede PCMA em ondas no mesmo host, com pausas entre elas, e preserva os controles SQL e de drenagem. A campanha de capacidade ainda exige mídia contínua, gerador independente e armazenamento de referência.

Após o piloto, duas matrizes no Docker offline executaram 18 blocos por condição com o mesmo spool de `217832c`, limite Unix de dez datagramas e PostgreSQL 17.12. As engines, o gerador e o spool usaram as CPUs 20 e 22. O banco usou a CPU 24 e o journal ficou em volume Linux dedicado. Cada condição concluiu 432 chamadas, 432 recusas e 54 ondas. O banco confirmou 2.160 CDRs, 432 sessões, 288 tentativas e 144 decisões por condição. Os eventos conferiram com os journals, os cursores chegaram ao EOF e os blocos terminaram com zero sessões do RTPengine.

| Recepção EVI | Pacotes PCMA validados | Maior intervalo de envio (ms) | Menor margem entre recusa e último envio (ms) | Relatos EAGAIN | Medianas de drenagem por modo (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Individual | 43.200 | 21,18 | 489,11 | 1.230 | 0,85–0,93 |
| Onda de até oito | 43.200 | 21,97 | 490,41 | 974 | 0,85–0,86 |

Nenhuma onda precisou do período final extra para completar os pacotes esperados. O modo em lote teve 256 relatos de EAGAIN a menos nesta comparação de ordem fixa. As janelas medidas duraram aproximadamente um segundo por onda, com o mesmo gerador local. Os números descrevem a regressão com mídia ativa durante recusas e mantêm o QG7 parcial. O controle em modo serial confirmou 80 chamadas, 80 recusas e 400 datagramas. A linha de comando rejeitou uma configuração de RTP fora do intervalo em modo serial.

Os relatórios estão em `.worktrees/routing-qg7/sustained-pcma/`.

| Artefato | SHA-256 |
| --- | --- |
| `single.json` | `a807d81a06ce88ce641b270130eee992c123a40041aafe85cf70307a257791ab` |
| `batch.json` | `f9ba02d73d3cf90d5660613e6a82e144791431c247239d0ddff108a3721346a8` |
| `legacy-media-checkpoint.json` | `e3b315a3d83e8afc4452f6dfecb1f691068b7f0290ce479865f953f014762879` |

##### Carga mista SIPp com coleta CDR ativa

Use uma rede Docker interna descartável com subnet `192.168.57.0/24` e sem portas publicadas. Reserve `192.168.57.20` para o SBC e `192.168.57.10` para o gerador SIPp, que adiciona três endereços locais no próprio contêiner. O PostgreSQL fica em outro contêiner sem rede, acessado pelo volume do socket Unix. Prepare o template de migrações, o cliente `psql` compatível e os módulos OpenSIPS como na matriz de Routing Trace. Separe a afinidade dos três processos e use armazenamento Linux para os journals e a fila. Compartilhe somente a evidência do gerador com o SBC e monte esse diretório como leitura no SBC.

No SBC, execute `python3 -B lab/verify-mixed-cdr.py <módulos> <estado-novo> <spool> <psql> <summary-do-SIPp> <relatório-novo> --seconds 60 --evi-batch`. Quando o verificador publicar o arquivo de prontidão com sufixo `.ready`, inicie no gerador `bash lab/run-mixed-cdr-generator.sh 60 <tom-g729> <evidência-nova>`. O segundo roteiro usa os cenários SIPp P0 e uma fixture G.729 gerada por `lab/sipp/make-g729-tone.c`. O `summary.json` é publicado após os SIPp encerrarem e a captura conferir.

O gerador oferece quatro chamadas por segundo em cada classe. O SBC insere a política de transcodificação no perfil descartável de `7001` e preserva a ponte PCMA em `7000`. O relatório associa os ingressos aos próximos saltos, exige CDRs persistidos durante a janela de mídia e reconcilia as chaves com os journals após a drenagem. A captura verifica os fluxos por endereço, porta, SSRC, sequência e cadência do timestamp. A decodificação confere o tom em um fluxo amostrado por perna. O RTP em cada chamada dura dois segundos, dentro de um diálogo com cerca de 3,6 segundos após o ACK.

A imagem local `luminor-sbc-lab:candidate-20261129` (`691f8c48405a`) forneceu SIPp 3.7.3, FFmpeg 7.1.5, TShark 4.4.19 e RTPengine 12.5.1.31-1. A fixture G.729 usada tem SHA-256 `72a2726e6d5cab97ee5c9450d8a6db31a965b0c80279dcbafad97b7f0c632a19`. Os critérios da regressão exigem a quantidade esperada de fluxos e pelo menos 95 pacotes únicos por fluxo.

A validação registra os fluxos enviados por cada perna SIPp e os fluxos recebidos do SBC. Quando a captura pode ser analisada e há falhas de mídia, o gerador publica o resultado com a lista de falhas. O SBC ainda verifica os CDRs, publica o relatório e retorna erro para o ensaio integrado.

O ensaio partiu de `918ed7a`, com CPUs 20 e 22 para o SBC, 26 e 28 para o gerador e 24 para PostgreSQL 17.12. O piloto de 10 segundos fechou 80 chamadas e 400 CDRs. Nas execuções finais de 60 segundos, cada condição completou 240 chamadas por classe, sem falhas ou retransmissões SIP. O PostgreSQL confirmou 2.400 CDRs, 480 sessões e 240 tentativas em cada um dos dois destinos, com os cursores no EOF e zero sessões NG residuais. Uma amostra por condição encontrou 2.362 CDRs no banco enquanto ainda havia mídia ativa.

| Recepção EVI | PCMA ponte UAC / UAS | Transcoding UAC / UAS | Pico amostrado de sessões | CPU do contêiner SBC | Pico de RAM do contêiner SBC |
| --- | ---: | ---: | ---: | ---: | ---: |
| Individual | 23.998 / 23.895 pacotes | 24.000 / 24.000 pacotes | 30 | 10,63 s | 333,6 MiB |
| Em lote | 24.000 / 24.000 pacotes | 24.000 / 24.000 pacotes | 30 | 11,17 s | 330,6 MiB |

As duas condições registraram zero EAGAIN, OOM e throttling no SBC. Em ambas, os quatro fluxos decodificados conferiram os tons em 10 de 10 janelas. A condição individual reprovou a integridade RTP. A captura observou 239 fluxos enviados pelo UAC de ponte e 239 fluxos entregues ao UAS correspondente, diante de 240 chamadas SIP concluídas. O verificador reteve o erro e a reconciliação SQL passou. Duas capturas preliminares do controle também tiveram fluxos ausentes. A rodada em lote passou e apresentou 240 fluxos e 100 pacotes únicos por fluxo em cada uma das quatro pernas. Os resultados registram uma lacuna de mídia detectada já no envio observado do gerador. A causa da lacuna e o efeito do modo de recepção EVI ainda precisam de prova.

O QG7 continua parcial para carga contínua de referência com gerador em host independente. Os relatórios, PCAPs, retornos SIPp e CSVs ficam em `.worktrees/routing-qg7/mixed-cdr-load/`.

| Artefato | SHA-256 |
| --- | --- |
| `single/result.json` | `e64fb52b65cc4c41ae051fe75a677a02caa6fa2937ddafa4894aafdfdd1e70d5` |
| `single/mixed.pcap` | `21fe28fad631b6eee62267ce082bcd78d872f787386af8f16c1a53662ef5131a` |
| `batch/result.json` | `3ab2954a4a15f8a2d2ce685e76b8dec1b49d78ee2df541f42cb7fcc9852fe40a` |
| `batch/mixed.pcap` | `0d58b4fa1c5211d2e97d270ae9fe8c8fdae6817ee28d7ae1db27145d7272e580` |

##### Localização do fluxo SIPp ausente

Use `python3 -B lab/inspect-mixed-rtp-gaps.py <mixed.pcap>` para associar as portas de mídia anunciadas a cada diálogo SIP e localizar as direções com zero datagramas RTP observados. O relatório inclui a porta do relay, as portas de origem que efetivamente enviaram para ela durante o diálogo e os quadros de ACK, BYE e resposta ao BYE. A correlação exige uma captura com a sinalização e sem reutilização da mesma porta de mídia no mesmo endereço. O contador de ICMP vale para mensagens presentes na captura. As capturas originais foram filtradas em UDP.

O gerador aceita um quarto argumento opcional, em milissegundos, para esperar antes de `rtp_stream` nas quatro pernas. O controle omite esse argumento. O modo diagnóstico mantém 3.600 ms de permanência nominal do UAC após o ACK, compensando a espera na pausa após o início do áudio. A captura desse roteiro inclui UDP e ICMP.

Para observar os sockets, configure `LUMINOR_MIXED_UDP_OBSERVE=1` somente no contêiner gerador. A amostragem lê `/proc/net/udp` a cada 100 ms na faixa RTP de laboratório e grava `udp-sockets.jsonl`. Passe o arquivo ao analisador com `--sockets <udp-sockets.jsonl>`. Para cada fluxo, ele resume os vínculos encontrados entre o primeiro e o último ICMP de porta inacessível que ocorreram entre ACK e BYE. O intervalo é observado por amostragem.

No controle anterior, o UAC PCMA da chamada `120-56@192.168.57.10` anunciou a porta 31238 no quadro 94.891. O SBC anunciou a porta de relay 20994 na mesma perna. A captura registrou 100 pacotes recebidos pelo UAC e nenhum RTP enviado por esse endereço à porta 20994, inclusive a partir de outras portas de origem durante o diálogo. ACK, BYE e resposta `200` aparecem nos quadros 94.917, 106.550 e 106.556. A captura da condição em lote apresentou os 960 fluxos anunciados com pacotes nos dois sentidos.

A primeira execução com espera de 150 ms preservou 240 chamadas SIP por classe, mas dois UASs G.729 anunciaram as portas 34222 e 34412 e ficaram sem emissão RTP observada para os relays 23812 e 20246. Houve sete ICMP de porta inacessível do gerador para o SBC em cada porta, enquanto o diálogo SIP estava ativo. A captura mostra que o gerador rejeitou datagramas destinados às portas anunciadas. A espera de 150 ms permanece diagnóstica. O controle monitorado sem espera completou 480 chamadas, 2.400 CDRs e 96.000 pacotes RTP, sem que a anomalia aparecesse nessa execução.

O teste de espera avalia a passagem do pedido de playback para a thread de RTP. No SIPp 3.7.3, `rtpstream_play` sinaliza essa passagem por `TI_PLAYFILE`, que é consumido pela thread de playback. Os PCAPs localizam a falha observada na perna geradora. A análise ainda precisa localizar a transição que deixa a porta anunciada sem recepção UDP correspondente. [Pedido de playback](https://github.com/SIPp/sipp/blob/v3.7.3/src/rtpstream.cpp#L2218-L2264) · [Consumo na thread RTP](https://github.com/SIPp/sipp/blob/v3.7.3/src/rtpstream.cpp#L502-L517)

A segunda condição com espera de 150 ms, já monitorada, completou os 960 fluxos anunciados, assim como a condição monitorada de 60 segundos sem espera. A condição monitorada de 120 segundos, sem espera e na mesma taxa de 4 CPS por classe, reproduziu três lacunas PCMA. Para os três endpoints com TX zero e RX 100 na captura, o ICMP citava a tupla do relay e do endpoint e chegou antes do BYE. A tabela UDP do gerador ficou sem vínculo observado para as portas locais nessas amostras.

| Endpoint SIPp | Relay | ICMP 3/3 após ACK e antes do BYE | Amostras durante os ICMPs | Vínculos UDP observados |
| --- | ---: | ---: | ---: | ---: |
| `192.168.57.30:32366` | 21754 | 7 | 9 | 0 |
| `192.168.57.10:31382` | 22454 | 2 | 10 | 0 |
| `192.168.57.30:32722` | 22112 | 7 | 10 | 0 |

Os 960 diálogos SIP terminaram sem falhas ou retransmissões reportadas. O PostgreSQL confirmou 4.800 CDRs, 960 sessões e 960 tentativas, com os cursores no EOF e zero sessões RTP residuais, apesar de seis relatos de EAGAIN. A mídia reprovou o critério de fluxo completo. O diagnóstico localiza a indisponibilidade no endpoint gerador no intervalo observado. Para identificar a transição exata, resta rastrear a criação, o bind, a conexão e o fechamento dos sockets do SIPp. A espera de 150 ms permanece fora da configuração padrão.

As capturas, os relatórios e as amostras estão em `.worktrees/routing-qg7/mixed-cdr-gap/`.

| Relatório | SHA-256 |
| --- | --- |
| `archived-single.json` | `dbf1b994a319f90de79ace8084a971e1f6f0b5c834c3500278bd7e839695fe48` |
| `delayed/gaps.json` | `0071534ae86cd10497ab97e45f943e9361db4b633ba46d3f3aa6c16db96e3052` |
| `observed-120/gaps.json` | `14741e18cea94f2635f932e26533d0fa27d72d18af5eed95aee511752f8186ce` |
| `observed-120/result.json` | `35ba0012593a702a9f6f1cfbe6764c131b3ff4f4f52b86cb5f5ae6e9d01fb4b5` |
| `observed-120/udp-sockets.jsonl` | `3a1ea3fe928b21cc6fe894e0accae3cebb631ba7c99aa2fe9d74a01b688c4d85` |

##### Rastreamento das chamadas de sistema do SIPp

`LUMINOR_MIXED_STRACE` aceita o caminho absoluto do tracer no contêiner gerador descartável. O roteiro rastreia os próprios filhos SIPp, com um arquivo por tarefa e prefixos independentes por perna. O filtro inclui `socket`, `bind`, `getsockname`, `connect`, `close` e `shutdown`. Os tempos de parede em microssegundos permitem a correlação com a captura da mesma rodada. O PCAP fornece a evidência de envio e recepção RTP. [Manual do strace](https://man7.org/linux/man-pages/man1/strace.1.html)

O ensaio usou `strace 6.13+ds-1` e `libunwind8 1.8.1-0.1`, extraídos em pasta temporária no contêiner sem instalar no host ou publicar portas. Os pacotes foram conferidos contra os hashes do índice APT da imagem. O contêiner do gerador conservou as capabilities da regressão normal. [Pacote Debian](https://packages.debian.org/trixie/strace)

Use `LUMINOR_MIXED_TRACE_SCENARIO=bridge` ou `transcode` para limitar o trace às pernas da classe escolhida. O padrão rastreia as quatro pernas. Depois de conferir a saída dos processos SIPp e o rodapé dos arquivos do trace, gere os relatórios com os artefatos da mesma execução.

```bash
python3 -B lab/inspect-mixed-rtp-gaps.py "$run/mixed.pcap" --sockets "$run/udp-sockets.jsonl" > gaps.json
python3 -B lab/inspect-mixed-sipp-sockets.py gaps.json "$run" > socket-events.json
```

A correlação enumera os arquivos disponíveis e associa bind, socket e eventos seguintes ao endereço e à porta SDP. `trace_files=0` indica perna sem rastreamento. Uma lista de eventos vazia deve ser interpretada com o filtro e a janela utilizados. O tracer observa somente as syscalls selecionadas e pode alterar a temporização do SIPp.

Duas rodadas Docker de 120 s compararam rastreamento nas quatro pernas com rastreamento restrito ao PCMA. Ambas usaram o receptor EVI individual, 4 CPS por classe, PostgreSQL ativo e afinidade separada do ensaio de estabilidade. Cada rodada concluiu 960 chamadas, 4.800 CDRs, 960 sessões e 960 tentativas persistidas. Foram observados 4.776 eventos persistidos com mídia ativa por rodada. Os 1.920 fluxos anunciados por rodada enviaram e receberam 100 pacotes, as amostras de tom passaram, o ICMP de porta inacessível ficou em zero e a listagem final NG ficou vazia.

Os oito arquivos do trace integral e os quatro da rodada PCMA tinham rodapé de término. Nas quatro pernas amostradas na primeira captura, a sequência foi `socket → bind → connect → close`, com bind anterior ao SDP e close posterior ao 200 do BYE. As duas pernas PCMA amostradas na segunda captura repetiram a sequência. A falha das três portas observada no controle anterior continua sem causa estabelecida. QG7 permanece parcial e a comparação de capacidade exige bancada com gerador em outro host e armazenamento de referência.

| Artefato | Trace integral | Trace PCMA |
| --- | --- | --- |
| `mixed.pcap` | `3a9bea07e8d583b8a218767d1f09ccd9e8b2921536c5a6e6d455fac7e973320a` | `000d8e7db2582db90791db09469cc6a33f9432309af470135ef1335c20ffe578` |
| `socket-events.json` | `a78f4254b4aefb943da78d64ad6e7ecabe27690cc39b3b4c7daf75200cfb6c18` | `60ae2caa07fba8e4a9776cf53529d3f1a8faae3d63ad48dba93af7e7ab383a62` |
| `result.json` | `2439e97063221f017d246e767ce84d5c186f48c6b2acc286cfdeec2f8afc8b60` | `aa3198cdcf15e4183e7327c01490ea89b60390010a827e5eadd0328e9700ef20` |

Os artefatos e arquivos por perna estão em `.worktrees/routing-qg7/mixed-cdr-syscalls/` e `.worktrees/routing-qg7/mixed-cdr-syscalls-bridge/` no worktree de validação.

##### Faixa RTP para ensaios prolongados

Ao preparar o controle de 240 s, a primeira tentativa usou a faixa anterior de mil portas por perna. O PCAP parcial registrou `1-57@192.168.57.10` e `501-57@192.168.57.10` anunciando a mesma porta 31000. O ensaio foi interrompido. O SIPp 3.7.3 avança duas portas por chamada para acomodar RTP e RTCP. [Alocação no SIPp 3.7.3](https://github.com/SIPp/sipp/blob/v3.7.3/src/rtpstream.cpp#L1698-L1725)

A faixa passou a ter 2.500 portas por endereço, suficiente para até 1.200 chamadas por perna e margem para tentativas de bind. O validador agrupa pelo endereço e confirma que cada porta pertence à faixa esperada. O observador UDP cobre as novas faixas. A repetição sobre a captura válida de 120 s gerou o mesmo SHA-256 do relatório original, e a captura histórica com falha preservou os mesmos contadores por perna.

A revisão da captura histórica confirmou que os 16 ICMP 3/3 partiram das pernas do gerador. No SIPp 3.7.3, falhas de `connect` e erros de envio tratados como permanentes podem fechar o socket RTP. Atribuir um desses caminhos à lacuna requer o retorno da chamada de sistema e a cronologia do fechamento na execução afetada. [Conexão RTP](https://github.com/SIPp/sipp/blob/v3.7.3/src/rtpstream.cpp#L451-L463) · [Envio RTP](https://github.com/SIPp/sipp/blob/v3.7.3/src/rtpstream.cpp#L679-L695)

O controle com faixa corrigida executou 240 s a 8 CPS com receptor individual e sem `strace`. Em cada classe, 960 chamadas concluíram e ambas as pernas enviaram e receberam 100 pacotes por fluxo. Foram reconciliados 9.600 CDRs, 1.920 sessões e 1.920 tentativas. Houve 9.586 eventos persistidos com mídia ativa. A correlação confirmou 3.840 fluxos anunciados, portas únicas por endereço, zero lacunas, zero ICMPs de destino inacessível e zero sessões NG residuais. As quatro amostras de tom passaram. A validação ficou no Docker em CPUs separadas do ensaio de estabilidade.

| Artefato em `.worktrees/routing-qg7/mixed-cdr-range-240/` | SHA-256 |
| --- | --- |
| `mixed.pcap` | `b5e44eec1ee31b5ba6b5d7b722a4ec20acd173dba1af741d766c87640774da5b` |
| `gaps.json` | `dc8e1b788b0a08f1f1fa1d9bff501e084a9b11500307085feafa73cc6ced323e` |
| `result.json` | `bbaa71cbbe3c12a8e4483fc544c40bb20b008a5e33dbc294b882848087b6b1a0` |
| `summary.json` | `2e0236d7d496507b8a3dfed7ea93e5c7f011b7b96c64c16e95d5d44e2b7d8504` |

##### Comparação EVI por 240 segundos

A repetição com `--evi-batch` usou os mesmos binários, checksums, topologia Docker, afinidade, origem de áudio e oferta do controle individual. Foram conciliadas as seguintes contagens.

| Observação | Individual | Em lote |
| --- | ---: | ---: |
| Chamadas concluídas | 1.920 | 1.920 |
| Eventos CDR persistidos | 9.600 | 9.600 |
| CDRs persistidos com mídia ativa | 9.586 | 9.578 |
| Sessões e tentativas no PostgreSQL | 1.920 / 1.920 | 1.920 / 1.920 |
| Fluxos RTP completos | 3.840 | 3.840 |
| Maior número de sessões NG amostradas | 30 | 30 |
| Sessões NG após a drenagem | 0 | 0 |
| Relatos de EAGAIN | 0 | 0 |

O comparativo demonstra integridade de CDR e RTP sob a oferta local de 8 CPS. A contrapressão ficou abaixo do nível observável nos dois modos. A medição de capacidade QG7 exige séries alternadas com oferta suficiente para observar a pressão, gerador em outro host, armazenamento de referência e os perfis de observabilidade previstos. O ensaio de 72 horas continuou em contêineres e núcleos separados. As regressões Go com `-race -count=1` passaram em `internal/cdrspool`, `internal/system`, `apps/node-agent` e `apps/management-api`.

| Artefato em `.worktrees/routing-qg7/mixed-cdr-range-240-batch/` | SHA-256 |
| --- | --- |
| `mixed.pcap` | `c54ad1a7ec673659149e6d651defb6ab2e71653323715629188cfd2436601cea` |
| `gaps.json` | `e19764da3e8ca6abd2df46713e9032cb9814f7b0fe728857af64abcb79562fc8` |
| `result.json` | `59afd94cee964f54d358961304fe15162def0698696e1e907653cd8a8c9ed307` |
| `summary.json` | `e60e6427381c3f84be254e7abbcaa5f001630161fb75043e471d3376ad60e5fa` |

##### Gerador SIPp em outro host pelo SSH da Lightsail

O SBC e o spool usaram Docker com `--network none` e PostgreSQL 17.12 em contêiner separado por socket Unix. A Lightsail executou as quatro pernas SIPp sob a fila exclusiva. Cada ponta usou um namespace com apenas loopback, cinco endereços `192.168.57.{10,11,20,30,31}/32` e nenhuma rota padrão. O adaptador troca pelo SSH existente apenas os datagramas do perfil de laboratório, com IPs, portas, tamanho do quadro e tempo de execução delimitados. O controlador exige chave de host conhecida, verifica o SHA-256 do pacote enviado e publica o resumo local de modo atômico após conferir a captura.

Para reproduzir, inicie o verificador [da carga mista](#carga-mista-sipp-com-coleta-cdr-ativa) no contêiner `luminor-routing-run-<id-hex>` com `--link lo`, `--seconds 10` e relatório em `/proof/result.json`. Monte os artefatos do gerador em `/generator` como leitura e use `/generator/run/summary.json` no verificador. Provisione os cinco aliases somente no namespace descartável do SBC. Após `result.ready`, execute no controlador a partir do worktree.

```text
python -B lab/verify-mixed-cdr-external.py luminor-routing-run-<id-hex> <diretório-da-prova> /tmp/luminor-mixed-cdr-<id-hex> 10 <fixture-g729>
```

O identificador contém dez caracteres hexadecimais. A prova usa `<diretório-da-prova>/generator` para o volume do gerador, o mesmo intervalo de 10 a 60 segundos nas duas pontas e uma pasta nova no remoto. Acompanhe também a saída do SBC e confira `result.json`. Ative `--evi-batch` no SBC para repetir o outro modo. O relatório lido no SBC preserva a falha se um processo SIPp sair com código diferente de zero, inclusive quando o PCAP e a projeção SQL permitem análise completa.

A regressão local confirmou contadores no cgroup Docker aninhado e uma interface pré-configurada alternativa. A revisão independente encontrou a necessidade de consultar cada rota pelo IP de origem usado pelo processo e distinguir um contador de throttling ausente de um valor zero. A solução rejeita roteamento padrão em qualquer tabela e registra `null` quando o controlador CPU deixa de expor o contador opcional. [Interface de CPU em cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html#cpu-interface-files)

Na primeira tentativa, a fixture foi endereçada relativamente ao diretório anterior e o gerador encerrou antes de chamar. Uma segunda execução completou os fluxos e encontrou divergência nos campos de validade do snapshot. Outra execução concluiu as 80 chamadas, porém o UAS de ponte retornou 253. A reanálise preservou esse erro e identificou 160 fluxos RTP sem direção ausente. A comparação final passou a usar identidades de interfaces e rotas em JSON, excluindo o temporizador `expires`. [Código de saída do SIPp](https://manpages.debian.org/trixie/sip-tester/sipp.1.en.html)

Na rodada aprovada do modo individual, foram 80 chamadas, 400 CDRs, 80 sessões e 80 tentativas reconciliadas, com 361 CDRs persistidos enquanto havia mídia ativa. A captura confirmou 160 fluxos, 100 pacotes por fluxo, tom nas quatro pernas e zero drops no kernel. O RTPengine terminou com zero sessões. A comparação do host preservou endereços e rotas padrão, a fila foi liberada e o Alpha respondeu HTTP 200 após a rodada. O transporte TCP/SSH introduz enfileiramento próprio. QG7 segue parcial para a comparação de capacidade sobre UDP nativo, com armazenamento de referência.

| Artefato | SHA-256 |
| --- | --- |
| `mixed-cdr-external-ssh/mixed.pcap` | `e742ba245984696e42e110411a655b4ef4e9860d228022b0623df30858f495b4` |
| `mixed-cdr-external-ssh/result.json` | `3eee4462e52b9da5341cbcd4f862f9e89efadea83d1cce369160e0cb34df33ae` |
| `mixed-cdr-external-ssh/gaps.json` | `1cea4ac0f99f32bca4ff018edccbc961a35cafa5999ee6a16d95ef6daa4ed48e` |
| `external-stage/repro-3bff41ce6c/mixed.pcap` | `640fa43be8b044902747c319d8db8f5180b0c9039f7f3b83ade6074d975591a1` |

Os artefatos estão em `.worktrees/routing-qg7/` no worktree de validação.

O modo em lote repetiu a prova depois da revisão de isolamento. As 80 chamadas, 400 CDRs, 80 sessões, 80 tentativas e 160 fluxos RTP conferiram. Houve 372 CDRs persistidos com mídia ativa e zero sessões NG residuais. O controlador preservou o código do gerador, o caminho do remoto e o estado da coleta. O wrapper foi recusado em Docker sem um namespace de rede filho antes de alterar endereços. Um controle separado rejeitou endereço obrigatório ausente, rota padrão na tabela 89 e rota por interface inesperada. O relay também passou pelos controles de quadros truncados ou acima do limite, payload inválido e tuple fora da fixture.

| Artefato em `mixed-cdr-external-ssh-batch/` | SHA-256 |
| --- | --- |
| `mixed.pcap` | `1ab295b6d3391ffc70b4dd859d50a08e52392e79fc83b6654b498fc89e256d46` |
| `result.json` | `c2a7c4884cb7bbab1abdd4fb611ea34d7cd5fc3986f63b92c19baa529dbef21f` |

##### PostgreSQL e engines na bancada de referência

A Hostinger reservou `/var/tmp` no ext4 de `/dev/sda1` para os dados do ensaio. O PostgreSQL 17.12 e suas dependências foram baixados pelo APT, conferidos pelos hashes dos índices e extraídos para uma área de laboratório. O processo roda como usuário sem privilégios, sem instalação de pacote ou de unidade permanente. O cluster ouve somente por socket Unix com modo 0700 e autenticação peer. Somente o root local mapeia para o papel PostgreSQL `postgres`. [Conexões e permissões do PostgreSQL](https://www.postgresql.org/docs/17/runtime-config-connection.html) · [Download pelo APT](https://manpages.debian.org/trixie/apt/apt-get.8.en.html)

O executor recebe a raiz do runtime extraído, o diretório de migrações e a base de dados de referência. Ele cria um cluster novo, aplica as migrações em `routing_bench_template`, disponibiliza `LUMINOR_BENCH_PG_SOCKET`, `LUMINOR_BENCH_PSQL` e `LUMINOR_BENCH_PG_CGROUP` ao comando informado após `--`, e encerra o banco ao sair. Para o QG7, mantenha o comando de coordenação na unidade do banco e lance o verificador SBC em uma segunda unidade transitória de cgroup. Passe os três valores explicitamente à unidade do SBC e use `--opensips`, `--rtpengine` e `--publisher-user` com as escolhas da bancada. O verificador rejeita cgroups iguais ou hierarquicamente sobrepostos e exige um UID de sinalização distinto do dono do socket. A prova usou `nobody` para o banco e o candidato OpenSIPS foi verificado como `daemon`.

A Hostinger aplicou 14 migrações e criou uma projeção vazia a partir do template. Uma gravação de controle foi confirmada após CHECKPOINT, parada e nova partida em um namespace sem rede externa. O cluster informou `fsync`, `synchronous_commit`, `full_page_writes` e checksums ativos. Foram recusadas uma tentativa por UID externo ao socket e outra por UID com acesso ao arquivo e fora do mapa peer. Ao final, o socket e o PID do cluster estavam ausentes e o snapshot TCP de 5432 conferiu. Uma consulta ao template pelo socket confirmou o acesso da unidade de prova do SBC ao PostgreSQL em outro cgroup. Os negativos locais rejeitaram armazenamento em RAM e cgroup compartilhado antes de iniciar serviços.

O runtime anterior da Hostinger tinha hashes de módulos e RTPengine diferentes dos usados no comparativo P7. A bancada recebeu um novo bundle com os mesmos binários e módulos conferidos do Docker. Foram confirmados OpenSIPS 3.6.10, RTPengine 12.5.1.31-1, spool e cinco módulos. As dependências foram verificadas, e o candidato RTPengine respondeu `pong` e retornou zero sessões em um namespace descartável. Essa preparação ainda exige prova de carga integrada sobre UDP nativo com gerador externo e séries alternadas para QG7.

| Artefato em `.worktrees/routing-qg7/native-hostinger/` | SHA-256 |
| --- | --- |
| `pg-packages/package-manifest.txt` | `82178717afc4c3f31358bc6d8bdf41c3eec81188708dd00d3fdec2e7843a8678` |
| `pg-durability/migrations-applied.txt` | `8d2a0e2220f52e40ff60feb7db1741203eab2dbf6e05f960333fa6b8a9034207` |
| `pg-durability/witness.txt` | `b308feaf464afa46b9c5bfa696dd7e456ccdcb0e572323b51b98aaced25b3380` |
| `engine-runtime.tar.gz` | `bffef67c37e4c752db4ee8844a4a5b8964a265425b672760581ac76f7c6bdc8d` |

##### Série de EVI sobre UDP nativo na Hostinger

O executor recria o SBC e o gerador SIPp em dois namespaces anônimos conectados por um par veth. Cada ponta tem loopback e uma interface do ensaio, com rotas diretas e endereços `192.168.57.*`. O tráfego SIP e RTP segue pelo veth. O PostgreSQL 17.12 usa socket Unix e ext4 em `/dev/sda1`. As unidades transitórias fixam o SBC nas CPUs 0–1, o banco na CPU 2 e o gerador na CPU 3. O serviço de cada bloco usa um cgroup novo para o SBC. A trava da bancada cobre o ensaio, e o executor compara os endereços e as rotas padrão do host depois do encerramento. [Interfaces veth](https://manpages.debian.org/trixie/iproute2/ip-link.8.en.html#VETH,_VXCAN_Type_Support) · [Unidades transitórias e cgroups](https://www.freedesktop.org/software/systemd/man/latest/systemd-run.html)

Com os runtimes verificados, o repositório e a fixture G.729 em staging no host, execute como root e passe a base em ext4. Sem modos explícitos, a ordem é individual, lote, lote, individual.

```bash
bash lab/run-routing-benchmark-native.sh <postgres-extraído> <engines> <gerador> <fixture-g729> /var/tmp 60
```

O analisador local recalcula o SHA-256 das capturas, verifica as contagens e extrai tempos de estabelecimento entre INVITE e o primeiro 200 por diálogo e CSeq em cada classe. O p95 usa o valor de ordem mais próximo acima do percentil. Execute com TShark instalado.

```bash
python3 -B lab/inspect-routing-benchmark-native.py <diretório-da-série>
```

O piloto de 10 s passou nos modos individual e em lote, com 80 chamadas, 400 CDRs, 160 fluxos RTP completos e zero sessões NG residuais por bloco. O PostgreSQL usou a CPU 2 e o gerador a CPU 3. A afinidade do SBC conferiu nas CPUs 0–1 em ambos os relatórios. As capturas e os snapshots do piloto foram arquivados em `.worktrees/routing-qg7/native-hostinger/native-pilot/`.

Na série de 60 s por bloco, 4 CPS por classe produziram 480 chamadas, 2.400 CDRs, 480 sessões comerciais, 480 tentativas e 960 fluxos RTP por bloco. As duas classes tiveram 100 pacotes por fluxo. A revisão offline dos quatro PCAPs encontrou zero lacunas RTP, zero ICMPs de destino inacessível e zero descartes no tcpdump. Foram 2.374 CDRs persistidos enquanto havia mídia ativa em cada bloco. O pico amostrado foi de 30 sessões e a lista NG ficou vazia após cada rodada. O host preservou os endereços e rotas padrão e a trava ficou livre ao final.

| Bloco | EVI | p95 SIP PCMA | p95 SIP PCMA ↔ G.729 | CPU do SBC | Pico de RAM do SBC | EAGAIN |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Individual | 1,908 ms | 1,920 ms | 5,955 s | 83,2 MiB | 0 |
| 2 | Lote | 2,032 ms | 2,008 ms | 5,979 s | 85,1 MiB | 0 |
| 3 | Lote | 2,133 ms | 2,073 ms | 5,984 s | 84,9 MiB | 0 |
| 4 | Individual | 1,905 ms | 1,928 ms | 5,888 s | 87,3 MiB | 0 |

O resultado aprova a integridade funcional de 1.920 chamadas, 9.600 CDRs e 3.840 fluxos na bancada com UDP nativo. O QG7 permanece parcial para capacidade com gerador em outro host, revezamento das condições sob contrapressão EVI e perfis de observabilidade completos. Os relatórios e as quatro capturas estão em `.worktrees/routing-qg7/native-hostinger/native-abba-60/`. O SHA-256 de `benchmark-summary.json` é `841f1c879d402881e71bdbefed731c781bec0010a674726f7b1e1dbea8365a8c`. O bundle do gerador foi conferido pelo SHA-256 `ff48c03dbd6c6130bdd1c4740fcdb075d45555663406f455fb008edca7345b5e`.

##### Escada de oferta e contrapressão EVI

O executor aceita `LUMINOR_MIXED_CPS` por classe e passa o mesmo valor ao gerador e ao verificador. O padrão continua em 4 CPS por classe. O limite de chamadas simultâneas no SIPp é cinco segundos de oferta mais quatro chamadas por processo. O ensaio valida até 80 CPS por classe para respeitar a capacidade de descritores do gerador e até 1.200 chamadas por classe para caber na faixa de 2.500 portas RTP/RTCP por endereço. A unicidade de endereço e porta é aferida também no PCAP. O analisador calcula a oferta observada usando os primeiros INVITEs de cada classe. [Opções do SIPp](https://manpages.debian.org/trixie/sip-tester/sipp.1.en.html#Call_rate_options:) · [Alocação de portas](https://github.com/SIPp/sipp/blob/v3.7.3/src/rtpstream.cpp#L1688-L1746)

```bash
LUMINOR_MIXED_CPS=16 bash lab/run-routing-benchmark-native.sh <postgres-extraído> <engines> <gerador> <fixture-g729> /var/tmp 20
```

Na escada individual de 20 s por degrau, os binários, codecs, CPUs, veth e PostgreSQL em ext4 foram mantidos. A primeira contrapressão observada apareceu a 32 CPS totais. A escada encerrou no degrau de 48 CPS, em que o SIPp retornou 253 no UAC da classe de transcoding. O PCAP desse degrau confirmou todos os fluxos e a reconciliação SQL preservou os 4.800 CDRs. O resultado funcional do degrau ficou reprovado.

| CPS totais solicitados | CPS observados PCMA / PCMA ↔ G.729 | Chamadas | CDRs | Relatos de EAGAIN | Estado |
| ---: | ---: | ---: | ---: | ---: | --- |
| 8 | 4,000 / 4,000 | 160 | 800 | 0 | PASS |
| 16 | 8,000 / 8,000 | 320 | 1.600 | 0 | PASS |
| 32 | 15,998 / 15,998 | 640 | 3.200 | 4 | PASS |
| 48 | 23,998 / 23,998 | 960 | 4.800 | 42 | FAIL · SIPp 253 |

A análise offline confirmou portas anunciadas únicas e os fluxos nas duas direções nos quatro degraus. A lista NG usada inicialmente limitava a contagem a 64. Os picos de 64 nas rodadas iniciais representam um limite inferior. A rodada seguinte passou a amostrar `statistics.currentstatistics.sessionstotal`, que consulta a contagem total do RTPengine. Em 45 s a 32 CPS ela observou pico de 116 sessões, zero sessões residuais e 7.200 eventos reconciliados. O UAC de ponte saiu com código 253, o bloco reprovou e a série parou nesse ponto. [Contador total no RTPengine](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/statistics.c#L295-L315)

A execução local em Docker a 16 CPS também registrou 253 no UAC de ponte apesar de 320 fluxos completos, zero descartes da captura e 800 CDRs conferidos. O retorno do SIPp e a evidência de mídia são preservados juntos. O SIPp inclui comparações internas de payload no encerramento das threads, por isso o código exige diagnóstico da perna afetada. [Códigos de saída](https://manpages.debian.org/trixie/sip-tester/sipp.1.en.html) · [Comparação RTP no SIPp](https://github.com/SIPp/sipp/blob/v3.7.3/src/rtpstream.cpp#L783-L807)

O relatório `ladder-summary.json` tem SHA-256 `64f7327c70534d9ff59255221be1031fc810af88aeeb299313c76918d7eabd12` e as quatro capturas estão em `.worktrees/routing-qg7/native-hostinger/ladder-20/`. O bloco de 45 s está em `.worktrees/routing-qg7/native-hostinger/abba-45-attempt/`.

A série seguinte de 20 s a 32 CPS aprovou a primeira rodada individual e a primeira em lote. A segunda em lote reprovou com SIPp 253 no UAC de ponte. Os três blocos reconciliaram 3.200 CDRs cada, registraram pico de 116 sessões, zero sessões residuais e zero EAGAIN. Os artefatos estão em `.worktrees/routing-qg7/native-hostinger/abba-20-attempt/`.

Uma rodada diagnóstica Docker com `-rtpcheck_debug` só no UAC de ponte terminou com os quatro códigos zero. O SIPp registrou 7.670 comparações de payload divergentes e 330 verificações sem dados naquele instante, embora as duas threads de playback tenham retornado zero. O PCAP conferiu 320 fluxos e o SQL conferiu 800 CDRs. O `debugafile` tem SHA-256 `662a105a9975c33741b97c42fb196b1c4ccc141c663daa4b6fa5c3450c92ff7d`, no diretório `.worktrees/routing-qg7/mixed-cdr-rate-16-docker-debug/`. A origem dos retornos 253 anteriores permanece em aberto. A versão SIPp 3.7.5 registra correções de RTPCHECK e de encerramento do RTPstream e serve como candidato a uma validação separada. [Notas de versão](https://github.com/SIPp/sipp/blob/v3.7.5/CHANGES.md)

O executor preserva o código de falha da série e continua pelos blocos seguintes quando os processos encerram e o relatório do bloco reprovado está completo. O analisador é estrito por padrão. Com `--diagnostic`, ele escreve as medições disponíveis e os códigos de cada bloco, devolvendo o código de saída original da série.

A série ABBA de 20 segundos a 48 CPS completou os quatro blocos e terminou com status 1. Cada bloco registrou oferta entre 23,998 e 23,999 CPS por classe, 960 chamadas completas, 4.800 CDRs reconciliados, pico total de 174 sessões e zero sessões após a drenagem. Os três primeiros blocos registraram SIPp 253 e o quarto encerrou com todos os processos em zero. A inspeção offline confirmou 1.920 fluxos RTP completos por bloco, portas anunciadas únicas e zero descartes na captura.

| Bloco | EVI | EAGAIN | p95 SIP PCMA | p95 SIP PCMA ↔ G.729 | Código do gerador / SBC |
| --- | --- | ---: | ---: | ---: | --- |
| 1 | Individual | 15 | 3,046 ms | 3,145 ms | 1 / 1 |
| 2 | Lote | 0 | 2,584 ms | 2,764 ms | 1 / 1 |
| 3 | Lote | 0 | 2,441 ms | 2,672 ms | 1 / 1 |
| 4 | Individual | 45 | 3,029 ms | 3,005 ms | 0 / 0 |

O comparativo sob contrapressão preservou 19.200 CDRs e a falha do gerador. Os contadores do modo em lote ficaram em zero nesta execução. A classificação da capacidade QG7 permanece parcial e precisa de séries aprovadas com gerador independente, além dos perfis completos. Os artefatos estão em `.worktrees/routing-qg7/native-hostinger/abba-48cps-20/`; o SHA-256 de `diagnostic-summary.json` é `b8b0fb6f622199b9e5be42393030950a600d5fa656551040f3f6613137fa82d0`.

O candidato SIPp 3.7.7 foi compilado em Docker com TLS, SCTP, PCAP e SHA-256, preservando a versão 3.7.3 nos ambientes de referência. O tarball tem SHA-256 `e55b15f567760e9febeef366a1ab51a5239d197a132ce931b78c826d22d31e69`, igual ao digest publicado. O executável gerado tem SHA-256 `0e5f7d9d62a4082284a998db52a18490ccb04cbb0e2e2f6bd31d09872e55a4ac`. [Release SIPp 3.7.7](https://github.com/SIPp/sipp/releases/tag/v3.7.7)

No Docker, o candidato completou 960 chamadas e 4.800 CDRs a 48 CPS com os quatro códigos SIPp em zero. O validador de mídia reprovou o bloco. O PCAP registrou quatro portas anunciadas sem emissão RTP na classe de transcoding, dois UACs e dois UASs, além de 17 ICMPs de porta inacessível nessas portas. A amostragem UDP registrou 50 observações durante os intervalos de ICMP com as portas correspondentes sem vínculo. Houve 478 dos 480 fluxos esperados em cada perna da classe. A captura tem SHA-256 `81a3d1e457ddf7dc1626045f5ec59f66e5f5bcc3848fef93175f367520c8fe26` e está em `.worktrees/routing-qg7/mixed-cdr-rate-48-sipp377/`.

Na Hostinger, a mesma série ABBA com o candidato SIPp 3.7.7 aprovou os quatro blocos de 20 segundos. Cada classe recebeu entre 23,998 e 23,999 CPS. Por bloco, o PostgreSQL registrou 4.800 CDRs, 960 sessões e 960 tentativas. A captura confirmou 1.920 fluxos RTP completos, portas únicas, zero descartes e os tons amostrados por classe. O pico NG foi de 174 sessões e a consulta final ficou vazia. Os quatro códigos do gerador e do SBC ficaram em zero. A trava foi liberada e o snapshot do host conferiu.

| Bloco | EVI | EAGAIN | p95 SIP PCMA | p95 SIP PCMA ↔ G.729 | CDRs com mídia ativa |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Individual | 28 | 2,894 ms | 2,940 ms | 4.488 |
| 2 | Lote | 0 | 2,432 ms | 2,620 ms | 4.506 |
| 3 | Lote | 0 | 2,883 ms | 2,933 ms | 4.498 |
| 4 | Individual | 45 | 2,695 ms | 2,757 ms | 4.495 |

O SHA-256 de `benchmark-summary.json` é `70beb39cc7eabd5099b42be3d816cdd8d7e5e8741f67b55795811348c769a740`. O relatório e as quatro capturas estão em `.worktrees/routing-qg7/native-hostinger/abba-48cps-sipp377/`. O candidato fica aprovado para esta matriz na Hostinger. A escolha do gerador de referência aguarda a investigação da lacuna no Docker e as regressões nos ambientes suportados. QG7 permanece parcial até a prova nativa com gerador em outro host e os perfis de observabilidade completos.

## Linha do tempo de sinalização e roteamento

A consulta usa os marcos CDR e o Routing Trace já autorizados para a chave de chamada formada por nó, geração e identificador lógico. A interface preserva o escopo de chamada, perna e tentativa. A chave de apresentação distingue fonte, escopo e marco, e a ordenação usa o timestamp original em microssegundos. O console apresenta o horário local em milissegundos. Horários iguais na tela podem corresponder a observações distintas.

O filtro classifica respostas SIP 5xx e 6xx como erro, 4xx como aviso e usa aviso para a interrupção registrada pelo CDR. A decisão de rota permanece informativa e identifica separadamente uma resposta SIP anterior. Filtros persistem entre páginas. O Routing Trace é solicitado quando o operador abre a linha do tempo ou a tabela de decisões. As duas visualizações compartilham a mesma consulta. A interface indica paginação, truncamento e falha da fonte. Uma falha no Routing Trace deixa disponíveis os marcos CDR recebidos.

Atividade A de engenharia convencional na camada administrativa. A revisão independente verificou identidade, autorização, ordem, falha parcial e filtros. A build Vite com TypeScript e a suíte Playwright com Management API simulada aprovaram 16 testes no perfil padrão e 32 com VITE_ROUTING_V2=1 e VITE_ROUTING_V2_DEPLOY=1, em Windows com Node 22.17. A regressão verificou o 503 do Routing Trace, a troca de página, o aviso de interrupção, o failover 503 → 200 e o reaproveitamento da resposta. O ensaio SIP Ladder com API e PostgreSQL reais ficou fora do recorte local. A linha do tempo ainda depende de eventos nativos de mídia, quotas, transcoding e sistema para cobrir essas categorias.

### Emissão nativa de mídia no journal

A atividade A usa `--media-observations` com o perfil Standard do laboratório. A opção ativa o vínculo TM, o consumidor do módulo RTP relay e a assinatura de `E_LUMINOR_MEDIA_OBSERVATION` no mesmo journal de roteamento. A primeira ativação exige reinício do OpenSIPS. O parser do spool precisa aceitar linhas m1 e a migração 16 deve estar aplicada. A configuração padrão mantém o consumidor desativado.

A primeira oferta NG conserva a orientação e até 128 bytes de cada tag. O delete terminal existente copia os contadores antes de liberar ou transferir o reply. A captura confere o identificador da sessão e o nó que recebeu a oferta, e usa o ramo da tentativa mesmo quando o delete usa a sessão inteira. Deletes intermediários de migração MI e diálogos restaurados sem a identidade deixam lacunas. O dado publicado é o contador recebido pelo relay na direção observada.

A fila em memória compartilhada comporta 128 observações. O produtor reserva um ticket em até 16 tentativas de CAS, copia os dados e publica a posição com release. O consumidor dedicado lê em FIFO com acquire e formata e grava fora dos locks SIP e RTP. Cada posição pode ser reutilizada apenas depois de o consumidor concluir a cópia. Durante o encerramento, reservas anteriores ao fechamento podem terminar de publicar. No core padrão, uma reserva abandonada na cabeça pode impedir a drenagem das publicações seguintes até o limite de espera, com aviso no log. O candidato pareado permite avançar após a confirmação de saída de todos os produtores. Os contadores da fila e de EVI ficam disponíveis via MI no módulo `rtp_relay`. A aceitação pela fila é volátil. O contador de confirmação EVI indica retorno do transporte. A durabilidade continua sujeita ao journal e à política de armazenamento. O guard da instalação protege o caminho canônico e suprime a assinatura se a montagem estiver indisponível.

O candidato executou três rodadas em loopback isolado. A emissão ao vivo conferiu os quatro registros com o PCAP, preservou zero no ingresso e ausência no egresso das tentativas 503. Nas atendidas, as duas pernas registraram 8 RTP e 1 RTCP na primeira chamada e 16 RTP e 2 RTCP na segunda. A configuração padrão repetiu o fluxo sem processo gravador e sem m1. No encerramento com o gravador suspenso, a MI confirmou quatro enqueues e zero publicações. Após retomar o processo durante o encerramento, o journal continha os quatro registros. As três rodadas terminaram com zero sessões residuais e zero perdas na captura.

O spool recebeu o journal misto capturado byte a byte. O PostgreSQL 17 reconciliou 14 CDRs, quatro decisões e quatro observações. A repetição do cursor conservou os fatos e uma observação conflitante ficou na fila. A API verificou as duas chamadas, ausência de medição, ordenação de 64 em 65 tentativas e respostas 400, 401, 403 e 404. O controle de montagem em tmpfs preservou só a assinatura canônica e suprimiu a emissão quando a montagem faltou.

QG1–QG6 e QG8–QG10 têm evidência no recorte offline. A revisão independente confirmou o ownership e verificou as correções de drenagem e do guard. ASan e UBSan passaram no decoder, no encoder e na fila, incluindo 2.000 registros de quatro processos. QG7, rotação com o novo consumidor, coleta contínua no Prometheus, continuidade de medições em migração MI e a homologação operacional ficam pendentes.

| Artefato em `.worktrees/p7-live-media-observation-20261215-113853/` | SHA-256 |
| --- | --- |
| live-final/call.pcap | 24a3889b2267977c29968042a32145d70b2b74ccc63175c15db8a0cfc584bfe6 |
| live-final/routing | de76660b85fa5c1fd0ab10a0d57bc834c3ae0cb3514f042df7190ff32bfbbe53 |
| live-final/media.m1 | 4ad8ce0ba16c5b4b1316fdfd52fa5d9ef85cbb4220818b72214aa346325859c6 |
| shutdown/shutdown-metrics.json | ceb875d571c9f160019c77cd9a18c9d0360cff211a75246ac0c25b4b86511963 |
| replay/media-api.json | 893fb694bf927e0da0c8ec03e0f7408511018d7f757365804d03608290f91f29 |
| candidate/modules/rtp_relay.so | 97e3db51522d6f6bb535012c8e2c882a489accd7c98b9829b73003322a1b8c78 |
| candidate/modules/rtpengine.so | 7b2519f260b708d351fb2f91ee3e92dad1f4191c9542f6dfa6849ac245d3dfcb |

#### Emissão de mídia na Lightsail

O candidato `19b6fdf` rodou com os cinco módulos conferidos por SHA-256, sobre OpenSIPS 3.6.10-1 e RTPengine lab18.1 já instalados. O executor usou a fila exclusiva e um namespace descartável com apenas loopback e sem rota padrão própria. O runner `verify-p7-media-concurrent.sh` aceita o diretório dos módulos como segundo argumento e valida o namespace antes de criar endereços. Para reproduzir, chame-o dentro de `unshare --net` sob a trava da fila, com `LUMINOR_LAB_NETNS=1`, `LUMINOR_MEDIA_OBSERVATIONS=1` e o RTPengine instalado no PATH. Repita com `LUMINOR_MEDIA_TEST_SHUTDOWN=1` para provar a drenagem.

Nas duas rodadas, duas chamadas simultâneas tiveram failover 503 → 200 e mídia bidirecional. Os PCAPs provaram quatro m1 por rodada com os mesmos contadores e direções dos deletes NG, 14 marcos CDR, quatro decisões e zero sessões residuais. O teste de encerramento confirmou quatro enqueues pendentes e zero publicações antes da retomada do consumidor. Após a retomada, os quatro m1 estavam no journal. O ensaio não exigiu substituir os módulos instalados ou reiniciar serviços persistentes.

Na primeira coleta, o verificador rejeitou um ping de prontidão enviado antes de o RTPengine estar pronto. O runner passou a capturar somente após o ping de prontidão responder e o verificador estrito passou na repetição. A comparação de rotas desconsiderou apenas a contagem regressiva `expires` da rota IPv6. O fechamento precisou ser conferido após o executor devolver ao usuário a propriedade do arquivo de identificação do namespace. A checagem confirmou rotas e listeners existentes iguais e ausência do namespace em `lsns`.

Os dados brutos estão em `~/luminor-lab/p7-media-19b6fdf.Du91eiJL` no servidor. As cópias verificadas estão em `.worktrees/p7-live-media-observation-20261215-113853/lightsail-stage-final/evidence/`. A projeção no PostgreSQL e a leitura pela API foram exercitadas no contêiner descrito acima. A prova integrada de rotação e Prometheus consta no checkpoint abaixo.

| Artefato | SHA-256 |
| --- | --- |
| live/call.pcap | 8516f22bb67521b8daf8f6bf7d41018ff20297d2ef6ae0403dcaa02a3e5f7cc1 |
| live/media.m1 | 2c775db71220bccc7346cd0eddff06bc40c4260b01f28f0c09fcf36ca9dd28a1 |
| shutdown/call.pcap | 9609c839bd33fdf5d44b50af25461600ff59094c38f9924c289abf3cb81cbde3 |
| shutdown/media.m1 | 1dedc1f7990d5922cb05e72a2e00add5a058761a4b94318af4eeb2aec57c61a8 |
| host-invariants.log | 77307c2f07b44361ae9698a6127394342710747824a5ada87b6c9c290aa536d3 |

#### Rotação do journal de mídia com coleta contínua

A atividade A reaproveita a rota autenticada `/api/v1/sip/metrics`. O gerador só pede a coleta das sete séries de mídia quando `LUMINOR_SBC_SIP_METRICS=1` e o perfil contém a diretiva canônica de emissão. O Node Agent aceita o grupo completo ou a ausência do grupo. O OpenSIPS 3.6.10 expõe esses valores como gauges. A API converte os acumuladores por processo em counters `luminor_sbc_sip_rtp_relay_media_observations_*_total`. Atualize Node Agent e Management API antes de habilitar o grupo no OpenSIPS. O parser das versões anteriores rejeita as novas séries. O contador EVI contabiliza a aceitação pelo transporte. A confirmação do replay é verificada separadamente no spool.

O fixture `verify-sip-metrics-api.sh` usa `LUMINOR_MEDIA_TEST_ROTATION=1`, binários Linux do Node Agent e da API, módulos pré-compilados e Prometheus 2.53.3. O executor troca os arquivos no mesmo filesystem e mantém o predecessor como pendente até observar duas coletas novas, ainda com o descritor do gravador aberto. Em seguida, envia `evi_flat_rotate` pelo socket MI privado, confirma a retirada do inode antigo em todos os processos OpenSIPS e sela o predecessor. O mesmo gravador escreve o lote seguinte no sucessor. O verificador compara as séries em um único instante de consulta e exige os patamares 0, 4 e 8, aceitando valores intermediários durante a publicação.

Na bancada offline e na Lightsail, as 14 coletas consecutivas retornaram `up=1` com zero descartes e erros. A primeira coleta ocorreu após a prontidão conjunta da API e do exportador. O controle anterior retornou 503 com o exportador parado. A API retornou 401 para consulta SIP sem credencial e para uso da credencial SIP na rota de mídia. Cada ensaio reconciliou quatro chamadas com failover 503 → 200, 28 CDRs, oito decisões e oito m1. As capturas confirmaram mídia bidirecional e zero sessões residuais. O spool em Debian 13 offline leu o predecessor selado e o sucessor. O PostgreSQL reconciliou 28 CDRs, oito decisões e oito observações, com igualdade dos fatos e replay sem duplicação.

A revisão independente motivou a âncora única das consultas e a comparação dos acumuladores em patamares estáveis. Em bancada, o fixture passou a criar o journal com modo 0640 para reproduzir o contrato de rotação da instalação. Na primeira transferência à Lightsail, o arquivo compactado de Windows perdeu o modo executável de dois binários. O executor passou a restaurar os modos no diretório descartável após confirmar os hashes. A prova final comparou as rotas, os listeners e a montagem do host e verificou a remoção do namespace. A prova de custo QG7 e a implantação persistente seguem abertas.

As evidências locais estão em `.worktrees/p7-media-rotation-20261215-120422/`. A execução final da Lightsail está em `~/luminor-lab/p7-media-rotation.7ZkJaER1`, com cópias verificadas em `lightsail-stage/evidence/` no diretório local da prova.

| Artefato | SHA-256 |
| --- | --- |
| with-prometheus-handoff/prometheus-history.json | 787b8f586fe66d14ebea50f0fea834aef1295b8f8df16e8df9904459bdffbd70 |
| lightsail-stage/evidence/results/prometheus-history.json | a4af74273f4d68d52698238d567946320db7945f241feb9dc34f8fb6f55fb84d |
| lightsail-stage/evidence/results/rotation.json | c042df29915e9b7fc642aacadc17b5e56d6efbaf4d70937026d840a6f39413ad |
| lightsail-stage/evidence/results/call.pcap | f1164aaf0abbcbc330797e3d6219da220b80eb3cb785c60a6f937983f559138e |
| lightsail-stage/evidence/results/post-rotation/call.pcap | 2be98288635dcf9aaac88c094c9f53bc852fdc20c26a43862bfd655c01be8d14 |
| lightsail-stage/evidence/host-invariants.log | 29bee069aa2eadd292278aab7affe6545eeffa43c7e438a8cfebaec6b004df0a |

#### Contenção do gravador no ensaio de carga mista

O smoke QG7 em loopback isolado ofereceu 4 chamadas/s em cada uma das duas classes por 10 segundos. SIPp 3.8.0 concluiu 80 chamadas e o verificador reconciliou 80 decisões de rota. A classe PCMA gerou 40 registros m1 e a classe PCMA–G.729 gerou 39. A MI registrou 79 enqueues, 79 publicações e um descarte `media_observations_queue_busy`. As métricas de lotação, fechamento, falha de assinatura e falha EVI ficaram em zero. A inspeção da fila mostrou que a sondagem do consumidor e os produtores disputavam o mesmo flag, inclusive com espaço disponível. O resultado reprova a integridade do candidato anterior para este recorte.

A execução está em `.worktrees/routing-qg7/p7-native-media-cost-20261215-122324/smoke/`. O journal `routing.journal` tem SHA-256 `722a8cf67eb31f3a5ad9af87bbb6ee5cef0836fc53cb46055136881ae536edf8`. O PCAP `generator/mixed.pcap` tem SHA-256 `4fca9abb3a7933e367849e374eb82e8f729af6ade86536cd2a30e8919eeb7c88`. Os contadores constam em `sbc.log`.

#### Fila de mídia e custo na carga mista

A fila MPSC separa a reserva de produtores da sondagem do consumidor. O gravador não escreve no contador de admissão. Cada produtor publica sua posição depois de copiar o payload, e o gravador só libera a posição após copiar o registro. Os testes cobriram lotação real, rollover, publicação pendente no fechamento e concorrência. ASan e UBSan passaram em 120 mil registros entre processos. TSan passou com quatro produtores em threads e 40 mil registros. No microensaio ABBA de 100 mil registros por rodada, a fila antiga relatou 2.581 a 5.054 retornos `BUSY` e a candidata relatou zero nas quatro rodadas. A memória compartilhada passou de 56.336 para 57.360 bytes. A revisão independente confirmou a ordem de publicação e identificou o limite de drenagem se uma reserva anterior ao fechamento ficar abandonada.

No smoke corrigido a 8 chamadas/s, cada classe projetou 40 registros m1 e os contadores de descarte ficaram em zero. Na série principal, 20 segundos por bloco renderam 960 chamadas em cada bloco, com duas classes e EVI em lote. O mesmo build rodou em sequência desligada, ligada, ligada e desligada. OpenSIPS, RTPengine e spool usaram as CPUs 20 e 22, PostgreSQL usou a CPU 24 e SIPp 3.8.0 usou as CPUs 26 e 28. O PCAP mediu entre 23,998 e 24,002 chamadas/s por classe. O comparador aceitou apenas as diretivas do produtor como diferença de configuração, exigiu paridade da cadência medida e esperou a projeção do último m1 antes de fechar as janelas de CPU e WAL.

| Mediana por bloco | Emissão desligada | Emissão ligada |
| --- | ---: | ---: |
| CPU agregada por chamada (ms) | 35,715 | 36,399 |
| Pico de memória do cgroup (MiB) | 422,65 | 423,01 |
| WAL do PostgreSQL (bytes) | 16.754.108 | 18.339.668 |
| Bytes do journal atribuídos a m1 | 0 | 226.920,5 |
| INVITE → 200 p95 em PCMA (ms) | 12,358 | 11,163 |
| INVITE → 200 p95 em PCMA–G.729 (ms) | 12,179 | 9,986 |

Os blocos ativos registraram 50 e 60 ms de CPU no processo gravador, com resolução de 10 ms. A CPU agregada inclui engines, coletores e sondagens comuns. O WAL mediano aumentou 9,46%. Os eventos de contrapressão EVI tiveram medianas de 285,5 e 366,5 por bloco. O replay comercial reconciliou todos os registros projetados. A latência p99 variou entre os controles e foi preservada por bloco. O ensaio mede custo com taxa oferecida fixa, e a campanha sustentada com geradores independentes continua pendente.

A matriz aprovou 3.840 chamadas, 19.200 marcos CDR, 3.840 decisões, 1.920 observações nos blocos ativos e zero nos controles. Os PCAPs confirmaram mídia bidirecional, sem novas perdas verificadas e sem sessões RTP residuais. A evidência local inclui o smoke corrigido em `.worktrees/routing-qg7/p7-native-media-cost-20261215-122950/` e a série em `.worktrees/routing-qg7/p7-native-media-cost-20261215-123104/`. O relatório `comparison.json` tem SHA-256 `953dce2320366994024675731d24c3d4103947549f9585a9d990e5d1b7db9220`. O módulo `rtp_relay.so` medido tem SHA-256 `f4e2b88a61ea6567f4f9289c118524bb92697970691b5eca15d6794488ad2456`. O microensaio está em `.worktrees/p7-mpsc-db16e30-queue-evidence/` no checkout principal.

A repetição funcional com o módulo corrigido na Lightsail reconciliou os oito m1 e confirmou 14 scrapes, dois deles durante a troca. A fila exclusiva preservou as rotas, os listeners e as montagens do host, e o namespace foi removido. Evidências em `~/luminor-lab/p7-media-rotation.pgwPkAoc`, com cópias na worktree em `.worktrees/p7-media-queue-contention-20261215-122705/lightsail-stage/evidence/`. O histórico Prometheus tem SHA-256 `32aaff20dcfa0cd044bef68eb3575850691b6e6cdcc2fa45b16d38131bffac5e` e o relatório de rotação, SHA-256 `7e31285fdea9007c5f969155ea59939c0e026621f499de2b08374dbe9bfd47af`.

### Drenagem ordenada do journal de mídia

A variante pareada do OpenSIPS 3.6.10 mantém o gravador vivo no encerramento enquanto o processo principal recolhe os produtores. O gravador fecha as admissões e drena o prefixo publicado. Depois que o processo principal confirma o encerramento dos produtores e publica essa confirmação, o gravador pode descartar uma reserva que nunca foi publicada e retomar a drenagem. Se o limite global de cinco segundos expirar, o processo principal encerra com erro. O caminho de emergência evita a limpeza da memória compartilhada enquanto ainda pode haver filhos ativos. A variante mantém o contrato dos contadores e dos registros m1.

Em Debian offline, o controle com core padrão reproduziu a perda de uma publicação atrás de uma reserva abandonada. Com o par instrumentado, dois produtores distintos foram recolhidos antes de o gravador pular exatamente uma reserva. O segundo ticket aparece uma vez no journal, cujo SHA-256 foi `69bf73620c628a2f1e11496d7086c04f891528e2d11209ea4cd5e1698d7cc540`. O ensaio incluiu SIGTERM direto no gravador. Os controles de timeout e de falha no arranque após o estado RUNNING saíram com código 1, sem publicação e sem declarar descarte da reserva.

O candidato limpo passou três rodadas de duas chamadas PCMA com failover 503 → 200 e RTP bidirecional. As duas rodadas habilitadas publicaram quatro m1 cada, conferidos nas capturas SIP/NG. Em uma rodada o gravador ficou suspenso até o início da parada e drenou os quatro registros após a retomada. A rodada com a configuração padrão não iniciou o gravador e produziu zero m1. Todas terminaram com zero sessões residuais no RTPengine.

A revisão independente cobriu a barreira entre processos, os caminhos de SIGTERM e de falha do arranque e o descarte sob prova de quiescência. ASan e UBSan passaram no teste da fila com produtores em processos separados. Passaram também 92 regressões do lab e cinco testes do harness SIPp. O core limpo tem SHA-256 `d39e9fc6d5245431ecc3523c64e26c6a5be923a3ae0974d9727df296d79b673e` e o módulo rtp_relay tem SHA-256 `c550c189de54ec443abe467220c2574b91b637c44a7517328e065c444d1be70a`. Os resultados locais estão em .worktrees/p7-ordered-media-shutdown-20261215-124710/. Na Lightsail, o mesmo par limpo passou duas rodadas sob a fila exclusiva, em namespace descartável. Foram quatro chamadas com RTP bidirecional, oito registros m1, zero sessões residuais e zero perda de captura. O controle de isolamento confirmou as rotas padrão e os listeners monitorados, além da remoção do namespace. A primeira transferência omitiu o compilador de configuração e parou antes das chamadas. A repetição incluiu esse arquivo e preservou evidências em /home/admin/luminor-lab/p7-ordered-shutdown.fHLqwygT. A instalação persistente do par e a validação de capacidade QG7 seguem pendentes.

### Vínculo nativo entre a tentativa CDR e a sessão RTP

A atividade A habilita a prova com `--media-attempt-binding` em configuração instrumentada com CDR. O compilador usa nó, geração de execução, chamada lógica e número incrementado para o INVITE inicial de saída. A primeira ativação exige reiniciar o OpenSIPS para reservar o slot TM. O analisador de configuração exige declarar a função para subrotas nomeadas, e a execução em C exige `LOCAL_ROUTE`, célula local e INVITE sem tag de destino. As configurações Basic e Standard sem a opção foram comparadas byte a byte com `bf0347c`.

O mesmo worker executa a rota local e o callback TM de saída. O slot guarda uma cópia em memória compartilhada e a libera se a transação terminar antes da transferência. O callback transfere a propriedade à sessão que preparará a oferta. O ponteiro fica protegido pelo lock do contexto RTP e os clones começam sem dono. O diagnóstico de teste registra o digest do identificador NG e a branch depois de liberar esse lock. O slot fica desativado quando a configuração não usa a função.

O candidato OpenSIPS 3.6.10 passou por duas chamadas concorrentes com failover 503 → 200. A captura habilitada confirmou quatro vínculos e dois identificadores NG. As primárias usaram índice interno −1 e as segundas tentativas usaram `br2`. Nas rodadas com e sem a opção, o journal reconciliou 14 marcos CDR e quatro decisões, com mídia bidirecional, zero sessões residuais e zero perdas na captura. O controle desabilitado produziu zero diagnósticos. A troca dos digests entre as chamadas foi rejeitada. Com um re-INVITE em diálogo e retransmissão, a verificação encontrou um único vínculo, da tentativa inicial, 19 mensagens SIP observadas no fio e zero sessões residuais.

QG1–QG6, QG8 e QG9 têm evidência para o recorte de laboratório. Houve revisão independente de ownership, ordem dos callbacks e locks. Um teste unitário dos corpos C usou doubles de TM e memória compartilhada para comprovar validação, falha de alocação, descarte sem callback e ausência de alocações residuais com ASan e UBSan. Cppcheck passou nesse recorte. O build integrado aplicou o patch sem fuzz e os 91 testes Python passaram. QG10 tem build e evidências vinculados. QG7 para o caminho ativo e a homologação na Lightsail ficam pendentes. Antes de habilitar o produtor persistente, defina a transferência do vínculo em substituição de sessão via MI e a política para diálogos restaurados.

Artefatos em `.worktrees/p7-native-binding-20261215-112010/` e prova unitária em `.worktrees/p7-sip-binding-d5a9249cba2540e3ad0a6f9b10e5d260/` na raiz do checkout principal.

| Artefato | SHA-256 |
| --- | --- |
| enabled-final/call.pcap | e94ddd14e6d1b95a20c78b9571bf74cbb6a5f163b7be1e423233bbcfeca4eef7 |
| disabled-final/call.pcap | cdbd5a62ce299851129793ea88d4a03e3dc9f83653997c3de5e273b6775e5a79 |
| reinvite.log | 2c7c8b2d8ec7ac11c12e594eccb9abf8750c14650695d9fdd67a45fe82e0730c |
| candidate-v2/modules/rtp_relay.so | 1c192050832664cd5de1eaca9d62598e714ff265a4da6e2bda8faebd26722e2d |

### Conversão nativa de respostas NG para m1

A atividade A usa o Bencode do OpenSIPS 3.6.10, revisão 777caadd07, cujo arquivo-fonte compactado tem SHA-256 3c1efc45ba181eda6a4e65cb9fb74eb9d9b12872f29ef95ffa615b05dd83dbce. O adaptador recebe as tags explicitamente associadas à tentativa, projeta somente os contadores de entrada e copia os números para uma estrutura de tamanho fixo. O encoder valida a identidade e o horário e escreve a linha m1 num buffer do chamador. O código C novo executa sem alocação dinâmica, operações de rede ou disco. A saída só é substituída quando os dados estão válidos. O código rejeita warning ou erro do relay, tags contraditórias, overflow e contagem ambígua como RTCP multiplexado. A ausência da perna permanece distinta de contadores zerados.

O runner verify-p7-native-media-observation.sh recebe o tarball fixado, o diretório com call.pcap e correlation.json e um diretório de evidências. Ele testa limites e respostas inválidas e extrai quatro replies do PCAP concorrente. Os deletes das tentativas rejeitadas retornaram zero RTP e RTCP na tag conhecida de ingresso. O egresso anônimo permaneceu ausente. Nas tentativas atendidas, as duas pernas retornaram oito pacotes RTP e um RTCP na primeira chamada e dezesseis RTP e dois RTCP na segunda. As linhas C foram reprocessadas junto aos journals capturados pelo spool real. O PostgreSQL projetou 14 CDRs, quatro decisões e quatro observações. Um replay idêntico foi drenado. Um registro divergente ficou na fila e a API preservou as medições iniciais de cada chamada.

O controle com UBSan integral também no Bencode upstream interrompeu numa leitura desalinhada em bencode.c:442. A repetição manteve ASan e UBSan integrais no código novo e excluiu apenas alignment na compilação do objeto vendor. A revisão independente conferiu a posse dos dados, a projeção de tags e a preservação da ausência. A documentação do protocolo NG descreve a possibilidade de contadores na resposta ao delete. [Protocolo NG do RTPengine 12.5](https://github.com/sipwise/rtpengine/blob/mr12.5/docs/ng_control_protocol.md#delete-message)

O teste fornece ao produtor a identidade, a tentativa, a branch e a orientação comprovadas pela captura. Para habilitar no runtime, o próximo vínculo é copiar a identidade do CDR no local_route para a transação TM e transferi-la à sessão RTP selecionada pelo callback, antes de perder o contexto. A tentativa precisa sobreviver ao failover e às cópias de sessões sem duplicar a observação. No delete já existente, o adaptador pode copiar os contadores antes da transferência ou liberação do buffer NG. O consumidor de uma fila limitada assume a formatação e a gravação fora dos locks. A emissão também precisa de teste de saturação, detecção de descarte, encerramento e validação na Lightsail.

| Evidência em .worktrees/p7-native-media-20261215-110445/ | SHA-256 |
| --- | --- |
| native.m1 | ef8e0e90c997dca6029507dd70a95ce56b0d8478a952578affac119bfb5c5a41 |
| replay/media-api.json | 96ac828c7333ec74caa767af0c0987dd32b7d446021ed72234d8353390e15bbd |
| vendor-alignment/ng-sanitizer.log | e3b283a8fe90203ed46da5048719932cee0d9aae82a8b803cbabfae655bad0c7 |


### Medições de mídia na linha do tempo

#### Codec de áudio recebido por perna

O campo opcional `received_audio_codec` descreve o codec predominante recebido no fluxo RTP primário da linha de áudio, no instante da observação terminal. O código do RTPengine 12.5.1.31 escolhe o payload com mais pacotes nesse fluxo e omite o codec quando a amostra está vazia. O histórico usa a identidade da tentativa e a associação pelos tags SIP estabelecida no DELETE. Uma perna sem RTP ou com várias linhas de áudio ativas fica sem codec atribuído. O valor não substitui a lista de codecs do SDP nem a cronologia de renegociação.

O leitor do journal aceita `m3` com 37 campos. Os 21 campos básicos e os 14 slots de qualidade preservam a ordem de `m2`. Os dois campos finais correspondem a entrada e saída, com ao menos um codec no formato `nome/taxa[/canais]`, até 32 bytes ASCII e RTP recebido na mesma perna. `-` representa campo ausente. O spool preserva a identidade e a forma canônica dos fatos anteriores. O PostgreSQL guarda a observação opcional no JSONB existente, e o Console exibe os codecs ao lado da observação final pela API.

A projeção nativa do OpenSIPS usa uma capacidade ABI dedicada. O relay possui o buffer dos dois codecs durante o DELETE, e o adaptador o preenche somente após decodificar os contadores e confirmar os tags. O campo de cada perna fica vazio se duas linhas de áudio tiverem RTP no fluxo primário, mesmo quando uma delas estiver sem codec. Erro nessa extração opcional preserva a projeção anterior. Quando desabilitado ou sem codec válido, o formatador conserva `m1` e `m2`.

Em Standard, `observability.media_codec_history: true` habilita o vínculo de tentativa e a observação de mídia no journal de roteamento. O parâmetro `media_audio_codec` inicia em zero. O instalador exige o metadado Debian `X-Luminor-Media-Observation: m3` nos pacotes de OpenSIPS, configuração e coletor. O launcher e o executor exigem um importador saudável no mesmo inode com `verify-active-media-m3`. Se a confirmação falhar na partida, o launcher retira o parâmetro e pode continuar emitindo `m1` ou `m2` quando o journal está utilizável. A publicação e o rollback solicitados para uma revisão com `m3` exigem que a configuração ativa preserve essa capacidade. Na compensação, a restauração da revisão anterior usa a verificação dos componentes instalados e a guarda normal do launcher.

A restauração a frio valida o artefato sem iniciar o coletor e usa a seleção W2 provisionada. O journal, os segmentos arquivados e a fila podem conter dados `m3` mesmo quando o perfil está com a emissão desabilitada. Nessa situação, a restauração só avança se o executável instalado confirmar leitura de `m3`. O registro da recuperação preserva esse requisito para a retomada pós-commit. O downgrade drena com o coletor compatível e preserva juntos o journal, os segmentos, o cursor e a fila. Quota de conversão, falha de codificação e contador genérico do relay continuam com fontes de evidência próprias.

No Ryzen, 41 regressões Python conferiram a compilação Standard r1/r3, a preservação do perfil legado, as recusas de assinatura duplicada e journal diferente, a seleção W2 com o coletor parado e a restauração de `m3` em cada origem de dados. A suíte Go, o vet e o detector de corridas do executor e do coletor passaram. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-media-m3-guards.WtxP7a` tem SHA-256 `305dbbac178fdcd0280fdc878a3f77d6c083d3ec391b76a6ef9e6ed5d75d7501`. A instalação da composição `56ce1736` confirmou publicação, rollback e as duas orientações Opus no histórico consultado pela API. [Instalação, chamadas e checksums](../installation/v0.1.0-qualification-report.md#composição-de-bancada-com-histórico-de-codecs)

Na candidata `59cfe137`, o PCAP da chamada PCMA após o reboot registrou o DELETE da tentativa recusada nos quadros 18–19, sem codec e com zero RTP recebido. O DELETE da chamada atendida, nos quadros 85–87, registrou `PCMA/8000` e oito pacotes RTP recebidos em cada perna. O índice da extração offline em `LuminorP7Recovery:/root/luminor-p7/v010-ng-codecs.naxfGu` tem SHA-256 `88fa0b0aa4288f7ddee22c5e25e8fc7050c78adfdc1acfb2df35e87a188e882a`.

Em Debian 13 no Ryzen, o manifesto `59cfe137` também confirmou `PCMA/8000` na entrada e `opus/48000/2` na saída, e a orientação inversa na segunda chamada. A auditoria correlacionou a consulta ativa e o DELETE por sessão, tag de perna, endpoint e índice de mídia. Na primeira chamada, a consulta está nos quadros 51–52 e o DELETE nos quadros 53–55. Na segunda, estão nos quadros 79–80 e 81–83. Cada perna tinha 270 pacotes RTP recebidos nas respostas terminais. As chamadas também passaram negociação, tons, RTCP, re-INVITE, rollback e drenagem na fixture. O executor anterior parou antes da mídia porque ainda esperava a revisão Alpha de outra candidata.

O PCAP NG tem SHA-256 `276a950f46d8cd6bb62fa690ba57b7bf54f6615aa8deb4c758ec3881cfbc13b6` em `LuminorP7Recovery:/root/luminor-p7/v010-r3-opus.XhRRfx/evidence/evidence/opus/ng.pcap`. O índice da auditoria está em `LuminorP7Recovery:/root/luminor-p7/v010-opus-ng-audit.LTMkE4` e tem SHA-256 `2b17b73a0c1302bccf9710584fea97bbae05d51c32f570b227cef53d6d25a81b`. A prova confirma a fonte do campo. A emissão do novo formato e a projeção de uma chamada real no histórico exigem a integração do produtor.

Em Debian 13 no Ryzen, ASan e UBSan passaram os limites do formato, as pernas sem RTP, a ambiguidade com duas linhas ativas e os dois DELETEs Opus da captura. Os campos legados do registro gerado conferiram com os do mesmo DELETE formatado em `m1`. O índice de `LuminorP7Recovery:/root/luminor-p7/v010-native-codecs.JjKnmD` tem SHA-256 `a841653c7e89d41d9f941fa980625e33b4fab102f0c0c0c61d21175c88e142f4`. Os dois módulos pareados compilaram em `LuminorP7Recovery:/root/luminor-p7/v010-codec-opensips-build.QN8Tdf`, cujo índice tem SHA-256 `96a841d185539326a11e67f0f514bed156109915052ea49344e1254023d94527`. O patch também se aplicou às três variantes base, recuperação e W2 diferido. A revisão independente conferiu o default, o bit ABI e a vida útil do buffer.

O teste do coletor confirmou a resposta `m3` pelo socket Unix para o journal ativo e recusou importação desatualizada e inode diferente. A suíte Go, o vet, o Race Detector do teste de capacidade e o metadado do pacote Debian passaram no Ryzen. O índice em `LuminorP7Recovery:/root/luminor-p7/v010-media-codec-capability.xYWDEN` tem SHA-256 `1226456ab84bf7c0799f88f02d606cf387ff5d89c342b8e78802439bca5e8803`.

O recorte de leitura passou em Go 1.26.12 e PostgreSQL 17.12 no Ryzen. O replay idêntico manteve um único fato, e uma divergência entre `m2` e `m3` preservou o primeiro registro nas duas ordens. A regressão da API confirmou o campo opcional ao lado dos contadores. Em Chrome, a prova cobriu registros legados, uma perna observada e duas pernas observadas. A revisão independente conferiu as invariantes de compatibilidade e a semântica da apresentação. Passaram a suíte Go, vet e Race Detector da regressão do coletor. O índice em `LuminorP7Recovery:/root/luminor-p7/p7-media-codec-reader.Ri1Rqs` tem SHA-256 `638b64d6250cb2944e981ccca663c5bcfcd9aa80624649e1e765c2a2644655e6`.

#### Recusa inicial de transcodificação no histórico

O registro `mf1` associa a recusa definitiva por quota à identidade de tentativa que o CDR já atribuiu antes do INVITE de egresso. O adaptador classifica a resposta NG efetiva após a seleção do nó. Reconhece os erros exatos de limite de sessões de transcodificação e de limite de conversão. A causa só é publicada na primeira oferta ancorada quando a oferta termina em recusa e a tentativa ainda está sem chave de sessão NG verificada.

O formato é `mf1|nó|geração|chamada|tentativa|segundos|microssegundos|transcoding_quota`. O fato ocupa a mesma chave imutável que uma observação terminal de mídia da tentativa. A API expõe `offer_refusal` em `GET /api/v1/call-intelligence/calls/media`. O Console mostra o motivo na mídia por tentativa e na linha do tempo. A recusa fica restrita à causa, à identidade e ao horário. Uma tentativa posterior bem-sucedida conserva a própria observação. A exportação comercial recusa a combinação contraditória de oferta recusada e SIP 2xx para a tentativa selecionada.

O spool anuncia `mf1` em `media-offer-refusal-format` e confirma o mesmo inode do journal com `verify-active-media-mf1`. A restauração confere a capacidade do leitor ao encontrar `mf1` no journal, em segmentos arquivados ou na fila, e guarda esse requisito na retomada pós-commit. Enquanto houver fatos `mf1` retidos, mantenha os leitores do spool e da API em versões compatíveis.

No perfil Standard, `observability.media_offer_refusal_history` habilita a emissão e usa o journal do Routing Trace. O valor padrão é `false`. A opção pode ser usada junto de `observability.media_codec_history`. Os dois formatos compartilham uma assinatura de evento no OpenSIPS. Na instalação, o pacote de configuração, o módulo OpenSIPS e o spool devem declarar `X-Luminor-Media-Offer-Refusal: mf1`.

A ativação exige que o spool prove suporte a `mf1` no inode ativo do journal. Se a prova falhar durante a partida, o launcher desabilita a emissão `mf1` e mantém a sinalização. A publicação e o rollback explícito para um perfil com `mf1` exigem a opção ativa. A compensação e a restauração a frio verificam a capacidade estática antes de repor o artefato. O launcher repete a prova no journal ativo ao subir o serviço.

No Ryzen, passaram 29 testes do compilador, 14 testes de captura e restauração, a suíte Go, `go vet` e o detector de corridas para o deploy e o spool. Os dois frontends compilaram com TypeScript e Vite. A revisão independente apontou a soma das esperas antes de iniciar SIP e o requisito de armazenamento durável no restore. As provas de leitura passaram a compartilhar uma janela. O helper legado direciona a restauração de `mf1` ao fluxo durável antes de alterar o banco. Os pacotes foram verificados em `LuminorP7Recovery:/root/luminor-p7/v010-media-mf1-config.IENj3f`.

No Debian 13 limpo do Ryzen, com Alpha `b06809c1`, o manifesto `61214f6e` passou pelo instalador e pela verificação dos 40 arquivos com a CLI. Com o spool mascarado, o preflight offline confirmou `m3` e `mf1` e a confirmação ativa falhou. O OpenSIPS voltou a responder a OPTIONS em até cinco segundos com os dois emissores desabilitados e voltou a habilitá-los após a retomada do spool.

O executor publicou o perfil de ponte e depois o perfil PCMA → Opus. Com quota zero de conversão, o PCAP confirmou a causa NG, o chamador recebeu SIP 503, e nenhum INVITE chegou ao egresso. A API retornou `transcoding_quota` na tentativa 1 da chamada identificada pelo CDR. Depois do rollback, a chamada PCMA entregou oito pacotes RTP e um RTCP em cada sentido. O fato `m3` da chamada de controle registrou `PCMA/8000` nas duas pernas. O destino P8 recuperou os dois fatos byte a byte pela API e completou uma nova chamada PCMA. [Restauração no mesmo manifesto](../installation/restored-clean-debian13.md#restauração-das-recusas-por-quota-em-61214f6e)

| Evidência da ativação | SHA-256 |
| --- | --- |
| Índice das regressões integradas em `LuminorP7Recovery:/root/luminor-p7/v010-media-mf1-guards.HtfU7q` | `3e674f946b5f58974e3d2137d4d14ddc319c5b02e460a6c54699f61ecc52ae7f` |
| Pacote de configuração | `07a0c5a91fad23f0f18d2eb63b8a39be39db3205d988ef12bea51c69303e2f29` |
| Pacote de módulos OpenSIPS | `2f0014541e68e10f8a42608c5d78b2237dbcdfbf8d6f825f4ec0988a798be39c` |
| Manifesto da candidata interna | `61214f6ec871b5ac3dedc05c910e6b3747b2711b00680ecc68633a5b87e61740` |
| Índice da chamada instalada, em `LuminorP7Recovery:/root/luminor-p7/v010-mf1-installed.ZvC6OG` | `d84aae3a440a63f5055b340a13c5b217fba58d2149820d78c38c9f5956b6f42f` |

A repetição na VM de origem P8 capturou os fatos `mf1` e `m3` no snapshot cujo manifesto tem SHA-256 `ed4002ccd3882abb3bd62a850af73cc66b734be7a4ee9110508abfeb00d03b21`. As duas consultas autenticadas têm SHA-256 `581eebc1ce01e51e58255b276191320e0468a9e4dcfb6b6cb5756b5ccb4d4a4d`. O índice da origem tem SHA-256 `b3a3fcf1e7ed2e4aa25746a6d3dc8ff5baeb158ffe7d3c7997c6526b4e36dfcc` em `LuminorP7Recovery:/root/luminor-p7/v010-mf1-restored.XHJrLG/capture`.

O parâmetro nativo `media_offer_refusal` começa em zero. A integração da seleção pelo perfil, do preflight e da prova com uma chamada real no Debian instalado segue pendente. No Ryzen, os módulos pareados compilaram, as três variantes aceitaram o patch e ASan e UBSan passaram a classificação e a serialização. O PostgreSQL comprovou replay idempotente e preservação do primeiro fato em conflito. A consulta autenticada, a exportação, a guarda do inode e os testes de recuperação passaram. O teste do Chrome confirmou a causa na mídia e na linha do tempo.

| Evidência no Ryzen | SHA-256 do índice |
| --- | --- |
| `LuminorP7Recovery:/root/luminor-p7/v010-media-refusal-modules.POZaOH` | `1817c519751c1136e27614e3c9bbe0fba1c6af7d8e381a02349bb648415025af` |
| `LuminorP7Recovery:/root/luminor-p7/v010-native-codecs.YOxd3k` | `34a445648899e88b7733f39940a7723680513d98040f1af730221cbd50cf614c` |
| `LuminorP7Recovery:/root/luminor-p7/p7-media-refusal-reader.g2aPzC` | `d743ab6347327c46403fca474cb80e939338b30fce9f36c3235e996b2d5481d3` |
| Pacote do coletor com os metadados `m3` e `mf1`, em `LuminorP7Recovery:/root/luminor-p7/v010-media-refusal-deb.f8BHG5` | `f9a7f911618fd9b0e5d5a4b82ecc20bde83a41497e16858392959a99a2b43337` |

#### Validação da identidade e dos contadores

A consulta de mídia e a exportação comercial conferem a tentativa e o horário de cada fato com as colunas persistidas em `call_media_attempt`. Qualquer divergência retorna HTTP 503. A consulta lê até 65 fatos ordenados pela tentativa, devolve até 64 e sinaliza truncamento. Uma sessão existente sem observações retorna uma lista vazia. A sessão ausente retorna HTTP 404.

No Ryzen, Go 1.26.12 e PostgreSQL 17.12 em namespace isolado reproduziram HTTP 200 na consulta anterior com a tentativa divergente. A regressão passou com o leitor corrigido, incluindo divergências de tentativa e horário nos dois endpoints, RBAC, lista vazia, sessão ausente, truncamento e preservação de um contador de erros medido. A revisão independente confirmou o limite aplicado antes da junção e o escopo da consulta. Passaram `go test ./...`, `go vet ./...` e o Race Detector da regressão PostgreSQL. O índice em `LuminorP7Recovery:/root/luminor-p7/p7-media-identity.WezbEv` tem SHA-256 `8712a3339ac37c4a7647aac9502af875d1d2c68a582f2768b26ee4d7dfb35c12`. O contador do relay registra erros de recebimento no fluxo. A atribuição de uma falha à transcodificação tem evidência própria.

A categoria **Mídia** mostra uma observação final por tentativa, no horário retornado pela fonte. O painel **Mídia por tentativa** carrega os dados sob demanda e compartilha a resposta com a linha do tempo. Um contador de erros positivo gera Aviso. Zero medido, fluxo ausente e dados truncados recebem os respectivos tratamentos de apresentação. Um erro de autorização ou coleta mantém os eventos das outras fontes visíveis. A observação registra o que o relay mediu naquele retorno terminal. Perda, jitter, MOS e diagnóstico de causa exigem as respectivas medições.

A atividade A se concentra na projeção no navegador. A revisão independente conferiu o contrato e o compartilhamento da consulta (QG1 e QG10). O build e 33 testes do console passaram em Chrome no Windows com habilitação dos fluxos de edição e publicação V2. Duas fixtures dedicadas ficaram fora dessa execução. O mock verificou carregamento, recusa por RBAC, aviso de truncamento, zeros, erros e uma requisição por consulta (QG2, QG6, QG8 e QG9). A primeira execução não encontrou o Chromium gerenciado pelo Playwright. A repetição usou o Chrome instalado via `PLAYWRIGHT_CHROME_EXECUTABLE`.

A prova dedicada passou com PostgreSQL 17, spool e Management API em contêiner sem rede. A fixture verificou o PCAP de failover, reconstruiu os m1 das respostas finais NG e projetou 14 marcos, quatro decisões e duas medições de duas chamadas. O Playwright consultou uma chamada e confirmou a observação apenas na tentativa 2, depois da resposta 503 na primeira tentativa, com oito pacotes RTP e um RTCP por perna. O browser fez uma consulta a cada fonte, CDR, rota e mídia. O cenário mede a projeção de uma captura reproduzida. As provas nativas de emissão permanecem nas seções próprias, e QG7 de capacidade sustentada continua aberto.

| Arquivo em .worktrees/p7-media-timeline-20261215171520/ | SHA-256 |
| --- | --- |
| playwright-live.log | 87cf05101e17f7f94091ee07095abfa7d71292ea31c6b0f16c6e0c26212dc754 |
| api-controls.log | 41aa7453a4f81bbbfd208052e95254bdc625af5eba4ccc4f6bf62dcea4689334 |
| call.pcap | 2d7adff7968e8498a25ad695fd2fc3174b3959761c9730d07bb7ac11f6c67ad0 |

### Qualidade RTCP na resposta final NG

A prova de engenharia convencional A usou o RTPengine 12.5.1.31 do pacote integrado. O runner `lab/verify-p7-rtcp-quality.sh` inicia CQ e LQ separadamente em Debian 13, em contêiner sem rede. Monte o repositório em `/src` somente leitura, o diretório que contém `rtpengine.deb` em `/package` somente leitura e um diretório novo de evidências em `/proof`. O teste troca RTP PCMA em ambos os sentidos e verifica o encaminhamento byte a byte. Os relatórios RTCP controlados usam dois SSRCs de origem, um por perna. O SR tem um timestamp distinto por fonte e rodada. Depois do teste, o verificador lê o PCAP com tshark, casa o LSR ao SR da outra ponta e subtrai o DLSR para comparar o RTT por perna com o valor em microssegundos da engine. A tolerância é de 5 ms entre a captura e o processamento. Os relatórios são sintéticos, incluindo o DLSR. Essa comparação valida as unidades e o cálculo, sem medir latência física, perda de rede ou qualidade percebida. [RFC 3550, seção 6.4.1](https://www.rfc-editor.org/rfc/rfc3550.html#section-6.4.1)

O NG devolveu jitter de 20 e 40 ms, perda reportada de 12% e 25%, perdas acumuladas informadas de três e cinco pacotes e MOS em décimos. No CQ com RTT, o delete devolveu 21.907 e 28.752 µs de RTT médio por perna. Sem RTCP, assim como no controle com RR e LSR e DLSR zerados, a resposta ficou sem a amostra de qualidade. Com LSR sem correspondência e DLSR presente, LQ apresentou jitter, perda e MOS com RTT zero. CQ não apresentou a amostra nesse controle. RTT zero nessa resposta significa RTT indisponível. O SSRC externo identifica quem gerou o relatório. O jitter e a perda descrevem o fluxo que essa ponta recebeu. Neste recorte há um único SSRC remoto por perna, o que permite atribuir a medida pela associação de ingresso e egresso. O agrupamento de vários SSRCs pelo RTPengine exige uma prova adicional antes de atribuir medidas por fluxo. [RTPengine 12.5.1.31, tratamento de RTCP e cálculo MOS](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/ssrc.c)

Na captura anterior do failover, os quatro deletes do OpenSIPS incluíram to-tag e omitiram from-tag. Na bancada direta, a mesma forma conservou os streams e as medições iguais ao query. O controle com from-tag devolveu tags e SSRC vazios no delete, apesar de o query imediatamente anterior conter as medições. Todas as dez sessões foram removidas. As consultas adicionais serviram à verificação da bancada. A integração deve começar pelo delete já emitido, mantendo a medição indisponível quando a associação for ambígua e sem alterar o m1 existente. Ainda faltam a emissão versionada, a persistência por tentativa, o failover SIP com relatórios válidos, múltiplos SSRCs e o custo sustentado. [RTPengine 12.5.1.31, estatísticas NG](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call_interfaces.c)

A revisão independente inspecionou as duas capturas e motivou conferir os seletores, os streams terminais e o vínculo pelo LSR. Cada PCAP final tem 256 quadros e zero descartes de captura. A sintaxe Bash e 104 regressões Python do laboratório passaram em Debian offline. Os controles adicionais rejeitaram um cenário ausente, um vínculo de perna removido da resposta final e um PCAP trocado. A prova registra QG1, QG2, QG3, QG8, QG9 e QG10 para a bancada. O caminho de produção permanece fora da alteração.

| Evidência em .worktrees/p7-rtcp-quality-wire-20261215/ | SHA-256 |
| --- | --- |
| cq.pcap | 8cc100156683b271315363d075d08415e91db803124d397ecff47b62d8cc3bc9 |
| lq.pcap | d168bf7b8b041895a5af6c3b02c8cc524fc1f9fc55f059315f83cdc7ba24b186 |
| cq.json | c674536dc993073e5af78d5160e6da966a026a8b97ba482be8bdfac54a0c4f9f |
| lq.json | 48f9ebfd12a3996abb4921c2a2226fdb842ceff00f17d5004b58bb5c6c8a126f |
| Binário RTPengine extraído | bcd7265c3d20767532f5dcdd825e6ce827fcb1c63a1d9f3922de7c817e7d3a9e |

#### Qualidade RTCP em failover SIP concorrente

Com `LUMINOR_MEDIA_TEST_RTCP_QUALITY=1`, a fixture concorrente usa SR/RR sintéticos distintos por ponta e o modo LQ. As duas ofertas primárias estão em andamento antes dos 503. As duas alternativas atendem e recebem PCMA nos dois sentidos. A segunda chamada continua enviando oito pacotes RTP e um par SR/RR por ponta depois do delete da primeira. O verificador correlaciona o INVITE com o CDR e Routing Trace, delimita as operações NG de cada sessão e confere se from_tag termina no chamador e to_tag no destino atendido. Os SSRCs de entrada e saída identificam, respectivamente, a ponta que reportou e a fonte medida neste cenário com um fluxo por perna. O RTT por perna foi comparado com SR, LSR e DLSR da captura, com tolerância de 5 ms. Os controles negativos rejeitaram a inversão das tags e a troca das amostras entre chamadas.

No Debian 13 offline, a rodada padrão e a rodada com relatórios completos passaram. Na segunda, as quatro pontas reportaram respectivamente jitter de 20/25/30/35 ms e perda de 6/9/12/15%. Os valores foram fornecidos pelos relatórios de teste. O PCAP verificou encaminhamento sem perdas. Os deletes dos dois 503 não retornaram qualidade. Cada delete 200 preservou o mesmo conjunto de medições do query anterior, com uma amostra por ponta na primeira chamada e duas na segunda. Os quatro m1 existentes conferiram com as respostas capturadas sob ASan e UBSan. A revisão independente conferiu as capturas e motivou o negativo de inversão das pernas. Passaram 104 testes Python. A primeira montagem local exigiu copiar os módulos para um diretório Linux legível pelo usuário OpenSIPS.

Na Lightsail, a repetição sob a fila exclusiva confirmou 14 marcos, quatro tentativas de rota, quatro m1, duas chamadas finalizadas e nenhuma sessão NG residual. As interfaces, rotas, listeners e o firewall conferiram antes e depois, o namespace foi removido e o Alpha respondeu HTTP 200. A primeira execução concluiu as chamadas, mas o leitor sem privilégios não pôde abrir o arquivo de evidência da identidade do namespace. A repetição verificou esse arquivo com leitura privilegiada. A bancada cobre a fronteira NG. A próxima etapa integra qualidade versionada ao journal, à projeção e à consulta por tentativa. Múltiplos SSRCs por perna e o custo sustentado ficam abertos.

| Evidência | SHA-256 |
| --- | --- |
| Local `.worktrees/p7-rtcp-sip-20261215-final/quality/call.pcap` | f498cce07a38fe8b110d144ba9de13da1d8d9e12c76e910754b4f84bc8ff24f9 |
| Local `quality/correlation.json` | 6f1c546a1b6f3aded61c86ea26723d3b7749ebc202e7e69e9f2310b289b4ac3c |
| Local `native/wire-controls.log` | 37ebbbed7fea6309ebfc21d8d9e637589740cf0614250c9ddb052d4304e07e1c |
| Lightsail `~/luminor-lab/p7-rtcp-sip.ylvdOKor/quality/call.pcap` | de6c5992c1956c85bfef2051bf9ec193c77f54ae3dee10b900b2fe708f484046 |
| Lightsail `quality/correlation.json` | 3ed0bf6de1b91a23bf62b433de3c4acb06f8a17a9f839429db125333fc51b26e |
| Lightsail `quality/media.m1` | 588619a0db6130c428ae31ed99357e0ee5ecb61ba1334599b7a1ba37dcd0dcad |

#### Replay e exibição de qualidade RTCP m2

O journal de roteamento aceita m2 como representação do mesmo fato terminal de mídia. São os 21 campos de m1, com a versão substituída por m2, seguidos de dois blocos de sete campos. Na ordem, os blocos representam a perna de entrada que reportou e a de saída que reportou. Cada bloco traz SSRC reportante, SSRC da fonte medida, amostras, jitter em milissegundos, perda percentual reportada, MOS em décimos e RTT da perna em microssegundos. Sete hífens indicam bloco ausente. Um hífen no último campo de um bloco presente indica RTT indisponível. Pelo menos um bloco precisa estar presente. Zero de jitter e perda é valor medido. O leitor exige RTCP observado da ponta que reportou e RTP positivo da fonte oposta. Se há dois blocos, os SSRCs precisam ser recíprocos. O emissor deve preservar o m1 quando os dados não permitirem associar a amostra a uma única fonte.

A precedência do fato gravado continua imutável. Ambos os formatos usam a mesma chave e sequência. Uma repetição idêntica é idempotente. Uma representação divergente para a mesma tentativa mantém a primeira observação e a entrega divergente pendente. A coluna JSONB de m1 comporta os campos opcionais, dispensando migração. A API devolve "rtcp_quality" dentro da perna reportante, com o mesmo RBAC do endpoint de mídia. O console identifica as duas pontas e omite a tabela quando nenhuma tem medição. Uma perna sem dado na tabela e um RTT ausente aparecem como Sem medição.

Atualize o spool antes de habilitar o emissor m2. O spool antigo interrompe o replay ao encontrar m2 no journal e rejeita na entrega os fatos m2 que já chegaram à sua fila. O rollback do consumidor depende de drenar as filas e retirar da janela de replay os segmentos com m2 pelo procedimento de retenção e recuperação existente. A API antiga consegue ler a projeção e omite a qualidade. O coletor de benchmarks reconhece m1 e m2, conta os bytes de ambos e compara o fato integral do journal com o PostgreSQL, incluindo as medições de qualidade. A regressão reprovou divergência de jitter, booleano no lugar de zero e RTT zero no lugar de uma medição ausente. Os quatro fatos de mídia do replay também foram decodificados pelo coletor e conferiram com as respostas reais da API. A execução desse controle em Debian evita a dependência POSIX ausente no Python nativo do Windows.

O runner "lab/verify-call-timeline-live.sh" usa "LUMINOR_CALL_TIMELINE_REPLAY_QUALITY=1" para reproduzir a prova. Monte o repositório somente leitura em /src e forneça em /proof os binários do spool e da API, Goose e binaries.sha256. O subdiretório capture contém call.pcap, correlation.json, attempts.r1, media.m1, journal e input.sha256 da prova de failover. O adaptador valida o hash do PCAP e conserva o horário e a identidade m1. Na fixture sem rede, o spool projetou dois m1 de recusas e dois m2 de tentativas atendidas. O PostgreSQL 17 com fsync ativo validou replay idêntico, conflito m1→m2 e m2→m1 e conflito entre duas medições m2. O Playwright passou 33 regressões com fixtures e duas provas adicionais com API real. A prova m2 reconstrói o journal a partir da captura SIP já validada e a prova legada estabelece a chamada SIP na própria fixture. Passaram go vet, go test com Race Detector, 104 regressões Python e a revisão independente. O resultado cobre o consumidor e a apresentação. A emissão nativa m2, a homologação persistente e QG7 permanecem pendentes.

| Evidência em .worktrees/p7-rtcp-m2-20261215/ | SHA-256 |
| --- | --- |
| quality-api.json | ef32efca907d3f11f890fc1610ae5ba8d9373b76369625d096cc4c01e54612ea |
| postgres.log | 1228b739e827c96f9bc4fceff16543ace2d370812040c24cc8e105d28be48c91 |
| playwright-live.log | b972227392f3d6eaae4ce5c3b4abc7bb992c8a153b54d182c0211266f1e4c942 |
| playwright.log | d8cf931edea84b08405a89261e0a1496127e4ed503cadb1c580719740ec66674 |
| binaries.sha256 | 9357d172ab86b34d7f756257fdeafb166dae40df76ee7b6526632a5beb6abcf5 |

#### Emissão nativa m2 pelo OpenSIPS

O patch incremental para OpenSIPS 3.6.10 reaproveita a resposta do delete final do RTPengine. Somente o módulo que anuncia a capacidade na sessão fornece o campo acrescentado ao fim da estrutura de troca. O adaptador lê o campo antes de liberar o Bencode e copia os números para a observação de tamanho fixo. O gravador existente escolhe m1 ou m2 fora do worker de sinalização. A opção acrescenta 7.168 bytes aos 128 slots da fila. A coleta tem orçamento independente de 4.096 visitas e reaproveita o fluxo de controle NG e o transporte EVI existentes. A alternativa de emitir um query adicional adicionaria uma operação de controle no encerramento, dispensada pela resposta terminal confirmada na versão fixada.

A opção de módulo "media_rtcp_quality=1" só pode ser ligada junto com "media_observations=1". O padrão continua m1. Atualize o spool antes de habilitar a opção no artefato OpenSIPS. A configuração da fixture usa "LUMINOR_MEDIA_TEST_RTCP_QUALITY=1" e "LUMINOR_MEDIA_TEST_NATIVE_RTCP_QUALITY=1". O compilador de perfis continua sem gerar a opção. Uma amostra só é atribuída quando os dois tags confirmados identificam um par recíproco e único de SSRCs no snapshot do delete. Se houver múltiplos SSRCs, fonte ou tag ambígua, contador fora de faixa ou orçamento excedido, o gravador preserva m1. Uma perna sem relatório pode coexistir com outra válida. A média do NG identifica quem reporta. A prova atual cobre chamadas com uma fonte por perna durante o ensaio. A associação histórica de amostras através de transições de SSRC permanece pendente. [Código fixado do RTPengine 12.5.1.31](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call_interfaces.c)

Em Debian offline, cada par novo fez dois failovers 503 → 200. O modo desligado emitiu quatro m1. O modo ligado emitiu dois m1 para as recusas e dois m2 para as alternativas atendidas. O controle de desligamento ordenado drenou quatro m1. As duas combinações de relay e adaptador NG de gerações diferentes preservaram quatro m1 e zero sessões residuais. A inicialização recusou valores de opção inválidos e qualidade habilitada sem observações. ASan e UBSan verificaram o maior formato, buffer curto, os controles de associação e orçamento e a igualdade dos quatro registros nativos com o PCAP. Passaram 105 testes Python e a revisão independente. Neste checkpoint, a variante "recovery=1" ainda parava em um hunk de "3.6.10-publish-media-observation.patch", também reproduzido em 9192629. [Correção e regressões posteriores](media-codec-transitions.md#série-de-patches-da-variante-recovery) As variantes padrão e ordenada com "recovery=0" passaram.

Na Lightsail, o core e os módulos pareados foram carregados em namespace exclusivo sob a fila. Dois failovers produziram 14 marcos CDR, quatro fatos de rota e dois m1 e dois m2, com zero sessões NG residuais e zero descarte na captura. As verificações de interfaces, rotas, listeners e firewall conferiram. O namespace foi removido e o Alpha respondeu HTTP 200. O replay local consumiu os registros remotos sem converter m1 em m2: o adaptador só conferiu os hashes e o vínculo com o PCAP antes de montar o journal. PostgreSQL, API real e Playwright confirmaram qualidade apenas nas tentativas atendidas. A prova funcional não instala permanentemente o candidato e não estabelece capacidade comercial.

| Evidência | SHA-256 |
| --- | --- |
| Lightsail `~/luminor-lab/p7-rtcp-sip.n724uH8J/quality/call.pcap` | 11db99d8626d727b02ca25da74257b1475e25ee3144fbfd6ecad45c2fa231ba3 |
| Lightsail `quality/correlation.json` | e2ba37979137e5b3019d0c5fcf531a9d03b08e683f52f0c40194cebb0b49d9b4 |
| Lightsail `quality/media.mixed` | ec2be639b782edfa5a3e01a746edd052f23ef6ff1fd74d8e8ce929ff6d736c58 |
| Local `.worktrees/p7-rtcp-native-m2-20261215/lightsail-e2e/quality-api.json` | 875e00683b98aac1dd5e7c8755a74774979615c2c231f0c2498d6975004d006c |
| Local `lightsail-e2e/playwright-live.log` | 1a28253830e5b97aa51f60bad0b1525a09dfccb573fd23cda37a9779ea321586 |
| Local `final-sanitizers/wire-controls.log` | 9439448bad636faa89ba661d0278902178a69abfe4ceaab55e31e3dbcb78a950 |

### Persistência de mídia por tentativa

A migração 00016 registra um fato imutável por nó, geração, chamada lógica e tentativa de egresso. O tipo media.finalized descreve os contadores recebidos no relay para RTP e RTCP nas pernas de entrada e saída. Um fluxo ausente fica omitido. Valores presentes podem ser zero. A observação inclui horário em microssegundos, digest SHA-256 do identificador NG e branch quando disponível. O esquema não depende da chegada anterior do CDR ou do Routing Trace. A consulta exige a existência da chamada comercial.

O formato m1 do journal de roteamento possui 21 campos. Após a versão vêm nó, geração, chamada lógica, tentativa, segundos, microssegundos, digest NG e branch. Os doze campos restantes são quatro trios de pacotes, bytes e erros, na ordem entrada RTP, entrada RTCP, saída RTP e saída RTCP. Ausência de branch usa hífen. Um fluxo indisponível usa três hífens. O emissor precisa fornecer ao menos um trio completo. Na fila, a sequência é 2^36 mais a tentativa. A entrega confirma SQL com synchronous_commit e trata a mesma observação reapresentada como sucesso. Um conflito preserva a medição original e deixa a reapresentação na fila, que pode reter entregas posteriores. Cada retry deve conservar os valores, inclusive o horário observado.

Aplique a migração e atualize o leitor antes de habilitar qualquer emissor m1. O leitor anterior pausa ao encontrar esse formato no journal compartilhado, mantendo o cursor. A regressão deste recorte usa os componentes Go e o PostgreSQL integrado. A emissão nativa ainda precisa transferir a associação explícita da tentativa e os contadores da resposta NG, com a persistência fora dos locks da engine.

O endpoint GET /api/v1/call-intelligence/calls/media usa node, boot e logical_call com o escopo siptrace:read. Retorna até 64 tentativas em ordem e indica truncamento. Uma chamada conhecida sem observações devolve uma lista vazia. O painel Mídia por tentativa carrega sob demanda, identifica a origem dos contadores recebidos e distingue zero medido de fluxo sem medição. A migração ajusta os privilégios dos papéis existentes e o instalador concede os mesmos privilégios aos papéis provisionados depois da migração. O writer recebe SELECT e INSERT e a API recebe SELECT.

Em Debian 13 isolado, um script de laboratório conferiu o hash do PCAP anterior e derivou dois registros m1 dos deletes finais e seus contadores por perna. O spool real projetou os dois registros no PostgreSQL 17 juntamente com os 14 CDRs e as quatro decisões de rota. A reabertura do cursor repetiu o journal e conservou as linhas originais. A alteração deliberada de um contador para a mesma identidade ficou na fila. Os controles diretos da API conferiram ausência de medição, separação entre as chamadas, limite de 64 em 65 e respostas 400, 401, 403 e 404. O navegador confirmou contadores reais da tentativa atendida. A suíte aprovou 34 casos em Playwright, com o cenário separado SIP Ladder ao vivo omitido. A revisão independente conferiu sequência, idempotência, privilégios e distinção entre zero e ausência. A API de mídia consultou dados vindos da reprodução controlada dos fatos da captura. A suíte Go do spool com detector de corrida e PostgreSQL 17 por socket Unix passou com fsync ativo. Três controles opt-in alheios ao caso ficaram fora dessa execução. A evidência postgres-tests.log tem SHA-256 5ac6afae70d5b7edaee2ba2c18066ab946e82f6bdd06fb728cb7ab9d6c2e76ab no diretório .worktrees/p7-media-projection-backend-20261215-105740/.

| Evidência em .worktrees/p7-media-store-20261215-105633/ | SHA-256 |
| --- | --- |
| media-before.jsonl | 6afb7ece99601b33ce05abafb17dc27f0064621a21880493bfe8a5376ad82f85 |
| media-api.json | 5280738e4269b9a9be3f488b94afd7ba7bcdc37e99995601bcc9b01e6a0f8ab7 |
| playwright.log | c6e7446caae5bebfe007aad7575c897cf604d401d2ee7d4ca43eeb9905aa9cf4 |

### Correlação de mídia com o failover

O teste de engenharia convencional A usou OpenSIPS 3.6.10 e RTPengine 12.5.1.31 em userspace, em Debian 13 com loopback privado e sem rota padrão. O verificador comparou a chave de chamada dos journals, o digest SIP de ingresso, os três Call-IDs do SIP no PCAP e a sequência NG com cookies pareados pela porta de origem. Os sete marcos CDR conservaram as tentativas 1 e 2, e o Routing Trace indicou os dois próximos saltos. A associação temporal foi verificada no cenário isolado, com uma única chamada.

A tentativa primária recebeu SIP 503. Seu delete retornou zero pacotes RTP e RTCP. A nova oferta reutilizou o mesmo Call-ID NG, com a branch br2 observada tanto na oferta quanto na resposta da tentativa 2. A captura registrou a troca de portas do relay entre as ofertas. O teste observou também o mesmo Call-ID NG em duas execuções com gerações CDR diferentes. O identificador do relay exige vínculo explícito com nó, geração, chamada lógica e tentativa para a instrumentação persistente.

Antes do BYE, o query registrou 16 pacotes RTP e dois RTCP. O delete final devolveu os mesmos totais, depois da resposta SIP 200 ao BYE neste ensaio. As pernas de entrada e do alternativo receberam, cada uma, oito pacotes PCMA e um pacote RTCP. A sonda verificou o payload, o SSRC e a sequência nos receptores. No PCAP, os pacotes e os bytes conferiram nas entradas e saídas do relay, com 1.376 bytes RTP e oito bytes RTCP por perna. A captura registrou zero descartes e a engine encerrou com zero sessões residuais. A prova usa pacotes sintéticos e confirma contadores e encaminhamento no recorte testado. A interface NG admite estatísticas na resposta ao delete. [Protocolo NG do RTPengine 12.5](https://github.com/sipwise/rtpengine/blob/mr12.5/docs/ng_control_protocol.md#delete-message)

O controle negativo usou o CDR íntegro de outra chamada real e foi rejeitado pelo digest do INVITE. O runner SIP original passou sem a amostra opcional. Passaram 90 testes Python do laboratório. A revisão independente conferiu a associação pelo contexto da chamada isolada, a branch observada, a orientação por endpoint e os cuidados com locks. A coleta persistente precisa preservar a associação nativa da tentativa e consumir a resposta NG já emitida sem adicionar operações de I/O aos locks da sinalização. Permanecem pendentes a persistência, o console de mídia, perda, jitter e métricas baseadas em RTCP e os controles com chamadas concorrentes.

A fixture usa LUMINOR_FAILOVER_MEDIA=1 com LUMINOR_LADDER_DECLARED_PROFILE=1 no runner verify-sip-ladder-native.sh. Capture no loopback isolado as portas UDP SIP, NG e a faixa RTP. Use LUMINOR_LADDER_JOURNAL_COPY_DIR para preservar os journals em um diretório do contêiner sob /run. O verificador check-p7-media-call-correlation.py recebe o PCAP, o journal CDR e o journal de roteamento. O lançador e os artefatos do teste estão no diretório abaixo.

| Evidência local em .worktrees/p7-media-verified-20261215-104256/ | SHA-256 |
| --- | --- |
| call.pcap | 26c29c48462009b2df0ef91b47bd23eb48a890ba934992e2e10d11aae50e51e5 |
| correlation.json | 55562e19bd768fe24b8030b8eddc39a7432d04d66e1ec076b8ee0f6d0229959e |
| wire.log | e035602f703c3f8a47696d0d1fb87ba86ec0c11d29676260863a0295a9ed4bbc |
| negative.log | 08fef9c438bfc8825c4af5e355a3499f541dedf1df7d1ad86e8f7bfe3950f4d0 |

### Correlação de mídia em chamadas concorrentes

A atividade de engenharia convencional A repetiu a prova em OpenSIPS 3.6.10 e RTPengine 12.5.1.31 em userspace em um contêiner Debian 13 sem rede. As duas chamadas usaram endpoints distintos. As duas ofertas primárias estavam pendentes antes dos 503, e a segunda recebeu a recusa primeiro. A lista NG confirmou dois identificadores simultâneos após os dois atendimentos. A fixture enviou payload PCMA e SSRC distintos por chamada, verificou sequência, conteúdo, RTCP e silêncio nos destinos recusados. O verificador vinculou a oferta NG ao endereço no SDP inicial dentro da janela do INVITE, identificou o call-id NG das operações seguintes e validou os journals pela chave CDR completa.

A primeira chamada acumulou oito pacotes RTP e um RTCP por perna. A segunda acumulou dezesseis RTP e dois RTCP por perna. Nos dois sentidos da segunda chamada, oito RTP e um RTCP por perna foram observados depois da resposta ao delete da primeira. O query e o delete final conferiram com os contadores do PCAP, que registrou zero descartes. Os journals registraram catorze marcos e quatro decisões de rota. A captura terminou com zero sessões NG. No negativo, trocar apenas os hashes de ingresso entre os dois CDRs preservou a contagem de marcos, mas o verificador detectou destinos incompatíveis no Routing Trace.

O ensaio é reproduzível com verify-p7-media-concurrent.sh no contêiner isolado, com as engines do laboratório instaladas e um diretório vazio de evidências. Use check-p7-media-call-correlation.py com --concurrent e os arquivos call.pcap, journal e routing. A revisão independente conferiu a janela de duas ofertas pendentes, a contagem por portas negociadas após o primeiro delete e os limites de identidade. O verificador também aprovou uma chamada isolada nova com a amostra PCMA. Passaram 90 testes Python de lab e 5 de lab/sipp. A prova sustenta a correlação nesta topologia com dois ingressos distintos. A persistência precisa de uma associação emitida pela engine entre geração, chamada, tentativa e identidade de mídia, inclusive quando ingressos ou rotas são compartilhados.

| Evidência em .worktrees/p7-media-concurrent-20261215-105017/ | SHA-256 |
| --- | --- |
| call.pcap | 2d7adff7968e8498a25ad695fd2fc3174b3959761c9730d07bb7ac11f6c67ad0 |
| correlation.json | bee0291c59bf6348e22d6586736dd206e2e34c61d58212e5350aed297ce74c81 |
| wire.log | 60e0226bc983183931a4fabfdeb396fa31c8c723f954cb7e637fa83279d7159b |
| negative.log | d8ce02d5acd3cae65e27706e06ee7ffeb287d16627cc98bf4447c12353525ad8 |

### Incidentes do nó na linha do tempo

A consulta de coincidências mantém os escopos siptrace:read e system:read. Cada coincidência inclui observed_points_us, com pontos ordenados e únicos em microssegundos. A API usa o início, a última ocorrência e as extremidades dos trechos observados quando o ponto pertence a uma janela e unidade elegíveis. Uma coincidência sustentada apenas por intervalo conserva as fases no painel e devolve uma lista vazia de pontos. A API preserva a distinção entre o componente de sinalização associado ao CDR e a engine de mídia do nó.

O console solicita esse histórico ao abrir as possíveis relações. O filtro Sistema usa os pontos compartilhados com o painel. A tela identifica a coincidência temporal, o componente, a severidade do incidente e seu motivo de abertura. Em falha ou recusa da consulta, os dados CDR e Routing Trace continuam consultáveis. O Playwright verificou ordenação, filtros, paginação, ausência de pontos para coincidência só por intervalo e respostas 503 e 403 com API de incidentes simulada. A suíte aprovou 33 testes com a prova nativa de failover e deixou fora o cenário separado do SIP Ladder ao vivo.

No Debian 13 isolado, a chamada real de failover produziu os marcos usados para posicionar um checkpoint controlado de saúde com um par de pontos, uma coincidência apenas por intervalo e um envelope com lacuna. O Node Agent leu o checkpoint e a Management API consultou o CDR do PostgreSQL. O incidente de mídia retornou os pontos de atendimento e encerramento, o de sinalização por intervalo retornou lista vazia e o incidente com lacuna ficou fora. Os controles reais retornaram 401, 403 e 404. A retirada de system:read do operador preservou a leitura do CDR e recusou os incidentes. A revisão independente conferiu fronteiras, deduplicação, permissões e a rotulagem da severidade. Passaram go vet e go test -race do pacote da Management API em Linux offline.

| Evidência local em .worktrees/p7-incidents-timeline-20261215-103111/ | SHA-256 |
| --- | --- |
| incident-response.json | 5eccd1eb7968a4fb58c08e20135af5907e9b9fc27096f16cefa5b4be2fe85b08 |
| incident-controls.log | bbec8045d8a8be63c1c930756af77393cce90bd1f3e2e3730b5b95d04322dd3a |
| playwright.log | 0a66d47348b949819796f9940720d1495e11f62c08ad4f06eb33d855236db781 |

### Linha do tempo com SIP e PostgreSQL reais

A fixture Debian 13 usou só a interface loopback. O OpenSIPS recebeu 503 do primeiro destino, 200 do segundo e 200 para o BYE. A comparação independente encontrou 14 mensagens SIP e 13 HEP, com diferença de um 100 Trying automático. O verificador confirmou zero sessões no RTPengine após a chamada. A leitura dos journals produzidos pela sinalização projetou sete eventos CDR e duas decisões no PostgreSQL 17. Os dois endpoints autenticados retornaram 401 para acesso anônimo, 403 para viewer, 404 para identidade divergente e 200 para operador.

O Playwright usou o frontend compilado e encaminhou exclusivamente as consultas de detalhe e roteamento ao serviço real no contêiner. O login do navegador usou uma sessão fictícia de teste. Os controles diretos exerceram as permissões reais da API. A tela mostrou nove eventos, o 503 anterior à resposta de atendimento e os dois próximos saltos. O filtro de Roteamento manteve as duas decisões e a abertura da tabela reaproveitou a consulta. A suíte com opt-in de roteamento aprovou 33 testes, com o cenário separado SIP Ladder ao vivo omitido. O roteiro SIP original passou também sem a cópia opcional dos journals.

Para reproduzir, monte a árvore em /src somente leitura e um diretório de artefatos em /proof no contêiner Debian 13 sem rede. A fixture atual usa luminor-cli-v2-vm-tls:7807c4d, com as capacidades NET_ADMIN e NET_RAW no contêiner. O diretório /proof deve conter goose, os dois pacotes das engines indicados no script, a Management API, o spool e binaries.sha256. Execute bash /src/lab/verify-call-timeline-live.sh. Com o marcador TIMELINE FIXTURE READY, defina LUMINOR_CALL_TIMELINE_BROWSER_CONTAINER com o nome do contêiner no formato luminor-timeline-YYYYMMDDHHMMSS e execute o teste call-timeline-live.spec.ts com Playwright. Preserve os logs e descarte a fixture ao final. A revisão independente conferiu separação dos sockets, ownership dos arquivos de sessão e o destino da cópia dos journals.

| Artefato em .worktrees/p7-timeline-live-final-20261215-102339/ | SHA-256 |
| --- | --- |
| "wire.log" | bf9b761f897f8c0553ec699aa4f94c3d635fcd739682531c2a1c14c9cce40efa |
| "api-detail.json" | eab147eaadebe0e452044f4803bb27f6f035f41b45758a442168fcecaf1b0cfa |
| "api-routing.json" | 22516e539761b66eb23d04d40d9cfd34360cb01ca8ba53762d5db6bdd6637407 |
| "playwright.log" | 2cc89b6eb00afb92722bbfa6847ba9801d8aaa4957a03e7309a5068b33e35540 |

## Perfis de observabilidade no SIP Ladder

O coletor implementa o primeiro ponto de aplicação dos perfis. Essential descarta os datagramas antes da decodificação. Standard mantém os metadados já disponíveis. Diagnostic acrescenta apenas transporte e tamanho da mensagem em uma janela UTC limitada por nó. O operador fornece a janela pela configuração local do serviço. A expiração restaura Standard na mesma execução. A autorização por tronco para emissão HEP segue a revisão existente do OpenSIPS.

A próxima integração precisa definir um contrato opcional no compilador e no Node Agent que preserve o artefato de revisões históricas byte a byte. As fontes CDR comercial, Routing Trace e eventos individuais de mídia têm controles próprios. A comparação QG7 dos perfis completos exige ativá-los na mesma bancada, com gerador independente e armazenamento de referência. [Operação e atualização](../installation/sip-ladder.md#perfis-do-coletor)

### Verificação do coletor

Em 15/12/2026, os binários Linux amd64 do candidato sobre `f4639a0` rodaram com OpenSIPS 3.6.10, RTPengine 12.5.1.31-1, spool CDR e PostgreSQL 17. Os contêineres usaram `--network none` e CPUs separadas do soak. O verificador comparou as mensagens SIP e os eventos HEP reais e consultou a lista NG após cada chamada.

| Fase | Cenário SIP | Marcos CDR | Mensagens Ladder | Com diagnóstico |
| --- | --- | ---: | ---: | ---: |
| Essential | Failover 503 → 200 | 7 | 0 | 0 |
| Standard padrão | Failover 503 → 200 | 7 | 13 | 0 |
| Diagnostic ativo | Failover 503 → 200 | 7 | 13 | 13 |
| Diagnostic expirado no mesmo processo | Re-INVITE retransmitido e rejeitado | 5 | 17 | 0 |

O Essential informou 13 descartes de perfil, sem erro. O diagnóstico ativo registrou UDP com tamanho positivo dentro do limite. A cobertura HEP da porta local conferiu com o fio após contabilizar o `100 Trying` automático. Os quatro cenários terminaram sem sessões NG. O primeiro ensaio com um módulo RTP relay antigo recusou `rtp_relay_engage` na rota B2B. A repetição usou os cinco módulos já conferidos na bancada P7. O verificador de failover também passou a fornecer explicitamente o endereço alternativo após a fixture mudar para argumentos com valor padrão.

QG1 e QG9 foram revisados com escopo no coletor e nas interfaces novas. QG2, QG3 e QG8 tiveram as quatro chamadas e os controles Go, PostgreSQL e Chrome. QG4 e QG5 foram verificados no código Go e com detector de corridas, incluindo o limite da fila e o teste do writer. Para QG6, Goose 3.30.2 confirmou `14 → 15 → 14 → 15` com registros históricos e papéis preexistentes. API e leitor puderam consultar os dois campos, mantiveram a negativa de acesso a `transaction_key` e o writer restrito gravou TCP com 32.768 bytes. O banco rejeitou par incompleto, transporte inválido e tamanho acima do limite. O teste HTTP real do PostgreSQL cobriu 401, 403, omissão no histórico, paginação e campos do diagnóstico. `go vet ./...`, `go test -race -count=1 ./...` e 32 cenários Playwright passaram. O cenário opt-in de navegador com API viva foi executado separadamente na prova de ordenação.

Para QG10, a revisão independente verificou expiração e privilégios. O pacote Debian incluiu a unidade systemd e as migrações 00009, 00012 e 00015. A instalação com histórico grande requer janela de atualização para limitar o efeito do lock do `CHECK`. O uso de Diagnostic depende de relógio UTC confiável ao iniciar o serviço. O Alpha da Lightsail permaneceu na versão anterior. QG7 segue parcial e o pacote de laboratório não constitui homologação da release.

Os arquivos de laboratório `run.sh`, `check.sql`, `wire-candidate.log` e `database.tsv` ficaram em `.worktrees/p7-ladder-profiles/d8e481fd/`. SHA-256 do resumo SQL: `ae3d3d15b8fc5fefbca7cb3d985892e0c4fc4bdf98904c6962a3eb8b0d4125de`. SHA-256 do log: `abefa7dc97320f6e6b2534db7a2041b803a8339db12a159a18edbf0c0918dcb2`. SHA-256 do pacote: `7e409edec7f121ffcfbba4a7b55b247da59bcaeef5b3098f39efb6f8510ee2b`.

### Resposta SIP persistida antes do INVITE

A primeira prova no Chrome com a Management API e PostgreSQL reais encontrou o 200 da segunda tentativa no CDR e como «Sentido indeterminado» no Ladder. O snapshot do navegador mostrou que a resposta antecedeu, na captura, o INVITE de saída da mesma tentativa. ACK e BYE da perna também ficaram sem correlação quando o diálogo não tinha uma resposta atribuída.

A correção reconcilia respostas INVITE de mesma transação, CSeq e direção oposta depois de classificar o INVITE inicial. Um diálogo com evidência de perna ou tentativa divergente é excluído. Respostas 2xx corrigidas podem ancorar ACKs anteriores inequívocos. O histórico conserva IDs, timestamps e diagnósticos. Eventos sem âncora continuam indeterminados. A ordem de numeração depende da chegada dos INVITEs iniciais das tentativas. A reconciliação faz consultas adicionais somente quando o trace está parcial. A revisão independente conferiu a serialização e a atualização do estado parcial.

No PostgreSQL 17 com o papel restrito do writer, passaram os controles de ingress, segunda tentativa de egress, 180/200 antecipados, retransmissão, ACK e BYE, contestações por direção, CSeq, transação e diálogo, além do rollback sem privilégio de UPDATE. Passaram também `go vet ./...` e `go test -race -count=1 ./...`.

A prova após a correção repetiu as quatro chamadas com Management API autenticada como operador de fixture, papel PostgreSQL restrito e Chrome. Passaram o failover, a exibição dos metadados Diagnostic e o re-INVITE depois da expiração. As quatro chamadas mantiveram 26 marcos CDR e zero sessões NG. No failover Diagnostic, a consulta por ID de inserção mostrou o 200 na linha 18 e seu INVITE inicial na linha 19. Ambos ficaram atribuídos à tentativa 2 e conservaram os timestamps originais.

O snapshot anterior `browser-ordering-before.md` tem SHA-256 `6e52db5233ca92f6bf75418a29920ff0c52b0f8ab5818724577b3f21d44ecc52`. A ordem de inserção posterior em `ordering-reconciled.tsv` tem SHA-256 `629a0ea55153ffa7be8871a4a08a159dfb2975ce5b9c5256a91117201accdeaa`. As duas evidências ficam em `.worktrees/p7-ladder-profiles/d8e481fd/`. A retestagem do custo em traces parciais e a campanha QG7 dos perfis completos permanecem pendentes.

Uma repetição parou antes do Chrome quando o destino não recebeu o re-INVITE dentro do prazo da fixture. A próxima chamada de re-INVITE completou o mesmo cenário. A causa do timeout isolado permanece aberta. O log `wire-browser-reconciled-repeat.log` tem SHA-256 `39210c72ff7a3c5cc0826a66dde5bee45f5677040a79e0a767515280c6fc3310`. O verificador passou a preservar o fim dos logs das duas engines quando a chamada falha.

Uma rodada também registrou a ordem `503 → ACK → INVITE` da primeira tentativa, com o ACK inicialmente indeterminado. A prova PostgreSQL incluiu essa ordem e `ACK → INVITE → 503`. O reparo de ACK não 2xx exige resposta final 300–699 da mesma transação, CSeq, direção e identidade de diálogo compatíveis. O controle com 180 manteve a lacuna. O controle para ACK de 2xx mantém o vínculo de diálogo e o ramo distinto. O Chrome conferiu o failover em Standard e Diagnostic, sem linhas indeterminadas nas duas chamadas.

A execução final confirmou os quatro cenários, dez controles PostgreSQL do ACK não 2xx e o Chrome com API real. O arquivo `ordering-reconciled-complete.tsv` tem SHA-256 `0c341d8b2791f84773d232f75be035062367304397876127e163ff2c85e96065`. O log do Chrome `browser-reconciled-complete.log` tem SHA-256 `dfee2be6ae551915057b77d16e2019addcf4ae0563d5db53f6d5b4ff3a746ed5`.

## Política de observabilidade nas revisões

Em 15/12/2026, o compilador ensaiado sobre `9cd0f70` aplicou a declaração opcional sem interferir nas seis combinações de CLI legada comparadas com a revisão anterior. A revisão independente verificou perfil sem flags, CDR, Ladder, Routing Trace, admissão/unmatched e registrant. O Node Agent Linux amd64 preservou o SHA-256 histórico `6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870`. Para Essential e Standard, a simulação retornou o hash do artefato compilado e selecionou `operator_a`. A validação com OpenSIPS 3.6.10 retornou 200, rejeitou um hash divergente com 409, um Diagnostic declarado com 422 e um nó sem infraestrutura de observabilidade com 503.

No contêiner sem rede externa, duas chamadas de failover completaram `503 → 200` e BYE. Essential persistiu sete marcos no journal CDR, com zero eventos HEP e zero fatos Routing Trace. Standard também persistiu sete marcos CDR, com 13 eventos HEP conferidos contra 14 mensagens no fio e dois fatos Routing Trace, um por tentativa. O RTPengine retornou zero sessões NG nas duas chamadas. Esses resultados cobrem a emissão pela engine. A prova de disponibilidade do spool e do coletor durante a publicação de revisões segue pendente.

A revisão identificou colisões possíveis com arquivos de replay. O compilador passou a reservar os nomes `.sealed` e `.pending` e a distinguir falhas de provisionamento de erros do perfil. O ensaio Python no Windows encontrou a dependência POSIX do simulador. As 77 regressões passaram no Linux. Os logs estão em `.worktrees/p7-observability-contract/`. SHA-256 do log do Node Agent `ad749d218f76dc74455efbc2c681591f6621ef6a7b72ffcffc341292280d610c1`. SHA-256 do ensaio SIP `0b40dc9facf23c5ff88ace8db863266a0cdc4bc2abd74e40703744a07314af93`.

QG1, QG2, QG3, QG6, QG8, QG9 e a revisão de QG10 têm evidência para o contrato e o laboratório. QG5 de publicação e rollback com os consumidores ativos depende do provisionamento persistente. QG7 continua parcial. QG4 de ownership nativo não se aplica a esta alteração no compilador Python.

## Provisionamento persistente dos journals

O instalador unificado dispõe de um opt-in para perfis que declaram observabilidade. O volume dedicado separa o crescimento dos journals da partição do sistema. A OpenSIPS grava em dois diretórios controlados, e o spool lê com GID dedicado. O instalador preserva os inodes e a seed na reexecução equivalente e rejeita contrato divergente e arquivo com hardlink. A sinalização valida a configuração e inicia a engine no mesmo namespace de montagem. Sem o volume, desativa as assinaturas flatstore afetadas para impedir escrita em caminhos de mesmo nome no disco raiz.

A prova final em 15/12/2026 usou Debian 13.8, kernel `6.12.121+deb13-amd64`, systemd em QEMU, disco raiz de 6 GB e disco ext4 de 128 MiB para journals. Não havia placa de rede no guest. A validação antecipada recusou o perfil declarado sem o volume antes de instalar os pacotes do SBC. O instalador rejeitou também o manifesto inválido e a reinstalação, manteve interfaces e rotas iguais e serviu HTTP 200 em `127.0.0.1:8080`. As duas tentativas iniciais de desenvolvimento identificaram a biblioteca não propagada ao processo QEMU e a leitura prematura do estado da API. A repetição final passou após corrigir o ambiente do executor e aguardar a prontidão HTTP no instalador.

Os dois journals ficaram com modo `0640`, usuário `opensips`, grupo `luminor-sbc-evi` e um link. A seed e o artefato do Node Agent conferiram após reiniciar o Agent. A primeira chamada manteve o PID da OpenSIPS, teve quatro segundos de áudio PCMA por direção e terminou com zero sessões NG enquanto o spool estava parado. O journal CDR recebeu cinco marcos e o journal de Routing Trace uma tentativa. Antes de retomar o spool, o PostgreSQL ainda estava no estado anterior. Após o replay, o banco vinculou uma tentativa ao CDR e ao trace, com dez mensagens SIP atribuídas às duas pernas.

A segunda chamada ocorreu depois de desmontar o volume e mascarar sua montagem no guest. O runtime deixou de assinar os dois flatstores. A chamada manteve SIP, áudio bidirecional e limpeza NG. Os arquivos homônimos no filesystem raiz ficaram vazios, e o volume remontado preservou os cinco marcos CDR. O ensaio restaurou a sinalização e o spool e desligou o guest.

Passaram revisão independente, sintaxe Bash e 77 regressões Python no Debian offline. A prova cobre os gates de arquitetura, segurança de caminhos e UIDs, prontidão, regressão, recuperação e integração para este escopo. O provisionamento persistente no Alpha, a publicação e o rollback via Lightsail e a comparação de desempenho QG7 ainda exigem evidência própria. A rotação de operação contínua permanece condicionada à coordenação entre produtor, cursor e arquivamento.

O arquivo `verified-evidence.tar.gz` está em `.worktrees/p7-observability-provision/`, com SHA-256 `4c744bab0979e07b2348efc0268ea22623db03113103538ffa770f6f61ff1e44`. O executor salvou o bundle candidato, os scripts e os discos descartáveis na bancada com a identificação `luminor-observability.1a5KALHB`. [Instalação](../installation/sip-ladder.md#provisionamento-com-o-instalador-debian)

## Prontidão das revisões no executor

O executor local verifica os hashes do perfil e do artefato persistidos. Antes de publicar uma revisão declarada, Essential exige journal comercial acessível e replay CDR saudável. Standard também exige replay do journal e da entrega do Routing Trace. Com troncos autorizados para Ladder, o executor confirma o socket UDP local do coletor pelo PID systemd e namespace. Depois da ativação, o executor confere novamente os consumidores e as assinaturas de journal no runtime da OpenSIPS, incluindo os pontos de emissão HEP se exigidos. A sonda UDP do coletor comprova escuta. A entrega da captura ao banco permanece um critério funcional separado.

O rollback administrativo preserva a recuperação SIP mesmo com consumidores indisponíveis. Degradação de observabilidade no alvo consta no journal do executor. A compensação automática e `recover ID` mantêm a prontidão SIP como condição de restauração.

Em 15/12/2026, o clone Debian 13.8 em QEMU sem placa de rede usou a API, o PostgreSQL 17, o Node Agent e as unidades systemd reais. O cenário de journal Routing bloqueado usou o marcador de rotação `.pending` enquanto o replay CDR permaneceu saudável. A falha depois da troca parou o spool durante o início da OpenSIPS e foi aplicada por um drop-in exclusivo do guest.

| Operação no guest | Resultado |
| --- | --- |
| Publicar Standard com CDR, Routing Trace e Ladder ativos | Aplicado com o arquivo já ativo e sem reinício SIP |
| Publicar Essential com spool parado | Recusado antes da troca. Hash e invocação SIP preservados |
| Publicar Standard com Routing Trace bloqueado | Recusado antes da troca. Hash e invocação SIP preservados |
| Publicar Essential com Routing Trace bloqueado e Ladder parado | Aplicado |
| Publicar Standard sem troncos Ladder após retomar Routing Trace | Aplicado |
| Publicar Standard com tronco Ladder e coletor parado | Recusado antes da troca. Hash e invocação SIP preservados |
| Perder o spool depois da troca para Standard | Falhou e restaurou o hash da revisão anterior |
| Reverter para Standard com spool e coletor parados | Aplicado com SIP pronto e degradação registrada |

Na Lightsail, sob a fila exclusiva, o mesmo executor publicou uma revisão legada, publicou a candidata e restaurou a primeira revisão. As três chamadas confirmaram o destino SIP, 200 pacotes PCMA por ponta e zero sessões NG. Os hashes dos arquivos ativos no host conferiram, as interfaces, endereços e rotas permaneceram iguais, e a suíte removeu o namespace. O HTTP local do Alpha retornou 200. A primeira comparação externa capturou apenas a contagem decrescente do DHCP. A repetição comparou os snapshots excluindo somente esses contadores e passou. No QEMU, os ensaios iniciais corrigiram a montagem do clone, o grant CONNECT da credencial de teste e o comando da injeção em `/run`.

Passaram a revisão independente, `go vet ./...` e `go test -race -count=1 ./...` no Linux offline. As evidências ficam em `.worktrees/p7-deploy-observability/`. SHA-256 do resumo QEMU `962e0284e8c47e2b9b4cb7713693ef82f59247f83dd4c44c1eb7211d63f5d7e0`. SHA-256 da prova Lightsail `43413aaff9cb056c31c69c58b74e839b185f5636c0b02f18086a9ba97dbf1dce`. Falta validar os perfis declarados na implantação persistente da Lightsail, a recuperação explícita P7 pelo comando de emergência em uma nova prova e a capacidade QG7 dos perfis completos.

## Manutenção coordenada dos journals

O pacote de configuração oferece `journal-maintenance` para o CDR comercial e o Routing Trace. O comando usa os caminhos provisionados pelo instalador, trava a publicação local, exclui o gravador por lock e trava ambos os estados do spool na ordem CDR e Routing. A fila e o cursor exigidos são os do fluxo escolhido. No modo durável, um supervisor `flock` é o MainPID de sinalização. A OpenSIPS permanece no mesmo cgroup e seu fechamento de descritores durante o arranque não libera o lock do supervisor.

A troca usa `RENAME_EXCHANGE`. O manifesto permite retomar após corte entre preparação e selagem. Para retomar um predecessor que recebeu dados depois do corte, exige-se que o cursor ainda identifique esse inode e represente um prefixo dentro do arquivo. O replay drena o restante após a selagem. O arquivo só é liberado depois de o cursor apontar para o sucessor e a fila estar drenada. A cópia, seus metadados e o recibo SHA-256 são sincronizados em outra montagem antes da remoção do selado.

A prova de 15/12/2026 usou o lote `~/luminor-lab/packages/p7-journal-maintenance.lVblfm6a`. O OpenSIPS 3.6.10 executou sob o UID `opensips` em namespace com apenas loopback e sem rota padrão. O candidato recusou o gravador ativo e cada diretório do spool ocupado. O teste interrompeu o CDR depois de publicar `.pending`, acrescentou dados de controle ao predecessor e retomou a operação. Recusou arquivo antes de o cursor apontar para o sucessor. Os dois arquivos passaram na reexecução idempotente. Os snapshots de interfaces, rotas, listeners selecionados e namespaces antes e depois foram iguais. O Alpha respondeu HTTP 200.

| Evidência | SHA-256 |
| --- | --- |
| Pacote Debian candidato | `3a93da1247299ab1b391ef1a017bf06520093622be4ac9bcbebc3b87eefa0324` |
| Resultado do ensaio | `23418ed8a03c345f5c386e7d6340fe72ff58cb41e6e71df6a8956ebeea976c28` |
| Snapshot antes e depois | `f93ede2c015fbbebbd91633d088c0eb2c5e6fb9c898fedf09a643f17fb91ff52` |
| CDR, 53 bytes | `9c1398fbc9d3682724bbac6a905e9e9635124f8ac3832278e72a9dd5f9ede4c8` |
| Routing Trace, 28 bytes | `1fe3d5675fb89e076f45f9758994280e32976498e7077b0e9f73fc20621045a1` |

A revisão independente identificou a corrida de reinício do spool e o predecessor ampliado entre a preparação e a retomada. O ensaio local mostrou que a OpenSIPS fecha o descritor herdado. A correção mantém o lock no supervisor, e a prova na Lightsail validou a exclusão. A sintaxe Bash e 78 regressões Python passaram em Debian offline. A cobertura se aplica a QG1, QG2, QG4, QG5, QG6, QG8, QG9 e QG10 do utilitário e do pacote. O ensaio usou dados de teste, cursores controlados e um estado systemd simulado dentro do namespace. A sequência com chamadas e serviços reais foi validada na prova abaixo. O QG7 de carga sustentada permanece aberto. [Procedimento](../installation/sip-ladder.md#manutenção-coordenada-dos-journals)

### Prova com chamadas e systemd

Em Debian 13 local sob QEMU, kernel 6.12.118, PostgreSQL 17 e guest sem NIC, o pacote candidato executou com systemd PID 1, OpenSIPS 3.6.10, RTPengine em userspace e o spool do checkpoint 4d839ca. O spool conectou por socket Unix com autenticação peer. Um disco ext4 serviu aos dois journals e outro ao arquivo. Com o gravador ativo, a manutenção recusou a trava ocupada. Com o spool ativo, a chamada CLI recusou a trava de estado e o guard de unidades confirmou que o spool precisava parar.

A primeira chamada teve 200 pacotes PCMA por ponta, sem duplicatas ou amostras ausentes. Os tons de 440 Hz e 880 Hz passaram em 20 de 20 janelas por sentido. Após BYE e zero sessões NG, o PostgreSQL tinha uma sessão, cinco marcos CDR e uma tentativa. O comando rotacionou os dois journals com as unidades paradas e recusou arquivar enquanto os cursores apontavam aos predecessores. Depois da retomada, uma segunda chamada repetiu o resultado de áudio e limpeza NG. O banco passou a duas sessões, dez marcos e duas tentativas. O spool real avançou ambos os cursores, e os recibos foram verificados em duas invocações por fluxo. Uma última retomada preservou as contagens.

| Evidência | SHA-256 |
| --- | --- |
| Console serial da VM | `5968faf6f172eb1979c3b2bc54a6fe33147134f9eaa9bef49ea6aed444281158` |
| Roteiro executado no guest | `cfbf98c027469c5eed03c398a85d17a0c33e7f1cb8cbfcc596d3a64e48e047c9` |
| CDR arquivado, 1.146 bytes | `8dff9e3b5940b694865c189a82465f928b785a79771cce75541847da605ddf4a` |
| Routing Trace arquivado, 187 bytes | `b2c7ca8762ea89e4b38d4c0b090d0acb8079214ee75d589d68d93db1c70de5ae` |

As evidências e o lançador estão em `.worktrees/p7-journal-maintenance/` no checkout de trabalho. A prova cobre QG3 e a integração funcional da operação coordenada em QEMU. A atualização do Alpha persistente na Lightsail e a campanha QG7 permanecem pendentes.

## Comparativo local dos journals CDR v1 e v2

O perfil Standard alternou v1, v2, v2 e v1. Cada bloco ofereceu 4 chamadas/s de ponte PCMA e 4 chamadas/s de transcoding PCMA–G.729 por 12 segundos por classe. Os quatro blocos usaram os mesmos binários e módulos e emissão individual de EVI. O verificador comparou os hashes do perfil e da configuração de cada bloco e conferiu igualdade após normalizar os caminhos exclusivos do bloco e a emissão CDR correspondente ao formato. O SBC e o gerador usaram conjuntos distintos de CPUs no mesmo host Docker. O PostgreSQL 17.12 usou outra CPU, volume persistente entre os blocos, socket Unix e rede desativada. O banco operou com `fsync`, `synchronous_commit`, `full_page_writes` e checksums ativos.

| Bloco | CPU do SBC (CPU-s) | Journal CDR (bytes) | WAL (bytes) | INVITE → 200 p95 PCMA (ms) | p95 PCMA–G.729 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| A1 · v1 | 2,733 | 110.952 | 824.928 | 3,832 | 3,109 |
| B1 · v2 | 2,995 | 152.587 | 826.488 | 3,316 | 3,412 |
| B2 · v2 | 2,971 | 152.712 | 811.080 | 3,112 | 3,481 |
| A2 · v1 | 3,120 | 110.952 | 925.664 | 4,818 | 4,069 |

Cada bloco encerrou 96 chamadas, com 480 marcos CDR, 96 tentativas, zero sessões RTPengine restantes, zero retransmissões SIP e prova de áudio por classe nos dois sentidos. O spool drenou os journals e a projeção PostgreSQL foi conferida contra os registros. O verificador exige LF, valida delimitadores e SHA-256 dos frames v2 e recusa lacunas registradas no cursor. A medição termina depois de drenar a projeção e antes da auditoria adicional dos arquivos feita pelo verificador. A validação do spool real está incluída no tempo medido. A CPU abrange engines, spool e sondagens do verificador até a drenagem. O WAL é o delta do cluster. Todos os blocos tiveram CDRs já projetados em pelo menos uma amostra com sessões RTPengine ativas. A sondagem é cumulativa e sua cadência não permite comparar vazão simultânea de CDR entre formatos.

O envelope acrescenta 87 bytes por marco. A mediana do journal cresceu de 110.952 para 152.649,5 bytes por bloco, cerca de 37,6%. Variações no conteúdo dos registros também afetam o tamanho medido. A mediana de CPU subiu de 2,927 para 2,983 CPU-s, enquanto os dois blocos v1 diferiram em 0,387 CPU-s. A janela curta e as duas repetições permitem registrar o custo observado, com incerteza suficiente para manter em aberto a conclusão sobre regressão de CPU e latência. A série cobre a comparação funcional local. QG7 segue parcial até a campanha sustentada com gerador independente, perfis completos e armazenamento de referência.

As quatro capturas, relatórios, configurações, pins e o roteiro `run-abba.ps1` estão em `.worktrees/routing-qg7/cdr-format-abba-20261215-080501/`. O SHA-256 de `summary-abba.json` é `c9671fd01fda17f50196c5ec227e9da30bcd30238ba2af185fa8ced207912cbd`. Para recalcular o resumo, execute `python3 -B lab/inspect-cdr-format-benchmark.py DIRETORIO_DE_EVIDENCIAS` no ambiente Linux com tshark.

### Pré-requisito do perfil persistente na Lightsail

Em 15/12/2026, o inventário por SSH em leitura sob a fila da Lightsail confirmou Debian 13, 939 MiB de RAM, target Alpha ativo e habilitado e HTTP 200 em `127.0.0.1:8080`. `/` e `/var/lib` estão em `/dev/nvme0n1p1`, com 5,5 GiB livres e 86% de ocupação. O único disco visível contém a raiz e partições de boot. O instalador exige um filesystem persistente separado dos dispositivos de `/` e `/var/lib`, com limite próprio. Criar um arquivo de loop no filesystem raiz prenderia a reserva e o risco de ocupação ao disco que se quer proteger. O perfil persistente permanece bloqueado nesta VM até haver armazenamento compatível com o contrato. Os ensaios isolados continuam disponíveis.

A evidência `lightsail-persistent-preflight.txt` está em `.worktrees/routing-qg7/cdr-format-abba-20261215-080501/`. SHA-256 `8915e17b37c3976af522a3a2e08b6a8e433cb7d4ebba79beb1dfe2b2e94388a4`.

#### Preflight externo do manifesto 210732ab em 26/12/2026

O inventário em leitura executou `ssh -o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=yes luminor-sbc-lab` sob a trava exclusiva existente, aberta em leitura para o `flock`. O Debian 13 amd64 respondeu com kernel `6.12.116+deb13-cloud-amd64`. `findmnt` mostrou `/` e `/var/lib` no mesmo dispositivo `259:4`, ext4. `lsblk` confirmou um único NVMe de 40 GB e nenhuma montagem independente. O target Alpha estava inativo no momento da leitura. A coleta saiu com zero e registrou `READ_ONLY_PREFLIGHT=PASS`. O teste persistente da P7 permanece bloqueado por armazenamento. Nenhum pacote foi transferido, e serviços, interfaces e firewall foram preservados.

A evidência fica em `.worktrees/p7-defer7-offline-recovery/external-p7-preflight-210732ab`. O SHA-256 de `preflight.txt` é `d87ae0c0fb8b316d7cd69fe35d82573c8a787437c60359b80c441f7b01f4cc86`, e o de `SHA256SUMS` é `67123dab06c450f237ad06c7d7f27212421145c20ec8071bcf7611d1b30b58ee`. Após disponibilizar um dispositivo ext4 separado em uma VM autorizada, repetir o preflight em leitura e confirmar que o identificador do volume difere de `/` e `/var/lib` antes da instalação.

#### Preflight externo para o manifesto 289a6fc3

Em 26/12/2026 às 14:23 UTC, o alias `luminor-sbc-lab` respondeu a uma coleta em leitura em SSH BatchMode, com chave do host verificada e sob a trava exclusiva existente. A máquina segue em Debian 13 amd64 com kernel `6.12.116+deb13-cloud-amd64`. A raiz e `/var/lib` resolveram para o mesmo ext4 `259:4`. O inventário exibiu um disco de 40 GB e uma única montagem ext4. A coleta registrou `READ_ONLY_PREFLIGHT=PASS`. A instalação P7 na Lightsail continua bloqueada até haver um ext4 dedicado em dispositivo distinto.

O roteiro e a saída estão em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-projection-e444050e-v3/rollback-v1/external-preflight`. O SHA-256 de `SHA256SUMS` é `1e4023b6670dec99e0d620046f5859c397236fe5f6abe42dad4136179a62ee00`. A prova em VM QEMU continua vinculada ao manifesto `289a6fc3`. [Persistência P7](../installation/unified-debian13.md#persistência-p7-na-candidata-289a6fc3).

#### Preflight externo de 213a9e3e

Em 26/12/2026 às 19:15:58 UTC, o alias `luminor-sbc-lab` respondeu em modo batch com verificação da chave do host. A coleta abriu a trava exclusiva existente em leitura e executou `findmnt`, `lsblk` e `systemctl show`. O Debian 13 amd64 reportou kernel `6.12.116+deb13-cloud-amd64`. A raiz e `/var/lib` estavam no ext4 `259:4`. O disco único tem 40 GB e o diretório `/var/lib/luminor-observability` estava ausente. O target Alpha estava inativo. O inventário retornou `READ_ONLY_PREFLIGHT=PASS`. A instalação persistente externa segue bloqueada até o laboratório disponibilizar um ext4 em dispositivo separado.

A saída está em `qualification-audit-20261226T191558Z/external-preflight.log` na raiz de evidências de `213a9e3e`. [Localização e hash do índice](../installation/v0.1.0-qualification-report.md#candidata-e-ambiente).

##### Validação do ponto de montagem externo

Em 27/12/2026 às 21:26:39 UTC, a consulta em leitura sob a trava exclusiva encontrou novamente o disco único de 40 GB, com a raiz ext4 em `259:4` e sem o caminho `/var/lib/luminor-observability`. O preflight retornou código 1 e `P7_EXTERNAL_STORAGE=BLOCKED`. O inventário de saída padrão tem SHA-256 `60b9a1c228dc632d8e87087cb5bb546fb701beea712ccaf4f8623fba595e7cbb` e está em `.worktrees/p5-sip-prototype-input/p7-external-check-20261227T212638Z.log`. A instalação externa continua condicionada ao volume dedicado.

Em 27/12/2026 às 22:59:05 UTC, a repetição em leitura na mesma fila retornou `P7_DEDICATED_MOUNT=ABSENT` e código 1. A raiz e `/var/lib` estavam no ext4 `259:4` e o único disco tinha 40 GB. O transcript local `.worktrees/p5-sip-prototype-input/p7-external-storage-20261227T225905Z.log` tem SHA-256 `37fadde868588e167f2f3920b768116daded45e7c5d11bdebe14facf8cb5d0eb`.

Em 28/12/2026 às 01:55:53 UTC, `check-p7-external-storage.sh` rodou sob a mesma trava e retornou `P7_EXTERNAL_STORAGE=BLOCKED`, com código 1. `lsblk` encontrou apenas o disco de 40 GB e `findmnt` confirmou `259:4` para a raiz e `/var/lib`. O ponto `/var/lib/luminor-observability` continuava ausente. O transcript `.worktrees/p5-sip-prototype-input/p7-external-storage-20261228T015553Z.log` tem SHA-256 `923eac8f560073e514b363cad2d46815f5f54bbb357c6b8b3b3871868f1246e6`.

Sob a fila exclusiva do laboratório, registre `lsblk` para identificar o volume provisionado e execute `bash lab/check-p7-external-storage.sh /var/lib/luminor-observability` no host que receberá a candidata. O preflight consulta o ponto de montagem exato. Exige a raiz de um ext4 em leitura e escrita e compara o identificador MAJ:MIN com `/` e `/var/lib`. Saída 1 e `P7_EXTERNAL_STORAGE=BLOCKED` interrompem o procedimento antes da instalação. Saída 0 registra os dispositivos e `P7_EXTERNAL_STORAGE=PASS`. A aceitação confirma a montagem naquele instante. Confirme a origem do volume no inventário do host, repita o preflight após o reboot e complete os testes de persistência com o manifesto da candidata em qualificação. [Arquivo e manifesto da W2 v5](../installation/v0.1.0-qualification-report.md#arquivo-de-distribuição-interna-w2-v5) · [Prova local anterior](../installation/unified-debian13.md#persistência-p7-na-candidata-213a9e3e)

A alteração de classe A partiu de `e0931b4f`. Passaram a revisão independente do QG10, `bash -n` e seis testes do comando, incluídos na suíte `python3 -B -m unittest discover -s lab -p test_*.py`. O controle de kernel com `unshare --mount --propagation private` e util-linux 2.41.5 aceitou um ext4 efêmero em loop e recusou diretório sem montagem própria, bind de subdiretório, ext4 somente leitura e o dispositivo raiz. Os logs ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/external-storage-preflight`. O índice `final-evidence.sha256` tem SHA-256 `c26a896c90bae068f2e317990cfcaeb63c92f2cbd00de0423ec4fbcbfbda435d`. Esse controle local comprova o preflight. A P7 externa continua bloqueada pelo volume dedicado.

### Oferta de 16 chamadas por segundo

A série de 36 segundos por classe com SIPp 3.7.3 ofereceu 8 CPS de ponte e 8 CPS de transcoding. Cada bloco completou 576 chamadas SIP e reconciliou 2.880 marcos CDR e 576 tentativas no PostgreSQL, com pico observado de 58 sessões RTPengine e zero residuais. A1, B2 e A2 reprovaram. Os relatórios registraram respectivamente quatro, três e três processos SIPp com código 253. B1 passou. O código indica falha da verificação RTP do SIPp. Os logs sobre remoção de descritor do epoll também apareceram em B1, cuja saída foi zero. [Códigos de saída do SIPp](https://manpages.debian.org/trixie/sip-tester/sipp.1.en.html)

Na captura A2, a inspeção encontrou dois diálogos bridge com RTP em um único sentido, em sentidos opostos. Cada endpoint que deixou de enviar RTP emitiu sete mensagens ICMP de porta indisponível durante o diálogo. Os dois diálogos completaram BYE/200. O resultado preserva a reprovação do gerador e da mídia, mesmo com projeção CDR completa, e exclui a série da comparação de custo dos formatos.

O diretório `.worktrees/routing-qg7/cdr-format-abba-16cps-20261215-081306/` contém os quatro blocos e o roteiro. SHA-256 de `diagnostic-summary.json` `ecc0c2cc07502f9194dca812e03f6405e163ba93b9294a142df72662db0e8682`. SHA-256 da captura A2 `ccf0b62f96e4cfbe1cbd20b891bdf24808e344840d47af56d0c1ea857f27089c`.

A repetição manteve a carga, os binários das engines e do spool, as configurações, as regras de conferência e os perfis. Apenas o gerador mudou para o SIPp 3.7.7 de SHA-256 `0e5f7d9d62a4082284a998db52a18490ccb04cbb0e2e2f6bd31d09872e55a4ac`. A primeira tentativa do wrapper encerrou no comando de versão, cujo retorno é 99. A repetição tratou esse código apenas para a impressão da versão. Os testes de chamada mantiveram todos os códigos de saída estritos.

| Bloco | CPU do SBC (CPU-s) | Journal CDR (bytes) | INVITE → 200 p95 PCMA (ms) | p95 PCMA–G.729 (ms) |
| --- | ---: | ---: | ---: | ---: |
| A1 · v1 | 14,602 | 665.496 | 3,136 | 3,187 |
| B1 · v2 | 15,257 | 916.344 | 3,435 | 3,224 |
| B2 · v2 | 14,744 | 916.124 | 3,439 | 3,559 |
| A2 · v1 | 14,087 | 665.488 | 2,963 | 3,053 |

Os quatro blocos passaram com 2.304 chamadas, 11.520 marcos CDR e 2.304 tentativas reconciliados. Cada bloco teve 288 fluxos RTP por classe e por ponta, as janelas de tom exigidas, pico de 58 sessões RTPengine e zero sessões após a drenagem. O verificador conferiu as capturas, a igualdade dos perfis e dos artefatos após normalização e a rejeição da rodada com 3.7.3. A mediana de CPU passou de 14,345 para 15,001 CPU-s (+4,6%). Os dois formatos usam Standard. Esse delta mede apenas o contraste local de formatos e o QG7 continua parcial até a campanha sustentada de perfis completos em bancada com gerador independente.

A série aprovada está em `.worktrees/routing-qg7/cdr-format-abba-16cps-sipp377-20261215-081915/`. SHA-256 de `summary-abba.json` `7299df7b66346bab432a7efefda7122d04ebe446bd4f9e95fc2bba91d210bad6`. SHA-256 do arquivo `a2/rtp-gaps.json` da série anterior `f545f912b12e0b78ad3cdeec90cff819aafcdbce9e6087948e83518227a5431b`.

## Perfis de observabilidade na carga mista da P7

A opção `--observability-profile` do verificador misto executa Essential, Standard ou Diagnostic com o coletor SIP Ladder real e um journal CDR v2 comum. Essential mantém CDR e desliga Routing Trace e emissão HEP. Standard ativa Routing Trace e captura Ladder para o tronco PCMA autorizado. Diagnostic usa o mesmo artefato OpenSIPS de Standard e acrescenta transporte UDP e tamanho da mensagem no coletor durante a janela. O tronco PCMA–G.729 fica fora da lista autorizada nos dois modos. O verificador confirma que o coletor ocupa o socket HEP de loopback, vincula cada trace à sessão comercial e à tentativa autorizada, valida dez mensagens por chamada nas duas pernas e recusa chaves fora do conjunto esperado. A expiração de Diagnostic segue a prova funcional específica do coletor.

| Série espelhada | Chamadas SIP | Marcos CDR | Tentativas | Mensagens Ladder | Com diagnóstico | Resultado de mídia |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 8 chamadas/s | 1.152 | 5.760 | 768 | 3.840 | 1.920 | FAIL. Mídia unidirecional no segundo Diagnostic |
| 16 chamadas/s | 2.304 | 11.520 | 1.536 | 7.680 | 3.840 | FAIL. Mídia unidirecional no primeiro Diagnostic e no segundo Essential |

Cada série percorreu Essential → Standard → Diagnostic → Diagnostic → Standard → Essential, com 24 segundos por classe e por bloco. O gerador foi SIPp 3.7.7. PostgreSQL 17.12, SBC e gerador usaram conjuntos distintos de CPU, no mesmo host Docker, com banco em volume persistente por série e socket Unix. Todos os blocos confirmaram projeção e zero sessões RTPengine residuais. Essential teve zero registros Routing Trace e Ladder. Standard registrou o Ladder autorizado com metadados Diagnostic nulos. Diagnostic preencheu os dois campos em todas as mensagens do tronco autorizado. Os contadores de invalidez, fila cheia e rejeição do coletor foram zero em todos os blocos.

O SIPp saiu com código zero nos três blocos reprovados. A captura identificou um diálogo PCMA unidirecional em cada um. Em todos, um endpoint do gerador deixou de emitir RTP e enviou sete mensagens ICMP de porta indisponível durante o diálogo, embora o relay tenha enviado 100 pacotes à porta anunciada. Os dois sentidos apareceram no conjunto das falhas. A série não identifica o motivo interno da indisponibilidade da porta. O próximo diagnóstico deve correlacionar a alocação e liberação do socket do gerador com as ofertas SDP e com a captura. As séries reprovadas preservam a evidência funcional das projeções e ficam fora da comparação de custo e da homologação de capacidade QG7.

O smoke inicial conferiu 0, 480 e 480 registros Ladder. O verificador reprovou a leitura do log por esperar um campo de mensagem que o logger padrão não emite. A correção foi coberta por regressão que também recusa descartes e traces incompletos ou fora do tronco autorizado. A revisão independente conferiu o vínculo SQL, o isolamento e o limite da medição. A recompilação padrão, sem a opção de perfis, preservou os bytes v1 e v2 do checkpoint anterior.

Execute `python3 -B lab/inspect-observability-profile-benchmark.py DIRETORIO_DE_EVIDENCIAS` em Linux com tshark para revalidar uma série. O modo `--diagnostic` preserva o código de falha e registra as projeções dos blocos completos sem publicar medianas comparativas.

| Evidência | Diretório em `.worktrees/routing-qg7/` | SHA-256 do resumo verificado |
| --- | --- | --- |
| Série de 8 chamadas/s | `observability-profiles-esddse-8cps-20261215-083525/` | `46fd3401299f8db4d5114de073ca1813e4067557c3dcedffb6a8c4759ce06d89` |
| Série de 16 chamadas/s | `observability-profiles-esddse-20261215-083138/` | `86b3813e7405348f931019d64e961c35959be3a4726ee41e93305061fa5fb008` |

Os diretórios contêm `run-profiles.ps1`, `verified-diagnostic.json`, os relatórios por bloco, as capturas e os arquivos `rtp-gaps.json` das três reprovações. QG7 permanece parcial e a campanha de capacidade ainda exige bancada com gerador independente, ensaio sustentado e os demais componentes de observabilidade do plano.

### Diagnóstico do socket RTP do gerador

O rastreamento detalhado usa `LUMINOR_MIXED_STRACE_IO=1` junto com `LUMINOR_MIXED_STRACE` no gerador isolado. O analisador junta chamadas interrompidas do strace e correlaciona endpoint, inode UDP e janela do diálogo. Na série rastreada a 16 chamadas/s, todas as pernas de ponte anunciaram e emitiram RTP. Os mínimos de recepção PCMA por fluxo nos lados afetados foram de 86, 56 e 76 pacotes nos três blocos. Os 1.440 diálogos SIP concluíram, os 7.200 marcos CDR reconciliaram e o RTPengine terminou com zero sessões. O resultado preserva a reprovação de mídia observada sob ptrace e fica fora do comparativo de desempenho. O rastreamento recuperou `bind` e `connect` nas amostras completas, sem reproduzir o desaparecimento de uma direção.

A sonda opcional `lab/sipp/trace-udp-errors.c` registra erros de `send()` e `connect()` em descritores ainda identificáveis como UDP. Os controles offline confirmaram `EDESTADDRREQ` e `EAFNOSUPPORT`, entregaram 40.000 datagramas com a sonda ativa e preservaram o retorno e o `errno`. A sonda registra metadados, incluindo endpoint e horário, sem conteúdo RTP. O launcher a injeta exclusivamente no processo SIPp descartável, com stderr redirecionado para arquivo regular. Quando o resumo do gerador acompanha os logs, o analisador confere o SHA-256 do PCAP e só associa à chamada erros da sua porta até o BYE. O peer consultado após a falha representa a conexão vigente. Descritores já fechados e falhas fora das duas funções podem ficar fora do registro.

```bash
cc -O2 -g -fPIC -shared -Wall -Wextra -Werror -Wl,-z,defs \
  -o /caminho/privado/libsipp-udp-probe.so lab/sipp/trace-udp-errors.c -ldl -pthread
exec env LD_PRELOAD=/caminho/privado/libsipp-udp-probe.so /caminho/sipp "$@" 2>/caminho/privado/perna.log
```

Nos três blocos Essential → Diagnostic → Essential com sonda leve, a oferta de 48 chamadas/s entregou 2.880 chamadas, 14.400 marcos, fluxo RTP por chamada e zero sessões residuais. Os quatro processos SIPp foram observados com a biblioteca carregada, e não registraram erros UDP nessa rodada. A primeira série instrumentada fica registrada como controle do diagnóstico.

A série espelhada com SIPp 3.7.7 original, a 48 chamadas/s por 20 segundos por classe, terminou com 5.760 chamadas SIP, 28.800 marcos CDR, 3.840 tentativas e 19.200 mensagens Ladder. Todos os blocos tiveram zero sessões RTPengine residuais. Reprovaram o primeiro bloco Standard e o segundo Diagnostic. Houve três chamadas PCMA com RTP em um único sentido. O primeiro ICMP de porta indisponível por diálogo surgiu de 49 a 51 ms após o ACK. Os dois sentidos aparecem no conjunto das falhas. O verificador em modo estrito rejeitou a série, e a negativa de captura divergente recusou logs de outro bloco.

A repetição com sonda em três blocos Standard a 48 chamadas/s entregou outras 2.880 chamadas, 14.400 marcos CDR, 2.880 tentativas, RTP nos dois sentidos e zero sessões residuais ou erros UDP registrados. Os resultados com sonda não reproduziram a falha e não identificam a causa do desaparecimento original. O código do SIPp permite fechamento antecipado após erro de `connect()` ou `send()`, mas esses caminhos ainda não foram vinculados a um diálogo reprovado. QG7 permanece parcial.

| Evidência | Diretório em `.worktrees/routing-qg7/` | SHA-256 |
| --- | --- | --- |
| Syscalls completas, amostra Diagnostic | `p7-sipp-udp-syscalls-20261215-084632/` | `5f74820aea1d4f25bcf05dc65822f65553a6d24caa22cbec825b87342702801f` de `d1/socket-events.json` |
| Três blocos Essential/Diagnostic com sonda | `p7-sipp-udp-light-20261215-085102/` | `8ab4fe39da2029e0b3e330c182d84dcc8600f9afd0551cc709b762fd27bb62af` de `diagnostic-summary.json` |
| Série espelhada sem sonda | `observability-profiles-esddse-48cps-20261215-085334/` | `873db290fd45b8e1472d2d50803a23ae4670c6e16a7140cebb7c3ead777dec29` de `verified-diagnostic.json` |
| Três blocos Standard com sonda | `p7-sipp-udp-light-standard-20261215-085812/` | `ed25d21dfc7071aeed95c9553052999d7fc1b5c5f74edb5c3ed9261f55172b85` de `diagnostic-summary.json` |

A biblioteca recompilada nos controles offline tem SHA-256 `7b36ba79039f1cefb18f356a1d4dbf56112cba58f855f4b737ff7b95d3d1fbac`, igual ao binário das duas séries com sonda. O código C e o correlacionador passaram por revisão independente. As 94 regressões Python, a sintaxe Bash e os controles C passaram.

### SIPp upstream e isolamento da falha de envio RTP

O tarball oficial do SIPp 3.8.0 foi conferido pelo SHA-256 publicado, `a3e3993bf9369caaae1f5366507d429acb9669dcf678cfacfd01c907102f74c3`. A tag consome o pedido de reconexão RTP atomicamente antes de chamar `connect()`. O SIPp 3.7.7 e o 3.8.0 foram compilados em Debian 13 no mesmo contêiner, com TLS, SCTP e PCAP, em execução offline. O binário 3.7.7 reproduziu o SHA-256 anterior `0e5f7d9d62a4082284a998db52a18490ccb04cbb0e2e2f6bd31d09872e55a4ac`. O 3.8.0 tem SHA-256 `f735e93a484a1f5370e74e915ecd6e6dcf85b920b6adc44f7448d71f9463fe5e`. [Release oficial](https://github.com/SIPp/sipp/releases/tag/v3.8.0) · [Mudança upstream](https://github.com/SIPp/sipp/commit/93044e8e125afbefeef8f5db18ff648fe5506dea)

O smoke do 3.8.0 com Standard aprovou 96 chamadas. No crossover A–B–B–A a 48 chamadas/s na bridge Docker, os dois blocos A usaram 3.7.7 e passaram. Os dois blocos B usaram 3.8.0. Cada B perdeu a emissão do UAC de transcoding em um diálogo. A contraparte enviou RTP, e o endpoint do gerador devolveu nove ICMPs de porta indisponível. O primeiro ICMP ocorreu cerca de 21 ms após ACK em ambos. Os quatro blocos reconciliaram 3.840 chamadas e 19.200 marcos CDR, com zero sessões residuais. A 3.8.0 ficou reprovada na bridge neste recorte. A comparação avalia as duas releases completas.

Em três blocos adicionais do 3.8.0 na bridge, a sonda de ciclo de vida registrou bind, connect e close pelo `SO_COOKIE`. Todos os três blocos reproduziram uma perda de emissão. As capturas foram correlacionadas aos logs por hash, endpoint e janela do diálogo. O envio UDP retornou `EPERM` depois de bind e connect bem-sucedidos ao relay. O SIPp fechou o mesmo socket antes de aparecer o primeiro ICMP de porta indisponível. O primeiro ICMP veio de 14,9 a 20,3 ms após o fechamento. Os três blocos reconciliaram 2.880 chamadas e 14.400 marcos CDR. O Linux pode retornar `EPERM` quando um hook descarta o pacote. O ICMP de porta indisponível observado após o fechamento tem conversão distinta no Linux. A origem do `EPERM` exige evidência do caminho de saída e do hook envolvidos. [Retorno de Netfilter](https://github.com/torvalds/linux/blob/v6.6/net/netfilter/core.c) · [Saída IPv4](https://github.com/torvalds/linux/blob/v6.6/net/ipv4/ip_output.c#L1392-L1403) · [Conversão ICMP](https://github.com/torvalds/linux/blob/v6.6/net/ipv4/icmp.c)

O controle adicional usou dois blocos Standard na bridge a 48 chamadas/s. Em `c1`, o mesmo encadeamento terminou com um `EPERM`, `OutDiscards` aumentou em um e a captura registrou o primeiro ICMP 19,2 ms depois do `close`. Em `c2`, áudio e projeção passaram, com zero `EPERM` e zero incremento de `OutDiscards`. Nos dois blocos, `insert_failed` e `drop` do conntrack cresceram em um, `early_drop` ficou em zero e a tabela terminou com 1.924 de 262.144 entradas. Os contadores agregados distinguem o descarte IPv4 no emissor. O comportamento observado dos contadores do conntrack é insuficiente para vincular o descarte a um hook ou uma regra específicos. [Contadores do conntrack no Linux](https://github.com/torvalds/linux/blob/v6.6/net/netfilter/nf_conntrack_standalone.c#L408-L431)

No controle sem bridge, o SIPp 3.8.0 completou os seis blocos Essential → Standard → Diagnostic → Diagnostic → Standard → Essential, a 48 chamadas/s. SBC e gerador usaram CPUs distintas e compartilharam um namespace privado com apenas loopback e sem rota padrão. As capturas confirmaram mídia nos dois sentidos e zero sessões RTPengine residuais. O PostgreSQL reconciliou 5.760 chamadas, 28.800 marcos CDR e 3.840 tentativas. As 19.200 mensagens Ladder mantiveram a autorização por tronco e 9.600 delas tiveram metadados Diagnostic. O OpenSIPS registrou de 552 a 1.260 avisos de contrapressão EVI por bloco. A conferência da projeção continuou exata. A aprovação vale para o controle funcional em loopback. QG7 segue parcial para os ensaios sustentados de capacidade com gerador independente em bancada.

| Evidência local em `.worktrees/routing-qg7/` | Arquivo | SHA-256 |
| --- | --- | --- |
| `sipp-upstream-abba-48cps-20261215-090955/` | `verified-crossover.json` | `dfe39fc6c90de30a552193e997ca0b38d0e398ccc9137bb20b0b044f9c49cd99` |
| `sipp-3.8.0-lifetime-48cps-20261215-091546/` | `verified-chronology.json` | `a086ba3e53f35f31315bc7ef4134c886edf1bb8bc194e3c7e45a2b6a1023c490` |
| `sipp-3.8.0-bridge-counters-48cps-20261215-092355/` | `verified-network-deltas.json` | `2e3f3f19b2ff301af655dddd7eafad180b8d51644268e0081f9a23c1b1800ea3` |
| `sipp-3.8.0-profiles-loopback-48cps-20261215-091922/` | `verified-loopback.json` | `4baec4bd1add6b966af66d9c5b9f2254feb87deea939ba440e19b72135f8f0ee` |

Os lançadores, capturas e fontes das sondas estão junto aos relatórios. O correlacionador ordena os eventos do mesmo endpoint por timestamp e mantém o cookie de cada registro para distinguir descritores reutilizados. A sonda temporária de ciclo de vida foi validada em 162 sockets, incluindo reuso de descritor e encerramento entre threads, e em um controle conjunto de 20.000 datagramas UDP. A nova regressão do correlacionador e as demais suítes somaram 95 testes Python aprovados. A triagem independente de rede revisou interpretação e limites dos contadores.

### Contrapressão EVI em lotes na carga mista

O comparativo local usou o perfil Standard, journal CDR v2, SIPp 3.8.0 e os mesmos binários SBC e spool. O gerador e o SBC compartilharam um namespace privado em loopback, com CPUs distintas. O PostgreSQL executou em outra CPU, sem rede e com volume próprio. A ordem A–B–B–A alternou recepção individual (A) e `--evi-batch` (B). Cada bloco ofereceu cerca de 24 chamadas/s em cada classe, ponte PCMA e PCMA–G.729, por 20 segundos. O verificador conferiu os hashes dos binários, do perfil, da configuração e do PCAP e verificou a opção EVI contra o manifesto.

| Bloco | Recepção | Relatos EAGAIN | CPU SBC (CPU-s) | INVITE → 200 p95 PCMA / PCMA–G.729 (ms) |
| --- | --- | ---: | ---: | ---: |
| A1 | Individual | 1.045 | 25,251 | 5,406 / 5,314 |
| B1 | Lote | 49 | 25,469 | 5,471 / 5,151 |
| B2 | Lote | 68 | 24,886 | 6,134 / 5,706 |
| A2 | Individual | 1.010 | 25,065 | 5,619 / 5,605 |

Todos os blocos tiveram mídia verificada nos dois sentidos e zero sessões RTPengine após a drenagem. O PostgreSQL reconciliou 3.840 chamadas, 19.200 marcos CDR, 3.840 tentativas e 19.200 mensagens SIP Ladder. Os cursores atingiram EOF e o conteúdo conferiu com os journals. Os relatos EAGAIN passaram de 2.055 para 117, uma redução de 94,3% nesta bancada e neste perfil. A mediana de CPU do SBC foi 25,158 CPU-s no modo individual e 25,178 CPU-s em lote. A mediana de WAL do cluster foi 16,715 MB e 17,367 MB, respectivamente. CPU, WAL e latência são resultados descritivos de duas repetições por modo.

Uma segunda execução usou um spool Go instrumentado exclusivamente para verificar o caminho do código, com a mesma oferta. Depois do encerramento por SIGTERM, `go tool covdata` confirmou 3.827 iterações de recepção no modo individual, com zero entradas no ramo em lote de `persistEVIWave`. No modo em lote foram 1.435 iterações e 876 entradas nesse ramo. O ramo instrumentado é o que envia múltiplos registros EVI à publicação em lote. A cobertura conta ondas do receptor, que podem incluir registros já vistos pelo journal. A integridade final vem da reconciliação independente da projeção SQL. Os dois blocos de cobertura tiveram 960 chamadas cada, 4.800 marcos CDR por bloco e zero mídia residual.

O analisador `lab/inspect-observability-profile-benchmark.py --compare-evi-batch` rejeitou um relatório cujo modo divergia do manifesto. A revisão independente conferiu a igualdade das condições, o controle negativo e a compatibilidade do caminho padrão. O relatório anterior de perfis com seis blocos foi regenerado byte a byte.

| Evidência em `.worktrees/routing-qg7/` | Artefato | SHA-256 |
| --- | --- | --- |
| `p7-evi-wave-loopback-48cps-20261215-093221/` | `verified-batch-comparison.json` | `6a4541d0446e66358ce2e5e9b012494ec150f233ed6d941b437a4c0594da3b24` |
| `p7-evi-wave-coverage-48cps-20261215-093641/` | `verified-coverage.json` | `afbf012eff89cf1370d289265f26e4d305c2fc47a637a4ace0b5d67c0ff133cd` |
| `p7-evi-wave-coverage-bin-91f4ee5/` | `luminor-cdr-spool` instrumentado | `04d8b86afcf12f6522fbcc19ea666893c7bfc4debd4f29d3fca9a6b3debc3bbe` |

Os diretórios de evidência guardam os lançadores, os resultados por bloco e as capturas. A recepção em lote continua opt-in. QG7 segue parcial para operação sustentada em bancada com gerador independente e armazenamento de referência.

### Recepção EVI em lote pelo systemd

A atividade de engenharia convencional A levou ao arquivo de ambiente a opção de recepção já validada pela CLI. A revisão independente conferiu a precedência da flag explícita, os pré-requisitos e a garantia de que o pacote não escreve no arquivo de configuração. O Go passou em gofmt, go vet ./... e go test -race ./... em Linux offline. Os controles da CLI cobriram ausência, true/false explícitos e valores inválidos. O systemd rejeitou valor inválido e lote sem journal antes de tentar ler a credencial.

A VM Debian 13 executou sem interface de rede, com SIPp em loopback e journal em ext4 separado. A unidade instalada carregou cdr-spool.env e preservou seu hash na atualização do pacote anterior e na reinstalação com a opção ativa. O arranque com LoadCredential falhou no clone porque o arquivo de credencial não apareceu dentro da unidade. Para isolar o ensaio, um drop-in exclusivo da VM forneceu o DSN fictício por arquivo privado. Essa execução verifica o EnvironmentFile e o comportamento do spool, com a entrega nativa da credencial em aberto nesse clone.

Um controle separado com systemd 257.13 reproduziu a ausência do diretório de credenciais em seis unidades, inclusive uma unidade mínima sem as diretivas de proteção do spool. O resultado delimita a falha ao ambiente desse ensaio ou ao mecanismo comum de entrega da credencial. A causa raiz continua em aberto. Os códigos e os logs por unidade estão em .worktrees/p7-credential-systemd-20261215-100503/evidence/. SHA-256 de summary.txt d4062e49803a181914114c463b2500001e0457ca4fe0bbdc09a6280cbf2b2e5a.

O modo individual projetou a primeira chamada. O OpenSIPS gravou a segunda enquanto o spool esteve parado. Ao ativar o lote, o serviço confirmou max_datagrams=8 no journal do systemd e recuperou os cinco marcos da segunda chamada. A terceira foi coletada em lote e a quarta após retorno ao modo individual. O PID da sinalização permaneceu igual. Depois de cada drenagem a fila estava vazia, o cursor estava no EOF do mesmo inode, e a projeção chegou a quatro sessões, vinte marcos e vinte eventos. Cada chamada teve 200 pacotes PCMA por ponta, tons verificados e zero sessões RTPengine residuais.

| Artefato em .worktrees/p7-evi-batch-systemd-20261215-094544/ | SHA-256 |
| --- | --- |
| luminor-sbc-cdr-spool_0.1.0+evibatchlab1_amd64.deb | 48b2515c58c59b42372f0ccd852612b5d8b14643e27b2c346dec949e9c77efcf |
| guest.serial.log | 21dd9376889ede0e43636886a5c453895230b616d241afcd8b9b9185e8a3effd |
| evidence/projections.txt | 61d5ddb187051e9511edf484e964ec1354ec78893a0cf01fa2ade01455644722 |
| evidence/captures.sha256 | 92321455f430be3f050ce58b18e7d631318b150e5af69f9cc1c70a104fce80da |

O recorte preserva o padrão individual e comprova a opção persistente e o replay no laboratório local. QG7 permanece parcial. A Lightsail continua com o perfil persistente pendente pelo requisito de um filesystem separado e compatível.

## Troca unilateral de SSRC

Na atividade de engenharia convencional A, uma ponta PCMA usou dois SSRCs sucessivos no mesmo endereço e porta. A outra ponta manteve o seu SSRC. Cada fase encaminhou oito pacotes por perna e um par SR/RR em ambos os sentidos. O auditor correlacionou os quatro Receiver Reports com as fontes observadas e os Sender Reports correspondentes pelo LSR. Também comparou perda, jitter e RTT derivados da captura com o retorno NG. Cada PCAP termina após confirmar o resultado do delete e a lista vazia de sessões.

No RTPengine 12.5.1.31, as listas de SSRC de mídia no final continham as duas fontes da ponta que alternou. CQ devolveu duas amostras para o emissor estável. LQ devolveu as mesmas duas e uma para cada um dos outros emissores. O emissor estável reportou uma fonte diferente em cada fase, embora ambas as amostras tenham sido resumidas sob o seu SSRC. O snapshot é insuficiente para atribuir a média agregada a um único par.

O replay nativo reconstruiu Bencode a partir das respostas JSON verificadas no fio. ASan e UBSan confirmaram m1 byte a byte, com e sem a opção de qualidade. Ficaram 16 pacotes RTP e quatro RTCP por perna, sem erros. A revisão independente verificou os vínculos do PCAP e os controles. O recorte mede PCMA com troca unilateral em um relay direto e isolado. A prova SIP integrada está no checkpoint abaixo. A coleta histórica por par ou intervalo segue pendente. QG7 mantém os critérios e a campanha em bancada.

Use o ambiente descrito em [qualidade RTCP na resposta final NG](#qualidade-rtcp-na-resposta-final-ng) e execute o runner com --source-switch. Para reproduzir o replay, aponte LUMINOR_MEDIA_TEST_RTCP_SOURCE_SWITCH_DIR para os resultados CQ e LQ ao executar lab/verify-p7-native-media-observation.sh com o fonte fixado, a captura de failover de controle e um diretório de saída.

| Evidência em .worktrees/p7-rtcp-source-switch-20261215/ | SHA-256 |
| --- | --- |
| switch-wire/cq.pcap | 599658b9ddd10a2508821ae50e2e600d8b48148f255735d8eb7dd03bbc33d766 |
| switch-wire/lq.pcap | ca6c21eb255b827fe9dca6136a617f4a015053dd4bd1ea88aff45d5f3858c4d0 |
| sanitizers/source-switch-cq.m1 e source-switch-lq.m1 | 42002d8728b913278b2261436cec4f532e2b01cb5f57e7a64a39613074ebd2d7 |

## Troca de SSRC em failover SIP concorrente

As duas chamadas sobrepuseram as tentativas iniciais, receberam 503 nos destinos primários e completaram o failover para outros destinos. Na rodada de controle, ambas as tentativas atendidas produziram m2. Na rodada com troca, o chamador da segunda chamada mudou de SSRC no segundo lote, após o BYE e o delete da primeira. O relay conservou o endereço e a porta, encaminhou mídia PCMA nos dois sentidos e encerrou sem deixar sessões NG.

O PCAP correlacionou as pernas SIP, os dois failovers, os 14 marcos CDR e as quatro tentativas com as respectivas respostas delete. O auditor conferiu as listas de SSRC sem duplicatas, os pares SR/RR e os RTTs. As tentativas recusadas permaneceram em m1 com contagem de mídia zero. A chamada atendida sem troca produziu m2. A tentativa atendida com troca preservou em m1 16 RTP e quatro RTCP por perna. O replay da captura com ASan e UBSan conferiu os quatro registros publicados, inclusive seus vínculos e horários.

O PostgreSQL 17 temporário recebeu os dois journals pelo spool com UIDs distintos. A consulta verificou as chaves de nó, geração, chamada e tentativa, e a qualidade por direção de cada fato. Houve 14 marcos CDR, quatro rotas e quatro observações de mídia. Somente o atendimento estável apresentou campos de qualidade.

Para repetir no runner lab/verify-p7-media-concurrent.sh, use formato Standard com LUMINOR_MEDIA_OBSERVATIONS=1, LUMINOR_MEDIA_TEST_RTCP_QUALITY=1 e LUMINOR_MEDIA_TEST_NATIVE_RTCP_QUALITY=1. Acrescente LUMINOR_MEDIA_TEST_RTCP_SOURCE_SWITCH=1 na rodada com troca. Execute lab/verify-p7-native-media-observation.sh com a opção de qualidade do replay e passe o media.mixed dessa rodada como quarto argumento. O lançador do replay SQL está em projection/run.sh no diretório de evidências. A revisão independente conferiu o vínculo com a tentativa e a rejeição de SSRCs duplicados. A evidência cobre uma única troca após o fim da outra chamada. Histórico por intervalo, ativação persistente e QG7 continuam pendentes.

| Evidência em .worktrees/p7-rtcp-integrated-switch-20261215/ | SHA-256 |
| --- | --- |
| final/switch/call.pcap | 40c5180f5cbf2ccccb360125c40055a2d064f983a0ca88a6d2dfb64e52ab8207 |
| final/switch/media.mixed | 90735a40d46a75491fa6adaca50927d8b807adc1185a0f0f5dc02d545948b4f5 |
| final/switch/correlation.json | 594ede4431a1d9d4addc03b95b89caf46bc0e9f7322e81502a7210e5cc33f1e2 |
| projection/media.txt | 453b18592ceebce474a887c09d9b68e6315352d6933cbdff241eb2f9b4c52625 |

## Origem das amostras RTCP por fonte

O tarball fixado do RTPengine 12.5.1.31 conserva os dois identificadores quando ssrc_receiver_report recebe o bloco RTCP. Em daemon/ssrc.c, rr.from identifica o emissor e rr.ssrc identifica a fonte reportada. O cálculo usa rr.ssrc para consultar o Sender Report, mas ssrc_stats_block grava apenas RTT, jitter, perda, horário e MOS. O agrupamento posterior por emissor perde a fonte reportada. Em daemon/call_interfaces.c, ng_stats_ssrc também reduz a série MOS progression por tempo. Nem as entradas da série nem a média trazem o segundo SSRC. Os dois Receiver Reports da ponta estável no PCAP do ensaio anterior, associados a fontes diferentes, confirmaram essa limitação do snapshot.

O exportador HEP existente em daemon/rtcp.c mantém o emissor e source_ssrc nos blocos RR. A mesma saída pode carregar dados SDES. Uma adoção para o Call Intelligence exige verificar a atribuição a pernas e tentativas, filtrar dados identificáveis antes da persistência e medir o custo do exportador. A outra opção é preservar o par ao admitir a amostra em ssrc_receiver_report e exportar somente agregados limitados. Comparar essas opções com a mesma carga é o próximo gate de arquitetura. A revisão deve avaliar a tradução de SSRC no transcoding e a diferença entre relatórios recebidos e gerados pelo relay.

O histórico só pode atribuir qualidade quando o evento preserva tentativa, perna, emissor, fonte reportada e intervalo observado. As amostras sem atribuição continuam indisponíveis. No próximo ensaio, use as duas chamadas concorrentes já reproduzíveis para conferir que a fonte antiga e a nova geram intervalos distintos. Inclua troca de SSRC com transcoding, duas fontes na mesma perna, repetição do evento, fonte sem RTT e saturação da coleta. Mantenha os contadores finais m1/m2 e verifique que a coleta continua limitada e sem dependências síncronas no caminho de mídia. O ensaio atual ainda não mede esses pontos.

### RR e SDES no exportador HEP

A prova de engenharia convencional usou RTPengine 12.5.1.31 do pacote fixado. O runner lab/verify-p7-rtcp-quality.sh, com --source-switch-hep, usa somente loopback em Docker sem rede. O receptor UDP local descarta os datagramas e o PCAP tem apenas dados da fixture. Cada execução CQ e LQ capturou 103 datagramas com zero descartes. O auditor vinculou endereços, portas, horário e identidade NG do HEP aos quatro Sender Reports, quatro Receiver Reports e um SDES de entrada. Confirmou todos os campos dos blocos RR e quatro pares distintos. O emissor estável reportou as duas fontes em eventos separados. O snapshot NG continuou agrupando as duas amostras do emissor estável.

O SDES exportou o marcador sintético como item CNAME de tipo 1. Os relatórios do auditor guardaram somente contagens e a indicação de presença do SDES. Precisamos separar campos permitidos antes de persistir eventos reais. A retirada de um datagrama HEP da cópia do PCAP fez o auditor reprovar pela falta de correspondência. Os cinco controles anteriores foram repetidos em CQ e LQ. A revisão independente conferiu a correlação e o item SDES. A prova cobre os bytes no fio de ambas as chamadas e a lista NG vazia. Seguem pendentes a entrega a um consumidor, o vínculo à tentativa comercial e a comparação de custo com agregados emitidos na engine.

| Evidência em .worktrees/p7-rtcp-hep-20261219/hep-final/ | SHA-256 |
| --- | --- |
| cq.pcap | 1ef23fbacd503868e41f6f7eaf41c2102f32c01a5db70b455d32cf3f6b737202 |
| lq.pcap | 08ad196a6fcded39bd9b60064e5df8678c88e80996b0033a4733425e5da9f7ec |
| cq-hep.json | 0d9c91133486b39c1a2789fd383811ecd62699f36b5933ffb80bcd92f5c80381 |

### HEP RTCP em failover SIP

Em Debian offline, o runner de failover SIP recebeu o opt-in LUMINOR_MEDIA_TEST_RTCP_HEP=1 junto ao cenário de RTCP com troca unilateral. O exportador enviou somente para o receptor descartável em 127.0.0.1:19063. A captura verificada tem 220 datagramas e zero descartes. O verificador liga a identidade NG e o endpoint HEP à janela entre o atendimento SIP e a consulta NG, usa o mesmo PCAP do relatório CDR e distingue as duas chamadas. A chamada estável gerou dois Receiver Reports. A que mudou de fonte gerou quatro, com os dois SSRCs reportados em momentos diferentes. As recusas 503 ficaram sem RTCP capturado. A última lista NG estava vazia. O controle sem HEP conservou dois m2. Na rodada com troca houve três m1 e um m2, que o replay nativo conferiu com ASan e UBSan.

A permutação das identidades NG da captura reprovou a associação. A revisão independente conferiu o vínculo ao PCAP e os novos destinos de evidência. O receptor descartou datagramas em vez de persistir conteúdo. Essa prova cobre PCMA com endpoints sintéticos distintos em loopback. Persistência filtrada, traduções de SSRC em transcoding e comportamento sob carga continuam pendentes. A Lightsail estava com a fila exclusiva ocupada e esta repetição foi executada offline.

| Evidência em .worktrees/p7-rtcp-hep-20261219/sip-final/switch/ | SHA-256 |
| --- | --- |
| call.pcap | 1c7f8725564478e5c03fc7e2a426ed7ef3d7208aa0f96a872015c8dd42255d33 |
| hep.json | 9904c4d93fa18c989f57f3dc64327fb579e907b569728e70261d9bd2ed748a5a |
| correlation.json | ac5352bf95d8e62646d0aa28d062432ca1d80518483d0ffc09141583347459e4 |

### Normalização de RTCP HEP

O decoder Go compartilha a validação do envelope HEP3 com o SIP Ladder. O modo RTCP aceita o protocolo RTCP JSON do RTPengine fixado, transportado por UDP, com Capture ID esperado e até 31 blocos por SR ou RR. Só devolve horários, contadores e identificadores numéricos ou derivados. A saída preserva a perda acumulada com sinal de 24 bits, a fração NTP binária do SR, o jitter em unidades do relógio RTP e LSR/DLSR. Ela mantém os SSRCs recebidos, anteriores à tradução. Um pacote exclusivamente SDES é descartado. Em um SR acompanhado de SDES, só os dados numéricos do SR e de seus blocos saem do decoder. Objetos ambíguos com chaves repetidas são recusados, inclusive quando o JSON resulta de mais de um SR ou RR no mesmo datagrama composto.

O conjunto normalizado leva um digest da sessão NG e digests de endpoints separados por sessão. Esses valores servem à correlação. Capture ID identifica uma configuração de captura e ainda exige autenticação ou isolamento do remetente no futuro ingresso. A sessão NG sozinha pode sobreviver ao failover e não permite escolher a tentativa. O vínculo persistente exige evidência conjunta da tentativa, dos endpoints e do intervalo observado. O decoder permanece fora do caminho de sinalização e mídia e esta etapa não instala um coletor.

O replay extraiu os payloads UDP destinados à porta de HEP dos PCAPs CQ, LQ e do failover, com tshark em Docker offline. O teste TestDecodeRTCPHEPCaptures lê os arquivos cq.hex, lq.hex e switch.hex no diretório LUMINOR_RTCP_HEP_CAPTURE_DIR. Passaram quatro SRs e quatro pares por captura direta, com um SDES descartado em cada. Na captura SIP, seis SRs corresponderam a duas sessões com dois e quatro pares. Os controles recusaram tipo SIP e NG, Capture ID divergente, chaves duplicadas, contagem incorreta, perda fora de faixa e IPv4 não especificado em formato mapeado. A revisão independente conferiu a normalização do endereço antes do digest e a compatibilidade do envelope SIP. Passaram go vet ./... e go test -race ./... com o replay habilitado, sem banco configurado para as suítes transacionais opcionais.

| Evidência em .worktrees/p7-rtcp-hep-20261219/go-replay/ | SHA-256 |
| --- | --- |
| cq.hex | 97fe84cb2d29bf947b244d9166137a46af8e8db2db356b234a9159ec593ad6bd |
| lq.hex | 9751b959b9b2189fa9a264e98d80547c72f04d4158616fef0a6a9396bf581391 |
| switch.hex | 35ad1b4503ec214f90f67c5a040ac2d8103e7c5d0f6534186e30d6382bfb0d2d |

### Atribuição RTCP por janela de mídia

O resolvedor Go usa Capture ID, digest de sessão NG, par ordenado de digests dos endpoints e o timestamp HEP. Aceita somente uma referência comercial e de perna para o instante consultado. Uma repetição do mesmo vínculo é idempotente. Vínculos diferentes que cobrem o mesmo evento geram ambiguidade. Os limites são início inclusivo e fim exclusivo, o que evita dupla atribuição quando uma janela termina no início da outra.

Para o replay offline, lab/export-p7-rtcp-attempt-intervals.py lê call.pcap e correlation.json da prova de failover. O exportador confere o SHA-256 do PCAP, o branch no answer NG e a correspondência do to-tag no delete. Também verifica se os IPs e portas dos endpoints e do relay coincidem nas respostas query e delete. A janela começa no atendimento SIP após o answer NG e termina no pedido de delete. O delete final observado omite via-branch. O ramo pertence à associação já verificada no answer, e o pedido final é ligado por sessão, to-tag e ordem no fio.

O teste TestResolveRTCPAttemptCapture lê attempts.json, correlation.json e switch.hex do diretório LUMINOR_RTCP_HEP_ATTEMPT_DIR. Os seis Sender Reports e seis Receiver Reports corresponderam às duas tentativas atendidas, com um RR por perna na chamada estável e dois por perna na chamada que mudou de fonte. O relatório SIP/NG precedente fornece a identidade comercial e a perna esperadas por sessão e emissor. Uma permutação de identidades ou pernas reprova essa conferência mesmo com as contagens totais intactas. Casos sintéticos cobriram reuso de endpoints em janelas adjacentes, sobreposição, porta divergente, Capture ID divergente e intervalo inválido. A revisão independente conferiu a janela e a associação.

A prova usa endpoints fixos, IP de relay observado, um único domínio de captura e timestamps no mesmo host. A coincidência do query e do delete confirma os endpoints da fixture e não estabelece o histórico de um caminho que sofreu rebinding ou renegociação. O coletor em serviço ainda precisa receber janelas autorizadas e completas por produtor, atualizar os endpoints a cada troca verificável e resolver divergências de relógio antes de gravar as amostras. O fato terminal de mídia e a rota SIP não fornecem essas janelas.

| Evidência em .worktrees/p7-rtcp-hep-20261219/go-replay/ | SHA-256 |
| --- | --- |
| attempts.json | 43291b888cd35250940eb1bda60f21990c29882e9f592a69a46172586f2c18b4 |
| correlation.json | ac5352bf95d8e62646d0aa28d062432ca1d80518483d0ffc09141583347459e4 |
| switch.hex | 35ad1b4503ec214f90f67c5a040ac2d8103e7c5d0f6534186e30d6382bfb0d2d |

### Persistência das observações RTCP atribuídas

A migração 00017 cria o histórico por tentativa e perna. A gravação usa o resolvedor de janelas e exige que o fato terminal da mídia tenha a mesma sessão NG e timestamp igual ou posterior ao evento. O writer tem SELECT e INSERT. A FK permite que o expurgo do fato pai remova suas observações; uma exclusão concorrente também é devolvida ao chamador como pai ainda não verificado. Nenhum endereço, endpoint em digest, Call-ID bruto, SDES ou payload HEP entra no JSON de métricas.

Cada datagrama recebido resulta em uma linha atômica, inclusive um SR com mais de um bloco RR. A chave de reentrega combina identidade da chamada e tentativa, perna, Capture ID, instante em microssegundos, emissor e tipo RTCP. Uma reentrega idêntica retorna sucesso. Dois conteúdos divergentes sob a mesma chave geram conflito e preservam a primeira observação. O exportador HEP não traz sequência que permita separar com segurança uma colisão nessa chave. A origem autenticada e o tratamento operacional de conflitos continuam a cargo do futuro ingresso.

Na prova PostgreSQL 17 offline, o sink usou o papel luminor_cdr_writer no cluster descartável. A migração foi aplicada e a reentrega concorrente de quatro observações idênticas conservou uma linha de dois blocos. Uma alteração de jitter na mesma chave foi recusada, com os dados originais preservados. Passaram o retry após falta do pai, a recusa de sessão divergente e a cascata concorrente. O replay repetido dos bytes HEP de duas chamadas gravou seis SRs e seis RRs. Os testes anteriores dos fatos m1 e m2 também passaram. A instalação fresca foi simulada com o papel criado após a migração. O trecho de grants do instalador concedeu somente SELECT e INSERT e também executou com a tabela nova ausente. Passaram go vet ./... e go test -race ./... com os replays de captura configurados.

Para reproduzir, use um PostgreSQL descartável com cluster_name=luminor-cdr-proof, fsync ativo e somente socket Unix. Defina LUMINOR_LAB_CDR_PG_SOCKET para o socket, LUMINOR_RTCP_HEP_ATTEMPT_DIR para o manifesto e os datagramas da prova anterior, e execute go test -race ./internal/cdrspool -run 'TestPostgres(RTCPObservation|Media)'. A ativação do receptor, o fornecimento de janelas em serviço, a exposição do histórico via API e as medições de carga continuam pendentes.

| Evidência em .worktrees/p7-rtcp-hep-20261219/pg-store/ | SHA-256 |
| --- | --- |
| replay.log | 97a5d4c6ff33512a46faaaec1920587b34daad424d5a553d2369b84c8f656dc1 |
| pg-init.log | 9c893131928d76e7eb7a69847c618b348d8f690350f0063ab95c1c1903e75239 |
| bootstrap.log | 4ed577d651ffcb42d4f7f6b0b254ef329a5a7996666984098bda4c2e8c70ea4e |
| full-go.log | aae964aff1c7f4f42f7f713f83faba04e3da4d46ac841e53cba77a2cb27b3918 |

### Consulta do histórico RTCP por tentativa

GET /api/v1/call-intelligence/calls/media/rtcp aceita node, boot, logical_call e attempt, com after opcional para continuar a página. Exige a mesma permissão siptrace:read do Call Intelligence. A resposta contém attempt, items e next. Cada item contém horário, perna, SSRC do emissor, tipo 200 ou 201 e os campos numéricos de SR e RR disponíveis. Jitter conserva a unidade de ticks RTP. A resposta não expõe conteúdo RTCP bruto, endereços nem SDES.

A migração 00018 acrescenta o índice cronológico e a permissão SELECT para o papel da API. A consulta exige sessão comercial e tentativa de mídia no mesmo snapshot. A página limita os resultados a 64 e usa uma chave estável que inclui o tipo de pacote e o identificador de captura para desempate. O cursor está vinculado à chave comercial e à tentativa. Identificadores de captura não aparecem nos itens. O valor está no cursor de paginação, que não tem finalidade de segredo. Eventos tardios anteriores ao cursor aparecem ao consultar desde a primeira página. Uma tentativa existente sem observações devolve uma lista vazia. Um fato incompleto ou inesperado devolve 503 para evitar que campos ausentes sejam exibidos como zero.

Em PostgreSQL 17 offline, Goose aplicou as migrações até 00018. O teste com leitura sob SET ROLE luminor_alpha_api gravou pelo sink e consultou os 12 registros HEP das duas chamadas SIP previamente capturadas. A prova HTTP do middleware confirmou 401 sem credencial e 403 para viewer. Com operator, o empate no corte entre SR e RR, a troca de Capture ID no mesmo instante e o isolamento por geração passaram. A consulta também recusou cursor de outra tentativa e dados inválidos. A revisão independente conferiu o limite, os grants e a validação de campos obrigatórios. A prova do console está na seção seguinte. O histórico continua sem uma fonte de janelas em serviço.

| Evidência em .worktrees/p7-rtcp-hep-20261219/api-history/ | SHA-256 |
| --- | --- |
| replay.log | e60198338dc600c27598fa6959802982fbdf1e3c0c6ce4bc19f812a27426f447 |
| migrations.log | 39c9dcc68d13b37cef88887a6262f31e6540eab4ec5ad5aa066b70dde3f0ae32 |

### Histórico RTCP no console

O operador abre Mídia por tentativa e solicita o histórico RTCP da tentativa desejada. A tela apresenta o horário UTC com microssegundos, a perna, o emissor e os campos de SR e RR que têm medição. Jitter permanece em ticks RTP e a perda no intervalo usa a fração RTCP sobre 256. O histórico é paginado separadamente dos contadores finais. A troca de tentativa cancela a consulta anterior. Quando uma página falha, os controles permitem voltar ou tentar novamente.

A prova de navegador iniciou a Management API autenticada e o PostgreSQL 17 num contêiner Debian sem rede externa e sem portas publicadas. O replay gravou os datagramas do PCAP pelo sink, e a fixture usou os contadores m1 do journal para abrir a tentativa com troca de fonte. O Chrome confirmou quatro Sender Reports e quatro Receiver Reports em uma única tentativa. O cenário sintético adicional conferiu o cursor, o descarte da página anterior ao trocar de tentativa, o histórico vazio e o retorno após erro. Passaram 35 testes Playwright. As duas outras fixtures reais, de linha do tempo e SIP Ladder, ficaram desativadas nesta execução. A revisão independente encontrou a falha de recuperação da página seguinte e a regressão passou após a correção.

Para reproduzir, monte o repositório em /src, os arquivos attempts.json, correlation.json, switch.hex e media.mixed em /captures, e os binários api.test, goose e luminor-management-api em /proof. Execute lab/verify-call-rtcp-browser.sh no contêiner isolado com nome luminor-rtcp-browser seguido de hífen e 14 algarismos. Defina LUMINOR_RTCP_BROWSER_CONTAINER com esse nome ao executar os testes Playwright locais. A prova usa replay e não ativa coleta RTCP em serviço.

| Evidência em .worktrees/p7-rtcp-console-20261219/ | SHA-256 |
| --- | --- |
| console-live.log | ed44de0a2daf217399a1a0a27032e74e8b485f2150ea94866cb4c1ca67af93bf |
| live/database-replay.log | b2baf698837da29518dfa7fcb2f0d27f6fc2d7b817bd60c5a934423765d9a19b |
| live/migrations.log | 34a76bb8b0e710d83624d86612f3a98c79d6904eb04f99e9cd337dd95557e034 |

### Admissão RTCP em socket Unix

O subcomando luminor-cdr-spool serve-rtcp abre um socket SOCK_SEQPACKET com modo 0600 em um diretório 0700 do próprio usuário. O lançador deve proteger os diretórios ancestrais e reservar a conta para processos confiáveis. O serviço verifica o UID da conexão pelo mesmo autenticador da admissão CDR. A conexão autoriza o adaptador local a entregar a observação e atestar o conjunto completo de janelas que a cobre. Capture ID e sessão NG são conferidos, mas não autenticam o RTPengine. A ativação depende de uma fonte autorizada das janelas.

O processo recebe --socket, --node, --capture-id, --db-schema e --db-url-file. Sem arquivo indicado, reaproveita a credencial cdr-postgres-dsn do systemd quando disponível. A conexão PostgreSQL continua restrita a socket Unix. O subcomando permanece fora da unidade padrão.

Cada conexão leva um JSON canônico com version igual a 1, packet com o HEP em base64 e intervals com as janelas completas da mesma sessão. Cada janela usa session, boot, logical_call, attempt, leg, source, relay, start_us e end_us, nessa ordem. O limite externo é de 64 KiB, com até 32 janelas e 32 KiB de HEP. O limite externo também se aplica ao tamanho da representação em base64 e das janelas. A unidade acima do limite é recusada por inteiro. O serviço rejeita dados auxiliares e limpa os buffers. O pacote bruto não segue para o PostgreSQL.

ACCEPTED confirma o commit, inclusive uma reentrega idêntica. IGNORED indica SDES descartado. REJECTED e CONFLICT identificam recusas definitivas para aquele pedido. RETRY indica que a gravação pode ser repetida, por exemplo enquanto o fato pai não foi verificado. A ausência de confirmação também permite reenviar os bytes originais, já que a gravação pode ter sido concluída. Cada conexão tem prazo de cinco segundos e sua gravação é cancelada ao desligar o serviço.

No laboratório, os 12 datagramas RTCP dos dois failovers passaram pelo binário real e foram gravados com o papel PostgreSQL do spool. Antes do reenvio, uma consulta separada confirmou que o primeiro datagrama já havia sido gravado mesmo sem o produtor ler a confirmação. O replay terminou com seis SRs e seis RRs. O teste recusou descritores junto de um frame real, janela de sessão divergente e configuração inválida antes de abrir o socket. Passaram o descarte de SDES, a sinalização de retry, o cancelamento após entrada no sink e o controle de UID distinto do autenticador compartilhado. A revisão independente conferiu esses limites.

Execute os testes com LUMINOR_LAB_CDR_PG_SOCKET no cluster temporário, LUMINOR_RTCP_HEP_ATTEMPT_DIR para os artefatos verificados e LUMINOR_LAB_RTCP_ADMISSION_BINARY para o binário Linux do spool. O cenário usa um adaptador de replay. Ainda não há emissão de janelas pelas engines nem instalação persistente dessa admissão.

| Evidência em .worktrees/p7-rtcp-hep-20261219/unix-admission/ | SHA-256 |
| --- | --- |
| replay.log | a20b5cae261e8b923f3429fea773efccd571c8a540d7c2323c46d43e3ba67191 |
| luminor-cdr-spool | 67485516694c6643c884f4a0dffc8c5cb08c93319fa5d4039775d8272f7f893e |

### Cópias RTCP HEP com dois destinos

O ensaio estabelece PCMA em duas pernas pelo NG. Envia um Sender Report antes do espelhamento, adiciona um terceiro destino com RTCP-mirror, envia um relatório em cada sentido e repete após remover o espelho. O cenário confirma cada payload nos sockets receptores. O auditor independente do PCAP confirma os relatórios integrais, endpoints de origem e destino, campos numéricos HEP e a quantidade de cópias. A remoção de uma mensagem HEP em uma cópia do PCAP fez a auditoria reprovar.

Em CQ e LQ, quatro datagramas SR no ingresso produziram cinco no egresso e cinco mensagens HEP. O SR espelhado gerou duas mensagens HEP byte a byte iguais, inclusive o timestamp. O sentido inverso e os dois controles sem espelho geraram uma mensagem cada. Cada captura terminou sem perda do capturador e com lista NG vazia. A regressão de troca de fonte com HEP também passou em CQ e LQ.

Reproduza com `bash /src/lab/verify-p7-rtcp-quality.sh --fanout-hep` na imagem local `luminor-cli-v2-vm-tls:7807c4d`, com rede desabilitada e mounts do projeto, do pacote e do diretório de evidências. A fixture e o PCAP ficam em `.worktrees/p7-rtcp-hep-20261219/fanout-final`. Hashes SHA-256 da prova:

| Artefato | SHA-256 |
| --- | --- |
| RTPengine 12.5.1.31 | `bcd7265c3d20767532f5dcdd825e6ce827fcb1c63a1d9f3922de7c817e7d3a9e` |
| cq.pcap | `50e72520468b46ea83bf623e83b1c3f7174e11dca3bf896bf3b0daf612f543cf` |
| lq.pcap | `2a95cfa72caa58f419f31771a5397038ecde1c6939d725e0538b6efe5401ee00` |

A Lightsail Debian 13 amd64 repetiu CQ e LQ no diretório `~/luminor-lab/packages/p7-rtcp-fanout-3b0590e-1b1c4ec9c9b0`. O executor `run.sh` verificou o manifesto, abriu um namespace com `unshare --net` e executou a fixture com apenas loopback. Configure `LUMINOR_RTCP_PROOF_DIR` e `LUMINOR_RTCP_PROOF_PACKAGE` para apontar para um diretório de evidências dedicado e o pacote verificado. O runner recusa a rede do host. A prova comparou antes e depois interfaces, endereços, rotas, listeners, namespaces nomeados, firewall e HTTP do console. SSH, console HTTP 200 e fila liberada foram confirmados ao final.

| Artefato na Lightsail | SHA-256 |
| --- | --- |
| input.tar com executor e manifesto | `1b1c4ec9c9b01a0d5e8cc4d25d426d363abf87285d2f6393f1f009e5e6504fd2` |
| proof/cq.pcap | `37b3e0f72f929b557353806e00f99944cb68923d81af33799474cee98b669d69` |
| proof/lq.pcap | `a1c4bd26cbe52ecd57ecb676c17da882b64655efba3565b4f9b5626e780d3c58` |

O caminho no RTPengine fixado chama o processamento RTCP dentro do laço de destinos. O HEP atual registra a origem e o socket de recepção. Esses campos são iguais para as duas cópias e são insuficientes para identificar para qual destino o relay processou o relatório. A próxima prova deve obter no ponto de processamento o par orientado de monólogos e cruzá-lo com as tags das pernas confirmadas no OpenSIPS. A via-branch ocorre de um lado do diálogo no RTPengine e exige associação explícita. UIDs de monólogo têm escopo de sessão. Uma prova pontual não estabelece os limites de uma janela nem comprova entrega ao destino.

QG1 e QG2 cobrem os limites da evidência e a revisão independente. QG3 cobre a mídia bidirecional e a inspeção dos relatórios na bancada, QG6 as regressões existentes, QG8 a execução em loopback sem rotas externas e QG10 o procedimento e os hashes. Nenhum binário ou serviço mudou neste checkpoint. A instrumentação em C, sua revisão e sanitizers, a validação em serviço e os ensaios de capacidade mantêm seus gates pendentes.

### Par de monólogos no ponto de processamento RTCP

A candidata de laboratório aplica um patch à fonte RTPengine 12.5.1.31, publicada pela Sipwise sob GPL-3.0-or-later com exceção para OpenSSL. A opção `--homer-enable-rtcp-monologues` requer Homer com RTCP ativo e mantém o comportamento anterior quando desabilitada. Em cada passagem completa do parser com conteúdo HEP, a opção anexa `luminor_path` versão 1 com os segundos e microssegundos de criação da sessão e os IDs dos monólogos de origem e destino selecionado. A emissão opt-in exige Call-ID de 1 a 512 bytes e limita o JSON do fornecedor antes da extensão a 30 KiB, reservando espaço para a extensão e o envelope. Nenhum campo adicional carrega tags, SSRCs, SDP ou endereços. O NG inclui `luminor_monologue_id` nas estatísticas por tag somente com a opção habilitada.

O worker lê os objetos sob o lock de leitura da chamada e copia os valores no mesmo buffer do HEP. O ponto prova de qual monólogo veio o relatório e qual destino o parser processou. A confirmação da entrega depende da observação no destino. Os IDs começam em zero, têm escopo da sessão e devem ser combinados com a identidade do produtor, a geração, a sessão NG e a criação. Uma tag reutilizada pode aparecer em mais de uma estrutura histórica. O adaptador deverá recusar esse caso e obter vínculos confirmados sem deduzir retrospectivamente uma janela de validade. Um coletor que ignore o campo conserva a semântica atual. A emissão durável das janelas e a atribuição comercial continuam pendentes.

O baseline nativo foi verificado em CQ e LQ. A emissão anterior preserva os endpoints de ingresso e não identifica o destino selecionado. O patch pode ser retirado quando a versão suportada fornecer o par com identidade e semântica equivalentes. O empacotamento dos serviços permanece no baseline atual.

Compile com `lab/build-p7-rtcp-monologue-candidate.sh SOURCE_ARCHIVE NEW_OUTPUT` em Debian 13 com as bibliotecas de compilação do RTPengine. `--sanitizers` usa ASan e UBSan no perfil relay. `--ubsan` preserva o transcoding na build com UBSan. As duas variantes instrumentam os objetos C alterados. Execute `lab/verify-p7-rtcp-quality.sh --fanout-hep-monologues` em um namespace descartável com `LUMINOR_RTCP_PROOF_BINARY` apontando para a candidata. Repita com `--fanout-hep` para comprovar o padrão. No ensaio de failover, adicione a candidata ao PATH e habilite `LUMINOR_MEDIA_TEST_RTCP_HEP_MONOLOGUES=1` junto aos controles de HEP e troca de fonte da prova anterior.

Em Debian offline, a comparação com NG confirmou cinco trajetos HEP no espelhamento em CQ e LQ e preservou as cópias idênticas com a opção desligada. Dois failovers SIP concorrentes em PCMA tiveram 12 relatórios SR/RR vinculados às tags do ramo atendido, zero relatórios nas recusas 503 e zero sessões residuais. A inversão das pernas no manifesto fez a auditoria reprovar. A fixture histórica continuou reproduzível e a configuração sem Homer foi recusada.

Na Lightsail, o lote `~/luminor-lab/packages/p7-rtcp-monologues-f86264e800f8` repetiu o espelhamento em CQ e LQ sob fila exclusiva e namespace de loopback. Os cinco trajetos foram conferidos contra o NG em cada rodada. Interfaces, rotas, firewall, listeners e HTTP 200 do Alpha conferiram antes e depois. O ensaio analisou a candidata extraída somente no laboratório.

| Artefato | SHA-256 |
| --- | --- |
| Candidata RTPengine | `13e09e3013cdda1683ba0413e695fdf6fc465309a6d3a86aecb45a12de18ad05` |
| monologue-sip-final/call.pcap | `4f993536805c836987eb75664c3625416fa7831651de04c980603c073bb2e5d1` |
| monologue-sip-final/correlation.json | `b51343e62d3f81583a1ac41745a1d71f2c34f68db8ab325e694031beb9db754d` |
| Lightsail input.tar | `f86264e800f84a8b41c4aa13a0659e83593bdcef15d9a236b7a9778d1dd9abec` |
| Lightsail proof/cq.pcap | `68fc0bb898542e69df19b4140d4e142110d9468858777856760df5b8a3039ef1` |
| Lightsail proof/lq.pcap | `f8e5025d7af399c636d6cd782e43d451090b8adaddc5e1bd1842d26e30258810` |

A revisão independente conferiu escopo do ID, lock, vida útil, ownership e o caminho de erro e motivou o limite do envelope. Os resultados funcionais sustentam QG1–QG3, QG6, QG8 e QG10 neste recorte. QG4 tem evidência de ASan e UBSan nos objetos C alterados no perfil relay e UBSan com transcoding compilado. Ambos passaram CQ/LQ e dois failovers. Os binários instrumentados têm SHA-256 8b45dbf59843ef904e221a02a2d2b2bfe40222e59160f35c452218b7e5aa52d9 e 134bb1199719760d536b8d70f8e7e5c83a37a1a267b4ed1cbb2029aa1c14f9c9, respectivamente. A detecção de vazamentos ficou desabilitada. ASan com transcoding falhou no loader antes do daemon e segue pendente. Implantação, tolerância a falhas da ingestão e custo no caminho de mídia têm gates próprios.

### Admissão V2 por sessão e par de monólogos

O mesmo socket Unix privado do spool admite as versões 1 e 2 em mensagens JSON canônicas. A credencial continua sendo o UID do adaptador local, com nó e Capture ID definidos no servidor. Na V2, a mensagem traz `version`, `packet` em base64 e `bindings` com até 16 vínculos. Cada entrada usa, em ordem, `session`, `boot`, `logical_call`, `attempt`, `ng_branch`, `created_us`, `ingress`, `egress`, `start_us` e `end_us`. `ng_branch` vazio representa a ausência explícita de ramo. Os IDs zero-base são válidos. Há dois sentidos derivados de cada par e a janela tem início inclusivo e fim exclusivo. Continuam os limites de 64 KiB da mensagem e 32 KiB do HEP.

O decodificador exige os cinco campos inteiros da extensão `luminor_path` versão 1. O spool recusa mistura de contratos. Na V2, sessão, criação e par ordenado precisam coincidir com a janela atestada. Um vínculo concorrente que contradiga o par da mesma tentativa ou uma resolução ambígua impede a gravação. Assim, a cópia destinada ao espelho fica fora do histórico comercial mesmo quando o SR recebido e o endpoint de origem são iguais aos da cópia válida.

O sink reaproveita a chave e as tabelas da V1. Para a V2, o fato terminal confere também o ramo NG, tanto para inserir quanto para reconhecer reentregas. Um fato ainda indisponível ou divergente devolve RETRY. O PostgreSQL mantém o conteúdo numérico dos relatórios. A procedência interna, SDES e o datagrama bruto ficam fora do histórico.

O adaptador autorizado precisa verificar o ramo, a geração da instância RTPengine e a janela antes de enviar o vínculo. O teste deriva essa evidência do PCAP completo de bancada, incluindo resposta SIP, confirmação NG, consulta, delete e as duas pernas. Em serviço, uma consulta terminal isolada é insuficiente. Os IDs de monólogo e a criação NG também não empregam uma geração que sobreviva a reaproveitamento ou restore. A captura autenticada, a emissão de janelas e o comportamento diante de perda ou ambiguidade em serviço continuam pendentes.

Os arquivos locais de replay ficam em `.worktrees/p7-rtcp-hep-20261219/native-admission`. Para produzir `bindings.json`, execute `lab/export-p7-rtcp-attempt-intervals.py PCAP CORRELATION --monologues`. Extraia os payloads UDP da porta 19063 para `switch.hex` e `fanout.hex`, usando a captura SIP e o CQ de espelhamento, respectivamente. Use a fixture CQ como `fanout.json`. Execute `go test -race ./internal/cdrspool -run 'TestPostgresRTCPNativeAdmission|TestRTCPMonologueAdmissionExcludesMirror'` com `LUMINOR_RTCP_NATIVE_PROOF_DIR`, `LUMINOR_LAB_CDR_PG_SOCKET` e `LUMINOR_LAB_RTCP_ADMISSION_BINARY` apontando para os artefatos, o socket isolado e o binário Linux do spool.

No PostgreSQL 17.12 offline, o executável Linux `luminor-cdr-spool serve-rtcp` recebeu 24 entregas V2 e conservou 12 linhas de duas tentativas atendidas. A revisão da prova conferiu a perna de cada relatório gravado com os IDs já verificados no PCAP. Pedidos com ramo divergente, criação diferente, outro destino, janela vencida ou evidência ambígua ficaram sem gravação. Os controles verificaram tentativa recusada com a mesma sessão NG e recusa de HEP nativo pela V1. Em um socket do mesmo servidor de admissão com sink de verificação, passaram quatro relatórios comerciais e a cópia para monitor foi recusada. O replay V1 de um PCAP anterior continuou gravando 12 observações. Passaram `go vet ./...` e `go test -race -count=1 ./...`, incluindo o PostgreSQL descartável com `pg_dump` e `pg_restore` 17.12. O ensaio não instalou serviços.

| Artefato | SHA-256 |
| --- | --- |
| Binário do spool | `efbec948abf0a4e81d6a979603162d0bb753e92080118e35ccae8b42c94e87a9` |
| bindings.json | `8346c1a3c7a13846125671c2ae29970a2122c61a50204d593bdc30c6edf9dc03` |
| switch.hex | `89d84fe11a08dd253eb4b88b5abef92a2d7b1b5d358750843ba06c9f196d78ba` |
| fanout.hex | `ad4d98d1733893a1a79b1cbb5466587310205ec51810049ab1974457613b62bc` |
| replay.log | `b57561c2359181351939082a15cef6c83c3b6d009bad501df83b49c821777075` |

A revisão independente e os controles sustentam QG1, QG2, QG5, QG6, QG8, QG9 e QG10 no recorte da admissão administrativa. A prova de SIP/RTP do produtor está no checkpoint anterior. QG4 em engines e QG7 de carga preservam seus critérios na ativação persistente.

### Recibos NG e geração de processo para o RTCP

A candidata de laboratório RTPengine 12.5.1.31 gera uma identidade de 128 bits no início do processo, somente com a opção `--homer-enable-rtcp-monologues`. O identificador é imutável até a saída do processo. O HEP nativo usa `luminor_path` versão 2 e inclui a geração junto à criação e ao par de monólogos. O NG devolve `luminor_rtcp_generation` nas estatísticas. As capturas anteriores no formato HEP nativo versão 1 permanecem reproduzíveis.

A resposta NG inclui `luminor_rtcp_answer` somente após a aplicação bem-sucedida da resposta SDP e antes da liberação do lock de escrita da chamada. O recibo inclui geração, criação, horário e par de monólogos na ordem das tags da requisição. Se o par estiver associado a um ramo, a requisição deve indicar esse ramo e a correspondência deve ser única. Para o encerramento integral e imediato, o NG inclui `luminor_rtcp_closed_sec` e `luminor_rtcp_closed_usec`. A engine amostra o corte antes de aposentar a mídia e de liberar o lock. Uma exclusão adiada pode continuar com mídia ativa e fica sem recibo de fechamento.

A admissão V2 do spool aceita `rtp_generation` no vínculo. Para HEP nativo versão 2, as duas gerações devem coincidir. A versão anterior só pode ser associada a uma evidência histórica sem geração. O adaptador de laboratório extrai os limites de recibos conferidos no PCAP, cruzando a resposta NG, as tags, o ramo e os timestamps HEP. A prova cobre chamadas cuja captura comprova ausência de alteração intermediária do par. Uma oferta que altere o caminho antes do próximo answer pode invalidar a janela anterior. O projeto ainda precisa registrar essa transição e transportar os recibos por fonte autenticada em serviço.

Em Debian offline, a candidata produziu dois recibos de resposta e dois cortes terminais nas chamadas com failover 503 → 200. O auditor situou 12 relatórios nas janelas atestadas e cruzou a geração, as tags e o ramo do NG com o HEP. O runner legado de monólogos passou com a nova geração presente. O spool e PostgreSQL 17.12 passaram no replay dos recibos e recusaram geração divergente. `go vet ./...` e `go test -race -count=1 ./...` passaram.

Toda a lógica nova de geração, amostragem e formatação nos objetos `main.o`, `call_interfaces.strhash.o` e `rtcp.o` passou nos dois failovers sob ASan e UBSan no perfil de relay. A primeira tentativa de instrumentar também `call.o` parou na inserção da lista upstream no primeiro offer. O build final conserva o chamador em `call.o` e instrumenta a criação do recibo em `call_interfaces.strhash.o`. A detecção de vazamentos estava desabilitada. O caso da build transcoding com ASan segue na matriz anterior.

A Lightsail repetiu CQ e LQ sob a fila exclusiva no lote `~/luminor-lab/packages/p7-rtcp-receipts-256b07b3a1cb`. Dois daemons iniciados em sequência emitiram gerações distintas. Cada rodada validou o recibo de fechamento imediato, a ausência de fechamento no delete adiado, cinco HEPs e zero sessões residuais. Rede, firewall, listeners e console HTTP 200 conferiram antes e depois.

| Artefato | SHA-256 |
| --- | --- |
| Binário candidato | `ffb1614d94ceef9b2134ce1f207afb9ff5129cd6f75fbc39e347441b4032374f` |
| Binário relay ASan/UBSan | `1ecd9f60cb4157315d1f06d6f65ae7b1690bd4b816bfb9c2c490b1dea4c60662` |
| receipt-sip-published/call.pcap | `950694bf1c56fb65dbd2fbb3fe50adc7b29db00c1d4bf7a55c843881d09a9d39` |
| receipt-sip-published/correlation.json | `b5c2a01d724c0eb66dac7d062dcf43f0090bbbcf4b4725e3d2986a8bc14bb1df` |
| receipt-published-admission/bindings.json | `31fe755f1690d9f56b4a1be3103a08839d7f7e0fc25643658fc4b26dfaaee202` |
| receipt-published-admission/switch.hex | `27addb23dd4caccc1dae8c652b2b0fb77e1bc506784f7be23429952a46765050` |
| receipt-sip-published-asan/call.pcap | `a3012e015ac838c8fd6049bf58acd66e5daed24679a6c0860863815ed33171b8` |
| Lightsail input.tar | `256b07b3a1cbe5ca20ec768a2edd6d346fac6fda88a251170192329f08741588` |
| Lightsail proof/cq.pcap | `3a244787ff0bf147b8d1a108e3e6b04fa8f17062abd7fce93f0183660d3bf9fb` |
| Lightsail proof/lq.pcap | `c0cead7c941a6900c64ff1e43c7cacaef945b009ada247137425e40675bab34e` |

Reproduza o failover com `LUMINOR_MEDIA_TEST_RTCP_HEP_RECEIPTS=1` além das opções de observação de monólogos e troca de fonte da bancada anterior. Para repetir o spool com os limites da engine, exporte os vínculos com `lab/export-p7-rtcp-attempt-intervals.py --monologues` e use a fixture `receipt-published-admission`. A revisão independente conferiu o lock, a ordem das tags e a fronteira temporal. QG7 e a homologação persistente continuam pendentes.

### Invalidação do vínculo RTCP durante renegociação

A candidata usa uma revisão de mídia positiva por chamada, atribuída por uma sequência atômica do processo sob o lock de escrita. A sequência é compartilhada entre as chamadas, é limitada a INT64_MAX e não reinicia enquanto a geração estiver viva. Ao esgotar o espaço, a engine deixa de emitir HEP nativo atestado para as mutações seguintes. HEP `luminor_path` versão 3 inclui `epoch` junto à geração, criação e par já existentes. O NG expõe `luminor_rtcp_epoch` na estatística e inclui a revisão no recibo de resposta. Os replays HEP anteriores continuam usando o formato e os vínculos de suas versões originais.

O RTPengine avança a revisão antes de mudar o diálogo por oferta/resposta NG, antes das alterações de publicação/assinatura e durante exclusões. Uma oferta aplicada registra `luminor_rtcp_offer` com a revisão anterior, a nova revisão pendente e o corte amostrado antes da mutação. O recibo de resposta confirma outra revisão. O avanço ocorre mesmo quando uma operação que chegou à região mutável termina sem recibo. No delete integral imediato, as estatísticas capturam a revisão que existia no corte antes de retirar a chamada. Uma consulta NG periódica somente de leitura conserva a revisão. A opção da candidata requer controle exclusivo pelo NG e recusa listeners legados e HTTP/HTTPS, pois caminhos diretos de mídia em Janus não passam pelos recibos NG instrumentados.

A admissão V2 aceita `rtp_epoch` junto a `rtp_generation`. Uma revisão pendente do RTPengine jamais coincide com o vínculo anterior, inclusive se a janela anterior ainda abranger o horário do relatório e se tags, par, criação e endpoints continuarem iguais. O adaptador persistente precisa receber os recibos, associar cada revisão à tentativa comercial e ordenar os eventos sem reabrir recibos antigos de retransmissões NG. Esta candidata fornece a evidência necessária para esse próximo passo.

A prova em Debian offline manteve PCMA, o par de monólogos e os sockets nas três etapas. Enviou um SR por sentido antes da nova oferta, um por sentido enquanto aguardava resposta e um por sentido após confirmar o answer. As seis emissões HEP corresponderam às três revisões em CQ e LQ. O PostgreSQL 17.12 por socket Unix recebeu quatro linhas e recusou dois relatórios pendentes, inclusive após estender deliberadamente a janela anterior para cobrir os horários rejeitados. Passaram os replays históricos, o espelhamento, dois failovers SIP concorrentes, `go vet ./...` e a suíte Go com Race Detector. ASan e UBSan passaram na renegociação e no failover no perfil relay instrumentado, com a detecção de vazamentos desabilitada. A candidata final recusou as opções de listener legado UDP e HTTP quando a observação estava habilitada.

A Lightsail repetiu a renegociação NG em CQ e LQ sob fila exclusiva no lote `~/luminor-lab/packages/p7-rtcp-epochs-252c0d349f97`. A prova conferiu três revisões e seis SRs por rodada, duas gerações distintas, ausência de sessões residuais e preservação das interfaces, rotas, firewall, listeners e console HTTP 200.

| Artefato | SHA-256 |
| --- | --- |
| Binário candidato | `153b1d3a20c713534a1932a1135c96e3ececcd963a3e46b4212f469b28845a99` |
| Binário relay ASan/UBSan | `438d92aab67b9848af142d3a1b625724566cb4d1beb65b82417afac3fe3916eb` |
| epoch-final-reoffer/cq.pcap | `7ab492753d78b231f40b8cdb4c875f289b6a5652b1c92455a195747e7f6b53b7` |
| epoch-final-reoffer-asan/cq.pcap | `80bf1243cf591006894d73d6f9952f56f6950724ffe9ec7066d7cdc319c38246` |
| epoch-admission-final/epochs.json | `fc037f35578a09f914edbcecdd08d28acf9acb527a9666882efbe3fca02c7c22` |
| epoch-admission-final/epochs.hex | `0ba14122a99ff1e1693c6107981942390c0d0e63180a66325c86321efa35a009` |
| epoch-sip/call.pcap | `dbd7a67e68327ff6e9692ed8f57824659896e9c4133afc3196c645d31f91a8e6` |
| Lightsail input.tar | `252c0d349f9752e6da37988ab36ca82bffb5dbd655ad2b9442677085ed5b46d8` |
| Lightsail proof/cq.pcap | `3c8ab6f9512240c2048d8b9101be991deb0d79ecc35043b5c8e5ac1418a6816e` |
| Lightsail proof/lq.pcap | `e482671e2f198c0d5bc1021c92203d782e14f30d83ad3b83165bc289df54599a` |

Reproduza com `lab/verify-p7-rtcp-quality.sh --epoch-hep` e `LUMINOR_RTCP_PROOF_BINARY` apontando para a candidata. O replay `TestPostgresRTCPEpochTransitions` usa `epochs.json` e `epochs.hex` no diretório de evidências, derivados da configuração viva e dos seis datagramas HEP da prova. A revisão independente conferiu ordem dos locks, saturação e mutações concorrentes e identificou a restrição de controle NG. O gate QG7 de custo e a prova completa com re-INVITE e recibos persistentes do OpenSIPS seguem pendentes.

### Journal de recibos RTCP do OpenSIPS

A candidata OpenSIPS 3.6.10 oferece `media_rtcp_windows=1` no RTP Relay, em conjunto com `media_observations=1`. O módulo usa a identidade comercial e o par de tags congelados no primeiro offer. Respostas de negociações posteriores comparam o Call-ID NG, o nó efetivamente usado, as tags e o ramo antes de copiar o recibo. Na direção reversa, os IDs são recolocados na ordem comercial de ingresso e egresso. A reoferta consulta a chave congelada sem sobrescrevê-la.

A fila assíncrona copia apenas valores. O worker emite `E_LUMINOR_RTCP_WINDOW` para uma assinatura flatstore própria, separada do arquivo de Routing Trace e das observações finais. O bit de capacidade do RTP Relay protege o layout ampliado da estrutura compartilhada pelos dois módulos. Uma configuração anterior mantém os registros m1 e m2 e segue sem linhas w1. A candidata desta etapa não ativa a assinatura em serviços persistentes.

`w1` contém nó, geração do OpenSIPS, chamada lógica, tentativa, digest da sessão NG, ramo, operação, geração do RTPengine, revisão da mídia, próxima revisão, criação NG, horário do recibo e os IDs em ordem comercial. Abertura e fechamento levam a criação. O corte conserva a revisão anterior e indica a revisão pendente. Identificadores de tag, endereços e SDP ficam fora do arquivo. O fechamento depende de abertura anterior para a mesma geração e revisão; uma resposta em cache com revisão igual ou anterior não reabre a janela.

A abertura registra a aplicação NG durante a preparação da resposta SIP 2xx. O callback B2B fornece o status mesmo quando não há uma mensagem SIP parseada. O journal, sozinho, não atesta que o 2xx foi transmitido ou que o ACK chegou. O coletor persistente ainda precisa confirmar o desfecho comercial e tratar recibos ausentes ou atrasados. Rollback por resposta negativa, SDP tardio em ACK, codec diferido e ativação persistente continuam em etapas próprias.

A prova offline em Debian executou dois failovers PCMA 503 → 200 e comparou o journal com os recibos NG no PCAP. Houve duas aberturas e dois fechamentos. Na rodada com re-INVITE, uma chamada iniciou a renegociação no ingresso e a outra no egresso. O auditor conferiu quatro aberturas, dois cortes e dois fechamentos, as mesmas pernas orientadas, a revisão por relatório e a ausência de recibos nas tentativas recusadas. Em ambas as rodadas, a lista NG terminou vazia.

A reprodução em PostgreSQL 17.12 usou as quatro observações de mídia terminais do journal nativo e as janelas exportadas somente após a conferência SIP/NG/HEP. O executável Linux do spool gravou 20 dos 28 relatórios capturados. Os oito da revisão pendente e qualquer atribuição a 503 ficaram fora do histórico. Os controles de legado passaram com a opção desligada e com o RTP Relay anterior pareado ao RTPengine novo no OpenSIPS. `go vet ./...`, a suíte Go com Race Detector e ASan/UBSan no parser e fila passaram.

Para reproduzir a emissão em laboratório, use `LUMINOR_MEDIA_TEST_RTCP_WINDOW_JOURNAL=1` com a candidata OpenSIPS, RTPengine com recibos habilitados e `lab/verify-p7-media-concurrent.sh`. Adicione `LUMINOR_MEDIA_TEST_RTCP_WINDOW_REINVITE=1` para o caso com re-INVITE. O verificador `lab/check-p7-rtcp-window-reinvite.py` pode exportar `bindings.json` após validar `call.pcap`, `windows.w1`, `journal` e `attempts.r1`. Junte `windows.w1`, `journal`, `bindings.json`, `windows.hex` extraído da porta HEP e `routing` do mesmo ensaio e use `LUMINOR_RTCP_WINDOW_JOURNAL_PROOF_DIR` no teste `TestPostgresRTCPWindowJournalReinvite`.

| Artefato offline | SHA-256 |
| --- | --- |
| rtp_relay.so | `28cf7828c13dc9470f06a325458b409000e6fba3538e34004d47d0fca790c2d6` |
| rtpengine.so do OpenSIPS | `79904b676149b66c556353962c560fdbe608c5ab0ef48f840249f693c989a5c4` |
| Failover call.pcap | `eb8e0588861ed27738b09ffd4eea907b8842164195f1f1c062cd98c853cb35da` |
| Failover windows.w1 | `f4c6141ed5558282eeb0576c0ea4ddbd5fb9a8ddd99cabfe1f742f175c74e14c` |
| Re-INVITE call.pcap | `710c5f91686a2d6703de654310bf5c6b87d7816e907e212623f58ea07ae5036b` |
| Re-INVITE windows.w1 | `52cf76bbd70d8ec533307c808341e4cbf1eea07999048b5e7ca3bde63ca18911` |
| bindings.json | `05318a1f93fd7a3b3cb037947ea9bd55e3272a4e2da0282c184eb3856c8acf00` |
| windows.hex | `6c4b0cde557b8ed95af907e768b172d00e9b8c17c56bed34e8b9d74ac362581e` |

A Lightsail repetiu o failover e os dois sentidos do re-INVITE sob `~/luminor-lab/aws-suite.lock`, no pacote `~/luminor-lab/packages/p7-opensips-rtcp-windows-59e738f9d328`. A primeira tentativa esbarrou no acesso do UID da fixture aos módulos em um diretório privado. O staging em `/tmp` também não comportou os binários. O executor final usou uma área descartável no SSD, verificou hashes e preservou as interfaces, rotas, firewall, listeners e console HTTP 200. Cada ensaio terminou com a lista de sessões NG vazia e com o mesmo conjunto de recibos verificado offline.

| Artefato Lightsail | SHA-256 |
| --- | --- |
| Bundle | `59e738f9d32877b048395159d9cdeba7a629822769b2a79ccb2a672c194fc7a8` |
| proof/failover/call.pcap | `26b909179e2f114ee6f582754260e36bf5f72c6cb3da047165f5a60dcf7d261a` |
| proof/failover/windows.w1 | `306b0f8589f60f0d1e4e2a67966799da1294b3c1c02e04aef58b5a80aad227b0` |
| proof/reinvite/call.pcap | `07ee4837a4df4c4300686ff8667173547f29bb8f4a0407945b1795b857385678` |
| proof/reinvite/windows.w1 | `9f960e8f6e3cf851c70fcefb2a3d4e67149fda598d5e91843c4cce5034e23fd6` |

As revisões independentes conferiram o lock do contexto, o ownership da fila, o código 2xx disponível no callback e a guarda de layout do módulo. QG4 cobre o parser, o formatador e a fila nativa instrumentados. O custo QG7, autenticação do coletor em serviço, semântica para rollback e codec diferido e manutenção persistente do journal continuam pendentes.

## Leitura e composição dos recibos W1

O parser do spool lê o `windows.w1` bruto com identidade do nó fixada pelo chamador. Conserva a ordem do journal e emite intervalos meio-abertos para uma tentativa somente após o fechamento final. O corte termina a revisão vigente. Uma abertura posterior precisa superar a revisão pendente e conservar a identidade da sessão, a geração e a criação no RTPengine. Uma série inválida devolve zero intervalos. O teste confirma 16 intervalos válidos no limite do socket e a recusa de 17, além dos negativos de sintaxe, identidade, ordem, replay duplicado, lacuna observável e fechamento.

Em contêiner sem rede, o spool Linux comparou os quatro intervalos derivados do W1 com o oráculo independente SIP/NG/HEP. O replay no socket Unix com PostgreSQL 17.12 e papel `luminor_cdr_writer` gravou 20 relatórios, recusou os oito da revisão pendente e produziu zero linhas para tentativas 503. Passaram `go vet ./...`, a suíte Go com Race Detector e, em execução separada com os clientes nativos 17.12, a restauração de CDR e roteamento. Os logs estão em `.worktrees/p7-rtcp-hep-20261219/opensips-window-reader-proof`. SHA-256 de `replay.log`: `6a18053a75beb7c710ffb46c50c4c9eb7c72ee96b15cc7d41240f1c7b04c49f5`.

QG1 e QG9 cobrem a composição pura e o reaproveitamento do contrato V2. QG2, QG4, QG6 e QG8 cobrem os negativos, limites e a prova com socket privado e papel restrito. QG3 reaproveita as capturas de SIP, NG e HEP do checkpoint `d903294`. QG5 cobre o replay da suíte Go com Race Detector. QG7 fica para a integração com leitor persistente e QG10 cobre as duas revisões independentes e a publicação com evidência. A emissão da candidata já foi validada na fila da Lightsail. A composição executou no contêiner, sem ativação na VM.

Uma perda de prefixo inteiro pode deixar um par W1 aparentemente válido. A revisão de mídia é global ao processo RTPengine e seus saltos são esperados. A ativação depende de uma prova de continuidade da origem e do sucesso terminal SIP da tentativa, além de cursor e estado duráveis que permitam reentrega após reinício. O ACK, o rollback e o codec diferido permanecem no backlog funcional.

## Prova do resultado SIP para admissão RTCP v3

O spool verifica a resposta SIP terminal do INVITE inicial da mesma tentativa de egresso, por nó, geração do OpenSIPS e chamada lógica. A linha de `cdr_milestone` deve ter fase `cdr.ended` e código entre 200 e 299. Perda registrada para a chamada ou para a mesma tentativa bloqueia novas entregas e a confirmação de reentregas. Perda de outra tentativa permanece fora desse predicado. A resposta terminal pode preceder os relatórios de mídia. Seus limites de tempo continuam definidos pela janela e pela observação de mídia terminal. A consulta de inserção e a de confirmação idempotente usam a mesma prova. O papel do spool já tem acesso de leitura a essa projeção. Os modos anteriores preservam a consulta original.

Uma tentativa sem a prova completa devolve `RTCP/1 RETRY` e não gera nova linha, inclusive quando o resultado projetado ainda é 503. O CDR pode chegar fora de ordem e a projeção existente escolhe o primeiro fato pelo horário e pela sequência. Um marcador tardio de perda não remove linhas já gravadas. A prova de continuidade, a disposição do histórico afetado por perda tardia, o prazo de reentrega e o cursor durável ainda precisam ser resolvidos antes da ativação.

O replay usa `journal` original junto de `windows.w1`, `bindings.json`, `windows.hex` e `routing` em `LUMINOR_RTCP_WINDOW_JOURNAL_PROOF_DIR`. O teste entrega um relatório com janela confirmada antes de importar o CDR e exige `RETRY`. Importa os 14 eventos pelo mesmo parser e projeção PostgreSQL do spool e reenvia os relatórios capturados. Passaram 20 inserções, oito revisões pendentes recusadas e zero atribuições aos 503. Os controles conferiram CDR de outra tentativa, resposta sobre a chamada lógica, marco de atendimento isolado, 503, correção fora de ordem, perda global, perda da própria tentativa e reentrega. Vet, a suíte Go com Race Detector e a restauração PostgreSQL passaram localmente. Logs em `.worktrees/p7-rtcp-hep-20261219/opensips-window-terminal-proof`.

Na Lightsail, a fila exclusiva executou o mesmo binário e teste com a captura de re-INVITE arquivada. O PostgreSQL 17.12 descartável usou apenas socket Unix dentro de um namespace sem rota padrão. O teste preservou interfaces, rotas, firewall e listeners, e terminou com console HTTP 200. A tentativa inicial parou antes de inicializar o banco porque a extração sobrescreveu o modo do diretório de staging. A repetição preservou a travessia do diretório pelo UID do PostgreSQL e comparou endereços e rotas desconsiderando os temporizadores de validade. O resultado final foi `SUITE_STATUS=0`.

| Evidência Lightsail | SHA-256 |
| --- | --- |
| Bundle em `~/luminor-lab/packages/p7-rtcp-terminal-12a3d33cc06f` | `12a3d33cc06fa3ee151558e338fad4de023916bb9179155b4e48f53caef237a0` |
| PCAP SIP/NG/HEP arquivado | `07ee4837a4df4c4300686ff8667173547f29bb8f4a0407945b1795b857385678` |
| Recibos `windows.w1` | `9f960e8f6e3cf851c70fcefb2a3d4e67149fda598d5e91843c4cce5034e23fd6` |
| CDR `journal` | `f85e6ef8aa2c1d08854e4f139dba2ac9becfce3c63cf02733d76c16d68fd5c85` |

QG1 e QG9 cobrem a reutilização da projeção e a separação do protocolo v3. QG2, QG5, QG6 e QG8 cobrem ordem de chegada, privilégio do papel, perda e duplicatas. QG3 reaproveita a evidência da captura SIP original e QG4 usa a suíte instrumentada do Go para esta alteração. QG7 permanece pendente para o consumidor persistente. QG10 cobre as revisões independentes, a identificação dos artefatos e a execução na fila exclusiva.

## Continuidade dos recibos RTCP W2

No perfil B2BUA, o OpenSIPS 3.6.10 fixa o serial no estado da tentativa sob o lock do contexto, antes da fila. A opção `media_rtcp_windows=2` acrescenta o serial ao formato W2. A opção 1 mantém W1 e a 0 mantém a emissão desligada. O serial pertence ao envelope do OpenSIPS. A estrutura compartilhada com o provedor NG mantém o mesmo layout. Um recibo NG esperado ausente em uma operação bem-sucedida ou uma geração divergente invalida a tentativa W2 para fins de telemetria. A garantia de lock foi revisada nos caminhos B2BUA utilizados pelo Luminor.

O spool exige serial 1 no primeiro registro, continuidade até o fechamento e a mesma identidade em todos os registros. Perder o primeiro par ou um trecho intermediário impede a atribuição, mesmo quando as janelas restantes parecem válidas. Um fechamento ausente deixa a tentativa incompleta. Em W1, o mesmo sufixo de um par se parece com uma tentativa íntegra. A ausência de uma série inteira fica sem vínculo RTCP e só pode ser contabilizada com evidência externa ao W2.

Em Debian offline, SIPp, NG e HEP comprovaram dois failovers 503 → 200 e dois re-INVITEs iniciados em pernas opostas, sem sessões NG residuais. Cada tentativa atendida iniciou no serial 1. Nos re-INVITEs, cada sequência avançou por abertura, corte, nova abertura e fechamento até o serial 4. O binário do spool usou o CDR e o journal W2 reais, gravou 20 relatórios, recusou oito da revisão pendente e atribuiu zero aos 503. O replay removeu o primeiro par de cada tentativa e recusou o par restante. Também passaram os negativos de buraco intermediário, duplicação, mistura de versões, reordenação e ausência de fechamento. O mesmo binário OpenSIPS repetiu W1 nos dois sentidos. Passaram ASan/UBSan no formatador, nos leitores nativos e na fila, além de vet, Race Detector e restauração PostgreSQL. Os logs do spool estão em `.worktrees/p7-rtcp-hep-20261219/opensips-window-w2-spool`.

Na Lightsail, a fila exclusiva repetiu failover e re-INVITE em namespaces descartáveis. Interfaces, rotas, firewall e listeners conferiram, a lista NG terminou vazia e o console Alpha retornou HTTP 200. Para repetir, use `LUMINOR_MEDIA_TEST_RTCP_WINDOW_JOURNAL=2` com a candidata, adicione `LUMINOR_MEDIA_TEST_RTCP_WINDOW_REINVITE=1` no ensaio de renegociação e use `--version w2` nos oráculos. O replay PostgreSQL recebe `windows.w2` com os mesmos arquivos de CDR, HEP e oráculo da prova anterior.

| Evidência | SHA-256 |
| --- | --- |
| Módulo `rtp_relay.so` da candidata | `7c64bd6ec05509cccebcdd26b9370203b02ff47d10f697b022108997e154cb66` |
| Re-INVITE offline `windows.w2` | `b6256013a2f404c7447fffdd898926733e6d31be1498aab6b8146d7ed67460f2` |
| Bundle Lightsail em `~/luminor-lab/packages/p7-opensips-w2-22544258504c` | `22544258504c890471e7c40168a6fd26dbc5f55d505201951c08602ca8dcfafc` |
| Failover Lightsail `call.pcap` | `ef3a85b29958d9853a633c0305aebacd5dfa61a23846781939d3d4697b8c9216` |
| Failover Lightsail `windows.w2` | `b6a53fc448aac9342e0360b720ec5766e141704491db3b0924b70364db68d64f` |
| Re-INVITE Lightsail `call.pcap` | `18b479964b5ac2bd9bd6c74107e9f75368adb5018afc4a700d19159d6520f60e` |
| Re-INVITE Lightsail `windows.w2` | `3face55cea397e96cd9821947e39af2859e20207ea7eb85e58598ee1c48145bb` |

QG1 e QG9 cobrem o envelope separado e a compatibilidade W1. QG2 a QG6 e QG8 cobrem continuidade, SIP/NG/HEP por perna, sanitizadores, fila concorrente, limites do parser e regressão no PostgreSQL. QG10 cobre revisão independente e identificação dos artefatos. QG7 fica para o consumidor persistente. A próxima etapa exige leitor autenticado que aceite W2, estado e cursor que sobrevivam a reinícios e rotação, política de perda tardia e teste direto de recibo NG esperado ausente. A recepção persistente permanece inativa.

## Ingestão durável do journal RTCP W2

O modo normal de `luminor-cdr-spool` aceita `--rtcp-window-journal` e `--rtcp-window-state-dir` em conjunto após a migração 19. As variáveis correspondentes são `LUMINOR_CDR_RTCP_WINDOW_JOURNAL` e `LUMINOR_CDR_RTCP_WINDOW_STATE_DIR`. O leitor exige caminho absoluto, grupo e UID não root dedicados ao publicador. O diretório de origem pertence ao publicador e tem modo 0750. O arquivo regular pertence ao mesmo UID/GID, tem modo 0640 e passa as verificações de link e inode do leitor existente. O estado precisa ficar em diretório privado do spool. A validação verifica também os caminhos físicos para impedir que um alias coloque a fila dentro da árvore do publicador.

A nova fila reaproveita o limite de 1.024 eventos e 4 MiB das projeções auxiliares, respeitando limites menores definidos para o serviço. O cursor só avança pelo prefixo confirmado em disco. O leitor atravessa o par ativo e `.sealed` quando o escritor conclui o handoff marcado por `.pending`. A projeção `call_media_rtcp_window` guarda a linha W2 canônica por nó, geração do OpenSIPS, chamada lógica, tentativa e serial. O escritor PostgreSQL tem SELECT e INSERT. A reentrega idêntica é idempotente e uma divergência conserva tanto a linha original quanto o evento em conflito na fila. A chegada de W2 independe dos fatos terminais CDR e NG. Uma interrupção ou saturação do W2 mantém sua fila separada da admissão de CDR.

No contêiner offline, o teste de serviço confirmou o CDR durante uma falha no destino W2, reiniciou com o primeiro recibo durável e leu o fechamento do inode sucessor. O binário normal persistiu oito recibos da captura de re-INVITE, com cursor em 2.111 bytes, e recuperou quatro intervalos na consulta de teste. Passaram os controles de origem com UID incorreto, alias de diretório, colisão com outro journal, basename que impediria criar `.pending`, W1, duplicata e mesmo serial com conteúdo divergente. Passaram `go vet ./...`, a suíte Go com Race Detector e a restauração PostgreSQL 17.12 executada com as ferramentas nativas da mesma versão. O teste de migração conferiu Up/Down e os privilégios em instalação com papel prévio e com papel provisionado depois. Logs locais em `.worktrees/p7-rtcp-hep-20261219/opensips-window-w2-durable`.

Na Lightsail, uma unidade transitória systemd executou o spool com UID 105 e leitura do arquivo do UID 104 pelo grupo 107. O processo ficou em namespace privado, com família de endereços restrita a Unix e PostgreSQL descartável 17.12 por socket. A prova importou quatro linhas, parou a unidade, selou o inode, preparou o sucessor e reiniciou. O banco terminou com oito linhas, duas séries completas e novo cursor. A fila exclusiva foi liberada após `SUITE_STATUS=0`. Rotas, interfaces, firewall e listeners conferiram, e o console Alpha respondeu HTTP 200. O bundle `a451071e3f99c8500bd7382c3fe9bedd8aef6ed6ec9d2f7b65a08f6955d7b9e9` e `replay.log` estão em `~/luminor-lab/packages/p7-w2-durable-a451071e3f99`. O journal usado tem SHA-256 `3face55cea397e96cd9821947e39af2859e20207ea7eb85e58598ee1c48145bb`.

QG1 e QG9 cobrem o reaproveitamento do leitor e da fila. QG2, QG4, QG5, QG6 e QG8 cobrem reinício, concorrência, limites, autorização, conflito e CDR independente. QG3 usa a captura W2 SIP/NG/HEP verificada anteriormente. QG7 permanece pendente para uso contínuo. QG10 cobre a revisão independente e a homologação funcional do recorte descartável. O próximo passo é consultar as séries persistidas na admissão HEP, com veto durável para conflito ou perda tardia. Ainda faltam política de retenção, rotação do publicador em serviço e ativação persistente. O pacote integrado inclui a migração. A instalação standalone do spool depende da aplicação explícita da migração 19 antes de habilitar W2.

## Admissão HEP com recibos W2 persistidos

O processo `luminor-cdr-spool serve-rtcp --w2-journal` usa o socket Unix privado e autentica o mesmo UID do coletor. Esse modo aceita envelope versão 3 com apenas o pacote HEP nativo v3. A autorização vem do journal W2 no PostgreSQL. O socket recusa intervalos e bindings fornecidos pelo cliente. Os modos de laboratório anteriores continuam disponíveis no processo iniciado sem `--w2-journal`. Para operar com W2, o coletor precisa usar exclusivamente o socket desse modo.

A migração 20 indexa a busca por nó e digest NG e cria o registro imutável das variantes conflitantes. O nome da fila diferencia conteúdo de mesmo serial, preservando a leitura dos arquivos gravados pela versão anterior. O primeiro recibo permanece no registro canônico. O spool só confirma uma variante após o PostgreSQL gravar o conflito, inclusive quando dois escritores disputam o mesmo serial. Reentrega idêntica preserva uma linha e não cria veto.

A consulta recupera as séries completas de todas as tentativas candidatas e limita o conjunto a 32 recibos. Um 33º recibo ou uma série incompleta exige reentrega. O spool reconstrói os intervalos, exige o mesmo nó, digest, geração, revisão, criação e par orientado, e verifica a resposta SIP terminal 2xx e o fato final de mídia. Lookup, veto, inserção e verificação idempotente usam o mesmo snapshot `REPEATABLE READ`. O conflito veta tanto o digest original quanto o divergente. Perda SIP ou conflito confirmados depois da gravação impedem novo ACK para aquele relatório. O histórico escrito anteriormente é conservado. A política de retenção terá de manter as referências que permitem vetar os dois digests, e a política de leitura ainda precisa sinalizar o histórico afetado por evidência tardia.

No Docker offline, o replay pelo binário real devolveu `RETRY` antes do W2 ou do CDR correspondente. Com ambos presentes, gravou 20 relatórios, recusou os oito da revisão pendente e atribuiu zero linhas a 503. Os negativos exercitaram envelope com bindings externos, série concorrente incompleta, 32 recibos aceitos com atribuição única e recusa ao exceder 32, variantes concorrentes, arquivo de fila legado, os dois digests em conflito e marcador CDR tardio. Vet, Race Detector e restauração PostgreSQL 17.12 passaram. Logs em `.worktrees/p7-rtcp-hep-20261219/opensips-window-w2-admission`.

Na Lightsail, a fila exclusiva repetiu o replay da captura do journal, CDR, SIP e HEP existentes no pacote W2. O pacote `~/luminor-lab/packages/p7-rtcp-w2-admission-6379eca54cd5` tem bundle SHA-256 `6379eca54cd50f69e3dc9a2d273fe0ba244ed20ca705603901eba4561c3038c4`. A captura tem SHA-256 `18b479964b5ac2bd9bd6c74107e9f75368adb5018afc4a700d19159d6520f60e`, o journal W2 `3face55cea397e96cd9821947e39af2859e20207ea7eb85e58598ee1c48145bb` e o journal CDR `0c721a1cf82eb2758aa0f25195a3f08061b095ea1fae07bc4822e2b63e821c8f`. O PostgreSQL descartável operou apenas por socket Unix no namespace. O teste liberou a fila com `SUITE_STATUS=0`, console HTTP 200 e interfaces, rotas, firewall e listeners preservados.

QG1 e QG9 cobrem a separação entre o modo W2 e os modos anteriores e a reutilização do projetor. QG2 a QG6 e QG8 cobrem regressões SIP/HEP, buffers, leitura limitada, conflito concorrente, permissões e isolamento. QG10 cobre a revisão independente e a execução reproduzível na fila. QG7 fica para o coletor contínuo, seu custo e sua política de retenção. A ativação persistente ainda exige recepção e reentrega de HEP, retenção e apresentação do histórico afetado por perda tardia.

## Captura HEP RTCP com reentrega durável

O subcomando opt-in `luminor-cdr-spool capture-rtcp` recebe HEP nativo v3 em UDP loopback. Exige endereço de origem em loopback, Capture ID, nó, fila privada e socket Unix de admissão. A identidade de origem UDP depende do isolamento do domínio de captura. O ID e o endereço são filtros. O RTPengine fixado usa uma porta de origem efêmera. [RTPengine 12.5.1.31, abertura do socket](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/lib/socket.c#L797-L808)

O coletor valida os limites de HEP, o tipo de relatório, a revisão da mídia e o horário. A fila fica em diretório 0700, com arquivos 0600. A identidade do item deriva dos bytes do datagrama. Ela deduplica uma cópia pendente sem renovar sua idade. O prazo padrão é de 15 minutos desde a observação, configurável entre 1 segundo e 24 horas. O limite padrão é de 1.024 itens e 16 MiB de bytes lógicos. Uma gravação confirmada pelo spool sobrevive ao reinício. A expiração remove itens vencidos após a reabertura da fila, inclusive com a admissão indisponível. A prova começa na gravação durável e UDP ainda pode perder datagramas antes disso.

A entrega destina-se a `serve-rtcp --w2-journal` no mesmo UID, com confirmação do par Unix nas duas pontas. O envelope de captura versão 4 informa nó e Capture ID. O coletor só confirma um resultado terminal com o prefixo W2 e o domínio correspondentes. Um socket legado, um domínio divergente, uma resposta inválida ou o estado `RETRY` deixam o registro no disco. Um item que aguarda evidência permite que os relatórios seguintes sejam processados na mesma passagem. O protocolo privado versão 3 do spool mantém o formato anterior. Os logs expõem contagens sem carregar o HEP bruto.

A prova offline e na Lightsail executou duas chamadas com failover e re-INVITE iniciado nas duas pernas. O RTPengine enviou 28 HEPs ao binário coletor durante a indisponibilidade do socket. A fila sobreviveu à parada e os arquivos conferiram byte a byte com os payloads UDP do PCAP. Após a chegada dos recibos W2, do fato final de mídia e do CDR, o binário reiniciado drenou a fila, gravou 20 relatórios, descartou oito da revisão pendente e produziu zero linhas nas tentativas 503. Também passaram filtro de origem, truncamento, deduplicação, expiração com socket indisponível, avanço além de um item em `RETRY` e troca de socket legado, nó ou Capture ID divergente. Vet, Race Detector e restauração PostgreSQL 17.12 passaram offline. Logs locais em `.worktrees/p7-rtcp-hep-20261219/opensips-live-w2-hep-spool`.

Para reproduzir o envio real em namespace isolado, use `lab/verify-p7-media-concurrent.sh` com as opções SIP/NG/W2 da prova anterior e informe `LUMINOR_MEDIA_TEST_RTCP_CAPTURE_BINARY`, `LUMINOR_MEDIA_TEST_RTCP_CAPTURE_STATE` e `LUMINOR_MEDIA_TEST_RTCP_CAPTURE_SOCKET`. O teste de replay usa `LUMINOR_RTCP_WINDOW_JOURNAL_PROOF_DIR` com a captura W2 e `capture-queue/` contendo os arquivos da fila quando o coletor parou. Na Lightsail, o pacote `~/luminor-lab/packages/p7-rtcp-live-ff0683116f60` conserva as duas etapas. A fila exclusiva terminou com `SUITE_STATUS=0`, console HTTP 200 e interfaces, rotas, firewall e listeners conferidos.

| Evidência Lightsail | SHA-256 |
| --- | --- |
| Bundle de captura | `ff0683116f60b4772d38f2a986a67d57d8492ce7b2c1cbe748ee89e312a90756` |
| Bundle de replay | `432c095b513bf3fefda816e69956a035793fd04cbb38e6c7ae1116488bad8d56` |
| Fila retida durante a indisponibilidade | `309cad11e1925ee5a994171f10c0ea3af01f884b38df5c94ef5059f444e4c555` |
| Captura SIP/NG/HEP | `b6ef6f9726c6cbcb46db1067d05c8b52ee505ec608c54befe5604e282cd7cfe0` |
| Journal W2 | `136d6029c830df48268556f9d82c9a22ae6a79d4425aba74db4314f4e7f845d6` |

QG1 e QG9 cobrem o uso da fila existente e a confirmação compatível. QG2, QG3, QG4, QG5, QG6 e QG8 cobrem o comportamento em serviço, RTP/HEP, limites, cancelamento, reinício, origem e reentrega. QG10 cobre a revisão independente e a execução com artefatos identificados. QG7 permanece pendente para custo em carga representativa. Antes da ativação contínua ainda são necessários provisionamento do domínio da captura e identidade compartilhada no systemd, política de retenção W2 e sinalização das perdas tardias no histórico.

## Transporte Unix autenticado e unidades RTCP W2

A candidata RTPengine 12.5.1.31 acrescenta `--homer-unix` para exportar HEP RTCP como datagrama Unix não bloqueante. O modo exige Capture ID positivo, caminho absoluto e exportação exclusivamente RTCP. `--homer` e seu comportamento UDP/TCP continuam disponíveis no perfil anterior. No Unix, `sendto` resolve novamente o nome do socket em cada envio, permitindo entregar ao novo inode quando houver outro relatório. A fila do emissor é limitada a 200 entradas e usa backoff em caso de indisponibilidade. A durabilidade começa na gravação pelo coletor. O modo Unix suprime logs por datagrama que poderiam carregar contexto de chamada.

O coletor aceita `capture-rtcp --listen-unix` com UID e GID dedicados. O GID dá acesso ao diretório 0750 e ao socket 0660. A decisão de origem usa o UID entregue pelo kernel em `SCM_CREDENTIALS`, e datagramas com descritores anexados são recusados. O coletor e a admissão W2 usam o mesmo UID. A fila bruta fica em estado privado 0700, e o socket de admissão fica em outro diretório privado com modo 0600. As unidades restringem as famílias de endereços a Unix.

O pacote Debian inclui `luminor-sbc-rtcp-capture.service`, `luminor-sbc-rtcp-admission.service` e o grupo `luminor-rtcp-hep`. Ambas as unidades usam a configuração opt-in `/etc/luminor/sbc/rtcp-w2.env` com `LUMINOR_CDR_NODE`, `LUMINOR_RTCP_CAPTURE_ID`, `LUMINOR_RTCP_PUBLISHER_UID` e `LUMINOR_RTCP_PUBLISHER_GID`. O perfil integrado precisa definir um usuário estável para o RTPengine, permitir acesso ao grupo dedicado e habilitar o transporte em `/run/luminor-rtcp-ingress/hep.sock`. O usuário `luminor_cdr_writer` e o DSN da admissão vêm da instalação integrada do CDR. O banco precisa estar com as migrações W2 até a 20. O provisionamento é explícito. O `postinst` cria o grupo e as unidades permanecem desligadas até a configuração e habilitação do perfil.

O contêiner offline validou a inicialização do RTPengine com socket Unix ausente, a inicialização UDP antiga e a recusa de caminho relativo, caminho longo, opções de destino conflitantes ou exportação NG em Unix. SIPp e o oráculo SIP/NG/HEP verificaram dois sentidos de re-INVITE, o failover, 28 relatórios autenticados e a recusa de uma UID diferente. O replay das filas usou PostgreSQL 17.12. Passaram `go vet`, detector de corridas, restauração PostgreSQL e o fluxo SIPp com ASan/UBSan no RTPengine relay, inclusive `homer.c`, com detecção de vazamentos desabilitada. O pacote foi inspecionado como Debian amd64.

A Lightsail executou `lab/verify-p7-rtcp-unix-systemd.sh` na fila exclusiva com as unidades adaptadas aos nomes e contas descartáveis do ensaio. O RTPengine usou o UID 104, o coletor e a admissão o UID 105 e o grupo compartilhado foi 107. A validação das unidades passou em `systemd-analyze verify`. A admissão ficou indisponível durante as chamadas, enquanto o coletor persistiu 28 relatórios e recusou um datagrama de outra UID. Depois do reinício, o spool gravou 20 relatórios, descartou oito da revisão pendente e esvaziou a fila. As tentativas 503 geraram zero relatórios no banco. A execução final confirmou interfaces, rotas, firewall, listeners e Alpha HTTP 200. A primeira execução encerrou cedo porque conferiu o resumo antes de ele aparecer no journald. O executor final aguarda o resumo com prazo limitado.

| Evidência | SHA-256 |
| --- | --- |
| RTPengine Unix da prova | `8ef5c825e6bb874921dee784d5cbd56c7622b184fb8c8db669cb28140269567e` |
| Bundle em `~/luminor-lab/packages/p7-rtcp-unix-9ae70b7247e9` | `9ae70b7247e90a7627c22123c8e127cef02b26b8e6947b88ffa7461cbd12eabc` |
| Captura SIP/NG Lightsail | `42de858a0d44e53aee32b7f28dcb8bc29cce401473b8a6adab52166cd2d5ac3e` |
| Journal W2 Lightsail | `06d8db0475adc836623e23f26c2aa7faf7b5c9d3295d732093e15bc04b276910` |
| HEP recuperado da fila Lightsail | `cfbec6a0a927aed6d7c3d7ccf8e843ac294e1dd0eed4ba3fba6bceb234eaa69c` |
| Fila bruta Lightsail | `c26e6504806c2784e426c8d4b89c889f2527aa817e90d4dd1aebc52ebd1cb45d` |

QG1 a QG6 e QG8 a QG10 cobrem o transporte autenticado, a compatibilidade UDP, o perfil relay instrumentado, a inspeção Debian, a revisão independente e o reinício funcional. O custo de produção e a contagem agregada de descartes antes do fsync ficam no QG7. O próximo checkpoint é integrar a ativação e rotação do journal W2 ao perfil instalado e concluir retenção e sinalização de perda tardia. As unidades do host de laboratório foram removidas ao final do ensaio descartável.


### Rotação e arquivo do journal RTCP W2

O contrato de manutenção aceita `LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=<mount>/rtcp-window/events.log` e o checkpoint em `/var/lib/luminor-cdr-rtcp-window/.evi-journal-cursor`. A operação adquire os locks do deploy, do escritor e dos estados CDR, Routing Trace e W2, nessa ordem, e verifica a parada da sinalização e do spool. O lock W2 entra na sequência apenas quando o journal está provisionado.

Em uma instalação provisionada, use `journal-maintenance rotate rtcp-window` com o spool drenado e as unidades paradas. Retome o consumidor para chegar ao inode sucessor. Após parar as unidades novamente, use `journal-maintenance archive rtcp-window <id> --archive-root <mount>`. O arquivo `.r1` e o recibo ficam no subdiretório `rtcp-window` da montagem de arquivo. A ativação automática do perfil, a retenção de arquivo W2 e o ciclo real após reboot seguem pendentes.

O pacote de teste `luminor-sbc-config_0.1.0+rotationlab_all.deb` tem SHA-256 `922a64656147a3aa9f086fa686723204a58e9f9934eb6806d62e616fb57569e0`. Em Debian offline e na Lightsail, `unshare --mount --net --pid --fork --mount-proc bash lab/verify-journal-maintenance-isolated.sh <artefatos>` executou o CLI empacotado e um OpenSIPS real para a exclusão de escrita. A prova usou um stub para o estado das unidades e um cursor de fixture para o sucessor. A regressão CDR incluiu interrupção no estágio pendente e recuperação. W2 recusou ausência de provisionamento, lock ocupado, fila pendente e arquivamento antes do sucessor. Os bytes do predecessor produziram SHA-256 `1872eb8add86a1a048648caeaf3f0d17996bdb3a8e72d5cc8c60ed6464b4d7a4` nos dois ambientes, com recibo idêntico na repetição.

A primeira execução na Lightsail falhou porque o UID do OpenSIPS não conseguiu ler o manifesto de módulos sob o diretório pessoal do usuário SSH. A repetição usou manifesto descartável em `/var/tmp`, sob a fila exclusiva, com bundle em `~/luminor-lab/packages/p7-w2-rotation-9989c1fb2743` e SHA-256 do manifesto `9989c1fb2743a60e95cf1a8ad53e75967cfcf0e6224141828ef7c99dea39b969`. As capturas antes e depois coincidiram para interfaces, rotas, firewall e listeners, e o console permaneceu em HTTP 200. Logs locais em `.worktrees/p7-w2-rotation-20261220/`. A revisão independente confirmou o contrato opt-in e a ordem dos locks. A campanha de capacidade e a homologação P7 permanecem abertas.

### Pacotes e inicialização opt-in de RTCP W2

`installer/packages/build-rtpengine-deb.sh VERSION SOURCE_ARCHIVE OUT --rtcp-w2` conserva a cadeia P2 e acrescenta os recibos de época, a identificação por monólogo e a saída HEP Unix. O pacote sinaliza `X-Luminor-RTCP-W2: unix-monologues-v1`. Os módulos Debian OpenSIPS incluem `X-Luminor-RTCP-Windows: w2` e documentam a cadeia W2 no inventário de patches. O launcher de mídia usa `LUMINOR_RTCP_CAPTURE_ID` para habilitar somente a saída HEP no socket Unix local. O OpenSIPS renderiza W2 quando recebe `LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL` com a configuração de observações de mídia. A ativação requer o lock de escrita e a montagem provisionada. Journal parcial, proprietário incorreto ou mount ausente desativam a emissão W2 naquele start e permitem iniciar a sinalização.

A revisão independente identificou que o caminho SIP de codec-defer ainda não encaminha os recibos de corte e reabertura do RTPengine. O launcher OpenSIPS recusa o perfil conflitante, inclusive quando a diretiva está dividida em várias linhas. O RTPengine com W2 recusa PREPARE e ABORT antes de acessar a chamada. A regressão confirmou que época, portas e reserva permaneceram estáveis, e que uma oferta comum reutilizou a mesma geração. Com W2 desligado, a regressão preservou PREPARE, ABORT, replay com outro cookie e RTCP bidirecional. O suporte concomitante a codec-defer, inclusive replay do recibo original, continua pendente.

Os SHA-256 dos pacotes Debian são `7e15a284b8869842f8834ff28f2483ccb1756467dc37a1328477b3b9c3bc6f0d` para `luminor-sbc-opensips-modules_0.1.0+w2runtime_amd64.deb` e `c1593d0511c98f82fb9f129e9bf65d8e10d5e14b83293e1b806af200e179e252` para `luminor-sbc-rtpengine_0.1.0+w2p2_amd64.deb`. Offline, `lab/verify-p7-rtcp-w2-runtime.sh <opensips-modules.deb>` em namespaces privados e `lab/verify-p7-rtcp-w2-package.sh <rtpengine-extraído>` em namespace privado passaram. O segundo ensaio manteve 40 pacotes RTP com W2 e terminou sem sessões. A prova adicional `lab/verify-p7-rtcp-quality.sh --epoch-hep` confirmou 2+2+2 relatórios em três épocas, em CQ e LQ. As capturas têm SHA-256 `e7f410991bb4e94a3823791e65398ee0e55edc69b852a49492a8c7215575e990` e `44a0dc6cbea1ea8987e410caeecb8e1030d43c7070aaf85a12b603b0dda05b6d`. Quatro testes Python do launcher passaram.

UBSan com transcoding validou a matriz bilateral e os relatórios HEP nas três épocas. ASan/UBSan no perfil relay, com detecção de leaks desabilitada, validou as épocas CQ e LQ. O executável ASan com FFmpeg terminou com SIGSEGV 139 no carregador antes de `--version`. A cobertura ASan com transcoding permanece pendente. Os logs são `ubsan4-run.log`, `ubsan4-epoch.log`, `asan4-relay-epoch.log` e `san4-loader.log`.

A Lightsail repetiu os dois ensaios de pacote sob a fila exclusiva, com bundle em `~/luminor-lab/packages/p7-w2-packages-d373a264d6c7` e SHA-256 do manifesto `d373a264d6c7a86c4d1290109169785576ad5d3298ba31c80669ba3aab4515de`. Os snapshots de interfaces, rotas, firewall e listeners coincidiram. O console respondeu HTTP 200. Os logs offline e remotos estão nas áreas locais `.worktrees/p7-w2-runtime-activation/` e `.worktrees/p7-combined-rtcp-package/`. A prova usou pacotes extraídos e processos de laboratório. Provisionamento pelo instalador, validação integrada de serviços após reboot, retenção e homologação P7 continuam abertos.
Na prova ponta a ponta, `lab/verify-p7-rtcp-unix-systemd.sh` reutilizou a fixture validada e o binário RTPengine recém-extraído do pacote combinado. O manifesto `866bbb7279bc7eac761cba9099923ef6bb39a2bac61a0505705c25851e769369` está em `p7-w2-packages-d373a264d6c7/e2e-db` no laboratório. A captura registrou quatro aberturas, dois cortes e dois fechamentos W2 nos dois sentidos do re-INVITE. As unidades temporárias autenticaram 28 relatórios e recusaram um datagrama de outra UID. Após a retomada, gravaram 20 relatórios no PostgreSQL 17 e recusaram oito da época pendente, com fila vazia e `SUITE_STATUS=0`. A captura PCAP tem SHA-256 `0a4d64e432e299ee1756c2f8669cc9d4ceaed278264223a856ba1c8970732b62`. Duas tentativas preparatórias esbarraram no prefixo dos caminhos do manifesto e no diretório de trabalho exigido pelo teste PostgreSQL. A repetição corrigiu ambos em uma área descartável.

### Recibos NG de codec-defer no candidato RTCP W2

O RTPengine corta a janela anterior quando aceita PREPARE e publica a nova época sob o lock de escrita da chamada. COMMIT somente publica OPEN após aplicar a mudança de mídia. ABORT de uma proposta efetiva reabre a mídia anterior quando a época pendente continua válida. Se DELETE já tiver avançado a época, ABORT descarta a proposta e devolve o estado terminal sem OPEN. O mesmo vale para ABORT recebido antes do PREPARE. O recibo guarda época, horário e monólogos por valor, e replay com fingerprint igual reconstrói a resposta original. O instante de OPEN precisa ser estritamente posterior ao corte. Monólogos com branch exigem evidência própria e ficam fora deste caminho.

```bash
bash lab/build-p2-rtpengine-candidate.sh "$arquivo_fonte_debian" "$candidato" --rtcp-w2-deferred
sudo unshare -mn --propagation private -- bash lab/verify-p7-rtcp-w2-package.sh "$candidato/rtpengine" --deferred-receipts
```

Em Debian amd64 offline, os dois fluxos legados e os quatro fluxos W2 com PCMA e PCMU passaram. Durante PREPARE e antes de COMMIT, cada ponta recebeu 20 pacotes em cada janela esperada. Após o COMMIT de `sendonly`, a ponta correspondente recebeu 40 e a outra zero. O retorno a `sendrecv` entregou 10 a cada ponta. A prova verificou RTP/RTCP, portas e reserva, recibos com cookie novo, recusas sem mudar a época e zero sessões finais. Em um ensaio separado, DELETE agendado avançou a época para 44. ABORT e seu replay mantiveram a época 44 e DELETE imediato encerrou a chamada.

Binário `42e3b08476c614ee4f721a97226576a5e8bc1c4e86a299802b8ff57313ea0be0` e log local `.worktrees/p7-w2-deferred/ng-candidate.log` SHA-256 `1f0d572b0b04305e2adf1afe016f191d289c5749e7208e0204557d9b69c56d35`. A revisão C levou ao descarte de preparação com época divergente, à restrição de branch e à comparação estrita dos instantes. O pacote Debian e o launcher vigente conservam o comportamento publicado. Restam encaminhar W2 no OpenSIPS, validar SIP, HEP e PostgreSQL em todos os desfechos, repetir sanitizers no candidato integrado e homologar a combinação.

A mesma matriz passou com UBSan fatal, transcoding habilitado e binário `f42b85c16fb0840d6a2931179858b95366fe7a53494e8023e93a54643bcd0749`. O log `.worktrees/p7-w2-deferred/ng-ubsan.log` tem SHA-256 `d64f29728771c07da94c2927d98c5989c78209746c98761c847754c0c308f56a`. A evidência cobre o produtor NG de laboratório.

Na integração seguinte, uma entrada versionada no módulo RTPengine do OpenSIPS deve manter as assinaturas atuais e copiar o recibo antes de liberar o buffer bencode. O chamador deve publicar após liberar o lock da tabela NG, sob o lock do contexto da chamada. O journal registra somente a transição NG confirmada e deduplica por tentativa, geração e fase, inclusive durante PRACK ou quando um 2xx estiver retido. ABORT confirmado sem OPEN após um CUT observado ou com PREPARE ambíguo deixa a série W2 incompleta, preservando o retorno SIP. A prova deve correlacionar mídia e journal com aceite, rejeição, CANCEL, BYE, perda da primeira resposta NG e 183 confiável com PRACK.

### Journal W2 com codec-defer no candidato OpenSIPS

A ABI NG `v4` do módulo OpenSIPS recebe armazenamento opcional de recibo e conserva as entradas `v1` a `v3`. O módulo verifica a identidade NG e copia o recibo enquanto o nó e o buffer ainda são válidos. O RTP Relay publica após liberar o lock da tabela NG, sob o lock do contexto da chamada. Ele preserva o resultado SIP e invalida a continuidade do journal se PREPARE avançar uma janela sem abertura comprovada, se uma resposta permanecer ambígua ou se faltar o OPEN após um CUT confirmado. A atribuição diferida deste candidato requer dois monólogos sem ramo NG.

Use as fontes fixadas e os candidatos em Debian descartável. Compile o RTPengine com `--rtcp-w2-deferred`. Para o OpenSIPS, o builder permite `LUMINOR_OPENSIPS_W2_DEFERRED_CANDIDATE=1` exclusivamente em laboratório. Use o core produzido pelo builder pareado e execute:

```bash
LUMINOR_OPENSIPS_W2_DEFERRED_CANDIDATE=1 LUMINOR_OPENSIPS_ORDERED_MEDIA_SHUTDOWN_CANDIDATE=1 \
    LUMINOR_OPENSIPS_SOURCE_TARBALL="$fonte_opensips" \
    bash lab/build-p2-opensips-candidate.sh "$candidato_opensips"
sudo unshare -mn --propagation private -- env PATH="$candidato_opensips:$PATH" \
    LUMINOR_LAB_W2_DEFERRED_JOURNAL=1 LUMINOR_LAB_W2_DEFERRED_CODEC=PCMA \
    bash lab/run-p2-deferred-reinvite.sh "$candidato_opensips/modules" "$rtpengine" "$prova_pcma" deferred
```

Repita com `PCMU` e outro diretório de saída. Cada codec completou três chamadas, com renegociação iniciada pelas duas pernas, finais 488 e 487, CANCEL real, hold e resume. O PCAP e o CDR confirmaram por codec três identidades comerciais e 24 recibos iguais ao journal, inclusive nove CUT, 12 OPEN, três reaberturas após ABORT e três CLOSE. Os endpoints confirmaram RTP em cada etapa, RTCP bilateral e zero sessões no fim. O mesmo conjunto core e módulos passou o controle com W2 desligado. Cópias do journal com dois IDs comerciais permutados foram rejeitadas para ambos os codecs. O builder recusou recuperação experimental com W2 diferido, e a tentativa de empacotamento do candidato saiu com status 2 antes de criar o destino.

SHA-256 dos módulos `rtpengine.so` e `rtp_relay.so`, respectivamente, `0fed65e0f4acfa4c4a1da887361dfb2ac8eac0098b61ba34aeea67ea76e48f48` e `2470972fdda7dca6c181754db448238ac66d10899a4371febb690ddb1ed49d99`. Os PCAPs de PCMA e PCMU têm SHA-256 `c505a5857de747ff1f8d965a014024bcd3e1e64a89889c5953e65ff0136a79d8` e `f393dff24ad70e2dab8924a0cb89412235e952ec6058e6585b8a249694c3beae`. Evidências locais em `.worktrees/p7-w2-deferred/`, nas pastas `opensips-deferred-w2-final-pcma`, `opensips-deferred-w2-final-pcmu` e `opensips-deferred-legacy-final`. O log `sip-candidate-negative.log` tem SHA-256 `7ab748b99c83b2751c68f5ed2de6c781268570e8b78e0aed4a4045fdc71859b7`.

A revisão independente aprovou o candidato isolado. A guarda do launcher e a recusa de empacotamento permanecem em vigor. A prova de ativação ainda requer coleta HEP autenticada ao vivo, casos de perda e replay NG, respostas SIP confiáveis e falhas de transporte, sanitizers para a integração e homologação operacional.

### Admissão HEP do codec-defer no PostgreSQL

`LUMINOR_LAB_W2_DEFERRED_HEP=1` faz o mesmo cenário SIP emitir SR e RR completos e exportar os datagramas HEP do PCAP em `windows.hex`. A cadência da sonda respeita o intervalo de amostragem por SSRC do RTPengine. O primeiro ensaio PCMA teve retransmissão normal do INVITE durante a espera artificial antes do CANCEL. A repetição moveu a espera para fases já assentadas e completou os três cenários nos dois codecs.

Em cluster descartável PostgreSQL 17.12, com `cluster_name=luminor-cdr-proof`, `fsync=on` e listener apenas por socket Unix, crie `luminor_cdr_writer NOLOGIN` antes das migrações. A variável `LUMINOR_LAB_RTCP_ADMISSION_BINARY` aponta para o binário Linux compilado de `./apps/cdr-spool`. Execute a prova em ambiente offline, uma vez por codec:

```bash
LUMINOR_LAB_CDR_PG_SOCKET="$diretorio_socket" \
    LUMINOR_LAB_RTCP_ADMISSION_BINARY="$spool" \
    LUMINOR_RTCP_DEFERRED_SIP_PROOF_DIR="$captura" \
    go test -count=1 -v -run '^TestPostgresRTCPDeferredSIPJournal$' ./internal/cdrspool
```

O teste importou os journals W2, CDR e fatos terminais de mídia pelos parsers e projeções existentes. A CLI real de admissão recebeu os datagramas capturados por socket Unix. Antes da importação, o primeiro datagrama de janela confirmada retornou RETRY. Depois, cada codec gravou 48 observações em épocas confirmadas e recusou 40 em época pendente. O teste comparou todas as chaves PostgreSQL esperadas, por CDR comercial, tentativa, perna, instante, SSRC e tipo de pacote, com cobertura das duas pernas por época. O replay dos 88 datagramas de cada codec manteve as 48 linhas do respectivo schema.

O binário do spool tem SHA-256 `55162c12c6422e03b16d80955ec23cf0831173c9b5c0fe1bb6327f8d3852c50d`. Em `.worktrees/p7-w2-deferred/`, os PCAPs de `opensips-deferred-w2-hep-r2` e `opensips-deferred-w2-hep-pcmu-r2` têm SHA-256 `d51e229dd66fa024cb4555f2e2dff95672c8a940897f1c85c54ed288d465b84b` e `3eb3eb1ab64a60b532c6501082a73fd321b911a5e34c0f7622a60d500a62bc99`. O log `deferred-sip-hep-postgres.log` tem SHA-256 `581d561d3b647d1863a0929cba1c92c10d98dec450cb28996fa782639f527e6d`.

Este ensaio cobre replay de PCAP na admissão W2. A coleta autenticada ao vivo é tratada a seguir.

### Coleta Unix autenticada ao vivo no codec-defer

O orquestrador parte das unidades systemd de captura e admissão. No Debian 13 descartável, limita a rede geral ao loopback, instala nomes e diretórios temporários exclusivos e mantém captura, admissão e PostgreSQL em namespaces de rede privados. O processo RTPengine usa UID 101, captura e admissão usam UID 102 e o socket HEP é acessível pelo GID 104. O PostgreSQL 17.12 de prova recebe conexões somente por socket Unix. O script preserva a fila até comprovar a parada das unidades e do cluster.

Em um contêiner Debian descartável com systemd como PID 1, com a fonte OpenSIPS publicada, os binários de bancada pareados e o verificador Go compilado para Linux, execute uma vez por codec:

```bash
bash lab/verify-p7-w2-deferred-unix-systemd.sh "$opensips" "$rtpengine" \
    "$spool" "$cdrspool_test" "$prova_pcma" PCMA
```

Para PCMU, use outra pasta de prova. Durante os três fluxos SIP de cada codec a admissão esteve inativa e seu socket ausente. O coletor recebeu 88 datagramas com a credencial esperada e recusou um controle de outro UID. Registrou 27 erros de transporte com 88 pendentes. As duas invocações, separadas por parada e reinício, preservaram os hashes dos 88 arquivos. Após importar 24 recibos W2 e os CDRs do próprio ensaio, o systemd iniciou a admissão e retomou o coletor. A fila chegou a zero com 48 observações gravadas em janelas confirmadas e 40 recusadas em épocas pendentes. O oráculo decodificou os envelopes arquivados e conferiu todas as chaves gravadas e as duas pernas em cada época.

A preparação inicial identificou a necessidade do diretório privado da admissão antes da captura. A repetição manteve o socket ausente enquanto simulava a indisponibilidade. A inicialização também passou a deixar a primeira migração criar o schema e respeitou a diretiva de migração sem transação. O replay UDP anterior foi repetido nos dois codecs após o compartilhamento do oráculo.

Evidências em `.worktrees/p7-w2-deferred/deferred-unix-pcma-final/` e `.worktrees/p7-w2-deferred/deferred-unix-pcmu-final/`. O PCAP contém SIP e mídia da prova. Os bytes recebidos pelo socket AF_UNIX estão nos envelopes de `call/capture-queue/`.

| Codec | SHA-256 do PCAP SIP e mídia | SHA-256 do inventário de fila antes e depois do reinício |
| --- | --- | --- |
| PCMA | `251026f587674cf7901487e598787508ec5127edb12b7e1b13dfe9f16ae4ec37` | `66006beca62ecd37d40118ee129cc850af9b26b4b56173c090ad05315503bf7c` |
| PCMU | `ea571e4575d271afd426351b9cdaadb0c9a0d2114c0da6c29991b4db4e80af0c` | `d94b91a0194128fc34e6d8f276713a01283e255bdefefcc40c3b063d56315f22` |

A revisão independente aprovou a prova local. Perda de resposta NG, 183 confiável, PRACK e falhas de transporte do perfil combinado seguem para os próximos ensaios. O candidato permanece protegido pelas guardas de empacotamento e ativação.

### Recuperação de recibos NG do codec-defer

No contêiner Debian offline com os binários pareados de bancada e em um namespace de rede que contém somente loopback, execute uma vez por codec, com diretórios de prova distintos. O modo requer o cenário de CANCEL e executa sem coleta HEP.

```bash
LUMINOR_LAB_W2_DEFERRED_JOURNAL=1 \
LUMINOR_LAB_W2_DEFERRED_NG_LOSS=1 \
LUMINOR_LAB_W2_DEFERRED_CODEC=PCMA \
  bash lab/run-p2-deferred-reinvite.sh "$modules" "$rtpengine" "$evidence" deferred
```

O proxy deixa o RTPengine processar e responder às duas transmissões com o primeiro cookie do OpenSIPS. Suprime as duas respostas e entrega a primeira resposta ao cookie novo. O verificador compara os bytes nos dois lados do proxy, exige igualdade de requisição e recibo e correlaciona as fases com o journal W2, as duas pernas SIP e o CDR. A primeira execução revelou que o ANSWER inicial também usa `codec-final`. O proxy passou a reconhecer COMMIT somente após o PREPARE daquela encarnação da chamada, conforme a revisão independente.

PCMA e PCMU completaram três chamadas cada, com rejeição 488, final 487, CANCEL real, hold e resume. Em cada codec, o PCAP confirmou 36 respostas suprimidas e 18 recibos recuperados, sem descartes da captura. O journal confirmou 24 registros, com nove CUT, 12 OPEN, incluindo três após ABORT, e três CLOSE. Cada chamada conservou RTP conforme a direção negociada, RTCP nos dois sentidos e terminou sem sessão residual. O controle PCMA sem proxy passou no verificador padrão. Os controles cruzados recusaram o PCAP sem proxy em modo de perda e o PCAP com perda em modo padrão.

Evidências em `.worktrees/p7-w2-deferred/deferred-ng-loss-pcma-r3/` e `.worktrees/p7-w2-deferred/deferred-ng-loss-pcmu-r3/`.

| Codec | SHA-256 do PCAP | SHA-256 de windows.w2 | SHA-256 de ng-readmission.jsonl |
| --- | --- | --- | --- |
| PCMA | `0ffa2b97c4ef4c18735e4bb5db4fa871ee3def825060321451773f7b2f42e596` | `d1487d33a52361e555677945646b6c98b336e9719b5257ba0e429e7385f6ed47` | `2cd249b5ef50315cb430e0c1c4005e3efba376ad2a212b3d3ca2ba9babe98271` |
| PCMU | `86d3c69f8072afe244dcdbd475cb41c05a885ef4b9c692f401203cc64db92fe5` | `72756b61f241cfc5b0596dc89fabc7ed529bc7473d747082d646b7c5c374616e` | `2d34d49ad1ce008fa2543fec41314a304922c8f59f74ad714119dc01c0e8f94c` |

QG1 e QG9 cobrem o reaproveitamento da bancada. QG2 a QG6 e QG8 cobrem os controles, a continuidade SIP/RTP, os limites das repetições, a correlação e o isolamento. QG10 cobre a revisão independente e as evidências. QG7 e os sanitizers de integração permanecem pendentes. O próximo ensaio cobre 183 confiável, PRACK e 2xx retido. Falhas de transporte e homologação operacional continuam em aberto.

### Recibos W2 com 183 confiável e PRACK

No mesmo contêiner offline e com os binários pareados, execute com cada codec e com `LUMINOR_REINVITE_RELIABLE_EARLY_FINAL` em 0 e 1, sempre em um namespace e diretório de prova distintos.

```bash
LUMINOR_LAB_W2_DEFERRED_JOURNAL=1 \
LUMINOR_LAB_W2_DEFERRED_CODEC=PCMA \
LUMINOR_REINVITE_RELIABLE_MEDIA=1 \
LUMINOR_REINVITE_RELIABLE_MEDIA_ENABLE=1 \
LUMINOR_REINVITE_RELIABLE_EARLY_FINAL=1 \
  bash lab/run-p2-deferred-reinvite.sh "$modules" "$rtpengine" "$evidence" deferred
```

O verificador SIP conferiu o SDP ancorado do 183, o RAck por perna e o 2xx do re-INVITE sem corpo. Com final antecipado, o OpenSIPS confirmou o 2xx na perna de destino e só o encaminhou à origem após encaminhar o PRACK. O verificador do journal exigiu um PREPARE, um COMMIT colocado entre os dois 183 do re-INVITE identificado por Call-ID e CSeq e o CLOSE do DELETE. A revisão independente identificou a necessidade de cruzar CSeq nas duas pernas. O oráculo final foi repetido sobre as quatro capturas e sobre os controles de ciclo direto e perda NG.

Cada execução fez duas chamadas, uma em cada sentido. Cada captura resultou em dois CUT, quatro OPEN, dois CLOSE e dois CDRs correlacionados. As oito chamadas tiveram mídia conforme o SDP, RTCP bidirecional e zero sessões residuais. Os modos direto e confiável recusaram as respectivas capturas trocadas. A revisão confirmou a rejeição de um CSeq incorreto no 183 recebido antes do COMMIT e no 183 encaminhado depois.

Evidências em `.worktrees/p7-w2-deferred/reliable-w2-<ordem>-<codec>-r2/`.

| Codec | Ordem | SHA-256 do PCAP | SHA-256 de windows.w2 |
| --- | --- | --- | --- |
| PCMA | ordered | `9e8555f78b6e48cf7b976ba67f0ec09ffe3f6cd688ad90eb38e21378019582bf` | `391e49c9597c87be937ee321cb2581c1dedb45b54b5b050f8e9d41f93e9c9e1b` |
| PCMA | early | `3ae4dcf66d52ed6373284b3ceab05334ac3a1e52f532b0075f7b5f12e7fc3328` | `327a4c3178d27ab1ec0d09905feae4200197cee7d788c560bdf3db08fe53e82f` |
| PCMU | ordered | `fc275f0bebf9b6374a4eaca7bb70bc22a2e1e5453ab73540b8015529a20378bb` | `f35b7dc7bb14e1f69d86df91ca58d1a6cc19f2515ee35d493ca15248aae688a4` |
| PCMU | early | `04f6f3d214eda6dae95d851433543270f1004bfd64bb6388a979c45420f83799` | `5caf183507b2462da09732252aa8995c5c9ea2a0b131342fe33307f87bba562e` |

QG1 a QG6 e QG8 a QG10 cobrem a compatibilidade dos modos, as verificações SIP/SDP e NG, o isolamento e a revisão independente do ensaio. QG7 e os sanitizers de integração seguem pendentes. O próximo recorte integra as provas de falha de transporte com as janelas do perfil combinado.

#### RTPengine com UBSan no ensaio de PRACK

A matriz foi repetida com o binário RTPengine anterior de SHA-256 `f42b85c16fb0840d6a2931179858b95366fe7a53494e8023e93a54643bcd0749`, vinculado a `libubsan.so.1` e executado com `halt_on_error=1`. As oito chamadas passaram sem diagnóstico UBSan, com os mesmos totais por execução. Os artefatos estão em `.worktrees/p7-w2-deferred/reliable-w2-ubsan-<ordem>-<codec>-r1/`. A prova cobre a engine de mídia.

| Codec | Ordem | SHA-256 do PCAP |
| --- | --- | --- |
| PCMA | ordered | `877cfa35c45e3d98d3ce85e6b5b210f4f33bb8f6d5388439be750d16e51d9c2a` |
| PCMA | early | `27cd3922509e92d508640c9c5d5324fdb823825a96b551080ab1894ab583e309` |
| PCMU | ordered | `79d6aace5d278e4f93e73c26eb48b1dafec709bba7bc6f4542e4aa2a8d992053` |
| PCMU | early | `9fd857e203aa9d29c7c265b82afd95a19fc6b06ed226f41d94bb940e3a7f95a4` |

No próximo recorte, os testes P2 de falha local com CANCEL e BYE servem de referência para confirmar o teardown e zerar as referências TM. O candidato W2 e a bancada P2 de recuperação têm contratos distintos. A prova de transporte deve capturar SIP, NG, journal e CDR da mesma chamada e verificar as referências TM com instrumentação de laboratório. A evidência anterior de falha local cobre o caminho anterior à tentativa de envio. A sobreposição de CANCEL e BYE com falha após a tentativa permanece pendente.

### Falha UDP real durante o encerramento da reoferta

Em Debian offline, o próprio OpenSIPS registrou `Permission denied(13)` em `sendto` para a perna SIP de destino em PCMA. O erro veio da política de encaminhamento do namespace de bancada. As interfaces e rotas do host e a Lightsail ficaram fora do ensaio. Os binários eram os mesmos candidatos de bancada da prova de PRACK.

Na rodada de dois sentidos, a retransmissão SIP chegou ao destino após o retorno do transporte. Os dois diálogos receberam resposta ao BYE nas duas pernas, e o auditor comparou oito registros W2 com os recibos NG e os dois CDRs comerciais. Foram quatro OPEN, dois CUT e dois CLOSE. O CANCEL recebeu 200 no primeiro sentido e 403 no outro. Esse resultado é evidência do fechamento de mídia nas duas ocorrências, com divergência SIP no sentido inverso.

Na rodada com janela de observação de 10 segundos, o PCAP confirmou 200 no CANCEL e nos dois BYEs. O re-INVITE recebeu 487 na origem e o journal comercial registrou o fim da chamada atendida. O RTPengine permaneceu com uma sessão, e a captura e o log NG ficaram sem DELETE. Os registros W2 terminaram no OPEN confirmado por ABORT, sem CLOSE. A expiração de mídia foi configurada para 120 segundos na bancada. Não houve descartes do capturador em nenhuma das duas rodadas.

Um controle adicional verificou a limpeza B2BL a cada segundo. No primeiro sentido, o RTPengine recebeu DELETE 30,91 segundos após o 200 do BYE remoto, intervalo compatível com a expiração da tupla marcada. O journal então registrou CLOSE, e a sessão saiu da lista NG. No segundo sentido, a rodada terminou ao receber 403 no CANCEL. A revisão estática confirmou que o destrutor da tupla inicia a limpeza e identificou um caminho que sinaliza o encerramento do peer sem confirmar o resultado de envio do BYE e seu CSeq. A relação com este resultado de bancada segue em investigação.

| Captura local em `.worktrees/p7-w2-deferred/` | SHA-256 do PCAP | Registros W2 |
| --- | --- | --- |
| `transport-udp-eacces-pcma-r2/call.pcap` | `a69835a11d4d5b5501f0d86f2da6b0933b80f6296b1f26779aaa32985736344d` | 4 OPEN, 2 CUT, 2 CLOSE |
| `transport-udp-eacces-pcma-r4/call.pcap` | `352f83ccd4e451356d69d8d5f290e6bb30a3808dc55ec77ddbed1ab7f8bd87a0` | 2 OPEN, 1 CUT, 0 CLOSE |
| `transport-udp-eacces-pcma-cleanup-r1/call.pcap` | `e7313fbcca11e5909d445497098b6b78b3f2a5df2135c7f31671c0ff23160471` | 1 CLOSE após 30,91 s. Segundo diálogo interrompido |

QG3 e QG4 permanecem em falha para esse cenário. As identidades do TM e a liberação das referências ainda carecem de evidência. A próxima revisão deve garantir que a transição terminal da sinalização continue responsável pela limpeza da mídia até a confirmação do DELETE, com idempotência e preservação dos CDRs.

### Encerramento pelo final correlacionado do BYE

Os logs passivos confirmaram que o caminho genérico recebia o 200 do BYE remoto e removia somente a entidade respondente. A origem permanecia em `CANCELING`. O patch registra a elegibilidade antes de marcar a tupla para remoção e só conclui um diálogo bilateral direto após o final do BYE de CSeq correspondente na perna remota. O código verifica todos os slots das entidades no envio e na resposta. O caminho especializado do re-INVITE e a limpeza periódica continuam disponíveis para seus respectivos estados.

Na rodada corrigida, PCMA e PCMU repetiram o sentido originador já diagnosticado. Houve erro real do envio UDP, 200 do CANCEL, 487 do re-INVITE, 200 do BYE em cada perna, um DELETE NG e nenhum remanescente dentro da janela de dois segundos. Em cada chamada, o journal teve a sequência OPEN, CUT, OPEN e CLOSE, e o CDR comercial terminal compartilhou a mesma identidade W2. No inverso, o CANCEL recebeu 403 nos dois codecs e interrompeu a prova. A homologação bilateral e a inspeção de referências TM permanecem pendentes.

| Captura local em `.worktrees/p7-w2-deferred/` | SHA-256 do PCAP |
| --- | --- |
| `transport-w2-terminal-v8-pcma/call.pcap` | `c3a706be21cf7348e56a90dbad066179fc8066e0123cf0e7f8238ce99df211ca` |
| `transport-w2-terminal-v8-pcmu/call.pcap` | `61e5b3d846d391ad84f6a9fdbbc6394a73eeb8d2d7ab21b0386b78ea0184d70b` |
| `transport-w2-terminal-reverse-v8-pcma/call.pcap` | `0f6a1c162b0a44c273dc2f72ea3e65f611d7bfe13822a1e3806d79dad8d1292a` |
| `transport-w2-terminal-reverse-v9-pcmu/call.pcap` | `2a0c56c90776e558b4ee92ff9cf35e8ba0b957327cef5e9756bfcd1dc5676be0` |

As capturas e os journals originais fundamentam a evidência do transporte. A adaptação temporária do verificador de ciclo W2 para esse recorte foi recusada pela revisão automática porque alterava as contagens esperadas. O oráculo integrado permanece pendente.

O UBSan fatal de `b2b_logic` interrompeu o INVITE inicial em `fetch_ctx_value` no checkpoint anterior e na primeira build com o ajuste de BYE. O valor vazio acionava `memcpy` com destino nulo e comprimento zero. A correção preserva o resultado vazio e executa a cópia somente quando há bytes. A revisão independente aprovou os dois ajustes. PCMA e PCMU repetiram o fluxo com UBSan fatal, com CLOSE e zero sessões em ambos e sem diagnóstico do sanitizer.

| Captura com UBSan em `.worktrees/p7-w2-deferred/` | SHA-256 do PCAP |
| --- | --- |
| `transport-w2-terminal-ubsan-v9-pcma/call.pcap` | `601879b19d9251d1bfabdba60d67d0d75b3b889fb76f9bf4d59e74c48ee1d0e3` |
| `transport-w2-terminal-ubsan-v9-pcmu/call.pcap` | `1de09d85d1aebd9dcb7dae6e82cdaa374b3f20570a0dbd6c5771be8e28bd6fab` |

As builds offline W2 e recovery aplicaram os dois ajustes sobre a fonte OpenSIPS 3.6.10 fixada. A suíte de BYE completou 20 chamadas por variante com os dois codecs, respostas finais concorrentes e silêncio do peer. As quatro rodadas W2 de renegociação direta e PRACK com 2xx retido completaram outras 10 chamadas. O oráculo existente conferiu os recibos NG, o journal e os CDRs dessas quatro rodadas. Nenhum capturador registrou descartes.

| Regressão em `.worktrees/p7-w2-deferred/` | SHA-256 do PCAP |
| --- | --- |
| `terminal-v9-w2-codec-bye/call.pcap` | `98564440ae10502e2d7410f5c2a21d879e1dde2fe7459c6d5cb10696a5097da2` |
| `terminal-v9-recovery-codec-bye/call.pcap` | `d9e87231759a631941ddcb1967fe572a30b356157954c175d11a4e8620f5c353` |
| `terminal-v9-direct-pcma/call.pcap` | `d3002b1d866cf25e09826c8abfc21a95a1feee3be99512bf672800a15e645a81` |
| `terminal-v9-direct-pcmu/call.pcap` | `b5f0de76ee3288abeab9c651e71c3413c3c687a9aad76de69e457e53d29f4825` |
| `terminal-v9-prack-pcma/call.pcap` | `35d908e48440bca1ef58dfddc87cbf04717e6ad16e75fa69e560fd2271068e60` |
| `terminal-v9-prack-pcmu/call.pcap` | `35a16da2c5057eac25a9bcfe652ef8da86a93062036069c076150afba6c7f827` |

### CANCEL da reoferta na perna cliente

Os PCAPs do sentido inverso em PCMA e PCMU mostraram o mesmo Call-ID, tags From e To, número de CSeq, Via branch, origem de transporte e Request-URI no re-INVITE e no CANCEL correspondente. O OpenSIPS respondeu 100 ao re-INVITE e 403 ao CANCEL.

A repetição PCMA manteve o candidato `8692a16` e habilitou os logs de debug existentes. O módulo atingiu `b2bl_search_iteratively` com transação TM encontrada e registrou `No dialog found for cancel`. A revisão independente confirmou no fonte fixado que esse ramo consulta somente `server_htable`. A perna cliente é reconhecida pelo Call-ID B2B no despacho normal de re-INVITE. A rota de ingresso aplicou sua política habitual ao receber o CANCEL devolvido pelo módulo. O ambiente permaneceu offline, com a topologia isolada.

O PCAP `.worktrees/p7-w2-deferred/transport-w2-terminal-debug-reverse-v9-pcma/call.pcap` tem SHA-256 `1ef1c28f7a0de79f8e69bf73721b0a0d59b360facae0e167a2f0334c50012e86`. Foram capturados 69 pacotes, sem descarte pelo capturador. O `opensips.log` da mesma execução contém a busca e a falha de associação.

O próximo candidato deve usar a identidade da transação original, do diálogo e do transporte para reconhecer o CANCEL estabelecido na perna cliente. O fluxo de CANCEL inicial altera o estado da entidade e da tupla e pode encerrar um diálogo estabelecido. A variante recovery já distingue o CANCEL de reoferta. A adaptação precisa preservar essa distinção, reapresentar a resposta às retransmissões sem acionar novamente a lógica da chamada e respeitar o ownership separado das referências do INVITE, do CANCEL e da entidade. A regressão deve cobrir CANCEL isolado com mídia preservada, CANCEL seguido de BYE com DELETE e CLOSE, os dois sentidos e casos sem associação válida. A política de ingresso permanece aplicável às mensagens sem correspondência.

#### Regressão isolada do CANCEL pela perna cliente

Para selecionar a perna cliente em um namespace offline de bancada, use os mesmos binários pareados e um diretório novo por execução.

```bash
LUMINOR_REINVITE_CANCEL_SIDE=callee \
LUMINOR_LAB_W2_DEFERRED_JOURNAL=1 \
LUMINOR_LAB_W2_DEFERRED_CODEC=PCMA \
  bash lab/run-p2-deferred-reinvite.sh "$modules" "$rtpengine" "$evidence" deferred
```

O seletor altera somente a origem do terceiro diálogo da matriz. Esse diálogo exige CANCEL encaminhado, 200, 487 e ACK, preserva RTP e RTCP e executa hold e resume antes do BYE normal. O oráculo de fio aplica as mesmas expectativas aos endereços da direção escolhida. A execução usa transporte funcional do início ao fim.

Os binários W2 v9 devolveram 403 no CANCEL dessa direção em PCMA e PCMU. Na variante recovery v9, com W2 desabilitado, passaram os três diálogos PCMA, incluindo a preservação de mídia, as mudanças de direção e zero sessões após BYE. Os controles padrão W2 v9 passaram em PCMA e PCMU. Todas as capturas registraram zero descartes.

| PCAP em `.worktrees/p7-w2-deferred/` | SHA-256 |
| --- | --- |
| `cancel-side-control-w2-pcma/call.pcap` | `bd8e7ae072d7907defa2b68a9bb60d9f1b38cbf339c7b5c083cdcecbeee72330` |
| `cancel-side-control-w2-pcmu/call.pcap` | `7edbe8e18204b0faead51e7c48a9eb85df2b241834a017d87702f475bd74b021` |
| `cancel-side-control-recovery-pcma/call.pcap` | `20aac127043535bc95d665c3963a13f892cf383f0dbd30d4fea8513415d5b956` |
| `cancel-side-baseline-w2-pcma/call.pcap` | `7ee8a0c2e1355dd7f4d85130101354c01acdcd00b1660263640c9f42aa98d7b1` |
| `cancel-side-baseline-w2-pcmu/call.pcap` | `78ef25cc63a45f71ec2bf97a40a45d66d1bd55ca02780819cddd2519dd410562` |

### CANCEL bilateral com módulos Recovery e W2

O código Recovery já distingue o CANCEL de renegociação do CANCEL de estabelecimento e corrige o despacho pela perna cliente. A compatibilidade de fonte do patch W2 preserva os pontos onde o recibo é copiado sob o lock NG e publicado no contexto da chamada. O build padrão gerou os mesmos bytes de fonte de mídia já testados. O build combinado pode ser gerado em Debian offline com o tarball OpenSIPS 3.6.10 fixado.

```bash
LUMINOR_OPENSIPS_SOURCE_TARBALL="$source" \
LUMINOR_OPENSIPS_RECOVERY_CANDIDATE=1 \
LUMINOR_OPENSIPS_W2_DEFERRED_CANDIDATE=1 \
LUMINOR_OPENSIPS_ORDERED_MEDIA_SHUTDOWN_CANDIDATE=1 \
  bash lab/build-p2-opensips-candidate.sh "$build"
```

Use o binário e os módulos dessa mesma build em um namespace de loopback com o executor da seção anterior. Varie `LUMINOR_REINVITE_CANCEL_SIDE` entre `caller` e `callee` e `LUMINOR_LAB_W2_DEFERRED_CODEC` entre PCMA e PCMU. A recuperação ativa deve permanecer desligada. O módulo recusa `codec_recovery_reoffers=1` junto de `media_rtcp_windows=2` durante a inicialização, pois o caminho de recuperação ainda precisa emitir recibos W2. O empacotador continua recusando builds W2 destinadas ao laboratório.

Na matriz direta, cada combinação passou três chamadas e produziu 24 registros W2, com 12 OPEN, nove CUT, três CLOSE e três identidades comerciais verificadas. No diagnóstico de transporte, cada codec completou ida e volta após um erro UDP real, com 200 ao CANCEL, 487 ao re-INVITE, ambos os BYEs confirmados, dois DELETE, dois CLOSE W2, dois CDRs comerciais terminais e zero sessões. A observação dos registros originais serve como evidência diagnóstica do transporte. O oráculo integrado desse recorte e a contagem de referências TM continuam pendentes.

| Captura local em `.worktrees/p7-w2-deferred/` | SHA-256 do PCAP |
| --- | --- |
| `combined-cancel-w2-callee-PCMA-v3/call.pcap` | `08b7b368b788f9ddf290dd28b83c69a049b401ffdea1cfea5b80c1eeeff024f4` |
| `combined-cancel-w2-callee-PCMU-v3/call.pcap` | `7f2b581b9e27de28e203bc1decf8dfad1115e1b8060e01de56c98b224d11c0d0` |
| `combined-cancel-w2-caller-PCMA-v3/call.pcap` | `b01f8a7bbb2cb6530d7cf6e7e249177b9a208baaee77727ea9445ae3468d3cdd` |
| `combined-cancel-w2-caller-PCMU-v3/call.pcap` | `4c24ba82d3686db6aae3f10abe1a31dd0f056371110a31f813de87ba56b41218` |
| `combined-transport-w2-v3-pcma/call.pcap` | `20a19743923eee8a05afe77883ae053695718b0d627af953df4e89eb1aa96767` |
| `combined-transport-w2-v3-pcmu/call.pcap` | `2e4d16b9f4ba8236e2f1a626936f34f960c9d44c03dea5d550af0a19823f0911` |

A regressão legada completou três chamadas. Com perda de respostas NG e CANCEL pela perna cliente, cada codec recuperou 18 recibos com cookies novos após 36 respostas suprimidas. Em cada execução o oráculo manteve 24 registros W2 e três identidades comerciais. PRACK com 2xx retido passou em quatro chamadas adicionais, duas por codec. A configuração de recuperação ativa com W2 foi recusada tanto no build combinado quanto no build Recovery separado. Ambos saíram com o diagnóstico de inicialização esperado e sem um listener SIP restante. O core do candidato combinado tem SHA-256 `ec4a917503b977b3d9f8cdfb567b9f40e0e090642bed3d7de04667a6a93c38cd` e o módulo `rtp_relay.so` tem SHA-256 `92a5631d94457b720590108f1048ae0ab1dc8912dc7addcb00ba95baa7fa1215`.

| Captura de regressão local | SHA-256 do PCAP |
| --- | --- |
| `combined-cancel-legacy-v3/call.pcap` | `34cb47bb297f24f38fa6fff4985cb994f7ceebb83b9c6d2e544e42a71bf4a060` |
| `combined-cancel-w2-retry-PCMA-v3/call.pcap` | `03513c9d8812de42a8afccd155281d0ddf76fb78aa3c868221b8bceb36c7e0f1` |
| `combined-cancel-w2-retry-PCMU-v3/call.pcap` | `dcf6fa1f09d533af5603ab80f99948022992fac18a1fd167d9e53774770de1e1` |
| `combined-prack-w2-PCMA-v3/call.pcap` | `5c8c81c6a14bb951e0f5772646838bde45028e7b6833f919cc27497aadfca1f0` |
| `combined-prack-w2-PCMU-v3/call.pcap` | `623e6cdc8057f2f62cf7a8a4b17a7a92a5cb04660ca89b4dff99d618f5d19d4a` |

#### Referências TM após falha UDP

A opção de build `LUMINOR_OPENSIPS_TEST_TM_DESTROY_OBSERVER=1` acrescenta observação passiva no ramo de liberação do temporizador TM. O código copia papel, Call-ID, CSeq, hash, label e referências antes da liberação e registra o evento somente após `free_cell()` retornar. A observação cobre o caminho de liberação durante o serviço. O empacotador recusa o binário de bancada.

Com a build combinada instrumentada e o RTPengine pareado, execute no namespace offline, uma vez por codec, sempre com um diretório novo:

```bash
LUMINOR_LAB_W2_DEFERRED_JOURNAL=1 \
LUMINOR_LAB_W2_TM_DESTROY_OBSERVER=1 \
LUMINOR_LAB_W2_DEFERRED_CODEC=PCMA \
  bash lab/run-p2-deferred-reinvite.sh "$modules" "$rtpengine" "$evidence" deferred
```

A fixture impõe erro apenas ao envio UDP SIP da perna selecionada dentro do namespace e restaura as regras antes de completar o encerramento. Depois do CANCEL, 487, confirmação dos BYEs e drenagem NG, aguarda os eventos do temporizador com prazo limitado e com o OpenSIPS ativo. O auditor cruza papel, Call-ID e CSeq das duas pernas com o PCAP. Exige uma destruição por transação, células distintas e referências iguais a zero. O teste cobre as quatro chamadas de PCMA e PCMU nos dois sentidos e grava `tm-destroyed.json` por codec.

A revisão independente conferiu a ordem de liberação e o limite de espera. Os controles recusaram evento ausente, evento duplicado, referências diferentes de zero e Python com asserções desligadas. O empacotador recusou a instrumentação sem criar diretório de saída. O fluxo W2 padrão repetiu três chamadas e 24 registros sem o observador.

| Codec | Evidência em `.worktrees/p7-w2-deferred/` | SHA-256 do PCAP | SHA-256 de opensips.log |
| --- | --- | --- | --- |
| PCMA | `p7-tm-final-PCMA-v3/` | `6072461e01fbcad725d4c78544f761f19336507126f98c32950f96d74b89d986` | `caa241a6d4ffe86eabc95d517e744e2c8f1cb95f1867fc5234388f07cf08808c` |
| PCMU | `p7-tm-final-PCMU-v3/` | `51a3579448371535404dddaececb6289ca3677b61cb35c76636e2e6dc2797527` | `3f0da09d9879043198931fd062d7ddd2a736a8267c2c34a7a0575004352f08e6` |

#### Correlação integrada do transporte SIP com W2 e CDR

A mesma fixture instrumentada agora grava `transport-lifecycle.json`. A execução termina com sucesso somente após conferir a destruição TM com o OpenSIPS ativo e, após o flush do journal, correlacionar SIP, respostas NG, OPEN, CUT, OPEN, CLOSE e o CDR comercial. Para auditar novamente um diretório completo de evidências, execute no Debian offline:

```bash
python3 -B lab/check-p7-w2-transport-lifecycle.py "$evidence"
```

O auditor valida Call-ID e CSeq das duas pernas, ramo do CANCEL e dos ACKs, codec nos SDPs, orientação das tags NG, sequência de recibos e identidades comerciais. A segunda tentativa do re-INVITE remoto só pode aparecer depois do 200 do CANCEL neste ensaio. Cada codec passou duas chamadas, quatro OPEN, dois CUT, dois CLOSE e duas identidades comerciais, com duas UAS e duas UAC destruídas com referências zeradas. O capturador registrou zero descartes.

Os controles recusaram CDR trocado, CLOSE ausente, erro atribuído à perna errada, referência TM diferente de zero, codec divergente, CSeq de outro re-INVITE e um re-INVITE remoto anterior ao 200 do CANCEL. O último controle operou em memória, sem reproduzir tráfego. Os oráculos de renegociação direta, 183 confiável e perda de respostas NG repetiram as capturas de referência.

| Codec | Diretório em `.worktrees/p7-w2-deferred/` | SHA-256 do PCAP | SHA-256 de transport-lifecycle.json |
| --- | --- | --- | --- |
| PCMA | `p7-w2-transport-ledger-PCMA-v1/` | `33e97fbd6cfbcdfa6f3a767c16043b81dafeb3c1dca2a60cbf3fd60c8f8c226a` | `6ba361c6a1ab7ebae253cb70a5269382577c47c3386f47bc29346c77a643f201` |
| PCMU | `p7-w2-transport-ledger-PCMU-v1/` | `9a633d5f82c8f4619f468160187025e7d0600b979c04f05869edf857f32eca53` | `4df76b24604a6b27ba4901eb8381ababca2963e4fb520674576459ad1ca77fc7` |

#### Preparo da homologação na Lightsail

O SSH e o sudo não interativo responderam na Lightsail Debian 13 amd64 com 2 vCPUs e 939 MiB de RAM visível. As ferramentas de namespace, captura e verificação já estavam instaladas. O pacote extraído da build de bancada e dos scripts versionados em `56286c3` ficou em `~/luminor-lab/p7-w2-ledger-56286c3-20261220121035/bundle.tgz`. O SHA-256 verificado localmente e no host foi `6907aa4b16ec7d172362e002c7e0d880c611564a3d8e0b565d2a2001af77b70d`.

As tentativas de obter `aws-suite.lock` com espera de 45 e 55 segundos terminaram com código 73. A observação posterior confirmou outro processo `flock` e a ausência de execução da suíte. O arquivo permaneceu íntegro no diretório de staging. A repetição deve adquirir a trava antes da extração, executar os codecs em série e comparar rede, firewall, listeners, namespaces e resposta do console antes e depois.

#### Prova do transporte W2 na Lightsail

Após transferir o bundle e o executor em modo binário para um diretório novo, confira seus hashes. Dentro do diretório, execute sob a trava da fila:

```bash
flock -w 55 -E 73 "$HOME/luminor-lab/aws-suite.lock" \
  sudo -n bash ./run.sh "$PWD" "$bundle_sha256"
```

A repetição final usou o diretório `~/luminor-lab/p7-w2-ledger-56286c3-20261220121035-r2`, o bundle documentado acima e o executor `lab/verify-p7-w2-transport-lightsail.sh`, transferido como `run.sh` com verificação de SHA-256. O executor rodou sob `flock` no arquivo `~/luminor-lab/aws-suite.lock`. Cada codec usou uma unidade transitória com namespace isolado, limite de 160 MiB de memória, 96 tarefas e uma vCPU. O prazo foi de 75 segundos por codec.

Os dois codecs passaram nos dois sentidos. Cada rodada confirmou dois erros UDP de envio, quatro OPEN, dois CUT, dois CLOSE, dois CDRs comerciais, duas UAS e duas UAC encerradas com zero referências. Os capturadores registraram zero descartes. O status final foi zero, `invariants.diff` ficou vazio e o Alpha respondeu HTTP 200 antes e depois. A VM executou o ensaio sem swap. A primeira rodada também passou nos auditores dos dois codecs e teve diff vazio, mas o envio do script pelo PowerShell acrescentou CR ao final e fez o shell sair com código 127. A transferência binária e a repetição em outro diretório resolveram esse erro.

| Artefato em `evidence/` | SHA-256 |
| --- | --- |
| `PCMA/call.pcap` | `4c844937b2d1f655630070ba1a291107c23c87dfa9f1ddc9af0f5b80d1895391` |
| `PCMA/transport-lifecycle.json` | `6ba361c6a1ab7ebae253cb70a5269382577c47c3386f47bc29346c77a643f201` |
| `PCMU/call.pcap` | `dd144db670c2129f5204c8f9aefa021f08801076af6ec2f170081a590c378205` |
| `PCMU/transport-lifecycle.json` | `4df76b24604a6b27ba4901eb8381ababca2963e4fb520674576459ad1ca77fc7` |
| `before.txt` e `after.txt` | `9efa361e81a9c2cadefcc1e86dceab207e7fa02e6cc5e4f3e211fa14514cc1de` |

A homologação cobre o transporte W2 no binário instrumentado de bancada. A próxima etapa verifica a ativação operacional com binários de release, recuperação ativa desabilitada e os gates de empacotamento e configuração preservados.

O executor transferido tinha SHA-256 `b7e6bad63e45dfc9302a45c90674916a696b9032ac8f3888cf4e1600c9b6842d`. As capturas sintéticas e os journals também foram preservados em `.worktrees/p7-w2-deferred/lightsail-p7-w2-ledger-56286c3-20261220121035-r2/`. A repetição offline produziu os mesmos dois relatórios JSON byte a byte e confirmou os hashes dos dois PCAPs.

#### Admissão W2 com reciclagem do digest NG

Dois Debian 13 descartáveis com systemd executaram a matriz PCMA/PCMU e CANCEL nas duas pernas com os pacotes candidatos instalados. A segunda rodada usou limite de 1 GiB e duas CPUs. Cada rodada gerou 12 chamadas, 96 recibos W2, 12 CDRs comerciais e zero sessões residuais verificadas pelos endpoints. Apesar da sequência íntegra de cada chamada, todas reutilizaram o mesmo digest NG. A consulta de admissão anterior acumulara 96 recibos desse digest, acima do limite de 32. Na primeira rodada, 48 observações tinham sido gravadas e 260 eventos ficaram retidos. Na segunda, nenhuma observação tinha sido gravada e 352 eventos ficaram retidos.

A consulta passou a selecionar a geração e o instante de criação nativos do relatório, expandindo todos os recibos da tentativa candidata. A expansão continua limitada a 32 recibos, e cortes sem prova de abertura ou fechamento continuam impedindo a admissão quando concorrentes. O veto existente a conflitos no digest continua global. A consulta histórica limitada ainda trata a espera de uma encarnação que não tenha chegado ao journal.

Em PostgreSQL offline por socket Unix, a regressão `TestPostgresRTCPW2RecycledDigestExceedsHistoricalBound` comprovou 40 chamadas com 80 recibos históricos, replay idempotente, espera por recibos futuros, corte incompleto e identidade ambígua. O controle com 16 tentativas concorrentes preservou o limite de 32, e 17 tentativas permaneceram em retry. A revisão independente, suíte CDR, restauração PostgreSQL, Go vet e Race Detector passaram.

| Recuperação dos eventos já persistidos | Rodada 1 | Rodada 2 |
| --- | ---: | ---: |
| Eventos retidos antes da atualização | 260 | 352 |
| Observações aceitas após a atualização | 140 | 192 |
| Eventos rejeitados pelos critérios de admissão | 120 | 160 |
| Expirados na fila após a atualização | 0 | 0 |
| Observações totais no PostgreSQL | 188 | 192 |
| Identidades comerciais com observações e 8 recibos W2 | 12 | 12 |
| Pendências após a atualização | 0 | 0 |

Somente o pacote `luminor-sbc-cdr-spool_0.1.0+w2install+receipts1_amd64.deb` foi atualizado no replay, com SHA-256 `e827ac3cb8830b6d466752496db17684ed9ef8601c23c3163c74136d4c293a1d`. As duas filas preservaram os eventos antes do upgrade. Os diretórios `.worktrees/p7-w2-deferred/w2-deferred-activation-bundle-v3` e `v4` guardam a matriz de chamadas, `postgres-recovered.txt` e `spool-recovery.log`. A análise do custo de filtragem sobre históricos maiores e a política de conflitos entre encarnações continuam abertas para homologação de desempenho. A ativação do perfil combinado e o fluxo administrativo de publicação e rollback têm gates próprios.

### Instâncias RC.2 fora de escopo

O Node Agent só considera uma instância RC.2 fora de escopo quando o systemd indica uma unidade inativa e desabilitada, mascarada ou ausente, e o arquivo efetivo `rtpengine-rc2-<instância>.conf` está comprovadamente ausente. Arquivos presentes, unidades habilitadas e falhas de execução continuam sinalizados. Uma consulta inconclusiva de arquivo permanece desconhecida. Uma instância em execução, inclusive iniciada manualmente, continua sujeita às sondas de saúde.

Um incidente aberto de uma instância que saiu de escopo recebe o estado `dismissed`. O agente registra o instante de encerramento em `dismissed_at` e preserva a evidência, os intervalos e o identificador anteriores. O fechamento exige a evidência de saída de escopo e mantém o estado final desconhecido. A retenção conserva até 32 incidentes encerrados. O Console identifica separadamente o encerramento por saída de escopo e a recuperação funcional.

Atualize Node Agent, Management API e Console pelo mesmo Alpha. O agente grava `health-operations-v2.json` e importa o `health-operations.json` legado apenas quando o arquivo v2 está ausente. Um v2 inválido interrompe a persistência desse ledger e fica disponível para análise. O downgrade coordenado usa o ledger v1 preservado. Se o agente antigo gravar observações no v1 durante o rollback, a reinstalação da versão nova continua a série v2 que já existe. As observações do intervalo de rollback ficam disponíveis separadamente no v1.
