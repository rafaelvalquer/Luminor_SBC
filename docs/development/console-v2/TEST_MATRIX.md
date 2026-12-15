# Matriz de testes do Console 2.0

| Fase | Caso | Ambiente | Evidência esperada | Estado |
| --- | --- | --- | --- | --- |
| C0 | Regressões do Alpha | Chrome 158, Node 22.17, Playwright em loopback, fixtures da API | 31 passaram com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=1`. Um caso de backend real depende do laboratório com duas chamadas | PASS fixtures |
| C0 | Preview independente | Vite em loopback | `tsc`, build estático em `console-v2/dist` e um smoke Chromium sem requisições à API | PASS |
| C1 | Temas e design system | Chrome 158, galeria local e preview estático | Quatro casos de tema, persistência visual, teclado e foco, contraste mínimo 4,5:1 nos pares verificados, viewport de 390 px e mensagens SIP textuais com credenciais mascaradas | PASS |
| C2 | Autenticação e shell | Chrome 158, fixtures da API | Cinco casos novos. Login válido e inválido, TOTP, logout, expiração, 401/403, credenciais em memória, navegação por teclado e cinco viewports | PASS fixtures |
| C3 | Dashboard | Chrome 158, fixtures JSON e Prometheus | Três casos novos. Mídia distinta de chamadas, CPU de 25% por delta, lacuna de saúde, contagem parcial, falha após amostra, permissões e interrupção ao sair | PASS fixtures |
| C4 | Configuração | Chrome 158, fixtures da API | Quatro casos novos. IPv4/IPv6 observados, revisão de trunk, proteção de referências sensíveis, rascunho com revisão explícita, IP Groups, listeners, diagrama e prévia HMR | PASS fixtures |
| C5 | Monitoramento e histórico | Chrome 158, fixtures e deploy opt-in simulado | Cinco casos novos. Cursor e tentativa do CDR, parcialidade e retenção da captura SIP, lacunas de saúde, validação e diff, confirmação e geração ativa do rollback | PASS fixtures |
| C6 | Experiência administrativa | Chrome 158, fixtures da API | Três casos novos. Assistente com 14 etapas e preservação local, relatório UTC paginado, criação de usuário com confirmação e ausência de senha no armazenamento | PASS fixtures |
| C7 | Consolidação | Chromium 158 local e contêiner offline com PostgreSQL 17.12 | 28 testes Console 2.0, 31 Alpha, build estática, login e ACL reais, simulações legada e A/B, revogação, galeria ausente, revisão independente, capturas e benchmark | PASS para o candidato administrativo |
| C8 | Integração e rollback | Worktree Console 2.0 | Comparação com baseline atual, teste do artefato, rollback documentado | Pendente |
