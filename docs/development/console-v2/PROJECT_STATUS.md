# Estado do Console 2.0

A versão operacional de `2887dc71` está integrada em `feature/luminor-sbc-v0.1`. [Diagnóstico, operação, validação e pendências](operacao.md)

## Histórico da frente isolada

Baseline `5d2efb193b502278b2d5cd307f29be90225a5dab`, obtido de `origin/feature/luminor-sbc-v0.1`. O Console 2.0 trabalha em `feature/luminor-sbc-console-v2`, na worktree `.worktrees/console-v2`. A atividade é engenharia convencional. O código e os testes ficam em `apps/web-console/console-v2` e os commits desta frente são publicados somente na branch exclusiva.

## C0 · Auditoria e isolamento

O Alpha usa React 19.2.9, TypeScript 5.9.3, Vite 7.3.8, Playwright 1.65.1 e CSS simples. O entrypoint atual concentra autenticação, layout, rede e simulação. O cliente HTTP e os componentes operacionais possuem módulos próprios. Os componentes de chamadas, SIP Ladder e saúde estão ativos na frente principal e são candidatos à reutilização. O preview independente usa o mesmo lockfile, uma porta de loopback própria e um diretório de build separado.

| Funcionalidade | Implementação no baseline | Console 2.0 | Dependência | Classificação |
| --- | --- | --- | --- | --- |
| Login, TOTP, logout e expiração | `main.tsx` e `api.ts`, sessão em memória | Novo shell com mesmo contrato | `/auth/login`, `/auth/logout` | Evolução visual |
| Dashboard e telemetria | Status das engines, sessões de mídia, SSE | Métricas nomeadas pela fonte, idade e estado de coleta | `/system/status`, `/media/sessions`, `/media/metrics/stream` | Evolução visual |
| Rede e recursos | Inventário, API de métricas Linux | Visualização de interfaces e recursos observados | `/network/interfaces`, `/system/metrics` | Evolução visual |
| Trunks, listeners, IP Groups e perfis | Perfil de configuração e editor V2 | Visualização pela revisão e edição de trunk em novo rascunho | Estado e utilização por trunk | Evolução visual e dependência backend |
| Routing Manager e simulação | Editor V2, simulação e manipulação de números/cabeçalhos | Reusar regras, formulários e componentes de simulação | Contratos de revisões e suas operações | Reutilização direta e evolução visual |
| CDR e investigação | Call Intelligence e SIP Ladder | Reusar componentes com navegação operacional | Pesquisa, cursores, retenção e `siptrace:read` | Reutilização direta |
| Histórico de saúde | Estado do processo e diagnóstico funcional com histórico | Integração visual com as classificações da API | `/system/health/history` | Reutilização direta |
| Histórico de revisões | Lista, validação, comparação e editor | Acesso dedicado e ações governadas pelo servidor | Habilitação do executor e permissões | Evolução visual |
| Engines de mídia | Diagnóstico RC.2 e coleta agregada | Inventário de engines e atividade de mídia | Métricas por engine, codec e quota | Dependência backend |
| Assistente, ajuda e preferências | Sem assistente dedicado | Rascunho local e consulta à documentação | Publicação de um perfil completo depende do fluxo de revisão | Nova interface |
| Relatórios | Busca por cursor e métricas agregadas operacionais | Recortes suportados pelas fontes existentes | Agregados por trunk, causas, codec e CSV amplo | Dependência backend |
| Serviços, engines e banco de dados | Componentes protegidos pelo plano | Integração via contratos existentes | Frente principal | Fora do escopo |

Os estilos do Alpha são globais e o arquivo `main.tsx` reúne páginas distintas. O Console 2.0 usa raiz visual própria. Componentes compartilhados serão importados por módulo e receberão tratamento visual dentro do novo escopo.

QG1, QG2, QG6, QG8, QG9 e QG10 da C0 verificados com a worktree de baseline, o preview sem consultas à API, builds estáticos separados e regressões do Alpha. Chrome 158 executou 31 testes de fixtures do Alpha com Routing Manager e publicação simulada habilitados. O caso SIP Ladder com API, PostgreSQL e chamadas reais ficou fora desta execução. O smoke do preview passou em loopback. Checkpoint `87a6a14`.

## C1 · Design System

Tokens e componentes escopados disponíveis na galeria local. Os cinco testes Chromium passaram com tema do sistema, preferência manual, contraste, navegação por teclado, conteúdo SIP textual e smoke estático. A primeira passagem apontou foco em Fechar na confirmação. O diálogo recebeu foco explícito em Cancelar, com retorno ao acionador no Escape. TypeScript e build estático passaram, e a galeria fica fora de `dist`. A C2 integra os controles à autenticação e à navegação.

Checkpoint C1 `95331c2`.

## C2 · Shell e sessão

O preview estático abre no login e reutiliza o cliente da Management API. Login com TOTP, credencial recusada, logout, expiração, recarga, 401 e 403 passaram por fixtures no Chromium. A verificação de persistência conferiu localStorage, sessionStorage, IndexedDB e cookies durante a sessão. A navegação por teclado e as larguras de 1366, 1920, 2560, 820 e 390 px passaram. TypeScript, build e dez testes passaram. A C3 integrará as métricas às fontes disponíveis.

Checkpoint C2 `63db339`.

## C3 · Dashboard

Fontes de sistema, saúde, SIP e RTP integradas com suas permissões e o contrato da API. CPU usa a diferença de ticks entre amostras. A contagem RTP exibe limite inferior quando vem de uma listagem truncada. A falha após uma amostra válida preserva o último valor com indicação de desatualização. As séries do navegador ficam limitadas a 12 amostras e a coleta pausa fora da tela ou da aba ativa. Chamadas lógicas e demais agregados sem fonte permanecem indisponíveis. TypeScript, build e 13 testes Chromium passaram. A validação do contrato com backend real segue para consolidação. A C4 começa com dados de configuração disponíveis nas revisões.

Checkpoint C3 `9a0698c`.

## C4 · Configuração

Rede observada, trunks, listeners, IP Groups e perfis foram ligados aos contratos de inventário e revisão. O administrador pode propor endereço, porta e limites de trunk em um novo rascunho com revisão explícita. O restante do perfil é preservado no payload, e campos sensíveis ficam fora da apresentação. O Routing Manager funcional foi reutilizado. O diagrama lê as regras configuradas, e as simulações legada e HMR usam os endpoints já existentes. TypeScript, build e 17 testes Chromium passaram. Estado de listeners em execução e utilização por trunk aguardam fontes próprias. A C5 integra monitoramento e histórico operacional.

Checkpoint C4 `38e6c3a`.

## C5 · Monitoramento e histórico

Call Intelligence, SIP Ladder, Health Intelligence, telemetria SSE e diagnóstico RC.2 usam os componentes da frente principal com estilos escopados. O histórico usa cursores, compara artefatos e mascara linhas de autenticação. A ação de rollback opt-in exige autorização explícita do reinício e confirmação, vinculando o pedido à implantação ativa. TypeScript, build e 22 testes Chromium passaram com rollback simulado. Chamadas lógicas ativas, qualidade RTP por chamada e quotas por engine seguem dependentes das APIs correspondentes. A C6 começa pelo assistente em modo de rascunho e relatórios paginados.

Checkpoint C5 `8c48486`.

## C6 · Administração

Assistente de 14 etapas com inventário observado, validação de campos, retorno entre etapas e resumo de rascunho em memória. O relatório de CDR consulta um intervalo UTC com cursor opaco e apresenta somente a página retornada. Usuários e permissões usam operações administrativas já autorizadas pela API, com confirmação de criação e senha fora do armazenamento. Preferências e ajuda ficam no shell. TypeScript, build e 25 testes passaram com fixtures. Backup, restauração, auditoria e relatórios agregados dependem de contratos próprios de interface. A C7 prepara validação com a Management API e PostgreSQL locais, capturas e benchmark.

Checkpoint C6 `19a3189`.

## C7 · Consolidação

A revisão independente apontou estado operacional desatualizado, projeção de referências TLS no diff, perda de foco no item atual do menu móvel, queda do shell por erro em módulo lazy e limite UTC incompatível com a consulta semiaberta. A atualização passou 28 testes do Console e 31 testes Alpha. Os dois módulos frontend compartilhados recebem uma projeção opcional de artefato usada pela V2. O Alpha conserva sua apresentação de revisão. O painel de saúde também aceita incidentes e duração observada quando a API retorna `operations`.

A build estática final passou com Chromium 158, API, Node Agent e PostgreSQL 17.12 em contêiner sem rota padrão e sem portas publicadas. Login, assets, CSP, inventário IPv4/IPv6, rascunhos compilados, simulações legada e A/B, 403 de viewer e revogação retornaram as respostas esperadas. A galeria recebeu 404, a sessão ficou fora do armazenamento e a consulta de implantações confirmou `active` e `latest` nulos. O teste de telefonia real do Alpha continua separado.

A revisão independente reavaliou as cinco correções e encerrou sem bloqueadores residuais. Checkpoint C7 `f06dd25`.

## C8 · Preparação para integração

A comparação e a prova de compatibilidade usaram o alvo `23607c9` em cópia descartável. TypeScript, build e 59 regressões Chromium passaram nesse alvo. Tanto o pacote candidato quanto a build de compatibilidade passaram separadamente com a Management API, Node Agent e PostgreSQL reais do alvo em contêiner offline. O manifesto conferiu todos os 15 arquivos estáticos do pacote extraído.

A prova real foi repetida após o avanço remoto para `678c8bc`. O frontend e as migrações coincidiram com `23607c9`. O pacote extraído e a build de compatibilidade passaram com os novos binários e compilador de trunks em contêiner offline.

Os checkpoints desta frente ficam na branch exclusiva. O candidato está preparado para decisão de integração. O procedimento de ativação e retorno, as dependências e as provas que exigem telefonia real estão na documentação de entrega. [Plano de integração](INTEGRATION_PLAN.md) · [Relatório de entrega](ENTREGA.md)
