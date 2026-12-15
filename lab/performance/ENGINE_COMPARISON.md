# Comparação Standard e Luminor Optimized

Planeje três séries alternadas Standard → Optimized → Optimized → Standard para cada par de codecs, nas mesmas CPUs e afinidades. Use o mesmo binário de RTPengine, OpenSIPS, SDP, packetization, tom, janela, carga, rede, coleta e condições térmicas. Registre hash do artefato licenciado e as bibliotecas efetivamente carregadas. A seleção no console precisa ser corroborada por contadores de processamento, SDP, RTP e áudio em ambas as pernas. Identifique direção, worker e fallback.

Calcule ganho de capacidade como `(capacidade Optimized / capacidade Standard - 1) × 100`. Calcule economia de CPU como `(1 - CPU por chamada Optimized / CPU por chamada Standard) × 100`. Compare CPU a carga fixa. Compare capacidade entre séries que atingiram os mesmos critérios de qualidade e em ambientes equivalentes.

O comparativo de capacidade ainda está pendente. A verificação preliminar reconferiu em 15/12/2026 o SHA-256 do tarball privado RC.2 (`63792ebdd7a6df3b4a11950c7d03f15eba1016529cc35256ed5a72769f104f50`) e o registro de verificação anterior (`43f2a17bbb434875a9520363964fa320e1b4c87924f989114c579e86a0629719`). Os controles prévios do Core demonstram identidade de payload nas duas variantes em laboratório e fornecem os hashes dos artefatos, com distribuição interna. [Provas RC.2](../../docs/installation/transcoding-rc2.md)
