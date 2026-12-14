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
