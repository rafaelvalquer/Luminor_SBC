
# Indicação de lacunas no SIP Ladder

## Contexto

A prova HEP/SQL do manifesto `210732ab` registrou 27 datagramas em cada chamada. O controle persistiu 27 mensagens. Durante a queda do PostgreSQL, o coletor gravou nove, contou 18 falhas de gravação e deixou o trace com `partial=false`. O plano mestre exige sinalização independente do banco e filas de observabilidade limitadas. A entrega persistente do CDR continua vinculada aos journals. [Reprodução HEP/SQL](../installation/v0.1.0-debian13-validation.md#comparação-hep-e-sql-durante-indisponibilidade-do-postgresql).

## Decisão

O consumidor SQL registra a identidade `(node, boot, id)` quando uma gravação falha ou o resultado do commit fica incerto. Ele agrupa falhas da mesma identidade em memória, até 1.024 identidades com validade de cinco minutos ou o prazo de retenção configurado, o que for menor. A cada segundo tenta atualizar até 32 traces existentes em uma consulta com limite de dois segundos. A exclusão tombstone e a identidade completa limitam o efeito da atualização. A consulta preserva a retenção e permite reentrega com o mesmo resultado.

O PostgreSQL mantém a causa em `capture_gap`, e o trigger mantém `partial=true` em escritas de reconciliação ou do coletor anterior. As APIs e o Console continuam lendo `partial`. Migration e privilégios devem ser aplicados antes de ativar o coletor. A reversão de esquema preserva o valor já gravado em `partial`.

O mapa pertence à goroutine de escrita. A fila UDP preserva seu limite e sua política de descarte. Os logs expõem apenas contadores agregados de falha na tentativa de marcação e descarte de marcadores por expiração, capacidade ou encerramento. Perdas UDP e fila cheia continuam observáveis pelos contadores existentes. A atualização de marca só alcança traces materializados no momento da tentativa. Reiniciar o coletor perde os marcadores em memória ainda pendentes.

## Alternativas e revisão

Gravar a perda só em `partial` permitiria que a reconciliação de ACK apagasse a evidência. Reexecutar o INSERT das mensagens exigiria identidade estável por entrega e deduplicação de commits ambíguos. Uma fila durável também exigiria política de retenção, compatibilidade de restore e avaliação de custo. Revise a decisão se o produto passar a exigir reprodução integral de metadados após a indisponibilidade do banco ou após reinício do coletor.

Os gates desta mudança incluem revisão de arquitetura e de código, isolamento de identidade e permissões, limite do buffer, nova tentativa sem HEP adicional, compatibilidade com a escrita anterior, expiração, retomada em Debian e verificação HEP/SQL com tráfego SIP/RTP. QG7 exige a comparação de carga em bancada com gerador separado.
