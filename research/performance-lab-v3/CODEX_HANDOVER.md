# Retomada da pesquisa no Ryzen

A retomada de 1º de janeiro de 2027 parte da branch de pesquisa sincronizada em b6f0f9ad. O melhor patamar G.729 confirmado é 4×1 c1640/600 s a 10 CAPS. A recolha c2000 localizou espera de 11,611 ms do poller em uma pausa de 11,666 ms na NG 22253, com CPU atribuída a threads da Management API e payload íntegro. A prova não aprovou capacidade. O braço G.729 nice 5 está com executor 10184 e auditoria 12896. Os únicos testes de carga devem usar a trava nativa compartilhada. A repetição Bridge c1000 falhou no p99 RTP e na vinculação da sonda UDP. Consulte o [manifesto](EXECUTION_STATE.json) para distinguir as execuções atuais dos registros históricos abaixo.

Leia [estado persistente](EXECUTION_STATE.json), [próxima ação](NEXT_ACTION.md), [estado da pesquisa](RESEARCH_STATUS.md) e [critérios de conclusão](COMPLETION_CRITERIA.md) antes de gerar carga. O status da execução e cada diretório bruto ficam vinculados na matriz da respectiva branch.

| Frente | Branch e checkpoint publicado | Worktree |
| --- | --- | --- |
| Candidata, relógio e CAPS | `research/luminor-sbc-performance-v3`, checkpoint Bridge de cinco minutos em `9a9a4f50` | `.worktrees/perf-v3-dev` |
| Executor do SBC completo em quatro vCPUs | `research/luminor-sbc-performance-v3-pass-through`, `693e9f53` | `.worktrees/perf-v3-full-pass-through` |
| Executor experimental com tracefs, ciclo de vida UDP e coleta NG 22252 no Bridge completo | `research/luminor-sbc-performance-v3-sipp`, `190bb183` | `.worktrees/perf-v3-full-sipp` |
| Executor experimental em oito vCPUs | `research/luminor-sbc-performance-v3-eight`, `c8f03d64` | `.worktrees/perf-v3-full-eight` |
| Topologias por modo em quatro e oito vCPUs | `research/luminor-sbc-docker-topologies`, `ecc2f260` | `.worktrees/perf-v3-docker-topologies` |
| Gerador de oito shards e escala | `research/luminor-sbc-fixed-generator`, `4ecaf5ee` | `.worktrees/perf-v3-fixed-generator` |
| RC.2 e áudio | `research/luminor-sbc-docker-rc2`, `0ed15baa` | `.worktrees/perf-v3-docker-rc2` |

## Evidência que orienta a retomada

O transcoding no Ryzen já tem pares c200 e c600 e diagnóstico offline de cauda por direção. No G.729, a candidata 4×1 c1500 tem resultado de cinco minutos e preflight de pools para a instalação descartável. [Transcoding](results/CAMPANHA-LEGADO.md#diagnóstico-de-cauda-por-diálogo-em-transcoding) · [RC.1](results/RC1-G729-PREFLIGHT.md#revalidação-c1500-e-faixa-de-portas-para-o-ensaio-de-instalação)

- O c32 do SBC completo aprovou controle e coleta UDP com 384 chamadas por braço. O caso mais lento antes de recvmsg coincidiu com uma espera pronta de 1,720 ms na NG 22252. A contraprova c752 depende de ampliar e qualificar o buffer selado. [Evidências](results/SBC-COMPLETO.md#fila-udp-da-ng-22252-no-bridge-completo-c32)

- Reoferta, DELETE, reciclagem e calibração do TID guest passaram no runtime selado. A próxima coleta deve se limitar à NG 22252 no c32 do SBC completo e vincular o buffer ao recorte PCAP. [Evidências](results/SBC-COMPLETO.md#reoferta-e-reciclagem-no-rtpengine-selado)

- O registro por geração reduziu as consultas a seis no canário. O fechamento direto fora do hook reproduziu uma porta obsoleta e foi detectado; qualifique o fechamento do runtime selado com reoferta e DELETE para avançar ao Bridge completo. [Evidências](results/SBC-COMPLETO.md#portas-rtp-por-geração-do-descritor)

- O coletor binário em memória aprovou as duas ordens e rejeitou saturação real. Ainda há custo em relação ao braço sem sonda. A próxima hipótese é registrar a porta por geração do descritor e validar reuso antes do Bridge completo. [Evidências](results/SBC-COMPLETO.md#buffer-rtp-em-memória-no-canário-udp)

- O canário da fila UDP vinculou os 72 pacotes PCMA por braço nos dois sentidos e nas duas ordens. A espera induzida apareceu antes de `recvmsg`. A sonda síncrona é o oráculo para uma coleta binária de custo conhecido sob carga. [Evidências](results/SBC-COMPLETO.md#canário-da-fila-udp-por-pacote)

- O par c752/90 s do segundo recorte passou no executor e nos replays integrais. O tracefs cobriu as duas guardas, com até 0,709 ms de espera pronta. As pausas de egresso com ingresso ativo reapareceram fora da fatia observada. O próximo canário deve vincular o primeiro ingresso no socket ao retorno de recepção e à emissão no RTPengine. [Evidências](results/SBC-COMPLETO.md#tracefs-no-segundo-recorte-rtp)

- O Bridge c752/90 s com sonda no OpenSIPS vinculou 3.408 operações e seus datagramas em 1.704 diálogos. O replay independente passou SIP/NG, CDR e continuidade por cabeçalhos RTP. A latência RTP do segundo recorte excedeu 5 ms e manteve a rodada inválida para capacidade. [Evidências](results/SBC-COMPLETO.md#ordem-sipng-no-processo-sob-carga)
- No controle c752/90 s com tracefs, a pausa da NG 22251 teve 7,813 ms na vCPU 18. Após a rotação, a NG 22251 teve uma pausa de 17,428 ms na vCPU 20. A espera após o wakeup foi próxima de 5,4 ms nos dois casos. A diferença entre as pausas coincidiu principalmente com o tempo até o primeiro ingresso observado. O canário separado com strace confirmou 12 sequências OFFER/ACK/INVITE no limite do processo OpenSIPS. [Contraprova e evidências](results/SBC-COMPLETO.md#contraprova-com-rotação-dos-pollers)
- No Ryzen, o 4×1 do SBC completo aprovou Bridge c832/90 s a 10 CAPS. O c1000/120 s concluiu carga e passou no replay suplementar, com ordem NG inválida na captura convencional. O primeiro c832/300 s aprovou o replay convencional de 64.629.762 registros RTP e ficou fora da comparação por divergência monotônica em um NG ANSWER. A repetição c832/300 s está em `E:/Luminor-SBC-evidence/bridge-c832-w300-i4-20261228-045642-b54d5e1b67` e excedeu o gate RTP. Feche esse replay e refine em c752/300 s antes da janela de 30 minutos. [Resultados](results/SBC-COMPLETO.md#bridge-41-no-ryzen-com-o-executor-reproduzível) · [Próximo teste](NEXT_ACTION.md)
- O Bridge 2×2 c688/300 s é a maior janela de cinco minutos com todos os replays aprovados. Os pares curtos 1×4 e 2×2 em c688 mediram 11,13% e 12,95% menos CPU por pacote no 2×2. PCMU e G.729 em 2×2 aprovaram c496/60 s. O par de G.729 com oito vCPUs ficou inválido no 2×4. [Tabela por bancada](results/SBC-COMPLETO.md#resumo-comparativo-por-bancada)
- Na Hostinger, o Standard passou no gate interno de rota a 13+13 CAPS/300 s. O Luminor reprovou nas duas classes e o Standard apresentou cauda de RTP no replay diagnóstico. A ordem inversa depende de pelo menos 2.319 MiB livres para o preflight. A Lightsail tem 939 MiB de RAM total e acesso negado aos créditos de CPU. [Hostinger](results/HOSTINGER-RC2-BYE.md#luminor-corrigido-na-mesma-oferta-de-26-caps) · [Lightsail](results/SBC-COMPLETO.md#aws-lightsail)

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
