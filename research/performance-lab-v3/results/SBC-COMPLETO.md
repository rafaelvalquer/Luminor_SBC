# Comparação de capacidade com o SBC completo

Campanha de engenharia convencional iniciada em 27/12/2026 na branch `research/luminor-sbc-performance-v3`. A decisão exige OpenSIPS/B2BUA, RTPengine, geradores e receptores de laboratório, além dos serviços administrativos e de observabilidade do perfil registrado. Os resultados anteriores definem onde começar e quais condições reproduzir.

## Patamares de partida

`A` indica homologação ou sustentação repetida no escopo declarado. `B` indica aprovação experimental direta. `C` indica pico, evidência insuficiente ou carga que ultrapassou um gate. `A legado` usa os critérios do antigo executor e RTP amostral. O Perfil F é a referência disponível com administração e observabilidade completas. A campanha ainda carece de homologação comercial.

As tabelas usam `chamadas a CAPS por janela`. O [CSV legado em 3dc39222](https://github.com/rafaelvalquer/Luminor_SBC/blob/3dc3922265982c3d118e52e5fbaa35b042e61593/benchmarks/capacity-cps10/results/summary.csv) registra CAPS observados, CPU, RSS, SIP, RTP e caminho de cada JSON. O [CSV nativo em 2899e98d](https://github.com/rafaelvalquer/Luminor_SBC/blob/2899e98d4136c12284dc0cb519949e9742b5f21a/lab/performance/evidence/capacity-consolidated.csv) aplica p99 interno de 5 ms, métrica distinta do p99 INVITE→200. Nenhuma linha monomodo abaixo demonstra os serviços completos sob a mesma carga.

O [extrato das âncoras legadas](sbc-completo-ancoras-legadas.csv) preserva as 29 rodadas dos 15 patamares selecionados, inclusive repetições reprovadas, com os hashes dos resultados e dos componentes, afinidade, amostragem e medições originais.

### Bridge P4 em carga com CDR e Console no Ryzen

O executor integrado usa oito shards SIPp sobre quatro CPUs SBC e preserva CDR, Node Agent, Management API autenticada e Console. No pré-flight c32/30 s a 10 CAPS, 384 chamadas concluíram, com 1.920 marcos CDR reconciliados e 34 sessões exibidas pelo Console. A auditoria aprovou a captura, o payload e os contadores DELETE. A classificação permaneceu `INVALID_MEASUREMENT` porque o sampler não incluía os três serviços administrativos no escopo de processos. A coleta por PID foi corrigida e revalidada em regressão. Evidência preservada em `.work/p4-full-load-c32-20261227-220108`, resultado SHA-256 `8516d778fddf6c7251bb0f2f0b873e007883294cd75cce55c7e262504632daa3`.

O primeiro braço 2×2 em **c688 a 10 CAPS por 90 s** passou no executor, com 1.640 chamadas concluídas, 689 a 690 sessões simultâneas observadas, média de 689,011, zero falhas e zero resíduos NG. O p99 SIP INVITE→200 foi 19,072 ms. O p99 interno de roteamento é uma medição independente. Os p50/p95/p99 do RTP amostral foram 0,051/0,529/1,681 ms e o maior jitter amostral foi 4,800 ms. O SBC somou 99,830 s de CPU durante a janela amostrada, 28,042% do orçamento de quatro CPUs, e RSS de pico de 378,67 MiB. O replay confirmou 89 intervalos por serviço, com 3,790 s de spool, 0,100 s de API e zero ticks atribuídos ao Agent nessa janela. O SIPp usou 28,795% do orçamento do gerador, com 8,27% de um núcleo no processo de maior média. A coleta de PG em CPU separada mostrou pico de 201.371.648 bytes, com zero períodos de throttling.

O Console exibiu 689 sessões e concluiu login e logout dentro da janela observada. O PostgreSQL tinha 5.215 marcos na leitura intermediária e, na drenagem, conciliou 8.200 marcos de 1.640 chamadas com os hashes do journal. O cursor alcançou o último byte e a fila ficou vazia. O DELETE reconciliou 11.283.200 pacotes nos ingressos e o mesmo total nos egressos do ciclo completo, distribuídos em 820 chamadas por daemon. A captura contínua reteve 22.566.402 registros e zero descartes. Os três recortes de mídia aprovaram o payload. Em 52 observações com intervalo máximo de 5,421 s, o monitor cobriu a janela e não encontrou processos de laboratório no WSL observado além do contêiner do braço. Havia outros contêineres do host fora da campanha.

Os sete gates da auditoria passaram. O replay de 22.566.402 registros encontrou 3.138 direções estáveis, sem perda, duplicação ou reordenação nas direções verificadas. A janela de repouso antes de BYE passou em 416 direções elegíveis, com mínimo de 134,644 ms. A auditoria suplementar conciliou individualmente os 1.640 Call-IDs SIP de ingresso com os digests de origem do journal CDR. O relatório `audit.atbOw3kk/cdr-sip-origins.json` tem SHA-256 `f909d67f52f1024ef039bbf1c3a7f26eff08ee58bf532ca55492b283583fe48d`.

As evidências estão em `E:/Luminor-SBC-evidence/p4-full-c688-2x2-20261227-220332`. O resultado tem SHA-256 `9fa93d9100ee9299a1bf37cf3a6a11cbff0a21f9bd1d1f81fce60c110310f962` e o replay contínuo `audit.atbOw3kk/wire.out` tem SHA-256 `b52b441a5c737970f4874878712d70c39393abbca61dc7b5d4f9471069fa10f6`. C688 é a âncora v3 exploratória com serviços ativos neste braço. O controle 1×4 sob o mesmo orçamento e as repetições balanceadas são necessários para inferir economia ou ganho de capacidade. [Reprodução](../candidate/README.md#bridge-p4-com-cdr-api-e-console-sob-carga)

O controle 1×4 em c688/90 s completou as mesmas 1.640 chamadas a 10 CAPS. O Console exibiu 689 sessões dentro da janela e o PostgreSQL avançou de 2.996 para 5.246 marcos entre duas leituras na janela sustentada. Após a drenagem conciliou os 8.200 marcos e o cursor completo. A coleta contínua teve 22.566.402 registros sem descartes. **Classificação `INVALID_MEASUREMENT`**. Em um diálogo, o timestamp do NG OFFER ficou 0,230 ms antes do INVITE de entrada, contrariando a ordem exigida para associar a perna SIP ao NG. O INVITE de entrada é o quadro 6477 e a perna de saída correspondente começa no quadro 6481. A ordem temporal não ficou comprovada nesse diálogo. Os dados diagnósticos de 38,090% de CPU SBC, 344,24 MiB de RSS, p99 SIP de 23,415 ms e p99 RTP amostral de 11,521 ms ficam excluídos da comparação de eficiência. Próximo controle exige medição monotônica da sinalização com o mesmo perfil nos dois braços. Evidência `E:/Luminor-SBC-evidence/p4-full-c688-1x4-20261227-221157`, resultado SHA-256 `d26f47ad169c9180bef7b2bda1a542bf6a712cfa22f2bb84a3f964ef87ef056c`.

### Repetição de Bridge c688 com captura monotônica

Na repetição do 1×4 com sidecar na CPU 8 e PostgreSQL na CPU 4, o executor registrou `PASS` em c688/90 s a 10 CAPS. Concluiu 1.640 chamadas, com média de 689,011 sessões ativas e 690 no Console. Os marcos CDR subiram de 2.965 para 5.215 entre leituras na janela e fecharam em 8.200, com o cursor no fim do journal. A sonda registrou 28.401 datagramas de controle sem descartes e oito mudanças negativas no offset do relógio de parede. O contador SIP registrou 3.280 INVITEs aceitos e 3.280 BYEs aceitos nas duas pernas. Foram 1.640 operações NG de cada tipo.

A CPU do SBC foi de 134,820 s em 89 intervalos amostrados de um segundo, 37,871% do orçamento reservado. RSS de pico de 344,33 MiB. O SIP INVITE→200 no relógio de parede teve p99 de 23,579 ms. O p99 por direção nos três recortes RTP ficou entre 0,118 e 1,242 ms. Os dados deste braço ficam em `E:/Luminor-SBC-evidence/p4-full-clock-c688-1x4-20261227-222217`. SHA-256 de `bridge/result.json` `616f9c5bbef1bd7956d8bad5c716eaf9a9741382d19fb6e7bf549bbde5ec0bb1`.

Os sete gates e o replay monotônico passaram. O PCAP SIP/NG original e o sidecar conciliaram o mesmo multiconjunto de 18.040 datagramas SIP, 4.920 pedidos NG de sessão e 4.920 respostas correspondentes. As sondas NG e os marcadores específicos de cada captura ficaram fora dessa igualdade. O p99 SIP monotônico de ingresso na janela sustentada foi 12,098 ms. O replay suplementar revalidou o RTP contínuo, os três recortes de payload e os contadores DELETE. A auditoria CDR associou os 1.640 Call-IDs de ingresso às respectivas origens. SHA-256 de `clock-audit.json` `6827e019c247ea9b0553df8e4f65ed7d768245f530d9eee8e161d5218af3af56`.

O braço fica excluído da comparação de eficiência porque a primeira observação de concorrência do host chegou às 22:24:55 UTC, 64 s após o início da janela sustentada. O monitor agora tem pré-teste e prazo por consulta. A próxima repetição deve iniciar o monitor antes do contêiner, preservar a mesma distribuição de CPUs e verificar a cobertura da janela completa.

O 2×2 repetiu c688/90 s a 10 CAPS, com média de 689,017 sessões ativas, 690 no Console e 1.640 chamadas concluídas. Os CDRs avançaram de 2.965 para 5.215 na janela e somaram 8.200 marcos após a drenagem. O SBC consumiu 117,240 s de CPU em 89 intervalos, 32,933% do orçamento reservado, e o RSS de pico foi 375,93 MiB. O p99 SIP no relógio de parede foi 27,348 ms. Os p50/p95/p99 RTP nos recortes foram 0,061/0,878/2,195 ms. O monitor registrou 54 amostras, 17 na janela sustentada, com intervalo máximo de 5,408 s e cobertura antes e depois. Nenhuma outra carga de laboratório foi observada na janela. A rodada está em `E:/Luminor-SBC-evidence/p4-full-clock-c688-2x2-20261227-223448`, com SHA-256 `964a002db7f98888f39d6944ddd5aa074627ec2dc0b9513e39056953483e19da` de `bridge/result.json`.

O 2×2 passou nos sete gates e no replay monotônico vinculado ao PCAP original. O p99 monotônico de SIP na janela foi de 15,679 ms no ingresso e 0,598 ms no egresso. O auditor reprocessou 22.566.402 registros RTP e validou os três recortes de payload. O maior jitter amostral de entrada foi de 4,966 ms e o de saída de 5,105 ms. A auditoria CDR conciliou os 1.640 Call-IDs com o journal. O comparador confirmou elegibilidade individual com `--require-clock --require-host-coverage`. O custo foi de 19,144 µs de CPU do SBC por pacote NG. O contêiner do ensaio, que também inclui geradores e captura, usou 255,098 s de CPU e registrou pico amostrado de 754,75 MiB. [Hashes](../EXECUTION_STATE.json)

A repetição monitorada do controle 1×4 completou as 1.640 chamadas a 10 CAPS, com média de 689,011 sessões ativas e 690 no Console. O monitor coletou 54 observações, 17 na janela, com intervalo máximo de 5,306 s e cobertura antes e depois. O CDR avançou de 2.965 para 5.215 marcos na janela e fechou com 8.200, todos projetados. O SBC consumiu 131,910 s de CPU em 89 intervalos e registrou pico de 348,04 MiB de RSS. A rodada está em `E:/Luminor-SBC-evidence/p4-full-clock-c688-1x4-20261227-224650`, com SHA-256 `57c0432e4a8467f4469fed5865c80db5cfe986ee5a92203d4173db05c81b2dcc` de `bridge/result.json`.

#### Primeiro par elegível no SBC completo

O controle passou nos sete gates, no replay monotônico vinculado e na auditoria dos 1.640 Call-IDs de CDR. O comparador aprovou o par na ordem 2×2 → 1×4, com a mesma imagem, versões, bibliotecas, serviços, núcleos e oito shards. O perfil usou rede local isolada e capturou 22.566.402 registros RTP por braço, com zero descartes de captura e zero perda, duplicação ou reordenação nas direções estáveis verificadas.

| Métrica em c688 a 10 CAPS por 90 s | Controle 1×4 | Candidata 2×2 |
| --- | ---: | ---: |
| Chamadas concluídas e média ativa | 1.640 / 689,011 | 1.640 / 689,017 |
| CPU dos processos do SBC, s | 131,910 | 117,240 |
| CPU dos processos do SBC, µs por pacote NG | 21,542 | 19,144 |
| CPU do RTPengine, µs por pacote NG | 20,613 | 18,147 |
| CPU do gerador, % de quatro vCPUs | 36,469 | 33,270 |
| CPU do contêiner de ensaio, s | 280,269 | 255,098 |
| Ocupação média das vCPUs SBC e SIPp no guest, % | 16,487 | 18,403 |
| RSS de pico do SBC, MiB | 348,04 | 375,93 |
| Memória amostrada de pico do contêiner, MiB | 689,57 | 754,75 |
| SIP monotônico de ingresso p50/p95/p99, ms | 1,783 / 3,772 / 6,942 | 2,275 / 5,323 / 15,679 |
| RTP amostral p50/p95/p99, ms | 0,042 / 0,242 / 0,500 | 0,061 / 0,878 / 2,195 |
| Jitter RTP máximo amostral de ingresso/egresso, ms | 5,002 / 5,033 | 4,966 / 5,105 |

O 2×2 reduziu 11,13% da CPU dos processos do SBC por pacote, 11,96% no RTPengine e 8,99% no contêiner do ensaio. O RSS do SBC subiu 8,01%, a ocupação das vCPUs selecionadas subiu 1,916 ponto percentual e o p99 de ingresso SIP e o p99 RTP subiram. Os dois braços passaram pelos critérios de carga, mídia e drenagem. O perfil 1×4 permanece como controle. [Comparador e hashes](../EXECUTION_STATE.json) · [Reprodução](../candidate/README.md#bridge-p4-com-cdr-api-e-console-sob-carga)

#### Repetição em ordem inversa

O par 1×4 → 2×2 também passou nos sete gates, no replay monotônico, na confirmação de cobertura do host e na auditoria de CDR por Call-ID. Foram 1.640 chamadas concluídas a 10 CAPS por braço, média de 689,011 sessões ativas e 22.566.402 registros RTP por braço. Os quatro ensaios das duas ordens usaram a mesma imagem e os mesmos cinco hashes de fontes do executor.

| Métrica em c688 a 10 CAPS por 90 s | Controle 1×4 | Candidata 2×2 |
| --- | ---: | ---: |
| CPU dos processos do SBC, s | 143,130 | 124,600 |
| CPU dos processos do SBC, µs por pacote NG | 23,377 | 20,350 |
| CPU do RTPengine, µs por pacote NG | 22,425 | 19,368 |
| RSS de pico do SBC, MiB | 345,33 | 378,20 |
| Pico amostrado de memória do contêiner, MiB | 744,91 | 698,27 |
| SIP monotônico de ingresso p50/p95/p99, ms | 1,731 / 4,003 / 9,210 | 1,701 / 3,175 / 7,437 |
| RTP p99 amostral, ms | 1,547 | 1,004 |
| Ocupação média das vCPUs SBC e SIPp no guest, % | 20,740 | 17,777 |

O 2×2 reduziu 12,95% da CPU dos processos do SBC por pacote, 13,63% no RTPengine e 10,51% no contêiner da rodada. A redução por pacote no SBC se repetiu nas duas ordens. O RSS do SBC aumentou em ambas, entre 8,01% e 9,52%. As diferenças no p99 SIP monotônico, no p99 RTP e na ocupação do guest mudaram de sinal conforme a ordem. O 2×2 segue como candidata de Bridge para o próximo degrau c752. A capacidade acima de c688, a estabilidade de 30 minutos e a comparação 4×1 no perfil completo seguem em aberto. [Artefatos e hashes](../EXECUTION_STATE.json)

#### Primeiro degrau acima de c688

O 2×2 em c752/90 s completou 1.704 chamadas a 10,0111 CAPS, com média de 753,017 sessões e 753 exibidas no Console. O PostgreSQL conciliou 8.520 marcos CDR, o NG terminou sem resíduos e o recorder reteve 25.628.162 registros RTP sem descartes. Foram 127,360 s de CPU dos processos do SBC e 384,28 MiB de RSS. O SIPp usou 34,725% do orçamento do gerador, com 11,461% de um núcleo no processo de maior média. O observador cobriu a janela sem concorrência de laboratório e o contêiner não registrou throttling.

O executor registrou `INVALID_MEASUREMENT`. Os dois primeiros recortes excederam o p95 de 5 ms em 367 e 301 direções de fluxo, respectivamente. O terceiro ficou dentro do limite por fluxo. O p99 RTP agregado dos recortes foi de 8,624, 7,796 e 1,375 ms. A auditoria independente aprovou o manifesto, DELETE, payload dos três recortes e cabeçalhos contínuos, com zero lacunas, duplicação ou reordenação em 3.268 direções estáveis. O resultado original continua excluído por qualidade temporal. A comparação dos timestamps de datagramas de controle em torno das duas amostras reprovadas encontrou variação de offset de 0,270 e 0,052 ms. Essa observação é amostral e cobre o relógio do controle SIP/NG. O p95 de RTP permanece medido pelo PCAP de mídia. O próximo degrau de refinamento é c720. [Caminho e hash](../EXECUTION_STATE.json)

O replay vinculou o sidecar ao PCAP original e confirmou SIP/NG, com p99 SIP monotônico de ingresso de 17,269 ms. O replay suplementar de mídia reprovou os mesmos dois recortes. A auditoria CDR independente conciliou os 1.704 Call-IDs. O refinamento c720 iniciou a 10 CAPS e 90 segundos nas mesmas condições.

#### Refinamento em c720

O 2×2 Bridge completo concluiu 1.672 chamadas a 10 CAPS por 90 s, com média de 721,006 sessões ativas, 722 no Console e 8.360 marcos CDR. O SBC consumiu 126,620 s de CPU, com pico de 381,88 MiB de RSS. O recorder reteve 24.076.802 registros RTP, com zero descartes. O p99 RTP dos três recortes foi de 1,217, 0,484 e 7,662 ms. No último, 235 direções de fluxo excederam o limite de p95 de 5 ms.

O executor classificou a rodada como `INVALID_MEASUREMENT` após uma inversão de relógio no `offer` NG da porta 22251. No PCAP original, a confirmação no quadro 19859 ficou 1,383 ms antes da solicitação no quadro 19858. O sidecar observou os mesmos datagramas em ordem causal, com resposta 0,650 ms depois da solicitação. Em torno do terceiro recorte RTP, a variação observada do offset das amostras de controle foi de 0,435 ms. Essa medida é auxiliar, porque o relógio do sidecar cobre o SIP e o NG. O c688 fica como referência aprovada para a prova de cinco minutos. [Caminho e hashes](../EXECUTION_STATE.json)

O replay confirmou o vínculo do sidecar ao PCAP original, com 836 ciclos SIP/NG por daemon. A captura contínua de mídia passou, com zero perdas detectadas, duplicações e reordenações. O p99 SIP monotônico de ingresso foi 12,435 ms. A revalidação aprovou os dois primeiros recortes e reprovou o último por latência. A opção `--verify-cdr` reconciliou os 1.672 Call-IDs de ingresso no replay com o journal cujo hash consta no resultado PostgreSQL. A cobertura observada do host teve 18 amostras na janela, sem concorrência de laboratório registrada e com intervalo máximo de 5,323 s na série. O resultado original foi preservado.

No intervalo de 2 s do sampler que envolveu o terceiro recorte, a vCPU mais ocupada entre as quatro reservadas ao SBC registrou 41,56% de execução. A mais ocupada do gerador registrou 32,37%. As médias desse intervalo deixam em aberto a ocorrência de rajadas ou esperas de escalonamento mais curtas que a amostragem.

#### Bridge c688 por cinco minutos

O executor aprovou o 2×2 por 300 s com média de 689,519 sessões ativas e 10,0033 CAPS. Foram 3.740 chamadas concluídas, 690 sessões na leitura do Console e 18.700 marcos CDR conciliados, com zero sessões NG após a drenagem. Os processos do SBC consumiram 369,210 s de CPU e chegaram a 380,02 MiB de RSS. O gerador usou 31,079% das quatro vCPUs reservadas. A rodada manteve as mesmas afinidades e oito shards. O tmpfs de evidências passou de 512 para 768 MiB para comportar a janela maior.

O p99 SIP pelo relógio de parede foi de 16,575 ms. Os três recortes RTP passaram no executor e tiveram p99 de 2,964, 0,842 e 1,433 ms. O replay vinculou 65.457 datagramas de controle ao PCAP original, confirmou 1.870 ciclos SIP/NG por daemon e conciliou os 3.740 Call-IDs CDR. O p99 SIP monotônico de ingresso foi de 13,180 ms. A série de host registrou 97 observações, 58 na janela sustentada, com intervalo máximo de 5,374 s e sem concorrência de laboratório observada nessa janela.

Os sete gates convencionais e a projeção suplementar de mídia ancorada nos eventos SIP/NG monotônicos passaram. As duas auditorias verificaram 51.462.402 registros com zero descartes de captura e 7.340 direções estáveis sem perda, duplicação ou reordenação detectadas. Os três recortes de payload também passaram na projeção suplementar. O resultado qualifica a janela de cinco minutos do 2×2 em c688 a 10 CAPS. [Diretório e hashes](../EXECUTION_STATE.json)

### Primeira janela Bridge de 30 minutos

Em 28/12/2026, o 2×2 c688 completou 1.800 s entre 00:08:33 e 00:38:33 UTC, com média de 689,782 sessões, 10,0006 CAPS, 18.740 chamadas concluídas e zero sessões NG residuais. O Console mostrou 690 sessões. Os processos do SBC consumiram 2.572,37 s de CPU e pico de 381,99 MiB de RSS. O gerador usou 35,50% do seu orçamento de CPU. O p99 SIP de parede foi de 22,552 ms. O observador registrou 342 amostras na janela, com intervalo máximo de 8,124 s e zero ocorrências de concorrência ou falha nas amostras.

Resultado **FAIL**. Os p99 dos recortes RTP foram 20,642, 0,677 e 1,642 ms. No primeiro, 365 direções excederam o gate de 5 ms de p95. A captura reteve 257.862.402 registros RTP sem descartes pelo kernel e os três recortes passaram na verificação de payload. Os replays convencional e monotônico reprovaram a correlação de um ciclo NG com as duas pernas SIP. A validação contínua de mídia e a conciliação das origens CDR ficaram incompletas. O manifesto conferiu.

O diagnóstico do sidecar monotônico encontrou a primeira falha depois de 2.173 ciclos correlacionados. No shard de índice 5, o INVITE e o 200 de saída correspondiam aos SDPs NG. O capturador registrou o 200 ao BYE 4,246 µs antes da requisição BYE de saída e o replay recusou a perna. Antes de ajustar o auditor, identifique em instrumentação independente a ordem observada por emissor e receptor.

Os 305 datagramas de controle próximos do primeiro recorte RTP mostraram variação de 0,127 ms no offset entre relógio de parede e monotônico. Essa observação deixa a cauda de 20,642 ms sem causa identificada. A medição de offset usou os datagramas de controle e tem resolução limitada para avaliar cada pacote de mídia.

O snapshot final CDR falhou com `No space left on device` em `base/pgsql_tmp`. O PostgreSQL isolado inicializava o diretório de dados no mesmo tmpfs de 256 MiB usado pelos temporários da consulta. A auditoria do journal retido (21.653.727 bytes) confirmou 93.700 eventos e a sequência das cinco fases de cada uma das 18.740 sessões. A prova de persistência no PostgreSQL segue pendente. O volume de evidências do host tinha espaço e recebeu a captura. Antes da próxima janela longa, qualifique o snapshot com volume equivalente de CDR e investigue a correlação SIP/NG e a cauda de latência do primeiro recorte. O maior patamar de 30 minutos aprovado para este perfil ainda está em aberto. [Comando, caminhos e hashes](../EXECUTION_STATE.json)

Na qualificação isolada com 512 MiB, o spool ultrapassou o prazo de 180 s para reler o journal completo. A carga direta da projeção foi concluída em outra fixture. A consulta de snapshot excedeu 5 s com a memória padrão e também com `work_mem` de 64 MiB. Dimensionar o tmpfs e qualificar a consulta continuam ações distintas.

A materialização do JSONB com `work_mem` de 64 MiB passou na fixture isolada. A opção integrada em `693e9f53` confirmou contagens e hashes de 18.740 sessões, 93.700 eventos e 93.700 marcos em 3,221 s, com pico de tmpfs amostrado de 276,676 MiB. O SQL preservou o limite de 5 s. A rotina padrão curta verificou 360 sessões na mesma versão. No lançador experimental, use `-PostgresTmpMiB 512 -PostgresLongSnapshot` para a próxima janela longa com opções iguais nos braços. A prova usou carga direta da projeção e deixa drenagem do spool, persistência sob carga e qualidade da janela de 30 minutos pendentes.

O canário Bridge 2×2 com a opção integrada de snapshot passou em c32/30 s. Concluiu 384 chamadas a 10 CAPS com PT 8, 1.920 marcos CDR e drenagem a zero. A repetição c688 sustentou 1.800 s entre 02:11:38 e 02:41:38 UTC em 28/12/2026, com `-ScratchMiB 1024 -PostgresTmpMiB 512 -PostgresLongSnapshot` e os gates originais. Foram 18.740 chamadas concluídas a 10,0006 CAPS, 689,755 sessões médias e zero sessões residuais. A CPU do SBC totalizou 2.401,46 s, o RSS de pico foi de 381,98 MiB, o gerador usou 33,76% do orçamento e o p99 SIP de parede foi de 8,851 ms. As 344 amostras do observador durante a carga ficaram sem ocorrências de outra carga de laboratório, com intervalo máximo de 5,690 s. [Evidências](../EXECUTION_STATE.json)

O snapshot CDR corrigido passou em carga real. Conciliou 18.740 sessões, 93.700 eventos e 93.700 marcos, com cursor no tamanho exato do journal e zero eventos pendentes no spool. As 168 amostras do PostgreSQL registraram pico de 228,85 MiB no tmpfs e pico de 601,02 MiB no cgroup.

A rodada permaneceu inválida para capacidade. O primeiro recorte teve p99 RTP de 12,343 ms na ida e 11,820 ms na volta, com 375 direções acima de 5 ms de p95. A captura reteve 257.862.402 registros sem descartes pelo kernel. O executor recusou uma operação NG na ordem da janela de captura. O replay monotônico também reprovou a correlação das duas pernas SIP com um ciclo NG. A maior janela aprovada do perfil segue em cinco minutos. [Evidências](../EXECUTION_STATE.json)

Na captura original, o ACK de uma operação NG ANSWER apareceu 187,159 µs antes da requisição. O mesmo par veio em ordem no sidecar monotônico, com a resposta 200,584 µs depois. O replay monotônico parou em outro diálogo, no qual o NG ANSWER apareceu 95,137 µs antes do 200 ao INVITE no egresso. Os dois diagnósticos identificam as condições exatas que interromperam os replays. A confirmação sob carga exige uma fonte adicional de ordem nas pontas.

Após drenar a bancada, o canário de relógio verificou 2.000 transações SIP sintéticas entre sockets fixados nas vCPUs 28 e 16, com ordem de envio e recepção verificada nas pontas. A captura de parede fechou com zero descartes e ambos os relógios conservaram a ordem requisição/200. O canário não abriu sessões de mídia. A inversão observada no SBC em carga ainda precisa de reprodução com uma terceira fonte de ordem nas pontas. [Artefatos](../EXECUTION_STATE.json)

#### Canários PCMU e G.729 no SBC completo

A branch `research/luminor-sbc-performance-v3-pass-through` expandiu o perfil completo aos dois modos pass-through e passou a usar o codec registrado para interpretar o SDP no auditor CDR. Os canários 2×2 usaram 32 chamadas-alvo, 10 CAPS, oito shards, quatro vCPUs do SBC e janela de 30 s. A captura e o replay verificaram PT 0 em ambas as pernas do PCMU e PT 18 em ambas as pernas do G.729, com payload preservado nos três recortes. São provas funcionais para os serviços completos.

| Modo | Chamadas concluídas | CDRs e Console | CPU SBC na janela | RSS de pico | p99 SIP monotônico | Maior p99 RTP nos recortes |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| PCMU | 384 | 1.920 marcos, 33 sessões | 4,630 s | 322,20 MiB | 2,916 ms | 0,411 ms |
| G.729 pass-through | 384 | 1.920 marcos, 33 sessões | 4,590 s | 322,68 MiB | 3,027 ms | 0,263 ms |

Os sete gates, a vinculação SIP/NG monotônica e a conciliação dos 384 Call-IDs com CDR passaram em cada modo. Cada captura teve 245.762 registros e 628 direções estáveis sem perda, duplicação ou reordenação detectadas. Ambos os braços drenaram a zero. O comparativo de carga será feito no mesmo perfil entre 1×4 e 2×2. Os resultados históricos de c500 orientam o patamar. Com oito shards, c496 é o degrau imediatamente abaixo de c500 que permite repartir o alvo igualmente. [Versões, comandos e hashes](../EXECUTION_STATE.json)

O novo canário G.729 1×4 c8 completou 360 chamadas com PT 18, snapshot CDR aprovado e zero sessões residuais. O executor invalidou a medição porque os três recortes ficaram sem margem de mídia antes e depois da janela, com chamadas de 0,8 s. O preflight em c32 dá 3,2 s por chamada para verificar o áudio com os mesmos gates.

#### PCMU c496 no Ryzen

O canário PCMU do novo lançador em 1×4 completou 360 chamadas a 10 CAPS, com PT 0, 1.800 marcos CDR verificados e zero sessões NG residuais. O controle em c496 por 60 s registrou média de 497,017 sessões e 1.148 chamadas concluídas a 10 CAPS. Conciliou os 5.740 marcos CDR e drenou a zero. O gerador usou 27,79% do seu orçamento de CPU. O SBC usou 28,52% do orçamento de quatro vCPUs e 328,27 MiB de RSS de pico. O p99 SIP de parede foi de 16,740 ms.

O controle ficou como `INVALID_MEASUREMENT`. O terceiro recorte excedeu o gate de 5 ms, com p99 RTP de ida de 8,499 ms e de volta de 0,663 ms. Os três recortes registraram zero perdas estimadas e zero descartes de captura. O executor também registrou avisos do SIPp e ocupação de um processo acima de 100% de um núcleo.

O 2×2 passou nos sete gates e no replay suplementar em c496/60 s, com as mesmas 1.148 chamadas, média de 497,017 sessões, 10 CAPS e drenagem a zero. O maior p99 RTP por direção nos recortes foi de 1,168 ms. O p99 SIP de parede ficou em 19,454 ms. O SBC consumiu 57,75 s de CPU nas quatro vCPUs e pico de 361,43 MiB de RSS. O gerador usou 26,43% do orçamento.

O replay de cada braço conciliou as 1.148 origens CDR e auditou 11.388.162 registros RTP e 2.154 direções estáveis sem perdas, duplicações ou reordenação detectadas. Na janela sustentada, o p99 SIP monotônico de ingresso foi de 4,727 ms no 1×4 e 4,827 ms no 2×2. O replay repetiu a reprovação de latência do terceiro recorte no controle. A medição inválida do 1×4 impede confirmar ganho de CPU ou capacidade. O 2×2 fica elegível para repetição em ordem inversa no mesmo patamar. [Artefatos](../EXECUTION_STATE.json)

Na ordem inversa, a repetição 2×2 em c496 completou 1.148 chamadas a 10 CAPS, com CDR conciliado, drenagem a zero, 61,86 s de CPU do SBC e 361,36 MiB de RSS de pico. O primeiro recorte teve p99 de 11,711 ms na ida e 11,651 ms na volta, com 396 direções acima de 5 ms de p95. A captura contínua convencional e a correlação monotônica SIP/NG passaram. O replay confirmou a reprovação RTP e a série parou antes do controle. O c496 2×2 tem uma aprovação exploratória e uma tentativa inválida por latência. [Artefatos](../EXECUTION_STATE.json)

#### G.729 pass-through c496 no Ryzen

O controle 1×4 em c32 passou no preflight com PT 18 nos dois sentidos, 384 chamadas, 1.920 marcos CDR e drenagem a zero. A comparação c496 a 10 CAPS por 60 s usou oito shards e as mesmas imagens, binários, quatro vCPUs do SBC e CPUs de captura. Os dois braços passaram no executor, com 1.148 chamadas concluídas por braço, PT 18, 5.740 marcos CDR conciliados e zero sessões NG residuais.

| Braço | Concorrência média | CPU do SBC | RSS de pico | CPU do gerador | p99 SIP de parede | Maior p99 RTP por direção |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1×4 | 497,017 | 69,57 s | 329,49 MiB | 28,82% | 16,429 ms | 3,013 ms |
| 2×2 | 497,008 | 54,61 s | 363,73 MiB | 24,56% | 23,770 ms | 3,119 ms |

Os replays de cada braço aprovaram 11.388.162 registros RTP e 2.154 direções estáveis sem perda, duplicação ou reordenação detectada, e confirmaram 1.148 origens CDR. O p99 SIP monotônico de ingresso durante a janela foi de 5,045 ms no 1×4 e 3,625 ms no 2×2. Na primeira ordem, o custo por pacote NG baixou 21,51% nos processos do SBC, 22,75% no RTPengine e 17,02% no contêiner. O RSS de pico do SBC subiu 10,39%. O comparador verificou cobertura do observador e proveniência dos braços.

Na ordem inversa, o 2×2 passou novamente nos sete gates e no replay, com 60,31 s de CPU do SBC, RSS de 360,91 MiB e p99 RTP de até 2,176 ms por direção. O 1×4 passou os sete gates convencionais. O replay do sidecar encontrou o 200 ao INVITE de saída 135,189 µs antes da requisição e invalidou o par. Na repetição do 1×4, a captura original perdeu a correlação de um ciclo SIP/NG. A correlação e o CDR passaram no sidecar, e o segundo recorte teve duas inversões RTP no retorno do shard de índice 5. Essa repetição também ficou fora do pareamento. A economia de CPU verificada na primeira ordem ainda precisa de confirmação. [Artefatos](../EXECUTION_STATE.json)

Em c544/60 s a 10 CAPS, o 2×2 completou 1.196 chamadas, média de 545,008 sessões, CDR aprovado e drenagem a zero. Consumiu 62,87 s de CPU e 366,87 MiB de RSS de pico, com 27,51% do orçamento do gerador. O p99 SIP de parede foi de 23,077 ms. No primeiro recorte, o p99 RTP foi de 8,161 ms na ida e 7,521 ms na volta, com 205 direções acima de 5 ms de p95. O offset dos datagramas de controle próximos desse recorte variou 0,078 ms. A captura contínua convencional passou. O resultado ficou inválido pelo gate de latência, e o replay monotônico também falhou na correlação SIP/NG. O refinamento usa c520, entre os dois patamares. [Artefatos](../EXECUTION_STATE.json)

Em c520/60 s a 10 CAPS, o 2×2 completou 1.172 chamadas, média de 521,017 sessões, CDR aprovado e drenagem a zero. Consumiu 57,08 s de CPU e 365,00 MiB de RSS de pico. O gerador usou 22,73% do orçamento e o p99 SIP de parede foi de 27,065 ms. O primeiro recorte teve p99 RTP de 13,245 ms na ida e 11,100 ms na volta, com 288 direções acima de 5 ms de p95. A captura contínua, a correlação monotônica SIP/NG e o CDR passaram. O replay confirmou a reprovação do primeiro recorte. O executor inicia a sonda do Console no início da janela. O primeiro recorte coincidiu com essa atividade em c496, c520 e c544, inclusive na rodada c496 aprovada. A coincidência delimita o intervalo a instrumentar. [Artefatos](../EXECUTION_STATE.json)

### Ryzen 9 5950X

#### Perfil completo com oito vCPUs SBC

O perfil experimental `c8f03d64` reserva oito vCPUs para o SBC, duas para o gerador e as mesmas CPUs de captura, PostgreSQL e Console dos ensaios com quatro vCPUs. O lançador confere a separação dos grupos SMT. A revisão independente e 35 regressões locais passaram. No canário G.729 c32/30 s a 10 CAPS, o 2×4 usou as CPUs 0, 2, 16 e 18 na porta NG 22250 e 20, 22, 24 e 26 na 22251. Os dois canários concluíram 384 chamadas por braço, preservaram PT 18, conciliaram 1.920 marcos CDR e drenaram a zero. O gerador usou 11,60% do orçamento de duas vCPUs em 2×4 e 11,79% em 1×8. [Configuração](https://github.com/rafaelvalquer/Luminor_SBC/blob/c8f03d64/research/performance-lab-v3/candidate/README.md#bancada-dedicada-para-capacidade) · [Evidências](../EXECUTION_STATE.json)

O controle 1×8 em c496/60 s a 10 CAPS passou nos sete gates e no replay suplementar. O p99 SIP monotônico de ingresso foi de 7,209 ms e as 1.148 origens CDR foram conciliadas. Os dois braços completaram 1.148 chamadas, preservaram PT 18, conciliaram o snapshot CDR e drenaram a zero.

| Braço | Concorrência média | CPU do SBC | RSS de pico | CPU do gerador | p99 SIP de parede | Maior p99 RTP por direção |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1×8 | 497,017 | 117,28 s | 334,54 MiB | 61,16% | 27,231 ms | 3,143 ms |
| 2×4 | 497,008 | 84,53 s | 368,79 MiB | 54,88% | 19,186 ms | 0,480 ms |

O maior uso médio de um processo SIPp foi de 8,22% de um núcleo no 1×8 e 7,68% no 2×4, abaixo dos limites do projeto. A captura original do 2×4 registrou o 200 ao BYE de ingresso 485,182 µs antes da requisição. A verificação da mesma transação no sidecar de parede mediu 485 µs de inversão. O relógio monotônico registrou a resposta 482,865 µs depois da requisição. O terceiro recorte também teve uma inversão RTP no retorno do shard de índice 0. O replay de mídia voltou a projetar os marcos para o relógio de parede e reprovou a ordem pré-BYE. O comparativo de CPU ficou inválido. [Artefatos](../EXECUTION_STATE.json)

#### Referências por modo

| Cenário | Referência de concorrência | Limite e ponto de partida |
| --- | --- | --- |
| Bridge PCMA | B legado em c2000 a 10 CAPS por 300 s, 4 CPUs SBC, 3 shards, RTP amostral. B nativo em c50 a 4 CAPS por 3 × 1.800 s sob gate de p99 interno. B v3 em c688 a 10 CAPS por 90 s, 2×2 e 4×1, oito shards, mídia contínua | c2500/300 s é C por CPU de 97,5% e captura limitada. O diagnóstico particionado c2400 a 480,198 CAPS por 60 s manteve SIP e mídia, com p99 interno de 96,996 ms. A prova plena deve recompor controle e gerador antes de começar em c2000. Quando o gerador ou a topologia não puderem ser igualados, c688 é a âncora v3 comparável na mesma oferta de 10 CAPS. |
| Pass-through PCMU | B legado c500 a 10 CAPS por 60 s, SIP p99 8,373 ms e RTP p99 0,072 ms amostral. B v3 c252 a 10 CAPS por 60 s em 1×4, 2×2 e 4×1 com auditoria contínua | Iniciar em c500 se o perfil completo reproduzir a oferta e a qualidade. |
| Pass-through G.729 | B legado c500 a 10 CAPS por 60 s, SIP p99 3,842 ms e RTP p99 0,206 ms amostral. B v3 c252 a 10 CAPS por 60 s | Iniciar em c500 se comparável, com verificação PT18 e payload integral nos recortes. |
| Standard PCMA ↔ G.729 | B legado c200 a 10 CAPS por 60 s. B v3 c150 a 10 CAPS por 30 s com tons decodificados | Qualificar Standard 1×4 e iniciar em c200. A candidata 2×2 fica fora da carga até resolver a falha tonal. |
| Luminor PCMA ↔ G.729 | B legado c200 a 10 CAPS por 60 s. B v3 c150 a 10 CAPS por 30 s com tons decodificados | Qualificar 1×4 Optimized com a biblioteca comprovada e iniciar em c200. O gate tonal também bloqueia 2×2. |

O WSL2 expõe vCPUs e grupos SMT. O pareamento v3 de c688 mede quatro vCPUs SBC e o ensaio de escala compara quatro com oito em pares separados. O estado de concorrência deve ser monitorado antes e durante a execução. As duas tentativas Docker de 30 minutos foram interrompidas por QEMU de outra frente.

No preflight atual, o Docker Desktop 28.4.0 expôs 32 vCPUs e 23,42 GiB no kernel `6.6.87.2-microsoft-standard-WSL2`. Havia workloads ativos de outras frentes e uma VM Hyper-V. O Debian 13 WSL iniciou com o init do WSL e a busca em `/var/tmp` e `/opt` não encontrou a suíte ou os binários do Perfil F nas primeiras três profundidades. As regressões locais de áudio passaram no Debian 13, três testes. A oferta e o isolamento do gerador para c2000 com o Perfil F ainda precisam ser comprovados.

### Hostinger

| Cenário | Referência de concorrência | Limite e ponto de partida |
| --- | --- | --- |
| Bridge PCMA | A legado c2000 a 10 CAPS por 3 × 1.800 s com 2 vCPUs SBC e 2 do gerador. B nativo c200 a 4 CAPS por 3 × 1.800 s, p99 interno entre 2,253 e 4,637 ms | c2500/300 s falhou no legado. A margem nativa c160 a 4 CAPS excedeu p99 interno. Só reproduzir c2000 com o gerador e a observabilidade qualificados; c200/4 é o maior ponto sustentado com o gate nativo. |
| Pass-through PCMU | A legado c1000 a 10 CAPS por 3 × 1.800 s | c1450/60 s degradou no legado. c496 é uma coorte nativa de 4 s com p99 interno de 24,962 ms. |
| Pass-through G.729 | A legado c1000 a 10 CAPS por 3 × 1.800 s depois de tentativas degradada e reprovada | c1750/60 s degradou no legado. c496 é uma coorte nativa de 4 s com p99 interno de 53,636 ms. |
| Standard PCMA ↔ G.729 | A legado c100 a 10 CAPS por 3 × 1.800 s | c525 degradou. Começar em c100 quando o perfil completo estiver disponível em carga monomodo. |
| Luminor PCMA ↔ G.729 | A legado c100 a 10 CAPS por 3 × 1.800 s. B nativo Optimized c44 a 4 CAPS por 3 × 1.800 s, p99 interno entre 1,843 e 2,166 ms | c525 falhou no legado. A janela nativa Optimized c100 a 8 CAPS reprovou continuidade de saída. Usar a referência equivalente ao contrato do ensaio. |

**Perfil F completo, B experimental de taxa mista.** A janela de 300 s passou com 16 CAPS Bridge PCMA e 16 CAPS PCMA ↔ G.729, 9.600 chamadas e pico NG amostrado de 117 sessões. p99 interno de 4,503 ms, CPU do slice de 203,071 s e pico de 1.118.117.888 bytes. A 34 CAPS, p99 interno de 5,025 ms excedeu 5 ms. Em janela separada de 1.800 s, passou a 2+2 CAPS, com 7.200 chamadas e pico de 16 sessões. [Prova 32/300](https://github.com/rafaelvalquer/Luminor_SBC/blob/2899e98d4136c12284dc0cb519949e9742b5f21a/lab/performance/evidence/observability-full-profile-32-caps-300s-hostinger.json) · [Prova 4/1.800](https://github.com/rafaelvalquer/Luminor_SBC/blob/2899e98d4136c12284dc0cb519949e9742b5f21a/lab/performance/evidence/observability-full-profile-4-caps-1800s-hostinger.json)

As engines usam CPUs 0–1, PostgreSQL CPU 2 e SIPp CPU 3, com veth em namespaces locais. A comparação do Perfil F preserva observabilidade, versões, fixture, orçamento e a janela de 16+16 CAPS. As provas funcionais de 1+1 CAPS por 10 s antecederam os ensaios de 300 s. Para usar a campanha como base de concorrência monomodo, qualifique um gerador com mídia de duração adequada e coleta operacional na mesma configuração. A variante de poller usa o mesmo orçamento de duas vCPUs do controle. A comparação P4 exige quatro vCPUs disponíveis para o SBC.

As âncoras legadas identificam AMD EPYC 9355P, com SBC nas CPUs 0–1 e geração nas CPUs 2–3. No Perfil F, a CPU 2 fica dedicada ao PostgreSQL. Essa diferença de bancada deve entrar na interpretação dos resultados monomodo e mistos.

O preflight atual conferiu o arquivo retido da suíte `846242e3…`, OpenSIPS `29f2d909…`, RTPengine `79c51373…`, biblioteca G.729 `3c8586e4…`, Management API `72ab40ff…`, Node Agent `13830997…` e coletor SIP Ladder `18a5d5b6…`. O kernel observado foi `6.12.118+deb13-amd64`, com 4 vCPUs, cerca de 8,75 GiB de RAM disponível e 28,3 GiB livres. A preparação reutiliza os ativos privados já presentes no host. O navegador local se conecta somente ao socket UNIX da fixture por túnel SSH em loopback.

O canário da referência passou a 1+1 CAPS por 10 s, com 20 chamadas completas, PT8/PT18 conforme o trecho, 1.000 pacotes por classe e perna, tons bidirecionais de 440/880 Hz, 100 registros CDR e 100 mensagens SIP Ladder. A drenagem e a reversão da fixture passaram. As duas primeiras tentativas pararam antes da sinalização por acesso do PostgreSQL à pasta do ensaio e pelo comprimento do caminho do socket UNIX. A execução aprovada está em `/var/tmp/lf.sgozzUbP/luminor-p7-native.24ew1nAX/1-individual`, com SHA-256 do relatório `8640baa4720b63f5938d9606c9bebcfba25a896f8d6760df4b3874778ab64dc2`.

As variantes de poller foram preparadas na Hostinger a partir da suíte e do overlay históricos conferidos. O preparador registra argumentos e bibliotecas carregadas nos dois braços. Os SHA-256 dos manifestos são `f143fb9ede35d42962b5d197092a4a3f5c467449ef3304e2f4d580057479f2f8` no controle e `d02d46d2967a24cfabf616d5a298c6e34d796853abc4d2b4ce3424a1bce6b2bd` em poller 16. Consulte a [reprodução do Perfil F](../full-sbc/README.md) e o [preparo da candidata](../full-sbc-candidates/README.md).

#### Primeira comparação completa em carga mista

| Braço | CAPS observados | Janela | Concluídas | Pico NG amostrado | CPU do slice | Pico de memória | SIP interno p50 / p95 / p99 | Situação |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Perfil F histórico | 16+16 | 300 s | 9.600 | 117 | 203,071 s | 1.118.117.888 B | 1,199 / 2,505 / 4,503 ms | PASS exploratório |
| Perfil F reproduzido | 16+16 | 300 s | 9.600 | 116 | 195,063 s | 1.093.615.616 B | 1,099 / 2,379 / 4,248 ms | PASS exploratório no mesmo degrau |
| Poller 16 | 1+1 | 10 s | 20 | — | — | — | — | PASS funcional |
| Poller 16 | 16+16 | 300 s | 9.600 | 118 | 183,764 s | 1.108.611.072 B | 1,127 / 2,239 / 3,653 ms | PASS exploratório no mesmo degrau |
| Controle instrumentado | 16+16 | 300 s | 9.600 | — | — | — | — | FAIL na drenagem da projeção |
| Controle instrumentado, repetição | 16+16 | 300 s | 9.600 | 120 | 195,211 s | 1.101.545.472 B | 1,121 / 2,610 / 6,494 ms | FAIL no gate de p99 interno |
| Poller 16, repetição | 16+16 | 300 s | 9.600 | 125 | 213,542 s | 1.114.390.528 B | 1,199 / 2,714 / 6,435 ms | FAIL no gate de p99 interno |
| Controle instrumentado, margem | 15+15 | 300 s | 9.000 | 110 | 199,494 s | 1.055.391.744 B | 1,311 / 2,947 / 5,348 ms | FAIL no gate de p99 interno |

Na reprodução de referência, o p99 interno foi 4,365 ms no Bridge e 4,150 ms no Standard. O diálogo teve pausa nominal de 3,6 s e a mídia de cada ponta, 100 quadros RTP de 20 ms por chamada. O SIPp acumulou duração de 3,608 s por chamada em Bridge. Foram observados 480 mil pacotes recebidos por classe e perna e zero duplicatas ou retransmissões nas quatro pernas. As 40 janelas de áudio amostradas passaram. A captura operacional reteve 3.840.000 pacotes de mídia, com multiset igual ao PCAP de qualificação e zero descartes. Foram reconciliados 48 mil marcos CDR e 48 mil mensagens SIP Ladder, 30 observações Health, 100 observações API/CLI, 149 amostras Prometheus e cinco consultas no Console com HTTP 200 e logout 204. Zero sessões residuais e zero throttling. O recorte abaixo complementa as métricas RTP. CPU por processo e margem do SIPp têm amostras pontuais.

O relatório da referência atual está em `/var/tmp/lf.dtHdU1f2/luminor-p7-native.54o10GGZ/1-individual/result.json`, SHA-256 `5605fdac0b257252051025f703e7a5dacfccb8ddf901424cd434d63468dc81da`. A auditoria histórica de rota validou todos os 9.600 percursos SIP/NG contra os hashes `79c9d0098aef84cda5f347b696e2ccfc97ee4c142837227716511ab2294595c9` (SIP/RTP) e `08d2f7ca06d75c2757b05bd7f857824828f79e9beff9657fca6fb30acd3506b6` (NG). Entre as duas referências, o slice consumiu 3,94% menos CPU nesta repetição. O par é uma medida de dispersão da referência e deve orientar o filtro de 5%.

O canário de poller 16 passou com 20 chamadas e zero resíduos em `/var/tmp/lf.jOXt8bDM/luminor-p7-native.cL4RtGLJ/1-individual`. O `state/media-process.json` confirmou `--poller-size=16`, executável `79c51373…` e biblioteca Standard `3c8586e4…` no início e no fim. O SHA-256 do resultado foi `3fb828158f3af29495d1c55199c1b2baaafb95004c07b3f2ac64694bd0c0a44e`. O primeiro preflight recusou o manifesto antes da carga porque o leitor aceitou só três árvores. A correção local passou a conferir a lista completa selada, incluindo Console, operações e metadados. A criação e validação da candidata reutilizaram o overlay histórico de seis arquivos.

Na janela de carga do poller 16, a instância de mídia tinha 24 threads, com quatro pollers e afinidade 0–1. Em uma amostra de cinco segundos no fim da oferta, a CPU 3 usou 19,9% para execução, incluindo 5,0% de softirq, com 9,0% de iowait e 1,0% de steal. Os quatro SIPp apresentaram 2,6–2,8% de um núcleo em média desde o início de cada processo, e a captura do gerador, 1,2%. A amostra indica margem naquele intervalo. A série ainda precisa de contadores distribuídos para concluir sobre a margem durante toda a janela.

O poller 16 igualou 16+16 CAPS por 300 s e manteve toda a mídia esperada nas quatro pernas, com as 40 janelas tonais corretas. Reconciliou 48 mil marcos CDR, 48 mil mensagens Ladder e os mesmos 3.840.000 pacotes de mídia, sem descartes ou resíduos. O p99 interno foi 4,003 ms no Bridge e 3,050 ms no Standard. CPU do slice por chamada passou de 20,319 ms para 19,142 ms, redução exploratória de 5,79%. O pico de memória aumentou 1,37%. O primeiro par mede a mesma carga, com leitura adicional de `/proc` na candidata. O controle com instrumentação igual foi iniciado no mesmo patamar. Continua pendente a confirmação de capacidade acima da referência.

Normalizada pelos pacotes de mídia observados nas quatro pernas, a CPU agregada do slice foi 50,798 µs por pacote na referência aprovada, 47,855 µs na primeira candidata e 55,610 µs na repetição. O custo inclui os serviços medidos no slice.

Na candidata em carga, o `result.json` tem SHA-256 `353bb52719e99c8c1ea9c62ce9d0fd672ac5525692c65c76de3f5aae7b482a08` e `state/media-process.json` tem `c89efe9accee8a356ebfbb3e775bf372b366d16dbfface95cdc1744edaa21001`. A auditoria de rota correlacionou 9.600 percursos com PCAP SIP/RTP `1712a725ac3464ccd4a5b959657ec58a54f53d932f79e72d1e59239529b36834` e NG `118db7aef6d85e1c10494d9bc80710074d150299a7c11b1c433dc93ec4e8eaee`. Diretório da rodada `/var/tmp/lf.T7wYQxlw/luminor-p7-native.c5mIKGAK/1-individual`. O controle instrumentado está em `/var/tmp/lf.LeslfbEZ/luminor-p7-native.BaUJlBlJ/1-individual`.

| Métrica | Referência reproduzida | Poller 16 |
| --- | ---: | ---: |
| SIP INVITE→200 Bridge p50 / p95 / p99 | 1,855 / 4,002 / 6,876 ms | 1,940 / 3,840 / 5,799 ms |
| SIP INVITE→200 Standard p50 / p95 / p99 | 1,692 / 3,540 / 6,375 ms | 1,656 / 3,084 / 5,103 ms |
| RTP Bridge ida p50 / p95 / p99 | 0,037 / 0,243 / 0,598 ms | 0,025 / 0,105 / 0,250 ms |
| RTP Bridge volta p50 / p95 / p99 | 0,030 / 0,130 / 0,307 ms | 0,025 / 0,108 / 0,269 ms |
| Bridge jitter p99 por fluxo, maior valor ingressos / egressos | 6,336 / 6,341 ms | 5,415 / 5,412 ms |
| Standard jitter p99 por fluxo, maior valor ingressos / egressos | 5,592 / 1,325 ms | 5,281 / 1,509 ms |

A latência de estabelecimento cobre todos os INVITE→200 na perna do originador. O gate de 5 ms cobre o tempo de encaminhamento SIP interno, medido separadamente. A análise RTP usa três recortes de 5 s aos 35, 145 e 255 s de cada PCAP de qualificação, com 47.988–48.038 pares Bridge e 142–146 fluxos completos por classe e perna. Nos fluxos completos selecionados houve zero sequências faltantes, duplicadas ou fora de ordem. O pareamento de RTP por SSRC, sequência e timestamp mede a latência do Bridge. O atraso de transcodificação continua indeterminado no Perfil F. A cobertura integral de RTP nas duas rodadas vem do verificador nativo, e a decodificação dos tons permanece amostral.

O controle instrumentado também apresentou 24 threads, quatro pollers e CPUs 0–1. O relógio do host informou sincronização NTP. Em uma amostra durante a oferta, o RTPengine apresentou 32,2% de um núcleo desde o início do processo e 99.548 KiB de RSS. O spool CDR apresentou 21,3% e 21.432 KiB, e o coletor SIP Ladder, 11,2% e 16.244 KiB. Os quatro processos SIPp na CPU 3 usaram 3,2–3,5% de um núcleo cada. Essas amostras são diagnósticas e o custo pareado usa CPU acumulada no slice durante a janela comparável.

O controle e a repetição do poller 16 registraram `udp_workers=2` no OpenSIPS. Na amostra durante a segunda janela de poller 16, o RTPengine apresentou 27,8% de um núcleo e 91.464 KiB de RSS, o spool CDR 20,4% e 19.536 KiB, o coletor Ladder 8,6% e 18.500 KiB. Os SIPp ficaram em 2,9–3,0% de um núcleo cada. O CPU percentual de cada processo é a média desde que ele iniciou até o momento da amostra.

O primeiro controle instrumentado completou as 9.600 chamadas no SIPp e os 3.840.000 pacotes de mídia nas quatro pernas, com zero descartes nas três capturas. A projeção terminou em `(47081, 9594, 9600, 0)` diante de `(48000, 9600, 9600, 0)`. O verificador encerrou após sua espera de 40 s sem relatório de aprovação. Foram anotados 4.757 sinais EAGAIN na emissão de eventos, diante de 1.583 no controle anterior e 1.033 no primeiro poller 16. A diferença de pressão é observada e a causa da contagem divergente carece de atribuição causal. As capturas e logs permaneceram no diretório privado. `sbc.log` SHA-256 `75e638e60d49cf0067796a9b1d1701d23b8cec6e80db213a6fd8806fe66514c4`. A rodada fica reprovada para qualidade operacional e fora da comparação de CPU.

A repetição do controle completou a mídia e reconciliou os 48.000 marcos CDR, com zero descartes e zero sessões residuais. A auditoria de todos os percursos encontrou p99 de 6,574 ms no Bridge e 6,370 ms no Standard. A rodada reprovou no gate de 5 ms e seus dados de CPU servem como diagnóstico. `result.json` em `/var/tmp/lf.NcZElQlS/luminor-p7-native.bVI0qpE6/1-individual`, SHA-256 `6ac5e5178d7674163437a578fd1fad7a602c0183b999f8ef753e523d8e3f9b1b`. A segunda rodada do poller 16 foi iniciada no mesmo degrau em `/var/tmp/lf.kYi9U9sA/luminor-p7-native.U4VBS6z8/1-individual`.

A repetição do poller 16 conciliou SIP, 48.000 marcos CDR, 48.000 mensagens Ladder e toda a mídia, com zero descartes ou resíduos. O p99 interno subiu para 6,674 ms no Bridge e 6,210 ms no Standard. A CPU do slice ficou 16,20% acima da primeira rodada da mesma candidata e 9,47% acima do controle aprovado. O ganho inicial ficou inconclusivo e só a primeira rodada da candidata passou na qualidade. A promoção a 34 CAPS e o soak da candidata ficam pausados pelo gate. O `result.json` da repetição tem SHA-256 `cb6e758501ee531e85243b895220f88f12a5eb1f624866ec330f1be6baea583e`, com auditoria sobre os PCAPs `b0e8140a861aadc6c5138d7a70af83b658ec3a5691fb580cfc2f370ce73592a4` e `de976c09f6a6d54c1cf732e6277005824a902f24349beb8ed9ac3a9642d2e204`.

A rodada do controle instrumentado a 15+15 CAPS por 300 s completou 9.000 chamadas, reconciliou 45.000 marcos CDR e mensagens Ladder, confirmou 3.600.000 pacotes de mídia e terminou sem descartes ou resíduos. Reprovou no p99 interno de 5,348 ms, com 5,060 ms no Bridge e 5,591 ms no Standard. O `result.json` em `/var/tmp/lf.mk5sqsQq/luminor-p7-native.6wDt5gdg/1-individual` tem SHA-256 `824834d100a7ea1b287473591c99e5389d322cf15371a40c1a4d8d16226a0cfb`.

No controle a 30 CAPS, leituras de `/proc/stat` entre 20:03:38Z, 20:05:18Z e 20:07:11Z mostraram 8,2–9,0% de steal em ambas as vCPUs do SBC. A CPU 2, com PostgreSQL, registrou 27,8–29,0% de iowait nesses intervalos. A CPU 3 executou 14,5–15,8%, dos quais 5,0–5,2% foram softirq. Nas três leituras, os quatro SIPp tiveram média acumulada individual de 2,8–3,0% de um núcleo. A utilização observada indica margem do gerador nos recortes, com contenção do hospedeiro e espera de I/O na bancada. As leituras parciais deixam em aberto a causa das caudas nos ensaios anteriores. [Contadores](../EXECUTION_STATE.json)

#### Standard RC.2 e Luminor RC.2

O inventário retomou os dois binários privados já presentes no laboratório, Reference `d710246a…` e Optimized `0e681d98…`, com o mesmo SONAME exigido pelo RTPengine do Perfil F. A vista isolada conserva o executável, módulos, configuração, poller, observabilidade e gerador, usando um link à biblioteca selecionada. A confirmação usa o SHA-256 de `/proc/PID/maps` no início e no fim, além do canário com mídia e drenagem. O controle histórico de 28 CAPS/300 s teve p99 interno de 3,279 ms e é o próximo degrau válido abaixo da reprovação a 30 CAPS. [Reprodução](../full-sbc/README.md)

Os canários do Perfil F passaram com 1+1 CAPS por 10 s por biblioteca. Cada um concluiu 20 chamadas, com áudio bidirecional e zero sessões após a drenagem. O processo real manteve Reference `d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d` ou Optimized `0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b` do início ao fim. SHA-256 dos relatórios dos canários `3b80de81cca6b79d7b93775aa000284a19b3d0463c6df52d3a4d3857a55d4cf9` (Standard RC.2) e `212644e8b9f5ad9c36a07cd309115ebb2cab973df0060bd6b09622b102fb43b3` (Luminor RC.2). O controle Standard RC.2 iniciou 14+14 CAPS/300 s em `/var/tmp/lf.K2yYJL2n/luminor-p7-native.sfZ8GjSc/1-individual`.

| Braço | CAPS | Janela | Concluídas | Pico NG amostrado | CPU do slice | Pico de memória | SIP interno p50 / p95 / p99 | Situação |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Standard RC.2 | 14+14 | 300 s | 8.400 | 105 | 193,942 s | 992.591.872 B | 1,328 / 2,956 / 6,494 ms | FAIL no gate de p99 interno |
| Luminor RC.2 | 14+14 | 300 s | 8.400 | 104 | 179,370 s | 976.543.744 B | 1,239 / 2,649 / 4,830 ms | PASS exploratório |
| Standard RC.2, repetição | 14+14 | 300 s | 8.400 | 102 | 165,098 s | 981.860.352 B | 1,161 / 2,175 / 3,875 ms | PASS exploratório |
| Luminor RC.2, repetição | 14+14 ofertados | 300 s | 8.397 | — | — | — | — | FAIL no encerramento SIP e na mídia |

O Standard RC.2 reconciliou 42.000 marcos CDR, 42.000 mensagens Ladder e 3.360.000 pacotes de mídia, com tons em 40 janelas, zero descartes e zero sessões residuais. O p99 interno foi 6,398 ms no Bridge e 6,494 ms em transcoding. Entre 20:15:20Z e 20:17:32Z houve 10,5% de steal nas duas vCPUs do SBC, iowait de 27,3% na CPU 2 e 15,6% de execução na CPU 3. O SHA-256 do `result.json` é `be817d76d430483f88076d5577a45860c12f1154c062756868e5ed77b936aaf2` e o do `state/media-process.json` é `96440cfbbe50a071f4c45bd840596b379af8a7ef0f8002ed751bd2fde0f46dfd`.

O Luminor RC.2 passou no mesmo degrau e com o mesmo poller. O p99 interno foi 4,808 ms no Bridge e 4,960 ms em transcoding, com apenas 0,040 ms de margem para o gate nessa classe. Reconciliou 42.000 marcos CDR, 42.000 mensagens Ladder e 3.360.000 pacotes de mídia, sem descartes ou resíduos. Entre 20:24:02Z e 20:26:13Z houve 10,0–10,1% de steal nas vCPUs do SBC, iowait de 28,2% na CPU 2 e 16,5% de execução na CPU 3. O `result.json` em `/var/tmp/lf.9MCMhgzw/luminor-p7-native.yg8AQWLM/1-individual` tem SHA-256 `dee9c9af536766c8d79bc103efd1c9e15e669f935f1de91aad831439f4638ea0`. O mapeamento `state/media-process.json` tem SHA-256 `f3870430f930415e20154c2c6078779bad8636a6b8ab00f81b8866d372c36216`. Os PCAPs da auditoria são `c56fd048a3dc8037ea2c3628e1f53a4be06a00e351426c896508a6dc0d313959` (SIP/RTP) e `e9e6ee96c27e7e0d91d1066fd357c4e4dfac94578c2e9676ff36d5b6a3b63e2b` (NG).

O slice do Luminor consumiu 7,51% menos CPU e teve 1,62% menos pico de memória que o primeiro Standard RC.2. A CPU por chamada foi 21,354 ms no Luminor e 23,088 ms no Standard. Como a rodada do Standard reprovou no gate de latência, os deltas servem como sinal inicial. A repetição do Standard na ordem inversa começou em `/var/tmp/lf.VF5k9eB1/luminor-p7-native.4ccvdtAp/1-individual`.

O Standard repetido passou com p99 de 3,963 ms no Bridge e 3,796 ms em transcoding. As duas classes concluíram 8.400 chamadas com mídia íntegra, CDR reconciliado e zero resíduos. O Luminor anterior usou 8,64% mais CPU que este Standard aprovado. Na repetição do Standard, o steal observado entre 20:32:08Z e 20:34:34Z foi de 3,7–3,8% nas vCPUs do SBC, contra 10,0–10,5% nos intervalos do primeiro par. A variação do ambiente e do custo do controle supera a economia observada inicialmente. `result.json` SHA-256 `600ab77a7a81523aa46f083b49489ab098350f27f2e22a34726a67f43f9e82b0`; as capturas auditadas têm hashes `3964b681d0dfa79c23a4bc7aad8f9bb6aa34a49d06db2b40893e95bd51994111` e `1c8b5e63794f84f2ebae546d92fd50aeb354034de029d304aaefdd1e94dfae7b`. A repetição do Luminor iniciou em `/var/tmp/lf.JpamTISq/luminor-p7-native.QssUPiIX/1-individual`.

A repetição do Luminor estabeleceu as 8.400 chamadas. Três originadores, dois Bridge e um transcoding, receberam SIP 408 em vez de 200 ao BYE. O PCAP mostrou cinco envios de BYE por diálogo em cerca de 5 s. O SIPp registrou 28 retransmissões somadas nas quatro pernas e faltaram 189 pacotes na recepção Bridge do originador e 97 na recepção transcodificada do originador. O ensaio reprovou no encerramento e na mídia, com tons amostrais corretos e zero descartes do kernel. Na amostra final, o steal do SBC foi 3,3%, próximo do intervalo da repetição Standard. O executor encerrou antes de produzir `result.json` completo. Foram preservados o `sbc.log` SHA-256 `110b404cfcf9057b1cc71856cf11e7b7c67dd5c176501d49eadcaf51f6a5d0b2` e o `generator/summary.json` SHA-256 `9744a62b63e24a87691c0a53484f9ab5644b042f024df32867b152f5982c2f42`. A falha alcançou Bridge e transcoding. A causa do desvio na sinalização permanece pendente.

O Standard RC.2 foi a referência aprovada na última janela de 28 CAPS. O Luminor RC.2 fica como candidata experimental, com uma janela aprovada e uma reprovada. A campanha mostrou equivalência de oferta no primeiro ensaio Luminor e sinal inicial de economia, com resultados posteriores insuficientes para validar vantagem ou capacidade sustentada. A progressão em CAPS e o soak da candidata ficam suspensos pelo gate de repetição e pela qualificação pendente da bancada. O filesystem da Hostinger fechou a última rodada com 9,5 GiB livres e 95% de ocupação, com as capturas preservadas.

| Métrica nas rodadas aprovadas RC.2 a 28 CAPS | Standard na repetição | Luminor na primeira janela |
| --- | ---: | ---: |
| SIP INVITE→200 Bridge p50 / p95 / p99 | 1,973 / 3,833 / 7,330 ms | 2,144 / 4,375 / 8,462 ms |
| SIP INVITE→200 Standard ou Luminor p50 / p95 / p99 | 1,661 / 3,216 / 6,111 ms | 1,815 / 3,971 / 7,833 ms |
| RTP Bridge ida p50 / p95 / p99 | 0,032 / 0,277 / 1,521 ms | 0,037 / 0,227 / 0,492 ms |
| RTP Bridge volta p50 / p95 / p99 | 0,034 / 0,334 / 1,418 ms | 0,035 / 0,219 / 0,469 ms |
| Bridge jitter p99 por fluxo, maior valor ingressos / egressos | 8,419 / 8,608 ms | 5,290 / 5,295 ms |
| Transcoding jitter p99 por fluxo, maior valor ingressos / egressos | 8,366 / 6,135 ms | 4,549 / 1,436 ms |

Foram pareados 42.001 pacotes Bridge no Standard e 42.000 no Luminor. Os recortes de fluxos completos tiveram zero sequência faltante e zero duplicata em ambos os casos. O Standard registrou uma reordenação na saída transcodificada em direção ao receptor. A amostra indica latência RTP e jitter menores no primeiro Luminor e estabelecimento SIP mais lento. As condições de steal entre essas janelas diferiram. [Auditoria suplementar RC.2](hostinger-rc2-28-capture-audit.json)

### AWS Lightsail

| Cenário | Referência de concorrência | Limite e ponto de partida |
| --- | --- | --- |
| Bridge PCMA | B legado c625 a 10 CAPS por 60 s, RTP amostral. B nativo Userspace c125 a 25 CAPS por 60 s com p99 interno de 4,490 ms | c750 degradou no legado. c137/28 excedeu 5 ms no nativo. |
| Pass-through PCMU | B legado c50 a 10 CAPS por 60 s | c500/1.800 s falhou. Coortes nativas acima do gate interno de 5 ms são C para qualidade. |
| Pass-through G.729 | B legado c500 a 10 CAPS por 60 s | c500/1.800 s degradou. Coorte nativa c150/4 s preservou mídia e excedeu a meta de p99. |
| Standard PCMA ↔ G.729 | B legado c100 a 10 CAPS por 60 s, uma rodada PASS entre casos degradados | Os perfis nativos ampliados precisam comprovar a mesma qualidade com administração e observabilidade. |
| Luminor PCMA ↔ G.729 | B legado c100 a 10 CAPS por 60 s, uma rodada PASS entre casos degradados | No ABBA local c10 a 2 CAPS por 60 s, mídia passou e o p99 interno ficou acima de 5 ms em parte das rodadas. |

A Lightsail é laboratório funcional. A fila exclusiva respondeu livre no preflight. Tinha 2 vCPUs, 939 MiB de RAM total e cerca de 2,1 GB livres em disco. O executor Perfil F pede pelo menos 6 GiB de RAM para carga ampliada. A telemetria histórica de créditos foi negada, e não há comprovação atual de créditos neste checkpoint. Sem infraestrutura adicional, a prova completa e sua capacidade nesse servidor continuam pendentes.

As âncoras da Lightsail registram Intel Xeon Platinum 8259CL, kernel `6.12.116+deb13-cloud-amd64`, CPU 0 para o SBC e CPU 1 para a geração. A topologia permanece restrita ao diagnóstico funcional nas condições atuais.

Em 27/12/2026, a fila exclusiva concedeu a trava para a consulta. O host tinha 2 vCPUs, 939 MiB totais, 639 MiB disponíveis e 2.155.372 KiB livres em disco. A chamada `lightsail:GetInstanceMetricData` para `BurstCapacityPercentage` foi negada pelo papel da instância. A série de créditos permanece indisponível. [Preflight](../EXECUTION_STATE.json)

O inventário sob a trava da Lightsail encontrou o pacote de desempenho `6dd96809…`, com launcher `15e47d3a…`. A árvore instalada desse pacote carece dos binários administrativos, do Console, do Node Agent e do runtime combinado usados no Perfil F. O disco estava a 95% de ocupação, com 2,1 GiB livres, e a RAM disponível era de 631 MiB. A instância Alpha e as evidências retidas continuam no mesmo volume.

Em 28/12/2026 às 02:34 UTC, a fila exclusiva estava livre. A leitura sem carga confirmou duas vCPUs, 639,31 MiB de RAM disponível e 2.155.372 KiB livres, com o disco a 95% de uso. O papel da instância continuou sem acesso a `lightsail:GetInstanceMetricData` para `BurstCapacityPercentage`. A bancada segue disponível para o escopo funcional. [Preflight](../EXECUTION_STATE.json)

### Tracefs no segundo recorte RTP

Em 28/12, o Ryzen Docker executou Bridge completo 4×1, c752 por 90 s, com SIPp 3.7.9, kernel WSL2 6.6.87.2 e oito shards. Os dois braços completaram 1.704 chamadas a 10 CAPS, com 753 a 754 simultâneas e zero sessões NG após a drenagem. Cada replay independente aprovou SIP/NG, origens CDR por Call-ID, continuidade por cabeçalho e três recortes de payload. Os manifestos registram as mesmas imagens, fontes, binários, bibliotecas mapeadas pelos quatro daemons e topologia. A configuração OpenSIPS usou diretório temporário e semente CDR próprios de cada rodada. A intervenção experimental habilitou tracefs com ocupação das vCPUs 16, 18, 20 e 22 por seis segundos em torno do segundo recorte.

| Braço | CPU SBC (s) | CPU RTPengine (s) | CPU SBC por pacote (µs) | RSS de pico (MiB) | SIP p99 (ms) | RTP p99 ida/volta nos recortes 1, 2 e 3 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Controle `12042963ad` | 106,49 | 100,83 | 15,91 | 451,41 | 24,586 | 2,602/3,083 · 0,506/0,520 · 0,652/0,637 |
| Tracefs `35d18f86be` | 112,75 | 106,42 | 16,84 | 450,55 | 23,775 | 4,219/4,717 · 0,821/0,798 · 1,073/0,824 |

O executor aprovou os dois braços. O SIPp usou 35,893% e 38,452% das quatro vCPUs reservadas ao gerador. O segundo recorte registrou zero perdas estimadas e zero descartes de captura nos dois braços, com jitter máximo por fluxo de 12,152 e 10,740 ms. A diferença de CPU por pacote foi de +5,87%. É uma observação de uma única ordem sob carga variável. A maior diferença de p99 ocorreu no primeiro recorte, fora do trace. A configuração instrumentada continua fora do comparador de capacidade.

O auditor confirmou o PCAP exato e a cobertura das duas guardas com 1.053.571 eventos e incerteza de até 0,603 ms nos limites do recorte. As maiores esperas prontas dos pollers das portas NG 22250–22253 foram 0,283, 0,230, 0,197 e 0,709 ms. A última ocupou a vCPU 22 com OpenSIPS escalonado, incluindo 0,070 ms de softirq pareada. O trace mede o escalonamento no guest. O estado de execução física das vCPUs e a identidade de tarefas fora do conjunto rastreado seguem indeterminados.

| Rodada e recorte | NG | Quadros de egresso | Pausa (ms) | Até o primeiro ingresso (ms) | Ingressos pareados | Drenagem após retomada (ms) |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| Sonda OpenSIPS anterior `7443c5b9f6`, 2 | 22251 | 76483–78079 | 18,617 | 13,072 | 193 | 4,005 |
| Sonda OpenSIPS anterior `7443c5b9f6`, 2 | 22252 | 77133–78401 | 8,200 | 0,502 | 237 | 4,533 |
| Controle `12042963ad`, 1 | 22251 | 151690–153293 | 15,620 | 12,131 | 179 | 2,261 |
| Braço tracefs `35d18f86be`, 1 | 22252 | 147736–149659 | 13,838 | 7,647 | 256 | 7,895 |
| Braço tracefs `35d18f86be`, 3 | 22250 | 228087–229047 | 8,563 | 5,520 | 98 | 2,751 |

O localizador procurou lacunas de egresso acima de 5 ms com ingresso observado. O filtro diagnóstico de 25 ingressos selecionou seis lacunas no segundo recorte de `7443c5b9f6` e nenhuma no segundo recorte dos dois novos braços. O replay vinculou as sequências e os bytes dos pacotes listados à drenagem e observou egresso simultâneo nas outras instâncias. A ausência de uma pausa comparável na fatia instrumentada deixa a causa em aberto. A pausa histórica de 8,200 ms é a melhor âncora deste conjunto para investigar o caminho local, pois houve ingresso observado desde os primeiros 0,502 ms.

Use `-SchedDiagnostic -SchedCpuOccupancy -SchedRtpSample 2` no launcher da branch experimental e `audit_bridge_engine_sched.py DIRETÓRIO/bridge --rtp-sample 2` para conferir a cobertura. No localizador, use `audit_bridge_pause_drain.py DIRETÓRIO/bridge/result.json 2 --locate`. Confirme uma lacuna com o mesmo auditor, trocando `--locate` pela porta NG e pelos dois quadros. Os braços foram executados sobre `f151d544` com a versão local do seletor. Os hashes das fontes medidas estão em `launch-profile.json`. Após a execução, a CLI passou a rejeitar antecipadamente durações incompatíveis com guardas e margens. Os diretórios, rótulos e hashes constam em [estado de execução](../EXECUTION_STATE.json).

O ELF selado tem SHA-256 `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8`, igual ao executável registrado na NG 22252. `readelf --wide --syms` e `objdump -d --disassemble=FUNÇÃO` confirmaram chamadas a `recvmsg@plt` em `__ip_recvfrom_ts.lto_priv.0` e a `sendmsg@plt` em `__ip_sendmsg.lto_priv.0`. A inspeção qualifica o alvo do próximo canário. A sonda ainda precisa provar o vínculo dos datagramas observados com os dois pontos durante chamadas Bridge.

### Canário da fila UDP por pacote

No Ryzen, o Debian 13 WSL executou um daemon RTPengine do runtime selado `702e6f7f…` em namespaces privados, com uma sessão NG e duas pernas PCMA sintéticas. Cada braço encaminhou 36 pacotes por direção em três fases. O canário confirmou os 144 saltos RTP no PCAP, integridade dos bytes, zero descartes, DELETE, inventário NG vazio e encerramento dos processos. A seleção da carga principal continua vinculada ao SBC completo.

A fase intermediária confirmou `SIGSTOP` no daemon, enfileirou 12 quadros por direção, esperou pelo menos 15 ms e retomou o processo. A sonda vinculou cada entrada e saída no PCAP a um retorno de `recvmsg` e a um `sendmsg`. A diferença entre os relógios variou 111 ns na ordem direta. O limite conservador da auditoria entre relógios é de 200 µs. O intervalo de recepção a envio usa só o relógio monotônico.

| Ordem | Retenção induzida com sonda (ms) | Ingresso até retorno de recvmsg na pausa (ms) | Maior recvmsg a sendmsg na pausa (ms) | Máximo ingresso a egresso nas fases livres, controle/sonda (ms) |
| --- | ---: | --- | ---: | --- |
| Controle → sonda | 15,085 | 15,629–16,572 | 0,046 | 0,399 / 0,700 |
| Sonda → controle | 15,116 | 15,788–17,125 | 0,065 | 0,331 / 1,059 |

O canário distinguiu a espera anterior ao retorno de recepção nas duas pernas e em ambas as ordens. A sonda inclui escrita síncrona, formatação, cópia e consulta ao socket antes de devolver o controle ao RTPengine. O custo integra o intervalo medido após `recvmsg`. O controle mede ingresso a egresso e deixa indeterminado o custo isolado da sonda por estágio. O PCAP marca o ingresso observado na interface. A entrada real na fila do socket e a espera do poller antes de ser escalonado requerem sondas próprias. Os TIDs do canário pertencem ao namespace local.

O executor exige a auditoria completa antes de aprovar a fase, inclusive rejeição de TSV incompleto e contraste temporal no controle. Uma preparação inicial gerou artefatos válidos e terminou com erro de fim de linha no wrapper local. Uma tentativa intermediária falhou ao ler o novo formato de retorno do parser no controle. As duas ordens desta tabela foram reexecutadas com o executor corrigido. A sonda compilou com `-Wall -Wextra -Werror` e passou no canário com UBSan. A suíte aprovou 11 testes do auditor e dois testes da fixture RTP existente. A [reprodução](https://github.com/rafaelvalquer/Luminor_SBC/blob/9373d167d8014d1776df3d0b1021a258da78867b/research/performance-lab-v3/candidate/README.md#canário-de-recepção-e-envio-udp) usa a revisão experimental `9373d167`. [Evidências e hashes](../EXECUTION_STATE.json)

### Buffer RTP em memória no canário UDP

No Ryzen com Debian 13 WSL, a revisão `d630941f` acrescentou um modo com `memfd` pré-alocado de 8.192 slots, que dispensa a formatação e a escrita síncrona por evento. Cada evento binário acrescenta a porta local à identidade do pacote. Cada slot recebe uma reserva atômica própria. O arquivo é exportado quando o daemon encerra. O PCAP e o auditor verificam as pernas, o payload, a ordem, os slots publicados e a integridade da captura.

Na campanha final, os três braços foram repetidos em ordem inversa. Cada braço entregou 936 pacotes por direção no RTPengine e 3.744 saltos no PCAP. Os dois braços em memória publicaram 3.744 eventos válidos cada, com sinal de perda igual a zero. A tabela mede apenas a série final de 900 pacotes por direção. A CPU é a do processo inteiro na janela observada pelo executor.

| Ordem | Controle sem sonda, CPU (ms) | TSV síncrono, CPU (ms) | Buffer em memória, CPU (ms) | Maior p99 RTP da série, controle / TSV / memória (ms) |
| --- | ---: | ---: | ---: | --- |
| Controle → TSV → memória | 28,058 | 42,759 | 31,787 | 0,630 / 0,429 / 0,260 |
| Memória → TSV → controle | 27,711 | 39,803 | 36,058 | 0,106 / 0,510 / 0,491 |

O buffer reduziu a CPU observada em 25,7% e 9,4% em relação ao TSV síncrono gravado em tmpfs. Em relação ao controle sem sonda, usou 13,3% e 30,1% a mais. O p99 variou entre ordens. As séries duraram de 64,8 a 78,6 ms. A medição é diagnóstica e a dispersão impede atribuir um custo estável por pacote ou transferir o percentual ao SBC completo.

Em controle negativo separado, o daemon encaminhou 8.544 saltos sem perda no PCAP. O buffer atingiu 8.192 slots, a primeira reserva excedente acionou o sinal de perda e o auditor devolveu código 1. O campo `overflow` indica se o buffer perdeu algum evento. A compilação com UBSan aprovou o braço em memória. Passaram 17 testes do auditor e dois da fixture PCMA.

A primeira tentativa de medir CPU foi interrompida pela ausência do wrapper do relógio de processo no Python. O executor passou a usar a função POSIX da libc. Uma campanha intermediária foi excluída após 10 descartes do tcpdump no braço em memória. Os dois sentidos da tabela usam buffer de captura de 32 MiB e zero descartes. As campanhas e os negativos estão em [estado de execução](../EXECUTION_STATE.json). O [procedimento](https://github.com/rafaelvalquer/Luminor_SBC/blob/d630941f76d5cd8b0fecacaa37db07d78cbd159d/research/performance-lab-v3/candidate/README.md#canário-de-recepção-e-envio-udp) usa a sonda apenas no canário.

O ELF do runtime confirma importações de `bind`, `close` e `fcntl`. Esses pontos permitem qualificar um registro de porta por geração do descritor para retirar `getsockname` do caminho por pacote. O canário deve cobrir reoferta, DELETE, reuso do descritor e duplicação antes de levar o coletor à configuração P4.

### Portas RTP por geração do descritor

O modo experimental `--track-bound-ports` lê a porta efetiva após `bind`, associa a porta a uma geração e invalida a associação ao observar `close`, `dup2` ou `dup3`. O caminho por pacote consulta o mapa e recorre à consulta de referência quando falta associação. Mudanças concorrentes no mesmo descritor invalidam a associação. O auditor conserva o gate por porta e payload no PCAP.

A fixture em loopback passou com 78 eventos e portas exatas nos dois modos. Ela cobre reúso do mesmo número entre duas portas rastreadas, reúso fora da faixa, `bind` recusado, `dup3` substituindo o destino e `dup2` restaurando o socket por um alias de `F_DUPFD_CLOEXEC`. No controle negativo, `SYS_close` seguido de `F_DUPFD_CLOEXEC` reutilizou um descritor sem passar pelos hooks. A consulta de referência passou. A fixture rastreada foi reprovada ao registrar as sequências 190 e 191 na porta antiga 30040. Esse limite bloqueia a promoção até qualificar o fechamento efetivo da mídia no runtime sob ensaio.

| Ordem | Controle, CPU (ms) | Memfd com consulta por pacote, CPU (ms) | Memfd com portas rastreadas, CPU (ms) | Maior p99 RTP, controle / consulta / registro (ms) |
| --- | ---: | ---: | ---: | --- |
| Controle → consulta → registro | 24,324 | 39,826 | 24,759 | 0,120 / 0,309 / 0,242 |
| Registro → consulta → controle | 24,706 | 27,086 | 25,469 | 0,280 / 0,544 / 0,176 |

Os seis braços entregaram 936 pacotes por direção e 3.744 saltos no PCAP, com zero descartes. A série de CPU teve 900 pacotes por direção. Nas duas ordens, o modo de portas registradas usou 1,8% e 3,1% a mais de CPU que o controle. A diferença entre braços com consulta indica variabilidade nas janelas curtas. Um ensaio separado contou 3.744 chamadas da biblioteca a `getsockname` no modo de consulta e seis no modo rastreado. O UBSan passou. A contagem com o wrapper dedicado fica fora da tabela de CPU.

A prova é do canário NG/PCMA no Debian 13 WSL. A capacidade do SBC completo continua vinculada aos ensaios anteriores. A revisão `8ac34dfb` preserva o modo de referência e mantém o registro de portas como opção. [Reprodução](https://github.com/rafaelvalquer/Luminor_SBC/blob/8ac34dfb9a2f333506422af6015895fb05966c7a/research/performance-lab-v3/candidate/README.md#canário-de-recepção-e-envio-udp) · [Artefatos](../EXECUTION_STATE.json)

No ELF selado, `close_socket` chama `close@plt`. O strace 6.13 com pilhas vinculou ambas as portas RTP da sessão NG aos seus inodes desde `bind` até `close`. As duas aberturas passaram por `open_socket` e pelo wrapper `bind`. Os dois fechamentos passaram por `release_closed_sockets`, `close_socket` e pelo wrapper `close` da sonda. A rodada rastreada aprovou o PCAP sem descartes, os bytes nas duas pernas e o DELETE. Essa prova cobre uma sessão descartável. Reoferta e reciclagem dos descritores em carga continuam pendentes. Os rastreios locais estão vinculados no [estado de execução](../EXECUTION_STATE.json).

### Reoferta e reciclagem no RTPengine selado

O canário Debian 13 WSL da revisão `e6a18bed` criou seis sessões NG em série. Na reoferta da primeira sessão, o endereço remoto de uma perna mudou e o `QUERY` manteve a geração NG, os dois FDs e seus inodes. Depois de cada DELETE o executor verificou o inventário NG vazio e a liberação dos sockets antes de criar a próxima sessão. Em cada braço, dez reciclagens usaram novamente um número de FD com inode e porta novos.

Referência por consulta, cache de portas, cache com strace e cache com calibração de TIDs passaram. Cada braço teve sete fases e 168 pacotes RTP encaminhados, com 336 saltos no PCAP e 336 eventos no buffer, sem descartes. O auditor compara tempo e ordem de quadro entre fases e exige que cada evento tenha a porta e o FD da geração correspondente. Um controle negativo offline recuou os timestamps depois da reoferta preservando a ordem dos registros e o offset dos relógios. A auditoria reforçada rejeitou a captura alterada e voltou a aprovar os artefatos originais.

O replay do strace comprovou 12 sockets de mídia pelos inodes, as dez reciclagens e as sete janelas PCAP inteiramente entre o `bind` e o `close` correspondentes. Ele verifica as pilhas da sonda e rejeita operações de fechamento ou duplicação incompatíveis nos TIDs observados. O braço TID usou um namespace de montagem privado e calibrou via `sched_switch` antes da primeira sessão. Todos os eventos de mídia vieram do TID local 16, mapeado para o TID 82184 no guest daquela rodada. O roster permaneceu estável durante o canário. Os 33 testes de auditoria e dois da fixture PCMA passaram. [Artefatos](../EXECUTION_STATE.json) · [Reprodução](https://github.com/rafaelvalquer/Luminor_SBC/blob/e6a18bedb0fcee01ffc57fce344256ed77bafc4d/research/performance-lab-v3/candidate/README.md#canário-de-recepção-e-envio-udp)

#### Dimensionamento da coleta no Bridge completo

O replay do primeiro PCAP arquivado para NG 22252 contou os datagramas RTP pela faixa de portas do daemon e pelo IP de mídia `192.168.56.20`. Dentro dos 1,2 s úteis, os pacotes tinham 172 bytes, PT 8 e cabeçalho RTP fixo. A contagem integral inclui as guardas da captura.

| Rodada Ryzen | Porta RTP inicial–final | Eventos úteis | Eventos no PCAP integral |
| --- | --- | ---: | ---: |
| c32/30 s `13da1aca27` | 32080–32119 | 1.924 | 3.144 |
| c752/90 s `35d18f86be` | 33880–34819 | 45.139 | 73.496 |

O buffer atual de 8.192 slots cobre o volume observado no recorte c32. A coleta em c752 exige capacidade maior e uma janela delimitada no mesmo relógio da gravação e do PCAP. A contagem arquivada serve para dimensionamento. A sonda ainda precisa aceitar o endereço e a faixa P4, ser carregada apenas no processo NG 22252 e passar no canário completo antes de medir c752.

### Fila UDP da NG 22252 no Bridge completo c32

Em 28/12, o Ryzen Docker executou Bridge 4×1 c32 por 30 s a 10 CAPS. O controle usou tracefs com ocupação do guest no primeiro recorte RTP. O segundo braço acrescentou a sonda por pacote apenas no daemon NG 22252, fixado na vCPU 20, nas portas RTP 32080–32119. Ambos observaram até 33 chamadas simultâneas, completaram 384 chamadas e drenaram todos os diálogos. Os replays independentes aprovaram SIP/NG, CDR por origem, continuidade de RTP e os três recortes de payload. Os braços continuam excluídos da comparação de capacidade.

| Braço | CPU SBC (s) | CPU RTPengine (s) | Pico RSS (MiB) | SIP p99 (ms) | Primeiro RTP p99 ida/volta (ms) |
| --- | ---: | ---: | ---: | ---: | --- |
| Controle `40df04abf3` | 4,56 | 2,40 | 391,06 | 5,626 | 0,156 / 0,177 |
| Sonda UDP `4aeedceb95` | 4,64 | 2,53 | 389,54 | 4,332 | 0,215 / 0,394 |

O maior p99 RTP do controle foi 4,981 ms no segundo recorte. O máximo do braço UDP foi 1,828 ms no primeiro recorte. O jitter máximo observado foi 7,145 ms e 6,864 ms, respectivamente. A CPU do SBC por pacote ficou em 49,18 e 50,00 µs. Uma única ordem e a dispersão entre recortes tornam inconclusivo o custo da sonda.

A sonda ocupou 2.712 de 8.192 slots durante 1,7 s, sem saturação. O PCAP tinha 12.499 quadros e zero descartes. O auditor conciliou 941 ingressos com recepção e 941 egressos com envio no interior da janela. A borda de 10 ms tem contagem separada. Entre os eventos conciliados, 608 pacotes tiveram vínculo inequívoco de ponta a ponta. O roster do tracefs ligou o TID local 106 ao TID 5524 do guest.

| Estágio na NG 22252 | Pacotes | p50 | p99 | Máximo |
| --- | ---: | ---: | ---: | ---: |
| Ingresso PCAP até retorno de recvmsg | 941 | 80,671 µs | 1,424 ms | 1,785 ms |
| recvmsg | 941 | 1,784 µs | 6,542 µs | 28,816 µs |
| Retorno de recvmsg até entrada de sendmsg | 608 | 2,965 µs | 16,572 µs | 21,923 µs |
| Entrada de sendmsg até egresso PCAP | 941 | 4,315 µs | 16,395 µs | 31,165 µs |

Os cinco maiores atrasos de recepção entre os pacotes vinculados de ponta a ponta se sobrepuseram à mesma espera pronta de 1,720 ms da NG 22252. O quadro 5747, RTP sequência 53 na porta 32112, teve 1,785 ms até o retorno de recvmsg. A sobreposição estimada foi de 1,685 ms, com limite inferior conservador de 1,082 ms usando a incerteza de 0,6024 ms. O recvmsg começou 99,208 µs após o despacho. Um TID fora do roster ocupou a vCPU no guest durante a espera. A identidade dessa tarefa e a execução no host físico permanecem indeterminadas. A evidência localiza a maior parte do intervalo antes de recvmsg nesse recorte.

A revisão `190bb183` acrescenta a auditoria por pacote, o cruzamento com tracefs e a exclusão explícita das rodadas instrumentadas. Depois da rodada, a exportação passou a rejeitar cabeçalho inválido, saturação e slots sem publicação. O gate passou com o buffer real e rejeitou as três corrupções sintéticas. Passaram 42 testes do laboratório RTP e 15 do comparador Docker. [Reprodução](https://github.com/rafaelvalquer/Luminor_SBC/blob/190bb1834b3240fc38d6fb8dc4fd1bd5a161a6ac/research/performance-lab-v3/candidate/README.md) · [Artefatos e hashes](../EXECUTION_STATE.json)

O replay offline na revisão `f1874d9f` executou `native-rtp/audit_p4_udp_stage.py` sobre o diretório `bridge` do arquivo `bridge-c32-w30-i4-20261228-142144-4aeedceb95`. A saída JSON foi idêntica após leitura ao resultado arquivado, com 12.499 quadros, 2.712 slots publicados, 608 trajetos completos e zero saturação dos 8.192 slots. Em seguida, `native-rtp/audit_p4_udp_wait.py` recebeu o JSON regenerado e o relatório tracefs `142144-4aeedceb95.sched.json`. O resultado coincidiu com a correlação arquivada, com exceção do hash de entrada do JSON UDP, cuja serialização foi regenerada. O replay prova compatibilidade do auditor com a coleta anterior. O canário do buffer de 131.072 slots ainda requer execução ao vivo. [Hashes](../EXECUTION_STATE.json)

### Buffer ampliado no RTPengine selado

No Ryzen, em Debian WSL2 `6.6.87.2-microsoft-standard-WSL2`, o canário isolou rede e processos. Usou o RTPengine selado de referência, um worker, sockets em espaço de usuário, NG 22252 e portas RTP 32080–32119. O código da sonda e o alocador são da revisão `f1874d9f`. Foram encaminhados 2.200 quadros PCMA em cada direção. O PCAP teve 8.800 saltos de mídia e zero descartes de kernel. O auditor verificou 8.800 slots publicados, incluindo slots acima do limite padrão de 8.192, e confirmou os payloads e as portas em recepção e envio. O DELETE drenou o inventário NG e a exportação ocorreu após a saída limpa do daemon. A rodada qualifica o buffer durante tráfego real em um daemon isolado. Não mede capacidade do SBC completo.

O diretório em `isolated_rtpengine_canary` contém o script do canário, PCAP, logs, JSON, buffer comprimido e manifesto. Para reproduzir na revisão `f1874d9f`, compile `native-rtp/bridge_udp_stage.c` com o comando do [canário UDP](../candidate/README.md#canário-de-recepção-e-envio-udp). Em um Debian de laboratório, inicie um namespace privado com `unshare --net --pid --fork --mount-proc --kill-child`, habilite `lo` e atribua `192.168.56.20/32` à interface dentro dele. Na raiz da revisão, execute `python3 -B p4-sealed-runtime-canary.py DIRETÓRIO_VAZIO RUNTIME_SELADO SONDA_SO` com o script arquivado e caminhos absolutos. [Artefatos e hashes](../EXECUTION_STATE.json)

## Condições para comparar topologias no SBC completo

O canário P4 de transcoding 2×2 reprovou 10 de 232 verificações tonais em cada versão, Standard e Luminor. As reprovações ocorreram a 800 ou 1.040 Hz no egresso G.729. O diagnóstico reproduziu as reprovações a partir de codificação e decodificação offline, com payload idêntico nas duas variantes para o estímulo testado. A auditoria atual reconferiu os hashes do diagnóstico cruzado `09bdcad8…` e da variação de nível `531aceff…`. A causa fica localizada na cadeia de codec com essa fixture. O perfil segue bloqueado para carga até passar a validação de áudio. [Diagnóstico 2×2](https://github.com/rafaelvalquer/Luminor_SBC/blob/0ed15baa87c2cd9cf5b7801e6e64bc49f71e0215/research/performance-lab-v3/candidate/README.md#can%C3%A1rio-funcional-rc2-em-22)

O Perfil F atual inicia um daemon de mídia e consulta um destino NG. P4 precisa preservar a associação do diálogo ao set, sondar cada socket NG, atribuir CPU e RSS por daemon, reconciliar sessões dos conjuntos com a listagem da CLI e identificar a saúde de cada unidade. O canário deve provar que uma sessão em um set aparece uma única vez no inventário e que a remoção e as métricas do outro set continuam corretas durante falha e recuperação. A prova de áudio G.729 precisa abranger a saída decodificada em cada direção e em cada daemon.

A auditoria do contrato encontrou a porta 2223 fixa em `internal/media/ng.go` e uma lista plana de sessões na CLI, Management API e Node Agent. O diagnóstico em `internal/system/transcoding.go` já distingue unidade e sonda NG dos dois motores RC.2. A configuração de sets e portas está em `installer/rtpengine_rc2.py` e no `bridge_config.py` do laboratório P4. O teste de inventário administrativo precisa consumir o mesmo mapa confiável de set, unidade e porta que o roteador, conservar o estado por daemon e distinguir endpoint indisponível de inventário vazio. O perfil completo só pode declarar drenagem quando todos os endpoints esperados responderem com cobertura integral. O filtro e o parser da captura também precisam receber o mesmo conjunto de faixas RTP do perfil.

O CLI, o Node Agent e a Management API autenticada com PostgreSQL confirmaram o inventário nos três braços no Docker do Ryzen. Quatro diálogos distribuídos em 4, 2+2 e 1+1+1+1 drenaram a zero em cada set. A disponibilidade NG identificou o set suspenso e as métricas retornaram 503 até a recuperação. O canário integrado seguinte verificou Console real com quatro sessões, RTP PCMA nas duas direções e CDR com 16 marcos ativos e 36 finais por braço. Permanecem os gates de saúde de unidade e processo e a campanha de capacidade e estabilidade com esses serviços no mesmo orçamento. [Prova do inventário e do Console](P4-INVENTORY.md) [Regressões de perda de daemon](P4-BRIDGE-DUAL.md)

As rodadas de Perfil F usaram RTPengine em espaço de usuário com `--table=-1`. A prova P3 no Debian convidado confirmou encaminhamento em kernel no escopo funcional. A medição pareada de capacidade exige kernel e módulo compatíveis, gerador externo qualificado e contadores de IRQ e softirq. A recepção em lotes só entra em nova comparação quando houver rajadas mensuradas na mesma tupla RTP. O Fast Path por sessão depende dos gates de ciclo de vida. [Prova P3](P3-KERNEL-QEMU.md) · [Configuração experimental](../candidate/README.md)

Para o orçamento de quatro vCPUs do SBC, os braços previstos são 1×4, 2×2 e 4×1. Para oito vCPUs, compare 2×4 ao controle 1×8 e registre as outras distribuições no mesmo orçamento. PostgreSQL, gerador e captura de qualificação precisam ter recursos separados dos reservados ao SBC. Com as quatro vCPUs atuais da Hostinger, o Perfil F conserva 0–1 para o SBC, 2 para PostgreSQL e 3 para o gerador. O experimento de poller mede uma mudança nesse perfil de duas vCPUs. A campanha de concorrência monomodo exige sessões de duração suficiente, geração sustentada e o mesmo conjunto de serviços ativos nos dois braços.

O Perfil F de referência é a configuração de partida para a Hostinger. A seleção de topologia por modo e a adoção em produção dependem de comparação reproduzida com os gates de SIP, áudio e drenagem. Os 32 CAPS mistos por cinco minutos e os 4 CAPS mistos por 30 minutos são provas em janelas e taxas separadas.

### Contraprova do decoder G.729

O replay offline do PCAP Reference preservou as tuplas, os intervalos por fase, a ordem RTP, a continuidade de estado por SSRC e o gate tonal existente. Nas 116 verificações G.729, FFmpeg 7.1.5 reprovou 10. O decoder independente bcg729 1.1.1 reprovou 19 com o mesmo payload. Ambos reprovaram as mesmas nove janelas de 200 ms no egresso a 800 ou 1.040 Hz. Nenhuma verificação das trilhas G.729 de ingresso reprovou em qualquer decoder. A hipótese de falha exclusiva do FFmpeg fica descartada para essas nove janelas. O canário multi-instância continua bloqueado para carga. O resultado se limita à fixture tonal. A qualidade de voz permanece pendente. Foi preparada uma fala sintética original de 8,88 s em 8 kHz mono, com pico de entrada normalizado a −12 dBFS. O controle offline PCMA → bcg729 → FFmpeg confirmou 888 quadros G.729 de 10 ms, compatíveis com 444 pacotes de 20 ms, comprimento decodificado igual ao de entrada e zero amostras recortadas. A mesma fala foi codificada e decodificada offline em dois processos independentes pelas bibliotecas RC.2 Reference e Optimized. Os 888 quadros G.729 e todas as amostras PCM decodificadas coincidiram byte a byte. As duas variantes atingiram pico de −14,428 dBFS e zero recortes. A mídia de voz é uma prova complementar para o próximo canário, com o gate tonal preservado. O controle arquivado do encoder Reference foi reconferido. Os 1.500 quadros do fluxo de 800 Hz e os 1.600 de 1.040 Hz eram idênticos à codificação offline no mesmo offset. Nos dois fluxos, o replay offline repetiu os resultados do payload ao vivo em cada decoder. O pico PCM de entrada foi de 3.776 e 4.032 em int16. A evidência reduz a plausibilidade de clipping na entrada ou alteração do payload pelo encaminhamento como causa nessas trilhas. O par Reference/Optimized arquivado tem 16 trilhas idênticas, 5.800 quadros G.729 pareados no egresso e as mesmas dez falhas tonais por variante. A varredura offline cobriu seis níveis por frequência, com os encoders e os decoders nativos equivalentes nessas 12 condições. A 800 Hz, recorte e reprovações no decoder nativo apareceram tanto no nível original quanto na metade dele, enquanto 0,75 e 1,25 vezes o nível original passaram. A 1.040 Hz, o nível original reprovou enquanto os outros cinco níveis passaram. A resposta dependente de nível é não monotônica. Preserve o veredito tonal, compare a mesma fixture e os dois decodificadores em 1×4 e 2×2 e mantenha os níveis históricos para o gate. [Fixture, relatório e hashes](../EXECUTION_STATE.json) [API do decoder bcg729](https://raw.githubusercontent.com/BelledonneCommunications/bcg729/master/include/bcg729/decoder.h)

Reprodução offline na bancada Ryzen em `.work/rc2-replay-second-decoder.py` com a worktree `perf-v3-docker-rc2` na revisão `0ed15baa` e a evidência `E:/Luminor-SBC-evidence/rc2-p4-lifecycle-v2-reference.53ca0139`. O relatório `.work/rc2-replay-second-decoder-checked.json` tem SHA-256 `7603640bf8d104645f687c192a2cb01f1de987d8125584f7cd092a8bd311ca93`.

### Bridge 4×1 no Ryzen com o executor reproduzível

O canário de 32 chamadas simultâneas passou a 10 CAPS por 30 s, com 384 chamadas concluídas, PT 8, CDR e drenagem. O ensaio seguinte foi direto a c688/90 s a 10 CAPS. A revisão do executor foi `693e9f53be8051d4ba57d2fd047898a8160dd187`, com oito shards e as CPUs SBC 16, 18, 20 e 22. Os quatro daemons usaram um worker e um poller epoll cada, com afinidade por trunk, portas NG 22250–22253 e `--table=-1`. O gerador usou as CPUs 24, 26, 28 e 30.

O executor registrou 689,017 sessões em média, 1.640 estabelecimentos e encerramentos, 10,000 CAPS, 95,69 s de CPU dos processos SBC, 446,68 MiB de RSS de pico e gerador a 28,685% do orçamento. O SIP p99 do SIPp foi 23,170 ms. O p99 SIP monotônico de ingresso foi 7,113 ms na janela sustentada. Nos três recortes, os p99 RTP de ida e volta foram 3,220/4,152 ms, 0,534/0,421 ms e 1,648/1,282 ms. No primeiro recorte, os maiores jitters de ingresso e egresso foram 5,947 e 6,223 ms. O replay confirmou 22.566.402 registros RTP, 3.140 direções estáveis, zero perdas na janela válida e zero descartes de captura. O Console exibiu 690 sessões. O PostgreSQL confirmou 8.200 eventos e 8.200 marcos, com zero sessões NG residuais. O replay monotônico SIP/NG passou com 29.939 datagramas e 1.640 origens CDR conciliadas. O comparador qualificou o braço para pareamento e calculou 15,624 µs de CPU dos processos SBC por pacote NG.

Evidências em `E:/Luminor-SBC-evidence/bridge-c688-w90-i4-20261228-030029-f69e5c15b0`. SHA-256 do resultado `66e911f666cb60d886c093dde6525d462adaee0347117f2494fdcac4050c3537`, replay `2f73cc1a7ca41193829a2c13b784f66371244d2ee5af5be6fca03fae3841d59a` e qualificação `c0d066a20bce8d55bf9b354d170cca0d2845e4812de023de6de959d23d8b44d2`. Para comparar CPU e RSS, use o controle 1×4 em c688/90 s com a mesma revisão, imagens e perfil de captura.

O primeiro controle 1×4 em `693e9f53` concluiu 1.640 chamadas, manteve 689,039 sessões em média a 10 CAPS e drenou a zero após conciliar 8.200 eventos CDR. Consumiu 142,06 s de CPU do SBC e 345,36 MiB de RSS de pico. O terceiro recorte registrou p99 RTP de 5,976 ms na ida e 4,574 ms na volta, com zero descartes de captura. O executor classificou a rodada como `INVALID_MEASUREMENT`. O consumo é diagnóstico. Evidências em `E:/Luminor-SBC-evidence/bridge-c688-w90-i1-20261228-032156-37d377a202`, com SHA-256 do resultado `2985fb84eed94af2b5bb53ec76e41981fb360dfcc1c11882e3c0ae9492362269`.

O replay contínuo passou com 22.566.402 registros RTP e 3.138 direções estáveis. O replay monotônico aprovou 28.398 datagramas SIP/NG e as 1.640 origens CDR. O replay suplementar reprovou o terceiro recorte, que teve uma direção com p95 de 5,57 ms. O SHA-256 da auditoria é `3267e4d7d4bc60ca12fd958b11ce79180de4cc3869ab67376c61f24f9d332b26`. A repetição com a mesma configuração iniciou em `E:/Luminor-SBC-evidence/bridge-c688-w90-i1-20261228-033405-3016013e8c`.

A repetição do 1×4 manteve 689,011 sessões em média a 10 CAPS, completou as 1.640 chamadas, conciliou o CDR e drenou a zero. A CPU dos processos SBC foi de 139,15 s e o RSS de pico foi de 344,88 MiB. O maior p99 RTP por direção foi 1,545 ms. O primeiro recorte reprovou seis inversões, três na ida do shard 0 e três na ida do shard 5. Nos seis pares, o payload coincidiu e o registro do egresso apareceu depois do ingresso. Um recuo de 1,329 ms entre registros consecutivos do PCAP atravessou todos os pares. A captura SIP/NG registrou uma redução de offset de 1,333 ms em registros próximos, conciliados por trama com o coletor monotônico. A auditoria independente dá suporte à hipótese de recuo de relógio e a rodada continua fora do comparativo. SHA-256 do resultado `9067f4dc6b3466e59100232b2a875c233fc49d0d645660e21261632c64ec9d3f` e do diagnóstico `80e690982ffc8ea07f4b4d165a5b6bee78e0389fdbf49c382e3f024a1baab93d`.

O replay da repetição aprovou o vínculo SIP/NG monotônico e as 1.640 origens CDR. O replay contínuo RTP passou nos cabeçalhos e o suplementar voltou a reprovar o primeiro recorte. O SHA-256 da auditoria é `b900da12bd1c7fbee74a1e718dab37b6058e71fa3861de3e59a6f8406f2ef415`. A comparação de CPU permanece inconclusiva.

O 4×1 aprovou c720/90 s a 10 CAPS, 32 sessões nominais acima do seu c688/90 s, um avanço direto de 4,65% nessa duração. Manteve 721,017 sessões em média, concluiu 1.672 chamadas, conciliou 8.360 eventos CDR e drenou a zero. Consumiu 98,56 s de CPU dos processos SBC, 15,384 µs por pacote NG e 450,00 MiB de RSS de pico. O gerador usou 28,949% das suas quatro vCPUs. O p99 SIP monotônico foi de 7,008 ms no ingresso. O maior p99 RTP por direção foi de 3,567 ms, com jitter máximo de 5,437 ms no ingresso e 5,626 ms no egresso.

Os replays passaram com 24.076.802 registros RTP, 3.204 direções estáveis, 30.535 datagramas SIP/NG e 1.672 origens CDR. O comparador aceitou a cobertura do host e a proveniência. Evidências em `E:/Luminor-SBC-evidence/bridge-c720-w90-i4-20261228-034453-29f61dfd59`. SHA-256 do resultado `ebf50bc571f9a9d41b3f45f38b490fd1a70a2ee26b77875efaf005f6472cdabe`, replay `4e4e5e630833ac528464419f02f5bc1dd4ba5467cfb22a2ad7b14a31ecab4618` e qualificação `c2a5c01744752bff00d0f79a0820f96d53d4612504cc1462b990c2220d8524db`. O 4×1 prosseguiu a c752/90 s em `E:/Luminor-SBC-evidence/bridge-c752-w90-i4-20261228-035623-0e587f2824`.

O 4×1 aprovou c752/90 s a 10 CAPS, 64 sessões nominais acima do seu c688/90 s, um ganho de capacidade diretamente medido de 9,30% nessa janela. A média foi de 753,022 sessões, com 1.704 chamadas concluídas, zero sessões residuais e 8.520 eventos CDR conciliados. Os processos do SBC consumiram 101,54 s de CPU, 15,170 µs por pacote NG, e atingiram 451,45 MiB de RSS. O gerador usou 29,576% do orçamento. O p99 SIP monotônico de ingresso foi de 5,513 ms, o maior p99 RTP por direção de 4,245 ms e o jitter máximo de 6,118/6,247 ms no ingresso e egresso.

Os replays passaram com 25.628.162 registros RTP, 3.268 direções estáveis, 31.128 datagramas SIP/NG e as 1.704 origens CDR. SHA-256 do resultado `3dc972aefca1cd30d7ce87b58142a8020cb68ba5e5ad7b616ba86f6049f397a1`, replay `51f9d1510f38bbb53bec45bcaa27c75430b3d51488101014b0eab3a9dbe57903` e qualificação `c809cd118ea68abef30bc2720264074396218751cdb124b57fa7bed1e2643465`. O próximo degrau c832/90 s está em execução em `E:/Luminor-SBC-evidence/bridge-c832-w90-i4-20261228-040815-02b3cf6461`.

O 4×1 aprovou c832/90 s a 10 CAPS, com média de 833,017 sessões, 1.784 chamadas concluídas e 8.920 eventos CDR. O SBC drenou a zero. A CPU dos processos SBC foi de 114,42 s, com 15,450 µs por pacote NG e 459,21 MiB de RSS de pico. O gerador usou 34,677% do seu orçamento. O p99 de ingresso SIP monotônico foi de 7,983 ms, o maior p99 RTP por direção de 3,804 ms e o jitter máximo de 6,396/6,402 ms. O avanço nominal de c688 a c832 na janela de 90 s foi de 20,93%.

Os replays aprovaram 29.685.762 registros RTP, 3.428 direções estáveis, 32.617 datagramas SIP/NG e as 1.784 origens CDR. SHA-256 do resultado `4a03cba10ee8039a3e92d2721e36356faf87c7a6aa037c36ed14da59ca25acff`, replay `5494d2d80727f23f2c906d751ba2d49fac1cfdb65f617b295ec69d08e405e54b` e qualificação `28f3380555b09eefef9f3e8174894f9a7954d053a74a558d2cee6cfec3700d15`.

O pré-teste de c1000/90 s encerrou com zero tentativas, pois a janela precisa cobrir a duração de 100 s por chamada e o intervalo de drenagem da fixture. O log foi preservado em `E:/Luminor-SBC-evidence/bridge-c1000-w90-i4-20261228-042120-00e936900f`, SHA-256 `afe10a6edd2816e9b10ee956e283a669cdafe02ab26ff059cd285f388e59b75e`. A execução então usou 120 s a 10 CAPS com o mesmo orçamento.

Em c1000/120 s, o 4×1 completou 2.252 chamadas, teve média de 1.001,025 sessões, conciliou 11.260 eventos CDR e drenou a zero. Os processos do SBC usaram 185,13 s de CPU e 475,41 MiB de RSS de pico. O gerador usou 41,513% das quatro vCPUs reservadas. O maior p99 RTP dos recortes foi de 3,803 ms, com zero descartes de captura. O resultado ficou `INVALID_MEASUREMENT` pela ordem de um NG DELETE. O PCAP original e o PCAP de controle mostram o ACK 1,115 ms antes da requisição. O coletor monotônico do mesmo par coloca o ACK 359,379 µs depois da requisição. O recuo do relógio explica a divergência de ordem desse par.

O replay suplementar passou em 41.083 datagramas SIP/NG, 2.252 origens CDR, 45.040.002 registros RTP, 4.364 direções estáveis e nos três recortes de payload. O p99 SIP monotônico de ingresso foi de 13,331 ms. O resultado convencional continua inválido para o comparador. Evidências em `E:/Luminor-SBC-evidence/bridge-c1000-w120-i4-20261228-042255-110afd7608`. SHA-256 do resultado `1b565948c20c637c40179c57dd80033f5eaaddd00b49a6b1b409e2d57d6ab791`, diagnóstico `c4d7848da131ff35a74eda2a57f45fff523892d8bcb2a4294327217dab92e6fc` e replay `f59428780d95612b16c5f4367237e47f0170c2684179c510edfad6d808211143`. O c832/90 s continua como o maior patamar aprovado. O c832/300 s iniciou em `E:/Luminor-SBC-evidence/bridge-c832-w300-i4-20261228-043550-9fff186ca6`.

Em c832/300 s, o 4×1 concluiu 3.884 chamadas, média de 833,070 sessões e 10,0033 CAPS. O CDR conciliou 19.420 eventos e o SBC drenou a zero. Os processos do SBC usaram 373,42 s de CPU e 461,22 MiB de RSS de pico, com o gerador a 33,625% do orçamento. Os três recortes RTP atingiram p99 máximo de 3,575 ms por direção e jitter máximo de 5,183/5,396 ms no ingresso e egresso. O replay convencional passou com 64.629.762 registros RTP e 7.628 direções estáveis.

A auditoria monotônica reprovou a correlação SIP/NG no shard 7. As duas pernas foram identificadas por tupla, com INVITE, 200, BYE e confirmação. A requisição NG ANSWER apareceu 80,915 µs antes do 200 ao INVITE de saída na coleta monotônica. Cada PCAP de parede registrou o mesmo par uma vez e colocou a requisição 482 µs depois do 200. A prova de cinco minutos ficou fora da comparação estrita. SHA-256 do resultado `eacc2f1fd23f25ff5b3ac19017f888f1b2d7a69e2eb67bda865f74cbfbb7c329`, diagnóstico `f2d7d9339ffc7466d2d2997bda878d8d56c66262d19c63d96b4bd008f9f7d7b9` e confronto dos relógios `81a303d4a8e5dd68644dc46d8457b400ef9489f76617e8388fb7e072e9347e42`.

A repetição de c832/300 s completou as 3.884 chamadas com média de 833,052 sessões, 10 CAPS, 19.420 eventos CDR e zero resíduos. Consumiu 384,58 s de CPU dos processos SBC e atingiu 462,33 MiB de RSS de pico. No segundo recorte, o p99 RTP foi de 5,107 ms na ida e 5,000 ms na volta. Vinte e quatro direções de ida do shard 7, vinculadas à porta NG 22253, tiveram p95 acima de 5 ms. Os shards 3 e 7 no mesmo daemon registraram p99 por pacote de 7,230 e 7,240 ms nos pares com as duas pernas dentro do recorte. A variação de offset estimada em 305 datagramas de controle foi de 0,147 ms. Nos dois intervalos de cerca de um segundo que cobrem o recorte, a vCPU 22 registrou 35,37% e 25,32% de ocupação, sem steal. A identificação da causa da cauda exige resolução subsegundo.

O executor invalidou a rodada pelo gate RTP. O replay contínuo passou com 64.629.762 registros e 7.626 direções estáveis. O replay monotônico também reprovou a correlação SIP/NG. Evidências em `E:/Luminor-SBC-evidence/bridge-c832-w300-i4-20261228-045642-b54d5e1b67` com resultado SHA-256 `406a98d4060f36f46cd0d5383762157981ff77c04da7cc4480f42a42c56afc79`. O refinamento c752/300 s iniciou em `E:/Luminor-SBC-evidence/bridge-c752-w300-i4-20261228-051519-7878f6ffc6`.

Em c752/300 s, o 4×1 concluiu 3.804 chamadas a 10 CAPS, média de 753,005 sessões, 19.020 eventos CDR e zero resíduos. O SBC usou 349,50 s de CPU e 453,72 MiB de RSS. O gerador usou 30,729% do orçamento. O maior p99 RTP nos recortes ficou em 3,087 ms, com paridade de payload e zero descartes. A execução ficou `DEGRADED` por retorno `-11` do processo SIPp 3.7.3 que atende o shard 1.

O último CSV do receptor registrou 475 chamadas concluídas, uma ativa e zero falhas. O PCAP confirmou os 476 pedidos BYE e respostas SIP 200 programados nesse shard, inclusive a última resposta, 137,238 ms após o último CSV. O log do receptor estava vazio. O resultado ficou fora do gate de processo e a causa do sinal permanece em investigação. SHA-256 do resultado `08c673a3b4027d3daa89533fae5984115e7024614128e7ace2cc52eb7749794a` e do replay do receptor `da421c81546990f62beecaf7f2752c171951a506a2bc9e809bcc1cd74d264332`.

O replay suplementar aprovou 57.212.162 registros RTP, 7.466 direções estáveis, 68.523 datagramas SIP/NG e todas as 3.804 origens CDR. O p99 SIP monotônico de ingresso foi de 6,492 ms. A rodada permanece degradada pelo encerramento do gerador. O SHA-256 da auditoria é `58ea178713c66331cfd92081e113e7c130571f9def12b2ca6cb354990e00ae10`.

O cenário do receptor executa `rtp_stream`. O upstream registra uma correção de falha no encerramento de thread RTP a partir do SIPp 3.7.5. A semelhança justifica a qualificação, com a causa do caso local ainda em aberto. [Notas oficiais da versão](https://github.com/SIPp/sipp/releases/tag/v3.7.5)

O SIPp 3.7.9 já presente no Ryzen carregou todas as dependências na mesma imagem Debian 13. A revisão `cb00260d` da branch `research/luminor-sbc-performance-v3-sipp` permite selecioná-lo por caminho e SHA-256. A sintaxe, os casos negativos, a montagem de leitura e nove regressões do comparador passaram. A revisão independente conferiu a identidade efetiva do SIPp, o splat nativo e a compatibilidade posicional.

O canário Bridge 4×1 c32/30 s a 10 CAPS passou com 384 chamadas, PT 8, 245.762 registros RTP, 1.920 eventos CDR e zero resíduos. O hash efetivo do SIPp concordou com a configuração. Os replays SIP/NG, RTP e CDR passaram. Evidências em `E:/Luminor-SBC-evidence/bridge-c32-w30-i4-20261228-054105-41b4ac904e`, com SHA-256 do resultado `a71b54d9c80f0f2232edb4e91005efc0c9e863a40beed629850ce0cc98628c6d` e replay `ac9d4a05b05d1ba31e231617da20549e91035e97cc234f2015837d3d6f2968c2`. A rodada c752/300 s com 3.7.9 está em `E:/Luminor-SBC-evidence/bridge-c752-w300-i4-20261228-054254-3667a4760d`.

O c752/300 s com SIPp 3.7.9 passou no executor e nos replays, com 753,007 sessões em média a 10 CAPS, 3.804 chamadas, zero falhas na saída dos processos geradores, 19.020 eventos CDR e drenagem a zero. O SBC usou 331,92 s de CPU, 14,760 µs por pacote NG e 451,72 MiB de RSS. O p99 SIP monotônico de ingresso foi de 7,931 ms e o maior p99 RTP foi de 4,263 ms. O replay conciliou 57.212.162 registros RTP em 7.468 direções estáveis e 68.519 datagramas SIP/NG. O comparador aceitou o braço e a cobertura do host. O patamar de cinco minutos aumentou de c688 para c752 entre os perfis aprovados. O gerador e a topologia diferem entre as aprovações.

A cadência observada na entrada do SBC variou com o gerador. Nos três recortes do 3.7.9, entre 9,5% e 15,8% dos pacotes RTP consecutivos por fluxo chegaram com intervalo acima de 30 ms. No 3.7.3, a maior proporção foi 1,78%. Os pacotes mantiveram incrementos RTP correspondentes a 20 ms. O jitter chegou a 13,420 ms no ingresso e a 13,494 ms no egresso. A observação limita a comparação de CPU e qualidade entre versões. SHA-256 do resultado `d6d28bf3add6f43c09f159e739ef0a3c4a0d682f5b7a46b57a3283f1e4e0d1fa`, auditoria `8e31ab9dcfde1d0ae4e9a8159ca37f256deabed00b2d8e87fb171ff632e22038`, qualificação `a079342e41dfe19af74ce1e444e68eb198b4dff6b909c9c51fa9e78953de44ea` e diagnóstico de cadência `54b2a0f146a74fc32d5db881be43b154c4566375b2bc855f42c2da3bb10f5bff`.

O c752/1.800 s com SIPp 3.7.9 a 10 CAPS está em `E:/Luminor-SBC-evidence/bridge-c752-w1800-i4-20261228-060833-b06edf4f6f`. O pré-teste projetou 338.705 datagramas SIP/NG e 225,14 MiB na captura de parede, dentro dos limites de 400 mil e 256 MiB. O volume E: tinha 694,26 GiB livres, ante os 31,56 GiB pedidos pelo gravador.

### Bridge c752 por 30 minutos

O 4×1 com SIPp 3.7.9 concluiu 18.804 chamadas em c752. A janela de 1.800 s teve 10,0006 CAPS, 753,696 sessões ativas em média, intervalo 753–754, zero retransmissões SIP, 16 processos geradores com saída zero e zero sessões NG após BYE. O snapshot CDR conciliou 94.020 marcos no PostgreSQL e no journal, com spool pendente zero. A CPU SBC somou 2.026,51 s em 1.799 s amostrados, 28,162% das quatro vCPUs, e o RSS atingiu 452,03 MiB. O gerador usou 31,889% de quatro vCPUs. O p99 SIP do SIPp foi 6,394 ms. O primeiro recorte RTP teve p99 de ida de 5,458 ms. A captura RTP contínua registrou 282.812.162 pacotes com zero descartes no gravador.

A rodada fica como `INVALID_MEASUREMENT`. O PCAP principal registrou o ACK de um NG OFFER 858,068 µs antes do pedido no daemon 22253, nos quadros 321936 e 321937. O datagrama e a resposta foram associados por SHA-256 nos dois PCAPs e no sidecar. Os dois relógios de parede registraram o mesmo recuo. O relógio monotônico colocou a resposta 295,390 µs depois do pedido e aprovou o controle em 335.518 datagramas. O observador do host teve 281 amostras e parou às 06:33:00,472 UTC. Os últimos 431,616 s da janela sustentada ficaram sem cobertura. O monitor PostgreSQL também parou de gravar e o Docker Desktop deixou de responder às consultas durante a investigação. A coleta dentro do contêiner concluiu e os artefatos foram arquivados.

O replay offline verificou a ordem monotônica e vinculou os dois PCAPs, com 206.844 datagramas SIP, 56.412 pedidos NG e 56.412 respostas NG correspondentes. O p50/p95/p99 SIP monotônico de ingresso na janela foi de 1,624/2,997/5,969 ms. O CDR conciliou individualmente todos os 18.804 Call-IDs SIP. Os contadores DELETE passaram e a captura contínua aprovou 282.812.162 registros em 37.470 direções estáveis, com zero perdas, duplicações, reordenações e lacunas detectadas nas direções verificadas. O primeiro recorte conciliou 90.361 pares de payload nos 16 grupos de direção, com pelo menos 94 SSRCs por grupo e sem divergências ou inversões. O recorte reprovou apenas o p99 de ida de 5,458 ms, acima de 5 ms. O segundo e o terceiro recortes passaram. Os p99 ida/volta dos três foram 5,458/3,114, 4,431/4,158 e 1,092/1,110 ms. O replay comprova a continuidade RTP e a qualidade de payload nos recortes aprovados. A captura contínua registra cabeçalhos. Relatório em `.work/bridge-c752-w1800-b06edf4f6f-clock-audit.json` com SHA-256 `366a5d94b0be2a51f7ed483f7eb9fd08475127c0e290005a1fff7ac13d74c7c1`.

Resultado e manifestos preservados no diretório da rodada. O SHA-256 de `bridge/result.json` é `785b9e54f86c8c772c3f1af8af3aa6e40a8b942aee3243dabb266eecb636cbc6`. Os resultados de capacidade continuam em c752/300 s e c832/90 s. Antes de repetir 30 minutos, qualifique a disponibilidade do plano de controle do Docker, a cobertura do observador e a ordem SIP/NG em uma rodada de diagnóstico.

#### Concentração da cauda RTP por shard

No primeiro recorte do c752/1.800 s, a auditoria comparou PCMA bidirecional por shard, sequência, timestamp RTP e SSRC, com payload idêntico nos 90.361 pares. Os 605 atrasos de ida acima de 5 ms ocorreram nos shards 0, 3, 4 e 7. Na faixa de 460 a 480 ms do recorte, 197 atrasos vieram dos shards 0 e 4, associados à porta NG 22250 e à vCPU 16. De 540 a 560 ms, 166 vieram dos shards 3 e 7, associados à porta NG 22253 e à vCPU 22. No segundo recorte, o shard 6 concentrou 197 dos 261 atrasos de ida acima de 5 ms. O terceiro recorte teve zero pares acima de 5 ms nas duas direções.

Nas mesmas janelas e com margem de 250 ms, os datagramas SIP/NG comuns ao PCAP e ao sidecar mostraram variação de offset de 0,100 ms, 0,059 ms e 0,035 ms. A oscilação amostrada no controle foi pequena diante das caudas de 5–7 ms. O diagnóstico preserva os quadros e hashes por recorte e aponta para investigar rajadas e escalonamento por instância. A origem do atraso segue indeterminada. O próximo ensaio deve medir cadência de entrada e atividade da vCPU na escala das rajadas de 20 ms.

A evidência local está em `.work/bridge-c752-w1800-b06edf4f6f-rtp-tail-by-shard.json` com SHA-256 `846e5eb1bb9543300a35cafbd7c60d6376c0e6f614a339cc739c2dd8e3037a1a`.

#### Pausas de egresso por instância

O diagnóstico comparou três recortes de cada uma das duas rodadas c752 em 4×1 com SIPp 3.7.9. O pareamento usou shard, direção, sequência, timestamp RTP e SSRC, com payload idêntico. A contagem dos seis recortes coincidiu com a auditoria anterior de vínculo por diálogo. Os shards foram agrupados pelo set de trunk do resultado arquivado. As pausas usam o intervalo entre dois egressos consecutivos do conjunto de pares da mesma instância. Os ingressos foram contados entre esses dois timestamps.

| Janela e recorte | Porta NG | Pausa de egresso | Ingressos pareados durante a pausa | Pares da pausa acima de 5 ms | Quadros que delimitam a pausa |
| --- | ---: | ---: | ---: | ---: | --- |
| 300 s, segundo | 22253 | 20,906 ms | 381 | 381 | 125427 e 128067 |
| 1.800 s, primeiro | 22250 | 6,253 ms | 274 | 274 | 136523 e 138132 |
| 1.800 s, primeiro | 22253 | 5,925 ms | 318 | 318 | 148591 e 150180 |
| 1.800 s, segundo | 22250 | 16,809 ms | 254 | 98 | 162505 e 164081 |

Na janela de 300 s, a pausa de 20,906 ms atingiu os dois shards e ambas as direções da mesma instância. A variação de offset amostrada no controle do recorte foi de 0,073 ms. Naquele recorte, a mediana de ingressos no milissegundo anterior por pacote tardio da instância foi de 49, ante 58 para os demais pares. O resultado enfraquece a hipótese de que apenas um pico de densidade de entrada explique a pausa. O intervalo de 20,906 ms apareceu na rodada que passou no p99 por direção. O resultado oficial da rodada segue aprovado nos gates vigentes. A origem da pausa segue indeterminada entre captura, caminho de recepção, escalonamento e encaminhamento do RTPengine.

O kernel WSL2 do Docker expôs suporte a Ftrace, tracepoints e schedstats na configuração. O pré-teste somente leitura encontrou `kernel.sched_schedstats=0` e o tracefs desmontado. Para o próximo diagnóstico, primeiro qualifique em canário a medição de runtime e espera dos TIDs por CPU em uma janela alinhada ao PCAP, com eventos descartados e custo do observador registrados. O diagnóstico de escalonamento existente é armamento isolado. Uma comparação de capacidade exige execução separada com os gates já estabelecidos.

O script local é `.work/bridge-c752-egress-pauses-verified.py` e o resultado com os hashes dos seis PCAPs e quadros é `.work/bridge-c752-egress-pauses-verified.json`, SHA-256 `3744d96619f9ac5d327995972150b219df26f1c94b1f5a6b457c0183442f701b`.

##### Drenagem após as pausas

O [auditor de drenagem](../capacity/audit_bridge_pause_drain.py) verificou o hash e a ausência de descartes dos três recortes. Ele localizou cada pausa no egresso da instância e comparou o SSRC, a sequência, o timestamp RTP e o payload dos pacotes recebidos durante a pausa com seus egressos depois da retomada.

| Rodada, recorte | Porta NG | Shards | Pausa | Ingressos com egresso verificado | p50 / p95 / último egresso após a retomada |
| --- | ---: | --- | ---: | ---: | ---: |
| c752/300 s, 2 | 22253 | 3 e 7 | 20,906 ms | 381 | 3,454 / 6,080 / 6,345 ms |
| c752/1.800 s, 1 | 22250 | 0 e 4 | 6,253 ms | 274 | 1,880 / 3,451 / 3,602 ms |
| c752/1.800 s, 1 | 22253 | 3 e 7 | 5,925 ms | 318 | 2,100 / 3,695 / 3,856 ms |
| c752/1.800 s, 2 | 22250 | 0 e 4 | 16,809 ms | 254 | 2,264 / 4,256 / 4,419 ms |

Os quatro conjuntos de pacotes foram encaminhados integralmente. Um ingresso do recorte de 300 s mudou de lado em relação à fronteira ao ordenar por timestamp em vez de número de quadro. A contagem usa o timestamp da captura. O primeiro ingresso da instância na pausa de 20,906 ms foi observado após 11,458 ms. Na pausa de 16,809 ms, o primeiro ingresso foi observado após 10,808 ms. O PCAP demonstra acúmulo a partir desses ingressos entre os pontos de observação, com egresso de outras instâncias ativo. A localização em fila UDP, thread de mídia ou caminho de transmissão permanece indeterminada. Os TIDs e as CPUs que processaram esses pacotes não foram registrados nessas rodadas.

Para reproduzir o maior intervalo, rode `python -B research/performance-lab-v3/capacity/audit_bridge_pause_drain.py DIRETÓRIO/bridge/result.json 2 22253 125427 128067` com a rodada `bridge-c752-w300-i4-20261228-054254-3667a4760d`. Aplique a mesma ordem de argumentos aos outros limites de quadros da tabela anterior. O auditor foi executado nos quatro casos e recusou porta incompatível e ordem de quadros invertida.

##### Controle NG durante as pausas RTP

A captura continuou a registrar RTP das três outras instâncias nos quatro intervalos examinados. Na pausa de 20,906 ms da NG 22253 da rodada aprovada, o mesmo PCAP registrou 306 egressos da NG 22250, 391 da NG 22251 e 350 da NG 22252. O filtro incluiu PCMA de saída do SBC para os endereços dos geradores, entre os quadros 125427 e 128067 e entre seus timestamps. Os outros três intervalos também tiveram tráfego de saída de cada instância vizinha. Isso descarta uma parada de toda a captura nesses quatro intervalos. Uma falha de observação seletiva continua possível.

Os datagramas NG foram associados por instância, porta do cliente e cookie. A ordem e o RTT vieram da captura monotônica e os limites das pausas vieram dos PCAPs de parede. Entre as 23 pausas acima de 5 ms com pelo menos 25 ingressos pareados, houve uma resposta NG da própria instância dentro de uma pausa. No segundo recorte de 1.800 s, a NG 22250 recebeu um ANSWER 0,217 ms antes de uma pausa de 13,597 ms e respondeu 0,083 ms depois do início. O RTT monotônico foi 0,313 ms, nos quadros 170060 e 170061 do PCAP de controle. Na pausa de 20,906 ms da NG 22253, o controle natural não forneceu uma transação dessa instância. A observação localiza o próximo rastreio por thread e deixa em aberto quanto tempo o controle permaneceu responsivo.

A opção `-NgDiagnostic` do executor bcff2225 emite exclusivamente pings NG por loopback, com intervalo de 10 ms por lote e prazo de 8 ms. No WSL, quatro RTPengines reais em namespace descartável responderam às 204 consultas de 51 lotes. Os cookies coincidiram no JSONL e no PCAP. O maior RTT observado pela sonda foi 0,366 ms. O tcpdump em modo imediato registrou zero descartes. O ensaio ocorreu sem tráfego SIP/RTP e o binário de diagnóstico tinha SHA-256 `3fedb79074779ae02d5e25c0d8c0334de8d24fc93a9ca15013f7e7297c7a1aef`. A CPU 6 é compartilhada com o navegador no executor Docker. A sobrecarga e a correlação monotônica no SBC completo continuam pendentes.

O auditor d708a3a7 acrescentou a captura BPF monotônica ao teste de loopback. As 204 trocas em quatro RTPengines coincidiram nos dois relógios e no JSONL. O p99 no fio, em µs, foi de 121,346 na NG 22250, 130,101 na NG 22251, 132,958 na NG 22252 e 137,736 na NG 22253. O auditor mede separadamente os intervalos entre o envio pela sonda e o primeiro quadro, entre os dois quadros e entre o quadro de resposta e sua leitura pela sonda. Em caso de timeout, a classificação da sonda é preservada, com indicação do pong no fio antes ou depois do prazo quando houver. A evidência comprova o vínculo em loopback sem tráfego SIP/RTP. O impacto no SBC completo permanece pendente.

A evidência local usa `.work/bridge-c752-egress-pauses-ng.json` e `.work/bridge-c752-parallel-egress-during-pauses.json`, com hashes no estado de execução. Em um canário diagnóstico separado, qualifique um probe NG de baixa taxa em conjunto com timestamps dos ingressos e egressos e espera dos TIDs. Meça a sobrecarga antes de comparar com o controle.

##### Escalonamento e NG no mesmo relógio

Em um namespace WSL descartável com quatro RTPengines e apenas loopback, o canário montou o tracefs em namespace de montagem privado. O coletor do projeto calibrou 48 TIDs com perf e registrou 660 eventos monotônicos nos filtros da instância dedicada, sem perdas. Os controles globais de tracefs conservaram seus valores e a montagem saiu após a execução.

Os 204 pings e respostas coincidiram no log da sonda, no PCAP e no sidecar BPF. Em cada intervalo entre pedido e resposta, o rastreio mostrou pelo menos um wakeup, um despacho e uma janela de execução sobreposta de um TID da mesma instância. O vínculo usa o CLOCK_MONOTONIC comum ao BPF e ao tracefs. A projeção auxiliar pelo relógio de parede ofereceu incerteza de até 0,697 ms nas bordas da janela. A sobreposição identifica uma tarefa da instância e não atribui a resposta a uma thread específica.

O ensaio foi funcional, sem chamadas SIP/RTP. O executor f4e3145c adiciona `-SchedDiagnostic` ao Bridge P4, com fatia nominal de seis segundos e filtros dos RTPengines vinculados ao PID e à geração por porta NG. O auditor confere atividade por porta, a cobertura das guardas do primeiro recorte e o hash do PCAP. O wrapper foi exercitado com gerador simulado. Ele recusou iniciar a carga quando a montagem falhou, e o perfil padrão permaneceu sem tracefs. A qualificação no SBC completo e a comparação de sobrecarga seguem pendentes. O auditor conjunto do canário está em `.work/ng-probe-tracefs-evidence/sched-ng-correlated.json`, SHA-256 `dd287fe7baf610ab0cbb215c79396371469c1845666d1ee53e164c436fd8c859`.

##### Canário SIP/RTP com tracefs no WSL

O canário funcional P4 4×1 usou o runtime selado, OpenSIPS e quatro RTPengines num namespace WSL descartável. O caso estabeleceu quatro diálogos PCMA, verificou CANCEL e re-INVITE por trunk, concluiu BYE e removeu os processos do namespace. O PCAP capturou 2.400 pacotes sem descartes. O rastreio de 1,960 s dentro da janela de mídia registrou 1.452 eventos de 56 TIDs, com atividade nas quatro portas NG 22230 a 22233. O tracefs ficou sem perdas e a instância dedicada foi removida. O dado de CPU do observador cobre apenas a thread de ancoragem.

O ensaio valida a ligação do coletor com SIP e RTP reais. A fixture funcional executou sem PostgreSQL e navegador, indisponíveis nas duas distribuições WSL conferidas. O executor completo ainda depende da imagem Docker ou de uma bancada autorizada com esses insumos. O caminho Windows excedeu sete segundos na consulta de versão. O GET local `/_ping` pelo socket Unix padrão do WSL também expirou em sete segundos com zero bytes.

Os artefatos foram preservados em `.work/p4-functional-sip-rtp-trace-1eb7958e`. O PCAP tem SHA-256 `d568628522e4f9721df24183f3bd0d293ee23eee03566ac12f77b0cfbeffd369`. A auditoria tracefs tem SHA-256 `f55512cb596d2683b5c9f709f8b52e2863911ddd6775f6122bcd9f5e8d83717f`.

##### Qualificação do rastreio no Docker do Ryzen

O Docker Desktop 28.4.0 estava parado e voltou a responder após a inicialização. Os 73 hashes Bridge e os três hashes da captura contínua da rodada anterior de 30 minutos conferiram. O volume da rodada foi arquivado e seus arquivos regulares foram comparados após restauração de teste. A remoção atingiu apenas os dois contêineres encerrados e o volume descartável rotulado.

Os quatro canários usaram Bridge 4×1 com oito shards, 32 chamadas nominais, 10 CAPS por 30 s, SIPp 3.7.9 e a mesma imagem `sha256:f301a4b3c92b8c7925f1b8b90e9008870f824b72f3ce213f0bbdcf7afc728945`. Os quatro completaram 384 chamadas, com mídia amostral e CDR aprovados pelo executor. O replay independente aprovou o controle sem instrumentação adicional.

| Sufixo de evidência | Instrumentação adicional | CPU SBC / RTPengine na janela | Pico RSS SBC | RTP p99 máximo | Auditoria |
| --- | --- | ---: | ---: | ---: | --- |
| `111832-da55b976c1` | Controle | 3,89 / 2,01 s | 380,84 MiB | 0,461 ms | Replay completo aprovado |
| `112042-a9762d5abd` | tracefs e sonda NG | 5,35 / 3,39 s | 391,83 MiB | 0,283 ms | Captura de controle com 43 descartes |
| `112313-6e62e5d690` | tracefs | 4,27 / 2,26 s | 389,83 MiB | 0,379 ms | Primeiro recorte rastreado, fatia completa rejeitada por desvio de relógio de 1,571 ms após a captura RTP |
| `112615-3b49421f65` | tracefs e sonda NG com buffer de 16 MiB e gravação acumulada | 5,04 / 3,18 s | 389,95 MiB | 0,385 ms | Zero descartes, auditor de controle recusou 12 empates de timestamp entre pings/pongs de portas NG diferentes |

Os diretórios ficam sob `E:/Luminor-SBC-evidence/bridge-c32-w30-i4-20261228-` seguido do sufixo da tabela. A espera máxima por CPU dos TIDs no recorte tracefs sem sonda foi de 4,547 ms, no poller TID 20061 da NG 22250. A incerteza das fronteiras do recorte foi de aproximadamente 0,60 ms. O coletor tracefs registrou 0,0302% de uma CPU em seu processo. Essa métrica exclui o custo do kernel e das demais coletas. O delta observado de CPU do SBC foi +9,8% com tracefs e +29,6% a +37,5% nas duas rodadas combinadas. Cada condição teve uma execução e o replay combinado ficou inválido, portanto os deltas são diagnósticos sem estimativa reproduzível de sobrecarga.

##### Quatro pausas correlacionadas com o escalonamento em c752

Na rodada `bridge-c752-w90-i4-20261228-112811-c469df2fbb`, Bridge 4×1 a 10 CAPS sustentou média de 753,033 sessões por 90 s e completou 1.704 chamadas no executor. O p99 SIP do gerador de ingresso foi de 24,581 ms. O replay SIP/NG independente recusou a correlação de duas pernas e exclui a rodada da comparação de capacidade. No primeiro caso divergente, o replay encontrou uma perna de saída com SDP correspondente no shard 0, porém seu INVITE capturado antecedeu o ACK NG de OFFER em 93,385 µs. A captura de controle teve zero descartes. O primeiro recorte RTP passou no auditor de escalonamento, com vínculo SHA-256 ao PCAP e ao resultado. O SHA-256 do resultado é `2cce2e9e47b7e6983049acc8467e295fcf2d1185bb433f04ca75f87934a823f0`.

| Porta NG | Quadros de egresso | Pausa | Primeiro ingresso após início | Ingressos com egresso verificado | Poller TID / vCPU | Espera acordado | Intervalo entre despacho e primeiro egresso |
| ---: | --- | ---: | ---: | ---: | --- | ---: | ---: |
| 22250 | 96098–97461 | 10,360 ms | 6,315 ms | 149 | 30167 / 16 | 3,941 ms | 0,096 ms |
| 22251 | 105842–106942 | 7,090 ms | 0,122 ms | 203 | 30180 / 18 | 6,862 ms | 0,099 ms |
| 22252 | 101225–101871 | 5,775 ms | 0,003 ms | 138 | 30194 / 20 | 5,593 ms | 0,164 ms |
| 22253 | 106633–107922 | 11,893 ms | 6,216 ms | 83 | 30208 / 22 | 5,597 ms | 0,072 ms |

O trace mediu a espera de `sched_wakeup` até `sched_switch` no mesmo relógio monotônico. Nenhum desses pollers mudou de CPU nos despachos observados no intervalo. A incerteza do vínculo com cada fronteira do PCAP foi de aproximadamente 0,602 ms, superior aos intervalos estimados entre despacho e primeiro egresso. O primeiro RTP observado e o wakeup ficaram próximos nas quatro instâncias. Nas NG 22250 e 22253 houve de 6,2 a 6,3 ms sem ingresso observado antes desse ponto, seguidos de 3,941 e 5,597 ms de espera para executar. As três instâncias vizinhas tiveram egresso durante os quatro intervalos. Dentro das margens de relógio, não houve operação NG da própria instância durante as pausas. A medição não identifica quem ocupou a CPU enquanto os pollers estavam prontos, o socket que disparou cada wakeup ou o local exato da fila.

O controle sem tracefs `bridge-c752-w90-i4-20261228-113609-f4739d63ba` preservou os hashes de fontes medidas e imagens, com a mesma oferta. Os dois braços completaram 1.704 chamadas a 10 CAPS com CDR aprovado e zero sessões NG residuais.

| Braço | CPU SBC / RTPengine | Pico RSS SBC | p99 SIP do gerador | Maior p99 RTP entre os recortes | Situação |
| --- | ---: | ---: | ---: | ---: | --- |
| Tracefs | 107,32 / 101,19 s | 449,87 MiB | 24,581 ms | 3,002 ms | Mídia aprovada no executor. Replay SIP/NG reprovado. |
| Controle | 97,45 / 91,60 s | 450,16 MiB | 24,660 ms | 14,187 ms | Medição inválida no executor por operação NG fora da janela. |

O replay do controle aprovou o ciclo SIP/NG monotônico, as 1.704 origens CDR e a continuidade dos 25.628.162 registros de cabeçalhos RTP. O primeiro dos três recortes de mídia reprovou. O replay manteve o veredito original de medição inválida. O delta bruto de CPU do SBC foi +10,1%. A carga observada no gerador variou de 30,067% no controle a 37,056% no braço tracefs. A diferença de qualidade RTP e os gates recusados tornam o custo da instrumentação inconclusivo. O SHA-256 do resultado do controle é `8ef784331e7cf9fa168e17f03d40fa873dd57138885734751ff2e532d476d0cc`. SHA-256 do replay `675c9c7b5f35d48eee32bcfd0beb62413fc33401fa9e3a913c6e0a62cd8216eb`.

O próximo diagnóstico deve conferir se a espera acompanha a vCPU ou a instância ao reatribuir a afinidade dentro do mesmo orçamento de quatro CPUs. Correlacione atividade de softirq e do escalonador no guest e no host. Para a espera antes do wakeup, obtenha timestamps de enfileiramento UDP e de leitura por TID, além de métricas de profundidade, antes de atribuir o atraso a mutexes ou ao epoll. Os resultados de três recortes e as entradas da análise estão no diretório da rodada. O [auditor experimental bf26f045](https://github.com/rafaelvalquer/Luminor_SBC/blob/bf26f045/research/performance-lab-v3/capacity/audit_bridge_engine_sched.py) recebe o JSON do auditor de drenagem com `--first-rtp-only --pause-report RELATORIO.json`.

##### Contraprova com rotação dos pollers

O ensaio compara duas rodadas Bridge 4×1 c752/90 s a 10 CAPS, ambas com tracefs, no mesmo boot. Execute primeiro com `-RotateRelayCpus -SchedDiagnostic` e depois apenas com `-SchedDiagnostic`. No primeiro braço, as portas NG 22250–22253 usam as vCPUs 18, 20, 22 e 16, respectivamente. No segundo usam 16, 18, 20 e 22. Mantenha os demais argumentos e valide os hashes de imagens e fontes, o nó de origem, os serviços, as opções efetivas de cada daemon, as portas e os shards.

O desfecho diagnóstico é a espera pronta por poller no primeiro recorte RTP e, havendo pausa verificada no PCAP, a espera dentro dela. Compare tanto por porta NG quanto por vCPU. Use o p99 de RTP por direção, a margem do gerador e os descartes como contexto. Um único par indica uma hipótese para repetição em ordem inversa. Ausência de novas pausas em um recorte curto não comprova correção. A elegibilidade para capacidade exige os gates de SIP/NG, mídia, CDR e drenagem numa campanha separada.

Gere um relatório `audit_bridge_engine_sched.py DIRETÓRIO/bridge --first-rtp-only` por braço. A [auditoria do par](../capacity/audit_relay_affinity_pair.py) recebe o diretório do controle, o relatório de escalonamento do controle, o diretório rotacionado e seu relatório. Ela exige o mesmo boot, os mesmos hashes dos componentes e a afinidade prevista no planejamento, no processo e no trace.

Os dois braços concluíram 1.704 chamadas, CDR e drenagem aprovados pelo executor e zero descartes na captura de controle. As afinidades efetivas corresponderam ao planejamento. Os valores de espera a seguir são do primeiro recorte RTP validado, em milissegundos.

| Porta NG | Controle, vCPU / p99 / máximo | Rotação, vCPU / p99 / máximo |
| ---: | --- | --- |
| 22250 | 16 / 0,377 / 5,488 | 18 / 0,078 / 3,757 |
| 22251 | 18 / 0,739 / 5,432 | 20 / 3,990 / 6,184 |
| 22252 | 20 / 0,492 / 5,856 | 22 / 0,161 / 3,050 |
| 22253 | 22 / 0,584 / 5,843 | 16 / 0,115 / 3,873 |

No controle, a NG 22251 teve uma pausa de 7,813 ms entre os quadros 220908 e 222054. O primeiro ingresso foi observado após 2,209 ms. O poller TID 1079 aguardou 5,432 ms depois do wakeup na vCPU 18. No braço rotacionado, a mesma NG teve uma pausa de 17,428 ms entre os quadros 134702 e 136313. O primeiro ingresso foi observado após 11,873 ms. O poller TID 91582 aguardou 5,408 ms depois do wakeup na vCPU 20. Os 215 e 227 ingressos das duas pausas tiveram payload preservado no egresso. Nos dois casos, as vizinhas continuaram encaminhando mídia. A espera após o wakeup persistiu ao mover a instância. O aumento do intervalo sem egresso coincidiu principalmente com um intervalo maior sem ingresso observado. O par é inconclusivo para atribuir a espera à vCPU, à instância ou à carga concorrente.

| Braço, sufixo da evidência | CPU SBC / RTPengine | Pico RSS | p99 SIP do gerador | Maior p99 RTP | CAPS observado |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original, `121640-dabb6db2e3` | 102,30 / 96,54 s | 452,21 MiB | 17,317 ms | 3,860 ms | 10 |
| Rotacionado, `121138-a25cc9cf46` | 103,98 / 97,95 s | 452,34 MiB | 24,574 ms | 4,233 ms | 10 |

O controle também passou no replay independente de SIP/NG, CDR e mídia, com 31.133 datagramas de controle, 1.704 origens CDR e 25.628.162 registros RTP. O rotacionado reprovou a correlação SIP/NG das duas pernas no replay independente. No primeiro caso divergente, o replay encontrou o INVITE do shard 6 com o mesmo SDP e timestamp 63,642 µs anterior ao ACK de OFFER. O par fica fora da comparação oficial e o delta bruto de CPU do SBC foi +1,64% com a rotação. Os resultados estão sob `E:/Luminor-SBC-evidence/bridge-c752-w90-i4-20261228-` seguido dos sufixos da tabela. O relatório de afinidade `.work/affinity-c752-a25cc9cf46-dabb6db2e3/pair.json` tem SHA-256 `42cf2878902938d7224b20c16a458c0f75665b0a42ca54b5cd0d18689469331b`. SHA-256 do replay do controle `24eaf16769f68c541a5bc582b8b9edf7f71d47a8389e7ae76e1e9f67425a872b`. As fontes medidas correspondem à [rotação ed853e4d](https://github.com/rafaelvalquer/Luminor_SBC/commit/ed853e4d). O Windows confirmou 16 núcleos físicos e 32 processadores lógicos. O WSL reconheceu as quatro vCPUs em quatro cores virtuais. A identidade do núcleo físico executando cada vCPU continua sem evidência.

##### Contraprova funcional de consumo do ACK NG

Um canário Bridge 4×1 em namespace WSL descartável anexou o strace 6.13 aos oito processos OpenSIPS do bundle usado pelo executor. O [auditor por syscall](../capacity/audit_functional_ng_syscall_order.py) vinculou 12 INVITEs enviados às ordens `writev(OFFER)`, `recvfrom(ACK ok)` e `sendto(INVITE)` no mesmo processo, com o mesmo cookie/porta NG no par OFFER/ACK e mesmo SDP entre ACK e INVITE. Foram três correlações por porta nas quatro instâncias. O ciclo funcional passou e o namespace terminou drenado. A prova vale para o canário sem plano administrativo. O INVITE anômalo do c469df2fbb não tem esse rastreio. Seu veredito original permanece.

O bundle observado tem OpenSIPS SHA-256 `29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087` e módulo RTPengine SHA-256 `bd7c0905ff968eda013a856676ab2d81fd2b45a914dd1f21bc758dd5e11fd116`. O módulo expõe localmente `rtpengine_offer_answer_body`. O próximo diagnóstico de carga deve manter o gate original e capturar o retorno bem-sucedido do OFFER e o envio efetivo do INVITE em relógio monotônico, preferencialmente com uma coleta de menor sobrecarga que ptrace. Os artefatos locais em `.work/ng-syscalls-3144de6a` incluem a proveniência, o PCAP e o JSON de auditoria SHA-256 `722af17de67fd705853f93ddeedfb683f20d676452f0c9abdd1e5af2763cef40`.

##### Ocupação das vCPUs durante a espera dos pollers

O coletor passou a registrar todos os despachos e as fronteiras de softirq nas quatro vCPUs do SBC, além dos wakes remotos dos TIDs das engines. As tarefas externas aparecem sem nome no artefato. A cadeia de despachos por vCPU precisa ser contínua e os buffers não podem ter perdas. O auditor contabiliza separadamente as tarefas escalonadas pelo guest e os intervalos observados de softirq. Esse recorte não mede a ocupação física do host nem identifica quando o hipervisor tirou a vCPU de execução.

No canário `bridge-c32-w30-i4-20261228-123137-981f56cecc`, o SBC completo executou 384 chamadas, com drenagem a zero. O primeiro recorte RTP passou na auditoria de ocupação e o trace continha 93.480 eventos. A maior espera registrada do poller da NG 22253 foi de 4,068 ms, na vCPU 22. Durante todo esse intervalo havia uma tarefa fora do conjunto de TIDs rastreados escalonada no guest e nenhuma softirq pareada foi observada nessa vCPU. O launcher recusou o sidecar por um empate de timestamp. O replay restrito confirmou que eram duas respostas a pings de saúde de instâncias distintas. Ambas as trocas tinham solicitação única antes da resposta. O gate padrão do launcher permanece ativo.

O par Bridge 4×1 c752/90 s a cerca de 10 CAPS executou primeiro com afinidade original, seguido da rotação. Ambos os braços concluíram 1.704 chamadas e drenaram as sessões NG. O auditor passou no primeiro recorte dos dois braços com zero perdas no trace. Durante as oito maiores esperas por poller, o guest mostrou somente tarefas fora do conjunto de TIDs rastreados escalonadas na vCPU correspondente. A softirq pareada sobreposta ficou entre 1 e 7 µs. Nenhum desses oito intervalos ficou com ocupação desconhecida. O trace não identifica a origem ou o contêiner das tarefas não rastreadas. Também não demonstra quanto desse tempo foi executado fisicamente.

| Braço | Porta NG 22250 | Porta NG 22251 | Porta NG 22252 | Porta NG 22253 |
| --- | ---: | ---: | ---: | ---: |
| Original, maior espera no primeiro recorte | 6,966 ms | 5,215 ms | 4,755 ms | 6,740 ms |
| Rotacionado, maior espera no primeiro recorte | 6,945 ms | 4,051 ms | 5,877 ms | 6,429 ms |

O replay atualizado subdividiu a ocupação sem nome pelo TID registrado no guest. No braço rotacionado, o TID 36601 cobriu três esperas completas em janelas distintas, de 5,877, 6,945 e 6,429 ms, respectivamente nas vCPUs 22, 18 e 16. A NG 22251, na vCPU 20, teve 4,051 ms sob o TID 36598. No controle, nenhuma das quatro esperas compartilhou o TID dominante. Cada subtotal conciliou exatamente a ocupação sem nome do relatório anterior. O executável e o cgroup permanecem desconhecidos. O resultado prioriza o vínculo de identidade no instante do despacho, com escopo nas vCPUs do laboratório.

A correlação por PCAP reproduziu o resultado em seis pausas. No controle, as maiores pausas analisadas de 13,682 ms na NG 22251 e 12,556 ms na NG 22252 incluíram 5,215 e 4,755 ms de espera pronta, respectivamente. No rotacionado, a pausa de 7,064 ms na NG 22250 incluiu 6,945 ms de espera pronta e 3 µs de softirq. O primeiro ingresso foi observado 30 µs após o início da pausa, com 87 pacotes ingressando até a retomada e egresso verificado posteriormente. A distribuição mostra que mover a instância por si só não eliminou a espera pronta.

No executor, o controle ficou inválido e teve p99 RTP máximo de 7,660 ms. O rotacionado teve p99 RTP máximo de 3,971 ms e passou no executor. O replay SIP/NG estrito excluiu os dois braços. No controle, o empate era de duas respostas a `statistics` e a política opcional para pings o recusou. No rotacionado, o primeiro caso divergente foi uma resposta SIP de ingresso capturada 62,964 µs antes da resposta NG de ANSWER no shard 2. O canário c32, em contraste, passou no replay opcional com CDR de 384 chamadas, mídia aprovada e apenas o empate independente de pongs. Esse replay não substitui o veredito gravado do launcher.

Os resultados brutos estão em `E:/Luminor-SBC-evidence/bridge-c752-w90-i4-20261228-123330-1168989eb1` e `E:/Luminor-SBC-evidence/bridge-c752-w90-i4-20261228-123835-d961824852`. O [coletor publicado em 2952bd98](https://github.com/rafaelvalquer/Luminor_SBC/commit/2952bd98) incorpora uma correção de redação após a coleta e remove entradas duplicadas da lista de hashes do perfil. As fontes aplicadas durante cada rodada permanecem registradas no manifesto de lançamento. O JSON do par em `.work/occupancy-c752-1168989eb1-d961824852/pair.json` tem SHA-256 `f6450549eb5d0ebcfaaa67f6d0987f02bcb1ed2b45e8a9a8a0ea8b7d3db65982`.

Separadamente, o canário `.work/uprobe-pmu-smoke.c` obteve 100 eventos para 100 chamadas de uma função em um processo-filho descartável, com `perf_event_open` e `CAP_PERFMON` no Docker. O SHA-256 da fonte é `6c079775a3d6040434dd04be79b8ce2a183cb27450f765b7d2c45f1c81960664`. Isso qualifica a abertura local do PMU sem mudar o tracefs global. O vínculo de uprobe e datagrama na carga do SBC continua pendente.

##### Ordem SIP/NG no processo sob carga

O diagnóstico `-SipProcessOrder` usa uma biblioteca carregada exclusivamente no OpenSIPS da bancada, depois da troca para o usuário do serviço. Ela registra operações UDP bem-sucedidas e seus timestamps monotônicos. O auditor exige retorno de ACK antes do início do envio SIP no mesmo TID, vínculo recíproco entre pernas e correspondência exata de bytes e tuplas com a captura BPF. O início do ANSWER em outro worker pode preceder o retorno do envio do INVITE no primeiro worker. Nesse caso o intervalo sobreposto fica registrado e a ordem intratransação continua obrigatória. O comparador rejeita esses artefatos.

O primeiro canário c32 encerrou na partida do OpenSIPS. Após mudar a vida útil do descritor, `bridge-c32-w30-i4-20261228-125357-a68b16f21f` passou no executor e comprovou 384 diálogos com 768 operações. No c752/90 s a 10 CAPS, `bridge-c752-w90-i4-20261228-125542-7443c5b9f6` completou 1.704 chamadas e drenou as sessões NG. O auditor vinculou 1.704 OFFERs e 1.704 ANSWERs à saída SIP e ao sidecar, sem perda de cobertura. Não houve empate nem inversão entre os datagramas vinculados. O menor intervalo observado entre o retorno do ACK e o início do envio SIP no c752 foi de 30,438 µs para OFFER e 14,017 µs para ANSWER. As inversões anteriores permanecem no histórico e não foram reproduzidas nesta rodada.

O executor classificou o c752 diagnóstico como medição inválida. O segundo recorte RTP começou 44,233 s após o início da janela sustentada e excedeu o limite de 5 ms, com p99 de 7,512 ms na ida e 5,618 ms na volta. Os dois outros recortes permaneceram dentro desse limite. A biblioteca interfere no processo com a aquisição de timestamp e a escrita dos registros. Sem controle contemporâneo que preserve os gates, os 103,12 s de CPU e 452,23 MiB de RSS do SBC são descritivos e não medem ganho ou overhead. A evidência recomenda inspecionar também o recorte intermediário ao correlacionar cauda RTP e escalonamento.

Os artefatos ficam em `E:/Luminor-SBC-evidence/` sob os diretórios das rodadas. Os relatórios `proof.json` estão em `.work/sip-process-a68b16f21f` e `.work/sip-process-7443c5b9f6` na worktree experimental. SHA-256 dos relatórios, respectivamente `6fc6125c29ba4aaaaed379bc2c41570fc3f56d5fd48280bc84a2b46c6b7cd497` e `0f62d6b73d683d229831273311c29be6f07e7a605f9b7591891ccdfaea8f3872`. A biblioteca aplicada nos dois braços tem SHA-256 `b9db0445d06f826fe29f72aa1c5c97c025c5e766e0035336b4c0603667b36d56`.

O replay independente do c752 passou em SIP/NG monotônico, vinculando 31.132 datagramas de controle e 1.704 origens CDR. Os 25.628.162 registros RTP por cabeçalho passaram na auditoria contínua. A checagem de payload e latência por recorte voltou a reprovar somente o segundo. O replay preservou a classificação inválida e tem SHA-256 `2efe6d13354220034fc1fafc2e6485e654886a436abf8b4ba5b389417a6c78b3`.

## Resumo comparativo por bancada

**Ryzen 9 5950X, Docker/WSL2.** Os patamares abaixo usam o SBC completo com o plano administrativo em execução. CPU em segundos dos processos do SBC e memória como RSS de pico do SBC. Os p99 SIP usam a captura monotônica de ingresso na janela sustentada e os RTP são os maiores por direção nos recortes. O jitter é o maior estimador por fluxo entre os recortes. Os replays das janelas aprovadas preservaram a sequência RTP na janela válida.

| Cenário e orçamento SBC | Referência anterior | Melhor ponto da campanha | CAPS / janela | CPU / memória | SIP / RTP p99 | Jitter máx. entrada / saída | Comparação ou primeiro limite |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Bridge, 4 vCPUs | c2000 legado, 10 CAPS/300 s, três shards e RTP amostral. Âncora completa c688/90 s | 2×2 c688 | 10,0033 / 300 s | 369,210 s / 380,02 MiB | 13,180 / 2,964 ms | 5,734 / 6,113 ms | c720/90 s excedeu o gate RTP. Em c688/90 s, 2×2 reduziu CPU por pacote em 11,13% e 12,95% frente ao 1×4 nas duas ordens. As duas janelas de 1.800 s ficaram inválidas. |
| Bridge 4×1, 4 vCPUs, janela curta | 4×1 c688/90 s | 4×1 c832 | 10,000 / 90 s | 114,42 s / 459,21 MiB | 7,983 / 3,804 ms | 6,396 / 6,402 ms | Mais 144 sessões nominais aprovadas nessa duração. Os controles 1×4 ficaram inválidos. Em c1000/120 s o relógio de parede inverteu um NG DELETE. |
| Bridge 4×1, 4 vCPUs, cinco minutos | Maior aprovação anterior c688/300 s em 2×2 | 4×1 c752 com SIPp 3.7.9 | 10,000 / 300 s | 331,92 s / 451,72 MiB | 7,931 / 4,263 ms | 13,420 / 13,494 ms | Mais 64 sessões nominais aprovadas em cinco minutos. As aprovações usam topologias e geradores diferentes. A janela de 1.800 s ficou inválida por lacuna na observação, ordem NG no PCAP e p99 RTP no primeiro recorte. |
| Pass-through PCMU, 4 vCPUs | c500 legado, 10 CAPS/60 s e RTP amostral | 2×2 c496 | 10,000 / 60 s | 57,75 s / 361,43 MiB | 4,827 / 1,168 ms | 5,305 / 5,309 ms | 1×4 e repetição 2×2 reprovaram recortes RTP nesse patamar. |
| Pass-through G.729, 4 vCPUs | c500 legado, 10 CAPS/60 s e RTP amostral | 2×2 c496 | 10,000 / 60 s | 54,61 s / 363,73 MiB | 3,625 / 3,119 ms | 4,803 / 4,805 ms | −21,51% de CPU por pacote e +10,39% de RSS em um par válido. O 2×2 repetiu a aprovação. c520 reprovou a cauda RTP. |
| Pass-through G.729, 8 vCPUs | Controle 1×8 equivalente ao 2×4 | 1×8 c496 | 10,000 / 60 s | 117,28 s / 334,54 MiB | 7,209 / 3,143 ms | 14,388 / 14,391 ms | 2×4 teve medição inválida por ordem SIP/NG e uma inversão RTP. |
| Transcoding Standard e Luminor | c200 legado por engine a 10 CAPS/60 s | Capacidade completa pendente | — | — | — | — | O canário multi-instância reprovou 10 de 232 verificações tonais em cada engine. |

**Hostinger.** As referências de concorrência legadas foram c2000 Bridge, c1000 PCMU, c1000 G.729, c100 Standard e c100 Luminor, em três janelas de 1.800 s a 10 CAPS. O Perfil F adiciona PostgreSQL e a observabilidade e reserva apenas duas vCPUs para o SBC. A campanha a seguir mede taxa mista com sessões curtas. Ela inclui duas classes simultâneas e usa pico NG amostrado para a concorrência.

| Cenário no Perfil F | Referência anterior | Controle ou candidata | Pico / CAPS / janela | CPU do slice / memória | p99 interno Bridge / transcode | Situação |
| --- | --- | --- | --- | --- | --- | --- |
| Mistura corrigida Bridge + Standard | Perfil F histórico 117 sessões no pico a 16+16 CAPS/300 s | Standard Reference | 98 / 13+13 / 300 s | 160,302 s / 879,16 MiB | 4,640 / 4,635 ms | PASS exploratório. O próximo patamar, 14+14 CAPS, excedeu 5 ms após três tentativas com a fixture corrigida. |
| Mistura corrigida Bridge + Luminor | Controle Standard corrigido na mesma oferta | Luminor Optimized | 96 / 13+13 / 300 s | 173,362 s / 880,08 MiB | 8,561 / 10,207 ms | FAIL de latência. Mídia, CDR e drenagem passaram. A ordem inversa ficou abaixo do espaço mínimo de captura exigido. |

[Evidência e limites da Hostinger](HOSTINGER-RC2-BYE.md#controle-corrigido-a-26-caps)

**AWS Lightsail.** A prova atual foi de disponibilidade e inventário funcional. O host oferece duas vCPUs e 939 MiB totais. A série de créditos segue indisponível por permissão. A tabela de referências históricas preserva a classificação experimental de Bridge c625, PCMU c50, G.729 c500, Standard c100 e Luminor c100. Todos usaram 10 CAPS por 60 s. Nenhuma dessas referências entrou no comparativo atual de capacidade do SBC completo. [Bancada e referências](#aws-lightsail)

## Recomendação do ciclo

Use o Perfil F Standard de uma instância como referência reproduzível na Hostinger. Com a fixture corrigida, o Standard passou a 13+13 CAPS e reprovou a 14+14 CAPS. O Luminor reprovou a latência interna em 13+13 CAPS. A variante de poller 16 segue inconclusiva por latência e variabilidade. No Ryzen, o 4×1 é a candidata de concorrência Bridge pelo c752/300 s e o 2×2 é a candidata de eficiência pelos dois pares c688/90 s. Em pass-through, mantenha 2×2 em G.729 de quatro vCPUs como candidata e PCMU 2×2 como evidência exploratória de uma aprovação. O G.729 com oito vCPUs só aprovou o controle 1×8, e o transcoding multi-instância precisa corrigir o gate tonal G.729 antes de nova carga. Na Lightsail, o escopo permanece funcional até haver infraestrutura de carga. [Comparação corrigida](HOSTINGER-RC2-BYE.md#luminor-corrigido-na-mesma-oferta-de-26-caps)

A correlação dos três BYEs que receberam 408 localizou a falha na fixture de recepção de ACK. O par corrigido de 26 CAPS registrou steal e iowait maiores no braço Luminor. A reprovação é válida para a rodada observada. A capacidade de atribuir o delta de CPU à troca de biblioteca depende de uma nova janela comparável e do espaço para preservar os artefatos. [Diagnóstico e gates](HOSTINGER-RC2-BYE.md)

### Caminho de integração e reversão

1. Fechar os gates de capacidade, mídia e recuperação da topologia Bridge selecionada, com orçamento idêntico para o controle. Para o 2×2, o c688 está qualificado na janela curta. As janelas independentes de 30 minutos e o soak do produto seguem na matriz de homologação.
2. Preparar a ativação opt-in em uma revisão separada da configuração. O mapa de set, porta NG e unidade deve ser o mesmo para roteamento, Node Agent, API e health. A validação verifica associação estável do diálogo ao set, inventário por daemon e rejeição de destinos fora do perfil.
3. Exercitar a reversão com chamadas ativas no laboratório. Publicar o perfil de referência para novos diálogos, conservar os sets das chamadas existentes até a drenagem e verificar que todos os endpoints esperados respondem com zero sessões antes de remover as instâncias experimentais. Preservar a continuidade do CDR e o inventário durante a troca.
4. Gerar o pacote reproduzível do perfil aprovado com versões, hashes de código e runtime, configuração aplicada e prova funcional da ida e da reversão. A promoção para produção depende dos critérios do plano mestre. [Matriz de homologação](../COMPLETION_CRITERIA.md)
