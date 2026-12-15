# Matriz de requisitos e contratos

| Requisito | Baseline em 23607c9 | Candidato e dependências |
| --- | --- | --- |
| version | Implementado | Mesmo formato legado |
| status, health | systemd e NG | Metadados do host, unidades adicionais e Health Intelligence em `GET /v1/health/history` pelo socket local. O histórico cobre OpenSIPS, RTPengine e RC.2 quando habilitado |
| doctor | Pendente | Probes locais, histórico e amostra NG de sessões, modo de encaminhamento e portas. Com `--token-file`, confere os bytes de `opensips.cfg` com o hash da revisão aplicada usando `GET /api/v1/config/deployments` e a página de metadados de `GET /api/v1/config/versions`, sob `config:read`. O iproute2 informa rotas IPv4/IPv6 e contadores de erros e descartes. A opção `--media-config` projeta os endereços de mídia declarados em um arquivo RTPengine local. A opção `--postgres-database` verifica a consulta SQL com a identidade local no socket Unix do PostgreSQL. A mesma verificação da revisão aplicada habilita a leitura dos períodos dos certificados PEM declarados para os domínios TLS de servidor. A opção `--cdr-token-file` lê a fila CDR via `GET /api/v1/cdr/metrics` com `system:read` ou credencial dedicada. A consulta `GET /api/v1/config/deployments` também informa o estado do slot único para a fila de implantação. A identidade do certificado servido em produção, os caminhos NAT e a fila do coletor SIP Ladder ainda dependem de observação própria |
| sip status | Processo | Uptime do PID principal e estado da unidade via systemd. Avaliação funcional pelo histórico existente. Contadores opcionais via `GET /v1/sip/statistics` no Node Agent e listeners convencionais |
| sip trunks | Pendente | `GET /api/v1/config/versions/{id}` com `config:read`, projeção de configuração. Telemetria por trunk ainda precisa de contrato |
| sip sessions | Pendente | **BLOCKED** até inventário por diálogo/perna, com paginação e autorização. Call Intelligence é histórico e a lista NG representa mídia |
| media status | Processo e NG | Agregados, interfaces locais, pool de portas, modo observado e contadores por cadeia de conversão em uma resposta NG statistics. Inventário em `GET /v1/media/transcoding/instances` e fallback local existente. A opção `--rc2` usa as mesmas verificações de unidade e geração para atribuir o NG local das duas instâncias |
| media codecs | Pendente | Perfis da revisão, bibliotecas verificadas e capacidades de codificação/decodificação de `/usr/bin/rtpengine --codecs`. A consulta NG local por sessão projeta o codec RTP predominante por perna. As cadeias observadas aparecem em `media status` no NG primário e também nas instâncias RC.2 com `--rc2`. A negociação completa e os dados de workers, cotas, latências e deadlines precisam de fontes próprias |
| media sessions | Até 64 identificadores NG | Contrato preservado |
| routing test | Pendente | `POST /api/v1/routing/simulate` ou `simulate-v2` com `config:read` |
| config validate/apply/versions/deployment/rollback | Implementados | Mesmas rotas e permissões, adição de consulta de geração e precondição opcional |
| network check | Inventário de interfaces no agente | Diagnóstico local somente leitura. Endereços locais de mídia da resposta NG são comparados ao inventário do namespace. Com `--revision`, o comando usa `GET /api/v1/config/versions/{id}` com `config:read` e confere os sockets emitidos no artefato OpenSIPS. A opção `--media-config` lê endereços anunciados declarados e confere os endereços locais frente ao inventário e ao NG. A tradução efetiva por fluxo precisa de prova de tráfego |
| security status | Pendente | Binding, metadados de arquivos, nftables via permissões existentes e PEM fornecido. ACL/RBAC/TLS/CPS/quotas efetivos permanecem com verificação própria |
| backup/restore/upgrade | Procedimentos de laboratório e manutenção | **BLOCKED** até interfaces de produção homologadas com manifesto, autorização, proteção e transição observável |
| logs | Pendente | Journal por lista positiva de unidades, horário e prioridade |
| support-bundle | Pendente | Arquivo local protegido com manifesto e SHA-256 |
| banner | Pendente | CLI e exemplos opt-in. O histórico existente não mede funcionalmente API, agente, banco, spool e SIP Ladder para o login |

O perfil de revisão é uma fonte de configuração autorizada. A CLI projeta campos de trunk e mídia. Os campos de disponibilidade operacional aparecem como desconhecidos quando a fonte não os fornece. As integrações bloqueadas preservam código 1 e diagnóstico explícito.
