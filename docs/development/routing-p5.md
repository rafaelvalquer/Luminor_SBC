# Roteamento por prefixo na P5

No perfil publicado pelo Node Agent, cada entrada de `routes` aceita um seletor `number` para número exato ou `prefix` para uma faixa. Ambos aceitam entre 1 e 20 dígitos ASCII. A seleção é feita no OpenSIPS por trunk de entrada. Uma rota exata tem precedência. Entre prefixos aplicáveis, vence o mais longo. O número completo recebido segue na URI de saída e o endereço, porta e transporte vêm do trunk configurado.

```json
[
  {"inbound":"pbx","outbound":"operadora-a","prefix":"55"},
  {"inbound":"pbx","outbound":"operadora-b","prefix":"5511"},
  {"inbound":"pbx","outbound":"operadora-a","number":"551130000001"}
]
```

Na VM Debian 13, adapte os IDs aos trunks da bancada e publique a revisão validada. Disque `551130000001`, `551130000002` e `552130000003` e confirme nos servidores SIPp as saídas A, B e A e o número completo em cada INVITE. Disque `441130000001` para verificar a ausência de rota e repita com uma origem fora da lista de entrada. Registre a resposta SIP e a ausência de INVITE de saída nos casos recusados.

## Prazo de estabelecimento no failover

O perfil gerenciado aceita o campo opcional `setup_timeout_seconds` na raiz,
com um inteiro positivo de 32 bits com sinal. Ele requer pelo menos uma rota com
retentativa efetiva e trunks UDP IPv4 estáticos em todas as rotas com failover.
A validação avalia a política efetiva de
retentativa das rotas legadas e V2. Por exemplo, `"setup_timeout_seconds": 3`
configura três segundos para o estabelecimento inicial com SDP.

O prazo nativo do B2BUA cobre a chamada desde a primeira tentativa. A retentativa
usa o tempo restante e depende das respostas configuradas na rota. A varredura
do B2BUA roda a cada segundo na sinalização com esse perfil. A latência observada
até a resposta final também depende do agendamento da engine. Rotas diretas e
INVITEs sem oferta inicial continuam com os temporizadores nativos.

Valide e publique a revisão com o par Debian W2 que declara a capacidade
`b2b-setup-retention-v1` e o Alpha com o compilador correspondente. O Node Agent
instalado usa o compilador desse Alpha. Volte à revisão anterior pelo rollback
gerenciado.
Antes de trocar para pacotes sem a capacidade, publique uma revisão sem o campo
e confirme a ativação. Se um deploy interrompido tiver backup com retenção, a
recuperação confere o par instalado antes de substituir o arquivo ativo. Em caso
de incompatibilidade, preserve o backup e reinstale o par compatível antes de
repetir a recuperação.

## Simulação local

Execute `python3 engines/opensips/compile-trunks.py perfil.json --simulate pbx 551130000002` usando o perfil da revisão. O JSON inclui o SHA-256 do perfil, o número de entrada, a rota selecionada e as rotas descartadas com seus motivos. `selected: null` indica ausência de rota. A simulação atual cobre a decisão após a identificação do trunk de entrada. O compilador e o simulador usam as mesmas regras e a mesma ordem de precedência.

Na VM Debian 13, repita a simulação para os quatro números do cenário e compare `selected.uri` com o Request-URI do INVITE capturado na saída. Compare `selected: null` com o 404 do número sem rota.

## Simular uma revisão pela API

Com `config:read`, envie `{"revision_id":12,"inbound":"pbx","number":"551130000002"}` a `POST /api/v1/routing/simulate`. A API carrega o perfil armazenado, executa a simulação pelo socket Unix do Node Agent e devolve a decisão com o ID da revisão. O resultado inclui os hashes do perfil e do artefato. Uma revisão inexistente retorna 404, divergência de hash retorna 409 e indisponibilidade do agente retorna 503. Após atualizar a API, instale também o Node Agent e o compilador da mesma versão.

## Manipulação do número de destino

Defina perfis reutilizáveis no objeto opcional `number_profiles`, por exemplo `{"nacional":{"strip":2,"prepend":"0"}}`. Adicione `"number_profile":"nacional"` à rota que deve usar o perfil. A seleção ainda usa o número recebido. Na rota selecionada, `strip` remove os primeiros dígitos e `prepend` acrescenta dígitos ao resultado, no usuário do Request-URI. Uma rota por prefixo deve preservar ao menos um dígito da entrada. Para números curtos ou especiais, configure uma rota exata sem perfil quando devam passar intactos.

### Remoção de separadores no ingresso

Declare `"ingress_number_normalization": {"pbx": {"remove_characters": "-.()"}}` no perfil de configuração. A chave identifica um trunk de ingresso. Escolha um subconjunto de hífen, ponto e parênteses, sem repetições. O usuário do Request-URI pode ter até 40 caracteres, começando por dígito ou parêntese de abertura. Após a remoção, devem restar de 1 a 20 dígitos ASCII. O SBC responde 400 nesse trunk se o usuário contiver caracteres fora do conjunto configurado ou resultar em um número inválido. [Separadores visuais na RFC 3966](https://www.rfc-editor.org/rfc/rfc3966.html#section-5.1.1)

O OpenSIPS verifica o trunk e a autenticação Digest antes de remover os separadores. A seleção, a tarifa e os prefixos das regras HMR usam os dígitos resultantes. Em seguida, o perfil numérico da rota pode transformar esses dígitos. O simulador e o console mostram o usuário recebido, os dígitos após a remoção e o usuário final de saída. Por exemplo, `(78)12.345` passa a `7812345` e pode sair como `345012` por uma regra de substituição por regex.

Em Debian 13.7, `lab/verify-p5-routing.sh` confirmou a equivalência entre captura e simulador em 33 chamadas. A regra HMR de `7100` foi aplicada também a `7-100` no INVITE e na resposta. Um trunk sem remoção configurada devolveu 404 para `7-100`, embora tivesse rota para `7100`. Letra no usuário, entrada só com separadores e mais de 20 dígitos receberam 400, sem INVITE de saída. Um perfil anterior sem normalização recompilou com o mesmo SHA-256 `7259e94d9fc4dcfaf66be3a95a3cce172a34f1b1ec25cb40c295a0a6c69925b8`.

No ensaio Digest, `lab/sipp/check-p1-digest.py --number '7-(000)'` confirmou o desafio 407 sem credencial e com credencial incorreta, sem encaminhamento. A credencial válida para o URI original encaminhou `7000` sem o cabeçalho `Proxy-Authorization`. O contêiner precisou do `auth.so` extraído do pacote `opensips-auth-modules` 3.6.10-1 após verificação do SHA-256 do índice APT. O log está em `/var/tmp/luminor-digest-visual-separators-fixed-20261201/result.log`, SHA-256 `745f34b8d57e185f7824c2bf78df5700305a74eaeb4639c3b42ef45a9d9dcb34`.

Na Lightsail Debian 13.8, a suíte passou com 33 chamadas, 200 pacotes PCMA íntegros por ponta, 32 decisões ponderadas e 28 rejeições de perfis. Os controles SIP 400, 403 e 404 ficaram sem INVITE de saída. Rota, interfaces, firewall, listeners, namespaces e estados das engines conferiram após a retomada do console. Os artefatos estão em `~/luminor-lab/p5-number-separators-20261201/`. O SHA-256 de `result/routes.txt` é `6bfc357f71be9d6357f06e8df3303a9041afc38fe305e71f375e7904baf15f7a`. O de `result/(78)12.345/call.pcap` é `6e28955de56b6355be41c632675309a79a995250f881e4ebba582e40e1b31ba3`.

### Normalização E.164 no ingresso

Para normalizar os números de um trunk brasileiro, configure a chave `e164` em `ingress_number_normalization`. No exemplo, `021` e `0021` são os prefixos que o trunk recebe. Configure esses campos de acordo com o contrato de discagem de cada trunk. `local_area_code` habilita a inferência de DDD para um fixo ou celular local. Cada um desses três campos é opcional. [ITU-T E.164](https://www.itu.int/rec/T-REC-E.164-202602-I/en) · [Plano de numeração da Anatel](https://informacoes.anatel.gov.br/legislacao/resolucoes/2022/1641-resolucao-749) · [Códigos DDD em uso](https://www.gov.br/mcom/pt-br/noticias/2026/agosto/saiba-a-importancia-da-discagem-direta-a-distancia-ddd)

```json
{
  "ingress_number_normalization": {
    "pbx": {
      "remove_characters": "-.()",
      "e164": {
        "country": "BR",
        "local_area_code": "11",
        "national_prefix": "021",
        "international_prefix": "0021"
      }
    }
  }
}
```

A política valida a forma de fixos e celulares brasileiros e o DDD. Números internacionais com `+` ou com o prefixo configurado são normalizados pelo formato, com até 15 dígitos. A validação internacional verifica a estrutura e deixa a confirmação de atribuição fora do SBC. São preservados códigos curtos iniciados por 1 a 9, com até sete dígitos, e serviços `0300`, `0303`, `0500`, `0800` e `0900` com o comprimento correspondente. Formatos fora da política recebem SIP 400. [Tabela de códigos não geográficos da Anatel](https://www.gov.br/anatel/pt-br/regulado/numeracao/tabela-servico-telefonico-fixo-comutado-codigos-nao-geograficos-cng)

As rotas e tarifas usam apenas os dígitos canônicos. Para números internacionais, o Request-URI de saída inclui `+` quando a rota não tem um perfil numérico próprio. Se a rota define `number_profile`, esse perfil controla a saída sobre os dígitos canônicos. O simulador expõe o número recebido, a forma E.164 quando disponível e o usuário que será encaminhado. A autenticação usa o URI original antes da normalização.

Em 01/12/2026, `lab/verify-p5-e164.sh` passou no contêiner Debian 13.7 e na Lightsail Debian 13.8 com OpenSIPS 3.6.10-1 e SIPp 3.7.3. As 11 chamadas tiveram 200 pacotes PCMA íntegros por ponta. O simulador coincidiu com cada INVITE de saída, inclusive para `(11)3245-1234 → +551132451234`, `0021442079460958 → +442079460958` e os serviços preservados 190, 0800 e 0300. Os controles de DDD inválido, prefixo incompleto e mais de 15 dígitos retornaram SIP 400 sem INVITE de saída. A Lightsail retomou o console com HTTP 200 e preservou rota, interfaces, firewall e listeners.

Na VM, os registros estão em `~/luminor-lab/p5-e164-20261201/`. O SHA-256 de `result/routes.txt` é `8604370b8ee25fbd66f4e43e36822796c3e9a43c338ea826926a639f088a75b1` e o de `result/(11)3245-1234/call.pcap` é `80ffeafd387f580a6414abec50a5f3a6177086ae5dea48aade639b9d02b4b8f6`. O perfil anterior com remoção de separadores recompilou com o mesmo SHA-256 `e9b018d066a63ba5d6b1cebabe41a0a795571356b70200277e08c113c6fd4929`.

A suíte anterior com 33 chamadas também passou no contêiner, com evidências em `/var/tmp/luminor-p5-e164-regression-20261201`. Os testes Go e os três testes Playwright passaram.

No contêiner, `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_FAILOVER_URI_PARAMS=1 LUMINOR_LAB_FAILOVER_E164=1` com os módulos lab26 confirmou `+551132451234` no primário e no alternativo após 503. Os parâmetros de URI foram preservados, houve áudio bidirecional e a lista NG ficou vazia após o encerramento. A captura em `/var/tmp/luminor-p5-e164-failover-20261201/call/call.pcap` tem SHA-256 `5d690f10901d8dd39f7d3c53b82183a16a1e944ae7394ff25450eaab22bc96c3`.

### Substituição por regex

Em `number_profiles`, declare `"reordena": {"regex_replace": {"pattern": "^78([0-9]{2})([0-9]{3,4})$", "replacement": "$20$1"}}` e referencie o perfil na rota. O padrão usa `^` e `$`, dígitos ASCII, classes `[0-9]` e capturas sem aninhamento. Classes aceitam contagem exata `{n}` ou intervalo `{m,n}`. O padrão admite até nove capturas e um elemento de comprimento variável, para que as posições dos grupos sejam determinísticas no OpenSIPS e em Python. A entrada e a saída têm no máximo 20 dígitos.

A substituição admite dígitos literais e referências `$1` a `$9`. No exemplo, `$20` é o grupo 2 seguido do dígito literal `0`. Assim `7812345` sai como `345012` e `78123456` sai como `3456012`. Sem correspondência, o número permanece intacto. A regra atua no usuário do Request-URI depois da seleção da rota. O simulador e o console exibem a expressão, a substituição e o resultado.

O ensaio de failover em contêiner Debian 13.7 com OpenSIPS 3.6.10 e módulos lab26 usou `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_FAILOVER_URI_PARAMS=1 LUMINOR_LAB_FAILOVER_REGEX_REPLACE=1`. O primário respondeu 503 e o INVITE ao alternativo preservou `5500`, a mesma numeração prevista pelo simulador e capturada na primeira tentativa. Houve 200 PCMA íntegros em cada ponta e a lista NG ficou vazia no encerramento. A captura está em `/var/tmp/luminor-p5-regex-failover-lab26-20261201/call/call.pcap`, SHA-256 `c05517bbf51bdc7253f5ab9e2c4fdc5834eff1306043a189c81431f00b9cc0b3`.

Em 01/12/2026, a suíte `lab/verify-p5-routing.sh` passou em contêiner Debian 13.7, com evidências em `/var/tmp/luminor-p5-regex-replace-20261201`. Entre os 30 casos, as capturas confirmaram as duas larguras de grupo, a preservação de `781234` sem correspondência e a reescrita de uma rota exata `7898765 → 765098`. A configuração do perfil anterior foi comparada byte a byte e manteve o SHA-256 `1f40433ac8aabfe6ddd8c09e7d73c5aa02cad6b6bdf38692b6747066162fe5a8`.

Na Lightsail Debian 13.8, OpenSIPS 3.6.10-1 e SIPp 3.7.3, a mesma suíte confirmou 30 chamadas, 200 pacotes PCMA íntegros por ponta, 32 decisões ponderadas e 26 rejeições de perfis. O console retomou com HTTP 200 sob a trava da fila. Rota padrão, interfaces, firewall, listeners, namespaces e estados das engines conferiram após a retomada. Os registros estão em `~/luminor-lab/p5-regex-replace-20261201/`. `result/routes.txt` tem SHA-256 `647e801dbe3ad712dc0206cfb094ec0ad10e65068472561409ada82d0981b764`, e `result/7812345/call.pcap` tem SHA-256 `8a4b67f7ae8f8044914a8576305fa5fa2b665ae5172dc20930956737246b9b16`.

### Substituição de prefixo

Declare `"troca-nacional": {"replace_prefix": {"from": "771", "to": "55"}}` em `number_profiles` e referencie o perfil na rota. `from` aceita de 1 a 20 dígitos ASCII e `to` de 1 a 12. Cada perfil define `replace_prefix` ou o par `strip` e `prepend`.

A seleção de rota, tarifa e membro usa o número recebido. A substituição atua no usuário do Request-URI depois da seleção e preserva os dígitos que vêm após o prefixo. Com o perfil do exemplo, `771234` sai como `55234`, `771` sai como `55` e `77234` mantém os dígitos recebidos. O simulador retorna `original_number`, `normalized_number`, a regra em `selected.manipulation.replace_prefix` e o resultado da condição em `selected.manipulation.applied`.

Em 01/12/2026, `lab/verify-p5-routing.sh` conferiu 26 chamadas e 200 pacotes PCMA íntegros por ponta em cada uma, em contêiner Debian 13.7 e na Lightsail Debian 13.8. A matriz incluiu quatro casos de substituição, 32 decisões ponderadas e 21 rejeições de perfis. A captura confirmou também `77111 → 5511` em rota exata. O perfil de regressão anterior manteve o SHA-256 compilado `262b6ef51b7ea47efcd3e5a95761c820652aedb1c917daf5657d5cfafebb25a8`.

Na Lightsail, `~/luminor-lab/p5-replace-prefix-20261201/suite.log` registra as chamadas. O arquivo `result/routes.txt` tem SHA-256 `68fd1059b10cc70824e95f353a3ec1d055b8e2f7074af474b3bb744927c5116a`. A primeira comparação de listeners ocorreu enquanto a API ainda subia. Após HTTP 200, os listeners conferiram com os anteriores à suíte, assim como rota padrão, interfaces, firewall, namespaces e estados das engines.

No contêiner, `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_FAILOVER_URI_PARAMS=1 LUMINOR_LAB_FAILOVER_REPLACE_PREFIX=1` com os módulos lab26 confirmou `7000 → 5500` no simulador e nos INVITEs ao primário e ao alternativo após 503. Os parâmetros de URI foram preservados, o RTP ficou ancorado e a lista NG ficou vazia no encerramento. O módulo de distribuição recusou a chamada a `rtp_relay_engage` na rota B2B durante a validação do arquivo. A captura com os módulos lab26 está em `/var/tmp/luminor-p5-replace-prefix-failover-lab26-20261201/call/call.pcap`, com SHA-256 `d7bb137c3eaf87427b8faea5b11c9349838f5f653c2ad9733607318207659b67`.

### Seletores por comprimento e strip integral

Em `number_profiles`, declare `"strip-ddi": {"strip": 2, "prepend": ""}`. Em uma rota, combine `"prefix": "55"`, `"number_length": 12` e `"number_profile": "strip-ddi"`. Com essa configuração, a seleção verifica os 12 dígitos antes de remover o prefixo inteiro, e `551132451234` sai como `1132451234`.

Uma rota equivalente pode declarar `"number_regex": "^55[0-9]{10}$"` em vez de `prefix` e `number_length`. O padrão admite dígitos literais opcionais e uma contagem fixa de dígitos ASCII, com até 20 dígitos no total. O compilador rejeita seletores equivalentes duplicados no mesmo ingresso.

O contêiner Debian 13 e a Lightsail confirmaram `551132451234 → 1132451234`, o fallback genérico para `55113245123` e `541132451234 → 1132451234` pelo seletor `^54[0-9]{10}$`. Os três INVITEs de saída coincidiram com o simulador e tiveram 200 pacotes PCMA íntegros por ponta. Os controles recusaram comprimento menor que o prefixo, regex com repetição de grupo, duplicação e strip que deixaria o número vazio. Também passaram as regressões de rota exata, prefixo mais longo, LCR, tarifas, weighted, HMR e ACL. A validação da regex de comprimento puro foi estática.

| Captura em `~/luminor-lab/evidence/alpha-length-routing/` | SHA-256 |
| --- | --- |
| `551132451234/call.pcap` | `6275cf64f1810c94f9abc1555c8fd9ad7448277c3caa0c82a0bbfbbede3438e6` |
| `55113245123/call.pcap` | `6129c24ec8ad47fa749272bf6c7f981d3a012491039c3bbdf53411f83c5bae8c` |
| `541132451234/call.pcap` | `e7ce083b6218120ab376ff91adcb5b2ad9c6998f52ef1571f9ecb8ee85ecc136` |

Na VM Debian 13, vincule `nacional` à rota de prefixo `5511`. Simule `551130000002` e confira `01130000002` no resultado e no INVITE de saída. Verifique também a rota exata sem perfil e a rejeição de um perfil que remova todos os dígitos sem substituição. A transformação de substring segue a sintaxe do [manual do OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/script-tran/#ssubstroffsetlength).

### Prefixo com comprimento mínimo ou máximo

Combine `"prefix": "56"` com `"min_number_length": 5` e `"max_number_length": 9` para aceitar de 5 a 9 dígitos no total. Os dois limites são inclusivos. Com apenas um deles, o mínimo padrão é o comprimento do prefixo e o máximo padrão é 20. Os limites são avaliados antes da manipulação de dígitos e são exclusivos de `prefix`. Use `number_length` para um comprimento exato ou os limites para um intervalo.

Uma rota exata tem precedência. Em seguida vale o prefixo literal mais longo. Para o mesmo prefixo, critérios explícitos de comprimento precedem a rota genérica, e o intervalo mais estreito vence. Se dois intervalos sobrepostos tiverem a mesma largura, vence o maior limite inferior. A ordem das entradas no perfil pode variar sem alterar a decisão. O simulador mostra os limites declarados e usa `number_length_mismatch` quando o prefixo coincide e o comprimento fica fora do intervalo.

Seletores de comprimento fixo para o mesmo prefixo permanecem em ordem crescente na configuração compilada. Isso preserva o SHA-256 das revisões existentes com seletores disjuntos. A comparação byte a byte entre `c03acad` e `544b2a4` confirmou o hash `8c1249209ac85cce82d3d1f1a85359326baf950500148de0679457c9352f0cb5` para o perfil de compatibilidade com prefixo e regex em dois comprimentos fixos.

Execute `bash lab/verify-p5-routing.sh /var/tmp/luminor-p5-routing-local` em um contêiner Debian de testes com as engines, SIPp e captura já disponíveis. A suíte cria um namespace de rede, compara os INVITEs de saída com as decisões do simulador e repete as simulações com a lista de rotas invertida.

Em 01/12/2026, Debian 13.7, OpenSIPS 3.6.10, RTPengine 12.5.1.31-1 e SIPp 3.7.3 confirmaram 22 chamadas, incluindo 11 novos casos, e 200 pacotes PCMA íntegros por ponta em cada chamada. O simulador concordou com a captura e preservou as decisões após a inversão da lista. A suíte também conferiu 32 INVITEs da regressão weighted, 18 rejeições de perfis e respostas 403 e 404 sem INVITE de saída. As evidências estão em `/var/tmp/luminor-p5-length-bounds-20261201-r3` no contêiner `luminor-sbc-lab-tests-20261129`.

| Artefato | SHA-256 |
| --- | --- |
| `routes.txt` | `e506f516c0e07c15103f722d764a91adfffbb82d312d0a488febdaa5489e9fd6` |
| `56234/call.pcap` | `b84a09cfc48478b7f161f6b858a765b51f03b4380e1e03a940a3187e372ddef7` |
| `5623456/call.pcap` | `761d2675820b2a6231f560888dcdf3d8fb69204e0e2a7c42a640f9b67ae46c4c` |
| `5623456789/call.pcap` | `79c6447686281f8321e1cc44c005f034e9ff2c2ab1203f381125c2511636667e` |

Na Lightsail Debian 13.8, OpenSIPS 3.6.10-1, RTPengine 12.5.1.31-1 e SIPp 3.7.3, a suíte repetiu 22 chamadas com 200 pacotes PCMA por ponta, 32 decisões ponderadas e 18 rejeições de perfis. A configuração exercitada teve SHA-256 `262b6ef51b7ea47efcd3e5a95761c820652aedb1c917daf5657d5cfafebb25a8`, idêntico ao da compilação final `544b2a4`. O registro está em `~/luminor-lab/p5-length-239788e-r3/suite.log`. O arquivo `result/routes.txt` tem SHA-256 `c7d35f6561a56821c0965f470a289bd6f39ccd94bae52080dd8f4928bf14530a`. Rota padrão, interfaces, regras de firewall, listeners e estados das engines conferiram após a suíte. O console retomou com HTTP 200.

## Manipulação de cabeçalhos no INVITE inicial

Uma regra pode declarar `match_value` para exigir igualdade literal e sensível a maiúsculas com o valor da primeira ocorrência do cabeçalho de extensão. A condição é avaliada junto com o tronco e o prefixo. A primeira regra aplicável por prioridade continua prevalecendo. O simulador usa a mesma condição.

Em 29/11/2026, a regressão em `/var/tmp/luminor-p5-hmr-condition.PnVvoi/run/` confirmou que uma regra de prioridade maior com valor diferente foi ignorada e a regra seguinte substituiu `X-Lab-Class: original` por `verified`. A prévia coincidiu com o INVITE capturado.

Use `header_rules` no perfil de configuração. As regras de requisição de saída usam o trunk de entrada e o prefixo do número original. Para cada cabeçalho, vence a regra habilitada de menor prioridade numérica, com desempate pelo nome. O prefixo vazio corresponde a qualquer número roteado.

```json
{
  "header_rules": [
    {"name":"classificar","priority":10,"direction":"outbound","message":"request","method":"INVITE",
     "inbound":"pbx","prefix":"55","header":"X-Tariff-Class","operation":"replace",
     "value":"national","enabled":true}
  ]
}
```

`add` insere um cabeçalho ausente e preserva um valor existente. `replace` grava o valor configurado, e `remove` usa `value` vazio. Os nomes são tratados sem distinção de maiúsculas e minúsculas. As regras aceitam somente cabeçalhos de extensão `X-*` fora da faixa reservada `X-Luminor-*`, com valores literais de até 128 caracteres do conjunto aceito pelo compilador. Um INVITE inicial fora da condição tem os cabeçalhos gerenciados removidos. O cadastro também inclui os nomes gerenciados na lista de passagem do B2BUA para outros eventos de diálogo, que nesta etapa seguem o comportamento nativo do OpenSIPS. [Parâmetro custom_headers do OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/modules/b2b_logic/#custom_headers-str)

No ensaio SIPp, o INVITE de `7100` recebeu `X-Lab-Marker: SBC`, manteve `X-Lab-Trace: caller`, substituiu `X-Lab-Class` por `verified` e removeu `X-Lab-Private`. A regra desabilitada e a de menor precedência ficaram sem efeito. O INVITE de `712345` saiu sem os cabeçalhos gerenciados. Alteração de Call-ID e quebra de linha em valor foram recusadas na compilação. Os PCAPs e o relatório `hmr.txt` ficam em `/var/tmp/luminor-p5-hmr.8hxnxS/run/` na VM.

### Prévia de uma mensagem SIP

Salve o INVITE inicial em um arquivo UTF-8 e execute `python3 engines/opensips/compile-trunks.py perfil.json --simulate-headers pbx invite.sip`. A saída JSON contém `original`, `result`, as listas `added`, `removed` e `changed`, e os hashes do perfil e do artefato. A prévia mostra a alteração dos cabeçalhos no INVITE recebido antes de o B2BUA gerar a nova perna. O corpo e os campos estruturais são preservados. Erros de validação aparecem em `errors`, com código de saída 1.

Na VM Debian 13, a prévia usou as mensagens de entrada extraídas do PCAP. Os cabeçalhos de extensão do resultado coincidiram com os INVITEs de saída de `7100` e `712345`. A comparação da mensagem original com a prévia confirmou a preservação do corpo e dos campos estruturais. O simulador recusou uma resposta SIP usada como entrada. O conjunto `hmr-preview.json`, `hmr.txt` e as capturas está em `/var/tmp/luminor-p5-hmr-preview.7xiMwN/run/` na VM.

Com `config:read`, envie `revision_id`, `inbound` e `message` a `POST /api/v1/routing/simulate-headers`. O campo `message` contém o INVITE inicial em UTF-8, até 65535 bytes. A resposta vincula `decision` ao ID da revisão e aos SHA-256 do perfil e do artefato. Um INVITE inválido retorna 422 com `errors`. Um pedido fora dos limites retorna 400. A resposta usa `Cache-Control: no-store` e a simulação preserva a configuração ativa.

Na VM Debian 13 isolada, o operador recebeu a prévia com o cabeçalho adicionado, a mensagem original e os dois hashes. Foram confirmados 400 para mensagem acima do limite, 403 para viewer, 404 para revisão inexistente, 409 para artefato divergente, 422 com detalhes para mensagem inválida e 503 após encerrar o Node Agent. O hash ativo permaneceu igual. Os códigos e resultados de regressão estão em `/var/tmp/luminor-p5-hmr-api.WW0cWi/run/http-results.txt` na VM.

## Grupos de rota e custo estático

Defina `route_groups` no perfil e use `route_group` no lugar de `outbound` nas rotas correspondentes. Cada membro deve apontar para um trunk de saída com o mesmo transporte da origem. Custos são números inteiros em milionésimos da moeda por minuto. Em `least_cost`, vence o menor custo, depois a menor prioridade numérica e, em caso de empate, o ID do trunk. Em `priority`, a menor prioridade vence, com desempate pelo ID.

```json
{
  "route_groups": {
    "nacional": {
      "strategy": "least_cost",
      "currency": "BRL",
      "members": [
        {"trunk":"operadora-a","priority":10,"cost_micros_per_minute":250000},
        {"trunk":"operadora-b","priority":20,"cost_micros_per_minute":180000}
      ]
    }
  }
}
```

Na VM Debian 13, associe o grupo à rota e confirme `operadora-b` na simulação e no INVITE de saída. Troque a estratégia para `priority` em outra revisão e confirme `operadora-a`. O OpenSIPS usa a primeira escolha compilada. A lista de alternativas na simulação mostra a ordem de preferência, e a execução de failover ainda está pendente.

## Tarifas por prefixo e vigência

Cada membro de um grupo `least_cost` pode incluir uma lista `tariffs`. A tarifa usa a moeda do grupo, valores inteiros em milionésimos por minuto e uma janela UTC com início inclusivo e fim exclusivo. O exemplo a seguir substitui o custo base do membro para números que começam com `5511` durante a janela configurada.

```json
{"prefix":"5511","valid_from":"2026-01-01T00:00:00Z","valid_until":"2027-01-01T00:00:00Z","cost_micros_per_minute":120000}
```

Entre tarifas vigentes de um membro, vence o prefixo mais longo do número recebido. Quando nenhuma se aplica, vale o custo base do membro. Janelas sobrepostas para o mesmo membro e prefixo são recusadas. O OpenSIPS calcula a ordem localmente com a hora do INVITE e só depois aplica a reescrita de número. [Variável de tempo do OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/script-corevar/#current-unix-time-stamp-in-seconds-ts)

Para simular a mesma revisão em outra data, passe `--at 2026-06-01T00:00:00Z` ao compilador ou envie o campo opcional `at` no JSON de `POST /api/v1/routing/simulate`. A data da simulação preserva o hash do artefato compilado. Sem `at`, o simulador usa a hora atual.

Na VM Debian 13, `7522` escolheu o trunk com a tarifa vigente de prefixo `75`. Para `7512`, o prefixo mais específico `751` elevou o custo desse trunk e a chamada seguiu pelo outro. As duas chamadas tiveram áudio PCMA bidirecional. A simulação conferiu o início inclusivo, o fim exclusivo e o retorno ao custo base. O compilador recusou janelas sobrepostas. Pela API, a simulação de `7800` mudou de trunk no fim da vigência e preservou o hash do artefato. Uma data fora do formato retornou 400. Os relatórios estão em `/var/tmp/luminor-p5-tariffs.68PSZG/run/` e `/var/tmp/luminor-p5-tariff-api.913jU5/run/` na VM.

### Importação CSV e histórico

Envie `tariff_csv` como uma string UTF-8 de até 64 KiB na mesma solicitação JSON de `POST /api/v1/config/drafts` que contém `description` e `profile`. O cabeçalho precisa seguir a ordem abaixo. O grupo `least_cost` e o trunk de saída já devem estar no perfil enviado.

```csv
route_group,trunk,prefix,valid_from,valid_until,cost_micros_per_minute
nacional,operadora-a,5511,2026-01-01T00:00:00Z,2027-01-01T00:00:00Z,120000
```

A importação acrescenta tarifas às entradas do perfil, valida o conjunto e grava uma nova revisão somente se a compilação passar. Para substituir uma tarifa, retire a linha antiga do perfil enviado e inclua a nova. Consulte `GET /api/v1/config/versions/{id}` para recuperar as tarifas de uma revisão. A auditoria da criação identifica o autor e a revisão. A publicação segue o fluxo de validação e autorização da P4.

Na VM Debian 13, o CSV válido criou uma revisão cuja tarifa apareceu no perfil persistido e alterou a decisão simulada no limite de vigência. Cabeçalho inválido, CSV vazio, membro desconhecido, tarifa duplicada e custo fracionário retornaram 422 sem criar rascunho. Uma revisão posterior com custo alterado preservou o registro anterior. A regressão e `go test ./...` passaram. Evidências em `/var/tmp/luminor-p5-tariff-csv.ZQmtEq/run/` na VM.

### Equivalência com tráfego SIP

Execute `sudo bash lab/verify-p5-routing.sh NOVO_DIRETORIO` na VM Debian 13 com OpenSIPS, RTPengine, SIPp, FFmpeg, tcpdump e tshark. O ensaio usa um namespace novo, com apenas loopback e sem rota padrão. Em 29/11/2026, a rota exata 7100 venceu os prefixos concorrentes, 712345 usou 71 e 765432 usou 7. Os três Request-URIs de saída preservaram os dígitos e corresponderam à simulação, cujo SHA-256 coincidiu com a configuração compilada. Cada chamada confirmou PCMA bidirecional. Origem fora da lista e número sem rota retornaram 403 e 404, sem INVITE de saída. A simulação de 8999 retornou sem destino.

Os JSONs, capturas, `routes.txt` e relatórios de mídia ficam em `/var/tmp/luminor-p5-routing.4yIRSF/run/` na VM.

### Balanceamento ponderado

Use `strategy: "weighted"` e configure `weight` entre 1 e 1000 em cada membro. O peso padrão é 1. O OpenSIPS ordena os membros por ID e usa uma faixa proporcional ao peso de cada membro para escolher um destino a partir do Call-ID de entrada. O balanceamento ocorre localmente por chamada. [Transformações do OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/script-tran/)

Para reproduzir uma decisão, informe o Call-ID original em `--call-id` no compilador ou em `call_id` no JSON da API de simulação. Sem Call-ID, o simulador usa trunk de entrada e número como chave de exemplo e identifica essa escolha em `balance.key_source`.

Na VM Debian 13 isolada, todos os 32 INVITEs alcançaram o trunk previsto pela simulação. Com pesos 1 e 3, o conjunto de Call-IDs do teste distribuiu oito chamadas para `operator_a` e 24 para `operator_b`. O peso zero foi recusado. A API repetiu a decisão para o mesmo Call-ID e recusou um identificador com espaços. A regressão de roteamento e áudio também passou. Resultados em `/var/tmp/luminor-p5-weighted.pLhWoO/run/weighted.txt` e `/var/tmp/luminor-p5-weighted-api.Lt2aiH/run/http-results.txt` na VM.

### Manipulação de números e grupos de rota

No mesmo ensaio, o perfil `national` removeu dois dígitos de 720123 e acrescentou 55. A simulação e o INVITE capturado usaram `sip:550123@192.168.56.31:5060`, no trunk de menor custo, apesar de sua prioridade numérica superior. A rota 7300 escolheu o trunk de menor prioridade numérica, apesar do custo maior. A rota 7400 desempatou pelo ID do trunk, mesmo com o vencedor listado por último. As rotas exatas preservaram os números. As seis chamadas do ensaio passaram com áudio PCMA bidirecional. O compilador recusou perfil numérico ausente, número de saída vazio e membro de grupo com transporte incompatível. Os logs, JSONs e PCAPs estão em `/var/tmp/luminor-p5-groups.WYnPvn/run/` na VM.

### Ensaio isolado de failover

O ensaio `sudo bash lab/verify-p5-failover.sh NOVO_DIRETORIO` gera uma configuração descartável para verificar o retry B2BUA. Informe `LUMINOR_LAB_MODULE_DIR` com um diretório contendo os módulos Luminor e os demais módulos da mesma versão do OpenSIPS para reproduzir a combinação implantada. O ensaio começa em um namespace novo com apenas loopback e sem rota padrão.

No OpenSIPS 3.6.10, o cenário `top hiding` tratou o 503 internamente. Um cenário B2BUA explícito executou `b2b_bridge_retry`, encaminhou um INVITE ao trunk alternativo e completou ACK e BYE. Os módulos Luminor registraram `rtp_relay_b2b_tm_req: unknown session`. A captura mostrou 200 pacotes por direção diretamente entre os endpoints. O ensaio terminou com código 1 e a configuração experimental ficou restrita ao laboratório.

Os relatórios `attempts.tsv`, `direct-media.tsv`, `call-results.txt`, o journal local da engine e o PCAP com hash estão em `/var/tmp/luminor-p5-failover-evidence.R2nXRg/run/` na VM. Para avançar, a nova tentativa precisa reservar mídia no RTPengine e recusar a chamada se a ancoragem falhar.

O patch `3.6.10-anchor-b2b-retry.patch` permite preparar o novo branch na `local_route`, antes da transmissão do INVITE, e impede o envio se faltar uma sessão RTP. Com os módulos extraídos de `luminor-sbc-opensips-modules_0.1.0-lab2_amd64.deb`, execute o ensaio com `LUMINOR_LAB_REANCHOR=1`. Os hashes do pacote e dos módulos conferiram. A nova tentativa concluiu INVITE, ACK e BYE, com 200 pacotes PCMA por sentido pelo relay, zero pacotes diretos e zero sessões após BYE. A regressão de admissão da P2 também passou, com 503 na segunda tentativa e áudio da chamada existente preservado. As evidências estão em `/var/tmp/luminor-p5-reanchor-package.ljiWef/` na VM.

O primeiro teste com a preparação de mídia desabilitada bloqueou o INVITE alternativo, mas deixou o chamador sem resposta SIP final antes do CANCEL. O patch `3.6.10-preserve-b2b-failure-reply.patch` mantém a perna primária disponível até conseguir enviar a tentativa alternativa, permitindo ao tratador B2BUA encaminhar a resposta original se o envio falhar.

Com o pacote candidato `0.1.0-lab3`, `LUMINOR_LAB_EXPECT_BLOCK=1` confirmou o 503 final e o ACK do chamador, sem INVITE alternativo. `LUMINOR_LAB_REANCHOR=1` confirmou novamente a chamada pelo trunk alternativo, o áudio através do SBC e a liberação da sessão. O pacote e os três módulos passaram na conferência de hashes. O inicializador validou a configuração com os três módulos e retornou 69 com o pacote de dois módulos. A regressão de admissão SIP preservou a chamada existente e recusou a segunda com 503. Os PCAPs e os relatórios estão em `/var/tmp/luminor-p5-final-reply.LrWUSf/` na VM.

### Política de failover por grupo

Acrescente `"failover":{"retries":1,"responses":[503]}` ao grupo com ordem estática por prioridade ou custo. O número de tentativas adicionais precisa caber no número de trunks alternativos. Os códigos configuráveis são 408, 500, 502, 503 e 504. A nova tentativa ocorre durante o estabelecimento e cessa após a primeira resposta acima de 100 que não aciona um retry. O compilador exige a política RTP padrão para essas rotas, e o OpenSIPS usa os módulos Luminor atualizados para preparar a mídia de cada nova perna.

`LUMINOR_LAB_COMPILED=1` executa o ensaio com o perfil compilado. O cenário UDP com 503 roteou para o alternativo com áudio bidirecional. Um 486 fora da política chegou ao chamador sem segundo INVITE. Com `LUMINOR_LAB_FAILOVER_RETRIES=2`, dois 503 consecutivos acionaram os trunks na ordem da simulação e a terceira perna completou a chamada com áudio. As capturas e simulações estão em `/var/tmp/luminor-p5-failover-policy.liz9c3/` e `/var/tmp/luminor-p5-failover-two.qaLEmB/` na VM. Permanecem por validar os demais códigos, timeout de transporte, outros transportes e perfis de mídia.

Com `LUMINOR_LAB_FAILOVER_EXHAUST=1`, o último alternativo também retornou 503. O chamador recebeu 503 final e confirmou com ACK, sem uma tentativa adicional. Com `LUMINOR_LAB_FAILOVER_EARLY=1`, o chamador recebeu 180 seguido de 503, sem INVITE alternativo. Os relatórios estão em `/var/tmp/luminor-p5-failover-exhaust.q9m4h0/exhaust/` e `/var/tmp/luminor-p5-failover-early.1JvjZ8/run/`. O compilador também recusou excesso de tentativas, 486 na lista de retry, códigos duplicados e failover em grupo ponderado. A regressão de roteamento e HMR passou em `/var/tmp/luminor-p5-failover-regression.OAsNrv/`.

Com `LUMINOR_LAB_FAILOVER_CANCEL=1`, o chamador enviou CANCEL após o INVITE alternativo sair com SDP ancorado. O OpenSIPS encaminhou o CANCEL e devolveu 200 para CANCEL e 487 para INVITE. Na primeira execução, o RTPengine manteve a sessão porque o comando de remoção usava identificadores da perna SIP em vez dos identificadores da oferta do relay. O pacote candidato `0.1.0-lab4` corrige essa associação. Na repetição, o log confirmou a remoção do branch, a listagem ficou vazia e nenhum pacote passou diretamente entre os endpoints. O teste com dois retries também preservou as duas direções do áudio. As evidências estão em `/var/tmp/luminor-p5-cancel-package.DrJU43/` na VM.

Com `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_SIP_TRANSPORT=tcp`, os ensaios confirmaram um e dois retries TCP. O PCAP registrou o INVITE de entrada e os INVITEs para o primário e para os alternativos por TCP. O áudio PCMA atravessou o SBC por RTP/UDP, com 200 pacotes por sentido e nenhum pacote direto. A sessão foi liberada após BYE. A regressão UDP também passou. Evidências em `/var/tmp/luminor-p5-failover-tcp.5VGJ77/` e `/var/tmp/luminor-p5-failover-transports.WtZC6Z/`.

### Timeout do tronco primário UDP

Em 29/11/2026, o cenário com "LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_FAILOVER_SILENT=1" passou na VM Debian 13 com OpenSIPS 3.6.10 e os módulos candidatos da P5. O primário recebeu o INVITE e permaneceu em silêncio. O PCAP confirmou o INVITE ao alternativo após o timeout, com "fr_timeout" de 2 segundos configurado apenas no laboratório. Os WAVs reconstruídos registraram 4,00 s por sentido, com 880 Hz no UAC e 440 Hz no UAS em 20 de 20 janelas. Cada sentido recebeu 200 pacotes, sem duplicatas ou amostras faltantes. Após o BYE, o RTPengine ficou sem sessões. Evidências na VM em /var/tmp/luminor-p5-failover-timeout.j5THg9/run/.


### Failover com TLS mútuo

Em 29/11/2026, o laboratório Debian 13 executou `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_SIP_TRANSPORT=tls` com um e dois retries. Os endpoints Python do laboratório autenticaram os certificados em TLS 1.3 e encaminharam SIP ao SIPp por TCP no mesmo namespace. O SIPp 3.7.3 tentou enviar o INVITE diretamente por TLS 1.2 e 1.3, mas abortou com EAGAIN antes da sinalização. Os endpoints Python permitiram testar o OpenSIPS com TLS mútuo nas pernas de entrada e saída.

Os traces SIPp registraram 503 do primário e do alternativo intermediário quando configurado. O PCAP registrou os handshakes TLS na ordem prevista. O alternativo final completou o diálogo com Call-ID B2B distinto. Cada sentido recebeu 200 pacotes PCMA ancorados com 4 s de áudio, sem duplicatas ou amostras faltantes. A inspeção após o BYE encontrou zero sessões residuais.

Evidências na VM em `/var/tmp/luminor-p5-failover-tls.esRxDB/run/` e `/var/tmp/luminor-p5-tls-regression.STxShC/`. O segundo diretório inclui as regressões TCP da P5 e TLS da P1.


### Perfil de mídia com failover RTP

O compilador aceita perfis RTP em grupos com failover. O OpenSIPS guarda no contexto B2BUA os tipos de mídia e as opções do RTPengine e os reaplica antes de ancorar cada perna alternativa. O candidato RTP com SDES na saída exigia TLS em todas as pernas. O compilador bloqueia SDES com failover após a reprodução de uma resposta incompatível aceita.

Em 29/11/2026, `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_FAILOVER_MEDIA=1` passou na VM Debian 13 com um e dois retries. O PCAP mostrou PCMA, G.722 e telephone-event na entrada e somente PCMA em todos os INVITEs de saída. Cada chamada teve 200 pacotes por sentido, quatro segundos de áudio verificado em cada ponta e nenhuma sessão residual após o BYE. Capturas, áudios e ofertas em `/var/tmp/luminor-p5-media-regression.tXOnfC/` na VM.


### Failover RTP para SDES

Em 29/11/2026, a primeira execução mostrou RTP/AVP na oferta do primário e do alternativo configurados com SDES. A aplicação do perfil no OpenSIPS passou a configurar a perna inicial e as alternativas na rota local, onde a perspectiva dos atributos de mídia é invertida.

No ensaio do candidato na VM Debian 13, foi utilizado o pacote de laboratório `python3-pylibsrtp` e o verificador `lab/verify-p5-failover.sh` com `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_SIP_TRANSPORT=tls LUMINOR_LAB_SDES_CALLEE=1 LUMINOR_LAB_FAILOVER_RETRIES=2` e o diretório dos módulos candidatos. O ensaio em `/var/tmp/luminor-p5-sdes.cCiYGo/run/` mostrou dois 503, ofertas RTP/SAVP para os três destinos, autenticação de 200 pacotes SRTP no alternativo final, áudio PCMA nos dois sentidos e zero sessões no RTPengine após BYE. A regressão com perfil RTP passou em `/var/tmp/luminor-p5-sdes.16rnBa/rtp/`.

A homologação de SDES na entrada e da rejeição de uma resposta SDP incompatível continua pendente. Use os arquivos de evidência de transporte e áudio para compartilhamento. Os traces SIP privados do laboratório podem conter chaves SDES efêmeras.


### Resposta incompatível a uma oferta SDES

Em 29/11/2026, o endpoint de laboratório respondeu com um 200 contendo RTP/AVP a uma oferta RTP/SAVP. O OpenSIPS confirmou a chamada para o chamador com RTP/AVP. O endpoint recebeu ACK e BYE. A evidência está nos traces privados em `/var/tmp/luminor-p5-sdes-downgrade.CrVFTQ/run/` na VM. O endpoint aceita `--answer-mode plain` para reproduzir a resposta ao testar a próxima correção.

O compilador recusa SDES em grupos com failover até a rejeição do SDP incompatível ser implementada. O modo `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_SIP_TRANSPORT=tls LUMINOR_LAB_SDES_CALLEE=1` verifica esse bloqueio antes de iniciar as engines.


### Códigos de resposta do failover

Em 29/11/2026, o cenário compilado UDP na VM Debian 13 confirmou individualmente 408 explícito, 500, 502 e 504 com `LUMINOR_LAB_PRIMARY_STATUS`. O 503 já havia sido verificado. Em cada chamada, a captura registrou a resposta do primário e um único INVITE ao alternativo configurado. O áudio PCMA passou nos dois sentidos com 200 pacotes por sentido e nenhuma sessão RTPengine residual. O 486 chegou ao chamador sem INVITE alternativo. Evidências em `/var/tmp/luminor-p5-status.RRDQ4D/` na VM.


### Encerramento de uma resposta inicial incompatível

O candidato OpenSIPS 3.6.10 passou a aceitar `reject-initial-answer` em `b2b_handle_reply()` para uma resposta 2xx de INVITE inicial de um único tronco. O B2BUA envia ACK e BYE ao tronco e responde 488 ao chamador. O callback RTP libera a oferta pendente ao enviar a resposta negativa local.

Na VM Debian 13, a sinalização inicialmente passou e restou uma sessão RTPengine. A segunda compilação corrigiu a limpeza. Em `/var/tmp/luminor-sdes-reject-runtime.hkhd81/negative-clean/` constam 488 no chamador, ACK e BYE no tronco e zero sessões. A chamada SDES compatível no mesmo candidato confirmou 200 pacotes autenticados, áudio bidirecional e limpeza em `positive-clean/`. O verificador do chamador aceita `LUMINOR_LAB_REJECT_SDES_ANSWER=1` para testar o retorno 488 em um cenário TLS isolado que habilite a opção experimental.

A configuração publicada continua recusando SDES com failover. A regra usada no laboratório selecionou somente a resposta RTP/AVP do fixture. A validação completa de SDP por fluxo e a integração da regra na configuração publicada seguem pendentes.


### Política SDES por fluxo no compilador

Em 29/11/2026, a configuração gerada passou a exigir SDES em todos os fluxos ativos da resposta 2xx ao INVITE inicial da rota de failover com SRTP na saída. O módulo valida transporte RTP/SAVP e atributo crypto por fluxo, exige pelo menos um fluxo de áudio ativo e aceita as suítes AES_CM_128_HMAC_SHA1_80 e AES_CM_128_HMAC_SHA1_32 com chave inline de 30 bytes. Respostas provisórias com SDP são suprimidas nessa rota.

Com a configuração compilada e sem edição manual da rota, o caso válido autenticou 200 pacotes SRTP, entregou áudio bidirecional e zerou as sessões após BYE. O caso RTP/AVP recebeu 488 na entrada e ACK e BYE no tronco, com zero sessões residuais. Evidências em `/var/tmp/luminor-sdp-integrated.jNH5cI/` na VM. Repita com os módulos candidatos e `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_SIP_TRANSPORT=tls LUMINOR_LAB_SDES_CALLEE=1`. Use `LUMINOR_LAB_REJECT_SDES_ANSWER=1` no caso negativo.

SDES na entrada e renegociação em diálogo continuam pendentes de homologação. As seções anteriores registram o bloqueio temporário e os ensaios de desenvolvimento.


Em 29/11/2026, o teste com `LUMINOR_LAB_REJECT_SDES_ANSWER=mixed` confirmou a validação por fluxo. A oferta ao alternativo continha áudio e vídeo ativos em RTP/SAVP. O alternativo devolveu áudio RTP/SAVP com chave SDES e vídeo RTP/AVP. O chamador recebeu 488 e nenhum 2xx. O alternativo recebeu ACK e BYE e o RTPengine ficou sem sessões. Evidências em `/var/tmp/luminor-sdes-mixed.4N6BAI/run/`. As regressões com mídia válida e resposta inteiramente RTP/AVP passaram em `/var/tmp/luminor-sdes-mixed-regression.vnuj9E/`.


### Re-INVITE em diálogo com SDES

Em 29/11/2026, `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_SIP_TRANSPORT=tls LUMINOR_LAB_SDES_CALLEE=1 LUMINOR_LAB_SDES_REINVITE=1` estabeleceu a chamada inicial após o failover e enviou novo INVITE no mesmo diálogo. O OpenSIPS candidato enviou 100 ao chamador e encerrou com falha de segmentação antes da resposta final. A falha foi confirmada com a configuração do compilador sem mudança experimental em `/var/tmp/luminor-sdes-reinvite-baseline.YVCKdq/run/`. O cenário permanece na matriz como FAIL. O requisito ainda é rejeitar uma renegociação incompatível e manter a mídia protegida da chamada estabelecida.


### Retomar a homologação da P5

A tag de continuidade `v0.1-p5-handoff.1` reúne o código, os patches e os verificadores. Da raiz do clone, em uma VM Debian 13 amd64 com OpenSIPS 3.6.10-1 e as dependências do laboratório, execute:

```bash
work=$(mktemp -d)
bash lab/build-p2-opensips-candidate.sh "$work/build"
sudo env LUMINOR_LAB_MODULE_DIR="$work/build/modules" LUMINOR_LAB_COMPILED=1 \
  LUMINOR_LAB_SIP_TRANSPORT=tls LUMINOR_LAB_SDES_CALLEE=1 \
  LUMINOR_LAB_SDES_REINVITE=1 bash lab/verify-p5-failover.sh "$work/reinvite"
```

O endpoint SDES usa o pacote Debian `python3-pylibsrtp`. As engines são executadas no namespace de laboratório, sem instalar os módulos candidatos no sistema.

Em 29/11/2026, a regressão passou em `/var/tmp/luminor-sdes-handoff.sehM0y/`. O re-INVITE foi enviado 300 ms após iniciar o envio de áudio. O chamador recebeu 488, confirmou a resposta na mesma transação e encerrou com BYE. Cada ponta recebeu 200 pacotes sem lacunas, o alternativo autenticou SRTP e a consulta após BYE retornou zero sessões. A regressão UDP com filtro de codecs também passou.

A pilha GDB do ensaio abortado mostrou um segfault separado durante `shutdown_opensips`, na limpeza de sessão ativa por `rtp_relay_b2b_end`. O ensaio aprovado encerrou sem esse segfault. A revisão atual recusa re-INVITE em chamadas de failover com SDES na saída. Renegociação compatível, SDES na entrada e encerramento forçado com sessão ativa permanecem pendentes.


### Desligamento do OpenSIPS com sessão ativa

Em 29/11/2026, o ensaio isolado confirmou o 200 do INVITE e uma sessão ativa na consulta NG antes de enviar SIGTERM ao processo principal do OpenSIPS. A versão anterior reproduziu o segfault durante a limpeza B2BUA. O módulo candidato marcou a desmontagem do RTP relay e pulou a chamada ao transporte já indisponível durante a destruição do contexto B2BUA. O candidato encerrou normalmente. A engine ainda registrou um aviso TLS de descritor inválido no desligamento.

Evidências comparativas em `/var/tmp/luminor-shutdown-check.rHnFuz/`. A regressão em `/var/tmp/luminor-shutdown-regression.YgGp9M/` confirmou 488, áudio SRTP e liberação imediata pelo BYE em operação normal. O teste de SIGTERM acompanhou o ciclo de vida das duas engines no laboratório. A expiração da sessão com RTPengine mantido em execução ainda precisa ser medida.


Em 29/11/2026, o modo `LUMINOR_LAB_ORPHAN_EXPIRY=1` comprovou a expiração com o RTPengine em execução após a saída do OpenSIPS. Execute com os módulos candidatos e `LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_SIP_TRANSPORT=tls LUMINOR_LAB_SDES_CALLEE=1`. O modo usa timeouts de mídia de 5 s apenas na bancada. Duas execuções observaram uma sessão após a saída do OpenSIPS e nenhuma após 5,21 s. O ensaio UDP de controle confirmou áudio bidirecional e liberação por BYE. Evidências em `/var/tmp/luminor-p5-orphan.FYqb1f/` e `/var/tmp/luminor-p5-orphan-regression.z0gQRD/`.


### Chave SDES ausente ou inválida

Em 29/11/2026, dois casos anunciaram RTP/SAVP no áudio ativo. Um omitiu `a=crypto` e o outro usou uma chave inline de comprimento esperado com caracteres fora do alfabeto Base64. O OpenSIPS devolveu 488 ao chamador, enviou ACK e BYE ao tronco e o RTPengine ficou sem sessões. O controle com chave válida autenticou 200 pacotes SRTP, manteve áudio bidirecional e liberou a sessão no BYE.

Evidências em `/var/tmp/luminor-sdes-keys.pVsJdX/` na VM. Para repetir, use o cenário de failover TLS com `LUMINOR_LAB_REJECT_SDES_ANSWER=no-key` ou `bad-key`.


### Vídeo recusado em chamada SDES

Em 29/11/2026, o cenário `LUMINOR_LAB_SDES_DISABLED_VIDEO=1` confirmou que a resposta com áudio RTP/SAVP e vídeo com porta zero completa a chamada. O SDP entregue manteve `m=video 0 RTP/AVP 31`. O tronco autenticou 200 pacotes SRTP, o áudio PCMA passou nos dois sentidos e o RTPengine ficou sem sessões após BYE. A regressão com vídeo RTP ativo retornou 488. Evidências em `/var/tmp/luminor-sdes-video-regression.Brm2uS/`.


### Substituição por expressão regular no INVITE

Use `operation: regex_replace`, `pattern: ext[0-9]+` e `value: internal` para comparar a expressão com o valor completo da primeira ocorrência de um cabeçalho de extensão. Quando a regra coincide, o SBC substitui as ocorrências por um único cabeçalho com o valor configurado. O compilador ancora o padrão e segue a comparação sem distinção de maiúsculas do OpenSIPS. O padrão aceita literais ASCII, as classes `[0-9]`, `[a-z]` e `[A-Z]` e no máximo uma repetição `+` aplicada a uma classe. A prioridade e o filtro por tronco e prefixo seguem as demais regras de HMR.

A regressão de 29/11/2026 em `/var/tmp/luminor-p5-hmr-regex-final.k8N22x/` comparou a substituição de `X-Lab-Route: EXT123` por `internal` no INVITE real e na prévia do simulador.


### Cabeçalhos na resposta 2xx do INVITE

O perfil aceita `direction: inbound`, `message: response` e `method: INVITE` para regras de cabeçalhos de extensão sobre respostas iniciais 2xx entregues ao chamador. O contexto B2BUA conserva o tronco e o número originais para a seleção de regras. A CLI oferece prévia para o INVITE inicial de saída e sua resposta 2xx.

Em 29/11/2026, a regressão em `/var/tmp/luminor-p5-hmr-response-final.b1WPBS/` verificou `X-Lab-Reply: approved` no 200 do INVITE entregue ao chamador. Os cenários de roteamento, áudio e prévia do INVITE também passaram. A inserção de cabeçalho foi o caso de resposta executado nesta regressão.


Para simular a resposta, use `python3 engines/opensips/compile-trunks.py perfil.json --simulate-response-headers pbx 7100 resposta.sip`. Informe o tronco de entrada e o número do INVITE inicial. O arquivo deve conter a resposta do tronco antes da manipulação. A prévia cobre os cabeçalhos HMR e preserva o corpo recebido.

Em 29/11/2026, a prévia reproduziu o cabeçalho entregue no 200 capturado nas duas pernas, preservou o corpo original e recusou uma resposta 486. A CLI de prévia do INVITE permaneceu operacional. Evidências em `/var/tmp/luminor-hmr-preview.AyOAoy/` e na captura original em `/var/tmp/luminor-p5-hmr-response-final.b1WPBS/`. A integração da API está descrita abaixo.


### API da prévia de resposta

Para simular um 2xx, envie `revision_id`, `inbound`, `number` e `message` a `POST /api/v1/routing/simulate-headers`. Informe em `number` o destinatário original do INVITE. O número deve ter de um a vinte dígitos. Quando o campo é omitido, a API continua simulando o INVITE recebido.

Em 29/11/2026, a aceitação com PostgreSQL e Node Agent confirmou o retorno 200 com hashes da revisão, 400 para número inválido, 403 para viewer e 422 com detalhes para um 486. A validação da revisão pelo OpenSIPS instalado também passou. O compilador gera uma rota B2BUA de resposta HMR sem exigir a extensão de reancoragem em perfis sem failover. Evidências em `/var/tmp/luminor-hmr-api-build.pABabN/acceptance-final/` e `/var/tmp/luminor-hmr-api-routing.FxvWA8/`.


Em 29/11/2026, a regressão em `/var/tmp/luminor-p5-hmr-response-ops.XR1xJP/` ampliou a cobertura de respostas HMR. O tronco enviou `X-Lab-Result: raw` e `X-Lab-Private-Reply: private`. O 200 entregue ao chamador continha `X-Lab-Reply: approved` e `X-Lab-Result: normalized`, com o cabeçalho privado removido. A prévia reportou as mesmas três alterações e preservou o corpo da resposta original.


### Respostas finais de erro

As regras de resposta cobrem respostas finais do INVITE inicial. Em failover, a regra sobre resposta negativa só é aplicada depois de decidir que o código será encaminhado ao chamador. A CLI e a API aceitam respostas finais e recusam provisórias.

O pacote de módulos candidatos passa a incluir `b2b_entities.so` corrigido para reconstruir respostas sem SDP e preservar o código original do tronco. Atualize esse pacote antes de usar HMR em respostas finais de erro. Sem a correção, o módulo do fornecedor recusava a reconstrução de um 486 sem SDP.

Em 29/11/2026, o cenário `LUMINOR_LAB_FAILOVER_HMR=1` confirmou 486 sem retry e 503 após esgotamento dos troncos. A captura confirmou os códigos, o cabeçalho configurado, os ACKs e a limpeza da mídia. A prévia leu a resposta original do tronco. O controle de timeout manteve áudio bidirecional e liberou a sessão. Evidências em `/var/tmp/luminor-p5-hmr-final-fixed.lBpxUz/`.

O pacote de bancada 0.1.0-lab6 foi construído em /var/tmp/luminor-hmr-final-package.rzvE44/. A verificação dos quatro hashes e os ensaios 503 e SDES com os módulos extraídos passaram em /var/tmp/luminor-hmr-package-check.kcjtam/.


As regras de resposta aceitam o campo opcional `status_codes` com até 16 códigos finais distintos de 200 a 699. O filtro é combinado com tronco, prefixo e demais condições. Na regressão de 29/11/2026 em `/var/tmp/luminor-hmr-status-final.MeGVZu/`, o 486 recebeu `X-Lab-Final: busy` e o 503 após esgotamento recebeu `X-Lab-Final: exhausted`. A prévia de cada resposta original coincidiu com o cabeçalho entregue. Ambos os chamadores confirmaram com ACK e o RTPengine ficou sem sessões.


### Regras explícitas para respostas provisórias

O campo `status_codes` aceita códigos de 101 a 699. A regra só alcança respostas provisórias quando o código consta na lista. A CLI e a API aceitam essas respostas e recusam 100 Trying. A configuração continua sujeita à política de mídia, que suprime provisórias com SDP em rotas protegidas de failover.

Em 29/11/2026, a captura em `/var/tmp/luminor-p5-hmr-provisional.62TnVh/run/` confirmou `X-Lab-Ringing: alerting` no 180 e `X-Lab-Final: exhausted` no 503. O 503 chegou ao chamador sem retry após o 180 e foi confirmado com ACK. O RTPengine ficou sem sessões. A prévia da resposta original coincidiu com a captura. A aceitação em `/var/tmp/luminor-hmr-api-build.pABabN/acceptance-provisional/` confirmou regras distintas para 180 e 200 e a recusa de 100.


### Mapeamento de falhas SIP

O perfil aceita `"response_code_map": {"503": 502}` para mapear o código final do INVITE inicial na resposta entregue ao chamador. Os códigos permitidos de origem e destino são 500, 502, 503 e 504. O retry usa o código recebido do tronco. O mapeamento mantém a classe 5xx e usa a frase padrão do código de destino. A prévia inclui `status_mapping` quando há alteração. O runtime requer o módulo B2B Logic atualizado.

Em 29/11/2026, o ensaio em `/var/tmp/luminor-p5-hmr-map-fixed.vvIPgK/` registrou 503 do primário, retry, outro 503 do alternativo e 502 com ACK na entrada. O RTPengine ficou sem sessões. A prévia mostrou 503 → 502. O compilador recusou origem 200 ou 486, destino 200 e mapeamento do código para si próprio em `/var/tmp/luminor-code-map-invalid.HVgs93/`.

O pacote de bancada 0.1.0-lab7 foi construído e validado em /var/tmp/luminor-hmr-map-package.hUUr6D/. Seus módulos reproduziram 502 com a regra ativa e 503 com a regra ausente.


### Parâmetros da Request-URI por rota

Uma rota aceita até oito entradas em `uri_parameters`. O campo `user` admite `phone` ou `ip`. Extensões `x-` aceitam um valor ASCII simples ou `null` para um parâmetro sem valor. O compilador preserva o destino, a porta e o transporte do tronco configurado. Os parâmetros também são aplicados ao INVITE de retry e aparecem na URI simulada.

Em 29/11/2026, as capturas e a simulação em `/var/tmp/luminor-p5-uri-parameters.5UgpTm/` coincidiram em rotas estáticas e tarifadas. O cenário `LUMINOR_LAB_FAILOVER_URI_PARAMS=1` mostrou os mesmos parâmetros no primário e no alternativo e completou a chamada com áudio bidirecional e nenhuma sessão residual em `/var/tmp/luminor-p5-uri-failover.1OB05l/`. O compilador recusou parâmetros `transport` e `maddr` e valores que contêm delimitador em `/var/tmp/luminor-uri-negative.LwkoLs/`.


### Domínio da Request-URI com próximo salto fixo

Em rotas diretas e grupos, `request_domain` define o hostname da Request-URI. O IP privado, a porta e o transporte configurados no tronco continuam determinando o próximo salto. O simulador retorna a URI apresentada ao destino e `next_hop`. O compilador recusa porta, esquema ou parâmetros no valor de `request_domain`. O próximo salto acompanha o membro selecionado e é recalculado a cada tentativa de failover.

Em 29/11/2026, o cenário direto em `/var/tmp/luminor-p5-domain-direct.j9pPMI/` completou uma chamada com áudio bidirecional. A captura registrou `sip:7000@voice.example.invalid:5060` enviada a `192.168.56.30`. A regressão com HMR de respostas em `/var/tmp/luminor-p5-domain.BBVHzl/` também comparou o domínio e o próximo salto com a simulação. As entradas inválidas foram recusadas em `/var/tmp/luminor-domain-negative.cYHxjl/`.


A extensão para grupos passou em 29/11/2026. A seleção ponderada e tarifada conferiu com as capturas em `/var/tmp/luminor-group-domain-routing.7YL9bU/`. O failover com duas tentativas alternativas manteve `voice.example.invalid` na URI e encaminhou na ordem aos IPs privados 192.168.56.30, 192.168.56.32 e 192.168.56.31. A ligação final teve áudio bidirecional e nenhuma sessão residual, com evidências em `/var/tmp/luminor-group-domain-three.GE0fsH/`.


### Manutenção de membro de grupo

Um membro de grupo admite `enabled: false` para sair da seleção e da fila de failover. A prévia lista os excluídos em `disabled_members`. O teto de retries efetivos acompanha o número de alternativos habilitados e o compilador recusa grupos sem membros ativos. Perfis anteriores mantêm membros habilitados por padrão. A opção é administrativa e ainda não acompanha sondagens SIP.

Em 29/11/2026, o cenário `LUMINOR_LAB_FAILOVER_DISABLED=1` em `/var/tmp/luminor-p5-maintenance-final.deq3xG/` pulou o membro de prioridade intermediária e limitou a política de dois retries a um efetivo. O tronco final completou a chamada com áudio e nenhuma sessão residual. A regressão sem a exclusão e a recusa de grupo inteiramente desativado também passaram.


### Sondagem local por SIP OPTIONS

A configuração opcional `"trunk_probes": {"interval": 5, "trunks": ["operator_a"]}` ativa OPTIONS periódicos do OpenSIPS aos endereços privados configurados. O intervalo aceito vai de 5 a 300 segundos. O OpenSIPS correlaciona a resposta por Call-ID, endereço, porta e transporte. Um 2xx marca o tronco disponível e a ausência de sucesso por dois intervalos marca indisponibilidade. As transições são registradas no log da engine.

Na VM Debian 13, `sudo bash lab/verify-p5-trunk-probes.sh /var/tmp/luminor-probe-teste` confirmou a sequência disponível → indisponível por silêncio → disponível. Evidências em `/var/tmp/luminor-trunk-probe-valid.5vLAVE/`. A seleção por estado observado está descrita abaixo. Em 29/11/2026, os modos `LUMINOR_LAB_PROBE_TRANSPORT=tcp` e `LUMINOR_LAB_PROBE_TRANSPORT=tls` confirmaram as mesmas transições. O endpoint TLS exigiu certificado de cliente da CA do laboratório e registrou TLS 1.3. Os logs `transitions.log` e `responder.log` estão em `/var/tmp/luminor-p5-options-tcp-1795986192/` e `/var/tmp/luminor-p5-options-tls-1795986192/`. A regressão UDP está em `/var/tmp/luminor-p5-options-udp-1795986159/`. Para repetir, execute o mesmo script com a opção de transporte antes de Bash, por exemplo `sudo env LUMINOR_LAB_PROBE_TRANSPORT=tls bash lab/verify-p5-trunk-probes.sh /var/tmp/luminor-probe-tls`.


### Seleção por disponibilidade observada

Em grupos por prioridade, menor custo ou peso, use `"availability": "probe"` e configure sondas para todos os membros habilitados. Apenas membros com sucesso recente entram na seleção e na fila inicial de retries. O SBC retorna 503 quando nenhum membro está saudável, inclusive antes da primeira sonda bem-sucedida. A prévia estática indica `runtime_health_applied: false`. A fila usa o estado observado na chegada do INVITE. Em grupos ponderados, o slot por Call-ID usa a soma dos pesos dos membros disponíveis. Em grupos tarifados, a comparação de preços inclui apenas os membros disponíveis.

Em 29/11/2026, `LUMINOR_LAB_PROBE_ROUTING=1` com os módulos candidatos validou retry entre membros saudáveis, desvio para o alternativo enquanto o primário estava indisponível e retorno ao primário após recuperação. Quando ambos ficaram indisponíveis, a entrada recebeu 503 sem INVITE de saída. Evidências em `/var/tmp/luminor-p5-probe-routing-final.tj1XJX/`.

A regressão de controle sem sondagem em /var/tmp/luminor-p5-probe-static.4391sO/ preservou failover, áudio bidirecional e limpeza após BYE.

Em 29/11/2026, os modos `weighted` e `tariff` de `LUMINOR_LAB_PROBE_STRATEGY` passaram na VM com `LUMINOR_LAB_PROBE_ROUTING=1`. Nos dois modos, o INVITE foi entregue somente a 192.168.56.31 durante a indisponibilidade do primário e somente a 192.168.56.30 após a recuperação, para o Call-ID escolhido no caso ponderado e para a tarifa vigente no caso tarifado. Com ambos indisponíveis, o chamador recebeu 503 sem INVITE de saída. O controle por prioridade preservou o retry entre dois membros disponíveis. Evidências em `/var/tmp/luminor-probe-weighted-1795986025/`, `/var/tmp/luminor-probe-tariff-1795986023/` e `/var/tmp/luminor-probe-priority-1795986025/`.


### SDES na entrada em rota direta

Em 29/11/2026, o cenário inicial revelou que a oferta de saída continuava com RTP/SAVP. A captura privada do controle NG mostrou que o comando de oferta não incluía o campo de protocolo. O compilador passou a explicitar RTP/AVP na oferta para o tronco e RTP/SAVP na resposta para o chamador nas flags por perna do relay.

Na VM Debian 13, `sudo bash lab/run-p1-tls-isolated.sh /var/tmp/luminor-sdes-ingress sdes-ingress` com os módulos candidatos confirmou dois diálogos TLS, autenticação e decifragem de 200 pacotes PCMA no chamador, 200 pacotes RTP no tronco, tons de 880 Hz e 440 Hz em todas as janelas e zero sessões após BYE. As evidências estão em `/var/tmp/luminor-p5-sdes-both.RtN9Nu/ingress/`. O controle de SDES na saída por failover também passou com 488 no re-INVITE, áudio preservado e zero sessões em `/var/tmp/luminor-p5-sdes-both.RtN9Nu/egress/`. A combinação com retry foi validada no cenário abaixo.


### SDES na entrada com failover

Em 29/11/2026, o compilador habilitou o perfil SDES na entrada e RTP na saída em grupos com retry. O B2BUA aplica o perfil ao abrir a perna alternativa e rejeita re-INVITE e UPDATE com SDP em chamadas de failover que usam SDES. O cenário abaixo verifica SDES nas duas pernas.

Com os módulos candidatos, execute `sudo env LUMINOR_LAB_COMPILED=1 LUMINOR_LAB_SIP_TRANSPORT=tls LUMINOR_LAB_SDES_CALLER=1 bash lab/verify-p5-failover.sh /var/tmp/luminor-sdes-ingress-retry`. Use também `LUMINOR_LAB_FAILOVER_RETRIES=2` para duas tentativas alternativas. Ambos os casos passaram na VM Debian 13. Após 503, as conexões TLS seguiram a ordem configurada, o chamador autenticou 200 pacotes SRTP e o tronco final recebeu 200 pacotes RTP. Os tons foram confirmados e não sobrou sessão após BYE. Evidências em `/var/tmp/luminor-sdes-ingress-retry-1795986721/` e `/var/tmp/luminor-sdes-retry-final.V4X6ci/ingress/`. A regressão de re-INVITE com SDES na saída está em `/var/tmp/luminor-sdes-retry-final.V4X6ci/egress/`.

### SDES nas duas pernas

Em 29/11/2026, o ensaio funcional foi executado em namespace de loopback dentro do contêiner local `luminor-sbc-lab-tests-20261129`, Debian 13.7 amd64, sem rede externa. O SSH da VM configurada expirou. O contêiner usou OpenSIPS 3.6.10-1 com os quatro módulos candidatos compilados a partir do tarball conferido pelo script, RTPengine 12.5.1.31-1 e pylibsrtp 0.12.0-1.

Na chamada direta e após uma e duas tentativas alternativas, os dois endpoints validaram SDP RTP/SAVP ancorado e autenticaram 200 pacotes PCMA SRTP cada. O chamador recebeu 880 Hz e o destino recebeu 440 Hz em 20/20 janelas de quatro segundos. A captura de failover confirmou a ordem dos destinos TLS após 503 e o verificador confirmou dois Call-IDs, ausência de mídia direta e zero sessões NG após BYE.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" \
  bash lab/run-p1-tls-isolated.sh /var/tmp/luminor-sdes-duplo sdes-both
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COMPILED=1 \
  LUMINOR_LAB_SIP_TRANSPORT=tls LUMINOR_LAB_SDES_CALLER=1 \
  LUMINOR_LAB_SDES_CALLEE=1 LUMINOR_LAB_FAILOVER_RETRIES=2 \
  bash lab/verify-p5-failover.sh /var/tmp/luminor-sdes-duplo-retry
```

Repita com `LUMINOR_LAB_FAILOVER_RETRIES=1` para uma tentativa alternativa. Use `LUMINOR_LAB_REJECT_SDES_ANSWER=1` para resposta RTP/AVP ou `LUMINOR_LAB_REJECT_SDES_ANSWER=bad-key` para chave inválida. Consulte `rejected-answer.txt`, `uas.log` e `sessions-after.json` nos casos negativos. Mantenha os artefatos brutos em diretórios de acesso restrito, pois os logs SIP de bancada podem conter chaves efêmeras.

Nos dois casos negativos, o chamador confirmou 488 com ACK. O destino recebeu ACK e BYE, e a lista NG ficou vazia. Passaram também os controles PCMA por TLS e UDP, SDES apenas no ingresso em rota direta e com dois retries, recusa de resposta incompatível e recusa de re-INVITE com SDES no egresso, além dos quatro testes offline dos utilitários de captura. O pacote seguinte confirmou o re-INVITE compatível após duas retentativas. [Ensaio P2](media-p2.md#aceitação-na-configuração-gerada)

#### Repetição na Lightsail

Quatro chamadas em fila exclusiva usaram OpenSIPS 3.6.10-1, os cinco módulos extraídos de lab27v2test1 e RTPengine lab18.1. Os controles com uma e duas alternativas confirmaram a ordem das conexões TLS, 200 PCMA autenticados por ponta, tons em 20 de 20 janelas e encerramento sem sessões. Com o destino alternativo respondendo RTP/AVP ou chave SDES inválida, o chamador confirmou 488 sem SDP com ACK. No destino, Call-ID e tags coincidiram no ACK e no BYE, o ACK repetiu o CSeq do INVITE e o BYE avançou a sequência. A lista NG terminou vazia. Rotas, interfaces, firewall, listeners e PIDs das engines e do Alpha conferiram após a limpeza. O console respondeu HTTP 200.

| Captura em `~/luminor-lab/packages/p5-sdes-reject-0409309/verified.CUcIOBvH` | SHA-256 |
| --- | --- |
| `accepts-one/call/call.pcap` | `c66bcf4ff12933497991a23047a11c76a98d08e574841cf9466328ae19bca53e` |
| `accepts-two/call/call.pcap` | `de78dd07b4e8429f37d1dcd65c11a6f616e651abeba4ab48562603d76a70574d` |
| `rejects-rtp/call/call.pcap` | `11faa7795a5be7cc8b357325bf4e348e85822506d1f63153b6c1758d4507ba97` |
| `rejects-key/call/call.pcap` | `381676b5df05a92c491e7e5879368dfadf4a8d341f4b85f87610f450664ec30a` |

#### Capturas anteriores no contêiner

| Ensaio em `/var/tmp` do contêiner | SHA-256 de `call/call.pcap` |
| --- | --- |
| `luminor-p2-final-sdes-both` | `8657d9eb9bf2d29ec1af04b84f4f5af43c3e4e357d0a14fa4506ef7a6ef594b8` |
| `luminor-p5-sdes-both-1` | `266dd2deda990090178788b46a399104b2bab100ce8c4e68ef2b7080c0189aa1` |
| `luminor-p5-final-sdes-both-2` | `5fc2c426507b781766a6b18ef7b8ba67aa3f12334b0d3b292b1567de541dc494` |
| `luminor-p5-final-sdes-both-plain` | `2452b849dee7fc82c1eb2b6b5ff434104e448a8feaa03dc51bfe964232688df9` |
| `luminor-p5-final-sdes-both-bad-key` | `4a643dee5fc05b11d1b385063344bafde7a2bf025ba72053022e1a933953fa3e` |

## Caller ID autorizado por trunk

Acrescente a política ao objeto do trunk de ingresso. Por exemplo, `"caller_id": {"allowed": ["+551132451234", "7001"], "replacement": "+551132451234"}` autoriza os dois usuários e usa o primeiro na saída. Omita `replacement` para preservar o usuário autorizado. O domínio de saída é o IPv4 do listener. A política atua no `From` do INVITE inicial depois de Digest, quando habilitado. [Contrato e respostas SIP](../architecture/sip-caller-id.md)

No Debian 13.7 amd64, sem rede externa, o OpenSIPS 3.6.10-1 (`777caadd07`) aceitou as configurações com 64 identidades, Digest e admissão ativa pelo parser `opensips -C`, em rota direta, HMR e failover. O teste de chamada UDP com um worker e um slot de sessão confirmou `From` e tags por perna, ACK/BYE, entrega de payloads PCMA e zero sessões finais no RTPengine 12.5.1.31-1. No retry após 503, a identidade persistiu. Um trunk sem política no mesmo worker manteve o comportamento anterior. A regressão offline verificou os mesmos 3.079 bytes do perfil legado.

Os casos de Digest inválido, From anônimo ou fora da lista, Privacy critical, Privacy duplicado e a extensão `privacy` em `Require` e `Proxy-Require` terminaram sem INVITE de saída nem sessão NG. A revisão Astra High verificou o armazenamento da URI, a limpeza da variável e os cabeçalhos de identidade copiados pelo B2BUA. A comparação da lista no worker tem no máximo 64 valores. A medição de custo em carga permanece pendente.

As evidências de 01/12/2026, incluindo perfis e executor local, estão em `.worktrees/alpha-release-artifacts/p5-caller-id-20261201`, no workspace. O SHA-256 do `b2b_logic.so` é `2f983b9d4525b4f02b0704932eef34008d366137a328b72dac6ef83eb3c5bf6e`, o de `traffic.pcap` é `40e6423a95a439d2300a96f5c00678aa48f10dd69962c17f288895cbe7393c1f` e o de `result.log` é `796e85194f5b92fdc2d685b89f1531b540ca1c1f00085b7c51f7b959b0d8245d`. Para repetir o ensaio, rode `bash /evidence/reproduce.sh` na imagem local `luminor-sbc-lab:candidate-20261129`, com rede desativada, `NET_ADMIN` e mounts somente leitura da revisão em `/repo` e das evidências em `/evidence`. Na regressão do workspace integrado, passaram 7 testes em `lab` e 4 em `lab/sipp`.

### Validação TLS/SRTP

A revisão de ensaio `9406cff` ativou `LUMINOR_LAB_VERIFY_CALLER_ID=1` em `lab/run-p1-tls-isolated.sh <saída> sdes-both`. A resposta manteve o `From` e a tag do chamador. Na segunda perna, INVITE, ACK e BYE mantiveram o número autorizado, o domínio do listener e a tag de saída. O mTLS negociou TLS 1.3 nas duas pernas e cada ponta autenticou 200 pacotes PCMA via SRTP. Houve zero sessões NG após BYE. O controle sem a política também passou no contêiner.

Na Lightsail, a primeira execução apontou apenas para o diretório dos módulos lab18.1. O parser falhou ao carregar módulos base, entre eles `signaling` e `sipmsgops`. A repetição combinou os módulos base e os instalados pelo pacote Luminor em um diretório privado de teste. O hash do `b2b_logic.so` permaneceu `a0b7572f78b89b43cc968c4cc04582c5e3e157b81428101bf6a39abe4f11053c`. As duas execuções usaram o bloqueio exclusivo, pausaram o Alpha e retomaram os serviços. Após a repetição aprovada, a API respondeu HTTP 200 em loopback.

O PCAP da Lightsail está em `~/luminor-lab/packages/caller-id-tls-9406cffc420970d36121bd81609cbddf49b0c5fe/evidence-overlay/call/call.pcap`, com SHA-256 `1e04a60de871b0abda98a3ccfb5705678f27c7406d078392d0e3a6a1ead5b304`. O PCAP do contêiner está em `/var/tmp/luminor-p5-caller-id-tls.KranMyOK/call/call/call.pcap`, com SHA-256 `e4489e8393d425369f9e5fefbd3d6c252fdebcdd5180d32c89b8394bd646ab20`.

### Recusas e failover TLS/SRTP

A revisão de ensaio `166ed82` passou em contêiner e na Lightsail com lab18.1. Com `LUMINOR_LAB_VERIFY_CALLER_ID=denials`, o ensaio direto confirmou 403 para número não autorizado, 500 para `Privacy: id;critical` e 420 com `Unsupported: privacy` nos casos `Require` e `Proxy-Require`. O chamador enviou ACK nos quatro casos. A captura do intervalo de recusa ficou sem tráfego para o tronco de saída, RTP do chamador ou controle NG. A chamada autorizada seguinte autenticou 200 pacotes PCMA por ponta. Houve zero sessões após as recusas e após BYE. O controle anterior de SDES incompatível continuou a retornar 488 no contêiner.

Com `LUMINOR_LAB_VERIFY_CALLER_ID=1`, `LUMINOR_LAB_COMPILED=1`, `LUMINOR_LAB_SIP_TRANSPORT=tls`, `LUMINOR_LAB_SDES_CALLER=1`, `LUMINOR_LAB_SDES_CALLEE=1` e `LUMINOR_LAB_FAILOVER_RETRIES=2`, `lab/verify-p5-failover.sh` confirmou dois 503, ordenação dos três destinos e o `From` autorizado nos três INVITEs. Na tentativa final, a identidade e a tag permaneceram no ACK e no BYE, o diálogo de ingresso conservou sua identidade e cada ponta autenticou 200 pacotes PCMA com tom correto em 20 de 20 janelas. A primeira execução local detectou que a fixture lia o argumento de E.164 para ativar Caller ID. A correção passou no contêiner e na VM. Após o ensaio, o Alpha voltou com HTTP 200.

Na Lightsail, as evidências estão em `~/luminor-lab/packages/caller-id-tls-extended-166ed8254868abb9fd566a9048e07f29ca3c1ed6`. O SHA-256 do PCAP de recusas é `d7d1f269ae1a9699964496d639f240d91c25ff33772fcc0b524ecb3972a9ad05`, o da chamada após recusas é `eda86a0d5004c96f8aa397408040d23605e058ad86a4a9159a48f785fbf114f7` e o do failover é `87b3aace3bf4f945f19d7c0ffc6e9b23e96e71dbe1511b5dad426fa1c57fb22d`. A medição em bancada de carga permanece pendente.

## Limite total de estabelecimento

O candidato usa o parâmetro nativo `setup-timeout` de `b2b_init_request`. No código 3.6.10, o prazo é guardado no diálogo e verificado pela rotina periódica `b2bl_clean`. O ensaio ajustou `cleanup_period` para 1 segundo somente no perfil experimental. A frequência de varredura afeta a precisão e o custo da limpeza para a instância inteira. [Manual B2B](https://docs.opensips.org/manual/3-6/modules/b2b_logic/#b2b_init_requestid-flags-req_route-reply_route)

Em Debian 13.7, com o OpenSIPS 3.6.10-1 e módulos candidatos, uma chamada com prazo de 3 s passou pelo primário e chegou ao alternativo após 503 a aproximadamente 2 s. O chamador recebeu 408 aos 3,508 s. A saída enviou CANCEL e confirmou o 487 com ACK. O RTPengine terminou com zero sessões. A captura tem SHA-256 `df7035a04b95a296817536e037133e848720fe2df32aeb7dcd14614472ae4951`.

No controle de corrida, o alternativo confirmou o INVITE com 200 durante o encerramento. A captura mostrou 408 no ingresso e CANCEL no egresso, com zero sessões NG. O ACK e o BYE que encerrariam a perna tardia ficaram ausentes. O SHA-256 da captura é `0eaa59845e30142939ba8534795445624af77b6555c9160b7ed1789ca48377e9`. As capturas e os resultados estão em `.worktrees/alpha-release-artifacts/p5-setup-budget`. A integração do prazo depende de preservar o encerramento SIP em resposta tardia, a devolução das reservas e a readmissão, além de verificar custo e precisão do timer.

A revisão da fonte 3.6.10 identificou dois ciclos de vida. O B2BUA apaga a entidade de saída durante a expiração. O TM também remove a transação da tabela de busca ao sair de WAIT, cujo padrão é 5 s. Aumentar o `wt_timer` atuaria na instância inteira. O desenho a validar mantém o tratamento do INVITE específico no TM durante a janela aplicável e retém somente o estado de encerramento da perna no B2BUA. Mídia e CAC continuam associados ao prazo de estabelecimento. Cada 2xx precisa de ACK, e cada diálogo identificado pela tag remota deve receber um único BYE. Os casos de aceitação incluem retransmissão depois da janela padrão de WAIT, concorrência com CANCEL, mais de uma tag remota e ausência de regressão no CANCEL comum. [RFC 6026 §7.2](https://www.rfc-editor.org/rfc/rfc6026#section-7.2)

### Resposta tardia em 213a9e3e

O controle de compatibilidade usou o manifesto `213a9e3e` e os pacotes `0.1.0~ngid8defer16+w2deferred1` em Debian 13 QEMU sem NIC. O wrapper conferiu o bundle e a raiz verificada, instalou os pacotes e alterou somente a configuração do clone para usar `setup-timeout=3` e `cleanup_period=1`. No ensaio final, o RTPengine usou `delete-delay=0` e foi reiniciado entre as chamadas. As consultas NG partiram de zero sessões e retornaram zero depois de cada chamada.

| Caso | Quadros de referência | Resultado |
| --- | --- | --- |
| Alternativa encerra com 487 | 408 no quadro 26, CANCEL no 30, 487 no 33 e ACK no 34 | Sequência SIP confirmada. O probe registrou o 408 aos 4,824 s e saiu com código 1 pelo limite de 4,8 s. |
| Alternativa confirma tarde com 200 | 408 no quadro 26, CANCEL no 28, 200 do CANCEL no 31 e 200 do INVITE no 32 | Nenhum ACK ou BYE após o 200 do INVITE. Nenhum 200 de INVITE no ingresso. O probe registrou o 408 aos 4,870 s e saiu com código 1. |

O TShark filtrou `sip` e o script `read-wire.py` correlacionou os quadros pelo Call-ID, CSeq e tags. O tcpdump registrou zero descartes nos dois casos. A captura final do controle 487 tem SHA-256 `987bb1ccc322e0d89d263477747376b73dd96240c7fd776649529fbe6172cf7b`. A captura final do 2xx tardio tem SHA-256 `3c3fc53098569300f2c21e6c57bfc454fb8d582fb6c1a2458fa3715a7c74ec3d`.

O diretório de evidências é `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4`. O comando de execução foi `unshare --net --mount --propagation private bash harness-setup-budget-zero-v2/run.sh` a partir dessa raiz. O SHA-256 de `setup-budget-213a-zero-v2/final-checkpoint.sha256` é `e1593b4efb402456946ffc627135ddb3a08055dec8b42d76d4fad1b886cedba1`. O código de saída 0 do wrapper confirma a coleta e o desligamento. A primeira execução, em `setup-budget-213a`, já mostrou a falha SIP e deixou sessões visíveis com a retenção padrão. O wrapper dessa execução saiu 1 por exigir o marcador de uma prova anterior. Uma tentativa intermediária foi recusada antes da instalação por seção RTPengine duplicada. Sua evidência está em `setup-budget-213a-zero/rejected-fixture.sha256`.

O prazo global continua fora da configuração publicada. Para integrá-lo, o próximo incremento deve preservar o estado SIP da perna expirada até tratar o 2xx tardio e repetir os controles de encerramento, devolução de reservas, retransmissão e precisão do prazo.

#### Entidade expirada e verificador do encerramento

A linha 274 de `setup-budget-213a-zero-v2/evidence/systemd.log` registra `b2b_tm_cback: No dialog found reply 200 for method INVITE`. O Call-ID é o mesmo do quadro 32, com CSeq 2 e To-tag `lab-callee`. Na árvore que reproduziu os módulos B2BUA de `213a9e3e`, `b2bl_clean` chama `term_entity` e apaga o tuple e as entidades. `b2b_tm_cback` retorna ao falhar na busca da entidade. O TM recebeu o final observado. O 408 pertence a outra transação, na perna de ingresso.

A revisão independente avaliou dois limites. Conservar uma referência à célula do TM não preserva sua entrada na tabela após WAIT. Manter o tuple completo postergaria a destruição do contexto de mídia. A mudança proposta deve manter somente o contexto SIP do INVITE de saída e limitar o prazo de busca da transação específica. A seleção de quem encerra a perna deve ser exclusiva, inclusive se a confirmação chegar durante a expiração. A aceitação exige ACK a cada 2xx e um BYE por diálogo confirmado, usando Contact, Record-Route e transporte da própria perna. No timer, a igualdade entre o tick e o prazo ainda aguarda outra varredura por causa da comparação estrita. A contribuição desse comportamento para o atraso medido precisa de teste dirigido.

Execute `python3 -B lab/check-p5-setup-expiry-wire.py PCAP --alternate-final 487` para o controle normal, ou use `--alternate-final late-2xx` para o encerramento após 2xx. O comando usa TShark, verifica a sinalização e emite JSON com os quadros e as falhas. O controle real de 487 passou e o de 2xx tardio reprovou com ausência de ACK, BYE e 200 do BYE. Seis controles sintéticos derivados dos quadros registrados verificaram retransmissão, uma ou duas tags remotas, ACK ausente e BYE duplicado. As verificações NG e a precisão do timer continuam com evidências próprias. Os resultados estão em `setup-budget-wire-check` na raiz de evidências da candidata. O SHA-256 de `final.sha256` é `466e4fad516db442dcf45754e75733b728e7fea4bf024851512e7a9b6b9b4829`.

#### Fronteira do WAIT no TM

No Debian 13 QEMU isolado, o manifesto `213a9e3e` executou a configuração experimental de prazo total com `log_level=4`. O comando foi `unshare --net --mount --propagation private bash harness-setup-wait-boundary-v2/run.sh` na raiz de evidências da candidata. O ensaio enviou dois 200 de INVITE com To-tags distintas para a mesma transação de saída depois do 487 do quadro 33. O quadro 38 chegou 2,019 s após o 487. O TM encontrou a transação e o callback B2B registrou entidade ausente. O quadro 39 chegou 8,063 s após o 487 e o TM registrou que não encontrou a transação. O controle confirmou o 408 de ingresso, o ACK do 487, zero sessões NG e zero descartes na captura. O temporizador global tem padrão de cinco segundos. [Manual do TM 3.6](https://docs.opensips.org/manual/3-6/modules/tm/#param_wt_timer)

O PCAP tem SHA-256 `c5dcf40d2becc8e032a73b7f78d4e867d42712590c885eb8e0da82198c32dd14`. O hash de `setup-wait-boundary-213a-v2/wait-baseline.sha256` é `7266eca421cfef830e5847c2c168acd1cd219ab59571631c9c4476ef286aebf1`. A primeira fixture falhou antes da captura por presumir que `log_level` já existia. A repetição incluiu a diretiva na configuração do clone.

A revisão pré-diff do QG10 identificou que prolongar o WAIT original também deslocaria a limpeza dos timers do CANCEL. O protótipo compilado usa um slot `CONTEXT_TRAN`, preserva o ponto de limpeza original e permite que o próprio handler reinsira a célula marcada até o prazo absoluto. A variante de laboratório armada no CANCEL tem Build ID `4131bb3fbbb6373d807cd229d20ae33f4aadd26a`. Seu código, patch, binário e log ficam em `setup-wait-tm-prototype-armed`. O índice `SHA256SUMS` tem SHA-256 `6de2e99218f9856bf48f011957aa8ee5f6f7c719ba9867df96a76284883d9e1c`.

O launcher recusou o TM substituído no clone por divergência com o manifesto W2. O índice `setup-wait-boundary-213a-armed/rejected-prototype.sha256` tem SHA-256 `90bc00f14128418649523330d37e2784376473aeb1d9172bf89a3b97703a7cab`. O protótipo passou apenas a compilação. O próximo ensaio exige empacotar o TM experimental com identidade própria pelo fluxo de build coordenado e comparar, na mesma bancada, uma célula marcada e outra comum. Verificar o recebimento depois do WAIT nativo e a remoção após o prazo adicional. O ACK e o BYE do diálogo tardio ainda exigem a integração com o B2BUA.

#### Bundle experimental com retenção por transação

A receita `setup-wait-lab-bundle-v2/build.sh` montou a distribuição `0.1.0~ngid8defer16+waitlab1+w2deferred1` de configuração, OpenSIPS e RTPengine. A versão da primeira tentativa foi recusada pelo empacotador porque o sufixo W2 estava antes do rótulo de laboratório. A versão aceita manteve o sufixo `+w2deferred1`. A receita conferiu os manifestos originais, compareu as bibliotecas dinâmicas do TM e montou os três pacotes pelo contrato W2, com novos hashes. O manifesto experimental tem SHA-256 `abf4a6830cf90465817d5d8693d398b67978f3863cefad8137dfbd1d5238aef5`. O arquivo `bundle-waitlab.tar.gz` tem SHA-256 `bdbd1d7e570693cbbd50116ec036d2f52e568fc408aed4b21c701e78c2b2cd23`. O índice `build-evidence.sha256` tem hash `322623f3f72a1b59490c6b5b78b72891ac5751e3ee0c491c3a8bb2483af89670`.

O comando `unshare --net --mount --propagation private bash harness-setup-wait-paired/run.sh` instalou o bundle em Debian 13 QEMU sem NIC. A validação nativa do par W2 passou, os três pacotes apresentaram a versão de bancada e o SHA-256 do TM instalado conferiu. O hook experimental de CANCEL armou a retenção da transação local pendente. O quadro 34 registrou o 487. As três respostas seguintes tiveram o mesmo Call-ID e CSeq com tags distintas.

| Quadro | Tempo após o 487 | Resultado |
| --- | --- | --- |
| 38 | 2,021 s | O TM encontrou a transação e o callback B2BUA registrou entidade ausente. |
| 39 | 8,059 s | O TM ainda encontrou a transação e o callback B2BUA registrou entidade ausente. No bundle original, a resposta equivalente já falhava no lookup do TM. |
| 40 | 36,026 s | A busca da transação no TM falhou após o prazo adicional de 32 s configurado no protótipo. |

A captura tem SHA-256 `cdf9f3ffa5705fc0cdbadead1ed929288da67096f168f138b07b36c549323bc2`, com zero descartes registrados pelo tcpdump. O controle confirmou zero sessões RTPengine antes e depois e desligamento normal do guest. Os dados ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/setup-wait-paired-evidence`. O índice `verified-wait.sha256` tem SHA-256 `2c230dacdbfd82f879828a8f0ebf7f5a908dedaf872a3086773f515d273ca8c7`.

A prova cobre a janela de lookup do TM em uma transação marcada e compara o resultado com o bundle original. O encerramento SIP ainda requer tratar o 2xx antes de buscar a entidade removida, enviar ACK a cada resposta e um BYE por diálogo confirmado. Também faltam a comparação simultânea com uma transação comum no mesmo processo, a perda do 200 de CANCEL e o teste de áudio no bundle experimental. A candidata de distribuição continua sendo `213a9e3e`.

#### ACK e BYE tardios no bundle de bancada

Instalação isolada em Debian 13 QEMU sem NIC com a versão pareada `0.1.0~ngid8defer16+latelab1+w2deferred1`, manifesto `e9cb308491e671153336fdab3a45068c79ec8e4408c0c3a51380c29954767cac`. O arquivo `setup-late-dialog-lab-bundle-v1/bundle-latelab.tar.gz` tem SHA-256 `4f575c1eaf873bf01b3ba05cc020f7926365c8652b20d0c221fcbb0432bb0dc3`. O índice de build tem SHA-256 `317d5517b0cc322e781358a2bef65993c811878a9163bbd54cb5a7cdfe29965a`. O TM carregado conferiu com o Build ID `22012043df71db9ab2d923efda9e9d4b2b62d513`. O protótipo intercepta a seleção de resposta local quando a transação está marcada para encerramento, recompõe o diálogo UDP e reserva um BYE por tag. O envio fica fora do lock de respostas.

O comando `unshare --net --mount --propagation private bash harness-late-dialog-v1/run.sh` executou uma chamada com oferta de SDP no INVITE e dois diálogos tardios simulados pela operadora alternativa. O script `read-close.py` correlacionou Call-ID, tags, CSeq, branch e direção no PCAP. O chamador recebeu 408 e nenhum 2xx de INVITE. O RTPengine apresentou zero sessões no início e no final e o tcpdump registrou zero descartes.

| To-tag | Quadros 200 do INVITE | Quadros ACK | Quadro BYE e resposta 200 |
| --- | --- | --- | --- |
| within-wait | 38 e 42 | 39 e 43 | 40 e 41 |
| after-wait | 44 | 45 | 46 e 47 |
| after-retention | 48 | Vazio após expiração da transação | Vazio após expiração da transação |

O PCAP tem SHA-256 `e4b54f297588fcf7f884f83a04df9a6edc37d60f8d56d25b5c77cffc30228469`. A evidência fica em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/setup-late-dialog-evidence-v1`. O índice `verified-close.sha256` tem SHA-256 `b05cdf99f084eef349ae98be16c14ec7fb5bd2205114a1c557f7f67ec57c0762`.

A revisão independente encontrou condições pendentes para integração. O armamento experimental usa o CANCEL genérico e deve passar para o caminho que confirma o abandono do INVITE inicial por expiração. A reconstrução precisa validar a identidade e o CSeq contra o INVITE transmitido e limitar destinos conforme a política do trunk. Falhas de reconstrução, envio ou capacidade da tabela exigem tratamento explícito. Ainda é preciso testar Contact e Record-Route distintos, transporte, CANCEL sem resposta e transação comum concorrente. O protótipo permanece no bundle de bancada, com a candidata de distribuição em `213a9e3e`.

#### Armamento explícito na expiração em bancada

O bundle de laboratório `8d8daf95979cdb92e89ef959999019e386ddebdb76d3c8eb96e6fa11c2e1751f` reuniu TM, B2B Entities e B2B Logic recompilados. Os pacotes pareados usam `0.1.0~ngid8defer16+ownerlab1+w2deferred1`. O tar `setup-owner-lab-bundle-v1/bundle-ownerlab.tar.gz` tem SHA-256 `420fc02612112aec24e15a50f736760a77ea550c2d98c665e0ba36c205cf3de0`. O comando `unshare --net --mount --propagation private bash harness-late-owner-v1/run.sh` instalou o bundle em Debian 13 QEMU sem NIC e verificou os três módulos instalados.

Na fixture, o armamento saiu da função genérica de CANCEL e passou a ser solicitado pelo cleaner do B2BL, com opt-in de bancada. A marca é decidida na trava de resposta do TM. Quando o TM já selecionou 2xx, o retorno específico indica ao cleaner que preserve a tupla para o callback. Para o diálogo tardio UDP, o verificador do TM compara origem IP e porta, Call-ID, CSeq, URIs e From-tag com o INVITE transmitido.

| Controle | Resultado |
| --- | --- |
| CANCEL comum antes do prazo | 200 para CANCEL, 487 para INVITE e ACK na saída. Sem 408 ou BYE. O journal registrou uma única marca de abandono nos dois casos, na chamada que expirou. |
| 2xx com From-tag divergente | Quadro 44. A validação registrou divergência. Nenhum ACK ou BYE para essa tag. |
| 2xx válidos dentro da retenção | Quadros 40 e 45 receberam ACK nos quadros 41 e 46 e um BYE no quadro 42 com 200 no 43. A segunda tag recebeu ACK no quadro 48 e BYE no 49 com 200 no 50. |
| 2xx após a retenção | Quadro 51. A transação já havia saído da tabela do TM. |

O verificador também confirmou 408 e ausência de 2xx de INVITE no ingresso da chamada expirada. As duas capturas registraram zero descartes e o RTPengine iniciou e terminou cada caso com zero sessões. SHA-256 dos PCAPs do CANCEL comum e do timeout, respectivamente, `d1eb23c045f2853cf49f73ce497548b273c373da51a95215f1ae4f4a18146a8f` e `c3cb1e6b443ce7f9c8ad19b2b97130edc75c7d4d004ad4574eaa828223ef5292`. O índice `verified-owner.sha256` está em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/setup-late-owner-evidence-v1` e tem SHA-256 `3dae54c0f9711d52f70f7c43a7613447b57a7c1b9e9a83c4ddc8822329cb29b4`.

A revisão encontrou uma janela em que o B2BE confirma a perna e libera a referência `uac_tran` antes de o callback atualizar a tupla B2BL. Nessa janela, o helper ainda pode retornar 0 e o cleaner apagar a tupla que pertence ao callback vencedor. A próxima prova deve reter o callback nessa janela e confirmar que o cleaner preserva a chamada. O filtro de identidade também roda depois da atualização do estado no TM. O resultado do quadro 44 comprova a ausência de saída SIP para a identidade divergente. Ainda falta validar antes da atualização da transação e conferir os destinos derivados de Contact e Record-Route conforme a política do trunk. O protótipo permanece restrito à bancada.

#### Corrida entre confirmação B2BE e expiração B2BL

O teste A/B usou o manifesto de bancada `e56f1c4239cca077ba0926b1ff152d7d80c552f29e03e1c090e98ff60484f2a3`, versão pareada `0.1.0~ngid8defer16+racelab1+w2deferred1`. O comando `unshare --net --mount --propagation private bash harness-expiry-race-v1/run.sh` instalou o bundle em Debian 13 QEMU sem NIC e conferiu os três módulos. A primeira perna de saída recebeu 503. A alternativa respondeu 200 antes do timeout. Uma pausa exclusiva da fixture reteve o callback por cinco segundos após a confirmação no B2BE e após soltar o lock da entidade. O cleaner executou durante essa pausa nos dois casos.

| Caso | Resultado SIP e estado |
| --- | --- |
| Controle | O 200 da alternativa apareceu no quadro 20. O cleaner removeu a tupla antes de o callback atualizar o B2BL, a origem recebeu 408 no quadro 26 e a perna alternativa foi encerrada. O callback encontrou a tupla ausente ao voltar. |
| Preservação | O helper reconheceu a entidade confirmada sob lock. Quatro varreduras adiaram a remoção. A origem recebeu 200 no quadro 26. Houve ACK nos quadros 27 e 32, BYE nos quadros 34 e 36 e respostas 200 nos quadros 40 e 37. O RTPengine tinha uma sessão ativa antes do BYE e zero após o encerramento. |

O verificador `lab/check-p5-setup-confirm-race.py` aceitou os PCAPs com `--expect expired` e `--expect preserved`, respectivamente. Ele confere Call-IDs distintos, tags, CSeq, sequência de quadros e encerramento nas duas pernas. Os dois casos tiveram zero descartes no tcpdump. A prova observa sinalização e estado NG. A qualidade do áudio e a capacidade exigem outros ensaios. Os dois controles com expectativas invertidas foram recusados. A suíte offline com 133 testes passou. Os índices negative-controls.sha256 e offline.sha256 têm SHA-256 3c906d07494ccf2befa8a4a5b458f847cabb122bdfd4f2813bfae7be46cd398c e 8cfec140901878d925a5dac5d52788a324a0e1374e5f5555851de174843b8668, respectivamente.

As capturas têm SHA-256 `eaa3915000bf636d900a49c6f1df56ace2ad776f3399e048d4e1aaf279abaa6d` no controle e `136d1663c2f959f503a03c63664b2294d39b52bf40d633f022dd11db67365366` na preservação. O índice `verified-race.sha256` tem SHA-256 `acad432f9a45a34e298cb68907fe28177be38268127372fe81d5bb0009edee3a` e está em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/setup-expiry-race-evidence-v1`. O arquivo `setup-expiry-race-lab-bundle-v1/bundle-racelab.tar.gz` tem SHA-256 `cb65df029fb262141b3868c72eef79f895deea14ec4fe4c941d5a74110ff11ed`.

A revisão independente confirmou que o callback nativo `b2b_add_dlginfo` já troca o prazo inicial pelo lifetime da chamada. A decisão experimental preserva apenas os estados vivos confirmados e estabelecidos, sem redefinir esse lifetime. Para integração, resta limitar a espera se o callback nunca retornar, verificar a concorrência com CANCEL em outra célula e separar o hook de pausa dos módulos destinados à distribuição. A validação da resposta antes da atualização do TM e a verificação do destino efetivo a partir de Contact e Record-Route também continuam abertas.

##### Repetição da janela B2BE/B2BL no Ryzen

A proteção de `a363a740` preserva a confirmação por até oito ticks além do prazo de estabelecimento original. O cleaner consulta o estado da entidade sob a trava B2BE. Se a entidade ainda está pendente, o helper adquire a referência do TM pelo par hash/label, solta a trava B2BE, consulta a decisão sob a trava de resposta do TM e libera a referência. O callback publica a nova cópia de diálogo e o lifetime da chamada sob a trava B2BL.

A repetição usou Debian 13 QEMU sem NIC no AMD Ryzen 9 5950X, manifesto `0a2901ce2aea4fc0f2c823b2efeee897b63acfad4bf435bfcfd9e928c56e473e` e Alpha `d0127333`. A configuração gerenciada publicou prazo de 3 s e varredura de 1 s. A build de bancada usou a fonte OpenSIPS 3.6.10 do manifesto de origem `3c1efc45ba181eda6a4e65cb9fb74eb9d9b12872f29ef95ffa615b05dd83dbce`. O injetor pausou somente o diálogo com tag `lab-hold-confirm`, após soltar a trava B2BE, imediatamente antes de publicar no B2BL.

| Cenário | Resultado |
| --- | --- |
| Controle após publicação | A primária respondeu 503, o alternativo completou a chamada e o NG drenou de uma sessão para zero. |
| Pausa de 5 s | Três varreduras preservaram a entidade confirmada. O ingresso recebeu 200 em 7,078 s. As duas pernas completaram ACK e BYE/200. O NG drenou de uma sessão para zero. |
| Pausa de 15 s | Sete varreduras adiaram a remoção. O ingresso recebeu 408/ACK em 10,658 s, antes da retomada do callback. O alternativo completou ACK e BYE/200. A retomada manteve o ingresso encerrado e o NG ficou em zero. |
| Rollback | O módulo e os manifestos anteriores foram restaurados e conferidos. O rollback devolveu o mesmo hash SIP e a chamada direta após o rollback manteve oito amostras PCMA por ponta e zero sessões ao final. |

As duas capturas passaram em `lab/check-p5-setup-confirm-race.py`. Seus SHA-256 são `45091b38e7b7db791439db70cad882cdbe0566c5756ebacc836c802abd5fe633` e `596c6a58ad3de3e8e90772d5ae6c5fc58e4958e1b278061cb599feb5b4bec20e`, respectivamente. O índice `SHA256SUMS` tem hash `7828497aa86cf328912311b88b2a64ee3f48e97e8ac75d3f6bcb9b1dcd9205b0` e está em `LuminorP7Recovery:/root/luminor-p7/p5-b2be-installed.TkGCBJ/evidence`.

O build de laboratório aceita `LUMINOR_OPENSIPS_TEST_P5_B2BE_CONFIRMATION_PAUSE=5` ou `15`, junto com Recovery e W2 diferido. A saída recebe a marca `INSTRUMENTED` e o empacotador de distribuição recusa a opção. QG2, QG3 e QG5 passaram para a janela de handoff UDP IPv4 verificada nesse pacote. O cruzamento de CANCEL com outra chamada e a ordem das mutações transitórias do TM continuam com verificações próprias. QG10 depende da composição e da validação do bundle de distribuição.

#### Destino do 2xx tardio e publicação do diálogo

O bundle experimental `3348fb06e2564276561c80481b6bff89663445cf93f5edcf4ea6091db9f938f3` (`0.1.0~ngid8defer16+guardlab3+w2deferred1`) foi instalado em Debian 13 QEMU isolado. A bancada limitou o encerramento tardio a UDP IPv4 com oferta no INVITE e destino fixado ao peer da tentativa. A validação do protótipo usa o parser SIP nativo e verifica Contact e o conjunto de rotas.

- Na janela WAIT, os quadros 38 e 42 receberam ACK e o único BYE daquele diálogo recebeu 200. Após WAIT, o quadro 44 recebeu ACK e BYE com Route para o mesmo peer, confirmado no quadro 47. O quadro 48, após a retenção, ficou sem saída. Os quatro controles de identidade e destino dos quadros 34 a 37 também ficaram sem saída.
- A captura separada do CANCEL comum confirmou 200/CANCEL e 487/INVITE com ACK nas duas pernas. O verificador `python3 -B lab/check-p5-late-final-destination.py <pcap>` passou na captura de timeout e em 14 regressões offline. O teste correlaciona a transação, as tags, os endpoints e a ordem de ACK, BYE e 200/BYE.
- Os nove arquivos de `verified-destination.sha256` passaram na conferência em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-a028dac2-v4/setup-late-guard-evidence-v3`. O SHA-256 do índice é `faed82f2c702b2dd9bca428bc90b7c38df0082973f547a71c2d9405f914cf060`. As capturas de timeout e CANCEL têm SHA-256 `9183236f855b138429ed021da1a0e8135660d8fd359b86b68d33e8bd5b714820` e `a8f117ddff3b5120783d156fa9bcfca0705c4c6eb2b43a92a1ff5e8b2cc1857f`, respectivamente.

Na base OpenSIPS 3.6.10, `b2b_add_dlginfo` alterava o lifetime antes de localizar a perna e liberava o dlginfo anterior antes da nova alocação. O patch mantém os dados e o prazo anteriores em caso de erro. Após a instalação sob a trava B2BL, libera o objeto substituído e publica o lifetime nativo. A revisão independente conferiu os registrantes do callback, a cópia pertencente ao B2BE e a liberação sob trava. O módulo compilado em overlay no WSL tem SHA-256 `293cb0b06f30135a0fda58671cb2762f7c89fb897790a4678a16361a6324ec00`. O log em `LuminorP7Recovery:/tmp/luminor-p5-dialog-lifetime.8VbyKe/build.log` tem SHA-256 `72eb81e103fbf4991c053c524aa3c6f7d5779d6dcbf6d60769c20d960aea232a`.

O patch de publicação é uma parte da correção. Os resultados UDP pertencem ao bundle experimental anterior. TCP/TLS, oferta tardia, mídia, capacidade e homologação exigem provas próprias.

#### Falha de alocação ao publicar o diálogo

O harness compila `entity_add_dlginfo`, `b2b_add_dlginfo` e a macro `CONT_COPY` extraídas da mesma árvore OpenSIPS 3.6.10. O runner confere a versão em `Makefile.defs`, aplica o patch P5 com fuzz zero em uma cópia temporária e usa o mesmo teste antes e depois. Para repetir em Linux, execute `python3 -B lab/check-p5-dialog-allocation.py CAMINHO_DA_FONTE --sanitize` com a fonte anterior ao patch de publicação do diálogo.

O teste fornece alocador, trava e tabela controlados. A injeção devolve ponteiro nulo na alocação de `entity_add_dlginfo`. O controle retornou erro após liberar o diálogo anterior e alterar o prazo. A candidata manteve o ponteiro, o conteúdo dos três campos e o prazo anterior. Liberou a trava e retornou erro sem liberar o objeto. No retry, instalou uma cópia própria, liberou o objeto substituído uma única vez e publicou o prazo conectado antes de soltar a trava. Também passaram a procura de entidade ausente, o prazo conectado ilimitado e a falha da primeira alocação.

GCC Debian 14.2.0 compilou as execuções nativa e com ASan/UBSan sem recuperação de diagnósticos. A base saiu com código 1 pela perda esperada dos dois valores e a candidata saiu com zero. A revisão independente conferiu a extração e a ausência de leitura do objeto antigo depois da liberação na base conhecida. A suíte Debian offline passou 220 testes de laboratório, cinco auxiliares SIPp, 39 do soak e quatro do contrato POSIX.

O manifesto `LuminorP7Recovery:/root/luminor-p7/p5-dialog-allocation.m9tzf_0x/validated.sha256` foi conferido e tem SHA-256 `95a193e997858aff83f28b403fc034fa0ce0d15cebbfe25fdece8e14654ee4a7`. Ele inclui fontes, patch, compilador e as duas execuções. A prova é do contrato local do callback. O próximo gate acompanha a falha no fluxo SIP de uma build instrumentada, incluindo TM, B2BE e drenagem NG.

#### Failover e corrida no mesmo bundle de bancada

O patch de bancada deriva de `setup-late-guard-build-v3/experimental.patch` (SHA-256 `a0ffc79b5911cfadfeadfcc6301f4cdc608634e518ee6f139734de6f8f164884`). Ele reconhece a perna viva confirmada sob a trava B2BE mesmo quando `uac_tran` já foi solta. Com a varredura de um segundo da fixture, o cleaner pode preservar a chamada enquanto decorrerem menos de oito segundos desde o prazo de setup. A espera usa o prazo original, que o cleaner não atualiza. O callback instala o lifetime nativo após publicar os dados do diálogo.

A receita de laboratório habilita a variante com `LUMINOR_OPENSIPS_TEST_P5_SETUP_LIFECYCLE=1` na build W2 com recuperação. O artefato recebe a marca `INSTRUMENTED` e o empacotador de distribuição recusa essa combinação. Use `cleanup_period=1` e `lab_setup_abandon=1` somente com o perfil da bancada, que oferece SDP no INVITE UDP e mantém o destino depois da validação SIP. A pausa de cinco segundos foi aplicada numa cópia isolada da árvore de fontes para o ensaio.

O Debian 13 QEMU sem NIC instalou o bundle `27698756150896a1bd54287b7596016960c2aa982a40e43c448350a33d753ab8`, versão `0.1.0~ngid8defer16+p5lifelab1+w2deferred1`. A primária respondeu 503 nas duas chamadas. A alternativa confirmou um diálogo em cada caso. O caso normal completou 200/INVITE no quadro 26 e ACK e BYE/200 bilaterais. Com a pausa, o journal registrou três preservações do cleaner e o ingresso também recebeu 200, no quadro 26. As duas capturas passaram em `lab/check-p5-setup-confirm-race.py --expect preserved`, sem descartes. O RTPengine observou uma sessão ativa e drenou para zero após cada BYE. O ensaio verifica sinalização e ciclo da sessão de mídia.

O índice `validated-sha256.txt` tem SHA-256 `b8b9827398ef329ca5bf329645ba00a65c557a6b2ef418a17a581e9680184c89` em `LuminorP7Recovery:/root/luminor-p7/p5-lifecycle-failover.DcVRf2/evidence`. As capturas normal e com pausa têm SHA-256 `d6d3692cc481d27367e6a763f897f961e8b424231fa6038d3e99a39de3cde904` e `c731ee6bbf2f675c7cbb23a32fa56ece0fa8ba66d5d89f7020a829fa776ab4ed`. No WSL, passaram 160 testes de laboratório, cinco de SIPp, doze do harness de soak e quatro do contrato POSIX de roteamento. A suíte de soak aqui exercita o harness.

A revisão identificou uma janela entre a primeira verificação e a seleção no TM. Se o cleaner armar nesse intervalo, a segunda verificação protege a seleção, enquanto timers e callbacks anteriores podem ter avançado. A criação de uma transação BYE também requer confirmação no fio. Para distribuição, falta fechar a janela de seleção e efeitos laterais, limitar a elegibilidade no armamento a INVITE com oferta e verificar envio com falha e os fluxos fora do recorte da fixture.

#### CANCEL durante o callback de confirmação

Um segundo guest do manifesto `27698756` reteve o callback por cinco segundos. A alternativa enviou o 200 de INVITE a 2,114 s da chamada. A origem cancelou a 2,624 s. No ingresso, a captura registrou CANCEL no quadro 24, 200/CANCEL no 26, 487/INVITE no 32 e ACK no 34. Na alternativa, o 200 de INVITE do quadro 21 recebeu ACK no 28, seguido de BYE no 36 e 200/BYE no 38. O RTPengine terminou com zero sessões e o tcpdump não registrou descartes. O 200 de INVITE ficou restrito ao egresso.

A captura está em `LuminorP7Recovery:/root/luminor-p7/p5-lifecycle-cancel.bmgnpb/evidence/evidence/race-cancel/call.pcap`, SHA-256 `c5cec9e8b284b6db11b8215299997584b9e5e31dfac030e734edf8d8a80cbd4d`. A projeção `race-cancel.tsv` tem SHA-256 `bc3b85ffcae052554c581cc1ef58bd0191b656ae4e3bdb7b453cc72e63e4d688`. O cenário cobre CANCEL após o final do egresso e antes da entrega da confirmação ao B2BL.

O verificador `python3 -B lab/check-p5-setup-confirm-race.py --expect canceled <pcap>` aprovou a captura. As 13 regressões offline do verificador passaram, incluindo os modos de preservação e expiração.

#### Expiração com callback retido além do limite

O manifesto experimental `783159fc034209debe288f07719c01c6448f1aad8d9775ee35efb0727867cd66` usou os mesmos patches e uma pausa de 12 segundos na fixture. O failover normal voltou a completar. No cenário com pausa, o 200 da alternativa chegou aos 2,088 s. O cleaner adiou a remoção sete vezes e o ingresso recebeu 408 aos 11,399 s, com ACK no quadro 31. A alternativa recebeu ACK no quadro 34 e BYE no 36, confirmado pelo 200 do quadro 37. O RTPengine voltou a zero e não houve 2xx de INVITE no ingresso até o fim da observação, após o retorno do callback.

O verificador com `--expect expired` passou na captura e a auditoria do BYE confirmou CSeq 3 nos quadros 36 e 37. A captura tem SHA-256 `15ae140c253c68697a603bf2cfd2fee7425dc1cc1b87d7a5b3b3a03626a17cd8`. O índice `validated-sha256.txt`, em `LuminorP7Recovery:/root/luminor-p7/p5-lifecycle-failover.uTpLTL/evidence`, tem SHA-256 `2f3d1331908ed1c53111a06609e1df14a1598116fd21464143892253b6e8d909`.

#### Decisão do 2xx antes da seleção no TM

O módulo experimental reserva o processamento da resposta sob a mesma trava `LOCK_REPLIES` usada pelo cleaner, antes de parar timers ou invocar callbacks. O cleaner pode adiar a expiração enquanto houver um worker nessa etapa. O limite continua vinculado ao prazo original da tupla. A pausa da fixture ocorre depois da reserva e antes da seleção do vencedor no TM.

Quando a expiração vence, o TM encaminha o 2xx à seleção nativa após validar a resposta pelo contexto retido. Esse caminho mantém o encerramento dos timers, a entrada em WAIT e a limpeza posterior da célula. Depois da seleção, o ACK e o BYE usam o contexto retido com o lock liberado e o callback de estabelecimento fica suprimido. O TM mantém a referência da transação durante o processamento. A mudança segue restrita a um INVITE inicial local com oferta SDP em uma perna UDP IPv4.

A configuração de bancada ativa `luminor_cdr_reply` no TM. Um primeiro controle com a elegibilidade limitada a transações sem `onreply` completou o failover, porém ficou fora da corrida instrumentada. A variante atual permite a rota síncrona. Se o processamento entrar em suspensão assíncrona, o handoff devolve a reserva e conserva a referência nativa. A seleção volta a conferir o abandono quando é retomada. [Prova com temporizador nativo](#expiração-durante-a-suspensão-assíncrona-da-resposta).

O manifesto experimental `09a8ee25fbe6797ad83daf5f030783f11f1d6395ea1358dbc24311b62cf66b5f` confirmou a preservação com a rota síncrona. Durante a pausa de cinco segundos o cleaner adiou a remoção três vezes. O 200 da alternativa chegou aos 2,121 s e o da origem, aos 7,147 s. As duas pernas completaram ACK e BYE/200 e o relay passou de uma sessão a zero. O índice `validated-sha256.txt` em `LuminorP7Recovery:/root/luminor-p7/p5-tm-preselect.IKzZr6/evidence` tem SHA-256 `ee872cfea3d36a58b19462fc977da30761137f3af96c0d23c18319145751f16f`.

`lab/inject-p5-setup-selection-pause.py <árvore descartável> --seconds 5` introduz a pausa em uma cópia já preparada com o patch de laboratório. Use 12 segundos para cruzar o limite de preservação. O journal permite cruzar o hash e label do worker pausado com os da remoção da célula TM. O empacotador recusa a opção de instrumentação para distribuição. A referência para o contrato de locks e callbacks é a [fonte OpenSIPS 3.6.10](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/tm/t_reply.c).

O controle de chamada direta usou a imagem `luminor-sbc-lab:candidate-20261224` com OpenSIPS 3.6.10-1 e RTPengine 12.5.1.31-1. Em um contêiner sem rede externa e com PID 1 separado, `LUMINOR_LAB_COLLECT_BASELINE=0 LUMINOR_LAB_P1_NUMBER=7000 bash lab/run-p0-isolated.sh pcma /evidence/direct` confirmou os dois diálogos, 200 pacotes PCMA por ponta sem amostras ausentes, tons de 880 Hz e 440 Hz em 20 de 20 janelas e zero sessões no fim. A captura está em `.worktrees/p5-sip-prototype-input/direct-evidence-20261227/direct/call.pcap`, SHA-256 `8c8a474c08e59de696580e3489a0a446c26db84f2e08e2aa191b3fafeccbb897`. Esse controle usa os módulos instalados na imagem.

#### CANCEL antes da seleção da resposta no TM

O controle em `p5-preselection-cancel.ZmCF6A` reproduziu a falha durante a pausa de cinco segundos. O ingresso recebeu 200/CANCEL e 487/INVITE. Na alternativa, o 200/INVITE não recebeu ACK nem BYE. O PCAP tem SHA-256 `07fef8622a8a3f22bee9e297cdb5abfccf3981c17771404880cd9b50cb43d794` e falhou no verificador de CANCEL concorrente.

No manifesto experimental `f11ea02e4ca34c0f211203a6df204cda64b66342dd80f2c11d3e080001488e35`, o B2BL solicita a retenção ao processar o CANCEL inicial, enquanto a perna alternativa ainda está acessível. O TM só arma essa retenção se um worker já reservou o processamento do 2xx. O CANCEL comum segue a transação nativa.

Em Debian 13 QEMU, o ingresso cancelou aos 2,567 s, cerca de meio segundo após o envio do 200 pela alternativa. A origem completou CANCEL/200 e 487/ACK nos quadros 23/25 e 33/35. A alternativa completou 200/ACK e BYE/200 nos quadros 21/36 e 37/38. O mesmo guest completou o failover normal e o CANCEL comum. O journal registrou um único armamento por CANCEL, os três casos terminaram com zero sessões NG e nenhuma das capturas teve descarte no kernel.

As evidências ficam em `LuminorP7Recovery:/root/luminor-p7/p5-tm-preselect.2HMv1K`. O SHA-256 do PCAP do CANCEL concorrente é `7d8077e6e954b3d797810e8011d61d7893c3345a686cfd79ae88637ac6018314` e o de `evidence/validated-sha256.txt` é `b6dfe46fe153c166f3cbacb29ecf2e594079daf0a45eb83ece5248060a365771`. A fixture comprovou a rota CDR síncrona. A integração ainda exige revisão independente, os controles fora desse recorte e um pacote sem instrumentação.

#### Expiração antes da seleção e remoção da transação TM

O manifesto `5210c488767f5484bf92e4782cc19ed901c77871f39e80f4253b125fe20fda2d` executou o mesmo mecanismo experimental com pausa de 12 s. O 200 saiu da alternativa aos 2,074 s e o cleaner adiou a expiração sete vezes. O 408 chegou ao ingresso aos 11,215 s, seguido do ACK, nos quadros 25 e 26. A alternativa recebeu ACK aos 14,091 s e BYE aos 14,100 s. O 200 confirmou o BYE na mesma transação, nos quadros 33 e 34. O ingresso não recebeu 2xx de INVITE. O failover de controle completou e ambas as chamadas drenaram a zero sessões NG, sem descartes de captura.

O journal ligou a reserva às 15h43min03s e a remoção da célula do hash às 15h43min45s pelo mesmo `hash=64166 label=1761306670`. O armamento de WAIT ocorreu às 15h43min12s. A diferença observada entre armamento e remoção foi de 33 s, com resolução de um segundo no journal. A fixture aguarda o ciclo posterior de WAIT. A remoção do hash comprova o fim da consulta daquela célula nesse ensaio.

Em `LuminorP7Recovery:/root/luminor-p7/p5-tm-preselect.0cQfmF`, o PCAP da expiração tem SHA-256 `5e41b84a5049efeeaf91ae1ea821f18168d49fa12a98fde29325d295068fd9d8`, o índice `evidence/validated-sha256.txt` tem SHA-256 `7997097438330c3cccefe6734182a1b8c740b3114c94f79fef23118abefaeb3b` e `evidence/tm-removal.txt` tem SHA-256 `02cdcea7c81f1d2af15f6050ff7f73c44e14743ba18d1f7128f4e367a5a38798`. As 13 regressões do verificador incluem a falta de BYE e o 200 de outra transação na expiração.

#### Chamada estabelecida durante a expiração de outra tentativa

No mesmo manifesto `5210c488`, a probe de concorrência iniciou a segunda chamada após o ACK na alternativa da primeira. O ingresso da segunda recebeu 408/ACK nos quadros 58/59. Sua alternativa concluiu BYE/200 nos quadros 66/67. O RTPengine manteve o mesmo identificador de sessão da chamada estabelecida. Essa chamada recebeu seu próprio BYE/200 nos quadros 70/76, com drenagem final a zero. A captura teve zero descartes no kernel.

Execute a probe com `python3 -B lab/probe-p5-setup-concurrent.py <diretório-de-evidências> --mode expired` no guest isolado da fixture de 12 s e capture UDP em loopback. O comando `python3 -B lab/check-p5-setup-confirm-race.py <pcap> --concurrent-expiry <result.json>` confere os quatro Call-IDs e a ordem dos dois encerramentos. As 16 regressões do verificador passaram nessa rodada, incluindo a recusa de chamadas sequenciais e IDs repetidos. A prova usa contagem e identidade de sessões. A qualidade RTP e a capacidade têm ensaios próprios.

Os artefatos ficam em `LuminorP7Recovery:/root/luminor-p7/p5-concurrent-expiry.LBXq9b/evidence/evidence/concurrent-expiry`. O PCAP tem SHA-256 `8d81d2d3fd8d1fd7f500c403bc2951f4627c8a5869f28073b35d5e8f6eab6621` e `validated-sha256.txt` tem SHA-256 `e71b954f191aa7a6e207e7c811140ce1ee3be57544510fbebe4366f57897463f`.

#### Chamada estabelecida durante o CANCEL de outra tentativa

No manifesto `f11ea02e`, com a pausa de 5 s, `lab/probe-p5-setup-concurrent.py <diretório-de-evidências> --mode canceled` enviou o CANCEL 507 ms após o 200 da segunda chamada. Nessa chamada, o ingresso completou CANCEL/200 e 487/ACK nos quadros 56/58 e 66/67. A alternativa completou 200/ACK e BYE/200 nos quadros 54/70 e 71/72. O journal registrou um armamento de retenção por CANCEL.

A primeira chamada já tinha ACK nos quadros 27 e 30. Após o encerramento da segunda, o RTPengine retornou apenas o identificador original da primeira sessão. O BYE/200 próprio da primeira veio nos quadros 75/81. O relay drenou a zero e o capturador não registrou descartes. A prova verifica sinalização e identidade de sessão em UDP com SDP PCMA. A qualidade de áudio e a capacidade têm ensaios próprios.

`python3 -B lab/check-p5-setup-confirm-race.py <pcap> --concurrent-cancel <result.json>` passou com a captura real. A variante `--concurrent-expiry` passou com o registro anterior. As 19 regressões offline incluem a ausência de ACK para 487 e o ACK de uma perna da chamada preservada só após a chegada do 2xx da concorrente. Em `LuminorP7Recovery:/root/luminor-p7/p5-concurrent-cancel.kPG0b8/evidence/evidence/concurrent-cancel`, o PCAP tem SHA-256 `a26b3c03ff002502887271972ee3142d6d03f1e2539f0038a9a358852c6e0c61` e `validated-sha256.txt` tem SHA-256 `c8112c77fa378c43f9a9a163a6a19d1cc0dda0d479f99a632f4505d961253390`.

#### Expiração durante a suspensão assíncrona da resposta

O mesmo bundle `f11ea02e` rodou em outro guest Debian 13 com dois temporizadores assíncronos do `cfgutils`. Em uma cópia descartável da configuração do laboratório, `python3 -B lab/inject-p5-setup-async-reply.py <opensips.cfg>` acrescenta `async(usleep(150000), ...)` ao 2xx de controle e `async(sleep(7), ...)` ao marcado para retenção. A rota de retomada executa a lógica CDR existente. O helper gera o trecho conferido no guest e recusa reinjeção.

No controle, a alternativa enviou o 200 aos 2,106 s, o TM suspendeu e retomou a rota e o ingresso recebeu 200 aos 2,317 s. As duas pernas completaram ACK e BYE/200 e o RTPengine passou de uma sessão a zero.

Na variante longa, a instrumentação reteve a resposta por 5 s antes de entrar na rota assíncrona. O journal registrou suspensão às 16h05min07s, armamento do abandono às 16h05min08s e retomada às 16h05min14s. O ingresso recebeu 408/ACK nos quadros 26/27, aos 7,955 s da chamada. A alternativa completou ACK e BYE/200 nos quadros 34/35/36. A remoção da célula ficou registrada às 16h05min41s para o mesmo `hash=48903 label=552390256`. Os dois ensaios terminaram com zero sessões e zero descartes de captura.

Os artefatos ficam em `LuminorP7Recovery:/root/luminor-p7/p5-async-setup.VTAnJN/evidence/evidence`. O índice `validated-sha256.txt` tem SHA-256 `4f085b2f568419e6cc7c3870fb8c5b67cbd4f602088b16c80cd687463f10e2ee`. Os PCAPs de controle e expiração têm SHA-256 `803de22957f09e40d517ad2d8044f39180062f91d05c9d29c6864256f9e3af5d` e `d854082d953e0819a76b461abba66aca68005315cb83f72567c31c294720202e`.

A prova cobre o temporizador nativo e a rota CDR da fixture em UDP. QG4, QG5 e QG10 ainda exigem revisão independente e evidência em pacote sem instrumentação. [Quality First](quality-first.md).

#### CANCEL durante a suspensão assíncrona da resposta

O controle inicial usou `f11ea02e`, prazo de estabelecimento de 12 s, pausa instrumentada de 5 s e temporizador assíncrono de 7 s. O CANCEL saiu aos 9,130 s, durante a suspensão da resposta. O ingresso completou CANCEL/200 e 487/ACK nos quadros 24/26 e 34/35. O journal registrou a retomada, mas nenhum armamento por CANCEL. O verificador registrou falta de ACK e BYE na alternativa. O RTPengine terminou com zero sessões e a captura não teve descartes.

Em `LuminorP7Recovery:/root/luminor-p7/p5-async-cancel.bNBPT4/evidence/evidence/race-cancel`, o PCAP tem SHA-256 `fc8e3b4768714be0028fe0eb332a5a653046804df3bf9ed53ac9692873d6df66` e `validated-sha256.txt` tem SHA-256 `34e47c73923fd07b6de9ef9f02aae47e2800c2a47d03941574a9107c27a18f34`.

O caminho do CANCEL armava a retenção quando um worker detinha a reserva ativa do 2xx. O handoff assíncrono libera essa reserva antes da retomada para permitir que o cleaner aplique o prazo da tentativa. A correção experimental registra a passagem do 2xx para suspensão sob o mesmo lock do TM. O CANCEL considera o registro enquanto a transação ainda aguarda a decisão final. A contagem das reservas ativas continua determinando quanto o cleaner pode adiar a expiração.

O bundle corrigido `e5a2e524b215c6be1526a72d066b139979369a62b92b70b63ea6f385c8a527d5` repetiu o mesmo interleaving. O journal registrou suspensão às 16h20min28s, armamento por CANCEL às 16h20min30s e retomada às 16h20min35s. O ingresso completou CANCEL/200 e 487/ACK nos quadros 24/26 e 34/35. A alternativa completou ACK e BYE/200 nos quadros 38/39/40. A célula saiu do hash às 16h21min02s com o mesmo `hash=31844 label=1292921588`. O CANCEL comum e o failover curto preservaram seus fluxos. Cada chamada terminou com zero sessões, e as três capturas tiveram zero descartes.

Em `LuminorP7Recovery:/root/luminor-p7/p5-async-setup.bBVotd/evidence/evidence`, o PCAP corrigido tem SHA-256 `0b30782c94e113644e68c9cb474219ffd1d789106ed29d4cb637aabef186688f` e `validated-sha256.txt` tem SHA-256 `4b2506779818873226c2bf7d98cb17d6489336d83a944f82af7f44afeb8ea123`.

A regressão de expiração repetiu o bundle corrigido `e5a2e524` em outro guest com o prazo original de 3 s. O ingresso recebeu 408/ACK aos 7,675 s, nos quadros 26/27. A alternativa recebeu ACK e BYE/200 depois da retomada, nos quadros 34/35/36. O journal ligou o armamento às 16h25min50s à remoção às 16h26min21s pelo `hash=41377 label=1411600607`. O failover de controle passou. As duas chamadas encerraram com zero sessões e zero descartes de captura.

Em `LuminorP7Recovery:/root/luminor-p7/p5-async-setup.iSqtM7/evidence/evidence`, o PCAP de expiração tem SHA-256 `1e9392936d3f3bc994db5e30af76eec4768c0e2ba71effe1e04fff9230df699c` e `validated-sha256.txt` tem SHA-256 `5887ecd3e25b3bca52a97c0f859f4a203de34c743a91a687742b347d59dde95f`. O próximo ensaio de SIP deve reunir as variantes assíncronas e as chamadas simultâneas num pacote sem a pausa instrumentada, com revisão do ciclo de vida e dos limites de retenção.

#### Suspensão nativa sem pausa injetada no worker

O bundle experimental `1cb0db93ba6f144d46f278cff33a05d8e35351592ca1445fde5307c7b998e304` compilou os mesmos módulos sem o injetor de pausa. A configuração de bancada preservou o opt-in e usou `cfgutils` para a suspensão real de `onreply`. O empacotador de distribuição recusou a compilação com `LUMINOR_OPENSIPS_TEST_P5_SETUP_LIFECYCLE=1` antes de criar o diretório de saída. O índice desse controle em `/root/luminor-p7/p5-package-guard.ILZZWn` tem SHA-256 `8db1c56bd76c5e0e25ee38227dff0d7fbd5d646e1dc90ce0c3b55f88f3bdb2aa`.

No guest de CANCEL, o failover e o CANCEL comum passaram. Na chamada marcada, o CANCEL saiu aos 4,077 s e recebeu 200 aos 4,081 s. A alternativa completou ACK e BYE/200 após a retomada, mas o ingresso só recebeu 487 aos 13,322 s. O PCAP mede 9.241,868 ms entre CANCEL e 487. O sequenciamento e o encerramento passaram e o limite de 1.000 ms da nova verificação de bancada falhou. A RFC recomenda responder prontamente ao INVITE pendente cancelado. [RFC 3261, seção 9.2](https://www.rfc-editor.org/rfc/rfc3261.html#section-9.2).

O guest de expiração recebeu 408 no ingresso aos 4,025 s e concluiu ACK e BYE/200 na alternativa após a retomada. O failover de controle passou. Os cinco fluxos dos dois guests terminaram com zero sessões e descartes. A compilação dispensou também o log adicional de remoção da célula. A prova de remoção por hash e label fica vinculada ao ensaio instrumentado de `e5a2e524`.

Em `LuminorP7Recovery:/root/luminor-p7/p5-async-setup.rdRUGX/evidence/evidence`, o PCAP de CANCEL tem SHA-256 `11fa645cfd9b820a13c5bba650da8142c1a35b3b24f162bc09d542172c3d90ba` e o índice tem SHA-256 `465fa422e0b4a5167b126ce4773ce031adfffc6326f7328feaea93e6fb979f49`. Em `/root/luminor-p7/p5-async-setup.63QeWv/evidence/evidence`, o PCAP de expiração tem SHA-256 `872845cc4fba653d0b3d9b2cbc54f075ee28429a1405db0589add63efaf59891` e o índice tem SHA-256 `518a4e09a7985f27cae8ede0ebd9a8d2396fa726e297bb901817cb57587dcc99`.

No mesmo bundle `1cb0db93`, um terceiro guest combinou a suspensão nativa de 7 s com chamadas simultâneas e prazo de estabelecimento de 4 s. No caso de expiração, a alternativa completou BYE/200 nos quadros 72/73. No caso de CANCEL, a alternativa também completou BYE/200 nos quadros 72/73. Nos dois casos o RTPengine conservou o identificador da sessão estabelecida até o próprio BYE e drenou a zero depois. As duas capturas tiveram zero descartes. O journal registrou armamento por expiração e por CANCEL.

Em `LuminorP7Recovery:/root/luminor-p7/p5-unpaused-concurrent.NxMcGY/evidence/evidence`, o PCAP de expiração tem SHA-256 `c2b2f152a1dd8dd32c3457af9684686964aa3c45d882f67b28603668d7d1c28e`, o de CANCEL tem SHA-256 `30a82833983a2416fef2afe9841fbb9e7fb6591a1ad3387bfcd0449d069bc6a1` e o índice tem SHA-256 `76bab0c4736007ccece24b9075f6f65eaf36b0184118c40417bcb627069c22c3`.

#### 487 no ingresso ao armar a retenção por CANCEL

A correção experimental envia o 487 pelo B2B após confirmar o armamento da transação de saída. O ingresso fica marcado como encerrado após o envio, e a resposta tardia continua sob responsabilidade do TM. CANCEL comum e re-INVITE continuam seguindo os caminhos nativos.

No bundle `4241873b5985fce98a0c2be74f41551922217b27a5b8b905ae64bf35ff07c147`, o verificador mediu 47,851 ms de CANCEL a 487 nos quadros 24/30. O 200/CANCEL e o ACK do ingresso ficaram nos quadros 26/33. O ACK e o BYE/200 na alternativa ficaram nos quadros 38/39/40, após a retomada do temporizador. `--expect canceled --cancel-budget-ms 1000` passou nessa captura. O CANCEL comum e o failover também passaram. Os três fluxos terminaram com zero sessões e zero descartes de captura.

A comparação também encontrou To tags distintos entre o 200/CANCEL e o 487/INVITE no ingresso, tanto no controle `1cb0db93` quanto no CANCEL comum e no caso corrigido de `4241873b`. A consistência desses tags continua pendente na prova de interoperabilidade. [RFC 3261, seção 9.2](https://www.rfc-editor.org/rfc/rfc3261.html#section-9.2).

Em `LuminorP7Recovery:/root/luminor-p7/p5-async-setup.2pqAjS/evidence/evidence`, o PCAP tem SHA-256 `d53cf3cd3532a1fa50424aa47a142fca281250085b9e4edf27580371b7378f8a`, `validated-sha256.txt` tem SHA-256 `652c01658c61e6b3c5ab5e5a8e46fd8edda0bd970175efbd553d3003bacd3666` e `bounded-verification.sha256` tem SHA-256 `19cbefa194537d1ff988daeb849019d20c3de16dd04a051f9f7c54b15cc7da25`. A suíte Python de laboratório passou 168 testes. Em `/root/luminor-p7/sbc-lab-unittest.pJwu94`, seu índice tem SHA-256 `f899086121b118dae5d889952d08919b3a17826a3beec6174bed66e84107f9f1`.

O mesmo bundle `4241873b` passou CANCEL e expiração com outra chamada estabelecida e prazo de setup de 4 s. No caso cancelado, o ingresso recebeu 487/ACK nos quadros 63/64, com 27,757 ms entre CANCEL e 487. A alternativa completou ACK e BYE/200 depois da retomada. Na expiração, o ingresso recebeu 408/ACK e a alternativa completou o encerramento. Nos dois casos, o relay conservou o identificador da sessão estabelecida até seu próprio BYE e terminou com zero sessões. As duas capturas tiveram zero descartes.

Em `LuminorP7Recovery:/root/luminor-p7/p5-unpaused-concurrent.gOOzzz/evidence/evidence`, os PCAPs de expiração e CANCEL têm SHA-256 `5f23639301241ba4c9dcd94625fd782ce657606a5bcba172f26b222b3e5bc08e` e `64c7f77700bbb86ebd4d780cc1347a95d3e6d9663ca3ad484651f413c4dc4559`. O índice `validated-sha256.txt` tem SHA-256 `89dfb7f5a2bebadfccef75780ab9196c71eb452a3810dc799b4d17788096ad78`.

#### To tag no CANCEL inicial

O bundle experimental `64f4de263d4d7457e9560e3f6b488434594aea631d86429f47054444ffbd1320` usa a tag do diálogo de ingresso ao responder 200 ao CANCEL inicial. O verificador com `--require-cancel-to-tag` reprovou o controle `4241873b` com divergência e passou o caso corrigido. No CANCEL comum, a mesma tag não vazia também apareceu no 200/CANCEL e no 487/INVITE.

Na suspensão nativa, o ingresso completou CANCEL/200 e 487/ACK nos quadros 24/26 e 30/31. O 487 saiu 19,395 ms após o CANCEL neste guest. A alternativa concluiu ACK e BYE/200 nos quadros 38/39/40. O failover curto passou. Os três casos terminaram com zero sessões e zero descartes de captura. Os 169 testes de laboratório passaram.

Em `LuminorP7Recovery:/root/luminor-p7/p5-async-setup.KQc8jZ/evidence/evidence`, os PCAPs de CANCEL durante suspensão e CANCEL comum têm SHA-256 `d794e4aac14ffc967f41d315dc54f297fd823dcad6d4788d3848713cab259c14` e `0f2ed5a2d6a1c7185c7d60ebabecd89b109c6e6ce549a6c61ba60f445a6034b4`. Os índices `validated-sha256.txt` e `bounded-verification.sha256` têm SHA-256 `221fa0719f7778ced775e05af447f45a36fc8eaf163546752be2b0f85b9835f1` e `12dbcfcb0a193e8093ae789fd8b266343897a48234b6a603ba860f55a42718be`. O índice dos testes de laboratório em `/root/luminor-p7/sbc-lab-unittest.1qyEvO` tem SHA-256 `5d3071b2ccd50109aa15c8774db82d333158233a8e780403c2fa731571ac40a0`.

O teste cobre o CANCEL inicial em UDP IPv4. A revisão de ciclo de vida e a avaliação de distribuição continuam abertas.

A suíte Python de laboratório passou seus 166 testes com `python3 -B -m unittest discover -s lab -p 'test_*.py'`. O índice da execução em `LuminorP7Recovery:/root/luminor-p7/p5-final-regression.ckPNNf` tem SHA-256 `ea9cd5c1b347826ded3ca017a413dfc8d3afd41c65e0fbea3ed5368d5eb7c08b`.

## Prévia HMR no console Alpha

No simulador de rotas, selecione **HMR de INVITE inicial** ou **HMR de resposta ao INVITE**. Informe a revisão, o trunk de ingresso e a mensagem SIP. Para resposta, informe também o número recebido no INVITE. A prévia exibe original, resultado, cabeçalhos alterados, mapeamento de código e hashes da revisão. O conteúdo é exibido como texto. A interface preserva CRLF de uma mensagem colada por inteiro enquanto o texto permanecer intacto.

A revisão de frontend `6be1872` passou no build TypeScript 5.9.3 e Vite 7.3.8, além de cinco testes em Chrome 158 via Playwright com fixtures, incluindo autenticação, simulador anterior, limite UTF-8 e validação 422. Na API real do Alpha, a revisão de demonstração 8 confirmou uma adição no INVITE, uma adição na resposta, 503 → 502, os dois hashes da revisão, erro 422 e revogação no logout. O rascunho permaneceu sem publicação nas engines.

## Falha de conexão TCP durante o INVITE inicial

Em contêiner Debian 13 amd64 sem rede externa, o core OpenSIPS 3.6.10 e os módulos pareados do bundle `629a8018` completaram o controle TCP com 503 do primário e atendimento no alternativo. Os dois sentidos entregaram áudio PCMA com os tons esperados e o RTPengine drenou após BYE.

A regressão usa `lab/verify-p5-failover.sh` com `LUMINOR_LAB_COMPILED=1` e `LUMINOR_LAB_SIP_TRANSPORT=tcp`. A combinação de `LUMINOR_LAB_FAILOVER_TCP_FAULT` com `LUMINOR_LAB_FAILOVER_TIMEOUT_RETRY` define o cenário.

| Falha primária | Retry | Resultado observado |
|---|---|---|
| `refused` | `0` | SYN/RST no primário no quadro 11. O ingresso recebeu 408 no quadro 14 e enviou o ACK correspondente no quadro 16. Nenhuma tentativa no alternativo. |
| `refused` | `1` | SYN/RST no quadro 11 e um único INVITE ao alternativo no quadro 19. |
| `closed` | `1` | O primário aceitou a conexão, recebeu o INVITE completo e enviou FIN no quadro 15 sem resposta SIP. Um único INVITE ao alternativo no quadro 25. |

Nos dois cenários com atendimento, as pernas completaram 200/ACK e BYE/200, com 20 de 20 janelas de tom PCMA por ponta. Os três casos de falha terminaram com zero sessões NG e zero descartes de captura. O verificador `lab/check-p1-tcp-failure.py` correlaciona a identidade SIP ao evento TCP. O intervalo observado de cerca de 31 s vem do temporizador nativo da transação nessa bancada. O prazo gerenciado da fixture UDP e a falha equivalente em TLS seguem com verificações próprias.

O índice `LuminorP7Recovery:/root/luminor-p7/p1-tcp-transport.ouaPF7/validated-sha256.txt` conferiu com SHA-256 `56f5ee516c9e21e89faba36840b6bb64d6b0e099677305e02dab5f7941803188`. Ele vincula a captura do controle 503, os três índices de falha e os hashes das engines.

## Conexão recusada no INVITE inicial em TLS

O controle com 503 explícito do primário completou o failover no mesmo contêiner Debian 13 e com os mesmos pacotes OpenSIPS e RTPengine do bundle `629a8018`. Para a recusa de conexão, execute `lab/verify-p5-failover.sh` com `LUMINOR_LAB_COMPILED=1`, `LUMINOR_LAB_SIP_TRANSPORT=tls`, `LUMINOR_LAB_FAILOVER_TCP_FAULT=refused` e `LUMINOR_LAB_FAILOVER_TIMEOUT_RETRY=0` ou `1`. A fixture preserva a configuração TLS do primário e deixa a porta `.30:5061` sem listener.

| Política | Resultado |
|---|---|
| Retry apenas por 503 | TLS 1.3 no ingresso, RST no primário no quadro 24, 408 e ACK correspondentes nos quadros 30 e 32. Nenhum SYN ao alternativo. |
| Retry por 408 | RST no quadro 24, ClientHello ao alternativo no quadro 33 e um único INVITE no quadro 43. TLS 1.3 no alternativo, 200/ACK e BYE/200 em ambas as pernas. Cada ponta recebeu 200 pacotes PCMA, com 20 de 20 janelas de tom e sem amostras ausentes. |

O prazo entre RST e 408 ou INVITE alternativo foi de aproximadamente 30,6 s nos dois casos. Ao fim de cada caso, a lista NG ficou vazia e o tcpdump registrou zero descartes. A captura cruza SYN/RST e ClientHello na porta 5061 com o SIP das conexões locais do adaptador SIPp nas portas 5070 e 5071. O cenário cobre a falha antes do handshake do primário.

O índice `LuminorP7Recovery:/root/luminor-p7/p1-tls-transport.SX4gMS/validated-sha256.txt` conferiu com SHA-256 `20ae01dd3187c500caaa7364f1a376bd3f9f1b530584f3b9562809aebc37fc3a`. O oráculo final reproduziu os resultados nos dois PCAPs TLS e nos três PCAPs de falha TCP.

## Conexão TLS fechada depois do INVITE

No mesmo contêiner Debian 13 com o bundle `629a8018`, o controle com 503 do primário passou. Para simular o fechamento, use `lab/verify-p5-failover.sh` com `LUMINOR_LAB_COMPILED=1`, `LUMINOR_LAB_SIP_TRANSPORT=tls`, `LUMINOR_LAB_FAILOVER_TCP_FAULT=closed` e `LUMINOR_LAB_FAILOVER_TIMEOUT_RETRY=0` ou `1`. O receptor local do primário leu o INVITE e o corpo completo na porta 5071 e encerrou o envio sem produzir resposta SIP. O adaptador propagou o fechamento ao fluxo TLS 1.3 da porta 5061.

Nos dois PCAPs, o FIN local do primário foi o quadro 38 e o FIN no mesmo fluxo TLS que recebeu o ClientHello foi o quadro 44. Com a política restrita a 503, o 408 entrou no quadro 51 após 30,565 s, o ACK correspondente no 53 e o alternativo ficou sem conexão. Permitindo 408, o alternativo negociou TLS 1.3 e recebeu um único INVITE no quadro 64 após 30,491 s. As duas pernas completaram 200/ACK e BYE/200. Cada ponta recebeu 200 pacotes PCMA, com 20 de 20 janelas de tom e zero amostras ausentes. Os dois casos de fechamento terminaram sem sessões NG ou descartes de captura.

O índice `LuminorP7Recovery:/root/luminor-p7/p1-tls-closed.PoARFm/validated-sha256.txt` conferiu com SHA-256 `a85e5ef7c6e6b7fea72a8115fb43df4412edba07e28add2f0789dd57e5fdc0ca`. O verificador final reaplicou as asserções aos sete PCAPs de falha TCP e TLS. A bancada cobre um primário sem resposta SIP até o fechamento. Os cenários de 2xx já transmitido e encerramento de chamada estabelecida têm regressões próprias. A repetição no bundle instalado confirmou publicação, rollback, SIP Ladder e Routing Trace no PostgreSQL. [Prova integrada](../installation/v0.1.0-qualification-report.md#failover-tls-gerenciado-no-bundle-instalado).
