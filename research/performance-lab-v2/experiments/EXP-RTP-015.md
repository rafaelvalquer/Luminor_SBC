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

## Local do experimento

- Diretório: `rtp-fastpath/hybrid-dataplane`
