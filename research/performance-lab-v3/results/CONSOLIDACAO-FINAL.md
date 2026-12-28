# Consolidação da engine de performance

A campanha compara sinalização OpenSIPS/B2BUA, RTPengine, API, Node Agent, PostgreSQL, CDR e Console com gerador e captura em CPUs separadas. Atividade de classe A. Os resultados de capacidade exigem os gates de SIP, p99 RTP de 5 ms por direção, integridade de mídia, CDR e drenagem do Perfil F. A homologação do produto continua sujeita ao plano mestre. Esta campanha exclui o soak de 72 horas.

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

Em c32, o maior atraso de ingresso até recvmsg foi 1,785 ms e coincidiu com 1,720 ms de espera do poller pronto. A sobreposição conservadora foi de 1,082 ms. Após recvmsg, o p99 até envio foi 16,572 µs em 608 trajetos vinculados. Em c752, a espera de wake até despacho se repetiu em 5,432 e 5,408 ms após a troca de afinidade. Esses dados localizam um atraso reproduzido no despacho do guest. A identidade da atividade concorrente e a causa no host continuam em aberto. Os casos disponíveis sustentam a investigação de escalonamento e fixture antes de qualquer alteração em lock, fila ou qualidade de mídia. [Diagnóstico](SBC-COMPLETO.md#fila-udp-da-ng-22252-no-bridge-completo-c32)

## Primeira comparação direta no Ryzen

O Perfil F em loopback usa vCPUs 16, 18, 20 e 22 para o SBC. Gerador SIPp 3.7.9 com oito shards e SHA-256 d903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8. O launcher sela imagem, fontes, serviços e gerador em launch-profile.json. A comparação preserva instrumentação passiva e exclui sondas diagnósticas no dataplane.

As tentativas c2000/60 s a 10 CAPS foram recusadas antes do primeiro diálogo em 1×4 e 4×1. O controle RTP precisa de janela maior que a duração do diálogo mais 1,160 s. Duração base de c2000 a 10 CAPS é 200 s. O reteste serial usa c2000/300 s, em execução a partir de bridge-c2000-w300-i1-20261228-143408-adaaef8bcc. Nenhuma contagem das tentativas de 60 s entra na comparação. [Estado de execução](../EXECUTION_STATE.json) · [Executor](../candidate/README.md#bancada-dedicada-para-capacidade)

### Resultado do controle 1×4

Na janela de 300 s, o controle manteve 2.001,14 chamadas ativas em média e concluiu 5.052 de 5.052 a 10,0033 CAPS. Foram zero retransmissões SIP, 25.260 marcos CDR conciliados no PostgreSQL, Console aprovado e zero sessões NG residuais. O p99 de estabelecimento pelo relógio de parede foi de 57,925 ms. O SBC acumulou 981,78 s de CPU em 299 s amostrados (82,089% do orçamento das quatro vCPUs), dos quais 960,26 s no RTPengine e 8,25 s no OpenSIPS. O RSS do SBC alcançou 440,14 MiB e o gerador usou 76,618% de suas quatro vCPUs, com RSS de 276,75 MiB.

O executor classificou a rodada como `INVALID_MEASUREMENT`. O recorder contínuo fechou com 202.032.193 registros e 95.582 descartes no kernel. O segundo recorte atingiu o limite de 800.000 pacotes. O primeiro e o terceiro recortes não descartaram pacotes e mediram p99 RTP agregado de 23,902 e 20,113 ms, acima dos 5 ms do projeto. O maior jitter amostral foi de 16,597 ms. A perda RTP do SBC na janela completa permanece indeterminada. Os dados de CPU e sinalização caracterizam o ensaio, com a comparação de eficiência condicionada aos gates dos dois braços.

O braço 4×1 começou em `bridge-c2000-w300-i4-20261228-144716-8a9dce4e5a` após a drenagem. O SHA-256 do resultado 1×4 é `e1ad0a8887a5652e66b832c8cadf94e2c9818c1481d20c41a001be5127109f9a`, e o do log do recorder é `4a6fa801d332a657c2594647f09ddbbbfe57889017110f6acf1f07877689b92a`. [Caminhos e hashes](../EXECUTION_STATE.json)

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

## Gráficos do Ryzen

Os patamares de cinco minutos e a eficiência pareada usam recortes distintos. O gráfico de eficiência considera os braços elegíveis documentados na matriz, com CPU acumulada dos processos do SBC por pacote NG. A eficiência de escalabilidade por CPU exige uma série de capacidade com controle de uma CPU e gates iguais. Essa série ainda está pendente.

![Patamares Bridge de cinco minutos no Ryzen](ryzen-bridge-capacidade.png)

![Redução de CPU do SBC por pacote em pares válidos](ryzen-eficiencia-pareada.png)
