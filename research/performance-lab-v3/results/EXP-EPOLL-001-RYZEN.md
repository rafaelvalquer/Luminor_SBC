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

## Confirmação de F no Debian local

O desenho mantém 10 CAPS, c1000, janela sustentada de 60 s, CPUs lógicas 16,18,20,22 para SBC, 24,26,28,30 para SIPp e 14 para captura. Os dois braços usam `-nostdin` e preservam SIP, NG e três janelas RTP. A comparação muda 32 pollers em um epoll para 16 pollers em 16 epolls. A campanha usa três blocos ABBA, cada um com dois pares. Um par isolado serve para verificar o executor e a qualidade na configuração proposta.

```bash
python3 -B research/performance-lab-v3/capacity/run_local_epoll_abba.py \
  --runtime /lab/runtime --out /lab/evidence/p1-f --pairs 1
python3 -B research/performance-lab-v3/capacity/audit_epoll_abba.py /lab/evidence/p1-f
```

Para continuar no mesmo diretório, informe o total desejado em `--pairs`, até seis. O plano completo persiste desde o primeiro par. A retomada revalida as capturas SIP, RTP e NG e os critérios do Bridge. O auditor verifica ordem, igualdade de build, configuração e ambiente, três amostras RTP abaixo do limite em cada direção e zero resíduos NG. A decisão de ganho exige os seis pares, redução média de pelo menos 5% e IC95 bilateral inteiramente abaixo de zero, calculado sobre os três blocos. Uma execução local sob WSL permanece evidência diagnóstica até haver uma reserva de bancada qualificada.

### Primeiro par AB

Os dois braços sustentaram 1.000 chamadas, completaram 1.652/1.652 a 10 CAPS e confirmaram 1.652 respostas ao DELETE NG, com zero resíduos. O auditor revalidou as três capturas por braço e classificou ambos como PASS_EXPLORATORIO.

| Braço | CPU RTPengine (% de uma CPU) | p99 SIP (ms) | Maior p99 RTP interno (ms) |
| --- | ---: | ---: | ---: |
| Controle 32/1 | 203,305 | 4,215 | 0,721 |
| F 16/16 | 179,694 | 3,721 | 0,901 |

O delta de CPU foi de −11,61% nesse par. O replay conferiu 428.754 pares de payload PCMA no controle e 437.728 em F, sem alteração de bytes ou lacunas internas nas amostras. A campanha permanece `INCONCLUSIVE` com 1/6 pares elegíveis, sem IC95 por bloco.

Dados em `.work/wsl-p1-abba-f-20261226-030013`. SHA-256 de `block1-control/bridge/result.json` `c647d88c23a45e5bba47d200e9a81e4aac95b5ea50439e0e23e43e5495a8d73d`, de `block1-f/bridge/result.json` `57d712c6d0ccdaf1be8d5805f0b1cf149dca8a6d049ab68922f9ce5164b6518b` e de `abba-audit-updated.json` `bb4875caac82a4d24f836ba417be3e3e49ebfdfda45b652f93247799072a0900`.

Na próxima execução, retome com `--pairs 2` para executar BA e fechar o primeiro bloco. O primeiro par ocupou cerca de 443 MiB em evidências. Ao final havia cerca de 3,54 GiB livres no destino, e a disponibilidade precisa ser conferida antes de iniciar os pares restantes.
