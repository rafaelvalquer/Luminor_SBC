# Limites operacionais

Nenhum limite operacional foi estabelecido para Ryzen, Hostinger ou Lightsail.

A faixa verde exige três execuções válidas em janelas de 30 a 60 minutos, com margem inicial de 20% sobre o maior degrau sustentado. Calcule limites separados para concorrência, transcoding e CAPS. Verifique a CPU do núcleo mais ocupado, deadlines de frames, rede e memória sob a carga correspondente. Para VPSs use a série de baseline sustentado ao recomendar operação contínua.

A faixa amarela exige um degrau funcional acima do recomendado, caracterizado com métricas de recursos. A faixa vermelha começa na primeira falha atribuída ao SBC. Refaça o controle do gerador e da captura antes de aceitar a atribuição. Enquanto o primeiro degrau reprovado não for encontrado, o máximo observado indica apenas o ponto atingido na série.

A primeira repetição de 30 minutos passou em carga fixa de dez chamadas. O patamar crítico e o teste real de margem dependem da rampa de descoberta e do refinamento. As guardas de disco, RAM e descritores e a qualificação SIPp são limites da bancada. As quatro tentativas de 50 chamadas a 10 CAPS localizaram divergência RTP no sentido Lightsail → Hostinger. A faixa vermelha de processamento permanece indeterminada nessa topologia.
