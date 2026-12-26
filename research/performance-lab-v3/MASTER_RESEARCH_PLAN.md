# Luminor SBC Performance Lab 3.0

A missão 3.0 continua a pesquisa em research/luminor-sbc-performance-v3. O worktree da matriz em execução, perf-epoll-codex, permanece com sua coleta original. Alterações nesta branch podem ser qualificadas depois da liberação da bancada.

O [handover](../performance-lab-v2/CODEX_HANDOVER.md), [manifesto baseline](../performance-lab-v2/BASELINE_MANIFEST.json), [arquitetura](../performance-lab-v2/ARCHITECTURE.md) e [critérios](../performance-lab-v2/COMPLETION_CRITERIA.md) continuam aplicáveis. Baseline 55daf2c tem 710 entradas originais verificadas; nenhuma etapa de pesquisa será integrada à main sem autorização específica.

| Linha | Ordem experimental |
| --- | --- |
| P0 Instrumentação | Validar argumentos, proveniência e caminho efetivo, medir processos do ensaio, estatística e integridade RTP sustentada |
| P1 Epoll | Concluir matriz, perf por topologia, confirmação ABBA, tamanho de poller, afinidade e escada de carga |
| P2 OpenSIPS | Analisar c350, observar rampa/teardown com SIP válido e preservar semântica B2BUA e contexto NG |
| P3 Kernel | Qualificar no guest Debian 13 sem NIC, depois comparar caminhos reais e reproduzir em bancada de capacidade |
| P4–P7 Dataplane | Multi-instância, rede, memória e protótipo corrigido, io_uring efetivo e batching orientado pela latência |
| P8–P11 Transcoding e escala | Comparação por direção, matriz RC.2, modelo calibrado, geradores separados e testes de capacidade por modo |
| P12–P18 Entrega | Metas mensuráveis, gates completos, build/rollback e candidata Luminor High Performance Media Dataplane RC.1 |
