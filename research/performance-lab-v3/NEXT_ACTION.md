# Próxima ação

Leia [EXECUTION_STATE](EXECUTION_STATE.json) para localizar as duas séries ABBA ativas. A triagem Ryzen terminou com 30 rodadas elegíveis para comparação de CPU. A confirmação de G usa 12 rodadas e três amostras RTP por rodada. Confira as exclusões com analyze_epoll_matrix.py e conserve a prioridade da fila de medição.

O guest Debian 13 em Docker concluiu as provas PCMA, PCMU, G.729 e RTCP. Use o resultado de kernel como base funcional. Comparações de custo e capacidade dependem de bancada nativa com gerador e NIC qualificados. Os casos mistos e transições ficam para a próxima janela do guest.

O stall de OpenSIPS c350 foi observado novamente na Hostinger e o reteste instrumentado passou. A série por identidades usa um worktree dedicado. Verifique as contagens reais no PCAP, a distribuição dos buckets nas offers e as coletas de processos em torno da interrupção de progresso. A investigação do caminho em userspace depende de perfil simbolizado.

O perfil do stall em dois workers mostra espera por locks B2BL e B2BE. O primeiro recovery zerou as sessões. Use analyze_recovery_abba.py na série Hostinger para comparar incidência por bloco. Diferencie ausência de alerta, saúde de SIP e integridade de mídia.
