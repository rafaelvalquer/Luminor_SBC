# Próxima ação

Leia [EXECUTION_STATE](EXECUTION_STATE.json) para localizar a matriz Bridge c1000 no worktree perf-epoll-codex. Dois dos três blocos terminaram com 20 rodadas elegíveis. Depois da última rodada, confira os manifestos e compare CPU e p99 interno com o controle do mesmo bloco. Antes de outra carga no Ryzen, recolha o canário e a prova QEMU da fila 94209.

O usuário autorizou criar uma VM no Docker local. Prepare o build Debian 13 e a prova QEMU com rede desabilitada, módulo somente no guest e dois daemons. Execute após a liberação do Ryzen. Valide ptime, bytes PCMA, contadores por fluxo e teardown. A VM TCG fornece prova funcional; capacidade depende de bancada apropriada.

O stall de OpenSIPS c350 foi observado novamente na Hostinger e o reteste instrumentado passou. A série por identidades usa um worktree dedicado. Verifique as contagens reais no PCAP, a distribuição dos buckets nas offers e as coletas de processos em torno da interrupção de progresso. A investigação do caminho em userspace depende de perfil simbolizado.

O canário corrigido 5bdf3376 validou as fases, a atribuição de processos e três amostras RTP na Hostinger. O mesmo binário também passou o canário funcional io_uring. A nova fila local 94209 espera a matriz, aponta para .work/p3-qemu-20261225-215510 e só usa o checkpoint 5bdf3376 se os arquivos do executor mantiverem esse conteúdo. A fila anterior 46775 falhará no verificador de versão antes de iniciar qualquer carga.
