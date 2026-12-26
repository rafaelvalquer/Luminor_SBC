# P4 · Bridge B2BUA com duas instâncias RTPengine

Os braços 1×4 e 2×2 passaram no Ryzen em contêiner local com rede desabilitada. Cada braço manteve um OpenSIPS B2BUA, quatro CPUs lógicas do SBC, quatro workers de mídia e 200 portas RTP/RTCP no total. Cada lado abriu duas chamadas PCMA simultâneas. O 1×4 colocou ambas no set 43. O 2×2 usou o set 43 para a primeira e o 44 para a segunda, em faixas de portas distintas.

| Braço | PCMA pareado chamada 1, nos dois sentidos | PCMA pareado chamada 2, nos dois sentidos | Pacotes da chamada 2 após o primeiro delete |
| --- | --- | --- | --- |
| 1×4 | 295 / 295 | 695 / 695 | 400 / 400 |
| 2×2 | 295 / 295 | 695 / 696 | 400 / 401 |

As chamadas tiveram ACK e BYE nas duas pernas, um ciclo NG confirmado por diálogo na instância designada e ptime de 20 ms. Os testes de ACL receberam 403 para origem recusada e 404 para destino ausente, sem egress SIP, operações de sessão NG ou sessões residuais. Zero descartes nas duas capturas, quatro códigos 0 do SIPp em cada braço e zero processos residuais no namespace ao publicar o resultado.

A primeira captura de cada braço terminou antes do segundo BYE. O primeiro reteste com captura imediata e marcador pós-drenagem comprovou 2×2, mas o 1×4 acumulou 596 descartes de captura gravando no volume do Windows. O reteste final gravou dentro do contêiner e copiou as evidências completas após cada rodada. Os 17 testes offline passaram.

Dados finais em .work/p4-bridge-tmp-20261226-000759. Os SHA-256 dos PCAPs conferiram com result.json. 1×4 4acf711a47c981005ca5b92002ac9245080e315cb02dce7bef959ebb088dc908. 2×2 4c59f72d70fb0d62b4642826a61c30f9acc49a0a3c2f3be321bb4bcf1ac99da5.

A prova fecha o roteamento funcional Bridge com duas chamadas e o isolamento nos casos exercitados. Carga comparativa, health check durante falha, CANCEL, renegociação, RTCP e controle de afinidade em configuração de produção seguem com gates próprios.
