# P9 · Modelo de orçamento de mídia

Para mídia bidirecional contínua, N sessões com ptime P entregam N × 2 × 1000/P pacotes por segundo ao SBC. Com 1.000 chamadas e P=20 ms, a previsão é 100.000 pps de ingresso. O primeiro controle corrigido registrou 5.899.935 pacotes encaminhados pelo RTPengine em aproximadamente 59 s de amostragem sustentada. O valor é compatível com a previsão. Na análise de ciclos, usar o intervalo real entre os counters NG na mesma janela do perf.

A meta Hostinger de c2000, 10 CAPS e 70% do orçamento de duas vCPUs equivale a 1,4 núcleo-s por segundo. Com 200.000 pps, o orçamento agregado é 7,000 µs de CPU por pacote antes de separar sinalização, sincronização e custo fixo. A referência histórica de 86,09% equivale a 8,609 µs de CPU agregada por pacote e exige redução de 18,69% do total. Essa conta é um requisito de engenharia dependente da reprodução da baseline.

Use regressões distintas para CPU do RTPengine, CPU do OpenSIPS e custo de kernel. Em um ponto fixo, perf e contadores NG permitem relacionar ciclos por pacote. Para identificar custo fixo e marginal, repita degraus de concorrência mantendo CAPS e ptime. Para identificar custo SIP, mantenha a mídia constante ou execute a campanha SIP separada. Modele frames de codec por direção e registre frequência efetiva em hardware que a exponha.

Para escala, meça capacidade sustentada por número de cores físicos e mantenha SMT como fator explícito. Ajuste Amdahl ou a Universal Scalability Law somente com pontos reais, variância por ponto e resíduos. As frações de amostras de perf podem se sobrepor e não são um orçamento aditivo de CPU. Intervalos de previsão orientam a próxima carga, cuja aprovação exige teste direto.

fit_scalability.py recebe pontos sustentados PASS de uma única bancada, com baseline de um núcleo, no CSV physical_cores,calls_sustained,classification. Ajusta Amdahl e USL com coeficientes não negativos no espaço do custo normalizado. Exibe capacidade observada, speedup, eficiência e resíduos em chamadas. O teste sintético recuperou os parâmetros esperados e rejeitou dados sem baseline. Valores de carga oferecida fixa, incluindo a série histórica Ryzen de 1.200 chamadas, não representam tetos de capacidade. [Gunther 2008](https://arxiv.org/abs/0808.1431)

## Custo observado em Bridge no Ryzen

As quatro janelas abaixo têm 59 s de cobertura atribuída ao RTPengine. O custo de CPU divide o tempo acumulado do processo pelos pacotes encaminhados no intervalo. A métrica inclui processamento de controle no daemon.

| Rodada | Pacotes encaminhados | pps observados | µs de CPU do RTPengine por pacote | NG residuais |
| --- | ---: | ---: | ---: | ---: |
| Controle ABBA c1000 elegível | 5.899.915 | 99.998,6 | 19,666 | 0 |
| P10 c1000 | 5.901.001 | 100.017,0 | 24,155 | 0 |
| P10 c1250 inicial | 7.375.948 | 125.016,1 | 20,892 | 674 |
| P10 c1250 instrumentado | 7.374.043 | 124.983,8 | 22,277 | 0 |

A taxa observada ficou a menos de 0,02% da previsão de 100.000 pps em c1000 e 125.000 pps em c1250. A distância entre os custos c1000 foi de 22,8% sobre o menor valor. O ajuste de custo marginal exige réplicas com a mesma instrumentação e reserva de CPU. O c1250 inicial entra apenas como observação sustentada antes da falha de drenagem. [Confirmação c1000](../results/P1-EPOLL-ABBA-G.md) · [Patamares P10](../capacity/README.md)

O executor dimensiona a faixa do relay com min=12000 e max=min(65000,12000+4×chamadas+2000). A faixa vai até 19.000 em c1250 e 22.000 em c2000. O snapshot final da falha c1250 mostrou 2.696 portas para 674 sessões, quatro por sessão. O tempo de retenção e os contadores de portas disponíveis entram na análise de saturação junto à CPU e à íntegra dos ciclos NG.

### Referência do par c1000/c1125 com recursos iguais

O replay verificou `result.json` e `sampler.jsonl` pelos manifestos. As 60 amostras de cada braço contêm a mesma identidade RTPengine por PID e início do processo e o contador de pacotes em todas as amostras. A diferença das duas leituras NG extremas usa exatamente os limites da janela de CPU. O replay reproduziu os totais de CPU e NG do resultado original. O maior intervalo entre amostras ficou abaixo de 1,005 s nos dois braços.

| Patamar | Janela medida | Pacotes NG encaminhados | Pacotes/s | CPU RTPengine | µs CPU RTPengine/pacote | µs CPU SBC/pacote |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c1000 | 59,000 s | 5.899.512 | 99.991,4 | 131,31 s | 22,258 | 22,444 |
| c1125 | 59,001 s | 6.639.100 | 112.524,9 | 149,78 s | 22,560 | 22,723 |

O custo observado do RTPengine por pacote aumentou 1,36% neste par. O custo SBC soma o tempo dos processos RTPengine e OpenSIPS, com sinalização e processamento de mídia ocorridos na mesma janela. Ele cobre CPU atribuída aos processos. CPU de kernel fora desse contexto e variabilidade entre rodadas exigem medições próprias. Use a referência com a repetição em ordem inversa e depois com o par c1125/c1250 para estimar a variação entre patamares.

```bash
python3 -B research/performance-lab-v3/mathematical-models/audit_bridge_budget.py "$rodada/bridge"
```

Replay Debian WSL2 sobre `6596c654`, em `E:/Luminor-SBC-evidence/P10-bridge-budget.3SAGjiIU`, SHA-256 de `manifest.sha256` `800d4738ee0758ca007c7d9005a945f1f9aafa0a9d892c15797d7d9cb5981b30`. Passaram 217 regressões e dois testes específicos do alinhamento.

### Orçamento do par c1125/c1250

Com os recursos dimensionados para c1250 nos dois braços e o mesmo replay, as janelas de CPU e NG voltaram a coincidir.

| Patamar | Janela medida | Pacotes NG encaminhados | Pacotes/s | µs CPU RTPengine/pacote | µs CPU SBC/pacote |
| --- | ---: | ---: | ---: | ---: | ---: |
| c1125 | 59,000 s | 6.636.584 | 112.484,6 | 18,223 | 18,381 |
| c1250 | 58,999 s | 7.371.408 | 124.941,6 | 19,897 | 20,027 |

Ao passar de c1125 a c1250, a concorrência cresceu 11,11%, a CPU do RTPengine cresceu 21,28% e o custo por pacote cresceu 9,19%. O c1125 medido no par anterior tinha outro dimensionamento de portas e timeouts e registrou 22,560 µs por pacote. Os dois resultados de c1125 mostram que o nível de CPU varia entre execuções. Faltam medições em ordem inversa para estimar custo marginal de forma repetível.

Replay Debian WSL2 sobre `d0241095`, em `E:/Luminor-SBC-evidence/P10-bridge-budget.sdU2uRhr`, SHA-256 de `manifest.sha256` `e8062f5ad4a9753ac4ac876c4725175aa05728f23387f175f1985bb3303228e2`. Passaram as 217 regressões e os dois testes específicos do alinhamento.

No início da ordem inversa, o c1250 encaminhou 7.372.956 pacotes em 58,996 s e registrou 19,312 µs de CPU RTPengine por pacote e 19,424 µs de CPU SBC por pacote. A observação individual complementa os 19,897 µs/pacote do primeiro c1250 sob os mesmos recursos. Um QEMU apareceu após o c1250 e antes da janela sustentada do c1125. O delta entre os patamares na ordem inversa permanece sem medida elegível. Replay em `E:/Luminor-SBC-evidence/P10-bridge-budget.L2vFS5MQ`, SHA-256 de `manifest.sha256` `19f6adf893174845b13ad909c62a2d2fb5662662989ecdc86a4b1d4dede1e9b4`. [Ocupação e capturas](../capacity/README.md#repetição-em-ordem-inversa)

### Comparação em ambas as ordens

A repetição em fila passou com ambos os braços na mesma reserva. O replay alinhou aproximadamente 59 s de pacotes e CPU por braço. Na ordem inversa, c1250 encaminhou 7.374.040 pacotes a 124.983,6 pps e c1125 encaminhou 6.637.014 a 112.491,5 pps.

| Ordem elegível | CPU RTPengine por pacote em c1125 | CPU RTPengine por pacote em c1250 | Variação de c1250 sobre c1125 |
| --- | ---: | ---: | ---: |
| c1125 → c1250 | 18,223 µs | 19,897 µs | +9,19% |
| c1250 → c1125 | 19,578 µs | 18,553 µs | −5,24% |

O sinal do delta variou mesmo após verificar a proveniência entre os dois pares. As observações sustentam c1250 como patamar exploratório. A atribuição do custo a concorrência, posição da rodada ou variação temporal exige novos blocos pareados. O replay CPU/NG está em `E:/Luminor-SBC-evidence/P10-bridge-budget.xUCpXWrC`, SHA-256 de `manifest.sha256` `1716aa0608026cc77ec43113289908a2155fdc10c2ae1fd163bae0fa738d8e14`. A comparação das duas ordens está em `E:/Luminor-SBC-evidence/P10-frontier-orders.EhGy01U7`, SHA-256 de `manifest.sha256` `8acae991c1391d8bedc430d907fe5a90a40666991fdf194abc6b8ab34c067275`.

### Decomposição por patamar e posição

O auditor da série reexecuta os gates de fronteira e de CPU/NG de cada par selado. Ele exige os mesmos insumos, topologia e afinidade, rejeita braços repetidos e confere a ordem efetiva com o plano. A cobertura do monitor deve abranger a execução dos dois braços, com até 2 s entre amostras relevantes.

Para cada par, `d` é o logaritmo da razão entre os custos de c1250 e c1125. Seja `d_D` a média dos pares na ordem direta e `d_I` a média na inversa. Sob um modelo aditivo em escala log, `(d_D + d_I)/2` estima a diferença de patamar e `(d_D − d_I)/2` estima a diferença entre a segunda posição e a primeira. Dar o mesmo peso a cada ordem evita que uma repetição extra de uma ordem determine a estimativa. Os valores são descritivos e a segunda posição também pode refletir deriva temporal ou efeitos da rodada anterior.

O replay dos dois pares publicados reproduziu +9,19% na ordem direta e −5,24% na inversa. Ao equilibrar as ordens, a estimativa foi **+1,72% para c1250** e **+7,34% para a segunda posição**. Um único par por ordem deixa a variação dentro de cada ordem sem estimativa. O resultado selado está em `E:/Luminor-SBC-evidence/P10-order-series.YE9dq9IU`, com SHA-256 do manifesto `5aafd6077e26d6aec51d8a09eb912481ced09a3cdd0a4d702bbee590d1cfe6f0`.

```bash
python3 -B research/performance-lab-v3/mathematical-models/audit_bridge_order_series.py \
    /caminho/par-direto /caminho/par-inverso
```

### Variação do c1125 em janelas sem QEMU observado

Os quatro braços c1125 usaram o dimensionamento da fronteira c1250, a mesma proveniência e 10 CAPS. Os dois braços mais recentes encerraram antes do QEMU observado nos respectivos c1250. A tabela descreve a repetibilidade de um patamar fixo e mantém os dois pares compartilhados fora da estimativa por ordem.

| Execução c1125 | Pacotes NG alinhados | CPU RTPengine por pacote | CPU do gerador sobre CPUs reservadas |
| --- | ---: | ---: | ---: |
| Primeiro par direto | 6.636.584 | 18,223 µs | 48,538% |
| Primeiro par inverso | 6.637.014 | 19,578 µs | 58,313% |
| Repetição após o reinício | 6.637.724 | 19,362 µs | 54,555% |
| Segunda repetição direta | 6.638.017 | 16,897 µs | 46,559% |

A amplitude relativa ao menor valor foi de 15,87% no custo por pacote e 0,022% na contagem NG. O WSL reportou 0% de steal e aproximadamente 3.393,65 MHz fixos em cada janela. Uma consulta posterior ao Windows retornou percentuais de desempenho distintos por CPU lógica, entre 118% e 122% nas primeiras quatro instâncias. Ela demonstra disponibilidade do contador. Ainda falta uma série de host alinhada às janelas medidas, de modo que a origem da variação permanece aberta. [Repetições e artefatos](../capacity/README.md#segunda-repetição-direta)

A coleta preliminar registrou cinco amostras de 32 CPUs lógicas, com início e fim de cada consulta em UTC e duração máxima de 325 ms. Foi executada sem carga SIP. O arquivo é `E:/Luminor-SBC-evidence/P10-host-counter-d348dc008eda4d2a9ed04f1f769f0bcf/host-cpu.jsonl`, SHA-256 `56e47f1adf75218b682cfae5e23024bab89478e007de1e5b57063da047a45067`. Antes do ensaio pareado, falta verificar o custo do coletor e sua correspondência temporal com o sampler do guest.
