# P4 · Triagem Bridge c128 com quatro CPUs

No Debian 13 WSL2 local, a primeira passagem sustentou 128 chamadas PCMA
a 10 CAPS por 30 s em 1×4, 2×2 e 4×1. Cada braço usou quatro shards SIPp,
recebeu 120 chamadas por shard e confirmou 960 encerramentos de perna SIP
com BYE/200 e 1.440 operações NG. A porta NG e as duas pernas ficaram
vinculadas à mesma instância durante todo o ciclo. O inventário final foi
vazio em cada daemon.

O SBC usou as CPUs lógicas 16, 18, 20 e 22, com o OpenSIPS dentro da mesma
reserva. O gerador usou 24, 26, 28 e 30 e a coleta usou 14. As portas de mídia
32000–32639 foram divididas conforme o número de daemons. A topologia 1×4
reuniu 128 chamadas em um daemon. A 2×2 manteve 64 em cada daemon. A 4×1
manteve 32 em cada daemon. Os valores valem para as amostras da janela.

| Topologia | CPU RTPengine (% de um núcleo) | Pico RSS SBC (MiB) | SIP p99 (ms) | Maior p99 RTP (ms) | Pares PCMA |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1×4 | 28,897 | 120,91 | 6,846 | 0,065 | 56.674 |
| 2×2 | 21,000 | 152,44 | 22,685 | 0,112 | 56.240 |
| 4×1 | 14,724 | 219,94 | 22,849 | 0,145 | 56.455 |

Esta passagem é descritiva. A ordem fixa e a janela única por topologia
limitam a atribuição das diferenças de CPU e latência. O p99 RTP é o maior
entre as três amostras do braço, uma por terço da janela.

## Capturas e reprodução

As evidências primárias estão em
`.work/wsl-p4-c128-matrix-20261226/{1x4,2x2,4x1}/bridge`. O
`source.sha256` identifica o código exercitado e `frozen-source` preserva
uma cópia dos arquivos alterados. A compactação NTFS preservou os hashes
dos 12 PCAPs e recuperou 67.559.424 bytes.

| Topologia | SHA-256 de result.json | SHA-256 da auditoria de tuplas RTP |
| --- | --- | --- |
| 1×4 | `46b6bbd85bb06506275971b54f71a1d17205f0da145d611b3e75d3cd8ce5718a` | `302fe9db51fd7a3d415c59c154b8883172c589066035f7e68f36164b7dcfcbd3` |
| 2×2 | `fdffac05a63308135bc584ccb21bfb825fa541bd771109c7c4bf2c676b1fbf60` | `d1764e3cfd1982822ea8320b4ec4666a2fdc74891b6772d91ac6f003c88631f4` |
| 4×1 | `81db61d26c5540ac405f55de9fa40299a44f1a10686ce7dd4c9099a8445f2782` | `d476a2ffc46be96a1a4215a1fd34e518124494e3e0ec72048de91d35d6636c62` |

O replay verificou a contagem de datagramas em cada PCAP combinado,
reconciliou os ciclos NG e encontrou tuplas de mídia válidas nos nove
PCAPs RTP. Os negativos retiraram separadamente um BYE, uma resposta
DELETE e o marcador final de uma captura de controle. O auditor
rejeitou os três. A revisão independente examinou o ciclo de vida das
engines, a identidade dos sockets, a captura, a drenagem e a classificação.

Execute cada braço sob a mesma trava da bancada. O runner prepara o
namespace descartável, reserva as CPUs e grava a captura SIP/NG, as três
amostras RTP e o manifesto.

~~~bash
bash research/performance-lab-v3/capacity/run_local_bridge_diagnostic.sh \
  "$runtime" "$output" p4-1x4 p4-c128
~~~

Use `p4-2x2` e `p4-4x1` com diretórios novos para os outros braços.

## Repetição com topologia sustentada

A segunda passagem manteve as mesmas reservas, a carga e a ordem.
Durante a janela, cada daemon confirmou os mesmos pollers e afinidades da
partida e apresentou um epoll de mídia. Cada braço completou 480/480
chamadas, 960 BYE/200 e 1.440 operações NG, com drenagem confirmada por
`list` e `statistics` de cada porta. A verificação de mídia exigiu três
capturas sem descarte, p99 RTP de até 5 ms, ao menos 29 SSRCs elegíveis por
shard e direção e ausência de lacunas dentro da janela observável. As
amostras tiveram ao menos 33 SSRCs elegíveis por shard e direção.

| Topologia | Sessões NG por daemon | CPU RTPengine (% de um núcleo) | Pico RSS SBC (MiB) | SIP p99 (ms) | Maior p99 RTP (ms) | Pares PCMA por diálogo |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1×4 | 128 | 28,827 | 120,66 | 6,432 | 0,089 | 56.671 |
| 2×2 | 64 + 64 | 18,310 | 148,94 | 14,460 | 0,142 | 56.449 |
| 4×1 | 32 + 32 + 32 + 32 | 14,793 | 217,69 | 19,410 | 0,184 | 56.880 |

A revisão demonstrou que tuplas válidas, por si só, poderiam encobrir
egressos trocados entre dois diálogos do mesmo shard. O teste negativo
reproduziu a troca e o auditor passou a exigir a mesma identidade de
diálogo para as duas observações de cada pacote pareado. O replay selado
confirmou 170.000 pares no diálogo esperado e preservou o SHA-256 dos
PCAPs. A ordenação fixa limita a atribuição causal. O 4×1 apresentou
consumo menor de CPU e pico maior de RSS nos dois ensaios. Capacidade,
topologia nativa, oito CPUs, outras mídias e recuperação de daemon
continuam como verificações próprias.

| Topologia | SHA-256 de result.json | SHA-256 do replay por diálogo |
| --- | --- | --- |
| 1×4 | `f8184d1d46046bba1acbfe5674ebeb20bab1d1e1ecac69ef7152951593371a23` | `f3b4c37205241ad9763961893fde1ba5cb8766696f358d06f9102d68eb18d4a1` |
| 2×2 | `8e9618ff9e16e46f36502dfb454376cc17de13168fa1b6edfbf6fe18dd1402fd` | `fb37a0d0b23050aa0874f049ad9f10f819c5bdba97f2efa8e9df08ada16787bc` |
| 4×1 | `bab978b7d1573bbbb26a8e00238cfbd26c5bf37a1b0fcdc3ed1cab984bcfa5f0` | `7b31c8d252889f1e1dc12e2f2cd8204d8fb0ec524a153dbc43850a6b548e93dc` |

Diretório `.work/wsl-p4-c128-gated-20261226`. Cada braço contém
`bridge/manifest.sha256`, e o diretório da série guarda `source.sha256`
e os três replays. A compactação de 12 PCAPs conferiu os hashes e
recuperou 68.026.368 bytes.

## Canário do pareamento por diálogo

O executor final passou em 4×1, com 480 chamadas e 56.455 pares PCMA
confirmados no mesmo diálogo em três amostras. O maior p99 RTP foi 0,140 ms.
Houve um aviso interno de RTPcheck de um UAS. A auditoria independente
conferiu payload, tupla, sequência, diálogo e zero lacunas internas.
O replay dos contadores dos quatro daemons marcou 128 sessões no pico e
zero incremento de erros de encaminhamento. Artefatos em
`.work/wsl-p4-c128-dialogue-4x1-20261226`. SHA-256 de `bridge/result.json`
`e78d5b07273cb6ec6812204ba9998033b718c5d2dc1e380140f6ac4af1df62f5`.
SHA-256 de `canary-audit.json`
`bffbf98bf4d7ea44a00d4e3c104b3ff3bbd19622d825c88b0d0a2b9f88e9b552`.

## Gates de integração da triagem

QG1, QG2 e QG9 passaram no escopo do runner. O trabalho reutiliza a
seleção de set do OpenSIPS e o planejador de portas. A revisão
independente levou aos controles de topologia sustentada, drenagem
por daemon e pareamento RTP por diálogo. QG3 passou no perfil
Bridge PCMA com BYE e na janela registrada. QG6 passou para o isolamento
da execução local de laboratório. QG8 passou nos 109 testes Linux das
suítes de rede, multi-instância, capacidade, regressões e OpenSIPS.
QG7 passou para o degrau exploratório c128 e permanece pendente para
comparação causal e capacidade. A interrupção ativa de um daemon,
renegociação e CANCEL exigem ensaios próprios. O QG10 desta entrega
se restringe à branch de pesquisa.
