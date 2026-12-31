# Matriz de testes do Console 2.0

| Fase | Caso | Ambiente | Evidência esperada | Estado |
| --- | --- | --- | --- | --- |
| Operação | Navegação, coleta, investigação, configuração, administração e bundle | Chrome com fixtures e Chromium com API e PostgreSQL reais | [Resultados do commit 2887dc71 e cenários pendentes](operacao.md) | PASS local, telefonia pendente |
| C0 | Regressões do Alpha | Chrome 158, Node 22.17, Playwright em loopback, fixtures da API | 31 passaram com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=1`. Um caso de backend real depende do laboratório com duas chamadas | PASS fixtures |
| C0 | Preview independente | Vite em loopback | `tsc`, build estático em `console-v2/dist` e um smoke Chromium sem requisições à API | PASS |
| C1 | Temas e design system | Chrome 158, galeria local e preview estático | Quatro casos de tema, persistência visual, teclado e foco, contraste mínimo 4,5:1 nos pares verificados, viewport de 390 px e mensagens SIP textuais com credenciais mascaradas | PASS |
| C2 | Autenticação e shell | Chrome 158, fixtures da API | Cinco casos novos. Login válido e inválido, TOTP, logout, expiração, 401/403, credenciais em memória, navegação por teclado e cinco viewports | PASS fixtures |
| C3 | Dashboard | Chrome 158, fixtures JSON e Prometheus | Três casos novos. Mídia distinta de chamadas, CPU de 25% por delta, lacuna de saúde, contagem parcial, falha após amostra, permissões e interrupção ao sair | PASS fixtures |
| C4 | Configuração | Chrome 158, fixtures da API | Quatro casos novos. IPv4/IPv6 observados, revisão de trunk, proteção de referências sensíveis, rascunho com revisão explícita, IP Groups, listeners, diagrama e prévia HMR | PASS fixtures |
| C5 | Monitoramento e histórico | Chrome 158, fixtures e deploy opt-in simulado | Cinco casos novos. Cursor e tentativa do CDR, parcialidade e retenção da captura SIP, lacunas de saúde, validação e diff, confirmação e geração ativa do rollback | PASS fixtures |
| C6 | Experiência administrativa | Chrome 158, fixtures da API | Três casos novos. Assistente com 14 etapas e preservação local, relatório UTC paginado, criação de usuário com confirmação e ausência de senha no armazenamento | PASS fixtures |
| C7 | Consolidação | Chromium 158 local e contêiner offline com PostgreSQL 17.12 | 28 testes Console 2.0, 31 Alpha, build estática, login e ACL reais, simulações legada e A/B, revogação, galeria ausente, revisão independente, capturas e benchmark | PASS para o candidato administrativo |
| C8 | Compatibilidade frontend | Cópia descartável de `23607c9`, Chromium 158 e fixtures | TypeScript, build, 28 Console 2.0 e 31 Alpha aprovados. Caso Alpha de telefonia real reservado ao laboratório | PASS |
| C8 | Compatibilidade com backend e pacote | API e Node Agent de `23607c9`, PostgreSQL 17.12 e contêineres offline | Candidato da C7 e build da cópia passaram separadamente. Assets e CSP, login, inventário IPv4/IPv6, rascunhos compilados, simulação legada e A/B, ACL e revogação. Manifesto validado após extração do pacote | PASS |
| C8 | Revalidação após avanço remoto | API, Node Agent, compilador de trunks e migrações de `678c8bc`, PostgreSQL 17.12 e contêineres offline | Sem diferenças de frontend ou migrações em relação a `23607c9`. Ensaio real repetido com o pacote extraído e a build da cópia | PASS |
| C8 | Ativação e retorno | Procedimento para integração futura | Caminho estático anterior preservado no procedimento, com verificação de HTML, assets, CSP, login, ACL e logout após retorno | Documentado. Execução depende da decisão de integração |

## Evidências da comparação C8

Os relatórios JSON da execução local ficam em `.worktrees/console-v2-evidence`. SHA-256 de `C8-alpha-playwright.json` é `4eb0a2e99d717f4692f3bc5e4869327c0999866c76efcebd3499738414f40eee`. SHA-256 de `C8-console-v2-playwright.json` é `48b734a36fc4c23cbdef9a99ab7f9532024e8c17ac1ec74baab3d3942f15b772`. A extração do fonte de compatibilidade usou `git archive` de `23607c9`, SHA-256 `b9e473cebb36fe9da8a366f3c0e2b69f841de69cf1047672ee3d5ca5d67c6d67`. O manifesto estático acompanha o candidato. [Hashes dos arquivos entregues](evidence/candidate-SHA256SUMS)
