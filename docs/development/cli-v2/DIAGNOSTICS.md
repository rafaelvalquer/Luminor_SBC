# Diagnósticos

Execute `status`, depois `health` e `doctor` no namespace autorizado. Compare a hora da amostra do Health Intelligence, seu estado de processo e seu resultado funcional. Em caso de amostra vencida ou socket inacessível, o diagnóstico preserva o estado desconhecido. O ping NG local usa loopback. A ausência de pong pede conferência do namespace e do resultado funcional do agente. Um pong verifica resposta de controle. Áudio, negociação e capacidade exigem evidência de chamadas.

O Doctor inclui ID, componente, categoria, resultado, evidência, hora, duração, motivo e orientação aplicável. `PASS` confirma a observação indicada, `WARN` sinaliza degradação ou evidência parcial, `FAIL` registra falha observada, `UNKNOWN` indica verificação inconclusiva e `SKIPPED` cobre condição opcional inaplicável. O Doctor consulta o systemd e distingue o estado da unidade da prontidão funcional. O check PostgreSQL observa aceitação no socket convencional. As leituras de disco e inodes usam o volume raiz e alertam a partir de 90%. A presença do módulo RTPengine informa disponibilidade observada do módulo. O uso por fluxo requer outro contrato.

Use `network check` para comparar o inventário do namespace, seus contadores e os listeners nas portas usuais. O diagnóstico de DNS lista os servidores configurados e não gera consultas externas. `security status` informa quais controles ficaram sem evidência. A validade do certificado é calculada por intervalo de datas no PEM público fornecido. Cadeia, hostname e TLS em uso exigem validação própria.

Abra o bundle somente em ambiente apropriado e confira `sha256sum -c checksums.sha256` no diretório extraído. Revise o manifesto e a lista de fontes indisponíveis antes de compartilhar.
