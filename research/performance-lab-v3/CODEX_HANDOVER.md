# Retomada da pesquisa no Ryzen

Leia [estado persistente](EXECUTION_STATE.json), [próxima ação](NEXT_ACTION.md), [estado da pesquisa](RESEARCH_STATUS.md) e [critérios de conclusão](COMPLETION_CRITERIA.md) antes de gerar carga. O status da execução e cada diretório bruto ficam vinculados na matriz da respectiva branch.

| Frente | Branch e checkpoint publicado | Worktree |
| --- | --- | --- |
| Candidata, relógio e CAPS | `research/luminor-sbc-performance-v3`, auditoria com monitor qualificado em `f61232c3` | `.worktrees/perf-v3-dev` |
| Topologias por modo em quatro e oito vCPUs | `research/luminor-sbc-docker-topologies`, `ecc2f260` | `.worktrees/perf-v3-docker-topologies` |
| Gerador de oito shards e escala | `research/luminor-sbc-fixed-generator`, `4ecaf5ee` | `.worktrees/perf-v3-fixed-generator` |
| RC.2 e áudio | `research/luminor-sbc-docker-rc2`, `0ed15baa` | `.worktrees/perf-v3-docker-rc2` |

## Evidência que orienta a retomada

- O Bridge c688 do SBC completo inclui CDR, Node Agent, API e Console. A campanha de quatro CPUs SBC e oito shards preserva o PCAP original, o sidecar monotônico na CPU 8 e a observação do host desde antes da carga. Os launchers e a proveniência ficam nas pastas de cada braço no volume E. [Comparação](results/SBC-COMPLETO.md#repetição-de-bridge-c688-com-captura-monotônica) · [Retomada](NEXT_ACTION.md)

- Bridge c500/300 s em 1×4 passou nos sete gates. O 2×2 da sequência inversa ficou inválido no relógio de parede por inversão de BYE/200. O replay suplementar confirmou 10.656 operações NG e 35.520.002 registros RTP. [Auditoria](candidate/README.md#bridge-c500300-s-com-relógio-monotônico-na-sinalização)
- Bridge 2×2 e 4×1 com quatro vCPUs e oito shards passaram em c632 e c688 por 90 s a cerca de 10 CAPS. O 4×1 usou 8,26% e 13,25% menos CPU RTPengine por pacote nos dois pares em ordem direta. Em c752/90 s, ambos excederam o p95 RTP por fluxo, com continuidade RTP aprovada. Consulte o estado da branch de gerador fixo.
- Bridge c256/30 s aprovou 160 CPS e 160 CAPS, com reserva RTP de 100% e 5.858 chamadas drenadas. Em c128, com reserva de 25%, três SIP 503 coincidiram com esgotamento de portas. Com reserva de 100%, todas as 5.730 chamadas c128 completaram e a qualidade contínua ficou indeterminada porque a mídia tinha 0,8 s por chamada. [Rampa](candidate/README.md#pressão-de-portas-a-160-cps)
- PCMU e G.729 completaram as topologias em c128/30 s. Em c252, PCMU passou em 1×4, 2×2 e 4×1. G.729 passou em 1×4 e 4×1. As duas tentativas do 2×2 G.729 ficaram inválidas por ordenação de timestamps NG, com recuos amostrados de relógio. A comparação parcial e as capturas originais estão na branch de topologias.

## Como retomar o laboratório

Verifique Docker, processos de laboratório, espaço no volume E e o inventário de vCPUs SMT. Execute somente uma carga por vez. Os artefatos grandes ficam em `E:/Luminor-SBC-evidence`. A imagem local, runtime selado e comando Docker estão no [procedimento da candidata](candidate/README.md#bancada-dedicada-para-capacidade). Para Bridge e pass-through, reexecute os gates da raiz do repositório no Debian WSL2 com `bash research/performance-lab-v3/candidate/audit-docker-bridge.sh DIRETORIO_DA_RODADA`. Em repetição com pré-BYE, escolha a janela que cubra a duração de mídia de `chamadas / CAPS`, os 160 ms pré-BYE e a margem do executor.

Conclua as pendências do laboratório isolado por modo antes de transferir perfis ao produto. Para medidas de capacidade comercial e kernel forwarding, os pré-requisitos continuam sendo bancada nativa reservada, módulo compatível e gerador qualificado. O áudio de voz e os soaks exigem evidência própria.

## Fila local em 27 de dezembro de 2026

Os dois braços c688 passaram na auditoria. A primeira rodada Bridge 2×2 c500/1.800 s foi interrompida após o início de duas novas VMs QEMU. O diretório `E:/Luminor-SBC-evidence/docker-bridge-c500-w1800-i2-wire-gzip-quiet160-guard-clock-active.2252a9da` preserva a captura parcial e o controle `host-observations.tsv`. A receita para uma janela livre é `.work/run-docker-bridge.ps1 -Mode bridge -Calls 500 -Window 1800 -Instances 2 -WireCompressed -PreByeQuiet -GuardedSamples -ClockControl active -ScratchMiB 768`. Mantenha a observação do host durante todo o teste e audite após a drenagem. As alternativas para janelas curtas são repetir 160 CAPS em c256 e inverter a ordem c688.
