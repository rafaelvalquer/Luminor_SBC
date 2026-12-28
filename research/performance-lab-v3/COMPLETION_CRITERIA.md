# Critérios de conclusão da pesquisa de performance

## Linhas prioritárias

| Linha da missão | Estado | Evidência e condição pendente |
| --- | --- | --- |
| P0 · Medição e controles | Em qualificação | A carga Bridge c688 do SBC completo vincula a captura monotônica SIP/NG ao PCAP original e audita os recortes RTP. Uma rodada de controle foi excluída do pareamento por falta de observação do host no início da janela. O procedimento agora exige pré-teste e cobertura completa. [Prova](results/SBC-COMPLETO.md#repetição-de-bridge-c688-com-captura-monotônica) |
| P1 · Epoll e pollers | INCONCLUSIVE | A variante F completou seis pares elegíveis sem ganho confirmado. O tamanho de poller 16 foi promissor em um par Standard c150. Repetições no mesmo orçamento e com ordem alternada seguem pendentes. [Registro](EXPERIMENT_REGISTRY.md) |
| P2 · Múltiplos RTPengines | PROMISING | Bridge, PCMU e G.729 cobrem 1×4, 2×2 e 4×1 em quatro vCPUs, e 1×8, 2×4, 4×2 e 8×1 em oito vCPUs, em c128/30 s. Ambos os braços 2×2 e 4×1 aprovaram Bridge Docker c632/90 s com oito shards fixos. O 4×1 aprovou PCMU e G.729 c252/60 s. A escolha por capacidade sustentada e os gates funcionais para integração seguem pendentes. [Candidata](candidate/README.md) |
| P3 · Encaminhamento em kernel | BLOCKED para capacidade da candidata | Debian 13 em QEMU comprovou encaminhamento e drenagem. A Lightsail tem ABBA kernel/userspace local histórico a c36 e 8 CAPS. O Docker WSL2 atual carece de módulo xt_RTPENGINE e headers correspondentes. A comparação de capacidade da candidata exige kernel compatível e gerador qualificado. [Prova](results/P3-KERNEL-QEMU.md) · [Série histórica](candidate/README.md#evidência-complementar-por-máquina) |
| P4 · Escala de CPUs | PROMISING para escolher orçamento | Em Bridge c504/60 s com oito shards fixos, quatro vCPUs usaram menos CPU por pacote nas duas ordens. Oito vCPUs tiveram menor RTP p99. A escala física depende de uma bancada com isolamento verificável de núcleos. |
| P5 · Tecnologias próprias | Em avaliação | O lote ficou acima do controle em CPU no Bridge c128 nas duas ordens. Testes de rajadas mensuráveis e gates de ciclo de vida precedem nova candidatura. [Protótipo](results/P6-PROTOTIPO.md) |
| P6 · Transcoding | PROMISING em instância única | Standard e Luminor aprovaram tons a c150/30 s em 1×4 e os canários de quatro e oito vCPUs. As duas variantes 2×2 reprovaram nas mesmas dez janelas tonais do canário multi-instância. A qualidade com voz real e o teste sustentado continuam pendentes. |

## Gates para uma candidata final

| Gate | Evidência atual | Condição para aprovação |
| --- | --- | --- |
| Ciclo SIP e mídia | P4 2×2 no Docker passou CANCEL, re-INVITE, isolamento entre sets após perda do daemon, encerramento SIP individual via MI e pass-through RFC 4733 | Verificar NAT de mídia e completar a regressão por perfil final, incluindo CDR e políticas de DTMF aplicáveis |
| 60 s e cinco minutos | O SBC completo 2×2 passou nos sete gates e no replay suplementar em Bridge c688/300 s a 10 CAPS, com SIP/NG, RTP e CDR conciliados. [Evidência](results/SBC-COMPLETO.md#bridge-c688-por-cinco-minutos) | Aplicar os mesmos gates aos demais perfis candidatos e às janelas prolongadas. |
| Três rodadas independentes de 30 min | Pendente | As tentativas c500 foram interrompidas por QEMU. O c688 completou 30 min e reprovou em RTP, CDR e correlação SIP/NG. Qualificar a fixture CDR, diagnosticar a captura e concluir as três rodadas com os gates existentes. [Resultado](results/SBC-COMPLETO.md#primeira-janela-bridge-de-30-minutos) |
| Capacidade máxima e CAPS crescentes | Bridge 2×2 e 4×1 aprovados em c688/90 s a 10 CAPS. C752 teve cauda RTP acima do gate por fluxo. Bridge 2×2 aprovou 160 CAPS em janela separada c256/30 s com reserva RTP de 100% | Reproduzir o limite por modalidade, isolar gerador e confirmar degradação com refinamento e margem |
| Tráfego misto | Canário Standard de instância única com 40 chamadas por classe. Perfis históricos A, B e C na Hostinger com 100 chamadas por perfil | Medir a candidata final por classe com mistura estável e testar a distribuição entre instâncias |
| Qualidade de mídia e voz | Cabeçalhos contínuos, contadores e tons decodificados nos perfis que passaram | Áudio real autorizado, avaliação independente e cobertura de todo o ciclo |
| Estabilidade | Pendente | Executar as 24 horas da pesquisa e o soak de 72 horas do plano do produto após qualificar o perfil |
| RC.1 | Pendente de seleção | Consolidar somente perfis aprovados, com configuração opt-in, rollback, build reproduzível e relatório por modo |
