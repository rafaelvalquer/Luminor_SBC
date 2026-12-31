# Design System do Console 2.0

O shell operacional usa navegação grafite, ícones SVG locais, seleção azul e busca por Ctrl+K. O token `--control-line` distingue os contornos interativos das linhas de tabela. A busca e os atalhos respeitam os grupos de acesso. Veja as [capturas](CAPTURAS.md).

O layout prioriza leitura de estados operacionais e mudança rápida de contexto. O tema da estação será o padrão. A escolha manual persistirá somente a preferência visual. Os estados terão rótulos e cores semânticas, com componentes nativos para formulários, navegação e foco sempre que suportarem a interação.

A implementação sob `.console-v2` usa as famílias `--canvas`, `--surface`, `--line`, `--ink` e `--muted` para layout. `--accent` marca seleção e ações. `--success`, `--warning`, `--danger` e `--info` têm superfícies próprias e aparecem com rótulos textuais. As fontes locais são Segoe UI, a fonte do sistema e Cascadia Mono ou Consolas para código. As escalas de espaço, raio, sombra e foco são centralizadas em `design/tokens.css`.

| Área | Componentes | Comportamento |
| --- | --- | --- |
| Entrada | `Button`, `Field`, `Select`, `Check`, `DateRange` | Controles nativos com tipos, labels, ajuda, erro associado, desabilitação e estado ocupado. |
| Navegação | `Tabs`, `Dropdown`, `Breadcrumbs`, `Pagination`, `Tooltip` | Abas com setas, Home e End, paginação sem pressupor total, menu nativo e descrição de ajuda. |
| Diálogos | `Modal`, drawer e `Confirm` | Diálogo nativo, Escape, foco no cancelamento de operação crítica e retorno ao acionador. |
| Operação | `Panel`, `MetricCard`, `HealthStatus`, `Status`, `Gauge`, `Stale`, `Notice` | Estados com texto, valores com unidades, cores semânticas, medidas desatualizadas e mensagens anunciadas. Indicadores de sessão, capacidade e interface combinam os mesmos elementos. |
| Coleções | `DataTable`, `Timeline`, `ResourceState` | Tabela com cabeçalhos, eventos datados e estados de loading, vazio, erro, acesso restrito e fonte indisponível. |
| Inspeção | `CodeEditor`, `SIPMessage`, `Diff` | Código exibido como texto e credenciais SIP mascaradas. A comparação de revisões pode reutilizar o módulo funcional do Alpha. |

A galeria `design.html` tem amostras explícitas de desenvolvimento. O bundle de produção é gerado a partir de `index.html`. O Playwright verificou fundo e texto com contraste mínimo 4,5:1 nos pares selecionados, comportamento com 390 px, teclado, tema e conteúdo SIP textual. A conformidade completa com WCAG 2.2 AA depende da verificação de cada tela e interação final. [WCAG 2.2](https://www.w3.org/TR/WCAG22/)
