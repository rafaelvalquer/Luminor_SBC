# Perfis de mídia da P2

O compilador de trunks aceita perfis de mídia reutilizáveis. Cada rota pode escolher o transporte RTP de cada perna. O OpenSIPS envia a política ao RTPengine quando inicia o diálogo, e o relay mantém essa política durante a sessão.

Use o perfil TLS mútuo do [guia da P1](trunks-p1.md). Acrescente o objeto `media_profiles` ao perfil e selecione o perfil nas rotas:

```json
"media_profiles": {
  "rtp_to_sdes": {"caller": "rtp", "callee": "sdes"},
  "sdes_both": {"caller": "sdes", "callee": "sdes"}
},
"routes": [
  {"inbound": "pbx", "outbound": "operator_a", "number": "7000", "media_profile": "rtp_to_sdes"},
  {"inbound": "pbx", "outbound": "operator_b", "number": "7001", "media_profile": "sdes_both"}
]
```

`rtp` solicita `RTP/AVP` e `sdes` solicita `RTP/SAVP` com SDES. Uma rota que use SDES exige TLS nas duas pernas para proteger a troca de chaves no SDP. Rotas sem `media_profile` conservam a negociação anterior. Quando o perfil exige SDES no ingresso, o OpenSIPS valida a oferta antes de reservar mídia ou abrir a perna de saída. Em rotas com SDES, o B2BUA valida o transporte de cada fluxo ativo da resposta inicial no egresso e suprime respostas provisórias com SDP. Após o estabelecimento, cada ponta pode iniciar re-INVITE com SDP compatível com o transporte da sua perna e a lista de codecs do perfil. Ofertas incompatíveis recebem 488. Re-INVITE sem SDP e UPDATE com SDP recebem 488 nas chamadas com SDES.

## Evidências da bancada

1. Compile a configuração e suba as engines no Debian 13. Use endpoints que verifiquem certificados TLS e suportem SDES nas pernas configuradas.
2. Disque 7000 com PCMA e confirme RTP na perna de entrada e SRTP na perna de saída. Disque 7001 e confirme SRTP nas duas pernas.
3. Gere tons diferentes e valide o áudio decodificado em ambos os endpoints. Para a perna SRTP, use áudio recebido pelo cliente ou uma captura decodificada na bancada com chave temporária. Remova chaves do material compartilhado.
4. Repita com um endpoint de saída que só ofereça RTP e confirme se a rota SDES rejeita a negociação incompatível. Confira ainda o encerramento por BYE e a liberação da sessão com a sonda NG.

### Conversão fixa G.711 e G.722

Com o trio W2 v5 ativo, um perfil RTP/RTP pode converter entre G.722 e PCMA ou PCMU em qualquer orientação. O exemplo recebe PCMA e anuncia G.722 ao tronco. Para inverter o sentido, troque os valores de `allowed_codecs` e `transcode_to`. A rota seleciona o perfil pelo nome em `media_profile`.

```json
{
  "caller": "rtp",
  "callee": "rtp",
  "allowed_codecs": ["PCMA"],
  "transcode_to": "G722",
  "strict_rtp_payloads": true,
  "telephone_event": false
}
```

O perfil usa a engine padrão. O G.722 aparece no SDP como payload estático 9, com relógio RTP de 8 kHz e um canal. Nas reofertas, preserve o payload negociado, os endereços e as portas. O Node Agent seleciona o contrato v5 pela capacidade do trio instalado. [Pacotes W2](../installation/config-deb.md#preflight-do-par-de-engines-w2) · [Evidência SIP e NG](../installation/v0.1.0-qualification-report.md#publicação-recuperação-e-rollback-da-conversão-fixa-instalada)

### Recusa de resposta incompatível em rota direta

Em 29/11/2026, a primeira chamada de controle recebeu 200 com o tronco em RTP/AVP apesar de o perfil exigir SDES. O compilador passou a usar a validação B2BUA da resposta inicial para todas as rotas que exigem SDES no egresso. No contêiner Debian 13.7 amd64 usado no [ensaio SDES](routing-p5.md#sdes-nas-duas-pernas), RTP/AVP e chave SDES inválida passaram a resultar em 488 com ACK no chamador, ACK e BYE no tronco e zero sessões NG. O controle com chaves válidas preservou dois diálogos TLS, áudio PCMA autenticado nas duas pernas e limpeza por BYE.

Com os módulos candidatos, execute `sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_REJECT_SDES_ANSWER=1 bash lab/run-p1-tls-isolated.sh /var/tmp/luminor-direto-rtp sdes-both`. Para repetir com chave inválida, use `LUMINOR_LAB_REJECT_SDES_ANSWER=bad-key` e outro diretório.

| Ensaio em `/var/tmp` do contêiner | SHA-256 de `call/call.pcap` |
| --- | --- |
| `luminor-p2-direct-plain` | `a0b73b29730be2d1652f957f19cf4f2b6afc27e51f55bc9186a7cb90a4951a97` |
| `luminor-p2-direct-bad-key` | `57ee50d3f413c631a3267ca2aa1802079522fcf29f3dc5df9e00d9cabe9c0baa` |
| `luminor-p2-direct-success` | `d29509fa6adc19b93056d9b27da312222b720c8004d49b697d469e861f4c067d` |

Passaram as regressões de SDES apenas no ingresso, SDES duplo com dois retries, preservação do cabeçalho configurado na resposta 486, mapeamento de 503 para 502 após esgotar alternativas e os quatro testes offline dos utilitários de captura.

### Recusa de oferta incompatível no ingresso

Em 29/11/2026, no contêiner Debian 13.7 amd64 sem rede externa, o controle anterior à correção tentou abrir uma conexão com o tronco de saída após receber RTP/AVP em uma rota que exigia SDES. A correção reutiliza o validador do B2BUA para exigir RTP/SAVP e chave SDES em cada fluxo ativo da oferta, incluindo pelo menos um fluxo de áudio. A recusa ocorre antes do RTPengine. Instale um pacote de módulos que exporte `b2b_has_valid_sdes()` antes de aplicar a nova configuração em rotas com SDES no ingresso.

Para reproduzir, use os módulos extraídos do pacote `0.1.0-lab7` com o OpenSIPS 3.6.10-1 e diretórios de saída distintos.

```bash
for variant in plain no-key bad-key mixed empty; do
  sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_OFFER="$variant" \
    bash lab/run-p1-tls-isolated.sh "/var/tmp/luminor-sdes-offer-$variant" sdes-ingress
done
```

Nos cinco casos, o chamador recebeu 488 e confirmou com ACK. O PCAP não registrou tráfego com o tronco de saída, mídia do chamador ou datagramas para o controle NG durante a tentativa. A consulta posterior retornou zero sessões. Os diretórios `plain`, `no-key`, `bad-key`, `mixed` e `empty` em `/var/tmp/luminor-sdes-offer-check` do contêiner `luminor-sbc-lab-tests-20261129` contêm PCAP, `SHA256SUMS` e o resultado NG. O SHA-256 do `.deb` testado em `/var/tmp/luminor-sdes-offer-lab7` é `938bc4afe0e0fbf9177f47d358ec6f7b2456eb06eec40835a7ae597f6345b2bd`. Os hashes dos quatro módulos extraídos conferiram com o manifesto do pacote.

O carregador do instalador aprovou a configuração com os módulos do `.deb`. As regressões confirmaram SDES no ingresso com RTP no egresso, SDES nas duas pernas, dois destinos alternativos após 503, recusa de resposta com chave inválida e failover em UDP. Os casos válidos completaram 200 pacotes PCMA por sentido e os tons esperados. Também passaram quatro testes offline dos utilitários de captura.

### Preservação da mídia na recusa de re-INVITE

O ensaio inicia a chamada e verifica quatro segundos de áudio PCMA. O chamador tenta trocar SRTP por RTP/AVP no mesmo diálogo. Depois de receber 488 e enviar ACK, as pontas trocam mais 200 pacotes por sentido. O destino verifica que o re-INVITE não chegou à sua perna. O chamador autentica SRTP novamente e os dois arquivos de áudio confirmam os tons esperados antes e depois da recusa. O BYE libera a sessão NG.

No contêiner Debian 13.7 amd64 sem rede externa, esse teste passou em rota direta com SDES apenas no ingresso, rota direta com SDES nas duas pernas e rota SDES nas duas pernas com dois destinos alternativos. A rota direta que usava SDES apenas no ingresso passou a usar a mesma política B2BUA das demais rotas SDES. Para repetir o primeiro caso com os módulos do pacote `0.1.0-lab7`:

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE=reject-offer \
  bash lab/run-p1-tls-isolated.sh /var/tmp/luminor-reinvite-ingress sdes-ingress
```

| Ensaio em `/var/tmp/luminor-reinvite-policy` do contêiner | SHA-256 de `call/call.pcap` |
| --- | --- |
| `ingress` | `d56c8ffaadcfe051fea6c9ee9590cd2ae6fd2bfbf893c02e42787e204b21d6ec` |
| `both` | `ec8349daa2a74bfe80f0a7736bd302af9934841e74f7acafc9a27c4beff1d23a` |
| `retry` | `043edd46e39ca0df4d6eee7d8d05ae37bf7335945f22cdc54cd661cb63536e73` |

### Re-INVITE compatível e perda de ancoragem

O modo de laboratório `LUMINOR_LAB_SDES_REINVITE=compatible` envia uma nova oferta RTP/SAVP no diálogo com a versão SDP incrementada. O teste exige 200 correspondente ao re-INVITE, ACK em ambas as pernas e mais 200 pacotes PCMA autenticados por ponta. A configuração publicada devolveu 488 em `/var/tmp/luminor-reinvite-compatible-baseline`.

Uma configuração temporária do contêiner permitiu o re-INVITE com oferta SDES válida. O teste passou em rota direta e após dois destinos alternativos, com tons em 20/20 janelas nas duas pontas e zero sessões após BYE. Em outro ensaio da mesma cópia, a suspensão do processo RTPengine da chamada provocou timeout no controle NG. O tronco recebeu o SDP com o IP e a porta originais do chamador.

| Ensaio em `/var/tmp` do contêiner | SHA-256 de `call/call.pcap` |
| --- | --- |
| `luminor-reinvite-trial/run` | `35530a08c28edd839b7cce8d1dd490bb6bb7f4b7c610334d8d7eb09e5995d6e7` |
| `luminor-reinvite-vetted-trial/retry` | `09a36341aa5c14238d8e887188ec50ac949e1b235ae20c093953f472aa46ce4a` |
| `luminor-reinvite-vetted-trial/relay-stop` | `de9f1f5037b36f2f763189b98e9138c59420717a2b8d6317e7f1fa9f1a46a2ba` |

#### Timeout do RTPengine durante a oferta

Os módulos `0.1.0-lab8` impedem que o TM transmita um INVITE com SDP quando a sessão ancorada não pode ser localizada ou o callback do RTP Relay falha. O B2BUA devolve 503 ao originador quando o envio do re-INVITE falha entre as duas pernas estabelecidas.

Em 29/11/2026, o modo de laboratório `relay-timeout` suspendeu apenas o processo RTPengine do namespace de teste durante uma oferta SDES válida. Com os módulos anteriores o destino registrou um INVITE indevido. Com `lab8`, o NG confirmou timeout, o chamador recebeu 503 e enviou ACK, e o destino verificou que nenhum re-INVITE chegou. Após a retomada do processo, cada ponta autenticou 200 pacotes PCMA, confirmados pelos tons de 440 e 880 Hz em 20/20 janelas. O BYE deixou a lista NG vazia.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE=relay-timeout \
  bash lab/run-p1-tls-isolated.sh /var/tmp/luminor-reinvite-timeout sdes-both
```

| Ensaio em `/var/tmp` do contêiner | SHA-256 de `call/call.pcap` |
| --- | --- |
| `luminor-reinvite-lab7-timeout` | `2e4ed4a528875826c5c9126ef494ca2d9ddf1a63eb4b2477b0a5ed19becca5b0` |
| `luminor-reinvite-lab8-timeout` | `5f7c177765b5d66c57bcfba28939721443976522fc5f53d5c399b27d213bf153` |

O `.deb` em `/var/tmp/luminor-reinvite-lab8` do contêiner `luminor-sbc-lab-tests-20261129` tem SHA-256 `d77a66cf39e9b9657d7bccdfca663a60e374e43bf9c19276b3630856477f6413`. Os quatro módulos extraídos conferiram com o manifesto. Passaram a validação de configuração pelo instalador, as regressões de bloqueio de failover com 503, CANCEL, mídia em UDP e TLS, SDES em rota direta e quatro testes offline dos utilitários de captura. Com `lab8` na cópia experimental, os controles de re-INVITE válido continuaram passando em rota direta e com dois destinos alternativos. Os artefatos estão em `/var/tmp/luminor-reinvite-lab8-compatible`.

#### Timeout do RTPengine durante a resposta

O pacote `0.1.0-lab9` suprime o 2xx quando a ancoragem de uma resposta com SDP falha no re-INVITE. O TM envia 503 sem SDP. O B2BUA confirma o 2xx do tronco com ACK e envia BYE nas duas pernas. O compilador gera um domínio cliente TLS de retorno limitado aos endereços e portas dos trunks TLS de ingresso. As conexões de retorno verificam o certificado com a CA de ingresso.

No contêiner Debian 13.7 amd64 sem rede externa, o pacote `lab8` deixou chegar um 200 ao chamador após o timeout do RTPengine durante a resposta. Com `lab9`, o chamador recebeu 503 sem SDP e enviou ACK. As duas pontas receberam BYE e responderam 200. A tentativa de remoção encontrou o proxy indisponível e o RTPengine liberou a sessão por expiração usando os timeouts de cinco segundos do ensaio. A consulta NG confirmou zero sessões. A duração de expiração em produção depende dos parâmetros do RTPengine.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE=answer-timeout \
  bash lab/run-p1-tls-isolated.sh /var/tmp/luminor-reinvite-answer-timeout sdes-both
```

O `.deb` validado está em `/var/tmp/luminor-reinvite-lab9-verified` do contêiner `luminor-sbc-lab-tests-20261129`. Seu SHA-256 é `26934d50e2dc79729408910a9f4c920bf422eb8dcde32b71e1f3939495cc0a11`. Os quatro módulos extraídos conferiram com o manifesto. O controle `lab8` está em `/var/tmp/luminor-reinvite-lab8-answer-timeout`, com SHA-256 `504eba2c270984904f3e9198ee93d10546fe22e77ca9a9ee2e58ec25f70953a3` no PCAP. O PCAP de `lab9` em `/var/tmp/luminor-reinvite-lab9-verified-calls/answer` tem SHA-256 `0bb4281d69945b4e12699832a83cd8918af92aa1f664efa1a98207e8c2e163b4`.

Passaram as regressões de timeout da oferta, recusa de oferta em diálogo, certificado inválido, resposta inicial SDES com chave inválida, failover em TLS e UDP, CANCEL, validação pelo instalador e quatro testes offline de captura.

#### Recusa de renegociação pelo tronco

Em 30/11/2026, a cópia experimental em `/var/tmp/luminor-reinvite-rejected-by-peer/direct` repassou o 488 do tronco e entregou mais 200 pacotes PCMA autenticados por sentido. Após BYE, a consulta NG ainda mostrou uma sessão e o OpenSIPS registrou uma falha de segmentação no encerramento. SHA-256 do PCAP `3190fef07d7d8c0d9c8ca15d3cf54f5ce4fb5f57f89c12dbdd8014c341041d9b`.

O pacote `0.1.0-lab10` conserva o contexto de mídia estabelecido ao receber um 488 de renegociação. O OpenSIPS mantém em memória o SDP confirmado de cada perna e reaplica ao RTPengine a última oferta e resposta aceitas. O compilador usa `port-latching` para manter as portas locais SDES durante a troca. O RTPengine `12.5.1.31-1` da bancada respondeu `Unrecognized command` a uma consulta de rollback NG. [Protocolo NG da versão 12.5.1.31](https://raw.githubusercontent.com/sipwise/rtpengine/mr12.5.1.31/docs/ng_control_protocol.md)

Com `lab10`, o 488 chegou ao chamador e houve ACK nas duas pernas. No cenário que ofereceu outra porta e outra chave, o PCAP confirmou que o RTPengine recebeu a porta proposta e depois a porta original novamente. Os endpoints autenticaram 200 pacotes PCMA por sentido com as chaves anteriores. O BYE deixou zero sessões NG e o OpenSIPS encerrou sem falha no cenário direto. A repetição experimental após dois retries preservou a mídia e passou na consulta NG.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE=peer-reject-change \
  bash lab/run-p1-tls-isolated.sh /var/tmp/luminor-peer-reject-change sdes-both
```

Para a oferta com porta e chave equivalentes, use o modo `peer-reject`. O PCAP com o controle NG pode conter SDP e chaves efêmeras. Os artefatos da bancada ficaram em diretório restrito no contêiner `luminor-sbc-lab-tests-20261129`.

| Ensaio em `/var/tmp` do contêiner | SHA-256 de `call/call.pcap` |
| --- | --- |
| `luminor-reinvite-lab10-calls/peer-reject` | `12cdc9c6cca6b67e4c6190dcbfcdde1bbaee3311cd9120d4021af6bb14ffa569` |
| `luminor-reinvite-lab10-calls/peer-reject-change` | `d6dfcb5c7eebc7400a3cd342e4b429a33c3b5724b42c1bfac3608f13d125c6d7` |
| `luminor-reinvite-lab10-failover/peer-reject-change` | `a79352ea558c52925271e05442cf08021b8ed52897e02bf940d66dadd69d78c7` |

O pacote em `/var/tmp/luminor-reinvite-lab10-verified` tem SHA-256 `82d40cc4f0af59d98eb89a6bdf2c38145e1a909fe0416ffb15b81b423ff19644`. Os quatro módulos extraídos conferiram com o manifesto. Passaram o controle de re-INVITE compatível após dois retries, os timeouts de ancoragem da oferta e da resposta, a recusa de chave inválida na resposta inicial, CANCEL, failover UDP, validação pelo instalador e quatro testes offline de captura.

#### Resposta 2xx incompatível e timeout do tronco

No contêiner Debian 13.7 amd64 sem rede externa, `lab10` repassou 200 ao chamador quando o tronco respondeu ao re-INVITE com RTP/AVP. Com `lab11`, a validação de SDES segue a política da perna que respondeu. RTP/AVP, chave inválida e 200 sem SDP resultaram em 488 sem SDP com ACK do chamador. O tronco recebeu ACK para seu 200, as duas pontas receberam BYE e a lista NG ficou vazia. As capturas confirmaram que o RTPengine recebeu apenas a resposta de mídia da chamada inicial.

Quando o chamador ofertou uma nova porta e o tronco ficou em silêncio, o chamador recebeu 408 sem SDP e confirmou com ACK. Outro ensaio confirmou o encaminhamento de 481 sem SDP, com ACK nas duas pernas. Nos dois casos, o B2BUA enviou BYE às duas pontas, nenhuma resposta de renegociação chegou ao RTPengine e a lista NG ficou vazia. O encerramento segue a recomendação para transações em diálogo. [RFC 3261, seção 12.2.1.2](https://www.rfc-editor.org/rfc/rfc3261.html#section-12.2.1.2)

```bash
for mode in answer-plain answer-bad-key answer-empty answer-silent answer-481; do
  sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE="$mode" \
    bash lab/run-p1-tls-isolated.sh "/var/tmp/luminor-reinvite-$mode" sdes-both
done
```

O pacote `0.1.0-lab11` está em `/var/tmp/luminor-reinvite-lab11-final` do contêiner `luminor-sbc-lab-tests-20261129`. O SHA-256 é `89e9b662cb4a746642d4a639bc624bce13cdc71fa213947bdc55061655611f92` e os quatro hashes de módulos conferiram. Os artefatos estão em `/var/tmp/luminor-reinvite-lab11-tests`.

| Ensaio | SHA-256 de `call/call.pcap` |
| --- | --- |
| `answer-plain` | `560c7c9da5358a59562401b64f8ebb83d05d7d5587b273fc94dc4bd4c4bd20ac` |
| `answer-bad-key` | `963cbe6f8b813e18fc1e009b7406e36c79b16e9e6039bd08c558190594b54ef0` |
| `answer-empty` | `14783318ad8901d51ffee13c2f862a2d24b5ff2137028aac3da73624c62364a7` |
| `answer-silent` | `2ce33a12f2e8abf08781a5122210e11f5187fba24a92e53567f005c5ed84195a` |
| `answer-481` | `b4e1f4e55173e3b8defdb5714e4a676fff7f363c5017dc68c48950e20c249e5a` |

Os ensaios de regressão confirmaram o restabelecimento da mídia após 488, o encerramento das duas pernas quando o RTPengine excedeu o tempo de resposta, a rejeição de chave inválida na chamada inicial, failover UDP e TLS com duas retentativas e CANCEL.

#### Aceitação na configuração gerada

O compilador passou a aplicar a política de oferta da perna que inicia o re-INVITE e a política de resposta da perna que devolve o 2xx. O callback de oferta do RTP Relay identifica a perna destinatária pela tag `To` do diálogo estabelecido. Assim, uma oferta do tronco volta ao chamador pela sessão ancorada. O carregador do instalador aceitou a configuração com os módulos do pacote `0.1.0-lab14` e recusou os do `lab11`, que ainda careciam do validador RTP da perna.

No contêiner Debian 13.7 amd64 sem rede externa, os dois sentidos foram exercitados com SRTP nas duas pernas, só no ingresso e só no egresso. Os seis ensaios usaram a configuração gerada diretamente pelo compilador, completaram 200/ACK, preservaram o transporte de cada perna e receberam 200 pacotes PCMA por sentido antes e depois do re-INVITE. Os tons de 440 e 880 Hz foram identificados em 20 de 20 janelas de áudio, e o BYE zerou a lista NG. Uma oferta SDES contendo apenas PCMU recebeu 488 no perfil restrito a PCMA e preservou o áudio estabelecido.

```bash
for profile in sdes-both sdes-ingress sdes-egress; do
  for mode in compatible reverse; do
    sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE="$mode" \
      bash lab/run-p1-tls-isolated.sh "/var/tmp/luminor-$mode-$profile" "$profile"
  done
done
```

O pacote candidato e os artefatos estão em `/var/tmp/luminor-reinvite-lab14` no contêiner `luminor-sbc-lab-tests-20261129`. O SHA-256 do `.deb` é `a4cf7497059d33a12cb7a84d81adcd1ae833808f8fc0d537dd7c451c312fbfd8`. Os hashes dos quatro módulos extraídos conferiram com o manifesto.

| Ensaio em `evidence/` | SHA-256 de `call/call.pcap` |
| --- | --- |
| `compatible-sdes-both` | `3e8436bab55cd7eda6521261417b3062e241e6130786b7b0ce527d09c5c35d11` |
| `compatible-sdes-ingress` | `49c96c2bd66dc68fe2d483b1c4e78567c8f62ea5941c0e22e54590245a68ac62` |
| `compatible-sdes-egress` | `3635b6675d7f3babc67deb405d639c8e6abc718e73f0f97de8b186bc80920595` |
| `reverse-sdes-both` | `650cafef5b0029b88e56b25ddcd56c412a44dd68cf3308f4004cb59c663ae47f` |
| `reverse-sdes-ingress` | `870cdf7b7c0d43245ce0ff154b1c1ee6e910dd1523a01c2c87e71ffb2ed42f28` |
| `reverse-sdes-egress` | `caba4b57b5f7c9cb3884b430aa25d037a456edd64c3bb779d05dc4f95e34cbe4` |
| `reject-codec` | `7d45d544e58c69b723eda25eba9442ebc20a78e7dbaad11466769db6651f4e92` |
| `failover-sdes` | `21077bfc1b9d5bab51eb40228253d73867db467de36ed767c50e1eaeef46b767` |

O re-INVITE também foi aceito após duas retentativas de tronco com SDES nas duas pernas. Passaram as regressões de 488 com oferta incompatível ou resposta incompatível, restauração de mídia após recusa do tronco, timeout do RTPengine durante oferta e resposta, SIP 408 e 481, failover UDP e CANCEL. A repetição na VM segue pendente. A tentativa de acesso SSH em 30/11/2026 expirou.

#### Troca de porta e chave e resposta incompatível ao tronco

Com os mesmos módulos `0.1.0-lab14` e a configuração gerada, `compatible-change` e `reverse-change` trocaram as portas de 21000 e 22000 para 21010 e 22010. A oferta e a resposta também geraram novas chaves nas pernas SDES. Os endpoints fecharam os sockets antigos. O PCAP confirmou pelo menos 200 pacotes do SBC para cada porta nova, e os endpoints autenticaram e decifraram os pacotes nas pernas SRTP. Os tons ficaram presentes em 20 de 20 janelas antes e depois da troca. O BYE zerou a lista NG nos seis casos, cobrindo os perfis SDES duplo e SDES somente no ingresso ou no egresso.

##### Troca de portas e chaves na Lightsail

A suíte repetiu `compatible-change` e `reverse-change` para SDES no ingresso, no egresso e nas duas pernas. Usou OpenSIPS `3.6.10-1`, módulos `lab27v2test1` extraídos e RTPengine `lab18.1`. Os oito ensaios rodaram em série na fila exclusiva, em namespaces com apenas loopback. Nas seis chamadas de renegociação válida, as novas portas receberam pelo menos 200 pacotes, os endpoints autenticaram SRTP nas pernas seguras e os tons foram confirmados antes e depois da troca. `reject-offer` preservou o áudio após 488. `reverse-answer-plain` devolveu 488 sem SDP e finalizou as duas pernas. Somente a resposta da oferta inicial chegou ao relay. As listas NG voltaram a zero. A rota padrão, as interfaces, os listeners e os PIDs administrativos permaneceram iguais, e o Alpha respondeu HTTP 200.

Os PCAPs e `pcap-sha256.txt` estão em `/home/admin/luminor-lab/v2-systemd-lab27.wBLasRR0/p2-sdes-aws.J6PUU3tn`. O SHA-256 do caso SDES duplo com troca iniciada pelo chamador é `01c76f16374a6f515447bfbdd0e9fac6cc88029ae58a45f01b372963bbfe37ad`. O da resposta incompatível é `2b65b64d5716be66afd3194e3329091356bab4a03284e6f64eb8d2be3da9a0b8`. O script usa `installer/rtpengine-runtime.py` para carregar o daemon instalado no host dentro do namespace de teste.

##### Falhas de renegociação SDES na Lightsail

Na primeira tentativa de `relay-timeout`, o PCAP registrou uma resposta NG no trecho em que o relay deveria estar suspenso. O helper agora espera o estado parado em todos os workers do RTPengine do namespace antes de prosseguir, com limite de dois segundos e retomada pelo mesmo pidfd ao sair. A mudança se aplica ao helper de laboratório.

As duas repetições de `relay-timeout` retornaram 503 com ACK, impediram o re-INVITE no destino e preservaram 200 pacotes PCMA autenticados por ponta após a retomada. `answer-timeout` devolveu 503 sem SDP e terminou com ACK e BYE nas duas pernas. `peer-reject-change` manteve 200 pacotes por ponta após 488, e os controles `answer-silent` e `answer-481` confirmaram 408 e 481 com limpeza dos diálogos. As seis execuções encerraram com zero sessões NG. A rota padrão, os listeners, os namespaces e os PIDs do Alpha conferiram após o ensaio. O console respondeu HTTP 200.

Os manifestos `pcap-sha256.txt`, PCAPs e resultados NG estão nos diretórios `p2-sdes-recovery.u9Pzq87r` (timeout da oferta repetido e timeout da resposta) e `p2-sdes-recovery.ovS8itFO` (recusa e encerramentos), sob `/home/admin/luminor-lab/v2-systemd-lab27.wBLasRR0`. A primeira oferta corrigida tem SHA-256 `0e162b317669cca312f21df246bf0140e055536f9510fe660ad1888337edbbeb`. O timeout da resposta repetido tem SHA-256 `0aa5383a33560a59c12ad95ac830da58bb2a1e7b7b2650e113ad8806069d1f0a`.

Após dois 503 de estabelecimento em TLS com SDES duplo, `compatible-change` confirmou o re-INVITE e o tráfego nas portas novas. Em outra chamada, `peer-reject-change` confirmou o ACK após 488 e mídia preservada. Cada cenário verificou 200 PCMA autenticados por ponta após o re-INVITE e zero sessões NG após BYE. Os PCAPs em `/home/admin/luminor-lab/v2-systemd-lab27.wBLasRR0/p2-sdes-failover.lNv5GYPh` têm SHA-256 `0e6f80eb3504366a2926a574de827852aa4f219110f28ea93dc59df1fd901f2a` para a troca válida e `f3e9a3602bc78fb3191af098fbfc4f94ef5c04654d9d3a0f45d1bf85cef15f00` para a recusa. Os snapshots do host conferiram e o Alpha respondeu HTTP 200.

O script de failover passou a usar os mesmos ajustes de timeout NG da suíte de rota direta. Após dois retries TLS, o timeout da oferta devolveu 503 com ACK e manteve a mídia da chamada. O timeout da resposta devolveu 503 sem SDP, confirmou ACK ao tronco e enviou BYE nos dois lados. A lista NG ficou vazia nos dois casos. A primeira execução da resposta revelou que o verificador precisava incluir a conexão TLS de retorno usada pelo BYE. Com a ordem corrigida, as duas variantes e o controle direto `answer-silent` passaram. Evidências em `/home/admin/luminor-lab/v2-systemd-lab27.wBLasRR0/p2-sdes-failover-timeout.Ub7AnSLB`. SHA-256 dos PCAPs `35419ff08bb2239e2db4d8b2b6af03d5df8858d0f9f267de78ba730e6d31c1f0` (oferta) e `7798d85b712d871a89bfd12f19ea0e92d368a55c0b609fdea88d3fc8587d1264` (resposta). O Alpha respondeu HTTP 200 com os mesmos listeners e PIDs administrativos.

Nos modos `reverse-answer-plain`, `reverse-answer-bad-key` e `reverse-answer-empty`, o tronco iniciou o re-INVITE e o chamador aceitou com RTP/AVP, com chave SDES inválida ou sem SDP. O tronco recebeu 488 sem SDP e enviou ACK. O B2BUA enviou ACK ao `200` incompatível e BYE às duas pontas. Em cada captura, o RTPengine recebeu somente a resposta NG da chamada inicial e terminou com zero sessões.

```bash
for profile in sdes-both sdes-ingress sdes-egress; do
  for mode in compatible-change reverse-change; do
    sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE="$mode" \
      bash lab/run-p1-tls-isolated.sh "/var/tmp/luminor-$mode-$profile" "$profile"
  done
done
for mode in reverse-answer-plain reverse-answer-bad-key reverse-answer-empty; do
  sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE="$mode" \
    bash lab/run-p1-tls-isolated.sh "/var/tmp/luminor-$mode" sdes-both
done
```

Artefatos em `/var/tmp/luminor-reinvite-change-lab14` do contêiner. As capturas têm os seguintes hashes SHA-256.

| Ensaio | `call/call.pcap` |
| --- | --- |
| `compatible-change-sdes-both` | `774036669f51eaf58cdc17af5c5ce61a66b9a9a03f6439a568c1747e4862829f` |
| `compatible-change-sdes-ingress` | `5d3f93509d276b4be40846c9bb722d5cd6dec3ae68c2a4cb47ec7c08fb580011` |
| `compatible-change-sdes-egress` | `55a60958210c91f1bf27282365dd2c98efe4da4f0d78860477ce3f6ee39b6528` |
| `reverse-change-sdes-both` | `d04ff4954767a43abe7970e5abc62ec4c5325d6eb04f1d10f27c4f229369e0e8` |
| `reverse-change-sdes-ingress` | `6f3e3d1f613f6fbf7d649469462973e0cc094cfe8f6a3ea6d986d3e6c8a29a9d` |
| `reverse-change-sdes-egress` | `9a540ec20c31e9361945a9773a25d7cb21d50106dbe64ce102a9be3d3caf1a6b` |
| `reverse-answer-plain-sdes-both` | `fee2f48d4cf4ef6992d613319270fb6b141146772c5efa1397bdd74da3c1a1a5` |
| `reverse-answer-bad-key-sdes-both` | `05039b8b1d8b3aceea39205a0dcecf15c40ae2121b324b8fb2bcd2d740e390ed` |
| `reverse-answer-empty-sdes-both` | `edd574d03f01a88d0febeea4de94a9bfc8f97b7f246366b344944c055ea0cf2d` |

[OpenSIPS RTP Relay](https://docs.opensips.org/manual/3-6/modules/rtp_relay/) · [Protocolo de controle do RTPengine](https://github.com/sipwise/rtpengine/blob/mr12.5/docs/ng_control_protocol.md)

## RTP simétrico atrás de NAT

O ensaio usa três namespaces de rede no Debian 13.7, ligados por pares veth. O PBX anuncia `10.61.0.2:21000` no SDP e usa `192.168.56.10:41000` na interface externa do roteador após o SNAT. O SBC fica em `192.168.56.20` e o tronco em `192.168.56.30`. O roteador aceita tráfego local de retorno e encaminha somente o SIP e o intervalo RTP destinados ao SBC. O RTPengine aprende o endereço de origem a partir dos pacotes de mídia. [Manual do RTPengine 12.5](https://rtpengine.readthedocs.io/en/mr12.5/rtpengine.html)

Em 30/11/2026, o OpenSIPS `3.6.10-1` com módulos `lab14` e o RTPengine `12.5.1.31-1` completaram INVITE, ACK e BYE nas duas pernas. O RTPengine devolveu 200 pacotes PCMA à porta traduzida, confirmados também no lado privado do PBX. O tronco recebeu 200 pacotes e os tons de 440 e 880 Hz foram identificados em 20 de 20 janelas. A consulta NG durante a chamada indicou dois fluxos RTP em userspace e zero erros. A lista terminou vazia após BYE.

Um OPTIONS com o mesmo IP NAT na porta SIP `5062` recebeu `403`. O perfil UDP compilado continua exigindo o par IP e porta configurados para sinalização. O ensaio utiliza SNAT da sinalização para a porta autorizada `5060` e traduz separadamente a porta de mídia. A repetição desse cenário na VM segue pendente.

Com `nftables`, `iproute2`, `tcpdump`, `tshark`, `ffmpeg` e `sipp` instalados no Debian, execute o ensaio como root com os módulos `lab14` extraídos.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" \
  bash lab/run-p2-nat-isolated.sh /var/tmp/luminor-p2-nat-novo
```

Artefatos em `/var/tmp/luminor-p2-nat/verified` no contêiner `luminor-sbc-lab-tests-20261129`. Os SHA-256 são `476924b80d32b61c491dc7884121210726ca123a7809aeafef4cbc1c229068e1` para `sbc.pcap` e `547f94cdc96c26493a2237ee6c366ccdf1f518893f1b29da0b3556fc965da922` para `client.pcap`. Passaram os controles de PCMA sem NAT, renegociação SDES iniciada pelo tronco e os quatro testes dos utilitários de captura.

### TLS mútuo e SRTP através do NAT

O PBX iniciou TLS 1.3 de dentro da rede privada e o SBC estabeleceu a segunda perna com o tronco por TLS mútuo. Uma tentativa atrás do mesmo NAT sem certificado de cliente foi recusada em cada execução. Com o perfil SDES só no ingresso, o PBX autenticou e decifrou 200 pacotes PCMA e o tronco recebeu 200 pacotes em RTP/AVP. Com SDES nas duas pernas, ambas as pontas autenticaram e decifraram os 200 pacotes. A captura no SBC confirmou a oferta com endereço privado e 200 pacotes SRTP de retorno pela porta `41000`.

Cada perfil foi repetido com troca de chaves e portas iniciada pelo PBX. O RTPengine encaminhou mais 200 pacotes SRTP pela nova porta externa `41010`. Os tons de 440 e 880 Hz foram identificados em 20 de 20 janelas nas duas pontas antes e depois da troca. O BYE deixou zero sessões NG nos quatro ensaios. Passaram também o controle RTP atrás de NAT e a regressão com re-INVITE iniciado pelo tronco na topologia TLS sem NAT.

Para reproduzir, instale também `python3-pylibsrtp` e OpenSSL no Debian. Use `sdes-ingress` ou `sdes-both` como segundo argumento. Execute com `LUMINOR_LAB_SDES_REINVITE=compatible-change` para testar a troca de portas e chaves.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE=compatible-change \
  bash lab/run-p2-nat-isolated.sh /var/tmp/luminor-p2-nat-sdes sdes-both
```

As capturas em `/var/tmp/luminor-p2-nat/sdes-verified` contêm chaves efêmeras da bancada no tráfego NG local. Registre os hashes ao compartilhar a evidência.

| Ensaio | SHA-256 de `sbc.pcap` | SHA-256 de `client.pcap` |
| --- | --- | --- |
| `both` | `163343ca4893a6e5b3e979b0324be89e548d985dff05358037d86e3ae482079e` | `45e5910b03142bf3e165e13b4bd4665a130eb8783aba77aa977cfcd33c3cf2ef` |
| `ingress` | `2599a6af1df245f0fcabd741161cc7bef319f8d19ec3ffabfc67178b5f131d8e` | `a577731da6fca591c9f39fe49ed49d4ced22ee54c715400f26d67b9bbd536ad1` |
| `rekey` | `2e3c17f2e590dc9207404695e7b6f0067a8203885a9a1fdf9046e0775b2dbbcd` | `2f887de94150a84f6367cddf7c75960615835038459649819f861d857607d181` |
| `rekey-ingress` | `8f7fac4e2902345e069917b1b1c0929456cfd9904b7a7629e9ee5058aef2923f` | `a07c28a4ddd49f8f7bca73ee9b54c7611b3b781f0e82d9ddb8d99d98370f7770` |

#### Oferta do tronco para PBX atrás de NAT

Com os módulos anteriores, a chamada inicial teve áudio. Durante a renegociação, o OpenSIPS tentou abrir TLS para o Contact privado do PBX, `10.61.0.2:5061`. O log registrou `Network is unreachable` e o PBX ficou sem receber o re-INVITE.

O controle está em `/var/tmp/luminor-p2-nat/reverse-probe.9U6HLk/evidence` no contêiner. O SHA-256 de `sbc.pcap` é `867ea974aa220c9532592b8326ec7d35de8f96a2ace7402b90ccf650ac8ea154` e o de `client.pcap` é `8ac123ae4acabe65324b346834133f8fbb67e791bc2d74e8cf1555b80825d2cc`.

Com `reuse_tls_flow` no trunk de ingresso e os módulos `lab16`, o PBX recebeu o re-INVITE pela conexão TLS que já havia aberto. O laboratório confirmou 200/ACK e 200 pacotes PCMA por sentido antes e depois da renegociação. Os perfis com SDES só no ingresso e nas duas pernas também completaram a troca de chaves e o retorno da mídia pela porta `41010`. O BYE encerrou as duas pernas e o RTPengine ficou sem sessões.

No teste de fechamento, o PBX abriu outra conexão com o mesmo certificado e IP traduzido. O SBC respondeu `481` a um BYE desse diálogo pela conexão alternativa. Após o PBX fechar o fluxo original, o tronco recebeu `503` sem SDP para seu re-INVITE e enviou ACK. A conexão alternativa ficou aberta e não recebeu o pedido. O RTPengine recebeu apenas a oferta inicial. A sessão de mídia expirou com os timeouts reduzidos do ensaio.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_REINVITE=reverse-change \
  bash lab/run-p2-nat-isolated.sh /var/tmp/luminor-nat-tls-reverse sdes-both
```

O SHA-256 do pacote `0.1.0-lab16` é `9dfabeba475ba2de9b7f28c603d2972e8f428a63cba06936c523f26b63641cf7`. Os quatro módulos extraídos conferiram com o manifesto. Os artefatos estão em `/var/tmp/luminor-nat-tls-lab16/evidence`. Passaram as regressões de RTP/UDP atrás de NAT, re-INVITE iniciado pelo PBX atrás de NAT, re-INVITE TLS sem a opção e os quatro testes offline.

| Ensaio | SHA-256 de `sbc.pcap` |
| --- | --- |
| `reverse-sdes-both` | `f7259537dc479ec7acb6c8ff46dd655d9dab36eece3fb9e085b9d75d05222ed0` |
| `reverse-change-sdes-both` | `a8d5f5710214c9e2cb26c7dda0815a1b3e53e4f6ff80fd9b3071c75235d8793d` |
| `reverse-change-sdes-ingress` | `b1ae31f2a475192ecec1a9eeabbb34fedf10953728627aeadd395a9eca65a0db` |
| `reverse-flow-closed-sdes-both` | `8305f79d0bb2dd90e83b8d45e00bbc83e0e32c6043895c7f1966f56ace2e80c5` |

## Modos de encaminhamento do RTPengine

O serviço mantém `USERSPACE` como padrão. `AUTO` tenta usar uma tabela de kernel dedicada quando o processo consegue acessar o controle em `/proc/rtpengine/control` e verificar a regra IPv4 existente. Quando a tabela está ocupada ou algum requisito falta, o serviço inicia em userspace e registra o motivo. `KERNEL` exige os mesmos requisitos e impede o fallback na inicialização do RTPengine. A geração e a manutenção das regras ficam com a configuração de firewall do host. [Manual do RTPengine 12.5](https://rtpengine.readthedocs.io/en/mr12.5/rtpengine.html)

A sonda NG expõe `forwarding` por fluxo RTP com tráfego. `KERNEL` indica que o último pacote observado pelo kernel é mais recente que o último pacote em userspace. `MIXED` indica que os dois caminhos registraram pacotes no mesmo segundo. Uma sessão com fluxo programado no kernel e sem evidência de pacotes acelerados pode continuar em userspace. Os campos `last_kernel_packet` e `last_user_packet` preservam a evidência disponível. A medição de capacidade segue em campanha separada.

Em 30/11/2026, `AUTO` com tabela dedicada `42` caiu para userspace porque o kernel do contêiner estava sem o módulo. `USERSPACE` também completou o teste NAT. Nos dois ensaios, ambos os fluxos tiveram `last_kernel_packet=0`, tráfego PCMA verificado por tom e zero sessões após BYE. `KERNEL` recusou a inicialização antes da chamada. Um ensaio adicional do launcher empacotado, com usuário sem privilégios, recebeu `pong` em `AUTO` e preservou a saída completa do nftables antes e após a execução. Os dois testes offline cobriram tabela ocupada e a ausência de evidência de pacote acelerado. O controle SRTP com re-INVITE também passou.

| Artefato em `/var/tmp/luminor-p2-forwarding-checkpoint` | SHA-256 |
| --- | --- |
| `package/luminor-sbc-config_0.1.0-lab16_all.deb` | `3ae39eb3609d0347e33f46ab5a6f50f73d8887df1e987b3a66f037689dd5a0c2` |
| `AUTO/sbc.pcap` | `179e028bd22b18e80a9e3697c19245f76b9784f91480782bda1019b628ba1319` |
| `AUTO/client.pcap` | `116aa92210102c9097efa9956a1ff928b53c24b7a5110705399079ec992b871a` |
| `USERSPACE/sbc.pcap` | `c42a0fbb07deca533d417df13a031374c29fb2e3b9574bf7d900b644a7986987` |
| `USERSPACE/client.pcap` | `6ef60f8502e9376465642d014620c4b0c0873b4eb7d93429a1246772ea43f644` |

A Lightsail confirmou encaminhamento em kernel nas duas pernas desde uma oferta sem eventos e durante a retirada de PT101 por re-INVITE. O runner usa a tabela exclusiva 42 em um namespace do laboratório. O exemplo opt-in do pacote lab19 também confirmou encaminhamento pela unidade systemd, com usuário dinâmico e sem capabilities no daemon. [Resultados da Lightsail](lightsail-lab18.md)

### Matriz integrada de SRTP e encaminhamento

Em 14/12/2026, a matriz cruzou SDES nas duas pernas, só no ingresso e só no egresso, com troca de chaves e portas iniciada pelo chamador e pelo tronco. Os endpoints negociaram TLS mútuo e autenticaram 200 pacotes PCMA por perna SRTP antes e depois da troca. Nas pernas RTP, a verificação conferiu os mesmos tons. A captura confirmou a ancoragem e a chegada de mídia às novas portas. O BYE limpou todas as sessões NG.

O runner `lab/verify-p2-srtp-offline-matrix.sh` cobre `USERSPACE`, `AUTO` em fallback e a recusa de `KERNEL` sem o módulo. Usa o launcher do instalador, os módulos OpenSIPS 3.6.10 do candidato `0.1.0~lab2` e a build RTPengine 12.5.1.31 da bancada. O arquivo JSON por caso registra apenas os campos NG resumidos. Nos seis cruzamentos de cada modo, as duas pernas foram observadas em userspace nos dois trechos. O 488 do peer e o timeout NG na oferta preservaram o áudio autenticado. O timeout NG na resposta devolveu 503, encerrou as pernas e limpou a sessão. A prova de `KERNEL` indisponível recusou a partida antes de abrir os listeners.

As 18 chamadas locais terminaram com zero sessões NG e zero perdas de captura. As evidências ficam em `.worktrees/rtpengine-planner-source/goal-13c24bc-srtp-matrix-USERSPACE-final` e `goal-13c24bc-srtp-matrix-AUTO-final`. No mesmo diretório de bancada, `goal-13c24bc-srtp-trunk-failover` registra quatro chamadas após dois retries TLS. Passaram re-INVITE válido, 488, timeout NG na oferta com preservação de áudio e timeout NG na resposta com encerramento das duas pernas. A última captura foi repetida após perda observada no capturador.

Os manifestos `pcaps.sha256` das séries USERSPACE e AUTO têm SHA-256 `5c160db39a25695c009badec75ad2826bb7ee02e21454dc9e7e7be9183a0c9f0` e `af1ca2d8a3ea59b8ee4a78770e70c20f6be277af7f0f72562e85729c8c93f08c`, respectivamente. A regressão final de timeout após failover está em `goal-13c24bc-srtp-trunk-failover/answer-timeout-final/call/call.pcap`, com SHA-256 `87e8e9d866febf71ffa6a60eacee4ff5a95a3032e67e56f4117860f26731c48` e zero perdas.

Na Lightsail, o pacote OpenSIPS `0.1.0~lab2` tinha SHA-256 `090415f804564c0bdbf470b402514c8662029e33a2b89e2cc2663ffb29410247`. O relay foi o pacote instalado `0.1.0-lab18.1` e o módulo DKMS `12.5.1.31-1`, em kernel `6.12.116+deb13-cloud-amd64`. Em namespace isolado e sob a fila exclusiva, o crescimento PT8 em `/proc/rtpengine/43/list` confirmou encaminhamento em kernel nas duas pernas antes e depois das seis renegociações. As observações mostraram atividade temporária em userspace durante a reancoragem. O 488 e o timeout de oferta preservaram mídia, com atividade de kernel nos dois trechos. `AUTO` com regra encaminhou em kernel. Sem regra, `AUTO` manteve todo o áudio em userspace e `KERNEL` recusou a partida. A inspeção final conferiu rota, firewall, listeners, namespaces e tabelas do host. Na comparação de IPv6 foi desconsiderado o contador de expiração do anúncio de rota.

| Controle kernel na Lightsail | SHA-256 do PCAP |
| --- | --- |
| SDES duplo, chamador | `ce439c62ec363ebea5e1fc51f4d879cb791476dd93e1e9049bf97d71ab168ef2` |
| SDES duplo, tronco | `3d7ff3111f16d3677640b46b2706c605f0a5547996a30b711801d11cd488c7fe` |
| SDES no ingresso, chamador | `4cbd5fd5363a9bf5ad9dec9156b6a86bb4c3f604263a0c492be59ccff19da01d` |
| SDES no ingresso, tronco | `9f2b4208ea4f91913a10c1f2d818514d11361d5b9c490713c2f6b999418f6572` |
| SDES no egresso, chamador | `1d34ec10c913bf1538c613f1c8f942599dde506bd42f98342d3f4c2ad56431bb` |
| SDES no egresso, tronco | `728fb6ec0849a79ee33c37864d044e0663178f105add37aa0a714f5004ff3818` |
| 488 com mídia preservada | `9e8d25ceb5645abc0fbdca829bfea177edd925f978ee9447d8e698865af9a63d` |
| Timeout da oferta NG | `311bf064b01e29a035cc090218abaedaf5b9cf097c06f397197bf3534523249f` |
| AUTO com regra | `bf0260ef872903d23593e75d7d758818878b48537279158381239714e162e050` |
| AUTO sem regra | `11b1c368d6b3775887b9157f7072622e74eeb80fa1cba332326006b2341b0e94` |

Na Lightsail, todos os PCAPs tiveram zero perdas de captura e todas as chamadas terminaram com zero sessões. O sumário sanitizado fica em `.worktrees/rtpengine-planner-source/goal-13c24bc-srtp-kernel/observations.jsonl`. As capturas integrais com sinalização e chaves de teste ficam no laboratório privado. O recorte funcional é PCMA com SDES-SRTP e mídia ancorada. Os perfis restantes, SIP Only e carga sustentada com geradores externos continuam na matriz de homologação.

#### Fallback AUTO com SRTP atrás de NAT

Na mesma Lightsail e sob a fila exclusiva, `lab/run-p2-nat-isolated.sh` repetiu a troca de chaves e portas nos dois sentidos com SDES duplo. O laboratório usou três namespaces, com SNAT somente no namespace do roteador de teste. O launcher confirmou o fallback para userspace por ausência da regra do relay. As duas pernas mantiveram `last_kernel_packet=0`, áudio autenticado e quatro segundos de tons antes e depois do re-INVITE. O retorno mudou da porta SNAT 41000 para 41010, com 200 pacotes na porta de cada trecho. O BYE deixou zero sessões NG. A comparação final preservou rotas, firewall e listeners do host.

| Re-INVITE | SHA-256 do PCAP no SBC | SHA-256 do PCAP no cliente |
| --- | --- | --- |
| Chamador | `2161399a42103bea98ca3cf21c7936d7b68c36e1095a837a46965b5ed7dc5b09` | `899b577222e0da0c43cb8e1317fb24c55afca58f0e2fb592b3b07f0501f3c175` |
| Tronco | `b184cf3136e660b1b23eaeed542b3f5a05e3f454ee717e2c1919134781f4059a` | `59da98af3e951b1e6dc9a695f785a4f0d81c423f2a70b24fe668ca1ec652db89` |

As quatro capturas da tabela tiveram zero perdas. A primeira execução pelo chamador passou as asserções de mídia, com dois pacotes descartados pelo capturador do SBC. O caso foi repetido com buffer maior. O sumário sanitizado está em `.worktrees/rtpengine-planner-source/goal-13c24bc-srtp-kernel/nat-observations.jsonl`.

## Lista e preferência de codecs

Um perfil pode limitar a oferta de áudio aos codecs configurados e preferir um subconjunto na ordem indicada:

```json
"g711": {
  "caller": "rtp",
  "callee": "rtp",
  "allowed_codecs": ["PCMA", "PCMU"],
  "preferred_codecs": ["PCMA"],
  "telephone_event": true
}
```

O compilador reconhece `PCMA`, `PCMU`, `G729`, `G722` e `opus`. Os nomes são exatos e as listas rejeitam duplicatas. Uma rota com lista de codecs exige SDP de áudio no primeiro INVITE e retorna 488 se a oferta inicial não contiver nenhum codec permitido. O RTPengine filtra a oferta e ordena os codecs presentes. O perfil preserva `telephone-event` por padrão quando oferecido. Defina `false` para removê-lo da oferta.

Este perfil negocia um codec comum sem adicionar um codec ausente da oferta. A variante de transcoding da P0 continua disponível no [guia do laboratório](laboratorio-p0.md). O suporte efetivo de cada codec depende da build e da validação na bancada.

Para a validação, ofereça PCMU, PCMA e um codec fora da lista e verifique no SDP de saída que somente os permitidos aparecem e PCMA vem primeiro. Repita com apenas um codec fora da lista e espere 488 antes da criação da perna de saída. Confirme a preservação ou remoção de `telephone-event` com os dois valores do perfil. A recusa de uma oferta sem codec permitido dentro de um diálogo SDES foi confirmada na bancada. [Operações de SDP do OpenSIPS](https://docs.opensips.org/manual/3-6/modules/sipmsgops/)

## Perfil de transcodificação G.711 e G.729

Selecione explicitamente uma lei G.711 para o chamador e G.729 para o tronco.

```json
"g711-g729": {
  "caller": "rtp",
  "callee": "rtp",
  "allowed_codecs": ["PCMA"],
  "telephone_event": false,
  "transcode_to": "G729"
}
```

Use `["PCMU"]` para μ-law. O perfil exige uma única seção de áudio ativa em RTP/AVP e o codec configurado a 8 kHz. A oferta pode trazer outros formatos. O filtro SDP anuncia G.729 ao tronco e a lei G.711 ao chamador. O tráfego RTP é convertido nos dois sentidos. Uma nova oferta reaplica a filtragem da perna ofertante, incluindo depois do failover. INVITE sem SDP, UPDATE ou PRACK com SDP são recusados nesse perfil. DTMF por `telephone-event` e interop SIP INFO ficam fora deste opt-in.

Um 2xx com codec incompatível gera 488. O B2BUA confirma e termina a perna que enviou o 2xx. Para um diálogo já estabelecido, encerra também a outra perna. Uma resposta provisória com SDP incompatível é descartada. A rejeição local reutiliza o caminho de encerramento do OpenSIPS pareado. O módulo anterior acusa comando ausente ao validar uma configuração com o campo novo.

O campo `transcoding_engine` continua selecionando o daemon. Em RC.2, a configuração preserva o set da rota no retry. `strict_rtp_payloads` mantém a política existente e fica ativo por padrão com `telephone_event: false`.

### Evidência do B2BUA e do RTPengine

Uma configuração experimental com o perfil por perna encaminhou como 200 uma resposta só PCMA para uma oferta que anunciava apenas G.729. O log do RTPengine registrou que a filtragem eliminou toda a lista e que os codecs originais foram restaurados. As flags de filtro, por si, preservam a capacidade do daemon de tratar ofertas genéricas. A regra de validação do perfil fixo pertence ao B2BUA. A ação `b2b_reject_policy_answer()` aciona o encerramento nativo existente sem novos locks ou alocações. Ela pode ser retirada quando a engine pareada oferecer uma forma equivalente de validar a política da resposta e encerrar as pernas. [RFC 3264, seção 6.1](https://www.rfc-editor.org/rfc/rfc3264.html#section-6.1) · [RTPengine NG 12.5.1.31](https://raw.githubusercontent.com/sipwise/rtpengine/mr12.5.1.31/docs/ng_control_protocol.md).

No ensaio final, o daemon e o core OpenSIPS foram os de `ec6c1daa`. O único módulo substituído foi `b2b_logic.so`, compilado no WSL Debian da fonte OpenSIPS 3.6.10 `777caadd07` com a série de patches W2 e o patch de rejeição por política. O controle com módulo anterior recusou a configuração em `opensips -C` por comando ausente. O parser do par com o módulo novo aprovou.

| Prova com um slot de transcodificação | Resultado |
| --- | --- |
| PCMA/G.729 e PCMU/G.729 diretos, PCMA/G.729 após failover 503 → 200 | Cada chamada passou o INVITE e duas renegociações, uma por ponta. As 18 direções medidas receberam 200 pacotes RTP em quatro segundos, sem pacotes inesperados ou lacunas depois do aquecimento. Os tons de 440 e 880 Hz passaram em 19 ou 20 das 20 janelas por direção |
| Egresso responde com G.729 mais PCMU e telephone-event | A origem recebeu apenas PCMA e os tons passaram nos dois sentidos |
| Segunda chamada concorrente com quota preenchida | SIP 503 sem INVITE no tronco. A sessão original manteve áudio. O BYE liberou a capacidade para a próxima chamada |
| CANCEL depois do 180 | SIP 200 para CANCEL e 487 para INVITE, ACK no tronco, zero sessões e próxima chamada admitida |
| 200 com codec incompatível | 488 no inicial direto, depois de retry e nas duas orientações de re-INVITE. A ponta que respondeu recebeu ACK e BYE. Ambos os diálogos foram fechados nos casos estabelecidos e a lista NG ficou vazia |

Execução em namespace de rede local isolado, com `opensips -C` e `lab/check-transcode-profile-sip.py`. A topologia usou os endereços `192.168.56.10` e `.11` para as origens, `.20` para o SBC e `.30` e `.31` para primária e alternativa. O RTPengine rodou em userspace com `--max-codec-transcoding-sessions=1 --delete-delay=0`. O roteiro `run-profile-sip-v4.sh` e o gerador dos tons estão em `E:/Luminor-SBC-console-3d69e0d9/qualification/codec-perfil-base`. Os logs e WAVs foram preservados em `LuminorP7Recovery:/root/luminor-p7/candidate-active-console-3d69e0d9-v2/codec-profile-sip-audio-v3`.

| Artefato | SHA-256 |
| --- | --- |
| Perfil JSON | `0adcaf63ed7040f74fce366d7246dd800d8ff40f255faeffe2980f72cb4ca9c4` |
| Configuração do compilador | `65b9abe8d21cbddd68966d8cda16eff2f52bf60bd24bcaea246f48b73f2f8fbb` |
| `b2b_logic.so` | `0135d0136151fc5366f3a7ce6a33160abfe6d17eb9faa44a0f902ab83af6d6a0` |
| `results.json` com os controles | `45db20a13686454abbc28cadb02bcb3cf118469d001536b351b6e49e2d099b0c` |

A revisão independente conferiu a orientação das pernas, o encerramento nativo e a contabilização de 488. Uma sonda posterior recebeu um 200 com G.729 em PT 96. O tronco recebeu 60 pacotes PT 96 a cada rodada. Na direção contrária, o originador recebeu 60 pacotes PCMA quando o tronco enviou PT 96 e zero quando ele enviou PT 18. A sonda verifica o RTP da chamada inicial, com lista NG vazia após BYE. O resultado fica em `codec-profile-dynamic-payload/results.json`, com SHA-256 `c1d5df6c2b7ccec98bd2663278ea24b0f8ceec3820cb218af09ad5c34014b7cf`.

Permanecem pendentes o 183 incompatível com `100rel`, a corrida entre CANCEL e um 2xx tardio e o cenário integral. [Montagem do bundle](../installation/unified-debian13.md#candidata-1b420a3f-com-perfil-g711-e-g729).

### Publicação e reoffer no modo W2 diferido

O instalador e o systemd subiram o manifesto `1b420a3f` em QEMU Debian 13 isolado. A revisão 1 Standard/r2 foi autenticada, validada e publicada pela API. Um draft com destino Opus recebeu HTTP 422. A primeira chamada PCMA/G.729 entregou 200 pacotes por ponta, com os dois tons em 20/20 janelas de quatro segundos. A recusa de uma segunda chamada com quota preenchida preservou a chamada inicial. Depois, o primeiro re-INVITE da chamada ativa recebeu SIP 503. A consulta aos logs confirmou que o relay bloqueou a requisição antes de gerar a oferta NG.

O mesmo 503 ocorreu no laboratório com uma única chamada, sem concorrência por quota. O guard nativo do caminho diferido só aceita os tokens `replace-origin` e `replace-session-connection`. A política fixa da chamada usa `strict-payloads` e opções de codec por perna. No controle NG direto, uma ponte PCMA, o perfil histórico de conversão e a oferta inicial PCMA simples do perfil novo passaram PREPARE e COMMIT. Depois de uma oferta inicial mista, o PREPARE partindo da origem foi recusado com SDP simples ou misto. Partindo do tronco, o PREPARE passou e o COMMIT foi recusado. O RTPengine informou `Codec defer requires unchanged supported codecs and RTP endpoints`.

O launcher recusa a configuração antes de ativá-la sob W2 diferido. O código 78 identifica incompatibilidade de configuração e é tratado como recusa de validação pelo Node Agent. O controle preservou o perfil anterior e conferiu os modos `--check`, `--check-w2-artifact` e `--activate` para artefatos com o marcador e para artefatos do compilador anterior com a chamada nativa. O perfil base em W2 e a variante fixa no preflight com defer desativado passaram.

| Evidência | SHA-256 |
| --- | --- |
| `codec-c7f5f521-vm/evidence/deployment.json` | `477c36951c7cc51f4f536789d42cb4a657509206ee981b819fe402ce449617a6` |
| `codec-c7f5f521-vm/evidence/capture.log` | `a00482a27f7d36fbc8baf537dbe28b357f414b23dbde15968b7be482e05c29ec` |
| `codec-c7f5f521-vm/evidence/systemd.log` | `fd4a21ce740c6b332a3b671ca5fad56fe098b64d23970771c2d68d5df819e996` |
| `installed-first-call/tones.log` | `9d85663783413a9a35b54af15055adff80446f5470d2371e0488a7627608f7fe` |
| `codec-fixed-deferred-ng-v2/cases.json` | `2916dd33b4c7aaed3037b7f902aea079fc931af7e39d8c6ec9d9a9ea0727e162` |

Os roteiros `run.sh`, `run-profile-sip-deferred-v2.sh`, `ng-fixed-deferred-sdp-v2.sh` e `verify-deferred-publish-guard-v3.sh` ficam em `E:/Luminor-SBC-console-3d69e0d9/qualification/codec-c7f5f521-vm`. Execute os ensaios do RTPengine e do OpenSIPS em namespace de rede isolado. Execute a VM com `unshare --mount --propagation private`. O diagnóstico preserva a falha da candidata `1b420a3f`.

### Recusa instalada em 21ecd5d2

O instalador do pacote com a guarda aceitou o perfil Standard/r2 de referência em `--validate-input` e saiu com 78 para a combinação W2 diferida com transcodificação fixa, antes do APT. Em uma VM Debian 13 limpa e sem NIC, a API aplicou a revisão 1. Durante uma chamada PCMA, a revisão 2 recebeu 422 na validação e 409 na publicação. A revisão 1, o SHA-256 do artefato ativo e o PID do OpenSIPS conferiram depois da recusa. RTP e RTCP bilaterais passaram com oito pacotes RTP por ponta em cada janela, 17 durante a recusa, uma antes e uma depois. A lista NG ficou vazia após BYE.

Os roteiros `installer-preflight.sh` e `run.sh` ficam em `E:/Luminor-SBC-console-3d69e0d9/qualification/codec-cac2f990-vm`. O preflight usa `unshare --net --mount --propagation private`. A evidência instalada está em `LuminorP7Recovery:/root/luminor-p7/candidate-transcode-guard-cac2f990-v1/codec-cac2f990-vm`.

| Evidência | SHA-256 |
| --- | --- |
| `installer-preflight/SHA256SUMS` | `0acea837a5a873bad569c5420acb512367a984bbbdfb4e4b2b9aafa60fba4c63` |
| `evidence/guard.json` | `9c5bbaa95d8ab0d2f0e9fbd055dde6d9dbf43afa4a8fcbb3d1d2683ae32fad02` |
| `codec-cac2f990-vm/SHA256SUMS` | `a4bdfde272d338d68c6c83d6f2cce220c6131735935a0a744b549cd46c0bf62f` |

### Projeção do payload negociado em bancada

O OpenSIPS envia `codec-project-negotiated=1` no PREPARE quando as duas pernas usam o perfil fixo compilado, com RTP/AVP e payload estrito. O RTPengine vincula a opção à geração e compara o SDP antigo com o novo após projetar ambos no payload ativo. A comparação mantém as verificações de transporte, porta, `fmtp` e tamanho dos pacotes. O COMMIT conserva o grafo de conversão e as reservas da chamada. O ABORT descarta a proposta. A revisão independente identificou casos de atributos de payload malformados e confirmou os campos de ownership do molde de pernas usado pelo failover. O ramo alternativo só é liberado após DELETE confirmado e quando existe uma única tentativa de mídia.

O daemon foi compilado em chroot Debian 13 com G.729. Os módulos OpenSIPS 3.6.10 foram recompilados sobre a árvore da candidata. Ambos os patches conferiram com `patch --dry-run --reverse -F0` e os três scripts de build alterados passaram `bash -n`.

Execute os roteiros abaixo a partir do worktree, com os binários pareados, os tons de teste e a entrada de pacote disponíveis. Os roteiros usados no ensaio estão em `E:/Luminor-SBC-console-3d69e0d9/qualification/codec-cac2f990-vm`.

```bash
unshare -n bash "$scripts/run-deferred-projection-ng.sh" "$PWD" "$out/ng-projection-v3" sdp-projection-v3
env LUMINOR_DEFERRED_DAEMON_BUILD=sdp-projection-v3 LUMINOR_TEST_B2B_POLICY_MODULE="$b2b" \
  unshare -n bash "$scripts/run-profile-sip-projection.sh" "$out/sip-projection-v3" \
  "$PWD" "$package_input" "$PWD/lab/check-transcode-profile-sip.py" \
  "$tone_input" "$out/sip-projection-v3/audio"
```

O controle NG passou 16 combinações de PCMA e PCMU, uma origem por perna, SDP inicial simples e misto, e Annex B explícito e implícito. PREPARE, COMMIT, ABORT e replay passaram. Mudanças de porta, `fmtp`, opção indevida e atributo inválido foram recusados. O teste SIP passou três chamadas e seis re-INVITEs. Cada troca teve 200 RTP por sentido e tons decodificados. Também passaram failover PCMA após 503, quota 503 com mídia preservada na chamada ativa, CANCEL 487 e quatro recusas 488. Os cenários verificaram limpeza da mídia.

As evidências estão em `LuminorP7Recovery:/root/luminor-p7/candidate-transcode-guard-cac2f990-v1/next-rtpengine-source`.

| Artefato | SHA-256 |
| --- | --- |
| Daemon RTPengine | `4ec067ad4d405ab49ace5d3363ac98c3e471cfa22ce9acefc4026936cea4db27` |
| `rtp_relay.so` | `269cea93548e580c5a8e2b7945315dad2cb6c9a4e8c433988be571c1da71c808` |
| `rtpengine.so` | `f73275ac3417868df0f3e024de67f8d4c80318dc8e6799e9d2ad55c30441c3f4` |
| `ng-projection-v3/results.json` | `64b0053f59a8bd1f55ae38cfdf17c3cf2d7d972d282c80e165793d77dc8d0324` |
| `sip-projection-v3/results.json` | `45db20a13686454abbc28cadb02bcb3cf118469d001536b351b6e49e2d099b0c` |

A bancada habilitou as transações diferidas diretamente. A prova do bundle instalado segue o fluxo de publicação autenticada e confere os recibos W2 com o tráfego e os journals.

### Bundle com ativação do perfil fixo

O instalador e o launcher aceitam o perfil em W2 diferido quando os dois pacotes de engine e o pacote de configuração identificam a capacidade `negotiated-v1` e correspondem ao manifesto do par. A revisão independente confirmou os gates de hashes, seleção do binário e compatibilidade com pares legados. [Contrato e rollback](../installation/config-deb.md#par-w2-diferido-com-perfil-de-conversão-fixa).

O primeiro ensaio instalado encontrou o manifesto secundário de módulos desatualizado. O segundo, com o manifesto `665535be`, instalou o par, mas a validação autenticada retornou HTTP 503. O launcher aceitava o marcador na guarda W2 e o rejeitava na lista final de requisitos com código 69. A inclusão explícita de `fixed-transcode-policy-v1` nessa lista mantém a guarda antecipada e a validação real via `opensips -C`.

A candidata corrigida tem manifesto `289a6fc3f4ce890bc2a0452d20626945e4c6209de9abbe53854152f734df2dab` e usa os três pacotes da versão `0.1.0~ngid8defer13+w2deferred1`. O preflight em namespace aceitou o conjunto aprovado. O conjunto anterior devolveu 78 com perfil fixo. Capacidade parcial ou desconhecida, divergência do seletor e substituição de um pacote da mesma versão foram recusadas. O builder de configuração também recusou o par assimétrico.

Os artefatos ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-projection-e444050e-v3`. O tar da candidata é `activated/bundle-e444050e-activated.tar.gz`. A montagem usa a base `e444050e` e as mudanças do instalador identificadas em `activation-source.sha256`. As receitas estão em `recipes/`.

No Debian 13 QEMU com systemd, PostgreSQL e ext4 dedicado, a API autenticada aprovou a revisão 1, recusou um codec fora do contrato com 422 e ativou o artefato de SHA-256 `d23524150b355fd0427397ca37602ed3effd80724673b61664e04230e3a79771`. Três chamadas passaram com PCMA ou PCMU e G.729, incluindo retry após 503, quota, seis re-INVITEs e 18 direções de áudio decodificadas. Duas chamadas adicionais com SDP misto produziram seis PREPARE, quatro COMMIT e dois ABORT. O verificador conciliou 16 registros W2 com SIP, NG e CDR. Passaram 14 janelas de RTP e 28 relatórios RTCP recebidos, antes, com PREPARE pendente e após as respostas finais. Os testes verificaram zero sessões após o encerramento.

Depois da publicação autenticada do perfil da fixture, capture UDP de loopback em `wire.pcap` com `tcpdump --immediate-mode -B 4096 -i lo -U`. Durante a captura, execute o teste de mídia no guest. Preservando os bytes acrescentados aos dois journals nesse intervalo, verifique a prova em um host com `tshark`.

```bash
python3 -B lab/check-w2-fixed-transcode-media.py "$tone_input" >"$evidence/endpoints.jsonl"
python3 -B lab/check-w2-fixed-transcode-receipts.py "$evidence"
```

A validação espera `tcpdump.log`, `windows.w2` e `cdr.journal` no mesmo diretório de evidências. O caminho positivo de instalação e publicação cobre a aceitação do marcador na lista final de requisitos. Os nove testes do compilador passaram junto com os controles do seletor no launcher.

| Evidência | SHA-256 |
| --- | --- |
| Tar da candidata | `cdc2dba683e0746061d7c87fbed67c3a87021f548fd2a18791c1a1cfd0e8d8c3` |
| `activation-source.sha256` | `bf815b3b3a4a15f8002bf0784615098f937faf8d75e610197cbd74832b1b5b98` |
| `preflight/SHA256SUMS` | `3761c82f6dc95eb5f64ff26b09f25098f285965ec1cba6801156d646fe735b89` |
| `vm-v3/evidence.sha256` | `6f73ba0e4da7c499659edf8277caf0867b3a4b172fb5758fa6521b83dccd9496` |
| `vm-v3/w2-receipts.json` | `bdb56875219a0cfbd6624b9293d4591d65e0f73cfb6882627a980ec0ca0de713` |
| `vm-v3/decoded-tones.json` | `3327325502eaaacc241220db1ba085e9c3d4b5b4eda1b36f73c444726243d48f` |

### Resposta confiável com conversão fixa

Uma bancada sem rota externa usou o mesmo código das engines da candidata `289a6fc3`. Com a seleção atual de W2 diferido, o 183 confiável encaminhado para a origem veio sem SDP. O log NG mostrou o PREPARE sem `answer` nessa etapa. O launcher do bundle habilita apenas as transações e o defer básico.

Em outra execução local, `passthru_prack=1` em `b2b_entities` e `codec_reliable_reoffers=1` em `rtp_relay` habilitaram o caminho confiável. Após o 183 ancorado e o PRACK, um 200 original sem SDP recebeu 488 no re-INVITE PCMA → G.729. O diagnóstico independente apontou a checagem de SDP do perfil fixo antes da conclusão nativa do re-INVITE. Quando o 200 repetiu o SDP do 183, as duas leis e os dois originadores passaram. O B2BUA encaminhou o 200 sem corpo, com 12 pacotes RTP por ponta em cada uma das 16 janelas e zero sessões ao final.

O próximo controle deve aceitar um final sem SDP somente quando o 183 confiável da mesma transação já tiver confirmado a resposta. O 200 sem SDP sem essa confirmação deve seguir recusado. A corrida entre CANCEL e 2xx permanece pendente no perfil fixo.

Os roteiros, as configurações do ensaio, as saídas e os logs ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-projection-e444050e-v3/rollback-v1/reliable`. O SHA-256 de `SHA256SUMS` é `7ae8cc85168128d47786e76b6486dcd937bc3bace778cfe2e421b35af0391ceb`. O de `net-enabled-final-sdp/results.json` é `a60c002991070ccf1dd1fdeff3f50e6c2bd5b320df5a370e1a51078c9bfa9368`.

### Final sem SDP após resposta confiável ancorada

A bancada usa OpenSIPS 3.6.10 fixado e o daemon RTPengine 12.5.1.31 de `289a6fc3`. O parâmetro nativo `passthru_prack` escolhe o encaminhamento do PRACK. O encadeamento da resposta SDP com o INVITE já existe no caminho de mídia confiável. A correção acrescenta uma prova para a política do perfil fixo consultar depois de o registro temporário do PRACK ser removido. [OpenSIPS 3.6](https://docs.opensips.org/manual/3-6/modules/b2b_entities/#passthru_prack-int) · [RFC 3262, seção 5](https://www.rfc-editor.org/rfc/rfc3262.html#section-5).

O B2BUA grava a prova após o envio do 183 com SDP ancorado e COMMIT confirmado. A prova usa hash e label das duas transações TM e o CSeq de egresso. O 2xx só usa a exceção no callback nativo da mesma transação, com o corpo realmente vazio e ambas as pernas confirmadas. A revisão independente conferiu o encadeamento dos locks da tupla e do bucket. O patch preserva o caminho de retenção do final, PRACK e ACK. A condição de retirada é o tratamento equivalente numa versão upstream compatível.

O roteiro `python3 -B lab/check-p2-fixed-reliable-final.py "$tone_input"` passou em namespace com `passthru_prack=1` e `codec_reliable_reoffers=1`. Oito chamadas PCMA/PCMU ↔ G.729 receberam o 200 sem SDP, nos dois sentidos e nas duas ordens entre o 200 e o PRACK. As 28 janelas passaram com 12 pacotes RTP por ponta e RTCP bilateral. Dez controles devolveram 488, incluindo a reutilização de RSeq em outro INVITE, ausência de provisória, porta alterada com COMMIT recusado e payload final inválido. Todas as chamadas terminaram sem sessões NG.

Uma build de teste com atraso de 250 ms mediu quatro chegadas do 200 depois da emissão do 183 e antes da gravação da prova. Os quatro finais foram retidos e completaram após o PRACK. O modo diferido anterior também passou a regressão de áudio, failover, quota, CANCEL inicial e respostas incompatíveis. A aplicação de toda a pilha conferiu na fonte upstream fixada, e os cinco arquivos modificados coincidiram com os que foram compilados.

As evidências ficam em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-projection-e444050e-v3/bodyless-v1`.

| Evidência | SHA-256 |
| --- | --- |
| `net-suppressed-provisional/results.json` | `6d9dae7d5b176d0e1897570c4d1f5f1718111c982301a9a1b86254fe250e10cb` |
| `net-suppressed-provisional/runtime.sha256` | `035ac045c4cc23ed4ddb920e6963bd601f33229daa3f818524459efb25a3f172` |
| `pristine-apply.log` | `1e1f597c7c0b243ca343beae518ebb2624425a128411b633c4abb75bdb540304` |
| `race/interleaving.json` | `f269c1782ff6765c99a3cf8948bc0b6478cc2503eb1648dc5bf44038c363d796` |

### Prova W2 do final sem SDP em VM

O manifesto de qualificação `1a89c0c4b8e59d037b90e6f2a6e980b9418448832b1cb2be648eaf17726b3b12` instalou o trio com os módulos corrigidos em Debian 13 QEMU sem NIC. O launcher de qualificação habilitou `passthru_prack` e `codec_reliable_reoffers` junto de W2 diferido. A API publicou o perfil fixo. Nas quatro combinações PCMA/PCMU e originador, o 200 final sem SDP chegou antes do PRACK. O verificador conciliou 16 registros W2 com SIP, NG e CDR, com 12 janelas RTP/RTCP e zero sessões residuais. A primeira execução instalou e publicou o perfil, mas o executor da captura encerrou antes da primeira chamada confiável por falha de importação do Python. A segunda execução corrigiu o caminho dos módulos e usou o mesmo manifesto.

```bash
python3 -B lab/check-w2-fixed-reliable-receipts.py "$evidence"
python3 -B lab/check-p2-fixed-reliable-final.py "$tone_input" --cancel-accepted
```

O segundo comando passou em namespace nas duas leis e nos dois sentidos. Após PRACK, o CANCEL recebeu seu próprio 200, com branch e CSeq de egresso conferidos. O destino aceitou o INVITE com outro 200 sem SDP. As 20 janelas de RTP/RTCP passaram e o teardown deixou zero sessões NG. Esse recorte cobre o 2xx após um CANCEL já respondido.

A VM fica em `LuminorP7Recovery:/root/luminor-p7/candidate-w2-reliable-91d9d64f-qa-v1/vm-reliable-v2`. O resumo `versioned-receipts.json` tem SHA-256 `50a066984f392b11c2b9a60ba0f6162fa560194341c364aab6dc328cd561c61a`, e `w2-qualified.sha256` tem SHA-256 `96adb213d69d41062cfb348ea6a60df286fd803eea218e41ce9d89e40a1d0b0b`. O teste CANCEL fica em `bodyless-v1/net-cancel-versioned/results.json`, com SHA-256 `516eedf11ced862ad839eb421349869f0473fd24106a8d409690cc009c920315`. A seleção no launcher de distribuição precisa identificar a capacidade do par e preservar a compatibilidade dos pacotes anteriores.

## Limites e contadores do relay

Para uma execução dedicada, configure um limite baixo e timeouts explícitos no RTPengine:

```bash
python3 lab/render-p0.py --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 \
  --out /tmp/luminor-p2-limits --max-media-sessions 1 --rtp-timeout 15 --offer-timeout 20
```

Os limites atuam na engine de mídia. Verifique separadamente a resposta SIP, a preservação da primeira chamada e a limpeza B2BUA quando o relay estiver saturado ou quando expirar uma sessão. O timeout de mídia não implica que o diálogo SIP tenha sido encerrado.

Durante a chamada, descubra o identificador com `python3 lab/rtpengine_ng.py list` e use:

```bash
python3 lab/rtpengine_ng.py query ID_DA_SESSAO
```

O resumo exibe protocolo, porta local, pacotes, bytes, erros e o indicador de encaminhamento em kernel por fluxo, quando informado pela engine. Contadores ausentes aparecem como `null`. O launcher atual usa userspace. Registre uma consulta durante a chamada, verifique que a primeira sessão continua ativa ao tentar uma segunda e acompanhe a remoção após BYE ou inatividade. [Parâmetros do RTPengine 12.5](https://rtpengine.readthedocs.io/en/mr12.5/rtpengine.html) · [Consulta NG](https://github.com/sipwise/rtpengine/blob/mr12.5/docs/ng_control_protocol.md#query-message)

## Eventos DTMF RFC 4733 nas duas pernas

Em 30/11/2026, o SIPp 3.7.3 com suporte a PCAP enviou áudio PCMA e um evento `telephone-event/8000` por sentido. O chamador enviou o dígito `5` e o tronco enviou `9`. O verificador confirmou o marcador inicial, sete pacotes por evento, timestamp constante, duração final de 800 amostras e três relatórios finais. O modo `keep` entregou os dois dígitos pelo RTPengine. O áudio de 440 e 880 Hz foi confirmado nas 20 janelas por ponta e o BYE deixou zero sessões. [RFC 4733](https://www.rfc-editor.org/rfc/rfc4733.html)

O modo `strip` confirmou a remoção de `telephone-event` do SDP de saída. No modo negativo `probe-strip`, os endpoints enviaram os mesmos pacotes de teste apesar da ausência do payload negociado. O daemon padrão repassou os sete pacotes em cada direção, e o verificador retornou erro após validar sinalização, áudio e encerramento. Nesse daemon, `telephone_event: false` aplica a política ao SDP. Uma tentativa com `codec-consume-telephone-event` e `block-dtmf` bloqueou somente o evento da perna que havia anunciado o codec. A seção de filtragem estrita registra a validação do candidato.

Com SIPp compilado com reprodução de PCAP e `text2pcap` disponíveis, execute no Debian com os módulos OpenSIPS do laboratório.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COLLECT_BASELINE=0 \
  LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_DTMF=keep \
  bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p2-dtmf-keep
```

Repita com `probe-strip` e outro diretório para reproduzir a falha. As capturas do contêiner em `/var/tmp/luminor-p2-rfc4733/checkpoint` foram geradas com OpenSIPS `3.6.10-1`, módulos `lab16` e RTPengine `12.5.1.31-1`. Os quatro testes offline de captura passaram.

| Captura | SHA-256 |
| --- | --- |
| `keep/call.pcap` | `7e4b350d17bcb80a6e22f709ebe5cc85826d1ab0adfa744b5683314925364ed3` |
| `strip/call.pcap` | `8b05400f7223f29cadf4a7a8caea2e5dfa3d92f5fa29d2af5872e5bd65979529` |
| `probe-strip/call.pcap` | `9c2cb957e1c9aa02fe8384bf2db310df7fd98ab1b20ba5296383bc160adc3e8e` |

### DTMF em SIP INFO

O B2BUA encaminhou o formato de compatibilidade `application/dtmf-relay` em diálogos estabelecidos. O chamador enviou `Signal=5` com `Duration=120` e o tronco enviou `Signal=9` com `Duration=240`. Nas capturas UDP e TCP, cada INFO manteve corpo e Content-Type através do SBC e recebeu `200` com o Call-ID e o CSeq da perna correspondente. O cenário UDP com `telephone-event` removido do SDP também entregou ambos os INFO. As chamadas preservaram os tons PCMA de 440 e 880 Hz e terminaram com zero sessões NG.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COLLECT_BASELINE=0 \
  LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_SIP_INFO=1 \
  bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p2-info
```

Para repetir os controles, use outro diretório e defina `LUMINOR_LAB_P1_TRANSPORT=tcp` ou `LUMINOR_LAB_P2_DTMF=strip`. Com `LUMINOR_LAB_P2_DTMF=keep`, a mesma chamada também entregou os dois eventos RFC 4733 na mídia. Os artefatos ficam em `/var/tmp/luminor-p2-sip-info` no contêiner Debian 13.7 amd64 com OpenSIPS `3.6.10-1`, módulos `lab16`, RTPengine `12.5.1.31-1` e SIPp `3.7.3`.

| Captura | SHA-256 |
| --- | --- |
| `udp/call.pcap` | `2a8c54af9e50c62895ae08b845b6a752ecc636b054d736687b3bc2f6540a259b` |
| `tcp/call.pcap` | `0eab2dcdccdad3b98dcff828a39bba4e869028da21b86fb51d2d8083690055cf` |
| `strip/call.pcap` | `5a10d493a6da53079f131a2f95cd9bf1869c99ab61d73c36bf7c041a2f9ed835` |
| `combined/call.pcap` | `db9b21f280e90a5bc0c7e3a47c44aaafb4971ae816c0126cef38c8057fa85e93` |

Em uma cópia descartável com `inject-DTMF`, o comando NG `play DTMF` encontrou a sessão B2BUA pela chave usada pelo RTP Relay. Ao selecionar `from_tag`, o RTPengine enviou o dígito `6` apenas ao tronco. A captura mostrou 160 ms, três relatórios finais e a substituição de oito pacotes PCMA durante o evento. Artefatos em `/var/tmp/luminor-p2-sip-info/injection-probe.tD7qvP`. SHA-256 da captura `c6469df332e5482f007a7d013f35338a5e9bb0e4472a4e1a0c0dbc046847b7e0`.

### Conversão de SIP INFO para RFC 4733

Ative `"sip_info_to_rtp": true` no perfil de mídia associado à rota. O padrão é `false`. A conversão exige `telephone_event` habilitado e um único fluxo de áudio com `telephone-event` na oferta e na resposta. O RTPengine executa a injeção em userspace. O B2BUA exige esse formato nas ofertas INVITE e recusa UPDATE com SDP no perfil de conversão. Após uma resposta 2xx sem o evento, a chamada pode seguir com áudio e o B2BUA recusa a conversão com `488`.

O B2BUA trata localmente o INFO `application/dtmf-relay`. Ele valida um dígito entre 0–9, `*`, `#` e A–D e uma duração inteira entre 100 e 5000 ms. Ele envia `400` para corpo inválido, `503` se a injeção falhar e `200` quando o RTPengine aceitar o comando. A mídia transporta o evento para a perna oposta à origem. Outros tipos de INFO seguem o encaminhamento normal do diálogo.

Em Debian 13.7 amd64 com OpenSIPS `3.6.10-1`, módulos `lab16`, RTPengine `12.5.1.31-1` e SIPp `3.7.3`, o chamador recebeu `200` pelo INFO do dígito 5 e o tronco recebeu `200` pelo do dígito 9, em UDP e TCP. A perna oposta recebeu respectivamente 120 e 240 ms, com um marcador de início e três relatórios finais por dígito. O INFO com 5001 ms recebeu `400`. Nenhum INFO saiu do SBC nesses ensaios. O evento substituiu seis pacotes PCMA na direção do tronco e doze na direção do chamador. Na variante com resposta sem `telephone-event`, ambos os INFO receberam `488`, a captura mostrou zero eventos RTP e o verificador confirmou os tons em todas as janelas, com 200 pacotes PCMA por destino. Todos os ensaios confirmaram dois diálogos SIP, BYE e zero sessões NG ao final.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COLLECT_BASELINE=0 \
  LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_SIP_INFO=convert \
  bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p2-info-convert
```

Em UDP, o cenário também repete o primeiro INFO com o mesmo CSeq e o mesmo parâmetro `branch` do Via. A captura registrou dois pedidos e dois `200` para a mesma transação, com um único evento de 120 ms no tronco. Para repetir TCP, defina `LUMINOR_LAB_P1_TRANSPORT=tcp` e use outro diretório. Para o controle com resposta sem evento, use `LUMINOR_LAB_P2_SIP_INFO=unnegotiated`. Ainda faltam o teste sob renegociação e a execução na VM.

| Diretório no contêiner | SHA-256 de `call.pcap` |
| --- | --- |
| `/var/tmp/luminor-p2-info-convert-udp-4` | `8ef6cfa36dc189602103e9140f4450cb6c89766597bf7f02ff534fac69b98ac1` |
| `/var/tmp/luminor-p2-info-convert-tcp-4` | `723d18e731188b9322017d52312eb5a5303a831afbc27d609d39875d810cbd69` |
| `/var/tmp/luminor-p2-info-unnegotiated-udp-4` | `9894d2c57f3fc97379a81fe6f3677373a29cf1ee01979c50645461985cc95f1a` |
| `/var/tmp/luminor-p2-info-retransmit-2` | `69455ae61d49bba63cdfd7d451cb2c7b7702713d25f261e0bc6dd22f3d956259` |

### Notificação de eventos RFC 4733 pelo RTPengine

O RTPengine `12.5.1.31-1` enviou uma notificação JSON por evento completo a `127.0.0.1:41999`. Na chamada de laboratório, cada evento chegou com três relatórios finais RTP, mas gerou uma única notificação. O campo `callid` nas duas notificações coincidiu com a sessão ativa `473.0` da consulta NG. A notificação do dígito 5 trouxe `from_tag` e o IP do chamador. A do dígito 9 trouxe `to_tag` e o IP do tronco. Ambas registraram 100 ms. A captura confirmou áudio PCMA bidirecional e a consulta NG após BYE mostrou zero sessões.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COLLECT_BASELINE=0 \
  LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_DTMF=keep LUMINOR_LAB_P2_DTMF_NOTIFY=1 \
  bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p2-dtmf-notify
```

O verificador lê os datagramas do PCAP e compara as notificações com a sessão NG ativa. O destino UDP é configurado apenas no namespace do ensaio. Evidências em `/var/tmp/luminor-p2-dtmf-notify-verified`. SHA-256 de `call.pcap` igual a `bb3ea54fdb2c66d4eb039eaf2fda6c4efb325ca23d2d15d0aa33f0add99137f4`.

### Conversão de RFC 4733 para SIP INFO

Com o pacote de módulos `0.1.0-lab17` e o RTPengine `12.5.1.31-1`, configure `"rtp_to_sip_info": true` no perfil de mídia. O padrão é `false`. O perfil exige `telephone_event` habilitado e aceita uma direção de conversão por vez. A configuração manda o RTPengine bloquear a passagem dos eventos RFC 4733 e notificar o OpenSIPS pelo loopback. O B2BUA consulta a sessão pelo identificador NG, confere um rótulo aleatório por chamada e envia `application/dtmf-relay` no diálogo oposto. As respostas aos INFO gerados encerram as respectivas transações locais.

No Debian 13.7 amd64, o SIPp enviou o dígito 5 com 120 ms do chamador e o dígito 9 com 240 ms do tronco, com três relatórios finais por evento. Em UDP e TCP, a captura mostrou exatamente um INFO por evento, com o Call-ID da perna de destino, o corpo esperado e um `200` com o mesmo CSeq. Nenhum pacote de evento RTP chegou aos destinos. Cada ponta recebeu 200 pacotes PCMA com o tom correto em todas as janelas. Após o BYE, a consulta NG mostrou zero sessões. Quando o ensaio enviou pelo loopback JSON inválido, um valor que não era objeto e uma notificação com a sessão ativa mas rótulo incorreto, os únicos INFO observados continuaram sendo os dos eventos reais.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COLLECT_BASELINE=0 \
  LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_DTMF=to-info \
  bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p2-rtp-to-info
```

Para repetir TCP, defina `LUMINOR_LAB_P1_TRANSPORT=tcp` e use outro diretório. O manifesto dos cinco módulos extraídos conferiu e o utilitário do instalador validou a configuração compilada com esses módulos. Também passaram a conversão SIP INFO → RFC 4733, o encaminhamento de ambos os métodos na mesma chamada, o failover ancorado e seis testes offline. Faltam os ensaios na VM e após renegociação.

| Artefato em `/var/tmp/luminor-rtp-to-info-package17-final` | SHA-256 |
| --- | --- |
| `luminor-sbc-opensips-modules_0.1.0-lab17_amd64.deb` | `b0f302f5386b589c3044f7f2f5dbe47c741ef6fdffccfff79d8a29a8d067b87e` |
| `reverse-udp/call.pcap` | `ec0d168d852133b17a4f068c01e071717d9b645a7db71757c6d74de4497c6727` |
| `reverse-tcp/call.pcap` | `cca38b9eac4e1cae79a60121e34dd80f6ea832e192eb56e9e8e78f19c4047f5b` |

### Métodos DTMF distintos na mesma chamada

Com os módulos `lab17`, use `"dtmf_info_leg": "caller"` para SIP INFO no chamador ou `"dtmf_info_leg": "callee"` para SIP INFO no tronco. A outra perna negocia RFC 4733. O perfil usa um fluxo de áudio ativo e exige `telephone_event` habilitado. Os campos `sip_info_to_rtp` e `rtp_to_sip_info` ficam reservados aos perfis que aplicam a mesma direção de conversão nas duas pernas. No perfil misto, o B2BUA recebe ou gera SIP INFO somente no diálogo indicado e o RTPengine anuncia `telephone-event` somente à outra ponta.

O RTPengine usa um buffer de 40 ms no fluxo originado pela perna RFC 4733 para silenciar o áudio correspondente ao evento consumido. No laboratório, bloquear apenas os pacotes de evento permitia que o relay sintetizasse o dígito em PCMA na perna INFO. Com o buffer e o modo de silêncio, os WAVs de destino passaram na análise dos tons de referência e o verificador confirmou silêncio após os quatro segundos de referência na perna INFO. A transcodificação pode substituir pacotes PCMA durante a injeção de um evento RTP.

As quatro chamadas com perfil restrito a PCMA passaram em UDP e TCP, com a perna INFO em cada posição. Os dígitos 5 e 9 chegaram à ponta oposta com 120 e 240 ms. Cada INFO recebeu `200` local e cada evento RTP apresentou três relatórios finais. Os PCAPs mostraram os métodos apenas nas pernas configuradas. As quatro ofertas iniciais enviadas com o método contrário ao esperado receberam `488`, sem INVITE de saída. As chamadas positivas confirmaram BYE e zero sessões posteriores. As regressões dos dois modos de conversão anteriores e os seis testes offline passaram.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COLLECT_BASELINE=0 \
  LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_DTMF=mixed-caller \
  bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p2-mixed-caller
```

Para testar o tronco com SIP INFO, use `LUMINOR_LAB_P2_DTMF=mixed-callee`. Para TCP, acrescente `LUMINOR_LAB_P1_TRANSPORT=tcp`. Use um diretório novo em cada execução. O cenário inicial foi validado em rota direta RTP/AVP com Debian 13.7 amd64.

### DTMF misto após 503 na Lightsail

`LUMINOR_LAB_P2_DTMF_FAILOVER=1` acrescenta um tronco primário sintético em `192.168.56.32` àquele perfil. Ele retorna 503. O verificador exige a resposta do primário antes do INVITE alternativo, ACK com Call-ID e CSeq correspondentes e ausência de UDP de mídia ou INFO nessa perna. A oferta inicial ao primário segue a mesma política DTMF do egresso. O verificador preserva a validação estrita da oferta e das respostas do diálogo atendido.

Na Lightsail, os módulos lab27v2test1 extraídos e o RTPengine lab18.1 completaram quatro chamadas pós-503 em UDP e TCP e um controle direto. As chamadas cobriram INFO no chamador e no tronco, e duas trocaram de porta por re-INVITE. SIP INFO e RFC 4733 preservaram 5 com 120 ms e 9 com 240 ms, o áudio PCMA foi confirmado pelos tons e a lista NG ficou vazia após BYE. A reanálise recusou deliberadamente uma expectativa com endereço primário errado. Os snapshots do host conferiram e o Alpha respondeu HTTP 200.

Os PCAPs e o manifesto estão em `/home/admin/luminor-lab/v2-systemd-lab27.wBLasRR0/p2-dtmf-failover.Pk2nnRfy`. SHA-256 da chamada TCP com INFO no chamador e re-INVITE `5d8649a5a427063d27417416a30b757e3fe5ce7f6436d5ae9722ccd6fb197c31`. O ensaio usa RTP/AVP, com a troca de porta antes da janela de áudio e DTMF do fixture.

| Diretório no contêiner | SHA-256 de `call.pcap` |
| --- | --- |
| `/var/tmp/luminor-p2-mixed-caller-udp-9` | `02c5371d9537f421dfe4545e6d0e662fd746c5049b98f5e790c33d04e67324d2` |
| `/var/tmp/luminor-p2-mixed-caller-tcp-9` | `7b8ce96f54931ca27c9dbe87d50ff66b2a9c77a96c92a6197bda7af3daef7b67` |
| `/var/tmp/luminor-p2-mixed-callee-udp-9` | `a8927f451ff2905a71254beb4dfab6f7368163afc4da62742d9d329083798e95` |
| `/var/tmp/luminor-p2-mixed-callee-tcp-9` | `2f0500864274f03f630481053d8425da7c8fa9b2fa53240be22e7ceb4a405040` |

### Renegociação no perfil DTMF misto

Em rota direta RTP/AVP, o chamador e o tronco puderam iniciar a renegociação, com SIP INFO em qualquer uma das duas pernas. Foram oito chamadas com OpenSIPS lab17, RTPengine 12.5.1.31-1 e SIPp no Debian 13.7 amd64, quatro sobre UDP e quatro sobre TCP.

Nas oito chamadas, o primeiro re-INVITE propôs o método DTMF contrário ao configurado para a perna. Recebeu `488` e ACK no diálogo de origem, sem INVITE no diálogo oposto. O re-INVITE seguinte manteve o método configurado, alterou a versão de origem do SDP e trocou as portas anunciadas pelos terminais de 25000 e 26000 para 21000 e 22000. A captura registrou `200` e ACK em ambos os diálogos. O ensaio iniciou os fluxos RTP após essa troca e confirmou que nenhum datagrama de mídia foi enviado às portas iniciais ou à porta 27000 da oferta recusada.

Nas novas portas, os dígitos 5 e 9 chegaram ao destino com 120 e 240 ms. O teste confirmou SIP INFO e `200` apenas no diálogo configurado para INFO, e `telephone-event` e eventos RTP apenas na outra perna. Os tons PCMA e o silêncio que substituiu o evento na perna INFO passaram na análise dos WAVs. Todas as chamadas terminaram por BYE e a consulta NG mostrou zero sessões. A validação preservou a configuração e os módulos instalados. Ainda faltam ensaios com mídia em andamento durante a troca, SDES, failover e repetição na VM.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COLLECT_BASELINE=0 \
  LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_DTMF=mixed-caller \
  LUMINOR_LAB_P2_DTMF_REINVITE_FROM=callee \
  bash lab/run-p0-isolated.sh pcma /var/tmp/luminor-p2-dtmf-reinvite
```

Para iniciar a renegociação no chamador, use `LUMINOR_LAB_P2_DTMF_REINVITE_FROM=caller`. Para configurar INFO no tronco, use `LUMINOR_LAB_P2_DTMF=mixed-callee`. Para TCP, acrescente `LUMINOR_LAB_P1_TRANSPORT=tcp`.

| Diretório no contêiner | SHA-256 de `call.pcap` |
| --- | --- |
| `/var/tmp/luminor-p2-dtmf-reinvite-caller-caller-udp-2` | `9847b4963971ccd818864d2f2cc11bfb2a0edaa9f60ccbb9fc089e82c0f7c17e` |
| `/var/tmp/luminor-p2-dtmf-reinvite-caller-callee-udp-2` | `3d520809f6b77ecbae4dbf743e10d20ae09f2e66c20cbcc1a6b261323d8c7a93` |
| `/var/tmp/luminor-p2-dtmf-reinvite-callee-caller-udp-2` | `f5147b64660732723733b6120c74a2135ec2673be289b95d23abfe204fc1ceb1` |
| `/var/tmp/luminor-p2-dtmf-reinvite-callee-callee-udp-2` | `443213799dea11871951d706f1da2692641051d8ee90cc8fe3252ecfaef9850f` |
| `/var/tmp/luminor-p2-dtmf-reinvite-caller-caller-tcp-3` | `278a02167f84a592809083f3f3db044a0f815f4b83ffb0efba9dd6d00ae6f06d` |
| `/var/tmp/luminor-p2-dtmf-reinvite-caller-callee-tcp-3` | `7e78d4a4576c41dd0119c724a75d4575df921d27ca187d0ed72f3ff6a6c5abbc` |
| `/var/tmp/luminor-p2-dtmf-reinvite-callee-caller-tcp-3` | `dc8db534a65e0830247dc1d8b19ef98efe9619f33f2da29b68eabf25d4bb48f0` |
| `/var/tmp/luminor-p2-dtmf-reinvite-callee-callee-tcp-3` | `40e298a7b16b2e4e713408dce93967781181d199cd066a0f4c22e2d558ac6212` |

### DTMF misto com SDES nas duas pernas

No contêiner e na Lightsail, duas chamadas com TLS mútuo e SDES-SRTP autenticaram 200 pacotes PCMA por ponta e confirmaram os tons em 20 de 20 janelas. Na fase seguinte, o verificador confirmou ao menos 15 quadros PCMA autenticados em cada janela de meio segundo antes e depois dos dígitos. A tentativa inicial dessa asserção sobrepôs a primeira janela ao evento de 240 ms e registrou 12 quadros PCMA. O ensaio final separa a janela inicial da injeção do evento. O perfil com INFO no chamador usou o fluxo TLS de ingresso já estabelecido.

Na perna RFC 4733, o receptor autenticou e decifrou um único evento convertido, verificando timestamp fixo, duração cumulativa e três relatórios finais. O PCAP mostrou os tipos de payload dinâmico apenas no caminho entre essa perna e o SBC. Com INFO no chamador, o tronco enviou 14 quadros de evento para o dígito 9 de 240 ms e recebeu oito para o dígito 5 de 120 ms. Com INFO no tronco, o chamador enviou oito para o dígito 5 e recebeu 14 para o dígito 9. A perna INFO recebeu o dígito e a duração correspondentes no diálogo estabelecido. Uma solicitação INFO com o dígito 3 na perna RFC recebeu 488, e os diálogos terminaram por BYE com zero sessões NG. [RFC 4733](https://www.rfc-editor.org/rfc/rfc4733.html)

Na Lightsail, a suíte usou OpenSIPS 3.6.10 com módulos lab26 extraídos e RTPengine lab18.1. Os arquivos ficam em `~/luminor-lab/packages/p2-dtmf-sdes-577c47e`. Rota padrão, interfaces, firewall, listeners, namespaces, PIDs do Alpha e configuração das engines conferiram antes e depois. O Alpha respondeu HTTP 200. Capture apenas em laboratório restrito, pois o tráfego NG inclui as chaves efêmeras.

| Caso | SHA-256 de `call.pcap` na Lightsail |
| --- | --- |
| INFO no chamador, `final-audio-caller` | `3a53bfbdfce0a614c4c70478df9d5060c6a5c5f3e5984e295ef8f492625ba736` |
| INFO no tronco, `final-audio-callee` | `7173bcf7139d7be40f31daa4e16a601d146d61bffbc6cecdc68e8c0f4cb38ac9` |
| Controle SDES com troca de chaves e portas | `59e882fc47cf8bd91840bb95e745b23da549207e08cd017e36c7ef43e50d1a17` |

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_SDES_DTMF_INFO_LEG=caller \
  bash lab/run-p1-tls-isolated.sh /var/tmp/luminor-p2-dtmf-sdes-caller sdes-both
```

Para a outra posição, use `LUMINOR_LAB_SDES_DTMF_INFO_LEG=callee` e um novo diretório de evidências. O controle de re-INVITE exercitou SDES sem conversão.

### DTMF com SDES após dois 503 e re-INVITE

No contêiner e na Lightsail, a conexão percorreu os troncos `.30 → .32 → .31` com TLS mútuo. O PCAP do trecho interno do proxy de teste correlacionou cada `INVITE → 503 → ACK` por Call-ID e CSeq antes do INVITE seguinte. Os troncos recusados ficaram sem datagramas de mídia. O chamador abriu o re-INVITE com a perna original ainda transmitindo SRTP pela porta `21000`. Em cada chamada na VM, sete pacotes PCMA do chamador foram capturados entre o re-INVITE e o 200. O ensaio observa a transmissão de ingresso nessa janela. A entrega de áudio é verificada antes e depois da transição.

Os terminais trocaram suas portas e chaves de envio. Cada ponta autenticou 200 pacotes PCMA em cada etapa, com os tons presentes nas 20 janelas. O verificador encontrou RFC 4733 somente na nova porta da perna configurada, `22010` com INFO no chamador e `21010` com INFO no tronco. Os dígitos 5/120 ms e 9/240 ms foram confirmados nos dois métodos. Um INFO na perna RFC recebeu 488 e o BYE deixou a lista NG vazia. Os controles de SDES sem conversão, DTMF direto e failover UDP também passaram.

| Caso na Lightsail | Quadros re-INVITE, 200 e ACK no ingresso | SHA-256 de `call.pcap` |
| --- | --- | --- |
| `correlated-caller` | 931, 958 e 960 | `4bd7c9a8f426e5c67e5e914891db3f214f98a5f8b61aa2fbbcc572648e24c03e` |
| `correlated-callee` | 929, 960 e 962 | `a7d02024152493ef5b708cbb7c458b5aca6c7832437c254b953b637551d0d51c` |

Evidências em `~/luminor-lab/packages/p2-dtmf-sdes-rekey-5b7e425`. O ensaio da VM usou OpenSIPS 3.6.10 com módulos lab26 e RTPengine lab18.1. Rota, interfaces, nftables, listeners, namespaces, PIDs administrativos e arquivos das engines conferiram. O Alpha respondeu HTTP 200. As capturas incluem chaves SDES efêmeras no trecho interno do laboratório e no NG.

```bash
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COMPILED=1 \
  LUMINOR_LAB_FAILOVER_RETRIES=2 LUMINOR_LAB_SIP_TRANSPORT=tls \
  LUMINOR_LAB_SDES_CALLER=1 LUMINOR_LAB_SDES_CALLEE=1 \
  LUMINOR_LAB_SDES_DTMF_INFO_LEG=caller LUMINOR_LAB_SDES_REINVITE=compatible-change \
  bash lab/verify-p5-failover.sh /var/tmp/luminor-dtmf-sdes-failover-caller
```

Na Lightsail, execute sob `aws-suite.lock`. Para INFO no tronco, use `callee` e um diretório novo.

### Re-INVITE pelo tronco e SDES assimétrico

No contêiner e na Lightsail, foram exercitados dez cenários após dois 503 com ACK correlacionado. Com re-INVITE iniciado pelo tronco, o ensaio usou SDES nas duas pernas, apenas no chamador e apenas no tronco. Com re-INVITE iniciado pelo chamador, repetiu os dois perfis assimétricos. Cada combinação foi executada com SIP INFO em cada posição.

O PCAP correlacionou oferta, 200 e ACK no mesmo diálogo e registrou PCMA transmitido pela porta antiga durante a oferta. As novas portas receberam 200 pacotes PCMA por ponta, com os tons em todas as 20 janelas. Os terminais autenticaram as pernas SDES e verificaram a origem e os pacotes na perna RTP/AVP. Os dígitos 5/120 ms e 9/240 ms passaram nos dois métodos, o SIP INFO na perna RFC 4733 recebeu 488 e o BYE deixou zero sessões NG. Somente o SBC e o alternativo selecionado participaram da mídia de saída.

Um cenário assimétrico apresentou dois pacotes da série antiga na porta nova durante a transição. O ensaio marca o início da nova série no payload PCMA para delimitar os 200 pacotes medidos. A validação usa a sequência do pacote marcado. O controle local reordenou um pacote antigo após a marca e retirou o último pacote novo. O verificador recusou a série incompleta.

As capturas finais e os arquivos `rekey-in-flight.tsv`, `retry-transactions.tsv` e `sessions-after.json` estão em `~/luminor-lab/packages/p2-dtmf-asymmetric-9a22e44/anchored-*`, com manifesto `anchored-pcap-sha256.txt`. OpenSIPS lab26 e RTPengine lab18.1 foram usados na Lightsail. Rota padrão, interfaces, nftables, listeners, namespaces e configuração das engines conferiram antes e depois. O Alpha `9a22e44` manteve os PIDs administrativos e respondeu HTTP 200 após a matriz. A captura contém o SDP de laboratório com chaves efêmeras.

| Caso da repetição final | SHA-256 de `call.pcap` |
| --- | --- |
| `anchored-reverse-change-11-caller` | `5057bf3f6733dbc66e7cc931657eea1246de1def3d2a9bc859b9d81f39c0f89f` |
| `anchored-reverse-change-10-caller` | `7798b96ddb72360fa9329fe047191ac19781dda59d096a9c8e7abdd3c88c9038` |
| `anchored-reverse-change-01-callee` | `251355f65f418a904d8d1d6bafa60c9f27ceb256718ea437c87d9568aa20f97e` |
| `anchored-compatible-change-10-callee` | `c67d2a0aa43efd94bde4bafc1e994b0cdf7abb1f8442f9c40f5fbe653e6d198f` |
| `anchored-compatible-change-01-caller` | `e4c434082f58a6882b9a8bc2cd2d686c4b6c920014460cf1abeae60ad2ffbace` |

Para repetir a partir do comando anterior, use `LUMINOR_LAB_SDES_REINVITE=reverse-change` para o tronco iniciar. Os flags `LUMINOR_LAB_SDES_CALLER` e `LUMINOR_LAB_SDES_CALLEE` selecionam as pernas seguras. Use `1/0` para SDES no chamador ou `0/1` para SDES no tronco.

### Filtragem estrita de payload RTP

O candidato do RTPengine 12.5.1.31 implementa a flag NG `strict-payloads` para a sessão. No caminho userspace, o daemon consulta os codecs vigentes de cada fluxo antes de contabilizar o pacote como recebido ou encaminhá-lo. O mapa de estatísticas mantém os payloads retirados por renegociação para preservar os contadores, por isso ele não autoriza o encaminhamento. Para a configuração de kernel, o candidato preenche a lista com os payloads vigentes elegíveis e usa a flag `pt_filter` existente para devolver os demais ao userspace. A ABI do módulo foi preservada. O percurso em kernel ainda precisa de validação experimental na VM.

Com o daemon Debian `12.5.1.31-1` de referência, o PCAP mostrou sete pacotes PT 101 encaminhados em cada sentido apesar da remoção de `telephone-event` do SDP. Com o candidato e a flag ativa, as duas pontas ainda enviaram sete pacotes cada, mas o relay registrou PT 101 desconhecido e nenhum evento chegou ao par. Cada ponta recebeu 200 pacotes de áudio PCMA, sem lacunas, e os tons passaram em todas as 20 janelas. No controle com o evento negociado, os dígitos 5 e 9 de 100 ms passaram nos dois sentidos. Passaram também as regressões DTMF misto e PCMA ↔ G.729 no candidato sem a flag. As chamadas terminaram por BYE com zero sessões nas consultas NG.

O builder requer Debian amd64, o daemon padrão `12.5.1.31-1` e a fonte original da mesma versão. O arquivo original tem SHA-256 `c9f867e2211b34737621d029d187c6cddec030e36dddc5276d575a18b3221d4f`. A fonte do daemon traz a licença GNU GPL versão 3. O ensaio só substitui o executável dentro de um namespace de montagem privado, preservando o pacote Debian instalado.

As dependências de compilação usadas no Debian foram `build-essential`, `pkg-config`, `gperf`, `libglib2.0-dev`, `libssl-dev`, `libevent-dev`, `libpcre2-dev`, `zlib1g-dev`, `libcurl4-openssl-dev`, `libjson-glib-dev`, `libwebsockets-dev`, `libnftnl-dev`, `libmnl-dev`, `libiptc-dev`, `libxtables-dev`, `libpcap-dev`, `libhiredis-dev`, `libavcodec-dev`, `libavformat-dev`, `libavutil-dev`, `libswresample-dev`, `libavfilter-dev`, `libspandsp-dev`, `libopus-dev`, `default-libmysqlclient-dev`, `libbcg729-dev`, `libmosquitto-dev` e `liburing-dev`.

```bash
bash lab/build-p2-rtpengine-candidate.sh "$archive" /var/tmp/rtpengine-strict-build
sudo env LUMINOR_LAB_MODULE_DIR="$modules" LUMINOR_LAB_COLLECT_BASELINE=0 \
  LUMINOR_LAB_RTPENGINE_BINARY=/var/tmp/rtpengine-strict-build/rtpengine \
  LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_DTMF=probe-strip \
  LUMINOR_LAB_P2_STRICT_PAYLOADS=1 \
  bash lab/run-p0-isolated.sh pcma /var/tmp/rtpengine-strict-drop
```

Para o controle positivo, use `LUMINOR_LAB_P2_DTMF=keep` e outro diretório. O ensaio original substituiu o binário padrão apenas no namespace de montagem. A seção seguinte registra a execução com os pacotes instalados e a confirmação obrigatória.

| Artefato no contêiner | SHA-256 |
| --- | --- |
| `/var/tmp/rtpengine-strict-payloads-candidate` | `91b3f4ec1020879a100e4a8ffddc416a8ef67e8384e303c181dc5f29fc5da161` |
| `/var/tmp/luminor-p2-strict-control-1/call.pcap` | `c681fcdebd7d6dc9837cf324aaeb6e90b5f0fb2e672e7e97f79a88b99d1a0f08` |
| `/var/tmp/luminor-p2-strict-drop-2/call.pcap` | `bcfa1c9fa1e5dd32b818248d2f78c8479e68a3f5c94c5b3fc0548a72e8882c57` |
| `/var/tmp/luminor-p2-strict-keep-2/call.pcap` | `5f6e94c7e37291bde21840b66ec29a87621157987dfd760780af62b891f4860c` |
| `/var/tmp/luminor-p2-strict-mixed-1/call.pcap` | `391b9bd4bae43b67619b2e91967d72192c473c321aee9cc79cb2cf18d3d5bb7a` |
| `/var/tmp/luminor-p2-strict-g729-2/call.pcap` | `7406c13d4cf31c68e1313b371224e6c795ea7a61d90da2d372f9c88e7ea41d5b` |

### Instalação e confirmação da filtragem estrita

O conjunto Debian `0.1.0-lab18.1` instala o daemon Luminor em `/usr/lib/luminor/sbc/rtpengine/rtpengine`. A unidade de mídia usa o mesmo inicializador validado na bancada, que verifica o SHA-256 antes da execução. O OpenSIPS verifica o manifesto dos módulos antes de carregar a configuração. Ambos os manifestos ficam junto aos binários e permaneceram disponíveis na instalação com a exclusão de `/usr/share/doc` ativa. O hash do executável Debian em `/usr/bin/rtpengine` permaneceu o mesmo. [Instalação e configuração](../installation/config-deb.md#pacote-do-rtpengine-luminor)

Com os três pacotes configurados por `dpkg` no contêiner Debian 13.7 sem rede externa, `systemd-analyze verify` aprovou os arquivos das unidades e o compilador instalado reproduziu a configuração da bancada byte a byte. O verificador de configuração do OpenSIPS aprovou o resultado. Uma cópia do manifesto com hash inválido, montada em namespace isolado, impediu a inicialização do RTPengine. Durante as quatro chamadas UDP e TCP, `/proc` confirmou o daemon Luminor em execução.

O perfil com `telephone_event: false` ativou o filtro por padrão. As respostas NG da oferta e da resposta SDP confirmaram `strict-payloads`. As duas pontas enviaram sete pacotes PT 101 sem negociação e nenhum chegou ao destino. Cada ponta recebeu 200 pacotes PCMA sem lacunas e o BYE deixou zero sessões NG. No controle com `telephone_event: true` e `strict_rtp_payloads: true`, os dígitos negociados de 100 ms continuaram chegando nos dois sentidos. O failover com mídia ancorada também passou.

Com o RTPengine Debian de referência e o perfil estrito, o OpenSIPS descartou a resposta SDP sem confirmação, pediu a remoção da mídia e respondeu `503` ao chamador. As capturas UDP e TCP confirmaram ausência de INVITE ao tronco, e a lista NG ficou vazia. Sem exigir a política, o mesmo daemon completou a chamada de controle com DTMF negociado.

Para executar os controles no laboratório, use `LUMINOR_LAB_P2_STRICT_PAYLOADS=1` e `LUMINOR_LAB_P2_DTMF=probe-strip` ou `keep`. O inicializador seleciona o binário instalado pelo pacote. Para o controle com o daemon Debian, use o módulo OpenSIPS atualizado em um ambiente de laboratório sem o pacote de mídia Luminor e acrescente `LUMINOR_LAB_P2_STRICT_UNSUPPORTED=1` ao caso `probe-strip`. A bancada original não tinha `/proc/rtpengine/control`. Os ensaios posteriores da Lightsail registram o funcionamento sob systemd, a retirada de payload após re-INVITE e os contadores de encaminhamento em kernel. [Resultados da Lightsail](lightsail-lab18.md#encaminhamento-e-filtragem)

| Pacote ou captura | SHA-256 |
| --- | --- |
| `luminor-sbc-config_0.1.0-lab18.1_all.deb` | `92415aac556861fffeeec39be46073ee9b633af913c42fdea44cbb8bc54ef26d` |
| `luminor-sbc-opensips-modules_0.1.0-lab18.1_amd64.deb` | `4ea92d96918b81487d4cdc9862421059bfa7a05fdb78f8d53ecf1a3d1c6bba18` |
| `luminor-sbc-rtpengine_0.1.0-lab18.1_amd64.deb` | `ed99c71cf7a2411f4283e146d39c88d4deec80bd4e478fb170ae6231f1adfa17` |
| `/var/tmp/luminor-strict-installed-drop-udp/call.pcap` | `3dfb01244ec6e2565f16fcd8ddaef017d4035c33c1e671ef3c85371a133a0cb7` |
| `/var/tmp/luminor-strict-installed-drop-tcp/call.pcap` | `f75e86e18fff11cafbfe3ff8299a4d61f3b70088a3e3a6b79265a91d6ea353c7` |
| `/var/tmp/luminor-strict-installed-keep-udp/call.pcap` | `4e9a26aae45b4c6675156149e4a1b724b77a67dff54225e5c70d589130c48e7d` |
| `/var/tmp/luminor-strict-installed-keep-tcp/call.pcap` | `4770fc7f4311bced9f3030350195168b6d8a4b4a534a5761295e6e1f67749839` |
| `/var/tmp/luminor-strict-no-ack-lab18/call.pcap` | `1e553596accee78e66b04dd105a7ec6bba6e1fcf4c058374df74f0c7a7cf388a` |
| `/var/tmp/luminor-strict-no-ack-final-tcp/call.pcap` | `67a3c8b7cfda493a2121584fd0a8eed40aa4b1968994aa18d748087781a9f78c` |
| `/var/tmp/luminor-strict-installed-failover/call/call.pcap` | `42977a0a5e7262031928963e07c95f7b8063b351d8dbf9e9a8cf5af23a5304bc` |

## Evidência inicial da política de codecs

No Debian 13 com RTPengine 12.5.1.31-1, o perfil recebeu a ordem de payloads 0, 8, 9 e 101. Na saída, a variante keep ofereceu 0, 8 e 101. A variante strip ofereceu 0 e 8. As duas chamadas produziram áudio PCMA nos dois sentidos, 200 pacotes por ponta sem lacunas, e o teste com somente G.722 recebeu 488 sem INVITE de saída. O RTPengine manteve PCMU à frente de PCMA na oferta gerada, apesar de PCMA estar configurado como preferido. A ordenação continua pendente de correção.

Para reproduzir, use em namespace isolado `sudo env LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_DTMF=keep bash lab/run-p0-isolated.sh pcma /var/tmp/p2-codecs-keep`. Repita com `LUMINOR_LAB_P2_DTMF=strip` e outro diretório. Compare as linhas SDP m=audio no PCAP. Os arquivos observados estão em /var/tmp/luminor-p2-codecs.LkIYl5.

## Correção da ordem de codecs

A captura NG mostrou que o compilador enviava PCMA em codec-except e também em codec-offer. No RTPengine 12.5, a combinação preservou a ordem original. O compilador agora envia uma única lista codec-offer quando há preferências, com os codecs preferidos primeiro e os demais permitidos em seguida. Perfis sem preferências mantêm codec-except.

Na repetição em /var/tmp/luminor-p2-order.CdSQbV, a saída anunciou 8 0 101 em keep e 8 0 em strip. G.722 continuou ausente, a oferta com somente G.722 retornou 488 sem INVITE de saída e as duas chamadas passaram com 200 pacotes por ponta e os tons esperados. A regressão de captura passou em 4/4.

| Captura | SHA-256 |
| --- | --- |
| keep/call.pcap | 6f7bdcc0ae6271aac36aef0a5ca8cb775afd7f39fdfc98e14909e973ab81e43e |
| strip/call.pcap | 9c0d164764406d056d7e84979dd973f5b2d13a107024edc2b57562f6613bdd7b |

## Evidência de saturação e expiração no relay

Em /var/tmp/luminor-p2-cac.SEjVNV/run, durante uma chamada real com limite de uma sessão, o RTPengine 12.5.1.31-1 respondeu load limit à segunda oferta NG. A sessão original continuou ativa, com contadores RTP nos dois sentidos e encaminhamento em userspace. A chamada completou BYE, com 200 pacotes e os tons esperados em cada ponta. Após o BYE, o relay aceitou outra oferta e a removeu após 9,02 segundos sem resposta.

Para reproduzir no Debian 13, execute `sudo env LUMINOR_LAB_P2_LIMITS=1 bash lab/run-p0-isolated.sh pcma /var/tmp/p2-limits-novo`. Os arquivos relay-saturation.json e relay-expiration.json registram a recusa, os contadores e a expiração. Na primeira tentativa, reduzir apenas offer-timeout não expirou a oferta dentro da janela de 20 segundos. A repetição limitou também os timeouts de fluxos ativos e inativos. As três opções valem somente para este cenário. A resposta SIP a uma segunda chamada concorrente continua pendente.

## Saturação pelo fluxo SIP

Com duas origens autorizadas, a segunda chamada atingiu o limite do relay. O log declarou Parallel session limit reached e could not engage offer. A sessão original permaneceu listada, mas a segunda origem ficou sem resposta final na janela de dois segundos. O PCAP mostrou um INVITE de saída B2BUA com o endereço e a porta de mídia originais da segunda origem, 192.168.56.41:24000. Isso viola a ancoragem obrigatória. Verificar apenas a resposta de b2b_init_request depois da chamada da função foi insuficiente e a tentativa de correção foi descartada.

Para reproduzir, execute em uma bancada isolada `sudo env LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P2_LIMITS=1 bash lab/run-p0-isolated.sh pcma /var/tmp/p2-sip-cac-novo`. O teste exige resposta 503 e preservação da primeira sessão. O verificador SIP também exige apenas um diálogo de saída. Os artefatos estão em /var/tmp/luminor-p2-sip-cac.871pUK/run. SHA-256 de call.pcap igual a 259319bf4c00ac44ddfea6f5a02653e91c328da0a2ba2aa31e67eff18361da86. A regressão independente PCMA ↔ G.729 e os quatro testes de captura passaram.

## Correção candidata de ancoragem obrigatória

O callback B2BUA do RTP Relay realizava a oferta na preparação da mensagem local e descartava a indicação de falha. O patch para OpenSIPS 3.6.10 marca o INVITE inicial quando a oferta ao relay falha. O módulo TM descarta a transação de saída antes do envio. A rota de entrada retorna 503 quando a inicialização B2BUA falha.

Na VM Debian 13, os módulos tm e rtp_relay recompilados a partir da revisão 777caadd07 foram carregados em diretório separado. No teste de saturação, a segunda origem recebeu 503 e o PCAP mostrou apenas o INVITE da primeira chamada no egresso. A primeira manteve áudio PCMA bidirecional, com 200 pacotes por ponta, e completou BYE. A regressão PCMA ↔ G.729 e os quatro testes de captura também passaram. Foram observadas retransmissões de 503 após o ACK de teste.

Artefatos em /var/tmp/luminor-p2-native.FP9Tot. SHA-256 de run/call.pcap igual a 828b9bd8bb261c25dfadce2e6b948e8fb3e06432fb2d9a20b3bfbfd179d13d2a.

Em um checkout confiável no Debian 13, instale gcc, libc6-dev, make, flex, bison, patch, pkgconf, libssl-dev e curl. Execute:

```bash
bash lab/build-p2-opensips-candidate.sh /var/tmp/p2-native-build
sudo env LUMINOR_LAB_MODULE_DIR=/var/tmp/p2-native-build/modules LUMINOR_LAB_P2_LIMITS=1 LUMINOR_LAB_P1_NUMBER=7000 bash lab/run-p0-isolated.sh pcma /var/tmp/p2-native-test
```

O build valida o SHA-256 da fonte e a revisão do pacote instalado. Os módulos candidatos ficam no diretório de build. O pacote oficial instalado continua com o comportamento original. A distribuição da correção e a política em renegociação seguem pendentes.

### Encerramento da transação recusada

A captura anterior mostrava ACK correspondente ao 503 e retransmissões posteriores. A rota principal descartava os ACKs que chegavam ao script. A rota agora entrega esses ACKs ao TM para reconhecer a transação original, sem encaminhá-los. Na repetição com os módulos candidatos, a captura mostrou um 503 seguido de um ACK e nenhuma retransmissão durante a chamada ativa. O SBC criou apenas o diálogo de saída original, que terminou com BYE e 200 pacotes por ponta. O runner confere as contagens de 503 e ACK automaticamente.

Artefatos em /var/tmp/luminor-p2-ack.vXUr8L/run. SHA-256 de call.pcap igual a 94c76887559c44cef42cce76fc20d546c2ba71a23d88f3aa1a751a13204a49f8.

Em 30/11/2026, o pacote `lab14` repetiu esse controle no contêiner Debian 13.7. Com `LUMINOR_LAB_COLLECT_BASELINE=0`, o runner executa os testes funcionais de áudio, ACL e saturação sem iniciar o coletor que exige `sysstat`. Houve um 503 e um ACK, a primeira chamada manteve 200 pacotes PCMA por ponta e a lista NG terminou vazia. SHA-256 de `/var/tmp/luminor-reinvite-change-lab14/cac/call.pcap` igual a `a38ba567c0be5eaa2bef42661cbe8d55f7837a987b50d0317d973ad121d4da1a`.

A regressão PCMA ↔ G.729 também passou com `lab14`, com os dois tons em 20 de 20 janelas. O ensaio usou os cabeçalhos de `libbcg729-dev` `1.1.1-3+deb13u1` extraídos do `.deb` verificado e a biblioteca já presente no Debian. SHA-256 de `/var/tmp/luminor-reinvite-change-lab14/g729-complete/call.pcap` igual a `b2773d1c72e4f050a13c698025db61082a6cd68870a930fcb38bac6c4d428d42`.

Na Lightsail, a correção empacotada em lab18.1 também preservou a primeira chamada e permitiu que o próprio trunk recusado completasse uma nova chamada após a liberação por BYE. [Capturas da saturação e da chamada de recuperação](lightsail-lab18.md#admissão-sip-e-sdes-direto)

### Quota de transcoding solicitado explicitamente

Em `rtpengine.conf`, `max-codec-transcoding-sessions` limita as chamadas locais que solicitam uma conversão no modelo de oferta e resposta NG por `codec.transcode` ou pela flag equivalente. O valor `-1` desativa a quota, `0` bloqueia novas reservas e um inteiro positivo define o teto. O launcher passa a opção configurada ao daemon. O binário Debian sem o patch recusa a opção na inicialização.

O RTPengine 12.5.1.31 tem um teto de sessões totais e uma métrica amostrada de mídias em transcoding. A quota Luminor usa uma reserva atômica por objeto de chamada antes de publicar uma nova sessão, e antes de alterar a mídia quando uma sessão já existe. A reserva acompanha o objeto até o teardown e a liberação das referências. A falha de associação do diálogo anterior à mídia devolve uma vaga recém-reservada. Em uma renegociação existente que falhe após começar a aplicar alterações de mídia, a vaga permanece reservada por precaução.

O controle contabiliza o pedido explícito mesmo quando a negociação acaba mantendo o codec de origem. A quota é local ao processo. A cobertura de transcoding implícito, outros comandos NG, mudanças de DSP e restauração de sessões via Redis ou HA continua pendente. O patch pode ser retirado quando houver reserva seletiva equivalente na engine. [Opções RTPengine 12.5](https://rtpengine.readthedocs.io/en/mr12.5/rtpengine.html) · [Protocolo NG](https://rtpengine.readthedocs.io/en/latest/ng_control_protocol.html)

Com uma vaga ocupada por uma chamada PCMA ↔ G.729, o ensaio retornou 503 e ACK para outro INVITE, sem INVITE de saída correspondente. A chamada original manteve 200 pacotes PT8 para o chamador e 200 PT18 para o tronco, com os tons esperados. Uma ponte PCMA negociada via NG coexistiu, e a tentativa de convertê-la durante a saturação recebeu `load limit` e preservou a ponte. Depois do BYE, o teste validou rollback em diálogo inválido, uma admissão numa disputa de dois Call-IDs, reutilização da reserva pelo mesmo Call-ID e readmissão com novo Call-ID após expiração. A lista NG terminou vazia.

O pacote lab25.2 foi compilado em contêiner a partir da fonte Debian fixada com SHA-256 `c9f867e2211b34737621d029d187c6cddec030e36dddc5276d575a18b3221d4f` e inclui a licença do RTPengine. O SHA-256 do pacote é `0d114c2c48c416b9a6874641e2394057dc0fd21e6cc0370c50f74a0ee6abc647`. O pacote e o binário extraído foram conferidos antes do ensaio na VM. O primeiro ensaio na Lightsail rodou com o daemon instalado porque o runner só montava o candidato sobre o caminho Debian. O runner corrigido também monta o binário e o manifesto no caminho Luminor, dentro do namespace privado. A repetição completou após a reconexão SSH, com rota e firewall preservados.

Para repetir, use `LUMINOR_LAB_P2_CODEC_QUOTA=1`, `LUMINOR_LAB_RTPENGINE_BINARY` apontando para o daemon extraído, `LUMINOR_LAB_MODULE_DIR` apontando para os módulos lab24, e `LUMINOR_LAB_COLLECT_BASELINE=0` com `lab/run-p0-isolated.sh g729` em um diretório novo. No contêiner também passaram PCMA padrão e a regressão de filtragem de DTMF em userspace.

| Captura | SHA-256 |
| --- | --- |
| Lightsail `~/luminor-lab/evidence/codec-quota-lab25.2/call.pcap` | `87c18221503743bb9b818ecd23d5f4fae587b8b5b0838362b83b59c442cd91be` |
| Contêiner `/var/tmp/luminor-rtpengine-lab25.2-local/evidence/call.pcap` | `b071a5bdc8c5d102d96535bd5905632dd6f9e55946d63dc2ccb5805e9bfe4453` |
| Contêiner `/var/tmp/luminor-rtpengine-lab25.2-local/pcma-default/call.pcap` | `91df64012c618c4eb5a0e0413f217c33481e3e84ed94e4f6b359ff892442b54a` |
| Contêiner `/var/tmp/luminor-rtpengine-lab25.2-local/strict-dtmf/call.pcap` | `ea96cc9f5f5df87b12cf35c5c2f2c432a8113332d6f45ebc087f16a3c60fd259` |

#### Quota zero com ponte PCMA

Execute `lab/run-p0-isolated.sh pcma <evidências>` com `LUMINOR_LAB_P2_CODEC_QUOTA=zero`, `LUMINOR_LAB_COLLECT_BASELINE=0` e os caminhos de lab26 e lab25.2 em `LUMINOR_LAB_MODULE_DIR` e `LUMINOR_LAB_RTPENGINE_BINARY`. A opção de ensaio configura `max-codec-transcoding-sessions = 0`. Com um diálogo SIPp PCMA em andamento, uma oferta NG separada solicita G.729 e deve receber `load limit` pela quota de codec. O verificador exige que a sessão PCMA permaneça a única sessão da lista e que continue em bridge.

Com OpenSIPS 3.6.10 lab26 e RTPengine 12.5.1.31 lab25.2, passaram 200 pacotes PCMA por ponta, sem duplicatas nem lacunas, e tons de quatro segundos. O PCAP confirmou RTP após a recusa nas duas pontas, com 107 pacotes por ponta no Docker e 105 na Lightsail. A lista NG ficou vazia após o BYE. Na VM, a fila exclusiva foi liberada, rota padrão, interfaces, firewall, listeners e namespaces conferiram e o Alpha respondeu HTTP 200.

| Evidência | SHA-256 |
| --- | --- |
| Docker `/var/tmp/luminor-p2-quota-ng.aWcNgfyF/codec-zero-final/call.pcap` | `acd2762b0e093997cb8b7dc60ea254b2f46d0c9b598d211290e3985273dd7eb3` |
| Lightsail `~/luminor-lab/packages/p2-codec-zero-7a66438/verified/call.pcap` | `13617f4b6fac0f3c84f667268d2802fdfd82b8ca5d1b0dc18bc7736bbcdc8356` |
| `codec-zero.json` nas duas execuções | `4bbe90595f6a8e422807095e4283c20a70c0d99140773d0df876d2ab5d8c57da` |

A regressão de uma vaga passou no Docker com CANCEL, preservação da chamada em transcoding, disputa entre ofertas e readmissão após timeout. O primeiro preflight G.729 parou com a falta do cabeçalho de bcg729. A repetição usou os cabeçalhos e a biblioteca do pacote de desenvolvimento já extraído. O PCAP `/var/tmp/luminor-p2-quota-ng.aWcNgfyF/codec-one-verified/call.pcap` tem SHA-256 `5c62d6e8b51753b24acdaf8c784286dafd9d2a02a867bd545163444313d00d5f`.

### Perfil de mídia por membro estático

Um membro de `route_groups` pode referenciar um `media_profile`. A rota continua exigindo um perfil explícito como limite da política. O perfil do membro pode restringir os codecs ou mudar a preferência dentro da lista permitida. Transporte RTP ou SDES, DTMF e filtragem estrita precisam coincidir com os da rota. Se o membro selecionado omite o campo, herda o perfil da rota.

O primeiro incremento validou prioridade e custo fixo com disponibilidade estática, em rotas legadas e V2. A política por membro exige que a rota esteja sem retry efetivo. O compilador resolve o perfil junto ao destino e reutiliza a validação SDP e o relay existentes. O simulador informa o mesmo perfil efetivo. Quando a oferta só contém um codec incompatível com a política do destino escolhido, o OpenSIPS responde 488 antes do egresso. Essa decisão SDP permanece fora da simulação estática.

O comando `unshare --net python3 -B lab/verify-routing-v2-runtime.py <evidências> <módulos> --group-media` passou no OpenSIPS 3.6.10 e no RTPengine 12.5.1.31 em Docker. O caso `7500` enviou apenas PT8 a `operator_b` com perfil `pcma`. Em `7501`, somente PCMU provocou 488 sem egresso. Em `7600`, a desativação do membro `operator_b` levou a `operator_a` com o perfil herdado `plain` e PT0 no fio. Digest sobre a URI original, ACK e limpeza NG passaram nos três casos. Chamadas SIPp complementares com PCMA usaram cada configuração, confirmaram 200 pacotes por ponta, tons em 20 de 20 janelas, BYE e zero sessões. A primeira tentativa de inspecionar o SDP via campo TShark agregou valores de `rtpmap` e `m=audio`. O ensaio automatizado confere os payloads diretamente em `m=audio`.

Em `/var/tmp/luminor-group-media-contract.U2HpUD8q`, a captura `group-media/sip.pcap` tem SHA-256 `2057c5386b20c5b26552f1839e928e769ab65daf06ec8d71d56f3bf5e5b63a3b`. A compilação usou o perfil `f8674ff843076ed3e1703cc10a6e42b959fd799ecb7f74f2c726f49b54cdcd0f` e produziu o artefato `17a1920b51cf723309ece3b3cb4e0e6e526bb2fad046a80c9693a19b80dbae42`. As capturas SIPp nos diretórios `audio-operator_a` e `audio-operator_b` têm SHA-256 `565613970a986d74d7706bb26f58556bbeb1b46e46c65e99614e7ed33caaf7d0` e `9704139279da8231e5da720fb0a2c999a2eb6b2090b990c35d6c21e0d852b0d9`, respectivamente.

A revisão arquitetural aprovou esta integração. QG2, QG3, QG6 e QG8 têm evidência no compilador, nos 48 testes Python de `lab`, em `opensips -C` e nos ensaios de sinalização e mídia. A recompilação de dois perfis anteriores sem o campo preservou os bytes emitidos. Para fallback após recusa inicial, a categoria precisa atravessar NG e TM associada à tentativa e ser decidida no B2BUA antes da resposta final. A segunda tentativa depende da limpeza da primeira entidade e de seus callbacks, da preservação da admissão lógica e da verificação de CANCEL concorrente. Os gates de ownership e concorrência dessa extensão continuam abertos.

#### Perfil de mídia com ponderação, tarifa e sondagem

Grupos dinâmicos sem retry efetivo também aceitam perfil de mídia por membro. O compilador captura o ID ao determinar a NAP e usa essa mesma escolha para selecionar a mídia e as políticas A/B. As atribuições de transporte, DTMF e filtragem permanecem compatíveis com o perfil da rota. O simulador informa o perfil do membro selecionado pela avaliação estática. Em grupos com sondagem, a seleção no fio pode mudar conforme a saúde observada.

O ensaio `lab/verify-routing-v2-runtime.py --dynamic-group-media` confirmou seis decisões em namespace isolado com OpenSIPS 3.6.10 e RTPengine 12.5.1.31. A ponderação enviou B `9900` e PT0 a `operator_a` e B `89900` e PT8 a `operator_b`. A tarifa aplicável escolheu `operator_b` com B `88800` e PT8. Sem tarifa aplicável, saiu B `9999` e PT0 por `operator_a`. A sondagem mudou de `operator_a` com PT0 para `operator_c` com PT8. O simulador continuou indicando o cenário estático em `operator_a`. Digest na URI original, ACK e zero sessões foram confirmados nos seis casos.

A captura `/var/tmp/luminor-dynamic-media.qC5We0HC/dynamic-media-final/sip.pcap` tem SHA-256 `2b7cf7d38fdb5b5c0271815d2004d1fe0fab4ae6720a54fae617c8bebcd2f5df`. O perfil tem hash `a435a8246193def5e8e5defae3f66bb22ed577ff00bcfb2df0789946fc61f559` e o artefato tem hash `6ef099d64002f24c690c81bc33ed2b320851bac2a967cb7aae8da784944b32b6`. Passaram 49 testes Python de laboratório, quatro testes SIPp offline, quatro testes do contrato POSIX e os ensaios de mídia estática, política numérica dinâmica e sondagem. A comparação sem alteração de perfil por membro e a comparação do perfil estático já homologado preservaram os três artefatos de referência byte a byte. A revisão independente confirmou que os seletores dinâmicos gravam o ID e o destino juntos e que o B2BUA usa o perfil efetivo.

#### Publicação do perfil por membro em systemd

A Lightsail validou `LUMINOR_LAB_SYSTEMD_GROUP_MEDIA=1` com `lab/verify-routing-v2-systemd.sh`, PostgreSQL 17 descartável e os módulos OpenSIPS lab26. O ensaio copiou os executáveis administrativos da release `15bb044` e trocou somente o compilador pela revisão `a255e09`, SHA-256 `075d05798095974ac56fd77b537e8f6879139f3b9166078eac1914b44cea8e29`. O Alpha instalado continuou ativo.

A API recusou o rascunho que alterava a política de payload do membro, com HTTP 422 no campo `routing_v2.routes[0].media_profile`. Revisões, artefato ativo, geração e processos das engines conferiram. A revisão válida selecionou `operator_b` e perfil `pcma`, com A/B `6100/97000` na simulação e no INVITE. O SDP de ingresso continha PT8 e PT0, e o egresso ofereceu só PT8. A API retornou 409 ao rollback com geração antiga. Com a geração vigente, o rollback restaurou `operator_a`, A/B `6000/7000` e o mesmo hash legado. A chamada de cada etapa entregou 200 pacotes PCMA por ponta e deixou zero sessões.

As evidências estão em `~/luminor-lab/packages/p2-group-media-systemd-a255e09/verified`. A captura candidata `candidate/call.pcap` tem SHA-256 `39d13b8e1159d5ee0ede833cb829f78da34e686e40a49fa474b2c27dba78e84c`. O estado das três implantações em `deployment-state.json` tem SHA-256 `3f51d1f2a6e646b7e124cc6609ac6c7bc90c6dae41301a51e782d1eba9365faa`. Após a limpeza, rota padrão, interfaces, listeners, firewall e namespaces conferiram com a medição inicial. O Alpha respondeu HTTP 200. A repetição ERE com o mesmo executor confirmou o 422 por campo, quatro chamadas e rollback para o hash legado.

#### Publicação de mídia por tarifa em systemd

O modo `LUMINOR_LAB_SYSTEMD_GROUP_MEDIA=1` passou com a release Alpha `919a4b7` como entrada somente leitura, módulos lab26, PostgreSQL 17 descartável e namespace exclusivo na Lightsail. A API recusou o perfil incompatível com HTTP 422 e preservou rascunhos, geração ativa, artefato e processos. Em tarifa vigente, a revisão válida selecionou `operator_b`, A/B `6100/97000` e perfil `pcma`. O INVITE confirmou os números e ofereceu só PT8 diante de PT8 e PT0 no ingresso. Em `2037-01-01T00:00:00Z`, a simulação da mesma revisão indicou `operator_a`, A/B `6200/87000` e perfil `plain`, com os mesmos hashes.

O rollback recusou a geração antiga com 409 e restaurou o hash legado com a geração vigente. As chamadas de referência, publicação e rollback entregaram 200 pacotes PCMA por ponta e zero sessões finais. As evidências estão em `~/luminor-lab/packages/p2-tariff-media-systemd-919a4b7/verified`. A captura candidata tem SHA-256 `31621d83a592d46d1710e71a128dab1300305e410199e7c0cd13a6342f128305`, a decisão após o vencimento `5c3d1317c1a8d50367b2bcacb280c4af224b44e5abb45a144f207eb6a9199b47` e o estado das três implantações `aa8e1db4d2e2440081b62585bdd0c666a421658579001c646646cf85f3f18618`. Após o ensaio, os snapshots do host conferiram, a fila foi liberada e o Alpha respondeu HTTP 200.

### Retorno da limpeza dos flags do RTP relay

No OpenSIPS 3.6.10, limpar um valor de contexto com `NULL` ou string vazia liberava o campo sob o lock do RTP relay e retornava erro. O interpretador registrava a atribuição como falha, inclusive ao limpar um campo que já estava vazio. O B2BUA pode restaurar os flags em um contexto de mídia reutilizado. A limpeza continua necessária nessa restauração, pois o valor anterior pode estar preenchido. As versões consultadas das branches oficiais `3.6` e `master` exibiam o mesmo retorno. [Setter da versão fixada](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/rtp_relay/rtp_relay.c#L667-L725) · [Contexto do relay](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/rtp_relay/rtp_relay_ctx.c)

O patch `3.6.10-report-rtp-context-clear-success.patch` retorna sucesso após a limpeza de um campo válido. Mantém a mesma liberação, o mesmo lock e os retornos negativos para falhas de resolução, criação e atualização do contexto. A revisão independente conferiu o reuso por perna, o efeito no retorno e a ausência de alterações nas referências. A alternativa de omitir a atribuição poderia deixar flags prévios. O patch segue a licença GPL-2.0-or-later do arquivo upstream. Remova-o quando a release fixada retornar sucesso para as duas formas de limpeza e passar a prova pareada.

O pacote `0.1.0-lab-context-clear` foi compilado offline em Debian amd64 com o tarball OpenSIPS 3.6.10 fixado pelo build, dependência de pacote `opensips (= 3.6.10-1)` e manifesto interno verificado. O controle foi compilado do checkpoint `319376b` com o mesmo tarball. Os dois módulos RTP relay exportaram o mesmo conjunto de 53 símbolos. A seção de código dos módulos TM, B2B Logic, B2B Entities e RTPengine foi idêntica nas duas builds. No teste local e na Lightsail, o controle registrou quatro erros ao limpar por `NULL` e string vazia, incluindo as repetições. O candidato respondeu 200 com as mesmas leituras de volta e zero erros.

O lote `~/luminor-lab/packages/rtp-context-clear-319376b/v3` extraiu o pacote em diretório descartável e executou a fila exclusiva com RTPengine lab25.2. O failover V2 503 → 200 passou com o perfil RTP sem flags e com a política explícita que filtrou PT9 e PT101, mantendo PT8 na oferta dos dois destinos. Cada chamada confirmou 200 pacotes PCMA por perna e quatro segundos de áudio bidirecional. CANCEL chegou à perna alternativa, com 200 para CANCEL e 487 para INVITE. O cenário misto DTMF sobre TLS preservou RFC 4733 no lado previsto e comprovou PCMA autenticado sobre SRTP. Todas as sessões NG foram removidas. O Docker anterior não confirmou `strict-payloads` com seu daemon original. A repetição offline passou com lab25.2. Duas preparações da Lightsail omitiram arquivos do executor RTPengine. A matriz final usou o checkout integral. As configurações e os listeners do host conferiram, e o Alpha respondeu HTTP 200.

Para reproduzir a prova mínima, use `lab/verify-rtp-context-clear.sh` tanto com os módulos do controle quanto com os do candidato. A regressão de áudio usa `lab/verify-p5-failover.sh` com `LUMINOR_LAB_COMPILED=1`, `LUMINOR_LAB_ROUTING_V2=1` e `LUMINOR_LAB_CHECK_RTP_CONTEXT_CLEAR=1`. Execute com `LUMINOR_LAB_FAILOVER_MEDIA=0` e `1`. O ensaio qualifica o módulo no laboratório. A instalação persistente e os gates de homologação geral continuam pendentes.

O lote complementar `~/luminor-lab/packages/rtp-context-clear-319376b/live-v2` repetiu a rota que havia registrado dois avisos. Com o novo módulo, os dois controles 486 passaram sem erro de atribuição. Os quatro 503 locais geraram duas decisões a3 no journal escrito diretamente pelo OpenSIPS. A API e o replay mantiveram 45 CDRs, nove sessões comerciais, dez tentativas e oito decisões. Essa prova usa o mesmo bundle e o mesmo executor do [lote V2 original](call-health-intelligence.md#escrita-direta-no-journal-com-rota-v2-dinâmica).

| Evidência | SHA-256 |
| --- | --- |
| Pacote OpenSIPS controle | `7801d708aed3fda089dcb2d387a84cd1c36d46092411d803a0bb159abe95a450` |
| Pacote OpenSIPS candidato | `ccb731b52ba04372e63f47dca889691d22c0504b259cb0e827dbf7c1a8de55eb` |
| Módulo `rtp_relay.so` candidato | `3c90695a502efbeeaea56e6ad105c0c94f7dbf26d90b4a74703f1004fd1b2625` |
| Pacote RTPengine lab25.2 | `0d114c2c48c416b9a6874641e2394057dc0fd21e6cc0370c50f74a0ee6abc647` |
| `v3/clear/audio-0/call/call.pcap` | `ab8823732a1fbd9e5412008c5fc564decd396442dcd0685f42105c0ed92e574b` |
| `v3/clear/audio-1/call/call.pcap` | `16e4e8559a2eb145560166f0f124e40465576739c4025984a9a8a527939c2aaa` |
| `v3/clear/cancel/call/call.pcap` | `d7709e3d4dbefa52336520a135832499f95b1dffa080f91b57a4141ac6939e71` |
| `v3/clear/dtmf/call/call.pcap` | `8a437c49969b5bfd6636749f94d739569f607f5295d7d7f1d29196a511c47051` |
| `live-v2/verified/availability/initial.json` | `ea1466e96476ee0526c2882a421523daf2091c5de2afe49f05a643d797575761` |
| `live-v2/verified/availability/call.pcap` | `ec90c5bc64b15def3a5f871e8d68e5bf130182cd51a4c95ea282fb0e5fd66382` |

### CANCEL e failover com quota de transcoding

Na Lightsail Debian 13.7, o RTPengine lab25.2 operou com uma vaga para pedidos explícitos de transcoding. No caso direto, o INVITE pendente ofereceu G.729 ao tronco, e a tentativa concorrente recebeu 503 sem INVITE de saída. O CANCEL completou nas duas pernas, com 200, 487 e ACK correlacionados. O PCAP confirmou o `delete` NG da sessão. Uma nova oferta NG ocupou a vaga após o CANCEL e a chamada SIP seguinte entregou 200 pacotes PT8 ao chamador e 200 PT18 ao tronco, com os tons esperados.

No controle com OpenSIPS lab24, a perna primária devolveu 503 e o B2BUA ofereceu G.729 ao alternativo. Com o alternativo pendente, a segunda tentativa foi recusada pelo RTPengine antes do egresso, mas recebeu 408 SIP. A limpeza de `b2b_process_scenario_init` descartava a entidade de ingresso sem resposta final. O destrutor enviava 408, e o TM recusava o 503 posterior do script.

O OpenSIPS lab26 estende o patch de rejeição de oferta sem ancoragem. Quando a criação do cliente falha durante a inicialização de um cenário B2B, o módulo envia 503 pela entidade de ingresso antes de descartá-la. O compilador consulta `$T_reply_code` para emitir a resposta de contingência somente quando ainda cabe uma resposta final. O abort de admissão continua independente dessa consulta. A solução poderá ser retirada quando o upstream oferecer tratamento equivalente para falhas síncronas de criação do cliente. [Estado das respostas no TM](https://docs.opensips.org/manual/3-6/modules/tm/#pv_T_reply_code)

Na repetição, a perna primária devolveu 503 remoto, o alternativo recebeu INVITE com PT18 e uma segunda chamada recebeu um único 503 local com ACK e sem egresso. O CANCEL chegou ao alternativo. O chamador recebeu 200 para CANCEL e 487 para INVITE. O relay ficou vazio e admitiu uma nova oferta de transcoding. A confirmação vale para a ocupação da vaga enquanto o alternativo está pendente. A transição do primário para o alternativo pode excluir o objeto de mídia e adquirir outra vaga. A escolha de uma rota compatível após uma recusa inicial do NG continua pendente, assim como a cobertura de transcoding implícito.

A regressão repetiu o CANCEL com quota de trunk, as regras HMR em falhas finais, o encaminhamento para o alternativo após timeout real e a recusa por limite total do RTPengine. O lab26 foi compilado em contêiner com OpenSIPS 3.6.10-1, revisão `777caadd07`, e SHA-256 de pacote `576dc1311ef56fc2ce7b499b9fd728005b2214fe49634d368db899728e70fca1`. Os cinco módulos foram extraídos e verificados pelo manifesto na VM.

Use os módulos lab26 e `LUMINOR_LAB_RTPENGINE_BINARY` apontando para o daemon lab25.2 verificado. Para o CANCEL direto, use `LUMINOR_LAB_P2_CODEC_QUOTA=1` com `lab/run-p0-isolated.sh g729`. Para o alternativo, use `LUMINOR_LAB_FAILOVER_CODEC_QUOTA=1`, `LUMINOR_LAB_COMPILED=1`, `LUMINOR_LAB_REANCHOR=1` e `LUMINOR_LAB_FAILOVER_CANCEL=1` com `lab/verify-p5-failover.sh`.

#### Causa da recusa inicial no controle NG

O ensaio de CANCEL no alternativo agora exige a cadeia completa para a tentativa concorrente. O verificador `lab/check-p2-codec-quota-pcap.py` compara o SDP do INVITE ao da oferta inicial NG, exige o pedido explícito de G.729 e correlaciona a resposta pelo cookie e pela porta de origem. Na captura, os quadros 18, 20, 21 e 22 registraram INVITE, oferta, recusa específica da quota e 503. O controle offline que removeu o quadro 21 perdeu a evidência da causa, mesmo conservando o 503. O script principal também confirmou um único 503 com ACK, nenhum INVITE de saída para a tentativa negada, CANCEL da chamada pendente, nova oferta admitida e zero sessões finais.

O ensaio rodou no contêiner Debian `luminor-sbc-lab-tests-20261129`, com OpenSIPS 3.6.10 lab26, RTPengine 12.5.1.31 lab25.2 e namespace exclusivo. Repita o cenário de alternativo acima. Em `/var/tmp/luminor-p2-quota-ng.aWcNgfyF/verified`, o SHA-256 de `call/call.pcap` é `326ef90b98a69324fc589c7994d2400705c42152fbf9573ca9c6d5fad2e0fee3` e o de `retry-codec-quota.json` é `57dad41c095be6ce66684860d46462d80fa67a22b612ce51ebe4507e74301409`. O failover comum de 503 remoto também passou, com áudio de quatro segundos por ponta e zero sessões finais.

Na integração OpenSIPS, a recusa chega como `result=error` e `error-reason=Codec transcoding session limit reached`. O cliente de diagnóstico que declara suporte a `load limit` recebe `result=load limit` e a razão em `message`. A revisão independente confirmou que o retry atual depende de uma resposta de egresso, enquanto a recusa inicial encerra o cenário antes do envio. Nas rotas com retry efetivo, o compilador ainda atribui o mesmo perfil de mídia a todos os membros. Uma alternativa após essa recusa precisa ser explicitamente elegível a outro perfil e decidida antes da resposta final. O aceite deve cobrir quota específica, erros genéricos sem retry, cancelamento, uma única perna alternativa compatível, continuidade da mídia do ocupante e limpeza.

#### Classificação na fronteira do relay

A sonda privada `a093198`, em `lab/prototypes/ng-offer-refusal` do worktree `p2-ng-offer-cause`, usou OpenSIPS 3.6.10 e manteve a classificação em uma variável local de `rtpengine_api_offer`. Ela examinou a resposta definitiva devolvida pela seleção de nó, conferiu o tipo e os bytes de `result` e `error-reason` e reteve somente a enumeração. Nenhuma string do dicionário NG saiu da janela de validade do buffer. O retorno da oferta e os 30 símbolos exportados conferiram com lab26.

Em dois ensaios SIP isolados, o RTPengine devolveu `Codec transcoding session limit reached` no cenário de quota de codec e `Parallel session limit reached` no limite global de sessões. A classificação observada foi `codec-quota` e `other-error`, respectivamente. Em cada captura, os quadros 18, 20, 21, 22 e 23 ligaram INVITE, oferta NG, erro, 503 e ACK. O verificador exigiu o mesmo SDP, cookie, porta e ID de mídia observado na fronteira. Dois aceites foram observados antes da recusa. CANCEL, readmissão e limpeza foram confirmados pelo verificador dedicado. Como controle, o verificador original de quota de codec recusou a captura do teto global, e o verificador dedicado recusou um relatório com a classe trocada.

A revisão independente aprovou o recorte observacional. A sonda privada registra o identificador interno e a classe por oferta. O primeiro ensaio parou na API da oferta. A seleção com múltiplos nós, timeout e o formato negociado `load limit` continuam fora da prova. Uma falha anterior com desfecho indeterminado continua inelegível para retry. Os gates de ownership e concorrência permanecem abertos.

O manifesto `/var/tmp/luminor-rtpe-cause.M5qBpbZy/verified.sha256`, no contêiner `luminor-sbc-lab-tests-20261129`, foi conferido e tem SHA-256 `bd623b31c70cf52a4e34a67621c603f131edd0972e80f1a4b66d77825738fc56`. A captura do controle de codec tem SHA-256 `31e5a1ba2c13d88a1f38d33e7db9c3c31ec8aa299f2d23085f929a5398f15241` e a de teto global `fa621ac4bd58f0fd8d7d667e36c117056f2be0d6a6272440da97a6411e4b422c`. O módulo privado tem SHA-256 `bb9742bfcef076b0e83f54dbaca50d179cf507f10e0f3dee8cecffcd7aeefcdc`.

#### Observação da categoria no TM antes do descarte

A extensão privada `5c52cf1` usou flags disponíveis no pacote fixado para indicar uma recusa específica da oferta local. A sessão temporária da chamada síncrona reteve o valor até o callback de `rtp_relay`, que marcou a mensagem local bloqueada. O TM leu a marca antes de descartar a mensagem e preservou o retorno `-2`. A revisão conferiu ausência de alteração no layout e nas assinaturas públicas. A comparação manteve 30 símbolos do módulo RTPengine do OpenSIPS, 48 de `rtp_relay` e 252 do TM.

No caso de quota de codec, o relay e o TM registraram `codec-quota` para o mesmo PID e ID de mensagem. No controle de limite global, ambos registraram `unclassified`. O TM observou CSeq 2 e um Call-ID próprio da perna de saída. No fio, a tentativa recusada recebeu 503 e ACK, sem INVITE de egresso. CANCEL, readmissão e limpeza passaram. O controle TLS usou o Python do Debian para carregar a dependência de SRTP da bancada e confirmou re-INVITE, ACK, áudio PCMA e BYE. O verificador rejeitou um registro com o PID do TM trocado. Uma variante UDP executada sem filtragem estrita encaminhou telephone-event após sua retirada e ficou fora do aceite deste ensaio. O caso sem To-tag identifica o início da perna local. Esse checkpoint ainda encerrava a categoria antes do retorno ao chamador do TM.

Os PCAPs de quota específica e global em `/var/tmp/luminor-rtpe-cause.M5qBpbZy/tm-boundary` têm SHA-256 `2511941c7be98e7af26daa19085f8b8e0d29b32b5026418259480c296747e570` e `59670a85301de0a51c51a8428e54d6c626bc773c6d3e64a301cf5f097024d7e4`, respectivamente. O manifesto `verified.sha256` conferiu e tem SHA-256 `1415a6f17bb9848c96f79165ec5ca42b2519271bbf7254ee32bb7db51ecae19b`.

#### Categoria observada no B2BUA

No protótipo privado `f6eab11`, dois exports C opcionais v1 encaminharam a categoria entre TM, entidades B2B e lógica B2B. O enum ficou na pilha do chamador e foi atualizado de forma síncrona. As APIs e tabelas de binds legadas mantiveram assinaturas e retornos. A ausência de um export manteve o caminho legado.

O B2BUA recebeu `codec-quota` para a recusa específica e `unclassified` para o limite global. Nos dois casos, o ingresso recebeu 503 e enviou ACK. A captura mostrou zero quadros com o Call-ID da perna local recusada. O verificador ligou PID, pedido, Call-ID, tupla NG, liberação da célula TM e das chaves e retorno da limpeza da tupla. O controle sem o registro de limpeza foi rejeitado. Três misturas com um módulo lab26 por vez, TM, entidades ou lógica B2B, preservaram 503, ACK, CANCEL e readmissão. A categoria adicional ficou ausente na lógica B2B com essas misturas.

A revisão de ownership confirmou que a célula do TM, a tupla e a entidade cliente são objetos distintos. A remoção da entidade provisória da tabela ainda exige uma prova própria. O fallback permanece desabilitado enquanto esse requisito e a verificação de CANCEL concorrente estiverem pendentes. O manifesto em `/var/tmp/luminor-rtpe-cause.M5qBpbZy/tm-boundary/b2b-observer/verified.sha256` foi conferido e tem SHA-256 `0f69ce4829dbb69d83f8aaf188f219220d72074481bb224fb1ee33745abfaa0c`. O pacote privado `modules-observed-b2b.tar.gz` tem SHA-256 `f9aa6194eaf767d3026b19696182b452dfd0f05b7a3b4a3cf93c0334efd02d7c`.

#### Descarte da entidade provisória em fixture

O candidato privado `1d3577c` identifica a criação provisória enquanto a invocação possui a chave. Sob o lock do bucket, limpa a marca e solicita a exclusão apenas da entidade correspondente, ainda no estado NEW e sem pernas ou transações. A revisão levou a guardas explícitas para UAC, UAS, PRACK, UPDATE e CANCEL. Entidades sucessoras ou já avançadas são preservadas.

Uma fixture com headers e funções extraídas do candidato passou sob ASan e UBSan em 32 combinações de ativação e 12 cenários de ciclo de vida. Confirmou descarte imediato ou adiado exatamente uma vez, preservação do sucessor e exclusão após a última referência. O destrutor terminal foi substituído por contador e liberação de memória da fixture. Os 139 símbolos dinâmicos definidos do módulo conferiram. A mudança de layout interno exige recompilar em conjunto os objetos que usam a estrutura.

O manifesto conferido em `/var/tmp/luminor-rtpe-cause.M5qBpbZy/tm-boundary/b2b-observer/ownership/verified.sha256` tem SHA-256 `5f7a1512538cc786c07b3ab0148dfab46c3bcd7f3daadee4dafc7d3185feeece`. O fallback permanece desabilitado até haver prova nativa do descarte completo, da janela em que o TM retém a referência, de CANCEL concorrente e de recuperação após interrupção do worker.

#### Retenção da célula TM no modelo concorrente

O checkpoint privado `4e518fa` modelou um vínculo separado da entidade, protegido pelo lock do bucket. A fixture usou processos em memória compartilhada, locks FAST_LOCK e macros REF/UNREF do OpenSIPS 3.6.10. Contabilizou referências distintas para o criador, o vínculo e o consumidor do CANCEL. A substituição preservou a referência do consumidor nas duas ordens entre detach e retorno do criador. A retirada de um envio ainda revogável preservou o vínculo em caso de geração ou proprietário divergente.

Passaram oito cenários com ASan e UBSan, a rejeição da compilação com NDEBUG e a regressão de 32 combinações e 12 cenários do descarte provisório. A revisão independente confirmou o recorte. O manifesto `/var/tmp/luminor-rtpe-cause.M5qBpbZy/tm-boundary/b2b-observer/ownership/binding-model/verified.sha256` foi conferido e tem SHA-256 `f564ad9aafc7948e78cdf475cdf9590a140f26a30cd19f55cddb996a07830e86`.

O modelo contabiliza a posse da célula e a reivindicação do CANCEL. O envio de SIP, o destrutor final do TM, a ordem de locks no executor nativo, a resposta anterior ao retorno do envio e a interrupção abrupta de um worker continuam pendentes. A fixture preserva a decisão de manter o retry desabilitado.



| Captura em `~/luminor-lab/evidence/` | SHA-256 |
| --- | --- |
| `codec-quota-lifecycle/failover/call/call.pcap` (controle lab24) | `76b79b8150a487c480964542a2a65cdf2e5cfbdd7425741a7db6820dfe57cc75` |
| `codec-quota-lab26-final/direct/cancel.pcap` | `4170c773d80c542c678f6b346c00926a99f3abd086c96802deb88b76eda3b61f` |
| `codec-quota-lab26-final/direct/call.pcap` | `ec4f92d5811b728cbbd9850056aaae34f8008413dc6156032269f7a282da2c72` |
| `codec-quota-lab26-final/codec/call/call.pcap` | `fdf44e983c4a824a0f09f86199e138c4706db40abf1abf35d79b3e1fb89a6f86` |
| `codec-quota-lab26-final/timeout/call/call.pcap` | `cfefaa9a99d772c40d40727c98355649d111fa6c6ab49cfdd5b2d3931fff6337` |

## Ponte e conversão fixa no bundle 629a8018

A regressão `lab/verify-p2-installed-media-guest.sh` usou um clone Debian 13 QEMU, dois vCPUs, 1 GiB, loopback e a instalação verificada do bundle `629a8018` com Alpha `76eb3a72`. A entrada ext4 somente leitura reuniu o perfil base, os oráculos e os tons sintéticos da prova anterior. A API publicou Bridge PCMA/PCMU e depois o perfil fixo PCMA/PCMU ↔ G.729. O rollback restituiu o hash da ponte. A configuração RTPengine conservou os mesmos bytes entre as revisões.

Na repetição `p2-installed-media.sLKINk`, as duas leis passaram Bridge antes e depois do rollback, com oito amostras RTP por ponta sem conversão de payload e RTCP bilateral. Passaram três chamadas transcodificadas, incluindo failover após 503 do primário. Foram 18 direções decodificadas com 200 pacotes cada, antes e após re-INVITEs iniciados nas duas pernas. Os quatro casos de final confiável cruzado com PRACK tiveram 12/12 pacotes em cada uma das três janelas e RTCP bilateral. O controle de 200 sem SDP e sem resposta provisória ancorada retornou 488. As chamadas drenaram a lista NG. O tcpdump registrou zero descartes e o guest terminou com código 0. O índice `LuminorP7Recovery:/root/luminor-p7/p2-installed-media.sLKINk/valid.sha256` conferiu com SHA-256 `cbf5edd66c670023d38bba85f14c9b89b25b538a5e6c7ab3cc61ad36f86584b8`.

A execução `p2-installed-media.DdmDM0` passou a ponte inicial e as 18 direções decodificadas. No re-INVITE iniciado pela ponta PCMU, cerca de 199 ms após o ACK do final cruzado com PRACK, o relay entregou 12 pacotes ao tronco G.729 com uma inversão. No mesmo SSRC, entraram as sequências 132 e 133 nos quadros 8053 e 8056, espaçadas por 19,631 ms. Saíram 133 e 132 nos quadros 8058 e 8059. O timestamp conservou o deslocamento de 240 amostras. A captura teve zero descartes. O oráculo manteve o teste como falha e uma revisão independente confirmou a inversão no egresso. O PCAP `LuminorP7Recovery:/root/luminor-p7/p2-installed-media.DdmDM0/evidence/media.pcap` tem SHA-256 `2f8705f7335117df3773ba52308f55fcd210a3e99a5d6b2e5b6660c0ec8ea046`.

A execução inicial `p2-installed-media.ZY6RNJ` interrompeu o import antes das chamadas por ausência do helper RAck na entrada do guest. Incluído o helper, as duas execuções funcionais usaram o mesmo bundle e oráculo. Sintaxe Bash, import da sonda e 212 testes Python passaram.

A repetição aprovada mantém a evidência dos fluxos funcionais e a reordenação intermitente continua aberta. O próximo diagnóstico compara a configuração original, um único worker e poller por worker em clones equivalentes, correlacionando seq, SSRC e atraso de passagem. A prova atual cobre Bridge com mídia ancorada e conversão fixa em loopback. Kernel Bridge, SIP Only e capacidade precisam das bancadas correspondentes.

## Workers do relay e ordem RTP em PCMU ↔ G729

A sonda `lab/verify-p2-rtp-worker-order.py` publicou o mesmo perfil fixo e repetiu o re-INVITE da ponta PCMU com final 200 sem SDP cruzado com PRACK. Um clone Debian 13 sem NIC, com dois vCPUs QEMU TCG e o bundle `629a8018`, executou oito chamadas em cada braço. Reiniciou as engines entre os braços e aguardou o socket SIP. A primeira tentativa, `p2-rtp-worker-order.MIW3da`, saiu antes da primeira chamada por uma corrida de prontidão da porta 5060. A espera do listener corrigiu a execução da fixture.

| Braço | Threads `poller` | Descritores epoll | Chamadas completas | Inversões novas | Maior trânsito de pacote |
| --- | --- | --- | --- | --- | --- |
| Original, início | 4 | 1 | 8 | 0 | 52,724 ms |
| `num-threads=1` | 1 | 1 | 8 | 0 | 36,629 ms |
| `poller-per-thread=true` | 4 | 5 | 8 | 0 | 29,432 ms |
| Original, fim | 4 | 1 | 8 | 0 | 33,664 ms |

As 32 chamadas completaram SIP, RTP e RTCP, com lista NG vazia e zero descartes nos PCAPs. O analisador `lab/check-p2-rtp-order.py` cruzou os dois lados de cada chamada por fluxo e sequência em ordem de captura. O exame da chamada inteira confirmou zero inversões, perda, duplicatas ou sequências inesperadas. Reaplicado ao PCAP histórico a partir do quadro 7890, encontrou a saída 133→132 nos quadros 8058 e 8059. Os testes offline também cobrem uma inversão entre duas janelas, perda e duplicação.

O índice `LuminorP7Recovery:/root/luminor-p7/p2-rtp-worker-order.wHoY6k/valid.sha256` conferiu com SHA-256 `23637bfec85b381f86122f0ba366f6c40f99d8abac30cd9724a545847264f21c`. O resumo `recheck/summary.json` tem SHA-256 `2e2e8335f43527f973af1389060c1bc7d15413e6fc76791ca5487af6841e4c3a`. Os atrasos são máximos observados em ensaio local, com ritmos de entrada não idênticos. Como os braços originais também não reproduziram a inversão, o ensaio não atribui o problema à topologia de pollers. O próximo passo é repetir a sequência funcional completa que antecedeu o caso, com captura nas duas faces e controle do espaçamento de envio, antes de comparar novamente os workers. A configuração de distribuição permanece a original.

## Espaçamento RTP na sequência completa

A fixture `lab/verify-p2-installed-media-guest.sh` repetiu a sequência que antecedeu o evento histórico em dois clones do mesmo Debian 13 QEMU, bundle `629a8018`, com dois vCPUs e 1 GiB. Os clones executaram em série, sem transferir o estado de um para o outro. Ambos publicaram Bridge e o perfil fixo, completaram chamadas diretas e failover, as renegociações confiáveis e o controle 488, e confirmaram Bridge após rollback. O arquivo de mídia do produto permaneceu idêntico. Em ambos os PCAPs, o terceiro INVITE inicial distinto para 7001 no ingresso identifica a chamada-alvo, no quadro 7895. O quarto INVITE inicial delimita o próximo diálogo.

O arquivo `rtp-pacing` da entrada somente leitura seleciona `deadline` (relógio original) ou `min-spacing` (espera de 20 ms após enviar o par RTP). O segundo modo vale nas janelas de transcodificação fixa e de cruzamento com PRACK. A ponte conserva a sonda anterior. O teste com relógio simulado confirmou, nas duas pontas, que o atraso introduzido no envio não comprime o intervalo seguinte no novo modo.

| Ritmo | Menor intervalo PCMU → G.729 | Menor intervalo G.729 → PCMU | Pacotes por direção |
| --- | --- | --- | --- |
| Relógio acumulado original | 19,698 ms | 15,231 ms | 36/36 |
| Espera mínima de 20 ms | 21,255 ms | 21,248 ms | 36/36 |

Os mínimos correspondem ao ingresso dentro das janelas da chamada-alvo. O oráculo de chamada inteira confirmou ordem, entrega e ausência de duplicatas em ambas. As duas rodadas terminaram com zero descartes de captura. Os índices `valid.sha256` conferiram em `LuminorP7Recovery:/root/luminor-p7/p2-full-pacing.deadline.KXMInp` e `LuminorP7Recovery:/root/luminor-p7/p2-full-pacing.min-spacing.D5JpRs`, com SHA-256 `c70a0ce08add041755ad3f28f9ccc57dbaa1e546690b0c824ede52f3d8e1e7fd` e `2d97375eafb9482fd06557f6b0b465db4cbff3b555117e7beb76e66e016622ff`. Os resumos `target-order.json` têm digests `bf11a46b90c4790b5830928815f0500e127806f91f2f6fb1799c7df5407726fa` e `159ffee8b2183b76822cfb2b99f523c484e9719baecde24bd6465ad6bcbc0691`.

A sequência completa e o contraste de ritmo passaram. Como a inversão histórica não reapareceu no braço original, o contraste não determina a causa. O próximo diagnóstico é tentar reproduzi-la no perfil original sob pressão de agendamento controlada, com observação do intervalo de ingresso e do tempo de passagem por pacote. A comparação é funcional, com o resultado de capacidade fora desse recorte.

## Ordem RTP sob pressão de agendamento

A opção `--scheduler-pressure` de `lab/verify-p2-rtp-worker-order.py` executou o re-INVITE PCMU ↔ G.729 com final cruzado com PRACK no bundle `629a8018`. Foram dez chamadas por braço, em ordem fixa, no mesmo clone Debian 13 QEMU sem NIC. Nos dois braços com pressão, quatro processos de CPU com afinidade confirmada concorreram com as engines e a fixture, dois por vCPU. Os processos tiveram prazo próprio e foram recolhidos ao fim de cada braço. As amostras de `schedstat` abrangem cada chamada, a captura e a análise local.

| Braço | Chamadas completas | Inversões | Maior trânsito RTP | CPU somada dos concorrentes por execução |
| --- | --- | --- | --- | --- |
| Original sem pressão | 10 | 0 | 35,173 ms | 0 |
| Original sob pressão | 10 | 0 | 53,686 ms | 12,355–16,061 s |
| Poller por worker sob pressão | 10 | 0 | 56,081 ms | 10,849–14,051 s |

Os 30 casos completaram SIP, RTP e RTCP e drenaram a sessão. Nos PCAPs, a correlação por direção e sequência confirmou ausência de inversão, perda, duplicação e descartes de captura. O índice `LuminorP7Recovery:/root/luminor-p7/p2-rtp-scheduler.mwzBSu/valid.sha256` conferiu com SHA-256 `ceffb86712f514047be30bce3e055ffa3ced76987b0592dffe58c40191139c5c`. O `scheduler-summary.json` do mesmo diretório tem SHA-256 `f1e19f18631d06f8cd027983e708fb4667af2f9ea297b731af54716194bfa6c2`. São máximos por pacote e tempos agregados de concorrentes em QEMU. O tempo efetivo de pressão diferiu entre os braços.

A revisão separou os caminhos de leitura e saída na árvore fixada do RTPengine 12.5.1.31. `stream_fd_readable` usa `active_read_events` para serializar o processamento do mesmo socket. Já `timerthread_queue_push` pode chamar o callback imediato antes de consultar entradas existentes. Em `media_player.c`, o callback imediato já opera sob a trava de saída. O callback agendado precisa adquiri-la depois de retirar o pacote da fila. É plausível que um pacote novo saia primeiro enquanto o anterior permanece na fila ou espera a trava. A hipótese preserva o mesmo SSRC e explica uma inversão entre dois datagramas, mas os PCAPs disponíveis não registram o caminho interno.

O próximo teste deve correlacionar os registros `Scheduling to send RTP` e `Forward to sink endpoint` com o PCAP do fluxo, no bundle original. Caso a inversão retorne, registre também qual callback processou cada sequência e o instante anterior à aquisição da trava, usando relógio monotônico real. A configuração distribuída permanece a original.

## Envio imediato e fila de saída RTP

A opção `--trace-sender` de `lab/verify-p2-rtp-worker-order.py` coletou os logs `Scheduling to send RTP packet` e `Forward to sink endpoint` do bundle `629a8018` em Debian 13 QEMU isolado. Foram quatro chamadas PCMU ↔ G.729 sem pressão e quatro sob pressão de CPU no guest. O verificador `lab/check-p2-rtp-sender-trace.py` associou agendamento por porta de ingresso, sequência e timestamp RTP. Associou o encaminhamento pelas duas portas, endereços, sequência, timestamp e SSRC. Entradas duplicadas ou ambíguas são reportadas à parte. O log de encaminhamento é emitido antes do envio e a ordem de coleta do journal não mede o atraso do worker.

Cada braço completou 288 pacotes de saída, todos com um registro de agendamento e um de encaminhamento. A ordem dos registros por fluxo coincidiu com a do PCAP e não houve descarte, inversão ou divergência no oráculo estrito. O atraso calculado no agendamento excedeu 1 ms em 207 pacotes sem pressão e 188 sob pressão. Esse campo, anterior à decisão da fila, não identifica qual callback enviou cada pacote. O índice `LuminorP7Recovery:/root/luminor-p7/p2-rtp-sender.rQVH7o/valid.sha256` conferiu com SHA-256 `d0b8d55b816960307728efb28cd91e50b7d73bcdb84f72952829ee182baf8788`. O resumo `recheck/summary.json` tem SHA-256 `6a98a615114b1cf16dec479348ff5599486274197809d2aed1663b6546e6ec7a`.

O teste `lab/test-p2-rtp-timer-order.c` liga `daemon/timerthread.c` e `lib/auxlib.c` da árvore RTPengine 12.5.1.31. Em vez de iniciar o worker, controla `rtpe_now` e chama o dreno da fila nos pontos definidos. No controle, o timer emitiu 132 antes de 133 pelo callback imediato. Atrasando o dreno até depois de inserir o novo pacote, a mesma fila emitiu 133 pelo callback imediato e só então 132 pelo timer. `--expect-overtake` retornou 0 e `--require-order` retornou 1. O índice `LuminorP7Recovery:/root/luminor-p7/p2-rtp-timer-order.O1eKd7/validated.sha256` conferiu com SHA-256 `427dadc84551b74703454aa9b20e21bfab66791b1726999a1ba4f36e77c6fb1e`. A repetição com UBSan produziu as mesmas ordens sem diagnóstico do sanitizador. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-rtp-timer-ubsan.LEfLwg/validated.sha256` conferiu com SHA-256 `8b5d454c2015c209b703992a30f5b9191766deb6242cdaee94a16d5ebbcf3dd1`. A suíte Python no Linux passou 220 testes.

Para repetir a compilação em Debian offline, use os includes `daemon`, `include`, `lib` e `kernel-module` da árvore fixada e os CFLAGS de `glib-2.0 json-glib-1.0 libpcre2-8`. A compilação da sonda usa `-O2 -std=gnu11 -D_GNU_SOURCE -DWITHOUT_CODECLIB -DPCRE2_CODE_UNIT_WIDTH=8 -ffunction-sections -fdata-sections -pthread`, a macro `RTPENGINE_VERSION` com a string `12.5.1.31` e liga GLib com `-Wl,--gc-sections`. A prova usa a fila original e substitui o envio de rede por callbacks de registro.

O teste nativo reproduziu o defeito de ordem. O ensaio seguinte reteve o callback antigo antes de `out_lock` e comparou a fila original e a candidata. O PCAP histórico continua sem correlação interna do evento original.


## Candidata para a fila de saída RTP

`lab/p2-rtp-send-order-candidate.patch` habilita a contagem de pacotes pendentes apenas no `send_timer`. Um pacote temporizado usa a fila enquanto há outro na árvore ou no callback de envio. A contagem muda na publicação, na conclusão do callback e na limpeza. A reinserção conserva a contagem. O callback continua fora da trava da fila. A revisão independente verificou essa ordem de locks e a contagem durante o callback em voo. O caminho com prazo zero, usado também por pacotes raw com memória emprestada, continua síncrono. A ordenação da árvore segue os deadlines. O patch impede a ultrapassagem pelo caminho imediato de um pacote temporizado, dentro desse contrato.

| Cenário nativo | Fila original | Candidata |
| --- | --- | --- |
| Timer atendido antes da nova inserção | 132→133 | 132→133 |
| Pacote anterior na árvore | 133→132 | 132→133 |
| Pacote anterior no callback | 133→132 | 132→133 |
| Pacote raw sem prazo | 133 imediato, 132 pelo timer | 133 imediato, 132 pelo timer |
| Reinserção, remoção seletiva e dreno | Remove 132, drena 133 e envia 134 pelo caminho imediato | Mesmo resultado, com contador zerado |

Na comparação nativa, compile a árvore candidata com `-DLUMINOR_TEST_ORDERED_SEND` e execute a sonda com `--require-order`. A árvore original deve passar com `--expect-overtake` e retornar 1 com `--require-order`. Os dois braços usaram GCC 14.2 e GLib 2.84.4. A repetição com `-fsanitize=undefined -fno-sanitize-recover=all` passou sem diagnóstico do UBSan. Os índices conferiram em `LuminorP7Recovery:/root/luminor-p7/p2-rtp-timer-pair.elRaTo/validated.sha256` com SHA-256 `88ae98b25c9778d57d6d84509aea6a727fd6cd130d30f8ed7f6cdb01e866ce4d` e em `LuminorP7Recovery:/root/luminor-p7/p2-rtp-timer-pair-ubsan.r1EzK4/validated.sha256` com SHA-256 `c5699c5bdc2cb410947806b010f82eaebe2b46a37922676914b25580597240d7`. A suíte de laboratório passou 220 testes com `python3 -B -m unittest discover -s lab -p 'test_*.py'` no Linux.

Para a prova em rede, as duas builds usam o RTPengine 12.5.1.31 com a pilha W2 do construtor P2 e `lab/p2-rtp-send-order-fixture.patch`. Aplique a instrumentação antes do build de controle e a candidata antes da segunda compilação. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-daemon-send-order-build.Btxqxt/artifacts.sha256` tem SHA-256 `7c89b15daad6769e728b2dfb02bea99e281ce3fa24469b0b927859d71aa00c49`. A instrumentação precisa de `LUMINOR_LAB_RTP_ORDER` e atua apenas sobre pacotes com buffer próprio e prazo ativo no SSRC sintético `0x417000`. No ensaio forçado, aguarda 75 ms antes de o callback de 132 adquirir a trava de saída e insere 133 com prazo imediato. A versão de distribuição precisa excluir esse gatilho.


O executor `lab/verify-p2-daemon-send-order.py` usa o mesmo perfil gerenciado, tons e harness de `lab/verify-p2-installed-media-guest.sh`. No clone Debian descartável, passe ao executor o perfil, o diretório de tons, o diretório com `fixture-baseline` e `fixture-candidate` e o diretório de evidência.

```bash
python3 -B lab/verify-p2-daemon-send-order.py profile.json lab/tones bin evidence
```

O executor confere o ELF carregado e usa manifestos locais de bancada. A comparação estrita correlaciona os quadros 132 e 133 dos dois lados e confere a diferença de 160 entre os timestamps RTP. O braço original forçado admite a descontinuidade observada pelo receptor somente para deixar a captura e os controles SIP, RTCP e drenagem chegarem ao fim. O oráculo de PCAP continua exigindo a inversão nesse braço.


| Braço em QEMU | Quadros 132 e 133 no ingresso | Ordem e quadros no egresso | Trânsito máximo PCMU → G.729 |
| --- | --- | --- | --- |
| Original sem pausa | 149, 153 | 132 (151), 133 (155) | 58,668 ms |
| Original com pausa | 149, 152 | 133 (154), 132 (163) | 80,551 ms |
| Candidata sem pausa | 149, 153 | 132 (151), 133 (155) | 22,193 ms |
| Candidata com pausa | 149, 152 | 132 (161), 133 (162) | 79,782 ms |

Os quatro casos fecharam SIP, RTCP e BYE, com zero sessões NG. Cada caso entregou 36 RTP por direção, sem perda ou duplicação. Os marcadores do callback confirmaram retenção de 132, submissão de 133 e retomada de 132. A inversão adjacente na captura final do original foi 135→132. Os quadros confirmam também a ultrapassagem de 132 por 133. Os máximos medidos variam entre as quatro chamadas isoladas e incluem a pausa artificial nos braços forçados. Esses tempos servem ao diagnóstico funcional.

A mesma candidata, com o gatilho desligado e espaçamento mínimo de 20 ms no gerador, completou Bridge PCMA e PCMU antes e depois do rollback, três chamadas convertidas com nove verificações de áudio, failover por 503 e quatro re-INVITEs confiáveis. O controle de re-INVITE sem provisional recebeu 488. A captura global teve 9.329 pacotes e zero descartes do kernel. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-daemon-send-order.3X5BVR/valid.sha256` conferiu com SHA-256 `7b488f2de5fc6a88b7e58ba0b322fd46657aff8c8012bca9c2dc5e3b9436c78f`. Ele inclui os PCAPs, os quadros, os logs e o resultado da matriz em `evidence/candidate-media-matrix/media-result.json`.

O PCAP da ocorrência histórica continua disponível para comparação.

## Candidata de ordenação no pacote Debian

O empacotador Debian gerou o daemon com a correção e sem a fixture. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-daemon-send-order-deb.SAfnSu/validated.sha256` tem SHA-256 `f1722b0fe14f64f05ef9a493f4a63ee2539b0cf19daefac3b606d6f99e172a19`. O trio de bancada `0.1.0~ngid8defer22+lab.setuprestore2+rtporder1+w2deferred1` reutilizou os 61 arquivos OpenSIPS do bundle `629a8018` e os 53 arquivos do novo pacote de mídia, conferidos por hash após o novo versionamento. O empacotador de configuração gerou o manifesto do par e os sete binários conferiram. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-send-order-trio.52oTKf/validated.sha256` tem SHA-256 `ef23465555d24923a4a916593bfc421ee9cd7c598ff15185914b74349ef5a3c1`.

A atualização dos três pacotes em um clone Debian 13 QEMU passou com `dpkg --audit` vazio e seleção W2 confirmada. O dpkg registrou um aviso de recarga do systemd. As 11 unidades distribuídas conferiram byte a byte com as da versão anterior. O daemon instalado teve SHA-256 `c3686211dc9b22d5ec465ac74ca595160938fc58816e80d7124f0fc8a04f931b`, igual ao ELF do pacote. A matriz instalada confirmou publicação e rollback, Bridge PCMA/PCMU, três chamadas G.729 com nove janelas de teste de áudio, failover por 503, quatro re-INVITEs confiáveis e o controle 488. A captura global registrou 8.438 pacotes e zero descartes do kernel. O índice `LuminorP7Recovery:/root/luminor-p7/p2-send-order-installed.17DrhQ/valid.sha256` conferiu com SHA-256 `8823f1b64abc615f5461fc6d3cd00ae9bed4cd852e1dcad31de9b763aa9253e6`.

O mesmo ELF passou dois controles de `lab/run-p0-isolated.sh` com SIPp em Debian 13 sem rede externa. Com `LUMINOR_LAB_P2_DTMF=keep`, os dois destinos receberam os dígitos 5 e 9 por RFC 4733, com 100 ms de duração e três relatórios finais por evento. Com `strip`, o SDP excluiu o evento e a chamada preservou áudio PCMA. Os dois ensaios entregaram 200 RTP de áudio por direção, passaram as 20 janelas de tom por ponta e drenaram uma sessão para zero. Os PCAPs tiveram zero descartes do kernel. O índice `LuminorP7Recovery:/root/luminor-p7/p2-send-order-dtmf.LfkGM0/validated.sha256` conferiu com SHA-256 `359f2f73d5da54551608f44b62006a112364de5668eb0e446dd02bd5d18b77a3`.

Em outro clone com o mesmo trio, `lab/check-p7-media-concurrent-fixture.py --rtcp-quality --rtcp-window-reinvite` estabeleceu duas sessões PCMA após 503 em ambos os primários. O oráculo confirmou oito RTP por direção em cada janela, com SR/RR, re-INVITE nas duas sessões e silêncio nas pernas rejeitadas. Após o primeiro BYE, a sessão sobrevivente manteve o identificador NG e recebeu outra janela de RTP e RTCP. O segundo BYE drenou a última sessão. As amostras de mídia foram tomadas por chamada enquanto as duas sessões estavam ativas. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-send-order-concurrent.zCd9Xm/valid.sha256` tem SHA-256 `6042b56fa3ee9610afd278774cc235b8362a480fddf70e374a2bb3af584eac9a`.

## Comparação local da ordem RTP sob carga G.729

A referência A foi compilada a partir do mesmo tarball RTPengine 12.5.1.31 e com o mesmo construtor W2 em Debian 13, sem o patch de ordenação e sem a sonda. O índice `LuminorP7Recovery:/root/luminor-p7/p2-send-order-baseline-deb.64kkTF/validated.sha256` tem SHA-256 `1c591f6d13d359cced5f2eb5ab75dad859f46779b546a36a87d77b49d47e845f`. A versão B é o ELF sem instrumentação do trio de bancada. As rodadas usaram o mesmo OpenSIPS e módulos, o compilador de perfis, SIPp e a biblioteca Debian `libbcg729.so.0` nos dois braços. A ordenação dos braços foi A1, B1, B2, A2. O gerador enviou PCMA na origem e G.729 no tronco em loopback isolado no Ryzen 5950X com Docker e WSL.

A série inicial manteve 20 chamadas a 4 CPS, com janela de 10 s e amostra RTP de 4 s. O SBC usou a CPU lógica 0, a captura usou a irmã SMT 1 e os dois processos SIPp usaram as CPUs irmãs 2 e 3. Os quatro braços completaram 74 chamadas cada, sem retransmissão SIP nem sessões residuais. A amostra RTP preservou a ordem e apresentou zero perdas internas estimadas e zero descartes de captura. O p99 de trânsito RTP ficou entre 24,183 e 56,353 ms na referência e entre 53,153 e 58,331 ms na candidata. A variação no controle e a saturação de um processo SIPp impedem atribuir esse delta ao patch. O índice `LuminorP7Recovery:/root/luminor-p7/p2-send-order-abba.mFnb2a/validated.sha256` conferiu com SHA-256 `f2b3b780a63ccef4588b76d06f0f5995b57af8f17d14d339c9fd9a4fbbde3d1f`. A série preservou os PCAPs SIP e RTP nos quatro braços.

Durante a comparação, o commit `a0de009f` corrigiu a interpretação do status do SIPp. A saída do processo com o código `253` continua sendo um aviso da checagem interna de mídia. O retorno `-3` de `subprocess` indica SIGQUIT e passa a falhar a rodada. As duas regressões passaram e o controle anterior falhou no caso SIGQUIT. Dois subprocessos Linux também confirmaram a distinção entre os códigos.

A segunda série manteve 100 chamadas a 10 CPS, com janela de 20 s e amostra RTP de 8 s. O SBC usou as CPUs lógicas 16, 18, 20 e 22, o UAC usou 24, o UAS usou 26 e a captura usou 28. Esses IDs pertencem a núcleos físicos distintos. O índice `LuminorP7Recovery:/root/luminor-p7/p2-send-order-abba-c100.ucCpYU/validated.sha256` conferiu com SHA-256 `771aad1a762fab9c2488dfe3fc29c06fc28b8d13f47527e6a44490751e02a1b4`. A auditoria verificou que, dentro de cada série, os hashes do OpenSIPS, da configuração, do compilador, do SIPp, do codec, dos cenários e dos tons coincidiram. O ELF RTPengine da referência teve SHA-256 `46505539fa020609d644db42b49930bbfc758e9bd0ba920a02dff8b2ef7509e6`.

| Braço | Chamadas completas | p99 estabelecimento SIP | p99 trânsito RTP | CPU média do RTPengine (% de um núcleo) | Pico de RSS do SBC | Maior p99 de jitter entre fluxos de egresso |
| --- | --- | --- | --- | --- | --- | --- |
| A1 | 352/352 | 24,460 ms | 60,483 ms | 66,551% | 393,83 MiB | 1,386 ms |
| B1 | 352/352 | 16,646 ms | 58,434 ms | 70,632% | 392,58 MiB | 1,417 ms |
| B2 | 352/352 | 24,687 ms | 50,167 ms | 70,526% | 395,33 MiB | 1,191 ms |
| A2 | 352/352 | 24,366 ms | 59,821 ms | 69,684% | 393,05 MiB | 1,968 ms |

As duas séries completaram 1.704 chamadas, sem retransmissão SIP, erro de encaminhamento NG ou sessão residual. As amostras das quatro direções não apresentaram inversões, perdas internas estimadas nem descartes de captura. O estimador separa a cauda sem pareamento no fim de cada recorte. Houve um aviso interno de mídia do SIPp em B1 na série de 20 e em A1 e B1 na de 100. O executor preservou o resultado da análise independente da amostra. Na série de 100, cada captura RTP superou o limite de retenção de 20 MiB do executor. O índice preserva as capturas SIP, as métricas RTP, os logs de captura e os hashes dos arquivos RTP analisados.

O uso médio do gerador na série de 100 variou entre 99,342% e 100% das duas CPUs alocadas. A candidata consumiu mais CPU do RTPengine nos dois braços nesse patamar. A diferença entre as médias foi de 2,462 pontos percentuais de um núcleo, cerca de 3,6% em relação à referência. O p99 de trânsito RTP ficou abaixo dos braços A nesse patamar e a série de 20 teve outro comportamento. A saturação do gerador e as duas amostras por variante deixam em aberto o custo atribuível ao patch. O próximo passo para QG7 é repetir a mesma oferta com o gerador em outro host, com folga comprovada, preservar amostras RTP analisáveis e aumentar a duração. A capacidade comercial e o soak continuam pendentes.

Para repetir cada braço de 100, use um contêiner Debian 13 sem NIC externa, prepare `/runtime` com o OpenSIPS e os cinco módulos pareados, e troque apenas o binário `/runtime/bin/rtpengine`, antes da partida do executor. Use diretórios de evidência novos. O caminho da biblioteca abaixo vale na imagem Debian usada no ensaio.

```bash
python3 benchmarks/capacity-cps10/generator/experiment.py \
  --machine ryzen-wsl --mode standard --calls 100 --caps 10 --window 20 --settle 5 \
  --runtime /runtime --compile-trunks engines/opensips/compile-trunks.py \
  --sbc-cpus 16,18,20,22 --gen-cpus 24,26 --uac-cpus 24 --uas-cpus 26 --tcpdump-cpu 28 \
  --rc2-lib /usr/lib/x86_64-linux-gnu/libbcg729.so.0 \
  --g729-lib /usr/lib/x86_64-linux-gnu/libbcg729.so.0 --shards 1 \
  --capture sip --rtp-sample-seconds 8 --keep-full-pcap --qualification --out "$arm_dir"
```


## Comparação G.729 com folga no gerador

A opção `--sipp-no-stdin` reproduz no executor do produto o diagnóstico da linha de pesquisa em `e0445972`. Ela passa `-nostdin` ao UAC e ao UAS e grava a escolha nos parâmetros da rodada. Está disponível nos executores completo e direto.

O controle direto G.729, sem SBC, executou a mesma oferta de 20 sessões a 4 CPS com e sem a opção. Os dois braços completaram 62/62 chamadas, sem retransmissões SIP. Com a opção, a CPU média do gerador caiu de 99,931% para 2,438% das duas CPUs reservadas. A amostra RTP teve 31 fluxos observados e payload 18 nos dois braços. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-sipp-direct-nostdin.09oPMB/validated.sha256` conferiu com SHA-256 `cc06cf408553af8ba9a871defe6bc934a7877c4b9271ed115f79e2185e70784d`.

A nova série A/B/B/A manteve 100 sessões ativas a 10 CPS, 20 s de janela e os mesmos ELFs, codecs, parâmetros de chamada e afinidades do ensaio anterior de 100 sessões. Acrescente `--sipp-no-stdin` ao comando de reprodução e use `--rtp-sample-seconds 4` para preservar os PCAPs sem exceder o limite de retenção. Em cada série conferiram os hashes de OpenSIPS, configuração, compilador, SIPp, biblioteca G.729, cenários e tons. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-send-order-abba-nostdin.7jyzzm/validated.sha256` tem SHA-256 `30ad2a1c0d41f2ab1d69ac0b21b93d493e21bd4885ddb2edaee3eeae3fb52ade`.

| Braço | Chamadas completas | p99 SIP | p99 trânsito RTP | CPU RTPengine (% de um núcleo) | CPU gerador (% de duas CPUs) | Pico RSS SBC | Maior p99 de jitter no egresso |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A1 | 352/352 | 16,581 ms | 49,284 ms | 64,158% | 7,421% | 389,33 MiB | 1,173 ms |
| B1 | 352/352 | 14,982 ms | 26,009 ms | 70,250% | 8,325% | 395,08 MiB | 1,253 ms |
| B2 | 352/352 | 22,956 ms | 21,946 ms | 67,000% | 7,889% | 390,58 MiB | 1,067 ms |
| A2 | 352/352 | 15,389 ms | 43,128 ms | 63,212% | 7,395% | 389,33 MiB | 0,693 ms |

As 1.408 chamadas terminaram sem retransmissões SIP, erros de encaminhamento NG ou sessões residuais. As quatro direções RTP passaram a análise de sequência, sem inversões nem perdas internas estimadas na amostra e com zero descartes de captura. Houve um aviso interno RTP do SIPp em A1 e em B1. A auditoria independente decodificou oito fluxos por codec e braço. As 858 janelas avaliadas dos 64 fluxos corresponderam ao tom esperado, após 200 ms de aquecimento do decodificador G.729 em cada fluxo. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-send-order-tones.sUUZns/validated.sha256` tem SHA-256 `85af676aa1702e8c93a4ef8e4eb698c636e7bfec112f813be6182de028f277b8`.

Nesta série, as médias do RTPengine foram 63,685% de uma CPU na referência e 68,625% na candidata. O aumento observado foi de 4,940 pontos percentuais, cerca de 7,8% relativo. A cauda de trânsito RTP foi menor nos dois braços da candidata. A série tem duas rodadas por variante no mesmo host WSL, com carga e duração fixas. O próximo diagnóstico é atribuir a CPU adicional aos caminhos imediato e agendado, usando contadores e perfil separados. A imagem local `luminor-sbc-prof:local` confirmou acesso às métricas de ciclos e tempo de CPU com a capacidade Docker `PERFMON`. A prova de capacidade requer repetir o ensaio entre hosts, com gerador folgado e janela sustentada.


### Perfil exploratório dos caminhos de envio

Uma rodada A e uma B repetiram o patamar de 100 sessões a 10 CPS com `-nostdin`, na imagem local `luminor-sbc-prof:local`. A coleta verificou o hash do ELF pelo PID do RTPengine, com `perf stat` e `perf record` a 99 Hz e pilhas DWARF. A janela supervisionada de coleta foi de 11,24 s por braço, integralmente dentro da janela estável. Cada braço completou 352 chamadas, com zero sessões residuais. As amostras RTP tiveram perda interna estimada zero.

| Medição | Referência A | Candidata B |
| --- | --- | --- |
| Pilhas CPU-clock | 981 | 942 |
| Pilhas com `timerthread_queue_run` | 119 | 109 |
| Pilhas com `send_timer_send_lock` | 107 | 100 |
| Pilhas com `send_timer_send_nolock` | 12 | 4 |
| Pilhas com `timerthread_queue_push` | 19 | 19 |
| CPU média do RTPengine na janela do ensaio | 95,947% de uma CPU | 92,500% de uma CPU |

As contagens são inclusivas e uma pilha pode aparecer em mais de uma linha. A coleta resolveu símbolos do daemon e da biblioteca G.729. As pilhas do kernel ficaram parcialmente sem símbolos. A diferença de imagem e a mudança nas medições de CPU em relação à série sem coleta exigem um controle na mesma imagem antes de atribuir o custo. Use primeiro `perf stat` sem coleta de pilhas e confira o controle sem perfil na mesma imagem. O índice em `LuminorP7Recovery:/root/luminor-p7/p2-send-order-profile.Jaxdob/validated.sha256` conferiu com SHA-256 `f8975adfdb4a6b7e3016419d4fcd8dce8f75a75c7f6bc60d2ed3a38b6cdf76ba`.


### Efeito da coleta de contadores na mesma imagem

A série A/B/B/A repetiu 100 sessões e 10 CPS na imagem `luminor-sbc-prof:local`, com SIPp sem stdin e a mesma configuração, afinidade e oferta nos quatro braços. Cada execução teve uma janela estável de 20 s. O `perf stat` foi anexado ao PID do RTPengine por 6 s, sem coleta de pilhas. Os dois primeiros braços mediram antes da janela de controle. Os dois últimos mediram depois. O coletor via `/proc` registrou seis amostras em cada trecho comparado, com o mesmo PID e o mesmo identificador de início do processo.

| Braço | CPU RTPengine sem `perf stat` | CPU RTPengine com `perf stat` | Pacotes NG no trecho sem/com coleta |
| --- | --- | --- | --- |
| A1 | 65,799% | 84,000% | 49.928 / 49.914 |
| B1 | 67,410% | 89,181% | 50.033 / 50.054 |
| B2 | 63,601% | 86,401% | 49.703 / 50.290 |
| A2 | 73,002% | 107,396% | 49.968 / 49.993 |

A CPU está expressa como porcentagem de uma CPU lógica. A coleta por PID elevou a medida em 18,201 a 34,394 pontos percentuais nessa bancada, com o volume RTP praticamente constante. A comparação entre ELFs nos trechos sem coleta mudou de direção entre as repetições. Os quatro braços completaram 352/352 chamadas, sem retransmissões SIP ou sessões residuais. As amostras RTP não apresentaram inversões nem perdas internas estimadas. Todos os PCAPs foram preservados, com zero descartes de captura. A CPU do gerador ficou entre 7,632% e 9,211% da reserva.

O índice em `LuminorP7Recovery:/root/luminor-p7/p2-send-order-stat-control.XbziV3/validated.sha256` conferiu com SHA-256 `324e118a38476c8d4ad671a2918ea1533c937860dae483627ce8b1ef4c89c556`. O resumo separado `interval-summary.json` tem SHA-256 `cbcd3d38acdfe2d82310a9e9d53d4aad34c62dd741e511e52220cf2ac11b8cca`.


Uma segunda prova manteve a imagem e a oferta, com um braço da referência e um da candidata. A coleta usou `perf stat -a -C 16,18,20,22` por 6 s. Os contadores agregam toda a atividade nas quatro CPUs. O sampler via `/proc` continuou medindo o processo RTPengine separadamente.

| Braço | CPU RTPengine sem coleta | CPU RTPengine com coleta por núcleo | Pacotes NG sem/com coleta |
| --- | --- | --- | --- |
| A1 | 77,402% | 72,999% | 49.977 / 49.969 |
| B2 | 79,392% | 79,967% | 50.101 / 50.096 |

Os dois braços concluíram 352/352 chamadas cada e drenaram as sessões. As amostras RTP preservaram a ordem, com zero perdas internas estimadas e zero descartes na captura. A variação observada durante a coleta foi de −4,403 e +0,575 pontos percentuais, menor que a observada com anexação ao PID. O ensaio por núcleo tem uma rodada por variante e os contadores agregados incluem trabalho de kernel e de outros processos nas CPUs reservadas. O próximo passo é repetir A/B/B/A em janela sustentada com os contadores por núcleo e o gerador independente. O índice `LuminorP7Recovery:/root/luminor-p7/p2-send-order-stat-cores.52chkP/validated.sha256` tem SHA-256 `e065401991b7467b051a234eba2d57a2954c3a374a8cdbf737fc8941f86e77e3`. O resumo separado `interval-summary.json` tem SHA-256 `04a96647ec87612ac230331053d60ad77e690dcdb97b5d9d2281e086ea435c30`.


### Janela de 60 segundos com coleta por núcleo

A série manteve 100 sessões a 10 CPS, SIPp sem stdin e a mesma imagem e afinidade da comparação por núcleo. Cada braço sustentou 60 segundos. A coleta agregada usou `perf stat -a -C 16,18,20,22` por 24 segundos, alternando sua posição na janela. A auditoria conferiu os hashes do OpenSIPS, RTPengine, SIPp, perfil, cenários e fixtures. Cada braço completou 752 chamadas. O gerador usou 8,534–8,750% das CPUs reservadas.

| Braço | CPU RTPengine na janela completa | p99 SIP | p99 trânsito RTP na amostra | Pico RSS SBC |
| --- | --- | --- | --- | --- |
| A1 | 73,900% de uma CPU | 7,138 ms | 37,208 ms | 397,05 MiB |
| B1 | 72,136% de uma CPU | 5,566 ms | 52,016 ms | 398,33 MiB |
| B2 | 72,526% de uma CPU | 6,078 ms | 51,724 ms | 398,58 MiB |
| A2, com concorrência externa | 72,594% de uma CPU | 8,034 ms | 59,032 ms | 397,08 MiB |

A campanha concorrente iniciou às 02:10:14 UTC e incluiu todos os núcleos reservados para o SBC e o gerador. A janela estável de A2 iniciou às 02:10:21 UTC. O braço A2 fica excluído da comparação de desempenho. A série conserva o resultado funcional dos quatro braços, com 3.008 chamadas completas, zero retransmissões SIP e zero sessões residuais. As amostras de RTP preservaram a sequência, com zero perdas internas estimadas e zero descartes do capturador. A auditoria confirmou os tons em 915 janelas de 64 fluxos selecionados nas quatro rodadas.

O índice em `LuminorP7Recovery:/root/luminor-p7/p2-send-order-stat-sustained.CcKX0c/validated.sha256` tem SHA-256 `044cb74e345980507f16105bf2979e7bcf4652bdab2f9d4169bbd0a9c8fd7911`. O resumo de contadores `sustained-summary.json` tem SHA-256 `69379ef62e349532f7ba3a84902a6781c86e8811fb781ce18882fb8a12ae69bf`. O cruzamento de horários `occupancy-audit.json` tem SHA-256 `bcc58b0b89154345c51ff688a485fea7c54e2856e3d249b7ab2e208ecc23a2c2`. A auditoria de áudio em `LuminorP7Recovery:/root/luminor-p7/p2-send-order-tones.EoLPPy/validated.sha256` tem SHA-256 `bc08173652fb6dadf79d29357d4a678f9c727f8e3a10fde7ef243581dba4d490`. O próximo controle comparável exige reserva que cubra também a campanha Docker concorrente e gerador em outro host para o QG7.
