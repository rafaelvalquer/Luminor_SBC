# Capacidade comercial — Hostinger (SBC com 2 vCPUs)

> Somente resultados reais. `NÃO HOMOLOGADO` = sem evidência suficiente para garantir o número comercialmente. Hostinger com 4 vCPUs AMD EPYC 9355P sem SMT; SBC em `0,1`, gerador em `2,3`; CAPS agregado 10.

## 1. Tabela consolidada

| Modo | vCPUs SBC | Máximo exploratório | Máximo sustentado | Comercial homologado | Chamadas comerciais/vCPU | CAPS comercial |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Bridge | 2 | 2500 PASS (60 s) | 2000 PASS (3 × 30 min) | **2000** | **1000** | 10 (não medido acima) |
| G.711 | 2 | 1400 PASS | 1000 PASS (3 × 30 min) | **1000** | **500** | 10 (não medido acima) |
| G.729 | 2 | 1500 PASS | 1000 PASS (3 × 30 min; r1 DEGRADED e r2 FAIL documentados) | **1000** | **500** | 10 (não medido acima) |
| Standard | 2 | 500 (1 PASS + 1 DEGRADED) | 100 PASS (3 × 30 min) | **100** | **50** | 10 (não medido acima) |
| Luminor | 2 | 500 PASS | 100 PASS (3 × 30 min) | **100** | **50** | 10 (não medido acima) || Bridge | 4 | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO |
| G.711 | 4 | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO |
| G.729 | 4 | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO |
| Standard | 4 | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO |
| Luminor | 4 | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO | NÃO HOMOLOGADO |

## 2. Hipóteses comerciais da missão versus medido

| Modo | Hipótese (2 vCPUs) | Medido homologado | Situação |
| --- | ---: | ---: | --- |
| Bridge | 1600 | 2000 (3 × 30 min) | hipótese superada |
| G.711 | 1000 | 1000 (3 × 30 min) | hipótese confirmada |
| G.729 | 1000 | 1000 (3 × 30 min) | hipótese confirmada |
| Standard | 350 | 100 (3 × 30 min) | 350 NÃO HOMOLOGADO: r1 DEGRADED (setup 925 ms, RSS 1,47 GB) |
| Luminor | 350 | 100 (3 × 30 min) | 350 NÃO HOMOLOGADO: r1 FAIL (stall do OpenSIPS, 195,9% de um núcleo) |

## 3. Por que os números comerciais são conservadores

- O máximo exploratório é medido em 60 s; o comercial exigido pela missão é 3 × 30 min.
- Bridge c2000: 86,1% médio das 4 vCPUs, acima da meta comercial de CPU média ≤ 70%. O número 2000 é o maior homologado em 30 min, não o maior com margem comercial; o maior sustentado com CPU média ≤ 70% ainda não foi estabelecido.
- G.711 c1000: 52,4% médio das 4 vCPUs → atende à meta de CPU média ≤ 70%.
- Standard/Luminor c100: 19,2% / 18,3% → atendem a meta de CPU.

## 4. Recomendação operacional preliminar

- Bridge: usar 2000 chamadas como teto homologado; para margem de CPU ≤ 70%, dimensionar em ~1600 chamadas até nova medição (hipótese comercial da missão).
- G.711: 500 chamadas homologadas (margem folgada); 1000 é o próximo patamar a homologar.
- G.729: repetir o sustentado de 500 até 3 PASS, depois subir.
- Standard/Luminor: 100 chamadas homologadas; 350 é o próximo patamar a homologar.
- 4 vCPUs: requer gerador externo; bloqueado (ver `HOSTINGER_FINAL_REPORT.md`).
