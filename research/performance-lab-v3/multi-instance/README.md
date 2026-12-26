# P4 · Orçamento multi-instância

O planejador emite 1×4, 2×2 e 4×1 sob as mesmas quatro CPUs do SBC. Em oito CPUs também permite 8×1. O OpenSIPS compartilha esse orçamento. Cada daemon recebe CPU, socket NG em loopback e faixa de pares RTP/RTCP independente, com reserva configurável. A faixa padrão de 32000 a 63999 não cruza as duas faixas de 100 portas do launcher RC.2, que são usadas na prova histórica.

Exemplo de triagem a 1.000 chamadas. Execute python plan.py --cpus 16,18,20,22 --instances 2 --calls 1000. O orçamento inicial de quatro portas por chamada e a reserva de 25% são entradas do ensaio. Ainda precisamos observar quantas portas são realmente usadas nos modos aprovados e validar distribuição e admissão por instância.

O OpenSIPS 3.6 aceita sets em rtpengine_sock. O ensaio deve fixar o set escolhido na identidade do B2BUA e verificar oferta, resposta, re-INVITE, CANCEL, BYE, DTMF, RTCP, NAT, CDR e drenagem na mesma instância. [OpenSIPS RTPengine](https://docs.opensips.org/manual/3-6/modules/rtpengine/)

Os testes offline verificaram orçamento, faixas disjuntas, portas NG e rejeição do pool insuficiente. Falta o teste integrado de sessão. Nenhum launcher do produto foi alterado.
