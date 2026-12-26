# Estado da pesquisa 3.0

P0 e P1 seguem em paralelo em worktrees isolados. O checkpoint publicado bae6fb3 corrigiu argumentos inalcançáveis e qualificou o RTPengine 12.5.1.31 no Ryzen. A matriz de três blocos Bridge c1000 em perf-epoll-codex usa esse gerador. O commit a19c3f5 prepara confirmação ABBA e valida a proveniência de perf e PCAP. A missão não tem candidato homologado.

## P0.2 · Replay de sensibilidade

Usando a seleção histórica por concorrência média ≥90%, a CPU sustentada e o quantil de Student pelos graus de liberdade reais, o replay reproduziu os valores da auditoria.

| Série | Pares permissivos | Delta sustentado | IC95% | Pares estritos |
| --- | ---: | ---: | --- | ---: |
| Hostinger c1000 | 11/12 | −3,27% | [−8,12%, +1,57%] | 0/12 |
| Hostinger c2000 | 4/4 | +0,95% | [−3,66%, +5,56%] | 0/4 |
| Ryzen c1000 | 4/4 | +1,24% | [−3,24%, +5,73%] | 3/4 |

O replay permissivo em system_full reproduziu −3,87%, −7,59% e −0,01%. O replay estrito Ryzen exclui o FAIL original e retorna +1,09% com IC95% [−7,43%, +9,61%]. O quarto par é o reteste do primeiro. Todos os resultados permanecem INCONCLUSIVE.

## Continuidade das referências

A branch research/perf-rtp-fastpath avançou em paralelo de bae6fb3 para 03ada51d. Os commits ffe6c0ec, d85cc9ad e 03ada51d registram e publicam as 30 rodadas recuperadas do OpenCode, com seus dados brutos. Esses dados permanecem INVALIDATED para comparar topologias, pois antecedem a correção do executor. O checkpoint independente a19c3f5 integra esta branch 3.0. O fast-forward sobre 03ada51d foi recusado pelo Git e as duas linhas foram preservadas.

A matriz corrigida mantém o diretório expoll-codex-matrix e o checkpoint de início bae6fb3. O comando docker logs luminor-expoll-codex-matrix acompanha a ordem efetiva. O gerador congelado aplica teto de 20 MiB ao PCAP RTP. Em c1000, um result.json pode registrar o hash de uma captura RTP que excedeu o teto e foi removida. A branch 3.0 preserva a captura quando solicitada. As medições de ptime existentes continuam registradas no resumo decodificado.
