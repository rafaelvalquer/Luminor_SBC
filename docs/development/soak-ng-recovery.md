# Interrupção da sonda NG e reinício do ensaio de 72 horas

## Primeira execução

Em 15/12/2026, o SBC encerrou às 07h57min23s de Brasília, com código 1 e sem OOM, após 13h35min34s. A última lista NG válida, às 07h56min35s, tinha 28 sessões. O subprocesso da sonda excedeu seis segundos. Seu cliente UDP tinha prazo de um segundo, e o log da exceção externa só identifica que o subprocesso excedeu o prazo. Entre 07h57min05s e 07h57min15s cada UAC ainda completou 40 chamadas, sem falhas novas nesse intervalo. O supervisor encerrou as engines quando o coletor saiu. A drenagem dessa execução ficou sem evidência.

No último registro dos UACs anterior à saída, havia 390.981 chamadas concluídas, 65 falhas e 166 retransmissões somadas nas duas classes. O gerador órfão foi encerrado antes do novo piloto e seus arquivos foram preservados. O pico amostrado de memória foi 371,66 MiB, a CPU média foi 0,1628 vCPU e os contadores de OOM e throttling ficaram em zero.

## Diagnóstico e correção

No piloto de comparação, com os binários originais, observou-se o RTPengine em estado de espera de disco `D`, com `wchan=p9_client_rpc`, enquanto o socket NG ainda recusava conexões. Isso comprova um bloqueio no compartilhamento 9P durante a partida nesse controle. Para a execução anterior, faltam o estado do processo e a captura NG no instante da falha. A origem do atraso histórico permanece indeterminada, e as chamadas concluídas até perto do encerramento enfraquecem a hipótese de indisponibilidade geral da mídia antes do teardown.

O executor usa o cliente UDP em processo único. Uma falha isolada registra o erro do `list`, o resultado do `ping` e o estado dos processos, e deixa a carga continuar. Três falhas consecutivas geram resultado explícito `ng_unavailable`. Depois que o gerador encerra, somente uma lista NG nova e vazia confirma a drenagem. O runtime, os scripts e as evidências da nova execução usam volumes Linux nativos do Docker. Os binários foram reaproveitados com os hashes originais.

- RTPengine SHA-256 `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8`.
- OpenSIPS SHA-256 `29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087`.
- Coletor SHA-256 `0b589cbf01be019aea64e0660898ae20f892cc5382bff6bd606d08bb3b0fe29d`.

## Validação e nova janela

Os quatro testes do coletor passaram em contêiner sem rede, cobrindo timeout com ping disponível, recuperação, falha persistente e recusa de zero obtido antes da drenagem. No piloto em volume nativo, o SBC ficou pronto em cerca de dois segundos. A carga a 8 CPS concluiu 240 chamadas PCMA e 240 PCMA ↔ G.729, sem falhas nem retransmissões. Houve 24.000 pacotes RTP por fluxo nos quatro fluxos, com tom esperado em 10 de 10 janelas por fluxo. A lista NG final retornou zero e os dois contêineres saíram com 0.

| Evidência do piloto | SHA-256 |
| --- | --- |
| Captura SIP/RTP | `58fed8c6031b37923ac1e65fff11e6019a136b4f80bdc70c8ce9bdb180a967e1` |
| Resultado agregado da drenagem | `e20d62a84ce01368d26ed8681b7cc4aa65903edbd6ee4875f22f77f5b8081fc9` |
| Tons decodificados | `aacfa81b8ccdbd4d192576e4973c5d0f573dc9d130fcbbb96719c7e4fe57a618` |

A nova janela começou em 15/12/2026 às **13h54min06s de Brasília**, com 4 CPS PCMA e 4 CPS PCMA ↔ G.729, na rede Docker interna `luminor-mixed-a094`. O SBC usa 8 vCPUs e limite de 16 GiB e o gerador usa 4 vCPUs e 2 GiB. Os contêineres são `luminor-ngfix-native-soak-sbc` e `luminor-ngfix-native-soak-generator`. As evidências locais estão nos volumes de mesmo nome com sufixo `-evidence`. O resultado integral permanece pendente até a conclusão e a drenagem. A homologação de capacidade em bancada com gerador externo tem critérios próprios.
