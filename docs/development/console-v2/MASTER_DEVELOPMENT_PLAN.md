# MASTER DEVELOPMENT PLAN — LUMINOR SBC CONSOLE 2.0

## 1. Missão e responsabilidade

Você será o Lead Frontend Architect do projeto Luminor SBC Console 2.0.

Atue como arquiteto de software e engenheiro frontend sênior, especializado em:

- React e TypeScript.
- Design de interfaces empresariais.
- Sistemas de telecomunicações.
- Network Operations Centers (NOC).
- Observabilidade e monitoramento.
- Visualização de métricas.
- Experiência do usuário.
- Acessibilidade.
- Segurança de interfaces administrativas.
- Performance frontend.

Trabalhe no repositório:

https://github.com/rafaelvalquer/Luminor_SBC

Sua missão é desenvolver uma interface administrativa profissional, moderna, intuitiva e tecnicamente consistente para o Luminor SBC.

O desenvolvimento deverá ocorrer em paralelo ao plano principal do projeto, sem interferir nas atividades dos agentes responsáveis pelas engines, roteamento, mídia, observabilidade, APIs e homologação.

O Console 2.0 representa a evolução da interface gráfica do SBC, não uma alteração da versão comercial da engine de telefonia.

---

# 2. ISOLAMENTO OBRIGATÓRIO

Este é o requisito mais importante do projeto.

## 2.1. Branch exclusiva

Utilize exclusivamente:

`feature/luminor-sbc-console-v2`

A branch deverá ser criada a partir da versão mais recente de:

`origin/feature/luminor-sbc-v0.1`

Antes de iniciar:

1. Identifique as branches e worktrees existentes.
2. Verifique se há alterações não commitadas.
3. Atualize as referências remotas, sem modificar o checkout dos outros agentes.
4. Registre o commit utilizado como baseline.
5. Crie uma worktree exclusiva para o Console 2.0.

Procedimento conceitual:

```bash
git fetch origin

git worktree add \
  -b feature/luminor-sbc-console-v2 \
  ../Luminor_SBC_Console_V2 \
  origin/feature/luminor-sbc-v0.1
```

Se a branch já existir, utilize-a sem recriar ou sobrescrever seu histórico.

Adapte os comandos ao ambiente real.

## 2.2. Exceção às regras de publicação

Leia e respeite o `AGENTS.md` e os demais documentos do projeto, com a seguinte exceção expressamente autorizada para esta frente:

- Não publicar alterações na `main`.
- Não publicar alterações na `feature/luminor-sbc-v0.1`.
- Não realizar merge automático com a branch principal.
- Não realizar cherry-pick para a branch principal.
- Não reescrever o histórico de outras branches.
- Não modificar worktrees utilizadas por outros agentes.
- Não executar deploy em servidores compartilhados.

Todos os commits e pushes relacionados ao Console 2.0 deverão permanecer na sua branch exclusiva.

A integração definitiva será realizada somente após aprovação do responsável pelo projeto.

## 2.3. Componentes protegidos

Não modificar:

- OpenSIPS.
- RTPengine.
- Luminor Transcoding Engine.
- Código C das engines.
- Node Agent.
- Management API em Go.
- Banco PostgreSQL e suas migrações.
- Motor de roteamento.
- CAC e gerenciamento de quotas.
- CDR Spool.
- Coletor SIP Ladder.
- Serviços systemd.
- Instalador principal.
- Configurações de rede e firewall.
- Infraestrutura Prometheus.
- Pipelines de homologação das engines.

Caso uma funcionalidade frontend necessite de uma alteração nesses componentes, registre a necessidade como dependência externa.

Não implemente a alteração backend por conta própria.

## 2.4. Isolamento dentro do frontend

Os agentes principais também estão desenvolvendo páginas e integrações em `apps/web-console`.

Evite alterações prematuras em arquivos compartilhados de alta concorrência.

Estabeleça inicialmente uma área isolada, preferencialmente:

```text
apps/web-console/console-v2/
```

Avalie a estrutura real do repositório e defina um entrypoint de desenvolvimento independente.

O ambiente Console 2.0 deverá:

- Possuir configuração de preview isolada.
- Utilizar os componentes e contratos existentes sempre que possível.
- Possuir estilos próprios e escopados.
- Não alterar o comportamento do entrypoint atual.
- Não substituir a build utilizada pela versão Alpha.
- Não introduzir dependências globais desnecessárias.
- Permitir testes sem conexão com a infraestrutura principal.

O objetivo é preparar uma evolução do frontend existente, e não manter permanentemente dois produtos administrativos.

## 2.5. Documentação exclusiva

Para evitar conflitos com os agentes principais, não altere continuamente os documentos globais de status e planejamento.

Crie uma área de documentação própria:

```text
docs/development/console-v2/
  MASTER_DEVELOPMENT_PLAN.md
  PROJECT_STATUS.md
  TEST_MATRIX.md
  DESIGN_SYSTEM.md
  API_CONTRACTS.md
  INTEGRATION_PLAN.md
  CHANGELOG.md
```

Mantenha o status dessa frente exclusivamente nesses documentos até a futura integração.

---

# 3. AUDITORIA INICIAL

Antes de desenvolver novas telas, analise:

- `AGENTS.md`.
- `MASTER_DEVELOPMENT_PLAN.md.txt`.
- `PROJECT_STATUS.md`.
- `DEVELOPMENT_PLAN.md`.
- `TEST_MATRIX.md`.
- `docs/development/quality-first.md`.
- `apps/web-console/README.md`.
- Estrutura completa de `apps/web-console`.

Identifique:

- Telas existentes.
- Componentes reutilizáveis.
- Componentes em desenvolvimento.
- Contratos das APIs.
- Permissões administrativas.
- Mecanismo de autenticação.
- Gerenciamento de sessão.
- Estilos.
- Estratégia de atualização de métricas.
- Testes existentes.
- Dependências.
- Limitações de design e usabilidade.

Crie uma matriz com:

| Funcionalidade | Implementação atual | Nova interface | Dependência | Status |
|---|---|---|---|---|

Classifique cada funcionalidade como:

- Reutilização direta.
- Evolução visual.
- Refatoração frontend.
- Nova interface.
- Dependência backend.
- Fora do escopo.

Não reimplemente funcionalidades que já existem sem justificativa.

---

# 4. STACK TECNOLÓGICA

Preserve inicialmente a stack atual:

| Tecnologia | Responsabilidade |
|---|---|
| React | Interface gráfica |
| TypeScript | Tipagem e organização |
| Vite | Build e desenvolvimento |
| CSS | Estilização e Design System |
| Playwright | Testes automatizados |
| Management API Go | Fonte dos dados existentes |

Não migrar para Next.js ou outras arquiteturas que introduzam servidores adicionais.

O console deverá continuar operando como aplicação estática, servida pela Management API existente.

Node.js continua sendo uma dependência de desenvolvimento e build, não um requisito operacional do servidor SBC.

Verifique as versões atuais pelo `package.json` e pelo lockfile.

Preserve as dependências existentes.

Qualquer biblioteca adicional deverá ser:

- Tecnicamente justificada.
- Compatível com a distribuição estática.
- Avaliada quanto à licença.
- Avaliada quanto ao tamanho do bundle.
- Aprovada pelos testes.

Não introduza serviços externos de CDN, analytics ou telemetria de usuários.

---

# 5. IDENTIDADE VISUAL LUMINOR

Desenvolver uma linguagem visual própria para um produto enterprise de telecomunicações.

Referências conceituais:

- Interfaces de Network Operations Center.
- Plataformas modernas de observabilidade.
- Consoles de administração de infraestrutura.
- Aplicações de monitoramento de redes.

Não reproduzir interfaces proprietárias existentes.

## 5.1. Direção visual

Adotar:

- Visual profissional e tecnológico.
- Hierarquia clara de informações.
- Alta legibilidade.
- Espaçamento consistente.
- Densidade adequada para operadores.
- Ícones discretos.
- Gráficos objetivos.
- Uso funcional das cores.
- Navegação previsível.

Evitar:

- Excesso de efeitos visuais.
- Animações pesadas.
- Gradientes decorativos excessivos.
- Textos redundantes.
- Elementos meramente decorativos.
- Dashboards visualmente carregados.
- Interações que escondam dados importantes.

## 5.2. Temas

Implementar:

- Dark Mode.
- Light Mode.
- Preferência automática do sistema.
- Preferência manual persistida localmente.

A persistência deve conter apenas configurações visuais não sensíveis.

Nunca armazenar tokens de autenticação, credenciais ou informações de sessão no localStorage.

Preserve o mecanismo de autenticação existente.

## 5.3. Cores operacionais

| Estado | Cor |
|---|---|
| Healthy / Success | Verde |
| Degraded / Warning | Amarelo ou laranja |
| Unavailable / Error | Vermelho |
| Unknown | Cinza |
| Informação | Azul |
| Luminor Optimized | Verde-esmeralda ou ciano |

Não depender exclusivamente de cores.

Todos os estados deverão possuir texto, símbolos apropriados e identificação acessível.

---

# 6. DESIGN SYSTEM

Criar componentes reutilizáveis para todo o Console 2.0.

## Componentes básicos

- Buttons.
- Inputs.
- Selects.
- Dropdowns.
- Checkboxes.
- Toggles.
- Tabs.
- Tooltips.
- Modals.
- Drawers.
- Dialogs de confirmação.
- Toasts.
- Breadcrumbs.
- Pagination.
- Date Range Picker.

## Componentes operacionais

- Metric Card.
- Health Status.
- Service Status.
- Resource Gauge.
- Capacity Indicator.
- Session Counter.
- Interface Status.
- Code Editor.
- SIP Message Viewer.
- Timeline.
- Event Viewer.
- Revision Diff.
- Alert Card.
- Data Table.
- Empty State.
- Error State.
- Loading Skeleton.
- Stale Data Indicator.

Todos os componentes deverão possuir estados:

- Loading.
- Success.
- Empty.
- Error.
- Disabled.
- Unauthorized, quando aplicável.
- Unavailable, quando aplicável.

Utilize design tokens para cores, tipografia, espaçamento, bordas e estados.

Documente os componentes em `DESIGN_SYSTEM.md`.

---

# 7. ARQUITETURA DE NAVEGAÇÃO

Organizar a interface em grupos operacionais.

A estrutura conceitual do menu deverá ser:

```text
OVERVIEW
  Dashboard

CONFIGURATION
  Network
  SIP Listeners
  SIP Trunks
  IP Groups
  Media Profiles
  Routing Manager
  Number Manipulation
  Header Manipulation

MONITORING
  Active Calls
  Call Records
  Call Intelligence
  SIP Ladder
  Health Intelligence
  Media & Transcoding
  System Resources

ADMINISTRATION
  Configuration History
  Backup & Restore
  Users & Permissions
  Audit Logs
  Settings

SUPPORT
  Diagnostics
  Documentation
```

A navegação final deve respeitar as funcionalidades efetivamente suportadas pelo backend.

Páginas ainda indisponíveis não deverão ser apresentadas como funcionalidades operacionais.

Protótipos de páginas futuras podem existir no ambiente isolado de desenvolvimento, com identificação explícita.

## Layout principal

Criar:

- Menu lateral recolhível.
- Área principal responsiva.
- Breadcrumbs.
- Indicador de ambiente.
- Informações do Node.
- Estado geral do SBC.
- Identificação do usuário.
- Acesso rápido às configurações.
- Seletor de idioma, somente quando suportado.

Adotar português brasileiro como idioma inicial e preparar o frontend para futura internacionalização.

---

# 8. DASHBOARD OPERACIONAL

Desenvolver um dashboard principal voltado à operação do SBC.

## 8.1. Indicadores

Apresentar, conforme disponibilidade real das APIs:

- Chamadas ativas.
- Sessões de mídia.
- CPS.
- Chamadas completadas.
- Chamadas rejeitadas.
- Taxa de sucesso.
- ASR.
- ACD.
- PDD.
- CPU.
- Memória.
- Disco.
- Utilização de quotas.
- Utilização de transcoding.
- Estado dos serviços.
- Incidentes recentes.

As definições e fontes das métricas precisam estar documentadas.

Não apresentar valores fictícios em produção.

Não confundir quantidade de sessões RTP com quantidade de chamadas lógicas.

Se a API retornar uma contagem limitada, apresentar a informação como parcial.

Se a fonte não existir, apresentar a informação como indisponível.

## 8.2. Gráficos

Implementar componentes reutilizáveis para:

- Chamadas simultâneas.
- CPS ao longo do tempo.
- Respostas SIP por categoria.
- Distribuição dos codecs.
- Modos de processamento de mídia.
- Utilização de CPU.
- Memória.
- Recursos de transcoding.
- Histórico de disponibilidade.

Exibir apenas gráficos que possuam fonte de dados compatível.

## 8.3. Status operacional

Apresentar os componentes:

- OpenSIPS.
- RTPengine.
- RC.2 Standard.
- RC.2 Luminor Optimized.
- Node Agent.
- Management API.
- PostgreSQL, quando observável.

Distinguir estado do processo, disponibilidade funcional, idade da medição e falhas de coleta.

Reutilizar os contratos atuais do Health Intelligence.

Não desenvolver um segundo sistema de monitoramento.

---

# 9. INTERFACE DE REDE E SIP TRUNKS

## 9.1. Network

Criar uma interface clara para visualizar:

- Interfaces físicas.
- Interfaces virtuais.
- VLANs, quando disponíveis.
- IPs locais.
- Endereçamento IPv4 e IPv6 suportado.
- SIP listeners.
- Portas.
- Transportes.
- Informações de NAT.

Separar informações de configuração das informações observadas no sistema.

Não modificar diretamente as configurações Linux.

Utilizar exclusivamente as operações suportadas pelas APIs existentes.

## 9.2. SIP Trunks

Desenvolver uma tela profissional de gerenciamento de trunks.

Disponibilizar:

- Pesquisa.
- Filtros.
- Ordenação.
- Lista de trunks.
- Tipo de ingress ou egress.
- Estado operacional.
- Endereços de origem e destino.
- Portas.
- Transporte SIP.
- Perfis de mídia.
- Regras de autenticação.
- Configurações de NAT.
- Limites de sessões e CPS.
- Informações de utilização, quando disponíveis.

Implementar formulários claros com:

- Validação de campos.
- Ajuda contextual.
- Erros de validação da API.
- Agrupamento de parâmetros.
- Confirmação antes de operações críticas.

Não exibir senhas existentes nem registrar segredos no console do navegador.

---

# 10. ROUTING MANAGER 2.0

Evoluir a apresentação visual do Routing Manager existente.

Preservar integralmente:

- Modelo de configuração.
- Compilador de rotas.
- Simulador.
- Expressões POSIX ERE.
- Semântica das regras.
- Retry e fallback.
- Versionamento.
- Validação.
- Publicação e rollback existentes.

## 10.1. Editor de rotas

Organizar a configuração em conjuntos:

- Identificação.
- Trunk de entrada.
- Condições de origem.
- Condições de destino.
- Manipulação numérica.
- Seleção de grupos.
- Prioridades.
- Destinos.
- Limites.
- Políticas de retry.
- Política de mídia.

Permitir alternar entre uma visualização simplificada e a visualização avançada das opções já suportadas.

## 10.2. Visualização gráfica

Desenvolver uma representação visual da lógica de roteamento.

Exemplo:

```text
Trunk de entrada
        |
Manipulação numérica
        |
Avaliação de condições
        |
Route Group
        |
   +----+----+
   |         |
Rota A    Rota B
Primária  Fallback
```

Inicialmente, a visualização gráfica deverá ser somente leitura, derivada dos contratos existentes.

A edição visual poderá ser adicionada posteriormente, desde que preserve integralmente a semântica da configuração.

Não criar um motor de roteamento paralelo no frontend.

## 10.3. Simulador

Evoluir a apresentação do simulador existente.

Exibir:

- Entrada original.
- Transformações.
- Expressões avaliadas.
- Correspondências.
- Rotas descartadas.
- Destino resultante.
- Perfil de mídia.
- Configuração da engine.

Diferenciar explicitamente uma simulação de uma decisão observada em uma chamada real.

Não confundir o Routing Simulator com o Routing Trace do Call Intelligence.

---

# 11. MEDIA PROFILES & TRANSCODING

Desenvolver uma interface específica para configuração e observação de mídia.

Apresentar os modos efetivamente suportados:

- Bridge.
- Pass-through.
- Transcoding.
- Outros modos definidos pelo projeto.

## Perfis de mídia

Exibir:

- Codecs permitidos.
- Ordem de preferência.
- Transporte de mídia.
- DTMF.
- NAT.
- Modo operacional.
- Engine selecionada.
- Quotas.
- Configuração de mídia suportada.

## Luminor Transcoding Engine

Criar uma visualização que diferencie:

- Standard.
- Luminor Optimized.

Para cada engine, apresentar, conforme disponibilidade:

- Versão.
- Estado.
- Biblioteca verificada.
- Disponibilidade NG.
- Sessões.
- Workers.
- Quotas.
- Latência por frame.
- Indicadores de saturação.
- Histórico operacional.

Não inventar métricas que ainda não são disponibilizadas pela engine.

Não alterar os algoritmos de transcoding ou suas políticas de seleção.

---

# 12. CALL INTELLIGENCE — INTEGRAÇÃO VISUAL

O Call Intelligence está sendo desenvolvido na frente principal.

Não competir com a implementação funcional existente.

Criar componentes visuais reutilizáveis que possam ser aplicados à tela quando os contratos estiverem disponíveis.

A experiência de investigação deverá contemplar:

- Overview.
- SIP Ladder.
- Routing Trace.
- Media & Quality.
- Transcoding.
- Resources.
- Event Timeline.

## Requisitos visuais

- Identificação clara da chamada.
- Navegação entre tentativas.
- Destaque de falhas.
- Comparação entre destinos.
- Representação temporal.
- Filtros de eventos.
- Estado indisponível para dados ausentes.
- Legibilidade de mensagens SIP.
- Navegação entre CDR e detalhes da chamada.

Não substituir os componentes funcionais que estejam sendo implementados por outros agentes.

Quando a versão de integração estiver disponível, adaptar os componentes visuais existentes em vez de duplicar as funcionalidades.

---

# 13. HEALTH INTELLIGENCE — INTEGRAÇÃO VISUAL

Reutilizar os contratos de Health Intelligence desenvolvidos na frente principal.

Criar componentes para:

- Visão geral de saúde.
- Estado por serviço.
- Estado funcional.
- Estado do processo.
- Histórico.
- Transições.
- Reinicializações.
- Indisponibilidades.
- Informações desatualizadas.
- Lacunas de observação.
- Incidentes, quando suportados.

## Histórico de disponibilidade

Desenvolver uma linha do tempo por serviço.

Períodos:

- Última hora.
- Últimas 24 horas.
- Últimos 7 dias.
- Últimos 30 dias.

A visualização deve respeitar a retenção real do histórico.

Não preencher períodos sem observação com estados saudáveis.

Preservar Unknown quando não existirem evidências.

Não criar mecanismos próprios de classificação de saúde no frontend.

---

# 14. CONFIGURATION HISTORY

Evoluir a apresentação do histórico de configurações.

Incluir, conforme contratos disponíveis:

- Revisão.
- Autor.
- Data.
- Estado.
- Versão ativa.
- Versão anterior.
- Rascunho.
- Diferenças entre versões.
- Resultado da validação.
- Histórico de publicação.
- Rollback.

Desenvolver visualização de diferenças clara, com destaque para:

- Campos adicionados.
- Campos removidos.
- Campos alterados.

Utilizar os mecanismos de comparação e publicação já existentes.

Operações de rollback deverão exigir confirmação explícita.

Não modificar o executor de configuração.

---

# 15. SETUP WIZARD

Desenvolver um assistente visual de configuração inicial.

Objetivo: reduzir a complexidade da implantação para usuários que não são especialistas em OpenSIPS ou RTPengine.

Etapas:

1. Identificação do ambiente.
2. Identificação do Node.
3. Configuração administrativa.
4. Inventário de rede.
5. SIP listeners.
6. Trunk de entrada.
7. Trunks de saída.
8. Perfis de mídia.
9. Manipulação numérica.
10. Grupos de roteamento.
11. Validação.
12. Revisão.
13. Publicação, quando suportada.
14. Orientações de teste.

O assistente deve:

- Permitir retornar às etapas anteriores.
- Mostrar erros de validação no contexto correto.
- Preservar os dados do formulário durante a navegação.
- Apresentar um resumo antes da aplicação.
- Diferenciar configurações pendentes e ativas.
- Não publicar automaticamente.

Inicialmente, desenvolver o Wizard em modo rascunho e preview.

Se alguma etapa depender de uma API não disponível, registrar a necessidade no plano de integração.

Não executar comandos Linux ou operações administrativas diretamente pelo navegador.

---

# 16. RELATÓRIOS OPERACIONAIS

Desenvolver a apresentação de relatórios baseados nos dados existentes.

Possíveis relatórios:

- Volume de chamadas por período.
- Chamadas por trunk.
- Resultados por operadora.
- Causas de encerramento.
- Taxa de sucesso.
- Distribuição de respostas SIP.
- Consumo de recursos.
- Utilização de codecs.
- Disponibilidade operacional.
- Utilização das engines.

Implementar filtros e paginação.

Permitir exportação CSV somente quando a API e as políticas de segurança permitirem obter os dados necessários.

Não carregar volumes ilimitados de registros no navegador.

Não inventar resultados agregados a partir de consultas parcialmente paginadas.

---

# 17. CONTRATOS DE API E AMBIENTE DE MOCKS

Criar uma estratégia de desenvolvimento baseada em contratos.

Inventariar os endpoints existentes e documentar:

- Endpoint.
- Método.
- Payload.
- Resposta.
- Permissões.
- Paginação.
- Tratamento de erros.
- Campos opcionais.
- Estado de implementação.

Utilizar o cliente API atual sempre que possível.

## Mocks

Criar fixtures realistas para cenários de desenvolvimento e testes:

- Ambiente saudável.
- Ambiente degradado.
- Ambiente sem chamadas.
- Ambiente com alta utilização.
- Falha de OpenSIPS.
- Falha de RTPengine.
- Engine Optimized indisponível.
- Sessão expirada.
- Usuário sem permissão.
- Dados incompletos.
- Consulta paginada.
- Falha de comunicação.

Os mocks deverão existir apenas no ambiente de desenvolvimento e testes.

É proibido utilizar dados simulados como fallback silencioso na aplicação de produção.

---

# 18. SEGURANÇA

Preservar os mecanismos atuais de autenticação e autorização.

Requisitos:

- Login.
- Logout.
- TOTP quando disponível.
- Expiração de sessão.
- Tratamento de 401.
- Tratamento de 403.
- Respeito às permissões administrativas.
- Proteção de credenciais.
- Mascaramento de informações sensíveis.
- Tratamento seguro de conteúdo SIP e SDP.
- Prevenção de execução de conteúdo não confiável.

Os componentes não poderão confiar em restrições meramente visuais como substituição da autorização backend.

Não registrar:

- Tokens.
- Senhas.
- Credenciais SIP.
- Headers de autenticação.
- Dados sensíveis desnecessários.

Não introduzir novos mecanismos de autenticação sem alinhamento com a frente principal.

---

# 19. PERFORMANCE DO FRONTEND

A nova interface deverá ser eficiente mesmo em ambientes com grande quantidade de dados.

Implementar quando adequado:

- Paginação.
- Virtualização de tabelas.
- Lazy loading.
- Code splitting.
- Cancelamento de requisições obsoletas.
- Controle de frequência de polling.
- Reutilização de dados.
- Tratamento de reconexão.
- Renderização eficiente de gráficos.

Evitar:

- Atualizações excessivas da API.
- Loops de requisições.
- Carregamento integral de CDRs.
- Duplicação de coletores.
- Reprocessamento desnecessário de grandes objetos.
- Dependências excessivamente pesadas.
- Bloqueio da interface durante consultas.

Utilizar SSE ou outros mecanismos de atualização existentes quando apropriados.

Não criar novos canais de streaming no backend.

Antes e depois da evolução visual, medir em condições comparáveis:

- Tamanho dos arquivos estáticos.
- Tempo de carregamento.
- Tempo até interação.
- Consumo de memória.
- Frequência de consultas à API.
- Performance de tabelas.
- Performance de gráficos.
- Navegação entre telas.

Toda regressão relevante deverá ser investigada e documentada.

---

# 20. RESPONSIVIDADE E ACESSIBILIDADE

Priorizar o uso em estações de trabalho de operadores e administradores.

Validar as resoluções:

- 1366 × 768.
- 1920 × 1080.
- 2560 × 1440.
- Tablets.
- Dispositivos móveis para consultas operacionais compatíveis.

Garantir:

- Navegação por teclado.
- Foco visível.
- Contraste adequado.
- Labels de formulários.
- Mensagens de erro acessíveis.
- Identificação textual dos estados.
- Tabelas navegáveis.
- Ausência de sobreposições.
- Ausência de elementos cortados.

Utilizar WCAG 2.2 nível AA como referência de engenharia para os itens aplicáveis.

---

# 21. PLANO DE EXECUÇÃO POR FASES

## C0 — Auditoria e isolamento

- Criar branch e worktree.
- Registrar baseline.
- Inventariar frontend.
- Mapear contratos.
- Executar testes do console atual.
- Estabelecer preview independente.
- Criar documentação exclusiva.

## C1 — Design System

- Definir identidade visual.
- Criar tokens.
- Implementar temas.
- Criar componentes básicos.
- Criar componentes operacionais.
- Testar acessibilidade.

## C2 — Application Shell

- Layout principal.
- Menu lateral.
- Breadcrumbs.
- Navegação.
- Login visual.
- Estados globais.
- Responsividade.

## C3 — Dashboard operacional

- Indicadores.
- Gráficos.
- Recursos.
- Sessões.
- Saúde dos serviços.
- Estados de coleta.
- Integração com APIs disponíveis.

## C4 — Configuration Management

- Network.
- SIP Trunks.
- SIP Listeners.
- IP Groups.
- Media Profiles.
- Routing Manager.
- Manipulação numérica.
- Manipulação de cabeçalhos.

## C5 — Ferramentas operacionais

- Componentes de Call Intelligence.
- Componentes de Health Intelligence.
- CDR.
- SIP Ladder.
- Media & Transcoding.
- Active Calls.
- Configuration History.

## C6 — Experiência administrativa

- Setup Wizard.
- Relatórios.
- Configurações gerais.
- Ajuda contextual.
- Documentação integrada.
- Evolução visual das páginas administrativas existentes.

## C7 — Qualidade e consolidação

- Testes unitários quando aplicáveis.
- Testes Playwright.
- Testes visuais.
- Testes de responsividade.
- Testes de acessibilidade.
- Performance.
- Segurança frontend.
- Revisão dos contratos.
- Correções.

## C8 — Preparação da integração

- Comparar a branch do Console 2.0 com a versão atual do frontend principal.
- Identificar alterações realizadas por outros agentes.
- Mapear conflitos.
- Preparar mudanças de integração isoladas.
- Validar funcionalidades existentes.
- Documentar dependências.
- Preparar procedimento de rollback.
- Entregar candidato para aprovação.

Não realizar merge automaticamente.

---

# 22. TESTES OBRIGATÓRIOS

Preservar todos os testes funcionais existentes.

Adicionar regressões para:

1. Login válido.
2. Login inválido.
3. Autenticação TOTP.
4. Logout.
5. Expiração de sessão.
6. Usuário sem autorização.
7. Navegação.
8. Dark Mode.
9. Light Mode.
10. Dashboard.
11. Dados indisponíveis.
12. Métricas desatualizadas.
13. Consultas paginadas.
14. SIP Trunks.
15. Inventário de rede.
16. Routing Manager.
17. Simulação de roteamento.
18. Perfis de mídia.
19. Histórico de revisões.
20. Confirmação de rollback.
21. Call Intelligence.
22. SIP Ladder.
23. Health Intelligence.
24. Setup Wizard.
25. Formulários inválidos.
26. Redimensionamento de tela.
27. Falha na Management API.
28. Tratamento de conteúdo SIP não confiável.
29. Navegação por teclado.
30. Ausência de vazamento de credenciais.

Separar claramente:

- Testes com fixtures.
- Testes de contratos.
- Testes com backend real.
- Testes de homologação integrada.

Não considerar testes simulados equivalentes a validação de telefonia real.

---

# 23. REGRAS PARA SINCRONIZAÇÃO COM A BRANCH PRINCIPAL

Durante o desenvolvimento, a frente principal continuará publicando alterações.

Realizar periodicamente uma avaliação de divergência.

Utilizar referências remotas e comparações Git sem modificar as worktrees dos outros agentes.

Ao atualizar o baseline do Console 2.0:

1. Criar checkpoint.
2. Identificar mudanças relevantes no frontend principal.
3. Verificar contratos alterados.
4. Resolver conflitos somente na própria worktree.
5. Preservar as funcionalidades implementadas pelos agentes principais.
6. Executar regressões.
7. Registrar o novo baseline.

Não utilizar merges automáticos indiscriminados.

Não descartar funcionalidades novas para resolver conflitos visuais.

Não reescrever commits publicados.

Quando a integração depender de uma decisão arquitetural, registrar a pendência e solicitar avaliação do responsável pelo projeto.

---

# 24. QUALITY FIRST E ORGANIZAÇÃO DE AGENTES

Aplicar a metodologia Quality First existente no repositório.

O agente principal será o Lead Frontend Architect.

Caso utilize subagentes, distribuir somente trabalhos independentes, com responsabilidade clara por arquivos e componentes.

Especialidades recomendadas:

- UI/UX e Design System.
- React e componentes operacionais.
- Testes e qualidade frontend.
- Integração de contratos existentes.

Respeitar o limite de agentes definido no `AGENTS.md`.

Não delegar atividades que interfiram nas frentes principais do projeto.

A qualidade do código é prioridade superior à velocidade de desenvolvimento.

Cada etapa deverá incluir:

- Implementação.
- Revisão.
- Build.
- Testes.
- Atualização da documentação exclusiva.
- Commit pequeno e rastreável.

Não declarar uma fase concluída enquanto houver falhas bloqueantes.

---

# 25. CRITÉRIOS DE CONCLUSÃO

O Console 2.0 será considerado pronto para integração quando:

- A identidade visual estiver consolidada.
- O Design System estiver documentado.
- Os temas estiverem funcionais.
- O layout estiver responsivo.
- O dashboard estiver integrado aos contratos disponíveis.
- As telas existentes tiverem evolução visual consistente.
- As funcionalidades atuais estiverem preservadas.
- O mecanismo de autenticação permanecer seguro.
- Os testes anteriores continuarem aprovados.
- Os novos testes estiverem aprovados.
- Os benchmarks frontend estiverem documentados.
- A build continuar estática.
- Nenhuma alteração proibida tiver sido realizada.
- Nenhuma branch principal tiver sido modificada.
- As dependências externas estiverem identificadas.
- O plano de integração estiver concluído.
- O procedimento de rollback estiver documentado.

Funcionalidades bloqueadas por APIs ainda em desenvolvimento deverão permanecer claramente identificadas.

Não declarar como concluída uma integração que dependa exclusivamente de mocks.

---

# 26. ENTREGÁVEIS FINAIS

Ao concluir, disponibilizar na branch exclusiva:

1. Código-fonte do Console 2.0.
2. Design System.
3. Interface administrativa evoluída.
4. Dashboard operacional.
5. Componentes reutilizáveis.
6. Preview independente.
7. Testes automatizados.
8. Documentação de arquitetura frontend.
9. Matriz de funcionalidades.
10. Matriz de testes.
11. Benchmark frontend.
12. Capturas das principais telas.
13. Relatório de dependências backend.
14. Plano de integração.
15. Procedimento de rollback.
16. Relatório executivo de conclusão.

Apresentar também:

- Commits realizados.
- Arquivos alterados.
- Funcionalidades concluídas.
- Funcionalidades bloqueadas.
- Testes executados.
- Resultados reais.
- Riscos identificados.
- Próximos passos.

---

# 27. INSTRUÇÃO FINAL

Inicie imediatamente pela fase C0.

Execute as fases seguintes de maneira progressiva e independente, preservando a estabilidade do projeto principal.

Não amplie o escopo para desenvolvimento das engines, backend, APIs ou banco de dados.

Não interrompa o trabalho dos agentes principais.

Não utilize os servidores de homologação sem autorização e coordenação.

Mantenha todo o desenvolvimento e publicação na branch:

`feature/luminor-sbc-console-v2`

Ao finalizar, entregue um Console 2.0 funcional dentro dos contratos disponíveis, profissional, testado e preparado para integração controlada à versão principal.

A decisão de integração final pertence ao responsável pelo projeto.