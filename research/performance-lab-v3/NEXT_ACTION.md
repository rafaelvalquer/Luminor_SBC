# Próxima ação

Consulte [EXECUTION_STATE](EXECUTION_STATE.json) para localizar os artefatos e distinguir rodadas encerradas de preparos offline. O replay de c1125 preserva o diagnóstico de medição inválida e identifica o terço inicial da janela como o trecho RTP ausente. O SIP p99 de 415,429 ms segue fora do critério.

1. Confirme espaço no volume do sistema, resposta do Docker e uma janela sem concorrência das outras cargas antes de iniciar medições no Ryzen.
2. Compare a sobrecarga do [observador epoll por thread](profiling/epoll-observer/README.md) em janela dedicada antes da triagem P1.2. O unitário Linux e os canários NG e PCMA passaram no Debian local.
3. Rode c128 a 10 CAPS com `-nostdin` no gerador direto e no Bridge. No [canário WSL2 c16](capacity/README.md#entrada-interativa-do-sipp-no-wsl2), essa opção eliminou o limite observado por processo e preservou as chamadas. Reproduza c1250 em bancada dedicada quando o gerador estiver qualificado para o patamar.
4. Quando houver bancada dedicada, repita o degrau Bridge c1125 com três capturas nas posições planejadas. Use a série para refinar o intervalo de capacidade e mantenha o teste de recuperação do NG separado da comparação de CPU.

A prova QEMU de reoferta PCMA já confirmou kernel → userspace → kernel e preservação de RTCP. Capacidade em kernel exige bancada nativa e gerador qualificado. As oito coortes direcionais RC.2 no Ryzen já passaram. A requalificação na Hostinger depende da autorização da transferência dos insumos.
