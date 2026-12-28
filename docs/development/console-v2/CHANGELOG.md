# Histórico do Console 2.0

## C8 · Preparação para integração

- Verificada a compatibilidade com `23607c9` por regressões e ensaios com backend real.
- Conferido o pacote estático e documentados o procedimento de ativação, o retorno ao Alpha e as dependências restantes.

## C7 · Consolidação

- Incorporadas as correções da revisão independente para estado global, foco, falha de módulo, intervalo UTC e proteção do diff.
- Verificados os contratos com API e PostgreSQL reais em contêiner offline e documentada a medição do frontend.

## C6 · Administração

- Adicionados assistente de configuração em rascunho, relatório paginado de CDR e preferências.
- Integradas consulta de papéis e criação de usuários com confirmação.

## C5 · Monitoramento

- Integrados Call Intelligence, SIP Ladder, Health Intelligence, telemetria e diagnósticos RC.2.
- Adicionado histórico de revisões, validações, diferenças e confirmação de rollback opt-in.

## C4 · Configuração

- Adicionadas consultas de rede, listeners, grupos IP, trunks e perfis por revisão.
- Criado rascunho de trunk com revisão explícita e preservação do perfil existente.
- Reutilizado o Routing Manager e adicionados diagrama e prévia de simulação.

## C3 · Dashboard

- Integradas métricas Linux, SIP, mídia e saúde com indicadores de disponibilidade, idade e escopo da fonte.
- Criados gráficos de respostas SIP e tendências da aba para amostras de mídia, CPU e memória.

## C2 · Shell e sessão

- Adicionada navegação responsiva em português com menu recolhível, breadcrumbs e seleção de tema.
- Integrados os contratos existentes de login, TOTP, logout e estado das engines.
- Verificados expiração, recarga e armazenamento do navegador com fixtures.

## C1 · Design System

- Adicionados tokens, temas e componentes de controle e operação.
- Validada a galeria de desenvolvimento com teclado, contraste, viewport estreito e mensagens SIP textuais.

## C0 · Auditoria e preview

- Criada a worktree exclusiva a partir de `5d2efb1`.
- Inventariados o Alpha, os contratos operacionais e as dependências externas.
- Criado o entrypoint estático independente servido em loopback.
