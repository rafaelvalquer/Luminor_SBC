# Mudanças

- L0. Inventário da CLI, baseline e matriz de integração.
- L1. Ajuda, cancelamento e limite de resposta HTTP.
- L2. Doctor somente leitura e histórico do Health Intelligence.
- L3. SIP, mídia e simulação por revisão com contratos existentes.
- L4. Geração de configuração, rede e controles defensivos.
- L5. Journal por metadados e pacote local com manifesto e checksums.
- L6. Banner próprio, hook de login opt-in e regressão determinística.
- L7. Correções da revisão independente, validação Debian, artefato e plano de rollback.
- Validação complementar da candidata em VM Debian sem rede, com systemd, RC.2, chamadas PCMA, journal, console virtual e ciclo de publicação e rollback.
- Prova de pré-login em agetty e renderização SSH em PuTTY gráfico para Linux.
- Uptime do processo OpenSIPS medido pelo systemd e avaliação funcional visível em status de sinalização e mídia.
- Projeção de encaminhamento e pools RTP em media status. Verificação dos endereços locais de mídia em network check.
- Doctor inclui sessões, encaminhamento observado e pools de portas do RTPengine, com aviso de esgotamento baseado no NG.
- Doctor com `--token-file` confere o arquivo OpenSIPS diante da última revisão aplicada.
- Media codecs mostra as capacidades do binário Debian local e o codec RTP predominante por sessão solicitada.
- Media status inclui contextos e contadores acumulados por cadeia de transcodificação do NG primário.
- Media status com `--rc2` mostra os contadores NG de Standard e Luminor Optimized por geração verificada.
- Network check compara sockets de uma revisão autorizada. Doctor inclui rotas e contadores de interface.
