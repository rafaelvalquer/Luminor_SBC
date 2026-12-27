# Retomada da pesquisa no Ryzen

Leia [estado persistente](EXECUTION_STATE.json), [próxima ação](NEXT_ACTION.md), [estado da pesquisa](RESEARCH_STATUS.md) e [critérios de conclusão](COMPLETION_CRITERIA.md) antes de gerar carga. O status da execução e cada diretório bruto ficam vinculados na matriz da respectiva branch.

| Frente | Branch e checkpoint publicado | Worktree |
| --- | --- | --- |
| Candidata, relógio e CAPS | `research/luminor-sbc-performance-v3`, `6ad127fa` | `.worktrees/perf-v3-dev` |
| Topologias por modo em quatro e oito vCPUs | `research/luminor-sbc-docker-topologies`, `0dfe52e2` | `.worktrees/perf-v3-docker-topologies` |
| Gerador de oito shards e escala | `research/luminor-sbc-fixed-generator`, `599b2c3b` | `.worktrees/perf-v3-fixed-generator` |
| RC.2 e áudio | `research/luminor-sbc-docker-rc2`, `0ed15baa` | `.worktrees/perf-v3-docker-rc2` |

## Evidência que orienta a retomada

- Bridge c500/300 s em 1×4 passou nos sete gates. O 2×2 da sequência inversa ficou inválido no relógio de parede por inversão de BYE/200. O replay suplementar confirmou 10.656 operações NG e 35.520.002 registros RTP. [Auditoria](candidate/README.md#bridge-c500300-s-com-relógio-monotônico-na-sinalização)
- Bridge 2×2 com quatro vCPUs e oito shards passou em c632/90 s a 10 CAPS. Em c752/90 s, 2×2 e 4×1 excederam o p95 RTP por fluxo no segundo e terceiro recortes, respectivamente. A auditoria contínua passou nos dois braços. Verifique os diretórios em `EXECUTION_STATE.json` da branch de gerador fixo.
- Bridge c128/30 s entregou 80 CPS e 79,967 CAPS com os sete gates. A coleta SIP/NG ao vivo recusou um empate. O replay suplementar opt-in comprovou os ciclos sem inferir ordem entre os dois datagramas de shards independentes. O controle com CPU reservada ficou inválido no relógio de parede. [Rampa](candidate/README.md#campanha-de-taxa-de-estabelecimento)
- PCMU e G.729 completaram as topologias em c128/30 s. Os braços 4×1 a c252/60 s passaram nos sete gates. Os controles 1×4 e 2×2 do mesmo bloco estão na fila serial no checkpoint desta nota. Compare CPU, memória e latência com os hashes de fonte do bloco.

## Como retomar o laboratório

Verifique Docker, processos de laboratório, espaço no volume E e o inventário de vCPUs SMT. Execute somente uma carga por vez. Os artefatos grandes ficam em `E:/Luminor-SBC-evidence`. A imagem local, runtime selado e comando Docker estão no [procedimento da candidata](candidate/README.md#bancada-dedicada-para-capacidade). Para Bridge e pass-through, reexecute os gates da raiz do repositório no Debian WSL2 com `bash research/performance-lab-v3/candidate/audit-docker-bridge.sh DIRETORIO_DA_RODADA`. Em repetição com pré-BYE, escolha a janela que cubra a duração de mídia de `chamadas / CAPS`, os 160 ms pré-BYE e a margem do executor.

Conclua as pendências do laboratório isolado por modo antes de transferir perfis ao produto. Para medidas de capacidade comercial e kernel forwarding, os pré-requisitos continuam sendo bancada nativa reservada, módulo compatível e gerador qualificado. O áudio de voz e os soaks exigem evidência própria.

## Fila local em 27 de dezembro de 2026, 14h34 no Ryzen

O primeiro controle PCMU 2×2 c252/60 s iniciou em `E:/Luminor-SBC-evidence/docker-passthrough_g711-c252-w60-sbc4-i2-wire-gzip-quiet160-guard.44dfddd5`. A fila é PCMU 2×2 → 1×4, depois G.729 1×4 → 2×2, auditando cada execução. O launcher local é `.work/run-passthrough-eight-matrix.ps1 -At252` na worktree de topologias. Antes de repetir qualquer braço, verifique o contêiner, `exit-code.txt` e o diretório `audit.*` recém-criado do codec.
