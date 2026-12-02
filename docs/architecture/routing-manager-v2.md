# Routing Manager V2

## Contrato e compatibilidade

NAP é o identificador de um trunk no perfil de uma revisão. A revisão mantém a lista de trunks, grupos e perfis de mídia como referência. O editor lista somente ingressos para NAP Origem e somente egressos ou grupos válidos para o destino. Os objetos vêm da revisão carregada. A edição cria outra revisão pelo fluxo já existente.

O bloco opt-in `routing_v2.routes` agrupa as regras novas. Cada regra tem identificador estável, nome, descrição, estado, prioridade, início e fim UTC opcionais, direção comercial, ingresso, destino, mídia e política de failover. Para uma mesma NAP de ingresso, a migração precisa substituir explicitamente as regras legadas antes de ativar regras V2. Perfis históricos sem o bloco mantêm o compilador, a precedência e os bytes do artefato. O compilador continua a rejeitar o bloco até o primeiro incremento funcional estar completo.

O parser aceita até 256 rotas. Os campos são `id`, `name`, `description`, `enabled`, `priority`, `period`, `direction`, `inbound`, `target`, `media_profile`, `a`, `b` e, opcionalmente, `failover`. Em `target`, informe uma chave `trunk` ou `group`. Em `period`, `starts_at` e `ends_at` são UTC no formato `YYYY-MM-DDTHH:MM:SSZ`. O limite superior é `2038-01-19T03:14:07Z`, pois a pseudovariável numérica `$Ts` da versão fixada armazena o valor em um inteiro de 32 bits. O failover aceita `mode` igual a `inherit`, `disabled` ou `override`. A substituição exige um grupo com ordenação estática e valida tentativas e respostas.

Cada campo `a` e `b` tem `filter` e `manipulation`, com `source` e `kind` próprios. O exemplo de DDD no modo fácil usa `{"source":"normalized","kind":"length","minimum":8,"maximum":8}` no filtro B e `{"source":"normalized","kind":"affix","strip":0,"prepend":"11","append":""}` na manipulação B. O exemplo avançado usa `^[0-9]{8}$` e `/^([0-9]{8})$/11$1/`.

O compilador deve baixar ambos os formatos para as operações comuns de admissão, seleção de destino, criação de diálogo B2B, HMR e engajamento de mídia. O modo do editor é uma forma de exibir o contrato de numeração, sem escolher outro motor. Regras fáceis conservam seletores diretos de igualdade, prefixo e intervalo. A prévia ERE vem do mesmo objeto. Uma expressão avançada só pode ser editada como configuração fácil quando existir conversão semanticamente equivalente. Na ausência dessa conversão, o texto original permanece editável no modo avançado.

## Representações e transformação

Cada chamada mantém A e B originais, normalizados e de egresso. A vem do usuário de `From` e B do usuário da Request-URI. Digest recebe a URI original e precede qualquer alteração. O normalizador opcional do ingresso gera novas representações. Os filtros de A e B escolhem `original` ou `normalized` independentemente. Nas regras fáceis, comprimento conta os caracteres da representação escolhida, incluindo sinal ou separadores quando presentes.

Cada tentativa parte das representações de ingresso da mesma chamada. A regra de rota produz a base de egresso. Uma política de NAP de egresso declara se herda a base, substitui a operação da rota com fonte explícita ou compõe a operação sobre o resultado da rota. O resultado de uma tentativa anterior nunca alimenta a tentativa seguinte. Resultado vazio, fora do alfabeto ou acima do limite reprova a tentativa antes do envio. Add, strip e substituição não mudam a numeração usada para escolher a rota.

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

O editor usará as revisões imutáveis e o fluxo existente de criação, validação e comparação. A comparação informa o reinício exigido pelo artefato. A publicação ou rollback cria uma operação com HTTP 202. O console consulta o identificador até `applied`, `failed` ou `recovery_required` e apresenta a evidência do destino declarado. Erros devem incluir campo e mensagem compatíveis com o formulário. O histórico existente e os papéis da API permanecem aplicáveis.

O POST de rascunho preserva HTTP 422 e a mensagem `profile rejected by compiler`. Quando o compilador emite diagnóstico estruturado válido, a resposta inclui `diagnostics` com `field`, `code` e `message`. O protocolo limita a resposta a 4 KiB e oito itens, sem propagar stderr, configuração ou números discados. Em `102aff9`, o teste com PostgreSQL descartável, Node Agent por socket Unix e API autenticada confirmou 422 com campo para `routes` vazio, 422 genérico sem diagnóstico, ausência de rascunhos após as recusas e preservação do hash da revisão válida.

A regressão roda com `LUMINOR_LAB_DRAFT_DIAGNOSTICS=1 sh lab/verify-alpha-control-plane.sh <binários> <console> <migrações>` em um contêiner PostgreSQL 17 com Python e rede externa desativada. Monte `engines/opensips` em `/opt/luminor/sbc/lib/opensips`, somente leitura. O modo com diagnóstico e o modo padrão passaram em bancos descartáveis distintos.

## Checkpoint

O contrato de numeração, os metadados de rota e as substituições nativas têm prova local. Os testes do parser cobrem referências reais, janelas UTC adjacentes, ordenação independente do JSON, sobreposição, desativação e failover. A próxima integração precisa baixar as rotas completas para o compilador e comparar o simulador com INVITEs reais. API, editor e publicação V2 dependem dessa integração.
