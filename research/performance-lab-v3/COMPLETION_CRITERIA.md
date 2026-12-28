# Critérios de conclusão da pesquisa de performance

## Linhas prioritárias

| Linha da missão | Estado | Evidência e condição pendente |
| --- | --- | --- |
| P0 · Medição e controles | Em qualificação | O procedimento vincula SIP/NG monotônico ao PCAP, audita mídia e exige cobertura do host. Em Bridge c1000, o relógio de parede inverteu NG DELETE/ACK. Em c832/300 s, o sidecar monotônico divergiu de dois PCAPs na ordem entre SIP 200 e NG ANSWER. Qualificar uma fonte de ordem independente sob carga e medir sua sobrecarga. [Prova](results/SBC-COMPLETO.md#bridge-41-no-ryzen-com-o-executor-reproduzível) |
| P1 · Epoll e pollers | INCONCLUSIVE | A variante F completou seis pares elegíveis sem ganho confirmado. Poller 16 apresentou ganho em uma ordem a 16+16 CAPS no Perfil F da Hostinger. A repetição excedeu o limite de latência interna e elevou o custo do slice. [Registro](EXPERIMENT_REGISTRY.md) |
| P2 · Múltiplos RTPengines | PROMISING | Bridge 2×2 c688/300 s e 4×1 c832/90 s passaram no SBC completo. O 2×2 reduziu CPU por pacote em dois pares válidos de c688/90 s. PCMU e G.729 aprovaram c496/60 s em 2×2. A escolha sustentada e os gates funcionais de integração seguem pendentes. [Candidata](results/SBC-COMPLETO.md#resumo-comparativo-por-bancada) |
| P3 · Encaminhamento em kernel | BLOCKED para capacidade da candidata | Debian 13 em QEMU comprovou encaminhamento e drenagem. A Lightsail tem ABBA kernel/userspace local histórico a c36 e 8 CAPS. O Docker WSL2 atual carece de módulo xt_RTPENGINE e headers correspondentes. A comparação de capacidade da candidata exige kernel compatível e gerador qualificado. [Prova](results/P3-KERNEL-QEMU.md) · [Série histórica](candidate/README.md#evidência-complementar-por-máquina) |
| P4 · Escala de CPUs | PROMISING para escolher orçamento | Em Bridge c504/60 s, quatro vCPUs usaram menos CPU por pacote nas duas ordens e oito vCPUs tiveram menor p99 RTP no perfil anterior. No SBC completo com oito vCPUs, 1×8 em G.729 c496/60 s passou e o par 2×4 ficou inválido por timestamps. A comparação de escala segue pendente. |
| P5 · Tecnologias próprias | Em avaliação | O lote ficou acima do controle em CPU no Bridge c128 nas duas ordens. Testes de rajadas mensuráveis e gates de ciclo de vida precedem nova candidatura. [Protótipo](results/P6-PROTOTIPO.md) |
| P6 · Transcoding | PROMISING em instância única | Standard e Luminor aprovaram tons a c150/30 s no perfil 1×4. As duas variantes 2×2 reprovaram nas mesmas dez janelas tonais. Na Hostinger, o Standard passou no p99 de rota a 13+13 CAPS/300 s e o Luminor reprovou nesse par. A qualidade com voz real e a estabilidade sustentada continuam pendentes. |

## Gates para uma candidata final

| Gate | Evidência atual | Condição para aprovação |
| --- | --- | --- |
| Ciclo SIP e mídia | P4 2×2 no Docker passou CANCEL, re-INVITE, isolamento entre sets após perda do daemon, encerramento SIP individual via MI e pass-through RFC 4733 | Verificar NAT de mídia e completar a regressão por perfil final, incluindo CDR e políticas de DTMF aplicáveis |
| 60 s e cinco minutos | Bridge 2×2 c688/300 s e 4×1 c752/300 s passaram a 10 CAPS. O c752 usa SIPp 3.7.9 e a cadência RTP de ingresso apresentou maior variação. PCMU e G.729 2×2 aprovaram c496/60 s. [Evidência](results/SBC-COMPLETO.md#resumo-comparativo-por-bancada) | Aplicar os mesmos gates aos demais perfis candidatos e às janelas prolongadas. |
| Três rodadas independentes de 30 min | Pendente | O c688 em 2×2 completou duas janelas inválidas. O snapshot CDR corrigido passou na segunda e persistiram falhas RTP e SIP/NG. A primeira janela em c752 com 4×1 e SIPp 3.7.9 concluiu 18.804 chamadas e ficou inválida pela cobertura do host, ordem NG e p99 RTP do primeiro recorte. [Evidências](results/SBC-COMPLETO.md#bridge-c752-por-30-minutos) |
| Capacidade máxima e CAPS crescentes | Bridge 4×1 aprovou c832/90 s a 10 CAPS e c1000/120 s ficou inválido pela ordem NG no PCAP. Bridge 2×2 aprovou 160 CAPS em janela separada c256/30 s com reserva RTP de 100% | Reproduzir o limite por modalidade, isolar gerador e confirmar degradação com refinamento e margem |
| Tráfego misto | Hostinger a 13+13 CAPS/300 s com 3.900 chamadas por classe e braço, mídia e CDR aprovados. Standard passou em latência interna, com cauda RTP amostral. Luminor reprovou em latência interna. [Evidência](results/HOSTINGER-RC2-BYE.md#luminor-corrigido-na-mesma-oferta-de-26-caps) | Repetir com espaço de captura e janela de bancada comparável. Testar a candidata final por classe e medir a distribuição entre instâncias. |
| Qualidade de mídia e voz | Cabeçalhos contínuos, contadores e tons decodificados nos perfis que passaram | Áudio real autorizado, avaliação independente e cobertura de todo o ciclo |
| Estabilidade | Pendente | Confirmar os melhores perfis em janelas de pelo menos 30 minutos e aplicar a prova de 24 horas da pesquisa quando houver candidata e bancada qualificadas. O soak de 72 horas fica reservado à homologação do produto. |
| RC.1 | Pendente de seleção | Consolidar somente perfis aprovados, com configuração opt-in, rollback, build reproduzível e relatório por modo |
