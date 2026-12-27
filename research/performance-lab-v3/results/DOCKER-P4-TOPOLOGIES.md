# Matriz de topologias RTPengine no Docker do Ryzen

A campanha usa o Ryzen 9 5950X com Docker isolado em WSL2, kernel `6.6.87.2-microsoft-standard-WSL2`. A imagem e o runtime do ensaio estão fixados no [procedimento de reprodução](../candidate/README.md#bancada-dedicada-para-capacidade). Cada rodada sela o inventário de CPUs do guest e verifica portas NG, instâncias por PID, workers, afinidade, mídia e drenagem. A carga permanece no loopback privado. O Windows hospeda outros contêineres, e a afinidade do ensaio identifica recursos do guest sob carga compartilhada.

Na notação N×W, N é o número de daemons RTPengine e W é o número de pollers de mídia por daemon. O executor também registra as threads auxiliares e a afinidade de cada processo. Os orçamentos de quatro e oito CPUs referem-se às vCPUs do guest.

## Patamares aprovados na pesquisa local

| Ambiente no Ryzen | Cenário e perfil | Alvo diretamente aprovado | CAPS | Janela | Cobertura |
| --- | --- | ---: | ---: | ---: | --- |
| Docker WSL2 | Bridge PCMA 1×4 e 2×2, quatro vCPUs, pré-BYE | 500 | 10 | 300 s | Um par, cabeçalhos contínuos e payload amostral |
| Docker WSL2 | Bridge PCMA 4×1, quatro vCPUs | 128 | 10 | 30 s | Cabeçalhos contínuos e payload amostral |
| Docker WSL2 | Bridge PCMA 1×8, 2×4, 4×2 e 8×1, oito vCPUs | 128 | 10 | 30 s | Um bloco, cabeçalhos contínuos e payload amostral |
| Docker WSL2 | Pass-through PCMU 1×4 e 2×2, quatro vCPUs | 252 | 10 | 60 s | Um par, cabeçalhos contínuos e payload amostral |
| Docker WSL2 | Pass-through PCMU 1×8, 2×4, 4×2 e 8×1, oito vCPUs | 128 | 10 | 30 s | Um bloco, cabeçalhos contínuos e payload amostral |
| Docker WSL2 | Pass-through G.729 1×4 e 2×2, quatro vCPUs | 252 | 10 | 60 s | Duas ordens, cabeçalhos contínuos e payload amostral |
| Docker WSL2 | Pass-through PCMU e G.729 4×1, quatro vCPUs | 252 | 10 | 60 s | Cabeçalhos contínuos e três recortes de payload por codec |
| Docker WSL2 | Pass-through G.729 1×8, 2×4, 4×2 e 8×1, oito vCPUs | 128 | 10 | 30 s | Um bloco, cabeçalhos contínuos e payload amostral |
| Docker WSL2 | Standard PCMA ↔ G.729 1×4, poller-size 16 e 128 | 150 | 10 | 30 s | Tons decodificados |
| Docker WSL2 | Luminor PCMA ↔ G.729 1×4, poller-size 128 | 150 | 10 | 30 s | Tons decodificados |
| Docker WSL2 | Standard e Luminor PCMA ↔ G.729 1×8, poller-size 128 | 16 | 4 | 30 s | Canários com tons decodificados |
| Debian WSL2 | Bridge PCMA, referência P10 sem P4 | 1.250 | 10 | 60 s | Capturas RTP amostrais e conciliação SIP/NG, escopo P10 |

A coleta das modalidades PCMA e codecs no Docker, com os replays de sinalização e mídia, está no [histórico da candidata](../candidate/README.md). A prova de 1.250 chamadas tem executor e cobertura próprios. A capacidade sustentada e a recomendação comercial continuam pendentes em todos os perfis desta tabela. [Resultados P10](../capacity/README.md#diagnóstico-c1250-no-wsl2)

## Bridge PCMA com quatro vCPUs SBC

Primeiro bloco com alvo c128, 10 CAPS, 30 s, quatro shards, captura contínua gzip, margem amostral e intervalo pré-BYE. O SBC usa as vCPUs 16, 18, 20 e 22, o SIPp usa 24, 26, 28 e 30 e a instrumentação usa 10, 12 e 14. As vCPUs usadas pertencem a grupos SMT distintos no inventário apresentado ao contêiner. A primeira ordem é 4×1 → 1×4 → 2×2. Com as três medidas aprovadas, os próximos blocos devem alternar a ordem para que cada braço ocupe cada posição uma vez.

| Topologia | Alvo e média SIP ativa | Chamadas concluídas | CAPS | Janela | CPU RTPengine por pacote NG | CPU contêiner por pacote NG | RSS do SBC | SIP p99 | RTP ida p95 / p99 | Jitter máx. de ingresso | Mídia |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 4×1 | 128 / 129,082 | 480 | 10,0 | 30 s | 16,873 µs | 45,538 µs | 225,41 MiB | 15,848 ms | 0,168 / 0,335 ms | 5,104 ms | Sete gates aprovados |
| 1×4 | 128 / 129,016 | 480 | 10,0 | 30 s | 32,754 µs | 71,726 µs | 123,39 MiB | 9,650 ms | 0,093 / 0,207 ms | 4,547 ms | Sete gates aprovados |
| 2×2 | 128 / 129,000 | 480 | 10,0 | 30 s | 21,224 µs | 52,033 µs | 160,66 MiB | 14,706 ms | 0,090 / 0,179 ms | 3,519 ms | Sete gates aprovados na repetição |

O 4×1 em `ccf61644` sustentou quatro daemons nas portas NG 22250–22253, com alvo de 32 chamadas por daemon e uma vCPU de mídia por daemon. O replay confirmou 1.228.802 registros de cabeçalhos, zero perdas, duplicações ou reordenação, 46.016 pares de payload amostral no mesmo diálogo e zero sessões residuais. As 336 direções completas tiveram 640 quadros por perna e intervalo mínimo de 143,051 ms do último quadro até BYE. O artefato da auditoria é `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i4-wire-gzip-quiet160-guard.ef1841bb/audit.cKn9GNxt`, SHA-256 do replay `387619e1df5575edcf3889d442fdb0aa37bfe0ad1cc9186ed257e930494e2919` e do inventário CPU `c968b2ad7715634d36f2f5cba55adf86d3789713a9a764b58ac6e735a4cbedd0`. O controle 1×4 tem o mesmo inventário e está em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i1-wire-gzip-quiet160-guard.54dac3e1/audit.1FlZxvYB`, SHA-256 do replay `45e7aca4a0da7a74ff0c29772cf85cb5f2a9e87ce03b90c2a352cc347afbd09b`. O 2×2 foi iniciado em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i2-wire-gzip-quiet160-guard.1050cc75`.

Na primeira tentativa 2×2 c128/30 s, as 480 chamadas drenaram e o replay contínuo aprovou 1.228.802 registros. O segundo recorte vinculou os 15.576 pares RTP ao diálogo, com payload íntegro e sem inversões de timestamp. O p99 de forwarding de ida atingiu 10,846 ms, acima do teto de 5 ms. O p99 de volta foi 3,515 ms. O sampler apontou um recuo de 1,4032 ms no intervalo do recorte, insuficiente para explicar o p99 de ida. O gate de resultado preserva `INVALID_MEASUREMENT`. Auditoria e diagnóstico em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i2-wire-gzip-quiet160-guard.1050cc75`. A repetição 2×2 com os mesmos parâmetros está em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc4-i2-wire-gzip-quiet160-guard.160b3a45`.

A repetição 2×2 passou com 1.228.802 registros, zero descartes, perdas, duplicação ou reordenação e 46.054 pares de payload vinculados ao diálogo. A captura de 336 direções completas confirmou 640 quadros por perna e mínimo de 146,209 ms entre fim da mídia e BYE. Em relação ao controle, o 2×2 usou 35,20% menos CPU RTPengine por pacote e 27,46% menos CPU de contêiner por pacote. O 4×1 usou 48,49% e 36,51% menos, respectivamente. O RSS aumentou 37,27 MiB em 2×2 e 102,02 MiB em 4×1. O pico amostrado do cgroup foi de 185,78/193,38/209,18 MiB em 1×4/2×2/4×1. A ocupação média amostrada nas vCPUs selecionadas foi de 8,339/3,462/3,962%. A carga concorrente e a ordem fixa limitam o resultado à triagem. O comparativo está em `audit.Ii7U3rzu/matrix-four.json` no diretório da repetição 2×2, SHA-256 `6c16ca3dd3f00e784d49cd1e924435e1caa48785a371a66bf537548753c778f5`.

## Bridge PCMA com oito vCPUs SBC

O [bloco anterior no Debian WSL](P4-BRIDGE-NATIVE-AND-EIGHT.md#matriz-completa-após-recuperação-do-debian) já verificou 1×8, 2×4, 4×2 e 8×1 a c128 por 30 s em ordem fixa. Reproduzir o bloco no Docker exige validar o capturador e o orçamento do gerador para oito shards. A comparação de escalas precisa considerar os 16 processos SIPp, o dobro do bloco de quatro vCPUs.

O primeiro 8×1 no Docker passou a c128/30 s, com média de 129,033 chamadas ativas, 480 chamadas concluídas a 10 CAPS e zero resíduos. A auditoria aprovou os sete gates, com 1.228.802 registros e 336 direções completas. Cada direção inteira teve 640 quadros por perna, com intervalo mínimo de 143,191 ms até BYE. CPU RTPengine de 18,144 µs por pacote, CPU total do contêiner de 54,458 µs por pacote, RSS do SBC de 369,83 MiB e pico amostrado do cgroup de 260,20 MiB. SIP p99 de 23,122 ms, RTP p95/p99 de 0,205/0,450 ms e jitter máximo de ingresso de 3,961 ms. O orçamento SBC acrescenta as vCPUs 0, 2, 4 e 6 aos quatro grupos iniciais. Os oito daemons permaneceram ativos nas portas NG 22250–22257 com 16 sessões alvo por instância. Evidência em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc8-i8-wire-gzip-quiet160-guard.d3662b41/audit.wGMX4YzR`, SHA-256 do replay `07d218de6e855ca5f3b99b2f47ddf413876e4bbe74fdbef7cfe48408dc575803`. Controle 1×8 em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc8-i1-wire-gzip-quiet160-guard.c9b5be71`.

A ordem 8×1 → 1×8 → 2×4 → 4×2 fechou com os sete gates em todos os braços, 480 chamadas concluídas a 10 CAPS por braço, 1.228.802 registros contínuos por braço e zero sessões residuais. O perfil usou oito shards, margem amostral, captura contínua e intervalo pré-BYE. O mínimo do último quadro até BYE variou de 140,893 a 161,288 ms. A concorrência média ficou entre 129,000 e 129,033.

| Topologia | CPU RTPengine por pacote | CPU contêiner por pacote | RSS SBC / pico amostrado cgroup | SIP p99 | RTP ida p95 / p99 | Jitter máx. de ingresso |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1×8 | 42,699 µs | 89,232 µs | 130,00 / 206,30 MiB | 9,399 ms | 0,105 / 0,219 ms | 3,518 ms |
| 2×4 | 32,338 µs | 75,740 µs | 167,00 / 214,42 MiB | 15,469 ms | 0,080 / 0,137 ms | 3,858 ms |
| 4×2 | 22,606 µs | 61,192 µs | 234,77 / 230,40 MiB | 23,137 ms | 0,128 / 0,239 ms | 0,548 ms |
| 8×1 | 18,144 µs | 54,458 µs | 369,83 / 260,20 MiB | 23,122 ms | 0,205 / 0,450 ms | 3,961 ms |

Em relação a 1×8, 2×4, 4×2 e 8×1 usaram 24,26%, 47,06% e 57,51% menos CPU RTPengine por pacote. O 8×1 acresceu 239,83 MiB de RSS e 13,723 ms de SIP p99. O 1×8 teve o menor SIP p99 e o 2×4 teve o menor RTP p99 de ida. O resultado cobre uma ordem no host compartilhado. Oito vCPUs e oito shards foram alterados juntos nesta campanha. O comparativo está em `E:/Luminor-SBC-evidence/docker-bridge-c128-w30-sbc8-i4-wire-gzip-quiet160-guard.f00206d0/audit.zN9YdJCC/matrix-eight.json`, SHA-256 `ddb3af196e4a32beada9beff9ea9c07c8b9498b6f798b0dfe50339ac9cceebd6`.

## Demais cenários

### Pass-through no Docker

O primeiro PCMU 4×1 c128/30 s concluiu 480 chamadas e drenou o SBC. O gate NG preservou `INVALID_MEASUREMENT`. O replay diagnóstico encontrou 1.440 pedidos distintos em 480 diálogos, com um `answer` 1,317 ms antes do `offer` pelo timestamp e depois dele na ordem dos registros. Ambos e o `delete` receberam ACK `ok` na mesma porta NG. O sampler mediu recuo de 2,0251 ms do relógio de parede no intervalo da inversão, ainda na rampa. A auditoria contínua associada a diálogos ficou indisponível nessa rodada. Os três recortes independentes de payload passaram. A evidência está em `E:/Luminor-SBC-evidence/docker-passthrough_g711-c128-w30-sbc4-i4-wire-gzip-quiet160-guard.e9b55349`. SHA-256 de `ng-clock-inversion.json` `cc8cbbdae31cabd2c27a21bc1e90448146b638dc3b56baea2d07c781d1853870`. O G.729 4×1 c128/30 s foi iniciado em `E:/Luminor-SBC-evidence/docker-passthrough_g729-c128-w30-sbc4-i4-wire-gzip-quiet160-guard.5c9fd93c`.

O G.729 4×1 c128/30 s passou nos sete gates. Foram 480 chamadas a 10 CAPS, 129,033 ativas em média, zero resíduos e 1.228.802 registros contínuos aprovados. CPU RTPengine de 13,922 µs por pacote NG, CPU de contêiner de 38,275 µs por pacote e RSS de 228,16 MiB. SIP p95/p99 de 1,858/27,312 ms, RTP de ida p95/p99 de 0,115/0,321 ms e jitter máximo de ingresso de 3,519 ms. Auditoria em `audit.NPiHPN9G`, SHA-256 do replay `1d67791c4b82b21054c6b7a161e011e3bd407fb2ec06a4ab8b961b9673c73fbc`. A repetição PCMU com o mesmo perfil está em `E:/Luminor-SBC-evidence/docker-passthrough_g711-c128-w30-sbc4-i4-wire-gzip-quiet160-guard.c40cc432`.

A repetição PCMU 4×1 c128/30 s passou nos sete gates. Completou 480 chamadas a 10 CAPS, sustentou 129,016 em média, drenou todas as sessões e aprovou 1.228.802 registros contínuos. CPU RTPengine de 14,118 µs por pacote NG, CPU de contêiner de 38,241 µs por pacote e RSS de 223,91 MiB. SIP p95/p99 de 1,901/22,987 ms, RTP de ida p95/p99 de 0,335/1,385 ms e jitter máximo de ingresso de 3,519 ms. O último pacote antecedeu BYE em pelo menos 144,952 ms nas direções completas. A auditoria `audit.SuUXKFe1` tem SHA-256 de replay `c88af92223cb895d3af9fd1e423af08dbd37972315fe643fe93c125c7ad2768f`.

O primeiro bloco completo PCMU c128/30 s passou a 10 CAPS na ordem 4×1 → 1×4 → 2×2, com 480 chamadas e sete gates por braço. O auditor conferiu afinidade, teto de carga, fontes e runtime.

| PCMU em quatro vCPUs | CPU RTPengine por pacote | CPU contêiner por pacote | RSS SBC | SIP p99 | RTP de ida p99 | Jitter máx. de ingresso |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1×4 | 25,259 µs | 55,390 µs | 128,39 MiB | 6,663 ms | 0,096 ms | 5,355 ms |
| 2×2 | 18,743 µs | 45,614 µs | 161,41 MiB | 22,922 ms | 0,171 ms | 3,519 ms |
| 4×1 | 14,118 µs | 38,241 µs | 223,91 MiB | 22,987 ms | 1,385 ms | 3,519 ms |

Frente ao 1×4, 2×2 e 4×1 usaram 25,80% e 44,11% menos CPU RTPengine por pacote. O 4×1 adicionou 95,52 MiB de RSS e 1,289 ms ao RTP p99 de ida. 1×4 mediu o menor SIP e RTP p99 deste bloco. Falta repetir com a ordem balanceada, no mesmo patamar de carga. O comparativo está em `E:/Luminor-SBC-evidence/docker-passthrough_g711-c128-w30-sbc4-i2-wire-gzip-quiet160-guard.8818c9e8/audit.2CUdWs4k/matrix-four-pcmu.json`, SHA-256 `8034a1b9fbabd2fd63e37ef123cdcc51c58ac3d9b3c3219ac3f55cefc31a0611`.

G.729 c128/30 s passou nos três braços na ordem 4×1 → 1×4 → 2×2, a 10 CAPS, com 480 chamadas por braço, sete gates e zero resíduos.

| G.729 em quatro vCPUs | CPU RTPengine por pacote | CPU contêiner por pacote | RSS SBC | SIP p99 | RTP de ida p99 | Jitter máx. de ingresso |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1×4 | 24,504 µs | 54,279 µs | 128,39 MiB | 6,628 ms | 0,063 ms | 3,519 ms |
| 2×2 | 17,586 µs | 43,974 µs | 161,91 MiB | 14,965 ms | 0,122 ms | 3,519 ms |
| 4×1 | 13,922 µs | 38,275 µs | 228,16 MiB | 27,312 ms | 0,321 ms | 3,519 ms |

Frente ao 1×4, 2×2 e 4×1 usaram 28,23% e 43,18% menos CPU RTPengine por pacote. O 4×1 adicionou 99,77 MiB de RSS e 20,684 ms de SIP p99. O comparativo está em `E:/Luminor-SBC-evidence/docker-passthrough_g729-c128-w30-sbc4-i2-wire-gzip-quiet160-guard.daae47ab/audit.QBclY9Nr/matrix-four-g729.json`, SHA-256 `747234c82b8c55ed29c046c7660ff0120d5b588de8e52b07e3ea756470f5441e`. PCMU e G.729 apontam 4×1 para próxima comparação de CPU em quatro vCPUs, com custos de memória e latência observados. A ordem fixa e o host compartilhado limitam a conclusão a triagem.

Em oito vCPUs, os canários 8×1 passaram a c128/30 s em PCMU e G.729. Cada braço completou 480 chamadas a 10 CAPS, aprovou 1.228.802 registros e drenou todos os diálogos.

| Pass-through em 8×1 | CPU RTPengine por pacote | CPU contêiner por pacote | RSS SBC | SIP p95 / p99 | RTP de ida p95 / p99 | Jitter máx. ingresso |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PCMU | 16,013 µs | 47,187 µs | 367,33 MiB | 2,031 / 23,217 ms | 0,230 / 0,313 ms | 3,345 ms |
| G.729 | 15,921 µs | 46,159 µs | 367,83 MiB | 1,963 / 14,816 ms | 0,141 / 2,778 ms | 3,519 ms |

Os canários 8×1 compõem os primeiros blocos de quatro braços no orçamento de oito vCPUs. As repetições balanceadas e a progressão de concorrência permanecem pendentes. [Diretórios](../EXECUTION_STATE.json)

Bridge, pass-through PCMU e pass-through G.729 têm suporte no P4. O Standard e o Luminor têm ensaios de capacidade em instância única. Para transcodificação multi-instância, o overlay de seleção de sockets e as verificações de codec/payload precisam compor com a afinidade P4. Cada daemon deve comprovar a biblioteca carregada e preservar a associação RTP por diálogo e a qualidade decodificada nas duas direções. O canário misto existente usa um daemon. A comparação multi-instância precisa oferecer as mesmas classes a cada instância e medir a entrega por classe.

### PCMU em oito vCPUs SBC

A ordem 8×1 → 1×8 → 2×4 → 4×2 aprovou os quatro braços em c128/30 s, com 480 chamadas a 10 CAPS, zero resíduos e 1.228.802 registros contínuos verificados por braço. O canário 8×1 precedeu os controles em cerca de 68 minutos. O auditor verificou a mesma imagem, fontes e topologia de CPU e o mesmo perfil de carga, com aproximadamente 12.802–12.813 pacotes/s no contador NG.

| Topologia | CPU RTPengine (µs/pacote) | CPU cgroup (µs/pacote) | RSS (MiB) | SIP p99 (ms) | RTP p95 / p99 (ms) | Jitter máximo de ingresso (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1×8 | 38,280 | 81,037 | 134,75 | 12,359 | 0,130 / 0,857 | 3,518 |
| 2×4 | 27,420 | 62,761 | 166,50 | 23,705 | 0,052 / 0,066 | 3,519 |
| 4×2 | 20,354 | 54,021 | 234,27 | 31,046 | 0,087 / 0,163 | 3,519 |
| 8×1 | 16,013 | 47,187 | 367,33 | 23,217 | 0,230 / 0,313 | 3,345 |

Em relação ao 1×8, a CPU RTPengine por pacote caiu 28,37% em 2×4, 46,83% em 4×2 e 58,17% em 8×1. O 8×1 acrescentou 232,58 MiB de RSS. O menor RTP p99 foi do 2×4 e o menor SIP p99 foi do 1×8. A comparação registra uma observação por topologia. [Evidências](../EXECUTION_STATE.json)

### G.729 em oito vCPUs SBC

A ordem 8×1 → 4×2 → 2×4 → 1×8 aprovou os quatro braços em c128/30 s. Cada braço completou 480 chamadas a 10 CAPS com zero resíduos e 1.228.802 registros RTP verificados. O 8×1 precedeu os controles em 71 minutos. A taxa de pacotes no contador NG ficou entre 12.801 e 12.813 por segundo.

| Topologia | CPU RTPengine (µs/pacote) | CPU cgroup (µs/pacote) | RSS (MiB) | SIP p99 (ms) | RTP p95 / p99 (ms) | Jitter máximo de ingresso (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1×8 | 38,900 | 81,945 | 134,75 | 7,635 | 0,087 / 0,122 | 3,850 |
| 2×4 | 28,841 | 68,146 | 164,50 | 22,783 | 0,065 / 0,093 | 3,518 |
| 4×2 | 19,699 | 51,735 | 233,52 | 15,043 | 0,069 / 0,100 | 3,358 |
| 8×1 | 15,921 | 46,159 | 367,83 | 14,816 | 0,141 / 2,778 | 3,519 |

Em relação ao 1×8, a CPU RTPengine por pacote caiu 25,86% em 2×4, 49,36% em 4×2 e 59,07% em 8×1. O 8×1 acrescentou 233,08 MiB de RSS e registrou RTP p99 de 2,778 ms. O 2×4 teve o menor RTP p99 e o 1×8 o menor SIP p99. Repita o bloco na ordem alternada antes de atribuir as diferenças à topologia. [Evidências](../EXECUTION_STATE.json)

### 4×1 PCMU e G.729 em c252/60 s

Cada codec completou 904 chamadas a 10 CAPS, com média de 253,025 simultâneas, zero resíduos e 4.556.162 registros RTP. Os sete gates passaram em ambos os braços. A bancada usou quatro vCPUs, quatro shards, pré-BYE, margem e captura contínua gzip.

| Modo 4×1 | CPU RTPengine (µs/pacote) | CPU cgroup (µs/pacote) | RSS (MiB) | SIP p99 (ms) | RTP p95 / p99 (ms) | Jitter de ingresso máximo (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PCMU | 16,232 | 40,097 | 237,16 | 32,450 | 0,138 / 0,202 | 3,710 |
| G.729 | 15,403 | 38,461 | 237,41 | 31,179 | 0,135 / 0,280 | 4,549 |

O processo SIPp de maior média ficou em 6,508% de um núcleo no PCMU e 6,203% no G.729. Os braços 1×4 e 2×2 com as mesmas fontes entraram na fila para completar o primeiro bloco comparável c252 por codec. [Evidências](../EXECUTION_STATE.json)

#### Matriz PCMU em c252/60 s

Os três braços 4×1 → 2×2 → 1×4 passaram com a mesma imagem, fontes, quatro vCPUs, quatro shards e 904 chamadas concluídas a 10 CAPS. O 4×1 antecedeu o próximo braço em oito minutos. Nenhuma sessão residual permaneceu.

| Topologia | CPU RTPengine (µs/pacote) | CPU cgroup (µs/pacote) | RSS (MiB) | SIP p99 (ms) | RTP p95 / p99 (ms) | Jitter de ingresso máximo (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1×4 | 22,122 | 49,616 | 139,14 | 7,966 | 0,151 / 0,592 | 4,547 |
| 2×2 | 18,659 | 43,521 | 172,41 | 15,540 | 0,062 / 0,112 | 3,519 |
| 4×1 | 16,232 | 40,097 | 237,16 | 32,450 | 0,138 / 0,202 | 3,710 |

Em relação ao 1×4, a CPU RTPengine por pacote caiu 15,66% no 2×2 e 26,63% no 4×1. O 2×2 teve o menor RTP p99 e o 1×4 o menor SIP p99. O 4×1 usou 98,02 MiB a mais de RSS frente ao 1×4. Reproduza em ordem inversa antes de escolher a configuração de maior capacidade. O SHA-256 do comparativo é `a7e9634e460966891fbdbaa32b2707fab59576cddc34b138bdc13361cf8dccfc`. [Evidências](../EXECUTION_STATE.json)

#### Matriz parcial G.729 em c252/60 s

O 4×1 e o controle 1×4 passaram com 904 chamadas a 10 CAPS, zero resíduos e os mesmos hashes de fonte. O 4×1 usou 15,403 µs de CPU RTPengine por pacote frente a 22,940 µs no 1×4, diferença de −32,86%. RSS foi 237,41/138,89 MiB, SIP p99 de 31,179/6,586 ms, RTP p95 de 0,135/0,073 ms, RTP p99 de 0,280/0,155 ms e jitter máximo de 4,549 ms nos dois braços. O 4×1 acrescentou 98,52 MiB de RSS. O SHA-256 da comparação parcial é `a7179b89bd78a33598177127eb5e0db979d7169379c9e04d1f1f17e974a7086e`.

Os dois ensaios 2×2 desse bloco ficaram inválidos por ordenação no relógio de parede. Na primeira tentativa, a resposta de OFFER ficou 0,786 ms antes do pedido no timestamp, com registro posterior no PCAP e recuo amostrado de 1,1059 ms. Na segunda, ANSWER ficou 0,547 ms antes de OFFER no timestamp e quatro registros depois na captura. A amostragem integral da rampa mostrou recuo de 1,4183 ms no intervalo. Cada tentativa registrou 2.712 pedidos e 2.712 respostas NG. Os dois braços aprovados formam o comparativo parcial. A comparação histórica de 1×4 com 2×2 em duas ordens permanece disponível em seu próprio perfil. [Evidências](../EXECUTION_STATE.json)

## Implicações para integração

O perfil P4 por tronco associa cada shard a um set com um único socket NG. Aumentar o número de daemons também aumenta a quantidade de pools RTP, sockets NG e processos a supervisionar. A seleção e a recuperação após falha precisam ser exercitadas com a política do produto, incluindo novas chamadas, manutenção da afinidade das chamadas ativas e drenagem. Os gates atuais de carga verificam a distribuição entre instâncias e o encerramento normal. A regressão de ciclo SIP em 2×2 e 4×1 tem evidência própria. [Ciclo SIP P4](P4-BRIDGE-DUAL.md#cancel-e-re-invite)

Mantenha a referência 1×4 disponível no executor e promova um perfil candidato apenas após repetir o ganho sob a mesma carga, verificar o limite de capacidade em bancada reservada e executar o ciclo funcional e a estabilidade exigidos pelo projeto. O laboratório executa os perfis por parâmetros e pode restaurar 1×4 para uma nova rodada. O rollback de produção deve incluir a drenagem e a restauração coordenada de configuração dos sets e portas.
