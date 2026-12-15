# Custo da observabilidade

Use uma carga fixa previamente aprovada e repita uma série alternada com o mesmo cenário, versão, CPU, duração e topologia. Mantenha os controles obrigatórios de segurança.

| Série | Variantes |
| --- | --- |
| Sinalização e mídia | Perfil mínimo suportado, CDR comercial, SIP Ladder, Routing Trace e Call Intelligence |
| Saúde e persistência | Health Intelligence, Journal v1, Journal v2 e observabilidade completa |
| Consultas operacionais | Management API, Console 2.0 e CLI & Diagnostics com taxas de consulta registradas |
| Captura | Sem captura operacional, SIP somente e SIP com mídia |

Registre CPU, RSS, pico de memória, disco, WAL, bytes de journal, pressão EVI, descartes, tamanho de filas e tempo até eliminar o backlog. Mantenha a coleta de qualidade constante entre variantes e quantifique seu custo separadamente.

Os 200 marcos CDR reconciliados e a ausência de contrapressão EVI na prova curta da Hostinger confirmam a projeção naquele bloco. O custo incremental dos recursos permanece pendente de um comparativo à mesma carga. A documentação do Core preserva as séries anteriores de journal e coleta. [Call Intelligence e Health Intelligence](../../docs/development/call-health-intelligence.md)

No patamar PCMA de 30 minutos, cada PCAP integral ocupou 784.128.768 bytes. Na Hostinger, a memória de arquivos do cgroup chegou a 226,8 MiB e a anônima chegou a 38,6 MiB. São medições com captura integral ativa. A comparação a carga fixa entre os perfis de instrumentação ainda é necessária antes de usar a captura reduzida como evidência de qualidade.
