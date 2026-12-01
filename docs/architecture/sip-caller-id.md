# Decisão sobre identidade de origem no B2BUA

## Contexto

O plano prevê lista de Caller IDs permitidos por trunk e reescrita autorizada. A identidade de saída precisa sobreviver ao retry sem alterar a identidade do diálogo recebido. A revisão arquitetural foi concluída antes de alterar o compilador. A implementação segue pendente.

## Decisão

A política será opt-in no trunk de ingresso. Depois de identificar a origem e verificar Digest quando configurado, o SBC validará o usuário de `From` contra uma lista exata. Um número de substituição configurado precisa pertencer à lista. A recusa ocorrerá antes de reservar sessão ou mídia. O valor emitido será construído com tokens validados e autoridade administrada, sem copiar parâmetros ou tag do ingresso.

O parâmetro `b2bl_from_spec_param` permite fornecer o `From` ao B2BUA antes da inicialização. No OpenSIPS 3.6.10, a URI é usada no top hiding e armazenada pelo cenário explícito para o retry inicial. A configuração deve evitar que uma entrada inválida acione o fallback do módulo para o `From` recebido. A revisão recomenda zerar a variável com inteiro `0` em cada INVITE inicial se for usada uma variável de worker. O display name fica fora do contrato inicial. [Manual B2B](https://docs.opensips.org/manual/3-6/modules/b2b_logic/#b2bl_from_spec_param-string) · [Implementação do retry](https://github.com/OpenSIPS/opensips/blob/3.6.10/modules/b2b_logic/logic.c#L671-L724)

Uma reescrita em `local_route` altera a mensagem após a criação da entidade e pode divergir do estado guardado no diálogo. As funções de substituição de cabeçalho fornecem outra alternativa, mas precisam de prova de compatibilidade com as duas pernas do B2BUA. A opção nativa evita ampliar os patches da engine neste incremento.

Identidades assertadas pelo originador não concedem autorização. Emissão de PAI dependerá de um domínio de confiança explícito. Requisições de privacidade sem suporte precisam de uma resposta compatível com o mecanismo SIP, sem revelar a identidade configurada. [RFC 3323 §5](https://www.rfc-editor.org/rfc/rfc3323.html#section-5) · [RFC 3325 §5](https://www.rfc-editor.org/rfc/rfc3325.html#section-5)

## Gates de integração

- QG1, QG2 e QG6. Validar origens autorizadas e recusadas, credencial Digest quando aplicável, identidade anônima, privacidade, listas inválidas e perfis mistos no mesmo worker. A recusa deve deixar zero INVITE de saída e zero reserva residual.
- QG3, QG5 e QG8. Validar parser, top hiding, HMR e 503 com retry. Conferir From, tags, ACK, BYE e mídia por perna nas capturas. A identidade deve permanecer coerente durante retry e encerramento. Repetir TLS/SRTP se o perfil exercitado os habilitar.
- QG7, QG9 e QG10. Verificar o custo da verificação adicional no contexto da rota e manter perfil legado byte a byte. Obter revisão independente antes de integrar. QG4 se aplica se houver alteração no C da engine ou na gestão explícita de memória.

Revise a decisão se passar a emitir PAI, se a política de privacidade precisar aceitar anonimização, se a versão do módulo mudar ou se a captura divergir do valor armazenado pelo B2BUA.
