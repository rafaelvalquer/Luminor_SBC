# Luminor SBC

- Leia o plano mestre (`MASTER_DEVELOPMENT_PLAN.md.txt`) e consulte `PROJECT_STATUS.md`, `DEVELOPMENT_PLAN.md` e `TEST_MATRIX.md` antes de alterar o projeto.
- Preserve a ordem de dependências P0–P9 para integração e homologação. Desenvolva em paralelo as frentes independentes de mídia, rede, roteamento e console, com worktrees e responsáveis distintos. Registre impedimentos do ambiente.
- Use OpenSIPS 3.6 LTS com B2BUA e RTPengine. Mantenha o processamento de SIP e RTP local nas engines, independente do plano administrativo.
- Alvo inicial Debian 13 amd64 headless. Distribua binários Go e frontend estático. Preserve a rede e o firewall existentes e vincule interfaces internas a endereços locais.
- Proteja o laboratório contra open relay desde P0. Restrinja origens e destinos e evite credenciais hardcoded.
- Após cada etapa, execute regressões, atualize status e matriz com evidências e faça um commit pequeno na branch `feature/luminor-sbc-v0.1`. Após validar cada etapa, publique o commit na branch de trabalho e avance a main pelo mesmo commit, sem reescrever o histórico. Registre as pendências no status e na matriz. Declare a fase homologada somente quando todos os critérios do plano forem verificados.
- Documente em português brasileiro. Fixe versões após comprovar compatibilidade, registre requisitos e licenças, e mantenha testes de VM e carga separados.
- Marque homologação somente após verificar os critérios do plano mestre. Use evidências reais para chamadas, áudio, codecs, capacidade e segurança.
- O agente principal atua como Lead Architect. Delegue apenas trabalhos independentes aos especialistas relevantes. Defina responsáveis por arquivo, use worktrees para edições paralelas e peça revisão independente para mudanças críticas. O Lead integra, valida, atualiza status e matriz e publica os commits.
- Use a skill do workflow correspondente e a [fila exclusiva da Lightsail](docs/development/codex-workflow.md#fila-da-lightsail) para testes remotos. A VM serve para regressões funcionais. Meça capacidade em bancada dedicada. Baseie otimizações em medições comparáveis e revise alternativas upstream antes de manter um patch.
