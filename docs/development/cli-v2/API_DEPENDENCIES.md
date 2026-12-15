# Inventário inicial e dependências

| Seção 35 / extensão | Estado inicial e fonte |
| --- | --- |
| version, status, health, sip status | Implementados com systemd e ping NG. Agent expõe histórico funcional e avaliação temporal |
| media status, media sessions | Implementados por systemd/NG. Lista limitada a 64 |
| media codecs | Inventário RC.2 existente. Capacidades completas e codecs negociados sem contrato geral |
| doctor | Pendente. Reutilizar systemd, Node Agent, NG e inventário local |
| sip trunks | Consultar perfil de revisão via Management API com projeção sem credenciais |
| sip sessions | Sessões lógicas ativas por perna sem contrato verificado. CDR e RTP não substituem diálogos |
| routing test | Usar simuladores autenticados legado e V2 |
| config validate/apply/versions/deployment/rollback | Implementados. API preserva RBAC, auditoria e semântica de fila |
| network check, security status | Pendente. Inventário do Node Agent e fontes locais disponíveis. Avaliação de políticas exige evidência adicional |
| backup, restore, upgrade | Scripts de laboratório e procedimentos de manutenção. Falta interface operacional de produção estável |
| logs, support-bundle | Pendentes. Usar journal por unidades conhecidas e projeção positiva no pacote |
| banner | Pendente. Usar dados locais e snapshot de saúde existente |
