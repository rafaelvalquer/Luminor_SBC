# OpenSIPS c350 na Hostinger

Oito arquivos do ensaio Luminor no commit 3364022 conferem com os manifestos. Foram registrados 18.382 tentativas, 532 estabelecimentos, 182 chamadas concluídas, 90.995 retransmissões de ingresso, 533 offers NG e 182 deletes. A diferença de 351 coincide com as sessões residuais observadas.

O último NG ocorreu às 21:25:29,813Z, aproximadamente 18 s após o primeiro DELETE. O primeiro aviso de b2bl-clean ocorreu às 21:27:53Z. Os avisos tardios podem refletir falta de progresso, sem estabelecer a causa. O prefixo B2B 473 concentrou tanto Luminor como Standard. Standard completou 18.365 chamadas, mas degradou com p99 de 924,874 ms e cinco sessões residuais. As offers NG em Luminor tiveram mediana de 0,267 ms e máximo de 49,396 ms.

O próximo ensaio deve identificar o papel de cada PID, medir filas UDP, tempos NG, steal, CPU e perfil dos workers durante a rampa e início do teardown, e observar a distribuição de buckets com SIP válido. A captura histórica não contém pilhas. A versão de código local mostra inserção em bucket e limpeza sob trava, cuja equivalência com os binários da campanha precisa ser confirmada. Os dois RTPengines estrangeiros no sampler histórico invalidam a atribuição de memória ao daemon da rodada.

O documento Luminor_SBC_Auditoria_Performance_2026-12-25.md não apareceu nas referências ou nos diretórios de pesquisa examinados. Este diagnóstico usa os arquivos brutos e a configuração versionada.
