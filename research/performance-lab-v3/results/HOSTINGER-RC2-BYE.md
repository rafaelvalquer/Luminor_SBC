# Encerramento SIP na repetição do Luminor RC.2

Análise offline de engenharia convencional da rodada do Perfil F de 14+14 CAPS por 300 s. O controle aprovado para áudio e carga está descrito no [relatório do SBC completo](SBC-COMPLETO.md#standard-rc2-e-luminor-rc2).

## Evidência e pareamento

As capturas permanecem em `/var/tmp/lf.JpamTISq/luminor-p7-native.QssUPiIX/1-individual` na Hostinger. SHA-256 de `generator/mixed.pcap` `884daf95ae9d07bc455524c01bff2f4846eac3493105640d801ef93bce799994`. SHA-256 de `state/ng.pcap` `08c866e7da8cb22ec7a94afb7a000202d3b0d202a9578637933125e62d7846d7`. As duas capturas registraram zero descartes pelo kernel.

A extração SIP usou `sip.CSeq.method == "BYE"` para localizar os 408 destinados aos originadores e `sip.CSeq.method == "INVITE" || sip.Method == "ACK"` para auditar o estabelecimento. O fluxo NG foi filtrado com `udp.port == 2223`. A junção seguiu os endereços e portas de áudio do SDP, na ordem INVITE de ingresso, oferta NG, resposta NG e INVITE de saída. A resposta NG foi associada à requisição pelo par porta/cookie. O pareamento exigiu uma única oferta NG e um único INVITE de saída entre a resposta e o próximo uso da porta de relay. Os três identificadores SIP/NG de cada diálogo são distintos.

| Classe | INVITE SIP ingresso/saída | BYE SIP ingresso/saída | Atraso de encaminhamento | SIP 408 ao originador | Oferta / resposta / deleção NG |
| --- | --- | --- | ---: | --- | --- |
| Bridge | 1553387 / 1554205 | 1597484 / 1597486 | 0,164 ms | 1944521 em 30,148 s | 23299–23300 / 23318–23321 / 29191–29192 |
| Bridge | 1554106 / 1555447 | 1598636 / 1598637 | 0,234 ms | 1944523 em 30,053 s | 23313–23316 / 23335–23336 / 29195–29196 |
| Transcoding | 1553650 / 1554401 | 1597612 / 1597613 | 0,079 ms | 1944522 em 30,145 s | 23301–23303 / 23325–23326 / 29193–29194 |

Em cada diálogo, a captura contém cinco envios do BYE pelo originador e dez envios do BYE pelo SBC em direção ao receptor. A perna de saída ficou sem resposta ao BYE na captura. Os três retornos SIP 408 precederam os pedidos NG `delete` por 0,019–0,175 ms. O RTPengine respondeu `ok` às três deleções em 0,155–0,230 ms. A falha observada ocorreu na transação SIP da perna de saída. A deleção NG respondeu após o timeout SIP.

## Reprodução do receptor SIPp

Antes dos BYEs, os três receptores retransmitiram o 200 do INVITE e viram dois ACKs. Os pares de quadros foram 1558819/1560274, 1560173/1561305 e 1559607/1560397. Call-ID, CSeq e tags permaneceram iguais em cada par. A branch Via mudou. Dois controles próximos do mesmo PCAP, um Bridge e um transcoding, tiveram um ACK na perna de saída e devolveram SIP 200 ao BYE.

O mesmo binário SIPp 3.7.7 da campanha foi executado sob a trava do laboratório, em namespace com apenas loopback. Cada tentativa criou um diálogo com a fixture retida e enviou INVITE, ACK, uma segunda mensagem quando aplicável, e BYE. A segunda mensagem foi enviada 90 ms depois do ACK e 200 ms antes do BYE. Os cenários originais foram identificados pelos hashes `643631b9bd1eb4a69d7116ce01457b98358b20e75d5d6f931eaed218139df9ba` (PCMA) e `f402724bdc4915aa58d527cae185c7d834443a8d3421e654c1bd3f315e42f5a6` (G.729).

| Sequência após INVITE/200 | PCMA original | G.729 original | Cenário ajustado, ambas as classes |
| --- | --- | --- | --- |
| ACK único, BYE | SIP 200 ao BYE | — | SIP 200 ao BYE |
| Dois ACKs com a mesma branch, BYE | SIP 200 ao BYE | — | SIP 200 ao BYE |
| Dois ACKs com branches distintas, BYE | SIPp 1, sem resposta ao BYE | SIPp 1, sem resposta ao BYE | SIP 200 ao BYE |
| ACK, OPTIONS inesperado, BYE | — | — | SIPp 1, sem resposta ao BYE |

O gerador misto passa a inserir `<recv request="ACK" optional="true" advance_state="false"/>` antes do BYE obrigatório nas duas cópias UAS. O ACK inicial segue obrigatório. O mesmo mecanismo já consta nas fixtures da campanha legada. Os hashes do ajuste testado são `b2f5cd6a194d6349d99d218ab759aa6d37b30712f308190750b988a75ded6091` (PCMA) e `6175d6ac52e1c4b5c993d21b318650ab8b992e84f7915d0dac23d85c8a4852e5` (G.729).

A reprodução sustenta a explicação de uma limitação do cenário receptor para os três timeouts. A rodada histórica permanece reprovada, inclusive pelos pacotes de mídia ausentes. Ainda é preciso qualificar, com a fixture ajustada e telemetria de bancada, a equivalência de carga RC.2 a 28 CAPS.

## Canários no Perfil F corrigido

A suíte instrumental foi reproduzida em `/var/tmp/lf-a.baMAFgox/reference`. O SHA-256 de `MANIFEST.sha256` é `ca2312b5fe1d7f56574a8350eeb319a4da22732bc3f6ecbc48a8741d972a1725`. As únicas mudanças de conteúdo da suíte foram as linhas de ACK opcional nos dois XMLs.

| Perfil, 1+1 CAPS por 10 s | Diretório da rodada | SHA-256 de `result.json` | Resultado |
| --- | --- | --- | --- |
| Standard RC.2 | `/var/tmp/lf.fwUR2sl8/luminor-p7-native.okpY0kLU/1-individual` | `b07d61d841e11c8beec219e9178a060f9f1d1f536e45680a8a0b33f5e3ba97fd` | 20 chamadas, zero falhas e zero sessões residuais |
| Luminor RC.2 | `/var/tmp/lf.uJBqeI2u/luminor-p7-native.d1jeI12w/1-individual` | `efee7673b9f0235260282625ec3356be7a8b198bdc71c55c28914234d3bf3c7d` | 20 chamadas, zero falhas e zero sessões residuais |

O executor verificou os mapeamentos da biblioteca selecionada, mídia bidirecional e observabilidade nos dois canários.
