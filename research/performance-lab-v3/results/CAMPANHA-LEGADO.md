# Campanha de competição contra o legado

A campanha usa o SBC completo e quatro vCPUs do Ryzen. Os pontos obrigatórios são Bridge c2000/300 s, PCMA e PCMU c500/60 s, G.729 c500/60 s e transcoding Standard e Luminor c200/60 s, a 10 CAPS. A coleta inclui mídia e sinalização nas duas direções, CDR, inventário, CPU e memória. A variante de prioridade do CDR spool tem campanha própria.

## Referências históricas verificadas

Os seis resultados abaixo usam Ryzen em WSL2, kernel 6.6.87.2, CPUs SBC 16, 18, 20 e 22, gerador nas doze CPUs lógicas restantes da configuração histórica, SIPp com SHA-256 iniciado em `172f9e32`, ptime de 20 ms, 10 CAPS e captura RTP amostral de 1 s. O Bridge c2000 usa três shards e diálogo de 200 s. Os demais usam um shard e diálogo de 50 s no pass-through ou 20 s em transcoding. O Perfil F atual reserva quatro CPUs ao gerador, usa SIPp 3.7.9 com hash `d903da29`, inclui serviços administrativos e acrescenta captura contínua, relógio monotônico e CDR conciliado. Compare diretamente a oferta, a duração, o codec e o orçamento do SBC. Trate diferenças de CPU entre os perfis como observação histórica.

| Modalidade | Alvo / duração | Ativas médias | Concluídas | SBC CPU | RSS | SIP p99 | RTP p95 / p99 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Bridge PCMA | 2.000 / 300 s | 2.000,098 | 5.032 | 81,076% | 351,83 MiB | 58,664 ms | 6,585 / 10,288 ms |
| G.711 PCMA | 500 / 60 s | 500,289 | 1.112 | 36,953% | 224,64 MiB | 5,689 ms | 0,059 / 0,085 ms |
| G.711 PCMU | 500 / 60 s | 500,000 | 1.112 | 36,072% | 222,83 MiB | 8,373 ms | 0,053 / 0,072 ms |
| Pass-through G.729 | 500 / 60 s | 500,000 | 1.112 | 36,165% | 225,39 MiB | 3,842 ms | 0,074 / 0,206 ms |
| Transcoding Standard Reference | 200 / 60 s | 200,000 | 832 | 33,525% | 435,14 MiB | 8,930 ms | 48,305 / 58,283 ms |
| Transcoding Luminor Optimized | 200 / 60 s | 200,000 | 832 | 31,402% | 403,14 MiB | 7,384 ms | 49,016 / 60,524 ms |

Todos registraram zero sessões residuais. O Bridge histórico excede 5 ms no p99 RTP amostral. O Standard registrou um aviso interno de mídia do SIPp. O PCMA c500 aparece como Bridge no executor histórico e usa ancoragem PCMA/PT8 nas duas pernas, sem transcodificação. Standard e Luminor usaram PCMA ↔ G.729, com biblioteca Reference iniciada em `d710246a` e Optimized em `0e681d98`. [Relatório histórico](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/BENCHMARK_RESULTS.md)

### Resultados brutos do controle

| Modalidade | Arquivo | SHA-256 |
| --- | --- | --- |
| Bridge PCMA | [result.json](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results/ryzen/bridge/c2000/w300-r1/result.json) | `b0a3a75006f6de39c539fb19983ed820d29c0ab7294104dbac3b382f971e17fc` |
| G.711 PCMA | [result.json](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results/ryzen/bridge/c500/w60-explore1/result.json) | `fb73a30fc1cffa24c79d247a28ac14e0d2819fd6a51eaa107226911225493cac` |
| G.711 PCMU | [result.json](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results/ryzen/passthrough_g711/c500/w60-explore1/result.json) | `0d8d784715bfbe36712f8f842af547fda0f1b3ce32497cae546b1af86c4698cd` |
| Pass-through G.729 | [result.json](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results/ryzen/passthrough_g729/c500/w60-explore1/result.json) | `5a836e585b3216beb65d5691241b3e2f95d1529d70e36d9b4e38ef49d5611d53` |
| Standard Reference | [result.json](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results/qualification/rc2_standard_c200_w60/result.json) | `083fec77f711079b169ec1145b8004b024d7aca8234d0f4dedea3714b051b41a` |
| Luminor Optimized | [result.json](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results/qualification/rc2_luminor_c200_w60/result.json) | `fd2412c7eb0651829a4add219e3240e1908b758c0a94154c59c2e18829004dfc` |

## Campanha atual no SBC completo

O executor nativo aceita quatro shards SIPp para entregar 500 chamadas exatas, 125 por shard. A configuração de oito shards continua disponível para as medições já registradas. O comparador exige cobertura dos monitores até a drenagem e os replays de mídia, SIP/NG e CDR.

| Modalidade | Legado | Nova engine | Diferença de capacidade comprovada | CPU legado | CPU nova | Memória nova | Resultado |
| --- | ---: | --- | --- | ---: | --- | --- | --- |
| Bridge | 2.000 / 300 s | 2×2 e 4×1 em avaliação | — | 81,076% | — | — | O 4×1 histórico do Perfil F em c2000 foi inválido. O mesmo perfil excedeu 5 ms em c1000. O resultado de 2×2 em c2000 segue pendente. |
| G.711 PCMA | 500 / 60 s | 2×2, 500 / 60 s | 0 no ponto obrigatório | 36,953% | 21,424% | 352,71 MiB RSS | PASS RTP/SIP/CDR e drenagem. Sem prova RTCP nos recortes. |
| G.711 PCMU | 500 / 60 s | 2×2, 500 / 60 s | 0 no ponto obrigatório | 36,072% | 21,801% | 354,18 MiB RSS | PASS RTP/SIP/CDR e drenagem. Sem prova RTCP nos recortes. |
| Pass-through G.729 | 500 / 60 s | 4×1, 500 / 60 s | 0 no ponto obrigatório | 36,165% | 17,712% | 421,84 MiB RSS | PASS RTP/SIP/CDR e drenagem. Sem prova RTCP nos recortes. |
| Transcoding Standard | 200 / 60 s | Reference 1×4 | — | 33,525% | — | — | Primeira rodada inválida por perda do monitor. Segunda rodada inválida por dois recortes com chamada em drenagem. |
| Transcoding Luminor | 200 / 60 s | Optimized 1×4, 200 / 60 s | 0 no ponto obrigatório | 31,402% | 20,424% | 341,87 MiB RSS | PASS de RTP, tons, SIP, CDR e drenagem. Sem prova RTCP nos recortes. |

Os pares de G.729 em c624/300 s demonstram economia de CPU à mesma carga e preservam a decisão anterior. O gráfico documenta esse resultado separadamente da competição nos patamares históricos. [Comparação sustentada](CONSOLIDACAO-FINAL.md#g729-c624-por-cinco-minutos-no-ryzen)



## Reprodução dos perfis experimentais

Use o lançador nativo do Perfil F com `LUMINOR_NATIVE_SHARD_COUNT=4`, o SIPp selado, o rootfs descartável e os monitores Windows/WSL. Os cinco argumentos após o novo diretório de evidência são os seguintes.

| Cenário | Argumentos |
| --- | --- |
| Bridge 2×2 | `bridge 2000 300 2 10` |
| Bridge 4×1 | `bridge 2000 300 4 10` |
| G.711 PCMA 2×2 | `bridge 500 60 2 10` |
| G.711 PCMU 2×2 | `passthrough_g711 500 60 2 10` |
| G.729 4×1 | `passthrough_g729 500 60 4 10` |
| Standard | `standard 200 60 1 10` |
| Luminor | `luminor 200 60 1 10` |

Standard e Luminor usam o executor `8aa388c7` com `LUMINOR_NATIVE_RC2_ROOT` apontando à release interna verificada. O executor monta somente o ELF selecionado em modo somente leitura e verifica seu hash no processo. Ambos usam o mesmo encoder da fixture G.729. A auditoria compara a negociação nos dois lados, os contadores DELETE, a continuidade RTP e os tons decodificados. O comparador `audit_docker_pair.py --codec-variants` exige duas auditorias aprovadas e rejeita diferenças de perfil fora da seleção Reference/Optimized. [Executor e gates](https://github.com/rafaelvalquer/Luminor_SBC/commit/8aa388c7)


### G.729 c500/60 s · 4×1

O SBC completo processou 1.152 chamadas a 10 CAPS, com média de 501,033 ativas e zero sessões residuais. Os sete gates e a validação monotônica SIP/NG, mídia e CDR passaram. O replay contínuo conciliou 11.520.002 registros RTP em 2.164 direções estáveis. Os três recortes passaram em integridade, perda, duplicação e reordenação. Os maiores p95 e p99 de encaminhamento por direção nos recortes foram 0,992 e 1,292 ms. O maior p95/p99 de jitter por perna foi 10,030/12,091 ms. Os recortes não contêm SR/RR e não verificam o encaminhamento RTCP.

O SBC usou 14,169 µs de CPU por pacote NG. O RSS foi de 421,84 MiB e o PSS amostrado chegou a 270,18 MiB. A carga nominal foi de 125 chamadas por vCPU e 0,844 MiB de RSS por chamada. O SIP p99 foi de 24,835 ms. A coluna de CPU histórica usa outro conjunto de serviços, SIPp e instrumentação. A evidência pareada da economia de CPU continua sendo a rodada c624/300 s. [Manifesto e auditorias](../EXECUTION_STATE.json)

### G.711 PCMU c500/60 s · 2×2

O PCMU manteve 501,025 chamadas ativas em média, concluiu 1.152 a 10 CAPS e drenou a zero. O replay contínuo passou em 11.520.002 registros RTP, com 2.162 direções estáveis. SIP/NG monotônico, payload amostral e CDR passaram. O p99 SIP foi de 16,577 ms. Os maiores p95/p99 RTP por direção foram 0,667/1,975 ms e, para jitter por perna nos recortes, 9,375/11,101 ms. O SBC usou 17,440 µs de CPU por pacote NG e 354,18 MiB de RSS, ou 0,708 MiB por chamada nominal. Os recortes não contêm SR/RR. [Evidência](../EXECUTION_STATE.json)

### G.711 PCMA c500/60 s · 2×2

O PCMA manteve média de 501,025 ativas, concluiu 1.152 chamadas a 10 CAPS e drenou a zero. A captura contínua passou em 11.520.002 registros RTP, com 2.162 direções estáveis. SIP/NG, mídia e CDR passaram. O p99 SIP foi de 20,484 ms. Os maiores p95/p99 RTP por direção foram 0,396/1,153 ms. O jitter por perna chegou a 9,218/11,759 ms nos maiores p95/p99 amostrais. O SBC usou 17,138 µs de CPU por pacote NG e 352,71 MiB de RSS, ou 0,705 MiB por chamada nominal. Os recortes não contêm SR/RR. [Evidência](../EXECUTION_STATE.json)

### Standard c200/60 s · primeira rodada inválida

O Standard executou com 404 pernas transcodificadas registradas e 852 chamadas concluídas. O observador local perdeu a condição de bancada confiável ao final da rodada. Preserve a tentativa como inválida para capacidade. O replay posterior conciliou os 852 DELETEs e 3.408.002 registros RTP sem falta de pares, duplicação ou reordenação nos fluxos observados. Os três recortes tonais passaram com o decoder de referência. O maior p99 por direção foi de 20,875 ms na ida e 20,679 ms na volta. O vínculo de 72.067 pacotes comprovou um deslocamento constante de +80 ticks na saída G.729, com SSRC e sequência preservados e sem deslocamento na volta. Os contadores SSRC de ingress registraram um evento adicional de payload por pacote, com a contagem no fio confirmada pelos contadores do stream. [Artefatos](../EXECUTION_STATE.json)

### Standard c200/60 s · segunda rodada

A segunda rodada Standard da revisão `4f2e30ce` completou 852 chamadas, com 404 pernas transcodificadas e drenagem a zero. O executor a classificou como inválida porque dois recortes incluíram um diálogo em drenagem com um único par RTP. O corretivo `f341bf15` exige as duas direções nos diálogos ativos no recorte inteiro e preserva o pareamento e a continuidade de todos os pacotes, inclusive durante a drenagem. Cinco regressões de mídia passaram. Falta validar os recortes ou repetir o Standard com o corretivo, depois do Bridge. O resultado bruto se encontra em `transcoding-standard-c200-w60-1x4-campaign-20261229-010342/bridge/result.json`, SHA-256 `de61b1f1bbd33e07c8bda0a86fa6d6ce7bb867a7208f2a48ac74e5af0547c78f`. [Corretivo](https://github.com/rafaelvalquer/Luminor_SBC/commit/f341bf15)

### Luminor RC.2 c200/60 s · Optimized 1×4

A biblioteca Optimized de hash `0e681d98…` foi confirmada nos mapas do RTPengine. O Perfil F manteve média de 201,008 chamadas, completou 852 a 10 CAPS e drenou a zero. Os sete gates, o replay monotônico, o áudio tonal e o vínculo dos CDRs passaram. O auditor contínuo conciliou 3.408.002 registros em 1.562 direções estáveis. O maior p95/p99 RTP por direção foi 20,228/20,744 ms. O jitter chegou a p95/p99 de 6,346/8,328 ms. A CPU do SBC foi de 40,845 µs por pacote NG e o RSS de 341,87 MiB, ou 1,709 MiB por chamada nominal. Os recortes RTP não contêm SR/RR. [Evidência](../EXECUTION_STATE.json)

## Gráficos

![Chamadas simultâneas](campanha-legado-chamadas.svg)

![CPU do SBC](campanha-legado-cpu.svg)

![Memória RSS](campanha-legado-memoria.svg)

![Latência e jitter](campanha-legado-latencia-jitter.svg)
