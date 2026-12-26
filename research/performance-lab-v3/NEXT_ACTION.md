# Próxima ação

Consulte [EXECUTION_STATE](EXECUTION_STATE.json) para localizar os artefatos e distinguir rodadas encerradas de preparos offline. O replay de c1125 preserva o diagnóstico de medição inválida e identifica o terço inicial da janela como o trecho RTP ausente. O SIP p99 de 415,429 ms segue fora do critério.

1. Confirme espaço no volume do sistema, resposta do Docker e uma janela sem concorrência das outras cargas antes de iniciar medições no Ryzen.
2. Faça o canário do [observador epoll por thread](profiling/epoll-observer/README.md) com RTPengine próprio, confirme a cobertura dos pollers e compare a sobrecarga. O unitário Linux e o controle negativo passaram no Debian local. Repita a triagem P1.2 em diretório novo e preserve a tentativa interrompida.
3. Execute a [fixture P2 de reconciliação NG](multi-instance/NG_DEFERRED_CLEANUP_WIRE.md) em um daemon descartável. Os testes offline cobrem posse, geração, endpoints e idempotência. A execução no fio precisa confirmar a deleção dirigida e a mídia da sobrevivente com encerramento SIP simulado.
4. Quando houver bancada dedicada, repita o degrau Bridge c1125 com três capturas nas posições planejadas. Use a série para refinar o intervalo de capacidade e mantenha o teste de recuperação do NG separado da comparação de CPU.

A prova QEMU de reoferta PCMA já confirmou kernel → userspace → kernel e preservação de RTCP. Capacidade em kernel exige bancada nativa e gerador qualificado. As oito coortes direcionais RC.2 no Ryzen já passaram. A requalificação na Hostinger depende da autorização da transferência dos insumos.
