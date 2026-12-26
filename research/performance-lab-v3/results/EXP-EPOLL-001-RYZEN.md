# EXP-EPOLL-001 · Três blocos Ryzen

As 30 rodadas da triagem terminaram com topologia verificada, sucesso SIP de 100% e zero sessões residuais. O analisador conferiu cada result.json com o manifesto. O ensaio usou Bridge PCMA c1000, 10 CAPS, janela sustentada de 60 s, quatro CPUs lógicas para o SBC e quatro CPUs separadas para SIPp. O controle usou 32 pollers e um epoll.

| Cenário | Pollers × epolls | Delta médio de CPU RTPengine | IC95% exploratório | Maior p99 interno RTP amostral (ms) |
| --- | ---: | ---: | ---: | ---: |
| Controle | 32 × 1 | referência | — | 2,713 |
| A | 16 × 1 | −0,82% | [−22,38%, +20,74%] | 2,069 |
| B | 8 × 1 | +3,58% | [−14,31%, +21,46%] | 2,540 |
| C | 4 × 1 | −8,15% | [−17,06%, +0,75%] | 10,620 |
| D | 2 × 1 | −38,60% | [−48,48%, −28,72%] | 27,407 |
| E | 32 × 32 | −7,31% | [−16,44%, +1,83%] | 3,584 |
| F | 16 × 16 | −7,83% | [−21,53%, +5,86%] | 2,660 |
| G | 8 × 8 | −10,28% | [−17,82%, −2,74%] | 1,264 |
| H | 4 × 4 | −18,25% | [−48,01%, +11,50%] | 7,697 |
| I | 2 × 2 | −38,53% | [−45,58%, −31,48%] | 13,086 |

Cada delta é calculado contra o controle do próprio bloco. Os intervalos usam três pares por configuração, sem ajuste por comparações múltiplas. A seleção foi exploratória. G segue para ABBA por ter a maior redução média entre as configurações com p99 abaixo de 5 ms nas três rodadas. As amostras de G ficaram em 1,121, 1,264 e 0,791 ms. A CPU média foi 211,582% de um núcleo, frente a 236,096% no controle. O RSS de pico médio do SBC foi 211,223 MiB, frente a 262,807 MiB. Os valores medem a carga especificada em loopback.

D e I ficam na investigação de cauda. No terceiro bloco, D teve p99 de 27,407 ms e I de 13,086 ms, com 2,498 ms no controle. C e H também ultrapassaram 5 ms em pelo menos uma amostra. O protocolo de confirmação exige três amostras de cada rodada dentro do limite antes de promover qualquer configuração.

Os brutos do ensaio estão em `perf-epoll-codex/benchmarks/capacity-cps10/results/profiling/expoll-codex-matrix`. Os 30 PCAPs SIP foram preservados. O executor congelado removeu os PCAPs RTP após produzir os resumos, por causa do teto de 20 MiB. A confirmação usa o executor 3.0, que retém as três capturas RTP solicitadas. [Dados por rodada e SHA-256](exp-epoll-001-ryzen.csv) · [Método e gates](../METHODOLOGY.md)

[Gráfico de CPU e p99 de encaminhamento por rodada](exp-epoll-001-ryzen.svg) · [Script Matplotlib](plot_epoll_screen.py)
