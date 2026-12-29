# Transições de codec e quota efetiva

O ensaio de caracterização usa RTPengine 12.5.1.31 lab25.2 com `max-codec-transcoding-sessions=1`. O tráfego RTP passa por sockets separados do chamador e do destino. Cada cenário confere SDP, IP e porta de origem dos pacotes, payload RTP recebido, sequências, estado NG de cada perna e limpeza da lista de chamadas.

| Etapa | Resultado observado no contêiner Debian 13.7 |
| --- | --- |
| Oferta e resposta PCMA | PT8 nas duas pontas, dez pacotes recebidos em cada ponta e flag `transcoding` desativada nas duas pernas |
| Nova oferta PCMA com pedido explícito de PCMU | PT8 no chamador e PT0 no destino, dez pacotes em cada ponta e flag ativa nas duas pernas |
| Nova oferta e resposta PCMA | PT8 e dez pacotes por ponta. A flag foi desativada nas duas pernas, mas outro Call-ID recebeu `load limit` |
| Oferta PCMA e resposta de bancada PCMU, sem pedido explícito de conversão | O daemon entregou PCMA ao chamador e PCMU ao destino, dez pacotes por ponta e flag ativa nas duas pernas. Um segundo Call-ID solicitou PCMU explicitamente e foi admitido. A consulta mostrou duas chamadas com transcoding efetivo simultâneo |

A última etapa caracteriza o comportamento do controle NG diante de uma resposta PCMU a uma oferta que continha apenas PCMA. A validade dessa negociação no fluxo SIP continua sujeita à política de SDP do B2BUA. A bancada comprova a diferença entre pedido explícito e recurso acionado no daemon.

A alteração para quota efetiva precisa adquirir a capacidade antes de publicar uma mudança de mídia. No código fixado, `codecs_offer` e `codecs_answer` atualizam as listas e os manipuladores em `monologue_offer_answer`, sob o lock da chamada. A flag por perna é atualizada depois dessa mutação. Usar a flag para recusar após o retorno deixaria estado parcial em uma renegociação negada.

Uma implementação deve preparar a decisão de codec em memória temporária, validar a reserva necessária, aplicar alterações e confirmar ou desfazer a reserva conforme o resultado. A atualização deve preservar a mídia anterior em caso de erro e distinguir a negociação em curso da mídia confirmada. Uma resposta SDP provisória e um fork ainda podem exigir a reserva mesmo quando outra perna aparece em bridge. A devolução por mudança de codec exige ausência de conversões ativas e de negociações pendentes que precisem da vaga. O controle de DSP por codec continua sujeito à medição de custos reproduzíveis.

### Revisão prévia da reserva por recurso

A revisão independente identificou `call_get_mono_dialogue` como uma fronteira anterior à negociação de codecs. A resolução do diálogo já pode criar ramos, associar tags e desconfirmar fluxos de mídia. O planejamento e a recusa por quota precisam ocorrer antes disso, sob o `master_lock` de escrita para chamadas existentes. O plano temporário deve possuir seus dados. `__codec_store_populate` modifica payload type, ptime e flags no store recebido e transfere a propriedade de `codec_opts`. Executar duas vezes a negociação atual com os mesmos objetos compromete a decisão e o ownership. [Fluxo NG fixado](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call_interfaces.c) · [Implementação de codecs fixada](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/codec.c)

O contador nativo `max-sessions` serve como referência por daemon. Em 12.5.1.31, a verificação de capacidade e a inserção no hash de chamadas usam regiões críticas distintas. Uma quota estrita requer decisão e aquisição na mesma operação. Os contadores NG confirmaram mídia nas quatro direções G.711/G.729 e destruição dos handlers. A prova de admissão deve medir também as reservas pendentes e o resultado observado sob concorrência. [Código do contador e da inserção](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call.c#L3845-L3865) · [Conversões medidas](../installation/transcoding-rc2.md#conversão-entre-g711-e-g729)

Os gates QG1–QG5, QG7–QG10 aplicam-se ao futuro diff do daemon. O caso de aceitação mantém uma chamada em conversão e outra em bridge com quota unitária. A renegociação em disputa deve preservar as duas pernas da bridge e os seus pacotes RTP após recusa. Após liberar a vaga, a nova tentativa deve completar. A revisão de erros também deve cobrir falha de alocação de portas, de reescrita SDP, CANCEL e timeout. O percurso de autorização e as fronteiras NG devem ser reavaliados no QG6 se a configuração expuser novas opções.

### Seleção do payload de destino

O patch `12.5.1.31-select-sink-payload.patch` extrai a escolha do payload de destino para um seletor que opera sobre os stores de codecs já normalizados. A rotina de atualização de handlers usa esse seletor sob o lock de escrita da chamada. O resultado é emprestado do store de origem ou de destino. O seletor preserva a ordem entre compatibilidade pelo PT, remapeamento, assimetria, preferência explícita e tratamento de telephone-event em modo PCM. A normalização de `ptime`, a criação dos handlers e a eventual troca de destino pelo player continuam em suas posições anteriores.

A revisão independente conferiu a equivalência, o lifetime dos ponteiros e a ausência de alocações ou locks novos. A versão upstream 26.0.1.30 acrescenta preferência ponderada e ainda faz a seleção dentro da atualização mutável dos handlers. Reavalie o patch na próxima atualização do RTPengine e retire-o quando a seleção equivalente puder ser reutilizada a partir de dados temporários no fluxo de admissão. [Seleção upstream fixada](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/codec.c#L1210-L1248) · [Implementação mais recente avaliada](https://github.com/sipwise/rtpengine/blob/mr26.0.1.30/daemon/codec.c#L1451-L1487)

O builder conferiu a fonte Debian fixada de licença GPLv3 e compilou o daemon com o ambiente Debian amd64 que tinha `12.5.1.31-1+deb13u1` instalado. O binário candidato tem SHA-256 `463cc008fc2ff2ce3e3c77ad38b48e9582afa7a2b0319f10ac1f2eb8d7b8171a`. A build reportou um aviso preexistente no tipo do argumento de `curl_easy_setopt` em `call.c`. Rode `lab/build-p2-rtpengine-candidate.sh` e monte o binário candidato somente no contêiner de teste para repetir as chamadas. [Fonte original Debian](https://deb.debian.org/debian/pool/main/r/rtpengine/)

As quatro chamadas Standard e Optimized PCMA/PCMU ↔ G.729 passaram no runner `lab/verify-rc2-g729-accounting.sh`. A comparação com a prova anterior usou os arquivos `received.g711` e `received.g729` e confirmou bytes idênticos nas duas pontas em todos os casos. O runner P0 PCMA com `LUMINOR_LAB_P2_DTMF=probe-strip` e `LUMINOR_LAB_P2_STRICT_PAYLOADS=1` entregou 200 pacotes e 20 janelas de tom por ponta. Os eventos DTMF de teste foram emitidos e filtrados nas duas direções, com confirmação NG na oferta e na resposta. A prova cobre a extração do seletor. A preparação temporária do plano completo, incluindo decisões de DSP e a aplicação após reservar capacidade, continua pendente.

| Captura privada em `.worktrees` | SHA-256 |
| --- | --- |
| `rc2-private-artifact/selector-PCMA/reference/call.pcap` | `2565f6ff383eb7fde5851cd54ebf4500e0d6b8e15c8a758e936978918e128a78` |
| `rc2-private-artifact/selector-PCMA/optimized/call.pcap` | `2d96e957cd89367f5310e184751a6a8de82f8e920c5863b988cca34d5763a731` |
| `rc2-private-artifact/selector-PCMU/reference/call.pcap` | `677bebb33e07dd6027cdba7d313f31fa6d72d8a075cdf229a4cecf4f50fddb5e` |
| `rc2-private-artifact/selector-PCMU/optimized/call.pcap` | `c15ea9c10826ba631c80c51a6c2d99dcccde0b3a2df8fbbe92d51c09118b2f8b` |
| `rtpengine-planner-source/selector-strict/call.pcap` | `104588c328920f0721724d56ed1463b57eb1b800a35fed03f8dcbbb8af145612` |

### Decisão entre passthrough e transcoding

O patch `12.5.1.31-decide-transcoding.patch` faz a decisão retornar por valor a partir de payloads normalizados e opções de mídia. A revisão independente conferiu a precedência de formato, `ptime`, DSP, DTMF e ruído de conforto, inclusive a reavaliação quando o player muda o destino. A decisão usa referências somente leitura e memória da pilha. O daemon lê as opções invariantes de `ptime` e injeção DTMF uma vez antes do laço. A criação de handlers e os diagnósticos permanecem no fluxo que aplica a decisão. [Decisão original no upstream](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/codec.c#L1344-L1445)

O daemon candidato `c7f0b79c67e4c7d42b9c704b6c5caef4f7f4ed3d84cd26cfae5618ab393f3f64` foi compilado no mesmo ambiente Debian. O `test-transcode` upstream completou 403 verificações, incluindo casos de DTMF, assimetria e ruído de conforto. A build conservou o aviso preexistente de `curl_easy_setopt`. A execução das quatro chamadas RC.2 retornou os mesmos bytes da revisão anterior para PCMA e PCMU com G.729, em ambas as pontas.

O ensaio `python3 lab/check-p2-codec-transitions.py --repacketization`, no namespace e daemon NG descritos abaixo, confirmou PCMA nas duas pontas com SDP de 20 ms para o chamador e 40 ms para o destino. Cada execução recebeu oito pacotes de 160 bytes em uma direção e quatro de 320 bytes na outra, com sequências e timestamps contínuos e sem sessões após DELETE. O mesmo resultado ocorreu antes e depois do patch. O ensaio cobre a decisão por `ptime`, preservando a distinção entre repacketização e conversão entre codecs. SRTP, ensaio específico do player e reserva atômica continuam pendentes neste incremento.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `decision-final-test.log` | `52e0674282630d708e74dfe2587ee0469294c347ae15a303c569566545a0e213` |
| `ptime-before-final.pcap` | `7421445e91191e575725cd5113cd04d0b144bbba51b1b83afd71ee0c750b9e91` |
| `ptime-after.pcap` | `3cf754c9db1b786a8f99daa22145a4613b216f5cde11ee491aebe96d4f634b8f` |

### Normalização em um store independente

O patch `12.5.1.31-prepare-codec-list.patch` faz a normalização percorrer apenas o store recebido. A mídia fornece o tipo e o `ptime`. O índice suplementar pertence ao chamador e referencia PTs pertencentes ao store. Destrua o índice antes de liberar esses PTs. A inicialização dos handlers usa o mesmo helper no caminho normal. A versão upstream 26.0.1.30 ainda percorre os codecs pela mídia dentro dessa função. Reavalie a retirada do patch quando o upstream aceitar o store explicitamente. [Upstream fixado](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/codec.c#L661-L710) · [Upstream mais recente avaliado](https://github.com/sipwise/rtpengine/blob/mr26.0.1.30/daemon/codec.c#L922-L968)

Execute `bash lab/build-p2-rtpengine-candidate.sh "$archive" "$out" --test-codec-store` no ambiente Debian amd64 de build. O runner separa o daemon candidato da instrumentação do executável de teste upstream. Com dois stores que referenciam a mesma mídia, a prova conferiu a aplicação de `ptime` de 40 ms somente ao candidato, o codec aceito como preferido e a escolha do primeiro PT de DTMF da mesma frequência. Após destruir o candidato, o PT ativo permaneceu no índice com `ptime` de 20 ms. A revisão independente conferiu o ownership e a ordem de liberação.

O teste upstream registrou 405 verificações aprovadas e o marcador da fixture. O daemon de SHA-256 `3724fec8d165fa24d349fa5e2c32e14cb698409561aec637946906830c95026a` preservou os bytes das quatro chamadas PCMA/PCMU ↔ G.729 e a repacketização PCMA de 20 e 40 ms em ambos os sentidos. O cenário dedicado cobre isolamento de `ptime`, preferência e índices. Cópia completa de parâmetros, efeitos de `populate/merge` e reserva atômica seguem pendentes.

A primeira execução da fixture terminou com falha de segmentação. A repetição passou com os descritores RFC de PCMA e PCMU e um descritor explícito de telephone-event, no mesmo binário de daemon. A build manteve o aviso preexistente de `curl_easy_setopt`.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `prepare-final-test-transcode.log` | `545267506bd11ae02b5069b092fde852d6d1ac0a4b685d20bf3780471822073f` |
| `ptime-prepare.pcap` | `71190e0435e5bd2c45779af3dce3b5f0d7e63585bbba15a88270d727346c8344` |

### População e mesclagem em stores de trabalho

O patch `12.5.1.31-populate-working-codecs.patch` permite preparar uma saída vazia a partir de dois stores de trabalho. A rotina modifica a entrada e consome o store anterior. Quando há merge, o destino pode ser a entrada ou a saída. O store consumido sempre é distinto. O wrapper do RTPengine continua movendo os codecs antigos sob o lock de escrita; o chamador do futuro plano temporário precisa fornecer stores independentes para manter os codecs ativos até a decisão de admissão.

No ensaio `--test-codec-store`, o store anterior continha PT8 e PT0 e a entrada continha PT8 e PT9. A saída manteve dois codecs e recebeu as opções, o bitrate e o estado do tracker herdados. A entrada mesclada ficou na ordem PT8, PT0, PT9. O antigo PT8 mudou de dono e a saída reteve uma cópia das opções após a liberação da entrada. Ao descartar todos os stores temporários, os ponteiros, as opções e a ordem dos codecs ativos permaneceram intactos. A revisão independente conferiu o consumo e os aliases.

O upstream 26.0.1.30 oferece `codec_store_copy`, que reinsere e normaliza descritores. A cópia de trabalho para o plano deve também preservar as chaves de lookup originais quando a população altera o número dentro de um descritor. Reavalie a retirada do patch quando o upstream separar a população consumidora do wrapper que move o store ativo. [População upstream fixada](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/codec.c#L4826-L4894) · [Cópia upstream avaliada](https://github.com/sipwise/rtpengine/blob/mr26.0.1.30/daemon/codec.c#L5399-L5420)

O candidato `3c4e035cbcb72cf29decd638f014346b14315839cac42310e1d1228dda547e85` passou nas 405 verificações do `test-transcode` e nas duas fixtures Luminor. Os payloads recebidos nas quatro chamadas G.711 ↔ G.729 permaneceram idênticos aos da revisão anterior. A repacketização PCMA preservou 8 pacotes de 20 ms em uma direção e 4 de 40 ms na outra, com zero sessões após DELETE. A entrada, o destino e os handlers de um diálogo inteiro ainda precisam ser preparados e confirmados em conjunto para a quota por conversão.

A build separada com UBSan e `UBSAN_OPTIONS=halt_on_error=1` concluiu as 405 verificações upstream e as duas fixtures. A build combinada com ASan e UBSan terminou com código 139 e log vazio. O daemon dessa build também terminou com código 139 ao consultar `--version`, enquanto um programa mínimo compilado com os mesmos sanitizadores iniciou e saiu normalmente. A cobertura de ASan segue pendente.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `populate-working-test-transcode.log` | `bc2e4dfdd18d89ecfb5ed055c58c640385a248681f8a9bc065a17325130dc715` |
| `ptime-populate.pcap` | `12502cd300f24d6529008cb9d926405a841bbb565228d6b83d3f8967a4674a45` |
| `populate-ubsan-test-transcode.log` | `84ccfd434ab1265f1e0aeee9492549e7dafbd4b06fc26cb671c7a16cfe43929f` |

### Cópia fiel para o plano temporário

A cópia do store, validada primeiro no teste nativo de planejamento, passou ao daemon com `12.5.1.31-preflight-ng-codecs.patch`. A fila clonada possui os PTs, as strings e o RTCP-FB. Os índices por número e nome conservam chaves e ordem do store original, inclusive PT 0 e filas de nomes vazias. Os links de preferência e de codecs suplementares apontam para a fila clonada. O tracker tem tabela própria. A mídia e as definições estáticas de codecs permanecem emprestadas sob o lock da chamada. Uma referência por número a um PT fora da fila retorna erro, libera a cópia parcial e preserva o destino anterior.

O runner `--test-codec-store` compila o protótipo junto às fixtures no executável de testes. A prova usa o caminho de população com resposta assimétrica para exercitar a divergência entre chave de lookup e número gravado no descritor. A prova de merge também usa a cópia para criar os stores de trabalho. A integração em oferta e resposta NG depende da preparação do diálogo, da reserva e do commit dos handlers sob o mesmo lock.

Em Debian amd64, execute `CC='gcc -fsanitize=undefined -fno-omit-frame-pointer' UBSAN_OPTIONS=halt_on_error=1 bash lab/build-p2-rtpengine-candidate.sh "$archive" "$out" --test-codec-store`. O resultado registrou 404 verificações upstream e os três marcadores das fixtures, sem diagnóstico UBSan. No caso assimétrico, a entrada PCMA manteve a chave 96 enquanto o descritor mudou para PT 8, com número reverso 96. A cópia devolveu o mesmo resultado pela chave 96 e conservou PT 0, a fila de nomes e o RTCP-FB depois de liberar a origem. A injeção de um índice para um PT externo foi recusada, preservando a cópia anterior. O teste de merge confirmou a ordem inversa de vida útil, com as mídias ativas válidas depois de descartar as cópias.

O log `.worktrees/rtpengine-planner-source/snapshot-native-test-transcode.log` tem SHA-256 `93c47303ce7d791805d0739b51aafe7a10cd0d227168e331c256775978e439d8`. Ainda faltam casos específicos de `fmtp` já interpretado e `tracker->all_touched`, a integração do plano com sinalização real e a reserva atômica.

### Preparação da oferta antes dos handlers

O patch `12.5.1.31-prepare-offer-codecs.patch` separa as operações de store da criação dos handlers em `codecs_offer`. A preparação recebe as duas mídias e os codecs de entrada. O caminho normal usa essa mesma rotina e mantém a atualização do tracker entre os dois passes dos handlers. Assim, a preparação fornece os codecs e suas preferências antes dos efeitos dos handlers. [Fluxo upstream fixado](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call.c#L2466-L2535)

A fixture do runner `--test-codec-store` usa três cópias próprias e executa a preparação com máscara PCMA e pedido PCMU. A perna de origem fica em PCMA a 20 ms e a de destino em PCMU a 40 ms, com a mesma política do caminho normal. A opção `codec_set` aplicou o bitrate solicitado à cópia da origem. Após descartar os candidatos, os três PTs originais mantiveram identidade e as duas entradas de bitrate verificadas conservaram o valor anterior. O caso com PT 96 ocupado somente no destino temporário alocou o PT 97 para Opus, confirmando que a alocação numérica consultou a mídia da cópia.

As quatro chamadas G.711 ↔ G.729 no daemon candidato `b942e46801193fc1ca4d1c5fe3816cb9100bac4cbf41ae44d5960cd834dcfe18` mantiveram os campos SDP comparados da revisão anterior, incluindo protocolo de mídia, PTs, MIME, `fmtp` e nomes de atributos. Os payloads recebidos nas duas pontas também permaneceram idênticos. As capturas ficam em `.worktrees/rc2-private-artifact/offer-PCMA` e `offer-PCMU`. O teste P0 entregou 200 pacotes PCMA por ponta e filtrou os eventos DTMF fora do perfil. A execução com UBSan concluiu 405 verificações upstream e quatro fixtures, sem diagnóstico. A preparação da resposta, a confirmação dos handlers e o CAC atômico por conversão seguem pendentes.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `offer-ubsan-test-transcode.log` | `5959dd0c4ea454fdab034aef1d8646f3f53f3ad517525acf6d6059984178137c` |
| `offer-strict/call.pcap` | `c250a19048ce536852e9967ae82c38ebd8dbd176d2f72da6bfc23d2d09c997b4` |

### Preparação e montagem da resposta

O patch `12.5.1.31-prepare-answer-codecs.patch` separa o preparo dos codecs recebidos e a montagem da resposta de saída. A preparação conserva a filtragem pela oferta anterior quando há stream ativo e porta RTP diferente de zero. A montagem recebe descritores com PT de destino, indicação de passthrough, CN e DTMF. O wrapper do daemon continua obtendo esses dados dos handlers ativos e tratando a resposta sintética T.38 pelo player. O primeiro passe de handlers permanece entre essas duas operações.

A montagem se executa em stores de trabalho, mas pode normalizar o PT de destino emprestado antes de copiá-lo. O resolvedor do plano precisa fornecer um descritor mutável da própria negociação com vida útil até a cópia. O resolvedor legado usa o descritor do handler sob o lock de escrita. O fallback DTMF usa o PT real quando o PT principal é `-1`. [Fluxo fixado da resposta](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/codec.c#L5214-L5375) · [Implementação upstream mais recente avaliada](https://github.com/sipwise/rtpengine/blob/mr26.0.1.30/daemon/codec.c#L5775-L5920)

As fixtures de `--test-codec-store` exercitam o filtro de codecs recebidos, a montagem de PCMA com CN e DTMF a partir de descritores temporários e a seleção do PT do player na resposta sintética T.38. O próximo passo do CAC é produzir os descritores do primeiro passe sem alterar handlers ativos, além de reservar capacidade antes de confirmar o processamento.

Em Debian 13 amd64 isolado, o runner com UBSan concluiu 405 verificações upstream e sete fixtures sem diagnóstico. As quatro chamadas SIPp G.711 ↔ G.729 cobriram PCMA e PCMU nas variantes Standard e Optimized. Os campos SDP comparados e os bytes RTP recebidos nas duas pontas foram iguais aos do candidato anterior. As oito verificações de tons passaram em todas as 20 janelas. As capturas estão em `.worktrees/rc2-private-artifact/answer-PCMA` e `answer-PCMU`. O ensaio NG de repacketização PCMA entre 20 e 40 ms registrou oito e quatro pacotes nas respectivas direções.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `rtpengine-answer-prepared` | `f380fab276dc31eeb72b6d52b820a257f975bc280c7da608a06a3400ca5929d4` |
| `answer-ubsan-test-transcode.log` | `66f77a49c36b172dd0c519572ed80192d183c520ea22d92c2902daf058c48449` |
| `ptime-answer.pcap` | `6a1c116549c2ad164d1664fe8d6bf78851da9ffc9d548034a160fa1b18d1f071` |

### Seleção ordenada de rotas de payload

O patch `12.5.1.31-plan-handler-route.patch` extrai o cálculo que seleciona o destino do payload RTP, CN, DTMF normal e DTMF após o atraso. O cálculo recebe stores normalizados e atualiza somente a política local da passagem. O daemon continua obtendo o handler sob o lock de escrita antes de consultar a rota. A aplicação mantém a inicialização de opções do encoder, o compartilhamento do encoder por PT de destino e os efeitos nos handlers.

O estado do player e a imposição de transcoding seguem a ordem das preferências de entrada. Ao trocar para o destino preferido do player, o cálculo repete a seleção dos suplementos com o clock do novo destino. A fixture cobre a diferença entre o passthrough inicial, a escolha do PCMA preferido após a diferença de `ptime` em PCMU e a decisão seguinte. Ela também verifica o descarte de DTMF recusado com `flags == NULL` e a ausência de criação de handlers. [Versão fixada](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/codec.c#L1142-L1350) · [Versão upstream comparada](https://github.com/sipwise/rtpengine/blob/mr26.0.1.30/daemon/codec.c#L1488-L1693)

Para a admissão por conversão ainda é preciso finalizar as rotas em uma tabela por direção antes da ativação. A tabela precisa incluir a conversão retroativa do passthrough pelo player, a remoção de codecs sem suporte e os descritores efetivos de criação e reuso. A criação pode ajustar `fmtp` pelo callback `format_answer` e o reuso pode preservar um destino anterior. O conjunto a reservar deve refletir também as passagens posteriores à montagem da resposta.

Em Debian 13 amd64, o runner `--test-codec-store` concluiu 405 verificações upstream e oito fixtures com UBSan. As chamadas SIPp nas variantes Standard e Optimized preservaram os campos SDP comparados e os bytes recebidos nas quatro combinações G.711 ↔ G.729. As oito verificações de tom passaram em 20 de 20 janelas. Os PCAPs ficam em `.worktrees/rc2-private-artifact/route-PCMA` e `route-PCMU`. A repacketização NG entregou oito pacotes a 20 ms e quatro a 40 ms. O P0 confirmou a filtragem estrita de eventos fora do perfil nas duas direções.

O cenário SIP INFO ↔ RFC 4733 passou com os módulos OpenSIPS lab26 e os módulos base reunidos no contêiner. O re-INVITE compatível mudou as portas antes da entrega dos dígitos 5 e 9. A oferta incompatível recebeu 488 e ACK. As duas tentativas anteriores pararam na validação do OpenSIPS por falta de módulos. A revisão estática confirmou a ordem da normalização e aplicação e registrou que a mensagem de debug de seleção aparece depois dos logs de criação ou reset do handler.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `rtpengine-handler-route-sip` | `cea2456f87e3a445eff08aca2406e5dd9d3c55b5ee63da792a75931720d5482a` |
| `handler-route-test-transcode.log` | `f92424eacb1e37c245820ec13f8c97b3ece1d40509c7580ed7142e815fc323df` |
| `ptime-route.pcap` | `06bf9aeae68f95a76cf59c97d52de1afd3ec1fab24cf5823af3f8cbb9f7de1ae` |
| `route-strict/call.pcap` | `2d607f2838a6991d65eb96b93e11f691aecdd9e4d4950453c87354c2e3347057` |
| `route-mixed-complete/call.pcap` | `8ddd8da12c9e4e91b9866c3bb24fbb8478b40f955753c0c110b46c79e66c4824` |

### Destino na criação e no reuso do handler

O patch `12.5.1.31-describe-transcoder-destination.patch` separa o predicado de reuso e a construção do destino do transcoder. O chamador mantém o lock da chamada ao consultar o handler existente. O cálculo de destino recebe PTs emprestados e grava em uma cópia inicializada. O callback `format_answer` ajusta a cópia uma vez na criação ou no reset. Na base fixada, os callbacks de Opus e EVS alteram apenas os campos interpretados de `fmtp`. A versão upstream avaliada ainda aplica a transformação dentro da atualização mutável do handler. [Criação e reuso na versão fixada](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/codec.c#L425-L478) · [Versão upstream comparada](https://github.com/sipwise/rtpengine/blob/mr26.0.1.30/daemon/codec.c#L715-L756)

O reuso mantém o destino instalado, inclusive `ptime` e bitrate quando a identidade de formato permanece compatível. O passthrough copia a origem do handler, que também pode ter sido reutilizada. A parada da cadeia por SSRC preserva o estado usado por esse predicado. Para montar a tabela por direção, o planejamento precisa consultar a chave do sink real sob o mesmo lock e finalizar os ajustes do player antes de classificar as conversões a reservar.

O runner `--test-codec-store` concluiu 404 verificações upstream e nove fixtures com UBSan em Debian 13 amd64. A fixture PCMA → Opus comparou o `fmtp` interpretado na criação, confirmou reuso após alteração de `ptime` e bitrate e verificou o reset ao habilitar a detecção PCM. O controle passthrough preservou o `ptime` antigo da origem. EVS foi conferido por inspeção do callback. A revisão independente conferiu as pré-condições de suporte e o ownership das cópias.

Quatro chamadas G.711 ↔ G.729 preservaram os campos SDP comparados e o payload RTP nas duas pontas em Standard e Optimized. As oito verificações de tom passaram em todas as 20 janelas. Os PCAPs ficam em `.worktrees/rc2-private-artifact/dest-PCMA` e `dest-PCMU`. O ensaio NG entregou dez pacotes por ponta em cada transição bridge → transcoding → bridge e confirmou a limpeza. Também reproduziu os limites conhecidos do contador de laboratório. A vaga ficou retida após a volta a bridge e o contador aceitou duas chamadas com conversão efetiva em um cenário de negociação implícita.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `rtpengine-handler-destination-sip` | `1d378c26b5598649af176f28acc42d1ac2861607e4fcc0b7f17f88d2a3f8b20f` |
| `handler-destination-test-transcode.log` | `4fccf7b2c621eb07b40feec3442540175418b2e89296dd4e4347083349703eed` |
| `ng-destination.pcap` | `ca98e8c7aa07cc70205c861c28d634f286e988e4ac33724504cd4b0d992f43e7` |

### Tabela de rotas por direção

A tabela direcional, validada primeiro no executável nativo, usa cópias dos stores de origem e destino. Ela percorre a ordem do SDP, calcula a rota de cada PT e consulta os handlers pelo sink real. Os descritores mantêm cópias próprias e a consulta evita atualizar o cache do daemon. Quando o player entra em uso, o planejador promove o passthrough anterior a decoder do player e produz os suplementos efetivos. Quando há conversão, também retira codecs sem suporte da lista negociada e marca seu clock no tracker temporário.

O teste compara a tabela com `codec_handlers_update` e passa a mesma tabela ao resolvedor de `codec_store_answer_working`. Os casos cobrem RTP com e sem player, negociação Opus com `ptime` de 30 ms no store e 20 ms no handler, reuso após mudança de `ptime` no destino e rejeição de UDPTL pelo planejador RTP. O protótipo é compilado no executável de testes, após o builder copiar o daemon candidato. [Normalização do `ptime` de Opus](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/lib/codeclib.c#L2076-L2105)

Em Debian 13 amd64 isolado, `lab/build-p2-rtpengine-candidate.sh` com `--test-codec-store` e UBSan concluiu 405 verificações upstream e dez fixtures. A primeira execução da fixture Opus aplicou o override antes de inserir o codec e falhou na asserção do `ptime` inicial. A execução corrigida aplicou o override depois da inserção e verificou 20 ms no store ativo antes da instalação, 30 ms na cópia preparada e 20 ms no destino instalado. O log final está em `.worktrees/rtpengine-planner-source/direction-verified-test-transcode.log`, com SHA-256 `887c3d72892dfacbe3566d76a714df773cdc5b419508a083d34f1bd39e936a40`.

A integração ainda precisa compor as passagens de oferta e resposta sobre a mesma negociação, resolver as opções da mídia candidata e contabilizar as conversões efetivas dos dois sentidos. O recurso deve entrar na operação atômica de reserva antes das mutações de chamada e de mídia. A classificação e o compartilhamento do encoder por PT de destino precisam de verificação específica nas quatro conversões G.711/G.729.

### Composição da oferta e da resposta

O runner de negociação executa as duas passagens da oferta e as quatro passagens da resposta em stores próprios. Na resposta, a primeira passagem do destino para o originador alimenta o resolvedor que remonta os codecs do originador. O protótipo atualiza os trackers nas mesmas fronteiras do daemon. As passagens seguintes consultam uma visão dos handlers planejados, incluindo o destino antigo necessário para o reuso. A tabela de PTs inativos preserva esse histórico para o caso de um PT voltar a ser negociado.

O executável nativo compara o plano com os stores e handlers criados por `codecs_offer_answer`. A matriz usa PCMA ↔ G.729, PCMU ↔ G.729 com ambas as orientações e pontes PCMA e PCMU. O caso de oferta opcional de G.729 cobre a resposta PCMA e o retorno posterior do PT 18 com mudança de `ptime`. O builder usa os flags `CFLAGS_BCG729` e `LDLIBS_BCG729` do daemon também no runner. A fixture exige que a definição G.729 ofereça encode e decode antes de executar a matriz.

A primeira execução interrompeu a comparação na oferta PCMA → G.729. O alvo upstream `test-transcode` omitia `libbcg729` e restaurava o PCMA ao ficar sem codecs no destino. Em Debian 13 amd64 offline, o runner corrigido concluiu 403 verificações upstream e onze fixtures sob UBSan. A resposta que escolheu PCMA deixou a rota G.729 apenas no histórico. Ao reintroduzir o PT 18 com destino pedido a 40 ms, plano e daemon reutilizaram o destino de 20 ms. O log `.worktrees/rtpengine-planner-source/negotiation-bcg729-test-transcode.log` tem SHA-256 `26440ae7853b54f1fbe489708652bb48aebcad622d5f9c5ee46214e478e0b25c`.

Esses casos usam uma linha RTP de áudio por perna, com player e injeção DTMF inativos. A integração do planejador ao NG, a estimativa de alternativas e encoders compartilhados em chamadas com vários payloads e a reserva atômica seguem pendentes.

### Aquisição e liberação do vetor de quota

O patch `12.5.1.31-reserve-codec-quota-vector.patch` introduz o pool por processo com cinco dimensões. O contador de sessões já usado pelo NG ocupa uma dimensão e as quatro conversões G.711/G.729 ocupam as demais. Durante a negociação, o pool mantém em cada dimensão o máximo entre a cobrança confirmada e a pedida. A análise de capacidade termina sob o mesmo mutex antes da primeira alteração. O commit devolve a sobra da cobrança antiga e o abort devolve os incrementos. A liberação final é idempotente e inclui as unidades pendentes.

O chamador serializa cada reserva com o `master_lock` em escrita durante a operação, ou com acesso exclusivo à chamada antes da publicação e no destrutor. O mutex do pool é interno e protege os cinco contadores em conjunto. A reserva permanece associada ao seu pool até a liberação, mesmo após um abort que zere a cobrança. Um limite reduzido permite diminuir cobranças antigas. A comparação pela capacidade restante evita overflow também em `UINT64_MAX`.

O executável com UBSan concluiu 404 verificações upstream e doze fixtures. Duas threads disputaram as mesmas duas classes e uma terceira adquiriu uma classe independente. Passaram o rollback com a reserva anterior retida, a recusa na última classe sem alteração parcial e a readmissão após liberação. O teste também cobriu limite zero, o maior contador representável e teardown de uma reserva ainda pendente.

O candidato foi executado em namespaces Debian 13 amd64 isolados. O P0 G.729 com módulos OpenSIPS lab26 confirmou 503 em saturação, preservação da chamada em conversão e da ponte existente e readmissão após CANCEL e timeout. O capturador confirmou o DELETE NG do CANCEL e os tons de áudio. O ensaio de transições NG confirmou dez pacotes por ponta em bridge, conversão e retorno a bridge. A primeira tentativa SIP parou por falta dos headers do gerador de tom. A repetição utilizou os headers da imagem de compilação e a biblioteca Debian do contêiner de execução.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `rtpengine-codec-quota-sip` | `9b17bd26d85b6fadd30919476f50ac716306be443f4e0c75924615a8d562dc95` |
| `codec-quota-vector-test-transcode.log` | `a1940945e6acfb64d5baea13cf89e3ef02665950634635802d60e9c035a4219f` |
| `vector-sip-complete/call.pcap` | `971c70a087190a89f9701c6c05629f26e64414961b4a7417845d71d73f9cd7f5` |
| `ng-vector-quota.pcap` | `013f5e6be0e28ac00716f56e4eabdf3754729504240242175193a4948a237f71` |

O caminho NG só fornece unidades da dimensão de sessão neste checkpoint. As conversões direcionais ainda precisam entrar no pool pelo plano da negociação. A revisão independente apontou o rollback legado e a falha de reescrita SDP após instalação de mídia como pontos que precisam de tratamento na integração. O ensaio NG registrou novamente a retenção da unidade antiga após retornar a bridge e a falta de cobrança da conversão implícita.

### Seleção do diálogo no NG antes da aplicação

O patch `12.5.1.31-plan-ng-dialogue.patch` separa a consulta das pernas por tags, Via e subscrições da criação ou alteração dos monólogos. O `master_lock` de escrita cobre a seleção, a validade dos ponteiros emprestados e a aplicação. Em `ANSWER`, as tags já estão na direção do SDP. O plano indica as pernas que precisam ser criadas e distingue a perna receptora do monólogo inscrito que pode receber a tag. O RTPengine 26.0.1.30 acrescenta regras de alias e resposta provisória, que exigem revisão quando a versão fixada for atualizada. [Fluxo fixado](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call.c) · [Versão upstream comparada](https://github.com/sipwise/rtpengine/blob/mr26.0.1.30/daemon/call.c#L5803-L5869)

O NG calcula o plano antes de atualizar metadados do pedido e antes de criar, retaguear ou desconfirmar pernas. A associação inválida retorna o erro habitual sem desconfirmar os streams, inclusive nos chamadores do wrapper comum. O teste `lab/check-p2-codec-transitions.py --dialogue` confirma um erro de autoassociação em uma chamada já negociada. Ele verifica a presença das duas pernas e o RTP nos mesmos endereços e portas do relay antes e depois da recusa.

A execução em Debian 13 amd64 concluiu 405 verificações upstream e treze fixtures com UBSan. O teste nativo conferiu a preferência pela Via, a criação de um branch diante de To desconhecido, o reuso da perna sem tag na resposta e a associação do monólogo inscrito. A revisão independente conferiu as escolhas e a vida útil das referências sob o lock.

O ensaio NG `--dialogue` observou dez pacotes por ponta antes e depois da recusa. O P5 confirmou retry após 503, CANCEL no alternativo, readmissão e zero sessões. Nas quatro chamadas PCMA/PCMU ↔ G.729 em Standard e Optimized, os campos SDP comparados, os bytes RTP e os tons conferiram com o candidato anterior. As capturas estão em `.worktrees/rc2-private-artifact/dialogue-PCMA` e `dialogue-PCMU`.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `rtpengine-ng-dialogue-sip` | `3a2da34473cdc24419be9b15ed2e5c1c34864a5306e6aad042ac89c83cadf225` |
| `ng-dialogue-plan-test-transcode.log` | `15387a3768633b761b4a472b6b370585ae763d483da61d322c592a0e67ec2c31` |
| `ng-dialogue-invalid.pcap` | `49fc9c1180bfae0b4edfe7dc7cb7604fb849d9121e35b5f233144469d997b25e` |
| `ng-dialogue-retry/call.pcap` | `42090605dcd0918326b45e367118deddb419a1117c872291ddb68cd044999595` |

O próximo passo usa as pernas planejadas para preparar cópias das mídias e calcular a quota direcional. A reserva legada de sessão ainda pode anteceder a seleção do diálogo e é devolvida quando ela falha. Os eventos de criação e limpeza de chamada e a restauração após falha de SDP continuam sujeitos a verificação no fluxo que ativar a quota direcional.

### Seleção por MID e preparação dos parâmetros RTP

O patch `12.5.1.31-prepare-ng-media-context.patch` separa a seleção de uma mídia da criação de `call_media`. O seletor consulta o MID inédito e recorre ao índice quando o MID é repetido, desconhecido ou de outro tipo. Somente o tracker temporário da perna recebe marcas. A instalação preserva os diagnósticos de trickle ICE e os pontos de alocação. O patch também compartilha a derivação de transporte e `ptime` entre a mídia preparada no teste e a inicialização aplicada pelo daemon. As operações do gateway T.38 continuam após a seleção de transporte. [Seleção no upstream fixado](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call.c) · [Seleção na versão mais recente avaliada](https://github.com/sipwise/rtpengine/blob/mr26.0.1.30/daemon/call.c#L673-L727)

A fixture validou MID fora de ordem, repetido e com tipo divergente, além de mídia ausente. Em uma cópia privada de duas seções SDP, a troca de `[a,b]` para `[c,a]` fez a segunda seção usar o índice 2 no emissor e o MID antigo da mídia 1 no destinatário. O código de transporte preservou oferta OSRTP e os dois resultados de aceite na resposta. Os overrides de `ptime` conservaram os valores da oferta em uma nova SDP e aplicaram a mudança apenas na perna correspondente.

Em Debian 13 amd64 offline, o runner final concluiu 405 verificações upstream e 14 fixtures com UBSan. A chamada SRTP com SDES em ambas as pernas confirmou TLS 1.3, mudança por re-INVITE, pelo menos 200 pacotes em cada nova porta e zero sessões após encerramento. O ensaio exigiu os módulos TLS da bancada anterior e o `pylibsrtp` para Python 3.13. Duas tentativas preliminares pararam por falta desses módulos ou incompatibilidade da extensão com Python 3.12. A repacketização NG registrou oito e quatro pacotes PCMA a 20 e 40 ms. As quatro chamadas Standard e Optimized preservaram os campos SDP comparados, bytes RTP e tons frente ao candidato anterior. Os PCAPs estão em `.worktrees/rc2-private-artifact/media-context-PCMA` e `media-context-PCMU`.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `rtpengine-ng-media-final` | `ad66213968714f623c0e383d45848cd495a80c0eb4311cda6226231a221daf58` |
| `ng-media-final-test-transcode.log` | `1640b18396bdc56f0b434ec2e21853b9a4c98b87af22ef1eee7ed2b671f5c64c` |
| `ptime-ng-media.pcap` | `06f4449b7cabd5587361337027a7ea92ed01b1bd24ff742c3dd81c24420fa1b3` |
| `ng-media-sdes-verified/call/call.pcap` | `4838ddda5b20984be182e674c563b648f175f56c90d0fc695ca22462619602c3` |

A próxima integração precisa manter os índices privados de MID e as cópias de codecs entre seções, na ordem do SDP. A seleção de uma seção isolada pode perder efeitos das anteriores. A ativação da quota por conversão deve usar todas as mídias e ramos afetados e distinguir explicitamente os gateways que exigem outro plano.

### Demanda de conversão em várias seções SDP

A fixture multisseção mantém dois grafos privados. A preparação usa os índices MID e os stores de trabalho. O grafo de referência aplica a inicialização de mídia e `codecs_offer_answer`. O vetor soma as classes das rotas primárias de cada par ordenado de mídias. PTs alternativos do mesmo codec entram uma vez na mesma classe. PCMA e PCMU continuam em classes distintas mesmo quando compartilham o encoder G.729. [Contrato de CAC por fluxo](../architecture/adaptive-media-engine.md)

A oferta prepara quatro mídias independentes. Duas pedem PCMA ↔ G.729, uma pede PCMU ↔ G.729 e outra mantém G.729 nas duas pernas. O teste ocupa a classe PCMU → G.729 em outra reserva e verifica a recusa da resposta sem alterar o vetor inteiro do pool nem instalar os handlers de resposta. Após a liberação, verifica a aplicação e compara as classes contra as subscrições e handlers reais das quatro mídias. Na direção de teste separada, os PTs 8 e 96 representam PCMA e dividem o mesmo encoder com PCMU. O vetor conta uma classe PCMA → G.729 e uma classe PCMU → G.729.

O runner `--test-codec-store` em Debian 13 amd64 offline concluiu 405 verificações upstream e 15 fixtures com UBSan. A demanda final foi de duas unidades PCMA → G.729, duas G.729 → PCMA, uma PCMU → G.729 e uma G.729 → PCMU. A quarta mídia teve passthrough PT18 nos dois sentidos e zero unidades. A revisão independente verificou asserções de preservação do vetor, da ponte e da identidade do encoder. O log `.worktrees/rtpengine-planner-source/codec-multisection-verified-test-transcode.log` tem SHA-256 `39bc62bcaf20c2acc3a905a1493f54266875e90c7d57fbba7e6fa3849f56fa9d`.

O fluxo desta fixture usa o pool antes de aplicar oferta e resposta no grafo de referência. No daemon de produção, a integração ainda precisa reconciliar pares de mídia substituídos, branches e falhas de publicação de SDP antes de usar essas cobranças em comandos NG.

### Consulta NG das conversões instaladas

O candidato aceita `codec-usage: 1` no comando `query` do NG. O campo `codec-usage` da resposta contém `pcma-to-g729`, `pcmu-to-g729`, `g729-to-pcma` e `g729-to-pcmu`. A contagem abrange a chamada inteira, inclusive em consultas que filtram as estatísticas por tag. A consulta padrão e o valor zero omitem o campo.

O cálculo percorre os destinos RTP instalados sob o lock de escrita da chamada. Cada classe conta uma vez por par ordenado de mídias com assinatura atual, sockets de RTP selecionados e direção habilitada. RTCP, espelhos e autorreflexão ficam fora dessa leitura. A consulta usa a busca direta de handlers e preserva seu cache. A contagem observa rotas configuradas de encaminhamento e está disponível antes do primeiro pacote RTP.

`lab/check-p2-codec-usage.py` validou as quatro classes em uma chamada de três mídias. O vetor acompanhou a desativação de uma seção, HOLD unidirecional, retomada e G.729 em ponte. O retry substituiu o branch sem duplicar classes. O DELETE seletivo preservou os sockets do alternativo e encerrou os do branch antigo, cuja tag ainda pode aparecer nas estatísticas. O primeiro verificador de DELETE usava a presença da tag e o primeiro pedido omitia o flag NG `to-tag`. O teste final confere o flag e os sockets. Uma consulta com tag desconhecida retornou estatísticas por tag vazias e o mesmo vetor da chamada inteira.

Em Debian 13 amd64 offline, o runner concluiu 405 verificações upstream e 15 fixtures sob UBSan. As quatro chamadas PCMA/PCMU ↔ G.729 em Standard e Optimized preservaram os campos SDP comparados, os bytes RTP e os tons. As capturas estão em `.worktrees/rc2-private-artifact/codec-usage-PCMA` e `codec-usage-PCMU`.

| Evidência privada em `.worktrees/rtpengine-planner-source` | SHA-256 |
| --- | --- |
| `rtpengine-codec-usage-ng` | `2aeb3a13b232e2f75ee9257736fee4e94834e7165735b761f96ad58d595d89fe` |
| `codec-usage-ubsan-test-transcode.log` | `e0b10dbba4dbcc2cd78bf2f5c4b690321f514afee895b09ae53402127e6e0bce` |
| `ng-codec-usage-scoped.pcap` | `1f95bec2da7d7e7834199420d711630c584745e9768497c633cd529a6e81139a` |
| `ng-codec-usage-scoped.json` | `5fc789ea7e70574bbfc05b70108845dca0e5d3e339b065d4a2efbd76b9b27436` |

A consulta serve de referência para comparar a mídia aplicada com o plano de admissão. No fluxo de quota, o HOLD pode manter reservas de uma negociação confirmada ou pendente. A ativação da quota direcional ainda precisa calcular o acréscimo antes da alteração das pernas e tratar falhas de aplicação e de SDP.

### Previsão de conversões durante oferta e resposta NG

O patch `12.5.1.31-preflight-ng-codecs.patch` move as cópias dos stores e o plano dos handlers para o daemon candidato. Em `offer` e `answer`, o campo opcional `codec-plan: 1` executa a previsão sob o `master_lock` antes de aplicar a associação do diálogo. A cópia do SDP, os stores e a arena de strings pertencem à previsão. O reuso lê os descritores anteriores pela chave da mídia ativa, com lookup direto fora do cache.

O retorno `codec-plan` usa o escopo `request-media`. Com `status=prepared`, ele contém as quatro classes de conversão afetadas pelas passagens da mensagem. A oferta calcula as rotas que instala do destinatário para o emissor e a resposta calcula as duas direções. Uma rota confirmada que a mensagem não visita permanece visível em `query` com `codec-usage: 1`. Essa distinção será usada para compor o vetor da chamada antes da reserva.

O diagnóstico cobre seções independentes de áudio RTP. `status=unavailable` informa que o contexto exige tratamento adicional, como mídia de vídeo, gateways, renomeação de MID, compartilhamento de uma mídia entre seções, HOLD por endereço zerado e bloqueio DTMF. A previsão descarta o vetor parcial e o NG segue o fluxo normal de sinalização. A reserva vetorial das quatro classes permanece pendente no NG.

Em namespaces isolados, `lab/check-p2-codec-usage.py --plan` conferiu três seções simultâneas, porta zero, HOLD por direção, retomada, troca de branch, DELETE seletivo e ponte G.729. Vídeo em seção posterior, HOLD por endereço zerado e DTMF bloqueado retornaram `unavailable`. O controle executou o mesmo script sem `--plan`. As 16 respostas SDP foram idênticas após normalizar as portas RTP e RTCP dinâmicas, preservando a porta zero. O mesmo binário completou quatro chamadas SIPp com PCMA ↔ G.729 e PCMU ↔ G.729 nas duas variantes da RC.2. Cada ponta recebeu os tons esperados em 20 de 20 janelas.

O teste nativo compilado com UBSan e `halt_on_error=1` passou em 405 verificações upstream e 15 casos locais. Ao instrumentar o daemon, apareceram dois avisos de acesso por ponteiro nulo na inserção de chamadas e um aviso em uma cópia de comprimento zero no bencode. O candidato anterior, construído a partir de `9d05e6c`, reproduziu os mesmos avisos com a previsão desativada. Os logs `ng-codec-preflight-scoped-daemon.log` e `ng-preflight-before-ubsan-daemon.log` preservam a comparação.

| Artefato local em `.worktrees/rtpengine-planner-source` | SHA-256 |
|---|---|
| `rtpengine-codec-preflight-release` | `db4c0f6ca576e8ff3ef73e2b4243dfa9ca7aa8b9fa1fcff56ba0430d40de2d79` |
| `ng-codec-preflight-release.pcap` | `fbb0a20f519ce10de998718282331803d391ba66b36344b5bae113463783222f` |
| `ng-codec-preflight-release-control.pcap` | `2eb9acc61afb81a3ad13d2405a3f64aff017bcdca66ea60cdfe54bf837e7dc19` |
| `codec-preflight-verified-test-transcode.log` | `4f00b2f5710b24c3f0ed93e537988483bf24e8c732cc105eff894d36e70a8329` |

### Projeção das conversões instaladas por chamada

O patch `12.5.1.31-project-call-codec-usage.patch` acrescenta `codec-call-plan: 1` a `offer` e `answer`. A resposta informa `scope=call` e, quando `status=prepared`, prevê as quatro classes que `query` com `codec-usage: 1` observará após a aplicação bem-sucedida. O diagnóstico de seções da mensagem continua disponível em `codec-plan`, com escopo `request-media`.

Com o `master_lock` em escrita, o planejador seleciona as mídias, recalcula os pares afetados e usa o mesmo enumerador da consulta para conservar os pares disjuntos. Após reoferta, os handlers retidos são contados pelos PTs do store previsto e pela nova direção de mídia. Porta zero retira os dois sockets da seção. Para um novo par bilateral, o cálculo acompanha a remoção das assinaturas de oferta e resposta anteriores. O resultado global fica indisponível quando uma assinatura sobrevivente das mídias em negociação ou uma topologia com múltiplos pares de sockets exige modelagem adicional. A revisão independente conferiu a ordem das assinaturas, os sockets e a vida útil das referências emprestadas. [Fluxo upstream fixado](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call.c)

O vetor representa a mídia instalada após sucesso. A reserva precisa manter separadamente a demanda confirmada e a de negociações pendentes. A aplicação seção por seção pode instalar uma rota nova antes de retirar outra da mesma classe, mesmo quando o total inicial e o final coincidem. O gate de admissão deve cobrir esse pico e as falhas em estados intermediários. Uma falha tardia de aplicação ou reescrita de SDP exige reconciliar o grafo real antes de liberar ou confirmar capacidade. A opção diagnóstica não ativa a reserva das quatro classes.

Em Debian 13 amd64 offline, `lab/check-p2-codec-usage.py --plan --call-plan` comparou 19 ofertas ou respostas com `query` logo após cada aplicação. Passaram porta zero, HOLD e retomada, troca de ramo preservando um par independente e retirada do PT 8 em uma reoferta. O monitor criado por `subscribe request` tornou indisponível o total de uma oferta que alterava a mídia monitorada. Uma oferta ao par independente permaneceu verificável. O candidato anterior `c873c0a` falhou na asserção do novo campo, como esperado.

Com `UBSAN_OPTIONS=halt_on_error=1`, passaram 405 verificações upstream, 16 casos locais e a regressão de controle sem ambos os campos diagnósticos. Os daemons permaneceram ativos e sem avisos do UBSan. As 16 respostas SDP comuns às duas capturas coincidiram após normalizar portas RTP e RTCP dinâmicas. Quatro chamadas SIPp PCMA ↔ G.729 e PCMU ↔ G.729 nas duas variantes também passaram, com 20 de 20 janelas de tom por ponta. Os registros SIPp estão em `.worktrees/rc2-private-artifact/call-plan-final-PCMA` e `call-plan-final-PCMU`.

| Artefato em `.worktrees/rtpengine-planner-source` | SHA-256 |
|---|---|
| `rtpengine-codec-call-plan-final` | `aa0d901b83213e733dbca854eee033d746a2e5e28484e4bcb762ed2558ce725d` |
| `ng-codec-call-plan-final.pcap` | `59695bf13b088f7dcfdb5c71ed952a0690eced3c5528b5b11426e2584db311a6` |
| `ng-codec-call-plan-final-control.pcap` | `9b0e75dbfd552dacb0f45ab1fe32d12b6a89717d5e1fc5f35fb1fb543df6d90a` |
| `codec-call-plan-final-test-transcode.log` | `a7e8da9b8bd3e92e42fe5f3d5ad73317c083611ade99f7fae222fc72ea9d6e49` |

### Pico de conversões na ordem das seções SDP

O patch `12.5.1.31-project-codec-apply-peak.patch` acrescenta `codec-peak: 1` a `offer` e `answer`. O retorno `scope=call-apply` usa as mesmas quatro classes de `codec-usage`. Sob o lock de escrita, uma passagem pelo grafo atribui cada aresta antiga à primeira seção que altera uma de suas pontas. O cálculo mantém a demanda das rotas disjuntas e acompanha, na ordem do SDP, a remoção de pares e a instalação das conversões previstas. As referências às mídias existem apenas durante a consulta ao grafo e os vetores temporários são descartados ao fim do planejamento.

O pico por classe inclui a ocupação inicial, o estado após cada seção e um limite superior para o estado em que os handlers novos ainda podem usar sockets anteriores. Isso inclui seções anunciadas com porta zero, cujos sockets são desabilitados depois de preparar os handlers. O limite parcial pode incluir um par potencial antes de ele ter um sink RTP correspondente. O diagnóstico informa `unavailable` quando o grafo incidente ou a quantidade de sockets impede essa previsão. A admissão ainda precisa usar esse cálculo junto à demanda pendente e tratar falhas e teardown.

`lab/check-p2-codec-usage.py --section-peak --peak-plan` manteve uma conversão G.729 → PCMA no estado final das duas ofertas. O pico foi dois ao instalar primeiro e um ao retirar primeiro. Um binário auxiliar registrou a ocupação real sob o mesmo lock no início da oferta, após configurar os handlers e após cada seção. O caminho com instalação primeiro registrou `1 → 2 → 2 → 2 → 1`, incluindo duas conversões após os handlers da seção com porta zero e antes de desabilitar seus sockets. Com retirada primeiro, as contagens foram `1 → 1 → 0 → 1 → 1`. O teste do diagnóstico falhou no candidato anterior `b751682` pela ausência do novo campo.

O candidato final passou na suíte upstream e nos 17 casos nativos com `UBSAN_OPTIONS=halt_on_error=1`. A regressão NG verificou ramos disjuntos, retirada de PT, HOLD, retomada, cópia de MID em reoferta de seção única e indisponibilidade com dependência auxiliar incidente, vídeo ou DTMF bloqueado. As 16 respostas SDP comuns foram equivalentes ao controle após normalizar as portas dinâmicas. Passaram o rollback parcial de portas com 10 pacotes por sentido e seção e quatro chamadas SIPp G.711 ↔ G.729 nas duas variantes, com 20 de 20 janelas de tom por ponta. Os registros SIPp estão em `.worktrees/rc2-private-artifact/apply-peak-reviewed-PCMA` e `apply-peak-reviewed-PCMU`.

| Evidência em `.worktrees/rtpengine-planner-source` | SHA-256 |
|---|---|
| `rtpengine-codec-apply-peak-reviewed` | `884acb2f0f9de2b6ea78cdcb21fe10e4fb399e6c5141e1e1f614ff3f7e2ef5c0` |
| `codec-apply-peak-reviewed-test-transcode.log` | `4b5cc88c31b2e4396f75551cb33af36c0a9939bcd136630e4084c2a3a1f89d04` |
| `ng-apply-peak-reviewed.pcap` | `a4967f5d6773f3729e80ca6acf4f69e96e738a2c9cb41d49cdcac5e7a0ffaad7` |
| `ng-codec-apply-peak-trace-daemon.log` | `34cb327bc88fd6cc12c3d58a3d5d22d3a0578db0bf15cb71582899569c5eb786` |

### Retenção da capacidade durante a aplicação

O patch `12.5.1.31-hold-codec-quota-envelope.patch` separa o vetor confirmado da capacidade efetivamente retida. `begin` adquire atomicamente, por classe, o máximo entre o confirmado e o limite superior fornecido para a aplicação. O dono da reserva segura o `master_lock` da chamada, e o pool usa seu mutex para validar e cobrar o vetor inteiro. `finish` recebe o vetor a conservar, valida todas as dimensões antes de liberar capacidade e mantém a transação pendente se alguma dimensão exceder a retenção. Passar `NULL` restaura a cobrança anterior após preservar ou restaurar a mídia. O teardown devolve toda a capacidade retida uma vez. A quota legada por sessão ainda usa o mesmo vetor na aquisição e na confirmação.

Em namespace local, `lab/check-p2-codec-usage.py --section-peak` confirmou o caminho `1 → 2 → 1` em G.729 → PCMA. O ensaio aplicou a primeira mudança SDP isoladamente, consultou a mídia, aplicou a segunda e comparou o estado final com o de uma oferta combinada. Esse replay confirma os estados de cada prefixo. A passagem interna de uma única oferta ainda não tem instrumentação para medir o pico em tempo real.

`lab/check-p2-codec-usage.py --port-rollback` usa um RTPengine em loopback com `--table=-1 --delete-delay=0 --port-min=20000 --port-max=20007`. A chamada inicial instalou duas conversões em cada direção PCMA ↔ G.729. A reoferta com mudança de porta e `no port latching` retornou `Ran out of ports` e `list` ficou vazio. O caminho upstream destrói a chamada ao falhar na alocação. A sonda exige a preservação da chamada, das conversões e das portas anteriores. O gate de promoção também exige RTP contínuo nas duas pontas após recusa e readmissão. [Aplicação e tratamento de erros no upstream](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call_interfaces.c)

O teste nativo com `UBSAN_OPTIONS=halt_on_error=1` confirmou recusa concorrente durante o pico, retenção parcial, readmissão, rejeição sem liberação parcial acima do limite adquirido e teardown repetido. Passaram os 17 casos locais e a suíte upstream. `lab/check-p2-rtp-limits.py codec-race`, com `--max-codec-transcoding-sessions=1` e `--offer-timeout=4`, confirmou que a associação inválida devolve a reserva, apenas um dos dois concorrentes usa o slot e a expiração libera a vaga. Passaram também a regressão das projeções NG e quatro chamadas SIPp PCMA ↔ G.729 e PCMU ↔ G.729 nas duas variantes, com 20 de 20 janelas de tom por ponta. Os registros SIPp estão em `.worktrees/rc2-private-artifact/quota-envelope-PCMA` e `quota-envelope-PCMU`.

| Evidência em `.worktrees/rtpengine-planner-source` | SHA-256 |
|---|---|
| `rtpengine-codec-quota-envelope-final` | `74f852a14e9d91af58bac70ddebdfba23ef2b8d54b76a5990820849f53e2a303` |
| `codec-quota-envelope-final-test-transcode.log` | `06cf7afdb9901902b34b3669280a5bb26e072dcdd776e9c46436e643e58b6cd5` |
| `ng-section-peak-quota-envelope.pcap` | `e4e49fb620bd22cc04b5e390ade097f54eca85791da7be2bd6e63ad32b7ef2e1` |
| `ng-codec-quota-envelope-legacy.pcap` | `dfe9cdad2728c35f99b308aa99ea658db1f2aebf0df7a6dedcfb075300ce9f46` |
| `ng-rollback-assertion.pcap` | `cdde90ef99750d6b6acc988701b3781d12f39a4fe1a1a078a5b842958a386d9f` |

### Admissão direcional em uma instância NG de bancada

O patch `12.5.1.31-admit-codec-directions.patch` liga o pico projetado a um pool por processo. `--codec-direction-limits=2,0,1,1` configura, nesta ordem, PCMA → G.729, PCMU → G.729, G.729 → PCMA e G.729 → PCMU. O valor `0` bloqueia a classe e `-1` deixa a classe sem teto. O modo começa desabilitado e, quando habilitado, exige um daemon NG sem CLI, HTTP, Redis ou protocolos legados. O despacho NG aceita as operações de oferta, resposta, consulta e remoção e recusa comandos que poderiam instalar handlers por fora da admissão. Anúncios de gravação também são recusados antes da aplicação.

Cada oferta deve trazer `codec-transaction` como uma geração inteira positiva e crescente por Call-ID. As respostas devem usar a mesma geração. Somente uma resposta correlacionada com `codec-final: 1` pode liberar a capacidade retida para voltar ao estado anterior. A geração mais alta encerrada impede uma oferta atrasada de reabrir a transação enquanto a chamada existir. O cache do protocolo trata a retransmissão com o mesmo cookie. Uma transação pendente ocupa o Call-ID até a resposta final, o DELETE do ramo ou o encerramento da chamada. O timeout de oferta inicial libera a reserva ao encerrar a sessão. Uma reoferta pendente numa chamada com RTP ativo depende do controlador para enviar o desfecho ou remover o ramo.

O pool é adquirido sob o lock de escrita após validar o diálogo e preparar os sockets. O RTPengine pode recusar por limite antes de aplicar o SDP. Após aplicar o SDP, ele mede as conversões instaladas e conserva o maior valor por classe enquanto houver possibilidade de voltar ao estado anterior. A confirmação reduz a reserva ao uso observado. Uma falha de reescrita tardia pode alterar o grafo apesar do erro NG, e a reserva continua cobrindo o estado anterior e o observado. O teste de bancada aceita uma negociação pendente por Call-ID.

Em Debian 13 amd64 offline, `lab/check-p2-codec-usage.py --direction-admission` com limites `2,0,1,1` confirmou recusa do pico 2 com capacidade 1. Nas portas anteriores, as quatro direções das duas seções receberam 10 pacotes antes e 10 após a recusa. A ordem inversa foi admitida. A reoferta com erro tardio de reescrita e a resposta provisória conservaram a vaga anterior. A confirmação com geração correlacionada reduziu a reserva, e foram rejeitados geração antiga, geração não inteira, indicador final inválido, SDP duplicado e comandos fora do modo. DELETE completo, remoção seletiva de ramo e expiração liberaram capacidade. Com ofertas concorrentes, apenas uma foi admitida. A sonda de expiração usou `--offer-timeout=4 --silent-timeout=8 --timeout=8` e o teardown deixou a lista NG vazia.

Passaram a suíte upstream, os 17 casos nativos sob UBSan, as projeções com a quota desligada e oito controles negativos de partida. As quatro chamadas SIPp com a configuração padrão passaram com 20 de 20 janelas de tom por ponta. Na primeira passagem PCMU concorrente com as demais suítes, a verificação da captura encontrou 172 pacotes de um sentido. O RTPengine contabilizou 200 pacotes por entrada e saída e o `tcpdump` registrou 219 descartes na captura. A repetição exclusiva confirmou 200 pacotes e tons nas duas variantes. Os registros estão em `.worktrees/rc2-private-artifact/codec-directions-PCMA`, `codec-directions-PCMU` e `codec-directions-PCMU-serial`.

| Evidência em `.worktrees/rtpengine-planner-source` | SHA-256 |
|---|---|
| `rtpengine-codec-directions-verified` | `0f35515bd0ee41dbf3107a74ddff09302f5ed05d94f6bf6024bf5558204437e7` |
| `codec-directions-verified-test-transcode.log` | `a8666596878f05b3b7c568680a3c6346955df5262a287fc6c487fc1a5ecf6e51` |
| `ng-direction-admission-verified.pcap` | `c07e2b7b1e97bff827a60f1c51292d8f5c72313d2967a70a65104e5193aa13c3` |

### Confirmação da reserva NG pelo OpenSIPS

O piloto usa `codec_transactions=1` em `rtp_relay` e `--codec-direction-limits` no RTPengine. A configuração padrão mantém ambos os modos desabilitados. O escopo do piloto é o primeiro INVITE de um contexto B2BUA com oferta SDP no INVITE e um nó por conjunto RTPengine. O OpenSIPS exige que o daemon devolva a geração e o indicador de resposta final como inteiros depois de aplicar a admissão. O daemon atualizado recusa esses campos quando a admissão está desligada.

O OpenSIPS associa a reserva ao identificador da transação TM de entrada depois de registrar o callback de resposta. A oferta, o 183 e o 200 usam a mesma geração. Se o 200 chegar sem SDP, o OpenSIPS envia ao daemon o SDP da resposta provisória já admitida para confirmar a reserva e entrega o 200 sem corpo ao originador. Um 183 que falha na ancoragem segue sem SDP. A transação conserva o alvo de mídia enquanto a limpeza estiver pendente, para permitir a repetição do DELETE no encerramento B2BUA.

Em contêiner Debian 13 amd64 sem rede externa, `lab/verify-rc2-g729-accounting.sh` exercitou as duas variantes RC.2 com `LUMINOR_LAB_CODEC_TRANSACTIONS` em `bodyful`, `bodyless`, `off`, `denied`, `disabled`, `unconfirmed` e `multi`. Em PCMA ↔ G.729, cada chamada positiva teve 200 pacotes RTP por ponta e 20 de 20 janelas de tom. Os payloads coincidiram entre variantes e o modo padrão continuou sem os novos campos NG. Na recusa do 183, a captura mostrou 183 e 486 sem SDP. O daemon atualizado com quota desligada, o daemon anterior sem confirmação e o conjunto com dois nós devolveram 503 ao originador, sem INVITE de saída. Todos os cenários terminaram com a lista NG vazia. O modo `unconfirmed` usa o binário anterior `rtpengine-codec-directions-verified`.

Em PCMU ↔ G.729, a repetição dos modos `bodyful`, `bodyless`, `off` e `denied` confirmou os mesmos resultados de SIP e NG, a equivalência dos payloads positivos e 20 de 20 janelas de tom por ponta nas duas variantes.

`lab/check-p2-codec-usage.py --direction-admission` também verificou o eco da geração, o pico por classe, 10 pacotes por sentido e seção antes e depois da recusa, a retenção provisória, a readmissão, a expiração e a concorrência. O controle negativo da API NG com quota desligada retornou erro sem alterar a lista de sessões. A primeira build desse controle encerrou o processo ao sair antes de inicializar a estrutura de flags. Após mover a validação para depois da inicialização, passaram as sondas NG com a build normal e com UBSan configurado para interromper no primeiro erro, além dos 17 ensaios nativos e da suíte upstream.

| Evidência local | SHA-256 |
|---|---|
| `rtpengine-codec-confirmed-v2/rtpengine` | `b3b88ace9204692cdfb1f0a48db777699b64967141e5214f5a66440d51e4c095` |
| `rtpengine-codec-confirmed-ubsan/rtpengine` | `2ea7d44b5aa61c800015b3199a8ca52ebfc7487cda3a84d6376a26e787d6ea27` |
| `rtpengine-codec-confirmed-ubsan/test-transcode.log` | `e00da03da84846195859ff7756ca79798527f57d9558c461b198f2abf345f2db` |
| `opensips-codec-transactions-confirm-v5/modules/rtp_relay.so` | `cf6e4a6a3eec6b98030e93c16785e22e14b02513891233716b6ee690e0c0d8d4` |
| `opensips-codec-transactions-confirm-v5/modules/rtpengine.so` | `97eb542fb5f23a89013ee85d6fc0fbcc135fa09cb568c4b051b291744c8d2328` |
| `rtpengine-codec-confirmed-v2/directions.json` | `a1c8d68915ca68df3b820a1d45d56e593530f8755f5b159d68331b91b4edf6f9` |
| `rtpengine-codec-confirmed-v2/disabled.json` | `f1ceba157536c09d559cea95996f0901e8f4faa350d43eb3beec53bea4792a83` |
| `opensips-codec-tx-v5-bodyless/reference/call.pcap` | `b6b71657309179c3ac2482d7274428e3e78b79622b31898afa9cf5e761f6cce2` |
| `opensips-codec-tx-v5-denied/reference/call.pcap` | `8ebbc526a2991d04adfb142548c399b4686e1cc89c36496bf246a49eed65f2e8` |
| `rtpengine-codec-confirmed-v2/late-rewrite-rtp.json` | `e5583397ef9d88a20359d1888753fa99e691d6cc6fce9a526e5fdde33134db9c` |

Binários e resultados NG estão em `.worktrees/rtpengine-planner-source`. Capturas, logs SIPp e amostras de áudio estão em `.worktrees/rc2-private-artifact`, nos diretórios por modo e variante.

A sonda de reoferta NG enviou 10 pacotes por ponta antes e depois de `Error rewriting SDP` em uma chamada estabelecida PCMA ↔ G.729. Antes do erro, ambas as pontas receberam os 10 pacotes. Após o erro, as portas originais sumiram da consulta e ambas receberam zero pacotes. O pool conservou uma vaga por direção e o DELETE esvaziou a lista. Esse resultado mantém a renegociação fora do piloto.

Para reproduzir o gate, inicie o candidato com `--codec-direction-limits=2,0,1,1`, NG em `127.0.0.1:2223` e interface RTP `192.168.56.20`, em namespace com apenas loopback e os endereços locais `192.168.56.20`, `192.168.56.30` e `192.168.56.40`. Execute `python3 -B lab/check-p2-codec-usage.py --late-rollback`. O critério exige 10 pacotes por ponta nas portas originais depois da recusa, com o mesmo vetor instalado e reservado. A build anterior à recusa antecipada retornou código 1 e registrou `[0, 0]`. A regressão de admissão e os ensaios de esgotamento total e parcial das portas passaram nessa bancada.

A revisão de arquitetura definiu o próximo corte em um diálogo confirmado, um nó e uma reoferta por vez, com portas e pernas estáveis. O RTPengine precisa preservar o grafo ativo até a decisão de confirmação ou abandono da geração, com desfecho idempotente consultável depois de perda NG. Retry, ramos paralelos e perda de mensagens permanecem pendentes de homologação.

Em build descartável do OpenSIPS 3.6.10, a bancada injetou falhas separadas no registro de resposta de entrada, de requisição de saída e de conclusão de saída. Nas duas variantes RC.2, os seis ensaios retornaram SIP 503, sem INVITE de saída, sem oferta NG e com lista de sessões vazia. Em falha de registro de conclusão, o OpenSIPS agora libera o parâmetro em memória compartilhada, pois a transferência de propriedade ao TM depende do sucesso da inscrição. A regressão em build normal confirmou chamadas PCMA ↔ G.729 com o piloto ligado e desligado, 200 pacotes por ponta e 20 de 20 janelas de tom.

O SHA-256 de `opensips-codec-transactions-tm-free/modules/rtp_relay.so` é `84c0ff5964b78df2e003ead27915f8f13178c7a56459d8d6d008f07b3fbc5ffd`. A build injetada `opensips-codec-tm-failure-fixed/modules/rtp_relay.so` tem SHA-256 `546f01333c2cbfdc5e74150c8c717b5f8209f02c2fa8abf696757f572782e50c`. O injetor local está em `.worktrees/rtpengine-planner-source/inject-codec-tm-failure.local.py`. Capturas e logs estão em `.worktrees/rc2-private-artifact/opensips-codec-tx-fixed-injected-{inbound,outbound,completion}`.

### Perda transitória do DELETE NG

Um proxy UDP de teste descartou as duas transmissões com o primeiro cookie de DELETE após recusa do 183. Antes da correção, o timeout retirou o daemon da seleção, as novas tentativas ficaram sem alvo e a lista NG reteve uma sessão.

A limpeza da geração inicial pendente agora pode executar DELETE no conjunto e na URL já fixados durante a indisponibilidade transitória. Um erro conserva a obrigação de limpeza. O estado de aborto impede uma resposta tardia de reativar a negociação. A seleção de novas ofertas conserva o controle de saúde. Um bloqueio administrativo confirmado antes de uma nova tentativa impede esse DELETE. Uma requisição que já passou pela checagem pode estar em curso quando o MI responder.

Nas duas variantes RC.2, o segundo DELETE alcançou o mesmo daemon, deixou a lista NG vazia e uma nova oferta NG foi admitida antes da expiração. Com um 200 tardio do destino, o originador recebeu 503 sem SDP, o destino recebeu ACK e BYE e o tráfego NG conteve apenas a oferta e a resposta provisória recusada. Os controles via MI Unix aceitaram `enable=0` e `enable=2`. Em ambos, o proxy descartou o primeiro DELETE, observou zero DELETE encaminhados e a lista conservou a sessão durante a janela de teste.

O módulo normal `opensips-codec-transactions-pinned-cleanup/modules/rtp_relay.so` tem SHA-256 `d4faf2d359e0064b27abf6fd4b1b743093f999d1264f1e2eaf16c80df7815632`. O `rtpengine.so` da mesma build tem SHA-256 `2d7c5daa34dc977035ad0c16ce5ff3cfd46cb5aeeb0304b5579594988bccb424`. Em `.worktrees/rc2-private-artifact`, as capturas de referência dos ensaios `opensips-codec-delete-loss-matrix-recover` e `opensips-codec-delete-loss-matrix-late` têm SHA-256 `e9899dbf037b2193b74c555952693d569602558d851d0f3f653dccb07c4787c1` e `531de0f57468f98da63ec5a09c7f3ec9021f9c9169f231a77ce4b3de042887b8`. O proxy `codec-delete-loss-proxy.local.py` e os cenários `verify-codec-delete-loss-{matrix,late}.local.sh` estão em `.worktrees/rtpengine-planner-source`.

Perda persistente do transporte, perda após aplicação de uma reoferta e recuperação após reinício continuam pendentes. A readmissão medida foi direta pelo NG. A elegibilidade do nó para novas chamadas SIP continua sujeita à verificação de saúde existente.

### Recusa antecipada de reoferta sem stream utilizável

Em uma reoferta NG de sessão SDP única em diálogo estabelecido, o planejador usa os índices selecionados por MID para prever o primeiro stream que a reescrita pode usar. Se todas as seções selecionadas foram rejeitadas e nenhum primeiro stream fora da seleção preserva socket, o daemon devolve `Error rewriting SDP` antes de preparar portas, iniciar a reserva direcional ou alterar o diálogo. Uma mídia utilizável que a reoferta omitiu continua disponível para a reescrita, como no fluxo anterior.

Com UBSan configurado para interromper no primeiro erro, `--late-rollback` registrou 10 pacotes por ponta antes e depois, os mesmos vetores e as mesmas portas. Uma resposta da geração recusada foi rejeitada por falta de oferta pendente. A mesma geração foi admitida em nova oferta válida. O controle com a única m-line apontando para o segundo MID preservou a porta da primeira seção omitida. Passaram a regressão de admissão, o controle de quota desligada, os 17 ensaios locais e a suíte upstream.

O mesmo binário passou em 12 chamadas SIPp de PCMA e PCMU ↔ G.729 nas duas variantes RC.2, com 200 com SDP, 200 sem SDP e modo padrão. Cada ponta recebeu 200 pacotes e passou nas 20 janelas de tom. Os payloads coincidiram entre variantes. As capturas estão em `.worktrees/rc2-private-artifact/opensips-codec-preflight-sdp-{PCMA,PCMU}-{bodyful,bodyless,off}`.

Em `.worktrees/rtpengine-planner-source/rtpengine-codec-preflight-sdp`, o SHA-256 do daemon é `780de232ec4a7345442be3b4ee6befee9879408d9e1171b5ca20166fd5453d51`. O relatório `late-rewrite-rtp.json` tem SHA-256 `cf772c5e71428810ae9ef2c08cbcc1a9b3758c52714ab9bd6948f3efa3a6d611`. Falhas que ainda ocorram depois de alterar o grafo, confirmação ou perda NG durante uma renegociação continuam sujeitas ao gate de restauração.

### Falha de reescrita depois da aplicação do grafo

Uma build descartável injetou erro após aplicar a geração 2, em reoferta válida que desativava a primeira seção e mantinha a segunda utilizável. A sonda mediu 10 pacotes por ponta antes da reoferta e zero nas portas originais após o erro. O vetor instalado caiu a zero, a reserva reteve uma vaga por direção e o DELETE esvaziou a lista. A sonda distingue essa interrupção da recusa antecipada por ausência de stream utilizável.

Em `.worktrees/rtpengine-planner-source/rtpengine-codec-injected-after-apply`, o daemon da prova tem SHA-256 `344ea7200650e24fdfced4fd1b08b5256bccf9484160af7ef5931cbc2533b4d1` e o relatório `after-apply-rtp.json` tem SHA-256 `4c7116f18b9f53ee22e584b790e1619fba67cf5520761c3c61e9d220a713933e`. O injetor `inject-rewrite-after-apply.local.py` e a sonda `rewrite-after-apply-rtp-probe.local.py` estão em `.worktrees/rtpengine-planner-source`.

Em outra build descartável, a injeção atingiu apenas a proposta com a primeira m-line em porta zero. Reaplicar os SDPs confirmados via NG na geração pendente recuperou os endpoints, as portas, os vetores e os 200 pacotes por ponta do ensaio de áudio. Durante a falha chegaram zero pacotes. Após a reaplicação, a sequência saltou 11 posições enquanto o timestamp avançou 160 amostras. Os tons passaram em 19 de 20 janelas nas duas pontas, contra 20 de 20 antes da falha. A recuperação observada ainda tem evidência de descontinuidade. Identidade dos descritores, aprendizado de endpoint, contextos por SSRC, perda do recibo e requisição iniciada pela perna oposta continuam pendentes.

O relatório `rtpengine-codec-rewrite-replay/replay-rtp-continuity.json` tem SHA-256 `d2f1519114072e61a6e741f4c457855a96b63ae26512714c80c818468d2739ea`. O injetor `inject-rewrite-replay.local.py` e a sonda `replay-codec-rtp-continuity.local.py` estão em `.worktrees/rtpengine-planner-source`.

### Estado do formatador SDP até a conclusão da reescrita

`sdp_replace` trabalha com cópias temporárias para a versão da origem e o nome da sessão. A versão, o nome e o cache da saída são publicados no monólogo de destino após a reescrita concluir com sucesso. O teste nativo percorre o cabeçalho e provoca falha na associação da primeira m-line, depois de formatar o nome e a origem. O nome, a versão e o cache permanecem como estavam na entrada da função. Nos controles de sucesso, a primeira saída usa a versão corrente, a repetição normalizada mantém a versão e o incremento forçado avança uma unidade.

Em contêiner Debian 13 amd64, passaram os 18 ensaios nativos com UBSan, a matriz NG, 12 chamadas SIPp de PCMA e PCMU ↔ G.729 e um re-INVITE TLS/SDES no modo padrão. O ensaio TLS autenticou e decifrou 200 pacotes SRTP por ponta antes do re-INVITE e recebeu 200 por ponta nas portas renegociadas. Os tons passaram em 20 de 20 janelas nas duas pernas em cada etapa e o teardown deixou a lista NG vazia. O controle de versão NG produziu `5, 5, 6` com o mesmo nome de sessão nas duas builds.

Em `.worktrees/rtpengine-planner-source`, o daemon `rtpengine-codec-staged-sdp/rtpengine` tem SHA-256 `a3b269bfbee7253526d2df2ca8ffff890868988dc9e58853746bc72531a39d95`. O `test-transcode.log` tem SHA-256 `025c9b53a28bbfd2e504aaa91c2cf414c64ffb8924ac2a82cc960a3035f08e31` e a captura local `sdp-staged-tls-sdes-python313/call/call.pcap` tem SHA-256 `15259cb47a95615252a7eaf2d15980566b93a304f58a5c883075f4607c8bc70a`. A aplicação de metadados O/A pelo chamador começa antes de `sdp_replace`. A preparação do grafo anterior à publicação e o desfecho de geração continuam em desenvolvimento.

### Publicação do SDP após contabilizar a admissão

`sdp_prepare_replace` devolve os metadados preparados com propriedade explícita de memória. Quando a reescrita e a contabilização passam, `sdp_commit_replace` publica versão, nome e cache e `save_last_sdp` transfere a oferta ou resposta de entrada ao monólogo. Ambos executam sob o mesmo lock de escrita. O teste nativo confirmou que descartar até uma SDP válida deixa o estado anterior intacto.

Na sonda NG com falha injetada depois da preparação, a versão candidata já havia avançado e o cache candidato estava alocado. Antes do teardown, a sonda verificou que versão, nome, cache e SDP de entrada continuavam com os valores anteriores. O daemon respondeu erro e encerrou a sessão como previsto pelo gate de excesso. O caminho ainda encerra a chamada se a contabilização falhar após aplicar o grafo.

Em `.worktrees/rtpengine-planner-source`, o daemon `rtpengine-codec-prepare-sdp/rtpengine` tem SHA-256 `38b8629b42481221d32ad9a1366596d339bda2781890e161862494e42fb29b2a` e seu `test-transcode.log` tem SHA-256 `94fc253acc3aee92eb18bd22123928a8d0424302c38ec1a61c61b082e791c9dc`. O relatório injetado `rtpengine-quota-after-sdp/quota-after-sdp.json` tem SHA-256 `a2cc530009923b392253208170b679927696d5fb0f9863f457a5407602771f86`. O injetor e a sonda locais são `inject-quota-after-sdp.local.py` e `quota-after-sdp-probe.local.py`.

A build com UBSan repetiu as 12 chamadas G.711 ↔ G.729 e o re-INVITE TLS/SDES padrão com 200 pacotes por ponta antes e depois e zero sessões ao fim. A captura `prepare-sdp-tls-sdes-verified/call/call.pcap` tem SHA-256 `62ef8566812d13435e7146d532236483ed9055ad307b04a57d8d412d85078401`.

A primeira comparação usou uma vista destacada construída **após a aplicação** de uma reoferta RTP/AVP com uma seção ativa, RTP e RTCP separados e portas fixas. A oferta alterou o codec de PCMA para PCMU, a direção e o `ptime`. Com dois parses independentes e o mesmo estado SDP confirmado, a vista com o codec store copiado e sockets emprestados para leitura renderizou os mesmos bytes do grafo aplicado. O daemon da prova tem SHA-256 `99e9ae4a1efc9976aeb727a0794a917cf6d4a4fa66a846e3efc072956b205acd` e o relatório `rtpengine-detached-sdp-view/detached-view.json` tem SHA-256 `023475d55d2b07dfaa26cb7b47958eb6767dbabcea6d5a5862def0a22caa5dde`. Os arquivos locais `inject-detached-sdp-view.local.py` e `detached-sdp-view-probe.local.py` estão em `.worktrees/rtpengine-planner-source`.

A segunda prova registrou o protocolo, o `ptime` e a sequência de payloads no planejador antes da aplicação. Após aplicar a mesma reoferta, esses campos coincidiram e a comparação em bytes da vista construída após a aplicação permaneceu verde. A build `rtpengine-planned-sdp-view/rtpengine` tem SHA-256 `b11dc4ffa54c4306d80d704a7a09e8a015a5cbc4f910ca1a1237f7d3bd070010`. O registro `ng-render-version.log` da mesma prova tem SHA-256 `30def4492c7cd0bfd7288e6c1485ed61c4bfea03bd23c6cbe750aa744201c64f`.

A terceira prova verificou que os IDs dos sockets RTP e RTCP escolhidos pelo plano coincidiam com os descritores do grafo aplicado. Em seguida, a build instrumentada renderizou a partir de uma cópia dos codecs planejados e dos sockets do mapa existente **antes de alterar o grafo**, sob o lock de escrita. Os bytes coincidiram com a aplicação de referência. A reoferta da prova passou de PCMA para PCMU e mudou a direção e o `ptime`, sem trocar os sockets. A build `rtpengine-render-before-media-apply/rtpengine` tem SHA-256 `d1e8e7b598c62c93cb2400499d6adde3b77bbbc818d64fbc6de9c82694b3b111`. O registro `ng-render-version.log` dessa build tem SHA-256 `0e5e298a5a970c8b0cca77b7f7e9a2bb13a70a62b464a4f65c926192f1fb0117`. Os injetores locais são `inject-planned-sdp-sockets.local.py` e `inject-sdp-before-media-apply.local.py`.

### Preparo antecipado da reoferta NG estabelecida

O patch `12.5.1.31-prepare-established-offer-sdp.patch` integra a vista ao fluxo NG com admissão direcional. O recorte exige diálogo estabelecido, uma seção de áudio RTP/AVP sem MID, atributos extras ou mux, assinatura de mídia direta e os mesmos descritores RTP e RTCP. A revisão independente identificou que `passthrough` muda o tratamento dos atributos de sessão. A regressão reproduziu a perda de `a=sendrecv` na seção de sessão da build anterior à guarda. A versão revisada usa o fluxo normal nesses pedidos, ao adicionar ou remover um atributo de extensão e quando o destino muda de portas.

O pedido é dono da cópia dos codecs e dos bytes e metadados preparados. Os sockets são emprestados para leitura sob o lock de escrita da chamada. A formatação acontece antes de `call_codec_direction_begin` e qualquer falha nesse ponto descarta o resultado e libera apenas a reserva legada adquirida pelo pedido. A reoferta publica o SDP preparado e os metadados após aplicar a mídia e contabilizar a quota. A fonte Debian 12.5.1.31 tem licença GPLv3. O caminho upstream usa a mídia aplicada para formatar o SDP. O patch pode ser retirado quando a versão adotada permitir o mesmo preparo anterior à aplicação.

Em Debian 13 amd64, com UBSan e namespace sem rota padrão, `lab/check-p2-prepared-offer-sdp.py --advertised-address 192.168.56.21` passou com a interface anunciada `192.168.56.20!192.168.56.21`. A variante com `--inject` descartou o preparo da geração 2 após a formatação. Conferiu o mesmo vetor e as mesmas portas e recebeu 10 pacotes PCMA em cada ponta antes e 10 depois da recusa. A nova oferta na mesma geração mudou para PCMU, 30 ms e `sendonly`, com versão 5 → 6 e nome confirmado. Nas gerações 2 e 3, o comparador confirmou os bytes, a versão e o cache contra a formatação após aplicar o grafo. As demais gerações exercitaram a reescrita normal. As duas variantes terminaram sem sessões. Passaram as 18 fixtures locais do builder e as sondas `--direction-admission` e `--late-rollback`.

Em `.worktrees/rtpengine-planner-source/rtpengine-established-offer-sdp`, os SHA-256 são `318115060cf86ad03c73ac6a69bc69f0d81030b15669e50e0b83dd6f38f6569c` para `rtpengine`, `31029a53dc93f944298be7c681d7e2d7c37d7c5a8ba1ed50faaa05bc3198a251` para `rtpengine-instrumented`, `ecdb88bea255a16a98835023307124371c9ea87ff80524ef78f8f931919b2ee9` para `fixture-normal.json` e `e189787be378ed4371c2503ebf57cd66bb21d8d485761f3d8d07e45ad8473678` para `fixture-injected.json`. O runner `check-established-offer-sdp.local.sh` e o injetor `inject-established-offer-sdp.local.py` estão no diretório pai.

Passaram 12 chamadas SIPp PCMA e PCMU ↔ G.729, nas duas variantes, com admissão desligada e com final SIP com e sem SDP. As capturas verificaram 200 pacotes por ponta e tom em 20 de 20 janelas. A primeira execução PCMU com final SDP registrou 110 pacotes convertidos e 17.520 amostras na coleta durante a chamada. Na coleta após o término, ambas as direções tinham 200 pacotes e 32.000 amostras. O critério de contadores ativos permaneceu estrito e a repetição isolada passou. Nos diretórios irmãos `established-offer-sipp-retry-bodyful-PCMU/reference` e `established-offer-sipp-retry-bodyless-PCMU/optimized`, as capturas `call.pcap` têm SHA-256 `f77b68529a5cafe5a8b066c0353b739b9ca3c138e7e582c8eabc56115478501c` e `5a80bf20cca405b09a6c85d4b159a3c63d7cc43d0f4b61b85d14d0da4e4ba5f2`.

O gate de continuidade exige manter o grafo confirmado até o desfecho da geração, inclusive se houver falha após aplicar a mídia ou perda da resposta NG. A ativação em renegociação do piloto OpenSIPS segue pendente.

### Continuidade enquanto a geração aguarda resposta

A sonda `pending-direction-continuity.local.py` enviou PCMA de 20 ms em ambos os sentidos durante uma reoferta `sendrecv` → `sendonly` com portas e payload fixos. Em Debian 13 amd64, no candidato `3b2aab6` com UBSan, as duas pontas receberam 20/20 pacotes antes da reoferta. Enquanto a geração 2 ainda esperava uma resposta final, as pontas receberam 0/40 e 40/40. Após a confirmação com `recvonly`, receberam 0/36 e 36/36. A sonda conferiu sequência, SSRC, timestamp e payload dos pacotes recebidos. As portas e a reserva permaneceram iguais e o DELETE deixou zero sessões.

Ao descartar a primeira resposta NG da oferta, a retransmissão do mesmo datagrama recuperou uma resposta idêntica. Um novo cookie com o mesmo pedido recebeu o mesmo conteúdo. Uma nova geração durante a pendência foi recusada. A igualdade das respostas com cookies distintos mede apenas o conteúdo retornado. O relatório `rtpengine-established-offer-sdp/pending-direction.json` tem SHA-256 `6a606b5ca4ded72b66538a7126f8c6d12a08e9b939f79d23b74105543ad08a78` e o runner local é `check-pending-direction.local.sh`.

A revisão da próxima etapa identificou que a aplicação da oferta desconfirma streams e reconstrói sinks. Em mudanças de codec, o encerramento dos handlers também libera estado de SSRC e buffers. O primeiro ensaio de adiamento deve preparar somente uma mudança de direção, manter ambas as pernas ativas durante a pendência e após o descarte da geração e aplicar a direção uma vez após a resposta final. A recusa SIP, o reply NG perdido e a mídia provisória exigem ensaios independentes.

Em uma build exclusiva de bancada, o ensaio preparou o SDP de `sendonly` e adiou a aplicação no grafo. As duas pontas receberam 20/20 pacotes antes da oferta, durante a geração 2, após seu descarte e durante a pendência da geração 3. Após a resposta final da geração 3, os destinos receberam 0/40 e 40/40, conforme a direção negociada. O log registrou um descarte e uma aplicação. A sonda descartou o primeiro reply NG da oferta e o primeiro reply final e recuperou ambos com o mesmo cookie. O retry da oferta com novo cookie recuperou seu SDP preparado. As portas foram estáveis e o DELETE deixou zero sessões.

Em `.worktrees/rtpengine-planner-source/rtpengine-pending-direction-owned`, os SHA-256 de `rtpengine`, `deferred-direction.json` e `deferred-direction.log` são `0e608e20748283bc6370ae6a220b1d30d31717f10b14209ca5250518f5f75a70`, `792fea9042d75b7c90b2880b22cad6cdf853475c21bef7fc8481bbd313503795` e `58fa2ed5025d8ddf628fb9fcd569272564dc2223371a94afe0a96e1d7dcd2510`. O injetor `inject-pending-direction.local.py`, a sonda `deferred-direction-continuity.local.py` e o runner `check-deferred-direction.local.sh` estão no diretório pai.

A extensão instrumentada com UBSan repetiu o descarte e a confirmação com novos cookies. As duas solicitações recuperaram o recibo terminal intacto. O log registrou uma única aplicação na geração 3. Os contadores RTP e as portas mantiveram o resultado da prova anterior, e o DELETE deixou zero sessões. Em `.worktrees/rtpengine-planner-source/rtpengine-pending-direction-receipt`, os SHA-256 de `rtpengine`, `deferred-direction.json` e `deferred-direction.log` são `1ccc449ef40036ad0fc473d224316a6d425d59c67072ed51bd49dd7fdf1d0243`, `55919af41472214921d351aaa6f2b3946f3e7456f5a5d84bab30c219df372d03` e `a504503862151180d0fb4f76d5fb014ec7ac70c214de0c5532a62f6fde3580d5`. O experimento usou comparação de corpo SDP, operação, geração e tags.

O controle demonstrou que essa primeira comparação aceitou um novo cookie com o mesmo SDP e a opção adicional `replace=origin-full`. Em outra build de bancada, o SHA-256 do pedido NG completo, excluído o cookie, vinculou o recibo às opções. A repetição fiel recuperou oferta, descarte e confirmação. A alteração dessa opção foi recusada na pendência e após o commit, com uma única aplicação, os mesmos contadores RTP e zero sessões após o DELETE. Em `.worktrees/rtpengine-planner-source/rtpengine-direction-fingerprint`, `rtpengine`, `deferred-direction.json` e `negative-control.log` têm SHA-256 `a02e50da458f990cab0b7b77c826452f4726f4855597ac791a755d476441ac2e`, `46dd0444b553594ed2095458a0ea07ca6363356320ea88354acf438dcfbe4649` e `2915655c23da62cf2c9baeb8d90c70dbcd8fe4c44cee129344ea5722ee5abcbe`. A sonda `direction-fingerprint-continuity.local.py` usou JSON no namespace. A integração precisa delimitar a vida útil do recibo.

A sonda `direction-fingerprint-bencode.local.py` repetiu a prova com pedidos bencode. O relatório `rtpengine-direction-fingerprint/bencode-direction.json` tem SHA-256 `7837cab1c0c27f9d6b2348526e83a2dbd6cd24f38c7ab5b55b5176d0f7d12977`. Em duas chamadas PCMA ↔ G.729 do piloto de INVITE inicial, o proxy de bancada `codec-final-loss-proxy.local.py` descartou a primeira resposta NG final depois de processada pelo RTPengine. Nas variantes Reference e Optimized, OpenSIPS retransmitiu o mesmo cookie e os mesmos bytes bencode e recebeu um reply idêntico. As chamadas passaram com 200 pacotes e 20 janelas de tom por ponta. Em `established-offer-sipp-final-loss-PCMA/{reference,optimized}/ng-final-retry.json`, o SHA-256 do pedido sem cookie é `8f279467c1ce1c31a19a44b28df6d40ba7078ec3b5ce034e97c5e62595fa4bde`. A prova cobre a retransmissão UDP dentro da operação OpenSIPS. Ainda falta exercitar o recibo quando a aplicação repete a operação após esgotar esse transporte.

#### Gate de integração do diálogo SIP

A revisão estática localizou o preparo em `rtp_relay_b2b_tm_req`, a entrega da resposta ao originador em `rtp_relay_b2b_local_reply` e o desfecho da transação de saída em `rtp_relay_b2b_tm_reply`. O piloto de re-INVITE precisa registrar identidade e geração nas duas transações SIP e usar a perna de origem e o nó RTP fixo. Em `488` ou `487`, deve descartar apenas a proposta correspondente. O `200` ao CANCEL exige aguardar a resposta final ao INVITE. A perda do reply NG após o `200` com SDP do destino exige recuperar o recibo de confirmação antes da decisão do B2BUA. O gate cobre também a reserva da memória para entregar esse SDP, pois a cópia em memória compartilhada do OpenSIPS pode falhar após confirmar. [Re-INVITE e respostas finais na RFC 3261](https://www.rfc-editor.org/rfc/rfc3261.html#section-14.1)

O transporte do piloto precisa construir um dicionário NG específico. O caminho genérico acrescenta `received-from`, pode acrescentar `via-branch` e permuta as tags conforme o evento SIP. O contrato de descarte exige as tags da oferta original. A revisão recomenda um bind privado e versionado do módulo RTPengine para as três operações, preservando a ABI pública do `rtp_relay`. O transporte deve validar geração, fase, flag final e presença de SDP no nó escolhido para a chamada. Timeout ou confirmação malformada deixa o desfecho indeterminado e exige repetir os mesmos bytes nesse nó. A limpeza por DELETE do INVITE inicial destruiria o grafo confirmado em um re-INVITE.

O primeiro recorte verifica uma mudança exclusivamente de direção em PCMA RTP/AVP, em cada sentido, com codec, endpoints e portas estáveis. A resposta final precisa respeitar a direção ofertada. O teste exige RTP bidirecional durante a pendência e após `488` ou `487`, sem BYE ao recusar a renegociação. Após um `200` com SDP, confirma a direção negociada uma vez mesmo com retransmissão, ACK em ambas as pernas e zero sessões após o BYE de encerramento. Casos com resposta provisória SDP e oferta tardia entram em gates próprios. [Direções na RFC 3264](https://www.rfc-editor.org/rfc/rfc3264.html#section-6.1)

#### Contrato NG para a alteração de direção

O patch `12.5.1.31-defer-codec-direction.patch` aceita `codec-defer=1` na oferta de uma chamada confirmada em modo de admissão direcional. A resposta `codec-phase=prepared` devolve o SDP de saída e conserva o grafo confirmado. O comando `codec abort` recebe `call-id`, tags da oferta e `codec-transaction` e retorna `codec-phase=aborted`. Um `answer` final correlacionado prepara a saída antes de ajustar os sinks RTP e anuncia `codec-phase=committed`. A resposta deriva de um único commit sob o lock de escrita. A chamada guarda a proposta ativa e o último recibo terminal. Repetir os mesmos bytes NG com outro cookie recupera o resultado. Uma repetição com opções diferentes é recusada.

O caminho admite duas pernas diretamente inscritas, um áudio PCMA/PT 8 com RTCP dedicado, os mesmos endpoints e um socket por componente. A confirmação verifica novamente os quatro descritores e mantém os sinks RTCP. O SDP proposto precisa conservar a descrição confirmada da perna emissora, exceto direção e número da versão da origem. A versão continua sob responsabilidade do emissor. O caminho aceita `replace origin` e `replace session-connection`. As reescritas de versão, mídia provisória, mudanças de codec, kernel e persistência Redis exigem gates próprios. Sem `codec-defer`, a oferta segue pelo contrato anterior de admissão. [Versão SDP na RFC 6337](https://www.rfc-editor.org/rfc/rfc6337.html#section-5.2.5)

O upstream Debian 12.5.1.31, GPLv3, aplica a oferta ao grafo antes da resposta final. O patch pode ser retirado quando a versão adotada oferecer preparo e descarte correlacionados e recuperação do desfecho após perda da resposta NG. [Fonte Debian](https://deb.debian.org/debian/pool/main/r/rtpengine/)

Em Debian 13 amd64 offline, a build com UBSan passou as 18 fixtures do builder. `lab/check-p2-deferred-direction.py`, com `--table=-1`, `--codec-direction-limits=2,0,1,1` e loopback isolado, validou as duas pernas. Cada ponta recebeu 20 pacotes antes da oferta, durante a pendência e após o descarte. A confirmação manteve 40 de 40 no sentido negociado. A retomada recuperou 10 de 10 nas duas pontas, com SSRC e sequência preservados. RTCP cruzou o relay nos dois sentidos. O DELETE de uma chamada com geração pendente encerrou a sessão. Foram recusados resposta provisória, direção incompatível, tags trocadas, alteração de banda ou nome de sessão e versão de origem inválida. Os pedidos com opções de reescrita de origem e conexão retornaram versão do emissor e endereço do relay. O mesmo ensaio passou com bencode e recibos em novos cookies.

Em `.worktrees/rtpengine-planner-source/rtpengine-deferred-ng-final`, os SHA-256 do daemon, de `deferred-direction.jsonl` e de `bencode-deferred.jsonl` são `2ba9b9aab642c8635d419ef648fc0d977a3d09f5c719e416f75b7944fa19bf5d`, `d01d9c97fd176341ebcf4052820d77b98d63a6780ba90569851d7d20c981eb5a` e `45ae694670442ea1aa9136632e0927cf5d817614bab738be1375d4b7c27f62cc`. A primeira build reproduziu a recusa de `codec abort` pela lista de permissões da admissão. O candidato revisado corrigiu o despacho e passou com a admissão desligada, assim como nas regressões de admissão direcional e recusa tardia. Seis chamadas SIPp PCMA ↔ G.729 passaram nas duas variantes com o piloto desligado e com final SIP com e sem SDP. Os registros estão em `deferred-ng-sipp-{off,bodyful,bodyless}-PCMA` no diretório pai.

#### Piloto de re-INVITE no OpenSIPS

A opção `codec_deferred_reoffers` do módulo `rtp_relay` exige `codec_transactions` e o provider RTPengine. O bind privado preserva a ABI pública e transmite as opções efetivas de cada perna. A proposta pertence às transações TM de entrada e saída. Um `488` ou `487` correlacionado descarta essa geração. O `200` ao CANCEL preserva a proposta até a resposta final ao INVITE. O 2xx com SDP confirma no nó original e fornece o SDP para encaminhar. O transporte repete os bytes do pedido quando recupera o recibo com outro cookie. O DELETE pinado fica reservado ao encerramento do diálogo.

Em Debian 13 amd64 offline, `lab/run-p2-deferred-reinvite.sh MODULES RTPENGINE OUT deferred` exercitou três chamadas PCMA. Ambas as pontas receberam 8 de 8 pacotes nas janelas de pendência e após `488`, `487` inverso e CANCEL real seguido de `487`. Hold e resume seguiram a confirmação, com RTCP nos dois sentidos. Cada BYE deixou zero sessões. O modo `legacy` encerrou as chamadas e reproduziu a mudança prematura durante a pendência. O controle com `strict-source` no contexto teve `503` local sem INVITE de saída. Um `183` com SDP manteve a mídia anterior, e o `200` posterior foi recusado com encerramento e limpeza. Em quatro pares de oferta e resposta com opções assimétricas, apenas a perna configurada emitiu `replace origin`.

O proxy de laboratório descartou os dois pedidos de preparo de uma reoferta. O RTPengine respondeu ao descarte correlacionado antes de receber a oferta, conservou o grafo e recusou o preparo atrasado na sonda NG direta. Na tentativa seguinte, perder a resposta de um commit já aplicado levou à recuperação dos mesmos bytes com novo cookie. A primeira build deixava uma sessão após BYE porque o timeout desabilitava temporariamente a seleção normal. Com a limpeza pinada, o BYE deixou zero sessões. Descartar os dois replies de confirmação também acionou encerramento SIP e zero sessões. Seis chamadas SIPp de INVITE inicial PCMA ↔ G.729 passaram com a admissão desligada e com final SIP com e sem SDP nas duas variantes.

Em `.worktrees/rtpengine-planner-source`, o daemon `rtpengine-deferred-abort-race/rtpengine` tem SHA-256 `dd3c1bc1ba1ee80ad53d9d4a2beebf4494f47b4f2088cb5cb03e933d83937235`. Os módulos `rtp_relay.so` e `rtpengine.so` em `opensips-deferred-sip-directional-flags/modules` têm SHA-256 `832b39422cc08a8aa65c15ba4ad2abb473f3d741e0acd7187e69358a5a5b7397` e `36f2e659e3be9775b91a3d01a6a7650164206f06ea144aab89dfb297fd7a0b1e`. A captura `reinvite-deferred-release-deferred/call.pcap` tem SHA-256 `0a42f84527feb6e85e3feefcbeac127af91f8be5658d14e3c3ee01294ba190ac`. Os relatórios `endpoints.jsonl` de recuperação e perda persistente, em `reinvite-deferred-loss-release` e `reinvite-deferred-persistent-timeout`, têm SHA-256 `3b81544a98bfe45cdce361f5ee34a3f5276da65d7c22d277d70e9aa94703ca4e` e `dd5b9aaeae67b64becb35d3f7e3af54b6bbb9fb9da076edde09338b8564cf743`.

#### Verificação na Lightsail

Em 13/12/2026, `luminor-sbc-lab` executou o candidato `c01ceb4` em Debian 13.8 amd64 com kernel `6.12.116+deb13-cloud-amd64`. Os artefatos pré-compilados conferiram com o manifesto. A suíte usou a fila exclusiva, um namespace sem rota padrão e o perfil userspace. Passaram três chamadas com `488`, `487` no sentido inverso e CANCEL real. O ensaio de perda dos dois preparos devolveu `503` sem atingir o destino e conservou 8 de 8 pacotes em cada ponta. A negociação seguinte recuperou a confirmação com outro cookie. O BYE deixou zero sessões nos dois ensaios.

Em `~/luminor-lab/packages/reinvite-c01ceb4`, `deferred-repeat/call.pcap` e `deferred-repeat/ng-summary.json` têm SHA-256 `1492293382ace3da2a13960f4b4eb593a722f072c205f21d8bad0aadd9093150` e `47ee42586df6f366595855fa04101146e99153d5235fb93aa5f39cc64b3e8f2d`. O PCAP `loss-recovery/call.pcap` e o relatório `loss-recovery/ng-loss.jsonl` têm SHA-256 `2ed50d98bc2f7ada690a054b944d80f36c1eb874cf11386d0a8efb8233d475ec` e `f5b0abadf9bf45ef32dda68e8794b298d273c551ea4865e85f39c9863bfc45a5`. A primeira comparação bruta do host apontou a renovação do prazo de expiração de uma rota IPv6 por RA. A repetição desconsiderou esse contador e confirmou endereços, atributos estáveis das rotas, regras nftables, listeners e estado das unidades. O Alpha respondeu HTTP 200 após cada suíte.

#### Re-INVITE com 183 confiável

O candidato `c01ceb4` encaminhou `Supported: 100rel` ao destino. Quando este enviou `183` com SDP, `Require: 100rel` e `RSeq: 971`, o B2BUA encaminhou os cabeçalhos confiáveis e suprimiu o SDP. O PRACK com `RAck: 971 2 INVITE` recebeu `200` na entrada. O destino aguardava a confirmação de seu CSeq `3 INVITE` e ficou sem PRACK. A rejeição subsequente com `488` conservou 8 de 8 pacotes por ponta, e o BYE deixou zero sessões. A sonda `reinvite-deferred-100rel-baseline.local.py` e a captura `reinvite-deferred-100rel-clean-baseline/call.pcap` estão em `.worktrees/rtpengine-planner-source`. O SHA-256 da captura é `e76b6925d43743cdd78726648ec4d9d384d9d25ce5c45101a42dbc13cdcdddd7`.

O próximo gate requer confirmação confiável do `183` em ambas as pernas, com SDP ancorado e RAck correlacionado ao RSeq e ao CSeq de cada INVITE. Precisa cobrir a resposta final sem novo SDP quando a troca já ocorreu e o desfecho negativo após oferta e resposta provisórias. [Oferta, resposta e PRACK na RFC 3262](https://www.rfc-editor.org/rfc/rfc3262.html#section-5)

O controle com `passthru_prack=1` encaminhou o PRACK sem RAck e recebeu `481`. No upstream fixado 3.6.10, GPLv2 ou posterior, o envio desse final liberou o slot do INVITE, e o `488` subsequente falhou com `Tm transaction not saved`. O patch `3.6.10-preserve-invite-on-prack-reply.patch` valida a requisição antes de destacar sua referência e libera o slot de PRACK no final. A opção nativa isolada reproduziu a falha. O patch pode ser retirado quando a versão adotada preservar o INVITE ao concluir o PRACK.

Com `LUMINOR_REINVITE_PRACK_TRANSACTION=1`, `lab/run-p2-deferred-reinvite.sh` confirmou o `481` no CSeq do PRACK, o `488` no CSeq do INVITE, RTP de 8 de 8 pacotes por ponta e BYE com zero sessões. O OpenSIPS manteve a correlação do INVITE nas três regressões de reoferta. Em `.worktrees/rtpengine-planner-source`, os SHA-256 de `opensips-prack-transaction-final/modules/b2b_entities.so` e `reinvite-prack-transaction-final/call.pcap` são `a26eb41badfd824afee7320d55f2608d0430a57f622bd09a4f16d661fdddc86f` e `b7f58c6b357bbdaff066230b2123c78f59337ee3035ffc8b7464669ed31b4f98`. A correlação de RAck continua pendente entre as duas pernas.

O piloto de um `183` confiável por reoferta registra o RSeq anunciado e o CSeq do INVITE de cada perna. Com `passthru_prack=1`, o OpenSIPS valida o RAck recebido e gera a tupla de egresso. O caminho do INVITE inicial conserva a lógica do upstream. `LUMINOR_REINVITE_PRACK_RACK=1` executa o ensaio bidirecional de RSeq, CSeq e método divergentes, repetição com outro CSeq de PRACK e confirmação tardia de um `183` após `488`. O `200` tardio segue o tratamento de uma resposta ainda pendente após a resposta final. [RFC 3262, seção 3](https://www.rfc-editor.org/rfc/rfc3262.html#section-3)

O contêiner passou nas quatro rejeições locais por direção, no `200` do PRACK válido normal e tardio e nas verificações de RTP e RTCP. As três regressões normais de reoferta também passaram. O controle com os módulos anteriores falhou porque encaminhou um PRACK de RSeq incorreto. O PCAP integrado `reinvite-prack-rack-v3-integrated/call.pcap` tem SHA-256 `13598f31155214312508382152b0513add5dabd98f7de5d7979665562f375dfe`.

Na Lightsail Debian 13 com kernel `6.12.116+deb13-cloud-amd64`, a repetição v4 usou a fila exclusiva, um namespace isolado e os cinco módulos conferidos por SHA-256. O PCAP de `~/luminor-lab/packages/reinvite-rack-v4.dw0TbymU/rack/call.pcap` tem SHA-256 `17413b3dbaff0dfc7222fbc209760a94ef4add3bc8d56098afca7eb630751507`. O relatório `endpoints.jsonl` tem SHA-256 `482797fc8f6cf2bbdd87755b4d137de4b0386223d51597099485dd24cb4c3344`. A comparação antes e depois confirmou endereços, rotas, firewall, listeners, serviços Luminor, namespaces do host e Alpha HTTP 200.

O controle `reinvite-prack-sequence-v4` reproduziu as duas falhas encontradas na revisão. Nos frames 72–78 o destino recebeu o primeiro PRACK, enviou um segundo `183` e reteve o primeiro `200`. O segundo PRACK recebeu `481` local. Nos frames 201–215, o primeiro re-INVITE recebeu `488`, a nova reoferta recebeu outro `183`, e o RAck ainda pendente da primeira oferta recebeu `481` local. O RTP e o RTCP permaneceram bidirecionais. O SHA-256 de `call.pcap` é `6f99dce4f974cd0f2f7355649540a3dacebc4b872d1203f093af5841373138da`. O próximo gate precisa manter a identidade dos PRACKs simultâneos e dos RSeq pendentes de cada reoferta.

O patch `3.6.10-track-reinvite-prack-transactions.patch` associa o RAck anunciado à tupla da perna de saída e guarda a identidade TM de cada PRACK admitido. Respostas e timeouts destacam apenas a transação correspondente. Cada entidade limita a oito entradas transitórias, com expiração monotônica e coleta em nova atividade e no fim do diálogo. O INVITE inicial segue o caminho original. A revisão exigiu que a expiração também recolha uma admissão órfã e que o rollback só recupere o cursor se remover a reserva correspondente.

`LUMINOR_REINVITE_PRACK_SEQUENCE=1` confirmou em ambas as direções o segundo `200` antes do primeiro e a tradução para duas reofertas com RSeq 1201 e CSeqs distintos. As suítes de RAck, transação separada e reoferta normal passaram no mesmo build. O controle em contêiner com falha UDP real confirmou `200` no primeiro PRACK, timeout `408` no segundo, `488` no INVITE e RTP e RTCP ativos. O SHA-256 de `reinvite-prack-send-failure-overlap-sequence-v2/call.pcap` é `124a19f33ccfe7d2f5084d3c10c752b3f1d28f1428667361c6fe93c01688081b`. Outro controle reteve oito PRACKs, confirmou o sexto, reutilizou a vaga em nova reoferta e concluiu os sete restantes na ordem inversa. O SHA-256 de `reinvite-prack-send-failure-slots-sequence-v2-complete/call.pcap` é `697816a370bc040b2cb80f794511a7f584de288a47fe244de3616d39d662f58d`.

Na Lightsail, a execução dos quatro cenários sob a fila exclusiva confirmou a separação das transações, RTP de 8 de 8 pacotes por ponta, RTCP bilateral e zero sessões após BYE. `~/luminor-lab/packages/reinvite-sequence-v2.vIwHswTR/rack/call.pcap` tem SHA-256 `31d02d4c1fc405802ab45915068af6887200b3d6bec85ad08768d5fbcf367e75` e `endpoints.jsonl` tem SHA-256 `401f1732925cb1011df558e286129a94d011e173d5281efb6a37aa79539e7862`. Rede, firewall, listeners, serviços e namespaces do host passaram na comparação antes e depois. O Alpha respondeu HTTP 200.

O controle de mídia de `20a479b` enviou uma resposta SDP `recvonly` no `183` e, após o PRACK, enviou `200` sem corpo para o INVITE. Nos dois sentidos o originador recebeu `183` sem SDP, a amostra após o `183` manteve RTP 8/8 nas duas pontas, e o PRACK recebeu `200`. O final do INVITE saiu como `503`, seguido por BYE nas duas pernas. As duas capturas tiveram zero perdas no gravador. Em `.worktrees/rtpengine-planner-source`, os SHA-256 de `reinvite-reliable-media-control-0/call.pcap` e `reinvite-reliable-media-control-1/call.pcap` são `c158d486648acb500041cb615e0ee71dcdd25221f88e94f6bcbc0db94f98aa9a` e `85e18725bcc8d154af0df3acad2df67164050b563074e1c2d833cb291347cb3f`.

O piloto de bancada `codec_reliable_reoffers=1` usa a confirmação NG existente na primeira resposta SDP vinculada a RSeq e INVITE. O OpenSIPS retém o SDP ancorado para repetir o mesmo corpo sem nova consulta NG. Uma recusa definitiva da primeira tentativa libera a proposta. Se faltar recibo, o OpenSIPS conserva o SDP original da tentativa e suprime a resposta até confirmar a mídia. A configuração exige `codec_deferred_reoffers=1`, `codec_transactions=1` e `passthru_prack=1`.

`LUMINOR_REINVITE_RELIABLE_MEDIA=1 LUMINOR_REINVITE_RELIABLE_MEDIA_ENABLE=1` confirmou `183` ancorado, RTP de 0/8 ou 8/0 antes do PRACK, `200` separado no PRACK e no INVITE, RTCP bilateral e zero sessões após BYE. O PCAP local `reinvite-reliable-media-v3/call.pcap` tem SHA-256 `8dddac67761f7f006702ef1e872d8ae3153fc5053bc67cbd5da148000c15228d`. Os quatro modos anteriores passaram com a nova opção desligada.

A repetição na fila da Lightsail usou o mesmo build e módulos conferidos por SHA-256. O PCAP em `~/luminor-lab/packages/reinvite-reliable-media-v3.coUwLlwK/rack/call.pcap` tem SHA-256 `28264871f4aef3c93dbbf3cd134338080b698ad59412dd8f91cdf40f805bdd54`. O relatório `endpoints.jsonl` tem SHA-256 `345074f7fce90882f0e04f18eec7c86e69eceab8e92a9e1e7fc65128a5151143`. Rede, firewall, listeners, namespaces e serviços passaram na comparação do host. O Alpha respondeu HTTP 200.

O controle `reinvite-reliable-media-v3-controls-final` confirmou o mesmo SDP em retransmissão com o controle NG indisponível, supressão de SDP adicionado a um RSeq já publicado sem corpo e supressão de SDP recusado com porta zero. Após `488`, uma nova reoferta no mesmo diálogo concluiu hold nos dois sentidos. O PCAP tem SHA-256 `6105516b8cd1c380801bf3dd9f6816892f694804ffa459b38c58ceaab5bf83eb` e zero perdas.

Nos controles `reinvite-reliable-media-v3-receipt-0` e `reinvite-reliable-media-v3-receipt-1`, a perda de cinco cópias do recibo NG deixou o resultado incerto. O SBC suprimiu também uma repetição do mesmo RSeq sem corpo. O SDP original repetido recuperou o recibo com outro cookie e produziu um único `183` ancorado. Os dois `200`, a direção RTP, RTCP e a limpeza passaram. Os PCAPs têm SHA-256 `ee53489088b90b7ad2acdb2659da1dd2d796fec6b1721daeb8aca9782decde5d` e `b28e7eb3d75a5add4e65f7e277613fe3adc08f61a0916bc94b869b620cd2a3f7`, ambos sem perdas no gravador. Na primeira execução encadeada, o OpenSIPS desabilitou o nó NG após o timeout e devolveu `503` a uma nova chamada, apesar de recuperar a negociação já fixada ao nó. O tempo de readmissão de novas chamadas permanece pendente.

O controle `reinvite-reliable-media-early-final-v1` mostrou `200` no originador antes do PRACK e ACK do destino dependente do ACK do originador. O PCAP tem SHA-256 `e3c100e117977296160c8563d209f5fe90ce5916b0246d4a46085c1395610265`. Ainda é necessário reter esse final, confirmar o destino separadamente e verificar timeout e concorrência com BYE. Uma rejeição ou CANCEL após mudança de mídia executada também requer ressincronização sinalizada nas pernas. [RFC 3262, seção 3](https://www.rfc-editor.org/rfc/rfc3262.html#section-3) · [RFC 6141, seções 3.3 e 3.4](https://datatracker.ietf.org/doc/html/rfc6141#section-3.3)

O protótipo local `prack-reliable-final.local.patch` reteve o `200` na origem e confirmou o destino antes do RAck. Em `reinvite-reliable-media-final-draft-control`, os frames 65–72 e 168–175 confirmam a sequência nos dois sentidos. O PCAP tem SHA-256 `ce82c446533a7f10156ffd31c92ad663ad2a4af08a38c31d232fb76286b6cae2`. A revisão encontrou um ACK excedente no destino, perda da resposta retida em falha de envio e uma corrida com BYE antes do envio final. Falta vincular a retenção ao SDP efetivamente emitido e concluir o controle de expiração. O protótipo permanece fora do build integrado.

As revisões locais seguintes reservaram a emissão do final sob o lock da entidade, mantiveram referências à entidade e à transação durante o envio e guardaram o CSeq do ACK no contexto TM do INVITE. `reinvite-reliable-ack-generation-ownership` confirmou ACK 3 após a nova oferta usar CSeq 5 e ACK 2 após a nova oferta usar CSeq 4. O PCAP tem SHA-256 `84e947cb78d0dd9d78669dcdda02bc4b3ebad279376afeea4f0bf285319f9553`.

No controle de BYE antes do PRACK, o INVITE recebeu `487` e o BYE recebeu `200`. Uma janela de 500 ms inserida apenas no build instrumentado fez o BYE chegar durante a reserva do final. O BYE recebeu seu `200` e o INVITE recebeu apenas o `200` reservado. Ambos os ensaios ocorreram nos dois sentidos e deixaram zero sessões. Os SHA-256 de `reinvite-reliable-held-bye-ownership/call.pcap` e `reinvite-reliable-claimed-bye-ownership/call.pcap` são `919429df18ae19fbdef01b3df0479d1f4679ef48a994d4108a4f4da14cb8a81a` e `cafe3096cfe200a03838057276e346db71b71f799062ba3577463b6f40b33446`.

O controle `reinvite-reliable-timeout-tm-ack` reteve o final sem RAck e emitiu `504` no CSeq do INVITE, após 32,31 s e 32,57 s. O destino já havia recebido seu ACK. O ensaio amostrou RTP e RTCP ao longo da espera e o BYE deixou zero sessões. O PCAP tem SHA-256 `70ccf245becdad87f2df6119c6a298c532beaabfa3a457323c1f396ed9c3b50d`.

`3.6.10-hold-reliable-reinvite-final.patch` integra a retenção no build de bancada. A resposta retida conserva a chave da tupla para solicitar encerramento fora dos locks se a TM bloquear a mídia ou o envio final falhar. O controle instrumentado `reinvite-reliable-held-media-rejected-cleanup` simulou recusa da TM. A origem recebeu `503` e as duas pernas receberam BYE nos dois sentidos, com zero sessões. O PCAP teve zero perdas e SHA-256 `215c9b65883b502e40cc8ebe25447b2471093d251c8ea8546e08887e7b75ecce`.

`LUMINOR_REINVITE_RELIABLE_MEDIA=1 LUMINOR_REINVITE_RELIABLE_MEDIA_ENABLE=1 LUMINOR_REINVITE_RELIABLE_EARLY_FINAL=1` exige um ACK ao destino antes do RAck e o final na origem depois do RAck. O PCAP verifica também o CSeq em ambas as pernas e um único ACK ao primeiro final do destino. O cenário passou no contêiner e na fila exclusiva da Lightsail. O PCAP em `~/luminor-lab/packages/reinvite-early-final.ch7XvP0I/rack/call.pcap` tem SHA-256 `c8070eb72a165ee0b713874cd63dc40598ea91bb986f5be459418a95427f8379`. O relatório `endpoints.jsonl` tem SHA-256 `78a8cf0af80319623a3804bf2380c8c8942d3d7d9d3ace598f7dd4ee50cff5c5`. Endereços, rotas, firewall, listeners, namespaces e serviços passaram na comparação do host. O Alpha respondeu HTTP 200. O fluxo ordenado e os quatro modos anteriores também passaram no contêiner.

Em `reinvite-reliable-post-answer-reject-baseline`, o build integrado recebeu `488` depois do `183` ancorado e PRACK `200`. O `488` foi encaminhado e o RTP permaneceu na direção negociada no provisório. A janela de 750 ms após a amostra de RTP não mostrou nova oferta em nenhuma perna. O PCAP tem SHA-256 `0f43d737c3c92240115a8b6cb0e0f006e21ba22bc2992daa7e7b39cf1b0bb243`. Os cinco PCAPs destes controles foram gravados sem perdas. A prova de compensação deverá verificar a nova oferta no fio e a direção de mídia resultante da resposta realmente aceita. [RFC 6141, seções 3.3 e 3.4](https://datatracker.ietf.org/doc/html/rfc6141#section-3.3)

Em `reinvite-reliable-post-answer-recovery-reference`, o endpoint iniciou nova oferta `sendrecv` no mesmo diálogo após o `488`. O RTP permaneceu unidirecional até a resposta e voltou a 8/8 nos dois sentidos após o novo `200`. O RTCP passou e o BYE deixou zero sessões. Esta referência mede a recuperação iniciada pelo endpoint. O gate de ressincronização automática do SBC continua aberto. O PCAP teve zero perdas e SHA-256 `c92e750ee01cb529765ec832bde402fe25b7d64857ad9205eca6bf39d15d84a6`.

### Preservação do SDP para ressincronização

O protótipo de bancada preservou o SDP recebido de cada endpoint e o SDP anunciado pelo SBC a cada endpoint antes de confirmar a alteração do `183`. Os quatro corpos coincidiram com os bytes capturados antes da mudança de direção e permaneceram disponíveis após o `488`. A conferência passou para ofertas iniciadas pelo chamador e pelo destino, inclusive quando o INVITE inicial negociou mídia em `183` confiável e o `200` saiu sem corpo. Os controles de final ordenado e antecipado passaram.

| Evidência local em `.worktrees/rtpengine-planner-source` | SHA-256 de `call.pcap` |
| --- | --- |
| `reinvite-recovery-offer-checked` | `de78ca5cfa5bf9acd74770339c95d2b68565615281476fd3fa5d9bd6183fad65` |
| `reinvite-recovery-initial-provisional-checked` | `bcdbd91495e1a4734c6d0f42652c57315b8c37f3c42ac3568f2ef8b8a9ba18bf` |
| `reinvite-recovery-media-validation` | `3d32338fe0030d87a8887e6fbcab3f102bd3bdf33a8bcbbff085c7a45f081fce` |

As ofertas derivadas retomaram a descrição de mídia anterior e avançaram a versão da origem anunciada mais recentemente. No controle iniciado pelo endpoint, os SDPs retornados pelo RTPengine coincidiram com a mídia anterior nas duas pernas, exceto pela linha de origem. O RTP passou de 0/8 ou 8/0 para 8/8, com RTCP nos dois sentidos, zero sessões após BYE e zero perdas no tcpdump. Um ensaio isolado do helper confirmou incremento até `INT64_MAX` e recusou estouro, valores não decimais, origens duplicadas e espaçamento fora da gramática. [RFC 3264, seção 5](https://datatracker.ietf.org/doc/html/rfc3264#section-5) · [RFC 8866, seção 9](https://datatracker.ietf.org/doc/html/rfc8866#section-9)

O protótipo separado de envio por diálogo compilou os cinco módulos no mesmo ambiente offline. O artefato local `prack-recovery-sender-edit/sender.patch` tem SHA-256 `3a48977bfff23c1cd1018adc517ac4187e6c10959b71336d5a2acf785e84aaad`. A integração ainda precisa reservar o checkpoint da geração, aguardar o ACK da transação anterior, sinalizar as duas pernas e validar as respostas antes de confirmar a mídia. BYE concorrente, retransmissões, recusa em uma perna e perda do recibo NG permanecem abertos para o ensaio automático.

O build combinado com o emissor disponível repetiu o controle de `488` e retomada iniciada pelo endpoint nos dois sentidos. O PCAP `reinvite-recovery-joint-checked/call.pcap` tem SHA-256 `b5db479e8a703c3ee82260bdcb4127a17ccf54b69973e55e6fbf5a6f00bcaa2c` e zero perdas.

### Correlação do ACK para ressincronização

O observador experimental em `recovery-ack-gate.local.py` usa a transação que o TM associou ao ACK fim a fim. A entidade B2B confere se a mesma célula ainda é dona do slot UAS, remove a associação e notifica fora do lock, pelo par hash e label. ACKs duplicados da transação marcada seguem consumidos localmente. O primeiro ensaio marcou todos os `2xx` do ramo confiável e suprimiu indevidamente o ACK de destino no controle com SDP no final. O PCAP `reinvite-recovery-ack-checked/call.pcap` tem SHA-256 `5b42e140d9532b2851365014fbaf9efbe59913265b606d6d900f74c403af0a86`. Esse controle exige que a integração marque exclusivamente a transação cujo ACK pertence ao SBC.

No ensaio `reinvite-recovery-ack-duplicate-checked`, foi marcada a transação do final retido cujo destino já havia recebido ACK. Em cada sentido, dois ACKs da origem produziram uma notificação com o mesmo hash e label da marcação e um único ACK chegou ao destino. As duas chamadas de controle com SDP no final encaminharam o ACK. O RTCP passou, todos os BYEs deixaram zero sessões e o tcpdump registrou zero perdas. O SHA-256 do PCAP é `36e6fa44ebfe45ae44195aa4a0db32431fa6491fb771c3a81e8fac9609f9c9d4`. O disparo após a conversão de um final negativo e a recuperação de mídia automática continuam pendentes.

### Conversão do 488 após mídia confiável

A bancada vinculou o `488` real à transação UAC e à célula UAS do mesmo re-INVITE. O protótipo reservou o checkpoint quando os dois pares de hash e label corresponderam à geração com SDP ancorado. Para o `488` antecipado, o SBC reteve o `200` até receber o RAck correto. O ensaio distinguiu a chegada do PRACK de seu `200`, que pode sair depois do final do INVITE. [RFC 3262, seção 3](https://www.rfc-editor.org/rfc/rfc3262.html#section-3)

As quatro chamadas cobriram `488` antes e depois do PRACK, com a oferta em cada sentido. A origem recebeu `200` sem SDP. O ACK ao `488` usou o Via do INVITE e se repetiu quando o destino retransmitiu a rejeição. Dois ACKs da origem geraram uma notificação local e zero ACKs adicionais no destino. A direção de hold e o RTCP permaneceram até o BYE, seguido de zero sessões NG. Quatro chamadas de controle com finais `2xx` reais passaram pelo fluxo normal.

| Evidência local em `.worktrees/rtpengine-planner-source` | SHA-256 de `call.pcap` |
| --- | --- |
| `reinvite-recovery-convert-ack-checked` | `9a3d124966a26489010d06ac43583b7ed01b52159058203d72ef109e45238940` |
| `reinvite-recovery-convert-owned` | `86fbe45c48f44020eb3fe88b21b23c41dc578316c011a25021637a930de8517e` |
| `reinvite-recovery-convert-owned-normal` | `ad902f0b0421688cdd59b505c6dc28b8f01786e6034f6d72d1699c8bd5b1a9be` |
| `reinvite-recovery-convert-timeout-checked-a` | `b7c9885bc5e2dd6b44f5a14cb064b6a408c1cc315520bf24f74ef8e7bfddea18` |
| `reinvite-recovery-convert-timeout-checked-b` | `ef7e850f06b56c4121f393bdd35cd1264c1bf666bce5006ae4498c7f16bc4a47` |

A segunda versão reutilizou a reserva da célula UAS no envio imediato. Sem PRACK, as duas chamadas encerraram com `504` em 32,474 s, BYE emitido pelo SBC nas duas pernas e zero sessões NG. Os PCAPs registraram zero perdas.

A revisão identificou uma falha do buffer do TM que pode deixar a célula com status `200` antes do envio. Em `reinvite-recovery-convert-tm-failure-checked`, a bancada injetou o erro nesse ponto nos dois sentidos. A correção agendou o encerramento pelo resultado da operação. O PCAP confirma que a origem ficou sem final, o SBC emitiu BYE nas duas pernas e o RTPengine terminou sem sessões. O SHA-256 da captura é `c08ed783d3bf7b34cba5eda9267186e46d71c69b9cf3e09dd934af288b556f7b`, com zero perdas.

A revisão dessa versão identificou que a falha de alocação do final ou do prazo de PRACK mantinha o checkpoint reservado com a chamada ativa. A seção seguinte registra a correção.

### Pré-alocação do final convertido

A revisão seguinte passou a alocar o objeto do final e preparar o prazo de PRACK antes de reservar o checkpoint. Uma falha nessa etapa tentou `503` sem corpo com a célula UAS protegida. Em seguida, as duas pernas foram encerradas no B2BL, preservando o ACK transacional do `488` no destino. O prazo só entrou na fila após a reserva.

Foram quatro falhas do objeto do final, com PRACK pendente ou concluído nos dois sentidos, e duas falhas do prazo com PRACK pendente. Todos os seis casos passaram com `503`, BYE bilateral, zero sessões NG e nenhuma tentativa de armar o observador do ACK do `200`. Sem injeção, quatro chamadas converteram o `488` e quatro controles de `2xx` passaram. Os PCAPs registraram zero perdas.

| Evidência local em `.worktrees/rtpengine-planner-source` | SHA-256 de `call.pcap` |
| --- | --- |
| `reinvite-recovery-allocation-final` | `5e245e6565d409ece042c706f07d325aa13143acee90e7e75c74448e5d24bf81` |
| `reinvite-recovery-allocation-deadline` | `e1ae82898b66e1589873536d077c1f0445a92ca54d2e2d5a7ac491c92c04fad4` |
| `reinvite-recovery-allocation-conversion` | `68699531685c04095b3dffa7dcbb125eae7e84cb3e0eefadcc2a4d15606353d9` |
| `reinvite-recovery-allocation-ordinary` | `4e08c807699f17f9496179ae8a3f354424439960db04b7817750831608c60cc7` |

O prazo de ACK ganhou um ticket separado, preparado antes da reserva. A falha simulada dessa alocação, antes e depois do PRACK, devolveu `503` nos quatro casos, encerrou as duas pernas e deixou zero sessões NG. O PCAP `reinvite-recovery-ack-deadline-allocation/call.pcap` tem SHA-256 `434a9dbe7f7d3ec4078927b291338c35c304734230e72250ac88f10160518f03` e zero perdas.

### Prazo do ACK após final convertido

Após enviar o `200`, o protótipo publicou um prazo próprio para a célula UAS. Se a célula permanecia à espera, o timer marcou o vencimento sob o lock da entidade e pediu o encerramento fora desse lock. Sob o lock do B2BL, o encerramento conferiu o tipo, a chave da entidade e o Call-ID. A revisão antecipou a cópia da chave antes de liberar o slot UAS em ACK ou BYE correlacionado. Permanecem pendentes os ensaios de falha dessa cópia, reutilização da chave B2BL e BYE concorrente com o final reservado.

Com RTP ativo durante a espera, os dois casos sem ACK receberam BYE nas duas pernas em 32,455 s e 32,485 s. O DELETE NG chegou a zero sessões. A primeira sonda do chamador consultou o NG antes do recibo de DELETE e foi repetida com espera pela conclusão. No controle com ACK, o diálogo e a sessão permaneceram ativos por 35,059 s e terminaram após o BYE do endpoint.

| Evidência local em `.worktrees/rtpengine-planner-source` | SHA-256 de `call.pcap` |
| --- | --- |
| `reinvite-recovery-ack-owner-a-cleanup` | `f5b8001444cb7000a1763373f068970d255f490d94d3ef8cc2369601cc7d9398` |
| `reinvite-recovery-ack-owner-b` | `d9485f5d0c12193a216d239f666936c3e8a82b19980b4145e6d3221315383f28` |
| `reinvite-recovery-ack-owner-control` | `783f50681fe4610e944bef761a87fb134891b0fafd577bff62081aded7c043f0` |

O PCAP registrou zero perdas nos três ensaios. O build sem injeção também repetiu quatro conversões e quatro chamadas de controle.

### Recuperação automática após 488

O candidato de bancada disponibiliza o parâmetro `codec_recovery_reoffers`, desabilitado por padrão. Após o ACK da origem, um worker resolve as duas entidades no B2BL e associa as tags às pernas RTP. O emissor usa os Call-IDs, tags, CSeqs, portas e rotas de cada diálogo. Os dois SDPs devolvidos pelos endpoints alimentam a nova transação no nó RTPengine que já atende a chamada. A recuperação compara a mídia gerada com a mídia aceita nas ofertas e publica os SDPs da nova geração após confirmar o COMMIT.

As chamadas aceitaram o `488` antes e depois do PRACK, nos dois sentidos. Uma única resposta manteve o RTP em 0/8 ou 8/0. Com as duas respostas e a confirmação NG, o RTP voltou a 8/8 e o RTCP passou. Quando um endpoint aceitou e o outro devolveu `488`, o SBC encerrou as duas pernas. As respostas assimétricas avançaram as versões SDP e as reofertas seguintes de hold e resume passaram com os mesmos IDs de origem.

Na primeira injeção, a perda de recibo atrasou temporizadores TM e a recuperação por outro cookie deixou o nó temporariamente indisponível para novas chamadas. Com a revisão, o worker fez o I/O NG fora do lock do relay. Um recibo válido antecipou a sondagem de saúde do nó, respeitando o prazo administrativo. A perda de todo recibo da primeira tentativa foi recuperada pelo cookie seguinte nos dois sentidos, com RTP 8/8 e readmissão de nova chamada. Com perda persistente, o SBC enviou BYE nas duas pernas e o DELETE no nó original deixou zero sessões NG.

| Evidência local em `.worktrees/rtpengine-planner-source` | SHA-256 de `call.pcap` |
| --- | --- |
| `reinvite-recovery-harden-normal` | `690eddd016327a02720126db3a14e15b16e106f2e220f4c6ff295487a0fc7f16` |
| `reinvite-recovery-executor-early` | `49d199262bf9e45e986697599f76e38f1ac96a88a1ec6a8de3c6c5bbcdf419b3` |
| `reinvite-recovery-harden-ng-retry` | `87af8bc9ba7bcbd471788bdc857be73a7d8b287cdc94eb2962b0af0a156f799a` |
| `reinvite-recovery-harden-ng-unknown-a` | `6571c34290b8935aa1c473e8bb47db4b2e177132857e81455ad9b27a9b7a47b6` |
| `reinvite-recovery-harden-ng-unknown-b` | `e1e380bf4deef353bc3660cd3f51b353138f447a7f4a196138875a353ba4e813` |
| `reinvite-recovery-harden-asymmetric` | `3c7b139ff724348f1e62b54dfa6075aaf0715e107d2f3d984803f5939018bad3` |

O patch candidato foi reaplicado sem fuzz sobre a série de OpenSIPS 3.6.10. Em Debian com os requisitos da bancada, a compilação experimental e o teste devem usar um namespace de rede isolado e um binário RTPengine compatível com as transações NG direcionais.

```bash
LUMINOR_OPENSIPS_RECOVERY_CANDIDATE=1 bash lab/build-p2-opensips-candidate.sh /tmp/luminor-recovery
LUMINOR_REINVITE_RECOVERY=1 unshare -n bash lab/run-p2-deferred-reinvite.sh \
  /tmp/luminor-recovery/modules /caminho/rtpengine /tmp/luminor-recovery-capture deferred
```

O build pelo script versionado aplicou o patch opcional SHA-256 `660a6956a716225edb1396f8e3dbaf8d21f5a7b49fe5c4da735712e7ad8a2f93` e compilou os cinco módulos. Os ensaios seguintes usaram esse build e registraram zero perdas.

| Controle do build versionado | SHA-256 de `call.pcap` |
| --- | --- |
| `recovery-versioned-disabled` | `5121d46373842264103e309549fa6a9d0450dfd44aaaa7491d4b7b3dbdb80e0c` |
| `recovery-versioned-normal` | `2afd2fdc1c20031664ad895b29fb7658c12e55093e8337193d350a10e12aff6d` |
| `recovery-versioned-early` | `9517baf4ba1f0ea9c5a84865798df9c1f75557c5c92c73b8da304020b9532ba9` |
| `recovery-versioned-asymmetric` | `a5bbbd2e1a3cd173f3b26c2f186cf42792682cdccaba8ef84215914b3576702b` |

O controle `reinvite-recovery-versioned-bye` enviou BYE após o `200` convertido e antes do ACK. O BYE recebeu `200` nas duas pernas. Após três segundos, o RTPengine ainda listava a sessão e a captura seguia sem DELETE NG ou nova oferta. O PCAP tem SHA-256 `9f807b9c4efc4359029157aaebe0bf9cc7fab4e91b33e6988e16b11b3d004cc9` e zero perdas. Esse caminho precisa cancelar a recuperação e limpar a mídia no encerramento do diálogo.

No controle `reinvite-recovery-versioned-bye-in-flight`, o BYE chegou após as duas ofertas de recuperação e uma resposta `200`. Nos dois sentidos, o BYE encerrou os diálogos e liberou a sessão NG. A outra perna enviou `200` depois do BYE e recebeu ACK do TM. A sessão NG permaneceu ausente e a recuperação terminou sem novo COMMIT. O PCAP tem SHA-256 `68b5e416abc5b66a6328eeb61dd4c1054113646ab83c45c66d37438bbf71fe25` e zero perdas.

A correção libera o slot UAS quando apenas o ACK da recuperação permanece pendente e a emissão do final já terminou. O BYE segue então pelo encerramento normal do diálogo. Durante esse encerramento, um ACK atrasado fica sem efeito sobre a transação do BYE, inclusive depois de o TM liberar a célula antiga. Quatro chamadas receberam `200` do BYE, enviaram DELETE para o identificador NG de cada chamada e terminaram com zero sessões. A sonda atrasou a resposta do peer ao BYE em um dos sentidos por 5,4 s e entregou o ACK antigo antes do `200` do BYE. O PCAP `reinvite-recovery-bye-versioned-ng/call.pcap` tem SHA-256 `16589877fb81f2f384a97f5dc0b85d18cf34766d26fbf57fb47416ba335d615c` e zero perdas. Para repetir, use também `LUMINOR_REINVITE_RECOVERY_BYE=1`. O patch complementar SHA-256 `0cdee097019c8eeefba983abf3f71e59095a3464f062540f559a81b4639c9c81` aplica com fuzz zero após o patch do piloto.

O candidato cobre re-INVITE PCMA, RTP/AVP e `488` tardio. CANCEL, BYE durante a reserva que protege o envio do final, falha simultânea do fechamento B2BL e do DELETE NG, limites sob carga e regressões da Lightsail continuam como gates antes da homologação.

#### Retransmissão do BYE e encerramento após COMMIT

Os módulos limpos do candidato `820dd4a` passaram seis chamadas em contêiner e seis na Lightsail, sempre em namespaces userspace. Antes do ACK da recuperação, o originador repetiu BYE no mesmo CSeq e branch enquanto o destino ainda aguardava responder e depois de receber o primeiro `200`. O SBC manteve uma única transação de saída. Após o COMMIT da recuperação, o BYE originado em qualquer perna encerrou um diálogo com RTP 8/8 e RTCP bidirecional confirmados antes do teardown. O controle anterior com uma resposta ainda pendente também passou.

Por chamada, o auditor encontrou um único DELETE após BYE para o mesmo endereço e porta NG e para o mesmo Call-ID usado no preparo. O RTPengine ficou sem sessões. Nenhuma oferta de recuperação saiu após o BYE. O `COMMIT` aparece antes do BYE somente nos controles pós-confirmação. As duas capturas tiveram zero perdas. O Alpha respondeu HTTP 200 após a suíte da Lightsail.

O SHA-256 do PCAP local `recovery-bye-expanded-820dd4a/call.pcap` é `0bf6a16b0c0e48067210bbd5dd52d8ac21275cd9602bf497dce502cece1ecb79`. O PCAP remoto `~/luminor-lab/packages/recovery-bye-expanded-820dd4a/results/call.pcap` tem SHA-256 `8a4ede9c3de26136f7ab5ee9ace279ed65918703d02d1efe6aad13553f5ca137`. O cenário está restrito ao nó NG da suíte. Perda de DELETE durante esta recuperação, devolução das portas e saldo de referências TM exigem provas próprias.

### Controle de CANCEL após mídia confiável

Com PRACK `200` e a direção RTP já alterada pelo `183`, o CANCEL iniciado pelo chamador chegou ao destino, que respondeu `487` ao re-INVITE. O SBC confirmou o `487` no destino e repassou a rejeição à origem, sem oferta de recuperação. No sentido inverso, o SBC respondeu `403` ao CANCEL e não houve CANCEL de saída na janela observada de dois segundos. O RTPengine ainda listava uma sessão em cada ensaio.

| Controle local | SHA-256 de `call.pcap` |
| --- | --- |
| `reinvite-recovery-cancel-baseline-caller` | `207d7100ebe3ac9fc0fb6c91a647d4046e959bd5f0fdc1d35f6e84cbae4083a0` |
| `reinvite-recovery-cancel-baseline-callee` | `3b98fdb78e4b9a06783b88b0e372871aa8c2c91a9fc223223c296d025266d1e6` |

O próximo gate distingue CANCEL antes e depois da alteração efetiva de mídia. Com mudança já executada, a recomendação é encerrar o re-INVITE com `2xx`; o `200` da transação CANCEL continua independente. [RFC 6141, seção 3.8](https://datatracker.ietf.org/doc/html/rfc6141#section-3.8)

### CANCEL antes do despacho e BYE concorrente

No controle instrumentado em Debian 13 amd64, o OpenSIPS 3.6.10 aceitou o BYE local enquanto o re-INVITE ainda aguardava o despacho. A perna remota ficou aberta. Quando o BYE chegou durante a preparação do `487` local, a captura registrou o BYE de entrada sem resposta. A revisão encontrou B2BL aguardando B2BE para publicar o final. O worker do BYE mantinha B2BE ao entrar no TM, cujo callback de mídia procurava o contexto sob B2BL. Os arquivos estão em `.worktrees/rtpengine-planner-source`.

| Controle instrumentado | Captura | SHA-256 |
| --- | --- | --- |
| BYE antes da verificação do CANCEL | `recovery-cancel-bye-before-check/call.pcap` | `7f97feecdc6b21d724a54f7eda13fb9d1c26c8d7766ae7eaaac29e13c4650a8a` |
| BYE durante a preparação do `487` | `recovery-cancel-bye-before-reply/call.pcap` | `bd77385c6e0510ecc65cd8741a4cac7178867652ea6cf6250f884f644d8be87a` |

O ensaio seguinte adquiriu uma referência de mídia antes de criar a transação e retirou a busca do contexto B2BL do callback TM para o diálogo correspondente. BYE e CANCEL passam pela terminação da tupla e pela transação INVITE original. O BYE passou nas duas pernas antes da verificação do CANCEL. Durante a preparação do `487`, o `200` do BYE de saída voltou, mas a sessão permaneceu no relay dentro da janela de três segundos. A correção da limpeza após a resposta remota exige repetir ambas as ordens, inclusive com um novo re-INVITE sobreposto.

#### Candidato sobre `dc822c7`

O B2BE identifica o UAS do re-INVITE pela transação TM e revalida seu identificador ao entrar no B2BL. A referência de mídia é adquirida com o lock B2BE liberado e fica no contexto de processamento até seu destrutor. As saídas de erro ao alocar ou copiar o contexto liberam o bucket efetivamente adquirido. Quando o BYE de entrada é respondido localmente com o re-INVITE ainda pendente, o B2BL encaminha o BYE à outra perna. Respostas de outras transações preservam a entidade até a resposta final do BYE, que destrói a tupla e aciona o DELETE NG. A revisão independente conferiu também a liberação pelo `408` sintético do TM por leitura do código.

O patch usa OpenSIPS `3.6.10-1`, revisão `777caadd07`, sob GPL-2.0-or-later nos módulos alterados. As rotas de script do B2BL permitem tratar requisições e respostas da sessão, mas a decisão concorrente depende da identidade do UAS e dos locks das entidades internas. O build exige `LUMINOR_OPENSIPS_RECOVERY_CANDIDATE=1`. A retirada do patch depende de uma versão upstream que preserve a correlação do CANCEL e o teardown do BYE nas mesmas regressões. [Release fixada](https://github.com/OpenSIPS/opensips/releases/tag/3.6.10) · [Rotas do B2BL](https://docs.opensips.org/manual/3-6/modules/b2b_logic/)

Em Debian 13 amd64 offline, `lab/build-p2-opensips-candidate.sh` verificou o SHA-256 do tarball e compilou cinco módulos. A suíte `lab/run-p2-deferred-reinvite.sh` aprovou `opensips -C` e 26 chamadas em seis modos com os módulos sem instrumentação. Passaram CANCEL, CANCEL tardio, BYE antes do ACK, ressincronização após `488`, recuperação desligada e re-INVITE deferred padrão. Passaram também `bash -n` e 60 testes Python.

A build separada de bancada repetiu as duas ordens de CANCEL e BYE em ambos os sentidos. Nos quatro diálogos, o `487` correspondeu ao re-INVITE cancelado, nenhum INVITE saiu após o CANCEL e o BYE chegou à outra perna. As sessões NG chegaram a zero após a resposta. Nos dois ensaios sobrepostos, o primeiro re-INVITE recebeu `487`, o segundo recebeu `500`, cada ponta recebeu 8 de 8 pacotes RTP e o BYE deixou zero sessões. A primeira execução do caso sobreposto parou por falta da pausa exigida pelo executor. A repetição instrumentada habilitou a pausa e reexecutou os três cenários. Nenhuma captura registrou perda no kernel.

Os logs e manifestos de bancada ficam sob `.worktrees/rtpengine-planner-source`, nos diretórios `recovery-cancel-dc822c7-review`, `recovery-cancel-dc822c7-review-clean` e `recovery-cancel-dc822c7-review-instrumented-retry`. O manifesto dos cinco módulos sem instrumentação tem SHA-256 `a37b41c30667c3fd1992eebd8121b9a9730463c380d2e9aa17ea240490043b6d`.

| Captura instrumentada | SHA-256 |
| --- | --- |
| `before-check/call.pcap` | `79c0dbaac17ce794dc583bd6737c38519d6ea241399017b12aef466deb71b835` |
| `before-reply/call.pcap` | `7e093a835853d0c34c8ff614a3664a875e307a52725e1ed9d7b05b41d1ec069d` |
| `overlap/call.pcap` | `d5e79037dcd3f75fc37110df07c0005115c36e4f8cff4af93f73f423988eb74c` |

Para este ensaio funcional, QG1, QG2, QG3, QG5, QG6, QG8 e QG9 ficaram em `PASS` com a revisão de ownership, a conferência do tráfego por perna, os interleavings controlados, o isolamento, a rejeição de CANCEL obsoleto, a checagem de sintaxe e a aplicação ao upstream fixado. QG4 verificou locks e referências por revisão e segue `BLOCKED` para a homologação até o ensaio instrumentado de falhas de alocação no OpenSIPS. QG7 segue `BLOCKED` até medir na bancada de capacidade. O log de compilação conserva os três avisos do candidato anterior, dois de qualificador `const` e um sobre possível argumento nulo no log do relay.

#### Repetição funcional na Lightsail

Em 13/12/2026, a Lightsail repetiu as seis suítes e 26 chamadas com os módulos sem instrumentação sob `flock -n ~/luminor-lab/aws-suite.lock`, em namespaces sem rota padrão. As capturas tiveram zero perdas no kernel. A primeira execução passou os cenários SIP/RTP e falhou na comparação literal do contador de validade da rota IPv6 anunciada. A repetição retirou somente esse contador da comparação da rota e preservou os mesmos binários. Rotas, interfaces, namespaces nomeados, listeners e firewall conferiram. O Alpha respondeu HTTP 200 e a fila foi liberada.

O bundle `recovery-cancel-dc822c7-review-v2.tar.gz` tem SHA-256 `59bb01b85f308a91da33eb8fb7296ac81b442aa22fa37c73b14cd1cb5d3cd974`. As evidências estão em `~/luminor-lab/packages/recovery-cancel-dc822c7-review-v2`. O SHA-256 comum a `before.txt` e `after.txt` é `b42a3960a807f34f87c2e368d85cb1741cd76193df599e17fc0cec2d899d25a0`. A captura `results/cancel/call.pcap` tem SHA-256 `0584ea578a75116e32f837d49cc7645958ffe825c3f4f58bc6651d4d9e798857`, e `results/bye/call.pcap` tem `dcfca1388ad8f8f8eb35e8a4b5556044b899fc23884acaeba66881e75149291b`. QG10 da etapa funcional tem revisão independente, manifesto e resultados do candidato. As pausas para forçar a ordem dos eventos foram exercitadas na bancada local.

#### Falhas de alocação no ingresso SIP

Em Debian 13 amd64 offline, a build instrumentada sobre `cf481b9` forçou a falha de criação do contexto B2BE e da cópia da chave B2BL. O ensaio atingiu cada ponto durante o ingresso de re-INVITE e CANCEL, partindo do chamador e do destino. As oito chamadas conservaram 8 de 8 pacotes RTP por ponta e RTCP bidirecional. O pedido afetado parou antes do egresso. O destino ainda pôde finalizar com `488` o re-INVITE cujo CANCEL foi descartado. Hold e resume no mesmo diálogo voltaram a adquirir o bucket. Cada BYE recebeu `200` e deixou zero sessões NG. A captura teve zero perdas no kernel em todos os casos.

Em um contêiner Debian de bancada, execute o build abaixo. As suítes precisam de namespaces de rede separados do namespace principal.

```bash
LUMINOR_OPENSIPS_RECOVERY_CANDIDATE=1 LUMINOR_OPENSIPS_TEST_ALLOCATION_FAULTS=1 \
  bash lab/build-p2-opensips-candidate.sh "$BUILD"
for point in invite-ctx invite-key cancel-ctx cancel-key; do
  sudo env LUMINOR_REINVITE_RECOVERY=1 LUMINOR_REINVITE_RECOVERY_CANCEL=1 \
    LUMINOR_LAB_RECOVERY_ALLOC="$point" unshare -n bash lab/run-p2-deferred-reinvite.sh \
    "$BUILD/modules" "$RTPENGINE_BIN" "$OUT/$point" deferred
done
```

O builder marca o artefato instrumentado, o executor exige que a marca corresponda ao modo selecionado, e o empacotador Debian recusa a variável de instrumentação. A auditoria confere o ponto registrado, os marcadores do log, ambos os sentidos e a ausência de egresso SIP na janela da falha. O ensaio cobre a retenção do bucket após a falha. A contagem de referências internas do TM e as falhas de envio concorrentes a CANCEL e BYE exigem instrumentação própria.

| Captura sob `.worktrees/rtpengine-planner-source/recovery-cancel-cf481b9-allocation-reviewed` | SHA-256 |
| --- | --- |
| `invite-ctx/call.pcap` | `361fdfe008751628606b03f0c4c8889cc3417ed36d0edf4b922dca53eafd2b9d` |
| `invite-key/call.pcap` | `6a5dd9ec51a4f9c5f698145db34fc241a5efd593f7752acbd3a0c941dca57461` |
| `cancel-ctx/call.pcap` | `37c0add14703b40d45e41feca640affe36a7b03db7c5dd0a2694f8c323f1dc9b` |
| `cancel-key/call.pcap` | `03dcdbd427495d2c52c06518029b92c91e553cef2b2bf849ab79cbf14e2f6456` |

#### ACK antes do final do re-INVITE

O controle offline em `cf481b9` enviou um ACK com o branch do re-INVITE após `180 Ringing`. O destino enviou `488` e recebeu o ACK do SBC. A origem ficou sem `488` nos quatro segundos de observação. A captura `.worktrees/rtpengine-planner-source/recovery-cancel-cf481b9-premature-ack/call.pcap` tem SHA-256 `a61b3ac612e9d3c85ceae92f6c1ac043cc020d6edf44c7f1d001b143161a0576`.

No OpenSIPS `3.6.10-1`, o TM admite a busca pelo Via como ACK transacional de INVITE somente após final negativo. Isso preserva o slot do INVITE provisório inclusive quando a requisição chega ao caminho `t_newtran` sem entidade B2BE. ACK de `2xx` continua na busca por diálogo. A verificação pertence à seleção da transação TM e reaproveita a regra de status da busca sem cookie RFC 3261. O patch está restrito ao build opt-in. Sua retirada depende de a versão upstream cobrir o controle de ACK após `180` e a sequência legítima de CANCEL, `487` e ACK nos dois sentidos.

O build limpo passou seis suítes no contêiner Debian, com 28 chamadas. Os dois novos controles enviaram ACK após `180` e antes de CANCEL. O ACK antecipado ficou na perna de origem e a transação continuou a aceitar CANCEL, `200`, `487` e o ACK negativo correspondente. Cada ponta recebeu os 8 pacotes RTP na janela verificada. A sessão foi removida no encerramento. A revisão independente confirmou o caminho do ACK de `2xx` e do CANCEL. O PCAP de `recovery-cancel-tm-ack/cancel` tem SHA-256 `0a081d80fea1bf6d2edfba1f4eebe4c80feffa80bb067bda733b3ed23643b0ec` e zero perdas no kernel.

A Lightsail repetiu as 28 chamadas nas seis suítes em namespaces isolados e sob a fila exclusiva. Todas as capturas tiveram zero perdas. O bundle tem SHA-256 `192303b57f47941bb633b3c903e2696b27625c19fc433c8361320e8076b7bd1a`. Em `~/luminor-lab/packages/recovery-cancel-tm-ack`, o PCAP de `results/cancel` tem SHA-256 `8c3870bf7b9782f277e4ba49e6a8726306d129eb860bc1bfea3ebe4694b42bef`. Os snapshots de interfaces, rotas, listeners e firewall coincidiram em `b42a3960a807f34f87c2e368d85cb1741cd76193df599e17fc0cec2d899d25a0`. A fila foi liberada e o Alpha respondeu HTTP 200.

#### Falha interna ao enviar o re-INVITE estabelecido

O ensaio de bancada sobre `ad63d4e` substituiu exclusivamente a chamada de envio do re-INVITE por um retorno de falha na build de teste. Debian 13 amd64 e OpenSIPS 3.6.10 executaram cada chamada em um namespace sem rota padrão. O controle variou a chegada do BYE antes e depois do final local, nos dois sentidos. Com o chamador como origem, o destino recebeu um ACK extra com CSeq 2. No sentido inverso, a origem recebeu `200` para BYE e `503` para o re-INVITE, e o destino ficou sem BYE nos quatro segundos observados. A matriz registra o controle como reprovado.

| Captura em `.worktrees/rtpengine-planner-source/recovery-local-send-baseline` | SHA-256 |
| --- | --- |
| `before-final-0/call.pcap` | `8ed9f54bb5ffcbae50de544e84539dcb8a5792683e980f2b3e11753b6e7c5aa8` |
| `before-final-1/call.pcap` | `a7e35c29e320ef88c786cf3b4ea2ed4be1baf3a4a44001390486ee745a40b9f9` |
| `after-final-0/call.pcap` | `d3f0e2f0d8df0749de80095b3af95bf67db08a38977bc01fc43350ebeb2a5003` |
| `after-final-1/call.pcap` | `735c8e2e7783b367ec26c276f1ea5920f67e995d1408ed46281e3923dece28b3` |

A revisão prévia identificou que um retorno genérico negativo pode ocorrer depois de o TM aceitar o envio. O próximo gate deve distinguir a falha antes do envio, correlacionar a identidade da transação UAS e conferir o desfecho do BYE e das referências TM. A aceitação exige um único final coerente, um único BYE remoto, nenhum ACK remoto para a oferta descartada e zero sessões NG.

O candidato opt-in distingue a falha antes do transporte pelo retorno da preparação do TM. O B2BL associa a falha ao hash e ao label da transação UAS de ingresso. Um BYE que retira essa UAS usa a mesma identificação para encerrar a outra perna e aguardar o final remoto. A resposta local `503` usa a guarda que impede publicar um final em outra geração. A revisão independente conferiu a passagem do resultado do TM e o isolamento da instrumentação. Resultados indeterminados após uma tentativa de transporte seguem sem essa classificação.

Na build de bancada com três workers, o ensaio inicializou a falha antes do transporte. BYE antes do final resultou em `487` local. BYE depois do final preservou `503`. Nas duas ordens e nos dois sentidos, saiu um único BYE por diálogo, sem re-INVITE, CANCEL ou ACK para a oferta não enviada. O ACK negativo local e o `200` do BYE remoto aparecem na captura. O RTPengine terminou com zero sessões. A build sem instrumentação também passou 28 chamadas nos seis modos de regressão usuais no contêiner. A contagem abrangente de referências TM e as falhas TLS após o transporte seguem pendentes.

O builder de bancada usa `LUMINOR_OPENSIPS_RECOVERY_CANDIDATE=1` e `LUMINOR_OPENSIPS_TEST_LOCAL_SEND_FAILURE=1`. Execute `lab/run-p2-deferred-reinvite.sh` com `LUMINOR_REINVITE_RECOVERY=1`, `LUMINOR_REINVITE_RECOVERY_CANCEL=1`, `LUMINOR_LAB_LOCAL_SEND_FAILURE=before-final` ou `after-final` e `LUMINOR_LAB_LOCAL_SEND_SIDE=0` ou `1`. Use um namespace e diretório de saída novos para cada combinação. O empacotador Debian recusa a opção de injeção.

| PCAP em `.worktrees/rtpengine-planner-source/recovery-local-send-three-workers` | SHA-256 |
| --- | --- |
| `before-final-0/call.pcap` | `3bbf0c248941f2fd696f3a414ee790c0b85d7b985055671546c5e5f31c3eb447` |
| `before-final-1/call.pcap` | `67ead4a4e12fa600e926ad9d29085bcc044670b27030e4b0b2fbf95f411a3fd1` |
| `after-final-0/call.pcap` | `7066fbdcf0d24902fea853628ff69b89b18ffbb0edf18a45e2bfad31619a4777` |
| `after-final-1/call.pcap` | `5c4ef13a46938768b200db8e11a36659e33eef51a8071ceb007d5887589c65f1` |

Na Lightsail, os módulos limpos passaram as mesmas seis suítes funcionais, com 28 chamadas em namespaces userspace sob a fila exclusiva. Todas as capturas tiveram zero perdas registradas. A injeção de falha foi verificada na bancada local. Na VM, o SHA-256 do bundle é `22548301910910ab536d61fe0934af75a86af02e09635c81a38e3d19bb9c0af6` e o PCAP do CANCEL tem SHA-256 `1ae42be02657d30b326832dd947f83adec19ab4156d35769b4b092b05ea99121`. Os snapshots IPv4 e IPv6, interfaces, listeners e firewall coincidiram em `b42a3960a807f34f87c2e368d85cb1741cd76193df599e17fc0cec2d899d25a0`. A fila ficou livre e o Alpha respondeu HTTP 200. As evidências ficam em `~/luminor-lab/packages/recovery-local-send`.

### Liberação do buffer TM antes do transporte

O OpenSIPS 3.6.10 monta os campos do diálogo em um buffer compartilhado antes de registrar o primeiro ramo UAC. Se o envio local é bloqueado nessa etapa, a célula chega ao destrutor com zero ramos e o laço existente não libera esse buffer. O patch libera o buffer do ramo zero na destruição da célula local, depois dos callbacks e da limpeza do contexto. A revisão independente verificou o tempo de vida dos cabeçalhos e a exclusão mútua com o laço dos ramos registrados.

Com a injeção de bloqueio existente, quatro chamadas em contêiner registraram a liberação efetiva do buffer no mesmo par hash/label da UAC bloqueada, com zero ramos e zero referências. A UAS do Call-ID e CSeq de ingresso chegou ao destrutor com zero referências, sob identidade própria. Houve `487` para BYE antes do final e `503` depois dele, nas duas direções. As quatro capturas tiveram zero perdas e cada chamada encerrou sem sessões NG. O retorno `-2` da rota local converge para o mesmo descarte por leitura de código e segue sem verificação dinâmica específica.

| PCAP em `.worktrees/rtpengine-planner-source/recovery-tm-refs-v3` | SHA-256 |
| --- | --- |
| `before-final-0/call.pcap` | `1b37468829850a581cd97b43b8df3244f6e21eb05573f8ea4e6f09d988f8c51d` |
| `before-final-1/call.pcap` | `7b42eb60031beba6bc8959762800867cbedf5daba824d7d6c9d126bf2f738863` |
| `after-final-0/call.pcap` | `9e70fda5566934db9d2245dfce5107638989cd45d5de16c4674860dfb4be1b2a` |
| `after-final-1/call.pcap` | `19065bfe31ea3132e78d5f80a7513ee5149a7087cf78892695626f39e214d2e6` |

Em contêiner, o candidato sem instrumentação passou 11 chamadas de CANCEL e 6 de BYE ampliado, com zero perdas. Os PCAPs sob `.worktrees/rtpengine-planner-source` são `recovery-tm-buffer-final-bye/call.pcap`, SHA-256 `49c61540c521eae1406904c613bc14362710e6367631535cb9507e264fca5f68`, e `recovery-tm-buffer-final-bye-extended/call.pcap`, SHA-256 `d77780970f54b4bae76c115b8a875c76bdafdbe6619003f7b839eec0f8e63786`.

### Retorno após uma tentativa de transporte SIP

Uma sonda de bancada sobre `820dd4a` executou o envio UDP real do re-INVITE e simulou um retorno negativo após o sucesso de `SEND_BUFFER`. Nas duas direções, o peer recebeu a oferta, respondeu `488` e recebeu ACK. A perna de origem recebeu `488`, cada ponta recebeu os oito pacotes RTP da janela posterior e o BYE encerrou a sessão NG. O PCAP `.worktrees/rtpengine-planner-source/recovery-tm-post-send-udp/call.pcap` tem SHA-256 `50716465f24fc1dd496809f5d7d404ac001281fddec773b3ac2b45e558b2a796` e zero perdas. As sondas locais ficam no diretório `.worktrees/rtpengine-planner-source` sob os nomes `recovery-tm-post-send-instrument.local.py` e `recovery-tm-post-send-fixture.local.py`.

Permanecem pendentes o erro real do transporte, a sobreposição com CANCEL e BYE após tentativa de envio, TLS fixado à conexão e a contabilização de referências TM nessas janelas.

### Reserva de portas antes de alterar a mídia estabelecida

O patch `12.5.1.31-prepare-reoffer-ports.patch` consulta os mapas RTP sem alterá-los e reserva os sockets necessários antes de aplicar o diálogo NG. O preparo cobre as pernas RTP existentes com família, interface e MIDs estáveis, sem ICE. A decisão de latch, wildcard, correspondência ou substituição usa o mesmo seletor do alocador. A preparação deriva transporte, direção e mux RTCP com as rotinas da aplicação e conserva a ordem do SDP.

Sob o lock de escrita da chamada, o plano retém os sockets brutos por seção. Se qualquer reserva falhar, devolve também os sockets das seções anteriores e responde `Ran out of ports` antes de alterar o diálogo. Se todas passarem, a aplicação valida a mídia, a interface e o número de portas e transfere os sockets à chamada. A revisão independente conferiu a equivalência do seletor, o descarte parcial e o gate que impede a geração ou cópia de um MID de mudar a seleção das seções seguintes. Mudanças de topologia fora do preparo e falhas tardias na reescrita SDP seguem pendentes para o rollback geral. [Alocador e aplicação no upstream fixado](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/call.c)

Com o candidato instrumentado, `--port-rollback` confirmou a recusa em `20000–20007`. `--partial-port-rollback` deixou um par livre em `20000–20009`, confirmou a recusa da segunda reserva e conseguiu reutilizar o par liberado em uma reoferta de uma seção. Ambos repetiram a recusa duas vezes e verificaram 10 pacotes em cada direção de cada uma das duas seções antes e depois, nas portas anteriores e com os payloads PCMA e G.729 esperados. O teardown deixou a lista vazia.

As projeções NG, a suíte upstream, 17 casos locais e quatro chamadas SIPp das variantes Standard e Optimized passaram com UBSan em modo de interrupção no primeiro erro. A reoferta SIP em TLS 1.3 com SDES em ambas as pernas preservou áudio e entregou pelo menos 200 pacotes autenticados em cada ponta nas novas portas. As primeiras tentativas desse ensaio exigiram corrigir o executor de namespace, carregar os módulos OpenSIPS lab18 com os validadores atuais e usar Python 3.13 com o `pylibsrtp` compatível. O ensaio final terminou com zero chamadas NG.

| Evidência em `.worktrees/rtpengine-planner-source` | SHA-256 |
|---|---|
| `rtpengine-reoffer-ports-final` | `eb57bb018cb197f520ce89e4f0276a43f1de2c01bc8489aed1c6c36f9add86be` |
| `reoffer-ports-final-test-transcode.log` | `92d9f500c6ffdb217b335a29f5fc92323a7c2f4fe703673b0f173ef98f4508c0` |
| `ng-reoffer-ports-final.pcap` | `b606c02d9e0f803294785c2631e7ca28418d8e1496117dc15f55d7b0e771fbed` |
| `ng-reoffer-ports-final-partial.pcap` | `8c904a92a255c3393f46987ce9c80735ee3d66d56fd94276b14d55a2ccd0a073` |
| `reoffer-ports-sdes-final/call/call.pcap` | `0c09d40f66b2a7eb7b391388939cc9293e21575eb3f18dff89745356f900478e` |

### Inserção em lista vazia e serialização de strings vazias

O patch `12.5.1.31-null-list-and-empty-json-string.patch` parte do código Sipwise 12.5.1.31, licenciado sob GPL-3.0-or-later com exceção OpenSSL. O binário instrumentado de `8399b9c` encerrou no primeiro `offer` com `UBSAN_OPTIONS=halt_on_error=1`. A criação inicial de sessão e strings vazias no NG são operações normais. A correção mantém `NULL` como argumento da GLib para lista ou posição de inserção ausente e mantém o byte terminador ao serializar chaves e valores JSON vazios. A revisão confirmou que o nó continua embutido na chamada e que as referências, a ordem da lista e os locks do iterador permanecem válidos. [Lista tipada no upstream](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/lib/containers.h) · [Serializador fixado](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/bencode.c)

A macro publicada no `master` da Sipwise preservava as expressões que originaram o aviso. Retire o patch quando a versão escolhida para o pacote incorporar correções equivalentes e passar na regressão do daemon e no teste de chave e valor vazios sob UBSan. [Macro no upstream](https://github.com/sipwise/rtpengine/blob/master/lib/containers.h#L388)

Com `UBSAN_OPTIONS=halt_on_error=1`, o candidato corrigido passou em 405 verificações upstream e 16 casos locais, incluindo serialização da chave e do valor vazios. Em dois namespaces, cada execução abriu duas chamadas simultâneas, removeu ambas e readmitiu uma nova. Em seguida, `lab/check-p2-codec-usage.py` completou a regressão com e sem `--plan`. Os daemons permaneceram ativos até o fim e seus logs ficaram sem avisos do UBSan. Também passaram quatro chamadas SIPp PCMA ↔ G.729 e PCMU ↔ G.729, com 20 de 20 janelas de tom por ponta e saídas equivalentes nas duas variantes. Os logs SIPp estão em `.worktrees/rc2-private-artifact/ubsan-final-PCMA` e `ubsan-final-PCMU`. As evidências NG estão em `.worktrees/rtpengine-planner-source`.

| Artefato local | SHA-256 |
|---|---|
| `rtpengine-ng-ubsan-verified` | `6621678f971b086978df43749775b076542bdb188c514004c607871d1cf9a2b8` |
| `ng-ubsan-verified-with-plan.pcap` | `223eef1be892a9a00f0c2546d380090882b33175d73e635f15fff509362219e7` |
| `ng-ubsan-verified-control.pcap` | `3ad03467f33fad79b5f0523be03f8b6a1bf2121a2c305112b8b35fde5b6cb0b7` |
| `ng-ubsan-verified-test-transcode.log` | `c9009a9cfd86617f83b50dca11fe9a95a0cf7e9a8eb38ed75ec4f58efa7e364b` |

### Regressão das transições com o limite por sessão

Execute em Debian 13.7 amd64 com iproute2, Python 3 e o binário lab25.2 extraído. Execute o seguinte a partir da raiz do checkout, em um namespace novo e isolado. O caminho absoluto do binário deve ser informado em `RTPENGINE_BIN`.

```bash
sudo env RTPENGINE_BIN="$RTPENGINE_BIN" unshare --net -- bash -ec '
  ip link set lo up
  for interface_address in 192.168.56.20 192.168.56.30 192.168.56.40; do
    ip addr add "$interface_address/32" dev lo
  done
  "$RTPENGINE_BIN" --config-file=none --foreground --log-stderr \
    --table=-1 --nftables-chain= --interface=192.168.56.20 \
    --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 \
    --max-codec-transcoding-sessions=1 &
  relay_pid=$!
  trap "kill $relay_pid 2>/dev/null || true" EXIT
  for attempt in {1..20}; do
    if python3 lab/rtpengine_ng.py ping >/dev/null 2>&1; then break; fi
    kill -0 "$relay_pid"
  done
  python3 lab/check-p2-codec-transitions.py
'
```

Evidência local no contêiner `luminor-sbc-lab-tests-20261129`, em `/var/tmp/luminor-a1-transition.ceB9VU/`. SHA-256 de `session.pcap` igual a `5ad55d141e8a1c48f52b37ff67a00fc9cfd2c110bc793fc4962489287457f2c8`, de `results.jsonl` igual a `ddd0f6a476e4328090b6cf12736b136184d6dc193ddfab4faf8a1de1324a4b75` e do binário igual a `86e01469768b6e6332a6d46127d28cd69520b4baf4069be7b859c58f5a4a2fcf`.

A repetição em `/var/tmp/luminor-a1-transition.E57V5r/` produziu o mesmo JSONL e a captura SHA-256 `5b4c2ee3a193c072b424227a712131019c421d18e1c4cad30d60742307dde64d`.

Na Lightsail, com o mesmo RTPengine lab25.2 em namespace sem rota padrão, o ensaio produziu o mesmo JSONL e dez pacotes por ponta em cada etapa medida. A captura `~/luminor-lab/evidence/codec-transitions-alpha/session.pcap` tem SHA-256 `64674583d10d3622c9772b18e8df2c82d15e358b9b03f26d48d97058645a680a`. A quota efetiva e o tratamento de uma resposta SIP incompatível continuam sujeitos a validação própria.

## Rollback de direção com transcodificação PCMA ↔ G.729

O patch `12.5.1.31-defer-transcoded-direction.patch` usa os handlers instalados para a mudança de direção com codecs e endpoints fixos. O final correlacionado reserva quota adicional sob o lock de escrita, troca as duas filas RTP e coteja o consumo observado com a projeção. Em erro, restaura as filas e devolve somente o delta. O SDP e o recibo são publicados após reconciliar a quota. Hold confirmado libera as direções suspensas, e resume pode receber recusa por saturação e ser repetido na mesma geração.

Em Debian 13 isolado, `lab/check-p2-ng-rollback.py deferred-transcode source.g711 source.g729` ocupou a classe G.729 → PCMA em outra chamada. A sonda confirmou que a vaga PCMA → G.729 continuou utilizável após a recusa e que a mesma geração concluiu após devolver capacidade. O binário normal em `.worktrees/rtpengine-planner-source/goal-758ac78-transcoded-direction` tem SHA-256 `33d094f10cd3067e2cd7b3e89cf879a0ce995d23b0f1cab3c39c8b8893e2e9fb`. As 18 fixtures nativas e o controle defer PCMA passaram.

Os modos `deferred-transcode-fault` e `deferred-transcode-active-fault` exigem build descartável com `lab/inject-p2-direction-rollback.py`. Verificam a devolução da quota após falha na retomada e a continuidade quando a suspensão falha com áudio ativo. Com `--audio-out`, o segundo modo capturou quatro segundos de RTP. Após o aquecimento, sequência, timestamp e SSRC permaneceram consistentes. O RTCP SR reportou contadores traduzidos nas portas antigas antes e depois da falha. O FFmpeg decodificou os payloads e `check-pcma-tones.py` confirmou 880 Hz e 440 Hz em 20 de 20 janelas nas duas pontas. O relatório UBSan e os tons estão em `.worktrees/rtpengine-planner-source/goal-758ac78-transcoded-ubsan`. O SHA-256 de `deferred-transcode-active-fault.jsonl` é `e92101aa8d66dcafdd695e1dda066ea0865cba47ef3f3b7a5b359b132af139bb`.

O ensaio cobre a alteração de direção de um diálogo de áudio RTP/AVP com codecs fixos pelo NG. Permanecem pendentes as transições de codec e endpoints, as demais fronteiras de injeção e o fluxo SIP com OpenSIPS. A renegociação experimental segue opt-in.


## Extensão do rollback de direção a PCMU ↔ G.729

O patch `12.5.1.31-defer-pcmu-direction.patch` admite PCMU estático (PT 0, mono, 8 kHz) em par com G.729 (PT 18). O cálculo identifica qual perna respondeu e usa as classes PCMU → G.729 e G.729 → PCMU. Cada mudança de direção preserva os codecs e endpoints instalados e usa o mesmo commit NG correlacionado.

Com `--pcmu`, `lab/check-p2-ng-rollback.py` verificou hold, resume, sendonly e recvonly. A sondagem de admissão ocupou G.729 → PCMU. Uma oferta concorrente comprovou que PCMU → G.729 seguia disponível após a recusa e outra usou G.729 → PCMA. A mesma geração concluiu quando houve capacidade.

No build UBSan, a injeção depois de cada troca verificou sockets, handlers e estado da negociação. Com mídia ativa, o ensaio da segunda troca preservou 200 pacotes por perna e a continuação de 100 pacotes manteve sequência, timestamp e SSRC. Os Sender Reports reportaram 300 pacotes em cada perna. Quatro segundos de μ-law e G.729 foram decodificados e confirmaram os tons de 880 e 440 Hz em 20 de 20 janelas por ponta. A falha na retomada ficou no hold até o retry da mesma geração. O teardown deixou zero sessões. O controle PCMA ↔ G.729 repetiu o ensaio da segunda troca com o mesmo resultado. Binário, logs e áudio em `.worktrees/rtpengine-planner-source/goal-a4009b6-pcmu`.


## Troca preparada da ponte PCMA ↔ PCMU

No RTPengine 12.5.1.31, o patch `12.5.1.31-defer-g711-bridge-swap.patch` estende o NG opt-in a uma seção RTP/AVP em userspace, com as duas pernas em sendrecv, codecs estáticos de 8 kHz, RTP e RTCP separados e endpoints fixos. A oferta muda o payload anunciado no SDP preparado. O tráfego da ponte anterior continua até o final correlacionado.

Na confirmação, cada candidato possui codec store, tabela de consulta e fila de handlers. Os handlers de passthrough usam o construtor da versão fixada. O lock de escrita impede que o tráfego observe uma troca parcial. Em erro, a engine restaura os objetos em ordem inversa e libera os candidatos. Depois das duas trocas, o RTPengine registra as estatísticas do payload e publica o SDP e o recibo. O alocador, as filas de encaminhamento e as quatro portas continuam com a mesma identidade.

A referência nativa altera a ponte durante o caminho comum de oferta e resposta. A extensão usa a reescrita de SDP já disponível para adiar a mudança até a confirmação, evitando reaplicar um SDP em caso de erro. Reavalie o patch quando a versão fixada oferecer preparação e confirmação reversíveis com o mesmo contrato NG.

A sonda `lab/check-p2-codec-transitions.py --deferred-bridge-codec-swap` confirmou PT 8 → PT 0 → PT 8, payloads idênticos, RTCP nas duas direções, recusa de resposta incompatível, repetição do recibo e descarte. Com `--bridge-fault-leg 1` ou `2`, em build descartável com `lab/inject-p2-bridge-codec-rollback.py`, o RTP atravessou a recusa NG e a instrumentação confirmou as referências anteriores dos codecs, handlers, cache, SDP, estatísticas e sockets. A repetição da mesma geração concluiu e o teardown deixou zero sessões. Binário normal e build UBSan em `.worktrees/rtpengine-planner-source/goal-93aea8f-bridge-final` e `.worktrees/rtpengine-planner-source/goal-93aea8f-bridge-ubsan-final`. As 18 fixtures nativas e os controles PCMA/PCMU ↔ G.729 passaram. O gate do grafo geral permanece em FAIL.

O pacote Debian de bancada incluiu os cinco módulos com hashes conferidos e o patch do TM. Com os módulos Debian de base, a configuração passou na validação e três chamadas confirmaram recusa, hold, resume e CANCEL real, com RTP e RTCP e zero sessões residuais. O SHA-256 do pacote em `.worktrees/rtpengine-planner-source/recovery-tm-main-package` é `bbd026d8c87a92e093ecf9e0eadacc6027e10763ffdfbb5e04fe703dbce3b7cc`.

## Preparo privado de handlers G.711/G.729

A preparação cria o handler, seus payload types e a tabela SSRC em objetos privados. Abrange PCMA ↔ G.729 e PCMU ↔ G.729 com PT estático, 8 kHz, 20 ms e G.729 sem Annex B, em processamento síncrono e sem buffers de atraso. O descarte de um candidato libera seus próprios recursos. O caminho legado continua a publicar após a inicialização e preserva o reuso de um handler compatível.

A revisão independente confirmou o ownership da entrada SSRC inicial e identificou a publicação como fronteira irreversível para os sequenciadores do monólogo. A integração ao NG deve chamar a publicação sob o lock de escrita da chamada, depois de concluir as operações falíveis de quota, troca das duas pernas, preparo do SDP e preparo do recibo.

A execução offline da suíte sem sanitizadores passou 19 fixtures. A nova fixture cobre as quatro direções de codec, rejeição de ptime e atraso fora do perfil, descarte sem efeito no sequenciador ativo, publicação idempotente e retorno do contador de handlers no teardown. O log em `.worktrees/rtpengine-planner-source/goal-69a0e1f-transcoder-repeat/staging.log` tem SHA-256 `85948a22d9587fbf96e9da3951c7a235f560b712c1d4d1d5657b51f4cb98e0ec`. A execução combinada ASan/UBSan falhou com SIGSEGV antes da saída da suíte. A causa ainda precisa ser isolada. A integração da mudança de ponte para transcoding e a matriz de falhas continuam pendentes.

A build UBSan recompilada com o tarball fixado passou as mesmas 19 fixtures no contêiner offline. O binário em `.worktrees/rtpengine-planner-source/goal-69a0e1f-detached-ubsan-exact/rtpengine` tem SHA-256 `4a3393a175e65e4d452cba0c60901532e227af758e5247d7694bf2336fb18bdf`. Os controles de hold e resume de chamadas já transcodificadas em PCMA/G.729 e PCMU/G.729 preservaram os pares de portas, retornaram a quota anterior após resume, rejeitaram a chamada concorrente ao atingir o limite e deixaram zero sessões. Em cada controle, RTP entregou 100 pacotes por ponta após a retomada e o relatório RTCP confirmou 100 por sentido. As capturas `goal-69a0e1f-detached-ubsan-media-v2/call.pcap` e `goal-69a0e1f-detached-ubsan-pcmu/call.pcap` tiveram zero perdas e SHA-256 `8a92793681a6356a5b10f75aa8387e16c01111348d8fd56eda784760cd063996` e `d75154240752d85b04ab52d0ae77635dd555b89268556e51201e292063f7f48f`.

Na referência do caminho nativo, a sequência ponte PCMA, transcoding PCMA/G.729 e retorno à ponte manteve os mesmos pares de portas. A fase transcodificada entregou 200 pacotes por ponta e RTCP bilateral. Os WAVs decodificados confirmaram 880 Hz e 440 Hz em 20 de 20 janelas por ponta. O relatório `.worktrees/rtpengine-planner-source/goal-69a0e1f-transcoder-staging/native-bridge-transcoder.jsonl` tem SHA-256 `b0666424d5fdd435e5699453676fed32e6d926572a91a3dbe529fea2a335df1b`. A aplicação nativa muda o uso de codec já na oferta. O gate da transição adiada exige que a mídia anterior continue até o commit.

A versão revisada rejeita um descritor cujo `codec_def` discorda do codec estático e publica a estatística pela definição de destino do próprio handler. A fixture verifica a chave global, os descritores e uma única publicação nas quatro rotas. As 19 verificações passaram novamente na build normal e na build UBSan `.worktrees/rtpengine-planner-source/goal-69a0e1f-transcoder-reviewed-ubsan`, binário SHA-256 `f669320abe7f595a59e2bd4852d88bdd7622f40ac8b164f0dd7ab63e4bc54c7d`. Nesse binário, a transição nativa repetiu os 200 pacotes por ponta, o RTCP bilateral e os dois tons em 20 de 20 janelas. O relatório `native-bridge-transcoder.jsonl` tem SHA-256 `dd57f77d58ac95ac4290a46d657a548cfc17049a41bc17e4ecf760ed51129eff`.

## Confirmação NG da troca de ponte para G.729

O RTPengine 12.5.1.31 aceita `codec-defer` em ponte PCMA ou PCMU com uma seção RTP/AVP, sendrecv, ptime de 20 ms, quatro portas fixas e processamento em userspace. A oferta pede `codec.mask` com o G.711 ativo e `codec.transcode` com G729. O SDP preparado anuncia PT 18 com `annexb=no`. A resposta correlacionada precisa selecionar o mesmo formato e avançar a versão SDP. Pontes com origem SDP reescrita ou limite legado de sessões de transcodificação configurado ficam fora desse caminho.

A oferta preparada mantém a mídia e a quota da ponte. A resposta final prepara os dois candidatos, adquire as duas classes direcionais e troca stores, handlers, atributos dos sinks e tratamento RTCP sob o lock da chamada. Depois de reconciliar o consumo, a engine publica os transcoders, SDP e recibo. Se uma troca falhar, o RTPengine restaura a ponte e devolve o delta de quota. A mesma geração pode confirmar após a liberação de capacidade.

Em Debian 13 offline, `lab/check-p2-ng-rollback.py bridge-upgrade` verificou saturação, commit com a resposta UDP descartada e replay com cookie novo. `--pcmu` repetiu o cenário em μ-law. Após confirmar, chegaram 200 pacotes convertidos por ponta. O RTCP reportou o SSRC e 400 pacotes por fluxo incluindo as janelas da ponte. Os tons de 440 e 880 Hz apareceram em 20 de 20 janelas.

O binário UBSan com `lab/inject-p2-bridge-g729-rollback.py` forçou falha após cada troca e antes de assentar a quota. Nas seis chamadas, os 100 payloads por ponta atravessaram a janela de rollback byte a byte. O RTCP permaneceu bilateral e foram restaurados sockets, handlers, caches, SDP, recibo e quota. Em 16 disputas com DELETE, ocorreram 12 confirmações antes do DELETE e quatro finais após a remoção. Todas devolveram as 200 portas e deixaram zero sessões.

Os binários em `goal-2d7fac9-bridge-upgrade-normal` e `goal-2d7fac9-bridge-upgrade-ubsan`, sob `.worktrees/rtpengine-planner-source`, têm SHA-256 `61b7b7315dad4c5d94417bd013228d44a739b675b0c83df74adbd7f660fc7923` e `7d222c61737e01020366b32eccb5a5aaa0e0b2616cbb16936148287869e05ff7`. O relatório `bridge-upgrade-delete-race.jsonl` tem SHA-256 `58579e670ccb54be22689e39bfc817df5d5883f636bf428e9b7ba19d0540c8c2`. As 19 fixtures nativas, os controles de direção já transcodificada e os negativos de origem, formato, limite legado e descarte passaram. O grafo geral, a transição inversa e a ligação desta troca ao OpenSIPS continuam pendentes.

## Confirmação NG da volta de G.729 à ponte

A perna G.711 pode pedir `codec-defer` com `codec.mask` contendo G729 e `codec.transcode` contendo somente o PCMA ou PCMU já ativo. O SDP preparado oferece o G.711 à perna que usava G.729. O final deve escolher esse mesmo G.711. O recorte usa uma seção RTP/AVP sendrecv com 20 ms, portas fixas, sem jitter buffer, sem origem reescrita e sem limite legado de sessões. A oferta pendente preserva a mídia antiga e as duas reservas direcionais.

No final, a troca reversível instala os handlers de ponte, restaura o encaminhamento direto de RTCP e valida uso de conversão zero antes de liberar a quota. Sob o mesmo lock, a geração de saída avança, as filas dos sequenciadores aposentados são descartadas e o SDP e o recibo são publicados. O timer confere a geração antes de enviar um pacote transcodificado ainda sob controle do relay. Pacotes já entregues ao socket seguem o ciclo do transporte.

Em Debian 13 isolado, `lab/check-p2-ng-rollback.py bridge-return` confirmou perda do recibo, retry com cookie novo, recusa de lei incompatível e readmissão de outra chamada após devolver quota. `--pcmu` repetiu o ensaio, e `bridge-return-round-trip` comprovou ida e volta no mesmo diálogo nas duas leis. A ponte entregou 100 pacotes por ponta com cabeçalhos e payloads idênticos, incluindo SSRC, sequência e timestamp. SR e RR compostos passaram byte a byte nas duas direções.

Com `lab/inject-p2-bridge-g729-rollback.py --paced-output` no binário UBSan, três pontos de falha por lei mantiveram RTP convertido e RTCP traduzido. A instrumentação conferiu handlers, tabela SSRC do handler, caches, SDP, sockets, geração e quota originais. A mesma geração concluiu após cada erro. Os marcadores do timer confirmaram a produção e o descarte de um antigo quadro agendado em cada lei. As 16 disputas com DELETE devolveram as 200 portas nas duas ordens e deixaram zero sessões.

Os binários em `goal-9745b7f-return-normal` e `goal-9745b7f-return-ubsan`, sob `.worktrees/rtpengine-planner-source`, têm SHA-256 `78317fefb184c0538e25d8923270836093a733dd5c7d9f8ebe06e2c57cc053d1` e `08e05501ceda86690df2daf01e980d85dff09bbd6d5cd08747567ef4cff837c0`. As 19 fixtures nativas, o descarte da geração e os controles da transição para G.729 também passaram. A integração com OpenSIPS e a troca do grafo fora do recorte seguem abertas.

A build `goal-ef280ef-return-preparation-ubsan`, SHA-256 `91cb6905ef4521b36fb625ed7d7af54eb17d1bae7c8ac4044dfae1cb63e07a75`, também rejeitou após formatar oferta e resposta e após construir o primeiro handler. Nas seis execuções PCMA e PCMU, RTP e RTCP da transcodificação e quota passaram. A falha de oferta permitiu preparar a mesma geração, e as duas falhas na resposta permitiram confirmar a proposta preservada.


## Primeiro ensaio SIP da troca de codec

Em Debian 13 offline, um módulo OpenSIPS 3.6.10 de bancada adicionou a seleção canônica de codec exclusivamente aos PREPAREs das gerações 2 e 3. Um diálogo com duas pernas PCMA fez re-INVITE para anunciar G.729 ao destino e outro para voltar a PCMA. O lado de origem continuou em PCMA. O PCAP confirmou as opções nas ofertas e os recibos correlacionados. As respostas finais do peer e os ACKs completaram as duas negociações, os pares RTP permaneceram fixos, a quota foi devolvida na volta e o BYE deixou zero sessões NG.

O PCAP em `.worktrees/rtpengine-planner-source/goal-bf0c1ea-sip-codec-wire/sip-confirmed/call.pcap` tem SHA-256 `012b13d4ed928aaca2446a3ac01468be87ee20906811e2b5d3c9720cc218ed1c` e zero perdas na captura. Os resultados do fio estão em `ng-summary.jsonl` no mesmo diretório. A marcação das duas gerações pertence ao módulo descartável do ensaio.

A variante de bancada repetiu a ida e volta em PCMU. Nas duas leis, o CANCEL durante o upgrade recebeu 200 para o CANCEL, 487 para o re-INVITE e o ACK correspondente. O NG abortou a mesma geração e a ponte entregou os oito pacotes por ponta em cada janela de mídia, inclusive durante a pendência e após o final. Os três PCAPs adicionais registraram zero perdas. Os SHA-256 de `sip-pcmu-confirmed/call.pcap`, `sip-cancel/call.pcap` e `sip-pcmu-cancel/call.pcap`, no mesmo diretório da bancada, são `d4fb5e5d516ba207a6bc6e9c126388d6e2d42cac9f49acda6234ecfe95f55e4d`, `16dd1a7839827b1c491bd04d496942b96c3b0fe04747adbdf061b3237dce3c73` e `bf9788deb85712cac74bc61fb7f8608e79bf0393bb1060689e414bf7ae662f82`.

A banca instrumentada foi substituída pelo ensaio com a política do OpenSIPS descrita a seguir.

## Seleção autorizada no re-INVITE

O OpenSIPS 3.6.10 expõe `rtp_relay_select_codec_transition()` a rotas de requisição. Ative `codec_transition_reoffers` em conjunto com `codec_transactions` e `codec_deferred_reoffers` no módulo `rtp_relay`. Em diálogos B2BUA com topologia oculta, configure `script_req_route` de `b2b_entities` para chamar a função antes de o TM instanciar a transação. A função aceita `pcma-to-g729`, `pcmu-to-g729`, `g729-to-pcma` e `g729-to-pcmu`.

A rota deve confirmar o tronco autorizado e a perna à qual a regra de mídia se aplica antes de selecionar o valor. A decisão é vinculada à transação UAS e copiada para a geração de mídia que ela inicia. Cada PREPARE selecionado carrega um par canônico `codec.mask` e `codec.transcode` no nó RTPengine da chamada. COMMIT e ABORT usam o contrato NG anterior. O valor padrão de `codec_transition_reoffers` é zero. O modo requer B2BUA e defer, e a inicialização recusa a combinação com mídia confiável antecipada.

No laboratório, `LUMINOR_REINVITE_CODEC_POLICY=1` ativa a rota de política em `lab/run-p2-deferred-reinvite.sh`. A rede tem somente loopback. A rota usa o endereço fixo da origem de teste e lê a escolha de um cabeçalho exclusivo da fixture. O módulo não interpreta esse cabeçalho. `LUMINOR_CODEC_POLICY_G729` aponta para o tom G.729 de referência gerado por `lab/sipp/make-g729-tone.c`. O executor gera os tons G.711 e captura SIP, NG, RTP e RTCP. O auditor confere as gerações no PCAP e os resultados da mídia em `endpoints.jsonl`.

O recorte é uma seção outbound RTP/AVP com G.711 estático ou G.729 sem Annex B, portas fixas e processamento em userspace. Perda de recibo no OpenSIPS, BYE com proposta pendente, final remoto tardio e recusa de COMMIT ainda têm gates próprios.

Em 14/12/2026, os módulos sem instrumentação e o RTPengine 12.5.1.31 de build limpa concluíram 14 gerações em dois diálogos. Em PCMA e PCMU, a ida, a volta e o CANCEL em ambas as direções preservaram os pares de portas. O CANCEL da ida manteve RTP byte a byte, RTCP direto e quota zero. O CANCEL da volta manteve 32 pacotes RTP por ponta por janela, RTCP traduzido e as duas reservas. A volta confirmada devolveu ambas. A repetição do mesmo re-INVITE com outra escolha conservou a decisão aceita pelo TM. Os controles sem seleção e com a escolha enviada pela outra perna passaram pelo fluxo comum. O retorno incompatível à ponte recebeu 503 antes do egresso e preservou a mídia anterior. O BYE encerrou as duas sessões.

A revisão independente conferiu os vínculos TM/NG e a guarda da ponte PCMU. A regressão sem a opção cobriu 488, 487, CANCEL, hold e resume. As 19 verificações nativas de mídia e quota do RTPengine passaram. O PCAP `.worktrees/rtpengine-planner-source/goal-6812d7f-codec-policy-test2/call.pcap` tem SHA-256 `8075a493e8acaa9138c961d2fd9d4c3eb02754f3a07d4002fff734b74a4c7ab9` e zero perdas. O resumo `codec-policy-wire.json` tem SHA-256 `7266b66c73e960ace867b872cd053ee22575193ad4a02824f4f9cabea796e0e8`. O RTPengine usado tem SHA-256 `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8`.

O pacote Debian amd64 de bancada foi gerado a partir da build padrão. O inventário do pacote confirmou a inclusão do patch. As regressões offline em Linux passaram 55 testes do laboratório, cinco de SIPp e quatro do contrato POSIX.

## Perda do recibo NG no OpenSIPS

Um proxy UDP no loopback descartou o primeiro recibo de COMMIT na ida PCMA → G.729. O OpenSIPS retransmitiu a mesma mensagem com o mesmo cookie. O RTPengine devolveu o recibo byte a byte e o diálogo completou o teste de mídia, quota e BYE. A matriz completa executada depois do descarte passou. O PCAP `.worktrees/rtpengine-planner-source/goal-a8f4add-bye/receipt-loss/call.pcap` tem SHA-256 `05385b47e4aa3cb96b599b4664f073b05947276d1b7b282a60cd5f5774e4eb8a` e zero perdas do capturador.

Em outra execução, o proxy descartou todas as respostas do primeiro cookie. O OpenSIPS confirmou a mesma geração com cookie novo e a chamada PCMA completou o ciclo com RTP, RTCP e quota esperados. O esgotamento do primeiro cookie marcou o nó como indisponível, e a chamada PCMU seguinte recebeu 503 antes do egresso. O PCAP `receipt-fresh/call.pcap` no mesmo diretório tem SHA-256 `4725763dcfcd4523f570654a2272f3813d6569fe11b4de271e30c9385e567326` e zero perdas do capturador. O gate continua aberto para a readmissão no nó que confirmou o retry e para a validação da perda no caminho PCMU.

### Readmissão após retry da geração deferida

O OpenSIPS 3.6.10 agora trata o primeiro timeout como provisório para a disponibilidade do nó durante `deferred_send`. A segunda tentativa gera outro cookie no mesmo nó. Se também esgotar o transporte, aplica o intervalo de indisponibilidade e emite o evento de status existente. Os contratos v1 e v2 continuam disponíveis. Cada tentativa verifica a restrição administrativa e a afinidade do nó. A recuperação automática da mídia confiável após 488 usa outro executor e segue com o contrato v1.

Em Debian 13 isolado, `LUMINOR_REINVITE_NG_READMISSION=1` descartou os dois recibos do primeiro cookie em cada confirmação de ida e volta em PCMA e PCMU. O recibo com cookie novo coincidiu byte a byte com o descartado. As duas chamadas concluíram com RTP, RTCP, quota e BYE verificados. A build de referência recusou a segunda chamada com 503. A correção manteve o intervalo de indisponibilidade em 60 segundos e admitiu a segunda chamada sem aguardar esse intervalo.

Em `LUMINOR_REINVITE_NG_READMISSION=blackout`, o descarte das quatro respostas do PREPARE esgotou os dois cookies. O OpenSIPS recusou a reoferta e uma chamada nova, preservou RTP e RTCP na ponte existente e limpou a sessão no BYE. Também passaram os controles de defer sem seleção e mídia confiável antecipada. Os PCAPs da readmissão e do controle de perda total, nos diretórios `.worktrees/rtpengine-planner-source/goal-6f8bbd2-ng-readmission-positive` e `goal-6f8bbd2-ng-readmission-negative`, têm SHA-256 `cda99c5abc0fd82bc439da4e22ab4f83d476df1ec85324a44ee46fbcde38ef33` e `f7e3f06ebaf9f017502e621d13103942dd22ab13ef29ec50cdc2da777626d915`. As builds padrão e recovery passaram. A revisão independente conferiu a desativação após esgotamento e o bloqueio administrativo.

## Encerramento com re-INVITE pendente

Sobre `a8f4add`, após o 180 do destino, a origem enviou BYE antes do final do re-INVITE. O OpenSIPS respondeu 200 ao BYE e 487 ao re-INVITE e confirmou ABORT no RTPengine. Durante os três segundos observados, o destino ficou sem CANCEL e BYE, e a sessão NG permaneceu. O ramo B2BL aguardava passivamente um final do destino. O PCAP de referência `.worktrees/rtpengine-planner-source/goal-a8f4add-bye/capture/call.pcap` tem SHA-256 `30d9158cdd4879b1facd603d20d15f484d0dc46e8fe8c142686a77fab6c32412`.

O protótipo separado enviou CANCEL, aguardou o final da reoferta, encerrou a perna de saída e executou DELETE NG. A bancada observou oito chamadas sem sessão remanescente, cobrindo ida e volta nas duas leis com 487 remoto ou com 200 concorrente seguido de ACK antes do BYE. Os PCAPs `normal2/call.pcap` e `late2/call.pcap` no mesmo diretório de evidências têm SHA-256 `4b201146621d0eb2b5928470fed6ca681ae1958e6e4ff6a5448ff9aac9402b58` e `b809567bc437c70f7744c52831fc05690cf7ed2af6176ccee05341f7c66796f7`, com zero perdas.

A revisão do protótipo apontou a necessidade de distinguir o CSeq do re-INVITE dos finais de outras transações e de expirar sem reabrir a perna de ingresso. A correção também precisava passar com peer silencioso nas variantes padrão e recovery.

### Encerramento correlacionado nas duas pernas

O B2BUA vincula o CSeq da reoferta recebida ao CSeq enviado para a outra perna. Ao receber o BYE da origem, confirma o BYE, encerra a reoferta local e envia CANCEL para o INVITE identificado no egresso. Mesmo após receber o 200 do CANCEL, o B2BUA aguarda o final do INVITE. O 2xx concorrente recebe ACK no CSeq original antes do BYE. O TM também entrega o final sintetizado por timeout, e o fim da transação BYE aciona DELETE no RTPengine.

O fluxo integra o B2BUA com as duas pernas confirmadas e sem `uac_auth` carregado. O desafio de autenticação pode criar outra UAC com novo CSeq e continua no caminho anterior. Falhas locais de envio que impeçam a criação da UAC continuam sujeitas ao temporizador de limpeza do B2BL. Nos cenários de silêncio, o laboratório mantém o timeout de mídia em 120 segundos e verifica DELETE no fio após a conclusão ou expiração de SIP.

Com `LUMINOR_REINVITE_CODEC_BYE=1`, cada build passou 20 chamadas em Debian 13 isolado. A matriz combinou as duas leis, a ida e a volta, e cinco respostas do destino. Houve 487, 200 concorrente, silêncio após CANCEL, 200 do CANCEL sem final do INVITE e silêncio após BYE. O auditor confirmou CSeq e branch do CANCEL, CSeq e branch do ACK negativo na origem, ordem entre ACK e BYE no destino e um DELETE NG por chamada. A regressão de BYE durante recuperação de mídia confiável passou seis chamadas.

As builds padrão e recovery aplicam os patches correspondentes sobre a mesma versão 3.6.10. O pacote Debian amd64 inclui ambos os patches e o da readmissão. Os PCAPs em `.worktrees/rtpengine-planner-source/goal-25375d0-bye-verified-standard/call.pcap` e `.worktrees/rtpengine-planner-source/goal-25375d0-bye-verified-recovery/call.pcap` têm SHA-256 `61c41dc464cc7b75b85da87716a04c789ad32e5654791a3beb3dda7d1f3aff8f` e `168ec47fca8e5d46008afffe58e9312af15a74d5eb77f891dfb8154cdeb4e20a`, respectivamente, com zero perdas do capturador.

## Recusa de COMMIT por quota de codec

O controle `LUMINOR_REINVITE_CODEC_COMMIT_QUOTA=1` usa limite zero nas classes PCMA→G.729 e PCMU→G.729. O RTPengine prepara a geração e anuncia G.729 ao destino. Antes do final, a ponte estabelecida continua com RTP e RTCP e quota zero. Depois do 200 do destino, a engine recusa o COMMIT por falta de quota. O OpenSIPS retorna 503 sem SDP à origem, confirma o 200 do destino com ACK do CSeq correto e encerra as duas pernas. O DELETE elimina a sessão e o auditor verifica que não houve confirmação de mídia.

Os dois codecs passaram no Debian 13 isolado. Cada ponte entregou oito pacotes por ponta antes do 200, manteve os relatórios RTCP em passagem direta e terminou com zero sessões. O PCAP da repetição com a build final, em `.worktrees/rtpengine-planner-source/goal-25375d0-verified-commit-quota/call.pcap`, tem SHA-256 `86d6c49336388d5ceba988520c624b5de55ef339c8991692921bb7f5145d5c47` e zero perdas do capturador.


### Série de patches da variante recovery

A série do OpenSIPS 3.6.10, revisão 777caadd07, falhava com recovery habilitado. O recuperador adiciona uma declaração antes da tabela de parâmetros do relay e uma limpeza de SDP antes da remoção de mídia em falha da oferta. Dois hunks de observabilidade usavam essas posições como contexto da variante padrão. A correção conserva o código desses hunks e usa trechos comuns. As quatro combinações de recovery e desligamento ordenado aplicaram com patch -F0. A comparação dos fontes aplicados antes e depois mostrou igualdade byte a byte nas duas combinações com recovery desligado.

A compilação então revelou a última chamada com três argumentos para rtp_relay_delete_ctx. No fallback do recuperador, o prazo se esgota após falha de terminação condicional do B2BUA. O timer verifica a geração e o estado sob o lock do contexto, então remove a sessão estabelecida e descarta o checkpoint. Um patch específico de recovery passa final=1 nessa chamada para considerar a resposta do delete já executado como observação terminal. A revisão independente verificou o tempo de vida do contexto, a captura opcional e o consumo da identidade da tentativa após a decodificação, que impede repetição por encerramento posterior.

Em Debian 13 offline, ambas as variantes recovery compilaram com o tarball fixado. Cada variante passou quatro chamadas de recuperação com aceitação e 488 parcial nos dois sentidos, 11 controles de CANCEL, seis de BYE e três re-INVITEs comuns. As capturas tiveram zero descartes e as suítes confirmaram a limpeza de mídia. O par ordenado também passou o failover com dois m1 nas recusas e dois m2 nas alternativas atendidas. Passaram 105 regressões Python e bash -n. Os testes de recuperação verificam as sequências SIP que chegam à terminação normal. A execução específica está em [fallback temporizado com falha de terminação](#fallback-temporizado-com-falha-de-terminação).

Na Lightsail, a variante ordenada executou quatro chamadas de recuperação, 11 controles de CANCEL, seis de BYE e dois failovers com qualidade m2. Os módulos e o core pré-compilados foram verificados pelos hashes. Os snapshots preservaram interfaces, rotas, listeners e firewall. Os quatro namespaces foram removidos, a fila exclusiva ficou livre e o Alpha respondeu HTTP 200. O servidor manteve o perfil ativo durante toda a prova.

| Evidência em .worktrees/p2-recovery-series-20261215-final/ | SHA-256 |
| --- | --- |
| build-r1-o0/module-sha256.txt | 7337931dbd02dfac09b6bc00c7fbb198e4396d64eb928701eca5204fe249ad60 |
| build-r1-o1/module-sha256.txt | d6934d36214814e87c1a0d8c983e30871d5be07fd1f4461979461213dfa4026b |
| r1-o1-recovery/call.pcap | 7bc57e492618a158c708ae50e371b151629bd7127af838787743b05acce95769 |
| r1-o1-cancel/call.pcap | 46d984fc6b3d0c8be143fafacd21cd84f7584696a22a3c14042ae95fe22088f7 |
| r1-o1-m2/call.pcap | 78d6f4c351b48241e9fcbe233c33d4996ddc571cc817c75e58cc85f16ab7bbf6 |

| Evidência em ~/luminor-lab/p2-recovery-series.18XeiazY/ | SHA-256 |
| --- | --- |
| recovery/call.pcap | 60ef64696b1de6770d0ce6abfd44846149b4346d1b0ceab836d96b7afcd51cc3 |
| cancel/call.pcap | d91815eb640643e95d89e004a2ea34aded250cedc49646df074b586f637dc127 |
| bye/call.pcap | 2af9773fa43cf5be0ff6e090a609b8b0b387bd0de29d206ce118686e6c60421b |
| m2/call.pcap | d22df4aacc5895aa6c67155d680d1075325e85f4e3b68575c4e9922f18005d17 |
| m2/media.mixed | 69faea343984c0d3784c5f389cdc09acaf6b58f6cb1a1a46bede611d0e025a9c |

## Fallback temporizado com falha de terminação

A build de laboratório injeta a falha somente no retorno de b2bl_terminate_recovery_v1. O timer, o controle de geração, a remoção da mídia e a publicação no journal são os mesmos do candidato recovery. O modo exige o marcador INSTRUMENTED e a flag LUMINOR_LAB_RECOVERY_TERMINATION_FAILURE=1. O empacotador Debian recusou a flag de build correspondente. A revisão independente conferiu o isolamento, os controles e a ordem de remoção, observação e BYE.

Em Debian 13 offline e na Lightsail, a segunda perna rejeitou o re-INVITE de recuperação com 488. A mídia continuou durante as tentativas de terminação condicional. Quatro recusas cobriram os ticks 3–6 e 9–12. Ao expirar o prazo de três ticks, a resposta do delete NG confirmou a remoção e o journal publicou um m1 ligado à chamada lógica. O endpoint aguardou o registro e a lista NG vazia antes de enviar o BYE. O auditor conferiu que o delete precedeu o BYE e que permaneceu um único m1 por chamada. O ensaio passou nos dois sentidos, com zero descartes do capturador. Quatro controles offline preservaram a recuperação e a terminação normal.

A primeira execução na Lightsail concluiu as chamadas, mas o auditor reprovou dois pings emitidos antes de o relay começar a escutar. A repetição iniciou a captura depois do ping de prontidão, preservando a verificação estrita dos pares NG. Os snapshots da execução aprovada conferiram para interfaces, rotas padrão, firewall e listeners. O namespace foi removido e o Alpha retornou HTTP 200.

| Evidência offline em .worktrees/p2-recovery-fallback-20261215/fallback-final/ | SHA-256 |
| --- | --- |
| call.pcap | 322b33b87cde0d36840a68f1dda41706060cbb1ee0cd1e8a6a0bf6d89469438d |
| journal | abc14f9ca423c6f5c4cdb9483970cdb06c1b9ea6805156ca1019e5e9dded9b93 |
| routing | af24ae9edda002fb8d91b8af3e1e489f4e525557489626f6aa7695d8ca330b2e |

| Evidência na Lightsail em ~/luminor-lab/p2-recovery-fallback.bfl1JxeG/fallback/ | SHA-256 |
| --- | --- |
| call.pcap | bf7aa79bb1e88bfce3db48650814389e7acb8c1956556e5e3488976c15190bfc |
| journal | 503b76d47886e3e6d81c4541fc469829f34f14961329370f8c8a7c6c30a8a488 |
| routing | 5c3a421a745441180acd50c9faf4a1b61d0739ff4da06b7b0ef73d7f00c7c337 |
| reliable-media-wire.json | 2431ed978cdb29f1224982fc85bee15e902421ff5bae782977816588224d8764 |

## Política direcional de DTMF no planejador de codecs

A revisão de `85ad1e3f` confirmou que a retomada de SIP INFO ↔ RFC 4733 sob W2 exige que o planejador e os handlers apliquem as mesmas regras por perna. O protocolo NG já permite solicitar injeção nas mensagens de oferta e resposta e configurar bloqueio por participante. Essas opções nativas não alimentavam a projeção local usada pela admissão direcional do Luminor. [Documentação do protocolo NG do RTPengine](https://rtpengine.readthedocs.io/en/latest/ng_control_protocol.html) · [Regressão instalada](../installation/v0.1.0-qualification-report.md#conversão-dtmf-sob-admissão-de-codecs)

A base é o RTPengine 12.5.1.31, distribuição Debian com licença GPLv3 e fonte `c9f867e2211b34737621d029d187c6cddec030e36dddc5276d575a18b3221d4f`. O patch compartilha o cálculo de bloqueio e detecção na origem e de injeção no destino, incluindo as decisões de processamento de PCM. A função escreve somente na política de codecs recebida. O código que aplica os handlers mantém a atualização efetiva da perna. O planejador consome a política direcional sem instalar handlers.

A revisão independente conferiu os quatro trechos do patch contra a fonte fixada e confirmou a equivalência no caminho de aplicação. As guardas de admissão continuam em vigor nesta etapa. A próxima etapa precisa projetar o estado DTMF dos monólogos temporários, tratar a recomposição de handlers pelo comando de bloqueio e preservar o pico da reserva de G.711 ↔ G.729 antes de habilitar a conversão. O patch pode ser retirado quando o planejador e a aplicação consumirem a mesma decisão na implementação que substituir esse fluxo.

Em uma raiz Debian 13.8 amd64 descartável no WSL, a suíte nativa passou os 20 controles da receita de build, incluindo direção de DTMF, reserva concorrente e as quatro conversões G.711 ↔ G.729. A build separada com W2 diferido e Opus negociado compilou. As duas execuções ocorreram em namespaces sem rede. As saídas e os binários estão em `LuminorP7Debian13:/var/tmp/luminor-dtmf-build.X191Db/debian/var/tmp/dtmf-policy.f8eALJ`.

| Evidência | SHA-256 |
| --- | --- |
| Log da suíte nativa | `44c63827eb8cbad911963d07c17e7eb2da340d26fc6ac271c9a6a71f6a5b55a5` |
| ELF da build padrão | `20105a54edae17d9982406935a955144e52c22668b3e751f1373a911f4e3636c` |
| ELF da build W2 diferida com Opus | `6622c9f6ef0b3d9c44e845082ede31395e5c47fb2a6acddfe3b893b5e7c332ba` |
| Patch testado | `0e4bb7d02dee74b1a0858f78ca9a66591c4494fbc144e8dbf4e2bd23d5878304` |

### Injeção RFC 4733 com admissão direcional

O planejador copia a flag de injeção para as pernas temporárias e projeta sua ativação no destino da passagem correspondente. O comando NG `play DTMF` usa o handler já instalado. Sob admissão, aceita um participante com uma mídia e exige o payload RFC 4733 selecionado. A seleção preserva etiquetas, endpoints e flags até o aceite. O fluxo legado de reprodução mantém a política anterior.

O controle e a candidata rodaram em namespaces Debian 13 amd64 sem interfaces externas, com `codec-direction-limits=0,0,0,0`. O controle retornou `Codec direction plan unavailable` na oferta válida. A candidata concluiu oferta e resposta PCMA com PT101, injetou o dígito 5 de 120 ms e enviou três relatórios finais. Uso e reserva das quatro direções ficaram em zero antes e depois da operação. Relabel, seleção de todos os participantes, ausência de RTP prévio e falta de payload RFC 4733 receberam recusas com etiquetas, endpoints, flags e quota preservados. A lista NG voltou a zero após DELETE. A revisão independente conferiu a seleção sem mutação e as guardas que evitam um aceite parcial.

| Evidência | SHA-256 |
| --- | --- |
| Log dos 21 controles nativos | `05375ae383a3f95ef26b6c37bf0a6990028a1b2d85ffe5a0aafd9867422d02be` |
| ELF W2 testado | `bfff6f3206f42d2c28341339e8c14ec1a1d8b3ea6ff600ca41a897a9ca8a1a45` |
| Resultado do controle anterior | `ab1fe362b8175f354190b849c8be248719446683dd0ca94b0065bff5544adeec` |
| Resultado positivo da candidata | `f47aea5439dc4c0b6c3cb8e698308f6aa2db9e5287a22e97be89f935e71b3066` |
| Resultado sem payload de evento | `314df6962f7d9738af02b3df7e674dd3406031de60567c1087f77b4fe4390114` |

Os relatórios estão em `LuminorP7Debian13:/var/tmp/luminor-dtmf-build.X191Db/debian/var/tmp/dtmf-inject-ng.kv4ykV`. O teste exercita NG e RTP/AVP. A conversão instalada SIP INFO ↔ RFC 4733 depende ainda da projeção do bloqueio direcional e da contabilização do pico durante a recomposição dos handlers.

### Bloqueio direcional DTMF com reserva de codecs

O planejador W2 projeta o modo de bloqueio, o atraso de DTMF e as flags persistentes na perna temporária. Para a recomposição síncrona de handlers, calcula as classes G.711 ↔ G.729 nas rotas de áudio afetadas. Quando o SDP segue imediatamente, uma classe que aparece em outro payload recebe cobertura adicional, inclusive se a rota estava inativa. O comando NG direcional reserva antes de alterar a perna e liquida no estado observado sob o lock da chamada. Uma operação durante a transação normal preserva a reserva anterior e a geração. Mudanças durante um PREPARE diferido ou com gatilho assíncrono recebem recusa.

A revisão independente confirmou que o novo teste com PT 8 e 96 cobre a perda de reserva identificada na primeira versão. O limite aplicado ao SDP usa um teto conservador. Com a quota cheia, a classe acrescentada em outro payload pode provocar recusa mesmo quando o SDP final manteria a mesma demanda. A seleção legado para diagnóstico de bloqueio conservou o comportamento anterior.

A build padrão passou os 22 controles nativos e a build W2 com Opus compilou em Debian 13.8 amd64. O ensaio NG confirmou bloqueio embutido na oferta, reaplicação antes da resposta, bloqueio direcional, desbloqueio e sequência inativo → sendrecv em PCMA/RFC 4733. A mídia atravessou o SBC, os eventos apareceram somente nas janelas liberadas e as quatro reservas da chamada DTMF ficaram zeradas. O segundo ensaio ocupou a quota G.729 → PCMA com outra chamada. O bloqueio DTMF preservou as reservas, portas e flags dessa chamada, uma tentativa adicional recebeu recusa e a readmissão passou depois do DELETE. As sessões terminaram vazias.

| Evidência | SHA-256 |
| --- | --- |
| ELF W2 | `60053306fe1a90e091dfaf5009f3c198db369528184b7d32659a7e9dab486a20` |
| Log dos 22 controles nativos | `3a0ac9f0224abec461632758a5e1332efc3c7bc564c2cb4ffc36594bc585cb1c` |
| Ensaio com as quatro quotas zeradas | `d3b76e115b5a76821af3e0fc609bf234c1692288e485783408095fdd16c1854c` |
| Ensaio com G.729 concorrente | `475bb0c0e8eb368ffacf064d7c0ca21133925732e4deb197c824fbbcecf73f8e` |

Os artefatos estão em `LuminorP7Debian13:/var/tmp/luminor-dtmf-build.X191Db/debian/var/tmp`, nos diretórios `dtmf-policy.9ZLhSJ`, `dtmf-block-ng.jOyXDo` e `dtmf-block-ng.z7M9We`. O ensaio comprova os comandos NG com RTP/AVP. A aceitação integrada exige instalar o novo par W2 e repetir SIP INFO ↔ RFC 4733 nas duas orientações, com mTLS, SRTP, áudio e BYE.
