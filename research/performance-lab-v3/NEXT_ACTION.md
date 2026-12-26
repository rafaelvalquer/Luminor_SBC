# Próxima ação

Consulte [EXECUTION_STATE](EXECUTION_STATE.json) para localizar os artefatos e distinguir rodadas encerradas de preparos offline. O replay de c1125 preserva o diagnóstico de medição inválida e identifica o terço inicial da janela como o trecho RTP ausente. O SIP p99 de 415,429 ms segue fora do critério.

1. Confirme espaço no volume do sistema, resposta do Docker e uma janela sem concorrência das outras cargas antes de iniciar medições no Ryzen.
2. O [primeiro bloco c1000 sem o observador](profiling/epoll-observer/README.md#resultado-do-primeiro-bloco-sem-observador) está elegível, com delta médio de CPU de −7,55% e piora de +1,502 ms de p99 RTP no par inverso. A confirmação exige dois blocos adicionais e espaço para capturas. A coleta NG passou com quatro daemons. Prepare o executor P4 c128 com quatro shards fixos, contabilidade por PID e start_ticks e drenagem auditada por porta. A [triagem c128 dos cinco tamanhos](profiling/epoll-observer/README.md#triagem-dos-cinco-tamanhos-no-c128) já passou nos gates exploratórios. O [bloco de sobrecarga a 128](profiling/epoll-observer/README.md#janela-de-30-s-no-debian-wsl2) demonstrou coleta por worker, com CPU inconclusiva.
3. Mantenha 32/1 como referência de pesquisa. A [campanha F c1000](results/EXP-EPOLL-001-RYZEN.md#resultado-dos-seis-pares) encerrou com 6/6 pares elegíveis e `NO_CONFIRMED_GAIN`. Uma nova confirmação de F exige janela de bancada dedicada e observação da reserva.
4. Quando houver bancada dedicada, repita o degrau Bridge c1125 com três capturas nas posições planejadas. Use a série para refinar o intervalo de capacidade e mantenha o teste de recuperação do NG separado da comparação de CPU.

A prova QEMU de reoferta PCMA já confirmou kernel → userspace → kernel e preservação de RTCP. Capacidade em kernel exige bancada nativa e gerador qualificado. As oito coortes direcionais RC.2 no Ryzen já passaram. A requalificação na Hostinger depende da autorização da transferência dos insumos.
