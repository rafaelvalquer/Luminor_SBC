# Luminor SBC

- Leia o plano mestre (`MASTER_DEVELOPMENT_PLAN.md.txt`) e consulte `PROJECT_STATUS.md`, `DEVELOPMENT_PLAN.md` e `TEST_MATRIX.md` antes de alterar o projeto.
- Desenvolva em ordem P0–P9 e registre impedimentos do ambiente. Avance nas tarefas independentes.
- Use OpenSIPS 3.6 LTS com B2BUA e RTPengine. Mantenha o processamento de SIP e RTP local nas engines, independente do plano administrativo.
- Alvo inicial Debian 13 amd64 headless. Distribua binários Go e frontend estático. Preserve a rede e o firewall existentes e vincule interfaces internas a endereços locais.
- Proteja o laboratório contra open relay desde P0. Restrinja origens e destinos e evite credenciais hardcoded.
- Após cada etapa, execute regressões, atualize status e matriz com evidências e faça um commit pequeno na branch `feature/luminor-sbc-v0.1`. Após validar cada etapa, publique o commit na branch de trabalho e avance a main pelo mesmo commit, sem reescrever o histórico. Registre as pendências no status e na matriz. Declare a fase homologada somente quando todos os critérios do plano forem verificados.
- Documente em português brasileiro. Fixe versões após comprovar compatibilidade, registre requisitos e licenças, e mantenha testes de VM e carga separados.
- Marque homologação somente após verificar os critérios do plano mestre. Use evidências reais para chamadas, áudio, codecs, capacidade e segurança.
