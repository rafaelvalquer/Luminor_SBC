# Estado da pesquisa 3.0

A auditoria independente confirmou 1.640 chamadas G.729 simultâneas por 300 s a 10 CAPS no Ryzen, com a RC.1 4×1 e admissão selada. Foram 4.692 concluídas, média de 1.641,012 ativas e zero resíduos. O replay monotônico aprovou SIP/NG, CDR e 153.897.602 registros RTP, com folga mínima de 140,045 ms antes de BYE e 140,505 ms antes de DELETE. O SBC usou 52,482% de quatro vCPUs e 516,85 MiB de RSS. O RTP p99 direcional nos recortes foi de até 4,176 ms. [Resultado consolidado](results/CONSOLIDACAO-FINAL.md#confirmação-com-admissão-selada)

A auditoria confirmou G.729 4×1 com admissão selada no Ryzen em c1500/300 s a 10 CAPS. Foram 4.552 chamadas concluídas, média de 1.501,012 ativas e zero sessões residuais. O replay monotônico conciliou SIP/NG, CDR e 136.560.002 registros RTP em 8.964 direções estáveis, além de confirmar os dois observadores de host. CPU do SBC de 48,667% das quatro vCPUs, RSS de 507,11 MiB e RTP p99 direcional de até 2,988 ms. A próxima medição é c1640/300 s, preservando o gate pré-BYE de 20 ms. [Resultado consolidado](results/CONSOLIDACAO-FINAL.md#confirmação-com-admissão-selada)

O pacote Debian RC.1 passou na VM. Após a recusa da purga com o 1×4 ativo, o ensaio confirmou nova chamada G.729 íntegra, aplicou o 4×1, reconciliou o mesmo recibo e voltou ao 1×4. A auditoria conciliou oito diálogos e 40 registros CDR. Após a drenagem, a purga removeu o executável e as unidades. [Prova do pacote](results/RC1-G729-PREFLIGHT.md#pacote-debian-experimental)

O pacote Debian experimental RC.1 foi construído e seu conteúdo passou na conferência SHA-256 após a extração. A VM está na fila exclusiva do Ryzen para verificar instalação, seleção do executável empacotado, recusa de remoção com o 1×4 ativo e purga após rollback e drenagem. [Pacote e ensaio](results/RC1-G729-PREFLIGHT.md#pacote-debian-experimental)

A fila RC.1 passou em VM Debian com PostgreSQL e systemd reais. A falha do set 53 foi compensada no 1×4. O executor reconciliou a aplicação 4×1 pelo mesmo ID e preservou todas as invocações. O rollback autorizado restaurou o 1×4. A prova conciliou sete chamadas G.729 e 35 registros CDR e liberou os listeners após o teardown. O próximo gate usa o pacote Debian experimental. [Prova integrada](results/RC1-G729-PREFLIGHT.md#execução-administrativa-integrada)

A autorização RC.1 passou em API, Node Agent e PostgreSQL reais: 403 por papel, 409 por bloqueios e 202 para publicação ou rollback autorizados. O teste com concorrência transferiu uma única reivindicação. A conclusão de runtime foi simulada na fixture administrativa; falta executá-la via systemd com o mesmo ID da fila. [Evidências](results/RC1-G729-PREFLIGHT.md#autorização-pela-api-e-fila-postgresql)

A retomada após perda do controlador passou em VM systemd com uma chamada G.729 ativa. O novo processo devolveu 503 a outra chamada, preservou áudio e invocações até o BYE, drenou e restaurou o 1×4. O diário por ID já tem regressões locais. Falta integrar a autorização via API e PostgreSQL. [Evidências](results/RC1-G729-PREFLIGHT.md#retomada-com-chamada-g729-ativa)

A fixture G.729 em Debian passou a troca 1×4/4×1, a restauração 1×4 após falha injetada no set 53 e o retorno explícito. Confirmou sete diálogos com áudio bidirecional e journal CDR conciliado. Falta exercitar retomada com chamadas ativas em systemd e vincular a autorização administrativa. [Evidência](results/RC1-G729-PREFLIGHT.md#troca-e-compensação-sob-systemd)

A VM Debian sem NIC comprovou systemd 257, rede privada da unidade e desligamento limpo. O artefato de retorno 1×4 já inicia fechado e passou no parser com CDR. A próxima etapa aplica e restaura as duas gerações completas sob systemd. [Preflight](results/RC1-G729-PREFLIGHT.md#bancada-systemd-e-perfil-14-de-retorno)

O canário da RC.1 G.729 selada passou no Ryzen a c32/30 s e 10 CAPS. Confirmou recusa SIP no arranque, abertura pelo MI após prontidão dos quatro NG e 384 chamadas concluídas com RTP e CDR auditados. O próximo gate é ativação e compensação sob systemd. [Canário](results/RC1-G729-PREFLIGHT.md#canário-g729-com-abertura-após-prontidão)

O selo G.729 opt-in já incorpora o bloqueio sem pausa e o hash de cfgutils. A configuração efetiva com CDR passou no parser e o selo anterior foi reproduzido byte a byte. A próxima prova verifica a abertura via MI e o canário G.729. [Preflight](results/RC1-G729-PREFLIGHT.md#selo-g729-com-admissão-fechada)

O fechamento de admissões passou em Bridge PCMA 4×1. A fixture confirmou 503 e ACK para um INVITE já registrado no TM, mídia íntegra nas quatro chamadas anteriores e os inventários SIP e NG zerados depois dos BYEs. A próxima etapa integra o gate ao artefato selado G.729. [Prova](results/RC1-G729-PREFLIGHT.md#fechamento-com-quatro-diálogos-ativos)

A prova local de drenagem 4×1 em Bridge PCMA detectou oito entidades B2BUA, quatro tuplas, 12 transações TM e uma sessão em cada NG com as quatro chamadas ativas. A troca foi recusada pelo observador. Depois de CANCEL, re-INVITE e BYE no ciclo da fixture, TM, B2BUA e os quatro NG ficaram vazios sob a mesma geração de daemon. O rascunho de bloqueio SIP que inicia fechado passou no opensips -C. A próxima etapa é fechar a admissão com chamadas ativas, rejeitar um novo INVITE e verificar o encerramento das chamadas anteriores antes de integrar a troca sob systemd. [Manifesto](EXECUTION_STATE.json)

A RC.1 G.729 4×1 agora sela a configuração SIP e o mapa de mídia juntos no laboratório. O canário c32/30 s a 10 CAPS concluiu 384 chamadas e passou no replay do selo, da configuração efetivamente executada, de SIP/NG, de RTP e de CDR. P99 RTP direcional de 0,222 ms. Em PostgreSQL e HTTP isolados, a configuração selada foi recusada em publish e rollback com 409 rc1_media_draft, e a publicação de controle entrou na fila com 202. A próxima etapa é implementar a transição autorizada e a compensação conjunta de mídia e sinalização sob systemd em Debian descartável. [Manifesto](EXECUTION_STATE.json)

A referência G.729 1×4 voltou por relançamento no SBC descartável após a drenagem do 4×1 RC.1. O canário c32/30 s a 10 CAPS concluiu 384 chamadas, com p99 RTP direcional de 0,101 ms. SIP/NG, mídia e CDR passaram no replay. Somente NG 22250 atendeu chamadas e os listeners foram removidos ao final. O próximo gate é vincular a topologia de mídia à revisão administrativa e ensaiar ativação e rollback pela API em Debian descartável com systemd. [Manifesto](EXECUTION_STATE.json)

O canário da RC.1 G.729 4×1 com os pools fixos de c1500 passou no Debian descartável do Ryzen a c32/30 s e 10 CAPS. Concluiu 384 chamadas, com p99 RTP direcional de até 0,198 ms. Os quatro daemons drenaram as sessões e as portas RTP ficaram vazias. O replay independente passou SIP/NG, mídia e CDR. A publicação administrativa atual aplica somente a revisão OpenSIPS. O provisionamento e rollback dos quatro daemons ainda precisam de contrato próprio. O retorno funcional a 1×4 por relançamento aguarda a trava compartilhada do laboratório. [Manifesto](EXECUTION_STATE.json)

A candidata G.729 4×1 c1500 tem preflight de topologia e portas verificado. O laboratório confirmou 7.508 binds UDP simultâneos fora da faixa efêmera em namespace descartável. [Preflight RC.1](results/RC1-G729-PREFLIGHT.md#revalidação-c1500-e-faixa-de-portas-para-o-ensaio-de-instalação)

O replay diagnóstico de 15 recortes de transcoding ligou cada pacote à sessão SIP/NG e à direção. Em c600, as maiores lacunas de egresso agregado dos diálogos estáveis ficaram entre 4,267 e 6,444 ms, com cauda de pelo menos 40 ms concentrada por diálogo na ida em ambas as variantes. Na volta, o pico do Luminor atingiu 2.939 de 34.963 pares no primeiro recorte e caiu a zero nos dois restantes. O dado orienta o próximo diagnóstico para filas e temporização por diálogo, com vínculo à oferta e à espera do worker. Mantenha Standard como referência de transcoding e preserve a carga de 600 até localizar a causa. [Manifesto](EXECUTION_STATE.json)

O par de transcoding c600/120 s a 10 CAPS passou no comparador estrito no Ryzen, com 1.852 concluídas e zero resíduos por braço. Standard e Luminor usaram 54,382% e 53,494% de CPU SBC. O Luminor reduziu o custo por pacote NG em 1,63%, abaixo do filtro de 5%, com p99 RTP direcional maior, 56,876 ms contra 49,743 ms. Mantenha Standard como referência do transcoding. O próximo diagnóstico deve investigar a cauda RTP comum de ida e a cauda de volta do Luminor antes de aumentar a carga. [Manifesto](EXECUTION_STATE.json)

Luminor RC.2 1×4 c600/120 s a 10 CAPS passou nos gates exploratórios de áudio, SIP/NG, CDR e drenagem. Concluiu 1.852 chamadas, média de 601,017 ativas, com zero sessões residuais. CPU de 53,494% no SBC e 25,038% no gerador, RSS de 433,98 MiB. A auditoria conciliou 22.224.002 registros RTP em 3.562 direções estáveis, com p99 direcional de até 56,876 ms. A cauda subiu em relação a c400. A próxima rodada é o controle Standard c600/120 s na mesma revisão, após liberar o Ryzen. [Manifesto](EXECUTION_STATE.json)

Luminor RC.2 1×4 c400/90 s a 10 CAPS passou no SBC completo e no replay independente. Concluiu 1.352 chamadas, manteve média de 401,011 ativas e drenou a zero. O SBC usou 36,478% das quatro vCPUs e o gerador, 18,525% de quatro CPUs próprias. RSS de 382,16 MiB. A auditoria conciliou 10.816.002 registros RTP em 2.562 direções estáveis. O p99 RTP direcional de 39,861 ms no primeiro recorte merece atenção no próximo patamar. A rodada de 600 chamadas por 120 s a 10 CAPS aguarda janela livre. [Manifesto](EXECUTION_STATE.json)

O par Standard Reference e Luminor Optimized 1×4 c200/60 s passou no comparador estrito a 10 CAPS. Cada braço concluiu 852 chamadas, manteve média de 201,008 ativas e drenou a zero. O SBC mediu 20,962% de CPU e 341,25 MiB de RSS no Standard e 20,822% e 341,52 MiB no Luminor. O Luminor usou 0,67% menos CPU do SBC por pacote NG e 0,87% menos CPU do RTPengine por pacote NG. O ganho ficou abaixo do limiar de 5%. O próximo patamar é Luminor 1×4 c400/90 s a 10 CAPS, na branch de capacidade. [Manifesto](EXECUTION_STATE.json)

Standard Reference 1×4 c200/60 s a 10 CAPS passou no executor e no replay independente. Concluiu 852 chamadas, manteve média de 201,008 ativas e drenou a zero. O replay conciliou 3.408.002 registros RTP em 1.562 direções estáveis, verificados com SIP/NG, CDR e monitores. CPU do SBC de 20,962% das quatro vCPUs, gerador de 9,568%, RSS de 341,25 MiB e p99 RTP direcional de 20,811 ms. O braço Luminor RC.2 aguarda preflight para repetir a mesma revisão e o mesmo patamar. [Manifesto](EXECUTION_STATE.json)

O PCMU 2×2 c900/120 s concluiu 2.152 chamadas e drenou a zero. O primeiro recorte íntegro registrou p99 RTP de 6,296 ms antes de o monitor local perder a confirmação no fechamento. A rodada ficou inválida. CPU SBC de 31,861% e RSS de 388,07 MiB. O maior patamar PCMU com auditoria aprovada permanece c800/90 s. A próxima etapa Ryzen executa o par Standard e Luminor RC.2 c200/60 s na revisão comum com o auditor corrigido. [Manifesto](EXECUTION_STATE.json)

O PCMA 2×2 c1248/150 s concluiu 2.800 chamadas e drenou a zero. P99 RTP de 10,432 ms na ida e 6,377 ms na volta no primeiro recorte íntegro. CPU SBC de 45,522% e RSS de 408,63 MiB. O replay localizou 12,182 ms sem egresso na NG 22251, com quatro ingressos e 355 egressos na outra instância. O maior patamar PCMA independente permanece c1000/120 s. O PCMU refina em c900/120 s após a aprovação de c800/90 s. [Manifesto](EXECUTION_STATE.json)

A auditoria independente aprovou PCMU 2×2 c800/90 s a 10 CAPS. Foram 1.752 concluídas, média de 801,017 ativas, zero resíduos, 28.032.002 registros RTP conciliados, SIP/NG e CDR aprovados. O p99 RTP direcional foi de 2,720 ms e a CPU do SBC de 30,368% das quatro vCPUs. O próximo ensaio é PCMA c1248/150 s, entre os patamares c1000 aprovado e c1500 reprovado. [Manifesto](EXECUTION_STATE.json)

O PCMA 2×2 c1500/180 s concluiu 3.352 chamadas e drenou a zero. O primeiro recorte íntegro registrou p99 RTP direcional de 11,790/8,476 ms, acima dos 5 ms. CPU SBC de 50,647% das quatro vCPUs, gerador de 50,236%, RSS de 428,47 MiB e zero descartes na captura contínua. O maior patamar PCMA aprovado continua c1000/120 s. O PCMU c800 está na fila para refinar seu limite. [Manifesto](EXECUTION_STATE.json)

O replay confirmou G.711 PCMA 2×2 c1000/120 s a 10 CAPS. A rodada concluiu 2.252 chamadas e drenou a zero. Foram conciliados 45.040.002 registros RTP em 4.362 direções estáveis, além de SIP/NG, CDR e os monitores. P99 de 1,156 ms, CPU SBC de 37,788% das quatro vCPUs e RSS de 387,63 MiB. O PCMA avança a c1500/180 s. PCMU c1000 ultrapassou o gate RTP e será refinado em c800/90 s. [Manifesto](EXECUTION_STATE.json)

O PCMU 2×2 c1000/120 s concluiu 2.252 chamadas e drenou a zero. A bancada ficou livre, os três recortes foram íntegros e o p99 RTP de ida chegou a 6,311 ms no primeiro, acima dos 5 ms. CPU SBC de 34,076% das quatro vCPUs, gerador de 34,628% e RSS de 396,07 MiB. O replay localizou 15,181 ms sem egresso na NG 22251, com quatro ingressos e 222 egressos na outra instância. Preserve o veredicto inválido do executor e a reprovação de latência dos recortes. Refine PCMU abaixo de 1.000. Se o replay do PCMA c1000 passar, a próxima carga PCMA será c1500/180 s. [Manifesto](EXECUTION_STATE.json)

O G.711 PCMA 2×2 c1000/120 s a 10 CAPS passou no executor. Foram 2.252 chamadas concluídas, média de 1.001,017 ativas e zero resíduos. P99 RTP direcional de 1,156 ms e CPU do SBC de 37,788% das quatro vCPUs. O PCMU c1000 entra em rodada própria antes dos replays pesados do PCMA. [Manifesto](EXECUTION_STATE.json)

A auditoria independente confirmou G.729 4×1 c1500/300 s a 10 CAPS. Foram 4.552 chamadas concluídas, média de 1.501,013 ativas e zero resíduos. O replay conciliou 136.560.002 registros RTP em 8.962 direções estáveis, o gate pré-BYE, SIP/NG monotônico e CDR. CPU SBC de 49,708% das quatro vCPUs, gerador de 51,538% em quatro CPUs próprias, RSS de 500,27 MiB e p99 RTP direcional de 2,437 ms. c1500 é o maior patamar sustentado comprovado da candidata. A próxima carga é G.711 PCMA 2×2 c1000/120 s a 10 CAPS. [Manifesto](EXECUTION_STATE.json)

O executor aprovou c1500/300 s no G.729 4×1 a 10 CAPS. Concluiu 4.552 chamadas e drenou a zero, com média de 1.501,013 ativas, p99 RTP direcional de 2,437 ms e captura de 136.560.002 registros sem descarte. CPU do SBC de 49,708% e do gerador de 51,538% em seus respectivos grupos de quatro CPUs. RSS de 500,27 MiB. Os replays independentes estão em execução. Depois de encerrar o G.729, o próximo ensaio será G.711 PCMA 2×2 c1000/120 s a 10 CAPS, seguido de PCMU em rodada própria. [Manifesto](EXECUTION_STATE.json)

A auditoria c1640/300 s confirmou a reprovação no gate pré-BYE. Uma das 2.712 direções elegíveis, na NG 22253, entregou 8.200 pacotes em cada perna sem discrepância, mas o último RTP antecedeu o BYE em 18,761 ms e o DELETE em 19,342 ms, frente ao mínimo de 20 ms. O replay monotônico confirmou o mesmo resultado. SIP/NG, CDR, payload amostral e pares RTP passaram, com p99 direcional de 3,108 ms. A próxima rodada confirma c1500/300 s, em vez de escalar para c1720. [Manifesto](EXECUTION_STATE.json)

O executor aprovou G.729 4×1 c1640/300 s a 10 CAPS. Foram 4.692 concluídas, média de 1.641,010 ativas e zero resíduos. CPU de 53,655% das quatro vCPUs do SBC e 55,217% das quatro CPUs do gerador. RSS de 513,55 MiB e p99 RTP direcional de 3,108 ms. A captura contínua registrou 153.897.602 pacotes e zero descartes. Dois replays offline em CPUs separadas verificam os gates existentes. Se ambos passarem, refine em c1720 entre o c1640 e a violação observada em c1800. [Manifesto](EXECUTION_STATE.json)

A repetição c1800/300 s G.729 4×1 manteve média de 1.801,012 sessões, concluiu 4.852 chamadas e drenou a zero, com a bancada livre. CPU SBC de 59,34% das quatro vCPUs, gerador de 58,024%, RSS de 525,20 MiB e CDR aprovado. O primeiro recorte completo falhou o gate direcional de 5 ms, com 8,024/5,232 ms. As outras duas janelas ficaram abaixo do limite. A captura contínua reportou 174.672.002 registros e zero descartes. O próximo teste é c1640/300 s a 10 CAPS, quatro shards com 410 chamadas cada. [Manifesto](EXECUTION_STATE.json)

O observador externo agora registra a distribuição WSL junto ao PID quando detecta concorrência. Três verificações offline cobriram PIDs repetidos entre distribuições, exclusão da distribuição de laboratório e retorno desconhecido. O critério de bancada exclusiva permanece igual. [Monitor](https://github.com/rafaelvalquer/Luminor_SBC/commit/ec5e037c)

O c1800/300 s G.729 4×1 foi interrompido por atividade em outra distribuição WSL 57,638 s após o início da sustentação. O único recorte completo anterior ao corte teve p99 RTP de 3,333 ms na ida e 4,017 ms na volta, sem descarte de captura. A rodada permanece inválida. O maior patamar desta candidata validado integralmente é c1500/180 s. A repetição c1800 depende de uma janela exclusiva de aproximadamente 15 minutos no Ryzen. [Manifesto](EXECUTION_STATE.json)

A segunda rodada G.729 4×1 c2000/300 s teve a sustentação interrompida por atividade concorrente no WSL. Concluiu 937 de 2.939 chamadas criadas. O único recorte completo antecedeu a interferência e não atingiu o teto ampliado de dois milhões. Seus p99 RTP de 5,680 ms na ida e 5,424 ms na volta ficaram acima de 5 ms. A rodada é inválida para capacidade e o recorte é evidência diagnóstica. A próxima carga refina em c1800/300 s a 10 CAPS, com quatro shards e a bancada exclusiva. [Manifesto](EXECUTION_STATE.json)

A primeira rodada G.729 4×1 c2000/300 s concluiu 5.052 chamadas, média de 2.001,037 ativas, e drenou a zero. CPU de 66,739% no SBC e 64,059% no gerador, com quatro CPUs reservadas para cada um. A captura contínua registrou 202.080.002 quadros e zero descartes. Os recortes completos 1 e 3 tiveram p99 direcional de até 4,665 ms. O recorte 2 atingiu um milhão de registros após 2,498 s de coleta. A observação externa registrou um processo concorrente no WSL 77,334 s após o fim registrado pelo executor, durante a finalização do lançador. Preserve INVALID_MEASUREMENT. A repetição mantém 10 CAPS, a janela útil dos recortes e o limite de 5 ms, com teto de dois milhões para a captura. [Manifesto](EXECUTION_STATE.json)

O replay independente aprovou G.729 4×1 c1500/180 s a 10 CAPS, com média de 1.501,017 sessões, 3.352 chamadas concluídas e zero resíduos. O replay conciliou 100.560.002 registros RTP em 6.564 direções estáveis, SIP/NG monotônico, payload amostral, CDR e cobertura dos monitores. P99 RTP direcional de 3,497 ms e CPU de 12,901 µs por pacote NG. Próxima carga c2000/300 s a 10 CAPS, com o mesmo orçamento e quatro shards. Para PCMA e PCMU, a folga de CPU e a mídia dos c500 permitem adotar c1000/120 s como próximo alvo, em rodadas separadas, após o G.729. [Manifesto](EXECUTION_STATE.json)

O G.729 4×1 c1500/180 s a 10 CAPS terminou com PASS no executor. Concluiu 3.352 chamadas, manteve média de 1.501,017 ativas e drenou a zero. CPU de 48,377% no SBC e 48,113% no gerador, cada um com quatro CPUs. RSS de 501,60 MiB, p99 RTP direcional de 3,497 ms e zero descartes na captura contínua. O replay independente decide a aprovação. Se confirmar, pule diretamente para c2000/300 s, com quatro shards e teto de coleta ampliado para evitar o truncamento observado anteriormente a c2000. [Manifesto](EXECUTION_STATE.json)

A rodada G.729 4×1 c880/90 s já havia iniciado quando o alvo mudou. Após sua drenagem, execute diretamente c1500/180 s a 10 CAPS com quatro shards de 375 chamadas, quatro vCPUs SBC e spool em nice 5. A janela de 180 s comporta o diálogo de 150 s mais a margem de coleta. Preserve o resultado c880 e faça sua auditoria fora da carga de c1500. Mantenha o p99 RTP direcional de 5 ms e as provas SIP, mídia, CDR e monitores.

O G.729 4×1 com spool em nice 5 passou c800/90 s a 10 CAPS. Foram 1.752 concluídas, média de 801,022 ativas, zero resíduos, p99 RTP direcional de 4,039 ms, CPU de 12,816 µs/pacote NG e RSS de 447,50 MiB. A fila c880 exige bancada livre. Confirmado o limite e repetida a janela de cinco minutos, a sequência Ryzen passa para PCMA e PCMU 2×2 em c600/90 s e depois para Standard/Luminor. Na Hostinger, use referências e orçamento próprios. [Manifesto](EXECUTION_STATE.json)

O G.729 4×1 com prioridade experimental do CDR passou c752/90 s a 10 CAPS. Foram 1.704 chamadas concluídas, média de 753,022 ativas, zero resíduos e CDR conciliado. P99 RTP direcional de 1,973 ms, CPU de 13,046 µs/pacote NG e RSS de 445,57 MiB. Próxima carga c800. [Manifesto](EXECUTION_STATE.json)

O G.729 4×1 com prioridade experimental do CDR passou c704/90 s a 10 CAPS. Foram 1.656 chamadas concluídas, média de 705,022 ativas, zero resíduos e CDR conciliado. O maior p99 RTP foi 1,899 ms, CPU 14,148 µs/pacote NG e RSS 440,60 MiB. O preflight c752 aguarda bancada exclusiva com o mesmo perfil. [Manifesto](EXECUTION_STATE.json)

O G.729 4×1 com prioridade experimental do CDR passou c672/90 s a 10 CAPS. Concluiu 1.624 chamadas e drenou a zero, com média de 673,022 ativas, p99 RTP direcional de 3,175 ms, CPU de 14,262 µs por pacote NG, RSS de 438,26 MiB e CDR conciliado. O próximo ponto é c704, 88 chamadas por shard, para manter os oito shards sem arredondamento do alvo. c624 segue como maior comparação pareada de cinco minutos. [Manifesto](EXECUTION_STATE.json)

O G.729 4×1 do Perfil F com `nice=5` só no spool passou c640/90 s a 10 CAPS. Concluiu 1.592 chamadas com média de 641,022 ativas e zero resíduos. Os replays passaram mídia, SIP/NG, CDR e cobertura dos monitores, com 20.377.602 registros RTP e p99 direcional de até 4,576 ms. CPU de 13,697 µs por pacote NG e RSS de 433,93 MiB. O teste c672 usa a mesma configuração. A referência sustentada continua c624/300 s. [Manifesto](EXECUTION_STATE.json)

O Bridge 2×2 c2000/300 s concluiu 5.052 chamadas a 10 CAPS e drenou a zero, com CPU de 66,706% das quatro vCPUs e RSS de 470,48 MiB. O resultado ficou inválido e os dois recortes completos passaram de 5 ms, com p99 de até 34,826 ms. A reanálise do Standard e do Luminor c200/60 s passou áudio, RTP, SIP/NG e CDR. A CPU observada do Optimized foi 5,38% menor. O Standard mantém o veredicto bruto inválido. Próximo ensaio é G.729 4×1 c640/90 s com `nice=5` no spool, após preflight exclusivo. [Campanha](results/CAMPANHA-LEGADO.md)

O Bridge 2×2 iniciou c2000/300 s a 10 CAPS no Ryzen com quatro CPUs SBC e quatro shards SIPp, revisão `a5278071`. O emulador Windows já havia saído e o preflight observou a bancada livre. A segunda rodada Standard da revisão `4f2e30ce` completou 852 chamadas, com 404 pernas transcodificadas e drenagem a zero. O executor a classificou como inválida porque dois recortes incluíram um diálogo em drenagem com um único par RTP. O corretivo `f341bf15` exige as duas direções nos diálogos ativos no recorte inteiro e preserva o pareamento e a continuidade de todos os pacotes, inclusive durante a drenagem. Cinco regressões de mídia passaram. Falta validar os recortes ou repetir o Standard com o corretivo, depois do Bridge. [Campanha](results/CAMPANHA-LEGADO.md)

O Luminor RC.2 Optimized no Perfil F 1×4 passou c200/60 s a 10 CAPS. As 852 chamadas foram concluídas e o inventário drenou a zero. O replay conferiu 3.408.002 registros RTP, três recortes tonais, ordem SIP/NG, CDR e os monitores. O Standard será repetido na mesma revisão de execução `4f2e30ce`. [Campanha](results/CAMPANHA-LEGADO.md)

PCMU e PCMA 2×2 passaram em c500/60 s a 10 CAPS, com 1.152 chamadas concluídas por variante e zero sessões residuais. P99 RTP direcional de até 1,975 ms em PCMU e 1,153 ms em PCMA. Os replays verificaram SIP/NG, RTP e CDR. A fixture não gerou SR/RR nos recortes observados. Próximo ponto é Standard c200/60 s seguido de Luminor. [Campanha](results/CAMPANHA-LEGADO.md)

O G.729 4×1 c500/60 s obrigatório terminou com PASS no SBC completo, 1.152 chamadas concluídas e zero resíduos. A captura contínua auditou 11.520.002 registros RTP. Próximo cenário é PCMU 2×2 c500/60 s. [Campanha](results/CAMPANHA-LEGADO.md)

A sonda calibrada confirmou que o CDR spool ocupou a vCPU da NG 22253 ao longo de uma espera pronta de 1,554 ms. O maior pacote da amostra levou 1,617 ms, com 4,559 µs entre recepção e envio. O recorte encerrou 81 s antes de MF1 restore ocupar o WSL. A rodada foi interrompida com 947 chamadas concluídas e permanece inválida para capacidade. A candidata experimental usa `nice=5` só no spool, preserva a afinidade e exige as verificações de CDR. [Artefatos](EXECUTION_STATE.json)

A contraprova c640 instrumentada registrou p99 RTP direcional de 3,988 ms no executor e 1.592 chamadas sem resíduos. A conciliação inicial rejeitou 42 pares únicos que atravessavam a borda interna. O replay corrigido conciliou 13.338 pacotes. O tracefs registrou esperas de até 6,933 ms. Os números de TID do tracefs e do cgroup externo pertencem a namespaces diferentes. A calibração por perf passou 79 regressões offline. A regressão QEMU `run-v010-mf1-installed.sh` voltou a ocupar o Ryzen antes da contraprova calibrada. [Evidências](EXECUTION_STATE.json)

O G.729 4×1 instrumentado a c640/90 s reproduziu a cauda. O p99 de ida chegou a 6,336 ms no primeiro recorte. Na NG 22253 o pior pacote levou 5,765 ms e o intervalo do retorno de recepção até o envio foi de 8,686 µs. A espera pronta de 5,653 ms coincidiu com a execução de uma tarefa ainda sem identidade na vCPU 22. O mesmo TID ocupou as vCPUs 16 e 18 durante as maiores esperas dos pollers NG 22250 e NG 22251. A coleta passou UDP/tracefs e permaneceu inelegível para capacidade. A próxima prova mapeia a identidade da tarefa durante a sobreposição. [Evidência](EXECUTION_STATE.json)

O canário G.729 4×1 c32/30 s aprovou o SBC completo e os replays UDP, tracefs, SIP/NG, mídia e CDR. Concluiu 384 chamadas e drenou a zero, com p99 RTP direcional de até 0,156 ms. A NG 22253 registrou 2.720 eventos em buffer e 676 caminhos completos de pacotes de identidade única. A coleta c640/90 s é o próximo diagnóstico. [Hashes](EXECUTION_STATE.json)

O controle 1×4 G.729 c624/300 s a 10 CAPS concluiu as 3.676 chamadas e zerou as sessões NG. Os dois braços passaram no replay de 45.876.482 registros RTP cada, SIP/NG, CDR e cobertura obrigatória. O 4×1 economizou 22,95% de CPU SBC/pacote, com RSS de 434,24 contra 335,96 MiB e p99 RTP direcional de 3,970 contra 0,538 ms. O controle foi encerrado e o próximo ensaio é o canário da sonda 4×1. [Evidências](EXECUTION_STATE.json)

O par G.729 nativo passou a c624/90 s e 10 CAPS em 4×1 → 1×4. Ambos concluíram 1.576 chamadas e drenaram a zero. O 4×1 reduziu CPU SBC/pacote em 14,24% e elevou RSS em 30,35%. O próximo refinamento é c640. [Evidência](EXECUTION_STATE.json)

O par G.729 nativo c600/90 s a 10 CAPS passou em 1×4 e 4×1. O 4×1 usou 32,33% menos CPU SBC por pacote e 29,98% mais RSS. O maior p99 RTP por direção foi de 4,107 ms e as chamadas drenaram a zero. A próxima comparação sobe para c648 sem mudar o orçamento. [Evidências](EXECUTION_STATE.json)

O controle nativo 1×4 G.729 c600/90 s completou 1.552 chamadas a 10 CAPS, passou as sete verificações e o replay monotônico de SIP, mídia e CDR, com zero sessões residuais. O comparador confirmou a elegibilidade individual e as séries de observação. O 4×1 continua pendente e deve usar a mesma revisão. [Evidências](EXECUTION_STATE.json)

Após o encerramento do emulador, a primeira repetição nativa do G.729 c600 1×4 entrou no executor. O observador local detectou outra VM de regressão e interrompeu a rodada antes da sustentação. O replay parcial confirma tráfego SIP, sem janela comparável. [Manifesto](EXECUTION_STATE.json)

A Hostinger reportou 894 MiB livres em `/var/tmp`, abaixo dos 2.319 MiB exigidos pelo Perfil F. As três amostras ociosas tiveram 0% de steal. A comparação remota segue pendente de espaço e de qualificação sob carga. [Preflight](EXECUTION_STATE.json)

O gerador selado foi recuperado com o SHA-256 histórico e ABI validada no Debian. A sonda ampliada UDP/tracefs passou nos testes locais e está disponível no Perfil F nativo. O canário integrado e o par G.729 aguardam uma janela livre do emulador Windows e dos demais processos de laboratório. [Evidências](EXECUTION_STATE.json)

O observador nativo agora verifica o Windows e as demais distribuições WSL. Ele recusou o preflight ao detectar QEMU no Windows e a espera local de cinco minutos encontrou outras VMs. A consulta ao Docker expirou mesmo com espaço livre em C:. A correção do monitor passou nas regressões e o próximo controle G.729 continua aguardando uma janela exclusiva. [Evidências](EXECUTION_STATE.json)

O controle G.729 c600/90 s nativo foi interrompido pelo observador ao detectar QEMU durante a rodada. A captura e o sidecar parciais estão preservados, sem resultado terminal para comparação. A próxima tentativa requer uma janela exclusiva para o par. [Artefatos](EXECUTION_STATE.json)

O Perfil F nativo no Ryzen passou o canário Bridge 4×1. Foram concluídas 384 chamadas a 10 CAPS, com login, telemetria e logout no Console, 34 sessões observadas, CDR aprovado e zero sessões residuais. Os sete gates e o replay suplementar monotônico de SIP/NG, mídia e CDR passaram. [Hashes](EXECUTION_STATE.json)

O Bridge c32 nativo estabeleceu 85 chamadas antes da falha de namespace no navegador. A raiz descartável foi tornada um ponto de montagem privado e o smoke do Chromium no namespace PID aninhado passou. Nenhum resultado de capacidade foi extraído da rodada inválida. [Correção](https://github.com/rafaelvalquer/Luminor_SBC/commit/d1132ea21f1f1e73e45132003285d5d46b370e4f) [Manifesto](EXECUTION_STATE.json)

O Perfil F nativo tem cgroups privados para PostgreSQL e SBC, identidade de máquina distinta e auditoria de concorrência local e entre distribuições. O preflight verificou os contadores do cgroup WSL2 e os 16 testes do comparador passaram. A fila do canário observou concorrência QEMU antes de iniciar a carga. [Código](https://github.com/rafaelvalquer/Luminor_SBC/commit/0f9a8cacee6b27ba318560b13a764e7cc67114ba)

O smoke sem rede do navegador do Perfil F nativo passou com Chromium/Playwright e UID 65533. A verificação de concorrência encontrou uma nova VM QEMU após o término da anterior. A carga permanece aguardando janela exclusiva. [Monitor e encaminhamento](https://github.com/rafaelvalquer/Luminor_SBC/commit/c5a326aa3d0a9f8e44ed0dcfb288036efd44108d)

O Perfil F WSL2 nativo foi provisionado em Debian 13 descartável. O PostgreSQL e as engines iniciaram no primeiro canário, que chegou a zero chamadas devido a uma dependência ausente do SIPp. A correção foi validada pelo carregador, e a repetição ficou bloqueada pela presença de QEMU. [Lançador](https://github.com/rafaelvalquer/Luminor_SBC/commit/078a925f7c23024158ed78252236bc8e399847aa) [Artefatos](EXECUTION_STATE.json)

O Bridge 2×2 verificou relatórios RTCP nos dois sentidos através do NAT IPv4 em cada set. As capturas confirmaram a tradução de porta, uso do relay correspondente e zero descartes. A mídia PCMA e a drenagem continuaram aprovadas nos mesmos diálogos. [Código](https://github.com/rafaelvalquer/Luminor_SBC/commit/44df176875edf8911fe3b4d1ebfd38d1190d4b88) [Manifesto](EXECUTION_STATE.json)

O controle NAT IPv4 do Bridge 2×2 aprovou cada set do OpenSIPS B2BUA/RTPengine com PCMA nos dois sentidos e recusa de origem na porta SIP alternativa. O daemon vizinho permaneceu sem sessão e ambos os inventários drenaram a zero. Os seis testes existentes do cliente de mídia também passaram. [Implementação](https://github.com/rafaelvalquer/Luminor_SBC/commit/7e46ac11924be3b4f38b01299a69b5a7ae9efe8f) [Evidências](EXECUTION_STATE.json)

O controle Standard completou a ordem inversa na Hostinger, com 7.800 chamadas, zero sessões residuais e replay amostral RTP aprovado. O p99 interno reprovou em 10,630 ms no Bridge e 8,329 ms no transcoding, com steal médio em torno de 16%. O Optimized também reprovou, sob cerca de 23,68% de steal. A ordem inversa não qualifica eficiência nem capacidade superior. [Comparação](results/HOSTINGER-RC2-BYE.md#controle-standard-na-ordem-inversa)

Com autorização específica, quatro capturas encerradas da Hostinger foram copiadas e verificadas no arquivo privado em E:. A retirada abriu 2.638.836 KiB no ext4 e permitiu repetir o Perfil F Optimized a 13+13 CAPS por 300 s. A rodada concluiu 7.800 chamadas, drenou as sessões e reprovou o p99 SIP/NG interno de 5 ms. O steal médio nas CPUs do SBC foi de aproximadamente 23,68%. A comparação continua inconclusiva e o controle Standard da ordem inversa teve preflight recusado no disco com 1.945.000 KiB livres. [Resultados](results/HOSTINGER-RC2-BYE.md#repetição-optimized-com-steal-elevado)

O replay c1000/120 s confirmou 20,392 ms sem egresso na NG 22252 em 4×1, apesar de 436 ingressos e atividade nas três vizinhas. As outras três instâncias também tiveram lacunas acima de 11 ms. A próxima prova combina eventos UDP e tracefs, quando o Docker voltar a responder. [Replay c1000](results/CONSOLIDACAO-FINAL.md#refinamento-c1000-com-captura-ampliada)

O preflight observou QEMU na distribuição WSL de recuperação. O monitor ampliado confirmou o processo fora da distribuição nominal e preservou as VMs. A campanha de carga aguarda uma bancada livre e controle Docker operacional. [Implementação e escopo](https://github.com/rafaelvalquer/Luminor_SBC/commit/abb730c580cd419faf8de8913aee70589c9617f1)

O canário isolado da sonda de 131.072 slots passou com 8.800 eventos publicados no RTPengine selado, áudio PCMA sintético íntegro e drenagem NG. A qualificação do c32 no SBC completo segue pendente. [Evidências](results/SBC-COMPLETO.md#buffer-ampliado-no-rtpengine-selado)

O dimensionamento da sonda UDP foi qualificado offline em 39 testes. O máximo é de 131.072 registros, contra 8.192 por padrão. A capacidade deriva do tamanho selado do memfd e a exportação exige a saída do daemon instrumentado. O replay da captura real c32 confirmou que a revisão lê o formato anterior e reproduz a correlação com o escalonador. A qualificação ao vivo continua pendente. O Docker do Ryzen expirou consultas de inventário pelo Windows e pelo WSL integrado, com 109 MiB livres no volume do sistema. [Implementação](https://github.com/rafaelvalquer/Luminor_SBC/commit/f1874d9fb65a813f8ad8c4f5d8abf6c52db47e23) [Evidências](results/SBC-COMPLETO.md#fila-udp-da-ng-22252-no-bridge-completo-c32)

O G.729 c496 tem dois perfis com economia pareada comprovada sobre 1×4. Em c600/90 s, os dois braços completaram 1.552 chamadas com mídia capturada sem descartes. Os replays provaram SIP/NG, RTP e CDR nos dois braços. O 1×4 passou a qualificação individual. A interrupção do Docker por falta de espaço em C: deixou o 4×1 inelegível ao pareamento. [Resultados](results/CONSOLIDACAO-FINAL.md)

A [matriz de consolidação](results/CONSOLIDACAO-FINAL.md) inventaria 14 branches e separa o legado, as séries candidatas e o diagnóstico. O primeiro par direto Bridge c2000/300 s a 10 CAPS passou a sinalização e drenagem no 1×4 e ficou inválido para capacidade por captura contínua e qualidade RTP. O 4×1 concluiu todas as chamadas e ficou inválido por captura e qualidade RTP, com 0,56% menos CPU por pacote e 23,67% mais RSS no diagnóstico. As duas tentativas c2000/60 s foram recusadas antes das chamadas. O refinamento c1000 passou captura contínua nos dois braços, reprovou o p99 RTP do 4×1 e recuperou o controle apenas no replay suplementar.

A sonda UDP passou no Bridge completo c32 da NG 22252. O maior atraso até recvmsg teve sobreposição conservadora de ao menos 1,082 ms com a espera pronta do poller. O c752 exige mais capacidade na coleta e nova contraprova. [Evidências](results/SBC-COMPLETO.md#fila-udp-da-ng-22252-no-bridge-completo-c32)

O canário de ciclo de vida do runtime selado aprovou reoferta, dez reciclagens por braço e 336 eventos por braço. Strace confirmou bind/close, e o braço tracefs vinculou o TID de mídia ao guest. A integração experimental ainda precisa capturar uma janela restrita no Bridge completo c32. [Evidências](results/SBC-COMPLETO.md#reoferta-e-reciclagem-no-rtpengine-selado)

O registro de portas por geração do descritor preservou a associação por pacote na fixture de reúso e no canário PCMA em duas ordens. O caso de fechamento direto ficou fora dos hooks e foi rejeitado. A qualificação de ciclo de vida do runtime real segue como gate de carga. [Evidências](results/SBC-COMPLETO.md#portas-rtp-por-geração-do-descritor)

O canário de coleta RTP em memória passou em duas ordens, com 3.744 eventos conciliados por braço e zero perdas. O controle negativo confirmou saturação do buffer e rejeição pelo auditor. O custo da sonda ainda excede o controle sem instrumentação. [Evidências](results/SBC-COMPLETO.md#buffer-rtp-em-memória-no-canário-udp)

O canário PCMA no Ryzen WSL distinguiu espera antes do retorno de recepção e envio no RTPengine, com 36 pacotes conciliados por direção em ambas as ordens. O UBSan passou. A qualificação do custo e do vínculo com as vCPUs sob carga permanece pendente. [Evidências](results/SBC-COMPLETO.md#canário-da-fila-udp-por-pacote)

## SBC completo

O tracefs confirmou a cobertura integral do segundo recorte RTP, inclusive as guardas, no canário c32 e em c752/90 s. O par completou 1.704 chamadas por braço e passou no executor. No segundo recorte a espera máxima do poller foi 0,709 ms. O replay por payload encontrou ingressos acumulados no primeiro recorte dos dois braços e no terceiro do braço tracefs. Essas pausas ficaram fora da fatia observada. [Evidências](results/SBC-COMPLETO.md#tracefs-no-segundo-recorte-rtp)

A sonda exclusiva do OpenSIPS vinculou 3.408 operações NG e seus envios SIP correspondentes aos datagramas da captura em c752/90 s. O auditor comprovou a ordem por TID e não observou inversões nesse ensaio. O segundo recorte RTP ficou fora do gate, com p99 de até 7,512 ms. A configuração instrumentada permanece fora do comparador de capacidade. [Evidências](results/SBC-COMPLETO.md#ordem-sipng-no-processo-sob-carga)

O par c752/90 s com ocupação de vCPU mostrou tarefas fora do conjunto rastreado ao longo das oito maiores esperas dos pollers, com apenas 1–7 µs de softirq pareada. A inferência é limitada ao escalonamento no guest. Os dois braços completaram 1.704 chamadas e replays SIP/NG excluíram a comparação oficial. O canário de uprobe direto obteve 100 eventos em processo-filho. [Evidências](results/SBC-COMPLETO.md#ocupação-das-vcpus-durante-a-espera-dos-pollers)

O par de rotação Bridge 4×1 c752/90 s passou no executor e no auditor de afinidade. Ambos os braços concluíram 1.704 chamadas. A NG 22251 apresentou cerca de 5,4 ms entre wakeup e despacho nas pausas das vCPUs 18 e 20. O resultado é inconclusivo para atribuir a causa à instância ou à CPU. O replay completo passou no controle. O braço rotacionado apresentou um INVITE capturado 63,642 µs antes do ACK de OFFER. Separadamente, o canário strace vinculou 12 INVITEs aos ACKs NG consumidos nos processos OpenSIPS. [Contraprovas](results/SBC-COMPLETO.md#contraprova-com-rotação-dos-pollers)

O c752/90 s com tracefs registrou quatro pausas de egresso com acúmulo por instância e esperas dos pollers entre wakeup e despacho de até 6,862 ms. O replay SIP/NG encontrou um INVITE de saída capturado 93,385 µs antes do ACK NG de OFFER no shard 0. A evidência RTP é diagnóstica e a rodada fica fora da comparação oficial. [Rastreio e reprodução](results/SBC-COMPLETO.md#quatro-pausas-correlacionadas-com-o-escalonamento-em-c752)

O Ryzen voltou a executar a suíte completa após a inicialização do Docker Desktop. O controle Bridge 4×1 c32/30 s a 10 CAPS e o replay passaram com 384 chamadas. O primeiro recorte com tracefs passou na análise restrita às âncoras da captura, embora o auditor da fatia inteira tenha identificado um desvio posterior. A sonda NG combinada primeiro encontrou 43 descartes e, após ajuste do coletor, zero descartes com 12 empates entre pings/pongs de instâncias distintas, recusados pelo auditor da rodada. [Canários](results/SBC-COMPLETO.md#qualificação-do-rastreio-no-docker-do-ryzen)

Em 28/12/2026, a auditoria de preflight ficou bloqueada nas três bancadas. No Ryzen, a API Docker expirou pelo pipe Windows e pelo socket Unix no WSL. Na Hostinger, o ext4 de /var/tmp tinha 954.188 KiB disponíveis frente aos 2.319 MiB exigidos pela suíte do par RC.2 F a 13+13 CAPS. /dev/shm tinha 8.190.616 KiB livres. A suíte instalada compartilha a base de dados e de evidências e recusa tmpfs como base PostgreSQL. Os diretórios PostgreSQL encerrados ocupavam 285.380 e 301.732 KiB, medidas após drenagem. Lightsail está acessível para regressão funcional com duas vCPUs e 939 MiB de RAM. A consulta de créditos segue sem permissão. [Critérios de conclusão](COMPLETION_CRITERIA.md)

O [Canário SIP/RTP com tracefs](results/SBC-COMPLETO.md#canário-siprtp-com-tracefs-no-wsl) passou com OpenSIPS, quatro RTPengines, quatro diálogos PCMA, CANCEL, re-INVITE e drenagem. O trace registrou 1.452 eventos em 56 TIDs. O suporte administrativo continua dependente do Docker. A API expirou tanto pelo pipe Windows quanto pelo socket Unix do WSL.

O [Executor f4e3145c](https://github.com/rafaelvalquer/Luminor_SBC/blob/f4e3145c/research/performance-lab-v3/candidate/run-full-sbc-docker.ps1) suporta `-SchedDiagnostic` em Bridge P4 multi-instância. Passaram 42 regressões Linux, quatro recusas de preflight e o teste do wrapper em namespace WSL com gerador simulado. A montagem recusada interrompeu a rodada antes do gerador. A API Docker continua indisponível para o canário real.

O [Canário tracefs](results/SBC-COMPLETO.md#escalonamento-e-ng-no-mesmo-relógio) pareou 204 trocas NG a 660 eventos de 48 TIDs em quatro RTPengines no WSL, com zero perdas no tracefs. A integração do rastreio com o executor P4 multi-instância e a medição de sobrecarga continuam pendentes.

O [Auditor d708a3a7](https://github.com/rafaelvalquer/Luminor_SBC/blob/d708a3a7/research/performance-lab-v3/candidate/audit_ng_probe.py) vinculou 204 pings e respostas ao PCAP e ao sidecar BPF no WSL isolado com quatro RTPengines locais. O RTT monotônico no fio teve p99 de 121 a 138 µs por instância, sem tráfego SIP/RTP. Docker completo e sobrecarga continuam pendentes.

A [Sonda NG bcff2225](https://github.com/rafaelvalquer/Luminor_SBC/blob/bcff2225/research/performance-lab-v3/candidate/ng_probe.py) passou em namespace WSL descartável com quatro RTPengines, 51 lotes e 204 respostas pareadas ao PCAP, sem descartes de captura. A captura curta dependeu do modo imediato. A integração com SBC completo e a medição de sobrecarga seguem pendentes no Docker do Ryzen.

O replay de controle confirmou egressos RTP das instâncias vizinhas durante as pausas. Um ANSWER da própria NG 22250 respondeu após o início de uma pausa distinta. A pausa de 20,906 ms da NG 22253 ficou sem transação NG natural na mesma instância. [Correlação RTP/NG](results/SBC-COMPLETO.md#controle-ng-durante-as-pausas-rtp)

A análise de seis recortes Bridge c752 encontrou uma pausa de egresso de 20,906 ms e 381 ingressos pareados na mesma instância durante a janela aprovada de cinco minutos. O controle Docker segue sem resposta. O diagnóstico de escalonamento em bancada está pendente. [Diagnóstico](results/SBC-COMPLETO.md#pausas-de-egresso-por-instância)

O executor do Ryzen agora limita consultas Docker e registra `docker-control-interrupted.json` ao perder o controle. A revisão independente e as simulações offline passaram. O canário depende da recuperação do serviço, cuja consulta de versão excedeu sete segundos no Ryzen. [Executor 9417b40f](https://github.com/rafaelvalquer/Luminor_SBC/blob/9417b40f/research/performance-lab-v3/candidate/run-full-sbc-docker.ps1)

Ryzen Docker. Bridge 4×1 c752/300 s com SIPp 3.7.9 passou no executor e nos replays, com 3.804 chamadas e 57.212.162 registros RTP. O p99 RTP de até 4,263 ms e o jitter de até 13,494 ms descrevem a oferta com o gerador atualizado. O c832/90 s com SIPp 3.7.3 mantém a maior aprovação curta. A janela c752/1.800 s concluiu 18.804 chamadas e ficou inválida pela lacuna de 431,616 s no monitor do host e pela ordem NG no PCAP principal. O replay aprovou a continuidade RTP e a origem CDR. O primeiro recorte RTP reprovou p99 de ida com 5,458 ms. A cauda se concentrou nos pares de shards 0/4 e 3/7, em rajadas de 20 ms. [Diagnóstico](results/SBC-COMPLETO.md#concentração-da-cauda-rtp-por-shard) [Evidências](results/SBC-COMPLETO.md#bridge-c752-por-30-minutos)

O replay tonal G.729 do canário Reference 2×2 reproduziu nove janelas reprovadas no FFmpeg e no bcg729. O transcoding multi-instância segue bloqueado para carga. [Evidências](results/SBC-COMPLETO.md#contraprova-do-decoder-g729)

Hostinger. O controle Standard RC.2 passou a 13+13 CAPS por 300 s com 7.800 chamadas e pico de 98 sessões. O p99 interno foi de 4,640 ms em Bridge e 4,635 ms em transcoding. O Luminor concluiu a mesma oferta e reprovou com p99 de 8,561 e 10,207 ms nas respectivas classes. O disco ficou abaixo do orçamento de preflight para a ordem inversa. [Evidências](results/HOSTINGER-RC2-BYE.md#luminor-corrigido-na-mesma-oferta-de-26-caps)

Ryzen Docker. O controle G.729 1×8 em c496/60 s passou nos sete gates e no replay, com o gerador a 61,16% de duas vCPUs. O 2×4 completou a mesma carga e ficou fora do pareamento por inversões de timestamp e correlação SIP/NG. Na repetição Bridge c688/1.800 s, o snapshot CDR corrigido passou com 93.700 eventos conciliados e spool drenado. O primeiro recorte de mídia e a correlação SIP/NG permaneceram inválidos para capacidade. [Evidências](results/SBC-COMPLETO.md)

Ryzen Docker. O primeiro par G.729 pass-through c496/60 s a 10 CAPS passou nos sete gates e no replay nos dois braços. O 2×2 reduziu 21,51% de CPU do SBC por pacote NG e aumentou 10,39% o RSS de pico. O 2×2 passou novamente. Dois controles em ordem inversa ficaram inválidos por falhas de correlação ou timestamps RTP. Os degraus 2×2 c544 e c520 reprovaram a latência. O c496 fica como maior ponto exploratório aprovado. [Evidências](results/SBC-COMPLETO.md#g729-pass-through-c496-no-ryzen)

Ryzen Docker. PCMU c496/60 s a 10 CAPS teve uma aprovação em 2×2. O controle 1×4 reprovou a latência no último recorte, e a repetição 2×2 reprovou no primeiro recorte. Os replays confirmaram os dois casos. O orçamento de oito vCPUs está em qualificação em worktree separada. [Evidências](results/SBC-COMPLETO.md#pcmu-c496-no-ryzen)

Ryzen Docker. Bridge 2×2 c688 por cinco minutos passou nos sete gates e na projeção RTP suplementar. A primeira janela de 30 minutos completou 18.740 chamadas e drenou as sessões, mas reprovou em latência RTP, snapshot CDR e correlação SIP/NG. Os canários completos PCMU e G.729 c32 passaram a 10 CAPS, com 384 chamadas por codec, sete gates, payload, CDR, Console e drenagem. O próximo comparativo de carga para pass-through será em c496 com oito shards. [Evidências](results/SBC-COMPLETO.md#primeira-janela-bridge-de-30-minutos)

Hostinger. A segunda repetição Standard RC.2 corrigida a 14+14 CAPS por 300 s completou 8.400 chamadas com mídia e drenagem auditadas. O p99 interno de 5,424 ms excedeu o limite de 5 ms. A observação registrou cerca de 8% de steal nas vCPUs do SBC e 27% de iowait médio na CPU do PostgreSQL durante a carga. O preflight sem carga aprovado em 28/12 confirmou os mesmos insumos e 5,86 GiB livres em disco. A comparação com Luminor depende de um controle Standard aprovado. [Evidências](results/HOSTINGER-RC2-BYE.md#preflight-de-retomada)

Ryzen Docker. Bridge completo c688/90 s a 10 CAPS passou em duas ordens. O 2×2 usou 11,13% e 12,95% menos CPU do SBC por pacote, com RSS maior em ambas e deltas de p99 variáveis. O c752 reprovou dois recortes RTP e o c720 reprovou um, com 235 direções acima do gate. A conciliação monotônica de c720 cobriu os 1.672 Call-IDs CDR. A prova de cinco minutos iniciou no patamar c688. [Evidências](results/SBC-COMPLETO.md#refinamento-em-c720)

Ryzen Docker. A repetição 1×4 Bridge c688/90 s a 10 CAPS com sidecar monotônico e PostgreSQL em CPU distinta passou nos sete gates, mais o replay SIP/NG e a validação dos três recortes RTP. A falta do primeiro minuto da observação do host exclui este braço da comparação. O monitor foi ajustado para qualificação prévia e coleta contínua antes do contêiner. [Evidências](results/SBC-COMPLETO.md#repetição-de-bridge-c688-com-captura-monotônica)

Ryzen Docker. Bridge P4 2×2 PASS exploratório em c688/90 s a 10 CAPS, oito shards. O Console mostrou 689 sessões. PostgreSQL e journal conciliaram 8.200 marcos, e o PCAP confirmou os 1.640 Call-IDs. A captura contínua aprovou 22.566.402 registros e três recortes de payload. O 1×4 ficou inválido por inversão de timestamp SIP/NG. A comparação balanceada segue pendente. [Evidências](results/SBC-COMPLETO.md#bridge-p4-em-carga-com-cdr-e-console-no-ryzen)

Ryzen Docker. Canário P4 Bridge com Console e CDR passou em 1×4, 2×2 e 4×1. Portal exibiu quatro sessões durante amostras PCMA em ambas as pernas. Por braço, 16 marcos CDR em chamadas ativas e 36 após CANCEL e BYE, com os Call-IDs conciliados. Próximo incremento é manter esses serviços no executor de capacidade. [Evidências](results/P4-INVENTORY.md#canário-com-cdr-e-console)

Ryzen Docker. Estatísticas e disponibilidade NG por set passaram nos três braços P4. As 18 amostras operacionais conciliaram sessões com NG e os deltas de pacotes foram 504 por braço. A perda do set 44 produziu HTTP 503 em métricas e marcou somente esse set indisponível. Console e CDR no mesmo perfil continuam pendentes. [Evidências](results/P4-INVENTORY.md#métricas-e-disponibilidade-ng-por-set)

Ryzen Docker. A API autenticada do P4 passou em 1×4, 2×2 e 4×1 com PostgreSQL 17, 18 inventários operator conciliados com NG e dois controles de indisponibilidade e recuperação. Usuário anônimo, viewer e sessão revogada foram recusados. Saúde por daemon, estatísticas por daemon e perfil completo com CDR e Console permanecem pendentes. [Evidências](results/P4-INVENTORY.md)

Ryzen Docker. Inventário P4 do CLI e do Node Agent passou em 1×4, 2×2 e 4×1, com 18 observações HTTP conciliadas com NG, drenagem por set e dois controles negativos do CLI aprovados. O avanço é funcional. A Management API autenticada e saúde e estatísticas por daemon seguem como gates da campanha completa. [Evidências](results/P4-INVENTORY.md)

Os três SIP 408 da repetição Luminor foram correlacionados nas pernas SIP e no NG. O SBC encaminhou os BYEs em 0,079–0,234 ms e a deleção NG respondeu após cada timeout. O receptor SIPp original reproduziu a falha ao receber segundo ACK com nova branch Via. A correção isolada da fixture aceita o ACK repetido, exige o BYE e continua rejeitando OPTIONS inesperado. A rodada histórica continua reprovada. [Quadros, hashes e reprodução](results/HOSTINGER-RC2-BYE.md)

Os dois canários do SBC completo passaram com a fixture corrigida. O Standard RC.2 corrigido completou as 8.400 chamadas a 28 CAPS e conciliou CDR, mídia e drenagem, mas reprovou no p99 interno de 23,497 ms. A bancada variou de 3,1% a 22,4% de steal nas CPUs do SBC. [Resultado e amostras](results/HOSTINGER-RC2-BYE.md#controle-corrigido-a-28-caps)

Na Hostinger, a reprodução do Perfil F passou em Bridge PCMA + Standard PCMA/G.729 a 16+16 CAPS por 300 s. Foram 9.600 chamadas, pico NG amostrado de 116, CPU do slice de 195,063 s, pico de 1.093.615.616 bytes e SIP interno p99 de 4,248 ms. A captura validou o fluxo bidirecional, 40 janelas tonais, ausência de descartes e zero resíduos. A candidata poller 16 passou no canário com flag e biblioteca confirmadas em `/proc`. [Patamares por máquina e reprodução](results/SBC-COMPLETO.md)

Poller 16 igualou a carga mista de 16+16 CAPS/300 s, com 9.600 chamadas, 118 sessões no pico NG amostrado, p99 interno de 3,653 ms e mídia aprovada. A CPU do slice caiu 5,79% no primeiro par, com 1,37% a mais de memória. O controle instrumentado foi iniciado para confrontar o resultado na ordem inversa. [Evidências](results/SBC-COMPLETO.md#primeira-comparação-completa-em-carga-mista)

O controle instrumentado realizou as 9.600 chamadas com mídia válida e reprovou a drenagem da projeção de CDR, 47.081 de 48.000 marcos esperados em 40 s. Preservados os PCAPs, a prova do gerador e o log da falha. O resultado fica fora do par de CPU. [Evidências](results/SBC-COMPLETO.md#primeira-comparação-completa-em-carga-mista)

A repetição do controle reconciliou 48.000 marcos e completou as 9.600 chamadas com áudio e drenagem. O p99 SIP interno de 6,494 ms excedeu a meta. A repetição do poller 16 começou no mesmo 16+16 CAPS/300 s. [Evidências](results/SBC-COMPLETO.md#primeira-comparação-completa-em-carga-mista)

A repetição do poller 16 também reprovou na latência interna, com 6,435 ms, e utilizou 213,542 s de CPU do slice. CDR, RTP e drenagem passaram. A variação de 16,20% entre as duas observações da candidata ultrapassa o ganho inicial. Promoção a 34 CAPS pausada e controle de referência em 15+15 CAPS/300 s para verificar margem. [Evidências](results/SBC-COMPLETO.md)

O controle de 15+15 CAPS/300 s reprovou no p99 interno de 5,348 ms, com mídia, CDR e drenagem aprovados. Os canários Standard RC.2 e Luminor RC.2 passaram no mesmo Perfil F com mapeamento efetivo. O primeiro braço RC.2 começou em 14+14 CAPS/300 s, degrau histórico abaixo das reprovações atuais. [Evidências](results/SBC-COMPLETO.md)

O Standard RC.2 reprovou no degrau de 14+14 CAPS/300 s com p99 interno de 6,494 ms. Completou 8.400 chamadas e conciliou CDR, mídia e drenagem. O Luminor RC.2 iniciou a janela equivalente. [Evidências](results/SBC-COMPLETO.md#standard-rc2-e-luminor-rc2)

O Luminor RC.2 passou a 14+14 CAPS/300 s, com 8.400 chamadas, p99 SIP interno de 4,830 ms, 179,370 s de CPU do slice e pico de 976.543.744 bytes. A diferença de CPU frente ao primeiro Standard RC.2 foi de −7,51%, com o controle reprovado. O Standard está em repetição. [Evidências](results/SBC-COMPLETO.md#standard-rc2-e-luminor-rc2)

O Standard RC.2 repetido passou a 14+14 CAPS/300 s com p99 de 3,875 ms e 165,098 s de CPU. A direção do delta de CPU mudou diante do controle aprovado, em um intervalo de menor steal. A repetição Luminor no mesmo degrau foi iniciada. [Resultados](results/SBC-COMPLETO.md#standard-rc2-e-luminor-rc2)

A repetição do Luminor RC.2 a 14+14 CAPS ficou em 8.397 de 8.400 chamadas encerradas. Faltou o 200 ao BYE para dois originadores Bridge e um transcoding, com mídia incompleta nessas classes. O erro fica preservado e encerra a progressão da candidata nesta campanha. [Resultados](results/SBC-COMPLETO.md#standard-rc2-e-luminor-rc2)

## Engine experimental

As matrizes Bridge, PCMU e G.729 c128/30 s e os comparativos c252/60 s estão na branch `research/luminor-sbc-docker-topologies`, em `ecc2f260`. Bridge 2×2 e 4×1 passaram em c632 e c688 por 90 s com quatro vCPUs e oito shards. O 4×1 usou 8,26% e 13,25% menos CPU por pacote nos dois pares em ordem direta, com 65,27 e 66,27 MiB a mais de RSS. Em c752/90 s, ambos aprovaram a continuidade RTP e excederam o p95 por fluxo. Os resultados estão em `4ecaf5ee` na branch de gerador fixo. A primeira tentativa c500/1.800 s foi interrompida quando duas novas VMs QEMU começaram a consumir CPU no mesmo Ryzen. [Retomada](EXECUTION_STATE.json)

A taxa de 160 CPS esgotou o pool padrão de RTP em c128, com três SIP 503. A reserva experimental de 100% eliminou os erros no reteste c128, que manteve qualidade contínua indeterminada pela duração de mídia. Bridge c256/30 s passou nos sete gates a 160 CAPS, com 5.858 chamadas drenadas e 1.874.562 registros RTP aprovados. [Rampa de taxa](candidate/README.md#pressão-de-portas-a-160-cps)

A repetição c256 reproduziu 160 CAPS, 5.858 chamadas e sete gates, com sobreposição de uma VM QEMU na carga sustentada. A evidência continua funcional. O comparador passou a excluir concorrência observada durante a janela e o teste de regressão provou o comportamento com o arquivo original e com a repetição concorrente. [Rampa de taxa](candidate/README.md#pressão-de-portas-a-160-cps)

O auditor SIP/NG seletivo passou a comportar os cerca de 324 mil registros projetados para c500/1.800 s. A regressão offline conciliou 325 mil registros sintéticos e os 61.232 registros históricos do Bridge 1×4 de cinco minutos. O teto independente de 256 MiB por arquivo continua em vigor. [Orçamento do coletor](capacity/monotonic/README.md)

O P4 2×2 passou na perda abrupta de um daemon no Docker. O set 43 parou de encaminhar mídia e recusou nova chamada com 503. O set 44 manteve a geração da sessão, admitiu nova chamada e drenou os dois diálogos. A captura teve 341 registros sem descartes e a regressão de CANCEL/re-INVITE passou. [Prova](results/P4-BRIDGE-DUAL.md#perda-de-um-daemon-no-perfil-22)

A extensão confirmou BYE/200 e remoção do diálogo afetado no inventário B2BUA, com os diálogos saudáveis preservados. O P4 2×2 confirmou quatro eventos DTMF RFC 4733 por dois sets. A segunda tentativa de Bridge por 30 minutos foi interrompida após entrada de uma VM QEMU, apesar do pré-teste livre. A captura parcial não teve descartes e continua fora da comparação de capacidade. [Provas funcionais](results/P4-BRIDGE-DUAL.md#encerramento-sip-do-diálogo-afetado) · [Evidências de carga](EXECUTION_STATE.json)

O controle 1×4 com sidecar passou em Bridge c500/300 s no Docker do Ryzen. Confirmou 3.552 chamadas a 10 CAPS, sete gates e 10.656 operações NG na base monotônica. O 2×2 ficou inválido no gate original por inversão de BYE/200 no relógio de parede. O replay suplementar confirmou a causalidade da sinalização, os contadores DELETE e 35.520.002 registros RTP. [Resultados](candidate/README.md#bridge-c500300-s-com-relógio-monotônico-na-sinalização)

O sidecar monotônico executou Bridge c128/30 s em Docker 2×2 com os sete gates aprovados nos dois braços. Conciliou 8.472 datagramas SIP/NG e marcadores sem descartes, sob dois recuos de offset. A CPU do contêiner por pacote foi 9,54% maior com o sidecar neste par exploratório. [Comparação](capacity/monotonic/README.md#comparação-do-sidecar-em-bridge-c12830-s)

O canário Docker de timestamp monotônico passou com 16 datagramas em 90,003 s, zero descartes e três recuos de offset do relógio de parede. A prova cobre o pareamento sintético por registro e não cobre ainda a sinalização SIP/NG ou a carga contínua de RTP. [Canário](capacity/monotonic/README.md)

No Docker do Ryzen, Bridge 2×2 c500/300 s completou 3.552 chamadas a 10,003 CAPS e drenou todas as sessões. O replay de 35.516.605 registros detectou cinco ingressos sem egresso na captura contínua. A rodada fica reprovada no gate de mídia e fora da comparação de qualidade e capacidade. [Auditoria](candidate/README.md#bridge-docker-c500-em-cinco-minutos)

A repetição do gzip c100/30 s passou com 452 chamadas e 903.332 registros auditados, após primeira tentativa com replay aprovado e amostras PCMA reprovadas. O controle c500/300 s em 1×4 reprovou por um ingresso sem egresso na captura contínua. [Auditoria](candidate/README.md#bridge-docker-c500-em-cinco-minutos)

O intervalo pré-BYE passou em c100/30 s, 2×2 c500/60 s e no par 2×2 → 1×4 c500/300 s. Cada braço de cinco minutos drenou 3.552 chamadas e aprovou 35.520.002 registros contínuos. O 2×2 usou 29,23% menos CPU RTPengine por pacote e 34,27 MiB adicionais de RSS no par observado. O primeiro braço da ordem inversa foi iniciado. Os canários PCMU e G.729 c100/30 s passaram com captura contínua. [Auditoria](candidate/README.md#bridge-docker-c500300-s-com-intervalo-pré-bye)

A primeira tentativa na ordem inversa ficou inválida por duas inversões de timestamp. O controle 1×4 terminou com 3.552 chamadas, zero resíduos e 35.520.002 cabeçalhos contínuos aprovados. A repetição do controle continua necessária para avaliar CPU nas duas ordens. [Auditoria](candidate/README.md#bridge-docker-c500300-s-com-intervalo-pré-bye)

O Standard RC.2 c150/30 s passou no par direto de poller 128 e 16 com áudio decodificado aprovado. O tamanho 16 usou 6,89% menos CPU por pacote no par observado. Luminor Optimized passou a c150 com o mesmo gerador Reference e poller 128. A repetição Bridge inicia novamente em 1×4. [Resultados RC.2](candidate/README.md#standard-rc2-c150-no-docker-tamanho-de-poller)

A repetição inversa Bridge 1×4 identificou inversão de timestamp NG associada a recuo de 1,46 ms no relógio de parede. O auditor encontrou 9–10 recuos em cada uma das quatro rodadas Bridge de cinco minutos. O par PCMU c252/60 s passou com −21,20% de CPU RTPengine por pacote no 2×2. O G.729 1×4 sem intervalo reprovou no encerramento e passou com pré-BYE e fixture exata. [Auditoria](candidate/README.md#pass-through-docker-c252-em-60-s)

O primeiro G.729 2×2 pré-BYE c252/60 s ficou inválido no segundo recorte RTP. A captura contínua aprovou 4.556.162 registros e encontrou os 97 egressos até 3,481 ms depois do fim do recorte. Com a margem amostral de `5c7c9ad0`, 2×2 e 1×4 passaram nas duas ordens e drenaram todas as sessões. O 2×2 reduziu CPU RTPengine por pacote em 19,02–32,31%, com 33,52–34,77 MiB adicionais de RSS. [Auditoria](candidate/README.md#pass-through-docker-c252-em-60-s)

O kernel 6.6.87.2 do Docker dispõe de BPF, JIT e BTF. A imagem do ensaio tem `cc` e `tc`, com filtro seccomp ativo e sem `CAP_BPF` no perfil atual. `clang`, `llc` e `bpftool` não estão disponíveis nessa imagem ou na distribuição de auditoria. O coletor monotônico ainda precisa de qualificação em canário isolado. [Retomada](NEXT_ACTION.md)

Na worktree `perf-v3-docker-topologies`, o Bridge 4×1 c128/30 s passou com quatro vCPUs SBC, 480 chamadas a 10 CAPS e zero resíduos. A captura contínua verificou 1.228.802 registros sem perdas, duplicações ou reordenação na janela. O replay validou a afinidade por função e o hash da topologia do guest. CPU RTPengine de 16,873 µs por pacote, RSS de 225,41 MiB, SIP p99 de 15,848 ms e RTP p99 de 0,335 ms. O 1×4 equivalente está em execução. [Evidências](EXECUTION_STATE.json)

O replay RC.2 c100 confirmou os tons esperados nas duas direções em 192 trechos e 1.143 janelas sustentadas. Um controle na própria fixture reproduziu o transiente de reiniciar o decoder G.729 a partir de um trecho intermediário. Esta prova não cobre o início real da chamada. [Áudio decodificado](candidate/README.md#áudio-decodificado-em-rc2-c100)

A candidata versiona um executor isolado que verifica runtime, biblioteca RC.2, recursos e topologia. A referência foi preservada e a cópia P6 usa o binário corrigido sem barreira, com lote desligado. Sete canários c16 passaram com 146 chamadas por braço e zero sessões residuais, nas cinco modalidades e nos controles Bridge P4. Quinze amostras dos braços sem transcodificação passaram no replay de payload, assim como três testes da candidata e 222 regressões gerais. Bridge c100/c250 passou exploratoriamente a 10 CAPS. Em dois pares P4 c100 elegíveis, 2×2 reduziu CPU por pacote em 27,03% e 35,89%, com maior RSS e SIP p99. A progressão c252 foi iniciada. Faltam os demais patamares e os gates de capacidade sustentada. [Configuração e resultados](candidate/README.md)

P4 c252 passou nas duas ordens a 10 CAPS. O 2×2 reduziu a CPU por pacote em 37,11% e 3,18%, com maior RSS e variação entre ordens. A rampa de codecs c100 e o canário P6 com lote desligado passaram. O ganho de CPU do Luminor mudou de sinal ao inverter a ordem. Standard permanece a referência de transcoding. [Medições](candidate/README.md)

O replay P4 c500 passou nas duas ordens a 10 CAPS, com 3.408 chamadas, 892.834 pares de payload PCMA íntegros e zero sessões residuais. O 2×2 reduziu CPU por pacote em 35,10% e 33,69%, ao custo de 32,53 e 34,28 MiB adicionais de RSS. Na ordem inversa, em 2×2/1×4, SIP p99 foi de 16,261/16,299 ms, RTP p99 de ida de 1,192/0,069 ms e RSS de 181,44/147,16 MiB. O próximo patamar c752 mantém os quatro shards e registra o hash do executável e as bibliotecas mapeadas por daemon. [Auditoria c500](candidate/README.md#bridge-p4-em-c500)

O primeiro braço c752 confirmou o inventário de runtime. A medição foi invalidada pelo QEMU do ensaio de independência administrativa em 4 de 206 amostras. O segundo braço e o canário misto aguardam a liberação da bancada. Passaram seis testes da candidata e 222 regressões gerais. [Estado das execuções](EXECUTION_STATE.json)

Após a liberação da bancada, o canário misto completou 40 chamadas Bridge PCMA e 40 de transcodificação Standard, com 4 CPS solicitados por classe e zero sessões residuais. A captura confirmou 117 intervalos de 100 ms com RTP nas quatro pernas e tons em 40 de 40 janelas avaliadas. O novo par direto c752 começou após o canário. [Canário misto](candidate/README.md#canário-misto-em-loopback)

Bridge c752 passou nas duas ordens a 10 CAPS, com 4.416 chamadas, zero sessões residuais e 1.352.174 pares PCMA íntegros. O 2×2 reduziu CPU por pacote em 6,81% e 11,10%, com aumento de RSS de 33,53 e 30,53 MiB. [Bridge c752](candidate/README.md#bridge-p4-em-c752)

A extensão P4 preservou Bridge e passou nos canários PCMU e G.729 no layout 2×2. Os 438 diálogos foram conciliados por daemon, com 19.706 pares RTP íntegros e zero sessões residuais. Passaram 230 regressões offline. [P4 por codec](candidate/README.md#p4-em-pass-through)

Bridge c1000 passou a 10 CAPS nos quatro braços, com 5.408 chamadas, 1.795.668 pares PCMA e zero sessões residuais. O delta de CPU por pacote em 2×2 foi de +2,94% e −18,53%, com 33,28–34,28 MiB a mais de RSS. Falta evidência reproduzível para escolher 2×2 nesse patamar. [Bridge c1000](candidate/README.md#bridge-p4-em-c1000)

P4 PCMU c100 passou nas duas ordens a 10 CAPS, com 1.808 chamadas, 175.377 pares íntegros e zero sessões residuais. O 2×2 reduziu a CPU por pacote em 27,01% e 34,67%, com maior RSS e SIP p99. [P4 PCMU c100](candidate/README.md#pcmu-p4-em-c100)

P4 G.729 c100 passou em dois pares elegíveis, com 1.808 chamadas, 176.057 pares íntegros e zero sessões residuais. O 2×2 reduziu CPU por pacote em 14,01% e 32,70%. A primeira inversão foi invalidada por SIPp externo à árvore do ensaio. [G.729 c100](candidate/README.md#g729-p4-em-c100)

A primeira tentativa Bridge c1000/60 s foi inválida para comparação. O braço 1×4 passou funcionalmente, mas um QEMU esteve ativo durante a drenagem, em 89 de 291 amostras. A fila encerrou a execução antes do 2×2. [Diretórios](EXECUTION_STATE.json)

Standard e Luminor passaram nos canários mistos com a mesma fixture, 40 chamadas por classe por variante e zero sessões residuais. O replay de Bridge c1000/30 s também conciliou 54.079.228 pacotes de ingresso e o mesmo total de egresso em 5.408 DELETEs. Passaram 233 regressões offline. [Misto](candidate/README.md#canário-misto-em-loopback) · [Contabilidade](candidate/README.md#bridge-p4-em-c1000)

A repetição Bridge c1000/60 s passou nas duas ordens, com 6.608 chamadas, 1.754.700 pares PCMA íntegros e zero sessões residuais. O custo de CPU em 2×2 variou de +4,16% a −7,69%. A contabilidade interna por DELETE conciliou 66.078.039 pacotes em cada lado. Passaram 234 regressões offline. [Bridge de 60 s](candidate/README.md#bridge-p4-em-c1000-com-60-s)

Standard c150 passou com dois e quatro pollers, 2.008 chamadas e 1.188 janelas de tom aprovadas. Dois pollers tiveram efeito de CPU dependente da ordem e reduziram o RTP p99 de ida nas duas comparações. O primeiro pré-teste dos tamanhos 128/16 recusou um QEMU ativo e a primeira execução foi invalidada com QEMU em 30 de 73 amostras. A nova fila espera 90 s de bancada livre. [Standard c150](candidate/README.md#pollers-em-standard-c150)

O Docker do Ryzen voltou a responder. O canário Standard c16 completou 158 chamadas a 4 CAPS, aprovou o áudio amostral e drenou todas as sessões. A rodada anterior de tamanho de poller preserva um controle 128 concluído e um braço 16 interrompido. [Docker e retomada](EXECUTION_STATE.json)

Bridge P4 1×4 no Docker passou em c100 com 452 chamadas a 10 CAPS, 44.171 pares PCMA íntegros e zero sessões residuais. O replay conciliou 451.666 pacotes em cada lado do relay. O controle c500/60 s concluiu 1.152 chamadas e drenou todas as sessões, mas a terceira amostra teve um SSRC incompleto. Os dois braços diretos c252/60 s passaram e o 2×2 usou 31,13% menos CPU por pacote. A inversa está em execução. [Docker e evidências](EXECUTION_STATE.json)

A primeira inversa c252/60 s foi invalidada por uma inversão de timestamp. A ordem dos registros no PCAP e o payload do par conferiram. Os 904 DELETEs conciliaram 2.277.883 pacotes em cada lado. A repetição passou nos dois braços, com redução de 24,45% no custo do 2×2. Nas duas ordens elegíveis, o replay conciliou 446.231 pares PCMA e 9.111.196 pacotes por lado nos DELETEs de 3.616 diálogos. [Docker e evidências](EXECUTION_STATE.json)

Bridge Docker c500/60 s passou na ordem 2×2 → 1×4. A redução de CPU por pacote foi de 3,38%, com 32,02 MiB adicionais de RSS e SIP p99 maior. Os dois braços concluíram 2.304 chamadas, drenaram todas as sessões e conciliaram 11.518.427 pacotes por lado nos DELETEs. A captura contínua de cabeçalhos RTP passou em c100 e c252/60 s, com 4.556.104 registros e 1.664 direções de sobreposição estável em c252, sem perdas observadas, descartes, duplicatas ou reordenação. Passaram 239 regressões offline. O primeiro c500/300 s com recorder começou em 2×2. [Docker e evidências](EXECUTION_STATE.json)

## P10 · Replay por patamar e posição

O auditor reproduziu os dois pares c1125/c1250 publicados, com identidades comuns e 1.269 amostras do monitor de ocupação. A decomposição descritiva estimou +1,72% para o custo por pacote em c1250 e +7,34% para a segunda posição. Falta replicar cada ordem para estimar sua variabilidade. Passaram sete testes do modelo, incluindo recusa de manifestos incompletos, lacunas de monitor e reutilização de resultados. [Modelo e artefato](mathematical-models/MODEL.md#decomposição-por-patamar-e-posição)

A tentativa de repetição direta anterior ficou sem resultado após o reinício do Windows. O OpenSIPS, RTPengine e SIPp da nova execução estavam ativos no patamar c1125 na última conferência. O monitor ainda não registrava concorrência. [Estado e diretórios de evidência](EXECUTION_STATE.json)

A repetição direta completou 3.679 chamadas e 3.679 DELETEs, com 1.019.363 pares PCMA íntegros. O monitor detectou QEMU no c1250 e o par ficou inelegível para a comparação de custo. O c1125 individual registrou 19,362 µs de CPU RTPengine por pacote na janela livre. [Medições e evidências](capacity/README.md#repetição-direta-após-o-reinício)

A segunda repetição direta voltou a passar funcionalmente com 3.679 chamadas, 3.679 DELETEs e 1.040.690 pares PCMA íntegros. O QEMU voltou a atravessar a janela c1250 e o par permanece fora da série de custo. Os quatro braços c1125 com janela livre e mesmo dimensionamento mostram variação de 15,87% em CPU por pacote, com volume NG variando 0,022%. [Repetibilidade c1125](mathematical-models/MODEL.md#variação-do-c1125-em-janelas-sem-qemu-observado)

O alinhamento Windows/WSL passou na calibração em repouso. Foram 42 amostras WSL associadas a 22 consultas CIM, com 32 CPUs lógicas e 38 ms de incerteza estimada entre relógios. A interferência da coleta sob carga permanece pendente. [Calibração e limites](capacity/README.md#calibração-da-telemetria-do-host-windows)

O canário c16 confirmou a cobertura dos 30 s sustentados e a preservação funcional de SIP e mídia nos dois braços concluídos. O overhead comparativo permanece inconclusivo porque o controle registrou `dpkg`, o braço observado registrou QEMU dentro da janela e o pré-teste recusou o terceiro braço. [Controle c16](capacity/README.md#controle-c16-da-coleta-windows)

## Auditoria de retomada sobre 4ce263b4

A consulta ao GitHub confirmou `4ce263b4`, 24 commits após a referência histórica `c5ca53a5`. O worktree de pesquisa iniciou sem alterações rastreadas e com 9.363 arquivos não rastreados preexistentes. Na raiz `benchmark/capacity-cps10` em `3dc39222`, havia uma alteração em `AGENTS.md` e quatro arquivos não rastreados. As listas completas e o diff da raiz foram preservados em `.work/resume-audit-27d562f30bfd4dd9b4e88dcb8c47b419` no worktree de pesquisa. A lista da pesquisa inclui a listagem da raiz gravada pela própria auditoria. Excluída essa entrada, os inventários anteriores e posteriores conferiram.

Os manifestos dos resultados publicados P3.3, P3.4, P6 ABBA e P10 c1125/c1250 conferiram em 368 entradas. O ABBA P6 anterior parou no primeiro braço com arquivo ausente ou inválido e foi substituído pelo bloco de quatro braços publicado. Uma tentativa P3 falhou na preparação dos dispositivos e outra foi recusada pelo pré-teste por QEMU ativo. Os logs dessas tentativas permanecem em `E:/Luminor-SBC-evidence`. Os artefatos brutos e os executores auxiliares em `.work` continuam locais. Durante a auditoria, uma VM da frente P7 ocupava a bancada e saiu antes da nova prova funcional.

O executor P3 local foi versionado e reproduziu a prova funcional completa no WSL2 com guest Debian 13 em QEMU TCG sem NIC. Conferiram 134 entradas do manifesto do guest e dez entradas de fontes. A execução seguinte comprovou um diálogo via OpenSIPS 3.6.10 B2BUA, com 520 pacotes PCMA, quatro RTCP, contadores crescentes nos dois fluxos da tabela 43 e drenagem após BYE. A prova do ganho de capacidade requer uma bancada Linux nativa com gerador externo. [Execução SIP](results/P3-KERNEL-QEMU.md#chamada-sip-via-opensips-b2bua)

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

## P8 · Artefatos de transcoding

As bibliotecas RC.2 reference e optimized locais conferem com SHA256SUMS. readelf confirmou ELF64 x86-64, dependência libc.so.6, SONAME libbcg729.so.0 e GLIBC_2.2.5 em ambas. A documentação do pacote é de entrega interna. A verificação de caminhos efetivamente mapeados e a matriz por direção de codec ainda dependem dos ensaios do SBC.

## P2 · Diagnóstico offline

O replay alinhado por relógio e processos confirmou suspeita de stall no Luminor c350 após 70 s, com 351 sessões NG. O replay Standard ficou sem alerta e mantém DEGRADED. A causa permanece em investigação. [Cronologia](OPENSIPS_C350.md) · [Verificador](opensips/README.md)

A repetição Luminor c350 de 60 s voltou a deixar 351 sessões NG, com 388/1.002 chamadas concluídas. O replay marcou suspeita de stall aos 90,001 s. O reteste com os mesmos binários e configuração completou 1.002 chamadas, drenou todas as sessões e reuniu cinco coletas. Na triagem de identidades, houve stall com 1 e 10 origens e zero sessões residuais com 100 e 1.024. A repetição com 100 origens permutadas ficou ENVIRONMENT_LIMITED. Perfil de userspace e repetição causal pendentes.

Dois perfis em userspace durante o stall mostram espera por locks B2BL e B2BE, com a mesma concentração dos caminhos em dois workers e atribuição de papéis trocada no segundo ensaio. O pacote recovery de 25375d02 passou a primeira rodada com 1.002/1.002 chamadas e zero NG.

O ABBA P2 fechou 12 rodadas. Apenas 1/3 blocos ficou elegível, sem stalls nos dois braços desse bloco. Os dois stalls do controle apareceram em bloco excluído por limitações de ambiente em uma rodada recovery. O resultado pareado é INCONCLUSIVE.

P0 avançou com PASS de unidade e canário nativo epoll e io_uring. P7 tem evidência funcional de ativação, com avaliação comparativa pendente. O Docker Desktop não expõe /dev/kvm, portanto P3 seguirá com TCG para a prova funcional. A matriz Ryzen completou o primeiro bloco, sem vencedor homologado.

P7 c500 foi REJECTED para a configuração exercitada após dois SIGABRT em __uring_sendmsg. O canário c64 confirma ativação. A comparação de eficiência ficou INCONCLUSIVE com 0/3 blocos elegíveis. [Relatório ABBA](results/P7-IO-URING-ABBA.md)

P8 confirmou Reference e Optimized carregadas em processos distintos no canário PCMA ↔ G.729. As duas direções tiveram 64 transcoders ativos e contadores NG crescentes. O sinal de teste G.729 veio da Reference em ambos os casos. [Evidência RC.2](results/P8-RC2-ABI.md)

P4 tem layout de bancada e contrato de afinidade, gatilhos de validação do launcher RC.2 e limites preliminares de portas. P5 tem instrumento passivo para comparar janelas por interface e namespace, com fixtures aprovadas. O Bridge PCMA em veth passou em c10 e em duas rodadas c128 a 10 CAPS com 960/960 chamadas, 767.100 pares PCMA e zero descartes. O Bridge PCMA c10 em VirtIO TCG passou no [Bloco VirtIO](network/README.md#comparação-pareada-com-rastreamento-de-escalonamento) com 568 chamadas, 239.127 pares PCMA e 417.341 eventos de escalonamento sem perda. A maior ausência de egresso com ingressos foi de 21,655 ms. A comparação de custo ficou inconclusiva com uma VM concorrente. A análise da falha anterior confirmou 3,606 s sem egresso PCMA enquanto o TAP ainda recebia mídia e o NG atrasava. No [VirtIO c128](network/README.md#bridge-pcma-c128-em-virtio), duas rodadas com capturas íntegras confirmaram 960 ciclos NG. Quatro ingressos sem egresso entre o pedido e a confirmação do DELETE reprovaram o gate PCMA. O [Controle de drenagem](network/README.md#controle-de-fim-de-mídia-antes-do-delete) com 160 ms nominais passou em uma das duas rodadas sem outra VM observada, com 614.400 pares em cada. A outra rodada falhou por 0,440 ms no limite de duração. O [Bloco pareado](network/README.md#bloco-pareado-com-e-sem-intervalo-de-drenagem) a 10 CAPS em 1.920 chamadas confirmou 14 ingressos e 11 pacotes sem egresso durante DELETE na janela dos originais. Os controles tiveram zero ingressos durante DELETE e três direções fora da duração em cada braço. A [Qualificação de quatro shards](network/README.md#qualificação-virtio-com-quatro-shards) passou em carga, paridade, fases e ciclos NG. Houve quatro ingressos sem egresso durante DELETE na janela e a mídia reprovou. A reancoragem veth foi verificada. O controle de [Drenagem com quatro shards](network/README.md#drenagem-com-quatro-shards) passou com 480 chamadas, 614.400 pares integrais e intervalo mínimo de 72,866 ms até o DELETE. Houve outra VM durante a carga. O [Controle veth com drenagem](network/README.md#controle-veth-com-drenagem) equivalente passou com 480 chamadas, 614.400 pares e mínimo de 70,471 ms antes do DELETE. O bloco [Comparação pareada veth e VirtIO](network/README.md#comparação-pareada-veth-e-virtio) ficou elegível em 2/2 pares, com 1.920 chamadas, 2.457.600 pares PCMA integrais e 251 amostras de ocupação sem atividade concorrente monitorada durante os ciclos NG. Os quatro replays, o legado c10 e 192 regressões conferiram. A causa da pausa histórica e o benchmark com gerador externo em enlace qualificado seguem pendentes. [Multi-instância](multi-instance/README.md) · [Rede](network/README.md)

A triagem Ryzen terminou com 30/30 rodadas. A configuração G de oito pollers e oito epolls foi selecionada para ABBA, com −10,28% de CPU no RTPengine, IC95% exploratório [−17,82%, −2,74%] e p99 RTP ≤1,264 ms. D e I ultrapassaram 5 ms e seguem na investigação de cauda. A fila liberou o canário local e a prova de kernel. [Relatório da triagem](results/EXP-EPOLL-001-RYZEN.md)

A confirmação de G encerrou após quatro rodadas, 1/6 pares e 0/3 blocos elegíveis. Um controle excedeu 5 ms de p99 RTP e G teve 741 respostas 503 em uma rodada. No par elegível, G consumiu 17,358% mais CPU. [Confirmação ABBA](results/P1-EPOLL-ABBA-G.md)

A prova Bridge P4 em 1×4 e 2×2 passou no Ryzen. Os braços mantiveram a mesma reserva de CPU e portas. O 2×2 confirmou afinidade NG pelos sets 43/44, sobreposição de mídia, continuidade da chamada sobrevivente e zero sessões no teardown. [Evidência funcional](results/P4-BRIDGE-DUAL.md)

P1 rodou uma sonda NG c1000 com 1.652/1.652 e p99 de offer de 2,986 ms. Nenhum dos sockets NG observados descartou datagramas. O teste não reproduziu o episódio de 503. [Coleta NG](results/P1-NG-DIAGNOSTICO.md)

## Retomada da bancada

P3.2 passou no guest Debian com mudança de endpoint no mesmo diálogo PCMA, encaminhamento kernel → userspace → kernel, RTCP preservado e 77 hashes verificados. P8 passou as oito coortes c10 locais com 80/80 chamadas. Os testes do runtime 3.0 na Hostinger aguardam autorização para transferir a suíte de teste. [Reoferta no guest](results/P3-KERNEL-QEMU.md) · [Coortes RC.2](results/P8-RC2-ABI.md)

P3.3 passou em guest Debian 13 sem NIC, com 16 sessões PCMA nas tabelas 43/44 e 8.640 RTP/96 RTCP verificados byte a byte. O DELETE de metade das sessões preservou os fluxos restantes nas duas tabelas. O teardown ficou vazio, e a reoferta e os codecs anteriores voltaram a passar. A capacidade no kernel aguarda bancada nativa. [Prova do guest](results/P3-KERNEL-QEMU.md#sessões-simultâneas-e-exclusão-seletiva)

P3.4 qualificou o coletor com 1.920 pacotes PCMA por modo userspace/kernel. Atribuição NG exata, zero erros, zero resíduos e 134 hashes verificados. O relatório distingue ticks do processo e ticks ocupados de todo o guest. Capacidade e ganho em hardware nativo seguem pendentes. [Controle de CPU](results/P3-KERNEL-QEMU.md#controle-userspacekernel-e-contadores-de-cpu)

P10 passou exploratoriamente em c1000. Em c1250, a primeira rodada deixou 674 sessões NG e a repetição instrumentada drenou todas. c1125 perdeu a primeira amostra RTP e registrou SIP p99 de 415,429 ms. Os três patamares orientam o próximo teste de confiabilidade e os gates de RC.1 seguem pendentes. [Fronteira Bridge](capacity/README.md)

O replay P10 conciliou 3.429 diálogos c1000/c1125. Das 41 chamadas c1125 acima de 200 ms, 39 tiveram seu maior intervalo SIP antes do INVITE de saída. O pior setup levou 1.304,110 ms e o primeiro SIP 100 saiu aos 1.293,259 ms. Quinze chamadas acima de 200 ms terminaram o setup antes da primeira solicitação de captura RTP. [Decomposição SIP](capacity/README.md#decomposição-do-setup-sip)

O c1125 diagnóstico completou 1.777 chamadas, 10 CAPS, três amostras RTP e zero sessões residuais. O p99 SIP foi 7,153 ms na rodada e 6,539 ms na janela sustentada. O tracefs teve sobrescritas e o auditor rejeitou a trilha de escalonamento. As 208 regressões passaram. [Repetição diagnóstica](capacity/README.md#repetição-diagnóstica-c1125)

O recorte tracefs ancorado no lançamento do SIPp passou no c16. O canário completou três segundos, conciliou 5.009 eventos sem perda e aprovou 211 regressões. O c1125 terá uma janela de sete segundos a partir de 109 s, cobrindo a posição da maior espera histórica. [Recorte](capacity/README.md#recorte-de-escalonamento-relativo-ao-sipp)

O replay histórico confirmou que as 41 chamadas c1125 acima de 200 ms começaram após o primeiro BYE pareado e o primeiro DELETE recebido. A resposta ao primeiro DELETE levou 1.381,232 ms e precedeu o SIP 100 da pior chamada em 0,531 ms. Dois pedidos `statistics` completaram durante essa espera. As 214 regressões passaram. [Drenagem e setup](capacity/README.md#início-da-drenagem-e-espera-de-setup)

O replay por diálogo confirmou nos três braços que os dois SIP 200 de encerramento antecederam o primeiro DELETE. No c1125 com cauda, 1.082,767 dos 1.381,232 ms de DELETE ocorreram após a última linha de estatísticas de porta. Nos dois controles esse intervalo foi inferior a 0,040 ms. As 216 regressões passaram. [Marcos e quadros](capacity/README.md#primeiro-delete-e-as-duas-pernas-sip)

O c1125 completou a qualificação do recorte tracefs com 32 MiB por CPU, 1.943.441 eventos sem perda e primeiro DELETE em 0,124 ms dentro da janela. O braço fez 1.777/1.777 chamadas a 10 CAPS, com três capturas RTP e zero resíduos. A cauda de setup acima de 200 ms ficou ausente. O par de capacidade sem observador aguarda espaço no volume do sistema, que tinha cerca de 97 MiB livres após o replay, e uma janela reservada. [Recorte validado](capacity/README.md#recorte-de-escalonamento-relativo-ao-sipp)

O gate do par c1000/c1125 foi validado offline. Os dois pares históricos permaneceram inelegíveis. O c1000 histórico passou individualmente e carece de prova do módulo carregado e de `-nostdin` para a comparação. As 217 regressões passaram. O Ryzen tinha QEMU ativo e cerca de 94 MiB livres no volume do sistema na última verificação. [Gate do par](capacity/README.md#comparação-entre-dois-patamares)

O executor P10 completou 1.652/1.652 e 1.777/1.777 chamadas nos dois braços sem observador, com seis amostras RTP e zero sessões residuais. O auditor retornou `REVISAR` para o par por diferenças de memória compartilhada, portas e timeouts. O executor passou a usar o dimensionamento do c1125 nos dois braços. A comparação com recursos equivalentes segue pendente. [Execução local do par](capacity/README.md#execução-local-do-par)

Com recursos comuns, o P10 obteve `PAR_EXPLORATORIO` em c1000/c1125. Foram 3.429/3.429 chamadas a 10 CAPS, seis capturas RTP válidas, zero resíduos e nenhuma cauda SIP acima de 200 ms. O Windows continuou com `0x80070070` e C: tinha zero bytes livres no encerramento. A repetição e o próximo patamar de capacidade dependem da recuperação de espaço. [Par aprovado](capacity/README.md#resultado-com-recursos-iguais)

O replay de integridade confirmou 923.149 pares PCMA idênticos e zero pacotes sem par dentro dos trechos pareados. NG respondeu aos 3.429 `DELETE` sem retransmissões. O primeiro DELETE c1125 levou 0,139 ms no log e a cauda SIP histórica ficou ausente. As 217 regressões passaram. [Integridade PCMA e NG](capacity/README.md#integridade-pcma-e-controle-ng-do-par)

O executor P10 aceita c1125/c1250 com o dimensionamento maior nos dois braços e permite inverter a ordem da medição. As fixtures cobriram as duas ordens e 217 regressões passaram. O pré-teste real encerrou antes da carga, com zero bytes livres em C:. [Extensão c1250](capacity/README.md#extensão-até-c1250)

O replay P9/P10 alinhou 60 amostras de CPU e NG por braço do par c1000/c1125. O RTPengine consumiu 22,258/22,560 µs de CPU por pacote e o SBC 22,444/22,723 µs. A referência vale para o par exploratório e será usada na repetição e no c1250. [Custo por pacote](mathematical-models/MODEL.md#referência-do-par-c1000c1125-com-recursos-iguais)

O primeiro par c1125/c1250 com recursos iguais passou como `PAR_EXPLORATORIO`. Os braços totalizaram 3.679 chamadas concluídas, seis capturas RTP válidas, 1.043.722 pares PCMA idênticos e 3.679 DELETEs respondidos. O RTPengine mediu 18,223/19,897 µs de CPU por pacote. A repetição em ordem inversa segue pendente. [Par c1250](capacity/README.md#primeiro-par-com-c1250)

A repetição c1250/c1125 completou as 3.679 chamadas e passou no replay de áudio e NG. A bancada ficou compartilhada durante o c1125, após o encerramento do c1250. O c1250 individual registrou 19,312 µs/pacote. O delta pareado na ordem inversa ainda requer reserva durante os dois braços. [Repetição executada](capacity/README.md#repetição-em-ordem-inversa)

A repetição c1250/c1125 lançada em fila passou em bancada livre com 3.679 chamadas, zero resíduos, 633 verificações sem concorrência monitorada e 1.036.244 pares PCMA idênticos. A comparação verificou a proveniência comum. O delta de custo por pacote em c1250 mudou de +9,19% na primeira ordem para −5,24% na inversa. [Par em bancada livre](capacity/README.md#ordem-inversa-em-bancada-livre)

O Windows reportou 0x80070070 com cerca de 21 MiB livres em C:. O reinício do Docker recuperou o daemon e outros projetos voltaram a subir. A triagem P1.2 tem uma rodada interrompida antes de produzir evidência válida. A retomada de carga depende de espaço no volume do sistema e de uma reserva exclusiva do Ryzen.

A reconciliação P2 passou em duas rodadas no Debian WSL2, com 32 regressões multi-instance aprovadas. Cada prova confirmou um DELETE para A e 160 pacotes PCMA da sessão B intactos. [Prova no fio](multi-instance/NG_DEFERRED_CLEANUP_WIRE.md)

O replay c1250 passou com 28 regressões OpenSIPS no Debian e confirmou BYE/200 nas duas pernas dos 674 diálogos sem DELETE recebido. O timeout inicial segue em investigação e requer uma nova reprodução com captura simultânea SIP/NG. [Correlação por diálogo](capacity/README.md#correlação-dos-byes-com-ng-em-c1250)

O canário Bridge c16 no WSL2 verificou capturas simultâneas SIP e NG, 46 diálogos, 46 deletes confirmados e zero sessões residuais. O executor identificou o módulo `rtpengine.so` mapeado no OpenSIPS. A rodada ficou em `GENERATOR_LIMITED` pela CPU compartilhada. [Canário](capacity/README.md#janela-de-desativação-e-preparo-da-captura)

Separar as afinidades em duas CPUs lógicas por papel preservou os 46 diálogos e a drenagem, mas o c16 continuou `GENERATOR_LIMITED`. A coleta por thread encontrou cerca de uma CPU consumida por cada líder SIPp e menos de 1% por cada auxiliar. O próximo diagnóstico é identificar o caminho quente do líder com perfil por função ou syscall. [Evidências](capacity/README.md#janela-de-desativação-e-preparo-da-captura)

O c16 direto reproduziu o consumo dos líderes sem SBC. Com `-nostdin`, o maior SIPp ficou em 1,750% de uma CPU no direto e no Bridge. Ambos completaram as 46 chamadas e o Bridge confirmou 46 deletes sem resíduos. [Comparação](capacity/README.md#entrada-interativa-do-sipp-no-wsl2)

O c128 local completou 380/380 chamadas no direto e no Bridge com `-nostdin` a 10 CAPS. No Bridge, p99 SIP de 14,859 ms, p99 RTP interno de 0,287/0,283 ms e 380 deletes com resposta. O próximo degrau diagnóstico é c1250 com reserva, prazo e retenção de artefatos compatíveis. [Prova](capacity/README.md#c128-com-captura-simultânea-no-wsl2)

O c1250 local completou 1.902/1.902 a 10 CAPS no direto e no Bridge. O Bridge manteve 1.250 chamadas durante 60 s, confirmou todos os deletes, passou o bracket exploratório e não reproduziu a falha de drenagem. A auditoria verificou 543.202 pares de payload PCMA nas três amostras. [Evidências](capacity/README.md#diagnóstico-c1250-no-wsl2)

A repetição Bridge drenou novamente as 1.902 sessões, com p99 RTP interno de até 1,071 ms. A CPU RTPengine variou de 198,933% a 248,186% de uma CPU lógica com os mesmos binários e parâmetros. F é a próxima candidata P1 devido ao desempenho RTP na triagem e ao sinal exploratório de redução de CPU. O auditor exige seis pares completos, redução média de CPU de pelo menos 5% e IC95 bilateral inteiramente abaixo de zero para o delta. [Repetição c1250](capacity/README.md#repetição-com-a-mesma-configuração) · [Triagem P1](results/EXP-EPOLL-001-RYZEN.md)

O primeiro bloco ABBA c1000 WSL2 entre 32/1 e 16/16 fechou com 2/6 pares elegíveis. Cada braço confirmou 1.652 chamadas e DELETEs NG, com zero resíduos. Os deltas de CPU do RTPengine foram −11,61% e −7,63%, média de −9,62%, com p99 RTP interno de até 0,901 ms. F permanece INCONCLUSIVE. [Primeiro bloco ABBA](results/EXP-EPOLL-001-RYZEN.md#primeiro-bloco-abba)

O observador P1.2 passou no Debian local já ativo no WSL2. O teste cobriu a falha de ciclo de vida identificada na revisão e rejeitou o rascunho. O canário RTP verificou 160 pacotes PCMA por braço. Um poller de mídia e o cpoller registraram prontidão no braço observado, com cinco TIDs verificados e zero omissões. A comparação de sobrecarga e a triagem com carga aguardam a reserva da bancada. [Prova PCMA](profiling/epoll-observer/README.md#canário-pcma-bidirecional)

O terceiro par c1000 WSL2 foi elegível na repetição após corrigir a corrida do observador em `/proc`. F usou 198,729% de uma CPU ante 215,085% no controle, delta de −7,60%. Ambos confirmaram todos os DELETEs e deixaram zero resíduos. Há 3/6 pares e 1/3 blocos elegíveis. [Terceiro par](results/EXP-EPOLL-001-RYZEN.md#terceiro-par-ab)

O segundo bloco ABBA c1000 WSL2 registrou −9,64% de CPU do RTPengine. No quarto par, cada braço completou 1.652 chamadas e DELETEs NG a 10 CAPS e encerrou sem resíduos. Há 4/6 pares e 2/3 blocos elegíveis. F permanece INCONCLUSIVE até a conclusão do terceiro bloco. [Segundo bloco](results/EXP-EPOLL-001-RYZEN.md#segundo-bloco-abba)

A campanha F c1000 WSL2 encerrou com 6/6 pares elegíveis e NO_CONFIRMED_GAIN. O delta médio foi −2,40%, com IC95% [−33,51%, +28,71%]. Todos os braços drenaram e a auditoria conferiu 5.208.695 pares PCMA, com uma lacuna de entrada já registrada no par 2. O controle 32/1 permanece como referência. A próxima tarefa é medir a sobrecarga do observador epoll P1.2 com mídia e controle pareado. [Resultado](results/EXP-EPOLL-001-RYZEN.md#resultado-dos-seis-pares)

O bloco c128 de sobrecarga P1.2 no WSL2 passou com 1.920 chamadas e encerramentos correlacionados. O interpositor cobriu os 32 pollers. A CPU variou +7,06% e −5,16% entre os pares, com deriva de +8,18% entre os controles e deltas de p99 RTP de +0,004/−0,001 ms. A sobrecarga de CPU segue INCONCLUSIVE. A próxima verificação é o canário de tamanho 16 antes da matriz. [Bloco c128](profiling/epoll-observer/README.md#janela-de-30-s-no-debian-wsl2)

A triagem P1.2 c128 concluiu os cinco tamanhos. Os seis braços instrumentados completaram 2.880 chamadas e DELETEs por identidade, com zero resíduos e 337.662 pares PCMA verificados. O tamanho 16 foi atingido duas vezes e os demais limites não foram atingidos. A eficiência de CPU permanece inconclusiva. [Triagem c128](profiling/epoll-observer/README.md#triagem-dos-cinco-tamanhos-no-c128)

O braço observado c1000 com limite de 16 eventos passou com 1.652 chamadas, 1.652 DELETEs por identidade e zero resíduos. Houve 33.056 lotes cheios nos 32 pollers. O replay PCMA verificou 433.344 pares sem lacunas internas. A próxima evidência é a distribuição no braço observado com limite 128. [Canário c1000](profiling/epoll-observer/README.md#limite-de-16-eventos-em-c1000)

Os braços observados c1000 de limite 16 e 128 passaram com 1.652 chamadas e DELETEs por identidade cada. Registraram 33.056 e dois lotes cheios, respectivamente. O ABBA sem o observador foi iniciado para medir perturbação na CPU e cauda RTP sem a instrumentação de lotes. A topologia Windows expõe dois domínios L3 de 32 MiB, e o WSL2 expõe um domínio. A correspondência física das vCPUs segue pendente. [Comparação](profiling/epoll-observer/README.md#comparação-descritiva-dos-lotes-de-16-e-128-em-c1000)

P4 passou no braço funcional Bridge 4×1 no Debian WSL2. Quatro diálogos foram associados aos sets 43–46, com afinidade verificada dos daemons e pollers. A prova confirmou 400 pares PCMA em cada uma das seis direções sobreviventes após o primeiro DELETE, controles 403/404, zero descartes de captura e teardown vazio. A matriz de capacidade com concorrência equivalente segue pendente. [Prova 4×1](results/P4-BRIDGE-DUAL.md#resultado-no-debian-wsl2)

P4 confirmou quatro diálogos idênticos em 1×4, 2×2 e 4×1 no Debian WSL2. O replay verificou o inventário por set na sobreposição e após o primeiro DELETE, com mídia nova bidirecional nos três sobreviventes. Os três braços usam o mesmo perfil e os mesmos executáveis. O planejador confirmou 640 portas para o primeiro degrau c128 em cada topologia. A carga multi-instância ainda exige adaptar o executor e o observador NG. [Prova pareada](results/P4-BRIDGE-DUAL.md#quatro-diálogos-em-cada-topologia)

P1.2 fechou um bloco c1000 sem observador com quatro braços elegíveis. O limite 16 mediu −7,55% de CPU na média e p99 RTP +1,502 ms no par inverso, com deriva de −5,53% entre controles. A primeira tentativa do último controle parou por espaço antes da carga. A confirmação exige dois blocos adicionais. P4 qualificou o lifecycle funcional de quatro diálogos iguais e agora exige coleta por porta NG antes do c128 multi-instância. [ABBA](profiling/epoll-observer/README.md#resultado-do-primeiro-bloco-sem-observador)

O coletor P4 multiporta passou no Debian WSL2 com quatro daemons RTPengine, 24 datagramas NG conciliados e zero descartes. O replay da captura legada preservou o hash do relatório ABBA. As 75 regressões locais passaram. Próximo passo é integrar a coleta e a drenagem por daemon ao executor c128. [Evidência](network/README.md#observação-multiporta-do-protocolo-ng)

P4 qualificou o resumo de CPU e RSS por daemon no Debian WSL2. Cada porta NG teve cinco amostras e quatro deltas por PID e start_ticks. A soma de CPU dos quatro daemons coincidiu com o total e a regressão invalidou a troca de identidade durante a janela. [Telemetria](multi-instance/README.md#telemetria-por-daemon)

A segunda série c128 P4 passou em 1×4, 2×2 e 4×1 a 10 CAPS, com quatro shards iguais, reserva de 640 portas e um epoll de mídia por daemon na janela sustentada. Foram 1.440 chamadas, zero resíduos e 170.000 pares PCMA no diálogo esperado. As duas passagens em ordem fixa são exploratórias. Permanecem o controle nativo, oito CPUs e prova de capacidade. [Triagem c128](results/P4-BRIDGE-C128.md#repetição-com-topologia-sustentada)

O pré-flight RC.2 verificou as faixas planejadas em conjunto e preservou os limites históricos do launcher. No Debian WSL2, quatro ofertas G.729 em Reference ocuparam os 16 sockets de 31000–31015 e a quinta foi recusada. Optimized alocou dentro de 31016–31031 durante o esgotamento e Reference reutilizou seu pool após DELETE. A ativação em systemd, a política nftables efetiva e KERNEL/AUTO permanecem pendentes. [Prova RC.2](results/RC2-MEDIA-LAYOUT.md)

O controle nativo 2×2 passou a c128. Os quatro shards completaram 60 chamadas em cada socket com afinidade por diálogo. O 1×8 passou com oito shards e 480 chamadas. O 8×1 foi excluído por um SSRC sem par na borda da captura e a rodada 2×4 abortou com SIGBUS e erro de I/O. O Debian WSL encerrou e o restart falhou na etapa 2. A matrix de oito CPUs segue incompleta. [Resultados](results/P4-BRIDGE-NATIVE-AND-EIGHT.md)

O comparador offline RC.2 já confere um snapshot nftables contra a definição compartilhada com o renderizador IPv4. Fixtures aprovaram o perfil esperado, mantiveram o hash de revisão após variação dos contadores e recusaram perda de cobertura, alterações de hook e de peers. O gate systemd ainda requer captura viva, vínculo com a revisão e a invocação e teste de um peer aceito e outro recusado. [Snapshots RC.2](results/RC2-MEDIA-LAYOUT.md#comparação-de-snapshot-nftables)

O modo P4 de CANCEL e re-INVITE está integrado ao runner e passou nas fixtures offline. A auditoria exige duas pernas SIP, DELETE NG correlacionado antes do timeout, geração preservada da sessão sobrevivente, portas SDP no pool atribuído, áudio bidirecional e teardown. Os dois braços 2×2 e 4×1 aguardam a bancada Linux. [Protocolo P4](results/P4-BRIDGE-DUAL.md#cancel-e-re-invite)

Debian WSL2 voltou a iniciar após liberação do VHDX. O nftables 1.1.3 comprovou um peer permitido e outro recusado, com incremento unitário no contador e revisão estável. Duas partidas RC.2 em namespaces privados comprovaram argv, geração, biblioteca, socket NG e faixas históricas em userspace. O status de startup via systemd e o layout alternativo operacional continuam como gates próprios. [Evidência RC.2](results/RC2-MEDIA-LAYOUT.md#identidade-e-recursos-na-partida-histórica)

Os canários Linux de CANCEL inicial e re-INVITE passaram em 2×2 e 4×1. Os CLOSE de CANCEL receberam DELETE confirmado em 2,263–2,579 ms. Cada braço verificou 448 pacotes PCMA, RTCP e zero resíduos. O 4×1 foi repetido com buffer de captura de 8.192 KiB após um descarte na primeira passagem. [Ciclos SIP](results/P4-BRIDGE-DUAL.md#cancel-e-re-invite)

A série restaurada de oito vCPUs passou em 1×8, 2×4, 4×2 e 8×1 no degrau c128. Foram 1.920 chamadas a 10 CAPS, 5.760 operações NG, zero resíduos e 225.805 pares PCMA. Os 271 arquivos dos manifestos conferiram. A ordem fixa restringe a comparação a observações exploratórias. [Matriz restaurada](results/P4-BRIDGE-NATIVE-AND-EIGHT.md#matriz-completa-após-recuperação-do-debian)

P6 qualificou as seis permutações UDP a 12.800 datagramas/s em loopback, com 18/18 braços e 230.400 datagramas entregues. O estresse de 128.000 datagramas/s entregou 2.304.000 datagramas e reprovou 18/18 braços em cadência. Os sanitizadores da fixture e a regressão legada passaram. CPU por pacote, latência e continuidade RTP integrada permanecem pendentes. [Evidência P6](results/P6-PROTOTIPO.md#udp-com-oferta-controlada)

P6 instrumentou CPU de processo e latência por ordinal em UDP. O canário compartilhado conciliou 9.216 timestamps e teve cadência aprovada em 17/18 braços. QEMU concorrente impediu a série reservada. Os sanitizadores da fixture, duas negativas de arquivos e 195 regressões passaram. [Evidência P6](results/P6-PROTOTIPO.md#cpu-e-latência-do-udp-controlado)

P6 verificou a referência Bridge contra as fixtures originais de cada sentido. Foram 1.920 chamadas e 3.840 direções nos quatro replays P5, com 2.457.600 pares de quadros PCMA e zero divergências. Os relatórios legados conferiram e 200 regressões passaram. O fluxo RTP candidato continua pendente. [Referência RTP do Bridge](results/P6-PROTOTIPO.md#referência-rtp-do-bridge-por-origem)

As duas séries P6 a 12.800 datagramas/s conciliaram 921.600 amostras, com 17/18 braços de controle em cada série e zero blocos comparáveis. Na repetição houve QEMU concorrente. Em três dos quatro braços instrumentados reprovados, o atraso já ultrapassava o gate antes do primeiro sendmmsg do lote. [Medições e diagnóstico](results/P6-PROTOTIPO.md#cpu-e-latência-do-udp-controlado)

P6 passou no controle direto e no candidato com shards em relay externo com NG real, inclusive sob ASan/UBSan e TSan. Cada braço entregou 60 quadros PCMA, conciliou 248 registros no fio e preservou 12 quadros de B após DELETE de A. As sondas de A distinguiram a ausência de egresso do RTPengine do descarte pelo relay fechado. Replays e 202 regressões passaram. [Canário RTP do relay](results/P6-PROTOTIPO.md#canário-rtp-do-relay-externo-em-série-com-rtpengine)

P6 ativou a recepção opt-in dentro do RTPengine fixado. No NG real, cada modo entregou 60 quadros, incluindo 12 de B após DELETE de A. O trace conciliou dez lotes de seis e dez EAGAIN residuais na variante ligada. O Bridge SIP c10 com OpenSIPS completou 142 chamadas por braço e as 205 regressões passaram. Esse canário drenou o lote antes de DELETE. Sanitizadores nativos e capacidade seguem pendentes. [Recepção nativa em lote](results/P6-PROTOTIPO.md#recepção-em-lote-dentro-do-rtpengine)

P6 comprovou DELETE durante lote pendente e reproduziu cinco quadros antigos enviados ao novo destino na reoferta convencional. A revisão de mídia por chamada descartou esses cinco quadros na repetição, com 15 saltos PCMA conciliados e áudio novo bidirecional. A segunda chamada continuou durante os dois ensaios. O candidato sem barreira passou no NG, no Bridge SIP c10 ligado e desligado e nas 205 regressões. Os dois casos de ciclo de vida passaram em ASan/UBSan com a macro upstream `ASAN_BUILD`. A comparação de capacidade e desempenho segue pendente. [Ciclo de vida nativo](results/P6-PROTOTIPO.md#ciclo-de-vida-com-lote-pendente)

P6 qualificou a oferta a 12.800 datagramas/s em 54 braços e dois blocos comparáveis. Prazo, retorno da espera e início e fim do envio foram conciliados para 14.400 lotes. Os 36 braços instrumentados entregaram 460.800 datagramas e os 18 braços de controle entregaram outros 230.400. ASan/UBSan, TSan e 206 regressões passaram. [Cadência observada](results/P6-PROTOTIPO.md#cadência-observada-por-lote)

Bridge c128 com o RTPengine P6 passou funcionalmente em três braços, com 1.440 chamadas e 1.843.200 pares PCMA integrais. A detecção de QEMU antes do quarto braço encerrou o ABBA. Nenhum par ficou elegível para estimar ganho. [Bridge c128](results/P6-PROTOTIPO.md#bridge-c128-com-recepção-nativa)

O replay c128 conciliou 1.152.070 ingressos PCMA. A mediana entre quadros no enlace foi 20–22 µs e ficou perto de 20,5 ms na mesma tupla local. A parcela de intervalos de até 1 ms na mesma porta variou de 1,92% a 9,54% entre braços. O WSL expõe eventos tracefs de entrada e retorno de `recvmmsg`. Um novo QEMU ocupou a bancada antes da repetição do ABBA. [Cadência de ingresso por porta](results/P6-PROTOTIPO.md#cadência-de-ingresso-por-porta-local)

O canário NG validou o histograma tracefs nos threads do RTPengine. Ligado, dez retornos de seis e dez `EAGAIN` conferiram com strace. Desligado, houve zero chamadas. A repetição c128 reprovou o gate de fases SIPp no primeiro braço e QEMU impediu o segundo. [Histograma e registros](results/P6-PROTOTIPO.md#histograma-do-rtpengine-no-canário-ng)

O diagnóstico Bridge c128 aprovou 480 chamadas e 614.400 pares PCMA. O tracefs registrou 614.400 datagramas em 614.362 retornos positivos, dos quais 75 datagramas vieram em lotes com mais de um item. O braço instrumentado fica fora do ABBA. [Histograma c128](results/P6-PROTOTIPO.md#histograma-do-bridge-c128)

O par exploratório c128 sem observador passou com 960 chamadas e dois replays. A CPU por quadro foi de 28,18/28,93 µs com lote desligado/ligado. O QEMU apareceu 50,10 s após o NG final no braço ligado e impediu o par em ordem inversa. O bloco permanece sem pares elegíveis pelo critério de ocupação da execução inteira. [Par c128](results/P6-PROTOTIPO.md#par-c128-sem-observador)

O novo ABBA P6 c128 passou nos quatro braços e em 2/2 pares elegíveis, com 1.920 chamadas e 2.457.600 pares PCMA íntegros. Com lote ligado, o custo RTPengine por pacote NG aumentou 35,51% e 2,39% nas duas ordens. As 217 regressões passaram. O modo segue experimental nesse perfil. [Bloco ABBA completo](results/P6-PROTOTIPO.md#bloco-abba-c128-completo-sem-observador)
