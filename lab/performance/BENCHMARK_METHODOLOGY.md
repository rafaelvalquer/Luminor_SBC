# Metodologia de medição

Use UAC e UAS de laboratório, preferencialmente fora do host que executa o SBC, através de rede privada dedicada. A fonte e o destino de cada fluxo precisam estar previamente autorizados. Verifique a ausência de rota padrão IPv4 e IPv6 no namespace de carga. Preserve as regras e listeners do host. Complete um controle direto de cada gerador, com a mesma taxa de pacotes e o mesmo codec previstos, antes de usá-lo para medir o SBC.

Cada rodada precisa de um UUID, horário e fuso, commit, versão e hash dos executáveis, módulos e artefatos licenciados, kernel, CPU efetiva, perfis, duração, packetization, topologia e gerador. Guarde configurações saneadas, estatísticas e os PCAPs sintéticos na área privada. Exporte hashes e métricas agregadas.

## Janelas e contadores

- Na descoberta use smoke, aquecimento, 60 s estáveis e drenagem. Refine em 5 a 10 min e confirme os degraus críticos em 30 a 60 min, três vezes.
- Conte tentativas iniciais únicas por tempo para CAPS, separando retransmissões, tentativas de failover e retries. Conte estabelecimentos únicos observados na janela para CPS. Conte diálogos atendidos e ativos ao longo da janela para concorrência.
- Para transcoding, confirme SDP e payload de cada perna, engine carregada, contadores de frames e áudio decodificado por direção. Registre o worker, a quota, o codec e o caminho de fallback. Para Kernel, confirme contadores de pacotes no módulo e faça a correlação com portas, SSRC e sessões NG.
- Verifique o p99 interno de roteamento de até 5 ms em separado do intervalo INVITE → 200 OK observado pelo endpoint. Use 99,9% de estabelecimento para cenários válidos. Em cenários de rejeição esperada, reconcilie as respostas planejadas separadamente.
- Colete RTP/RTCP por direção, PPS, perda, atraso, duplicatas, jitter, fora de ordem, SSRC e continuidade dos tons. Para frames use contadores, duração p95/p99 e deadlines. Exija zero áudio unilateral, zero descartes introduzidos pelo SBC e zero frames perdidos por saturação no limite recomendado.
- Meça CPU total, por núcleo, processo e worker, frequência, steal, throttling e context switches no Linux. Colete RSS, pico de memória e swap, OOM, UDP receive errors, disco e rede. Calcule CPU por chamada a partir do mesmo intervalo da concorrência ou da quantidade de chamadas concluídas, indicando a unidade.
- Após os BYEs, confirme zero sessões SIP e NG residuais, zero portas vazadas e zero duplicatas de chamadas e CDRs. Compare a série de memória e réplicas para detectar crescimento anormal.
- Para Lightsail, mantenha IDs e épocas separados para burst e baseline com o mesmo estado de perfis. Sem a série de créditos, a execução fica sem classificação de capacidade sustentável.

## Contrato da análise offline

Cada arquivo sob `rodadas/` contém um objeto JSON com identificador `id`, `escopo`, `commit`, `comparabilidade_sha256`, `maquina`, `perfil`, `engine`, `cpus`, `eixo`, `fase`, `carga`, `janela_s`, `metricas`, indicadores de verificação e `evidencias`. O mapa de evidências contém arquivos relativos e SHA-256 verificados na leitura. Use chaves obrigatórias `sip`, `modo`, `host`, `gerador`, `drenagem`, `manifesto_runtime` e `manifesto_rodada`, mais `rtp` e `audio` quando há mídia. `engine` é exigido para Standard e Optimized. O manifesto da rodada registra UUID, `inicio_utc`, `fim_utc`, dimensões da campanha, fase, janela, carga e o mapa `sha256` das outras evidências. O analisador exclui tentativas que reutilizam evidência de SIP ou do gerador. Os indicadores e nomes de métricas validados estão em [campaign.py](campaign.py).

O hash de comparabilidade deve incluir o conjunto de condições invariantes e identificar o gerador, instrumentação e ambiente. A verificação de cada indicador depende do adaptador e dos artefatos brutos. Em caso de perda da captura, privação do gerador, problema de rede ou evidência incompleta, classifique a rodada como inválida. Somente falhas atribuídas ao SBC entram na busca de saturação. Preserve a tentativa inválida e registre uma nova rodada após corrigir a causa.

## Patamar de concorrência PCMA

O executor roteado de descoberta mantém uma coorte de tamanho fixo após a subida a taxa controlada. Em cada captura as duas pernas têm que mostrar um intervalo comum com todos os diálogos entre ACK e BYE. A amostragem de rede e CPU usa os carimbos da captura local para selecionar a janela e tempo monotônico para calcular as taxas. O p99 de INVITE → 200 abrange a latência até a resposta na perna observada. A aprovação de capacidade exige também o p99 interno.

Em Bridge Userspace o relay inicia com tabela `-1`. Compare os fluxos RTP dos dois hosts. O cálculo do áudio PCMA confirma os ciclos dos tons de 440 Hz e 880 Hz ao longo dos fluxos, além da contagem, sequência, cadência e chegada. O verificador rejeita lacunas maiores que 250 ms na janela central. Déficit que aparece antes da entrada observada no SBC invalida a rodada para inferir capacidade. A prova de qualidade por fluxo desta topologia tem tons comuns a cada direção. Identidade de áudio por diálogo exige correlacionar SDP e SSRC por chamada.

No Bridge local, bridge_internal_latency.py mede o tempo entre o INVITE recebido e o INVITE emitido pelo SBC. A porta RTP da oferta SDP do UAC identifica a requisição NG offer. O cookie e a porta do cliente vinculam a resposta NG à requisição, e a porta RTP do relay identifica o SDP do INVITE de saída. A análise exige uma correspondência única e cronologia íntegra para todas as chamadas. O intervalo inclui a alocação de mídia e fica separado do INVITE → 200 OK observado pelo UAC. [Medidas e hashes](evidence/bridge-ryzen-routing-latency.json)

### Trânsito RTP por quadro

`rc2_frame_latency.py` recebe o PCAP integral e o relatório RC.2 local já validado. Confere o SHA-256 da captura, deriva do mesmo arquivo a sinalização SIP/NG e vincula as duas pernas pelo SDP da oferta NG. Pareia por posição de amostra a partir dos primeiros quadros validados em cada fluxo, com rastreamento de unicidade e causalidade. A seleção dos percentis utiliza o instante de entrada no intervalo SIP. A análise é offline e exige memória proporcional à quantidade de quadros na janela. Execute em bancada separada da carga. [Exemplo medido](evidence/rc2-local-frame-latency-150-60.json)

O verificador de roteamento interno calcula percentis por posto na amostra de estabelecimentos capturados, arredondando a posição para cima. Com até 99 chamadas por coorte, o p99 é o valor máximo desses estabelecimentos. A janela longa mede continuidade após a abertura e a série de CAPS exige oferta sustentada medível separadamente.

### Evidências sob maior carga

Os limites de portas, descritores, RAM e disco são calculados antes de subir a coorte. A reserva se aplica à carga planejada e não determina a capacidade do SBC. O executor preserva a rodada inválida, distingue falhas do gerador, enlace, captura, recursos e SBC e exige continuidade nas duas entradas antes de atribuir perdas ao relay.

As rodadas de descoberta e qualificação publicadas a alta carga preservam provas de fluxo e áudio. As variantes FIFO da Lightsail continuam integrais. A fila de escrita mantém oito lotes de 8 MiB, confere o número de bytes e encerra com erro quando a prova de escrita diverge. Os PCAPs podem ser transferidos para retenção privada somente após verificação do tamanho, hash descompactado e hash do arquivo compactado. O perfil reduzido por amostragem ainda requer prova de equivalência com as perdas, lacunas, duplicatas e alterações de payload detectadas pelo validador integral.

O diagnóstico de socket usa um processo RTPengine recém-iniciado no namespace descartável. O rastreio é limitado às operações de criação de socket, bind e epoll_ctl. As mesmas marcas de tempo em SIP/NG permitem localizar o intervalo de execução de cada socket. As latências rastreadas são tratadas como diagnóstico. [Provas da captura FIFO](evidence/bridge-kernel-lightsail-150-capture-sink.json) · [Diagnóstico](evidence/lightsail-ng-ordinal-threshold.json)

### Discovery com captura compactada na Lightsail

O Bridge PCMA Kernel local aceita captura gzip sem perdas. O mesmo analisador verifica fluxo, sequência, cadência, jitter e payload em todas as pernas. A extração SIP/NG e o analisador RTP leem a saída descompactada em fluxo. O gravador e o leitor conferem independentemente o tamanho e o SHA-256 dos bytes originais. São preservados os descartes do capturador, a verificação das portas Kernel, o p99 interno e a drenagem NG.

O teto lógico segue o planejador PCMA. Um teto físico opcional usa o `LimitFSIZE` da unidade para limitar o arquivo gravado e o pré-teste mantém a reserva de disco além desse teto e dos 32 MiB reservados para a extração SIP/NG. Excesso de tamanho, falha de gravação, erro na extração ou divergência do hash invalidam a prova de captura. A semântica de SIP é avaliada separadamente da integridade dos bytes. O modo reduz armazenamento e trabalho de gravação. CPU e latência precisam ser medidas para cada degrau. O modo de amostragem de mídia e estatísticas por socket continua dependente de uma prova de equivalência própria.
