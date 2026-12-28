# Benchmark do frontend

Medição em Windows, Node 22.17.0 e Chrome 158, viewport 1366 × 900. O script `tools/measure.cjs` serviu os dois bundles por HTTP local com a mesma política de conteúdo e respostas sintéticas. Sete aberturas alternadas por build usaram contextos limpos no mesmo Chromium. O Alpha de `5d2efb1` foi compilado com Routing Manager opt-in e publicação desligada. A edição do Console 2.0 também manteve publicação desligada.

| Métrica | Alpha | Console 2.0 |
| --- | ---: | ---: |
| Bundle estático completo | 289.060 bytes | 352.421 bytes |
| Soma gzip dos arquivos | 87.011 bytes | 112.012 bytes |
| Recursos iniciais do login sem compressão HTTP | 288.600 bytes | 243.812 bytes |
| Campo do login visível, mediana | 1.001,3 ms | 995,1 ms |
| `domInteractive`, mediana | 931,6 ms | 929,8 ms |
| Primeira pintura de conteúdo, mediana | 1.008 ms | 1.004 ms |
| Heap JavaScript reportado pelo Chrome, mediana | 3.834.012 bytes | 3.828.934 bytes |

O total estático cresceu 22% com as novas áreas. A primeira carga do login recebeu 15,5% menos bytes de recursos por carregar módulos de configuração e monitoramento quando visitados. A distância entre as medianas de tempo é pequena nesta bancada e não estabelece ganho de latência em produção.

Com as fixtures de operação, o gráfico SIP ficou visível em 152,5 ms desde o clique no login. A primeira abertura da tabela de trunks levou 846,9 ms desde a navegação. Antes do primeiro ciclo periódico foram registradas seis requisições no fluxo de login e dashboard, uma para login e uma para cada fonte de status, saúde, mídia, SIP e recursos Linux. O teste de navegação comprovou a interrupção da coleta do dashboard ao trocar de tela. As medições caracterizam o cenário de navegador descrito.

O relatório detalhado está em [evidências de benchmark](evidence/benchmark.json). SHA-256 `2dce9eb7505db524ff43cce6586153bf1151a581fb82ebb3e6a09da8bc9ea9d2`.
