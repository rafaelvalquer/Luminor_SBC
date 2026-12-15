# Matriz de requisitos e contratos

| Requisito | Baseline em 23607c9 | Candidato e dependências |
| --- | --- | --- |
| version | Implementado | Mesmo formato legado |
| status, health | systemd e NG | Metadados do host, unidades adicionais e Health Intelligence em `GET /v1/health/history` pelo socket local. O histórico cobre OpenSIPS, RTPengine e RC.2 quando habilitado |
| doctor | Pendente | Probes locais, histórico e amostra NG de sessões, modo de encaminhamento e portas. Com `--token-file`, confere os bytes de `opensips.cfg` com o hash da revisão aplicada usando `GET /api/v1/config/deployments` e a página de metadados de `GET /api/v1/config/versions`, sob `config:read`. Banco com credencial, certificados ativos, NAT, filas e cotejo do plano de rede ainda dependem de fontes próprias |
| sip status | Processo | Uptime do PID principal e estado da unidade via systemd. Avaliação funcional pelo histórico existente. Contadores opcionais via `GET /v1/sip/statistics` no Node Agent e listeners convencionais |
| sip trunks | Pendente | `GET /api/v1/config/versions/{id}` com `config:read`, projeção de configuração. Telemetria por trunk ainda precisa de contrato |
| sip sessions | Pendente | **BLOCKED** até inventário por diálogo/perna, com paginação e autorização. Call Intelligence é histórico e a lista NG representa mídia |
| media status | Processo e NG | Agregados, interfaces locais, pool de portas, modo observado e contadores por cadeia de conversão em uma resposta NG statistics. Inventário em `GET /v1/media/transcoding/instances` e fallback local existente |
| media codecs | Pendente | Perfis da revisão, bibliotecas verificadas e capacidades de codificação/decodificação de `/usr/bin/rtpengine --codecs`. A consulta NG local por sessão projeta o codec RTP predominante por perna. As cadeias observadas no NG primário aparecem em `media status`. A negociação completa, as conversões por instância RC.2 e as cotas/latências/deadlines precisam de fontes próprias |
| media sessions | Até 64 identificadores NG | Contrato preservado |
| routing test | Pendente | `POST /api/v1/routing/simulate` ou `simulate-v2` com `config:read` |
| config validate/apply/versions/deployment/rollback | Implementados | Mesmas rotas e permissões, adição de consulta de geração e precondição opcional |
| network check | Inventário de interfaces no agente | Diagnóstico local somente leitura. Endereços locais de mídia da resposta NG são comparados ao inventário do namespace. NAT e endereços anunciados precisam de validação própria |
| security status | Pendente | Binding, metadados de arquivos, nftables via permissões existentes e PEM fornecido. ACL/RBAC/TLS/CPS/quotas efetivos permanecem com verificação própria |
| backup/restore/upgrade | Procedimentos de laboratório e manutenção | **BLOCKED** até interfaces de produção homologadas com manifesto, autorização, proteção e transição observável |
| logs | Pendente | Journal por lista positiva de unidades, horário e prioridade |
| support-bundle | Pendente | Arquivo local protegido com manifesto e SHA-256 |
| banner | Pendente | CLI e exemplos opt-in. O histórico existente não mede funcionalmente API, agente, banco, spool e SIP Ladder para o login |

O perfil de revisão é uma fonte de configuração autorizada. A CLI projeta campos de trunk e mídia. Os campos de disponibilidade operacional aparecem como desconhecidos quando a fonte não os fornece. As integrações bloqueadas preservam código 1 e diagnóstico explícito.
