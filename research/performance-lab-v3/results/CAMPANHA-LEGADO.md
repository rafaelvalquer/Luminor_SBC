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
| Bridge | 2.000 / 300 s | 2×2, 2.000 / 300 s observadas | — | 81,076% | 66,706% | 470,48 MiB RSS | Medição inválida no executor. Dois recortes completos excederam 5 ms. O 4×1 permanece inelegível neste ponto. |
| G.711 PCMA | 500 / 60 s | 2×2, 500 / 60 s | 0 no ponto obrigatório | 36,953% | 21,424% | 352,71 MiB RSS | PASS RTP/SIP/CDR e drenagem. Sem prova RTCP nos recortes. |
| G.711 PCMU | 500 / 60 s | 2×2, 500 / 60 s | 0 no ponto obrigatório | 36,072% | 21,801% | 354,18 MiB RSS | PASS RTP/SIP/CDR e drenagem. Sem prova RTCP nos recortes. |
| Pass-through G.729 | 500 / 60 s | 4×1, 500 / 60 s | 0 no ponto obrigatório | 36,165% | 17,712% | 421,84 MiB RSS | PASS RTP/SIP/CDR e drenagem. Sem prova RTCP nos recortes. |
| Transcoding Standard | 200 / 60 s | Reference 1×4, 200 / 60 s observadas | — | 33,525% | 21,585% | 341,41 MiB RSS | PASS no replay independente da segunda rodada. O bruto permanece inválido para o comparador formal. |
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

Standard e Luminor usaram o executor `4f2e30ce` nos braços da comparação com `LUMINOR_NATIVE_RC2_ROOT` apontando à release interna verificada. O executor monta somente o ELF selecionado em modo somente leitura e verifica seu hash no processo. Ambos usam o mesmo encoder da fixture G.729. A auditoria compara a negociação nos dois lados, os contadores DELETE, a continuidade RTP e os tons decodificados. O comparador `audit_docker_pair.py --codec-variants` exige duas auditorias aprovadas e rejeita diferenças de perfil fora da seleção Reference/Optimized. [Executor e gates](https://github.com/rafaelvalquer/Luminor_SBC/commit/4f2e30ce)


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

A rodada concluiu 852 chamadas a 10 CAPS, média de 201,008 ativas, 404 pernas transcodificadas no pico e zero resíduos. O executor classificou a captura como inválida depois de exigir tráfego nas duas direções de um diálogo em drenagem nos recortes 1 e 3. O replay corrigido verifica a integridade de cada pacote, inclusive na drenagem, e exige as duas direções nos diálogos ativos durante o recorte inteiro. Cada peer teve ao menos 47 diálogos reunindo esses critérios, acima do mínimo de 45. O replay conciliou 3.408.002 registros RTP, 1.562 direções estáveis, SIP/NG monotônico, CDR e cobertura dos monitores. Os três recortes tonais passaram. O maior p95/p99 RTP foi 20,242/21,623 ms. O maior p95/p99 de jitter foi 6,093/7,521 ms. SIP p99 de 2,346 ms. Nenhum recorte trouxe SR/RR. Preserve o veredicto bruto para o comparador estrito. [Auditor](https://github.com/rafaelvalquer/Luminor_SBC/commit/f341bf15) [Hashes](../EXECUTION_STATE.json)

### Luminor RC.2 c200/60 s · Optimized 1×4

A biblioteca Optimized de hash `0e681d98…` foi confirmada nos mapas do RTPengine. O Perfil F manteve média de 201,008 chamadas, completou 852 a 10 CAPS e drenou a zero. Os sete gates, o replay monotônico, o áudio tonal e o vínculo dos CDRs passaram. O auditor contínuo conciliou 3.408.002 registros em 1.562 direções estáveis. O maior p95/p99 RTP por direção foi 20,228/20,744 ms. O jitter chegou a p95/p99 de 6,346/8,328 ms. A CPU do SBC foi de 40,845 µs por pacote NG e o RSS de 341,87 MiB, ou 1,709 MiB por chamada nominal. Os recortes RTP não contêm SR/RR. [Evidência](../EXECUTION_STATE.json)

### Bridge c2000/300 s · 2×2

O Perfil F sustentou média de 2.001,007 chamadas, entre 2.001 e 2.002, a 10 CAPS. Concluiu as 5.052 chamadas, conciliou CDR e drenou a zero. CPU do SBC de 66,706% das quatro vCPUs e do SIPp de 63,471% das quatro CPUs do gerador. RSS de 470,48 MiB, 0,235 MiB por chamada nominal. SIP p99 de 16,562 ms. Os monitores registraram bancada livre. O coletor contínuo informou 202.080.002 registros e zero descartes. O recorte 2 atingiu o limite de pacotes e ficou fora da análise de percentis.

Os dois recortes completos falharam o limite direcional de 5 ms. Os p99 ida/volta foram 31,086/34,826 ms e 9,541/7,248 ms. O maior RTP p95 foi 9,840 ms e o maior jitter p95/p99 foi 11,872/13,086 ms. O executor preserva a rodada como inválida. As amostras completas documentam a violação de latência, suficiente para rejeitar c2000 como ponto de integração. O 4×1 segue inelegível neste mesmo ponto, com reprovação anterior em c1000 e captura inválida em c2000. O replay por daemon encontrou uma lacuna de 8,921 ms sem egresso na NG 22250, com três ingressos nessa instância e 178 egressos na NG 22251. A NG 22251 também apresentou lacunas de 8,556 e 8,818 ms com o outro daemon encaminhando. A captura continuou durante as lacunas. As contagens de ingresso foram baixas nas maiores lacunas, e o replay ainda não atribui a cauda inteira ao escalonador ou ao processamento interno. [Manifestos](../EXECUTION_STATE.json)

### Decisão por modalidade

| Modalidade | Configuração prioritária | Maior evidência da candidata nesta série | Decisão |
| --- | --- | --- | --- |
| Bridge | 2×2 para investigação | c2000/300 s concluído com violação de latência | Sem candidata aprovada no alvo. |
| G.711 | 2×2 | PCMA e PCMU c500/60 s | Patamar igualado em SIP, mídia e CDR. RTCP sob carga pendente. |
| G.729 | 4×1 | c1500/300 s com spool em nice 5, 375 chamadas por vCPU. Par 1×4/4×1 em c624/300 s. | 22,95% menos CPU do SBC por pacote a c624 versus 1×4, com 98,28 MiB a mais de RSS. Ambos passaram no mesmo patamar. |
| Standard | Reference 1×4 | c200/60 s com replay independente aprovado | Decisão formal pendente pelo resultado bruto. RTCP sob carga pendente. |
| Luminor | Optimized 1×4 | c200/60 s | Priorizar Optimized para transcoding. RTCP sob carga e repetição comparativa pendentes. |

O replay corrigido também passou nos três recortes Luminor. Com os dois braços a 201,008 chamadas ativas em média e 10 CAPS, a diferença observada de CPU do SBC foi de 21,585% para 20,424% das quatro vCPUs, ou 5,38% a menos no Optimized. O RSS foi 341,41 → 341,87 MiB, o maior p99 de RTP 21,623 → 20,744 ms e o maior p99 amostral de jitter 7,521 → 8,328 ms. A medição mostra uma ordem de execução e o comparador estrito preserva a rejeição original do braço Standard. A diferença é um resultado observado com revisão, orçamento e oferta equivalentes. Falta repetição válida para confirmar o ganho em CPU e avaliar a variação do jitter. A campanha ainda não comprovou aumento de capacidade sobre o legado.

## G.729 4×1 · evolução acima do ponto obrigatório

Os braços abaixo usaram quatro vCPUs para o SBC, quatro CPUs para o gerador, 10 CAPS, ptime de 20 ms e prioridade `nice=5` no CDR spool. O c1500 e os patamares seguintes usaram quatro shards SIPp. A referência pareada em c624/300 s continua como medida direta de redução de CPU do 4×1 frente ao 1×4, de 22,95% por pacote.

| Alvo | Janela | Ativas médias | Concluídas | CPU SBC / gerador | RSS SBC | Maior p99 RTP direcional | Decisão |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1.500 | 180 s | 1.501,017 | 3.352 | 48,377% / 48,113% | 501,60 MiB | 3,497 ms | **PASS**. RTP contínuo, payload, SIP/NG, CDR e observação passaram. |
| 1.500 | 300 s | 1.501,013 | 4.552 | 49,708% / 51,538% | 500,27 MiB | 2,437 ms | **PASS sustentado**. RTP, pré-BYE, SIP/NG, CDR e monitores aprovados. |
| 1.640 | 300 s | 1.641,010 | 4.692 | 53,655% / 55,217% | 513,55 MiB | 3,108 ms | **Falhou o pré-BYE**. Um par terminou 18,761 ms antes do BYE, abaixo de 20 ms. |
| 1.800 | 300 s | 1.801,012 | 4.852 | 59,340% / 58,024% | 525,20 MiB | 8,024 ms | **Reprovado por latência RTP**. Captura completa e sem descartes. |
| 2.000 | 300 s | 2.001,037 | 5.052 | 66,739% / 64,059% | 535,11 MiB | 4,665 ms nos recortes completos | **Inválido**. Um recorte atingiu o teto e a finalização detectou concorrência. A segunda tentativa foi interrompida durante a sustentação. |

Em c1500/180 s, a auditoria conciliou 100.560.002 registros RTP em 6.564 direções estáveis, sem perda, duplicação ou reordenação detectada nos fluxos auditados. O p95 RTP direcional foi de até 2,669 ms e o jitter p95/p99 por perna de até 10,144/11,861 ms nos recortes. Esse patamar equivale a 375 chamadas nominais por vCPU em três minutos. A janela de cinco minutos também passou. Nela, o p95 RTP foi de até 1,684 ms e o jitter p95/p99 de até 9,657/11,539 ms nos recortes. O par c624 permanece a evidência direta para comparar economia de CPU com o legado sob a mesma carga. [Manifestos](../EXECUTION_STATE.json) [Gráfico de capacidade G.729](ryzen-g729-capacidade-atual.svg)

## G.711 2×2 · evolução para 1.000 chamadas

Os dois perfis mantiveram média de 1.001,017 ativas, concluíram 2.252 chamadas a 10 CAPS durante 120 s e drenaram a zero. O PCMA teve p99 RTP direcional de até 1,156 ms, CPU SBC de 37,788% de quatro vCPUs, RSS de 387,63 MiB e aprovação na auditoria de 45.040.002 registros RTP, SIP/NG e CDR. O PCMU usou 34,076% de CPU SBC e 396,07 MiB de RSS, e seu primeiro recorte excedeu 5 ms, com p99 de ida de 6,311 ms. Os recortes de ambas as rodadas ficaram sem SR/RR. Em 1.500 chamadas por 180 s, o PCMA manteve todas as chamadas e drenou a zero, com CPU de 50,647%. O primeiro recorte íntegro excedeu o limite de 5 ms, com p99 de 11,790 ms. O refinamento PCMA em 1.248 chamadas por 150 s também excedeu 5 ms, com p99 de 10,432 ms. O PCMU 2×2 passou em 800 chamadas por 90 s, com 1.752 concluídas, p99 RTP de 2,720 ms e CPU SBC de 30,368%. Os replays de SIP/NG, RTP e CDR passaram. Em c900/120 s, antes de o monitor local perder a confirmação, o primeiro recorte completo teve p99 de 6,296 ms. O maior patamar validado da série PCMU é c800. [Manifestos](../EXECUTION_STATE.json)

## Gráficos

![Chamadas simultâneas](campanha-legado-chamadas.svg)

![CPU do SBC](campanha-legado-cpu.svg)

![Memória RSS](campanha-legado-memoria.svg)

![Latência e jitter](campanha-legado-latencia-jitter.svg)

### Repetição Standard e Luminor com auditor corrigido

Standard Reference 1×4 c200/60 s a 10 CAPS passou no executor e no replay independente. Concluiu 852 chamadas, manteve média de 201,008 ativas e drenou a zero. O replay conciliou 3.408.002 registros RTP em 1.562 direções estáveis, verificados com SIP/NG, CDR e monitores. CPU do SBC de 20,962% das quatro vCPUs, gerador de 9,568%, RSS de 341,25 MiB e p99 RTP direcional de 20,811 ms. O braço Luminor RC.2 aguarda preflight para repetir a mesma revisão e o mesmo patamar. [Hashes](../EXECUTION_STATE.json)

O par Standard Reference e Luminor Optimized 1×4 c200/60 s passou no comparador estrito a 10 CAPS. Cada braço concluiu 852 chamadas, manteve média de 201,008 ativas e drenou a zero. O SBC mediu 20,962% de CPU e 341,25 MiB de RSS no Standard e 20,822% e 341,52 MiB no Luminor. O Luminor usou 0,67% menos CPU do SBC por pacote NG e 0,87% menos CPU do RTPengine por pacote NG. O ganho ficou abaixo do limiar de 5%. O próximo patamar é Luminor 1×4 c400/90 s a 10 CAPS, na branch de capacidade.

| Métrica | Standard | Luminor |
| --- | ---: | ---: |
| CPU do SBC por pacote NG | 41,921 µs | 41,640 µs |
| CPU do RTPengine por pacote NG | 39,193 µs | 38,853 µs |
| SIP p99 | 2,171 ms | 2,238 ms |
| RTP p95 dos recortes | 20,332 ms | 20,225 ms |
| RTP p99 direcional máximo do replay | 20,811 ms | 21,080 ms |
| Jitter p95/p99 dos recortes | 6,433/8,046 ms | 6,731/8,245 ms |
| Registros RTP conciliados | 3.408.002 | 3.408.002 |

O replay verificou SIP/NG monotônico, payload tonal nas duas direções, drenagem, CDR e cobertura independente dos monitores. Os recortes ficaram sem SR/RR. A ocupação das vCPUs selecionadas do host variou de 17,809% a 29,675% entre braços. Houve uma ordem de execução. O ensaio sustenta equivalência funcional no patamar e mantém a decisão de desempenho em aberto. [Perfil de 400 chamadas](https://github.com/rafaelvalquer/Luminor_SBC/commit/b83c549b) [Evidências](../EXECUTION_STATE.json)

### Luminor Optimized c400 no Ryzen

Luminor RC.2 1×4 c400/90 s a 10 CAPS passou no SBC completo e no replay independente. Concluiu 1.352 chamadas, manteve média de 401,011 ativas e drenou a zero. O SBC usou 36,478% das quatro vCPUs e o gerador, 18,525% de quatro CPUs próprias. RSS de 382,16 MiB. A auditoria conciliou 10.816.002 registros RTP em 2.562 direções estáveis. O p99 RTP direcional de 39,861 ms no primeiro recorte merece atenção no próximo patamar. A rodada de 600 chamadas por 120 s a 10 CAPS aguarda janela livre.

SIP p99 de 3,736 ms. RTP p95 de 21,209 ms. Jitter p95/p99 de 8,047/9,686 ms. Os outros dois recortes registraram p99 direcional de até 22,081 ms. Áudio tonal, SIP/NG, CDR e monitores passaram. Nenhum SR/RR apareceu nos recortes, e a captura teve zero descartes. A ocupação média das quatro vCPUs do SBC ficou entre 35,044% e 35,337%. A rodada mede a capacidade exploratória do Luminor. A comparação com Standard em carga equivalente continua pendente. [Evidência](../EXECUTION_STATE.json)

[Patamares aprovados de transcoding](ryzen-transcoding-capacidade-atual.svg) · [CPU no par de 200 chamadas](ryzen-transcoding-cpu-pareada-atual.svg)

### Luminor Optimized c600 no Ryzen

Luminor RC.2 1×4 c600/120 s a 10 CAPS passou nos gates exploratórios de áudio, SIP/NG, CDR e drenagem. Concluiu 1.852 chamadas, média de 601,017 ativas, com zero sessões residuais. CPU de 53,494% no SBC e 25,038% no gerador, RSS de 433,98 MiB. A auditoria conciliou 22.224.002 registros RTP em 3.562 direções estáveis, com p99 direcional de até 56,876 ms. A cauda subiu em relação a c400. A próxima rodada é o controle Standard c600/120 s na mesma revisão, após liberar o Ryzen.

SIP p99 de 7,970 ms, RTP p95 de 48,818 ms e jitter p95/p99 de 10,282/11,690 ms nos recortes. A ocupação média por vCPU do SBC ficou entre 55,356% e 55,433%. O p99 RTP de ida excedeu 43 ms nos três recortes. O de volta chegou a 56,876 ms no primeiro e ficou abaixo de 24 ms nos demais. O áudio tonal e a conciliação passaram em ambas as direções. A captura teve zero descartes e os recortes ficaram sem SR/RR. O resultado estabelece 600 chamadas por dois minutos no recorte exploratório. A comparação de latência e a decisão de capacidade sustentada continuam pendentes. [Evidência](../EXECUTION_STATE.json)

### Controle Standard e comparação em c600

O par de transcoding c600/120 s a 10 CAPS passou no comparador estrito no Ryzen, com 1.852 concluídas e zero resíduos por braço. Standard e Luminor usaram 54,382% e 53,494% de CPU SBC. O Luminor reduziu o custo por pacote NG em 1,63%, abaixo do filtro de 5%, com p99 RTP direcional maior, 56,876 ms contra 49,743 ms. Mantenha Standard como referência do transcoding. O próximo diagnóstico deve investigar a cauda RTP comum de ida e a cauda de volta do Luminor antes de aumentar a carga.

| Métrica em c600 | Standard Reference | Luminor Optimized |
| --- | ---: | ---: |
| Chamadas ativas em média | 601,012 | 601,017 |
| Chamadas concluídas | 1.852 | 1.852 |
| CPU do SBC em quatro vCPUs | 54,382% | 53,494% |
| CPU do gerador em quatro CPUs | 26,622% | 25,038% |
| CPU do SBC por pacote NG | 36,257 µs | 35,664 µs |
| RSS do SBC | 436,05 MiB | 433,98 MiB |
| SIP p99 | 7,488 ms | 7,970 ms |
| RTP p95 dos recortes | 40,476 ms | 48,818 ms |
| RTP p99 direcional máximo | 49,743 ms | 56,876 ms |
| Jitter p95/p99 dos recortes | 10,045/11,609 ms | 10,282/11,690 ms |

Os dois braços passaram nos replays de ciclo SIP/NG, CDR, payload e cobertura dos monitores. Cada rodada conciliou 22.224.002 registros de cabeçalhos RTP em 3.562 direções estáveis e terminou sem descartes de captura. Nenhum SR/RR apareceu nos recortes. O p99 de ida superou 43 ms nas três janelas de ambas as variantes. A sequência Luminor → Standard inverteu a ordem usada em c200, em outro patamar. As vCPUs selecionadas do host tiveram ocupação média de 39,625% e 32,966%, respectivamente. A carga de 600 por dois minutos é evidência de capacidade exploratória das duas bibliotecas. A preferência de integração permanece com Standard até que uma alteração demonstre vantagem reproduzível de eficiência e cauda de latência. [Evidências](../EXECUTION_STATE.json) · [Patamares auditados](ryzen-transcoding-capacidade-atual.svg) · [CPU pareada](ryzen-transcoding-cpu-pareada-atual.svg)

## Diagnóstico de cauda por diálogo em transcoding

O auditor reutiliza o vínculo por tupla SDP, vigência, sequência, timestamp normalizado e SSRC. As contagens diagnósticas usam apenas pares com ambos os timestamps dentro da janela útil e diálogos ativos durante todo o recorte. O p99 original do auditor permanece no manifesto. O valor de 40 ms identifica a cauda para análise e não altera os critérios de aprovação. Foram processados três recortes por rodada nos pares c200 e c600, além do Luminor c400. [Auditor](https://github.com/rafaelvalquer/Luminor_SBC/commit/0b968ed6f4b0332aacfb5af159dbbef763aaa6a4)

| Rodada | Pares de ida com ≥40 ms por recorte | Diálogos com ≥90% dos pares de ida na cauda | Maior lacuna de egresso agregado por recorte |
| --- | --- | --- | --- |
| Standard c200 | 34 / 0 / 0 | 0 / 0 / 0 | 7,991 / 7,497 / 7,097 ms |
| Luminor c200 | 51 / 0 / 0 | 0 / 0 / 0 | 11,011 / 10,655 / 10,907 ms |
| Luminor c400 | 208 / 0 / 108 | 1 / 0 / 1 | 10,716 / 10,729 / 11,101 ms |
| Standard c600 | 626 / 1.835 / 1.869 | 6 / 27 / 22 | 5,285 / 5,444 / 6,017 ms |
| Luminor c600 | 1.383 / 1.453 / 1.005 | 7 / 18 / 13 | 4,267 / 5,600 / 6,444 ms |

Dos 8.171 pares de ida c600 na cauda das duas rodadas, 28 vieram imediatamente após um intervalo de ingresso de pelo menos 40 ms no mesmo diálogo. Nos dois braços c600, cada maior lacuna unidirecional teve egresso simultâneo na direção oposta. O egresso agregado observado não sustenta a hipótese de uma paralisação da instância com a duração de todos os atrasos de 40 ms. O resultado não atribui a causa a codec, fila, relógio de mídia ou escalonamento e não exclui pausas menores. O recorte 1 do Luminor, na volta, teve 2.939 de 34.963 pares na cauda em 170 diálogos estáveis. O Standard teve 17 pares em um diálogo no recorte correspondente. Os recortes 2 e 3 ficaram com zero pares nessa cauda nos dois braços. [Hashes e distribuições](../EXECUTION_STATE.json)

Reproduza no worktree do auditor com `python3 -B research/performance-lab-v3/candidate/audit_transcode_tail.py DIRETÓRIO_BRIDGE SHA256_RESULTADO`. O comando valida os hashes dos recortes e o resultado aprovado. A saída contém contagens agregadas, sem payload ou identificação dos diálogos. Os PCAPs permanecem no laboratório.
