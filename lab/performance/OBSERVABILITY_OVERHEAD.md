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

A captura imediata do diagnóstico RC.2 a 100 chamadas e 50 CAPS registrou 32 descartes do tcpdump na terceira rodada. A repetição em buffer validou a sequência ABBA inteira, com captura integral e zero descartes em cada rodada. O controle de qualidade exigiu SIP, sequência RTP, áudio e contadores NG em todas as rodadas. O custo de CPU incremental da coleta aguarda medição pareada. [Evidência da repetição](evidence/rc2-abba-100.json)

No Bridge local a 400 chamadas, o PCAP integral descartou 249.747 pacotes com o cgroup limitado a 275 MiB. A repetição com 1 GiB gravou 1,384 GB em PCAP, com quatro pernas completas, zero descartes e zero OOM. O pico de cache de arquivos foi de 904,3 MiB e o pico de memória anônima foi de 77,7 MiB. A primeira tentativa fica classificada como FAIL_CAPTURE. [Dados da comparação de captura](evidence/bridge-local.json)
