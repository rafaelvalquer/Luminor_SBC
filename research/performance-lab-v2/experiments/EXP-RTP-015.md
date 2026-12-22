# EXP-RTP-015 — Luminor Hybrid Media Dataplane

ID: EXP-RTP-015
Título: Luminor Hybrid Media Dataplane (seleção de caminho por sessão)
Hipótese: Após a avaliação dos experimentos, selecionar o caminho adequado por sessão
(kernel fast path, userspace fast path, dataplane convencional, transcoding especializado),
garantindo consistência de estado e continuidade de áudio; a arquitetura híbrida somente é
desenvolvida se os experimentos individuais justificarem sua complexidade.
Fundamentação científica: Cada caminho tem custo e restrições; a seleção por sessão deve
preservar as responsabilidades de um SBC (segurança, NAT, routing, SDP, DTMF, RTCP,
renegociação, fallback, observabilidade, encerramento).
Commit baseline: 55daf2c190dffe94be1d90b7129c36ad043c922e
Commit candidato: -
Hardware: Ryzen 9 5950X (16 núcleos/32 threads) e Hostinger (4 vCPUs, EPYC)
Configuração: critérios de seleção (elegibilidade do fluxo, codec, exigência de
encaminhamento, disponibilidade de kernel/io_uring/XDP); fallback seguro.
Afinidade: -
Versão do kernel: documentar no ambiente de execução
Versão do SBC: baseline 55daf2c
Metodologia: consolidar os vencedores dos experimentos; comparar baseline vs candidatos
isolados e combinados; validar interações negativas e qualidade de áudio.
Resultados: PENDENTE
Ganho de CPU: PENDENTE
Ganho de capacidade: PENDENTE
Impacto na latência: PENDENTE
Impacto na qualidade: PENDENTE
Regressões: PENDENTE
Classificação: PENDING
Próxima ação: aguardar resultados dos experimentos vencedores; desenvolver RC.1 isolada.

## Resultado (2026-12-22) — protótipo do núcleo

Implementado `rtp-fastpath/hybrid-dataplane/src/fastpath.c` integrando shard por Call-ID,
SPSC por worker, pool por worker, hot/cold e lote adaptativo, com testes de correção
(todos passaram) e benchmark contra implementação ingênua (mutex + AoS + pool global +
lote fixo): ganho de **2,8× (1 worker), 5,3× (2) e 7,9× (4)** em pps (medianas de 3
repetições); escalabilidade 3,37× vs 1,20× do ingênuo. Dois bugs reais corrigidos (piso do
lote e invariante do pool). Classificação: WINNER (protótipo); validação no SBC real
pendente. Detalhes em `rtp-fastpath/hybrid-dataplane/RESULTS-EXP-RTP-015.md`.

## Local do experimento

- Diretório: `rtp-fastpath/hybrid-dataplane`
