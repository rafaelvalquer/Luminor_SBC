# P6.1 · Correção do protótipo Fast Path

O protótipo usa bits distintos de hash para distribuir workers e selecionar slots. O controle AoS protege atualizações concorrentes e tem a mesma capacidade lógica agregada dos shards. Colisões são contabilizadas, os lotes respeitam 32 e a média considera lotes processados. A janela começa após verificar prontidão e afinidade.

A drenagem usa fases dos produtores até o receptor. O experimento distingue tráfego na janela, drenagem, datagramas inválidos, envios parciais e datagramas não observados. O payload sintético é verificado nos dois extremos. A detecção de sequência RTP por chamada depende do ensaio integrado.

GCC Debian 14.2.0-19 compilou fastpath.c com -Wall -Wextra -Werror. O teste focal passou com ASan e UBSan e o teste integrado no binário experimental passou. ThreadSanitizer iniciou após compilar o executável de teste sem PIE e passou nas invariantes concorrentes. O executável padrão do TSan havia falhado com unexpected memory mapping no contêiner. Os testes foram de unidade, sem carga de benchmark, na CPU lógica 0 fora das CPUs dedicadas à matriz. A revisão independente conferiu ownership, filas, cancelamento de CQEs e ordem de encerramento.

Ganho de performance permanece INCONCLUSIVE. Rodadas anteriores usam código, contadores e capacidade de tabela diferentes. Novas comparações dependem de benchmark real, com validação de sequência, qualidade na carga e ordem balanceada.

A fixture determinística adicional verifica duas pernas, wrap de sequência 65535→0 e colisão de sessão no mesmo shard. Os controles negativos cobrem duplicação, reordenação, perda na cauda, ausência de uma perna e corrupção. GCC no Windows e ASan/UBSan em Linux passaram. Na repetição ampliada, ThreadSanitizer abortou antes do teste com unexpected memory mapping mesmo no executável sem PIE. O PASS anterior permanece associado à versão anterior do teste. A sequência ainda precisa ser confirmada no tráfego real.

O reteste da fixture ampliada passou na primeira tentativa no Debian WSL2 de recuperação, kernel 6.6.87.2 e GCC 14.2.0-19, com `vm.mmap_rnd_bits=32`. O binário sem PIE rodou isolado da carga, com `TSAN_OPTIONS=halt_on_error=1`, e confirmou as invariantes com código 0 e stderr vazio. Os 11 arquivos conferiram. Artefatos em `E:/Luminor-SBC-evidence/P6-fastpath-tsan.EMVAM9Dr` e SHA-256 do manifesto `94edc975690fdb4eeb4d572b069589118fba0c7e28a53021b7f95cffb48ff819`.

## Pré-flight UDP

O comando `fastpath udp 3` com a build GCC `-O2`, em loopback no mesmo Debian WSL2, confirmou afinidade, inicialização de io_uring e nove braços completos de três segundos. O executor aceitou os datagramas sintéticos observados e contabilizou tráfego ausente nos dois extremos. A oferta variou entre 3.280.256 e 3.852.000 datagramas por braço. O replay das capturas P5 ocorreu em paralelo.

| Variante | Braços | Ingressos não observados | Egressos não observados |
| --- | ---: | ---: | ---: |
| naive | 3 | 1.471.992 | 193.165 |
| fastpath-mmsg | 3 | 770.176 | 755.678 |
| fastpath-uring | 3 | 364.381 | 376.218 |

As contagens por etapa somam os três braços de cada variante. Houve zero datagramas inválidos observados. A oferta variável e os datagramas ausentes tornam a comparação de desempenho inconclusiva. Artefatos em `E:/Luminor-SBC-evidence/P6-fastpath-udp-preflight.b5GOUuI4` e SHA-256 do manifesto `71084473347c6526dc69bffedc91a565819ba06fbd425a95e124a28cc448d658`.

## UDP com oferta controlada

O comando `fastpath udp-paced LOTES_POR_PRODUTOR PERIODO_US` roda as seis permutações de `naive`, `fastpath-mmsg` e `fastpath-uring`. Os quatro produtores enviam lotes de 32 com fases nominais de 0, ¼, ½ e ¾ do período. O relógio monotônico comum começa após a prontidão das threads. No modo io_uring, as solicitações iniciais de recepção são submetidas antes desse gate. A conclusão de cada chamada de envio deve ocorrer até ⅛ do período depois do horário planejado. São registrados os máximos por produtor.

Cada datagrama transporta um ordinal e o Call-ID esperado. O dispatcher e o receptor registram os ordinais em dois inventários de escritor único. O braço exige oferta, encaminhamento e recepção integrais, zero duplicatas, inválidos ou envios parciais, e recepção validada até um período após o fim nominal da oferta. O CSV distingue as recepções validadas durante a drenagem do tempo de encerramento, que inclui espera de polling e cancelamento de recepções. O comando `udp` preserva o payload e o cabeçalho históricos.

O limite de cadência se aplica aos lotes na origem. O ordinal permite detectar ausências e duplicatas e admite chegada fora de ordem. Para comparar custo e latência, faltam CPU ou ciclos por pacote, timestamps de entrega por ordinal e uma janela reservada. A prova de continuidade RTP por chamada e perna exige um canário integrado com mídia real.

No Debian WSL2, com GCC 14.2.0-19 e quatro produtores, os dois degraus nominais de um segundo tiveram entrega integral. O teste independente dos CSVs conferiu as seis permutações, os 36 vereditos e a contabilidade nos dois extremos.

| Comando | Oferta nominal (datagramas/s) | Braços aprovados | Datagramas entregues | Maior atraso de lote por braço (µs) | Limite (µs) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `fastpath udp-paced 100 10000` | 12.800 | 18/18 | 230.400 | 285,380–485,636 | 1.250 |
| `fastpath udp-paced 1000 1000` | 128.000 | 0/18 | 2.304.000 | 343,814–1.693,631 | 125 |

O degrau superior falhou apenas na cadência da origem. As duas séries somaram 2.534.400 datagramas entregues sem duplicatas, inválidos, descartes ou recepções validadas após a oferta. A taxa nominal descreve o gerador deste canário. O degrau de 128.000 datagramas/s permanece inelegível para comparar variantes.

A build otimizada com `-Wall -Wextra -Werror`, o autoteste, a recusa de período inválido, a execução `udp 1` e a fixture ampliada com ASan/UBSan passaram. A fixture verifica duplicatas nos dois inventários, ordem invertida aceita, Call-ID divergente, ordinal fora da faixa e limites dos argumentos. No TSan padrão, duas execuções abortaram por mapeamento incompatível e a terceira encerrou com SIGSEGV antes de produzir saída da fixture. A repetição com `setarch x86_64 -R` no processo da fixture passou com código 0 e stderr vazio.

Artefatos em `E:/Luminor-SBC-evidence/P6-udp-paced.OvJRWi4s`, manifesto `58758ad1141984a9b21e7999f51398cba3753e9921ce7ded47b443ab2023b1da`. Reteste TSan em `E:/Luminor-SBC-evidence/P6-fastpath-tsan.tYqieoXw`, manifesto `fdc7a09b53d21f200e76efef822c469958de02d85df6af36b1a013f78f1e5782`.

A revisão independente confirmou o inventário, a separação entre oferta e drenagem, o balanceamento e a preservação do caminho legado. Falhas fatais de socket e do receptor podem interromper a série com diagnóstico sem variante e repetição. O código de saída e o número de braços permitem detectar a execução incompleta. O próximo ensaio deve medir CPU e latência por ordinal no degrau de 12.800 datagramas/s, em janela reservada e com o mesmo inventário.

Quality First aprovou o contrato experimental e a revisão independente (QG1, QG9, QG10), os controles positivos e negativos do inventário (QG2), os sanitizadores da fixture (QG4, QG5), o vínculo dos sockets ao loopback (QG6) e a regressão legada mais 192 testes de laboratório (QG8). A prova SIP/RTP real e a comparação de desempenho seguem pendentes (QG3, QG7). A conciliação e as regressões foram preservadas em `verification.sha256`, SHA-256 `2b0076defeb55b0e97c7eca489538decf6c24b9c8665037a21ec81007f1ecdd4`.

## CPU e latência do UDP controlado

`fastpath udp-measure 100 10000 AMOSTRAS.csv` aplica os gates de inventário, cadência e drenagem do comando `udp-paced`. O arquivo de amostras é criado exclusivamente. Cada ordinal associa o instante monotônico imediatamente anterior ao primeiro `sendmmsg` do lote ao instante após validar o datagrama no receptor. A latência inclui a posição no lote, o caminho UDP e o processamento entre esses pontos.

O relógio `CLOCK_PROCESS_CPUTIME_ID` mede a CPU agregada do primeiro envio do produtor 0 até o receptor validar o último ordinal único. A medida inclui polling e instrumentação e pode incluir trabalho de encerramento dentro dessa janela. Os vetores de timestamps são alocados antes do gate e escritos em memória por seus respectivos proprietários. A emissão do CSV ocorre após os joins de cada braço. A bancada local usa tmpfs para os arquivos durante a medição.

O ensaio prevê um controle sem coleta por ordinal e dois blocos com as seis permutações. A auditoria confere os timestamps, o inventário, a ordem, a cobertura da amostragem de ocupação e os gates antes de calcular p50, p95 e p99 por braço. A CPU por datagrama usa o inventário entregue como denominador. As diferenças são pareadas dentro da mesma permutação, com `naive` como referência. Os datagramas de um lote compartilham o timestamp de envio e as repetições são os braços.

O canário funcional `fastpath udp-measure 4 20000 AMOSTRAS.csv` concluiu as seis permutações e conciliou 9.216 pares de timestamps monotônicos, sem ausências, duplicatas ou inversões. O controle com `udp-paced` entregou o mesmo inventário. Cada série aprovou a cadência em 17/18 braços. No braço instrumentado reprovado, o atraso máximo de um lote foi 2.669,908 µs frente ao limite de 2.500 µs. Houve QEMU concorrente, e a fila da série comparativa expirou com o ambiente ocupado. O relatório do canário contém somente a conciliação e os gates, sem comparação de CPU ou latência.

ASan/UBSan e TSan da fixture, o cabeçalho histórico, o autoteste e 195 regressões passaram. O executor recusou um arquivo de amostras existente e retornou erro ao escrever o resumo em um destino cheio. A revisão independente conferiu os timestamps, a janela de CPU, o ownership até os joins e a proteção dos arquivos de saída. O canário e a verificação estão em `E:/Luminor-SBC-evidence/P6-udp-measure.2HTwgipJ`, SHA-256 de `verification.sha256` `884c461f12eb77c4f7d9950a24eecfef0c03400ec155c47e00e5b48772104a2d`. A espera pela bancada está em `E:/Luminor-SBC-evidence/P6-udp-measure.rn0dmH02/queue.log`, SHA-256 `dfcf663668ed3a96f9f4b1479ef0943f6526e732e9e8eb7a5f58d0737a5c6d38`.

Na primeira janela reservada, os 36 braços instrumentados a 12.800 datagramas/s passaram e conciliaram 460.800 observações de latência. Os dois blocos tiveram 22 amostras de ocupação cada, sem processos concorrentes monitorados. O controle aprovou 17/18 braços. O primeiro `naive` atingiu 1.614,067 µs de atraso de lote, acima do limite de 1.250 µs. A política do ensaio excluiu os dois blocos da comparação. Evidência em `E:/Luminor-SBC-evidence/P6-udp-measure.A9k3o98n`, SHA-256 de `verification.sha256` `9d1db047f6448c556b6c011cc239da165631c43ad84719fc9a147f8162e39fdd`.

A repetição com a mesma carga confirmou outras 460.800 observações. O controle ficou em 17/18 braços, o primeiro bloco instrumentado em 18/18 e o segundo em 14/18. A sondagem detectou QEMU durante os dois blocos. Nos dois ensaios, zero dos quatro blocos ficaram elegíveis para comparar CPU e latência.

Para cada produtor, o diagnóstico subtraiu do timestamp de envio o primeiro timestamp desse produtor e os períodos nominais decorridos. O atraso residual positivo fornece um limite inferior para o atraso anterior ao primeiro `sendmmsg` do lote. Em três dos quatro braços reprovados do segundo bloco, esse limite foi de 1.449,773 a 3.995,121 µs, acima do gate de 1.250 µs. O quarto braço ficou com limite inferior de 1.119,878 µs e atraso de conclusão de 1.316,770 µs. A próxima medição da cadência deve separar o instante de retorno do sono do início e fim da submissão ao socket.

Evidência da repetição em `E:/Luminor-SBC-evidence/P6-udp-measure.v1rXt84j`, SHA-256 de `verification.sha256` `b0e98ac7809f33a3ddac88ca4f76c5f67b9c05a48008c39fcd3f3ed23d9a484b` e de `diagnosis.sha256` `70e473873cb739ab789b72a3041272a785a22a496629080be703ebace1b94d7a`. As 200 regressões passaram nas auditorias das duas séries UDP.

## Referência RTP do Bridge por origem

O verificador `audit_pcma_origin.py` lê o PCAP do SBC no braço veth ou o PCAP do TAP no braço VirtIO. Ele vincula as tuplas RTP de ingresso e egresso ao Call-ID e às direções negociadas no NG. A direção direta usa a fixture UAC e a reversa usa a UAS. Cada payload PT 8 de 160 bytes é comparado ao respectivo quadro da fixture finita, desde o primeiro quadro observado. Os gates de sequência, timestamp, SSRC, causalidade e drenagem continuam ativos.

No veth, o verificador usa as fixtures do tarball e confere o SHA-256 do resultado Bridge. No VirtIO, regenera os sinais sintéticos com o gerador do laboratório e exige os hashes do manifesto de insumos. Em ambos, confere a cobertura dos PCAPs RTP e NG. Para reproduzir, confira o manifesto do braço, extraia `trial.tar.gz` em um diretório novo, valide `manifest.sha256` e execute `python3 -B research/performance-lab-v3/network/audit_pcma_origin.py veth DIRETÓRIO_EXTRAÍDO` ou o mesmo comando com `virtio`.

Os tons de 440 Hz e 880 Hz repetem o padrão de payload a cada cinco quadros. A igualdade dos bytes comprova o conteúdo de áudio, em conjunto com os gates de continuidade e inventário. O canário candidato deve fixar o inventário de RTP na origem por diálogo e perna para verificar também a identidade esperada de sequência, timestamp e SSRC no fio.

O replay do bloco P5 passou nos quatro braços. Foram 1.920 diálogos e 3.840 direções, com 2.457.600 quadros no ingresso e no egresso. Todos os payloads coincidiram com a fixture do sentido negociado. O menor intervalo entre o último quadro e o pedido DELETE foi 63,394 ms. Os quatro relatórios legados de drenagem permaneceram idênticos e 200 regressões passaram. Os testes negativos cobrem alteração idêntica no ingresso e no egresso, ausência da cauda, fixture truncada ou trocada, plano vazio e contagem NG divergente.

Evidência em `E:/Luminor-SBC-evidence/P6-pcma-origin.g6iJHpLs`, SHA-256 do manifesto `f4b3c6240050f5b450f8ecd722010e16246170a53827c8172127f522222850bc`. A evidência estabelece a referência RTPengine. O canário do candidato precisa instrumentar o caminho ativo por diálogo e perna e demonstrar que uma chamada continua íntegra após o DELETE da outra.

## Canário RTP do relay externo em série com RTPengine

O `rtp-wire` do protótipo liga quatro sockets ao loopback. O RTPengine negocia as portas do relay por NG e cada perna aceita somente os dois peers configurados. O controle encaminha em linha. O candidato usa duas filas SPSC limitadas, `worker_for` e `shard_process`, com uma chamada em cada worker. Cada item copia o datagrama RTP completo. O worker verifica a geração sob o mesmo mutex usado para fechar a chamada e mantém essa proteção até o `sendto` não bloqueante. O comando de fechamento só responde após invalidar a geração. Um autoteste verifica o descarte de item com geração antiga e de item recebido após desativar a chamada.

O canário declara sequência, timestamp, SSRC e payload PCMA na origem. Em cada braço, os endpoints receberam 48 quadros com as duas chamadas ativas e 12 de B após o DELETE de A, com wrap de sequência e timestamp preservados. A sonda de cada perna de A chegou à antiga porta do RTPengine após `DELETE=ok` e `QUERY=Unknown call-id`, e teve zero egresso. Após fechar A no relay, as duas sondas seguintes ficaram no primeiro salto. As negativas de origem fora da lista de peers e de PCMA truncado também ficaram no primeiro salto. O NG confirmou a mesma geração, tags e tuplas de B, e terminou sem sessões.

Controle direto, candidato com shards, candidato sob ASan/UBSan e candidato sob TSan passaram. Cada captura teve 270 registros e zero descartes. O replay conciliou 248 registros RTP por braço com o inventário de saltos, incluindo as sondas. O candidato registrou 122 itens de fila por braço, sem overflow ou erro de envio. O tráfego antes de fechar A foi drenado no ensaio ao vivo. O ramo de geração antiga ficou coberto pelo autoteste. A primeira coleta usou captura com buffer e fechou antes de gravar os registros. A repetição usou modo imediato e rejeitou PCAP vazio, descarte e divergência da contagem de registros. O replay, o autoteste, o CSV legado e 202 regressões passaram.

Use o runtime RTPengine `12.5.1.31` com SHA-256 `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8`, com `--table=-1`. A partir da raiz do repositório, compile `fastpath.c` e execute a fixture em namespaces privados para cada modo:

```bash
gcc -std=c11 -O2 -Wall -Wextra -Werror -pthread \
  research/performance-lab-v2/rtp-fastpath/hybrid-dataplane/src/fastpath.c -o "$BIN"
outer=$(readlink /proc/self/ns/net)
unshare --user --map-root-user --net --pid --fork --kill-child --mount-proc \
  python3 -B research/performance-lab-v3/multi-instance/verify_p6_rtp_wire.py \
  --runtime "$RUNTIME" --relay "$BIN" --out "$OUTPUT" --mode sharded --outer-netns "$outer"
```

Os quatro PCAPs, o inventário por chamada e perna, os relatórios de NG, os contadores de fila e os replays estão em `E:/Luminor-SBC-evidence/P6-rtp-wire.fz73m5Cz`. SHA-256 de `manifest.sha256` `123fb55ec37a36e7f74e96b0555069a5c34a8d7f408262d27668bfc8197dc3d5` e de `verification.sha256` `812fb5d9fce1c3b53abd122a9bbf1fea15243983f1716091a55fc2eddb4b7cdf`.

Quality First cobriu isolamento e peers autorizados, ciclo de geração, ownership de fila, captura e regressões no escopo do relay externo. O ensaio usa NG real e verifica RTP bidirecional. A etapa seguinte cobre o caminho interno ao RTPengine.

## Cadência observada por lote

O CSV de `udp-measure` registra prazo, retorno da espera após preparar o lote, início e fim do helper de envio. O auditor confere a fase nominal dos quatro produtores, a ordem temporal por produtor, a identidade dos timestamps entre datagramas do mesmo lote e o máximo publicado no resumo. O retorno da espera pode incluir o atraso de preparo quando o prazo já passou. O fim do helper pode incluir vários `sendmmsg`.

A 12.800 datagramas/s, passaram os 18 braços do controle e os 36 braços dos dois blocos instrumentados. Foram 691.200 datagramas, dos quais 460.800 tiveram timestamps auditados de 14.400 lotes. Os retornos da espera chegaram a 232,80 e 281,03 µs após o prazo em cada bloco. A preparação entre o retorno e a chamada do helper atingiu 4,31 µs. O envio levou até 383,66 µs. Os dois blocos atenderam ao gate de 1.250 µs, com 22 amostras de ocupação por bloco e nenhum processo concorrente monitorado.

Nesse fluxo UDP sintético, a mediana do custo adicional de `fastpath-mmsg` foi 541 e 299 ns por datagrama nos dois blocos. A de `fastpath-uring` foi 1.653 e 1.899 ns. São medições do protótipo de relay. O custo do caminho nativo do RTPengine tem comparação própria. ASan/UBSan, TSan, controles de erro e 206 regressões passaram. Evidência em `E:/Luminor-SBC-evidence/P6-udp-measure.49xH3bo4`, SHA-256 de `verification.sha256` `db23515ea92acf3d45bf3c7049b8f550f2151938a89ae515635dded5f5da738c`.

## Recepção em lote dentro do RTPengine

O patch experimental `12.5.1.31-p6-recv-batch.patch` adiciona `--luminor-p6-recv-batch` ao callback epoll do RTPengine. O modo exige `--table=-1` e recusa io_uring, que já dispõe de recepção multishot na fonte upstream. A opção opera na entrada do socket, antes da classificação do datagrama. Cada item conserva a origem, o timestamp auxiliar e um buffer com o headroom padrão. O callback mantém o processamento serial e revalida o descritor da sessão sob o lock existente antes de entregar cada item. Se o descritor mudou, libera os buffers restantes. A interpretação de payload, a negociação, a criptografia e o egresso continuam no pipeline do daemon.

O número solicitado é o menor entre oito e o orçamento restante do callback, contado em datagramas. Um lote curto continua a drenagem até `EAGAIN`. Cada iteração toma uma referência de buffer sob o `g_autoptr` do caminho serial. O callback libera os buffers que ficaram no lote ao sair. O teste de encerramento drena as rajadas antes de DELETE. O descarte do sufixo de um lote em voo e a reoferta durante leitura precisam de ensaios separados.

A build opt-in usa a fonte `12.5.1.31` (GPLv3), com SHA-256 `c9f867e2211b34737621d029d187c6cddec030e36dddc5276d575a18b3221d4f`, os patches Debian/Luminor fixados no builder e `lab/build-p2-rtpengine-candidate.sh ARCHIVE OUTPUT --p6-recv-batch`. O resultado P6 foi compilado em um overlay privado do Debian 13.7, com binário SHA-256 `75082f53879e6d4f52e2100ef15c58135fd09e53bd2073ba3c5e6923e58cadf6`. O manifesto da build é `4355336f4d825897c765e6d52e7ba01f696834783cea58f076a751fd7081443a`. Artefatos em `E:/Luminor-SBC-evidence/P6-native-recv.3XwtKQOK`.

No canário NG, o mesmo binário passou ligado e desligado. Cada braço entregou 60 quadros PCMA com origem, sequência, timestamp, SSRC e payload esperados, incluindo 12 de B após DELETE de A. As duas sondas de A entraram na antiga porta após DELETE e ficaram sem egresso. Cada PCAP teve 146 registros, zero descartes e 122 saltos RTP conciliados. Com o orçamento de sete, o trace ligou os 60 quadros às quatro portas negociadas em dez `recvmmsg` com retorno seis. As dez tentativas residuais pediram um datagrama e retornaram `EAGAIN`. Desligado, o trace conciliou os 60 quadros via `recvmsg` e registrou zero chamadas `recvmmsg`. As ativações com tabela de kernel ou io_uring foram recusadas.

As primeiras tentativas revelaram a dependência de `libunwind` do strace, a necessidade de confirmar a pausa em cada thread rastreada e o descarte no buffer de captura durante as rajadas. A prova final usa a dependência isolada do pacote Debian e captura com buffer e snapshot dimensionados. Canário, capturas e traces em `E:/Luminor-SBC-evidence/P6-native-ng.jZlQapgw`, manifesto `0687fb7926e6ae14d879055f84c223cae4d8ffaad7b6a1e7a1b3b451412ac47d`.

O Bridge SIP usou OpenSIPS e o mesmo executável RTPengine nos dois braços c10, com quatro threads de polling, um epoll de mídia e 2 CAPS nominais. Com a opção desligada, 142 chamadas passaram e 59.876 pares PCMA foram conciliados na janela. Com a opção ligada, passaram 142 chamadas e 59.811 pares PCMA. Os PCAPs de cada braço conferiram com 143.272 e 143.098 datagramas por ponta, respectivamente. O executor confirmou o SHA-256 e o argv efetivos, incluindo a presença da opção somente no braço ligado. A primeira execução concluiu as chamadas e encontrou um chamador legado do gerador sem o novo campo. Após restaurar o valor padrão desse chamador, ambos os braços e as 205 regressões passaram.

PCAPs, relatórios do Bridge, identidade do executável e regressões em `E:/Luminor-SBC-evidence/P6-native-sip.uzjn9Pd6`, SHA-256 de `manifesto.sha256` `a86b197fdc9555a7c618e5060bea580f515f1e8845e7526059e44afefd96f924`. Os controles funcionais cobrem PCMA com NG e SIP reais. O recorte de ciclo de vida está registrado a seguir. A qualificação nativa com sanitizadores e os pares de CPU, latência e capacidade permanecem pendentes.

## Ciclo de vida com lote pendente

O controle usa o patch de `c5ca53a5` com uma barreira exclusiva de teste. A fixture concilia a porta negociada e o retorno de seis datagramas no trace. Processa o primeiro quadro e pausa o leitor com o lock de mídia liberado. O poller NG confirma o DELETE ou a reoferta antes de o leitor voltar ao lote. A captura em loopback usa as tuplas, sequência, timestamp, SSRC e payload das duas chamadas sintéticas.

DELETE passou com zero dos cinco quadros pendentes encaminhados e dois quadros de B entregues. Foram 11 saltos PCMA conciliados. A reoferta conservou as portas locais de A e mudou o endpoint remoto. A captura conciliou 20 saltos, incluindo os cinco quadros pendentes enviados ao novo endpoint, e o gate reprovou. A chamada B preservou identidade e mídia. O manifesto da build de controle em `E:/Luminor-SBC-evidence/P6-native-recv.vzTdnrU9` tem SHA-256 `326c28593524cd43ac3f18086cbd919e45c40d0450080c118929d929dc370a70`. O manifesto dos ensaios em `E:/Luminor-SBC-evidence/P6-native-lifecycle.8ek41q1J` tem SHA-256 `dba7e7fa81d0b8a452f0d0b6f9ed3aa2b5101e84b36e84e3df411b15c60ed6f2`.

A build com ASan/UBSan compilou em `E:/Luminor-SBC-evidence/P6-native-recv.SBiONZjt`. As duas tentativas de execução, em `P6-native-lifecycle.BgQkm2Hp` e `P6-native-lifecycle.vLWYN5QX`, falharam com SIGSEGV antes da prontidão NG. Essas execuções registram a falha de inicialização e deixam em aberto a qualificação do candidato nativo com sanitizadores.

A correção registra uma revisão por chamada sob o lock usado para aplicar a oferta ou resposta convencional. O refill captura a revisão sob leitura e `stream_packet` confirma o valor sob o lock que protege a seleção do destino. O callback continua a drenar o socket e libera cada buffer descartado pelo caminho existente. Streams com jitter buffer entram no caminho serial para novas leituras. O escopo dessa prova é a oferta e resposta convencionais e os datagramas já retirados pelo `recvmmsg`. As transições de codec adiado, assinaturas, ICE, aprendizado de endpoint e datagramas ainda no socket têm cobertura própria pendente.

Para reproduzir, compile a fonte fixada com `lab/build-p2-rtpengine-candidate.sh ARCHIVE OUTPUT --p6-lifecycle-baseline` para o controle e `--p6-lifecycle-test` para a correção. O executor arquivado como `run-p6-native-lifecycle.sh` em cada manifesto invoca `verify_recv_lifecycle.py` em um namespace novo para cada caso e atesta os hashes da build, do tracer, das bibliotecas e do driver.

Na build corrigida com barreira, DELETE e reoferta passaram. A reoferta conciliou 15 saltos PCMA e descartou os cinco quadros pendentes. O áudio novo passou nas duas direções de A e a chamada B continuou com a mesma identidade. O daemon encerrou sem sessões ou socket NG residual nos dois casos. Artefatos em `E:/Luminor-SBC-evidence/P6-native-lifecycle.fSBRpCcL`, manifesto SHA-256 `88d7a91a5d9375b5727a1f3eaa1d0596525e907d04a0e8d7240a951b8370e8e8`. O canário NG ligado e desligado e as duas recusas de configuração também passaram na build instrumentada. Artefatos em `E:/Luminor-SBC-evidence/P6-native-ng.6AViwBV1`, manifesto SHA-256 `5c37dafd7114cbc3f3528092ada9067a59b00a9c7cd4f38c5fa5ca430d9072c4`.

O executável corrigido sem barreira repetiu o canário NG ligado e desligado e as duas recusas de configuração. O manifesto NG em `E:/Luminor-SBC-evidence/P6-native-ng.EqmtbAJ4` tem SHA-256 `bea5cf38fd1febbc4e0ea0ce99da4a98a0b15fc5aea43fba56942175df2f3d97`. No Bridge c10 com 2 CAPS nominais ocorreram 142 chamadas por braço, com 59.890 pares PCMA desligado e 59.826 ligado. O executor confirmou o mesmo binário SHA-256 `0a02fa75827b4ee926fbe13917c7f76eb2c1aa66ce5be0c65e1e16d927a17c82` e as opções dos dois braços. As 205 regressões passaram. Evidências em `E:/Luminor-SBC-evidence/P6-native-sip.fVj003d0`, manifesto SHA-256 `fefe974514b970e3f757023452c23d0d79219e6224c60691ab5e5a282e165d33`. O Bridge c10 confirma funcionamento nesse patamar de carga.

O SIGSEGV anterior à prontidão foi reproduzido em `--version` e também em uma build sem PIE. A fonte fixada desvia dos resolvers IFUNC e da rotina padrão de cancelamento de threads quando `ASAN_BUILD` está ativa. Com essa macro na build `--p6-lifecycle-sanitize`, DELETE e reoferta convencional passaram com ASan e UBSan, sem diagnóstico nos logs. A detecção de vazamentos estava desligada. Os dois casos conciliaram novamente 11 e 15 saltos PCMA. A build está em `E:/Luminor-SBC-evidence/P6-native-recv.NNplBG3l`, manifesto SHA-256 `82797087079178636e3c0239039c03dc3b1d05fe5c30f389a5cfc9c1e2e74d95`. Os resultados estão em `E:/Luminor-SBC-evidence/P6-native-lifecycle.YKGUeaUh`, manifesto SHA-256 `ac914d598e13e0abb6fddd8f722bc597ba0b261330f4750131fb62ef94422452`.

## Bridge c128 com recepção nativa

O Bridge usou veth privado, quatro shards, PCMA bidirecional e drenagem antes do DELETE. O plano ABBA alternou a opção de lote no mesmo RTPengine. A carga nominal foi 10 CAPS e 128 chamadas simultâneas. Cada braço concluído verificou 480 chamadas e 614.400 pares PCMA integrais.

| Braço | CAPS observados | SIP p99 (ms) | RTP p99 (ms) | Jitter máximo por fluxo (ms) | CPU RTPengine (% de um núcleo) | Pico RSS SBC (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 desligado | 9,9333 | 1,779 | 0,074 | 5,148 | 35,719 | 123,64 |
| 2 ligado | 9,9333 | 2,001 | 0,075 | 12,589 | 36,828 | 131,89 |
| 3 ligado | 9,9667 | 1,941 | 0,076 | 4,719 | 38,448 | 132,89 |

A amostragem registrou processos concorrentes no primeiro braço e perto do fim do terceiro. O pré-teste encontrou QEMU ativo e encerrou a série antes do quarto braço. A série fica incompleta e os dois pares são inelegíveis para estimar ganho de CPU ou latência. Os três replays reproduziram as auditorias originais. Arquivos e logs de ocupação em `E:/Luminor-SBC-evidence/P6-native-c128-ABBA.f9itmak3`, SHA-256 de `verification.sha256` `2912576a2622aa5011a3ee7262099485cfa79fdeb7decc11c82f1a597061a6bf`.

### Cadência de ingresso por porta local

O replay dos três PCAPs conciliou 1.152.070 quadros de ingresso na janela publicada do Bridge. Em cada braço, havia 854 tuplas locais de destino ao longo dos 30 segundos. Os intervalos agregados no enlace tiveram mediana de 20–22 µs. Agrupando por endereço e porta UDP do RTPengine, a mediana ficou em 20,481–20,485 ms.

| Braço | Intervalos na mesma tupla | Até 100 µs | Até 1 ms | p95 na mesma tupla |
| --- | ---: | ---: | ---: | ---: |
| 1 desligado | 383.173 | 67 | 8.458 | 20,855 ms |
| 2 ligado | 383.164 | 631 | 36.562 | 40,532 ms |
| 3 ligado | 383.171 | 59 | 7.348 | 20,816 ms |

Todos os intervalos de até 1 ms ocorreram entre quadros adjacentes da mesma origem e SSRC, com incremento de sequência de um e de timestamp de 160. A frequência desses intervalos variou de 1,92% a 9,54% entre braços. A ligeira variação no volume total coexistiu com uma variação maior na cadência por porta. O próximo bloco deve registrar os dois aspectos. O PCAP mede chegadas no enlace. A distribuição de retornos de `recvmmsg` exige observação do leitor ou das syscalls.

O auditor lê o PCAP completo, atesta os contadores de ingresso por sentido e usa a janela de 30 segundos da auditoria Bridge. A revisão independente alinhou o limite final da janela com a análise RTP de referência. O replay retornou os mesmos três JSONs após o ajuste. O executor offline e os resultados estão em `E:/Luminor-SBC-evidence/P6-socket-cadence.P8Et85fo`, SHA-256 de `manifest.sha256` `9855dc1edf97d9b4e293a7f23bcefb705faaaa030763ac26500305cfd352a10b`.

Uma montagem somente leitura de tracefs confirmou que o Linux `6.6.87.2-microsoft-standard-WSL2` expõe `sys_enter_recvmmsg` com FD e `vlen` e `sys_exit_recvmmsg` com retorno e TID, ambos com interface `hist`. A sonda comprova disponibilidade dos eventos. O diagnóstico deve validar separadamente a filtragem por identidade dos threads do RTPengine e a concordância com o canário de retornos conhecidos. A sonda está em `E:/Luminor-SBC-evidence/P6-recvmmsg-tracefs.gWmdxAkT`.

Um canário em socket Unix confirmou a contagem na instância privada. O filtro com o TID local do WSL registrou zero eventos. O helper já usado na pesquisa mapeou o TID local para o TID do kernel pelo tracepoint de entrada. Com esse mapeamento, o histograma de saída registrou um retorno de dois datagramas, um `-EAGAIN` e zero descartes. A calibração cobre um processo próprio com um thread. O canário NG deve confirmar o mapeamento dos threads do RTPengine e a correlação com seus lotes reais. Evidência em `E:/Luminor-SBC-evidence/P6-recvmmsg-hist.NkavIQqX`, SHA-256 de `manifest.sha256` `5f15e01a55c7ed34dd05e868267324bdc5f445b86b9f139ba1fe0ffeb609d61e`.

### Histograma do RTPengine no canário NG

Em dois namespaces de rede privados, a calibração mapeou todos os threads do RTPengine para os TIDs do kernel antes de criar as chamadas. Sob `strace`, a primeira tentativa parou na confirmação baseada em `/proc`. A repetição confirmou a parada com os marcadores de SIGSTOP dos threads rastreados e preservou a checagem de identidade antes e depois da coleta.

Com o lote ligado, tracefs e strace concordaram em dez retornos de seis datagramas e dez `-EAGAIN`. O tracefs registrou zero descartes. Com o lote desligado, os dois observadores registraram zero chamadas `recvmmsg`. Cada braço entregou 60 quadros PCMA, confirmou o teardown e terminou sem sessão residual. O histograma tracefs agrega os TIDs. A associação das quatro portas ao PCMA vem do strace e do PCAP. O canário habitual, executado sem tracefs, passou com lote ligado e desligado e repetiu as duas recusas de configuração. As 206 regressões também passaram.

Evidências em `E:/Luminor-SBC-evidence/P6-native-tracefs-ng.SlY6Q2oS`, SHA-256 de `verification.sha256` `706609928e4d53bf41e23ee3d1916b5aaff102da47949937210641e2a3fd2e82`. O canário sem tracefs está em `E:/Luminor-SBC-evidence/P6-native-ng.zJgMluC0`.

A nova tentativa ABBA c128 não produziu par elegível. O primeiro braço encerrou o gerador, mas o auditor reprovou o escalonamento das quatro origens SIPp, com fases observadas de 0,000, 0,102, 72,151 e 172,712 ms. O pré-teste do segundo braço encontrou QEMU e encerrou o bloco. O arquivo do primeiro braço conferiu com o manifesto. Evidências em `E:/Luminor-SBC-evidence/P6-native-c128-ABBA.Ve9Jy4wJ`, SHA-256 de `verification.sha256` `fcec3c3b39d3988db7b4b76c620871a190f4d54eb98c7f0a9b96b1352425544f`.

### Histograma do Bridge c128

Um braço diagnóstico com tracefs passou a 10 CAPS nominais, com 480 chamadas, 614.400 pares PCMA integrais e 24 threads do RTPengine mapeados. A calibração ocorreu antes do tráfego SIPp e a leitura após a confirmação de inventário NG vazio. O contador cobre oferta, janela sustentada e drenagem. Foram 614.325 retornos de um datagrama, 36 retornos de dois e um retorno de três. Houve 614.361 retornos `-EAGAIN` e zero descartes no histograma.

Os 614.362 retornos positivos somaram 614.400 datagramas, a mesma contagem de PCMA encaminhada na captura. O histograma é agregado por TID e a concordância é de inventário. Apenas 75 datagramas (0,0122%) vieram em lotes de mais de um, poupando 38 chamadas de recepção bem-sucedidas em relação a uma chamada por datagrama. A média foi 1,000062 datagrama por retorno positivo nesse perfil. A medição indica pouco espaço para amortizar a recepção nesse c128. O resultado instrumentado fica fora da comparação de CPU e latência.

O arquivo Bridge, a identidade dos TIDs, o histograma bruto, seu replay e as 206 regressões aprovadas estão em `E:/Luminor-SBC-evidence/P6-native-c128-tracefs.5gOi8WRW`, SHA-256 de `verification.sha256` `8a47221e820dda30ca160380054a8639c9afe80b19ca91566bda54451fe678bf`.

### Par c128 sem observador

Em nova execução ABBA, os dois primeiros braços passaram com 480 chamadas cada e 614.400 pares PCMA íntegros por braço. Os replays reproduziram as auditorias. Ambos observaram 9,9333 CAPS. A janela sustentada conciliou 384.017 quadros com lote desligado e 384.028 com lote ligado. Na mesma tupla RTP local, 2,22% e 1,98% dos intervalos de ingresso ficaram em até 1 ms.

O lote desligado observou 36,069% de um núcleo e 28,18 µs de CPU por quadro PCMA encaminhado na janela. Ligado, observou 37,035% e 28,93 µs, respectivamente. A diferença observada foi +0,75 µs por quadro (+2,68%). O RTP p99 foi 0,076 ms desligado e 0,075 ms ligado. Esse par fornece uma observação exploratória.

O QEMU apareceu 50,10 s depois da resposta NG final do segundo braço, durante a etapa posterior às chamadas. Cada intervalo entre primeira oferta e última confirmação NG teve 62 amostras de ocupação sem concorrência monitorada. A regra de elegibilidade do ensaio original cobre a execução inteira e excluiu o primeiro par. O pré-teste detectou QEMU antes do terceiro braço e impediu o par em ordem inversa. O bloco continua incompleto e o resultado sustenta manter o lote experimental nesse perfil.

Arquivos, replays de cadência e conciliação da envoltória NG em `E:/Luminor-SBC-evidence/P6-native-c128-ABBA.K101NOhp`, SHA-256 de `ng-occupancy.sha256` `923cb929855e26b146e9a7fa0600e608bd3cdda6eb98834051662b14afb48f70`.

### Bloco ABBA c128 completo sem observador

Sobre `8b7857d7`, a primeira tentativa encerrou antes de gerar tráfego porque a chamada externa adquiriu a mesma trava que o runner veth usa. O incidente ficou preservado em `E:/Luminor-SBC-evidence/P6-native-c128-ABBA.OE4jLsXU`. A repetição usou as travas nativas, o mesmo binário RTPengine nos quatro braços, quatro shards, PCMA bidirecional e drenagem antes do DELETE. Os argv efetivos confirmaram que o lote foi a opção alternada, sem tracefs. Os quatro braços verificaram 480 chamadas e 614.400 pares PCMA integrais cada. As duas ordens passaram nos gates de equivalência e ocupação.

| Braço | CPU RTPengine/pacote NG | p99 SIP | p99 RTP | Jitter máximo | RSS SBC |
| --- | ---: | ---: | ---: | ---: | ---: |
| Desligado 1 | 23,298 µs | 1,664 ms | 0,220 ms | 11,728 ms | 123,64 MiB |
| Ligado 2 | 31,570 µs | 1,744 ms | 0,083 ms | 5,133 ms | 131,89 MiB |
| Ligado 3 | 30,951 µs | 1,959 ms | 0,079 ms | 6,042 ms | 131,39 MiB |
| Desligado 4 | 30,229 µs | 2,227 ms | 0,078 ms | 5,524 ms | 125,64 MiB |

Os quatro braços observaram 9,9333 CAPS. O replay usou 29 s de CPU e contadores NG alinhados em cada braço. Ligar o lote aumentou a CPU RTPengine por pacote em 35,51% no primeiro par e 2,39% na ordem inversa. A contagem por quadros pareados no PCAP confirmou a direção do efeito nos dois pares. O primeiro par também variou de 7,06% para 2,04% nos intervalos de até 1 ms na mesma tupla RTP local. A magnitude do custo e o efeito sobre o jitter variaram entre as ordens. Os dados sustentam manter o modo experimental no perfil Bridge c128 PCMA. Qualquer nova confirmação do candidato deve partir de uma oferta que demonstre rajadas na mesma tupla e testar a mídia com o mesmo controle de integridade.

Os quatro replays, os relatórios de cadência e o alinhamento CPU/NG estão em `E:/Luminor-SBC-evidence/P6-native-c128-ABBA.Bv2WHCYC`. SHA-256 de `verification.sha256` `2be20827620b47164bb3ab7ac8ab4f3f9030234e315344c9dc033dda28f13908` e de `ng-occupancy.sha256` `5fd912f28d9f8ab8748785338300edc334508edd5b019f5214be86c30dfe31e0`. As 217 regressões passaram.
