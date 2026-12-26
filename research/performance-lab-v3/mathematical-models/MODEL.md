# P9 · Modelo de orçamento de mídia

Para mídia bidirecional contínua, N sessões com ptime P entregam N × 2 × 1000/P pacotes por segundo ao SBC. Com 1.000 chamadas e P=20 ms, a previsão é 100.000 pps de ingresso. O primeiro controle corrigido registrou 5.899.935 pacotes encaminhados pelo RTPengine em aproximadamente 59 s de amostragem sustentada. O valor é compatível com a previsão. Na análise de ciclos, usar o intervalo real entre os counters NG na mesma janela do perf.

A meta Hostinger de c2000, 10 CAPS e 70% do orçamento de duas vCPUs equivale a 1,4 núcleo-s por segundo. Com 200.000 pps, o orçamento agregado é 7,000 µs de CPU por pacote antes de separar sinalização, sincronização e custo fixo. A referência histórica de 86,09% equivale a 8,609 µs de CPU agregada por pacote e exige redução de 18,69% do total. Essa conta é um requisito de engenharia dependente da reprodução da baseline.

Use regressões distintas para CPU do RTPengine, CPU do OpenSIPS e custo de kernel. Em um ponto fixo, perf e contadores NG permitem relacionar ciclos por pacote. Para identificar custo fixo e marginal, repita degraus de concorrência mantendo CAPS e ptime. Para identificar custo SIP, mantenha a mídia constante ou execute a campanha SIP separada. Modele frames de codec por direção e registre frequência efetiva em hardware que a exponha.

Para escala, meça capacidade sustentada por número de cores físicos e mantenha SMT como fator explícito. Ajuste Amdahl ou a Universal Scalability Law somente com pontos reais, variância por ponto e resíduos. As frações de amostras de perf podem se sobrepor e não são um orçamento aditivo de CPU. Intervalos de previsão orientam a próxima carga, cuja aprovação exige teste direto.
