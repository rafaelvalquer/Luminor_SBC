# OpenSIPS c350 na Hostinger

Oito arquivos do ensaio Luminor no commit 3364022 conferem com os manifestos. Foram registrados 18.382 tentativas, 532 estabelecimentos, 182 chamadas concluídas, 90.995 retransmissões de ingresso, 533 offers NG e 182 deletes. A diferença de 351 coincide com as sessões residuais observadas.

O último NG ocorreu às 21:25:29,813Z, aproximadamente 18 s após o primeiro DELETE. O primeiro aviso de b2bl-clean ocorreu às 21:27:53Z. Os avisos tardios podem refletir falta de progresso, sem estabelecer a causa. O prefixo B2B 473 concentrou tanto Luminor como Standard. Standard completou 18.365 chamadas, mas degradou com p99 de 924,874 ms e cinco sessões residuais. As offers NG em Luminor tiveram mediana de 0,267 ms e máximo de 49,396 ms.

O próximo ensaio deve identificar o papel de cada PID, medir filas UDP, tempos NG, steal, CPU e perfil dos workers durante a rampa e início do teardown, e observar a distribuição de buckets com SIP válido. A captura histórica não contém pilhas. A versão de código local mostra inserção em bucket e limpeza sob trava, cuja equivalência com os binários da campanha precisa ser confirmada. Os dois RTPengines estrangeiros no sampler histórico invalidam a atribuição de memória ao daemon da rodada.

O documento Luminor_SBC_Auditoria_Performance_2026-12-25.md não apareceu nas referências ou nos diretórios de pesquisa examinados. Este diagnóstico usa os arquivos brutos e a configuração versionada.

O upstream OpenSIPS 3.6.10 mantém a aquisição da trava no contrato de inserção de registros B2B. A equivalência funcional com os patches da campanha precisa ser verificada no manifesto da build. [OpenSIPS records.c](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/b2b_logic/records.c#L135)

A janela sustentada mostra steal médio de 4,113% no Luminor e 4,225% no Standard. A CPU do processo SIPp mais ocupado foi 2,863% e 14,742% de um núcleo. Esses valores médios não mostram saturação sustentada do gerador. O p99 de setup de 74,630 ms no Luminor é dos estabelecimentos observados e pode esconder a magnitude da falha. A CPU de 195,879% é atribuída aos processos OpenSIPS agrupados pelo sampler, e a CPU e RSS do RTPengine precisam de reanálise por identidade.

A reanálise de 1.800 amostras da janela Luminor identificou o RTPengine da rodada por PID 370923 e start_ticks 131485825. Os dois RTPengines alheios somaram 919,77 MiB em todas as amostras elegíveis. O pico RSS do SBC atribuído à rodada (esse RTPengine e os processos OpenSIPS) foi 261,36 MiB, frente a 1.181,13 MiB no agregado histórico. A média de CPU do RTPengine correto foi 3,680% de um núcleo, calculada pelo delta de ticks com HZ=100 e pelo relógio monotônico. Evidência bruta no commit 3364022.

## Repetição nativa com janela de 60 s

Na rodada hostinger-luminor-c350-w60-r1-853dabfc, foram feitas 1.002 tentativas, com 738 estabelecimentos, 388 chamadas concluídas e 3.065 retransmissões no ingresso. O RTPengine recebeu 739 offers, 738 answers e 388 deletes. O último offer chegou 73,809 s após o primeiro. Restaram 351 sessões NG, também observadas no ensaio histórico. O replay marcou STALL_SUSPECT aos 90,001 s e contou 261 tentativas durante o episódio de 75 a 105 s. O p99 SIP foi de 87,393 ms entre os estabelecimentos observados e o steal médio foi de 1,712%. A rodada foi FAIL. O rótulo automático de limite do gerador decorreu dos códigos de saída 1 dos dois SIPp e não estabelece a origem da falha.

Artefatos em `.work/hostinger-p2-20261225-222442`, origem `/tmp/luminor-codex-p2.LGQ1be`. Os hashes locais de result.json, sampler.jsonl e uac.csv conferiram com o manifesto remoto. A coleta de threads falhou antes da primeira janela por ausência de replay_stall.py no envio. O executor agora extrai os três módulos do observador de um pacote e verifica os imports antes de iniciar a carga. A repetição instrumentada usa `/tmp/luminor-codex-p2.pk28BR`. As 23 fixtures de replay e procfs passaram em Linux antes da rodada inicial.

A rodada instrumentada completou 1.002/1.002 chamadas e drenou todos os diálogos NG. O replay deu NO_STALL_OBSERVED em 135 amostras atribuídas e 1.002 tentativas verificadas. O p99 de setup foi de 20,923 ms. Os p99 de encaminhamento interno em RTP nas três amostras foram 55,940, 31,970 e 64,340 ms neste perfil de transcoding. Os hashes dos três binários, duas bibliotecas, compilador de rotas e configuração coincidem entre as duas rodadas.

As cinco coletas instrumentadas abrangeram oito processos OpenSIPS cada. Em cada janela, cinco apareciam em do_epoll_wait, dois em do_select e um em __do_sys_pause. Essas pilhas são do kernel durante uma execução sem stall. O arquivo threads.jsonl tem SHA-256 `75b672f41c4643c73ee88fd54d18df23b224ec8ec9815b339657091ab258758d`. A cópia local está em `.work/hostinger-p2-20261225-223028`. Os hashes de result.json, sampler.jsonl, uac.csv e logs OpenSIPS/RTPengine conferiram com o manifesto.

Na rodada com stall, a janela sustentada teve 2.115 erros de buffer de recepção UDP e 31.790 NoPorts no namespace. O reteste teve 0 e 10, respectivamente. O primeiro aumento de RcvbufErrors aparece aos 81 s, depois da interrupção de progresso identificada aos 75 s. A telemetria UDP agrega todos os sockets do namespace. A origem dos erros e o mecanismo do stall continuam em investigação.

O upstream 3.6.10 calcula o bucket usando as URIs To e From. A série de triagem mantém os endereços IP, o destino SIP, o codec, a taxa, o Contact e a configuração do SBC. Ela varia o usuário da URI From em INVITE, ACK e BYE. O plano inclui 1, 10, 1.024 e 100 identidades sequenciais e 100 permutadas com semente 25001. A série exige verificação dos buckets e das identidades realmente observados. [Hash da tabela](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/b2b_logic/logic.c#L2786-L2792) · [Injeção de campos no SIPp](https://github.com/SIPp/sipp/blob/master/docs/scenarios/inject_from_csv.rst)

Na rodada de controle da série P2.1, o PCAP confirmou 1.052 Call-IDs de ingresso e uma origem única, constante em INVITE, ACK e BYE. O log teve 632 offers em 632 chaves do bucket 473. Apenas 281 chamadas terminaram, com 351 sessões NG residuais e 3.850 retransmissões. O replay detectou falta de progresso entre 65,001 e 110 s, com alerta aos 81 s. O sampler atribuiu o OpenSIPS a 75,703% de um núcleo na janela sustentada e registrou steal de 1,510%.

Nas coletas de 70 e 90 s, dois filhos da raiz OpenSIPS, PIDs 399060 e 399061 com start_ticks 158913783, permaneceram em estado R. Ao longo desses 20 s, acumularam respectivamente 1.019 e 1.034 ticks de CPU, sem trocas voluntárias adicionais. Os outros seis estavam adormecidos nas duas coletas. Os dois processos executáveis não forneceram pilha do kernel. É evidência de atividade em CPU durante o stall, com a rotina e o papel dos processos ainda por identificar. O próximo perfil deve capturar pilhas simbolizadas de userspace e correlacionar o instante com progresso NG e as mensagens SIP anteriores à interrupção.

O controle P2.1 está no diretório `.work/p2-identities-20261225-223551/1-` do worktree perf-v3-opensips-identities. A função de análise verificou os hashes de result.json, capture.pcap, uac-callers.csv e rtpengine.log contra o manifesto. A coleta threads.jsonl tem SHA-256 `a36ad7b52dc60ea2f8ea6d63e4c25ce1c5662c31ea21f05bcc034cbb15ae3551`.

### Série concluída

As cinco rodadas tiveram 1.052 INVITEs únicos na captura de ingresso. A contagem e a ordem das origens conferiram com o CSV e o tag de cada diálogo, e as capturas SIP reportaram zero descartes do kernel. Os buckets são os observados no log completo de offers NG.

| Origens | Buckets | Chamadas concluídas | NG residual | p99 SIP (ms) | Steal médio | Resultado |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 1 | 281 | 351 | 16,852 | 1,510% | FAIL, stall suspeito aos 81 s |
| 10 | 10 | 181 | 351 | 596,200 | 1,260% | FAIL, stall suspeito aos 71 s |
| 1.024 | 725 | 1.052 | 0 | 161,190 | 3,120% | PASS do executor |
| 100 | 100 | 1.052 | 0 | 13,770 | 2,750% | PASS do executor |
| 100 permutadas | 100 | 1.052 | 0 | 2.390,254 | 5,798% | ENVIRONMENT_LIMITED |

O replay das rodadas de 100 e 1.024 origens retornou NO_STALL_OBSERVED. O caso de dez origens mostra que há stall mesmo com mais de um bucket. A triagem indica uma associação entre concentração das origens e o stall. Cada cenário tem uma rodada na série e a origem única também passou em um reteste de 60 s. A atribuição causal exige perfil durante o stall e repetição controlada. As amostras de p99 RTP interno ficaram de 29,060 a 63,478 ms nos quatro casos com steal abaixo de 5%. O caso permutado, limitado pelo ambiente, teve amostra de 1.295,657 ms. Esses valores não qualificam áudio nem capacidade.

## Perfil de userspace durante o stall

Na rodada de origem fixa com perf CPU-clock:u no namespace privado, 288/1.002 chamadas concluíram, 3.602 retransmissões ocorreram e 351 sessões NG ficaram abertas. O replay identificou ausência de progresso de +65,000 a +104,000 s, alerta aos +80,000 s. As amostras se estendem de +48,310 a +97,865 s, com 2.218 válidas e zero perdidas pelo perf.

Durante o trecho do stall coberto, as 1.081 amostras do PID 64 passaram por `ctx_search_tuple` no caminho `b2b_prescript_f → t_newtran → rtp_relay_reqin → b2bl_get_key`. As 1.052 amostras do PID 65 passaram por `_b2b_send_reply`. Uma amostra no PID 62 completa as 2.134 do trecho. Os dois caminhos persistentes apareceram a partir de +63,923 e +63,936 s. O leaf `__sched_yield` representa 95,04% das amostras da coleta inteira, compatível com tentativas de adquirir locks.

O código upstream mostra que `ctx_search_tuple` tenta adquirir o lock do bucket em b2bl_htable. O caminho observado no prescript chama a transação TM com o bucket de entidades retido. A criação da transação chama o relay com o hash lock do TM ainda adquirido. `_b2b_send_reply` adquire o lock do bucket da tabela de entidades server ou client. O sentido inverso é possível enquanto a lógica B2B processa uma resposta sob seu lock. A revisão independente sustenta a hipótese de inversão de locks. As pilhas do PID 65 terminam em `_b2b_send_reply` e a coleta de CPU não identifica quem possui cada bucket. [Aquisição B2BL](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/b2b_logic/b2b_logic.c#L1478-L1493) · [Prescript B2BE](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/b2b_entities/dlg.c#L1098-L1125) · [Aquisição B2BE](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/b2b_entities/dlg.c#L1695-L1737)

Os ELFs simbolizados tiveram Build IDs `97d0a581cb2881f1fe75a0ce05bee1d6f707b1ec` para b2b_logic.so e `5abb53ef927f81fad1b4105554bffdd9f023204d` para b2b_entities.so. O perfil original e os relatórios estão em `.work/hostinger-p2-perf-20261225-225403`. O SHA-256 de opensips-frames.txt é `74d22e973696345577f35c00dbc35278f708b542d321fbab7f150cd17e699fa1`.

A variante recovery já inclui prefetch do contexto de mídia antes do callback TM. O código conserva uma referência do diálogo enquanto libera o lock B2BE e revalida a identidade depois de readquiri-lo. Os cinco módulos do candidato de 25375d02 conferiram com o manifesto funcional local. Essa variante serve como próximo controle. Uma diferença de resultado entre os pacotes mede a variante completa, que inclui outras mudanças de ciclo de vida. [Patch existente](../../engines/opensips/patches/3.6.10-correlate-established-reinvite-cancel.patch) · [Ensaios funcionais](../../docs/development/media-codec-transitions.md)

O segundo perfil com 16 KiB de pilha coletou 2.937 amostras sem perdas no perf. O controle concluiu 184/1.002 chamadas, deixou 351 NG e o replay identificou stall entre +55,000 e +105,000 s. Os mesmos caminhos apareceram com os PIDs trocados. O unwind de _b2b_send_reply continuou sem o chamador, portanto a propriedade dos locks segue em aberto. A evidência está em `.work/hostinger-p2-perf-deep-20261225-230121`.

O primeiro ensaio recovery concluiu 1.002/1.002, com zero sessões residuais, p99 SIP de 13,301 ms, steal de 2,359% e NO_STALL_OBSERVED no replay. Base e candidata passaram pela verificação dos cinco hashes de módulos de 25375d02. O ensaio recovery fica em `.work/hostinger-p2-recovery-20261225-230600`. A primeira observação confirma execução do pacote e drenagem neste cenário. A incidência de stall será confrontada em três blocos ABBA, com ambos os braços Luminor e a mesma origem fixa.

### Resultado do ABBA recovery

As 12 rodadas foram concluídas. O replay apontou stall em dois controles, com 379 e 380 chamadas concluídas e 351 sessões residuais em cada um. Nenhuma rodada recovery gerou o alerta. Uma delas ficou DEGRADED pelo p99 SIP de 413,770 ms. Outra, limitada por steal, terminou com 1.001/1.002 chamadas e uma sessão residual.

Somente o primeiro bloco ficou elegível por inteiro, com zero stalls nos dois braços. O segundo perdeu uma rodada recovery por steal acima de 5% e cobertura de tentativas. O terceiro perdeu a última recovery e o último controle por steal de 7,500% e 5,820%. A mitigação continua INCONCLUSIVE sob o desenho pareado. Os resultados individuais mantêm a hipótese e justificam repetição em ambiente menos variável.

A primeira tentativa da rodada 11 parou na preparação por falta de espaço no tmpfs. A cópia do runtime foi substituída por cinco módulos privados e referências para os arquivos base conferidos. Foram liberadas sete cópias de runtime reconstruíveis, preservando artefatos e manifestos. As duas posições restantes foram retomadas após a pausa. Os brutos e o registro de exclusões ficam em `.work/hostinger-p2-recovery-abba-20261225-231134`.

## Encerramentos após perda de saúde do relay

O c1250 Bridge no Ryzen observou uma lacuna de 8,123 s nas requisições NG e 674 de 1.902 sessões sem pedido de delete registrado no log. O OpenSIPS concluiu BYE nas duas pernas durante e depois da lacuna. O callback rtp_relay_b2b_end faz uma tentativa de encerramento e descarta o contexto. As retransmissões NG tratam o comando corrente e o timer de saúde afeta comandos futuros. A janela registrada terminou antes de demonstrar reabilitação do nó para uma nova operação. O mecanismo inicial da interrupção NG permanece unresolved. [Cronologia c1250](capacity/README.md)

O replay de `audit_ng_drain.py` confere a cobertura do log com as contagens finais de oferta, resposta e remoção, e exige os mesmos Call-IDs entre pedidos e respostas de cada comando. A rodada com falha passou essa verificação com 1.228 deletes e 674 resíduos. A repetição instrumentada passou com 1.902 deletes e zero resíduos. A concordância por contagens sustenta a correlação da drenagem. A confirmação da identidade de uma sessão individual depende do inventário e do query no mesmo daemon.

As capturas P4 com os mesmos hashes de binário usam tags B2B literais from_tag e to_tag em chamadas distintas. A chave de diagnóstico deve usar Call-ID NG completo, daemon, set e geração da sessão. A comparação entre 1.902 respostas e 1.228 deletes gera candidatos de investigação, sem autorização nominativa para limpeza. O ensaio defensivo mínimo é uma fixture restrita com uma chamada terminada e uma chamada ativa no mesmo relay. O gate exige prova das duas pernas SIP encerradas, ausência confirmada por consulta no daemon original, mídia da chamada sobrevivente e uma segunda execução idempotente. Evite executar qualquer ação se a identidade ou a geração da sessão estiver ambígua.

A fixture de reconciliação simulada passou 9 controles, com um delete total do alvo, ausência confirmada no replay, sobrevivente preservada e 160 quadros PCMA simulados. A suíte multi-instance completa passou 26 testes. A operação atômica de comparação e exclusão integra apenas o backend mockado. A prova no fio depende de congelamento de admissão e posse demonstrada da geração antes de interagir com NG. [Fixture offline](multi-instance/NG_DEFERRED_CLEANUP.md)
