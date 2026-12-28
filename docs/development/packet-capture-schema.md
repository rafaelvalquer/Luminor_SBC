# Conciliação do histórico PostgreSQL para Packet Capture

O Core e a integração `615a2f00` publicaram migrações Goose diferentes sob o identificador 17. O Core criou a tabela de observações RTCP. A integração criou a coluna de auditoria de PCAP e as permissões padrão. O schema final mantém as migrações 16 a 22 do Core e representa a captura no schema 23.

O helper do Alpha usa as versões aplicadas e as assinaturas do catálogo. Em um banco da integração legada, Goose aplica a 16 ausente e executa o SQL original da 17 do Core em uma transação sem versionamento. O registro histórico da 17 permanece intacto. Depois, Goose aplica as versões restantes. Uma nova execução reconhece tanto a conclusão da 16 quanto a conclusão da reparação da 17. A coluna e a restrição de PCAP existentes são verificadas antes de escrever no banco. O instalador serializa a atualização e preserva um dump do banco anterior.

O schema 23 concede os cinco acessos básicos apenas quando instala a coluna pela primeira vez. O upgrade de bancos legados conserva o histórico, os grants e as revogações, incluindo uma concessão explícita de `packetcapture:full`. Na recuperação para uma versão anterior do schema, use o dump pré-upgrade. O `Down` do schema 23 recusa a remoção de dados de auditoria.

O restore transacional aceita backups Core 20 a 22 e backups canônicos 23 em destinos 23. Ele recusa um backup mais novo que o destino e um destino posterior ao suportado. Para recuperar um dump original do schema 17 da integração, primeiro promova uma cópia do backup em um PostgreSQL isolado pelo helper, gere um dump canônico e preserve o arquivo original.

## Evidência

- PostgreSQL 17.12, Goose 3.30.2 e contêineres sem rede. O runner `lab/verify-packet-capture-schema.sh` comparou instalação limpa, Core 22, integração 17 original, duas retomadas, restrição de auditoria, política de grants e recusa de downgrade. A divergência na restrição foi recusada antes da atualização da 16. SHA-256 do log `eee350df00173cdd17e1e620ed2a59dee6aa4e4f97f26bdcd142f9f170bf72e8`.
- O runner `lab/verify-unified-postgres-transaction.sh` restaurou os schemas 20, 21, 22 e 23, verificou auditoria e revogação no backup 23 e comprovou rollback após migração ausente, origem 23 em destino 20 e destino 24 com origem 23. SHA-256 do log `a91efe75ae889efff2ac497bd0f150ac490d48d4666679a4011380ee1dd61731`.

Os logs estão na bancada local `.worktrees/v010-pcap-schema-evidence/`. As provas cobrem PostgreSQL e restore transacional. O ciclo de instalação do bundle combinado e a captura pelo Console 2.0 têm validação própria.
