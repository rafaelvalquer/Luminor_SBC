# Próxima ação

Leia [EXECUTION_STATE](../performance-lab-v2/EXECUTION_STATE.json) para localizar a matriz Bridge c1000 ainda ativa no worktree perf-epoll-codex. Consulte os logs e preserve cada resultado. O primeiro bloco ainda não tem comparação completa. Em perf-v3-dev, valide os novos instrumentos sem alterar os arquivos que o contêiner da matriz usa.

O usuário autorizou criar uma VM no Docker local. Prepare o build Debian 13 e a prova QEMU com rede desabilitada, módulo somente no guest e dois daemons. Execute após a liberação do Ryzen. Valide ptime, bytes PCMA, contadores por fluxo e teardown. A VM TCG fornece prova funcional; capacidade depende de bancada apropriada.

O ensaio OpenSIPS c350 está em investigação offline. Use os dados da linha P2 para planejar perf por PID e coleta antes e durante o teardown, com tráfego SIP válido e workloads autorizados.

A tentativa de desacoplar a fila como processo Windows terminou ao fechar o shell pai. A fila foi reativada na sessão operacional 46775, aguardando docker wait. Se a sessão terminar, confirme o estado da matriz e retome after-matrix.ps1 com o checkpoint 62a27f23, preservando diretórios de tentativas anteriores.
