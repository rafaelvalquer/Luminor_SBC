# HOSTINGER_RESEARCH_2026-12-22.md — Primeira rodada da linha de pesquisa na Hostinger

Ambiente: `luminor-hostinger-vps` (`srv2250218`), AMD EPYC 9355P, 4 vCPUs, 15 GiB,
Debian 13, kernel 6.12.118. Runtime `/tmp/luminor-25375d0-runtime` e infraestrutura da
campanha já presentes na máquina (reutilizados, sem modificação). SBC em vCPUs 0,1;
gerador em 2,3; CAPS 10; janela 60 s; Bridge c500.

## Resultado

Classificação: **PASS** (`run_id hostinger-bridge-c500-w60-r1-f192832f`).

| Métrica | Valor |
| --- | ---: |
| Chamadas | 1.152 criadas / 1.152 sucesso / 0 falhas |
| Retransmissões SIP | 0 |
| Setup p99 (SIP) | 60,7 ms |
| RTPengine | 66,7% de 1 núcleo |
| SBC total (4 vCPUs) | 34,6% |
| Perda RTP (ambos os sentidos) | 0 |
| Jitter médio | ~10,5 ms |
| Atraso de encaminhamento p99 | 1,936 ms |
| RSS do SBC | 1.096 MB |
| Steal | 6,77% |
| Threads do SBC | 136 |

## Observações

- Primeira validação da linha de pesquisa em hardware comercial virtualizado (EPYC):
  funcionalmente PASS com 0 perda RTP e sem retransmissões na rodada c500.
- Comparado ao Ryzen (c500 Bridge: RTPengine 129,7% de núcleo, RSS 223 MB, jitter 5,1 ms,
  p99 SIP 13,6 ms), a Hostinger mostra menor custo por chamada no RTPengine (66,7%),
  maior p99 SIP (60,7 ms), maior jitter (10,5 ms), maior RSS (1.096 MB) e steal de 6,8%.
  Diferenças atribuíveis a virtualização/KVM, modelo de CPU e configuração do runtime
  (na Hostinger o SBC usa 2 vCPUs, contra 4 no Ryzen); não interpretar como capacidade
  superior/inferior sem repetições.

## Patamar c1000 (mesma janela de 60 s)

Segunda rodada: Bridge c1000 → **FAIL estrito** (`hostinger-bridge-c1000-w60-r1-fd5b860a`).

| Métrica | Valor |
| --- | ---: |
| Chamadas | 1.652/1.652 (SIP 100%, 0 retransmissões) |
| RTPengine | 103,2% de 1 núcleo (SBC 52,8% das 4 vCPUs) |
| Perda RTP estimada | 1 pacote (forward) |
| Cauda ausente | 76 (forward) / 29 (reverse) |
| Jitter médio | ~10,5 ms |
| Atraso de encaminhamento p99 | 3,572 ms |
| RSS do SBC | 1.138 MB |
| Steal | 5,95% |
| p99 SIP setup | 34,3 ms |

- A sinalização permaneceu íntegra; a reprovação vem de 1 pacote de perda estimada na
  amostra (fronteira de medição) e não de degradação de CPU (RTPengine em ~1 núcleo de 4).
- O SBC na Hostinger usa 2 vCPUs; mesmo em c1000 o custo fica em ~1 núcleo.

### Repetição c1000 (r2)

`hostinger-bridge-c1000-w60-r1-5e143908`: **PASS** (0 perda RTP, RTPengine 115,4% de 1
núcleo, steal 6,1%, p99 SIP 23,5 ms, jitter ~10,5 ms, RSS 1.141 MB).
Conclusão: a r1 (FAIL por 1 pacote) está na fronteira de ruído de amostragem; o patamar
c1000 é sustentável na Hostinger com 2 vCPUs para o SBC, sem saturação de CPU
(~1,1 núcleo de 4 vCPUs).

## Pass-through G.711 c500

`hostinger-passthrough_g711-c500-w60-r1-0b524d72`: **PASS** (0 perda RTP, RTPengine
62,7% de 1 núcleo, SBC 32,5% das 4 vCPUs, steal 4,35%, jitter 10,9 ms, atraso fwd p99
0,852 ms, p99 SIP 15,4 ms, RSS 1.099 MB).

Tabela consolidada da Hostinger nesta linha:

| Rodada | Modo | Chamadas | Classe | RTPengine (% de 1 núcleo) | Steal | Perda RTP |
| --- | --- | ---: | --- | ---: | ---: | --- |
| r1 | Bridge | 500 | PASS | 66,7% | 6,77% | 0 |
| r1 | Bridge | 1000 | FAIL estrito | 103,2% | 5,95% | 1 pkt |
| r2 | Bridge | 1000 | PASS | 115,4% | 6,07% | 0 |
| r3 | Bridge | 1000 | PASS | 90,2% | 3,08% | 0 |
| r1 | G.711 | 500 | PASS | 62,7% | 4,35% | 0 |
| r1 | G.729 | 500 | PASS | 65,0% | 7,15% | 0 |

### Repetições do c1000 (conclusão)

3 execuções: 2 PASS + 1 FAIL estrito por 1 pacote. RTPengine entre 90,2% e 115,4% de 1
núcleo (mediana 103,2%), steal 3,1-6,1%. O patamar c1000 é sustentável no limite de
medição; a perda de 1 pacote da r1 não se reproduziu. No Ryzen (4 vCPUs), c1000 mediu
251,7% e 261,2% de 1 núcleo em janelas de 60 s (e 283,4% em 120 s) - ~2,5× o custo da
Hostinger, coerente com o dobro de vCPUs dedicadas e thread count maior.

## Bridge c2000

`hostinger-bridge-c2000-w60-r1-bc88955b`: **PASS** (2.652/2.652 chamadas, 0 perda RTP
estimada, RTPengine 176,9% de 1 núcleo = ~88% das 2 vCPUs do SBC, steal 1,02%,
atraso fwd p99 **55,5 ms**, jitter médio 3,3 ms, RSS 1.214 MB).

- O atraso p99 saltou de ~4,5 ms (c1000) para 55,5 ms (c2000): assinatura clássica de
  fila antes da saturação, consistente com a análise de fila do modelo (M/M/1).
- Capacidade: c1000 confortável, c2000 no limite; joelho da Hostinger entre 2.000 e 2.500
  chamadas com 2 vCPUs para o SBC.

## Bridge c2500 (saturação)

`hostinger-bridge-c2500-w60-r1-07cc97f2`: **FAIL**.
- SBC a **99,2%** das vCPUs alocadas; OpenSIPS subiu para 34,1% de um núcleo (era ~2%);
  p99 SIP **197,9 ms**; 15.220 retransmissões; apenas 107/3.152 chamadas concluídas;
  gerador SIPp encerrou com rc=1; captura com drops (9 pacotes).
- Conclusão: saturação confirmada. O joelho da Hostinger (2 vCPUs para o SBC) está entre
  **2.000 (PASS, ~88%) e 2.500 (FAIL, 99,2%)**, coerente com o histórico da campanha
  (2.000 sustentado; 2.500 apenas exploratório).

## Pass-through G.729 c500

`hostinger-passthrough_g729-c500-w60-r1-97b030a1`: **PASS** (0 perda RTP, RTPengine
65,0% de 1 núcleo, steal 7,15%, jitter 10,9 ms, atraso fwd p99 1,271 ms, p99 SIP 16,8 ms,
RSS 1.112 MB).
- Comparado ao Ryzen (c500 Bridge: RTPengine 129,7% de núcleo, RSS 223 MB,
  jitter 5,1 ms, p99 SIP 13,6 ms), a Hostinger mostra: menor custo por chamada no
  RTPengine (66,7%), maior p99 SIP (60,7 ms), maior jitter (10,5 ms), maior RSS
  (1.096 MB) e steal de 6,8%. Diferenças atribuíveis a virtualização/KVM, modelo de CPU
  e configuração de memória do runtime; não devem ser interpretadas como capacidade
  superior/inferior sem repetições.
- Load average 0,07 antes da execução; nenhum benchmark concorrente ativo no momento;
  dois processos rtpengine residuais de rodadas antigas foram preservados (não tocados).

## Limitações

- 1 execução; sem repetições e sem intervalo de confiança.
- Fontes/runtime da campanha na máquina correspondem a um estado anterior à baseline
  congelada; não é comparação formal com `55daf2c`.
- Transcoding não executado (bibliotecas RC.2 não configuradas nesta rodada).

## Próximos passos

1. Repetições (3×) e patamares superiores (c1000) na Hostinger quando a fila estiver livre.
2. Comparação formal com a baseline congelada usando o mesmo runtime em ambas as máquinas.
3. Transcoding com as bibliotecas RC.2.
