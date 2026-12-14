# SIP Ladder

Para atualizar uma instalação com um papel PostgreSQL personalizado para o coletor, conceda `UPDATE (leg, attempt)` em `luminor.sip_trace_message` a esse papel antes de iniciar o coletor novo. A migração `00012` aplica essa concessão ao papel padrão `luminor_sip_trace_writer`, quando ele já existe. Instalações novas e restaurações recebem a concessão ao provisionar o serviço.

O console lista as chamadas capturadas e exibe direção, perna, tentativa, método, CSeq, resposta e horário. A identidade do trace permite consultar o desfecho registrado no CDR. A tela usa as mensagens observadas pelo OpenSIPS e apresenta desfechos CDR em separado. O `100 Trying` automático do TM pode sair antes de o tracer B2B iniciar. A captura UDP pode ter lacunas. O estado parcial indica que o coletor identificou uma limitação, como uma perna indeterminada ou o limite de mensagens por chamada.

## Instalação e ativação

1. Aplique a migração `00009_sip_trace.sql` pelo fluxo Goose da instalação. Provisione a credencial PostgreSQL do coletor com os privilégios de escrita especificados na migração. Conceda os privilégios de leitura listados ali à credencial usada pela Management API. A permissão de aplicação `siptrace:read` é concedida aos papéis `admin` e `operator`.
2. Instale o pacote `luminor-sbc-sip-trace` e coloque a credencial PostgreSQL baseada em socket Unix no arquivo `/etc/luminor/sbc/sip-trace-postgres-dsn`. Em `/etc/luminor/sbc/sip-trace.env`, defina `LUMINOR_SIP_TRACE_NODE` com a mesma identidade de `--cdr-node` e `LUMINOR_SIP_TRACE_LISTENERS` com os bind SIP que o coletor deve reconhecer, separados por vírgula. Use `[endereço]:porta` para IPv6.
3. Isole o OpenSIPS e o coletor juntos em um namespace de rede autorizado, sem processos locais não confiáveis. O coletor recebe UDP de `127.0.0.1:9061` em `127.0.0.1:9060`. O transporte local HEP carrega a mensagem em memória até a extração. Mantenha essas portas privadas e o módulo `sipcapture` fora desse perfil.
4. Inicie o coletor nesse namespace. Gere o artefato OpenSIPS com os mesmos parâmetros de CDR da implantação e acrescente `--sip-ladder-trunk` uma vez para cada tronco de entrada autorizado. Confira com `opensips -C` e publique a configuração pelo fluxo da instalação. Faça uma chamada de controle e abra **SIP Ladder** como operador ou administrador.

O coletor retém os metadados por 24 horas por padrão. Um override de systemd pode ajustar `--retention` de um minuto a sete dias. A captura expirada retorna `410` por mais 24 horas após a remoção. A fila é limitada, os descartes aparecem como contadores agregados no journal e a sinalização continua se o coletor ou o PostgreSQL parar. Para desativar, gere o perfil sem `--sip-ladder-trunk`, publique a revisão e pare o coletor.

## Evidência da primeira entrega

Em OpenSIPS 3.6.10, a comparação independente no loopback registrou 14 mensagens SIP e 13 eventos HEP no failover `503 → 200`, 22 e 20 nas duas chamadas com BYE `481` e 19 e 17 no re-INVITE retransmitido e rejeitado com `488`. As diferenças se limitaram ao `100 Trying` automático das transações ingressantes. RTP, RTCP e a limpeza NG passaram nos cenários aplicáveis. Com o coletor ausente, o failover e o BYE terminaram e o CDR preservou sete marcos.

No laboratório integrado, o coletor Go e o spool CDR persistiram 30 mensagens atribuídas a uma perna e 12 marcos de duas chamadas reais. O Chrome consultou a API com PostgreSQL 17 e mostrou o `503` da primeira tentativa, o `200` da segunda e o `488` do re-INVITE. As regressões de privacidade e RBAC cobriram dados sensíveis sintéticos, `401`, `403`, paginação e expiração. A revisão independente verificou o isolamento, as consultas e a concorrência na retenção.

Em três pares de failover no mesmo laboratório, todos os fluxos tiveram 14 mensagens SIP e sete marcos CDR. A mediana observada entre INVITE e `200 OK` foi 3,70 ms com o Ladder desabilitado e 4,02 ms com ele habilitado. A amostra é funcional em loopback. A capacidade sustentada e a homologação integral da versão permanecem na matriz da release.
