# Transferência do Performance Lab 2.0

Na retomada v3, a auditoria percorreu os 710 objetos Git do baseline congelado em dois repositórios locais e comparou um manifesto SHA-256 do conteúdo. O histórico checado, de 22 commits, ficou na pesquisa. Os 19 blobs experimentais divergentes já existiam antes do intervalo, e o GitHub não mostrou nenhum desses 22 commits no histórico da main observada. [Auditoria](../performance-lab-v3/results/legacy-baseline-preservation-checkpoint.json)

Checkpoint inicial da pesquisa `972de0d`. Worktree Codex `.worktrees/perf-epoll-codex`.

A campanha atual do SBC completo continua na [retomada do Performance Lab 3.0](../performance-lab-v3/CODEX_HANDOVER.md), com estado, hashes e resultados por bancada. Os resultados abaixo registram a transferência do laboratório 2.0.

## Integridade e referências

A auditoria comparou caminho, modo, tipo e objeto Git dos 710 arquivos de 55daf2c nas duas branches de pesquisa. Nenhuma divergência. Árvore 270ceba667632e7a2862e0220c2cc212c03eb2ac.

O checkout recebido está em benchmark/capacity-cps10 no commit 3dc3922, com AGENTS.md modificado e configuração do OpenCode não rastreada. A branch de pesquisa central está em 8ee07c4. O worktree experimental original preserva os binários auxiliares e 30 rodadas locais não rastreadas. O fetch confirmou as referências de pesquisa e origin/main em ca12a39.

## Evidências recuperadas

- O perfil 187e042 contém 743.626 amostras de Bridge c1000, 32 pollers e um epoll de mídia. O caminho de mutex em ep_send_events respondeu por 22,02% das amostras e o rwlock por cerca de 14,5%. Falta atribuir a disputa.
- A campanha agrupada seguinte fez 30 rodadas legadas PASS. Um retorno prematuro impediu aplicar as flags do RTPengine. Todas registraram 136 threads totais. A falha também compromete a comparação de flags sobre contagem de threads, A3 e io_uring integrado. [Manifestos e CSV](results/ryzen/expoll001-recovered/README.md)
- O replay FP-A2b no Ryzen usou 3/4 pares, delta médio +1,09% na CPU sustentada e IC nominal de −7,43% a +9,61%. Na Hostinger, 0/12 pares elegíveis a c1000 e 0/4 a c2000. A2/A2b alteram p->lock em userspace e o perfil localizou ep->mtx no kernel.
- A Hostinger registrou, com 2 vCPUs do SBC, 10 CAPS e janelas de 30 minutos, Bridge c2000 e G.711 c1000 com 3/3 PASS. G.729 c1000 teve DEGRADED e FAIL antes de três PASS. Standard e Luminor c100 tiveram 3/3 PASS cada. Bridge c2000 registrou p99 SIP de 30,473–137,038 ms, RTPengine de 163,405–173,959% de um núcleo e RSS de 301,76–316,69 MiB. As estimativas de perda RTP são amostrais.

## Infraestrutura

- Docker Desktop 4.47.0 e WSL2 operacionais. O WSL lista apenas docker-desktop. Confirmados os assets luminor-ngfix-assets, a imagem luminor-sbc-prof:local, SIPp e perf. O hash RTPengine é 702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8.
- Bridge c128 a 10 CAPS passou com 330/330 chamadas, p99 SIP 24,525 ms, CPU sustentada RTPengine 37,143% de um núcleo, RSS pico 129,64 MiB e zero sessões residuais. O processo confirmou quatro pollers nas CPUs 16,18,20,22 e quatro epolls de mídia, com um epoll auxiliar. Artefato local benchmarks/capacity-cps10/results/profiling/expoll-codex-pilot-h.
- A Hostinger respondeu com kernel 6.12.118+deb13-amd64, quatro vCPUs, headers ausentes e módulo xt_RTPENGINE ausente. O ABBA histórico na Lightsail (10 chamadas, 2 CAPS, 30 s) confirma funcionamento, com ressalva de CPU de kernel fora do cgroup. P3 exige ambiente dedicado autorizado para medir capacidade.
- As bibliotecas RC.2 reference e optimized em D:/Projetos/Luminor_RC2_Runtime conferem com SHA256SUMS. O ABBA histórico a c100 apontou cerca de −3,1% de CPU na mediana. A matriz cruzada exige um dataplane vencedor.
- P2 pode reaproveitar o teste funcional Lightsail de dois daemons RC.2 e tabelas 43/44. P4 pode recuperar o gerador e os testes Ryzen em lab/luminor-performance-benchmark (2899e98). A rede do gerador externo ainda falhou na qualificação de mídia. P5 depende de P1–P4. Sharding, SPSC, pools e hot/cold têm evidência sintética.

O upstream distingue os epolls de mídia do epoll adicional de controle. [RTPengine mr12.5.1.31](https://github.com/sipwise/rtpengine/blob/mr12.5.1.31/daemon/main.c#L1278), [Linux 6.6](https://github.com/torvalds/linux/blob/v6.6/fs/eventpoll.c#L1568)

## Continuação da pesquisa

O histórico acima registra a transferência inicial do OpenCode. O worktree atual é `.worktrees/perf-v3-dev`, na branch `research/luminor-sbc-performance-v3`. A triagem corrigida e a confirmação ABBA de G já terminaram. O Capítulo 16 da missão continua aberto.

### Revalidação dos 710 arquivos

Em 27 de dezembro de 2026, a árvore congelada `270ceba667632e7a2862e0220c2cc212c03eb2ac` foi conferida em relação aos checkpoints abaixo. A comparação verificou caminho, modo, tipo e objeto Git. Os arquivos adicionais das branches de pesquisa ficam fora do denominador.

| Referência | Revisão | Entradas originais idênticas | Entradas com outro blob |
| --- | --- | ---: | ---: |
| Baseline congelada | `55daf2c190dffe94be1d90b7129c36ad043c922e` | 710 | 0 |
| Pesquisa central 2.0 | `8ee07c4b` | 710 | 0 |
| Fast Path experimental original | `03ada51d` | 710 | 0 |
| Pesquisa 3.0 | `b1f61f55` | 701 | 9 |
| Gerador fixo | `4ecaf5ee` | 701 | 9 |
| Topologias Docker e RC.2 | `ecc2f260` e `0ed15baa` | 701 por revisão | 9 por revisão |

As quatro revisões 3.0 preservam todos os 710 caminhos e modos. As diferenças de conteúdo já existiam nos seus insumos experimentais. Incluem `infrastructure/nftables/render-firewall.py`, `installer/rtpengine_rc2.py` e sete scripts sob `lab/`. Os commits de origem são `20055c83`, `92ef680f`, `87c3aebf`, `2bf9071f`, `c3395eba` e `d3aaa9c0`. A geração de comparações deve declarar o runtime e o checkout usados. A árvore congelada continua reproduzível na revisão integral da baseline.

Reproduza a contagem com `git ls-tree -r --name-only 55daf2c`. Para listar modo, objeto e caminho alterados em cada revisão, execute `git diff --raw --no-abbrev --no-renames --diff-filter=DMT 55daf2c REVISAO --`. A opção exclui as adições da comparação e mantém remoções, trocas de tipo e alterações dos caminhos originais.

A revalidação em 1º de janeiro de 2027 confirmou a árvore congelada e os 710 caminhos. Na revisão de pesquisa e7a70130, todos os caminhos originais permanecem presentes com o mesmo modo e tipo. A branch experimental tem 19 blobs diferentes da baseline. O checkout congelado conserva os 710 originais.

Para retomar, consulte a [próxima ação atual](../performance-lab-v3/NEXT_ACTION.md), o [estado de execução](../performance-lab-v3/EXECUTION_STATE.json) e o [registro de experimentos](../performance-lab-v3/EXPERIMENT_REGISTRY.md).
