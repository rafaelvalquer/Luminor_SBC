# Limites operacionais

As margens locais verificadas são 36 chamadas Bridge PCMA no Ryzen e 28 chamadas PCMA ↔ G.729 com RC.2 Optimized na Hostinger. A confirmação de capacidade para produção continua condicionada a provas de enlace, gerador e condições sustentadas de cada ambiente.

A faixa verde exige três execuções válidas em janelas de 30 a 60 minutos, com margem inicial de 20% sobre o maior degrau sustentado. Calcule limites separados para concorrência, transcoding e CAPS. Verifique a CPU do núcleo mais ocupado, deadlines de frames, rede e memória sob a carga correspondente. Para VPSs use a série de baseline sustentado ao recomendar operação contínua.

A faixa amarela exige um degrau funcional acima do recomendado, caracterizado com métricas de recursos. A faixa vermelha começa na primeira falha atribuída ao SBC. Refaça o controle do gerador e da captura antes de aceitar a atribuição. Enquanto o primeiro degrau reprovado não for encontrado, o máximo observado indica apenas o ponto atingido na série.

A primeira repetição de 30 minutos passou em carga fixa de dez chamadas. O patamar crítico e o teste real de margem dependem da rampa de descoberta e do refinamento. As guardas de disco, RAM e descritores e a qualificação SIPp são limites da bancada. As quatro tentativas de 50 chamadas a 10 CAPS localizaram divergência RTP no sentido Lightsail → Hostinger. A faixa vermelha de processamento permanece indeterminada nessa topologia. No Ryzen com quatro CPUs reservadas e 128 MiB de SHM, 2.200 chamadas passaram no degrau exploratório de 60 s com p99 interno de 55,838 ms, acima do limite de 5 ms. O patamar de 2.200 fica fora dos critérios de operação. [Medição](evidence/bridge-ryzen-partitioned.json)

A janela Ryzen de 200 chamadas por 30 min completou SIP e mídia, com p99 interno de 18,904 ms acima da meta. Na Lightsail local, 125 chamadas cumpriram 5 ms por 60 s e 137 excederam a meta apesar de SIP e RTP íntegros. Cada medição usou uma vCPU para o SBC. [Janela Ryzen](evidence/bridge-ryzen-200-1800.json) · [Refinamento Lightsail](evidence/bridge-lightsail-loopback.json)

O patamar local Lightsail de 125 chamadas por 30 min exigiria 12.089.344 KiB livres para PCAP e reserva, segundo o planejador. O disco medido nessa fase ficou abaixo de 1,5 GiB livre. A janela de 125 chamadas com p99 dentro da meta continua comprovada por apenas 60 s.

A Hostinger local a 100/8 em RC.2 Optimized cumpriu o p99 interno por 30 min e falhou na continuidade das duas saídas de mídia. O Ryzen local com uma CPU teve a primeira falha observada acima de 700 chamadas nas duas saídas, a 752/152. Na Lightsail local, o Bridge Kernel a 36/8 cumpriu a meta de p99 durante 60 s. A janela de 5 min a 36/8 requer 1.632.256 KiB livres na guarda, enquanto havia 1.320.456 KiB livres após compactar o PCAP de 64 chamadas. A carga de 90 chamadas por 60 s exige 1.409.024 KiB, acima do espaço medido. [Hostinger](evidence/rc2-local-pcma-100-8-1800.json) · [Ryzen](evidence/bridge-ryzen-cpu1.json) · [Lightsail](evidence/bridge-kernel-lightsail-local.json)

A tentativa Kernel de cinco minutos a 15/3 (job `11adbc4f2fe1`) parou na guarda antes da carga. A guarda exige 1.310.720 KiB livres e 114.688 KiB de RAM disponível. A verificação depois da recusa mediu 1.103.508 KiB livres em disco e 210.496 KiB de RAM disponível. A janela de 30 min a 36/8 exigiria 4.251.648 KiB livres com orçamento ampliado de captura.

A Hostinger tem uma janela completa de 30 min a 50/4 no RC.2 Optimized PCMA ↔ G.729, com p99 interno de 1,879 ms. Restam as repetições e a verificação da margem. No Ryzen, a janela de 30 min a 52/4 cumpriu a meta SIP/RTP e p99 interno. O resumo foi reprocessado depois de uma falha em I/O, e a prova final de sockets do executor original ficou ausente. [Hostinger](evidence/rc2-local-pcma-50-4-1800.json) · [Ryzen](evidence/bridge-ryzen-52-4-1800.json)

Após transferir capturas verificadas para retenção privada, a Lightsail completou o refinamento Kernel 15/3 por cinco minutos com mídia íntegra e p99 de 11,633 ms. A execução terminou com 1.293.440 KiB livres após compactar o PCAP. Sustentação para a carga de 36 chamadas segue condicionada a espaço de captura. [Prova](evidence/bridge-kernel-lightsail-15-300.json)

A segunda janela Hostinger a 50 chamadas e 4 CAPS em RC.2 Optimized também cumpriu SIP, mídia, drenagem e p99 interno, de 2,203 ms. A terceira repetição começou depois dos blocos mistos. [Prova](evidence/rc2-local-pcma-50-4-1800-r2.json)

A repetição Ryzen de 30 min a 52 chamadas e 4 CAPS completou SIP, áudio, drenagem e limpeza de sockets. O p99 interno de 5,007 ms excedeu a meta. A janela ficou fora do patamar operacional. [Prova](evidence/bridge-ryzen-52-4-1800-r2.json)

A terceira janela local da Hostinger a 50/4 em RC.2 Optimized passou em SIP, áudio e drenagem e excedeu 5 ms de p99 interno. A série de 50 chamadas ficou fora da qualificação de sustentação. O próximo degrau investigado é 40 chamadas a 4 CAPS de abertura. O cálculo de margem depende de completar a série no patamar válido. [R1](evidence/rc2-local-pcma-50-4-1800.json) · [R2](evidence/rc2-local-pcma-50-4-1800-r2.json) · [R3](evidence/rc2-local-pcma-50-4-1800-r3.json)

Na Lightsail, a auditoria também detectou que o prazo fixo de 1.800 s da engine terminava antes da coorte Bridge de 30 min. O executor local passou a propagar o prazo calculado, com regressão em Userspace e Kernel. O requisito de disco de 4.251.648 KiB livres para 36/8 continua bloqueante. A compressão histórica projeta 268–275 MiB e o espaço observado após a reserva foi de 54–265 MiB.

O primeiro degrau Ryzen de 40 chamadas a 4 CAPS de abertura passou por 30 min com p99 interno de 1,940 ms. A análise preservou o uso de swap de 252 MB e o perfil WSL2. O patamar depende de mais duas repetições para qualificação local. [Prova](evidence/bridge-ryzen-40-4-1800-r1.json)

O espaço para o refinamento Kernel de 36/8 por 300 s foi restabelecido ao transferir três capturas de calibração que somavam 538.572.042 bytes. Os três PCAPs foram descomprimidos e verificados por SHA-256 antes de substituir as cópias remotas pelos registros de retenção. A leitura seguinte registrou 1.696.192 KiB livres, acima do mínimo de 1.632.256 KiB da rodada e abaixo do requisito de 30 min. [Manifesto](evidence/lightsail-nested-capture-retention.json)

O Bridge Kernel a 36/8 na Lightsail completou cinco minutos com p99 interno de 2,125 ms e mídia íntegra. O requisito de espaço a 36/8 por 30 min continua em 4.251.648 KiB livres. A transferência adicional de sete capturas verificadas deixou 2.906.760 KiB livres e permitiu iniciar 20/4 por 30 min com reserva de 1 GiB. Créditos de burst da Lightsail seguem sem leitura. [Prova](evidence/bridge-kernel-lightsail-36-300.json) · [Manifesto](evidence/lightsail-long-capture-retention.json)

O novo degrau local RC.2 Optimized da Hostinger a 40/4 passou na primeira janela de 30 min com p99 interno de 2,248 ms. A avaliação de sustentação exige completar as repetições. [Prova](evidence/rc2-local-pcma-40-4-1800-r1.json)

A segunda repetição Ryzen a 40/4 passou as metas de SIP, RTP e p99 interno. O patamar segue em avaliação até concluir a terceira janela. A Hostinger iniciou a segunda repetição a 40/4 em RC.2 Optimized após liberar a bancada do ABBA EVI. [Prova](evidence/bridge-ryzen-40-4-1800-r2.json) · [Provas](evidence/observability-evi-native-hostinger-c120.json)

A janela Kernel Lightsail de 30 min a 20/4 terminou com áudio e drenagem válidos, e p99 interno de 10,415 ms acima da meta. O ensaio de 20/4 em Userspace foi iniciado sob a mesma reserva de captura. A leitura de crédito permanece pendente. [Prova Kernel](evidence/bridge-kernel-lightsail-20-1800.json) · [Retenção](evidence/bridge-kernel-lightsail-20-1800-retention.json) · [Reserva para Userspace](evidence/bridge-userspace-lightsail-20-1800-prep-retention.json)

Ryzen Bridge 40/4 completou três janelas de 30 min com SIP, RTP, p99, drenagem e limpeza dentro dos gates locais. O alvo de margem é 32 chamadas (80% de 40) à mesma oferta de abertura. Faltam a prova real dessa redução, a confirmação térmica do host e a bancada externa. [R1](evidence/bridge-ryzen-40-4-1800-r1.json) · [R2](evidence/bridge-ryzen-40-4-1800-r2.json) · [R3](evidence/bridge-ryzen-40-4-1800-r3.json) · [Memória](evidence/bridge-ryzen-40-4-memory-series.json)

O controle Userspace de 30 min na Lightsail reproduziu o p99 acima de 5 ms a 20/4. O próximo degrau Userspace investigado é 12/4, e a ausência de telemetria de crédito continua limitando as conclusões sobre baseline. [Kernel](evidence/bridge-kernel-lightsail-20-1800.json) · [Userspace](evidence/bridge-userspace-lightsail-20-1800.json) · [Retenção Userspace](evidence/bridge-userspace-lightsail-20-1800-retention.json)

A Hostinger completou três janelas locais válidas de 30 min a 40/4 em RC.2 Optimized, com p99 interno de 1,419 a 2,248 ms. A janela para verificar a margem a 32 chamadas será executada após o comparativo Journal. A recomendação para rota externa depende de qualificar a rede e o gerador. [R1](evidence/rc2-local-pcma-40-4-1800-r1.json) · [R2](evidence/rc2-local-pcma-40-4-1800-r2.json) · [R3](evidence/rc2-local-pcma-40-4-1800-r3.json) · [Memória](evidence/rc2-local-pcma-40-4-memory-series.json)

Lightsail Userspace a 12/4 por 30 min manteve mídia íntegra e registrou p99 interno de 10,812 ms. Nas três janelas longas Bridge da Lightsail, o primeiro INVITE respondeu pela única medição acima de 5 ms. O controle de aquecimento será medido separadamente, com a mesma meta de roteamento. [Prova 12/4](evidence/bridge-userspace-lightsail-12-1800.json) · [Retenção](evidence/bridge-userspace-lightsail-12-1800-retention.json) · [Ordem dos INVITEs e latências](evidence/lightsail-bridge-first-invite-p99.json)

O Ryzen confirmou a margem de 20% em uma janela local de 30 min a 32 chamadas e 4 CAPS de abertura, com p99 interno de 1,966 ms. O patamar de referência de 40 foi validado nas três janelas locais. O número de 32 aplica-se ao perfil de laboratório medido. [Prova da margem](evidence/bridge-ryzen-32-4-1800-margin.json)

O controle local de aquecimento da Lightsail a 12/4 por 60 s preservou os critérios de p99 e isolou uma chamada prévia da coorte medida. Os p99 de 46,407 e 19,491 ms nos blocos aquecidos excederam a meta. [Provas por INVITE](evidence/lightsail-bridge-warm-control.json)

A 32 chamadas simultâneas PCMA ↔ G.729 na Hostinger, a janela de margem de 20% teve p99 interno de 6,286 ms. A janela a 28 chamadas confirmou margem de 30% sob o mesmo perfil e p99 interno de 1,806 ms. [Margem 28](evidence/rc2-local-pcma-28-4-1800-margin.json) O mix local comprovou reconciliação CDR até 74 CAPS por 30 s. O prazo de reconciliação foi excedido a 76 e nas duas rodadas a 80 CAPS. [Margem 32](evidence/rc2-local-pcma-32-4-1800-margin.json) · [Mix](evidence/mixed-caps-stress-hostinger.json)

O resultado Lightsail Kernel de 125 chamadas aplica-se à janela local de 60 s. A captura FIFO recuperou a observabilidade integral em 150 chamadas, onde o p99 continuou acima da meta. Limite sustentado de produção requer janela longa válida, créditos de CPU e gerador externo qualificado. [Rampa Kernel](evidence/bridge-kernel-lightsail-capacity-growth.json) · [Captura FIFO](evidence/bridge-kernel-lightsail-150-sink-retention.json)

O primeiro atraso de socket associado à coorte de 63 chamadas foi localizado no diagnóstico do RTPengine. Nos controles sem rastreio, o degrau de 62 passou o p99 e o de 63 excedeu a meta. O comportamento de p99 depende do número de INVITEs na janela e das amostras afetadas. O pré-teste do gerador de 192/40 falhou por RAM antes da carga e a janela de cinco minutos de refinamento excedeu o espaço disponível. [Diagnóstico por INVITE](evidence/lightsail-ng-ordinal-threshold.json) · [Pré-teste](evidence/lightsail-generator-192-preflight-r2.json)

O limite de latência precede a fronteira de projeção CDR no mix individual da Hostinger. A 74 CAPS a projeção reconciliou, e o p99 interno excedeu a meta com 6,137 ms. No Perfil F completo, o p99 cumpriu a meta a 10 CAPS e excedeu a 34 e 60 CAPS. As janelas curtas estabelecem a faixa de investigação para a campanha sustentada. [Latências do mix](evidence/mixed-route-latency-hostinger.json)

A 22 CAPS por 20 s com todas as funções de observabilidade na Hostinger, o p99 interno foi de 3,190 ms. A 28 CAPS foi de 13,960 ms. A rota alternativa Ryzen–Hostinger começou a perder quadros entre capturas na janela de 10/2. A referência de 22 CAPS é exploratória para a topologia local. [Gráfico](evidence/mixed-route-latency-hostinger.svg) · [Rota alternativa](evidence/ryzen-hostinger-routed-pcma.json)

As duas janelas Kernel Lightsail de 30 min a 36/8 com validação completa mediram p99 de 1,291 e 9,575 ms. Esse patamar reprovou a meta em uma repetição. A próxima janela reduz concorrência e abertura para 28/4. A interpretação sobre baseline de CPU segue condicionada à telemetria de créditos. [Janelas](evidence/discovery-gzip-lightsail.json)

O Ryzen passou a primeira janela de 30 min a 48/4, com p99 interno de 1,445 ms, SIP, RTP e drenagem. Houve swap de 153 MB no fim e zero OOM. A referência sustentada continua a 40/4 até concluir as repetições de 48. [Primeira janela](evidence/bridge-ryzen-48-4-1800.json)

A janela Lightsail Kernel a 28/4 por 30 min preservou mídia e drenagem, com p99 interno de 12,983 ms. A prova de 36/8 que atingiu 1,291 ms permanece uma observação isolada. A faixa recomendada para a Lightsail segue em aberto. [Prova](evidence/discovery-gzip-lightsail.json)

O Perfil F completo passou a 30 CAPS por cinco minutos na Hostinger, com p99 interno de 3,849 ms e as duas classes abaixo de 5 ms. Esse resultado é um refinamento local. A capacidade recomendada de CAPS com observabilidade completa segue em aberto. [Prova](evidence/observability-full-profile-30-caps-300s-hostinger.json) · [Latências](evidence/mixed-route-latency-hostinger.json)

As duas primeiras janelas Ryzen a 48/4 por 30 min mediram p99 de 1,445 e 1,278 ms com SIP e mídia válidos. A referência de três janelas continua em 40/4. A terceira janela a 48/4 está em execução. [R2](evidence/bridge-ryzen-48-4-1800-r2.json)

O p99 da janela Hostinger Bridge PCMA a 400/80 por cinco minutos foi de 10,860 ms. As duas janelas de 60 s com duas vCPUs no SBC tiveram p99 abaixo de 5 ms. A janela mais longa preservou mídia e drenagem e ficou fora dos critérios operacionais. [Prova](evidence/bridge-hostinger-400-80-300.json)

As duas aberturas investigadas, 80 e 40 CAPS, deixaram o Bridge PCMA local da Hostinger a 400 chamadas fora da meta de p99 após cinco minutos. SIP, mídia e drenagem passaram nas duas. O controle ainda não qualifica sustentação. [Prova](evidence/bridge-hostinger-400-40-300.json) · [Cauda SIP/NG](evidence/bridge-hostinger-opening-rate-tail.json)

Reduzir a abertura da Lightsail Kernel de 4 para 2 CAPS, mantendo 28 chamadas e 30 min, não habilitou a faixa sustentável. A janela de 2 CAPS reprovou continuidade temporal, com pausas já na entrada. O primeiro INVITE foi o único acima de 5 ms nas duas janelas. A telemetria de créditos permanece indisponível. [Capturas verificadas](evidence/discovery-gzip-lightsail.json) · [Cauda SIP/NG](evidence/bridge-lightsail-opening-rate-tail.json)

O aquecimento de uma chamada no Bridge Kernel da Lightsail não garantiu p99 de até 5 ms na coorte de 28/4. Os controles a frio passaram em 60 s, e as duas coortes aquecidas excederam 50 ms. O patamar de 30 min segue sem qualificação. [Prova ABBA](evidence/lightsail-kernel-warm-abba-28-4-60.json)

O Perfil F local da Hostinger a 32 CAPS por 300 s cumpriu 5 ms no agregado e nas duas classes, com 4,503 ms de p99 agregado. Esse degrau permanece na fase de refinamento. [Prova](evidence/observability-full-profile-32-caps-300s-hostinger.json) · [Latências](evidence/mixed-route-latency-hostinger.json)

O Bridge PCMA Ryzen sustentou 48 chamadas a 4 CAPS de abertura nas três janelas locais de 30 min. Uma margem de pelo menos 20% admite até 38 chamadas inteiras. O controle usa 36 chamadas, redução de 25%, para distribuir nove por par SIPp sob a mesma afinidade. [R1](evidence/bridge-ryzen-48-4-1800.json) · [R2](evidence/bridge-ryzen-48-4-1800-r2.json) · [R3](evidence/bridge-ryzen-48-4-1800-r3.json)

A fronteira de p99 observada no Perfil F local da Hostinger por 300 s fica entre 32 CAPS, com p99 total de 4,503 ms, e 34 CAPS, com 5,025 ms no agregado e 5,257 ms em Bridge. A fronteira medida antecede qualquer falha de mídia ou reconciliação nesse perfil. [Prova](evidence/observability-full-profile-34-caps-300s-hostinger.json) · [Latências](evidence/mixed-route-latency-hostinger.json)

No Standard da Lightsail, a fronteira curta de p99 ficou entre 57 e 60 chamadas, com largura de 5,26% sobre 57. Optimized passou mídia a 125 chamadas com p99 acima da meta. A janela alvo de 150 foi interrompida pelo limite de memória do cgroup. O patamar sustentado continua aberto. [Provas](evidence/rc2-local-lightsail-pcma-capacity.json) · [Gráfico](evidence/rc2-local-lightsail-pcma-capacity.svg)

O controle a 36/4 por 30 min confirmou a redução de 25% sobre as 48 chamadas sustentadas no Ryzen. O p99 interno foi de 1,755 ms e todas as pernas e a drenagem passaram. A margem se aplica ao perfil Bridge PCMA local em Docker/WSL2. A rota externa e a confirmação térmica continuam em aberto. [Prova da margem](evidence/bridge-ryzen-36-4-1800-margin-from-48.json)

O degrau Hostinger RC.2 Optimized de 44/4 cumpriu a meta na primeira janela de 30 min. A referência local de três janelas segue em 40 chamadas até concluir as repetições. [R1](evidence/rc2-local-pcma-44-4-1800-r1.json)

A janela Standard de 57/11 por cinco minutos na Lightsail reproduziu um limite de qualidade que a janela de 60 s não mostrou. SIP completou com p99 interno de 5,735 ms e as duas saídas RTP falharam em continuidade. A prova preservou os 900.600 quadros por perna, com pausas e reordenação registradas. [Prova](evidence/rc2-local-lightsail-pcma-57-11-300-reference.json)

O Standard Lightsail a 50/10 cumpriu p99 no bloco de 60 s e, por 300 s, apresentou p99 de 13,729 ms e pausas nas duas saídas. O degrau curto aprovado continua válido apenas na duração medida. [Prova](evidence/rc2-local-lightsail-pcma-50-10-300-reference.json)

No RC.2 local do Ryzen, 14 chamadas cumpriram 5 ms em Standard e Optimized, com PCMA e PCMU e aberturas de 7 e 8 CAPS. Em 15 chamadas, as duas taxas excederam a meta em todos os oito blocos de cada ensaio. A prova usa coortes de quatro segundos de mídia por chamada. [Provas por bloco](evidence/rc2-ryzen-capacity-local.json) · [Métricas CSV](evidence/rc2-ryzen-capacity-local.csv)

O degrau Hostinger RC.2 Optimized de 44/4 cumpriu a meta nas duas primeiras janelas de 30 min. A referência local de três janelas segue em 40 chamadas até concluir a terceira janela. [R2](evidence/rc2-local-pcma-44-4-1800-r2.json)

No pass-through PCMU Ryzen, a fronteira de p99 observada nas coortes de quatro segundos ficou entre 14/14 e 15/15. A 15/15 e 17/17, os ensaios preservaram áudio, mas a espera NG do 15º diálogo excedeu a meta. [Prova](evidence/pcmu-load-ryzen-p99-refinement.json)

O G.722 pass-through local no Ryzen cumpriu a meta nas coortes curtas de 10 e 14 chamadas. A 15 e 25, a mídia foi preservada e a espera NG do 15º INVITE excedeu 5 ms. [Prova](evidence/g722-load-ryzen-p99-refinement.json)

O G.729 pass-through local no Ryzen cumpriu a meta até 14 chamadas nas coortes testadas de quatro segundos. A 15/15 e 25/25, apenas a espera NG do 15º INVITE excedeu 5 ms. [Prova](evidence/g729-load-ryzen-p99-refinement.json)

Os quatro pass-through de codec medidos no Ryzen, PCMU, G.722, G.729 e Opus, cumpriram p99 a 14 chamadas e excederam a meta a 15. A cauda apareceu na espera de resposta NG do 15º INVITE. As coortes têm quatro segundos de mídia por chamada. [Prova](evidence/opus-load-ryzen-p99-refinement.json)

O Standard Lightsail a 24/5 por cinco minutos satisfez o p99 e reprovou a continuidade nas duas saídas. A aprovação anterior permanece em 22/4. A faixa tem evidência de degradação de RTP e de latência, conforme a carga e a janela. [Prova](evidence/rc2-local-lightsail-pcma-24-5-300-reference.json)

O refinamento Standard Lightsail delimitou a faixa local de cinco minutos em 22–23 chamadas a 4 CAPS, com largura de 4,55%. A 22 o p99 foi de 4,686 ms e a mídia passou. A 23 o p99 chegou a 19,250 ms e as saídas registraram pausas máximas de 103,473/109,942 ms e 18/14 quadros reordenados, com entradas íntegras. A rodada de 23 segue INVALID_EVIDENCE. A janela de 30 min no degrau de 22 exige 2.869.248 KiB livres e havia 1.563.168 KiB após a retenção verificada. A telemetria de créditos AWS permanece indisponível. [23/4](evidence/rc2-local-lightsail-pcma-23-4-300-reference.json)

No Ryzen em Docker/WSL2, G.722, G.729 e Opus preservaram as quatro pernas RTP a 50, 100 e 150 chamadas em coortes de 4 s, com o p99 acima de 5 ms. A primeira rodada G.722 de 150 teve regressão temporal SIP na captura e permaneceu inválida. A repetição passou mídia, com p99 de 26,537 ms; G.729 e Opus a 150 mediram 31,643 e 43,008 ms. A referência curta de qualidade permanece em 14/14. [Rampa real](evidence/pass-through-ryzen-capacity-growth.json)

A Hostinger concluiu três janelas de 30 min a 44 chamadas e 4 CAPS com RC.2 Optimized PCMA ↔ G.729. Os p99 internos foram 2,166, 2,090 e 1,843 ms, com SIP, mídia e drenagem válidos. O novo patamar sustentável local é 44. A margem de 35 chamadas (20,45%) iniciou uma janela real de 30 min. [R1](evidence/rc2-local-pcma-44-4-1800-r1.json) [R2](evidence/rc2-local-pcma-44-4-1800-r2.json) [R3](evidence/rc2-local-pcma-44-4-1800-r3.json)

A Lightsail local confirmou quatro pernas RTP, SIP e drenagem a 10, 25 e 50 chamadas nos três codecs G.722, G.729 e Opus em coortes de 4 s. Todos os p99 ultrapassaram 5 ms; a 50 foram 16,343, 20,181 e 16,472 ms respectivamente. O cgroup registrou pressão no teto de memória, zero OOM e zero falhas pelo teto de tarefas. SNAPSHOT da rede, firewall e estado ativo do Alpha coincidiu antes e depois. [Coortes Lightsail](evidence/pass-through-lightsail-capacity-growth.json)

A expansão revisada do Ryzen em Docker/WSL2 confirmou mídia em PCMU e G.729 a 496 chamadas (p99 de 56,395 e 42,473 ms), G.722 a 475 (47,336 ms) e Opus a 176 (38,412 ms), em coortes de 4 s. O teto de 496 deriva dos descritores do par SIPp. A tentativa Opus de 200 falhou na criação de threads do gerador; a guarda corrigida reserva 160 tarefas diante de 136 threads do RTPengine medido. Duas rodadas G.722 a 496 ficaram inválidas por captura: uma com delta NG→SIP de −705 µs apesar da ordem crescente dos quadros e outra com desvio SIP de 17 µs. A tolerância existente de 1 µs por perna permitiu repetir outros degraus, mantendo a exigência temporal intradiálogo. O maior degrau curto com p99 aprovado continua sendo 14/14. Não foi encontrada a saturação de processamento sustentada destes quatro codecs. [Expansão e capturas](evidence/pass-through-ryzen-capacity-expansion.json)

A Lightsail completou 30 coortes locais de quatro segundos entre 2 e 150 chamadas, dez por codec G.722, G.729 e Opus. Todas preservaram SIP, quatro pernas RTP e drenagem. Todos os p99 internos ficaram acima de 5 ms, inclusive a 2 chamadas, com 12,392, 11,370 e 10,439 ms respectivamente. A 150, os p99 foram 24,473, 19,383 e 51,110 ms. O cgroup registrou eventos no teto de memória de 119–130 MiB ao longo da rodada completa, zero OOM e zero recusas pelo teto de tarefas. Esses contadores incluem a análise da captura e não isolam a causa da latência durante o tráfego. O teto nativo de 150 protege a bancada; a capacidade sustentável e a condição de créditos AWS ficam pendentes. As 30 capturas foram retidas em arquivos privados com cada SHA-256 conferido. O Alpha e o snapshot de rede permaneceram íntegros. [30 coortes e retenção](evidence/pass-through-lightsail-capacity-growth.json)

O diagnóstico Lightsail a duas chamadas capturou os contadores do cgroup a cada 100 ms. Em G.729, p99 de 13,395 ms, os eventos memory.max permaneceram em zero até o fim do patamar SIP; os 2.413 eventos acumularam-se após o tráfego. Em Opus, p99 de 10,880 ms, já havia eventos no teto antes da abertura completa e o contador continuou aumentando durante a mídia. O monitor e a análise pertencem à unidade transitória. O p99 do G.729 elevado com zero eventos de teto durante SIP/RTP evidencia que o teto de memória por si só não explica todos os atrasos. A condição de créditos AWS permanece indisponível. [Amostras](evidence/lightsail-passthrough-memory-timing.json)
