# Próxima ação

Leia [EXECUTION_STATE](EXECUTION_STATE.json) para localizar a matriz Bridge c1000 e a execução QEMU. A triagem terminou com 30 rodadas elegíveis para comparação de CPU e G segue para confirmação. O canário Ryzen passou. Antes da próxima carga no Ryzen, recolha a prova do guest e confirme a liberação da trava.

O usuário autorizou criar uma VM no Docker local. Prepare o build Debian 13 e a prova QEMU com rede desabilitada, módulo somente no guest e dois daemons. Execute após a liberação do Ryzen. Valide ptime, bytes PCMA, contadores por fluxo e teardown. A VM TCG fornece prova funcional; capacidade depende de bancada apropriada.

O stall de OpenSIPS c350 foi observado novamente na Hostinger e o reteste instrumentado passou. A série por identidades usa um worktree dedicado. Verifique as contagens reais no PCAP, a distribuição dos buckets nas offers e as coletas de processos em torno da interrupção de progresso. A investigação do caminho em userspace depende de perfil simbolizado.

O canário 5bdf3376 validou fases, atribuição de processos e três amostras RTP na Hostinger e no Ryzen. A fila 94209 fez o canário local e parou no build do guest por um pacote virtual. A tentativa corrigida usa .work/p3-qemu-retry-20261225-231953. Após a VM sair, use run_ryzen_epoll_abba.ps1 para confirmar G, preservando três capturas e o gate de 5 ms.
