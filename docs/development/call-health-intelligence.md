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
