# Consolidação da engine de performance

O encoder bcg729 Debian, com SHA-256 idêntico ao da biblioteca Standard do runtime Ryzen, recebeu o PCMA original do canário RC.2. Em 1.040 Hz, os 1.600 quadros G.729 foram idênticos aos do PCAP RC.2 e o FFmpeg marcou sete janelas abaixo do limiar nas duas trilhas. Em 800 Hz, os bitstreams divergiram e o mesmo decodificador marcou seis janelas abaixo do limiar no Standard e três no RC.2. As contagens incluem o início do decoder. O controle é offline, mantém o gate tonal histórico e não mede capacidade. [Evidência](./ryzen-rc2-tonal-debian-encoder-control.json)

A RC.1 confirmou em VM Debian o retorno para as unidades genéricas, a manutenção de um diálogo G.729 na reconciliação e a aplicação ordinária posterior. A prova funcional usa amostras RTP antes e depois do ACK. Os pontos de capacidade publicados abaixo vêm dos perfis de carga do Ryzen e permanecem separados. [Evidência](./rc1-generic-return-live-reconcile.json)

O controle RC.2 com estímulos tonais idênticos em 1×4 e 2×2 apresentou a mesma saída e as mesmas dez reprovações de 232 verificações em Reference e Optimized. A topologia multi-instância não é condição necessária para a falha observada. O gate continua reprovado nos quatro braços dessa fixture, independentemente da aprovação complementar de voz. [Evidência](ryzen-rc2-tonal-topology-control.json)

A fixture complementar RC.2 com voz distinta por chamada passou em quatro braços no Ryzen. Os 14.208 pacotes de egresso corresponderam ao controle offline específico de cada diálogo, nos dois sentidos de transcoding. O teste cobre a fase estabelecida. A falha tonal histórica mantém sua classificação e a prova não determina capacidade nem qualidade perceptual. [Evidência](ryzen-rc2-distinct-voice-isolation.json)

Na prova complementar de voz sintética RC.2, o replay dos quatro PCAPs confirmou 14.208 pacotes RTP de egresso. As 16 direções PCMA e as 16 G.729 coincidiram byte a byte com os respectivos controles de conversão offline. A equivalência vale para essa fixture e não altera a regressão tonal nem aprova capacidade multi-instância. [Evidência](ryzen-rc2-speech-content-equivalence.json)

O par G.729 c624/300 s do Ryzen foi conferido no arquivo original, com SHA-256 idêntico ao manifesto para os dois resultados e o comparador. A 10 CAPS, cada braço concluiu 3.676 chamadas. O custo do SBC por pacote NG passou de 17,929 para 13,815 µs no 4×1. O RSS subiu de 335,96 a 434,24 MiB e o p99 RTP direcional, de 0,538 a 3,970 ms. A diferença de 16,031 pontos percentuais na ocupação observada do guest e a ordem única limitam a atribuição do delta à topologia. Esse par mede eficiência no mesmo patamar. [Evidência](ryzen-g729-c624-paired-archive-integrity.json)

No Ryzen, a RC.1 selada 4×1 passou 1.640 chamadas G.729 por 600 s a 10 CAPS com SIPp 3.8.1. Quatro vCPUs do SBC e quatro CPUs do gerador. Foram 7.692 chamadas concluídas e conciliadas por CDR, com 1.641,004 ativas em média e zero sessões residuais. CPU SBC de 54,083%, CPU do gerador de 36,410%, RSS de 516,33 MiB, SIP p99 de 4,554 ms e RTP p99 direcional de até 1,213 ms. Os dois replays passaram. Em 252.297.602 registros RTP houve zero perdas, duplicações, reordenações ou descartes. A menor folga pré-BYE foi de 123,084 ms, ante 20 ms exigidos. A comparação de eficiência pareada continua vinculada ao c624. [Manifesto](../EXECUTION_STATE.json)

A campanha compara sinalização OpenSIPS/B2BUA, RTPengine, API, Node Agent, PostgreSQL, CDR e Console com gerador e captura em CPUs separadas. Atividade de classe A. Os resultados de capacidade exigem os gates de SIP, integridade de mídia, CDR e drenagem do Perfil F. Bridge e pass-through aplicam o limite RTP p99 de 5 ms por direção. Nas rodadas nativas de transcoding, o auditor verifica o áudio decodificado nas duas direções, o vínculo de cada pacote com seu diálogo e publica a latência entre entrada e saída do SBC. A cauda RTP permanece um critério de comparação entre as variantes. Os resultados de áudio e drenagem em janelas de até 120 s têm escopo exploratório. A homologação do produto continua sujeita ao plano mestre. Esta campanha exclui o soak de 72 horas.

## Revisões auditadas

| Linha | Revisão | Contribuição à decisão |
| --- | --- | --- |
| research/luminor-sbc-performance-v3 | 00ce125d | Registro do SBC completo, protocolos de comparação e diagnóstico das pausas |
| research/luminor-sbc-performance-v3-verdict | 2d431d8f | Critérios de validade e diagnóstico de ordem e captura |
| research/luminor-sbc-performance-v3-eight | c8f03d64 | Orçamento independente de oito vCPUs, 1×8 e 2×4 |
| research/luminor-sbc-performance-v3-p2-identities | edf23416 | Trilha de identidade e controles de origem para auditar as rodadas |
| research/luminor-sbc-performance-v3-pass-through | 693e9f53 | Canários PCMU e G.729 e auditoria de payload |
| research/luminor-sbc-performance-v3-sipp | 190bb183 | Executor completo, SIPp fixado por hash, relógio monotônico e diagnósticos opcionais |
| research/luminor-sbc-docker-topologies | ecc2f260 | Topologias P4 recortadas em quatro e oito vCPUs |
| research/luminor-sbc-docker-rc2 | 0ed15baa | Instância única, confirmação de bibliotecas e de tons em RC.2 |
| research/luminor-sbc-fixed-generator | 4ecaf5ee | P4 recortado, oito shards, comparação 2×2 e 4×1 |
| research/perf-rtp-fastpath | 03ada51d | Medidas de contenção, ABBA de epoll e alternativas de dataplane |
| research/performance-lab-v2 | 8ee07c4b | Baseline congelado e manifesto de 710 entradas |
| benchmark/capacity-cps10 | 3dc39222 | Resultados brutos históricos a 10 CAPS |
| main | 2fdd53f8 | Contratos, instalação e rollback do produto |
| lab/luminor-performance-benchmark | 2899e98d | Campanha nativa, com topologia e gerador próprios |

O baseline congelado é 55daf2c190dffe94be1d90b7129c36ad043c922e. A campanha publicada em 3dc39222 contém os JSONs de carga posteriores. As frentes locais codex/performance-mixed-classes, codex/performance-mixed-d, codex/performance-opus e codex/rc2-session-vector acrescentam resultados de tráfego misto, protocolos, codecs e CAC em escopos próprios. [Matriz nativa](https://github.com/rafaelvalquer/Luminor_SBC/blob/2899e98d4136c12284dc0cb519949e9742b5f21a/lab/performance/evidence/capacity-consolidated.csv) · [Manifesto v2](https://github.com/rafaelvalquer/Luminor_SBC/blob/8ee07c4b/research/performance-lab-v2/BASELINE_MANIFEST.json) · [Brutos legados](https://github.com/rafaelvalquer/Luminor_SBC/tree/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results)

Na retomada, a referência de G.729 c1640/600 s foi localizada na tag arquivada da revisão f6c6d8fb e os diagnósticos G.729 e Bridge nas tags cddaec02 e 98ad6411. As tags 2c57e292 e b109f427 recuperam a regressão do pacote RC.1 e o canário de voz RC.2. O checkpoint d9d91780 conferiu com a branch de pesquisa antes da retomada.

## Âncoras históricas

A indica repetição sustentada no escopo histórico. B indica aprovação direta exploratória. C registra qualidade indeterminada, resultado marginal ou pico. Os números são do cenário identificado, a 10 CAPS. Nas rodadas do executor legado, CPU em percentual é a fração do orçamento do SBC.

| Máquina e orçamento SBC / gerador | Modo | A | B | C e primeiro limite documentado |
| --- | --- | --- | --- | --- |
| Ryzen 5950X, 4 CPUs lógicas / gerador local separado | Bridge | — | c2000/300 s, 5.032/5.032. CPU 81,076%, RSS 351,83 MiB, SIP/RTP p99 58,664/10,288 ms, mídia amostral | c2500/60 s completou 3.112/3.112, RTP p99 23,721 ms em 1 s. c2500/300 s teve 23 descartes de captura, CPU 97,537%, 394,36 MiB e RTP p99 53,318 ms. c3000/60 s completou 320/3.612, CPU 99,411% |
| Ryzen, mesmo orçamento | PCMU e G.729 | — | c500/60 s por modo | Cobertura de mídia histórica amostral |
| Ryzen, mesmo orçamento | Standard e Luminor | — | c200/60 s por variante | Sem prova de c500 nesse Ryzen |
| Hostinger EPYC 9355P, 2 vCPUs SBC / 2 vCPUs gerador na VPS de 4 | Bridge | c2000, três janelas de 1.800 s | — | c2500/60 s com 524.932 descartes na captura e CPU 99,145%. c2500/300 s completou 7/5.532 |
| Hostinger, mesmo orçamento | PCMU | c1000, três janelas de 1.800 s | c1400/60 s, CPU 73,381%, RSS 254,61 MiB, SIP/RTP p99 132,722/19,483 ms | Steal 9,669% no c1400, mídia de 1 s |
| Hostinger, mesmo orçamento | G.729 | c1000, três janelas de 1.800 s após falhas iniciais | c1500/60 s, CPU 85,378%, RSS 265 MiB, SIP/RTP p99 121,619/19,368 ms | Steal 18,358% no c1500, mídia de 1 s |
| Hostinger, mesmo orçamento | Standard | c100, três janelas de 1.800 s | — | c500/60 s marginal. Uma aprovação do executor com 87,39% CPU, 314,80 MiB e SIP/RTP p99 133,96/62,590 ms. Outra rodada degradou o SIP p99 a 332,46 ms |
| Hostinger, mesmo orçamento | Luminor | c100, três janelas de 1.800 s | c500/60 s, CPU 82,881%, RSS 301,62 MiB, SIP/RTP p99 67,80/67,136 ms | Mídia de 1 s no c500 |
| AWS Lightsail, 1 vCPU SBC / 1 vCPU gerador | Bridge, PCMU, G.729, Standard, Luminor | — | c625, c50, c500, c100, c100, respectivamente, 60 s | Créditos indisponíveis. VM previamente verificada com 939 MiB RAM e 2,1 GiB livres, abaixo do preflight do Perfil F |

[Brutos por máquina e modo](https://github.com/rafaelvalquer/Luminor_SBC/tree/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results) · [Diferenças entre o legado e Perfil F](SBC-COMPLETO.md)

## Matriz de decisão por implementação

A qualificação WINNER vale dentro do recorte indicado. CPU em segundos cobre a janela sustentada dos processos do SBC onde aplicável. Ausência de dado significa que a evidência deste recorte não permite estimá-lo.

| Experimento e modalidade | Engine e topologia | Máquina, CPUs SBC, chamadas, CAPS e janela | CPU e RSS | Qualidade e funcional | Classificação, limites e composição |
| --- | --- | --- | --- | --- | --- |
| Bridge Perfil F pareado | RTPengine 2×2 / 1×4 | Ryzen, 4, c688, 10, 90 s, duas ordens | 2×2 com −11,13% e −12,95% CPU por pacote, +8,01% e +9,52% RSS | CDR, Console, RTP contínuo e drenagem aprovados nos braços elegíveis | **WINNER** de eficiência no recorte. c688/300 s aprovado, c720/90 s falha p99 e c688/1800 s inválido. Compatível com a seleção atual por diálogo |
| Bridge Perfil F 4×1 | RTPengine 4×1 | Ryzen, 4, c752, 10, 300 s | 331,92 s, 451,72 MiB | 3.804 concluídas, SIP/RTP p99 7,931/4,263 ms, jitter 13,420/13,494 ms, replay elegível | **PROMISING**. c832/90 s passou com outro SIPp, c832/300 s e c752/1.800 s inválidos. Comparação de capacidade exige controle pareado |
| Bridge P4 recortado | RTPengine 4×1 / 2×2 | Ryzen, 4, c632 e c688, 10, 90 s | −8,26%/−13,25% CPU do RTPengine, +65,27/+66,27 MiB | c752 falhou p95 por fluxo nos dois braços | **PROMISING**. Ordem fixa e escopo de serviços reduzido |
| PCMU Perfil F | RTPengine 2×2 / 1×4 | Ryzen, 4, c496, 10, 60 s | Sem par elegível | 2×2 passou uma vez, repetição e referência excederam RTP p99 | **INCONCLUSIVE**. Preserva PT0 e payload nos canários |
| G.729 Perfil F | RTPengine 2×2 / 1×4 | Ryzen, 4, c496, 10, 60 s | 54,61 s/363,73 MiB vs 69,57 s/329,49 MiB. −21,51% CPU por pacote | RTP p99 3,119/3,013 ms. 1.148 concluídas por braço. Repetição 2×2 aprovada, controle inverso inválido | **PROMISING**. c520 falhou RTP. Instâncias adicionais pedem novo orçamento pareado |
| G.729 Perfil F oito CPUs | RTPengine 2×4 / 1×8 | Ryzen, 8, c496, 10, 60 s | 84,53 s vs 117,28 s sem validade comparativa | Controle passou, 2×4 falhou captura e ordem SIP | **INCONCLUSIVE**. Escala de oito CPUs tem controle próprio |
| Transcoding Standard e Luminor | Bibliotecas RC.2 em 1×4 e 2×2 | Ryzen, 4, c150, 10, 30 s | Sem ganho integrado replicado | 1×4 passou nas duas variantes. Em 2×2, dois decoders confirmaram nove janelas problemáticas de egresso com ingresso íntegro | **BLOCKED** em multi-instância. Instância única preserva a referência tonal local |
| Transcoding em tráfego misto Perfil F | Standard / Luminor RC.2 | Hostinger, 2, 13+13 CAPS, 300 s | 160,302/173,362 s, 879,16/880,08 MiB | p99 interno Bridge/transcoding 4,640/4,635 ms Standard e 8,561/10,207 ms Luminor | **REGRESSION** observada para Luminor nessa oferta. Ordem inversa requer 2.319 MiB livres e steal comparável |
| FP-A2b / epoll | RTPengine ajuste de pollers | Hostinger c2000 e Ryzen c1000, quatro pares por local | Hostinger −7,59% CPU RTPengine, IC95 [−11,31%; −3,87%]. Ryzen −0,01%, IC95 [−1,73%; +1,70%] | Zero perda no recorte Hostinger | **PROMISING** na Hostinger, **NEUTRAL** no Ryzen. Não compor antes de repetir no Perfil F |
| Poller por thread e tamanho | epoll por thread, tamanho 16 e padrão | Ryzen e Hostinger, perfis distintos | Por thread sem ganho relevante. Tamanho 16 alternou resultados e foi mais caro na repetição | Repetições do tamanho 16 e controle excederam p99 no misto | **NEUTRAL** por thread, **INCONCLUSIVE** para tamanho 16 |
| Recepção em lotes P6 | recvmmsg opt-in | Ryzen, Bridge c128 ABBA | +35,51% e +2,39% CPU/pacote | TSan/ASan da fixture aprovados. Pilha de mídia rara, 0,0122% dos 614.400 datagramas em lotes maiores que um | **REGRESSION** nesse perfil, desativado. Integração exige cenários de ciclo de vida pendentes |
| io_uring P7 | poller de mídia | Ryzen Bridge c500 | Sem medida válida | Aborto em duas tentativas | **REGRESSION** funcional |
| Sharding, SPSC, hot/cold e pools | Protótipos de dataplane | Microtestes e fixtures | Ganhos de CPU ou latência isolados | Ciclo de vida e full SBC sem comprovação em carga | **INCONCLUSIVE** para promoção integrada |
| Batching adaptativo | Protótipo | Microteste | Estimativa de atraso inconclusiva após correção | Sem validação no SBC completo | **INCONCLUSIVE** |
| Kernel forwarding | xt_RTPENGINE | VM de laboratório | Sem par do SBC completo elegível | Prova funcional em VM, infraestrutura de capacidade incompleta | **BLOCKED** para esta campanha |

[Resultados completos e hashes](SBC-COMPLETO.md) · [Prova P6](P6-PROTOTIPO.md) · [Profiling e epoll](https://github.com/rafaelvalquer/Luminor_SBC/blob/03ada51d/docs/SBC_PERF_RESEARCH.md)

## Pausas RTP

A triagem do Bridge 4×1 c1000 consolidou 377.124 registros RTP no PCAP e 84.707 slots da sonda UDP, sem overflow. Na NG 22252, os únicos 28 grupos que reprovaram o pareamento estrito foram de recepção. Entraram de 1,709 a 2,273 ms antes do fim do interior e retornaram de recvmsg de 0,010 a 0,408 ms depois dessa borda. Os pares eram compatíveis em identidade e relógio, com atrasos de 2,095 a 2,283 ms que excederam a guarda de pareamento de 1 ms. Os 29.547 pares interiores de envio passaram. O p99 RTP de 5,824 ms permanece acima de 5 ms. [Manifesto](../EXECUTION_STATE.json)

Em c32, o maior atraso de ingresso até recvmsg foi 1,785 ms e coincidiu com 1,720 ms de espera do poller pronto. A sobreposição conservadora foi de 1,082 ms. Após recvmsg, o p99 até envio foi 16,572 µs em 608 trajetos vinculados. Em c752, a espera de wake até despacho se repetiu em 5,432 e 5,408 ms após a troca de afinidade. Esses dados localizam um atraso reproduzido no despacho do guest. A identidade da atividade concorrente e a causa no host continuam em aberto. Os casos disponíveis sustentam a investigação de escalonamento e fixture antes de qualquer alteração em lock, fila ou qualidade de mídia. [Diagnóstico](SBC-COMPLETO.md#fila-udp-da-ng-22252-no-bridge-completo-c32)

## Primeira comparação direta no Ryzen

O Perfil F em loopback usa vCPUs 16, 18, 20 e 22 para o SBC. Gerador SIPp 3.7.9 com oito shards e SHA-256 d903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8. O launcher sela imagem, fontes, serviços e gerador em launch-profile.json. A comparação preserva instrumentação passiva e exclui sondas diagnósticas no dataplane.

As tentativas c2000/60 s a 10 CAPS foram recusadas antes do primeiro diálogo em 1×4 e 4×1. O controle RTP precisa de janela maior que a duração do diálogo mais 1,160 s. Duração base de c2000 a 10 CAPS é 200 s. O reteste serial usa c2000/300 s, concluída nas duas topologias a partir de bridge-c2000-w300-i1-20261228-143408-adaaef8bcc. Nenhuma contagem das tentativas de 60 s entra na comparação. [Estado de execução](../EXECUTION_STATE.json) · [Executor](../candidate/README.md#bancada-dedicada-para-capacidade)

### Evidência do controle 1×4

Na janela de 300 s, o controle manteve 2.001,14 chamadas ativas em média e concluiu 5.052 de 5.052 a 10,0033 CAPS. Foram zero retransmissões SIP, 25.260 marcos CDR conciliados no PostgreSQL, Console aprovado e zero sessões NG residuais. O p99 de estabelecimento pelo relógio de parede foi de 57,925 ms. O SBC acumulou 981,78 s de CPU em 299 s amostrados (82,089% do orçamento das quatro vCPUs), dos quais 960,26 s no RTPengine e 8,25 s no OpenSIPS. O RSS do SBC alcançou 440,14 MiB e o gerador usou 76,618% de suas quatro vCPUs, com RSS de 276,75 MiB.

O executor classificou a rodada como `INVALID_MEASUREMENT`. O recorder contínuo fechou com 202.032.193 registros e 95.582 descartes no kernel. O segundo recorte atingiu o limite de 800.000 pacotes. O primeiro e o terceiro recortes não descartaram pacotes e mediram p99 RTP agregado de 23,902 e 20,113 ms, acima dos 5 ms do projeto. O maior jitter amostral foi de 16,597 ms. A perda RTP do SBC na janela completa permanece indeterminada. Os dados de CPU e sinalização caracterizam o ensaio, com a comparação de eficiência condicionada aos gates dos dois braços.

O braço 4×1 executou em `bridge-c2000-w300-i4-20261228-144716-8a9dce4e5a` após a drenagem. O SHA-256 do resultado 1×4 é `e1ad0a8887a5652e66b832c8cadf94e2c9818c1481d20c41a001be5127109f9a`, e o do log do recorder é `4a6fa801d332a657c2594647f09ddbbbfe57889017110f6acf1f07877689b92a`. [Caminhos e hashes](../EXECUTION_STATE.json)

### Comparação exploratória 1×4 e 4×1 em c2000

Os dois braços concluíram 5.052 diálogos e reconciliaram 25.260 marcos no PostgreSQL. Ambos passaram no Console e terminaram com zero sessões NG residuais. A maior ocupação observada no orçamento SBC do guest foi de 95,506% no 1×4 e 99,373% no 4×1.

| Métrica durante os 300 s | 1×4 | 4×1 |
| --- | ---: | ---: |
| Chamadas ativas em média / CAPS observados | 2.001,140 / 10,0033 | 2.001,045 / 10,0033 |
| CPU dos processos SBC / RTPengine, s | 981,78 / 960,26 | 976,30 / 951,78 |
| CPU do SBC por pacote NG, µs | 16,418 | 16,326 |
| CPU OpenSIPS, s | 8,25 | 9,24 |
| CPU SIPp, % do orçamento de quatro vCPUs | 76,618 | 76,669 |
| RSS dos processos SBC / SIPp, MiB | 440,14 / 276,75 | 544,34 / 277,00 |
| Memória de pico amostrada do contêiner, MiB | 1.147,85 | 1.175,08 |
| Trocas de contexto do guest por segundo | 133.155 | 129.216 |
| SIP p99 do gerador, ms | 57,925 | 85,373 |
| RTP p50 / p95 / p99 no último recorte, ms | 1,742 / 13,163 / 20,113 | 23,821 / 80,237 / 97,315 |
| RTP p99 direcional máximo nos recortes sem descarte, ms | 24,372 | 97,844 |
| Jitter RTP máximo de ingresso / egresso, ms | 15,927 / 16,597 | 35,418 / 43,316 |
| Descartes SIP / captura RTP contínua | 0 / 95.582 | 6 / 1.109.737 |
| Perda atribuível ao SBC durante toda a janela | Indeterminada | Indeterminada |
| Resultado | INVALID_MEASUREMENT | INVALID_MEASUREMENT |

As quatro portas NG do 4×1 mantiveram 500–501 sessões cada. A CPU por instância ficou entre 236,89 e 239,35 s, com 12 threads e um poller epoll por instância. O 1×4 executou 24 threads e quatro pollers. A diferença observada foi de −0,56% de CPU por pacote e +23,67% de RSS no 4×1. Os gates de qualidade reprovados e a instrumentação incompleta excluem o par de qualquer alegação de eficiência ou ganho de capacidade. Os contadores UDP do namespace registraram zero erros de buffer e o segundo recorte bateu o limite de pacotes nos dois braços. O primeiro e o terceiro recortes completos ultrapassaram 5 ms de p99 nos dois braços. A série de CPU marca 86,7–89,7% de ocupação por vCPU do SBC em torno dos dois recortes de maior latência no controle, com períodos correspondentes de até 82,5% nas vCPUs do gerador. As janelas de amostragem de CPU de dois segundos não identificam pausas de despacho dentro do intervalo.

O resultado 4×1 tem SHA-256 `ec5d70b8da62cdde801d5c1e3d149f7f26ab765674a20287aa1d546765741e3a` e seu log do recorder `664f1da93805e06e40dd293036e03874a8238b3bb49744a317891ac3b23cf080`. A próxima comparação é c1000/120 s a 10 CAPS, com ordem 4×1 → 1×4 e ampliação igual dos limites de captura. O c832/90 s e o c752/300 s continuam como maiores aprovações completas do 4×1 nos respectivos recortes. [Caminhos e hashes](../EXECUTION_STATE.json)

### Auditoria independente do c2000

No 1×4, o replay monotônico confirmou o SIP/NG original, os DELETEs e as 5.052 origens CDR. O p99 de estabelecimento SIP no ingresso foi de 64,071 ms pelo relógio monotônico. No 4×1, os seis descartes impediram o vínculo com o PCAP SIP/NG original e a auditoria dos DELETEs. As direções de mídia dos recortes 1 e 3 preservaram os payloads em ambos os braços, com 240.440 e 240.244 pares RTP no 1×4 e 240.293 e 225.818 no 4×1. O recorte 2 ficou incompleto nos dois.

No último recorte, excederam 5 ms de p95 4.004 de 4.008 direções no controle e 4.006 de 4.006 no 4×1, espalhadas pelos oito shards. No 4×1, as vCPUs do SBC registraram 98,0–98,5% e as do gerador 94,3–95,5% de ocupação no intervalo de 2 s que envolveu o recorte. Esse intervalo mostra pressão simultânea dos dois lados. A média por instância e a conservação de payload não explicam sozinhas a cauda. A autoria da pausa no host permanece em aberto. [Manifestos offline](../EXECUTION_STATE.json)

O recorte de refinamento c1000/120 s começou no 4×1 na revisão 0b9acc60, após 15 testes do comparador no Linux. Ele usa os mesmos binários, a mesma oferta de 10 CAPS e os buffers de captura ampliados. O launcher inclui a captura rejeitada no manifesto e mantém os mesmos limites de qualidade. A classificação depende dos dois braços e de suas auditorias. [Estado](../EXECUTION_STATE.json)

O replay por instância verificou os hashes, a contagem de quadros e zero descarte nos seis recortes RTP. Dentro das janelas úteis, atribuiu o PCMA pelo endereço de mídia do SBC e pela faixa RTP registrada de cada daemon. No primeiro recorte do 4×1, os quadros 165848 e 169322 delimitaram 20,392 ms sem egresso da NG 22252. Houve 436 ingressos para ela entre esses quadros e 487, 655 e 516 egressos das NG 22250, 22251 e 22253. As quatro instâncias tiveram pelo menos uma lacuna acima de 11 ms nos três recortes, com pelo menos um ingresso no intervalo de cada maior lacuna. A maior lacuna correspondente do 1×4 foi de 1,847 ms. A comparação é diagnóstica, pois o braço 1×4 original ficou inválido no gate SIP/NG.

O pico de p99 RTP de 10,917 ms veio do terceiro recorte. A lacuna de 20,392 ms veio do primeiro. Os registros das demais instâncias mostram que a captura continuou nesse intervalo. A identificação da causa da pausa mais longa ainda exige correlação com escalonamento e estágios internos. O script arquivado recebe os dois diretórios de rodada e é executado da raiz de `abb730c5` com `python -B audit-c1000-instance-gaps.py CANDIDATA CONTROLE`. [Artefatos e hashes](../EXECUTION_STATE.json)

### Sonda UDP e escalonamento no Bridge nativo

O canário Bridge 4×1 no Ryzen, com 32 chamadas por 30 s a 10 CAPS, validou os três replays independentes. A sonda da NG 22252 publicou 2.720 de 131.072 slots, sem overflow. No primeiro recorte íntegro, houve 947 correspondências por etapa na janela interna e 532 trajetos UDP completos. Os cinco maiores tempos entre ingresso e retorno de recepção tiveram limite superior de sobreposição igual a zero com a maior espera pronta do poller. A incerteza das fronteiras do relógio do escalonador foi de até 0,603 ms. O canário qualifica a coleta, com validade diagnóstica. [Evidência e hashes](../EXECUTION_STATE.json)

O patamar para investigar a pausa é Bridge 4×1 c1000/120 s a 10 CAPS no primeiro recorte da NG 22252, onde a captura anterior verificou 20,392 ms sem egresso apesar de 436 ingressos. A ampliação do perfil deve preservar a janela da sonda de 1,7 s e exigir paridade dos insumos, afinidade dedicada e captura sem descartes. Com 250 sessões na instância, dois sentidos, um pacote a cada 20 ms e dois eventos por pacote, a projeção nominal é de 85.000 slots nessa janela. A admissão deve prever rajadas e o replay precisa verificar os slots efetivos e a ausência de overflow. A comparação causal depende de observar uma nova pausa e medir sua sobreposição com o escalonador no mesmo recorte.

### Refinamento c1000 com captura ampliada

O 4×1 concluiu 2.252 de 2.252 chamadas a 10 CAPS e manteve média de 1.001,029 ativas, com 250–251 sessões por instância. Console, CDR e contadores NG passaram no executor, com zero sessões residuais. O SBC usou 187,53 s de CPU e 471,44 MiB de RSS. O gerador usou 41,031% do orçamento de quatro vCPUs. O p99 SIP do gerador foi de 32,574 ms.

A captura contínua registrou 45.040.002 pacotes e zero descartes. Os três recortes permaneceram abaixo do teto de 1.200.000 pacotes. Os p99 RTP foram de 5,960, 3,051 e 10,917 ms, com p95 de fluxo acima de 5 ms em 173 e 115 direções no primeiro e no terceiro recortes. O limite de qualidade volta a reprovar o 4×1, com a captura qualificada pelo recorder. O controle 1×4 concluiu sob as mesmas condições. [Diretórios e hashes](../EXECUTION_STATE.json)

| Métrica em c1000, 10 CAPS e 120 s | Controle 1×4 | Candidata 4×1 |
| --- | ---: | ---: |
| Ativas em média / concluídas | 1.001,033 / 2.252 | 1.001,029 / 2.252 |
| CPU dos processos SBC / RTPengine, s | 250,20 / 242,29 | 187,53 / 179,22 |
| RSS do SBC, MiB | 370,17 | 471,44 |
| CPU do gerador, % do orçamento | 56,880 | 41,031 |
| SIP p99 do gerador, ms | 23,794 | 32,574 |
| RTP p50/p95/p99 no último recorte, ms | 0,039 / 0,205 / 0,511 | 0,477 / 3,320 / 10,917 |
| Maior p99 RTP dos três recortes, ms | 0,640 | 10,917 |
| Maior jitter RTP amostral, ms | 13,739 | 14,778 |
| Descartes da captura contínua / SIP | 0 / 0 | 0 / 0 |
| Classificação do executor | INVALID_MEASUREMENT, vínculo NG | INVALID_MEASUREMENT, cauda RTP |

Foram 45.040.002 registros RTP por braço. O controle conciliou os CDRs, passou os três recortes RTP e drenou a zero, mas o executor invalidou a ordem do ciclo NG na captura convencional. A redução observada de CPU por pacote foi de 25,05% no 4×1, com +27,36% de RSS. O gate RTP exclui o 4×1 da seleção nesse patamar. No último recorte, as vCPUs do SBC 4×1 variaram de 47,69% a 54,09% e as do gerador de 48,47% a 53,33% de ocupação em 2 s. Isso afasta saturação contínua no intervalo agregado e deixa em aberto a origem da cauda de curta duração.

Os binários OpenSIPS e RTPengine tiveram os mesmos SHA-256 do legado Ryzen c2000 em 3dc39222. A procedência do controle está preservada. As diferenças de comparação com aquele relatório estão nos serviços, na versão e na composição do gerador e nos gates de captura e qualidade. [Referência bruta](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc39222/benchmarks/capacity-cps10/results/ryzen/bridge/c2000/w300-r1/result.json)

O replay suplementar do 1×4 reconciliou 2.252 origens CDR, 45.040.002 registros RTP e 4.364 direções estáveis com zero perdas detectadas, duplicações ou reordenações. A adjudicação posterior conferiu os 12 critérios nos laudos vinculados aos artefatos. Os três recortes de payload passaram com p99 RTP direcional de até 0,810 ms e zero p95 por fluxo acima de 5 ms. O SIP p99 monotônico de ingresso foi de 11,139 ms. O resultado bruto permanece inválido pelo critério convencional SIP/NG. O laudo derivado mantém a rodada fora da comparação automática de capacidade. [Laudo e hashes](ryzen-bridge-c1000-historical-control.json)

A auditoria independente do 4×1 aprovou os 45.040.002 registros RTP na continuidade por cabeçalho, o balanço dos DELETEs e a integridade dos payloads amostrais. A reprovação é de latência, em dois recortes com captura íntegra. SHA-256 da auditoria contínua `e91dc55b19e4f28d4eba84820769b9cb7c13c35fd23f470466688417915c26f1`. O 4×1 sai da disputa de Bridge em c1000 e acima nesta bancada. O 2×2 segue como referência de eficiência restrita a c688. [Checkpoint](../EXECUTION_STATE.json)

O replay monotônico do 4×1 confirmou as 2.252 origens CDR e manteve reprovados os recortes 1 e 3. O maior p99 por direção foi de 11,013 ms. SHA-256 desse replay `1b94c4676cbc2cc166c24f945eae922f578a62193d663ee466c81acb3e796c54`.

## Pass-through G.729 c496 no Ryzen

O 4×1 passou os sete gates em c32/30 s. Foram 384 chamadas, PT 18 preservado, RTP p99 de 0,222 ms, CDR conciliado e zero sessões residuais. A comparação de concorrência iniciou em c496/60 s a 10 CAPS, com 2×2, 1×4 e 4×1 em execução serial e a mesma imagem, quatro vCPUs SBC, SIPp 3.7.9 e serviços completos. O limite de mídia por recorte é 800.000 pacotes, suficiente para o patamar, e o ring contínuo é de 64 MiB. Os gates permanecem os mesmos usados no Bridge. [Execução](../EXECUTION_STATE.json)

O 2×2 c496 passou no executor com 1.148 chamadas concluídas, média de 497,017 ativas e 10 CAPS. CPU do SBC de 57,52 s, RSS de 360,03 MiB e RTP p99 de até 3,158 ms. Foram 11.388.162 registros RTP com zero descartes. O 1×4 também passou no executor com 1.148 concluídas, média de 497,132 ativas, 71,08 s de CPU SBC, RSS de 326,96 MiB e p99 RTP de 0,634 ms. O 4×1 iniciou após a drenagem. A elegibilidade comparativa aguarda os replays independentes.

| Métrica c496/60 s a 10 CAPS | 1×4 | 2×2 | 4×1 |
| --- | ---: | ---: | ---: |
| Ativas em média / concluídas | 497,132 / 1.148 | 497,017 / 1.148 | 497,025 / 1.148 |
| CPU do SBC, s | 71,08 | 57,52 | 47,95 |
| CPU do SBC por pacote NG, µs | 24,290 | 19,654 | 16,383 |
| RSS do SBC, MiB | 326,96 | 360,03 | 429,25 |
| CPU do gerador, % do orçamento | 32,322 | 27,229 | 23,364 |
| SIP p99 do gerador, ms | 24,599 | 29,769 | 32,550 |
| Maior RTP p99 nos recortes, ms | 0,634 | 3,158 | 2,920 |
| Descartes RTP contínuo / SIP | 0 / 0 | 0 / 0 | 0 / 0 |
| Resultado do executor | PASS | PASS | INVALID_MEASUREMENT, vínculo SIP/NG |

Os três braços concluíram o CDR no PostgreSQL e drenaram as sessões. O 4×1 apresentou um custo observado de CPU/pacote 32,56% menor que o 1×4, com RSS 31,29% maior. O vínculo convencional SIP/NG reprovou o 4×1. O comparador aceitou o 2×2 → 1×4. A redução foi de 19,09% de CPU dos processos SBC por pacote NG, 20,50% no RTPengine e 16,22% no contêiner, com +10,11% de RSS no SBC. Cada braço conciliou 11.388.162 registros, 2.154 direções estáveis sem perda, duplicação ou reordenação detectada e 1.148 origens CDR. A economia de CPU/pacote repete o sinal do par anterior de 21,51%. O p99 do 2×2 permaneceu dentro do gate, com 3,158 ms frente a 0,634 ms no controle.

O replay suplementar do 4×1 confirmou as 1.148 origens CDR, 11.388.162 registros, 2.156 direções estáveis, zero perda detectada e os três recortes de payload. O maior p99 direcional de RTP foi de 3,589 ms e o p99 SIP monotônico de ingresso de 4,291 ms. O veredito original permanece inválido. Na repetição em ordem inversa, o 4×1 passou no executor com 1.148 concluídas, CPU de 47,42 s, 429,16 MiB de RSS e RTP p99 de até 2,931 ms, com 0 descartes nas capturas SIP e RTP. O controle 1×4 passou com 1.148 chamadas, CPU de 65,54 s, RSS de 325,16 MiB e RTP p99 de 0,929 ms. Os dois braços passaram os sete gates e o replay SIP, RTP e CDR. Uma observação incompleta do host às 15:48:22 UTC excluiu o 4×1 do comparador. O próximo braço repete somente 4×1, sob a mesma configuração e a exigência de cobertura integral. [Hashes e métricas comparativas](../EXECUTION_STATE.json)

A repetição isolada recuperou a cobertura do host, com 12 amostras válidas na janela. O 4×1 completou 1.148 chamadas a 10 CAPS, média de 497,099 ativas, 52,65 s de CPU, RSS de 340,89 MiB e RTP p99 de até 2,219 ms. O 1×4 de comparação teve o mesmo total concluído, 65,54 s de CPU e 325,16 MiB. A redução pareada foi de 19,67% de CPU/pacote no SBC, 21,48% no RTPengine e 10,82% no contêiner. O RSS do SBC subiu 4,84% no par elegível. O comparador validou carga, fontes, bibliotecas, CDR, observador e relógio.

Os ganhos elegíveis 2×2 e 4×1 vêm de pares com controles distintos. O RSS de 4×1 variou entre 340,89 e 429,25 MiB nos ensaios e a diferença de custo entre 2×2 e 4×1 requer comparação direta repetida. Os ensaios confirmam a redução de CPU frente a 1×4 em c496 para ambos os perfis. [Comparadores e hashes](../EXECUTION_STATE.json)

### Comparação acima da referência Ryzen

Após qualificar o 4×1 em c496, o par 1×4 → 4×1 iniciou G.729 c600 a 10 CAPS por 90 s. A oferta fica 20% acima do patamar histórico c500. O teste permite medir capacidade e qualidade diretamente na bancada atual, com o mesmo perfil nos dois braços.

O 1×4 c600 passou no executor com 1.552 chamadas concluídas, média de 601,011 ativas e 10 CAPS. CPU do SBC de 100,95 s, RSS de 312,91 MiB, SIP p99 de 11,254 ms e RTP p99 de até 3,781 ms. O recorder reteve 18.624.002 registros sem descartes. O 4×1 iniciou após a drenagem e exportou seu resultado depois que o controle do Docker deixou de responder.

| Métrica G.729 c600/90 s a 10 CAPS | 1×4 | 4×1 |
| --- | ---: | ---: |
| Ativas em média / concluídas | 601,011 / 1.552 | 601,033 / 1.552 |
| CPU do SBC / RTPengine, s | 100,95 / 94,66 | 89,84 / 83,70 |
| CPU do SBC por pacote NG, µs | 18,908 | 16,827 |
| RSS do SBC, MiB | 312,91 | 416,61 |
| CPU do gerador, % de quatro vCPUs | 28,312 | 28,860 |
| SIP p99 do gerador, ms | 11,254 | 32,585 |
| RTP p50/p95/p99 no recorte de maior p99, ms | 0,274 / 1,898 / 3,781 | 0,117 / 0,819 / 1,258 |
| Maior jitter RTP amostral, ms | 14,674 | 13,467 |
| Descartes de captura SIP / RTP | 0 / 0 | 0 / 0 |
| Sessões NG residuais | 0 | 0 |
| Veredito do executor / bancada | PASS / cobertura registrada | PASS / ambiente inválido para pareamento |

Os dois executores reconciliaram o CDR. O 4×1 consumiu 11,01% menos CPU por pacote e +33,14% RSS nos valores observados. Às 16:12:58 UTC, o lançador registrou timeout no Docker e encerrou a observação do host. O Windows reportou zero bytes livres em C: durante o incidente. A geração do 4×1 terminou e os arquivos foram exportados em E:. O marcador de interrupção impede o comparador de aprovar o par, mesmo com o resultado do executor intacto. As novas cargas ficam bloqueadas até recuperar espaço e controle do Docker. [Métricas, artefatos e hashes](../EXECUTION_STATE.json)

Os replays confirmaram 18.624.002 registros RTP por braço, com zero perdas detectadas, duplicações ou reordenações em 2.962 direções estáveis no 1×4 e 2.964 no 4×1. As 1.552 origens CDR foram conciliadas por braço. O maior p99 RTP direcional nos recortes foi de 4,133 ms no 1×4 e 1,313 ms no 4×1. O p99 SIP monotônico de ingresso foi de 8,228 e 2,875 ms, respectivamente. Os recortes de payload passaram nas duas direções.

O comparador aprovou o 1×4 individualmente com cobertura do host e relógio obrigatórios. c600/90 s a 10 CAPS é o maior G.729 diretamente aprovado no SBC completo do Ryzen nesta campanha, com 150 chamadas nominais por vCPU. O 4×1 demonstrou mídia íntegra na mesma oferta, com pareamento inelegível pelo marcador de interrupção. O ganho de capacidade da configuração candidata sobre o controle continua indeterminado.

### Par nativo 1×4 e 4×1 a c600

No Perfil F nativo, ambos concluíram 1.552 chamadas G.729 a 10 CAPS na campanha c600/90 s. O comparador aceitou a mesma revisão, pacote Debian, gerador SIPp, escopo de CPU e coleta de relógio. O replay conciliou 18.624.002 registros RTP por braço, sem perda, duplicação ou reordenação detectada nas direções estáveis. O CDR conciliou todas as chamadas e o inventário terminou vazio.

| Métrica | 1×4 | 4×1 |
| --- | ---: | ---: |
| Chamadas ativas médias | 601,011 | 601,022 |
| CPU SBC por pacote NG (µs) | 20,226 | 13,687 |
| Pico RSS SBC (MiB) | 331,17 | 430,45 |
| SIP p99 no gerador (ms) | 4,083 | 24,499 |
| SIP p99 monotônico de ingresso durante a janela (ms) | 2,381 | 1,868 |
| RTP p99 do primeiro recorte (ms) | 0,357 | 3,485 |
| Jitter de ingresso máximo do primeiro recorte (ms) | 13,330 | 11,949 |

A redução de CPU SBC por pacote foi de 32,33%, com RSS 29,98% maior. O p99 RTP direcional máximo dos três recortes do 4×1 foi de 4,107 ms, dentro do limite de 5 ms. A ocupação das CPUs observadas foi 12,888 pontos percentuais menor no braço 4×1 e o gerador também consumiu menos CPU por pacote NG. A magnitude do ganho ainda pede repetição em ordem inversa. O maior patamar elegível dos dois braços é c600, com 150 chamadas nominais por vCPU. [Manifesto e relatório](../EXECUTION_STATE.json)

O par de refinamento c624/90 s a 10 CAPS passou na ordem 4×1 → 1×4. Ambos concluíram 1.576 chamadas, sem perda observada e com drenagem a zero. A economia do 4×1 foi de 14,24% de CPU SBC/pacote, com 30,35% mais RSS. O p99 RTP direcional máximo foi de 3,478 ms no 4×1 e de 1,944 ms no controle. Ambos atingiram 156 chamadas nominais por vCPU. A c640, o 4×1 concluiu e drenou 1.592 chamadas e passou na auditoria de payload, mas o primeiro recorte registrou p99 de 5,085 ms na volta. A c648 o terceiro recorte registrou 5,389 ms na ida. O maior par elegível segue em c624 e passa à validação de cinco minutos. [Refinamento](../EXECUTION_STATE.json)

### Memória proporcional nos pares nativos

O RSS soma páginas residentes em cada processo, inclusive quando são compartilhadas. O PSS de `smaps_rollup` atribui a cada processo uma fração dessas páginas. Os valores abaixo são picos das somas por amostra da janela sustentada. O cgroup do ensaio também contém o gerador e os coletores de evidência.

| Par a 10 CAPS | PSS SBC, 1×4 → 4×1 | Memória privada SBC, 1×4 → 4×1 | Pico do cgroup do ensaio, 1×4 → 4×1 |
| --- | ---: | ---: | ---: |
| c600/90 s, nove amostras por braço | 253,93 → 276,41 MiB (+8,85%) | 236,34 → 238,25 MiB (+0,81%) | 941,29 → 975,24 MiB (+3,61%) |
| c624/90 s, oito amostras por braço | 254,74 → 277,30 MiB (+8,86%) | 236,78 → 238,30 MiB (+0,64%) | 997,77 → 1.060,33 MiB (+6,27%) |

A c624, o PSS do RTPengine subiu de 64,99 para 86,40 MiB, enquanto a memória privada subiu de 64,55 para 64,86 MiB. O aumento de RSS de cerca de 30% inclui a contabilização de páginas compartilhadas por mais daemons. PSS, memória privada e cgroup devem acompanhar RSS nas próximas janelas para dimensionar processos e bancada. [Contadores em bytes](../EXECUTION_STATE.json)


## Reprodução do par Bridge

Execute em uma worktree completa da revisão experimental com o runtime selado, os binários Go dos serviços e o build do Console conforme o [guia do laboratório](https://github.com/rafaelvalquer/Luminor_SBC/blob/190bb183/research/performance-lab-v3/candidate/README.md#bancada-dedicada-para-capacidade). O recorte inicial usa o mesmo launcher de 190bb183 nos dois braços. O [preflight publicado](https://github.com/rafaelvalquer/Luminor_SBC/commit/ed89ef3b) antecipa a validação da duração e da packetização nas execuções futuras. Passou em nove casos no PowerShell e em revisão independente das fronteiras numéricas.

```powershell
$perfil = @{
    Mode = 'bridge'
    Calls = 2000
    Window = 300
    Caps = 10
    ScratchMiB = 1024
    Runtime = $runtimeSelado
    ServiceBinaries = $binariosDosServicos
    ConsoleBuild = $consoleCompilado
    EvidenceRoot = $raizDeEvidencias
    SippBinary = $sipp379
    SippSha256 = 'd903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8'
}
& ./research/performance-lab-v3/candidate/run-full-sbc-docker.ps1 @perfil -Instances 1
# Depois da finalização e da drenagem dos recursos da primeira rodada.
& ./research/performance-lab-v3/candidate/run-full-sbc-docker.ps1 @perfil -Instances 4
```

O launcher usa containers e volume descartáveis identificados por rótulo, registra o resultado e encerra somente os recursos da rodada. Se houver falha de controle, verifique os recursos daquele identificador antes de nova carga. Para voltar ao perfil de referência, use `-Instances 1` com o mesmo manifesto, após a drenagem. Esse procedimento vale no laboratório. Uma promoção ao pacote Debian requer as regressões de ciclo de vida, roteamento, mídia, observabilidade e rollback do produto.

### Campanhas complementares

O Perfil F nativo da Hostinger tem uma prova de 30 minutos a 2+2 CAPS contínuos com 7.200 chamadas, 204,211 s de CPU, p99 interno de 3,520/3,128 ms em Bridge/Standard e zero descartes de captura. A série histórica de 300 s passou a 16+16 e reprovou a 17+17 CAPS. O par corrigido de pesquisa usa a oferta de 13+13 CAPS e mede variantes RC.2 sob outro perfil. [Série nativa](https://github.com/rafaelvalquer/Luminor_SBC/commit/82952a8a) · [Par corrigido](HOSTINGER-RC2-BYE.md)

No RC.2 Optimized nativo monomodo Hostinger, c44 passou três janelas de 1.800 s com duas vCPUs para o SBC e 4 CAPS de abertura. O p99 interno ficou entre 1,843 e 2,166 ms e a CPU do cgroup entre 450,894 e 506,321 s. Em c50, duas janelas passaram e a terceira reprovou em 11,193 ms de p99. A margem c35 passou. Esses ensaios usaram mídia longa e abertura, com serviços distintos do Perfil F. [c44 repetido](https://github.com/rafaelvalquer/Luminor_SBC/commit/3410604b) · [c50 reprovado](https://github.com/rafaelvalquer/Luminor_SBC/commit/e27956ee)

No Ryzen, o Bridge anterior aprovou c1000/60 s duas vezes a 10 CAPS em 1×4 e falhou c2000 com dois pacotes reversos ausentes. A fixture usou ptime de 50 ms e captura amostral. Serve como informação de bancada, com outro perfil de mídia e observabilidade. [Campanha](https://github.com/rafaelvalquer/Luminor_SBC/commit/81148144) · [Repetição](https://github.com/rafaelvalquer/Luminor_SBC/commit/db288343)

### Primeira janela selada G.729 de 30 minutos no Ryzen

Os dois replays do G.729 RC.1 4×1 c1640/1800 s a 10 CAPS reprovaram a folga pré-BYE/DELETE em uma direção reversa da NG 22250. A menor folga foi de 4,067 ms antes de BYE e 4,529 ms antes de DELETE, abaixo dos 20 ms exigidos. A direção recebeu e encaminhou os 8.200 quadros esperados. Foram conciliados 645.897.602 registros RTP e 39.242 direções estáveis, sem perda, duplicação ou reordenação observada. Passaram SIP/NG, o vínculo dos marcadores, os três recortes de payload e os 19.692 CDRs. O comparador de braço aprovado não foi emitido. Naquele momento, a maior janela auditada e aprovada para c1640 era de 300 s. A confirmação posterior de 600 s passou em dois replays. CPU média do SBC de 54,979% das quatro vCPUs, CPU do gerador de 56,489%, RSS de 515,74 MiB, SIP p99 de 5,323 ms e RTP p99 direcional de até 1,835 ms nos recortes. O diálogo reprovado encerrou por BYE a 1.330,490 s do início da janela. O relatório convencional de cabeçalhos e o replay monotônico registraram a mesma falha. [Manifesto](../EXECUTION_STATE.json)

## Gráficos do Ryzen

Os patamares de cinco minutos e a eficiência pareada usam recortes distintos. O gráfico de eficiência considera os braços elegíveis documentados na matriz, com CPU acumulada dos processos do SBC por pacote NG. A eficiência de escalabilidade por CPU exige uma série de capacidade com controle de uma CPU e gates iguais. Essa série ainda está pendente.

![Patamares Bridge de cinco minutos no Ryzen](ryzen-bridge-capacidade.png)

![Patamares G.729 aprovados por topologia](ryzen-g729-capacidade-atual.svg)

![Redução de CPU do SBC por pacote em pares válidos](ryzen-eficiencia-pareada-atual.svg)

![Chamadas simultâneas nominais por vCPU nos patamares aprovados](ryzen-chamadas-por-vcpu-aprovadas.svg)

O gráfico por vCPU divide as chamadas nominais aprovadas pelo orçamento de quatro vCPUs do SBC. Os pontos atuais são 188 Bridge, 250 PCMA, 212 PCMU e 410 G.729 por vCPU. As janelas e topologias estão nas legendas.

Gere novamente os SVGs com `python3 -B research/performance-lab-v3/results/plot_ryzen_summary.py`. Os gráficos usam o manifesto de execução e preservam os PNGs da rodada histórica.

## Comparativo por máquina

Uma tentativa anterior do controle G.729 nativo 1×4 c600 foi interrompida por concorrência. O replay do PCAP parcial contou 1.552 INVITEs com 200 e 1.380 BYEs com 200 ligados à oferta inicial, com 172 diálogos sem BYE observado no momento do corte. As rodadas posteriores aprovaram o par nativo c600. As tentativas c648 continuam inelegíveis pela concorrência durante a janela ou a drenagem. [Histórico e hashes](../EXECUTION_STATE.json)

CPU legada em percentual usa o orçamento de vCPUs do SBC. CPU candidata em segundos é a soma dos processos do SBC na janela indicada. O ganho de eficiência vem de pares elegíveis do SBC completo. As diferenças entre maior patamar legado e maior patamar do SBC completo descrevem o alcance das evidências de cada perfil.

### Ryzen 9 5950X, quatro vCPUs SBC

| Modalidade | Legado e duração | Candidata, maior aprovação completa | CPU legado | CPU candidata | Perda e latência da candidata | Ganho e decisão |
| --- | --- | --- | ---: | ---: | --- | --- |
| Bridge | c2000/300 s a 10 CAPS, mídia amostral | 4×1 c752/300 s. c832/90 s com outra revisão do SIPp | 81,076% | 331,92 s no c752 | Replay c752 íntegro, RTP p99 4,263 ms | 2×2 reduziu CPU/pacote em 11,13% e 12,95% em c688/90 s. Em c2000/300 s, 2×2 concluiu a carga e os recortes completos ultrapassaram 5 ms. |
| G.711 pass-through | c500/60 s a 10 CAPS, mídia amostral | 2×2 PCMA c1000/120 s e PCMU c848/90 s a 10 CAPS | 36,953% PCMA e 36,072% PCMU | 37,788% PCMA c1000 e 32,298% PCMU c848 | RTP p99 direcional de até 1,156 ms PCMA c1000 e 2,615 ms PCMU c848. | PCMU c848 passou em replay independente, com zero perdas e RSS de 381,95 MiB. São 6% mais chamadas que no c800 aprovado. PCMU c1000 reprovou latência. RTCP sob carga pendente. |
| G.729 pass-through | c500/60 s a 10 CAPS, mídia amostral. Controle 1×4 c624/300 s no Perfil F | RC.1 4×1 c1720/300 s a 10 CAPS com recepção SIPp exata. c1640/600 s com encaminhamento auditado. | 36,165% no legado c500. 17,929 µs/pacote NG no controle c624 | 63,849% e 527,21 MiB no c1720. 13,815 µs/pacote no 4×1 c624. | p99 RTP de até 4,234 ms em c1720, recepção integral nas duas pontas e zero erros de buffer UDP. | c1720 aprovado no par de afinidade, com CPU por pacote 1,24% menor e controle compartilhado reprovado em latência. No par c624, o 4×1 usou 22,95% menos CPU por pacote e 98,28 MiB a mais. |
| Transcoding Standard | c200/60 s a 10 CAPS | 1×4 Reference c600/120 s a 10 CAPS, aprovação exploratória | 33,525% | 54,382% e 436,05 MiB no c600 | RTP p99 direcional de até 49,743 ms. Tons, SIP/NG e CDR passaram. | Referência do par atual c600. Cauda RTP, voz real e RTCP sob carga ainda precisam de avaliação. |
| Transcoding Luminor | c200/60 s a 10 CAPS | 1×4 Optimized c600/120 s a 10 CAPS, aprovação exploratória | 31,402% | 53,494% e 433,98 MiB no c600 | RTP p99 direcional de até 56,876 ms. Tons, SIP/NG e CDR passaram. | 1,63% menos CPU SBC por pacote frente ao Standard no par c600, abaixo do filtro de 5%, com p99 RTP maior. Standard permanece a referência. |

Em quatro vCPUs, os pontos completos aprovados do Bridge equivalem a 188 chamadas nominais por vCPU em cinco minutos e 208 em 90 s, com outra versão do SIPp na janela curta. Para G.729, a RC.1 selada confirmou 410 chamadas por vCPU em dez minutos. O par com o controle 1×4 em c624 foi de 156 chamadas por vCPU em cinco minutos. A campanha separada de estabelecimento chegou a 160 CAPS em Bridge c256/30 s, com reserva RTP de 100%. A série de capacidade por CPU não foi executada porque a configuração ainda não passou na seleção de capacidade. [Resultados completos](SBC-COMPLETO.md) · [Par de transcoding histórico](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc39222/benchmarks/capacity-cps10/BENCHMARK_RESULTS.md#13-standard-versus-luminor-ryzen-transcoding-c200-janela-60-s)

### Hostinger, duas vCPUs SBC e duas para geração

O preflight confirma quatro vCPUs AMD EPYC 9355P, KVM e kernel Debian `6.12.118+deb13-amd64`. A remoção de quatro imagens temporárias de VM elevou o espaço livre em `/var/tmp` de 914.532 para 8.938.212 KiB, acima dos 2.319 MiB exigidos pelo Perfil F. A qualificação do gerador e a verificação do orçamento efetivo de CPU antecedem a comparação G.729. [Manifesto](../EXECUTION_STATE.json)

A Hostinger passou no preflight de disco, exclusividade e execução do wrapper SIPp 3.7.7. Em 30 s sem carga, as quatro vCPUs efetivas da sessão SSH tiveram steal de 0 a 0,067%, sem quota de CPU na hierarquia observada. A comparação 4×1 exige um gerador externo qualificado, pois essas quatro vCPUs correspondem ao orçamento exclusivo do SBC no Ryzen. A suíte retida contém o executor de tráfego misto. O executor monomodo da RC.1 ainda precisa ser disponibilizado para o ensaio. O steal precisa ser medido durante cada braço, pois a amostra em repouso não representa a janela de carga. [Preflight e hashes](../EXECUTION_STATE.json)

A consulta de 29/dez confirmou 4 vCPUs EPYC 9355P e 101 GiB livres na Hostinger. A Lightsail tem 2 vCPUs Xeon 8259CL, 962.276 KiB de RAM e 1,3 GiB livres. O controle roteado antigo entre as VPSs passou a 4 CAPS por 60 s, com 240 chamadas e sequência íntegra. As rodadas de stress registraram déficit de quadros entre as capturas. Os caminhos temporários do runtime e da calibração estão ausentes nos dois hosts. A qualificação do próximo gerador exige confirmar envio, recebimento, perdas e margem no volume da oferta pretendida, com capturas por perna e sem publicar listeners SIP/RTP na rede pública. [Calibração histórica](https://github.com/rafaelvalquer/Luminor_SBC/blob/2899e98/lab/performance/PERFORMANCE_RESULTS.md) · [Manifesto](../EXECUTION_STATE.json)

| Modalidade | Legado A a 10 CAPS | CPU e RSS no legado A | Qualidade amostral no legado | Candidata e situação |
| --- | --- | --- | --- | --- |
| Bridge | c2000, 3×1800 s | 82,776–88,143%, 301,76–316,69 MiB | SIP p99 30,473–137,038 ms. RTP p99 11,051–48,399 ms, zero perdas amostrais | Sem par monomodo da candidata. Gerador historicamente até 94,889% |
| G.711 pass-through | c1000, 3×1800 s | 51,568–53,134%, 1.149,18–1.156,98 MiB | SIP p99 53,981–87,050 ms. RTP p99 5,522–7,347 ms, zero perdas amostrais | Sem par monomodo da candidata |
| G.729 pass-through | c1000, 3×1800 s após duas falhas | 49,444–55,730%, 1.147,05–1.152,83 MiB | SIP p99 73,067–174,937 ms. RTP p99 5,586–7,044 ms, zero perdas amostrais nas aprovações | Sem par monomodo da candidata. Steal de 4,576–7,885% nas aprovações |
| Transcoding Standard | c100, 3×1800 s | 18,666–19,621%, 194,68–212,07 MiB | SIP p99 2,876–3,795 ms. RTP p99 41,435–45,083 ms, zero perdas amostrais | Standard passou misto 13+13 CAPS/300 s. Resultado misto separado |
| Transcoding Luminor | c100, 3×1800 s | 18,166–18,517%, 203,82–209,84 MiB | SIP p99 2,851–3,179 ms. RTP p99 42,712–45,176 ms, zero perdas amostrais | Luminor reprovou latência no misto corrigido 13+13 CAPS/300 s. Nova ordem requer espaço e steal comparável |

[Brutos Hostinger](https://github.com/rafaelvalquer/Luminor_SBC/tree/3dc39222/benchmarks/capacity-cps10/results/hostinger) · [Resultados da carga mista](HOSTINGER-RC2-BYE.md)

Na ordem inversa Optimized → Standard a 13+13 CAPS por 300 s, cada braço concluiu 7.800 chamadas, drenou as sessões e reprovou o p99 interno de 5 ms em ambas as classes. O steal médio nas CPUs do SBC foi de aproximadamente 23,68% e 16,02%, respectivamente. O par é inelegível para atribuir diferença à engine. O Standard da primeira ordem permanece como a referência aprovada nesse perfil de oferta. [Ordem inversa](HOSTINGER-RC2-BYE.md#controle-standard-na-ordem-inversa)

### AWS Lightsail, uma vCPU SBC e uma para geração

A revalidação SSH confirmou a instância funcional com duas vCPUs Xeon 8259CL, 962.276 KiB de RAM total e aproximadamente 1.312 MiB livres no volume de `/var/tmp`. O ambiente continua abaixo do orçamento da candidata 4×1 e do espaço do Perfil F. Os créditos de CPU seguem sem medição. [Manifesto](../EXECUTION_STATE.json)

| Modalidade | Legado B a 10 CAPS/60 s | CPU e RSS do legado | SIP / RTP p99, ms | Candidata e situação |
| --- | --- | --- | --- | --- |
| Bridge | c625 | 90,577%, 178,99 MiB | 44,589 / 54,149 | Capacidade do SBC completo bloqueada no preflight |
| G.711 pass-through | c50 | 11,712%, 125,18 MiB | 14,748 / 0,425 | Capacidade do SBC completo bloqueada no preflight |
| G.729 pass-through | c500 | 72,949%, 172,07 MiB | 122,244 / 20,020 | Capacidade do SBC completo bloqueada no preflight |
| Transcoding Standard | c100 | 57,237%, 178,08 MiB | 21,612 / 63,389 | Uma aprovação e uma repetição histórica degradada. Sem comparação da candidata |
| Transcoding Luminor | c100 | 54,644%, 194,54 MiB | 16,454 / 63,338 | Uma aprovação e uma repetição histórica degradada. Sem comparação da candidata |

Todas as aprovações acima tinham zero perdas estimadas na mídia amostral. A VM de duas vCPUs foi usada para funcionalidade. A campanha do SBC completo requer infraestrutura com a folga de memória e disco do Perfil F e acesso a créditos para interpretar a CPU. [Brutos Lightsail](https://github.com/rafaelvalquer/Luminor_SBC/tree/3dc39222/benchmarks/capacity-cps10/results/lightsail)

## Integração e rollback

A topologia 4×1 da pesquisa usa afinidade por shard, quatro sockets NG e pools RTP disjuntos. A composição W2 da revisão 43a924bf usa modo, set, nó e geração por tentativa. Uma prova de integração deve aplicar a topologia apenas aos relays W2, preservar os endpoints e pools Standard e validar reoferta, failover, RTCP, drenagem e retorno 1×4. O PREPARE diferido da W2 aceita RTP/AVP. Sessões SDES seguem pelo Standard. A VM RC.1 da revisão 2c57e292 cobre o ciclo de instalação e rollback do pacote. O contrato W2 exige uma regressão própria.

A EXP-113 é a variante Optimized do RC.2 já testado no par c600. A biblioteca compartilhada expõe a ABI de quadro unitário. O lote de oito contextos depende de ligação estática e integração explícita. No SBC a economia de CPU por pacote foi de 1,63% e o p99 RTP foi de 56,876 ms no Optimized e 49,743 ms no Reference. O próximo gate do codec é o canário de voz b109f427 com verificação das bibliotecas carregadas. O material licenciado permanece no laboratório.

O recorte experimental é reproduzível com o runtime selado, o lançador e o manifesto da execução. No pacote persistente, a escolha da topologia deve ocorrer por perfil antes da admissão e manter o conjunto NG durante o diálogo. O perfil de referência preserva seu próprio inventário de binários e configurações. A validação da integração deve conferir faixas disjuntas de portas, política nftables, IPs locais e consistência dos pools RTP antes de iniciar os daemons. [Contrato multi-instância](../multi-instance/README.md)

Os gates funcionais já cobrem seleção de conjunto, CANCEL, re-INVITE, encerramento individual, isolamento entre instâncias e RFC 4733 em partes do laboratório. A integração pede regressão com a mesma configuração escolhida, incluindo failover, NAT, RTCP, DTMF, fluxos CDR e rollback em instalação persistente. CPU de banco foi coletada à parte em uma amostra de cgroup. Os números de CPU do SBC incluem as engines e os processos administrativos da janela, e o orçamento do PostgreSQL está registrado separadamente. O tempo por worker individual ainda depende de instrumentação qualificada. [Critérios](../COMPLETION_CRITERIA.md)

Para reverter em bancada, aguarde a drenagem e execute o mesmo manifesto com uma instância. Para reverter uma instalação futura, suspenda a admissão, verifique zero sessões em cada porta NG e a drenagem do spool, restaure o pacote e a configuração de referência e valide uma chamada completa com mídia nos dois sentidos, CDR e liberações de portas antes de reabrir. As janelas curtas aprovadas sustentam a seleção por eficiência em laboratório. A homologação comercial depende da bancada dedicada e dos gates do produto.


### Localização da cauda G.729 no Ryzen

O replay conciliou tupla RTP, instância e payload idêntico entre entrada e saída na janela útil original de três recortes. A tabela conta pares com diferença superior a 5 ms, por instância e nas duas direções.

| Carga e recorte | NG 22250 (ida / volta) | NG 22251 | NG 22252 | NG 22253 |
| --- | ---: | ---: | ---: | ---: |
| c624, recorte 1 | 98 / 161 | 0 / 0 | 0 / 0 | 0 / 0 |
| c640, recorte 1 | 105 / 156 | 0 / 0 | 0 / 137 | 152 / 165 |
| c648, recorte 3 | 87 / 0 | 43 / 148 | 201 / 0 | 95 / 0 |

Em c640 as rajadas ocorreram em instantes diferentes, entre 345 e 430 ms do recorte. Em c648 apareceram entre 1.145 e 1.170 ms. A NG 22252 apresentou uma lacuna de egresso de 25,338 ms na direção de ida, com 201 ingressos durante a lacuna. A captura permite selecionar instância e amostra para instrumentação. Atribuir a latência à fila UDP, ao escalonamento ou ao processamento ainda requer timestamps dentro do dataplane. Os p99 oficiais permanecem 5,085 ms e 5,389 ms em c640 e c648. [Método e hashes](../EXECUTION_STATE.json)


### G.729 c624 por cinco minutos no Ryzen

Par 4×1 → 1×4 no Perfil F completo em WSL2. A revisão congelada foi `548b0a45`, com quatro vCPUs, oito shards SIPp e a mesma janela sustentada de 300 s. O comparador aceitou os dois braços com cobertura obrigatória do host e replay monotônico. Ambos concluíram e drenaram 3.676 chamadas a 10,0 CAPS. Foram auditados 45.876.482 registros RTP em cada braço, com payload íntegro, sem perda detectada e zero sessões residuais.

| Métrica | Legado 1×4 | Candidata 4×1 |
| --- | ---: | ---: |
| Chamadas ativas médias | 625,003 | 625,007 |
| CPU do SBC por pacote NG | 17,929 µs | 13,815 µs |
| CPU do RTPengine por pacote NG | 17,034 µs | 12,903 µs |
| RSS somado do SBC | 335,96 MiB | 434,24 MiB |
| Pico amostrado de PSS do SBC | 256,45 MiB | 278,01 MiB |
| Pico amostrado de memória privada do SBC | 238,39 MiB | 238,76 MiB |
| Pico amostrado do cgroup da rodada | 2.077,96 MiB | 1.861,41 MiB |
| P99 SIP de estabelecimento | 2,014 ms | 2,667 ms |
| Maior p99 RTP direcional entre recortes | 0,538 ms | 3,970 ms |
| Maior jitter de entrada registrado pelo comparador | 13,646 ms | 13,169 ms |

O 4×1 usou **22,95% menos CPU do SBC por pacote**. O RSS somado cresceu **29,25%**, ou 98,28 MiB. Em 27 amostras de `smaps_rollup` por braço, o pico de PSS subiu **8,41%** e o de memória privada subiu **0,15%**. O cgroup inclui o gerador e os demais processos da rodada. A ocupação das CPUs observadas no guest foi de 23,237% no controle e 7,206% na candidata. O SIPp também consumiu menos CPU no braço candidato, de 19,168 para 14,978 µs por pacote NG. Registre essa variação ao interpretar a magnitude da economia. As comparações anteriores de 90 s corroboram a direção do ganho, com magnitudes diferentes. Ambos os braços aprovaram o mesmo patamar. [Hashes e artefatos](../EXECUTION_STATE.json)

## G.729 c640 com prioridade do spool CDR

O G.729 4×1 do Perfil F com `nice=5` só no spool passou c640/90 s a 10 CAPS. Concluiu 1.592 chamadas com média de 641,022 ativas e zero resíduos. Os replays passaram mídia, SIP/NG, CDR e cobertura dos monitores, com 20.377.602 registros RTP e p99 direcional de até 4,576 ms. CPU de 13,697 µs por pacote NG e RSS de 433,93 MiB. O teste c672 usa a mesma configuração. A referência sustentada continua c624/300 s. Na rodada anterior com prioridade padrão, o primeiro recorte havia registrado p99 de 5,085 ms na volta. Na variante, os p99 ida/volta nos três recortes foram 4,576/3,465 ms, 1,252/0,909 ms e 1,148/0,837 ms. A execução comprova o patamar de 90 s. A variação entre rodadas ainda impede atribuir todo o ganho de latência à prioridade. [Manifesto](../EXECUTION_STATE.json)

O G.729 4×1 com prioridade experimental do CDR passou c672/90 s a 10 CAPS. Concluiu 1.624 chamadas e drenou a zero, com média de 673,022 ativas, p99 RTP direcional de 3,175 ms, CPU de 14,262 µs por pacote NG, RSS de 438,26 MiB e CDR conciliado. O próximo ponto é c704, 88 chamadas por shard, para manter os oito shards sem arredondamento do alvo. c624 segue como maior comparação pareada de cinco minutos. [Manifesto](../EXECUTION_STATE.json)

A variante 4×1 com spool em nice 5 também passou c704/90 s a 10 CAPS. O replay conciliou 23.316.482 registros RTP em 3.172 direções estáveis, com p95/p99 RTP de até 1,353/1,899 ms e jitter p95/p99 de 9,950/11,422 ms. O c704 equivale a 176 chamadas nominais por vCPU e a 80 chamadas a mais que o ponto pareado c624, em uma janela mais curta. A medição de cinco minutos continua em c624. [Manifesto](../EXECUTION_STATE.json)

Em c752/90 s, o 4×1 também aprovou SIP/NG, CDR e 25.628.162 registros RTP em 3.268 direções estáveis. P95/p99 RTP de 1,195/1,973 ms e jitter p95/p99 de 10,267/11,690 ms. São 188 chamadas nominais por vCPU nesta janela. O c752 é 20,51% maior que o patamar de c624 do par sustentado, com duração de 90 s frente a 300 s. O teste ainda não determina o ganho de capacidade sustentada. [Manifesto](../EXECUTION_STATE.json)

O c800/90 s passou com 200 chamadas nominais por vCPU. Os replays conciliaram 28.032.002 registros em 3.364 direções estáveis. O maior p95/p99 RTP direcional foi 1,563/4,039 ms e o jitter p95/p99 de até 10,734/12,677 ms. O maior patamar de cinco minutos permanece c624 enquanto a rampa curta segue. [Manifesto](../EXECUTION_STATE.json)

## G.729 c1500 no Ryzen

O replay independente aprovou G.729 4×1 c1500/180 s a 10 CAPS, com média de 1.501,017 sessões, 3.352 chamadas concluídas e zero resíduos. O replay conciliou 100.560.002 registros RTP em 6.564 direções estáveis, SIP/NG monotônico, payload amostral, CDR e cobertura dos monitores. P99 RTP direcional de 3,497 ms e CPU de 12,901 µs por pacote NG. Próxima carga c2000/300 s a 10 CAPS, com o mesmo orçamento e quatro shards. Para PCMA e PCMU, a folga de CPU e a mídia dos c500 permitem adotar c1000/120 s como próximo alvo, em rodadas separadas, após o G.729.

O SBC usou 48,377% de quatro vCPUs e 501,60 MiB de RSS. O SIPp usou 48,113% de quatro CPUs próprias. RTP p95/p99 de até 2,669/3,497 ms por direção e jitter p95/p99 de até 10,144/11,861 ms. Os quatro shards substituíram os oito usados em c800 para atingir exatamente c1500. O resultado equivale a 375 chamadas nominais por vCPU por 180 s. A evidência de cinco minutos ainda está em c624. [Manifesto](../EXECUTION_STATE.json)

### Pausas de egresso no G.729 c2000 passivo

O mesmo auditor arquivado do c1800 verificou os três PCAPs de cada braço G.729 c2000/300 s do Ryzen. Ele exigiu os hashes dos recortes, zero descartes do tcpdump e ausência de truncamento no limite da amostra. A classificação das duas rodadas segue registrada no manifesto. [Evidências](../EXECUTION_STATE.json)

| Recorte RTP | Maior pausa com ingresso, referência ETH_P_IP | Maior pausa com ingresso, contraprova ETH_P_ALL |
| --- | ---: | ---: |
| 1 | 3,603 ms | 6,465 ms |
| 2 | 3,530 ms | 2,353 ms |
| 3 | 2,501 ms | 2,659 ms |

No recorte 1 da contraprova, a NG 22250 teve 300 ingressos entre os registros de egresso 413140 e 415506. No mesmo intervalo as NG 22251, 22252 e 22253 tiveram 331, 315 e 424 egressos. As quatro pausas máximas por instância no recorte ficaram entre 4,973 e 6,465 ms. O intervalo da NG 22250 começou cerca de 2,258 s após o início da sustentação. A sonda do Console iniciou em 0,148 s e confirmou em 2,943 s. Na referência, as pausas do primeiro recorte também caíram entre início e confirmação dessa sonda. Esses dados localizam os intervalos que precisam de correlação com o escalonador e o caminho UDP. A atribuição entre variante, serviços e coletor exige uma prova pareada com a instrumentação no mesmo recorte.

### Latência do primeiro recorte G.729 c2000 por instância

O replay restringiu o pareamento RTP ao par UAC/UAS de cada shard, conferiu seu set e sua porta NG e reproduziu o p99 global registrado nas duas rodadas. A soma dos pares por NG coincidiu com a contagem do cálculo global. [Prova e hashes](../EXECUTION_STATE.json)

| Porta NG | CPU do SBC no Ryzen | Referência ETH_P_IP, p99 ida / volta | Contraprova ETH_P_ALL, p99 ida / volta |
| --- | ---: | ---: | ---: |
| 22250 | 16 | 0,694 / 0,885 ms | 5,298 / 6,664 ms |
| 22251 | 18 | 0,908 / 0,875 ms | 3,502 / 4,460 ms |
| 22252 | 20 | 1,644 / 1,488 ms | 7,340 / 6,456 ms |
| 22253 | 22 | 1,906 / 1,558 ms | 6,428 / 4,184 ms |

O maior p99 de ida ocorreu na NG 22252. Na NG 22250 coincidiram o maior p99 de volta e o maior intervalo sem egresso do recorte. Os dois alvos são úteis para ligar os pacotes lentos a eventos do poller em uma prova posterior. As rodadas têm escopo diagnóstico. Atribuir efeito ao coletor ou medir ganho de capacidade exige um par elegível.

Os três intervalos do sampler que abrangem o primeiro recorte mediram até 81,967% de ocupação por vCPU no passivo e 80,165% na referência. Os maiores percentuais de softirq foram 15,254% e 18,898%, respectivamente. O guest registrou zero steal. O maior percentual de ocupação no passivo foi na vCPU 18, da NG 22251. Nessa NG, os p99 de ida e volta ficaram abaixo de 5 ms. A granularidade de aproximadamente 1 s exige correlacionar o tracefs com a captura para atribuir cada pausa. [Contadores](../EXECUTION_STATE.json)

A retomada confirmou o replay arquivado de G.729 c2000. Na NG 22250, a pausa de egresso durou 6,465 ms. Os 300 ingressos da direção de ida do shard 0 reapareceram com o payload íntegro. O p95 de drenagem foi de 4,461 ms a partir do primeiro egresso após a pausa. As outras três instâncias encaminharam 1.070 pacotes no mesmo intervalo. [Hashes](../EXECUTION_STATE.json)

### Primeira coleta de escalonamento G.729 c2000

O diagnóstico G.729 RC.1 4×1 c2000/300 s a 10 CAPS terminou com 5.052 chamadas concluídas, zero falhas SIP e zero sessões residuais. O executor marcou INVALID_MEASUREMENT. O primeiro recorte teve p99 de 12,051 ms na ida e 9,072 ms na volta. O tracefs sobrescreveu 427.049 eventos nas quatro CPUs e os dois auditores recusaram o rastreio. Os 1.951.079 eventos softirq foram 98,08% dos 1.989.243 eventos retidos. A varredura do primeiro recorte não encontrou pausa de egresso acima de 5 ms com ingresso simultâneo. A causa da latência permanece indeterminada. O próximo diagnóstico desliga a coleta softirq e preserva os eventos de escalonamento. A CPU média do SBC foi de 77,741% sobre quatro vCPUs, com RSS de 547,53 MiB e SIP p99 de 126,397 ms. As três capturas RTP registraram zero descartes e ficaram abaixo do teto. A coleta é diagnóstica e inelegível para capacidade. [Manifesto](../EXECUTION_STATE.json)

### Escalonamento nas pausas da NG 22253 e 22251

A coleta revisada G.729 4×1 c2000/300 s a 10 CAPS terminou sem eventos tracefs perdidos. A NG 22253 ficou 11,666 ms sem egresso. O poller aguardou CPU por 11,611 ms nesse intervalo. A NG 22251 teve pausa de 6,336 ms e espera de 2,617 ms. As duas esperas tiveram a CPU atribuída pelo escalonador a threads da Management API, confirmadas pela mesma geração de TID nas duas bordas. Os 539 e 119 ingressos foram encaminhados com payload íntegro. Softirq fica sem atribuição nesta coleta. A rodada passou no replay de escalonamento e permaneceu inválida para capacidade. O p99 RTP chegou a 34,322 ms. A próxima hipótese é reduzir a prioridade da API no laboratório e medir SIP, RTP, CDR e Console sob o mesmo orçamento. SBC com CPU de 69,621% das quatro vCPUs, 490,12 MiB de RSS e SIP p99 de 52,183 ms. O p95 de drenagem a partir da retomada do egresso foi de 10,683 ms na NG 22253 e 1,509 ms na NG 22251. A incerteza máxima da associação entre relógios foi de 0,603 ms. [Hashes e vereditos](../EXECUTION_STATE.json)

### Ordem SIP/NG no G.729 c2000 passivo

O diagnóstico da revisão bb5622e8 vinculou cada captura do sidecar ao PCAP original. O braço ETH_P_IP repetiu a falha de correlação de um ciclo NG com as duas pernas SIP. O braço ETH_P_ALL aprovou 15.156 operações NG, 10.104 pernas SIP com BYE confirmado e 1.263 chamadas por porta NG. A auditoria convencional da mídia contínua passou com 202.080.002 registros e 9.962 direções estáveis. A primeira janela teve p99 RTP direcional de 5,834 ms frente ao gate de 5 ms. A carga continua inelegível. A origem da falha do controle exige reprodução pareada. [Manifesto](../EXECUTION_STATE.json)

O replay monotônico integral confirmou o resultado de ordem e conciliou 5.052 origens CDR. O p99 SIP inbound na janela sustentada foi de 5,398 ms. O fio foi relido e confirmou novamente 202.080.002 registros e 9.962 direções sem perda, duplicação, reordenação ou divergência de identidade. O primeiro gate de payload reprovou por latência de 5,834/5,584 ms. Os outros dois recortes passaram. [Manifesto terminal](../EXECUTION_STATE.json)

### Primeira rodada G.729 c2000/300 s

A primeira rodada G.729 4×1 c2000/300 s concluiu 5.052 chamadas, média de 2.001,037 ativas, e drenou a zero. CPU de 66,739% no SBC e 64,059% no gerador, com quatro CPUs reservadas para cada um. A captura contínua registrou 202.080.002 quadros e zero descartes. Os recortes completos 1 e 3 tiveram p99 direcional de até 4,665 ms. O recorte 2 atingiu um milhão de registros após 2,498 s de coleta. A observação externa registrou um processo concorrente no WSL 77,334 s após o fim registrado pelo executor, durante a finalização do lançador. Preserve INVALID_MEASUREMENT. A repetição mantém 10 CAPS, a janela útil dos recortes e o limite de 5 ms, com teto de dois milhões para a captura. [Manifesto](../EXECUTION_STATE.json)

### Segunda rodada G.729 c2000 e refinamento

A segunda rodada G.729 4×1 c2000/300 s teve a sustentação interrompida por atividade concorrente no WSL. Concluiu 937 de 2.939 chamadas criadas. O único recorte completo antecedeu a interferência e não atingiu o teto ampliado de dois milhões. Seus p99 RTP de 5,680 ms na ida e 5,424 ms na volta ficaram acima de 5 ms. A rodada é inválida para capacidade e o recorte é evidência diagnóstica. A próxima carga refina em c1800/300 s a 10 CAPS, com quatro shards e a bancada exclusiva. [Manifesto](../EXECUTION_STATE.json)

O c1800/300 s G.729 4×1 foi interrompido por atividade em outra distribuição WSL 57,638 s após o início da sustentação. O único recorte completo anterior ao corte teve p99 RTP de 3,333 ms na ida e 4,017 ms na volta, sem descarte de captura. A rodada permanece inválida. O maior patamar desta candidata validado integralmente é c1500/180 s. A repetição c1800 depende de uma janela exclusiva de aproximadamente 15 minutos no Ryzen. [Manifesto](../EXECUTION_STATE.json)

Os hashes dos dois resultados históricos c2000 e do c1800 sem concorrência foram reconferidos. Os dois c2000 usaram pools 32000–41999 sem admissão selada. A primeira rodada perdeu a integridade de um recorte no teto de um milhão de pacotes. A segunda foi interrompida e o recorte anterior à interferência já excedia 5 ms. A nova candidata usa pools 22400–32399 abaixo da faixa efêmera efetiva e admissão selada, com teto de dois milhões por recorte e os mesmos critérios de qualidade. A evidência disponível justifica uma comparação desse perfil novo, com exclusividade e sem repetição automática se falhar. A troca de pools ainda não tem efeito sobre latência comprovado. [Candidata](https://github.com/rafaelvalquer/Luminor_SBC/commit/3f1c5ebb)

### Repetição c1800 sem concorrência

A repetição c1800/300 s G.729 4×1 manteve média de 1.801,012 sessões, concluiu 4.852 chamadas e drenou a zero, com a bancada livre. CPU SBC de 59,34% das quatro vCPUs, gerador de 58,024%, RSS de 525,20 MiB e CDR aprovado. O primeiro recorte completo falhou o gate direcional de 5 ms, com 8,024/5,232 ms. As outras duas janelas ficaram abaixo do limite. A captura contínua reportou 174.672.002 registros e zero descartes. O próximo teste é c1640/300 s a 10 CAPS, quatro shards com 410 chamadas cada. O replay por instância encontrou uma lacuna de egresso de 14,132 ms na NG 22252 no primeiro recorte. Houve 155 ingressos para essa instância e 960 egressos somados nas outras três. A captura permaneceu ativa durante a lacuna. A lacuna começou 2,322 s após o início da janela, durante a sonda do console, que esteve em execução entre 0,112 s e 2,899 s. As duas provas c1640 também coletaram o primeiro recorte com a sonda ativa e tiveram p99 direcional inferior a 5 ms. A coincidência no c1800 não identifica a causa da pausa. [Manifesto](../EXECUTION_STATE.json)

### Limite observado em c1640/300 s

A auditoria c1640/300 s confirmou a reprovação no gate pré-BYE. Uma das 2.712 direções elegíveis, na NG 22253, entregou 8.200 pacotes em cada perna sem discrepância, mas o último RTP antecedeu o BYE em 18,761 ms e o DELETE em 19,342 ms, frente ao mínimo de 20 ms. O replay monotônico confirmou o mesmo resultado. SIP/NG, CDR, payload amostral e pares RTP passaram, com p99 direcional de 3,108 ms. A próxima rodada confirma c1500/300 s, em vez de escalar para c1720. O SBC consumiu 53,655% das quatro vCPUs, com RSS de 513,55 MiB e 4.692 chamadas concluídas. O critério da janela pré-BYE segue obrigatório mesmo com p99 amostral dentro do limite. [Manifesto](../EXECUTION_STATE.json)

O filtro de tuplas negociadas contou os mesmos 8.200 quadros em cada trecho da direção que falhou. O último RTP entrou 32,163 ms antes do BYE, após um intervalo de 137,901 ms no ingresso. Levou 13,402 ms para sair. O atraso desse pacote consumiu a margem pré-BYE, apesar do p99 amostral aprovado. A captura localiza os dois intervalos, e a causa interna da fila ainda depende de instrumentação por pacote.

### Confirmação c1500 por cinco minutos

A auditoria independente confirmou G.729 4×1 c1500/300 s a 10 CAPS. Foram 4.552 chamadas concluídas, média de 1.501,013 ativas e zero resíduos. O replay conciliou 136.560.002 registros RTP em 8.962 direções estáveis, o gate pré-BYE, SIP/NG monotônico e CDR. CPU SBC de 49,708% das quatro vCPUs, gerador de 51,538% em quatro CPUs próprias, RSS de 500,27 MiB e p99 RTP direcional de 2,437 ms. c1500 é o maior patamar sustentado comprovado da candidata. A próxima carga é G.711 PCMA 2×2 c1000/120 s a 10 CAPS. Os recortes tiveram p95/p99 RTP de 1,684/2,437 ms e jitter p95/p99 de 9,657/11,539 ms. A eficiência foi de 13,255 µs de CPU do SBC por pacote NG e 375 chamadas nominais por vCPU. O par com o legado em c624 continua como a medida de economia na mesma carga. [Manifesto](../EXECUTION_STATE.json)

### Confirmação com admissão selada

A auditoria confirmou G.729 4×1 com admissão selada no Ryzen em c1500/300 s a 10 CAPS. Foram 4.552 chamadas concluídas, média de 1.501,012 ativas e zero sessões residuais. O replay monotônico conciliou SIP/NG, CDR e 136.560.002 registros RTP em 8.964 direções estáveis, além de confirmar os dois observadores de host. CPU do SBC de 48,667% das quatro vCPUs, RSS de 507,11 MiB e RTP p99 direcional de até 2,988 ms. O SIP p99 foi de 7,792 ms. O RTP ficou íntegro no replay e preservou o intervalo mínimo de 20 ms, com 114,343 ms até BYE e 114,967 ms até DELETE. O gerador usou 49,744% de quatro CPUs próprias. [Manifesto e hashes](../EXECUTION_STATE.json)

As duas execuções sustentaram 375 chamadas nominais por vCPU. Frente ao perfil 4×1 anterior no mesmo alvo, o custo observado caiu de 13,255 para 12,978 µs de CPU do SBC por pacote NG, uma diferença de 2,09%. O RSS subiu 6,84 MiB e o p99 RTP direcional passou de 2,437 ms para 2,988 ms. A admissão e os pools mudaram, assim como o teto de recorte de 2 milhões para 800 mil registros, que ficou acima dos recortes nas duas execuções. O ensaio confirma capacidade no perfil selado. A comparação de eficiência com o legado 1×4 continua vinculada ao par c624. [Referência e nova execução](../EXECUTION_STATE.json)

A auditoria independente confirmou 1.640 chamadas G.729 simultâneas por 300 s a 10 CAPS no Ryzen, com a RC.1 4×1 e admissão selada. Foram 4.692 concluídas, média de 1.641,012 ativas e zero resíduos. O replay monotônico aprovou SIP/NG, CDR e 153.897.602 registros RTP, com folga mínima de 140,045 ms antes de BYE e 140,505 ms antes de DELETE. O SBC usou 52,482% de quatro vCPUs e 516,85 MiB de RSS. O RTP p99 direcional nos recortes foi de até 4,176 ms. Foram **410 chamadas nominais por vCPU**, 9,33% acima do c1500 selado já auditado. O custo por pacote NG foi de 12,801 µs de CPU do SBC. Este é o resultado histórico de 300 s. A confirmação posterior de 1.800 s reprovou a folga pré-BYE e a de 600 s passou. [Resultado e hashes](../EXECUTION_STATE.json)

### Refinamento G.729 c1720 no Ryzen

O G.729 RC.1 4×1 c1720/300 s a 10 CAPS concluiu 4.772 chamadas, com 1.721,729 ativas em média, zero falhas SIP e zero sessões residuais. O primeiro recorte teve p99 RTP de 12,318/11,212 ms. A captura contínua em E: fechou com 164.156.802 registros e zero descartes. O executor marcou INVALID_MEASUREMENT, portanto o replay de aprovação foi recusado. Na maior pausa de egresso, 8,049 ms na NG 22252, os 168 ingressos foram encaminhados com payload íntegro e p95 de drenagem de 6,254 ms após o primeiro egresso. As demais instâncias encaminharam 1.157 pacotes nesse intervalo. O maior patamar aprovado continua c1640/600 s. No primeiro recorte, 1.718 de 1.724 fluxos avaliados nos shards 0 e 1 excederam p95 de 5 ms. Nos shards 2 e 3, 2 de 1.724 excederam. Os 206.444 pares de payload foram conciliados sem divergência. A maior pausa isolada ocorreu no shard 2, enquanto a cauda por fluxo se concentrou nos shards 0 e 1. [Manifesto](../EXECUTION_STATE.json)

## G.711 2×2 c1000 no Ryzen

O PCMU 2×2 c1000/120 s concluiu 2.252 chamadas e drenou a zero. A bancada ficou livre, os três recortes foram íntegros e o p99 RTP de ida chegou a 6,311 ms no primeiro, acima dos 5 ms. CPU SBC de 34,076% das quatro vCPUs, gerador de 34,628% e RSS de 396,07 MiB. O replay localizou 15,181 ms sem egresso na NG 22251, com quatro ingressos e 222 egressos na outra instância. Preserve o veredicto inválido do executor e a reprovação de latência dos recortes. Refine PCMU abaixo de 1.000. Se o replay do PCMA c1000 passar, a próxima carga PCMA será c1500/180 s. [Manifesto](../EXECUTION_STATE.json)

O replay confirmou G.711 PCMA 2×2 c1000/120 s a 10 CAPS. A rodada concluiu 2.252 chamadas e drenou a zero. Foram conciliados 45.040.002 registros RTP em 4.362 direções estáveis, além de SIP/NG, CDR e os monitores. P99 de 1,156 ms, CPU SBC de 37,788% das quatro vCPUs e RSS de 387,63 MiB. O PCMA avança a c1500/180 s. PCMU c1000 ultrapassou o gate RTP e será refinado em c800/90 s. O replay PCMA conservou os payloads auditados, sem perda ou reordenação observada. O p95 RTP direcional foi de até 0,551 ms. Jitter p95/p99 de 10,133/12,098 ms. O custo foi de 15,115 µs por pacote NG. Os recortes não contêm SR/RR. [Manifesto](../EXECUTION_STATE.json)

O PCMA 2×2 c1500/180 s concluiu 3.352 chamadas e drenou a zero. O primeiro recorte íntegro registrou p99 RTP direcional de 11,790/8,476 ms, acima dos 5 ms. CPU SBC de 50,647% das quatro vCPUs, gerador de 50,236%, RSS de 428,47 MiB e zero descartes na captura contínua. O maior patamar PCMA aprovado continua c1000/120 s. O PCMU c800 está na fila para refinar seu limite. [Manifesto](../EXECUTION_STATE.json)

A auditoria independente aprovou PCMU 2×2 c800/90 s a 10 CAPS. Foram 1.752 concluídas, média de 801,017 ativas, zero resíduos, 28.032.002 registros RTP conciliados, SIP/NG e CDR aprovados. O p99 RTP direcional foi de 2,720 ms e a CPU do SBC de 30,368% das quatro vCPUs. O próximo ensaio é PCMA c1248/150 s, entre os patamares c1000 aprovado e c1500 reprovado. O SBC mediu 15,183 µs por pacote NG e 379,56 MiB RSS. RTP p95 de até 1,207 ms e jitter p95/p99 de 10,311/12,355 ms. SR/RR ausente nos recortes. [Manifesto](../EXECUTION_STATE.json)

O PCMA 2×2 c1248/150 s concluiu 2.800 chamadas e drenou a zero. P99 RTP de 10,432 ms na ida e 6,377 ms na volta no primeiro recorte íntegro. CPU SBC de 45,522% e RSS de 408,63 MiB. O replay localizou 12,182 ms sem egresso na NG 22251, com quatro ingressos e 355 egressos na outra instância. O maior patamar PCMA independente permanece c1000/120 s. O PCMU refina em c900/120 s após a aprovação de c800/90 s. [Manifesto](../EXECUTION_STATE.json)

O PCMU 2×2 c900/120 s concluiu 2.152 chamadas e drenou a zero. O primeiro recorte íntegro registrou p99 RTP de 6,296 ms antes de o monitor local perder a confirmação no fechamento. A rodada ficou inválida. CPU SBC de 31,861% e RSS de 388,07 MiB. O maior patamar PCMU com auditoria aprovada permanece c800/90 s. A próxima etapa Ryzen executa o par Standard e Luminor RC.2 c200/60 s na revisão comum com o auditor corrigido. [Manifesto](../EXECUTION_STATE.json)

## Transcoding 1×4 no Ryzen

O canário de voz sintética RC.2 passou nos quatro braços Reference e Optimized, em 1×4 e 2×2. Cada braço comprovou quatro grupos SIP/NG, reoferta, CANCEL, BYE, 444 pacotes de voz por fase e drenagem do namespace. O manifesto conferiu. O escopo é continuidade e decodificação de voz sintética. Fidelidade, isolamento de payload, gate tonal e capacidade continuam sem aprovação por esta prova. [Manifesto](../EXECUTION_STATE.json)

Luminor RC.2 1×4 c600/120 s a 10 CAPS passou nos gates exploratórios de áudio, SIP/NG, CDR e drenagem. Concluiu 1.852 chamadas, média de 601,017 ativas, com zero sessões residuais. CPU de 53,494% no SBC e 25,038% no gerador, RSS de 433,98 MiB. A auditoria conciliou 22.224.002 registros RTP em 3.562 direções estáveis, com p99 direcional de até 56,876 ms. A cauda subiu em relação a c400. A próxima rodada é o controle Standard c600/120 s na mesma revisão, após liberar o Ryzen.

SIP p99 de 7,970 ms, RTP p95 de 48,818 ms e jitter p95/p99 de 10,282/11,690 ms nos recortes. A ocupação média por vCPU do SBC ficou entre 55,356% e 55,433%. O p99 RTP de ida excedeu 43 ms nos três recortes. O de volta chegou a 56,876 ms no primeiro e ficou abaixo de 24 ms nos demais. O áudio tonal e a conciliação passaram em ambas as direções. A captura teve zero descartes e os recortes ficaram sem SR/RR. O resultado estabelece 600 chamadas por dois minutos no recorte exploratório. A comparação de latência e a decisão de capacidade sustentada continuam pendentes. [Campanha](CAMPANHA-LEGADO.md) [Evidência](../EXECUTION_STATE.json)

O par de transcoding c600/120 s a 10 CAPS passou no comparador estrito no Ryzen, com 1.852 concluídas e zero resíduos por braço. Standard e Luminor usaram 54,382% e 53,494% de CPU SBC. O Luminor reduziu o custo por pacote NG em 1,63%, abaixo do filtro de 5%, com p99 RTP direcional maior, 56,876 ms contra 49,743 ms. Mantenha Standard como referência do transcoding. O próximo diagnóstico deve investigar a cauda RTP comum de ida e a cauda de volta do Luminor antes de aumentar a carga. [Comparação por métrica](CAMPANHA-LEGADO.md#controle-standard-e-comparação-em-c600)

## Contraprova G.729 c1720 com rotação de CPUs

SBC completo no Ryzen/WSL2, G.729 pass-through RC.1 4×1, 1.720 chamadas solicitadas,
10 CAPS, 300 s de sustentação. Ambos concluíram 4.772 chamadas sem falhas SIP, erros
nos contadores de encaminhamento NG ou sessões residuais. O comparador verificou a identidade
dos binários carregados, dos insumos, dos perfis, dos pools e da afinidade efetiva dos pollers.
Os dois observadores cobriram a janela de ambos os ensaios. [Revisões e hashes](../EXECUTION_STATE.json)

| Braço | CPUs dos shards 0–3 | CPU SBC / SIPp | RSS SBC (MiB) | SIP p99 (ms) | RTP p99 ida/volta no primeiro recorte (ms) | Fluxos com p95 > 5 ms nos shards 0–1 / 2–3 |
| --- | --- | --- | --- | --- | --- | --- |
| Controle | 16, 18, 20, 22 | 64,054% / 42,031% | 523,47 | 33,307 | 12,318 / 11,212 | 1.718 / 2 |
| Rotação | 20, 22, 16, 18 | 62,871% / 41,135% | 524,97 | 32,788 | 7,105 / 6,631 | 130 / 3 |

Cada grupo de dois shards teve 1.724 fluxos avaliados no primeiro recorte. A CPU do SBC e a do SIPp
referem-se a seus respectivos orçamentos de quatro vCPUs. Na rotação, o primeiro recorte conciliou
206.429 pares sem perda, duplicação, inversão temporal ou divergência de payload no interior auditado.
A captura contínua registrou 164.156.802 entradas e zero descartes pelo kernel. Os p99 direcionais dos
dois recortes seguintes foram 1,754/1,294 ms e 2,321/1,630 ms. O jitter médio de saída no primeiro
recorte foi de 1,496 ms na ida e 1,113 ms na volta.

O primeiro recorte excedeu o limite de qualidade nas duas direções, e o executor marcou
`INVALID_MEASUREMENT` por evidência de mídia incompleta sob o gate por shard.
A concentração principal permaneceu nos shards 0–1. Sua magnitude caiu de 1.718 para 130 fluxos,
e a CPU ocupada do ambiente caiu de 56,177% para 38,700%. A prova não separa efeito de afinidade,
fase da carga e variação do ambiente. O Console iniciou aproximadamente 0,11 s após o início
da sustentação e cerca de 1,54 s antes do primeiro recorte em ambos os braços. Essa relação temporal
orienta a triagem dos logs arquivados. O maior patamar aprovado permanece em c1640/600 s.

O replay monotônico passou com 86.534 registros SIP/NG e conciliou os 4.772 CDRs.
No PCAP, a NG 22250 drenou os 265 ingressos da pausa de 7,706 ms com p95 de 3,950 ms
após a retomada. A NG 22251 drenou os 298 ingressos da pausa de 10,164 ms com p95 de 4,557 ms.
Em ambos os intervalos outras instâncias seguiram encaminhando. As duas pausas acabaram
0,785 e 0,694 s antes da confirmação do Console. A maior pausa do controle, na NG 22252,
acabou 0,707 s antes da confirmação. A proximidade nos dois braços justifica testar o
deslocamento da fase do canário administrativo preservando todos os serviços. Os dados atuais
não atribuem a pausa ao Console nem à API.

## Contraprova da fase do Console G.729 c1720

Foram duas execuções do SBC completo no Ryzen a 10 CAPS, por 300 s e com a mesma afinidade RC.1 4×1.
A comparação verificou binários e bibliotecas, portas e pools, observadores locais e externos, e afinidade real.
No controle, o canário durou de +0,113 a +3,532 s. Na contraprova, durou de +148,051 a +151,992 s.
As três amostras mantiveram os horários do executor. [Configuração e hashes](../EXECUTION_STATE.json)

| Braço | RTP p99 ida/volta, recorte 1 (ms) | Recorte 2 (ms) | Recorte 3 (ms) | CPU SBC / SIPp | RSS SBC (MiB) | SIP p99 (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| Controle | 12,318 / 11,212 | 2,725 / 1,563 | 1,838 / 1,545 | 64,054% / 42,031% | 523,47 | 33,307 |
| Console a +148 s | 3,363 / 2,391 | 14,005 / 11,829 | 2,768 / 2,249 | 62,976% / 41,502% | 527,80 | 40,397 |

A cauda migrou para o segundo recorte. O p95 por fluxo excedeu 5 ms em 757 fluxos do shard 0,
309 do shard 2 e 843 do shard 3 nesse recorte. O primeiro e o terceiro ficaram abaixo do limite
em ambos os sentidos. O comparador conferiu 206.695 pares do segundo recorte sem perda,
duplicação, inversão temporal ou divergência de payload no interior auditado. O replay
monotônico passou com 86.535 registros SIP/NG e conciliou os 4.772 CDRs. A execução
não registrou falha SIP nem sessão residual. A captura contínua fechou com 164.156.802
registros e zero descartes do kernel. O gate do segundo recorte resultou em `INVALID_MEASUREMENT`.

O auditor localizou a maior lacuna na NG 22253, entre +150,373627 e +150,383220 s.
Drenou os 180 ingressos com payload íntegro e p95 de 2,640 ms após a retomada. As outras
instâncias emitiram 1.001 pacotes no intervalo. A leitura de CDR do meio da janela terminou
aproximadamente 106 ms antes do início dessa pausa. Os quatro pedidos do grupo compacto
NG `statistics` começaram em +150,436234 s, 53,014 ms após a pausa. O grupo mais compacto
também veio depois das pausas confirmadas no controle e no braço de CPUs trocadas. O PCAP
confirma a ordem dos datagramas, mas não identifica o cliente HTTP nem a rotina que ocupava a CPU.

Mover o canário deslocou o único recorte acima do limite. Isso sustenta a relação com a
fase do canário nessa comparação. O resultado ainda não separa o login, a atividade da
API e Node Agent, o início da telemetria e a execução concorrente da bancada. O próximo
diagnóstico deve registrar os horários dessas fases e a espera dos pollers sem alterar o
contrato de autenticação ou a taxa de telemetria. C1640/600 s segue como maior aprovação.

## Horários do login e pausas RTP G.729 c1720

SBC completo no Ryzen, RC.1 4×1, 1.720 chamadas solicitadas, 10 CAPS e 300 s. A instrumentação
da sonda preservou a afinidade, os binários dos serviços e os horários dos recortes. Os horários
abaixo são relativos ao início da sustentação. São eventos entregues ao Playwright, ancorados
ao relógio civil com resolução de 1 ms. O bracket da leitura da âncora foi de 5 µs.

| Marco | Tempo (s) |
| --- | --- |
| Requisição de login | 150,063397 |
| Resposta de login 200 | 150,334315 |
| Requisição da telemetria SSE | 150,370341 |
| Headers da telemetria SSE | 150,390883 |
| Telemetria observada no painel | 150,440496 |
| Requisição de logout | 150,470808 |

| Instância | Pausa de egresso (ms) | Ingressos drenados íntegros | Início após requisição de login (ms) | Fim antes da resposta (ms) |
| --- | --- | --- | --- | --- |
| 22250 | 7,043 | 367 | 129,226 | 134,649 |
| 22251 | 6,588 | 232 | 49,651 | 214,679 |
| 22252 | 6,929 | 250 | 105,319 | 158,670 |
| 22253 | 6,950 | 250 | 245,304 | 18,664 |

Foram verificadas as maiores lacunas por instância no segundo recorte. Todas ocorreram entre
a requisição e a resposta do login. A última terminou 54,690 ms antes da requisição SSE. O
alinhamento delimita a fase observada, mas não identifica qual thread executava na CPU dos pollers
durante cada pausa. [Hashes, laudos e replay](../EXECUTION_STATE.json)

Os p99 direcionais dos três recortes foram 0,834/0,718 ms, 6,058/5,695 ms e 0,799/0,823 ms.
O segundo recorte teve 216 fluxos com p95 acima de 5 ms. Os 206.412 pares conciliados nesse
recorte não tiveram perda, reordenação temporal, duplicação ou alteração de payload no interior
auditado. A captura contínua observou 164.156.802 registros com zero descartes do kernel.

Concluíram 4.772 chamadas sem falha SIP e zero resíduos. CPU média do SBC e do SIPp foi
62,897% e 41,283% de seus respectivos orçamentos de quatro vCPUs. Pico de RSS do SBC de
524,09 MiB e p99 SIP de 36,739 ms. O executor marcou `INVALID_MEASUREMENT` por divergência no
vínculo convencional SIP/NG. O replay monotônico vinculado à captura original conferiu 86.534
registros e conciliou os 4.772 CDRs. Essa prova sustenta o diagnóstico e mantém a recusa de capacidade.

## Management API na CPU 6 G.729 c1720

SBC completo no Ryzen, 1.720 chamadas solicitadas, 10 CAPS, 300 s e quatro relays.
A CPU 6 já fazia parte da bancada por executar o navegador. A candidata mudou somente a
afinidade da Management API para compartilhar essa CPU administrativa. Foram confirmadas sete
threads na CPU 6 durante as quatro verificações. Os outros serviços, os relays, as capturas e o
gerador preservaram seus lugares. O canário permaneceu em +148 s e o recorte 2 cobriu o login
inteiro em ambos os braços. [Revisões, manifestos e replay](../EXECUTION_STATE.json)

| Métrica | API nas CPUs dos relays | API na CPU 6 |
| --- | ---: | ---: |
| RTP p99, recorte 1, ida/volta (ms) | 0,834 / 0,718 | 0,922 / 0,791 |
| RTP p99, recorte 2, ida/volta (ms) | 6,058 / 5,695 | 3,884 / 2,324 |
| RTP p99, recorte 3, ida/volta (ms) | 0,799 / 0,823 | 1,186 / 1,010 |
| Fluxos com p95 acima de 5 ms, recorte 2 | 216 | 1 |
| CPU SBC incluindo API (s em 299 s) | 752,25 | 750,80 |
| CPU API (s) | 0,23 | 0,14 |
| RSS pico SBC (MiB) | 524,09 | 528,44 |
| SIP p99 (ms) | 36,739 | 36,745 |
| Intervalo de login entregue ao Playwright (ms) | 270,918 | 230,395 |

A candidata reduziu o p99 do segundo recorte em cerca de 36% na ida e 59% na volta, com
CPU total praticamente igual na janela observada. O primeiro e terceiro recortes ficaram
abaixo de 1,2 ms. O único fluxo acima do limite ficou no shard 1, na ida, com p95 de
5,676 ms. Os 206.455 pares do segundo recorte foram conciliados sem perda,
duplicação, inversão temporal ou alteração de payload no interior auditado.

O SBC completou 4.772 chamadas sem falhas SIP e sem sessões residuais. A captura contínua
teve 164.156.802 registros e zero descartes. O replay registrou 86.535 mensagens no
ciclo monotônico e conciliou os 4.772 CDRs. O veredito convencional permaneceu
`INVALID_MEASUREMENT` por divergência de vínculo SIP/NG. Uma execução por configuração e
um fluxo acima do gate impedem confirmar ganho reproduzível ou homologar c1720.

Nos dois PCAPs, a divergência foi reproduzida na perna de entrada do shard 2. O arquivo gravou
o BYE antes do 200, mas o timestamp civil do 200 veio 419,140 µs antes do BYE no controle e
510,931 µs antes no braço isolado. No coletor monotônico, os mesmos datagramas identificados
por conteúdo e endpoints ficaram na ordem causal, separados por 688,607 e 377,951 µs,
respectivamente. Ordenar o PCAP pelo relógio civil ainda reprova o vínculo. A correção deve
usar o relógio monotônico para a ordem do ciclo SIP/NG, vinculada à íntegra dos datagramas
originais. O relógio dos recortes RTP continua submetido aos critérios atuais de mídia.

## Reconciliação monotônica do G.729 RC.1

O novo modo vincula o ciclo SIP/NG monotônico ao conteúdo capturado pelo executor. O mesmo
gate de deltas dos daemons verifica as sessões gerenciadas e encerradas e os erros
e timeouts envolvidos na coleta. Nos dois braços c1720 os contadores coincidiram com
as sessões por porta identificadas pelo replay monotônico. O teste que somou um erro
de relay em memória continuou reprovando o gate. As capturas originais foram preservadas.

O recálculo no segundo recorte encontrou 216 de 3.449 fluxos acima de 5 ms de p95 no controle
e um de 3.448 no braço API CPU 6. Esse fluxo do shard 1 tinha 32 pares. Dois ingressos
ultrapassaram 5 ms de atraso, a +150,488145 s e +150,508168 s. Ambos vieram depois da
resposta do login (+150,434597 s) e do último retorno NG statistics observado (+150,481635 s).
Ainda estavam dentro do intervalo entre a requisição SSE e os headers recebidos pelo navegador.
A proximidade temporal não atribui o atraso à telemetria. O gate do fluxo reprova o braço
mesmo com p99 agregado abaixo de 5 ms. O replay integral segue em execução. [Estado e revisão](../EXECUTION_STATE.json)

### Cadência do fluxo residual após isolamento da API

No PCAP do segundo recorte, os quadros 527258 → 529448 e 534056 → 536320 demoraram
5,807 e 5,676 ms para atravessar o SBC. As entradas chegaram com intervalo de 20,023 ms,
próximo ao ptime de 20 ms. O próprio shard 1 enviou 261 e 364 outros pacotes nos
respectivos intervalos. Nos mesmos intervalos, os shards 0, 2 e 3 enviaram, respectivamente,
188/353/336 e 204/322/346 pacotes. Os dados mostram atraso no fluxo sem interrupção
completa do encaminhamento da instância. Sem timestamps de leitura e de envio do poller,
a causa permanece em aberto. [Identidade do ensaio e arquivos](../EXECUTION_STATE.json)

O comparador confirmou o mesmo cpuset efetivo de SBC, captura e gerador nos dois braços,
com a CPU 6 incluída em ambos. O PostgreSQL permaneceu na CPU 4. As alocações não tinham
quota de CPU nem teto de memória configurados. A oferta variou menos de 1% em chamadas
ativas, CAPS e pacotes NG/s. Sem throttling ou OOM registrado, a CPU total do cgroup de
SBC, captura e gerador foi de 1.374,832 s no controle e 1.380,341 s no isolado. O subtotal
do SBC caiu de 752,25 s para 750,80 s. O cgroup total subiu 0,4%. O agregado original não
amostrou a ocupação individual da CPU 6 e o controle não registrou as afinidades de
cada thread da API. Um teste prospectivo deve medir ambas as evidências nos dois braços.

O replay integral com gates agregados do braço API CPU 6 passou no vínculo SIP/NG,
em 164.156.802 registros de cabeçalhos RTP, com 9.406 direções estáveis e nenhum registro
sem vínculo na janela sustentada. Os DELETEs contabilizaram 82.078.400 pacotes de
entrada e o mesmo total de saída, com zero erros. Os três PCAPs vincularam
206.422, 206.455 e 206.451 pares ao mesmo diálogo. Os 4.772 CDRs foram conciliados.
O p95 por fluxo é um gate adicional do modo estrito e permanece em auditoria.
[Manifesto do replay](../EXECUTION_STATE.json)

O replay estrito completo do braço isolado c1720 confirmou a ordem SIP/NG,
os CDRs, a drenagem, os DELETEs e os recortes RTP agregados. O único critério
reprovado foi p95 por fluxo no segundo recorte, com um fluxo de 3.448 acima do limite.
O qualificador inicialmente recusou a seleção `trunk_affinity` desse perfil
e foi corrigido para seguir o contrato RC.1 expandido. O mesmo replay, com
hash confirmado, gerou o laudo independente que preserva a reprovação de mídia
e o resultado bruto `INVALID_MEASUREMENT`. [Hashes e revisões](../EXECUTION_STATE.json)

### Referências para a competição G.729 pass-through

| Máquina e perfil | Patamar | Oferta e duração | vCPUs e gerador | SIP/RTP p99 ou p99 RTP | Situação |
| --- | ---: | --- | --- | --- | --- |
| Ryzen legado Perfil F 1×4 | 624 | 10 CAPS, 300 s | 4 SBC, SIPp 3.7.9 em oito shards | 2,014/0,538 ms | Maior 1×4 aprovado no perfil com p99 RTP direcional até 5 ms |
| Ryzen Perfil F 4×1 | 624 | 10 CAPS, 300 s | 4 SBC, mesmo gerador | 2,667/3,970 ms | Par aprovado. CPU por pacote NG 22,95% menor que 1×4, com RSS 98,28 MiB maior |
| Ryzen RC.1 selada 4×1 | 1.640 | 10 CAPS, 600 s | 4 SBC + 4 gerador, SIPp 3.8.1 | 4,554/1,213 ms | Maior patamar com 600 s aprovado e auditado. CPU SBC 54,083%, RSS 516,33 MiB |
| Hostinger legado | 1.000 | 10 CAPS, 3×1.800 s | 2 SBC + 2 gerador | RTP 5,586–7,044 ms | Sustentado pelo critério histórico. Acima de 5 ms |
| Hostinger legado | 1.500 | 10 CAPS, 60 s | 2 SBC + 2 gerador, SIPp 3.7.9 | 121,619/19,368 ms | Exploração histórica. Recorte RTP de 1,032 s e steal médio de 18,358% |
| Lightsail legado | 500 | 10 CAPS, 60 s | 1 SBC + 1 gerador | 122,244/20,020 ms | Exploração histórica. Este perfil da candidata ainda sem bancada de capacidade qualificada |

O par c624 sustenta a redução de CPU por pacote nessa carga. A comparação percentual de
capacidade entre c624 e c1640 exige o mesmo protocolo de admissão, pools, versão do gerador,
duração, folga pré-BYE e observação do host. SIPp 3.8.1 alterou a partida do RTP reverso e
o perfil RC.1 usa quatro shards. Hostinger c1500 e Lightsail c500 são referências de suas
próprias máquinas. No par prospectivo c1720, ambos os braços são 4×1. Sua variável é a
afinidade da API, e o controle compartilhado não representa o legado 1×4.
Os hashes do par c624 e o replay c1640 constam do [estado da pesquisa](../EXECUTION_STATE.json).

### Par prospectivo G.729 c1720, cargas concluídas

Rodadas no Ryzen com 1.720 chamadas, 10 CAPS, 300 s e quatro relays em cada braço.
A ordem foi CPU 6 → compartilhado. Os dois braços mantiveram versões, fixture, gravador,
cpusets e quotas. A medição reuniu 299 s de CPU dos processos e 4.772 chamadas
concluídas sem falhas SIP ou resíduos em cada caso.

| Métrica | API nos relays | API na CPU 6 |
| --- | ---: | ---: |
| RTP p99 no recorte do canário, ida/volta (ms) | 5,379 / 5,752 | 2,924 / 1,671 |
| Fluxos com p95 acima de 5 ms nos três recortes | 3 | 0 |
| CPU do SBC, incluindo API (s) | 762,06 | 755,02 |
| CPU do cgroup SBC, captura e gerador (s) | 1.400,838 | 1.384,090 |
| Pico RSS do SBC (MiB) | 526,80 | 526,19 |
| SIP p99 (ms) | 40,201 | 37,935 |

As quatro amostras de afinidade confirmaram as CPUs 16, 18, 20 e 22 no controle e CPU 6
na candidata. Ambas as capturas tiveram 164.156.802 registros e zero descartes pelo kernel.
No braço CPU 6, a requisição NG e sua resposta nos quadros 21793 e 21794, porta 22250,
inverteram a ordem no relógio civil em 391,006 µs. Os mesmos datagramas no coletor
monotônico ficaram separados por 567,370 µs na ordem causal. A prova por datagrama
identifica a divergência responsável pelo veto convencional desse braço. Os replays
integrais seguem pendentes. A comparação acima descreve os resultados brutos e preserva
a classificação das duas rodadas. [Hashes e revisões](../EXECUTION_STATE.json)

### Cruzamento de escalonamento Bridge e ordem SIP/NG PCMA

O primeiro recorte do Bridge 4×1 c1000/120 s a 10 CAPS foi cruzado com o
tracefs usando os hashes do resultado e da captura registrados no laudo.
Para descontar a incerteza de relógio, cada borda foi recuada para o
interior da espera pronta, com 602,024 µs de incerteza e 1 µs de folga.

| Porta NG | Espera pronta (ms) | Interior avaliado (ms) | Ingressos no relay | Egressos no relay | Egressos nos demais |
| --- | ---: | ---: | ---: | ---: | ---: |
| 22250 | 4,849 | 3,643 | 46 | 0 | 190 |
| 22251 | 5,809 | 4,603 | 216 | 0 | 481 |
| 22252 | 0,656 | — | — | — | — |
| 22253 | 5,262 | 4,056 | 120 | 0 | 396 |

Cada intervalo com interior avaliável recebeu RTP sem encaminhar pelo
relay afetado. Os demais relays continuaram enviando. Os TIDs que
ocuparam as vCPUs durante as maiores esperas aparecem como `untracked`
no trace. O diagnóstico comprova coincidência por relay. A identificação
da tarefa concorrente exige um inventário dos TIDs do SBC durante a
próxima captura. O primeiro recorte manteve p99 de 5,824 ms na ida e
3,456 ms na volta. A rodada continua inelegível.

Reproduza o cruzamento com `PYTHONPATH` apontando para
`benchmarks/capacity-cps10/generator` da revisão Bridge `98ad6411`.
Passe o diretório da rodada e o `sched.json` arquivado ao
[contador de cabeçalhos RTP](../profiling/bridge_ready_wait_headers.py).

No PCMA c1248/150 s 2×2 com `nice 5`, executado na revisão `f29122df`
conforme o manifesto nativo, o mesmo `NG ANSWER` e o mesmo
`SIP 200` do UAS foram vinculados por tupla e payload, com uma única
ocorrência de cada datagrama em cada fonte. O coletor BPF registrou
o NG 29,911 µs antes do SIP. Os dois PCAPs registraram NG 271 µs depois,
com timestamps iguais entre os dois arquivos. A divergência inclui a
ordem dos quadros. A ordem causal no OpenSIPS permanece indeterminada
e o braço inelegível. Os maiores pontos com auditoria independente
no Ryzen são PCMA c1000/120 s e PCMU c848/90 s, ambos 2×2 a 10 CAPS com
SIPp 3.7.9. Os próximos pontos de refinamento úteis são PCMA c1120/120 s
e PCMU c872/90 s, em rodadas separadas após a liberação da bancada.
Os manifestos das cinco rodadas PCMA c1000, PCMA c1248 original e
`nice 5`, PCMU c848 e PCMU c900 conferem com o mesmo SIPp 3.7.9.
Os contadores finais dessas rodadas registram zero `RcvbufErrors`.
Os laudos existentes comprovam o encaminhamento no fio e a mídia
nos recortes. A contagem por aplicação receptora permanece pendente.
[Vínculos e hashes](../EXECUTION_STATE.json)

### Recepção UDP do SIPp no Ryzen

No par G.729 c1720/300 s a 10 CAPS com recorte corrigido, o controle com API
compartilhada teve p95 de fluxo acima de 5 ms em 3.442 de 3.448 direções
no primeiro recorte. A cauda apareceu nas quatro instâncias. No segundo
recorte, 310 direções excederam o limite, 309 na volta da NG 22253.
O terceiro recorte teve zero direções acima do limite. A primeira
janela RTP começou em +1,660 s, depois da consulta de CDR inicial, concluída
em +0,412 s. O login medido ocorreu somente na janela central. Esses
marcos não atribuem a primeira cauda ao canário.

O braço CPU 6 foi observado em duas amostras de `/proc/PID/net/udp`,
com cerca de dois segundos de intervalo. Os inodes de cada socket foram
cruzados com os descritores dos oito processos SIPp e dos quatro RTPengines
do mesmo namespace da rodada. O total de descartes na tabela soma
somente os sockets que estavam abertos em cada amostra.

| Amostra | Sockets SIPp | Sockets SIPp com descartes | Descartes SIPp | Sockets RTPengine | Descartes RTPengine |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 6.890 | 3.439 | 14.783.800 | 6.877 | 0 |
| 2 | 6.887 | 3.437 | 14.770.703 | 6.879 | 0 |

A troca de sockets ativos impede subtrair esses totais para obter uma
taxa. O `RcvbufErrors` agregado do namespace foi de 51.409.823 no
novo controle e de 98.199.995 na referência c1640/600 s. A atribuição
por inode foi feita somente no c1720 CPU 6. Os replays existentes
medem os pacotes nas fronteiras observadas e os contadores de
encaminhamento do SBC. A entrega do áudio à aplicação SIPp ficou
em aberto. A fila c2000 foi encerrada antes da carga, até qualificar
o receptor com prova de consumo e comparação equivalente.
[Vínculos da campanha](../EXECUTION_STATE.json)

### Par G.729 com recepção SIPp no Ryzen

Os dois braços 4×1 do SBC completo rodaram a 10 CAPS por 300 s e
concluíram 4.772 chamadas por braço. Em cada ponta de cada chamada,
o SIPp confirmou 8.600 quadros G.729, com zero erros de buffer UDP.
O login inteiro ficou dentro do recorte RTP central nos dois braços.

| API | p99 RTP central ida/volta (ms) | p95 por fluxo acima de 5 ms no recorte | p99 SIP (ms) | CPU SBC de quatro vCPUs | CPU SIPp de quatro CPUs | RSS SBC (MiB) | Resultado bruto |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Compartilhada | 35,586 / 38,713 | 3.436 | 55,933 | 64,650% | 48,146% | 527,66 | INVALID_MEASUREMENT |
| CPU 6 | 4,234 / 2,905 | 0 | 41,815 | 63,849% | 47,384% | 527,21 | PASS |

Os recortes fora da fase do Console ficaram abaixo do limite de 5 ms
nos dois braços. O replay integral aprovou SIP/NG, CDR, drenagem,
contadores DELETE e cabeçalhos contínuos nos dois. Com API compartilhada,
os recortes RTP reprovaram a latência e o p95 por fluxo. O braço CPU 6
passou em todos os critérios e ficou elegível em caráter experimental.
As duas pernas SIP registraram mínimo de 1.720 chamadas ativas. O p99
SIP monotônico da perna de entrada foi 56,270 ms no CPU 6 e 64,873 ms
no controle. A fila c2000 passou no preflight e iniciou após a decisão
do laudo. [Hashes e configuração](../EXECUTION_STATE.json)

A medição de CPU inclui a Management API nas duas configurações. A CPU
do SBC foi de 773,21 s com API compartilhada e 763,64 s na CPU 6, com
51.427.868 e 51.428.007 pacotes NG, respectivamente. O custo normalizado
foi de 15,035 e 14,849 µs de CPU por pacote, diferença de 1,24%. O cgroup
do ensaio consumiu 1.486,586 e 1.468,936 s, diferença de 1,19%. O RSS
do SBC caiu 0,45 MiB. A economia observada ficou abaixo do filtro
inicial de 5%. A fase do Console teve a maior diferença de latência RTP.

[Gráfico de p99 RTP por direção e recorte](ryzen-g729-rtp-p99-recepcao-sipp.svg)

### G.729 c2000 com API na CPU 6

A janela de 300 s a 10 CAPS concluiu 5.052 chamadas, com mínimo de
2.000 em ambas as pernas SIP, zero falhas SIP e zero sessões residuais.
O p99 RTP direcional atingiu 50,733 ms no primeiro recorte e 8,013 ms
no terceiro. No recorte que cobriu o login do Console, o maior p99 foi
4,005 ms. Os três recortes permaneceram abaixo do teto e registraram
zero descartes de captura.

O [pareamento de pacotes](ryzen-g729-c2000-rtp-backlog.json) vinculou
entrada e saída por shard, direção, SSRC, sequência, timestamp e
payload. Foram 241.589 pares no primeiro recorte, com p99 agregado de
50,080 ms e até 7.469 pacotes observados na entrada antes da respectiva
saída. No segundo e terceiro recortes, os máximos foram 767 e 1.279.
O pico de entradas vinculadas por milissegundo foi de 370, 347 e 343. No primeiro
recorte, o maior intervalo individual sem egresso enquanto entravam
pacotes foi de 2,248 ms no shard 0, entre os quadros 453920 e 454970.
Os outros relays emitiram 453 pacotes nesse intervalo. A contagem de
7.469 descreve o acúmulo de pares entre as fronteiras capturadas,
sem atribuir o ponto de espera ao RTPengine, ao socket ou ao scheduler.

O [controle diagnóstico c1720](ryzen-g729-c1720-rtp-backlog.json) usou
os mesmos critérios de pareamento. Os picos de pares em trânsito foram
564, 1.060 e 428. No primeiro recorte, o pico de entradas vinculadas
foi de 397 por milissegundo e o p99 de 363, acima de 370 e 314 no
c2000. O maior pico de entrada por milissegundo não acompanha o
aumento observado na espera. A comparação não isola a causa dessa
espera, pois as cargas e as janelas são diferentes.

O SIPp ficou sete quadros abaixo do esperado em três pernas. A
correlação pelo sidecar SIP/NG manifestado ligou cada registro SIPp
ao BYE dessa perna e ao DELETE NG. O relay registrou 10.000 pacotes
na entrada e na saída, zero erros e contadores por SSRC concordantes
nas três direções.

| Perna de recepção | Direção | BYE relativo à janela | Quadros SIPp |
| --- | --- | ---: | ---: |
| UAC shard 1 | Volta | +271,895 s | 9.999 |
| UAC shard 3 | Volta | +302,003 s | 9.996 |
| UAS shard 3 | Ida | +271,964 s | 9.998 |

A correlação usou os BYEs do replay monotônico, o mapa original de
sessões e os pares requisição/resposta de DELETE. O tempo relativo
é o primeiro BYE no relógio civil menos o início da sustentação,
somado ao intervalo monotônico entre o primeiro BYE e o da perna.
O intervalo entre o primeiro BYE e o ACK do DELETE concordou nos
dois relógios com diferença inferior a 2 ms. A diferença de quadros
aparece entre a contabilização de egresso e a contagem do SIPp.
O replay integral reprovou cabeçalhos contínuos, recortes RTP, p95
por fluxo e recepção SIPp. SIP/NG, CDR, drenagem e contadores DELETE
passaram. Nos 202.080.002 registros contínuos, 318 direções foram
reprovadas por hiato de mídia. Os contadores de identidade, sequência,
reordenação e pareamento de entrada e saída não apresentaram diferenças.
O SIP p99 monotônico de ingresso foi 116,620 ms. O c1860 entrou em carga
após o preflight e o gate, e o c2400 permaneceu vedado.

O cruzamento com o replay dos cabeçalhos encontrou 10.000 ingressos
e 10.000 egressos durante a sustentação nas pernas de recepção de
UAC shard 1 e UAS shard 3. O último evento RTP observado veio,
respectivamente, 16,811 e 8,985 ms após o primeiro BYE. As lacunas
máximas de ingresso foram 184,662 e 167,928 ms. Na perna UAC shard 3,
com BYE durante drenagem, a janela sustentada cobriu 9.909 ingressos
e 9.909 egressos. Essa perna ficou fora do cálculo da folga pré-BYE.

Em 262 das 318 direções com hiato acima de 250 ms, apenas o
egresso passou desse limite. As outras 56 excederam o limite também
no ingresso. O c1720 com API na CPU 6 teve zero direções reprovadas
por hiato. A terceira reprovação pré-BYE no fio foi na NG 22252,
ida, com último RTP 3,334 ms após o primeiro BYE. A qualificação do
gerador fica separada da prova de desempenho do SBC. A comparação
proposta mantém o mesmo SIPp, a oferta de 10 CAPS, a guarda de 160 ms
e varia somente o limite de tarefas por worker RTP de 50 para 25.

Reproduza o vínculo com [audit_g729_sipp_delete_binding.py](../profiling/audit_g729_sipp_delete_binding.py),
usando o diretório da rodada c2000 e `PYTHONPATH` apontando para
`research/performance-lab-v3/candidate` do checkout `2fd4106b`.
O verificador usa os manifestos, o sidecar SIP/NG e os logs SIPp.
[Relatório agregado](ryzen-g729-c2000-sipp-delete-binding.json)

Para reproduzir o pareamento com os brutos privados, use
`PYTHONPATH` apontando para `benchmarks/capacity-cps10/generator` da
revisão `e630484a` e passe o diretório c2000 para
[audit_g729_rtp_backlog.py](../profiling/audit_g729_rtp_backlog.py).

### G.729 c1860 com API na CPU 6

A janela de 300 s a 10 CAPS sustentou ao menos 1.860 chamadas em cada
perna SIP. Foram 4.912 encerramentos, nenhuma falha SIP, zero
resíduos e 9.300 quadros G.729 recebidos em cada ponta de todas as
chamadas. A CPU do SBC foi de 69,253% do orçamento de quatro vCPUs,
com RSS de 537,39 MiB. O SIP p99 do executor foi 52,725 ms.

O p99 RTP direcional máximo por recorte foi de 1,801, 5,796 e
2,647 ms. O recorte central incluiu o login completo do Console e
registrou p95 acima de 5 ms em 22 direções de ida e 322 de volta no
shard 0. O [pareamento independente](ryzen-g729-c1860-rtp-backlog.json)
observou p99 agregado de 5,340 ms no centro. No shard 0, os picos de
pares em trânsito ocorreram a +149,999 s na ida e +150,005 s na volta.
A consulta CDR começou a +150,197 s e o login a +150,665 s. O início
do acúmulo medido antecedeu as duas operações. O resultado bruto é
`INVALID_MEASUREMENT` e a auditoria integral encerrou por falha na
correlação SIP/NG. O maior patamar experimental aprovado com recepção
exata continua sendo c1720.

A primeira divergência do replay ocorreu no shard 1, NG 22251. O
coletor monotônico colocou o INVITE de saída 116,025 µs antes do
ACK do OFFER NG. Os dois PCAPs civis colocaram o mesmo ACK 84,162 µs
antes do INVITE, tanto por timestamp quanto por ordem física dos
quadros. Os datagramas ocorreram uma única vez em cada fonte e o
vínculo por SDP identificou as mesmas pernas. Os coletores discordam
sobre um par causal durante o diálogo. A exceção para probes NG
independentes de arranque fica fora desse escopo.

### Controle 1×4 para uma comparação equivalente

Os dois resultados manifestados do G.729 c624/300 s a 10 CAPS, SIPp
3.7.9, registraram zero `RcvbufErrors`. A evidência histórica sustenta
a comparação de CPU e encaminhamento nesse patamar. Os logs não
registram recepção por aplicação e chamada. Uma comparação na carga
c1720 precisa usar o mesmo SIPp com recepção comprovada nos dois braços.

O [planejador offline](../capacity/preview_g729_single_relay.py) reproduz
o 4×1 do resultado de referência e usa a configuração-base OpenSIPS
com o hash registrado na RC.1. Informe o diretório c1720 como argumento
e faça `PYTHONPATH` apontar para `research/performance-lab-v3/multi-instance`
do checkout experimental. O controle proposto associa quatro trunks a
um daemon com quatro workers nas mesmas CPUs 16, 18, 20 e 22. Mantém o
pool 24000–32607 e 432 reservas. Oito portas são mantidas para igualar
o arredondamento do 4×1. O rascunho já inclui a admissão fechada.

O perfil 1×4 foi implementado no executor selado da revisão `a6c224b4`.
Os 132 testes offline e o preflight de insumos confirmaram a configuração
e os critérios do comparador. A capacidade da instância única em c1720
continua pendente de comparação no SBC completo, com a mesma revisão
e a API na CPU 6 em ambos os braços. [Hashes e plano](../EXECUTION_STATE.json)

### Confirmação G.729 c1720 de dez minutos no Ryzen

O SBC completo 4×1 com a API na CPU 6 manteve 1.720 a 1.723 chamadas
ativas a 10,0017 CAPS durante 600 segundos. Concluiu 7.772 chamadas,
sem falhas SIP e sem sessões residuais. Cada ponta registrou 8.600
quadros G.729 por chamada, com zero erros de buffer UDP. O SBC
consumiu em média 63,494% do orçamento de quatro CPUs e atingiu
525,22 MiB de RSS. O gerador consumiu 47,646% do seu orçamento de
quatro CPUs. O p99 de estabelecimento foi 42,391 ms no UAC e
0,614 ms no UAS. [Métricas agregadas](ryzen-g729-c1720-w600-raw-summary.json)

| Recorte | p99 RTP ida | p99 RTP volta | Direções com p95 acima de 5 ms | Pico de pares RTP em trânsito |
| --- | ---: | ---: | ---: | ---: |
| Inicial | 7,787 ms | 5,483 ms | 332 | 1.178 |
| Central | 4,082 ms | 2,817 ms | 0 | 511 |
| Final | 1,945 ms | 1,562 ms | 0 | 342 |

![Maior p99 RTP por recorte nas janelas de 300 e 600 segundos](ryzen-g729-c1720-confirmacao-rtp.svg)

O resultado bruto ficou `INVALID_MEASUREMENT`. As três capturas
registraram zero descartes de kernel e ficaram abaixo do teto de
pacotes. No primeiro recorte, 330 das 332 direções acima do limite
concentraram-se no shard 3. O pico de pares em trânsito ocorreu
cerca de 2,798 s após o início da sustentação. As entradas pareadas
por milissegundo atingiram 338 no primeiro recorte, 337 no centro
e 339 no fim. [Pareamento dos recortes](ryzen-g729-c1720-w600-rtp-backlog.json)

A primeira consulta CDR terminou em +0,318 s. A sonda do Console
iniciou em +298,106 s. No intervalo de aproximadamente 1 s que
contém o pico inicial, a vCPU 22, do shard 3, teve 71,717% de
ocupação e 11,111% em softirq. A observação externa registrou 333
amostras sem processos concorrentes detectados. A resolução dessas
amostras deixa em aberto esperas curtas de CPU e filas internas.
[Correlação temporal do sampler](ryzen-g729-c1720-w600-first-sampler.json)

O replay integral encerrou em FAIL. Entre 267.356.802 registros RTP,
49 direções tiveram hiato acima de 250 ms apenas no egresso, todas
na NG 22253. O maior hiato foi de 278,366 ms no egresso e de
191,241 ms no ingresso entre as direções afetadas. O replay
confirmou a identidade dos pacotes, com zero perda, duplicação e
reordenação. O vínculo SIP/NG, CDR, contadores DELETE, drenagem e
recepção SIPp passaram. O SIP p99 monotônico foi de 51,324 ms
na entrada e 0,613 ms na saída. [Laudo agregado](ryzen-g729-c1720-w600-integral-summary.json)

O 4×1 c1720/300 s continua como o maior patamar experimental
aprovado com recepção por aplicação nas duas pontas. O c1640/600 s
permanece como evidência anterior de dez minutos com auditoria de
encaminhamento.

### Qualificação direta do gerador G.729 a 2.000 chamadas

Cada braço usou as mesmas quatro CPUs, 10 CAPS, 300 segundos de
sustentação e o mesmo binário SIPp. Os dois completaram 5.052
chamadas e registraram 10.000 quadros em cada ponta, zero erros de
buffer UDP, zero saltos de sequência nos recortes e capturas
íntegras. [Comparação e hashes](ryzen-g729-direct-c2000-worker-pacing-pair.json)

| Tarefas RTP por worker | Mínimo ativo | CAPS | Threads por processo | CPU das quatro CPUs | Maior p99 entre quadros | Resultado |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 50 | 2.000 | 9,9933 | 12 | 38,8351% | 23,699 ms | PASS |
| 25 | 1.997 | 9,9833 | 22 | 43,3045% | 21,794 ms | FAIL |

Com 25 tarefas, o p99 de intervalo entre quadros caiu nos três
recortes, mas o patamar de simultaneidade falhou e o custo de CPU
subiu 11,51%. O gerador permanece com 50 tarefas. Os intervalos
medidos são de cadência de envio do teste direto. A coleta seguinte
usa SBC completo e tracefs para investigar a NG 22253, na qual se
concentraram os hiatos do c1720/600 s.

### Escalonamento no pico RTP do SBC G.729 c2000 com API na CPU 6

O diagnóstico manteve pelo menos 2.000 chamadas ativas a 10 CAPS
por 300 segundos e concluiu 5.052, com recepção SIPp exata e zero
sessões residuais. A CPU do SBC foi 76,946% de quatro vCPUs e o
RSS de pico, 549,44 MiB. O p99 RTP do primeiro recorte excedeu o
limite em ambas as direções, com 58,243 ms na ida e 59,602 ms na
volta. O resultado bruto foi INVALID_MEASUREMENT. A auditoria
do tracefs validou 52.223 eventos no primeiro recorte.
[Laudo do diagnóstico](ryzen-g729-c2000-trace-api6-summary.json)

Na carga observada, o primeiro recorte acumulou 10.241 pares RTP
com ingresso já observado e egresso ainda pendente. Os demais
recortes chegaram a 557 e 615. Não houve intervalo acima de 5 ms
sem egresso com ingresso simultâneo no primeiro recorte. A maior
espera pronta de um poller na janela foi 2,709 ms na NG 22251,
e de 1,335 ms na NG 22253. [Pares RTP](ryzen-g729-c2000-trace-api6-backlog.json)

Na janela de 20 ms em torno do pico, a ocupação de cada poller
vista pelo escalonador do guest foi 19,915 ms na CPU 16, 19,963 ms
na 18, 20,000 ms na 20 e 19,986 ms na 22. A incerteza do vínculo
temporal foi de até 0,603 ms. A espera pronta do poller não
explica sozinha a cauda. O trace não separa a execução de
softirq da atividade atribuída à tarefa e não observa a execução
das vCPUs no host. A localização da fila dentro do caminho de
recepção ou encaminhamento requer uma medida adicional.
[Correlação RTP e escalonamento](ryzen-g729-c2000-trace-rtp-peak-sched.json)

### Cobertura da sonda de filas e variação do pico G.729 c2000

O inventário antecipado corrigiu a abertura tardia, com 0,106 ms
sem amostra na repetição. A sonda ainda ficou fora do critério ao
registrar 60,198 ms entre amostras frente ao limite de 60 ms.
Foram 281 amostras e 1.940 de 2.004 sockets estáveis.
[Primeira tentativa](ryzen-g729-c2000-sockdiag-initial-coverage-failure.json)
[Repetição](ryzen-g729-c2000-sockdiag-repeat-coverage-failure.json)

O SBC com 10 CAPS completou 5.052 chamadas na repetição, porém
atingiu mínimos de 1.998 e 1.999 nas duas pernas e apresentou
quatro pernas com déficit de quadros. O p99 RTP máximo passou de
2,025 ms no primeiro recorte para 72,401 ms no central. Os pares
RTP em trânsito atingiram pico de 360 no primeiro recorte, 11.282
no central e 1.039 no final. O pico central ocorreu em +150,837 s,
entre o envio da requisição SSE (+150,794 s) e a recepção dos
headers (+150,873 s). O CDR e o login já tinham terminado. Nessas
condições, a janela inicial da sonda não alcança o episódio que
precisa de explicação. A coincidência temporal com SSE é uma
hipótese a testar.

### Retornos do epoll nos quatro pollers G.729 c2000

O histograma do primeiro recorte registrou 77.054 retornos positivos
de `epoll_wait`, sem descartes. Em 15.707 retornos (20,384%), mais de
16 FDs ficaram prontos. A frequência por poller ficou entre 13,842%
e 26,428%, com máximo de 128 nos quatro. Essa distribuição sustenta
testar um limite de 16 eventos por chamada, mantendo o mesmo
executável, a afinidade e as demais opções. O limite menor pode
alterar a cadência entre sockets e aumentar chamadas ao epoll.
[Histograma e auditoria](ryzen-g729-c2000-epoll-return-summary.json)

O primeiro recorte ficou abaixo de 5 ms nas duas direções, e o
central teve p99 de até 9,546 ms. O ensaio concluiu 5.052 chamadas
com recepção SIPp exata. Seus números qualificam a observação dos
pollers, e a rodada permanece inelegível para capacidade.

### Triagem de poller 16 no SBC G.729

O poller 16 foi aplicado aos quatro RTPengines c2000/300 s a 10 CAPS.
O controle histórico e a candidata usaram os mesmos ELF de SIPp,
OpenSIPS e RTPengine, CPUs de mídia e gerador e afinidade da API.
[Triagem, hashes e critérios](ryzen-g729-c2000-poller16-screen.json)

| Braço | Mínimo simultâneo por perna | CPU do SBC | RSS | p99 RTP máximo | Recepção SIPp | Qualidade |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| Padrão 128, controle histórico | 2.000 | 74,732% | 547,22 MiB | 50,733 ms no primeiro recorte | 3 pernas com déficit | FAIL |
| 16, candidata | 2.001 | 74,455% | 548,29 MiB | 16,596 ms no centro | 10.000 quadros por ponta | FAIL |

A candidata concluiu 5.052 chamadas, drenou para zero e passou no
primeiro e no último recortes. No centro, 4.001 direções superaram
o p95 de 5 ms. A triagem observou −0,371% de CPU relativa e
+1,07 MiB de RSS. A diferença entre as duas rodadas não demonstra
ganho reproduzível. O perfil padrão permanece em uso, e a aprovação
de 1.720/300 s continua como maior resultado com recepção exata.

### Idade mínima do acúmulo RTP em G.729 c2000

No primeiro recorte das duas rodadas com API na CPU 6, o pico de pares
RTP pendentes ocorreu no interior da captura. O auditor conta ingresso
por milissegundo para os mesmos pares que usa no pico. Um intervalo
de t milissegundos inteiros pode cruzar até t+1 bins de 1 ms. De
peak_pending_matches, subtraia (t+1) vezes ingress_peak_per_ms para
obter um limite inferior da quantidade de pares com espera maior que t.

| Rodada | Pico de pares pendentes | Maior ingresso em 1 ms | Pendentes há mais de 5 ms | Pendentes há mais de 20 ms |
| --- | ---: | ---: | ---: | ---: |
| Controle bruto a920b6be | 7.469 | 370 | ≥5.249 | Sem limite positivo |
| Diagnóstico trace 473c6206 | 10.241 | 372 | ≥8.009 | ≥2.429 |

Nos picos de cada shard/direção, os oito limites ficaram positivos
nas duas rodadas. As faixas foram de 258 a 608 no controle e de
246 a 790 no diagnóstico. São picos distintos entre coortes.
Uma única rajada nos 5 ms imediatamente anteriores ao pico não
explica o acúmulo observado. Os dados medem o caminho capturado
de ingresso a egresso e não localizam a fila em um socket.

No diagnóstico, os 20 ms anteriores ao pico ficam dentro do
intervalo de 50 ms da correlação com o trace, considerada a incerteza
de 0,603 ms. O menor tempo escalonado entre os quatro pollers nesse
intervalo foi 48,069 ms. Cada poller ocupou, no relógio do guest,
pelo menos cerca de 18,06 ms dos 20 ms anteriores. A correlação
não mede execução efetiva no host ou duração de softirq. Isso
mantém em aberto uma rajada anterior, a capacidade de serviço
enquanto o poller está escalonado e interferência compartilhada.

[Controle](ryzen-g729-c2000-rtp-backlog.json) · [Diagnóstico](ryzen-g729-c2000-trace-api6-backlog.json) · [Escalonamento](ryzen-g729-c2000-trace-rtp-peak-sched.json)

### Cadência passiva dos contadores Hyper-V

O Windows expôs 32 instâncias não agregadas do conjunto de
processadores virtuais. Foram consultados os sufixos 16, 18, 20 e 22
para a triagem de cadência. Esses sufixos ainda precisam ser vinculados
por evidência independente às CPUs do WSL usadas pelos pollers.

O CIM levou mediana de 68,469 ms por leitura e a leitura direta da
categoria teve p95 de intervalo de 33,916 ms. A consulta persistente
PDH obteve p95 de 1,235 a 1,382 ms e intervalo máximo de 4,403 ms em
três repetições de 50 amostras. Quase todos os timestamps de consulta
foram distintos e a assinatura conjunta dos contadores brutos variou.
A variação conjunta não demonstra atualização de cada VP a cada leitura.

O preflight foi passivo, com o Khomp ativo e sem carga do laboratório.
A decisão sobre coleta durante chamadas depende da identidade dos VPs,
da correlação entre relógios e do custo da sonda nessa janela. O
preflight não atribui as pausas ao host. A reprodução usa o script
no PowerShell do host Windows com acesso aos contadores do Hyper-V.

[Resultados agregados](ryzen-hyperv-vp-cadence-preflight.json) · [Sonda](../profiling/probe-hyperv-vp-cadence.ps1)

### Âncoras de relógio Windows e WSL

A sonda envia um identificador por entrada padrão para um processo
Python na distro WSL já ativa. O Windows mede QPC antes de enviar e
depois de receber. O WSL mede o relógio de parede entre limites de
monotônico bruto e usual. Não há socket. O intervalo possível de
offset WSL menos QPC vai de guest_after menos host_after até
guest_before menos host_before. A interseção é um teste da hipótese
de offset constante nos pontos observados, sem presumir simetria no
transporte. Os cinco primeiros intercâmbios aquecem o processo.

| Domínio | Largura assinada da interseção dos três blocos |
| --- | ---: |
| WSL MONOTONIC_RAW menos Windows QPC | +0,230 ms |
| WSL MONOTONIC menos Windows QPC | −0,836 ms |
| WSL REALTIME menos WSL MONOTONIC | −1,114 ms |

Cada bloco tem 35 âncoras e os três cobrem 24,44 s. A largura
negativa indica que os limites dos blocos não se intersectam. Uma
série anterior, antes da inclusão do relógio RAW, também recusou
o offset constante entre monotônico usual e QPC. A calibração RAW
foi compatível nos pontos observados. A conversão de timestamps
do PCAP e do trace requer âncoras próximas de cada recorte e
incerteza explícita. A evidência não cobre uma janela de carga.

A consulta passiva ao WSL confirmou que a interface MSR não está
presente. O módulo da versão ativa existe em disco. A identidade
entre os VPs do Windows e as CPUs Linux continua pendente, e o
preflight não alterou o kernel compartilhado. O resultado de relógio
por si só não permite atribuir as pausas de mídia ao host.

[Dados agregados](ryzen-wsl-clock-anchors-preflight.json) · [Sonda](../profiling/probe-wsl-clock-anchors.ps1)

### Integridade dos artefatos do controle Bridge c1000

Foram recalculados em disco os SHA-256 de 18 arquivos do 1×4, em
1.358.468.048 bytes. Os oito hashes publicados no laudo conferiram.
Também conferiram os três recortes de mídia, a captura SIP/NG, os
três arquivos de gravação contínua e os três arquivos do sidecar de
relógio. As referências desses dez hashes vêm do resultado e do
replay cujos hashes foram verificados. A conferência preservou
as capturas na bancada e não executou o replay dos diálogos.

O controle ainda tem classificação bruta inválida pela ordem SIP/NG
e segue útil como referência histórica adjudicada. O acervo não
contém o braço Docker 2×2 equivalente. O preflight conferiu novamente
as fontes, as duas imagens e os executáveis da candidata, com o
Khomp ativo. A comparação de capacidade e eficiência continua
pendente da execução válida desse braço e da elegibilidade do par.

[Evidências verificadas](ryzen-bridge-c1000-control-archive-integrity.json) · [Laudo histórico](ryzen-bridge-c1000-historical-control.json)

### Bridge 2×2 c1000 no Docker do Ryzen

O caso de 1.000 chamadas por 120 s a 10 CAPS terminou com
2.252 chamadas concluídas, 1.001,021 ativas em média e mínimo de
1.001. CDR, Console e drenagem passaram. As NGs 22250 e 22251
encerraram 1.126 sessões cada, com zero sessão residual. O SIP p99
de parede foi 24,445 ms, sem retransmissões nas duas pernas.
O SBC usou 39,429% de quatro vCPUs, o gerador 40,019% de quatro
vCPUs próprias e o RSS de pico do SBC foi de 404,64 MiB.

A captura não reportou descartes nos três recortes. O par p99
ida/volta central foi 4,718/6,808 ms. O pico de retorno superou o
limite de 5 ms. O observador externo reportou nove processos
correspondentes ao filtro do laboratório no WSL e encerrou cerca
de 15,509 s antes do início da janela sustentada. O Khomp ainda
aparecia pausado naquela amostra. Os dados não atribuem a cauda
RTP aos processos detectados. A medição é inválida para comparação
de capacidade e CPU com o controle histórico 1×4.

O Khomp voltou à execução ao término do executor. A cópia em E:
do volume retirado conservou o SHA-256 verificado.

[Resultado agregado](ryzen-bridge-c1000-i2-docker-8af52ff93e.json)

O replay independente aprovou a ordem monotônica SIP/NG e a
conciliação CDR. O p99 SIP monotônico de ingresso foi 10,745 ms.
A auditoria dos 45.040.002 registros RTP conferiu 4.362 direções
estáveis, sem perda, duplicação, reordenação ou discrepância nos
DELETEs. O recorte central reprovou a qualidade de RTP. O replay
mantém a classificação inválida para a decisão sobre a candidata.

### Repetição Bridge 2×2 c1000 com cobertura do host aprovada

Os nove PIDs detectados na rodada anterior já haviam encerrado
quando foram consultados. O registro anterior conservou apenas
os números e a distro LuminorP7Recovery. Nenhuma fonte consultada
recuperou seus nomes. O observador passou a coletar nome e PID
pai dos concorrentes enquanto estão disponíveis. Na repetição,
as 116 amostras cobriram a janela, com intervalo máximo de
3,592 s, Khomp pausado e sem concorrentes detectados no WSL.

A repetição de 120 s teve 2.252 chamadas concluídas, mínimo de
1.001 ativas e 10 CAPS. O CDR e o Console passaram e a drenagem
terminou a zero. CPU SBC de 40,910% das quatro vCPUs, gerador de
40,924% de quatro vCPUs próprias, RSS de 403,90 MiB e SIP p99
de parede de 18,035 ms. A coleta contínua reportou 45.040.002
registros sem descartes. O primeiro recorte sem descartes
reprovou RTP p99 de ida e volta, com 9,472 e 6,955 ms.
O executor manteve a classificação inválida para capacidade.
A concorrência detectada na primeira rodada não foi necessária
para reproduzir a violação de latência. O Khomp foi retomado
ao fim, e a bancada não reteve recursos da rodada.

[Resultado agregado](ryzen-bridge-c1000-i2-docker-86faf4dc8b.json)

O replay separado de SIP/NG e CDR passou. A classificação RTP
acima decorre dos recortes íntegros do executor. A captura
contínua da repetição permanece preservada sem um novo replay
integral da mídia.

### Distribuição da cauda RTP por instância no Bridge 2×2

O replay pareou os ingressos e egressos PCMA por shard, direção,
SSRC, sequência, timestamp RTP e payload. A métrica usa apenas
pares únicos no recorte íntegro. Nas duas rodadas, três das quatro
combinações NG e direção excederam o p99 de 5 ms no recorte crítico.

| Recorte crítico | NG 22250 ida/volta | NG 22251 ida/volta | Pares com atraso >5 ms |
| --- | ---: | ---: | ---: |
| Primeira rodada, centro | 3,461 / 5,436 ms | 5,017 / 7,325 ms | 2.029 / 119.796 |
| Repetição com observador aprovado, início | 9,106 / 9,110 ms | 9,814 / 4,245 ms | 2.558 / 120.162 |

O pico de pares em trânsito da repetição foi 837 a aproximadamente
2,603 s do início da janela sustentada. As maiores pausas de
egresso selecionadas nesse recorte foram de 11,282 ms na NG 22250
e 10,871 ms na NG 22251. Houve sobreposição de 10,661 ms sem
ingresso observado nas duas instâncias. Os sete e cinco ingressos
do fim das pausas foram pareados e drenaram nos primeiros 101 µs
e 88 µs após o primeiro egresso de cada instância. Na primeira
rodada, os maiores hiatos das duas NGs no recorte crítico
também receberam apenas um e dois ingressos perto do fim.

A seleção por hiato de egresso pode apontar uma interrupção de
ingresso observado. Para explicar o p99, o próximo diagnóstico
precisa olhar as janelas dos pares efetivamente atrasados e
comparar cadência de ingresso e serviço enquanto os pollers
estão escalonados. O replay não localiza o atraso em uma fila
específica nem comprova a origem dos hiatos de ingresso.

Reproduza com o auditor de acúmulo existente, agora também com
Bridge PCMA PT 8, e com o localizador de pausas. Use o diretório
da rodada no primeiro e passe o resultado, recorte e quadros
publicados ao segundo, como na ajuda das ferramentas.

[Resultados por NG](ryzen-bridge-c1000-2x2-rtp-by-ng.json) · [Auditor de pares](../profiling/audit_g729_rtp_backlog.py) · [Auditor de pausas](../capacity/audit_bridge_pause_drain.py)

### Sensibilidade da cauda RTP às mudanças de relógio

Foram validados 120 pares de âncoras de parede e monotônico por
rodada. O auditor encontrou quatro mudanças de offset superiores
a 0,25 ms em cada execução. A repetição com observador aprovado
não teve interseção entre intervalos detectados e recortes RTP.
Na primeira rodada, um intervalo com mudança de −1,3225 ms
intersectou o recorte central. Para a contraprova, foram retirados
todos os pares cujo trajeto capturado tocava o intervalo entre as
duas âncoras. Essa exclusão é mais ampla que o instante da mudança.

| Rodada e recorte | Pares totais | Pares excluídos | Pares >5 ms retidos | P99 agregado retido |
| --- | ---: | ---: | ---: | ---: |
| Controle 1×4, primeiro | 120.083 | 0 | 0 | 0,640 ms |
| Primeira 2×2, central | 119.796 | 8.785 | 2.029 | 6,110 ms |
| Repetição 2×2, primeiro | 120.162 | 0 | 2.558 | 8,896 ms |

Os p99 acima são do conjunto agregado de pares vinculados. O
protocolo de capacidade continua usando os p99 direcionais do
executor. A comparação mostra que as mudanças detectadas pelo
sampler não são condição para a falha. O sampler não distingue
excursões ocorridas inteiramente entre duas âncoras, e a análise
não transforma o controle histórico em par elegível.

Para reproduzir, use Python 3.11 ou mais recente, com PYTHONPATH
apontando para benchmarks/capacity-cps10/generator. Execute o
auditor com o diretório da rodada e o número do recorte.

[Resultado](ryzen-bridge-c1000-clock-sensitivity.json) · [Auditor](../profiling/audit_bridge_clock_sensitivity.py)

### Idade dos pacotes no pico de acúmulo do Bridge c1000

O replay considera o quadro que elevou a contagem à máxima do
recorte. Quadros com o mesmo timestamp seguem a ordem da captura.
A idade é a diferença entre aquele instante e o ingresso
capturado de cada par ainda sem egresso. A contagem anterior
resulta da contagem no pico menos ingressos mais egressos nos
5 ms imediatamente anteriores.

| Recorte analisado | Em trânsito 5 ms antes | Ingressos nos 5 ms | Egressos nos 5 ms | Em trânsito no pico | Idade >5 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Controle 1×4, primeiro | 0 | 678 | 505 | 173 | 0 |
| Primeira 2×2, central | 249 | 1.407 | 692 | 964 | 53 |
| Repetição 2×2, primeiro | 586 | 771 | 520 | 837 | 251 |

Os 251 pares antigos da repetição estavam na NG 22250, sendo
98 na ida e 153 na volta. A idade máxima foi de 12,090 ms.
Na primeira rodada, os 53 antigos estavam na NG 22251.
Os grupos com maior cauda em todo o recorte podem diferir do
grupo que concentra a fila no instante do pico.

Uma rajada nos últimos 5 ms não explica a parcela antiga nos
dois ensaios. A observação registra a idade entre os pontos
de captura, sem localizar o pacote numa fila do kernel ou do
processo. O alvo seguinte é o serviço das duas instâncias a
partir dos primeiros sinais de acúmulo, com relógios alinhados.

[Resultado detalhado](ryzen-bridge-c1000-global-peak-age.json) · [Auditor](../profiling/audit_g729_rtp_backlog.py)

### Primeira execução do tracefs Bridge 2×2 c1000

O diagnóstico concluiu 2.252 chamadas a 10 CAPS, com mínimo de
1.001 ativas. O CDR e a drenagem passaram e o observador externo
aprovou 116 amostras. O Khomp foi retomado ao fim desta execução.
O auditor tracefs recusou os seis segundos rastreados porque
78.828 dos 366.135 eventos escritos foram sobrescritos nas CPUs
16, 18, 20 e 22. O buffer registrado foi de 4.099 KiB por CPU.
As contagens permanecem preservadas como evidência de capacidade
da instrumentação, sem atribuição de atraso aos pollers.

O recorte inicial teve p99 RTP de 5,165 ms na ida e 3,608 ms
na volta. A degradação mais forte apareceu no recorte central,
com 49,472/59,188 ms, fora do trace. O replay central encontrou
2.936 pares em trânsito a +59,752 s da sustentação. Desses,
2.160 tinham idade acima de 5 ms, com 1.805 na NG 22251.
Os recortes não reportaram descartes do capturador. A contagem
do replay por pares não equivale à inspeção integral da mídia.

Uma coleta posterior deve qualificar o buffer ampliado e manter
o gate de zero perdas. O recorte central é a hipótese para
localizar o maior acúmulo desta rodada. Esta medição é
diagnóstica e permanece fora da atribuição de capacidade.

[Resultado agregado](ryzen-bridge-c1000-trace-5bdae0d1da.json)

### Trace central Bridge 2×2 c1000 com buffer ampliado

A coleta de seis segundos registrou buffer de 8.195 KiB por CPU.
A auditoria vinculou 329.644 eventos à captura, sem perdas, com
incerteza máxima de cerca de 0,603 ms nas bordas. A ocupação
registrada é a do escalonador do guest. Na janela nominal de
5 ms antes do pico central, um poller da NG 22250 ficou pronto
sem despacho por todo o intervalo. Na NG 22251, um poller ficou
pronto por 4,639 ms e os outros dois seguiram escalonados por
aproximadamente 5 ms cada, um por instância.

O pico central ocorreu a +59,396 s da sustentação, com 738 pares
em trânsito e nenhum acima de 5 ms de idade. O p99 RTP do recorte
central foi 3,269/1,661 ms. O pior p99 ficou no primeiro recorte,
5,197/3,619 ms, fora desse trace. A espera pronta observada no
recorte central saudável não explica, por si só, a cauda da
tentativa anterior. Ela demonstra o que a sonda consegue medir.

A rodada concluiu 2.252 chamadas a 10 CAPS e drenou a zero. A
observação externa da rodada completa reprovou por dois PIDs no
Docker Desktop na drenagem, cerca de 100 s após a janela sustentada.
Os PIDs terminaram antes da consulta de nomes. Essa ocorrência
foi posterior à janela analisada pelo trace. O Khomp foi retomado
e os recursos da rodada foram removidos.

[Resultado e hashes](ryzen-bridge-c1000-central-trace-2d20dd9366.json)

### Pares RTP durante a espera dos pollers em Bridge 2×2

O replay Bridge 2×2 c1000 cruzou 120.083 pares RTP do recorte central com quatro esperas prontas de 5,696–6,206 ms. Com proteção de 0,603 ms por borda, três esperas coincidiram com 160 pacotes de ida acima de 5 ms. Houve encaminhamento nos dois sentidos dentro de todas as esperas. O p99 de ida dos fluxos da NG 22250 que chegaram durante a espera de 6,206 ms atingiu 7,043 ms. O recorte central agregado passou e a rodada original permanece inválida para capacidade. A primeira carga segue Bridge 2×2 c1000/120 s a 10 CAPS com dois recortes, após a janela de pausa autorizada. [Laudo](ryzen-bridge-c1000-central-poller-media.json)

A captura não associa cada pacote ao TID que o encaminhou. Os pares que ingressaram e saíram durante a espera provam continuidade parcial da instância. Use a coincidência temporal como hipótese para testar a afinidade dos pollers com controle equivalente e avaliar se a redução da cauda é reproduzível.

### Persistência do acúmulo RTP no recorte central Bridge 2×2 c1000

O replay verificou os manifestos de seis recortes nas rodadas `5bdae0d1da` e `2d20dd9366`. Ele considerou cada par PCMA validado como envelhecido entre o instante em que ultrapassou 5 ms de trânsito e o egresso observado. Essa definição mede persistência entre os pontos de captura.

| Recorte central | Tempo contínuo com par envelhecido | Pico de pares envelhecidos | Pares acima de 5 ms no recorte | P99 agregado do pareamento |
| --- | ---: | ---: | ---: | ---: |
| 5bdae0d1da | 209,816 ms | 2.734 | 21.044 | 53,670 ms |
| 2d20dd9366 | 2,189 ms | 62 | 162 | 2,706 ms |

No episódio degradado, iniciado aos 59,622 s da sustentação, houve períodos sem egresso pareado mesmo com pacotes acima de 5 ms pendentes no mesmo sentido.

| Instância e direção | Maior intervalo nessas condições | Ingressos pareados no intervalo |
| --- | ---: | ---: |
| NG 22250, ida | 31,639 ms | 202 |
| NG 22250, volta | 9,342 ms | 1 |
| NG 22251, ida | 18,055 ms | 119 |
| NG 22251, volta | 23,427 ms | 96 |

Na ida, os intervalos das duas instâncias se sobrepuseram por 11,409 ms. O intervalo de ida da NG 22250 também se sobrepôs ao de volta da NG 22251 por 10,899 ms. Isso demonstra que o ingresso observado continuou para ambos os relays durante as pausas de egresso pareado. No recorte central com trace íntegro, o maior intervalo equivalente foi 0,710 ms.

O episódio severo ficou fora das mudanças de relógio detectadas pelo sampler e fora dos seis segundos de trace. A resolução do sampler limita a conclusão sobre excursões entre âncoras. O replay cobre pares validados e não identifica a thread ou a fila responsável. A hipótese operacional é de degradação de serviço sobreposta entre relays. O próximo diagnóstico deve verificar os dois relays e os dois sentidos com a mesma base temporal, preservando os critérios de captura e a janela de 120 s. Os recortes são diagnósticos e não mudam o ranking de capacidade. [Agregados e hashes](ryzen-bridge-c1000-aged-backlog.json) · [Auditor](../profiling/audit_bridge_aged_backlog.py)

### Cadência de cabeçalhos fora dos recortes Bridge c1000

O scanner releu os 45.039.999 e 45.040.002 registros das duas capturas contínuas, conferiu SHA-256, contagem de registros, conclusão do gravador e zero descartes. A análise se restringiu aos 120 s sustentados, ao PCMA PT 8 e às faixas RTP das instâncias da rodada. A contagem usa bins de 1 ms pelo timestamp para tolerar registros gravados fora da ordem temporal.

O filtro diagnóstico exige pelo menos 5 ms de sobreposição de bins sem egresso entre as duas instâncias no mesmo sentido, pelo menos dez ingressos observados no hiato completo de cada instância e ausência de interseção com uma mudança de relógio detectada pelo sampler. Esses limiares selecionam candidatos para inspeção, sem alterar os gates de capacidade.

| Rodada | Início após a rampa | Sobreposição na ida | Recorte com payload |
| --- | ---: | ---: | --- |
| 5bdae0d1da | 59,643 s | 11 ms | Central |
| 5bdae0d1da | 59,664 s | 10 ms | Central |
| 2d20dd9366 | 89,619 s | 12 ms | Fora dos três recortes |

A captura de cabeçalhos localizou um episódio tardio na rodada com trace central íntegro. A coleta central não alcançou esse episódio. O scanner não pareia pacotes e a contagem de ingressos vale para cada hiato completo. A conclusão se limita à coincidência temporal observada no loopback. O recorte perto de +90 s é um alvo adicional para coleta de payload e trace. A rodada de confirmação com os dois recortes já definidos permanece na fila.

Use `audit_bridge_wire_cadence.py RODADA` para gerar os insumos privados, `gap-scan --bridge-cadence INSUMOS CAPTURA.PCAP.GZ` para obter as observações e `audit_bridge_wire_cadence.py RODADA --summarize OBSERVAÇÕES` para gerar o agregado. [Evidência](ryzen-bridge-c1000-wire-cadence.json)

### Pareamento RTP na pausa tardia do Bridge c1000

O scanner extraiu janelas de cabeçalhos das duas capturas contínuas, preservando timestamps, comprimentos originais e os bytes registrados no snaplen de 96. O pareamento exige uma chave única por shard, sentido, SSRC, sequência, timestamp RTP e prefixo de payload. Os artefatos contínuos foram conferidos por SHA-256 e contagem. No trecho central em que também existe captura integral do payload, os dois métodos produziram exatamente os mesmos 28.116 pares de timestamps por shard e direção.

| Episódio e direção | Ingressos na pausa | Egressos na pausa | Pares pendentes há mais de 5 ms no ponto médio |
| --- | ---: | ---: | ---: |
| +89,619 s, NG 22250, ida | 0 | 0 | 0 |
| +89,619 s, NG 22251, ida | 18 | 0 | 0 |
| +59,643 s, NG 22250, ida | 0 | 0 | 6 |
| +59,643 s, NG 22251, ida | 44 | 0 | 351 |

No hiato tardio de 12 ms, os 18 ingressos da NG 22251 chegaram de 11,667 a 11,990 ms após o início e saíram em até 0,638 ms. Os sentidos de volta tiveram ingressos e egressos durante o hiato de ida. No hiato central de 11 ms, a NG 22251 recebeu ingressos desde o primeiro microssegundo, e o maior trânsito entre os ingressos nesse intervalo foi 66,139 ms. Seis pares de ida da NG 22250 e 348 da NG 22251 entraram antes do hiato central e saíram após o fim.

A janela tardia serve de controle de escassez de ingresso observado no loopback. O episódio central continua prioritário para localizar o acúmulo entre os pontos de captura. O pareamento por prefixo limita a verificação de conteúdo aos bytes retidos. A interpretação dos timestamps e do encaminhamento continua restrita à captura local. A capacidade aprovada permanece a já registrada. [Agregados e controle](ryzen-bridge-c1000-late-prefix-pairs.json)

Para reproduzir, gere os insumos com `audit_bridge_wire_backlog.py RODADA INÍCIO_US DURAÇÃO_US`. Execute `gap-scan --bridge-extract INSUMOS CAPTURA.PCAP.GZ > RECORTE.PCAP` e repita o comando Python com `--extract RECORTE.PCAP`. Início e duração são relativos à janela sustentada, em microssegundos. Preserve os recortes no arquivo privado.

### NAT IPv4 com as máscaras de poller da candidata Bridge

A fixture P2 executou uma chamada OpenSIPS/B2BUA com SNAT IPv4 real em três namespaces WSL isolados. O RTPengine de referência da candidata foi executado com dois workers e um poller de mídia por CPU. As máscaras 16/18 e 20/22 foram testadas em rodadas sequenciais, com um daemon por rodada. O hash do binário e as máscaras efetivas foram conferidos na partida, com o diálogo ativo e após a drenagem.

Cada lado recebeu 200 pacotes PCMA sem perdas ou duplicação. O chamador recebeu 880 Hz e o receptor 440 Hz em 20/20 janelas. Os dois fluxos NG seguiram em userspace. As capturas interna e externa registraram zero descartes e zero pacotes de comunicação direta entre os endpoints. A oferta com endereço privado, a porta-fonte RTP traduzido, os dois diálogos SIP, a recusa 403 da porta SIP fora do trunk e o encerramento com zero sessões NG foram verificados.

A reprodução usa `run-bridge-poller-pin-nat.sh CHECKOUT RUNTIME SIPP NFT_ROOT DIRETÓRIO_EVIDÊNCIA`. Use a árvore do canário de afinidade Bridge sobre `0b9acc60569177a1876ccb5e27100c6293b3ed57`, o runtime e o SIPp selados e os pacotes Debian `nftables` e `libnftables1` extraídos em `NFT_ROOT`. O ensaio cobre RTP claro e a compatibilidade de cada máscara com o NAT. NAT simultâneo em 2×2, TLS e capacidade seguem fora da prova. As interfaces e regras do ensaio existem apenas nos namespaces próprios. [Evidência](ryzen-bridge-pinned-nat-functional.json)

### NAT simultâneo em Bridge 2×2

No canário WSL2 com três namespaces privados, um OpenSIPS B2BUA roteou duas chamadas simultâneas pelos sets 50 e 51. O roteador aplicou SNAT para dois endereços no lado externo da fixture e traduziu as portas RTP 21000 → 41000 e 21010 → 41010. As portas SIP 5060 e 5064 foram preservadas. Cada ligação teve um Call-ID NG exclusivo, um set distinto e dois fluxos RTP em userspace.

| NG | CPUs dos pollers | PCMA recebido por ponta | Tom recebido no chamador / receptor | Sessões residuais |
| --- | --- | ---: | --- | ---: |
| 22250 | 16, 18 | 200 | 880 / 440 Hz | 0 |
| 22251 | 20, 22 | 200 | 1040 / 520 Hz | 0 |

As quatro pontas aprovaram o tom esperado em 20/20 janelas, sem duplicação ou perda. As máscaras permaneceram iguais na partida, durante as duas chamadas ativas e após a drenagem. O replay verificou os dois diálogos SIP por chamada, endereço privado na oferta, portas RTP traduzidas, zero comunicação direta entre as pontas e zero descartes de captura.

Uma tentativa com tradução da porta de origem SIP 5064 → 5060 deixou as respostas ao segundo INVITE na porta anunciada pelo Via e o segundo diálogo ficou sem ACK observado. A prova aprovada usa NAT de endereço no SIP e NAT de endereço e porta no RTP. A reprodução usa `run-bridge-poller-pin-nat.sh CHECKOUT RUNTIME SIPP NFT_ROOT DIRETÓRIO_EVIDÊNCIA --dual`. TLS, mudança de porta SIP com rport e capacidade sustentada permanecem em seus gates próprios. [Evidências e hashes](ryzen-bridge-pinned-nat-dual-functional.json)

### NAT simultâneo com tradução da porta SIP e rport

A variante `--dual-rport` do canário Bridge 2×2 traduziu a porta SIP do segundo chamador de 5064 para 5060. O SIPp anunciou `rport` no Via. A captura externa confirmou o 200 OK do INVITE destinado à porta 5060, com `rport=5060`. A captura interna registrou a resposta retornando à porta 5064 do cliente.

Os dois diálogos estiveram ativos ao mesmo tempo, um por NG. Cada ponta recebeu 200 pacotes PCMA, com quatro tons distintos, sem perdas, duplicações ou tráfego direto. As quatro máscaras de poller foram preservadas até a drenagem. O laudo inicial de captura parou por um filtro que tratava `sip.Via.rport` como inteiro. A execução SIP/RTP já havia encerrado e a auditoria corrigida aprovou os mesmos PCAPs, com zero descartes.

A prova é funcional em UDP e PCMA, em três namespaces privados. A capacidade sustentada e o comportamento em TLS ou após troca de mapeamento durante um diálogo têm provas próprias. [Agregados e hashes](ryzen-bridge-pinned-nat-rport-functional.json)

### TLS e SDES atrás de NAT com afinidade por poller

O modo `--sdes-nat` executou a fixture P2 de re-INVITE reverso `reverse-change` em três namespaces privados. O runtime usou OpenSIPS 3.6.10 e os módulos TLS oficiais 3.6.10-1 em uma sobreposição descartável. O RTPengine manteve um poller na CPU 16 e outro na 18 na partida, durante a chamada e após o encerramento.

O SBC negou o cliente sem certificado. A chamada de teste usou TLS 1.3 e SDES nas duas pernas. O tronco iniciou o re-INVITE e as pontas autenticaram 200 pacotes PCMA antes e 200 depois da troca de portas. A captura encontrou 200 retornos na porta externa 41000 e outros 200 na 41010. Em cada fase e ponta, os respectivos tons foram confirmados em 20 de 20 janelas. Houve zero comunicação direta entre os endpoints, zero descartes pelo capturador e zero sessões NG após BYE.

A primeira tentativa encontrou módulos TLS 3.6.11 com o core 3.6.10. O loader recusou a ABI divergente. Com os módulos exatos, o canário ainda precisou selecionar o Python do Debian, que já tinha `pylibsrtp`. A repetição aprovada preservou os binários selados e usou os novos módulos somente na fixture.

Reproduza com `LUMINOR_NAT_TLS_MODULES` apontando para os três módulos TLS 3.6.10-1 e `run-bridge-poller-pin-nat.sh CHECKOUT RUNTIME SIPP NFT_ROOT DIRETÓRIO_EVIDÊNCIA --sdes-nat`. A prova é de uma instância sob NAT e renegociação. A prova NAT simultânea 2×2 permanece a da campanha UDP. [Evidências e hashes](ryzen-bridge-pinned-nat-sdes-functional.json)

### Persistência do custo G.729 no par c624 de cinco minutos

A leitura dos samplers vinculados ao par aprovado 4×1 → 1×4 reproduziu o resultado agregado em 299 s observados por braço. O auditor dividiu a janela nominal em dez blocos de 30 s e usou deltas dos contadores por PID com identidade estável, divididos pelos pacotes NG em userspace. Os dois braços registraram 18.657.812 e 18.657.777 pacotes, respectivamente para 1×4 e 4×1.

| Processo ou grupo | 1×4, µs/pacote NG | 4×1, µs/pacote NG | Variação observada por bloco |
| --- | ---: | ---: | ---: |
| SBC completo | 17,929 | 13,815 | −24,25% a −21,08% |
| RTPengine | 17,034 | 12,903 | −25,56% a −22,44% |
| SIPp | 19,168 | 14,978 | −23,04% a −19,87% |
| OpenSIPS | 0,308 | 0,325 | −1,66% a +10,17% |

O ganho observado do SBC persistiu ao longo desta rodada. O SIPp também ficou mais barato nos dez blocos, embora tenha usado CPUs reservadas separadamente. Nas quatro vCPUs do SBC, o tempo observado em softirq caiu de 3,239% para 1,532%. A razão descritiva CPU do SBC ÷ CPU do SIPp passou de 0,935 para 0,922, com variação de −1,390%. A razão RTPengine ÷ SIPp passou de 0,889 para 0,862, com variação de −3,054%. Essas razões descrevem a variação conjunta e não estimam um efeito causal ajustado. Os blocos são subamostras de um único par.

O resultado bruto de 22,95% de economia se mantém para o par arquivado. Sua atribuição isolada à topologia continua limitada pela variação concomitante do gerador e pela ordem única. O resultado compara eficiência em c624. Os patamares sustentados aprovados e o plano de testes continuam os da campanha existente.

Reproduza com `audit_g729_c624_cpu_blocks.py CONTROLE CANDIDATA LAUDO_PUBLICADO TICKS`, usando o `CLK_TCK` de 100 Hz da bancada e o [laudo de identidade do par](ryzen-g729-c624-paired-archive-integrity.json). [Blocos, contadores e hashes](ryzen-g729-c624-cpu-blocks.json)
