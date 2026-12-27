# Matriz de topologias RTPengine no Docker do Ryzen

A campanha usa o Ryzen 9 5950X com Docker isolado em WSL2, kernel `6.6.87.2-microsoft-standard-WSL2`. A imagem e o runtime do ensaio estão fixados no [procedimento de reprodução](../candidate/README.md#bancada-dedicada-para-capacidade). Cada rodada sela o inventário de CPUs do guest e verifica portas NG, instâncias por PID, workers, afinidade, mídia e drenagem. A carga permanece no loopback privado. O Windows hospeda outros contêineres, e a afinidade do ensaio identifica recursos do guest sob carga compartilhada.

## Bridge PCMA com quatro vCPUs SBC

Primeiro bloco com alvo c128, 10 CAPS, 30 s, quatro shards, captura contínua gzip, margem amostral e intervalo pré-BYE. O SBC usa as vCPUs 16, 18, 20 e 22, o SIPp usa 24, 26, 28 e 30 e a instrumentação usa 10, 12 e 14. As vCPUs usadas pertencem a grupos SMT distintos no inventário apresentado ao contêiner. A primeira ordem é 4×1 → 1×4 → 2×2. Com as três medidas aprovadas, os próximos blocos devem alternar a ordem para que cada braço ocupe cada posição uma vez.

| Topologia | Alvo e média SIP ativa | Chamadas concluídas | CAPS | Janela | CPU RTPengine por pacote NG | CPU contêiner por pacote NG | RSS do SBC | SIP p99 | RTP ida p95 / p99 | Jitter máx. de ingresso | Mídia |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 4×1 | 128 / 129,082 | 480 | 10,0 | 30 s | 16,873 µs | 45,538 µs | 225,41 MiB | 15,848 ms | 0,168 / 0,335 ms | 5,104 ms | Sete gates aprovados |
| 1×4 | 128 / 129,016 | 480 | 10,0 | 30 s | 32,754 µs | 71,726 µs | 123,39 MiB | 9,650 ms | 0,093 / 0,207 ms | 4,547 ms | Sete gates aprovados |
| 2×2 | 128 / 129,000 | 480 | 10,0 | 30 s | 21,224 µs | 52,033 µs | 160,66 MiB | 14,706 ms | 0,090 / 0,179 ms | 3,519 ms | Sete gates aprovados na repetição |

O 4×1 em `ccf61644` sustentou quatro daemons nas portas NG 22250–22253, com alvo de 32 chamadas por daemon e uma vCPU de mídia por daemon. O replay confirmou 1.228.802 registros de cabeçalhos, zero perdas, duplicações ou reordenação, 46.016 pares de payload amostral no mesmo diálogo e zero sessões residuais. As 336 direções completas tiveram 640 quadros por perna e intervalo mínimo de 143,051 ms do último quadro até BYE. O artefato da auditoria é `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i4-wire-gzip-quiet160-guard.ef1841bb/audit.cKn9GNxt`, SHA-256 do replay `387619e1df5575edcf3889d442fdb0aa37bfe0ad1cc9186ed257e930494e2919` e do inventário CPU `c968b2ad7715634d36f2f5cba55adf86d3789713a9a764b58ac6e735a4cbedd0`. O controle 1×4 tem o mesmo inventário e está em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i1-wire-gzip-quiet160-guard.54dac3e1/audit.1FlZxvYB`, SHA-256 do replay `45e7aca4a0da7a74ff0c29772cf85cb5f2a9e87ce03b90c2a352cc347afbd09b`. O 2×2 foi iniciado em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i2-wire-gzip-quiet160-guard.1050cc75`.

Na primeira tentativa 2×2 c128/30 s, as 480 chamadas drenaram e o replay contínuo aprovou 1.228.802 registros. O segundo recorte vinculou os 15.576 pares RTP ao diálogo, com payload íntegro e sem inversões de timestamp. O p99 de forwarding de ida atingiu 10,846 ms, acima do teto de 5 ms. O p99 de volta foi 3,515 ms. O sampler apontou um recuo de 1,4032 ms no intervalo do recorte, insuficiente para explicar o p99 de ida. O gate de resultado preserva `INVALID_MEASUREMENT`. Auditoria e diagnóstico em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i2-wire-gzip-quiet160-guard.1050cc75`. O 2×2 está sendo repetido com os mesmos parâmetros em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i2-wire-gzip-quiet160-guard.160b3a45`.

A repetição 2×2 passou com 1.228.802 registros, zero descartes, perdas, duplicação ou reordenação e 46.054 pares de payload vinculados ao diálogo. A captura de 336 direções completas confirmou 640 quadros por perna e mínimo de 146,209 ms entre fim da mídia e BYE. Em relação ao controle, o 2×2 usou 35,20% menos CPU RTPengine por pacote e 27,46% menos CPU de contêiner por pacote. O 4×1 usou 48,49% e 36,51% menos, respectivamente. O RSS aumentou 37,27 MiB em 2×2 e 102,02 MiB em 4×1. O pico amostrado do cgroup foi de 185,78/193,38/209,18 MiB em 1×4/2×2/4×1. A ocupação média amostrada nas vCPUs selecionadas foi de 8,339/3,462/3,962%. A carga concorrente e a ordem fixa limitam o resultado à triagem. O comparativo está em `audit.Ii7U3rzu/matrix-four.json` no diretório da repetição 2×2, SHA-256 `6c16ca3dd3f00e784d49cd1e924435e1caa48785a371a66bf537548753c778f5`.

## Orçamento de oito vCPUs e demais cenários

O [bloco anterior no Debian WSL](P4-BRIDGE-NATIVE-AND-EIGHT.md#matriz-completa-após-recuperação-do-debian) já verificou 1×8, 2×4, 4×2 e 8×1 a c128 por 30 s em ordem fixa. Reproduzir o bloco no Docker exige validar o capturador e o orçamento do gerador para oito shards. A comparação de escalas precisa considerar os 16 processos SIPp, o dobro do bloco de quatro vCPUs.

O primeiro 8×1 no Docker passou a c128/30 s, com média de 129,033 chamadas ativas, 480 chamadas concluídas a 10 CAPS e zero resíduos. A auditoria aprovou os sete gates, com 1.228.802 registros e 336 direções completas. Cada direção inteira teve 640 quadros por perna, com intervalo mínimo de 143,191 ms até BYE. CPU RTPengine de 18,144 µs por pacote, CPU total do contêiner de 54,458 µs por pacote, RSS do SBC de 369,83 MiB e pico amostrado do cgroup de 260,20 MiB. SIP p99 de 23,122 ms, RTP p95/p99 de 0,205/0,450 ms e jitter máximo de ingresso de 3,961 ms. O orçamento SBC acrescenta as vCPUs 0, 2, 4 e 6 aos quatro grupos iniciais. Os oito daemons permaneceram ativos nas portas NG 22250–22257 com 16 sessões alvo por instância. Evidência em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc8-i8-wire-gzip-quiet160-guard.d3662b41/audit.wGMX4YzR`, SHA-256 do replay `07d218de6e855ca5f3b99b2f47ddf413876e4bbe74fdbef7cfe48408dc575803`. Controle 1×8 em execução em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc8-i1-wire-gzip-quiet160-guard.c9b5be71`.

Bridge, pass-through PCMU e pass-through G.729 têm suporte no P4. O Standard e o Luminor têm ensaios de capacidade em instância única. Para transcodificação multi-instância, o overlay de seleção de sockets e as verificações de codec/payload precisam compor com a afinidade P4. Cada daemon deve comprovar a biblioteca carregada e preservar a associação RTP por diálogo e a qualidade decodificada nas duas direções. O canário misto existente usa um daemon. A comparação multi-instância precisa oferecer as mesmas classes a cada instância e medir a entrega por classe.

## Escala de quatro para oito vCPUs com gerador fixo

Em `cad0286e`, 2×2 e 2×4 rodaram com oito shards SIPp, 16 processos geradores, as mesmas quatro vCPUs de geração, fixtures, pools RTP, captura e 10 CAPS. Ambos completaram 480 chamadas e sustentaram em média 129,000 sessões SIP por 30 s com alvo c128. Os sete gates de cada braço passaram e a drenagem deixou zero resíduos.

| Métrica no primeiro par 2×2 → 2×4 | 4 vCPUs, 2×2 | 8 vCPUs, 2×4 |
| --- | ---: | ---: |
| CPU RTPengine por pacote NG | 20,822 µs | 27,838 µs |
| CPU RTPengine por chamada ativa e segundo | 2.066,3 µs | 2.764,0 µs |
| CPU SIPp por pacote NG | 29,845 µs | 30,934 µs |
| CPU contêiner por pacote NG | 56,672 µs | 64,291 µs |
| RSS SBC | 160,25 MiB | 168,00 MiB |
| SIP p95 / p99 | 2,360 / 14,885 ms | 1,724 / 19,246 ms |
| RTP ida p95 / p99 | 0,151 / 0,286 ms | 0,047 / 0,062 ms |
| Jitter máx. ingresso / egresso | 3,519 / 3,519 ms | 3,518 / 3,519 ms |

No braço de oito vCPUs, CPU RTPengine por pacote aumentou 33,70%, CPU total do contêiner aumentou 13,44% e custo SIPp aumentou 3,65%. RTP p99 caiu 0,224 ms e SIP p99 subiu 4,361 ms. Houve margem para progredir acima de c128 em ambos os braços. A ordem inversa e a progressão de concorrência são necessárias para julgar a escala em carga maior. O comparativo está em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc8-i2-shards8-wire-gzip-quiet160-guard.be434db4/audit.aOxen540/cpu-budget-comparison.json`, SHA-256 `92809f9d6480b63b68a8a38325442605e0b6ea5dab217c7977c95ab47835f5f7`.

A inversa passou nos sete gates em ambos os braços, com 480 chamadas concluídas por braço a 10 CAPS e 129,000 ativas em média. Em 2×2/2×4, CPU RTPengine de 17,566/26,913 µs por pacote, CPU total do contêiner de 48,371/62,182 µs por pacote, RSS de 160,75/165,25 MiB, SIP p95/p99 de 1,741/26,689 e 1,696/15,137 ms e RTP de ida p95/p99 de 0,122/0,205 e 0,055/0,075 ms. O jitter máximo de ingresso foi de 3,519 ms em ambos. Oito vCPUs aumentaram CPU RTPengine por pacote em 53,21%, CPU de contêiner em 28,55% e CPU SIPp por pacote em 18,15%, com RTP p99 0,130 ms menor. Nos dois pares curtos, quatro vCPUs foram mais econômicas e oito tiveram RTP p99 menor. O efeito de SIP p99 mudou de sinal. O máximo sustentado permanece em aberto. SHA-256 do comparativo da inversa `7a0b5c9357e64d9374dcb91eb1bd148cf0f9eed52501254660879b229e8b410e`. [Diretórios](../EXECUTION_STATE.json)

### Patamar c256/60 s

O 2×2 passou a 10 CAPS, com 908 chamadas concluídas, 257,0 chamadas ativas em média, zero resíduos e sete gates aprovados. CPU RTPengine de 43,373% de um núcleo, RSS de 172,00 MiB, SIP p95/p99 de 1,832/4,286 ms, RTP de ida p95/p99 de 0,083/0,151 ms e jitter máximo de ingresso de 6,392 ms. O maior uso por processo SIPp foi de 3,644% de um núcleo. O replay confirmou 4.648.962 registros contínuos sem perdas, duplicações ou reordenação. As 680 direções completas tiveram 1.280 quadros por perna e mínimo de 143,920 ms até BYE. SHA-256 do replay `ce7f1da59e166e656c42565cbee66d6ad32dc622aa95d49e616e7d4b9bd6172f`. [Diretórios](../EXECUTION_STATE.json)

O 2×4 passou com 908 chamadas, 257,0 ativas em média, 10 CAPS, sete gates e zero resíduos. O mesmo gerador de oito shards, os cenários SIPp, o calendário e os pools NG foram verificados pelo comparador de escala.

| Métrica em c256/60 s na ordem 2×2 → 2×4 | 4 vCPUs | 8 vCPUs |
| --- | ---: | ---: |
| CPU RTPengine por pacote NG | 16,942 µs | 26,448 µs |
| CPU RTPengine por chamada ativa e segundo | 1.687,7 µs | 2.634,7 µs |
| CPU SIPp por pacote NG | 21,259 µs | 26,428 µs |
| CPU contêiner por pacote NG | 41,810 µs | 56,546 µs |
| RSS SBC | 172,00 MiB | 178,25 MiB |
| SIP p95 / p99 | 1,832 / 4,286 ms | 1,744 / 6,837 ms |
| RTP ida p95 / p99 | 0,083 / 0,151 ms | 0,085 / 0,362 ms |
| Jitter máx. de ingresso | 6,392 ms | 4,547 ms |

O custo do RTPengine aumentou 56,11% com oito vCPUs, o do SIPp aumentou 24,32% e o do contêiner aumentou 35,24%. RTP p99 aumentou 0,211 ms e jitter máximo de ingresso caiu 1,845 ms. A diferença de CPU manteve o sinal de c128. A diferença de RTP p99 mudou a este patamar. É a primeira ordem c256, com carga compartilhada e ainda abaixo de um limite demonstrado. SHA-256 de `cpu-budget-comparison.json` `537946543c9fdf5ec4c227702664aedb2a513beabcd54a851e0e1f5d95fa3de5`. [Diretórios](../EXECUTION_STATE.json)

### Patamar c504/60 s

O 2×4 passou nos sete gates a 10 CAPS com 1.156 chamadas concluídas, 505,017 chamadas ativas em média e zero resíduos. A auditoria verificou 11.652.482 registros contínuos sem perdas, duplicações ou reordenação. Nas 184 direções inteiramente observadas, houve 2.520 quadros por perna e no mínimo 145,304 ms do último quadro até o BYE. CPU RTPengine foi de 129,729% de um núcleo somando os daemons, RSS de 197,75 MiB, SIP p99 de 24,416 ms, RTP p95/p99 de 0,060/0,082 ms e jitter máximo de ingresso de 4,546 ms. O processo SIPp mais ocupado usou 8,576% de um núcleo. Dez avisos internos do SIPp foram avaliados pela captura independente aprovada. SHA-256 do replay `e548cac9e9de2c226e4501a3ed0d5ac3e9ed880fe3bfdf85e3de56d08caeb3f2`. O 2×2 correspondente iniciou no mesmo perfil. [Diretórios](../EXECUTION_STATE.json)

O 2×2 correspondente passou nos sete gates com as mesmas 1.156 chamadas concluídas a 10 CAPS, média de 505,017 chamadas ativas e zero resíduos. A ordem foi 2×4 → 2×2 com o gerador de oito shards fixo.

| Métrica em c504/60 s | 4 vCPUs, 2×2 | 8 vCPUs, 2×4 |
| --- | ---: | ---: |
| CPU RTPengine por pacote NG | 17,274 µs | 25,738 µs |
| CPU SIPp por pacote NG | 19,803 µs | 23,939 µs |
| CPU contêiner por pacote NG | 40,314 µs | 52,852 µs |
| RSS SBC | 192,50 MiB | 197,75 MiB |
| SIP p95 / p99 | 2,321 / 16,299 ms | 2,050 / 24,416 ms |
| RTP ida p95 / p99 | 0,297 / 0,475 ms | 0,060 / 0,082 ms |
| Jitter máx. de ingresso | 4,548 ms | 4,546 ms |

Oito vCPUs usaram mais 49,00% de CPU do RTPengine por pacote e mais 31,10% de CPU de contêiner por pacote. O RTP p99 foi 0,393 ms menor e o SIP p99 aumentou 8,117 ms. SHA-256 da comparação `94c19c48c6c8b2048d28442974cfec2204d6e3757b98b6dcdb629f87981847e5`. [Diretórios](../EXECUTION_STATE.json)

A ordem inversa 2×2 → 2×4 também passou nos sete gates, com 1.156 chamadas por braço a 10 CAPS, média de 505,017 chamadas SIP e zero resíduos. O replay aprovou 11.652.482 registros contínuos por braço.

| SBC na ordem inversa | CPU RTPengine (µs/pacote) | CPU cgroup (µs/pacote) | CPU SIPp (µs/pacote) | RSS (MiB) | SIP p99 (ms) | RTP p95 / p99 (ms) | Jitter máximo (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 vCPUs, 2×2 | 18,290 | 41,607 | 20,120 | 191,00 | 24,425 | 0,188 / 0,345 | 4,547 |
| 8 vCPUs, 2×4 | 24,712 | 51,112 | 23,253 | 196,75 | 20,510 | 0,064 / 0,095 | 4,549 |

Em oito vCPUs, a CPU por pacote aumentou 35,11% no RTPengine e 22,84% no cgroup. O RTP p99 caiu 0,250 ms e o SIP p99 caiu 3,915 ms. Nas duas ordens, quatro vCPUs usaram menos CPU e oito tiveram RTP p99 menor, com a mesma entrega de chamadas. O SIP p99 mudou de sentido. Avance com quatro vCPUs para medir concorrência e preserve oito como controle de latência. O SHA-256 do comparativo inverso é `2bafe921b9d4832f097e95c3cd0a4a5cf242fcd175296c430fceca891be9bbb2`. [Diretórios](../EXECUTION_STATE.json)

### Refinamento acima de c504

O pré-teste de c752/60 s encerrou antes de gerar carga porque o diálogo tem 75,2 s de mídia a 10 CAPS. A rodada c752/90 s manteve 2×2, oito shards, pré-BYE e margem. Completou 1.704 chamadas a 10 CAPS, média de 753,072 simultâneas e zero resíduos. O SBC usou 17,294 µs de CPU RTPengine por pacote e RSS pico de 213,00 MiB. SIP p99 foi 15,416 ms. Os três recortes RTP registraram p99 de 0,248, 8,172 e 0,450 ms.

A medição original ficou `INVALID_MEASUREMENT` no gate de mídia por fluxo. No segundo recorte, 13 direções nos shards 1, 3 e 5, associados ao daemon NG 22251, tiveram p95 RTP acima de 5 ms. O pior p95 individual foi 11,235 ms. Os pacotes pareados do recorte tiveram payload coincidente. Os três recuos de offset identificados no sampler ficaram fora desse recorte. Os daemons 22250 e 22251 consumiram em média 66,517% e 63,539% de um núcleo na janela. A causa das caudas de latência permanece indeterminada entre o dataplane e o escalonamento da bancada. O refinamento c632/90 s começou com a mesma topologia e taxa. O replay offline de c752 usa a vCPU 8, fora do cpuset do ensaio, com leitura no mesmo volume de evidência. [Diretórios](../EXECUTION_STATE.json)

A auditoria convencional de c752 aprovou o manifesto, a contagem DELETE, os três recortes de payload e 25.628.162 registros de cabeçalhos. A análise contínua encontrou zero pares ausentes, duplicações ou reordenações. O menor intervalo observado até BYE foi 144,060 ms nas direções com diálogos completos. O gate de resultado preservou `INVALID_MEASUREMENT` pelo p95 por fluxo.

O refinamento 2×2 c632/90 s passou nos sete gates. Completou 1.584 chamadas a 10 CAPS, média de 633,006 simultâneas e zero resíduos. A CPU RTPengine foi 16,841 µs por pacote, RSS 204,75 MiB, SIP p99 23,354 ms e jitter de ingresso máximo 4,689 ms. RTP p99 foi 0,637, 1,359 e 1,166 ms nos três recortes. O replay de 20.021.762 registros teve zero perdas detectadas, duplicações ou reordenações. O intervalo mínimo até BYE foi 143,818 ms em 528 direções completas. c632/90 s é o maior patamar aprovado nesta série 2×2 com captura contínua. SHA-256 do replay `1ccf6137f4e3e5d990eb1acd56e0f6e59e4fda6983a62f3a2e81b3c5e031e425`.

O canário 4×1 c128/30 s com oito shards passou nos sete gates. Completou 480 chamadas a 10 CAPS com zero resíduos, CPU RTPengine de 17,025 µs por pacote, RSS de 227,27 MiB, SIP p99 de 32,176 ms, RTP p99 de 0,300 ms e jitter de ingresso máximo de 3,519 ms. O mesmo perfil entrou em c752/90 s para comparar a latência por fluxo. [Diretórios](../EXECUTION_STATE.json)

O 4×1 c752/90 s completou 1.704 chamadas, média de 753,011 simultâneas a 10 CAPS e zero resíduos. Usou 14,420 µs de CPU RTPengine por pacote, RSS 279,77 MiB, SIP p99 de 24,386 ms e jitter de ingresso de 5,220 ms. O RTP p99 dos três recortes foi 3,600, 1,656 e 7,287 ms. O terceiro recorte teve 123 direções com p95 acima de 5 ms e máximo de 9,772 ms. Os recuos de offset observados ficaram fora dos três recortes. A rodada permanece `INVALID_MEASUREMENT` pelo gate por fluxo. Em c752, o delta bruto de CPU de 4×1 sobre 2×2 foi −16,62% com mais 66,77 MiB de RSS. Ambos os braços ficaram inelegíveis para a comparação de capacidade com qualidade. [Diretórios](../EXECUTION_STATE.json)

Em 4×1, o replay aprovou 25.628.162 registros de cabeçalho com zero perdas detectadas, duplicações e reordenações. Em 288 direções de diálogos íntegros, o intervalo mínimo até BYE foi 139,217 ms. A rodada aprovou manifesto, contabilidade DELETE e payload nos três recortes. O gate por fluxo preservou a invalidação final. Avalie 4×1 em c632/90 s com o mesmo gerador e compare com o 2×2 aprovado nesse patamar.

O primeiro 4×1 c632/90 s concluiu 1.584 chamadas, com 633,403 SIP ativas em média, 10,0111 CAPS e zero resíduos. CPU e RSS diagnósticos foram 13,644 µs por pacote e 271,39 MiB. O gate NG ficou inválido. A resposta do DELETE apareceu 4,460 ms antes do pedido no timestamp e no registro seguinte da captura. O offset medido recuou 4,7007 ms no intervalo. Os recortes tiveram p99 de 0,944, 0,766 e 0,621 ms. A auditoria mantém o braço fora da comparação com o 2×2 aprovado. [Diretórios](../EXECUTION_STATE.json)

A repetição 4×1 em c632/90 s passou nos sete gates, com 1.584 chamadas, 633,017 ativas em média, 10,011 CAPS e zero resíduos. O verificador confirmou identidade da imagem, hashes de fontes e runtime, afinidades, configuração da captura e oferta entregue com diferença inferior a 1%. Ambos os braços aprovaram 20.021.762 registros, sem perda detectada, duplicação ou reordenação. Em 4×1, 528 direções qualificadas tiveram no mínimo 141,672 ms até BYE. SHA-256 do replay 4×1 `86e060130bfcbb8cfaf1b2bb5901364a6563129a8235b9b39b85b42b69bb5c73`.

| Topologia | CPU RTPengine µs/pacote | CPU contêiner µs/pacote | RSS SBC MiB | Pico amostrado contêiner MiB | SIP p99 ms | RTP p99 em três recortes ms | Jitter ingresso máximo ms |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| 2×2 | 16,841 | 37,575 | 204,75 | 457,87 | 23,354 | 0,637 / 1,359 / 1,166 | 4,689 |
| 4×1 | 15,450 | 35,697 | 270,02 | 470,29 | 28,212 | 1,046 / 0,940 / 0,732 | 4,661 |

Em um par elegível na ordem 2×2 → 4×1, o 4×1 usou 8,26% menos CPU RTPengine por pacote e 5,00% menos CPU do contêiner por pacote. O RSS do SBC aumentou 65,27 MiB e o SIP p99 aumentou 4,858 ms. O c632/90 s segue como máximo aprovado para ambos no bloco. A inversão da ordem e a faixa entre c632 e c752 continuam abertas. [Artefatos](../EXECUTION_STATE.json)

### Patamar intermediário c688/90 s

O 2×2 passou nos sete gates e fechou 1.640 chamadas a 10 CAPS, com média de 689,011 ativas e zero resíduos. Teve 16,708 µs de CPU RTPengine por pacote, 37,742 µs de CPU do contêiner por pacote, RSS SBC de 208,00 MiB e pico amostrado no cgroup de 488,56 MiB. SIP p95/p99 foi 2,486/22,778 ms. Os recortes RTP tiveram p99 de 0,285, 0,696 e 0,887 ms, com jitter de ingresso máximo de 4,073 ms. O maior consumo médio de um processo SIPp foi 9,730% de um núcleo. Os daemons usaram 57,393% e 57,573% de um núcleo, respectivamente.

A captura contínua aprovou 22.566.402 registros com zero perda detectada, duplicação ou reordenação. As 416 direções integralmente contidas na janela registraram 3.440 quadros por perna e intervalo mínimo de 142,361 ms até BYE. O replay confirma o maior patamar aprovado em 2×2 nesta série de 90 s. SHA-256 do replay `c583d01b8fb7a1ee3248bed5930a893293e884e3a6c6797737b93a841d6667f2`. [Diretórios](../EXECUTION_STATE.json)

O 4×1 também passou nos sete gates, com 1.640 chamadas a 10 CAPS, 689,022 ativas em média e zero resíduos. O verificador aprovou as identidades dos braços e a paridade da carga entregue. O replay auditou os mesmos 22.566.402 registros, com zero perda detectada, duplicação ou reordenação. O mínimo até BYE foi de 145,440 ms em 416 direções completas. SHA-256 do replay `a724490d357727f5f62a91b57bd339073fafe951bc53478c09be377713819600`.

| Topologia | CPU RTPengine µs/pacote | CPU contêiner µs/pacote | RSS SBC MiB | Pico amostrado contêiner MiB | SIP p99 ms | RTP p99 em três recortes ms | Jitter ingresso máximo ms |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| 2×2 | 16,708 | 37,742 | 208,00 | 488,56 | 22,778 | 0,285 / 0,696 / 0,887 | 4,073 |
| 4×1 | 14,494 | 33,908 | 274,27 | 505,73 | 25,510 | 0,789 / 0,684 / 0,615 | 4,548 |

No par 2×2 → 4×1, o 4×1 usou 13,25% menos CPU RTPengine e 10,16% menos CPU do contêiner por pacote. O RSS subiu 66,27 MiB. Os quatro daemons usaram cerca de 25% de um núcleo cada, com 172–173 sessões por daemon. O ganho de CPU tem o mesmo sinal de c632, com a mesma ordem nos dois patamares. O maior patamar aprovado em ambos é c688/90 s. C752 excedeu o p95 RTP por fluxo em ambas as topologias. [Artefatos](../EXECUTION_STATE.json)
