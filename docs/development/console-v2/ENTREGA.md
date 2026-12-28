# Relatório de entrega do Console 2.0

O bundle integrado da v0.1.0 serve o Console 2.0 pela Management API. O instalador escolhe a interface pelo manifesto do Alpha. Na candidata `5ffe50b0`, os 33 testes Playwright do Console 2.0 passaram no Quality First. Nas provas instaladas, o executor PCAP autorizou, capturou, auditou e entregou o arquivo pela API. Para instalar e operar o Console com as engines, consulte o [guia da distribuição Debian](../../installation/unified-debian13.md#administração-e-operação) e o [relatório da candidata](../../installation/v0.1.0-qualification-report.md#candidata-com-sip-ladder-portátil).

## Entrega inicial do Console 2.0

As fases C0–C8 deixaram um candidato estático para integração controlada. O desenvolvimento e a publicação ocorreram em `feature/luminor-sbc-console-v2`. O procedimento de ativação e de retorno ao Alpha está pronto para decisão do responsável pelo projeto. [Plano de integração e rollback](INTEGRATION_PLAN.md)

## Arquitetura e arquivos

| Área | Fonte e comportamento |
| --- | --- |
| Aplicação e preview | `apps/web-console/console-v2` tem entrypoint, configuração Vite, TypeScript e Playwright próprios. Build e preview usam diretórios e portas exclusivos e compartilham o lockfile do Alpha. |
| Shell e autenticação | `src/main.tsx`, `shell.tsx`, `session.tsx` e `page-boundary.tsx` na V2. O shell carrega áreas sob demanda e trata falha localizada. O cliente HTTP do Alpha mantém token em memória e usa a mesma origem da API. A API decide a autorização. |
| Interface operacional | `src/design` concentra tokens e componentes. `src/dashboard` lê as fontes autorizadas em intervalos limitados. `src/configuration`, `src/monitoring` e `src/admin` compõem módulos da V2 com componentes operacionais do Alpha. |
| Módulos reutilizados | `apps/web-console/src/routing-v2-manager.tsx` e `routing-v2-review.tsx` aceitam uma projeção opcional para ocultar campos sensíveis na V2. O valor padrão mantém a apresentação do Alpha. |
| Verificação e documentação | `apps/web-console/console-v2/tests` e `tools` contêm fixtures, verificações reais e medição. `docs/development/console-v2` contém o plano, as matrizes e as evidências. |

- [Código, preview e comandos de teste](../../../apps/web-console/console-v2/README.md)
- [Design System](DESIGN_SYSTEM.md)
- [Matriz de funcionalidades e checkpoints](PROJECT_STATUS.md)
- [Matriz de testes](TEST_MATRIX.md)
- [Contratos e dependências da API](API_CONTRACTS.md)
- [Benchmark](BENCHMARK.md) e [capturas](CAPTURAS.md)

## Funcionalidades e dependências

O candidato oferece temas claro e escuro, navegação responsiva e acessível por teclado, sessão e papéis, dashboard de saúde e recursos, inventário de rede, trunks, listeners, grupos IP, mídia, Routing Manager, simulação, Call Intelligence, SIP Ladder, histórico de saúde e revisões, assistente em rascunho, relatório CDR paginado, usuários e preferências. A disponibilidade temporal e os incidentes do dashboard aparecem se a API retorna `operations`.

Chamadas lógicas ativas, CPS, histórico agregado de ASR/ACD/PDD, utilização e qualidade por trunk, distribuição de codecs, quotas e latência por engine, armazenamento além do journal, exportação ampla, backup, restauração e trilha administrativa dependem dos contratos descritos na matriz. Passar dados paginados a uma visualização de totais produziria valores incompletos. A publicação guiada depende do fluxo de revisão e do executor. O pacote usa publicação desabilitada. TOTP e rollback com confirmação foram exercitados em fixtures. O caso de SIP Ladder que requer duas chamadas reais pertence à homologação de telefonia.

## Resultados e próximos passos

Passaram 28 testes Playwright do Console 2.0 e 31 do Alpha no baseline e na cópia de compatibilidade. A API real em contêiner offline verificou autenticação, ACL, revogação, inventário, compilação e simulação com os backends `5d2efb1`, `23607c9` e `678c8bc`. O build, o manifesto e o conteúdo do pacote foram verificados. O bundle completo passou de 289.060 para 352.421 bytes e os recursos iniciais do login passaram de 288.600 para 243.812 bytes na bancada de benchmark.

O principal risco de integração é a evolução da API e dos componentes compartilhados após `678c8bc`. O plano vincula a decisão ao commit alvo e à repetição das provas quando os contratos mudarem. O próximo passo externo é aprovar o alvo de integração e, quando autorizado, executar o procedimento de ativação com o artefato Alpha disponível para retorno.

## Commits

| Fase | Checkpoint |
| --- | --- |
| C0 | `87a6a14` |
| C1 | `95331c2` |
| C2 | `63db339` |
| C3 | `9a0698c` |
| C4 | `38e6c3a` |
| C5 | `8c48486` |
| C6 | `19a3189` |
| C7 | Veja o [checkpoint de consolidação](PROJECT_STATUS.md#c7--consolidação). |
| C8 | `ae3eacf`, seguido pelo registro da revalidação no alvo `678c8bc`. |
