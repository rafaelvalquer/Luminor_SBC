# Console 2.0 para operação do SBC

## Diagnóstico da revisão 2273f352

A branch de benchmark aberta inicialmente em `3dc39222` só continha o Alpha. A feature já tem o Console 2.0 integrado. O pacote npm compartilhado ainda se identifica como `0.1.0-alpha`. A documentação inicial de uma prévia separada descreve uma etapa anterior. As provas instaladas em `97215e6d` e `66e10c64` no [relatório de qualificação](../../installation/v0.1.0-qualification-report.md) pertencem às respectivas composições.

| Área e testes Playwright | Contrato sob /api/v1 e componentes reutilizados | Limites observados antes da mudança |
| --- | --- | --- |
| Sessão, prévia e design | auth/login, auth/logout, system/status, api.ts, resources.tsx, theme, controles e PageBoundary | Sessão em memória, TOTP e logout já implementados. O cabeçalho sempre dizia “Prévia” e “Nó local”. O menu repetia símbolos e redirecionava links restritos em silêncio. |
| Dashboard | system/metrics, sip/metrics, media/metrics, media/sessions, system/health/history, useSample | Intervalo de 15 s, até 12 amostras, pausa em segundo plano e fallback de sessões. Faltavam horário e sinalização consistente de falhas. Nenhuma contagem confiável de chamadas lógicas ativas. |
| Monitoramento | call-intelligence/calls, detail, routing, media, media/rtcp, incidents, SIP Ladder, Health Intelligence, media/metrics/stream, media/transcoding/instances | Busca por período ou identidade. O CDR não fornece os dois números telefônicos. Mídia e incidentes sob demanda. A retenção, a cobertura e a permissão de sinalização limitam a investigação. |
| Configuração | network/interfaces, config/versions, config/drafts, routing/simulate-v2, Routing Manager e simuladores compartilhados | Inventário Linux e revisão são fontes distintas. Faltava visualizar o conjunto de rotas e alternativas. O cadastro não atesta a disponibilidade do trunk. |
| Captura | packet-captures, options, stop, download e DELETE por ID | Histórico a cada 2 s, permissões de administrador, parâmetros limitados pela API. Tabela extensa e confirmação de remoção sem identificar a captura. |
| Administração e histórico | users, roles, config/versions, validações, comparação e implantação. Relatórios usam a mesma busca paginada de chamadas | Assistente local e rascunhos não publicam automaticamente. Relatório usava hora local em consulta UTC e descrevia CSV como ausente apesar da exportação em Chamadas. |

O empacotador `installer/packages/build-alpha-admin-bundle.ps1` detecta a pasta V2 no commit, compila ambos os consoles com o lockfile compartilhado, gera o SBOM e inclui `web/`, `web-console-v2/` e `frontend.env`. O instalador confere o manifesto. O serviço lê o arquivo de ambiente e passa `--web-root` à Management API. O handler em `apps/management-api/web.go` aceita GET e HEAD para a raiz, index.html e arquivos diretamente sob assets. A CSP usa a mesma origem. A galeria de design fica fora da distribuição.

## Critérios de revisão

QG1 preserva API, autenticação e limites de coleta. QG2 e QG6 exigem zero, parcial, falha, 401, 403, controles por papel e ausência de credenciais persistentes. QG8 e QG9 cobrem TypeScript, builds, Playwright, teclado, larguras, temas e ausência de dependências novas. QG10 exige revisão independente e verificação dos arquivos servidos. QG3, QG4, QG5 de telefonia e QG7 ficam fora desta alteração de interface. A homologação instalada permanece separada.
