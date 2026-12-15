# Matriz de testes do Console 2.0

| Fase | Caso | Ambiente | Evidência esperada | Estado |
| --- | --- | --- | --- | --- |
| C0 | Regressões do Alpha | Chrome 158, Node 22.17, Playwright em loopback, fixtures da API | 31 passaram com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=1`. Um caso de backend real depende do laboratório com duas chamadas | PASS fixtures |
| C0 | Preview independente | Vite em loopback | `tsc`, build estático em `console-v2/dist` e um smoke Chromium sem requisições à API | PASS |
| C1 | Temas e design system | Chrome 158, galeria local e preview estático | Quatro casos de tema, persistência visual, teclado e foco, contraste mínimo 4,5:1 nos pares verificados, viewport de 390 px e mensagens SIP textuais com credenciais mascaradas | PASS |
| C2 | Autenticação e shell | Fixtures | Login válido e inválido, TOTP, logout, expiração, 401/403, navegação e viewport | Pendente |
| C3 | Dashboard | Fixtures e contrato | Dados presentes, ausentes, parciais e desatualizados. Requisições abortadas na navegação | Pendente |
| C4 | Configuração | Fixtures e contrato | Rede, revisões, trunks e perfis observáveis, simulador e Routing Manager | Pendente |
| C5 | Monitoramento | Fixtures e contrato | Cursor, mensagens SIP textuais, sinais de saúde e mídia. Separar cenários sem fonte | Pendente |
| C6 | Experiência administrativa | Fixtures | Assistente por etapas, campos inválidos, revisão e operações críticas com confirmação | Pendente |
| C7 | Consolidação | Navegador e backend local autorizado | Teclado, viewports, regressão visual, falhas da API, segurança e benchmark | Pendente |
| C8 | Integração e rollback | Worktree Console 2.0 | Comparação com baseline atual, teste do artefato, rollback documentado | Pendente |
