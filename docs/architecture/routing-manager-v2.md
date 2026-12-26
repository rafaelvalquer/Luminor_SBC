# Routing Manager V2

## Contrato e compatibilidade

NAP é o identificador de um trunk no perfil de uma revisão. A revisão mantém a lista de trunks, grupos e perfis de mídia como referência. O editor lista somente ingressos para NAP Origem e somente egressos ou grupos válidos para o destino. Os objetos vêm da revisão carregada. A edição cria outra revisão pelo fluxo já existente.

O bloco opt-in `routing_v2.routes` agrupa as regras novas. Cada regra tem identificador estável, nome, descrição, estado, prioridade, início e fim UTC opcionais, direção comercial, ingresso, destino, mídia e política de failover. Para uma mesma NAP de ingresso, a migração precisa substituir explicitamente as regras legadas antes de ativar regras V2. Perfis históricos sem o bloco mantêm o compilador, a precedência e os bytes do artefato.

O parser aceita até 256 rotas. Os campos são `id`, `name`, `description`, `enabled`, `priority`, `period`, `direction`, `inbound`, `target`, `media_profile`, `a`, `b` e, opcionalmente, `failover`. Em `target`, informe uma chave `trunk` ou `group`. Em `period`, `starts_at` e `ends_at` são UTC no formato `YYYY-MM-DDTHH:MM:SSZ`. O limite superior é `2038-01-19T03:14:07Z`, pois a pseudovariável numérica `$Ts` da versão fixada armazena o valor em um inteiro de 32 bits. O failover aceita `mode` igual a `inherit`, `disabled` ou `override`. A substituição exige um grupo com ordenação estática e valida tentativas e respostas.

Cada campo `a` e `b` tem `filter` e `manipulation`, com `source` e `kind` próprios. O exemplo de DDD no modo fácil usa `{"source":"normalized","kind":"length","minimum":8,"maximum":8}` no filtro B e `{"source":"normalized","kind":"affix","strip":0,"prepend":"11","append":""}` na manipulação B. O exemplo avançado usa `^[0-9]{8}$` e `/^([0-9]{8})$/11$1/`.

O compilador deve baixar ambos os formatos para as operações comuns de admissão, seleção de destino, criação de diálogo B2B, HMR e engajamento de mídia. O modo do editor é uma forma de exibir o contrato de numeração, sem escolher outro motor. Regras fáceis conservam seletores diretos de igualdade, prefixo e intervalo. A prévia ERE vem do mesmo objeto. Uma expressão avançada só pode ser editada como configuração fácil quando existir conversão semanticamente equivalente. Na ausência dessa conversão, o texto original permanece editável no modo avançado.

## Representações e transformação

Cada chamada mantém A e B originais, normalizados e de egresso. A vem do usuário de `From` e B do usuário da Request-URI. Digest recebe a URI original e precede qualquer alteração. O normalizador opcional do ingresso gera novas representações. Os filtros de A e B escolhem `original` ou `normalized` independentemente. Nas regras fáceis, comprimento conta os caracteres da representação escolhida, incluindo sinal ou separadores quando presentes.

Uma representação normalizada ausente impede filtros e operações que a selecionam. O original formatado permanece disponível e pode ser transformado diretamente por uma regra de egresso compatível. O `strip` fácil consome exatamente a quantidade de dígitos ASCII no início da representação escolhida. Para remover um prefixo que inclui `+` ou separadores, use substituição explícita de prefixo ou ERE.

Cada tentativa parte das representações de ingresso da mesma chamada. A regra de rota produz a base de egresso. Uma política de NAP de egresso declara se herda a base, substitui a operação da rota com fonte explícita ou compõe a operação sobre o resultado da rota. O resultado de uma tentativa anterior nunca alimenta a tentativa seguinte. Resultado vazio, fora do alfabeto ou acima do limite reprova a tentativa antes do envio. Add, strip e substituição não mudam a numeração usada para escolher a rota.

O perfil V2 aceita a chave opcional `egress_number_policies` com entradas por ID de trunk de saída. Cada entrada define a política de `a`, de `b` ou de ambos. Um lado ausente usa `inherit`. Em `replace`, o objeto `manipulation` usa `source: "original"` ou `source: "normalized"`. Em `compose`, o objeto omite `source` e recebe o resultado válido da operação da rota. A lista de Caller ID autoriza o resultado final de A. O limite de A é 15 dígitos e o de B é 20.

O V2 aplica as políticas de A e B a destinos diretos e grupos sem retry efetivo. Grupos com retry aceitam políticas de B por membro. Na ponderação e no LCR com tarifas, o compilador escolhe a NAP antes da manipulação usando o Call-ID ou a combinação de horário, B normalizado e tarifa conforme a estratégia. Quando a disponibilidade por sondagem está habilitada, somente os membros saudáveis entram na seleção e na fila. Em um perfil misto, a rota legada usa sua própria manipulação inclusive quando compartilha o trunk com uma rota V2. A escolha da rota continua usando as representações de ingresso.

O compilador calcula B para cada destino da fila estática a partir das mesmas entradas. Se o resultado do primário for inválido, devolve 484 antes da ancoragem. Se o resultado de uma alternativa for inválido, a fila encerra nessa posição e a engine encaminha a última resposta final recebida quando o failover esgotar as alternativas válidas. O simulador informa essa posição em `blocked_attempt` e mantém em `attempts` os destinos que ainda podem receber INVITE.

O `From` emitido segue o [ADR de Caller ID](sip-caller-id.md). O A de ingresso e o A de saída devem satisfazer a autorização. PAI recebido fica fora dessa decisão, e as recusas de privacidade são preservadas. A verificação do A resultante ocorre antes de abrir a perna. A versão fixada de `b2b_client_new` não recebe uma URI de origem e o retry nativo lê a URI guardada na entidade de ingresso. A ativação de valores A distintos entre NAPs depende de comprovar uma forma de mantê-los por perna sem alterar indevidamente o diálogo de ingresso. [API nativa B2B](https://docs.opensips.org/manual/3-6/modules/b2b_logic/#b2b_client_newid-dest_uri-proxy-from_dname-adv_contact-extra_hdrs-extra_hdr_bodies)

A revisão SIP confirmou que o retry usa a URI da entidade de ingresso tanto para enviar o INVITE quanto para criar a entidade cliente. A menor extensão em avaliação é um argumento opcional de URI no retry, consumido nessas duas operações. O perfil e o B2BUA devem manter o limite atual do Caller ID de 15 dígitos, embora a numeração B aceite 20. O controle exige Digest sobre a Request-URI original, A e B distintos e dois retries, com captura da identidade e dos IDs por perna, ACK/BYE, áudio e limpeza. Alterações de identidade dependem de revisão própria.

## ERE e orçamento de processamento

A fonte de 3.6.10 confirma que `=~` com expressão literal usa `regcomp` e que `textops.subst_user` com argumento constante executa seu fixup na inicialização. A sintaxe administrativa continua `/expressão/substituição/`. A emissão usa a forma nativa `\1`–`\9`. O experimento copia o número para uma Request-URI de trabalho e restaura a URI original após ler o resultado. Essa técnica ainda precisa passar pelas verificações de Digest, seleção B2BUA e retry antes de entrar no compilador. `{re.subst}` usa um cache de uma expressão por processo, sujeito a recompilação quando a expressão muda. [OpenSIPS 3.6 textops](https://docs.opensips.org/manual/3-6/modules/textops/#subst_user-rereplflags)

O contrato inicial aceita ERE ancorada, com até 128 bytes ASCII para cada operando, nove grupos e sem flags. A entrada original tem até 40 caracteres e 20 dígitos ASCII, com `+` inicial e separadores `().-` quando usados. A saída tem de 1 a 20 dígitos ASCII e `+` inicial opcional. A substituição admite algarismos e referências `$1` a `$9`. Os operadores aceitos e sua validação estão em `engines/opensips/routing_numbers_v2.py`. Se o filtro for elegível e a expressão de substituição não casar, a operação conserva a fonte e aplica a validação de saída. O simulador deverá validar decisões e capturas com semântica POSIX comprovada contra a engine, inclusive em alternâncias e grupos opcionais.

O gate estático inclui geração do arquivo, `opensips -C` e inicialização isolada da engine. O ensaio observou que o fixup de uma expressão inválida falha na inicialização embora o parser aceite a estrutura. A prova usa OpenSIPS 3.6.10 `777caadd07`. Checagens no compilador limitam tokens, escapes, capturas, URI e tamanho antes da análise da engine.

O ensaio também comparou GNU sed 4.9, com locale C, às saídas do OpenSIPS em 15 entradas. Passaram casos com grupos sobrepostos, grupo opcional vazio, ausência de correspondência e saídas inválidas. A comparação verifica essas entradas e orienta a escolha da referência administrativa. O caminho de chamadas usa as expressões estáticas do OpenSIPS.

## Ordem e publicação

A seleção começa pelo ingresso, estado ativo e período `[início, fim)`. Avalia os filtros A e B e ordena pelo menor valor de prioridade, seguido da especificidade dos seletores. Para a mesma prioridade, as dimensões A e B usam ordenação de especificidade explícita, com B como primeiro critério. Empates com sobreposição provada ou possível exigem uma ordem de prioridade inequívoca. O identificador estável serve para relatório. A ordem de entrada no JSON fica fora da decisão. Disponibilidade e LCR escolhem membros do grupo elegível. CAC e autorização continuam no caminho existente e recusas de política não geram retry. Respostas de failover e número de tentativas seguem a regra e o grupo.

O simulador mostra o instante UTC, original, normalizado, transformações por tentativa, candidatos e descartes. Disponibilidade e CAC estáticos devem aparecer com a indicação de que não houve observação das engines. A equivalência usa o mesmo perfil, hashes do artefato, número, horário e identificador de chamada, quando necessário. Testes de laboratório confirmam Request-URI, From e áudio por perna.

O editor usa as revisões imutáveis e o fluxo existente de criação, validação e comparação. A publicação ou o rollback cria uma operação com HTTP 202. O GET autenticado em `/api/v1/config/deployments` retorna a última operação e a última revisão aplicada registrada, inclusive após novo login. O console usa esta revisão como base da comparação e envia o seu ID de implantação em `expected_active_deployment_id`. O valor `0` representa ausência de aplicação registrada e exige autorização explícita de reinício no console. A API mantém a compatibilidade com clientes que omitem a precondição.

A precondição compara a geração da aplicação, que muda mesmo ao aplicar novamente a mesma revisão. Pedido, conclusão e recuperação usam o mesmo lock transacional no PostgreSQL. O worker mantém o lock local da engine durante a aplicação. O HTTP 409 atualiza a visão do console e requer nova confirmação. O console também consulta o estado após uma resposta incerta antes de permitir outro pedido. A resposta `active` contém a última aplicação registrada. Durante uma aplicação ou uma recuperação, consulte `latest` para entender a transição.

Quando recebe 202, o console guarda apenas o ID da operação na sessão da aba. Se outro pedido assumir a posição de último, consulta o resultado específico em `/api/v1/config/deployments/{id}`. Após perda da resposta, consulta o estado global e aguarda operação pendente. Se essa operação já tiver sido substituída antes da consulta, o estado global não identifica inequivocamente o pedido original.

O POST de rascunho preserva HTTP 422 e a mensagem `profile rejected by compiler`. Quando o compilador emite diagnóstico estruturado válido, a resposta inclui `diagnostics` com `field`, `code` e `message`. O protocolo limita a resposta a 4 KiB e oito itens, sem propagar stderr, configuração ou números discados. Em `102aff9`, o teste com PostgreSQL descartável, Node Agent por socket Unix e API autenticada confirmou 422 com campo para `routes` vazio, 422 genérico sem diagnóstico, ausência de rascunhos após as recusas e preservação do hash da revisão válida.

O simulador V2 usa `POST /api/v1/routing/simulate-v2` com `revision_id`, `inbound`, `number_a` e `number_b`. `at` opcional fixa o instante UTC e `call_id` identifica o cálculo ponderado. O Node Agent usa o perfil persistido e executa `--simulate-v2`. A Management API confere os hashes de perfil e artefato antes de retornar `{revision_id, decision}`. O simulador legado continua recebendo `number` e a prévia HMR continua usando sua própria operação. Os testes confirmaram a rejeição de contratos misturados, números ausentes e valores malformados.

Com `LUMINOR_LAB_DRAFT_DIAGNOSTICS=2`, o ensaio também cria revisões V2 no PostgreSQL descartável. O candidato local com hash de compilador iniciado em `47e83a3d` retornou A e B separados, duas tentativas em ordem e ambos os hashes da revisão. Caller ID fora da lista foi recusado no ingresso e no egresso sem criar tentativa. Um contêiner de controle sem GNU sed confirmou HTTP 503, preservando HTTP 422 para perfil rejeitado. O Debian alvo disponibiliza GNU sed em `/usr/bin/sed`. O contêiner da prova precisou alinhar o caminho apenas no laboratório.

A regressão roda com `LUMINOR_LAB_DRAFT_DIAGNOSTICS=1 sh lab/verify-alpha-control-plane.sh <binários> <console> <migrações>` em um contêiner PostgreSQL 17 com Python e rede externa desativada. Monte `engines/opensips` em `/opt/luminor/sbc/lib/opensips`, somente leitura. O modo com diagnóstico e o modo padrão passaram em bancos descartáveis distintos.

A prévia HMR de um INVITE V2 extrai A de `From`, B da Request-URI e o identificador de `Call-ID`. Para uma resposta, envie os números do INVITE original em `number_a` e `number`, pois a perna alternativa pode ter aplicado outra identidade. Envie `call_id` também quando o grupo for ponderado. A prévia usa B normalizado sem o sinal `+` inicial na comparação de prefixos HMR. A tarifa de grupo aplica a mesma regra ao prefixo numérico e o egresso conserva o sinal.

### Expressões avaliadas por tentativa

A resposta do simulador pode incluir `attempts[].expressions` com número A ou B, etapa, expressão administrativa e resultado da correspondência. O filtro ERE da rota selecionada aparece antes das manipulações. A política `replace` registra a operação da NAP que substitui a da rota. A política `compose` registra as duas etapas quando ambas usam ERE. Uma manipulação sem correspondência conserva a entrada validada e mostra esse resultado. Nas alternativas que reutilizam o A autorizado do primário, o traço conserva a sua origem. A disponibilidade observada e o CAC continuam fora da simulação estática.

Os 39 testes Python, os 17 testes Playwright e o Chromium com API, Node Agent e PostgreSQL 17 reais passaram. O navegador gravou a ERE no rascunho, simulou a revisão e confirmou B `6722040303`, os hashes e a expressão exibida. No OpenSIPS 3.6.10 isolado, o teste SIP conferiu o traço da rota e da NAP com From, Request-URI, Digest e limpeza NG. Os artefatos de duas suítes do compilador conferiram byte a byte com `fdb3191`. A captura sintética integrada está em `/var/tmp/luminor-v2-trace-integrated.C9lDNnXd/evidence-complete/sip.pcap` no contêiner, com SHA-256 `84f9795165ed325932ccb8011bb24a74ae2e4c1de5c67e4da90ae8e0d0c42948`.

### Rastreio dos filtros por rota avaliada

O simulador da revisão `f3c70a0` expõe `evaluations[].expressions` quando um filtro ERE participa da decisão. O traço registra o lado, a expressão administrativa e o resultado. O filtro B entra no traço quando A corresponde. Uma representação ausente ou uma rota descartada antes da numeração conserva apenas o motivo aplicável. A análise estática pode incluir rotas de menor precedência após identificar a vencedora. A resposta por tentativa continua incluindo as expressões da rota vencedora e da NAP.

Passaram 50 testes Python em Debian e 14 testes Playwright do Routing V2 com API simulada. A revisão independente conferiu compatibilidade, escape da interface, orçamento da resposta e preservação da renderização OpenSIPS.

Na Lightsail, `LUMINOR_LAB_SYSTEMD_ERE=1 bash lab/verify-routing-v2-systemd.sh` usou PostgreSQL descartável e namespace isolado. A API retornou o filtro `^7[0-9]{3}$` com correspondência para B `7000` e descarte lógico 404 para B `8000`. Os hashes do perfil e do artefato conferiram nas duas respostas. Uma expressão inválida recebeu HTTP 422 no campo do filtro e a chamada legada continuou operante. Após publicar a revisão válida, o SIPp confirmou From A `6100`, Request-URI B `97000`, 200 pacotes PCMA por ponta e zero sessões de mídia. O rollback confirmou A `6000` e B `7000`. O Alpha respondeu HTTP 200 após a limpeza e o snapshot do host conferiu.

As evidências estão em `~/luminor-lab/packages/p5-route-eval-f3c70a0/verified`. O SHA-256 de `routing-v2-discarded-decision.json` é `879003f5defe609ebf06d73eb9bf05246151e10a3a9e49212688907ceb078915`. A captura `candidate/call.pcap` tem SHA-256 `a23c897e389951ee7355e6cf28d53d6e4a0c07623369aec22c60fc9209c7873f`.

### Atualização da lista de revisões

A revisão `15bb044` conserva a origem do editor durante a atualização da lista, inclusive se a resposta trouxer uma revisão mais recente. O botão conserva o foco. A seleção explícita de outra revisão ou página muda a origem do rascunho.

Os 18 testes Playwright passaram no Chrome 158. A fixture atrasou a resposta e verificou o foco, a prioridade, a descrição, o nome em edição e a origem `#12` após a inclusão de `#13`. No contêiner sem rede externa, o Chromium acessou o bundle Alpha pela API Go, com Node Agent e PostgreSQL 17.12. A versão anterior desmontou a edição da NAP após atualizar a lista. A candidata preservou a ERE, gravou o rascunho, conferiu os dois hashes e mostrou B `6722040303`. A simulação em grupo e o logout também passaram. O ensaio usou `lab/verify-alpha-control-plane.sh` com `LUMINOR_LAB_DRAFT_DIAGNOSTICS=2` e `LUMINOR_LAB_ROUTING_BROWSER=1`. A imagem de teste precisou vincular GNU sed 4.9 de `/bin/sed` para o caminho Debian `/usr/bin/sed`.

## Checkpoint

O contrato de numeração, os metadados de rota e as substituições nativas têm prova local. O avaliador administrativo usa comparações diretas no modo fácil e agrupa filtros ERE pelo valor de entrada para executar GNU sed com `--sandbox` e locale C. O lote de 512 filtros e as manipulações A/B passaram. O executor `lab/verify-routing-v2-posix.py` comparou a avaliação administrativa à emissão de 41 INVITEs no B2BUA, com três repetições.

Em 07/12/2026, `lab/verify-routing-v2-runtime.py` verificou dez decisões completas com Digest, incluindo seleção direta, prioridade, LCR, ponderação, failover, recusas e HMR de requisição e resposta. Duas chamadas em plano vazio receberam 404. Ambas as execuções usaram o OpenSIPS 3.6.10 e dependências em um namespace Debian 13 com apenas loopback. Capturas no contêiner `luminor-sbc-lab-tests-20261129`, em `/var/tmp/luminor-v2-main.u6KUMc/{evidence-hmr,evidence-empty}/sip.pcap`:

- Dez decisões com HMR, SHA-256 `caa79c2e1dadebbd7c507030a1cbdd69fab6ca73e840958d2f54fe10acf1f7dc`.
- Plano vazio, SHA-256 `6721bd0e00c254e4cab2aad0593e1cb96a05ad119716db1f056d24362084ddd2`.

`VITE_ROUTING_V2=1` habilita o editor em builds de ensaio e `VITE_ROUTING_V2_DEPLOY=1` habilita as ações de publicação nesse editor. Ambas as flags permanecem opt-in.

A build com as duas flags passou em 13 testes Playwright. Em contêiner sem rede externa, Chromium acessou o frontend estático servido pela API Go, editou e compilou um rascunho no PostgreSQL 17, conferiu a simulação pelos hashes e encerrou a sessão. A compilação usada pela API teve SHA-256 `19bdca4c5beffa84bd831e2090ccde5ffae0fe5dd3b4db758f2d9fdfa8dd1fe8`. O teste `TestDeploymentGeneration` usou o mesmo PostgreSQL descartável para provar concorrência entre pedidos e recusa da geração antiga após A → B → A.

O commit `e65fe3f` está publicado nas duas branches. Na Lightsail, o preflight sob `aws-suite.lock` usou `systemd-run` com `NetworkNamespacePath`, `BindReadOnlyPaths` e `ProtectSystem=strict`. A unidade enxergou apenas loopback, não havia rota padrão e o arquivo usado para confirmar o bind não apareceu no diretório de configuração do host. A unidade e o namespace eram temporários. O Alpha respondeu HTTP 200 em `127.0.0.1:8080`. O staging em `~/luminor-lab/packages/routing-v2-systemd-e65fe3f` passou em `sha256sum --check SHA256SUMS`.

| Arquivo de homologação | SHA-256 |
| --- | --- |
| `source.tar` | `29a12aeb246c86eab36f25bcccd5d7d83b727851aa90626a558f935b4fa7e30b` |
| `bin-linux-amd64.tar.gz` | `9caa06f5ac3d1df45b6bf22437ae75aab0f25b02353eba70e512c66c2a43e632` |

### Precedência com rota desativada

O ensaio de precedência acrescentou uma rota desativada com prioridade 0 e destino `operator_b`. Ela foi descartada como `disabled`, a expirada como `outside_period`, e `fallback` e `exact` como `lower_precedence`. Com Digest sobre a URI original, o OpenSIPS enviou um único INVITE a `operator_a` com A `+551122040303` e B `1122040303`. A captura confirmou o ACK e o RTPengine encerrou com zero sessões. Passaram 39 testes Python, `opensips -C`, 12 decisões no ensaio padrão e dois controles de plano vazio. A captura da precedência está no contêiner `luminor-sbc-lab-tests-20261129`, em `/var/tmp/luminor-v2-disabled.k6SDyTwK/verified-runtime/sip.pcap`, com SHA-256 `b43759a0573b56c32ffe174d6fd867d3955454188e61000e434b466d503ed05d`.

## Homologação do ciclo systemd

Em 07/12/2026, `lab/verify-routing-v2-systemd.sh` executou o candidato `e65fe3f` na Lightsail com OpenSIPS 3.6.10-1, módulos candidatos lab26 extraídos e RTPengine lab18.1. A suíte inicializou PostgreSQL 17 em disco, executou o Node Agent e o serviço de implantação em namespaces de montagem com configuração projetada e usou apenas loopback para chamadas. A API e o Node Agent persistentes do Alpha continuaram ativos. Os arquivos de configuração do host conservaram os hashes, a rota padrão foi preservada e nenhum namespace da suíte ficou ativo.

| Etapa | Resultado no PCAP | SHA-256 de `call.pcap` |
| --- | --- | --- |
| Publicação legada, revisão 1 | From `6000`, Request-URI `sip:7000@192.168.56.30:5060` | `d0ad836367788a17e1f9431da8837d4769ef4405e814542c322beb2f03125be3` |
| Publicação V2, revisão 2 | From `6100`, Request-URI `sip:97000@192.168.56.31:5060` | `263867d32c328124c2761ff48a2a4f965afd60d24db3080995cdf60721ade651` |
| Rollback, revisão 1 | From `6000`, Request-URI `sip:7000@192.168.56.30:5060` | `5454ba83720b651c1239039fe8ff209c5bd8a2b6b2aeb7fdbc27a3e68fd86218` |

As três chamadas tiveram 200 pacotes PCMA por ponta, sem duplicatas ou amostras ausentes, tons verificados e zero sessões no RTPengine após o encerramento. A API devolveu 202 com estado pendente, manteve a geração aplicada anterior até o executor concluir e devolveu 409 para a precondição antiga. O hash do artefato ativo conferiu em cada transição. As evidências estão em `/var/tmp/luminor-v2-systemd-oJAI5Z` na VM. O SHA-256 de `deployment-state.json` é `3b336ef0065f31eb413fd5b783c9b92ce8c064c547931b3a1ab640f807222395`.

A primeira tentativa esgotou os 94 MiB de `/run` no `initdb` e foi limpa. A segunda parou por permissão do binário de laboratório após a extração; a terceira passou com a área de trabalho no SSD e os executáveis instalados com modo 0755. O Alpha respondeu HTTP 200 após cada execução. A produção V2 continua aguardando a política de egresso por NAP e a revisão da identidade por tentativa. [CI 47870535441](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47870535441) · [CI 47870535641](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47870535641)

### Publicação de regra ERE e recusa de rascunho inválido

Com `LUMINOR_LAB_SYSTEMD_ERE=1`, o ensaio padrão `lab/verify-routing-v2-systemd.sh` publicou a revisão legada em PostgreSQL descartável e tentou criar um rascunho com ERE inválida. A API retornou 422 com diagnóstico no filtro B. A listagem de revisões, o estado de implantação, os bytes do artefato e as invocações systemd das engines conferiram antes e depois da recusa. A próxima chamada confirmou A/B `6000/7000` pela mesma rota.

A revisão válida usou ERE no filtro de B, na manipulação da rota e na política de substituição por NAP. O simulador registrou o filtro e a operação da NAP. Os dois hashes conferiram. O executor aplicou a solicitação 202 e o PCAP confirmou A/B `6100/97000` no destino `operator_b`. A precondição antiga do rollback recebeu 409. O rollback autorizado restaurou a revisão legada e A/B `6000/7000`. As quatro chamadas tiveram 200 PCMA por ponta, tons verificados e zero sessões finais.

O ensaio usou o bundle `b6c4828`, os módulos lab26 e RTPengine lab18.1 na Lightsail em fila exclusiva, com configurações projetadas e rede isolada. A preparação precisou dos binários já marcados como executáveis e das unidades systemd da mesma revisão no staging. Rota, interfaces, listeners, firewall, PIDs dos serviços persistentes e configuração do host conferiram. O Alpha respondeu HTTP 200. Evidências em `~/luminor-lab/packages/p6-systemd-ere-72420f8/verified.RcQfmvY3/cycle`.

| Artefato | SHA-256 |
| --- | --- |
| `baseline/call.pcap` | `cdc2167648ac104304cf44d71e6946a359e9192a02e2da52208ad39cb7977906` |
| `after-invalid/call.pcap` | `a836a47306965c674f4607c74c4123cf4631609032ed523aae3ec8de29f1cbed` |
| `candidate/call.pcap` | `54d51d225dbc0bb5b85c8ab36255d6a2e08205b02851c821ea92acfc00e87b33` |
| `rollback/call.pcap` | `6ab2d481342206edd2607e5473f61dca4984ae4975ad13952291ab91b24db4df` |
| `deployment-state.json` | `25b8f72ab1a5c3513824d45a5f577b0cc463478bfe9760a1722d9c9572acfffc` |

### Paridade do simulador em Standard r2 com W2

No Debian 13 QEMU com o bundle defer7 instalado, o executor aplicou a revisão base Standard r2. Um rascunho com ERE inválida recebeu HTTP 422 em `routing_v2.routes[0].b.filter.pattern`. O ID ativo, a lista de revisões, os bytes de `opensips.cfg` e os PIDs e invocações das engines conferiram. A chamada estabelecida antes da operação recebeu 8/8 pacotes PCMA por ponta em nove janelas durante a recusa, além das janelas anterior e posterior, com RTCP nas duas direções e zero sessões NG ao final.

O rascunho válido foi criado e aprovado, mas o simulador respondeu HTTP 409 no manifesto defer7. O Node Agent passava `--media-observations` à compilação Standard r2 quando o journal W2 estava configurado. A simulação recompilava o mesmo perfil sem a opção e devolvia um hash de artefato diferente. A evidência do bundle original está em `.worktrees/p7-defer7-offline-recovery/publication-ready-evidence`, manifesto SHA-256 `700eec8518cdfd061156e8c7670f40c91630f321119f5323fe487d81d8f502fe`.

A correção reaproveita as opções de compilação em todos os modos do Node Agent. O compilador permite as observações de mídia nas simulações e previews, mantendo a exigência de perfil Standard. A comparação de hashes da API continua ativa. A revisão independente confirmou igualdade dos hashes para simulação legada, V2 e previews de requisição e resposta, com e sem W2. Essential permanece disponível sem W2.

Um segundo clone instalou somente o Node Agent e o compilador corrigidos, preservando as engines e a API do defer7. O Node Agent Linux, compilado com Go 1.26.12, tem SHA-256 `e75a1b31e824bc7717f13a19a15c5d7e79aa998ecec2c1cc2c1be3319a3f97d5` e o compilador tem `dd54a4138fc509e54a29eff6803101292dd28242259912fa0e10ff086af3c7e5`. Com `python3 -B lab/verify-defer7-config-publication.py /mnt/luminor-proof-input/profile.json`, passaram a recusa durante uma chamada ativa, a simulação V2 com os hashes da revisão e a publicação pelo executor systemd. O INVITE de egresso conferiu A/B `6100/97000` em `operator_b`. O rollback com precondição obsoleta recebeu 409 e preservou o estado ativo. O rollback autorizado restaurou o hash base `bebbc0d2f0592ba4a3601be94f88c98c966045325c20f6b441dd424379d3d744` e A/B `6000/7000` em `operator_a`. As três chamadas tiveram RTP/RTCP bidirecional e zero sessões NG após o prazo padrão.

O manifesto de `.worktrees/p7-defer7-offline-recovery/publication-fixed-evidence` tem SHA-256 `31cefe434eca3a873e5aa19269b718bdf65ff02c0bf4e4eeb6c2b8e9153cae86`. O `run.log`, SHA-256 `9aa0571b24246c8459f1de819d435d0a5bcce159905dfac27c13ff06c3bc04ad`, registra `DEFER7_CONFIG_PUBLICATION=PASS` e o serial registra código 0. Passaram 122 regressões offline Linux, cinco de SIPp, testes Go de Node Agent e Management API e `go vet` nesses dois serviços. A prova corrigida usou componentes substituídos no clone. A repetição abaixo usou o pacote Alpha completo instalado pelo manifesto da P7.

### Publicação e rollback no Alpha empacotado

Na distribuição Debian 13 `LuminorP7Debian13`, o comando `unshare --mount --propagation private bash run-publication-parity-capture.sh` verificou a exportação e os marcadores dos dois boots da [P7 no manifesto 210732ab](../installation/unified-debian13.md#repetição-dos-dois-boots-no-alpha-com-paridade-w2). O script clonou os discos desligados para outro guest QEMU 10.0.13 sem NIC. As mudanças de preparação adicionaram a unidade e o verificador do ensaio ao clone. O `COMMIT` instalado conferiu `6e5b0e179459eb907bf76112f888be63c1f856d3` e o SHA-256 do Node Agent instalado conferiu `00f349873a10aecb2894d09a238b76b4ab35d845c0a428200cdb9c95dcfe7ec2` com o binário extraído do Alpha original.

`lab/verify-defer7-config-publication.py` publicou o perfil inicial, recusou a ERE inválida com artefato e processos preservados, e confirmou nove janelas de RTP e RTCP bidirecional na chamada. O simulador igualou os hashes de perfil e OpenSIPS da revisão válida. A publicação encaminhou A/B `6100/97000` ao destino alternativo `192.168.56.31`. A API rejeitou a precondição obsoleta com 409 e conservou a publicação ativa. O rollback restaurou A/B `6000/7000` em `192.168.56.30` e o hash inicial do artefato. As três chamadas encerraram com zero sessões RTPengine após o prazo de retenção.

O executor e o guest saíram com zero, o serial registrou `DEFER7_PUBLICATION_STATUS=0` e confirmou desligamento. O `run.log` contém `DEFER7_CONFIG_PUBLICATION=PASS`. A conferência `sha256sum --check --strict --quiet SHA256SUMS` passou na exportação `.worktrees/p7-defer7-offline-recovery/publication-parity-6e5b0e17`. O manifesto tem SHA-256 `70cdc2878d514468aad3b837c490321a3cbf47f017b7f4f0fd67329a04459b86` e o log tem SHA-256 `44bf9845e8ae50617d020512dc4cd2ae9bacc73f05bf28421a32365295a49a87`. O ensaio cobre publicação e rollback em VM isolada.

### Publicação e restauração pelo navegador

O ensaio `run-04` usou o bundle de `1172fe9` com as duas flags do editor, OpenSIPS 3.6.10 com módulos lab26, RTPengine lab18.1 e PostgreSQL 17 descartável na Lightsail. O Chromium no Windows entrou pelo SSH, com um socket Unix de modo 0600 no servidor e o túnel restrito a `127.0.0.1:19090`. O banco e a API de teste rodaram no namespace sem rota padrão. O ensaio usou uma senha aleatória descartável em memória.

Pelo editor, o administrador mudou o prefixo B de `9` para `96`, criou o rascunho `#3`, simulou com os dois hashes da revisão, validou e comparou com `#1`. As duas operações enviaram a geração aplicada e a autorização de reinício. Após cada HTTP 202, o navegador confirmou o estado aplicado. O executor systemd verificou a configuração ativa e executou a chamada. O logout devolveu 204 e o token revogado foi recusado com 401.

O SHA-256 do perfil publicado é `af671df7965541ff7678994cf201ccf0218692019f9d74fc6d4f6eb5ff6ddf26`. O SHA-256 do artefato OpenSIPS é `c5627b9e264d52cd85b271f843a0942a8045e87955475f7b97f51077eb65dfbe`.

| Etapa | From e Request-URI no INVITE | SHA-256 do PCAP |
| --- | --- | --- |
| Base `#1` | `6000`, `sip:7000@192.168.56.30:5060` | `038a7586cf7332629ceceb7f3a9060ce39750cc977b42ff226709749be2c2937` |
| Publicação `#3` | `6100`, `sip:967000@192.168.56.31:5060` | `3fbd703c75443dd2d88e52c1c1717f7a8d7d1b9a52805b48cc597834b94cc883` |
| Restauração `#1` | `6000`, `sip:7000@192.168.56.30:5060` | `2f2f6908777144ba6236e9340e426c1181993a21724821a6f272af31fc09b5c9` |

Cada chamada entregou 200 pacotes PCMA por ponta, com tons corretos, zero duplicatas ou amostras ausentes e zero sessões NG após BYE. As evidências estão em `~/luminor-lab/packages/routing-v2-browser-systemd-1172fe9/run-04`. O SHA-256 de `deployment-state.json` é `73c8d46eba84f4c57ae288548c329a402425de26f983031a8b3d7f828099b9f9`. Rota padrão, interfaces, nftables, listeners, PIDs dos serviços administrativos e arquivos das engines conferiram antes e depois. A fila foi liberada, o namespace foi removido e o Alpha `6be1872` respondeu HTTP 200.

Para repetir, use o empacotador Alpha com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=1`, e prepare o staging conforme o ensaio systemd. No Windows com Playwright instalado, passe ao script `node lab/verify-routing-v2-browser-deploy.cjs` um argumento com o comando SSH remoto. O comando deve executar, sob `flock -n ~/luminor-lab/aws-suite.lock`, `sudo -n env LUMINOR_LAB_SYSTEMD_BROWSER=1 bash lab/verify-routing-v2-systemd.sh` com o bundle extraído, o pacote lab26, seu SHA-256 e um diretório novo de evidências. O script escolhe a senha temporária, abre o túnel após confirmar o bind e aguarda a limpeza. O ensaio qualifica esse caminho com a engine estável. O Caller ID por tentativa continua sujeito aos gates do protótipo.

As tentativas iniciais encontraram seletores ambíguos na escolha da revisão e na transição visual durante o rollback. O ensaio final identifica a opção pela revisão de origem e acompanha a conclusão por revisão e operação. Os 16 testes Playwright locais passaram no Chromium 158. O controle `api-control` repetiu publicação e rollback sem navegador, incluindo o 409 para a geração obsoleta e três chamadas com áudio e zero sessões NG finais.

## Políticas por NAP direta

No contêiner Debian 13.7, 32 testes Python passaram. O OpenSIPS recebeu B formatado `66(00)`, verificou Digest sobre a URI original e encaminhou `sip:96600@192.168.56.33:5060` com A `6000`. A política compôs A sobre `7000` e substituiu a operação de B sobre o normalizado. A outra rota de teste devolveu 403 ante A final fora da lista, sem egresso ou sessão residual. A regressão conferiu rotas e grupos sem política, HMR e o plano vazio. A captura completa em `/var/tmp/luminor-v2-nap.7lSDBM/evidence-full/sip.pcap` tem SHA-256 `3b0a47393f90086997ede4c273951704f1fa88c47e8e91a9610a04af3c11f771`. O compilador extraído do pacote Debian preservou o SHA-256 legado `6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870`.

Com API e PostgreSQL reais, a revisão de teste com destino `operator-direct` retornou `2133334444` e `6622040303` no simulador, com os dois hashes da revisão persistida. Uma origem explícita inválida em modo `compose` devolveu HTTP 422 no campo `egress_number_policies.operator-direct.a.manipulation`. Go test e vet passaram. Na Lightsail, a releitura do PCAP do ensaio anterior enumerou todos os INVITEs da SBC e confirmou apenas o trunk esperado em cada publicação e no rollback.

No Chromium com API e PostgreSQL reais, o editor abriu a política de `operator-direct`, mudou o prepend B de `66` para `67` e compilou uma nova revisão. O simulador retornou A `2133334444` e B `6722040303` com os hashes do rascunho gravado. O editor preservou A em composição e encerrou a sessão. Os 15 testes de navegador com fixtures também passaram, incluindo diagnóstico 422 associado ao campo e consulta sem edição para operador.

Na repetição do ensaio systemd com o candidato `c0c1677`, a operação da rota produziu A base `6200`, a NAP compôs A final `6100` e substituiu B para `97000`. O SIPp confirmou 200 pacotes PCMA por ponta nas três chamadas e o RTPengine ficou sem sessões. O rollback restaurou A/B `6000/7000` e o hash legado. As capturas estão em `/var/tmp/luminor-v2-systemd-mEuUGA` na VM. O SHA-256 da captura da revisão com política é `c407bb97069baf56f7ada68d333427c167f95b3c44e5fed3f7cde8e4339f9217`. A verificação repetiu os hashes da configuração do host e recebeu HTTP 200 do Alpha. [CI 47874973890](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47874973890) · [CI 47874973959](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47874973959)

## B por membro em grupos estáticos

Em Debian 13.7, 34 testes Python e as sondas SIP em namespace local passaram. O OpenSIPS 3.6.10 enviou B `99001`, `8` e `9900` a três trunks consecutivos, conservando A `+551122040303`. Com B `77-0`, enviou somente o INVITE do primário e encaminhou o 503 ao chamador. Com `78-00`, devolveu 484 sem egresso. As sondas verificaram Digest sobre a URI original, ACK por perna e zero sessões NG. A captura do código integrado em `/var/tmp/luminor-v2-group-main.HLqgDQ/group/sip.pcap` tem SHA-256 `f52258cd7a40b897c8b846a42ad661295bd34ed40e88a03c512d5cf92945efc5`. Os perfis sem a política preservaram os artefatos anteriores.

A API com PostgreSQL real gravou uma revisão de grupo com B distinto por NAP e retornou o primeiro destino alcançável e o campo do alternativo bloqueado. Os hashes conferiram com a revisão. Os 16 testes Playwright passaram e o simulador exibiu a alternativa bloqueada fora da lista de destinos previstos.

### Prova reproduzível do navegador

Em um contêiner PostgreSQL 17 com rede externa desativada, monte o compilador em `/opt/luminor/sbc/lib/opensips`. Use Node, Python, GNU sed e Chromium e instale as dependências Playwright no diretório `apps/web-console` da mesma revisão. Compile o frontend com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=1`. Execute a prova com os binários Linux e a pasta estática gerados pela build.

```bash
LUMINOR_LAB_DRAFT_DIAGNOSTICS=2 LUMINOR_LAB_ROUTING_BROWSER=1 \
  PLAYWRIGHT_CHROME_EXECUTABLE=/usr/bin/chromium \
  sh lab/verify-alpha-control-plane.sh "$bin" "$web" database/migrations
```

O runner cria um banco e um administrador descartáveis, sem expor portas. O Chromium aprova o login inicial, a edição da NAP, o rascunho persistido e a simulação de grupo com a alternativa bloqueada. Confere os hashes com as revisões e encerra a sessão. [CI 47877313317](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47877313317) · [CI 47877312971](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/47877312971)

## Tamanho do artefato V2

Um perfil sintético com 64 regras do mesmo grupo produziu um artefato de 348.781 bytes com política de B, ante 159.917 bytes sem a política. Com 128 regras, foram 686.701 e 308.973 bytes. O limite da API é 512 KiB. O compilador agora recusa o artefato V2 acima do limite com diagnóstico no campo `routing_v2`, sem gravar rascunho. A medida avalia o tamanho da configuração, sem estimar a capacidade de chamadas.

A geração detecta regex de NAP direta e de membros do grupo. Ela carrega `textops` mesmo quando a revisão não tem normalização por separadores ou regex nas regras de rota. Os 36 testes Python passaram e `opensips -C` aceitou uma configuração cuja única regex foi definida na NAP.

## B por membro em LCR e ponderação

O simulador e o OpenSIPS selecionam o ID do membro antes de projetar B. Nas sondas, dois grupos usaram o mesmo endereço de saída com os IDs `operator_a` e `operator_alias`. Os INVITEs saíram com B `19900` e `29800`, respectivamente. Ponderação com Call-ID fixo e LCR com tarifa E.164 ativa recusaram B inválido com 484 e nenhum INVITE. O custo fixo preservou a ordem por custo e prioridade no empate e nas tentativas. A capturas do candidato integrado estão em `/var/tmp/luminor-v2-dynamic-main.j8dFJK` no contêiner Debian, nos diretórios `dynamic-egress` e `static-cost-egress`. Seus SHA-256 são `7d7ae7a7fd5f93d6efa0dae70b5d6ddde2d5a781f36d95e002bff3614014f951` e `4b43294149173f29251d57c4a34db29d727b2c59b9a689014cdc713448d1e477`.

A revisão encontrou a ausência de `textops` quando apenas a política do membro vencedor usava regex. A detecção passou a incluir os grupos ponderados e tarifados. O cenário mínimo ponderado passou em `opensips -C`. Um perfil sintético com oito rotas de 32 membros ponderados gerou 312.852 bytes com políticas regex. Com 32 rotas, excedeu o limite administrativo e passa pela guarda de 512 KiB. O teste avalia o tamanho do arquivo.

## B em grupos com sondagem

Nos nove cenários com SIP OPTIONS real, uma resposta 503 tornou `operator_a` inelegível e respostas 200 mantiveram os demais membros disponíveis. Depois de verificar a disponibilidade, o OpenSIPS aplicou B por membro e enviou `00`, `6` e `4040` aos três destinos seguintes, com A constante. Um resultado inválido no primário saudável retornou 484 sem INVITE. Um resultado inválido no alternativo preservou o 503 anterior e encerrou a fila. Todos indisponíveis produziram 503 sem egresso. O simulador manteve `runtime_health_applied=false` e apresentou sua previsão com base na configuração.

`lab/verify-routing-v2-runtime.py --probe-egress` exerce prioridade, custo fixo, ponderação, LCR tarifado, Digest e liberação de mídia. O candidato sem política de numeração preservou os bytes da configuração anterior. Passaram 40 testes Python. A captura da repetição integrada em `/var/tmp/luminor-v2-probe-main.Tjm2pw/probe/sip.pcap` tem SHA-256 `7e109e27b61682a4efdc6672963246471eb28bc65a74d03cfefa31db3f493c3a`. A identidade A por tentativa continua sujeita aos gates do B2BUA.

### Áudio após dois retries

O ensaio SIPp com política de B por NAP enviou `97000`, `55001` e `85500` em três INVITEs, após dois 503. A captura e o simulador concordaram em Call-ID de ingresso, instante, From, URIs na ordem e hash do artefato. A última perna estabeleceu a chamada e entregou 200 pacotes PCMA em cada ponta, com 880 Hz e 440 Hz em 20/20 janelas, sem mídia direta ou sessões NG residuais. O PCAP em `/var/tmp/luminor-v2-probe-main.Tjm2pw/nap-b-audio/call/call.pcap` tem SHA-256 `6dd5d66d4f4f5d4d7120741303f609a953a7e1eb854470b237915ede8a159347`.

```bash
LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_ROUTING_V2=1 LUMINOR_LAB_NAP_B_RETRY=1 \
  LUMINOR_LAB_FAILOVER_RETRIES=2 LUMINOR_LAB_MODULE_DIR="$modules" \
  bash lab/verify-p5-failover.sh "$evidence"
```

O protótipo de From por retry confirmou em dois fluxos TLS/SRTP a identidade e as tags por diálogo, 200 pacotes PCMA por ponta e zero sessões finais. A revisão independente verificou a cópia da URI e a compatibilidade da assinatura antiga, mas identificou compensação insuficiente no caminho herdado quando há falha após o envio do INVITE alternativo. O protótipo permanece isolado. A promoção depende de compensação e provas de concorrência, além da autorização do A recebido e do A de cada perna.

O novo candidato reserva a entidade lógica, a chave e o SDP antes do INVITE alternativo. A revisão independente aprovou essa reserva em `b2b_logic` sob o lock atual. Os cinco cenários locais passaram, incluindo falha controlada de preparação, dois retries com áudio e CANCEL concorrente com CAC. O módulo em `/var/tmp/luminor-v2-retry-reserve.Fvi2NG` tem SHA-256 `420c3008919838425af0d187ef81c9a4eb5878b53e33b260d47b68f1c7fc8f29`. A negativa preservou o 503 do primário e os ACKs nas duas pernas, sem INVITE alternativo ou sessão residual. O SHA-256 da captura da negativa é `d2984a77c3a410bedf3cb8b463460341192c70bfe0cf376566e0d15a91388d34`. A revisão confirmou uma falha herdada de ownership em retornos internos de `b2b_entities.client_new`. A promoção permanece pendente, assim como o ensaio funcional de MI e a autorização de A por tentativa.

O candidato isolado de preparação de entidades passou em 69 casos de ASan/UBSan e seis regressões SIP, incluindo falha na preparação de callback, CANCEL, dois retries e re-INVITE aceito ou recusado. O módulo `b2b_entities.so` tem SHA-256 `09e79c6b4d7238881e1e241d8098ea725188f16f3e84590d6b5a7e0651f781fc`. As evidências estão em `/var/tmp/luminor-v2-entity-insert.osSISP` no contêiner Debian. A revisão aprovou a inserção atômica e a correção do construtor de servidor como candidato de laboratório. QG4 e QG5 seguem pendentes no cliente. Após publicar a entidade, uma recusa do TM ainda pode deixar vínculo e timer. A continuação deve provar a entrega única da referência, a identificação pela chave completa e a liberação após recusa ou resposta concorrente. A restauração por banco ou cluster e o caminho MI também aguardam ensaio funcional.

A variante opt-in `4521b4a`, mantida em branch local, passou em nove ensaios SIP. As capturas confirmaram 503 sem egresso após recusa antes da publicação, recuperação pela retransmissão após recusa do transporte e substituição da entidade por outro worker antes do retorno ao criador. Um consumidor legado também operou com o TM candidato. A revisão observou um retorno herdado de `build_uac_req` que libera a célula antes de restaurar o contexto AVP do worker. QG4 exige corrigir esse rollback e provar a restauração com falha controlada. As evidências estão em `/var/tmp/luminor-v2-uac-ready.hdvuP3` no contêiner Debian.

O commit local `a871042` corrigiu esse retorno. Um erro controlado de `build_uac_req` restaurou o contexto do worker antes de remover a célula e manteve o contexto correto após a liberação. A chamada recebeu 503 com ACK por perna e nenhum INVITE alternativo. A tabela de entidades e a lista do RTPengine terminaram vazias. A revisão aprovou o protótipo de laboratório. O módulo TM corrigido tem SHA-256 `5b3d1f6faf3d313ac96ab6977ec78c313163a06bf8a3e71a4f7a2e3c1037dd9e`. Expiração UA simultânea, criação por MI, restauração e consultas à entidade antes do envio ainda exigem validação para promoção.

## Caller ID em grupos sem retry

A configuração efetiva da rota determina se a política A pode se aplicar ao membro escolhido. Uma rota com failover desativado pode aplicar A por NAP mesmo quando o grupo define alternativas. O Digest usa a URI original. A allowlist verifica o A recebido antes da seleção e o A final antes do INVITE. Se A não for autorizado, a chamada recebe 403. Se uma manipulação produzir numeração inválida, recebe 484. Em ambos os casos o SBC encerra a tentativa sem escolher outro membro.

Em 12 sondas SIP isoladas, a ponderação emitiu From `6100`, `11` e `6300` conforme o Call-ID. Prioridade, custo fixo, tarifa e seleção por OPTIONS também produziram o A autorizado. As negativas 403 e 484 ficaram sem INVITE de saída e todas terminaram com zero sessões NG. A captura integrada em `/var/tmp/luminor-v2-caller-main.LtHIIS/caller/sip.pcap` tem SHA-256 `ddf392dc5a894733ff1e31580792b4b7f57ab263d31ae96236d6435d0e872da6`. Na API com PostgreSQL real, as revisões persistidas confirmaram o A final com retry desativado e a recusa do A que ficou fora da allowlist. Passaram 41 testes Python.

## Caller ID por tentativa no laboratório

O compilador e o simulador aceitam A distinto por tentativa com `LUMINOR_LAB_RETRY_CALLER_ID=1`. O ensaio habilita a variável apenas no processo de teste. A validação padrão recusa esse perfil. A fila guarda a URI de origem nas tentativas cujo A difere da perna primária. Uma manipulação inválida ou um A fora da lista de autorização encerra a fila e preserva a resposta SIP da última tentativa. O limite de 512 KiB também é verificado depois da inclusão de REGISTER no artefato.

O candidato `luminor-sbc-opensips-modules_0.1.0-lab27v2test1_amd64.deb` tem SHA-256 `559ba28d7b5d3471c0622b0928293eb14f31c750aee20cfb7ae6971dbed7a636`. Foi montado no contêiner Debian com a receita do protótipo `9ad1df2`, três módulos C candidatos e os dois módulos de mídia do lab26. Os ensaios usaram os módulos extraídos em namespace isolado. As pernas emitiram A/B `6100/1111`, `00/8` e `6100/9900`. O Digest autenticou a URI original. Nos casos de recusa, a central preservou o 503 anterior, encerrou a fila sem outro INVITE e terminou sem sessões NG.

| Cenário | PCAP em `/var/tmp/luminor-v2-deb-wire.tz8yxYUs` | SHA-256 |
| --- | --- | --- |
| `--retry-identity` | `final-retry-identity/sip.pcap` | `cc3a57344abdfce4b20a4c974decd0ab71096851e8c0e3d089dd5cad6179f7bc` |
| `--retry-identity-proxy` | `final-retry-identity-proxy/sip.pcap` | `f68fe34b5bf58aaf6f1af0fee7305833771c549773699d331d2a71533581e37b` |

Repita cada variante de `lab/verify-routing-v2-runtime.py` com um diretório novo de evidência e o diretório combinado dos módulos, dentro de `unshare --net`. A revisão independente aprovou o candidato para laboratório. A promoção exige um contrato reproduzível de compatibilidade com o pacote, provas restantes de cancelamento e expiração concorrentes e homologação integrada de publicação e rollback. O ensaio de restauração da entidade usou `db_text`. PostgreSQL e cluster do B2BUA continuam sem evidência neste candidato. O perfil Luminor atual executa o B2BUA com `db_mode=0`.

### Compatibilidade entre configuração e módulos

Artefatos experimentais com A por tentativa declaram `# luminor-requires: retry-caller-id-v1`. O compilador deriva o marcador da rota efetiva com o opt-in existente. Os artefatos legados continuam sem marcador. Rascunhos experimentais compilados antes do marcador têm outro hash ao recompilar. Para publicar um desses perfis é preciso criar uma nova revisão, mantendo o histórico anterior.

O pacote de configuração pode carregar a lista exata dos cinco módulos, gerada de um `.deb` aprovado pelo SHA-256 informado durante a construção. O pacote de configuração mantém as dependências Debian de versão exata. O wrapper compartilhado pelo Node Agent e pelo systemd compara a lista inteira com os módulos disponíveis no nó antes de chamar `opensips -C`. A checagem inclui configurações recuperadas com `mpath` anterior ao marcador. Um conjunto incompatível, marcador desconhecido ou duplicado encerra com 69. O Agent trata esse código como indisponibilidade da validação. O `--prepare` só substitui seu destino depois da aprovação.

```bash
bash installer/packages/build-config-deb.sh 0.1.0-lab27v2test1 "$output" \
  "$modules_deb" 559ba28d7b5d3471c0622b0928293eb14f31c750aee20cfb7ae6971dbed7a636
```

O `.deb` de configuração resultante teve SHA-256 `2cea1638a2de5e51344a8801fd5ba1585dd461dbc08692b1f3c8133e96860400`. O ensaio usou `dpkg-deb -x`. `--check`, `--prepare` e o parser legado passaram. Ambos os modos recusaram sete entradas incompatíveis, incluindo o TM lab26 em conjunto misto com manifesto local válido, o mesmo caso com `mpath` anterior, lab26 completo, manifesto de release ausente ou truncado, marcador duplicado e marcador desconhecido. Em cada recusa, o destino anterior manteve os bytes. A construção recusou pacote com digest ou versão diferente. Evidências em `/var/tmp/luminor-v2-contract.uUAwhXMD` no contêiner Debian. Passaram 43 testes Python e três variantes SIP em namespace (Caller ID por tentativa com e sem proxy e controle padrão).

O opt-in continua restrito ao laboratório. A promoção exige provar a limpeza após falha síncrona no caminho legado e repetir as regressões com os artefatos da release. A reversão de pacotes deve primeiro restaurar a configuração compatível com a versão antiga e confirmar uma chamada. PostgreSQL nativo das entidades, replicação e consumidores UA fora da configuração entregue permanecem escopos pendentes próprios.

### Caller ID por tentativa sob systemd na Lightsail

`lab/verify-routing-v2-systemd.sh` executou os binários administrativos do bundle `67436e2`, o compilador e o wrapper do `.deb` de configuração, os módulos lab27v2test1 extraídos, OpenSIPS 3.6.10-1 e RTPengine lab18.1. A suíte usou PostgreSQL em disco e serviços de laboratório isolados em namespace só com loopback. A variante recebe os dois `.deb` e seus hashes. Em bundle extraído de um tar criado no Windows, aplique `chmod 0755 alpha/bin/*` no diretório de ensaio antes da execução. Use a fila exclusiva da Lightsail.

A API recusou a validação da revisão `#2` com HTTP 503 ao retirar o manifesto da projeção de laboratório. A revisão `#1` continuou ativa com o mesmo arquivo e PID. Após recolocar o manifesto, a API aprovou e publicou a revisão. O simulador retornou o hash de perfil `3d6c02c6b631af99455c34e59afe05c367c5042a9cf890245b96cf929e798de2` e o hash de artefato `f7965863a0b4ea9aecb987d9caf9aa2364e1ba7f9cf53dec9fe5dc63cf01c918`, igual ao da configuração aplicada.

SIPp e PCAP confirmaram A/B `6200/87000 → 6100/97000 → 6300/77000`, respostas `503/503/200`, ACK por tentativa e BYE no diálogo atendido. A perna final transportou 200 pacotes PCMA por ponta com os tons esperados e zero sessões NG após a chamada. A API recusou rollback com precondição obsoleta e reverteu pela geração correta. A chamada de controle depois da reversão repetiu `6000/7000` e o áudio. Foram verificados os inodes dos cinco módulos nos processos OpenSIPS `145791`, `145936` e `146064`, respectivamente nas gerações base, candidata e revertida.

| Captura em `/home/admin/luminor-lab/v2-systemd-lab27.wBLasRR0/integration-aws-exact` | SHA-256 |
| --- | --- |
| `baseline/call.pcap` | `bddf41c2de774a09176b6f931dda8bdbe5d4af0d8642ec094bb09770a8525dbe` |
| `candidate/call/call.pcap` | `ae5bed7b6195293690989d490887605e9c877ab49e49fe3a51c36dfe5151343e` |
| `rollback/call.pcap` | `fcc13a92940a660cb0ae3ad55f26f43bf7e4f2f62bac5e531f1065e9e83db383` |

Após a limpeza, a configuração de engines do host, a rota padrão, as interfaces e os listeners permaneceram iguais. O Alpha manteve os PIDs administrativos e respondeu HTTP 200. A suíte qualificou o ciclo da revisão usando projeções. A transação dos pacotes foi ensaiada separadamente.

No controle legado adicional em contêiner, lab26 e lab27v2test1 readmitiram chamadas após 486 e BYE, admitiram uma de duas chamadas concorrentes sob quota, entregaram 200 PCMA por ponta e encerraram sem mídia residual. No retry clássico após 503, ambos terminaram com `b2be_list` vazia. Evidências em `/var/tmp/luminor-legacy-parity.tMcjGsbQ` e checkpoint do protótipo `e9d9d81`. A falha interna síncrona do TM após transferir a posse à tabela ainda exige comprovar a compensação única.

### Instalação e downgrade offline dos pacotes

O ensaio em Debian 13.7 amd64 usou Docker descartável com `--network none`, autostart bloqueado por `policy-rc.d`, OpenSIPS `3.6.10-1` e RTPengine vendor `12.5.1.31-1`. A compilação dos dois pacotes RTPengine usou a receita `installer/packages/build-rtpengine-deb.sh` e o código-fonte `12.5.1.31` com o SHA-256 fixado no repositório. Os dois `.deb` preservaram a licença e o mesmo binário de mídia já ensaiado em lab25.2, com SHA-256 `86e01469768b6e6332a6d46127d28cd69520b4baf4069be7b859c58f5a4a2fcf`.

| Conjunto | Configuração | Módulos OpenSIPS | RTPengine |
| --- | --- | --- | --- |
| lab26 | `bc2bb5a43706f794252241d1c227c9b48bc9a46a2cbde33596822b4e8e9243e9` | `576dc1311ef56fc2ce7b499b9fd728005b2214fe49634d368db899728e70fca1` | `529acced6629bb712082f47d0ed14ff4b0cd3bfc639343140cef84eefe2fba9e` |
| lab27v2test1 | `2cea1638a2de5e51344a8801fd5ba1585dd461dbc08692b1f3c8133e96860400` | `559ba28d7b5d3471c0622b0928293eb14f31c750aee20cfb7ae6971dbed7a636` | `2f752341ecd8dcc31c86fdbb53fab88e7561086367cae4ab169bd480f8282d6a` |

```bash
bash lab/verify-routing-v2-package-rollback.sh "$base_debs" "$candidate_debs" \
  "$legacy_cfg" "$retry_cfg" "$approved_sha256" "$evidence"
```

O arquivo `$approved_sha256` tem os seis hashes da tabela, um por linha, na ordem das colunas, primeiro lab26 e depois lab27v2test1. O runner precisa do pacote systemd já configurado como dependência Debian. A transação local recusou um hash divergente antes da instalação e o conjunto misto na simulação APT. Após instalar lab27v2test1, `--prepare` aceitou o artefato V2 sob o wrapper instalado. Depois do downgrade conjunto, `dpkg --audit` terminou vazio, os três pacotes voltaram a lab26 e `--prepare` recusou V2 com saída 69, preservando os bytes de `/etc/luminor/sbc/opensips.cfg`. O binário RTPengine de cada conjunto passou no checksum e respondeu `--version`. Os logs estão em `luminor-deb-rollback-db2e04c8-18c6-402f-9816-74aa89fa2c81/evidence-final` no diretório temporário local da bancada.

O mesmo runner aceita como último argumento a decisão JSON da API que identifica pelo hash o artefato V2 de teste. Nesse modo, ele exige `systemd-nspawn` com systemd como PID 1, apenas loopback e `policy-rc.d` bloqueando autostart. Na Lightsail, uma raiz Debian 13.7 filtrada executou em fila exclusiva com `--private-network`, user namespace, registro de máquina desativado e a unidade transitória limitada a 448 MiB e uma vCPU. O pico observado foi 367,9 MiB, sem swap. A raiz do guest precisou de permissão 0755 para as unidades com `DynamicUser`. `nsenter` entrou no namespace de tráfego sem tentar remontar o sysfs protegido.

Foram feitas quatro chamadas, no lab26 inicial, no lab27v2test1 com A/B por tentativa, no lab27v2test1 após restaurar a configuração legada e no lab26 após o downgrade. Em cada fase, as unidades executaram no namespace de tráfego, o processo de mídia usou o binário do `.deb` e o OpenSIPS mapeou os cinco módulos instalados. Houve 200 PCMA por ponta e zero sessões NG nas quatro fases. Os arquivos ativos de SIP e RTPengine foram preservados depois do downgrade.

| Captura em `/home/admin/luminor-lab/v2-systemd-lab27.wBLasRR0/nspawn-systemd-evidence` | SHA-256 |
| --- | --- |
| `base/call.pcap` | `6415ead98a025f239780d959ceda297aebe2dc4cf1aa21eea15be80214fe3e4c` |
| `candidate/call/call.pcap` | `3ebd9aa46053941cfd706340802cc85f9221730faac4933c8518f3ffd905ee83` |
| `pre-rollback/call.pcap` | `9920aed92ecbe7307034d6c4e5cd65c5a131408a1935c0c4bc90eb9802d56327` |
| `rollback/call.pcap` | `6626b41c839f6cb57097cf705d9f1c127b104427ce25e314769a9060bc4aa44f` |

As unidades transitórias e as raízes descartáveis foram removidas após guardar a evidência. Rota padrão, interfaces, listeners e PIDs do Alpha foram comparados antes e depois. O console continuou em HTTP 200.

### Handoff de laboratório

O protótipo `5f36ed7` testou com ASan e UBSan as funções `req_within_ready`, `publish_initial_client`, `b2b_htable_insert`, `b2b_delete_record` e `b2b_dlg_unref` do OpenSIPS 3.6.10. O provedor TM e o destrutor foram substituídos no ensaio unitário. A recusa de preparação e a recusa de TLS pinado preservaram a posse inicial. Na aceitação, a tabela adquiriu uma referência sob lock. A remoção imediata e a remoção com dois leitores terminaram com zero referências e exatamente um destrutor. As 69 combinações anteriores também passaram. O log em `/var/tmp/luminor-v2-handoff-unit.SN9kqnI4/handoff.txt` tem SHA-256 `c43676bf6a2b03b03aa661ee52dbdef4324de5b0b15d5c3717aac31e691448fa`.

A via legada publica o cliente antes do retorno do TM. A revisão identificou que a compensação depende de reconhecer a mesma operação após substituição da entidade, serializar remoção e expiração do timer e preservar a posse do parâmetro de callback. O gate de liberação da via legada permanece pendente.

A revisão `bd87222` também delimitou a preparação da perna primária. Quando a alocação lógica falha antes do vínculo com a tupla, a entidade de ingresso já existe e reteve a transação UAS. A chave real participa da To-tag. A próxima verificação isolada cobre a posse da chave, uma única resposta final e a liberação da transação antes de habilitar um criador experimental no cenário primário. A reserva da primária precisa de um slot livre e do SDP previamente alocado. A reserva já testada no retry parte de um slot ocupado.

### Preparação do ingresso antes de publicar a UAS

O protótipo `3d1c157` prepara a entidade lógica, o SDP e os espaços da chave e da To-tag antes de chamar `server_new`. Se o provedor recusar, o cenário devolve a reserva privada. Após publicação bem-sucedida, o cenário copia a chave real nos dois campos, libera a chave PKG e liga a entidade sob o lock da tupla. A revisão independente aprovou essa ordem para o conjunto fixado de OpenSIPS 3.6.10. Cada espaço tem 62 bytes. O acréscimo bruto por chamada é duas vezes a diferença entre 62 e o tamanho da chave gerada. O custo de alocação e sua variação sob carga ainda exigem medição.

Sete provas com ASan/UBSan passaram usando o construtor real, alocador e UAS substitutos. No SIP, o primário recebeu ACK após 503 e o alternativo estabeleceu a chamada. A To-tag real do ingresso permaneceu até o 200 ao BYE. As duas pontas mantiveram áudio e MI e NG terminaram vazios. O módulo `b2b_logic.so` tem SHA-256 `2b53c21818634e24b5beeef071b0245ade3b16af9d887da093a2a3d10df848a3`. O PCAP em `/var/tmp/luminor-v2-ingress.yiBsjDf2/call/call/call.pcap` tem SHA-256 `d2a2653c45f1bc55cbd085cb7a5eb6beaef5c9b4ab144217655c9b373bd72cef`.

Com o mesmo módulo em contêiner, os controles TLS/SRTP confirmaram Caller ID autorizado e renegociação com troca de chaves e portas, com 200 PCMA autenticados em cada ponta e zero sessões NG finais. Os PCAPs de `/var/tmp/luminor-ingress-sdes.BmWFI3tM/caller/call/call.pcap` e `/var/tmp/luminor-ingress-sdes.BmWFI3tM/rekey/call/call.pcap` têm SHA-256 `a679a911bfd5868e9b7a577ba092790cfdcfde9fa63f4a56694d381fe161c9b4` e `98131808d241177829a13070dd65d82456c1bc92329b4cb8a460383a8515cba6`.

Os cabeçalhos da entidade passam a ser lidos antes do tracing executado por `server_new`. Perfis com callbacks que alterem AVPs nessa etapa exigem validação própria. A reserva da primária de saída e a limpeza da recusa síncrona do TM legado continuam gates separados.

### Reserva da saída primária e início da estatística

No protótipo `984809f`, o cenário com tupla nova valida seus slots, reserva o primeiro cliente lógico, a chave e o SDP sob o lock da tupla e chama o provedor legado. O registro reservado fica destacado enquanto o provedor executa `local_route`. A chave real e os vínculos dos peers são instalados sem nova alocação. Oito casos ASan/UBSan verificaram slots ocupados, recusa de reserva, recusa do provedor substituto, SDP presente ou vazio e chave no limite.

A revisão independente encontrou antecipação de `stats.start_time` em ambas as pernas. O protótipo `1eb8c51` preserva o marco após o retorno bem-sucedido do provedor e antes de ligar a entidade à tupla. Uma fixture com relógio crescente reprovou as versões anteriores e confirmou o instante corrigido nos sete casos de ingresso e oito de saída. As chamadas SIP positivas dos dois módulos corrigidos confirmaram ACK ao 503, Call-ID, tags e CSeq até o 200 ao BYE, áudio bidirecional e zero entidades MI ou sessões NG.

| Módulo corrigido | SHA-256 de `b2b_logic.so` | SHA-256 do PCAP |
| --- | --- | --- |
| Ingresso | `8c1d5e9796251e58164e0c3f90fd027ea0f0028a3bf6631188143ef14ab5f8b5` | `5d3aa8adc59b61e23c926d6445f96f52c8c9faf719d0f76c8107b7b485e93f56` |
| Ingresso e saída primária | `8d99b8fc8ed63ce4270a6b1e3f6947e12be997d1452eb27af1507fdcac33fd77` | `2d73c51f0c5173635c30da45b7429a87cf12ad4b3cda30b2a3b4b2915498feb5` |

Manifestos e capturas em `/var/tmp/luminor-v2-starttime.CW4fEGHS/{ingress,primary}`. A prova unitária verifica a reserva lógica e a transferência dos respectivos objetos. A seleção explícita do handoff, a concorrência com callbacks e a liberação da entidade remota se o provedor legado falhar após publicação são gates separados.

Com o módulo de saída corrigido, o controle V2 no contêiner também confirmou Digest sobre a URI original, decisão idêntica à sinalização nos fluxos diretos e de grupo e zero sessões NG. Evidências em `/var/tmp/luminor-primary-v2-wire.cetFzKvK`. SHA-256 do PCAP sem proxy `81ee1313271f79ba9d0126bb063858a3f97229ee9c2a15cde161e886812ceda1` e com proxy `e847eae440e4730737c8965fd79528992f67996d758abc81bcd5cb57e2d5c56e`.

### Seleção explícita do handoff na primária

O protótipo privado `7c6946b` usa `primary-handoff` no cenário nomeado para solicitar o novo provedor na primária. O módulo exige INVITE inicial, To válido sem tag, modos de banco desabilitados em `b2b_logic` e `b2b_entities`, cluster ausente e disponibilidade do handoff no TM. O fluxo TLS pinado é recusado. O bit é retirado antes de criar a tupla e a alternativa continua no caminho anterior. A fixture sob ASan/UBSan confirmou a exclusão de re-INVITE com To-tag, To inválido, cenário sem nome e fluxo fixado antes de consultar o provedor.

Os sete ensaios SIP cobriram controle, seleção explícita, TM lab26, entidades lab26, `db_text` nas entidades, `db_text` na lógica e top hiding. As duas chamadas positivas completaram áudio e encerraram com MI e NG vazios. As cinco recusas retornaram 503 com ACK, sem criar UAS ou enviar INVITE de saída. O manifesto tem SHA-256 `a3e0a43878931ca7976817f543fd1d79ef92b70853c099b72efe855db4b76105`. O PCAP da seleção positiva em `/var/tmp/luminor-v2-select-initial.qL74917C/final-wire` tem SHA-256 `59dc5ba67536a49a9afe22228e0e13c43e1880f8b9cb1402063fcff91b9afa41`.

A revisão identificou que `local_ctx_vals` era uma lista temporária do worker, compartilhada com outros caminhos. A prova de MI e NG vazios cobre entidades e mídia. A lista pré-tupla exigiu uma prova própria de posse e descarte. Os ramos upstream consultados também usam a lista temporária. [OpenSIPS 3.6](https://raw.githubusercontent.com/OpenSIPS/opensips/3.6/modules/b2b_logic/b2b_logic.c) · [OpenSIPS master](https://raw.githubusercontent.com/OpenSIPS/opensips/master/modules/b2b_logic/b2b_logic.c)

### Contexto pré-tupla por requisição

O protótipo privado `a5ed738` usa o slot de processamento do OpenSIPS 3.6.10 para guardar a lista SHM de cada pedido antes da tupla. A transferência zera o slot e entrega a lista sob lock. As recusas descartam o contexto corrente, e o destrutor do core cobre o término de processamento com lista pendente. A MI prepara uma lista própria. A ponte incorpora os nós sob lock. A revisão independente verificou a restauração da tupla externa e a liberação do lock nos epílogos corrigidos.

As duas fixtures passaram com ASan e UBSan, com 13 alocações e 13 liberações de nós SHM e oito saídas MI/bridge com restauração do ponteiro e do lock. Os sete casos SIP do seletor passaram, com ACK, áudio e BYE e zero entidades MI ou sessões NG nos controles positivos. O `b2b_logic.so` tem SHA-256 `3cd5a235e93f057a43a9fad27bb6bf4cec963442a1555155774c17719f110f48`. O PCAP selecionado em `/var/tmp/luminor-v2-pending-final.RIjvMP2T/wire/selected/call/call/call.pcap` tem SHA-256 `e59ba21ae6152c0022c42bc6f51527bb1eef3d6c996e11750d75fe386e8f956d`.

O mesmo módulo passou nos controles independentes de Digest com e sem proxy e de DTMF misto após 503 em TCP, incluindo re-INVITE. Evidências em `/var/tmp/luminor-context-build-regressions.sTOMbY5T`. O PCAP do DTMF tem SHA-256 `108ca04096ddd6edd2d514acb1254db79d48a30a09af14938a30b80c13ad3b91`.

Na concorrência normal de admissão, a suíte de quota por grupo registrou duas rejeições, duas admissões entre grupos, uma admissão na disputa simultânea e readmissão após 486. A chamada de seguimento entregou 200 PCMA por ponta. O PCAP de sinalização da admissão em `/var/tmp/luminor-context-concurrency.BWitH2L1/group/route-group-sessions.pcap` tem SHA-256 `2045a5be75cbd2f64c1777b93b071670805f35fe32c35be9079bd325129d3257`.

O QG5 continua aberto para callbacks que tentem mutações enquanto outro bucket está fisicamente retido. A fixture dos epílogos usa uma tupla externa válida e o bucket interno disponível. A ordem dos locks e o lifetime da tupla externa ainda exigem prova, assim como o retorno síncrono negativo do provedor legado. A build permaneceu privada.

### Inserção de tupla e posse do bucket

No protótipo privado `be63762`, o construtor `b2bl_insert_new` entrega o lock próprio ao chamador após o sucesso. A replicação conserva o lock que já detinha nos dois retornos. Se uma reserva falhar, o construtor restaura os vínculos da lista sob lock, libera seus objetos e preserva o valor anterior da chave de saída. A revisão independente verificou os seis chamadores e aprovou esse escopo no diff com SHA-256 `d53fd24f38f4bf7db2b362f7787b76481611052c935bca7942e3bb9c1f6d0a8e`.

No contêiner, 306 casos do construtor passaram com ASan e UBSan, com controle de lock próprio, emprestado, posições na lista e reservas recusadas. As 12 observações de MI e ponte usaram provedores substitutos para comprovar o estado do bucket e da fila. Os sete controles SIP em namespaces passaram. Na chamada selecionada, a captura confirmou failover, áudio em 20 de 20 janelas por ponta e zero entidades MI ou sessões NG após BYE. Artefatos em `/var/tmp/luminor-v2-insert.01DSO1TV`. O módulo tem SHA-256 `f1f2d549ac63df4d3a406af028a32b0e94602ccb55830c149c6b45645d924d8f` e a captura tem SHA-256 `0a6f059b74ccf569af347437284b8141cceb5aa727654813b62fb0b24aca64b1`.

O QG5 segue aberto para callbacks mutantes aninhados e para a transferência ao timer sob concorrência entre processos. A fixture cobre as assinaturas do construtor usadas na restauração e na replicação. A execução com banco B2B configurado e cluster real exige ensaios próprios.

### Transferência exclusiva ao timer

Em `fc1a058`, uma fixture privada testou a passagem de propriedade de uma entidade exclusiva da tupla ao timer com dois processos, memória e mutexes compartilhados. O produtor reservou o nó, desvinculou a entidade sob o bucket e publicou o nó. A recusa da reserva preservou a posse da tupla. O consumidor encerrou no vencimento após soltar o mutex da fila. O cliente e o servidor somaram dois BYE, duas exclusões e dez liberações únicas. ASan e UBSan passaram. O relatório `ownership-final.txt` em `/var/tmp/luminor-v2-timer.ykflQZaF` tem SHA-256 `22e9effd379eaaf20f8bb8c173edbe7931adbd3536f8df4635a603caa5ab5ee9`.

A revisão independente aprovou a ordem exercitada e identificou duas condições adicionais para o produto. Outra tupla pode manter uma referência em `bridge_initiator`, e o ACK corrente pode continuar usando a entidade retirada. A sequência precisa finalizar inclusive quando esse é o último ACK. A fixture também deixa pendente a arbitragem com um encerramento explícito concorrente. Os sete controles SIP do módulo experimental confirmaram o caminho comum de failover e encerramento. A transferência específica ao timer foi exercitada apenas na fixture, fora da série de build do produto.

### Identidade do iniciador entre tuplas

Em `b41568b`, a prova offline inventariou 19 usos do iniciador de ponte em seis funções do OpenSIPS 3.6.10. Para NOTIFY, testou uma referência por chave, tipo e gerações de tupla e entidade. A busca nativa resolve a referência sob lock, e o construtor nativo processa os dados copiados após liberar o lock. Os controles recusaram a reutilização de chave e a mudança isolada da geração da tupla. ASan e UBSan passaram, com 24 NOTIFY entregues a um provedor simulado e 12 encerramentos no modelo do último ACK. O SHA-256 do relatório `/var/tmp/luminor-v2-reference.137QQ2Zs/result-final.txt` é `c77ec69109cc828529532b983b729fc3bd2f5e61b41c1a30138361ecebbca515`.

A revisão independente delimitou a adoção. O provedor real precisa confirmar a identidade do diálogo no despacho. O rollback e `b2b_end_dialog` ainda exigem um contrato de mutação das entidades e dos peers sob os locks das tuplas envolvidas. O epílogo do ACK foi exercitado no modelo. QG5 permanece aberto para esses caminhos nativos e para o encerramento concorrente.

### Identidade do diálogo no despacho de NOTIFY

No commit privado `7feb3ef`, 32 casos com ASan e UBSan percorreram o caminho nativo do OpenSIPS 3.6.10 do construtor NOTIFY até `run_within`, com o envio pelo TM substituído. A revisão confirmou a busca de identidade específica para cada lado. A UAS verifica índice local, Call-ID e tag do chamador. A UAC estabelecida verifica índice local e tags local e remota da perna. Uma referência de memória preserva a entidade após liberar o bucket e é devolvida sob lock após o handoff.

No controle de encerramento durante a operação, o TM simulado aceitou o pedido e o provedor retornou `-1` ao constatar a remoção da entidade. Esse retorno é ambíguo e exige confirmação do aceite antes de autorizar um reenvio. A regressão do contrato anterior também passou, com 12 últimos ACKs, 12 encerramentos no modelo e 24 NOTIFY simulados. Em `/var/tmp/luminor-v2-notify.O4prXtgH`, o SHA-256 de `result-final.txt` é `7f43468c569eb32a63e4c2250ccddfc9d4eed9a27db855b4b7c2cb233de25386`.

O escopo verificado cobre um diálogo confirmado com uma perna UAC e o handoff simulado. A geração do modelo anterior ainda não chega à busca nativa. Entrega no fio, afinidade TLS, reutilização de identidade, fork, callbacks e competição entre workers permanecem pendentes para QG5.

### Resultado do TM no aceite de NOTIFY

O protótipo privado `c6f6d80` oferece uma entrada opcional para expor o resultado do TM ao chamador. O provedor escreve esse resultado após readquirir o bucket e antes de devolver a referência à entidade. O retorno legado e os símbolos públicos existentes foram preservados. A revisão independente verificou o escopo de diálogo confirmado com uma única perna e registrou uma correção no executor de testes. O commit privado `b9bd841` passou com ASan e UBSan nos modos legado e opcional. Na referência e no candidato, 32 casos legados passaram. O candidato passou em 32 casos adicionais com o resultado explícito.

Nos casos com retirada da entidade após o aceite simulado, o resultado opcional registrou o aceite e a chamada continuou a devolver `-1` pelo caminho legado. `ACCEPTED` indica aceite local. `DECLINED` registra erro devolvido pelo TM e pode ocorrer depois de tentativa de transmissão por TLS. A decisão de reenvio exige um contrato adicional de confirmação. O teste usou transporte simulado. O ensaio seguinte verificou módulos mistos e o envio no fio em chamadas UDP. O consumo no bridging e a concorrência de callbacks continuam pendentes. Em `/var/tmp/luminor-v2-notify-result.8HIV4StM`, o relatório final do modo opcional tem SHA-256 `6397d2f5c517bb259db4ccbae9c606f3652316f0e770f0041f991d47ef8000f9`.

### NOTIFY nas duas pernas e compatibilidade de módulos

No protótipo privado `d2828c2`, o mesmo módulo consumidor resolveu a ABI legada no provedor de referência e no candidato, e o export opcional no candidato. As três chamadas em loopback UDP enviaram dois NOTIFY por diálogo, com `200 OK` nas duas pernas. As capturas confirmaram Call-ID, tags, branch, portas, método e progressão de CSeq. O ACK usou o CSeq do INVITE em cada perna. As duas chamadas à API opcional retornaram `ACCEPTED` antes da resposta do peer. Todas as execuções terminaram com zero entidades e tuplas no MI.

O manifesto verificado está em `/var/tmp/luminor-v2-notify-wire.tnUhTJqq/checked-manifest.sha256` no contêiner, com SHA-256 `5e3819414d94a41e97998a5537a72aa92987b38451587d50668022a2963a017e`. A fixture chama o provedor via MI Unix, com `db_mode=0`. O processamento interno do `200 OK` pelo TM e os quatro chamadores nativos de bridging seguem pendentes. QG5 continua aberto para geração de referências, ordem de locks e encerramento concorrente.

### Primeiro consumo do resultado no bridging

O inventário privado `f84ac49` mapeou quatro chamadores nativos que descartam o retorno do NOTIFY. A revisão independente selecionou o NOTIFY inicial de `b2b_script_bridge`, com origem e destino na mesma tupla, como primeiro ponto de prova. Qualquer adoção precisa demonstrar ausência de lock lógico herdado durante o envio. A reserva precisa identificar a operação e a geração e permitir uma única retomada após resolver novamente as partes. Um BYE ou retirada invalida a retomada correspondente. O resultado registrado pelo TM serve como observação da submissão e, por si só, mantém a política de reenvio e liberação atual.

O gate funcional exige um REFER nativo, o NOTIFY provisório submetido antes do novo INVITE sem depender da resposta ao NOTIFY, o NOTIFY final no caminho legado, ACK e BYE por perna e tabelas vazias. A promoção ainda depende da prova de posse e ordem dos locks quando o envio chama rotas aninhadas. O compilador integrado não habilita o fluxo REFER dessa bancada.

No commit privado `f130250`, o REFER legado saudável passou com três diálogos UDP em loopback e rota exclusiva da bancada. O SBC enviou o NOTIFY provisório no quadro 10 e o INVITE à nova perna no 11. O peer respondeu ao primeiro NOTIFY no quadro 12, depois de receber o INVITE. O 200 do INVITE no quadro 13 precedeu o NOTIFY final no 14. O verificador confirmou Request-URI, Call-ID, tags, SDP, ACK, progressão de CSeq e BYE. O MI mostrou zero entidades e tuplas ao final.

O PCAP está em `/var/tmp/luminor-v2-notify-wire.tnUhTJqq/refer-reviewed/call.pcap` no contêiner, com SHA-256 `bc46bf2b1c01007960a624ad3d51a3e8cc812e6612ee4b8ab52fd2e5b3ff2fae`. O manifesto tem SHA-256 `75aa617d451420d5a90bc0845f923be394a56283ef6ad12b0b3bcf97100934a9`. A prova fixa a sequência do caminho legado. O consumo do recibo, o cancelamento da reserva e o comportamento concorrente seguem em QG5.


### Reserva do NOTIFY inicial entre processos

O protótipo privado `d71d384` usa dois processos e o `FAST_LOCK` real do OpenSIPS 3.6.10 em memória compartilhada. O segundo obteve fisicamente o bucket enquanto o primeiro estava fora do lock. O BYE de qualquer participante da ponte cancelou a reserva. O retorno de uma operação anterior preservou a sucessora mesmo com reuso do slot e das chaves. A retomada comparou as gerações e consumiu a reserva válida uma vez.

ASan, UBSan e a revisão independente confirmaram o recorte da fixture. Foram seis admissões, quatro concessões para submissão, duas continuações, quatro cancelamentos e seis frames liberados. O controle REFER nativo voltou a terminar com zero entidades e tuplas. O manifesto em `/var/tmp/luminor-v2-reservation.S9GXCNm1` tem SHA-256 `3042969b47d557da089ef781182e829b95eab6fc018d13116db234bb4627cb2a`. O PCAP do controle tem SHA-256 `6845dad7bdba93fd28f4db017ef25ef557c1247c3976518c2a05a852f414d1d4`.

A concessão permite chamar o provedor. A transmissão pode coincidir com um BYE após a concessão. A fixture mantém uma marca de CSeq por diálogo. Repetição de resposta na mesma transação SIP, ancestralidade de locks nativos, expiração, perda do processo dono e consumo efetivo do retorno do TM exigem provas próprias antes da promoção.


### Ancestralidade dos locks no REFER nativo

O checkpoint privado `5303e15` instrumentou o REFER saudável de uma tupla. O diálogo completou a transferência e terminou com zero entidades e tuplas. Onze marcos delimitaram a aquisição do bucket lógico da ponte, a permanência do lock durante o envio e a liberação no retorno. A verificação de ancestralidade total encontrou três liberações no módulo de entidades sem aquisição correspondente no histórico do worker e retornou código 1.

A revisão independente confirmou a decisão de manter o piloto desabilitado. A instrumentação cobre os acessos físicos que intercepta nos dois módulos. Ainda é necessário comprovar a cobertura no código pré-processado e nos módulos carregados, incluindo wrappers e auxiliares. A análise precisa rastrear a posse própria ou emprestada e a liberação pelo dono em cada epílogo. O delimitador em avaliação vincula uma única autorização à rota direta de REFER e deve invalidá-la em reentrada. A prova do lock lógico fica registrada e a ancestralidade completa continua pendente em QG5.

O manifesto privado em `/var/tmp/luminor-v2-notify-wire.tnUhTJqq/ancestry-1` tem SHA-256 `fe0f0de452a1651a5dae3c367062fb9ae009f3e1a07cd0a198dd744394b010f1`. O PCAP saudável tem SHA-256 `9e9c8337aba613d104f7d2411fd38d072bfdeb0c204ca8da664fd536b49764e2`.


### Correção de posse do bucket de entidades

O candidato privado `5bc5ea1` corrige a posse do bucket nos epílogos de preparação e serialização do contexto B2BUA. A revisão independente confirmou a liberação pelo dono e a preservação da limpeza e dos retornos. Os símbolos exportados do módulo permaneceram iguais.

Dois REFERs saudáveis concluíram os três diálogos com zero entidades e tuplas. No candidato instrumentado, as 5.173 aquisições observadas em três processos tiveram liberação correspondente. A prova registrou 14 unidades pré-processadas e conferiu os hashes dos três ELF mapeados pelo worker. O segundo controle passou com ASan e UBSan no arquivo alterado, com LeakSanitizer desabilitado. Banco, cluster e saídas internas de erro receberam revisão estática. O manifesto da bancada `/var/tmp/luminor-v2-prescript-ownership.75sxYaD7` tem SHA-256 `0c918dfa58839fee30d428da0b9d464e50554ae53aaa25c576198d032cfb8c23`.

QG5 segue aberto para a admissão pelo frame nativo, o consumo único da reserva e a política de expiração. O candidato permaneceu no worktree privado.


### Identidade da invocação no executor da rota REFER

A fixture privada `e4fe4d4` executou `run_top_route` do OpenSIPS 3.6.10 sob ASan e UBSan. Duas avaliações e o retorno de uma rota aninhada apresentaram a mesma mensagem, contexto e coordenadas da rota externa. Esses campos informam onde a execução está. Uma autorização de uso único exige identidade própria da invocação.

A revisão aprovou o desenho de um estado único de autorização por invocação, vinculado à ação e consumido ou revogado antes de qualquer transferência reentrante. A resposta 202 e a preparação do cliente precedem a ponte no fluxo já verificado. Para habilitar o piloto é necessário comprovar a validade da árvore antes desses efeitos, preservar a ordem e o encerramento atuais e demonstrar que um retorno aninhado mantém a revogação. A fixture usa um executor de ações simulado. Os dois PCAPs legados foram reanalisados separadamente. O manifesto privado tem SHA-256 `ce6dcc8bc5510c025f1a2c0f678600964dcf22bf10aed7da1335fa4fe16c59e4`. QG5 continua aberto.


### Autorização de uso único no executor

O protótipo privado `2bb6f99` comparou o laço de despacho extraído do OpenSIPS com uma cópia que recebe a autorização por invocação. As 14 execuções com ASan, UBSan e detecção de leaks passaram. A fixture registrou um único consumo no cenário inteiramente observado, revogou a autorização antes de fronteiras opacas e manteve a revogação após reentrada durante resposta, preparo do cliente ou avaliação dos argumentos. Os pares preservaram a ordem e a contagem dos efeitos simulados. O retorno antecipado conservou a resposta 202 e o descritor já preparados.

A revisão confirmou o recorte do modelo. O despacho real, os callbacks do TM, a revogação após consumo e os epílogos ainda precisam de observação nativa. O piloto permanece desabilitado em QG5. O manifesto em `/var/tmp/luminor-v2-route-grant.x2Xvge2t` tem SHA-256 `f2dde8326f1f2c06b5ea24dba2bf3106335bd4719f3bb3b3ae8518d37a220a23`.

### Despacho nativo de REFER e resposta 202

O checkpoint privado `6cbe4c7` concluiu dois REFERs saudáveis no OpenSIPS 3.6.10. O observador correlacionou PID e ID da mensagem entre o executor e os 11 marcos B2BUA. Cada ensaio acompanhou três ações com quatro fases e 15 posições de argumento. Os cinco marcos da resposta 202 usaram o mesmo bucket lógico. A máscara de callbacks estava zerada na aquisição do lock da resposta e nenhum callback transacional foi observado no worker para as duas respostas.

Os PCAPs confirmaram NOTIFY provisório antes do INVITE da perna C, NOTIFY final após o 200 da perna C, re-INVITE da perna B, ACK e BYE. As tabelas de entidades e tuplas ficaram vazias. A revisão independente aprovou esse recorte e a conferência dos hashes do núcleo e dos três módulos carregados. O manifesto revisado em `/var/tmp/luminor-v2-dispatch.PTvfMCvl/reviewed-manifest.sha256` tem SHA-256 `d87f0771fddae59d72c5421b19c54712af38e1ac071a7ecd6fb65451f549409e`.

Uma variante adicional parou na inicialização do TM antes de qualquer tráfego. QG5 permanece aberto para perfis com callbacks do TM, rotas locais ou resolução dinâmica de argumentos e para os epílogos de consumo e revogação. O piloto continua desabilitado.
