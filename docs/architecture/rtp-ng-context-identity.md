# Identidade NG exclusiva do contexto B2B

Estado: proposta em revisão. A candidata ainda exige implementação e homologação.

## Contexto e evidências

O par OpenSIPS 3.6.10 e RTPengine 12.5.1.31 do bundle W2 usa uma chave B2B no Call-ID do controle NG. O cenário P7 em VM confirmou divergência entre a porta SDP da tentativa alternativa após 503 e a porta que originou RTP para ela. A comparação com o mesmo par e perfil reproduziu o erro com o prazo de remoção padrão, e passou com `delete-delay=0`. A captura contém `delete` sem prazo explícito da primeira tentativa, seguido de `offer` e `answer` de `br2`. [Evidências](../installation/config-deb.md#comparação-do-delete-delay-no-failover).

Na regressão de duas chamadas sintéticas sucessivas, A concluiu mídia e BYE e seu grafo permaneceu no RTPengine. B estabeleceu outro diálogo SIP, mas seus comandos NG reutilizaram `791.0`. O teste detectou somente uma sessão NG e foi encerrado antes de amostrar a mídia de B. [Evidências](../installation/config-deb.md#identidade-ng-entre-chamadas-distintas).

O contexto B2B utiliza uma chave composta por índice de hash e índice local. O índice local pode ser reutilizado após liberar a tupla. A retenção terminal da engine pode sobreviver à tupla. A limpeza de todas as branches por Call-ID NG inteiro exige, portanto, garantir uma identidade exclusiva por ciclo de vida de contexto antes de tratar o failover. Alterar o prazo global também muda o BYE/teardown e os recibos W2 de fechamento imediato.

## Invariantes do contrato proposto

- Cada contexto B2B novo recebe uma identidade NG exclusiva, criada uma vez antes da primeira oferta e preservada ao longo de todas as tentativas, respostas, renegociações e encerramento. A mesma identidade acompanha as observações de mídia.
- A chave de localização da tupla permanece separada da identidade de mídia. Seu índice não é prova de ownership de um grafo RTPengine.
- A decisão de liberação imediata se aplica apenas à oferta inicial fracassada elegível à substituição, no único comando NG `delete` síncrono existente, após verificar a identidade e o ownership do contexto. A remoção terminal de chamadas estabelecidas preserva o prazo configurado. O tratamento de timeout, CANCEL e oferta tardia deve ser explicitamente verificado.
- A geração ou publicação da identidade pode falhar. A criação não deve enviar oferta NG ou INVITE externo com identidade ausente, truncada ou compartilhada. A memória do identificador deve ter ownership definido e o ciclo de vida não pode depender de uma referência temporária de script ou de um callback cujo retorno seja ignorado.
- Comandos e eventos DTMF devem usar a mesma identidade negociada. Na entrega de um evento ao B2B, localizar pelo índice canônico exige comparar a identidade completa e o label DTMF sob o lock da tupla, além de ponte e estados de ambas as entidades. MI, diagnósticos, CDR/observações de mídia e serialização devem preservar a correspondência efetiva.
- Contextos antigos ou recuperados requerem uma regra explícita de compatibilidade. A migração não altera a chave de uma chamada já ativa. Perfis B2B atuais usam `db_mode=0`; a restauração de um contexto ativo não recebe cobertura sem ensaio correspondente.

## Alternativas

1. Usar exclusivamente o template P0 com `delete-delay=0`. Útil no laboratório para exercitar fila e reboot. A retenção padrão permanece suportada pelo daemon e a regressão evidencia uma divergência quando habilitada. O zero global altera o comportamento terminal e não estabelece uma identidade estável entre gerações.
2. Usar um UUID v4 puro definido por `$rtp_relay_ctx(callid)`. O relay já suporta identidade distinta da chave de diálogo. O módulo UUID é um pacote separado no Debian e requer inclusão na release. Para recuperar a tupla a partir de notificações NG, seria necessário um mapeamento explícito e lifecycle adicional.
3. Usar identidade composta `<chave-tupla>~<nonce>` com nonce de 128 bits, criado uma vez por contexto. O prefixo localiza a tupla, e a comparação integral sob o lock da tupla valida a associação interna entre contexto e evento. O gerador de entropia nativo já é usado na criação do label DTMF, que deve continuar independente. O valor completo deve ser armazenado na tupla e copiado para o relay. A proposta aproveita APIs existentes do relay, evita índice reverso global e não depende de novo módulo de distribuição. O ponto de criação, as rotas de DTMF, o uso direto de `dlg_callid`, o tratamento de falhas e a serialização exigem revisão detalhada antes da adoção.

A terceira alternativa é a direção proposta pela revisão independente. `b2bl_insert_new()` encadeia a tupla, gera sua chave e chama `B2B_NEW_TUPLE_CB` sem usar o retorno agregado. Os valores de contexto da requisição são transferidos posteriormente pela lógica de setup. A geração de entropia deve ocorrer antes da inserção e fora do lock do bucket. O handoff ao relay deve ocorrer antes de `media_attempt_bind()` e da primeira oferta, sem segurar o lock do contexto durante a consulta à API B2B. A cópia em memória compartilhada só é instalada uma vez sob lock, e retries confirmam igualdade do ID. Falhas de geração, alocação, associação ou registro de callback devem bloquear o request local antes do dispatch, inclusive quando a API do callback de nova tupla ignora seu retorno. O valor reservado precisa ser protegido contra sobrescrita no merge e restauração de contexto B2B; caso o estado legado não possa ser validado, o contrato de compatibilidade permanece pendente. O caminho `rtp_relay_update_reinvites()` usa diretamente `dlg_callid` no envio à engine e precisa observar a identidade efetiva. A chave administrativa do MI permanece a chave do diálogo.

Ordem de implementação proposta: primeiro gerar, armazenar e associar a identidade com ownership, validações e falhas definidos. Em seguida, integrar os consumidores DTMF e MI, com rejeição de eventos de geração antiga, prefixos ambíguos e labels divergentes. Esses dois componentes devem integrar o mesmo candidato para não introduzir regressão DTMF. Só após a prova de isolamento e de compatibilidade será acrescentado o override NG no único delete do setup fracassado. Não se adota `delete-delay=0` em um callback que não tenha prova de exclusividade da identidade NG.

## Critérios de verificação

| Gate | Evidência exigida |
| --- | --- |
| QG1/QG9 | Revisão do contrato, diffs mínimos sobre a fonte fixada 3.6.10, compatibilidade de pacote e estratégia de retirada de patch |
| QG2/QG3 | Primeiro incremento: `check-p7-ng-call-identity.py` com duas chamadas sequenciais, mídia após expirar a primeira, retenção terminal de 25–40 segundos com padrão de 30 e DTMF na entidade correta. Segundo incremento: `503→200` com a mesma chave durante o retry, delete imediato somente da oferta fracassada, RTP estrito e retenção do BYE preservada |
| QG4/QG5 | Ownership da cópia temporária, da tupla e do relay durante instalação, igualdade, erro e destruição. Falhas de entropia/alocação e registro de callback em build isolada, sem INVITE externo, oferta NG ou tupla órfã. Duas chamadas concorrentes, retransmissões e callbacks tardios. Verificação de offer recusada, timeout 408, CANCEL/487, early media 183 seguida de rejeição e re-INVITE rejeitado em diálogo ativo |
| QG6 | Rejeitar identificador ausente, prefixo ambíguo, identidade antiga e label divergente; nenhum evento de uma sessão retida altera o diálogo seguinte |
| QG7 | Custo de geração por contexto e comparação com baseline, sem inserir geração por pacote RTP |
| QG8/QG10 | Baseline reproduzível, candidato com media strict, SIP/NG/RTP, controles, W2/recibos (hash completo no wire e vínculo de tentativa/monólogo, sem recibo terminal imediato fabricado no atraso padrão), revisão independente e pacote aprovado. Reexecutar os gates de P7 com o bundle corrigido |

Os dois `FAIL` reproduzidos permanecem na matriz até a prova funcional. A proposta não presume que a saída de uma chamada tenha contaminado a mídia da outra; a regressão foi encerrada antes da amostragem de B.

Revisão de arquitetura independente QG1 aprovou a direção de identidade composta, com divisão dos gates acima. QG4/QG5/QG6 seguem bloqueados até a existência do diff e as provas de falhas/ownership, DTMF, concorrência, entrega, retenção e compatibilidade. O novo oráculo `lab/check-p7-ng-identity-wire.py` usa os requests/replies NG capturados para conferir as identidades distintas, a estabilidade por tentativa e a ausência de override no BYE. O controle histórico sem identidade composta foi recusado pelo novo oráculo; a execução positiva depende do candidato.

## Primeiro binário preliminar

No worktree `p2-ng-context-identity-v010`, o builder compilou OpenSIPS 3.6.10-1, revisão `777caadd07`, com a fonte SHA-256 `3c1efc45ba181eda6a4e65cb9fb74eb9d9b12872f29ef95ffa615b05dd83dbce`. O pacote preliminar `0.1.0+w2runtime+ngid1` tem SHA-256 `16502b0f33386ab67caadc05f29e487c534b5c84095d2946580e9a141fdd7e85`. Foi combinado apenas para bancada com os demais pacotes de referência, manifesto `d1e1385f4cbdfb23802e4bb2a1f49ba0e61e1bfa97dbc9d94cda124a8d086212`. O compilador foi executado com a capacidade `--ng-context-identity`.

O ensaio `ng-identity-candidate-1` teve duas identidades compostas simultâneas; o helper de RTP ainda exigia somente o ID de B durante a retenção de A, e retornou status 1. Após corrigir a expectativa de lista, `ng-identity-candidate-1b` retornou status 0: duas identidades distintas, RTP bidirecional antes/depois da expiração de A, retenção terminal de pelo menos 25 e até 40 segundos, zero sessões finais e oráculo NG no fio aprovado. A captura inicial tem SHA-256 `726519a494e3878920ef7f71f689d5373f7f4e4c16ae08e53bb559c03eafcd77` e a captura aprovada `3876f14b8d8a3f3a55fdc422a16f1f88dc39500038565774c09f8f3ede841dc2`, com 638 pacotes e zero descartes. As provas estão no volume Docker `luminor-p2-ng-identity-v010`, diretórios `/proof/ng-identity-candidate-1` e `/proof/ng-identity-candidate-1b`.

Os recortes de DTMF direto usaram `lab/run-p0-isolated.sh` com `LUMINOR_LAB_NG_CONTEXT_IDENTITY=1`, `LUMINOR_LAB_P1_NUMBER=7000` e `LUMINOR_LAB_P2_DTMF=mixed-caller` ou `mixed-callee`. A primeira tentativa não chegou à chamada devido à ausência de módulos oficiais no diretório fornecido; a repetição combinou os módulos oficiais com os cinco módulos candidatos. Ambos os casos terminaram com status 0, INFO e respectivo 200 na única perna configurada, RFC 4733 com dígitos 5/120 ms e 9/240 ms e os critérios de áudio aprovados pelo runner (19/20 janelas nas duas pontas do primeiro caso; 18/20 e 20/20 no segundo). Os PCAPs `dtmf-candidate-1b-caller/call.pcap` e `dtmf-candidate-1b-callee/call.pcap` têm SHA-256 `744ae3d4e9700e5ff5474da53bdd67efd100d4888e2464950108c7b550a793fe` e `512e59ccab15d500df812a837e47ad9cad77458cca443f6a0e019871a74477d3`. Esses são controles positivos isolados, ainda sem eventos tardios e sem prova W2 da candidata revista.

A revisão independente do diff encontrou lacunas de ownership nas buscas separadas da tupla e do ponteiro de contexto e de bloqueio de envio quando o registro de callback falha. A correção deve obter a identidade e uma referência à mesma tupla/contexto sob uma operação pareada, liberar as referências em todos os retornos, bloquear a oferta antes de enviá-la e preservar o comportamento de BYE/INFO/ACK. O build preliminar permanece fora da release, independente da aprovação funcional isolada de identidade. O candidato revisto deve repetir essa prova e os gates DTMF, MI, W2 e concorrência antes da mudança do prazo de delete.

## Segundo binário preliminar

O patch `245f82b36852871c9c793bc7d42d2b0aaa1c232822e441576f750fef45dd5d9d` implementou publicação e aquisição pareadas sob o bucket, transferência da referência ao TM e bloqueio de falha de callback no INVITE. A aplicação passou nas pilhas básica, W2 e recovery e o builder offline produziu `0.1.0+w2runtime+ngid2` com SHA-256 `ad1b819e01ea235b6bce8629e96c9201c3dd67695be29e60343c570aa3b98d17`. O conjunto de regressão tem manifesto `2b2121a103d56ce62da06a86ca5601216d25a0a04d1517545dbbad6fcd2fa025`.

Os ensaios de identidade e retenção terminal e os dois cenários DTMF direto passaram novamente. SHA-256 da captura de identidade `f7e3ec58f1dae5f50b1a7f45722d508ad0ea14fc3eb6fc56bae2fc6625c11944` (638 pacotes, zero descartes, zero sessões NG finais), DTMF caller `06a54ebc225d151da24f7a78cc4b40a9c782004bce5e5f9b070d6d09fc91a96a` e DTMF callee `3e7730cf0242b6ce7275ef1ede779f962686a9cef05d37c0f7691ece54a19c4e`. As evidências estão nos diretórios `/proof/ng-identity-candidate-2` e `/proof/dtmf-candidate-2-caller`, `/proof/dtmf-candidate-2-callee` do volume Docker anterior.

A revisão QG4/QG5 identificou dois pontos adicionais: tratar NULL de obtenção de contexto como erro e recusar aquisição de INVITE em tupla `to_del` sob o bucket. A revisão das guardas no patch subsequente aprovou estaticamente os dois pontos. A inspeção dos caminhos de falha de entropia também identificou um chamador que pode executar a liberação do bucket mesmo após falha anterior à aquisição. A geração e propagação do erro precisam preservar ownership do lock em todos os chamadores antes de congelar o build 3. Os dois binários preliminares não são candidatos finais. Os testes da candidata revisada devem incluir falhas de entropia, alocação/contexto e registro de callback, além de INVITE não B2B, concorrência, W2 e teardown.

O harness C unitário preservado em `.worktrees/ng-identity-esz65n81/evidence/test.c` (SHA-256 `e23ab31b5e0a3cff170f05bb659f5099cc711f085b368eaeaa4dde8e84080048`) simula aquisição do contexto e callbacks de retenção sob bucket. A revisão e o Lead repetiram `gcc -std=c11 -Wall -Wextra -Werror test.c -o test` e executaram o binário em ambiente isolado. Sete de sete casos passaram: NULL, contexto vazio não B2B, identidade ausente, lookup falho, teardown vencedor, alias incorreto e INVITE vencedor, com liberação do lock nos caminhos adquiridos. O harness demonstra o contrato local com stubs; não é uma execução da engine com injeção real de falhas ou de transações concorrentes.

## Terceiro binário preliminar

O patch `505e8603d685f2535b15241b023232052e2dac364dc4ea48e054ffcf9bbd193a` prepara chave e referências antes do encadeamento da tupla no bucket, conserva o lock de callers externos na replicação e corrige liberação condicional no top-hiding. Os testes de aplicação na fonte fixada passaram. O harness `test_insert.c` em `.worktrees/ng-identity-esz65n81/evidence` tem SHA-256 `79b73ee41451cbe75e01f71dc980b893fecd8974fbee2d2e669dc88a7de0b69e`. Compilação GCC com `-std=c11 -Wall -Wextra -Werror` e execução reproduzidas pelo Lead aprovaram falha de nonce, contato, seis alocações, inserção local e replicação simulada. A revisão estática também confirmou as guardas de aquisição para contexto NULL e `to_del`.

O pacote preliminar `0.1.0+w2runtime+ngid3` teve SHA-256 `9d25e393c941c9f0003838cea659d0077fd3c462adb32de81bacc48995bf94c6` e manifesto do conjunto de regressão `83fdd15c1917882c70f6f9c127a52a89acca6c980bd1bb747d70c40faf7ba6c6`. A identidade e retenção terminal passaram no atraso padrão, juntamente com DTMF misto direto nas duas posições. Arquivos em `/proof` do volume Docker `luminor-p2-ng-identity-v010`:

| Evidência | SHA-256 |
| --- | --- |
| `ng-identity-candidate-3/call.pcap` | `05f94599ceced40d55141eb1a0bcf1994659dd5cbc00c7c9ea1cfbe518b17cc3` |
| `dtmf-candidate-3-caller/call.pcap` | `b2bb089d0db12585d174142e06276fb50b4463bca52f81d90e65f41e19f4aaa6` |
| `dtmf-candidate-3-callee/call.pcap` | `e2991c2d729bb10a563dbd3e416752f1243546f601052b8645fc47b74496dceb` |
| `w2-candidate-3/call.pcap` | `ed8fc4de2e25531bb7ac92c11d5316196e9a47714d3bc2dc922c59b315b118e1` |
| `w2-candidate-3/windows.w2` (oito linhas) | `b05198b35c543eea73089ed662b9060848afaa0b309c36dba59e7e2f7e31775b` |
| `w2-candidate-3/attempts.r1` (quatro linhas) | `6c4b3d0475488ae4f0c4b5a7372796093ca64ae616b325c35b83991eb15f48bf` |

O ensaio `verify-p7-media-concurrent.sh` com identidade explícita, observações, qualidade nativa RTCP, troca de fonte, HEP, monólogos, recibos, journal W2 e re-INVITE terminou com status 0. Duas chamadas concorrentes apresentaram hashes NG diferentes, RTP 8/8 nas quatro fases amostradas, 14 CDR, oito linhas routing/mídia, quatro tentativas, oito registros W2, zero descartes de captura e zero sessões NG finais. A fixture de mídia usa `--delete-delay=0`, enquanto o teste de separação e retenção usa o padrão. A recusa de tentativa sob atraso padrão ainda exige o patch de delete seletivo.

A nova revisão encontrou um caminho de falha pós-publicação no top-hiding: `b2b_api.get_context()` pode retornar NULL antes de atribuir o lifetime. A correção do construtor não cobre a retirada desse contexto já publicado. A falha precisa ser tratada antes de liberar o lock, ou a aquisição deve ocorrer antes de inserir. QG4/QG5 e QG6 permanecem pendentes de revisão final e provas da engine com fault injection/concorrência, apesar dos positivos de identidade, mídia, W2 e DTMF. O contrato de ativação automática no bundle está em desenvolvimento no worktree local `p2-ng-config-contract`.

## Quarto build de identidade e falhas injetadas

O patch `643e731e4fef537731e3498d8e296c5209f3dd68eb8400c9c59352c97f2651a0` antecipa o contexto obrigatório de topology hiding à publicação e usa `snprintf` com limite para a chave, abortando truncamento antes de alocação. A revisão estática independente resolveu os achados desses caminhos. O pacote normal `0.1.0+w2runtime+ngid4` declara `X-Luminor-B2B-NG-Identity: v1`, SHA-256 `106d88be5e45f9eadca880483fa4af02bf540e6d293eca9b937748b39a651653`, conjunto de bancada `830a75f06a7a890938fa44f8309ee4d229a649029690d6adba33753f66aaf653`. Não é ainda o bundle integral, pois a capacidade automática e a retirada imediata seletiva estão em desenvolvimento. Build normal e variante instrumentada foram separados; o empacotador recusou produzir um `.deb` com a flag de injeção. O manifesto da variante instrumentada tem SHA-256 `0e9defafa2e4adda27448d7209844d8827de71200653b93445855821b7152d88`.

As duas chamadas com retenção padrão verificaram dois IDs distintos e RTP bidirecional antes e depois da expiração anterior, preservando o prazo terminal medido e zerando NG. Os dois cenários diretos de DTMF e o ensaio W2 concorrente também passaram. W2 produziu 14 CDR, oito linhas routing/mídia, quatro vínculos de tentativa e oito recibos, sem descarte de captura e com zero sessões NG. PCAPs preservados no volume `luminor-p2-ng-identity-v010`:

| Artefato | SHA-256 |
| --- | --- |
| `ng-identity-candidate-4/call.pcap` | `844d6bd781e274b525d05ffc0a706edeacc8c0baeb974cb2e6fa70d64416230c` |
| `dtmf-candidate-4-caller/call.pcap` | `15155414f598faf82bdbdae425846238ce038a08e8a6ab5086ea6ccd20d9da75` |
| `dtmf-candidate-4-callee/call.pcap` | `1975d30a55cc815f9b135cd5cd9e7c0cd5a5ce2dbb278273920fb15720a205b6` |
| `w2-candidate-4/call.pcap` | `b6601c9398035fe0e45f9db31ada8fdb738e6d91f4a1a93562d7381caebc7c40` |
| `w2-candidate-4/windows.w2` | `12b05f13b642650a091cc7c4ce96bc1f6285ba2f936244bd5729122fbb979069` |

A variante instrumentada foi executada somente em contêiner sem rede externa, um processo por caso. O temporizador B2B de laboratório foi reduzido para verificar a limpeza via MI privado `b2b_list`. O oráculo comprovou em cada caso INVITE de entrada, 503 e ACK local, zero INVITEs de egresso, zero ofertas NG, lista NG vazia antes/depois, sentinela exata e zero tuplas após a janela de limpeza. Os nove PCAPs em `/proof/fault-cleanup-candidate-4-*` têm os hashes:

| Caso | SHA-256 |
| --- | --- |
| nonce | `71d2092c538da0960bf4a74a52a9937f98d312b40696a36b736ef2ffc9aac842` |
| top-context | `53e7a8358dd78fe9402478547b2ab3406b48d78ce2102b6952564c04bef3cab2` |
| context | `655a05834bd21af587aabd8aaf1e0556e0aabeab6f26226bc11b8408895520f0` |
| bind-shm | `d615e888bb8d494ee8b613ccc408bea0f4dfe0868bac23faf01a2cda52257769` |
| request-register | `513d62a8dfab403712509231ffe34844f1481b46d18f12d673ccc9bc207a01e8` |
| reply-shm | `47cdbbcda604f8a5065a461f7530f7fba59fa940168736ddb18990e860361b3c` |
| reply-register | `e7d1f5f6208732a88e50ad0cc913bd51b2fda4938490b9f282306a298d3603e9` |
| reply-shm sem SDP | `8f49c65cd4d629058303efad98ec71553f7da4a2ca3be2a33aac4e0b93257152` |
| reply-register sem SDP | `42f4fa69b073cd53d4f9dd984a5c7bfc97260a5ccdf0a08c91cf1cc3fb77f33b` |

QG4/QG5 dispõem agora dos controles de falhas reais injetadas e da limpeza de tuplas, além da revisão e do harness de aquisição. Continuam pendentes o INVITE não B2B, o cruzamento de nova transação com teardown, a prova de notificação DTMF tardia e a validação do contrato integral do pacote. A correção da origem RTP após 503 no prazo padrão permanece separada.

## Quinto build preliminar de remoção seletiva

O patch `c941caf92c41fbd9f9a778c4c37d25460c307235b7f6ab0a6d87577c594a1d3c` foi aplicado com `patch -F0` às variantes básica, W2 e recovery. O harness C local aprovou os cinco finais SIP elegíveis, timeout TM sintético e controles negativos, com SHA-256 `a91cea182d9ded84e6b5248269ad558a1cff5e97f0b1abcb22a2974ba05b39d7`. O pacote preliminar `0.1.0+w2runtime+ngid5` foi criado com `installer/packages/build-opensips-modules-deb.sh` em Docker sem rede e tem SHA-256 `c3b382e597b7b8e4e5a83ced70a504de529c46411a3b75d782c4697ebdb3d8a0`, manifesto do conjunto de bancada `b49982acd059a15cec161a18f4a944a4cf539d30dc55865e6c6583a5c0ad1cef`. O envelope ainda carrega configuração/Alpha da fixture anterior e a identidade foi ativada explicitamente.

Executou-se `LUMINOR_LAB_NG_CONTEXT_IDENTITY=1 bash lab/verify-p7-failover-rtp-delete-delay.sh /proof/test-bundle-5 default /proof/<cenário>-candidate-5 <cenário>` em contêineres sem rede, com captura em loopback. A prova `retained-failover` confirmou a sequência offer/delete/offer/answer/delete com um ID, override zero apenas na primeira remoção, áudio PCMA/RTP e RTCP nos dois sentidos, BYE 200 e expiração terminal entre 25 e 40 segundos, zero sessões e zero descarte de captura. Os controles diretos ampliam o oráculo de fio.

| Cenário | Resultado | SHA-256 de `call.pcap` |
| --- | --- | --- |
| retained-failover | PASS | `4c27ca723c5c944c02b4a37316a9c86232306ed396b13d4e75feaa54b196df57` |
| remote-503 | PASS | `960a90fcfe34b6a2a5399bb44c1b7cdf5067e5e90e5ccf58c0e59456b84d03bd` |
| early-503 | PASS | `3e07fee50504cbabc6e5046b530f6f6bc741dbc60fab5be9e55b9fea3946dfdb` |
| no-200 (486) | PASS | `07076230c3b2c23d8f6423ea0914d85d8e75e7db4c5e330660df3c998e2a26d0` |
| timeout-cancel | PASS | `53bf6c9a58b9bab33e14864aaa335c0fd0529817eb4a71a1f2c42837ec6b76ea` |
| timeout-direct | FAIL, 408 local e delete sem override | `7da564ce5892d5d949565b2971e242b89ed47630922d0fbc3b8dd76fdf8ce6a2` |

Artefatos preservados no volume `luminor-p2-ng-identity-v010`. A revisão independente identificou três bloqueadores por inspeção. Primeiro, o TM libera o lock de replies antes dos callbacks; um final pode anteceder a callback de uma provisória já aceita, e esta pode carregar um ponteiro de sessão obsoleto. Os campos de CANCEL e status exigem snapshot coerente no ponto serializado, sem inversão de locks. Segundo, a montagem do delete usa `ctx->flags` quando `ctx->delete` está definido, podendo perder o prazo explícito. Terceiro, a falha de delete pode deixar a retirada da oferta inconclusiva e permitir oferta seguinte com o mesmo ID. O contrato exige política de fail-closed para a tentativa seguinte quando não houver confirmação. Os três riscos são achados estáticos e ainda requerem regressões específicas. A remoção imediata de setup exclusivo sem alternativa foi confirmada no controle `remote-503` e integra a política seletiva. Pendente correção, reavaliação QG4/QG5, controles de concorrência, atraso explícito global/perna, confirmação NG perdida e correlação de observações/recibos W2 sob o novo comportamento. O build 5 não está apto à homologação.

## Controle de INVITE local sem B2B

Com o conjunto de teste 4 e `verify-p7-failover-rtp-delete-delay.sh`, cenário `non-b2b`, executou-se `t_uac_dlg` no socket Unix privado de fixture (modo 0600, proprietário opensips). O controle envia INVITEs sintéticos a um endpoint de loopback e espera 486/ACK, com e sem SDP. No modo legado (`LUMINOR_LAB_NG_CONTEXT_IDENTITY=0`), os dois INVITEs passaram, sem comandos NG de mídia, sem sessão NG e sem tupla B2B. No modo identidade (`=1`), o primeiro INVITE não saiu; `b2b_get_context` registrou ausência de contexto de processamento. O PCAP contém consultas NG, zero SIP e zero descartes. A correção deve distinguir origem não B2B comprovada de falha do contexto em B2B. Artefatos no volume `luminor-p2-ng-identity-v010`:

| Cenário | Resultado | SHA-256 de `call.pcap` |
| --- | --- | --- |
| `non-b2b-candidate-4-legacy` | PASS | `58bd8d05be4c77f31eebcd49c4840c02ed9cca29e9a2382f0846e18ac0e1dd42` |
| `non-b2b-candidate-4` | FAIL | `174e44b654dc0f422ed4b8cff7dc17f25a6d8420b62720f20e7983cc0c1661fa` |

## Sexto build preliminar

O delta `e8fd4966c6b219e64cfe8b14fbdaf388f82a70e5396376491403580108651c89` registra fatos de final, provisória, FR e CANCEL no TM e valida a geração da sessão antes de callbacks. O harness C do snapshot tem SHA-256 `189900814f6173fc2ca76e4c61062a7d849ec7a98ccf6f04d8fc72f8d17c3183`. O patch `93975e3186bb1684af48e437ddd2990b9b7ae46981b60918dc25b6ae497935ea` cria escopo de processamento apenas para UAC MI sem escopo existente, liberando-o após criação síncrona da transação, com falha local se alocação não ocorrer. Ambos foram compilados com o pacote `0.1.0+w2runtime+ngid6` e configuração pareada; SHA-256 módulos `77c5f5bd3450302037aeba1112bb2daf0698881ae0593c91558165a12e4eb345`, configuração `66b392c96c359d1285bea9812087d535775da0f457bc0fb62ef88b767264fb57`, manifesto de bancada `c10e04fe5c41251caeeeb3880ceb89c6eebe82539bef5d8df6dc34db41c48cd4`. A configuração declara `X-Luminor-B2B-NG-Identity: v1`. O conjunto de teste ainda usa o Alpha da fixture anterior.

Oito execuções da fixture `verify-p7-failover-rtp-delete-delay.sh` em Docker sem rede com identidade explícita e atraso padrão passaram. Todos os PCAPs do volume `luminor-p2-ng-identity-v010`, diretórios `/proof/<cenário>-candidate-6`, têm hashes:

| Cenário | SHA-256 de `call.pcap` |
| --- | --- |
| identity | `b348893418df124d23383d75202a9bfdf7dd1e6ca5b22c1582278cc9b10d35fb` |
| retained-failover | `97a92d5ba58fb1f84b3967f8015858b716e094214513b0592c3a678a2ae04138` |
| non-b2b | `e0f765d5ae870b3bbd6be9d72de0ae4ba62f50203a66d705561368959d558b2c` |
| remote-503 | `efb6d32691542e275e25d49d8b8fa3b8df80fc6387949ac94d2cf6a6592d08f8` |
| early-503 | `9d1b28c56178191a9b3daae1e6e26ae01ee6c24026a1e6ee8d3a85edb131a95d` |
| no-200 | `e063d33e4f7154943989eec89ca8f2485bab3a440fadd149d20629bc71c49e6f` |
| timeout-cancel | `929c2bde364ac3efabecc898aacdf36b89645b23dbd1fc768884d896ea7b23b5` |
| timeout-direct | `42cc51027289c96075cf873d933492b93d1bc87564a485221b5410cb77c70d11` |

O ensaio `verify-p7-media-concurrent.sh`, com observações/RTCP nativo/troca de fonte/HEP/monólogos/recibos/journal W2/re-INVITE, falhou ao iniciar a alternativa de A após sucesso de retry B. A captura `/proof/w2-candidate-6/call.pcap` SHA-256 `19718313a7b213208a517901f4dbd7b978092a8b8ec855b07542d83f9add3243`, 44 pacotes e zero descarte, comprova offer A (quadro 19), offer B (28), delete B com zero e ok (35), offer B alternativo (37), delete A com zero e ok (42). A segunda oferta de A não saiu e A recebeu 503 local. Ambos os deletes retornaram sem warning. A hipótese de falha no gating/lifecycle local ainda exige instrumentação, e a candidata permanece bloqueada.

A nova revisão estática independente confirmou o snapshot e o selo das callbacks de resposta, mas encontrou quatro pendências residuais: resposta NG `ok` com warning, `delete-delay` repetido quando contexto e perna definem prazo, acesso ao ponteiro de sessão no request fora do trecho protegido, e CANCEL administrativo que usa `cancel_uacs` diretamente. A prova futura precisa preservar delay explícito, rejeitar ambiguidade, bloquear retry após remoção inconclusiva e manter W2 concorrente.

A integração do contrato em `77c850c` (origem `faeb118`) passou `go test -race ./internal/configuration ./apps/node-agent ./apps/config-deploy` e `go vet` nos mesmos pacotes em Docker Go 1.26.12 offline. Log do teste SHA-256 `76141dde305f781fdcf0b03ee3ee2fcf9b823826998412aeb598048a8d494d37`, vet sem diagnóstico. Revisão independente aprovou estaticamente capability pareada, divergência de versão igual, guardas de diretiva, fresh install, rollback e restore. Os mocks offline incluíram env ausente/assimétrico, rollback sem prova, smoke pós-start falho, restore com marcador inválido e artefato alterado. O gate de instalação/credenciais systemd nativas em VM e recuperação do bundle integral ainda é obrigatório.

### Discriminante da regressão W2

O trace temporário `be19dfd7c5a6fec7a7e331ce4e4c37c64013d1572020b6f2699f873efec24279` foi aplicado sobre o build 6 em árvore de laboratório separada, com marcador `INSTRUMENTED=ng-setup-gate-trace`; manifesto dos cinco módulos SHA-256 `e9108820819c9adbe753953d3f26f560bfd08c5a7f9d306a0d199e562664066f`. A primeira execução não alcançou a engine porque o usuário opensips não acessava o diretório privado. Após copiar somente módulos verificados para diretório temporário 0755, a mesma fixture reproduziu a falha. PCAP `w2-trace-candidate-6-r2/call.pcap`, SHA-256 `b60e45c36e68f9545b052424aaca948c47ace6a91ea4b7edd92519acb969b910`, 44 pacotes, zero descartes. B registrou `ng ret=1 delay_zero=1 requested=1`, `retire rc=1 confirmed=1`, `hold uncertain=0`; A registrou `ng ret=1 delay_zero=0 requested=1`, `retire rc=1 confirmed=0`, `hold uncertain=1`, `acquire rc=-1`. A inspeção da fonte fixada mostra que `bencode_integer()` escreve a representação no iov, mas não inicializa o campo `value`; `bencode_dictionary_get_integer()` retorna esse campo. A divergência entre o prazo codificado no fio e a leitura local explica a hipótese de confirmação indevida. Corrigir o valor no encoder ou mantê-lo explicitamente no parser e repetir com memória reciclada, sem relaxar o gate de confirmação. O trace foi produzido exclusivamente como módulos de laboratório, sem `.deb`.

### Controles de prazo e confirmação

A fixture de laboratório passou a testar prazo global/por perna e confirmação NG inconclusiva (RTPengine real na porta 2224, proxy estritamente local 2223). O oráculo exige uma única chave de prazo, precedência da perna quando disponível, e ausência de segunda oferta/INVITE de egresso se a remoção não for confirmada. O build6 produziu os resultados abaixo. A configuração da perna foi aplicada antes de `rtp_relay_engage`; a hipótese de substituição da perna inicial por uma perna de branch precisa ser esclarecida, pois nenhuma das três guardas por perna atingiu o prazo esperado. O controle `ok-warning` observou 503 local, mas não comprova validação estrita de warning porque o valor local de confirmação ainda era indefinido no build6. O teste de ACK perdido comprovou ausência de resposta ao SBC, embora a remoção real tenha retornado OK à fixture.

| Cenário | Resultado no fio | SHA-256 de `call.pcap` |
| --- | --- | --- |
| delay-global | PASS, 7 | `63b2c81b1914c4320d873aeb11b7c226ee5575533ae3376574446f6bee11f2ce` |
| delay-leg | FAIL, 0 (esperado 9) | `ecaa3e65663d6304f5c9d96dc4074513cdb3e3409037bfeebac671b1d8e2ccc0` |
| delay-both-positive | FAIL, 0 (esperado 9) | `e1e0ad1d82e4fff350206cdff53ba8f29c27946405675cc4ae43f716a0c8697f` |
| delay-both-zero | FAIL, 9 (esperado 0) | `45653da6db1db5599e04769db0ba08000af24063a2b41663c0fb31126e496250` |
| drop-ack | PASS, única oferta e 503 local | `392d1474ee4ea2d7d4e0d912fa7f8d782829e8665f5d3d2ba61fd0bebfd5937b` |
| ok-warning | PASS de cenário, prova estrita pendente | `1fbcccab91eaf77f441b407a7c51d557d2e7ffb2e4b70d1a39764962b5c99872` |

O teste adicional `go test ./...` executado sobre a árvore integrada em Go 1.26.12 offline aprovou todos os pacotes com testes. Log `/proof/config-6-go-all.log`, SHA-256 `c8a9877b87621a3aa3656b7a4e985c11204553bd17a8c88b49c28a439ad6f8c4`.

## Sétimo build preliminar

O delta `fd77837cad1c74b257b29ff282fbf5f988fcb0838586739d7c050b2cb3786f50` usa o escalar inicializado do parser e uma única chave de prazo, rejeita `ok` com warning ou sem created inteiro/tags dicionário e marca CANCEL direto no TM. Build offline `0.1.0+w2runtime+ngid7`, SHA-256 módulos `57508864150056ab6d5b4536ac88994a283aab0693d9dadaa510318cefb4ad8f`, config `43caab3e1ea13bd4be3788fcc30fdaf94955e3442cfc1640f137216d20d56fc3`, manifesto da fixture `8402afee24fc6627bb2e0b286a2669e85aba28935a6d47020015c96a7917f647`. Os mesmos argumentos W2 do ensaio 6 passaram: RTP 8/8 em todas as fases, 14 CDR, 8 linhas routing/mídia, 4 tentativas, 8 recibos W2, zero descarte e zero sessões. PCAP `w2-candidate-7/call.pcap` SHA-256 `a03cab167657cec07dc39cd0697aac6dd018930d84a1d27d7daf55752d562071`, `windows.w2` `3935661ed1a7247a38adf83181b6e1611835206cd0dffe9bb54c62fee89a8648`, `attempts.r1` `ec1acbbcb96ba57475a21704f26a6ab2bcacaf77705bda918605c8482d4d2d0d`.

Os treze recortes abaixo passaram na fixture `verify-p7-failover-rtp-delete-delay.sh`. No cancelamento administrativo, `t_uac_cancel` disparado no MI privado recebeu 200 de CANCEL e final 503 do INVITE, SEM sobrescrita de prazo. Os testes de prazo indexado comprovam a precedência de uma única chave NG quando a política está na perna efetiva. Os ensaios `drop-ack` e `ok-warning` exigiram só uma oferta no fio, delete real na engine e ausência de INVITE alternativo, com 503 local. Artefatos no volume `luminor-p2-ng-identity-v010`:

| Cenário | SHA-256 de `call.pcap` |
| --- | --- |
| retained-failover | `f57ec02d0e771eaf11ff3d71a111a7b49f0ad09414ef36048fe131e6ee0a3a5b` |
| reinvite-503-same | `4e7f9445d5a62ef6bea1381148069d8f85bf6803b00388a7d36788848fc95cfa` |
| admin-cancel | `9ae243dd919bb21273f5eb2da64219bd8025f00a6c007195064814c87c485296` |
| early-503 | `736893624dd6102d3d6fd381ab1eff87c98c5e46ee6f4053bc96890ee41fd9c7` |
| non-b2b | `883df2c841c738c79600a66c7528b2466e3b389f18b6e42cb03ecb6943002a66` |
| timeout-cancel | `6436b56567e437fcb745ff45b06250af1dcb831812866a57ea91849d3c5c3e6e` |
| timeout-direct | `7e65bfb6b5bd231126571c296a41f540271e33e363728eaae91456d68ac6de39` |
| drop-ack | `3eed79fdf25e18b7d92c5b8c3fdfa7b164259d454654df20f14eefcd37a7d88f` |
| ok-warning | `5a88bff0d4b43daa3a08cd894a8a8ba9fce1932037ff47b494e8e5b91b103b9b` |
| delay-global (7) | `b5788816d99899ac34f01678d115dbab49b6d359d7fe3bdec5dc2087229dcc29` |
| delay-indexed-leg (9) | `dd7f444753d9a127e661fc3ec3e3bc3415fcba49d091a0afcce74c3d59a529d4` |
| delay-indexed-positive (ctx0/perna9) | `72cf24a4ded5c2858086667ed2c092f19eb08fdf53588331b9a97404ca89979a` |
| delay-indexed-zero (ctx9/perna0) | `76366d4b82188e62ebff5d1ff24fad276792fc00b4a00b5d0c2bdd206f5fbd01` |

A prova inicial de re-INVITE com 503 e proposta sendonly no build6 registrou RTP 8/8 antes, 0/8 durante a negociação e 8/8 após a recusa, tanto v1 (PCAP `1380999a66490fc6ecafd1ed882680d43ef7f0519eb6ddf48820814afb7e398e`) quanto legado (`adf2f868fb651c80f5337f5d89f1119d4b5ab17b4fb91316909ce6a50e07587b`). No cenário separado com direção sendrecv preservada, houve 8/8 em todas as fases, BYE com retenção e zero sessão final no build6 (`f77e188100f8afdbc93aad25e6336a24d4f227cd420de60f490e54d8f59cc183`) e build7. A falha comum aos dois modos no controle sendonly deve constar da continuidade P2; não substitui o cenário positivo de regressão do delete seletivo.

A revisão independente validou o caminho do snapshot TM, o lock e a confirmação estrita, mas identificou dois caminhos de falha no helper alterado: liberar cópia parcial retornada por get_entity_info e bloquear o INVITE B2B sem SDP se a segunda consulta do peer falhar. A perna wildcard configurada antes de engage é substituída pela perna indexada, que perde a política delete. A herança documentada de flags precisa ser preservada sem apagar override específico. O build7 é preliminar enquanto esses gates estiverem abertos.

## Oitavo build preliminar

O delta `8744bf289c0a284b7f9f29d7c2608783f1f1c52d0418e3b4925a83487510c5f4` libera cópias parciais do peer, equilibra o lock auxiliar e bloqueia falhas antes de offer inclusive sem SDP. Cada branch herda a política de delete do template de origem, com cópia SHM separada e precedência do override da perna. A aplicação `patch -F0` nas três variantes e o build Debian 13 passaram. Os harnesses `inherit.c`, `partial.c` e `snapshot.c` foram compilados com `gcc -std=c11 -Wall -Wextra -Werror` e executados com sucesso, SHA-256 respectivamente `48e098dd37e9f2c1f1596f1114f39a5b4abdb13f53aa11bac9d5751f6c3fb4c8`, `25c3fc133e47720b6afd52776b80e1d5ad10a03b2f1105f81fca809593ec594c`, `b2b57981b45218013f5b1f0ac82af2988e7635986c52c889e911e28fda0ecda6`. A revisão independente aprovou os paths de erro, lifetime, herança, override e simetria de locks por inspeção.

Build normal `0.1.0+w2runtime+ngid8`, SHA-256 módulos `37c943684fc7cfe1280cebdb97712f7974b97e43e8380e8de1f73fcc15e44238`, configuração `6efb6d77971edbb7ca68e5e59e39e937c6caf115ca2dae00f613869f14226b76`, manifesto do conjunto de bancada `a247d0ad26e29968ae5553e79beaa2e428e4bc7e0362b6863bc8d8d3b3421ce9`. Os 19 cenários da fixture `verify-p7-failover-rtp-delete-delay.sh` em modo default/v1 passaram. O recorte W2 concorrente foi aprovado com RTP 8/8, 14 CDR, 8 routing, 4 tentativas, 8 janelas, zero descarte e zero sessões NG, hashes de PCAP `1edee5385604207f4aa2833776fb07266ff5b62b9e35787b69d7203011ae9bf8`, `windows.w2` `f83555af7995657194d0d3312143c79ab705aeb7776f31b13f257e2cbbc827b1`, `attempts.r1` `c46c5ee69da106c6fbfdf97360d6062157ec21e1426211cedf87d238a332cf28`. Artefatos no volume `luminor-p2-ng-identity-v010`.

| Cenário PASS | SHA-256 `call.pcap` |
| --- | --- |
| delay-global | `3f174a083dff5dc4ef64f9e082a6062d21bafa2656265364c86b684fd4bdf767` |
| delay-leg | `7d4185d5e9dc5dff798a2149760e2b47a3831470b5aa717be02a38cede4911f6` |
| delay-both-positive | `22a580a177a221c4bcfd08db1db17d2334c3514c76a34bd45bb75dc163e089ee` |
| delay-both-zero | `5fcc2b2eefb679d4b75cd0feab038bbc53fabbd361a84197f9b52efb002a4a52` |
| delay-indexed-leg | `6d817976969c97b8fbc5479e27a61703cad2b457044c64c75485b141c3c66029` |
| delay-indexed-positive | `b3b72c73cda3b0fdae4e0ce808adef5dd05244d92c3570439fce19aafa6abf11` |
| delay-indexed-zero | `cb9d6e8c1c041270724af1b3bb11d8d5f6d044eab0ce738138092fee1b6c5c8b` |
| drop-ack | `c5182f8c009f7971ef68abfae5449c7be6d0b0e935c1415cfe08877cbde4f847` |
| ok-warning | `4a89cff1271c41f829f7b52983a60af7cfc6b99c52eb0fe0a2c7d72841b0b6b7` |
| admin-cancel | `30764228603b1f229556deac310ced8064f6cdc0cbe8b778f11810fc491c19ce` |
| timeout-direct | `acfeb285f17ad927afb028c2aa533e355305dfad2766c3cf10ef7a3322cbe316` |
| timeout-cancel | `9d6ca35847ba10db1865a653930039ba0771cd4a34cb4301c70c7f83791ad46e` |
| early-503 | `f22aebe3eb3534b042a1da74ac2ee2d1f28f52154ca7d3180b07817fc616bf6e` |
| remote-503 | `32dacf3894622ec98d9e36c977bd2e41ead0c49901b299f77969248bd8167f87` |
| no-200 | `314d4042c06b22b410196472ddf12d225e27aab7c09333ba28b61986fea15029` |
| non-b2b | `ea5e802f94d6de2ec6f81d48da142c716ea1569bd967d9d2babcc8fbcc70ad8c` |
| retained-failover | `3f5fe8a1a8c744f9f27e98018921d8b59aa41ea71cc7aca5d755f4014ddc47ce` |
| identity | `3b429cf604a21efb3b113ab1906cf1d006e056ec01acbba290b3c9c8fa51f866` |
| reinvite-503-same | `967736bb1362257e6f65528bbf1af35081ddec2263849e2dbf374263a4eb3848` |

A variante `instrumented-8`, manifesto `d0842a5851a57bae454f722f1152eebb72cc82cf8a652ed0514c488493045dc4`, foi recusada na tentativa de empacotamento. Os dez casos abaixo receberam erro 503, ACK, zero oferta NG, zero INVITE de egresso e zero tupla em MI após limpeza. O novo ponto `peer-after-engage-late` injetado após engage foi provado sem SDP.

| Fault PASS | SHA-256 `call.pcap` |
| --- | --- |
| bind-shm | `6b7524ef0954dda130b87e825bc35adb4acceed06cebc33b4089da22ddbf944d` |
| context | `9f9da233375ea6f0139c190fcbb87d873c20e5a8c84b685b6febaf32551e332f` |
| nonce | `027551218c63aa99dfa28046d7fde3ae2fb536d3ed3249aeaaa933f08f3931aa` |
| peer-after-engage-late | `67c81f0a04fb5dcbaafd8373cd5108fca130fd5d57b42dbb4000d0c5fd203e0e` |
| reply-register | `305bc780ce7e7ba5ad0dc094d6909d56e00d72bc197ad7d2626dd10781aa9c7a` |
| reply-register-late | `8d593834644ac61f33233bb56dbf32ebcaed57809ce98db12813e25d0c3601ea` |
| reply-shm | `71a6e70971474aa1ea6ffcb397c6a67dcc538f63372546d9dd2d41d54cc6c285` |
| reply-shm-late | `363e95ac5da422c43b3d03f1a3b6df1c64875ddc3b5b6e21d565d2a9bde5d79d` |
| request-register | `1795e0e5809d5e2735036dde3d98d8c36fd918062bad51f5ce21f8e96d3e7ce8` |
| top-context | `b481577e94be845df4a12b855de864203e07fe138d4a24f525ba1849dfae194b` |

A nova fixture QEMU seleciona prazo padrão apenas para dois pacotes com metadata v1, verifica seleção persistente root 0600, permite all-legacy com prazo zero e sem manifesto/env, aguarda a expiração terminal em cada chamada e inclui a flag de compilação NG na transição r2→r1→r2 do spool. Revisão independente identificou e o Lead corrigiu a necessidade de verificar status realmente instalado e ausência de manifesto no modo legado. Quatro scripts passaram Bash syntax. O próximo gate é o bundle Alpha integral, preflight e VM com discos novos a partir de `clean-root-kernel-cache.tar`, SHA-256 `5a59d4d591bdbdf571d49a64470a9aba4c5c8c66780d5ca208dfbe1045a3b285`. A homologação P7 ainda depende do resultado do reboot, replay, downgrade e controles externos previstos no plano.

Os dois controles DTMF misto passaram em namespace privado com bind explícito do RTPengine empacotado e os módulos do build8. O primeiro comando de bancada foi recusado pela guarda de namespace (PID1), e o teste subsequente com RTPengine padrão passou sem servir de prova do par. Após manter PID1 fora do namespace e selecionar `LUMINOR_LAB_RTPENGINE_BINARY` do `.deb`, repetiram-se caller e callee com INFO/RFC 4733, dígito 5 (120 ms) e 9 (240 ms), áudio dentro do limiar do teste (19/20 janelas nas duas pontas caller e 18/20, 20/20 nas pontas callee), zero duplicatas e zero sessões NG finais. A reconstrução de áudio registrou até 1.920 amostras ausentes; o resultado é do recorte funcional e não equivale a zero perda. PCAPs `dtmf-candidate-8-caller-paired/call.pcap` SHA-256 `cbbb0f743e3b55bd9283b6f1b7e007f6512951e0c5e37eed3230a002f045713e`, `dtmf-candidate-8-callee-paired/call.pcap` `88f445b84bb1a796d78ca4175342f91f8b617ab7881de28978df2489f07d11fc`.

## Bundle integral e fixture P7

Executou-se `installer/packages/build-alpha-admin-bundle.ps1 -Revision d09edc0ecb9448b9cda8761ad688defcd9f95255` com `npm_config_offline=true`, `VITE_ROUTING_V2=1`, `VITE_ROUTING_V2_DEPLOY=0`. Vite/TypeScript e build Go concluíram. O arquivo `luminor-alpha-d09edc0ecb9448b9cda8761ad688defcd9f95255.tar.gz`, em `.worktrees/alpha-ng-context-identity-8`, tem SHA-256 `316214b7e566e46af1db2fea575bf86b1795d492347f49b2cd48c0148312ba86`. A montagem `build-unified-bundle.sh` com os pacotes de bancada 8 gerou `/proof/integrated-bundle-8` no volume de evidências; manifesto raiz SHA-256 `643bcbe7ed768fad4675505bdac812bcd39cb75aa5099904f6318bb706495342`. Manifestos raiz e pacotes foram conferidos.

No Debian isolado, `verify-p7-routing-r2-bundle-preflight.sh` primeiro recusou a montagem temporária com permissão ampla; os resultados permanecem em `/proof/integrated-preflight-8`. A execução com montagem temporária root-only 0750 em `/proof/integrated-preflight-8-r2` aprovou 11 casos: legado, legado SIP Ladder, default histórico, r1 explícito, r2 atual, spool antigo, configuração antiga, ausência de storage, vínculo incorreto, digest incorreto e W2 atual. O inventário de pacotes antes/depois foi idêntico. A execução persistente ainda requer a fixture QEMU `r2-fixture-8` com armazenamento ext4 separado e `delete-delay` padrão.

A construção de `r2-fixture-8` concluiu, mantendo a raiz de origem em volume somente leitura e quatro discos novos ext4. O SHA-256 do disco `input.raw` é `c5c308bccfa9d3e2a41aac5b4dbac9e9f58855aa91ff2026d83f816501b4a48a`. A fase `prepare` foi iniciada no container `luminor-p7-r2-ngid8-prepare`, usando `run-p7-w2-deferred-reboot-qemu.sh /proof/r2-fixture-8 prepare --routing-r2` com QEMU TCG 10.0.13 e kernel/initrd 6.12.122 do root-tree da própria fixture, sem NIC. Consultar `/proof/r2-fixture-8/prepare.serial.log` e `prepare.host-status`; só iniciar `check` após status 0 e prova de fila offline. Não há resultado de reboot nesse checkpoint.

O runner `verify-p7-routing-r2-runtime.sh` passou a extrair o par v1 e seus manifestos quando o pacote de módulos declara a capability, compilando a configuração com a flag de identidade. Com os `.deb` do bundle 8 e o spool r2 real em Debian descartável, o preflight, rejeições de artefatos alterados e start sem guarda, ativação com leitor r2 real e seis condições degradadas (leitor, lock, caminho, cauda de journal inválida, cauda inválida com observações de mídia e ausência de montagem) passaram. As ativações degradadas mantiveram sinalização e CDR com publicação r2 desabilitada. Log `/proof/r2-runtime-candidate-8.log`.

`PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s lab -p 'test_*.py'` sobre a árvore integrada em Debian offline terminou com 118 testes em 68,824 s e código 0. Log `/proof/py-lab-candidate-8.log`.

No frontend extraído do commit `d09edc0`, `npm exec -- playwright test console.spec.ts routing-v2.spec.ts --reporter=line` com Chrome headless e `VITE_ROUTING_V2_DEPLOY=0` retornou 41 PASS e 3 skips previstos para o editor opt-in. Os três casos de publicação simulada foram executados com `VITE_ROUTING_V2_DEPLOY=1` em rodada separada e retornaram 3 PASS. Os testes de API real requerem o backend instalado e não foram substituídos pelos mocks do console.

O primeiro boot confirmou `LUMINOR_R2_REBOOT_PREPARE_STATUS=0`, `prepare.host-status=0`, `queue-offline.status=0` e desligamento normal. O host verificou o hash de entrada antes e depois e produziu `R2_QEMU_PREPARE=PASS`. Serial SHA-256 `a224ea64cf0463e4130f655562a377392dc2f8b936304db2a7f79744b4b03e7e`. O segundo boot `check` foi iniciado no container `luminor-p7-r2-ngid8-check` somente após esses gates. O resultado da recuperação/downgrade ainda não está disponível. Os discos em uso não serão lidos pelo host durante a execução.

### Resultado dos dois boots

O segundo boot concluiu com `R2_QEMU_CHECK=PASS`, `R2_PERSISTENT_REBOOT=PASS` e `R2_PERSISTENT_DOWNGRADE=PASS sessions=6 cdr=42 routing=12 pending=0`. O SHA-256 de `check.serial.log` é `199891139d5ddf32a5ae682fb6670794c61ed2f44e056e90783bd7c24d05189f`. Os IDs de boot eram distintos e os dois journals conservaram os hashes na recuperação. A reentrega preservou os totais de duas sessões, 14 CDR e quatro tentativas. O downgrade e retorno do spool reconciliaram 42 marcos, 42 eventos CDR, seis sessões e 12 tentativas r1/r2 com os journals. As credenciais nativas foram conferidas com modo 0440 antes e depois. Artefatos em `/proof/r2-fixture-8` no volume `luminor-p2-ng-identity-v010`. Este recorte não mede desempenho.

Em controle separado no mesmo pacote ngid8, `verify-p7-failover-rtp-delete-delay.sh ... default ... reinvite-bye` confirmou CANCEL, final 487, ACK, BYE nas duas pernas, retenção terminal e zero sessões após expiração. A captura `reinvite-bye-candidate-8/call.pcap` registrou 333 pacotes sem descarte, SHA-256 `7bbd8369659e951fb152f9fb70196141f8cafa7551e587252a5138799f9d6096`.

## Continuidade de mídia com re-INVITE sendonly recusado

Em Debian 13 Docker sem rede externa, o mesmo bundle ngid8 de `d09edc0` voltou a falhar com os seletores padrão. Uma reoferta `sendonly` recusada com 503 registrou RTP [8, 8] antes, [0, 8] enquanto aguardava e [8, 8] após a recusa. NG v1 e legado produziram o mesmo resultado. O controle `sendrecv` manteve [8, 8] nas três janelas e confirmou a retenção terminal. Ativando a negociação diferida desde a chamada inicial, `sendonly` preservou [8, 8] nos dois modos e a mesma retenção após BYE. O runner confere RTP e RTCP nos endpoints, e o auditor vincula as operações NG à identidade e à geração da chamada.

```bash
LUMINOR_LAB_NG_CONTEXT_IDENTITY=1 bash lab/verify-p7-failover-rtp-delete-delay.sh \
  /proof/integrated-bundle-8 default /proof/p2-reinvite-ngid8-deferred-v1 reinvite-503-deferred
```

Para o modo legado, use `LUMINOR_LAB_NG_CONTEXT_IDENTITY=0` e um diretório separado. Os controles anteriores usaram `reinvite-503` e `reinvite-503-same`, com os mesmos binários e prazo de exclusão padrão. O cenário diferido usa `codec_transactions=1`, `codec_deferred_reoffers=1` e `--codec-direction-limits=2,0,1,1` na fixture isolada.

| Ensaio em `/proof` | SHA-256 do PCAP |
| --- | --- |
| `p2-reinvite-ngid8-sendonly-legacy` | `7e8da7f0043343384247c1115f26fadb36569035047a58a54c139010b8a91c9e` |
| `p2-reinvite-ngid8-sendonly-v1` | `3cd1d4fc18e87de62c6a6ff1ffa56c06e08217ee8dd4c36e58a810b1a3a5c6ff` |
| `p2-reinvite-ngid8-sendrecv-v1` | `9dd50d3e6231da55c1fb0bde8c663a3d6a8cfc60410dbbfb3449a7d9c0de6031` |
| `p2-reinvite-ngid8-deferred-legacy` | `d3cd7a6370afcddab961bfdef7c399fcdcf14dcee49d032b3ab9e912c7ad6cc9` |
| `p2-reinvite-ngid8-deferred-v1` | `22d2c5da3fc74683202699136f4eb19af6005866cb431709e8098534760b2801` |

Nas duas capturas aprovadas, o 503 do peer no quadro 95 chegou depois da confirmação `prepared` no quadro 55 e antes de `codec abort` no 97. O descarte da geração 2 foi confirmado no quadro 98, antes de o originador receber o 503 no 99. A geração inicial era 1. O BYE no quadro 139 precedeu o único `delete` no quadro 143, com resposta `ok` e sem sobrescrever o prazo. O auditor também conferiu o formato esperado do ID em cada modo. As capturas e os relatórios `wire-reviewed.json` ficaram no volume `luminor-p2-ng-identity-v010`. Passaram a análise sintática Bash e os 119 testes Python em Linux.

### Preflight do par W2 diferido com NG v1 e Routing Trace r2

Compilamos OpenSIPS e RTPengine com `--rtcp-w2-deferred` e a mesma versão base `0.1.0~ngid8defer1`, usando os tarballs fixados e um contêiner Debian 13 sem rede. No checkout Windows, o primeiro build do pacote de configuração recusou o seletor Python porque a cópia tinha CRLF. A correção normaliza a cópia staged para LF antes de verificar e substituir o seletor, preservando a verificação de ocorrência única. A revisão independente conferiu o empacotamento e a ordem dos seletores de lançamento.

O pacote de configuração `0.1.0~ngid8defer1+w2deferred1` fixou os dois binários aprovados e declarou `paired-codec-defer-v1` e NG v1. O instalador passou em `--validate-input --rtcp-w2-capture-id 271 --rtcp-w2-deferred` com perfil de roteamento r2 e a montagem dedicada da fixture. A tentativa de instalação sem opt-in e o preflight sem capture-id foram recusados antes de APT. O inventário dpkg permaneceu idêntico.

O bundle de bancada e os logs estão em `/proof/p2-ngid8-w2deferred-pair` no mesmo volume. SHA-256 do manifesto raiz `2852a50ab0ca1617b5e5821c87af531a9b4089040b740f14a2102e588e793110`. `bundle-input.sha256` registra também o wrapper de instalação e os sete `.deb`. A montagem reutiliza o Alpha e os pacotes de observabilidade de `d09edc0`. A prova em Docker e o preflight não medem capacidade.

### Reboot com o par W2 diferido instalado

O guest Debian 13 sem NIC usou a raiz limpa de SHA-256 `5a59d4d591bdbdf571d49a64470a9aba4c5c8c66780d5ca208dfbe1045a3b285`, com systemd nativo, ext4 separado e a seleção persistente NG v1. A configuração de mídia da fixture manteve `delete-delay=0` e limites direcionais `2,2,1,1`. O teste 503 acima usou o prazo padrão em Docker. No guest, a matriz instalada exercitou PCMA e PCMU, incluindo recusa e CANCEL pelas duas pernas.

```bash
proof=/proof/p2-ngid8-w2deferred-pair
bash lab/build-p7-w2-deferred-reboot-fixture.sh \
  /old/clean-root-kernel-cache.tar "$proof/release" "$proof/fixture" --w2-deferred
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$proof/fixture" prepare --w2-deferred
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$proof/fixture" check --w2-deferred
```

`W2_QEMU_PREPARE`, `W2_QEMU_CHECK` e `W2_PERSISTENT_REBOOT` retornaram PASS. Os boots tiveram IDs distintos e a sonda de credenciais nativas passou nos dois. Cada matriz correlacionou 12 chamadas, 96 janelas W2 e 192 relatórios no PostgreSQL. Entre elas, o host verificou o hash de cada um dos 88 itens da fila desligada. No segundo boot, a admissão confrontou as chaves com a fila original e aceitou 48 relatórios de três chamadas, rejeitou os 40 esperados e terminou com zero pendências. Os três journals conservaram seus hashes antes da nova matriz. A extração offline final do journal Routing Trace contou 27 tentativas r2 e 27 seleções de mídia m1.

O SHA-256 de `input.raw` é `0ef27e2fbfd839bf6d612521a028f063c529d35f0438789f1a7614fe57243359`. Os seriais `prepare.serial.log` e `check.serial.log` têm SHA-256 `206e2aa650472b4b2dcb144ab9a6b390a8b9373331ce1dfdf2e5dcb34c96ff7d` e `7dc933059c911db54e52d80c7bd72c50f7d0ccbed60d2b2604a495bab7b3a679`. A evidência fica em `/proof/p2-ngid8-w2deferred-pair/fixture`, com a reconciliação em `/proof/reboot-replay.json` dentro de `evidence.raw`. A validação externa, a comparação QG7 e o soak da candidata continuam pendentes.

### Downgrade coordenado do spool com W2 diferido

A fixture `--routing-r2` usa o mesmo bundle combinado, com failover PCMA e prazo padrão do RTPengine. A seleção de captura 271 e defer vem da capacidade declarada no pacote de configuração, e a fixture acrescenta os quatro limites de direção. O spool legado `0.1.0~r1lab1` reutilizado da prova r2 anterior tem SHA-256 `20a6e074090cf9fdf40bf553e2668d23943e15220ef47cbf740506267e5039ad`. O builder verifica os manifestos antes de copiar o pacote legado para o disco de entrada somente leitura.

Durante a troca, captura, admissão RTCP e spool param antes de substituir o executável que compartilham. Após a ativação, a fixture confere o caminho e o SHA-256 do executável dos três processos. A prova r1 e a chamada r2 de retorno enviam RTCP com blocos de relatório. O oráculo diferencia as tentativas e os fatos m1 no journal Routing Trace e compara m1 com o PostgreSQL e com os envelopes da fila offline. O teste de persistência da fila RTCP completa está registrado na prova W2 anterior do mesmo bundle.

A primeira execução abortou antes da instalação porque a fixture esperava a mensagem textual do preflight r2 sem W2. O preflight do par combinado já havia aprovado o perfil. Após corrigir a expectativa da fixture, os serviços passaram nas verificações de identidade e de credenciais. A primeira chamada de failover recebeu 503 local antes do INVITE à alternativa. No PCAP do guest, uma oferta da geração 1 recebeu confirmação NG não final, a primária respondeu 503 e o NG confirmou o `delete` com atraso zero. Nenhuma segunda oferta saiu. O SHA-256 do PCAP extraído é `013f0fb15a8b54cde0a26e7b5ac7b74df86c41e3edaca47fad61558ade625088`. Os discos e a captura estão em `/proof/p7-r2-w2-downgrade-composed` no volume de evidências.

No OpenSIPS 3.6.10 com os módulos do bundle, `codec_request_started` impede uma segunda oferta inicial no mesmo contexto. O delete de uma geração pendente também arma `codec_aborting`, que impede confirmar uma resposta. A confirmação da remoção apagava a geração pendente sem liberar esses indicadores. O patch rearma apenas após a confirmação estrita da remoção imediata de uma sessão exclusiva cuja geração coincide com a geração atual e pendente. A operação ocorre sob o lock do contexto e preserva o proprietário TM de ingresso, o contador de gerações e a identidade NG. Desabilitar a negociação transacional contorna a falha no laboratório, mas reintroduz a perda de mídia em `sendonly` documentada acima.

Em Docker Debian 13 sem rede, o bundle anterior obteve status 1 em `retained-failover-deferred` e status 0 em `retained-failover`, com o mesmo core pareado. A revisão independente verificou o lock, a confirmação estrita do delete e a preservação do comportamento legado. O novo bundle `0.1.0~ngid8defer2+w2deferred1` foi compilado a partir das mesmas fontes fixadas. O SHA-256 do manifesto é `2e4c69dc4adf4379ff72c1bca73fe33d5dcda7b3788b5328b8719bff300b07a1` e o dos módulos empacotados é `68c67797d1aea1db945d00bb18f23e5b1402da3310dc2c0553f9dfe98e70c64e`.

O failover corrigido confirmou a segunda oferta com geração superior e fechou o 200 nessa geração. Passaram RTP/RTCP nas duas pontas, BYE com prazo padrão, re-INVITE `sendonly` recusado, perda da confirmação de delete, resposta com warning, prazo explícito da perna e CANCEL administrativo. Nos dois casos de confirmação inconclusiva, houve apenas uma oferta. As evidências estão em `/proof/p7-r2-w2-downgrade-composed/codec-retry-build`. O SHA-256 do PCAP de failover corrigido é `dccd5aaa1e7ec7d6c8e7fb077a3d82d34c3b553a3f17f8dc0bb508b624952af9` e o do re-INVITE recusado é `b8a34cfe09a5639f4aa208809df2d51d23028e21e5ad6ce820c2bf4475ec7d5d`.

No primeiro guest com o pacote corrigido, a chamada instalada completou 503 → 200 e BYE 200. O journal publicou m1 tanto na perna recusada quanto na alternativa. A primeira versão do oráculo esperava m1 apenas da alternativa e abortou após a chamada. A revisão exige m1 da alternativa, valida a identidade de todas as observações contra as tentativas e compara seus fatos completos. Também preserva a distinção entre a primeira tentativa enfileirada e as linhas ainda não lidas, mesmo com m1 intercalado.

Na repetição, a chamada e a reconciliação dos sete CDRs, duas tentativas r2 e dois fatos m1 passaram. A cópia offline do PostgreSQL mostrou que o coletor recebeu o 200 da alternativa antes de registrar o INVITE correspondente e deixou o 200 sem perna. O binário `0.1.0~unified1` foi construído a partir de `4d09b715`, anterior à correção `9cd0f706`. A recompilação de `e9c3cccc` com Go 1.26.12 produziu `0.1.0~unified2` e o novo manifesto SHA-256 `dcf7cf7ecac18aa586e9f46ba1e00591acba1a1d3ec472e929137ea9a1de754d`. Os testes de `internal/siptrace` passaram com PostgreSQL 17 sintético em socket Unix. Os hashes do coletor e os pacotes estão em `/proof/p7-r2-w2-downgrade-composed/codec-retry-build/collector-review`.

Com o coletor novo, a fase `prepare` retornou `R2_QEMU_PREPARE=PASS`. O SIP Ladder correlacionou o 200 da alternativa, e o host verificou 11 arquivos pendentes após o desligamento, sete CDRs, duas tentativas r2 e dois fatos m1. Os SHA-256 do disco de entrada e do serial são `40b0b75b6a27c32842b83ce0f6443080321abf2c03ed1cfea9b2b9bf74ebf854` e `854d6c7c5efdfa98b5672d9f9a8ada84cef972dba56362bc830adf578d03590f`. Passaram a compilação do pacote OpenSIPS regular `0.1.0~ngid8retry1`, a análise sintática Bash e os 119 testes Python.

```bash
base=/proof/p7-r2-w2-downgrade-composed
proof=$base/codec-retry-build/collector-review
bash lab/build-p7-w2-deferred-reboot-fixture.sh \
  /old/clean-root-kernel-cache.tar "$proof/bundle" "$proof/fixture" --routing-r2 "$base/legacy"
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$proof/fixture" prepare --routing-r2
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$proof/fixture" check --routing-r2
```

A mesma captura de failover, de SHA-256 `e04faf08ffb739e29badf0bd0bbe5a8c69661deeb396bb229792c455b29c7e94`, revelou outra limitação. O delete imediato da tentativa recusada trouxe um recibo de fechamento no quadro 9. O delete terminal com prazo padrão respondeu `ok` no quadro 72, com geração e época, mas sem timestamp de fechamento. O journal W2 ficou com a abertura da janela da alternativa e a fila de captura conservou quatro relatórios. A implementação atual só emite o fechamento de chamada inteira no delete de prazo zero. A próxima mudança precisa validar o fim lógico da janela sem antecipar a exclusão da sessão RTP.

No segundo boot com o coletor recompilado, os hashes dos journals conferiram e a reentrega preservou as mesmas projeções no PostgreSQL. O downgrade e o retorno conferiram o binário instalado em cada processo de spool, captura e admissão RTCP. O log registrou `R2_PERSISTENT_REBOOT=PASS` e `R2_PERSISTENT_DOWNGRADE=PASS`. As seis chamadas completaram o failover com 503 → 200 e BYE 200. O resultado final conciliou 42 CDRs, 42 marcos, 12 tentativas de roteamento e 12 fatos m1. Dez tentativas pertencem ao journal r2 e duas ao r1 preservado. As filas CDR e routing terminaram vazias.

O check conjunto retornou status 1 na validação obrigatória W2. O journal final contém seis aberturas e nenhum fechamento. A fila W2 e as observações RTCP exigidas por essa validação não foram aprovadas nesta topologia com retenção padrão. Os discos, PCAPs e logs estão em `/proof/p7-r2-w2-downgrade-composed/codec-retry-build/collector-review/fixture`. SHA-256 de `check.serial.log` `83355a8a75b08634fdfff3e575e1bda0268431c07297e87dee9d7eaa6b0b2a6e`. A prova W2 anterior com prazo zero permanece válida apenas no seu escopo.

### Fechamento W2 durante a retenção RTP

No RTPengine 12.5.1.31 fixado, a origem do problema é a condição de prazo zero que antecedia o recibo W2 no delete integral. O BYE da fixture usa `to-tag` sem `from-tag` nem `via-branch`. O daemon já encaminhava esse pedido ao caminho de exclusão integral. Forçar prazo zero produziria o recibo ao custo de remover a mídia imediatamente. O patch `12.5.1.31-rtcp-retained-delete-receipt.patch` preserva a política de remoção do daemon.

No primeiro delete integral elegível, o RTPengine fixa o timestamp e a época que terminou enquanto detém o lock de escrita da chamada. Avança então para a época observada pelo datapath. O recibo usa a época encerrada e as consultas usam a época vigente. A repetição com cookie novo devolve o mesmo recibo somente com exclusão agendada e época retida compatível. Um delete por tag ou branch não publica o fechamento integral. Uma retomada válida volta a abrir a janela sob uma época nova. A distinção entre chamadas independentes continua dependendo da identidade composta NG. Um delete antigo com cookie novo após uma retomada que reutilize a mesma identidade não se distingue de um comando terminal novo na API NG atual.

O controle Docker/NG em loopback reproduziu no pacote `ngid8defer2` a ausência de `luminor_rtcp_closed_sec`. No pacote revisado `0.1.0~ngid8defer4+w2deferred1`, o teste passou com prazo de 4 segundos na fixture, RTP bidirecional após o corte, RTCP observado na época seguinte e expiração física. Também passaram a repetição com o mesmo e com outro cookie, consulta, recriação, retomada e a sequência de delete integral, por tag e novamente integral. A prova usa mídia sintética e registrou os resultados em `/proof/p7-w2-terminal-receipt/baseline-ng` e `/proof/p7-w2-terminal-receipt/reviewed/ng`.

O bundle revisado tem manifesto SHA-256 `c0d89db16cba8dfdf73d6af7ad5d784fb27a1704624d65399377533eb7c9e014` e reaproveita o SIP Ladder `0.1.0~unified2`. Os logs e pacotes ficam em `/proof/p7-w2-terminal-receipt/reviewed` no volume `luminor-p2-ng-identity-v010`. A revisão independente conferiu o lock, a devolução de uma única época por resposta, o caminho de consulta e a ausência de novo recibo quando a época retida diverge. O patch acompanha a licença upstream do daemon no pacote. Pode ser retirado quando o RTPengine adotado oferecer um recibo terminal equivalente com retenção e repetição idempotente.

Em namespaces privados, `bash lab/verify-p7-rtcp-w2-package.sh "$binary" --retained-delete` passou para os pacotes W2 comum e diferido. Também passaram os controles com prazo zero, a recusa de defer no pacote comum, os casos diferidos PCMA e PCMU pelas duas pernas, e a recusa de abortar com geração antiga. Os logs são `regression--retained-delete.log`, `regression--deferred-receipts.log`, `regression-ordinary-retained.log` e `regression-ordinary-zero.log`. Passaram `bash -n` e os 119 testes Python em Linux.

O bundle revisado passou `R2_QEMU_PREPARE` e `R2_QEMU_CHECK` com prazo terminal padrão, systemd e credenciais nativas verificados nos dois boots. O host conferiu 11 itens na fila após o desligamento e os hashes de CDR e Routing Trace. O replay e a reentrega mantiveram as projeções, e o downgrade r2 → r1 → r2 reconciliou seis chamadas, 42 CDRs, 42 marcos, 12 tentativas e 12 observações m1. O PostgreSQL admitiu relatórios dos dois emissores RTCP vinculados à tentativa vencedora tanto em r1 quanto após o retorno a r2. O journal W2 registrou seis aberturas e seis fechamentos. As filas ficaram vazias na verificação final. O teste de retenção de cada chamada instalada aguardou a expiração sem substituir o prazo padrão por zero.

```bash
proof=/proof/p7-w2-terminal-receipt/reviewed
legacy=/proof/p7-r2-w2-downgrade-composed/legacy
bash lab/build-p7-w2-deferred-reboot-fixture.sh \
  /old/clean-root-kernel-cache.tar "$proof/bundle" "$proof/fixture" --routing-r2 "$legacy"
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$proof/fixture" prepare --routing-r2
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$proof/fixture" check --routing-r2
```

SHA-256 de `input.raw` `89dcfbfde16bad4f52a8fe5f703f69add7eb768530624f7cf523e17de39dfba0`, do serial do primeiro boot `99206966ff4a127522e5631a3d1d45b67f537f1c67b7a5975066ec5180f7e762` e do segundo `45fd07ecfe6d97be6ab0b0e47b573f1832485bcbce0eccc90b46d9a9c7a90b74`. O PCAP `/proof/after-reboot-call/call.pcap` dentro de `evidence.raw` tem SHA-256 `e38ab520f59eb56cc604029d4c5f6e20e9b1c08d44780bc06c1a7294f0e4100e`. A correlação RTCP consta em `/proof/downgrade/w2-evidence.txt` na mesma imagem. O pacote RTPengine instalado tem SHA-256 `c6ecbbd628ea674ec3b1fca67fb9c821de23b07180c43d257a916cbd8d386314`. A prova cobre o ciclo persistente local e mantém em aberto a execução funcional externa e o QG7.

### Reboot e downgrade no manifesto usado pela P8

O mesmo ensaio foi repetido com `0.1.0~ngid8defer5+restore2+w2deferred1`, manifesto SHA-256 `ed5c117765865699a7ad442424494fc3e33a5f5e9d27599a89c1dacf2332dce6`, a partir da raiz Debian 13 limpa e verificada. Os dois boots passaram a sonda de credenciais nativas. O primeiro produziu 11 itens offline com hashes conferidos pelo host. O segundo registrou `R2_PERSISTENT_REBOOT=PASS` e `R2_PERSISTENT_DOWNGRADE=PASS`. A fixture reconciliou seis chamadas, 42 CDRs e 12 tentativas, com zero pendências. Os dois emissores RTCP da tentativa vencedora foram admitidos durante a fase r1 e após o retorno a r2. O journal W2 terminou com 12 registros. A retenção terminal permaneceu no prazo padrão.

```bash
proof=/proof/p8fix3
bash lab/build-p7-w2-deferred-reboot-fixture.sh \
  /old/clean-root-kernel-cache.tar "$proof/bundle" "$proof/p7-persistence/fixture" \
  --routing-r2 /previous/p7-r2-w2-downgrade-composed/legacy
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$proof/p7-persistence/fixture" prepare --routing-r2
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$proof/p7-persistence/fixture" check --routing-r2
```

Os logs e discos estão em `luminor-p8-w2-defer4:/p8fix3/p7-persistence/fixture`. O SHA-256 do disco de entrada é `54198a9f819ac654aec5cf6c8ef744473073e9336d0e92cce3b5a79d9496867e`. Os seriais têm SHA-256 `0bbb8aa3e573d9656546690421ce94b2d80b10e0fc28fd18db2126a0babcfa70` e `9c2559a5922ba7efcd7ae94e53de042732c0c4ab6c9d3448e1d7bc1441e0d817`. A execução funcional externa e o QG7 seguem pendentes para esse manifesto.

### Re-INVITE após failover com W2 diferido

A prova da seção 50 usou uma cópia offline do destino Debian 13 instalado com `0.1.0~ngid8defer5+restore2+w2deferred1`, manifesto `ed5c117765865699a7ad442424494fc3e33a5f5e9d27599a89c1dacf2332dce6`, systemd nativo e ext4 dedicado. Os endpoints de loopback recusaram a primária com 503 e aceitaram a alternativa com 200. Conferiram a mídia bidirecional antes e durante a suspensão da API, do Node Agent e do PostgreSQL, com os mesmos processos de sinalização, mídia e spool. Em seguida, o re-INVITE `sendrecv` recebeu 503 local antes de chegar à operadora alternativa.

Na captura NG, a oferta vencedora tinha `via-branch=br2` e a oferta diferida seguinte usava as tags estabelecidas, sem `via-branch`. O RTPengine recusou essa preparação com `Codec defer requires an observable RTCP window`. A condição em `12.5.1.31-rtcp-w2-deferred-receipts.patch` exclui diálogos cujos monólogos ainda têm branch. A captura de recibos diferidos em OpenSIPS também está limitada à seleção `RTP_RELAY_ALL_BRANCHES`. O checkpoint P7/P8 exercitou o failover, o fechamento terminal e o replay. Este caso acrescenta renegociação dentro da tentativa vencedora.

A execução `luminor-p8-w2-defer4:/p8fix3/p9-independence` preserva o PCAP, `call.json` e `services.log`. O SHA-256 do serial é `ac50fdbc39092ed614bb9761cbe54efcbd4428c932002c3038f032f57aeb3673`. Falha na renegociação encerrou a prova antes do BYE dessa chamada. A correção precisa preservar a identidade do par vencedor e a validação dos recibos de corte e reabertura, inclusive nos caminhos de confirmação, aborto e repetição.

O controle em `p8fix3/p9-independence-control` reproduziu 503 após failover com API, Node Agent e PostgreSQL ativos. A chamada de controle pela primária completou re-INVITE e BYE com o backend suspenso. O PCAP registrou, nas duas pernas durante os 4,506 s de suspensão, dois 200 do re-INVITE e dois do BYE. Houve 50 pacotes RTP PCMA por ponta em cada janela anterior, pendente e confirmada, RTCP bidirecional e zero descarte do tcpdump. Sinalização, mídia e spool mantiveram a mesma invocação systemd. API, Node Agent e PostgreSQL voltaram com novas invocações e a API respondeu HTTP 200. Durante a falha, ficaram pendentes um CDR, dois registros de janela e 16 itens de captura RTCP. Após a retomada, as filas drenaram, o PostgreSQL conciliou duas sessões, 12 CDRs e três tentativas dos dois controles e admitiu os dois emissores RTCP da tentativa pela primária. O NG terminou sem sessões. A consulta ao Ladder guardou as mensagens observadas no SQL e a completude do Ladder durante a parada segue sem comprovação.

O SHA-256 do serial do controle é `6856498a32e5f626b9e25bfe4bf503cdf268e8740e5793f21cd0c1980d946866`. O do PCAP é `4c279c42ab2500e5a39b729b67ee0ce3f8ebc379588bb9e0778139608b6e0fc9`. Os executores passaram `bash -n` e estão no volume em `p8fix3/p9-independence-harness`. O SHA-256 do manifesto dos executores é `02afebb936b79a059c692567e720cd04b48d6e7ccee801e9c029adefa30dfb3d`. Execute `bash /harness/p9-host.sh` no contêiner QEMU sem rede, com a variante `original` ou `control` montada em `/harness`, o Git em `/src` e o volume em `/proof`. Use caminhos novos para as saídas.

A revisão independente conferiu que o daemon também omite a branch no recibo de reabertura em commit, aborto e replay. O próximo incremento deve vincular a tentativa 2, `br2`, as tags e o mesmo par de monólogos aos recibos CUT, OPEN e CLOSE. O oráculo deve exercitar aceitação e recusa da reoferta, repetir o recibo e confirmar que uma identidade divergente não altera a janela. Preserve o controle pela primária e valide os novos pacotes antes de repetir o cenário com backend suspenso.

### Recibos W2 da tentativa vencedora

O OpenSIPS passa `codec-rtcp-branch` a partir do índice da sessão estabelecida na preparação diferida. No RTPengine, sob o lock de escrita da chamada, o par precisa ter exatamente dois monólogos distintos e vivos do diálogo de mídia. Um diálogo com branch só passa se houver um único portador e se o índice de branches resolver para esse mesmo monólogo. A branch sinalizada precisa ser igual à branch resolvida antes da reserva da época. A dupla sem branch conserva o contrato direto. A opção NG `via-branch` continua identificando as ofertas de setup. O novo campo é uma precondição da transação estabelecida e não altera a seleção de diálogo pelas tags.

O daemon conserva a branch em um buffer inline da oferta e copia o valor para o recibo terminal. O replay mantém a prova original do recibo. Um DELETE com retenção que avança a época invalida a repetição de PREPARE daquela janela. O aborto ainda libera a oferta, sem gerar OPEN quando a época ou o par já mudou. O decoder OpenSIPS valida a branch tanto no CUT diferido como na reabertura. O CLOSE mantém a semântica de chamada inteira e encerra a janela da tentativa vencedora no journal. Os patches continuam nos pacotes próprios, sobre OpenSIPS 3.6.10 e RTPengine 12.5.1.31. A extensão pode ser retirada quando as engines adotadas fornecerem prova equivalente de identidade, corte, reabertura e replay para a tentativa estabelecida.

Os gates desta mudança cobrem a identidade do diálogo e a divergência sem mutação da época (QG1/QG2), a continuidade SIP/RTP/RTCP (QG3), a cópia inline e o lock do ciclo de vida (QG4/QG5), as recusas e regressões de pacote (QG6/QG8) e a aplicação aos upstreams fixados e os artefatos (QG9/QG10). O gate de capacidade QG7 requer bancada comparável. A revisão independente detectou o replay de PREPARE desatualizado e a revisão final incorpora a recusa testada no caso de DELETE retido.

O manifesto `3e0f0b91b9af7df5372ab31efbdcfffbf7f66f40add4b4e03c44474c4a7086b2` identifica `0.1.0~ngid8defer7+w2deferred1` em `luminor-p8-w2-defer4:/w2branch-final/bundle`. O conteúdo instalável dos módulos OpenSIPS foi comparado byte a byte após a atualização da versão Debian do par, sem alteração dos ELFs nessa atualização. Os testes NG do pacote final passaram branch divergente, confirmação, aborto, replay com cookies iguais e novos, rota direta PCMA/PCMU e DELETE retido. O decoder C passou ASan/UBSan e a suíte Linux executou 121 testes Python aprovados.

Em `w2branch-final/installed`, um clone Debian 13 QEMU do destino vazio recebeu os três pacotes pareados e completou failover 503 → 200. Com API, Node Agent e PostgreSQL suspensos por 7,310 s, o destino confirmou primeiro a recusa remota 488 e depois a reoferta aceita com 200. Em seis janelas houve 50 pacotes PCMA por ponta e RTCP bidirecional. O BYE completou com 200 e nenhuma sessão NG permaneceu após a retenção. Os processos de sinalização, mídia e spool mantiveram a invocação systemd. Após a retomada, o replay conciliou uma sessão, sete CDRs e duas tentativas e drenou 31 itens das quatro filas. A tentativa vencedora recebeu relatórios dos dois emissores RTCP. A completude do Ladder durante a indisponibilidade do banco permanece sem comprovação.

`python3 -B lab/check-p7-w2-deferred-sip-journal.py call.pcap w2.journal cdr.journal --failover-branch` comparou o PCAP e o journal e confirmou dois CUT, três OPEN e um CLOSE, todos na tentativa 2 e branch `br2`. O SHA-256 do PCAP é `fd55e0792cca9f951aadc1b2382704e97b0ab98aa75ce2df89b7dd62564deeb6` e o do serial é `140098d1dc3888dac1d67afe496dc30d9ab718c89a142d443053d1d033e118e1`. O manifesto do executor da VM em `w2branch-final/harness` tem SHA-256 `ff6d2b0b8fba9c6f93082e83d51ecbcdce46305907ba103e89efe0ea9e850148`. Os controles NG usaram `bash lab/verify-p7-rtcp-w2-package.sh "$bin" --branched-receipts`, `--deferred-receipts` e `--retained-delete`. Logs em `w2branch-final/ng`.

### Prova persistente defer7 e diagnóstico do Ladder

No primeiro boot de `luminor-p8-w2-defer4:/w2branch-final/p7/fixture`, a instalação passou e o host verificou 11 arquivos offline. No segundo, os hashes dos journals conferiram e a reentrega preservou as projeções de duas sessões. Após uma nova chamada, o oráculo reconciliou três sessões, 21 CDRs e seis tentativas. O check expirou em `trace_ready` antes do downgrade. O PCAP `/proof/after-reboot-call/call.pcap` de SHA-256 `db67d01fbb7a115a2549c6bf4a943e97bf44daf24e6c73cf676a1f1185458bb2` contém o 503 da primária, o 200 da alternativa e os dois 200 do BYE. A captura original cobria SIP, NG e RTP. A revisão da fixture acrescenta UDP 9060 para observar o HEP e preserva as linhas do Ladder e o log da unidade em caso de timeout, mantendo o critério de aceitação.

Em `w2branch-final/p7-ladder-diagnosis`, o SQL do clone desligado confirmou a tentativa primária com 503, a ausência das entradas da alternativa e a presença de dois 200 do BYE com perna desconhecida. O coletor somou oito `persist_errors`, sem rejeição de identidade nem fila cheia. O PostgreSQL registrou cancelamentos enquanto inseria no índice de `sip_trace`, em intervalos próximos do prazo de dois segundos do coletor. Esses dados localizam a perda na persistência. A sessão que bloqueou a primeira escrita não foi identificada. O próximo diagnóstico em caso de recorrência deve correlacionar o HEP com `pg_stat_activity`, `pg_locks` e `pg_blocking_pids()` na janela do erro.

No mesmo clone, o downgrade r2 → r1 → r2 executado separadamente passou. O script conferiu 42 CDRs, 42 marcos, seis sessões, 12 tentativas e filas vazias. O SQL admitiu os dois emissores RTCP da tentativa vencedora tanto em r1 como no retorno a r2. O SHA-256 de `failing-call-ladder.tsv` é `22590c90365eb4a7775c07ed5050c2bfd4485c0a48e7c5a1e1c6ba501172f25c`, o de `trace-units.log` é `9f85ab623b2c7fbd7a022e3bb3aa8b035087123762f1a84d47a0c87eecd919db` e o do serial do clone é `8b708df77304402c8f2727ecf196f249ff81c4fb9bf91e67bbd041ea0486482b`. O check integral da P7 permanece separado.

#### Coleta SQL da chamada pós-reboot

O script `lab/verify-p7-routing-r2-persistent.sh` inicia o amostrador antes do INVITE pós-reboot e o encerra na saída da prova, com limite de 180 s. A evidência `/proof/sip-trace-locks.log` no disco do guest registra PID, espera e tipo de lock do writer, além do PID, papel, aplicação e início da transação do bloqueador. A consulta omite texto de instruções e payloads. O fluxo salva o log da unidade se o oráculo falhar, inclusive quando a consulta que registra as linhas do Ladder também falhar.

`bash -n lab/verify-p7-routing-r2-persistent.sh` e `git diff --check` passaram. O teste em Bash com substitutos de `psql`, `journalctl` e chamada SIP emitiu `P7_SAMPLER_MOCK=PASS`. Conferiu sucesso, timeout, erro no snapshot, erro ao registrar o journal, falha da chamada e encerramento do amostrador. Falta executar a consulta no PostgreSQL 17 do guest. A repetição anterior em `w2branch-final/p7-hep/fixture` perdeu o daemon com `unexpected EOF`. A leitura subsequente retornou `Docker Desktop is unable to start` durante `wsl.exe --unmount docker_data.vhdx`. O resultado do guest dessa repetição permanece indeterminado.

Quando o engine voltar, consultar o estado de `luminor-w2branch-final-p7-hep` e ler o serial e o disco de evidências após desligamento do guest. Em seguida, criar uma fixture nova com o bundle defer7 do volume `luminor-p8-w2-defer4`, manifesto SHA-256 `3e0f0b91b9af7df5372ab31efbdcfffbf7f66f40add4b4e03c44474c4a7086b2`. Usar a raiz Debian e o bundle legado da prova anterior.

```bash
fixture=/proof/w2branch-final/p7-sql-locks/fixture
bash lab/build-p7-w2-deferred-reboot-fixture.sh "$root_tar" "$bundle" "$fixture" --routing-r2 "$legacy"
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$fixture" prepare --routing-r2
bash lab/run-p7-w2-deferred-reboot-qemu.sh "$fixture" check --routing-r2
```

Cruzar o PCAP HEP, `sip-trace-locks.log`, o journal da unidade e os cancelamentos do PostgreSQL pelo horário. Se a espera reaparecer, identificar a transação bloqueadora antes de alterar o prazo ou a escrita. O oráculo continua exigindo os 503 e 200 nas tentativas de egresso e o 200 do BYE de ingresso.

#### Controle do bloqueador em PostgreSQL 17.12

O controle nativo usou PostgreSQL 17.12 x86_64 para Windows, com o binário da EDB conferido pelo SHA-256 `a8cc32b7b87f849fe02f53a07a08f5f3fea1941bd607d347f1454e0502806a08`. O cluster foi iniciado para o teste em loopback com SCRAM e encerrado ao final. O cliente rejeitou o intervalo fracionário com `incorrect interval value "0.25"`. Depois da correção para `\watch 1`, o executor extraiu a consulta da fixture e usou quatro amostras por operação. [Checksum publicado](https://get.enterprisedb.com/postgresql/postgresql-17.12-4-windows-x64-binaries.zip.sha256).

Um processo inseriu uma chave e manteve a transação aberta. O writer passou na chave distinta e expirou após dois segundos na chave em disputa com contexto `while inserting index tuple`. A sonda registrou `Lock/transactionid`, `ShareLock` e identificou a sessão controlada `fixture_blocker`. A escrita na chave em disputa passou depois do rollback, e a tabela terminou com as duas chaves esperadas. A execução de `python ../p7-pg17-native-evidence/check-observer-integer.py` a partir da worktree de código emitiu `P7_LADDER_LOCK_OBSERVER=PASS`. O SQL extraído tem SHA-256 `a750d103670f7b80bb5d8bf386e4bca5974bc041a1cd6430ba129c0644be1952` e a coleta `blocked.log` tem SHA-256 `bd0b38be5f57cab439e8e9acebbbb139e195f01ed53f63eb5691dbc13b398a6a`. O resultado identifica o bloqueador criado no controle. A causa do incidente original depende da coleta no guest.

A tentativa anterior em `w2branch-final/p7-hep/fixture` terminou no Docker com código 255. O último trecho legível de `prepare.serial.log`, SHA-256 `501fb3433af29c68b31c4f2245a975dca5d0e24ff656305789229a0d912ac18b`, mostra a parada do PostgreSQL ainda no primeiro boot. Não havia serial de `check` no diretório. A fixture em `w2branch-final/p7-sql-locks/fixture` iniciou depois que o engine voltou, verificou o manifesto defer7 e o disco de entrada, e depois perdeu a observação por erros de I/O no Docker e timeouts de `inspect` e `logs`. Conferir o estado dessa execução antes de criar uma fixture com a sonda corrigida.

#### Cancelamento da escrita do Ladder

O controle de integração usa o escritor Go da revisão `e9c3cccc` que produziu o coletor `0.1.0~unified2` do bundle defer7. A comparação com a árvore atual confirmou identidade do código de `internal/siptrace`, do aplicativo e dos módulos antes da inclusão do teste. O cluster PostgreSQL 17.12 foi criado no Windows em loopback com SCRAM, com o esquema das migrações 00009 e 00015. A toolchain Go 1.26.12 para Windows foi conferida pelo SHA-256 `9c7ccefaccc9865cc5493fb02f6eddc053d45acbc6e86f30ab6c400613d7fcf4`. [Checksum oficial do Go](https://go.dev/dl/).

`TestPostgresCanceledAppendReleasesTrace` bloqueia a tabela de mensagens após o início da transação do coletor. O teste confirma a espera pelo PID bloqueador, cancela a chamada a `Append` e tenta inserir a mesma chave em uma transação separada enquanto o bloqueio da tabela de mensagens continua ativo. A tentativa passou, evidenciando a liberação da chave pelo cancelamento. Depois de remover o bloqueio, `Append` gravou exatamente uma mensagem. O encerramento da suíte encontrou zero linhas em `sip_trace`.

`go test -v -count=1 ./internal/siptrace` passou com o banco isolado. `go test -v -run '^TestPostgresCanceledAppendReleasesTrace$' -count=12 ./internal/siptrace` passou nas 12 execuções. Os dois controles de rollback exigidos com `LUMINOR_SIP_TRACE_TEST_ACK_UPDATE_DENIED=1` passaram em outro cluster com papel sem permissão para atualizar a classificação. Os SHA-256 em `.worktrees/p7-ladder-go-native` são `76ab691fc4dddeda035e87ca5554d4d98d70c16580f98eff576edac275103759` de `go-siptrace.log`, `5c59e6974250c101201a366621746b69af1cd3c42b426686eb3a6a5865f9919e` de `go-cancel-repeat.log` e `4d2062c606486c8b1764fb2cd9fab36872f4c91d12f35516644bff3cc4a9f803` de `go-denied-rollback.log`. O controle testou a liberação da chave nesse cenário. Falta associar o bloqueador ao incidente no guest.

As consultas limitadas à mesma fixture QEMU ainda expiraram. A conferência de 25 manifestos exportados nas worktrees não encontrou o manifesto defer7 `3e0f0b91b9af7df5372ab31efbdcfffbf7f66f40add4b4e03c44474c4a7086b2`. A próxima prova depende de acesso ao volume `luminor-p8-w2-defer4` ou de uma exportação íntegra dos discos e do bundle.

#### Recuperação do bundle e retomada da VM em WSL separado

O volume foi localizado em `/data/docker/volumes/luminor-p8-w2-defer4/_data` dentro do VHDX. A leitura usou um descritor Windows com acesso e compartilhamento apenas de leitura. O VHDX estava com GUID de log zerado. Os leitores `dissect.hypervisor` 3.21 e `dissect.extfs` 3.15 acessaram os arquivos sem montar o disco. Uma primeira leitura de bloco gerou digest inválido. A exportação verificada divide as leituras nos limites dos blocos VHDX. [Leitor VHDX](https://docs.dissect.tools/en/latest/projects/dissect.hypervisor/index.html) · [Leitor ext4](https://docs.dissect.tools/en/latest/api/dissect/extfs/extfs/index.html).

A exportação em `.worktrees/p7-defer7-offline-recovery/verified-export` conferiu o manifesto defer7 e os sete pacotes, o manifesto do spool legado e a raiz Debian de SHA-256 `5a59d4d591bdbdf571d49a64470a9aba4c5c8c66780d5ca208dfbe1045a3b285`. O log `verified-export.sha256.log` termina com `P7_DEFER7_OFFLINE_EXPORT=PASS`. Na fixture original, a cópia do disco de evidências confirmou `prepare.status=0`, `check.status=1` e o SHA-256 já publicado do PCAP. O PostgreSQL original registrou oito cancelamentos do writer. Sete deles atingiram o `INSERT` em `sip_trace` com o mesmo contexto de tupla de índice entre 03:30:22.609 e 03:30:34.451 UTC. Nas duas repetições interrompidas havia serial de `prepare`, sem resultado do guest nem serial de `check`. O serial de `p7-sql-locks` tem SHA-256 `da7b5d3b0460a684771bc77aa1c9f28d812c1dd4c7422c7bc6d901008b8d1503`.

A distribuição descartável `LuminorP7Debian13` foi importada no disco D com a raiz Debian 13.7 verificada. O QEMU 10.0.13 foi instalado nela. A construção em ext4 usou o harness arquivado de `90a87bfe` com SHA-256 `fb63152214554fce4337f15a42f5407a4f5f4a13174560582ca254529554c8ed`, o manifesto defer7 recuperado e a sonda `\watch 1`. A fixture `/root/luminor-p7/fixture-90a87bfe` emitiu `R2_REBOOT_DISKS=READY`. O SHA-256 de `input.sha256` é `2cc1c852f39e2c113a1be59b04cce74b4f569715abb59db5eda644389468b0c0`. O executor `run-wsl-fixture.sh` usa o kernel e o initrd originais em namespace privado, sem NIC no QEMU, e exporta evidências dos discos desligados em `wsl-evidence-90a87bfe`.

`bash lab/run-p7-w2-deferred-reboot-qemu.sh "$fixture" prepare --routing-r2` e `bash lab/run-p7-w2-deferred-reboot-qemu.sh "$fixture" check --routing-r2` emitiram `R2_QEMU_PREPARE=PASS` e `R2_QEMU_CHECK=PASS`. O host conferiu os 11 itens offline pelos hashes e os dois guests passaram a sonda de credenciais nativas. No segundo boot, replay e reentrega preservaram os hashes de duas sessões e 14 CDRs. A chamada pós-reboot reconciliou três sessões, 21 CDRs, seis tentativas e 13 mensagens do Ladder, incluindo o 503 da primária, o 200 da alternativa e o 200 do BYE de ingresso. O downgrade coordenado e o retorno passaram no mesmo segundo boot. Ao final, 42 eventos e marcos CDR, seis sessões e 12 tentativas foram reconciliados, com filas vazias e os dois emissores RTCP correlacionados à tentativa vencedora em r1 e r2.

O PCAP pós-reboot tem SHA-256 `953144c0db0b00beaac21686a0447704969ff6732d2abad5c176dba266bf2a89`. O controle offline comparou as mensagens por transação e diálogo. Houve 14 mensagens SIP no fio, 13 mensagens HEP correspondentes e um `100 Trying` automático de ingresso conforme a exceção do verificador nativo. O tcpdump registrou zero descartes de kernel. A sonda SQL executou no PostgreSQL do guest e registrou 36 amostras do writer, todas sem espera de lock. A divergência da primeira prova permanece registrada. Seu bloqueador ainda não foi observado.

O manifesto de `wsl-evidence-90a87bfe` de SHA-256 `2a957777dc82d62ec3d6c7164ac16737c2a30d73b8ca407d7674acd50525266e` passou em `sha256sum -c --strict`. O `check.log` tem SHA-256 `462fc339ee455c5e5f8cb9abded707ececa60400d1cf4a5e7d315e49dd811ca8` e a amostra SQL tem SHA-256 `952cf10bbb3b95808d3251eebbc8aad4419df641e855681be0419d08a9cf0111`. Esta execução cobre os gates locais da fixture P7 no manifesto defer7. Continuam pendentes a prova funcional externa, QG7, o cenário integral e o soak de 72 horas.
