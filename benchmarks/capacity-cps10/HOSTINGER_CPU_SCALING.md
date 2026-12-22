# Escalabilidade de CPU e vCPUs — Hostinger

## 1. Medições com 2 vCPUs para o SBC

| Modo | Patamar | CPU SBC (% das 4 vCPUs da VPS) | Chamadas por vCPU do SBC | Fonte |
| --- | ---: | ---: | ---: | --- |
| Bridge | 2000 (30 min, 3×) | 86,1% médio | 1000 | `hostinger/bridge/c2000/w1800-r*` |
| G.711 | 1400 (60 s) | 73,4% | 700 | `hostinger/passthrough_g711/c1400` |
| G.729 | 1500 (60 s) | 85,4% | 750 | `hostinger/passthrough_g729/c1500` |
| Standard | 500 (60 s) | 87,4% | 250 | `hostinger/standard/c500/w60-explore2` |
| Luminor | 500 (60 s) | 82,9% | 250 | `hostinger/luminor/c500/w60-explore1` |

O SBC usa 2 vCPUs fixas (`0,1`); o gerador usa as outras 2 (`2,3`). Portanto "% das 4 vCPUs" dobra o valor relativo à metade dedicada: por exemplo, Bridge em 86,1% das 4 = ~172% das 2 vCPUs do SBC (RTPengine ~169% de um núcleo).

## 2. Escalabilidade de 2 para 4 vCPUs

`Eficiência de escala = capacidade(4 vCPUs) / (2 × capacidade(2 vCPUs)) × 100`

**NÃO HOMOLOGADO.** Não há medição com 4 vCPUs dedicadas ao SBC. O cenário exige gerador externo (preferencialmente Ryzen) com rede qualificada e isolada; a topologia não foi validada e demandaria alterações de rede/firewall do laboratório, fora do escopo permitido. Nenhuma extrapolação linear é registrada como resultado.

## 3. Observação sobre o gargalo

Nas rodadas com 2 vCPUs, o limite prático aparece por latência de setup e memória (RSS) antes de 100% de CPU: em transcoding c600 o SBC estava em 84,8–87,2% das 4 vCPUs (ou seja, ~170% das 2 vCPUs dedicadas) com RSS de ~1 GB e setup p99 de 13–14 s. Isso indica que adicionar vCPUs pode não escalar linearmente sem investigar RTPengine/memória.
