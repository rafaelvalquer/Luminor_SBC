# Canário 3.0 na Hostinger

Primeira tentativa em /tmp/luminor-codex-v3.0mJMOV, com executor 62a27f23. Foram confirmados dois pollers e dois epolls de mídia no RTPengine 12.5.1.31. O escopo de PID e start_ticks atribuiu a CPU a um único daemon. Foram geradas as cinco janelas de relatório e o sampler mediu PSS. SIP teve 100% de sucesso em Bridge c64, com 64 chamadas médias e zero sessões residuais.

A rodada foi corretamente classificada INVALID_MEASUREMENT. A primeira das três amostras não gerou PCAP e seu log estava vazio. As duas seguintes tiveram zero descarte do tcpdump e zero perda interna estimada. A instrumentação passa a registrar a prontidão do tcpdump, medir cada amostra a partir dela e graduar o buffer de captura pela carga. O baseline da matriz Ryzen permanece com o executor congelado.

SHA-256 do result.json conferido contra o manifesto: 85c211a2dc53b07c22c67ea51f7b71c54727391b4641c9f94b46b4e2e8eaef92. Os dados brutos ficam no diretório da rodada e a cópia local em .work/hostinger-v3-20261225-214849.
