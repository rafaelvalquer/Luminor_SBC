# Compatibilidade de APIs

O Console mantém `/api/v1` na origem da Management API e usa o cliente HTTP e os componentes compartilhados com o Alpha. A CLI mantém o socket Unix do Node Agent, o NG em loopback e os endpoints existentes da API. As migrações do Core 13–15 permanecem no mesmo histórico. A composição não acrescenta versão de schema.

| Contrato | Integração |
| --- | --- |
| Sessão, TOTP e RBAC | Token em memória no navegador. Recusas 401 e 403 têm comportamentos distintos. O servidor decide permissões. A CLI lê credenciais de arquivos regulares e protegidos. |
| Configuração | Legado, numeração A/B e HMR usam a revisão persistida. Validação e publicação mantêm os hashes e a fila do Core. RC.2 em rascunho continua rejeitado pelo deploy. |
| Routing Trace e admissão | O Console 2.0 reutiliza o Call Intelligence atual, incluindo as telas de tentativas e recusas. O catálogo do Core preserva causas de ausência de rota e falta de trunk elegível. |
| SIP Ladder | O componente compartilhado mostra transporte e tamanho quando constam nos metadados diagnósticos. Capturas parciais e expiração conservam sua semântica. A CLI aceita o contador adicional `profile_skipped` no journal e conserva a projeção numérica de seu contrato anterior. |
| Saúde | Histórico e incidentes vêm das observações da API. Tempo desconhecido permanece explícito. O dashboard pode usar a contagem inferior da lista RTP parcial e omite as métricas globais sem fonte. |
| Observabilidade | Essential, Standard e Diagnostic continuam sob a política do Core. O campo `observability.cdr_journal_format` aceita v1 e v2. O valor ausente usa v1. Os editores de trunk e de rota preservam o campo no perfil completo. A ativação de v2 exige o spool em execução confirmando a identidade e a capacidade do journal pelo socket privado. A escolha v2 permanece no perfil. |
| Atualização e restauração | A CLI verifica integridade local em `upgrade --check` e `restore --check` e reporta a dependência dos executores. |

[Contratos do Console](../console-v2/API_CONTRACTS.md) · [Dependências da CLI](../cli-v2/API_DEPENDENCIES.md)
