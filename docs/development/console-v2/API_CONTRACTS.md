# Contratos do Console 2.0

A Management API usa `/api/v1` na mesma origem. `src/api.ts` mantém timeout, sinal de abort, Bearer de sessão em memória, cancelamento de requisições e redirecionamentos desabilitados. O servidor continua responsável por validar permissões.

| Operação | Resposta e escopo | Uso e limites |
| --- | --- | --- |
| `POST /auth/login` | `{access_token, expires_at, user}`. JSON com `username`, `password` e `otp` opcional | Autenticação em memória. Resposta 401 para credencial inválida. |
| `POST /auth/logout` | 204, token da sessão | Revogar sessão. Tratar expiração e falha de revogação. |
| `GET /system/status` | `system:read`. `healthy`, `units`, `rtpengine_ng` | Estado reportado das engines. Pode retornar 200 com estado degradado e 503 se a coleta estiver indisponível. |
| `GET /system/health/history` | `system:read`. Estado atual, histórico, timestamps, componentes e RC.2 opcional | Uma amostra a cada 10 s, desatualização após 30 s e até 128 eventos por série. `assessment` vem da API. |
| `GET /media/sessions` | `media:read`. `calls`, `limit`, `limit_reached` | Sessões RTP listadas, até 64. Usar limite inferior quando a listagem for parcial. |
| `GET /media/metrics/stream` | `media:read`. SSE com `statistics`, `unavailable`, `unauthorized` e `forbidden` | Sessões RTP, fluxos transcodificados, pacotes/s, bytes/s e contadores cumulativos. Um stream por console. A API limita concorrência e reautoriza. |
| `GET /media/transcoding/instances` | `media:read`. Duas instâncias RC.2, status, unidade e detalhes de versão/verificação opcionais | Diagnóstico por instância. Sessões, workers, quotas e latência por engine aguardam fonte. |
| `GET /system/metrics` | `network:read`. Formato Prometheus com ticks de CPU, memória e bytes de interface | CPU por delta de duas amostras. Memória por total e disponível da mesma amostra. Contadores de rede do namespace observado. |
| `GET /sip/metrics` | `system:read`. Contadores de transações TM por categoria, requisições, respostas e métricas opcionais | Transações SIP têm unidade e semântica próprias. O exportador pode estar desabilitado. |
| `GET /cdr/metrics` | `system:read`. Coleta, spool, journal e espaço no filesystem do journal quando disponível | A capacidade do filesystem do journal tem escopo próprio. |
| `GET /network/interfaces` | `network:read`. Interfaces, MTU, flags, endereços e família | Inventário observado, sem operação de escrita Linux. |
| `GET /call-intelligence/calls` | `siptrace:read`. `calls`, `next`; janela `from`/`to` até 31 dias; filtros, cursor `after` | Até 64 registros por página, sem total. A consulta lista chamadas com início CDR. |
| `GET /call-intelligence/calls/detail` | `siptrace:read`. `node`, `boot`, `logical_call`. Resumo, eventos, pernas e tentativas | Rastreio SIP pode ser parcial. PDD pode estar ausente. |

`system:read` atende administrador, operador e viewer. `network:read`, `media:read` e `siptrace:read` atendem administrador e operador no baseline.

Disponibilidade por serviço depende das observações retornadas. Node Agent, Management API e PostgreSQL aguardam sinal individual de saúde. Chamadas ativas lógicas, CPS, chamadas completadas e rejeitadas, ASR, ACD/PDD agregado, quotas em uso, distribuição de codec/modo e série histórica de recursos aguardam contratos específicos. Contadores ou páginas parciais têm uso operacional dentro da sua unidade e cobertura.

O dashboard consulta os endpoints de métricas com Bearer da sessão e coleta a cada 15 s enquanto visível. CPU exclui iowait conforme o contador da API e descarta deltas negativos ou zerados. Memória é a subtração entre `memory_total_bytes` e `memory_available_bytes`. As barras SIP usam `transactions_2xx_total` a `transactions_6xx_total` do TM. Sessões e fluxos de transcodificação usam as séries agregadas do RTPengine. Se o exportador de mídia retornar 404 ou 503, a lista JSON pode fornecer o limite inferior. A classificação temporal de saúde é reportada separadamente da última sonda.

| Configuração | Contrato |
| --- | --- |
| Revisões | `GET /config/versions?before=` lista até 50 metadados. `GET /config/versions/{id}` retorna perfil e artefato, com `config:read`. A interface projeta os campos documentados e oculta referências de credenciais e campos TLS sensíveis. |
| Rascunho de trunk | `POST /config/drafts`, `config:write`. JSON `{description, profile}`. O perfil completo conserva rotas, políticas e referências existentes durante a edição. O compilador efetua a validação da configuração. |
| Inventário e configuração | Trunks, `listener`, `ip_groups` e `media_profiles` vêm da revisão. Interfaces observadas vêm de `/network/interfaces`. NAT geral por trunk, identificação de VLAN, sockets SIP observados e utilização por trunk aguardam fontes próprias. |
| Simulação | `POST /routing/simulate`, `/routing/simulate-v2` e `/routing/simulate-headers`, `config:read`. Entrada e resultado conservam a semântica da revisão. O diagrama é uma leitura das regras e destinos do perfil. |
| Ativação | `POST /config/publish` e `/config/rollback` exigem `config:deploy`, aprovação e controle de revisão ativa. Os controles reutilizados de publicação exigem `VITE_ROUTING_V2_DEPLOY=1`. A confirmação da ativação depende do executor separado. |

SIP Ladder consulta `GET /sip-traces?before=` e `GET /sip-traces/{id}?after=` sob `siptrace:read`. `partial` indica captura incompleta. HTTP 410 indica expiração pela retenção. O histórico usa `GET /config/deployments`, `GET /config/versions/{id}/validations` e `GET /config/versions/{id}/compare?base=` sob `config:read`. A revisão mais recente e a revisão aplicada têm estados independentes. Ao solicitar rollback, a UI envia `expected_active_deployment_id` e `restart_authorized` conforme o contrato existente.

Usuários usam `GET /users?after=&limit=`, `GET /roles` e `POST /users`, todos com `users:manage`. A criação envia `username`, `role` e `password` somente após confirmação. O servidor informa `next_after` para mais usuários e valida credenciais, unicidade, papel e autorização. O assistente consulta apenas inventário durante a prévia. Relatórios operacionais usam o cursor de Call Intelligence para recortes UTC e exibem registros retornados, sem inferir totais históricos de consultas limitadas.

O filtro de relatório interpreta o primeiro dia em UTC e envia o início do dia seguinte ao último como limite superior exclusivo. Em versões da API que retornam `operations` no histórico de saúde, o dashboard mostra incidentes e duração por estado da observação. As lacunas aparecem como tempo desconhecido. O campo opcional preserva compatibilidade com `5d2efb1`.
