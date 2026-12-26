# P4 · Orçamento multi-instância

O planejador emite 1×4, 2×2 e 4×1 sob as mesmas quatro CPUs do SBC. Em oito CPUs também permite 8×1. O OpenSIPS compartilha esse orçamento. Cada daemon recebe CPU, socket NG em loopback e faixa de pares RTP/RTCP independente, com reserva configurável. A faixa padrão de 32000 a 63999 não cruza as duas faixas de 100 portas do launcher RC.2, que são usadas na prova histórica.

Exemplo de triagem a 1.000 chamadas. Execute python plan.py --cpus 16,18,20,22 --instances 2 --calls 1000. O orçamento inicial de quatro portas por chamada e a reserva de 25% são entradas do ensaio. Ainda precisamos observar quantas portas são realmente usadas nos modos aprovados e validar distribuição e admissão por instância.

O OpenSIPS 3.6 aceita sets em rtpengine_sock. O ensaio deve fixar o set escolhido na identidade do B2BUA e verificar oferta, resposta, re-INVITE, CANCEL, BYE, DTMF, RTCP, NAT, CDR e drenagem na mesma instância. [OpenSIPS RTPengine](https://docs.opensips.org/manual/3-6/modules/rtpengine/)

Os testes offline verificaram orçamento, faixas disjuntas, portas NG e rejeição do pool insuficiente. Falta o teste integrado de sessão. Nenhum launcher do produto foi alterado.

## Contrato para a prova integrada

Em 1.000 chamadas e com reserva de 25%, o planejador reserva 5.000 portas em 1×4 ou 2×2 e 5.008 em 4×1. O cálculo assume dois pares RTP/RTCP por diálogo. O teto deve considerar o uso real em renegociação, áudio e vídeo simultâneos, RTCP mux e tempo de retenção após BYE. A faixa histórica de 100 portas comporta até 25 chamadas de áudio nesse modelo, ou 20 com a reserva.

O layout experimental de 32000–63999 é adequado somente em bancada isolada até verificar a política de mídia e as portas efêmeras do namespace. O renderizador nftables aceita um intervalo, por padrão até 39999. Antes de aceitar faixas alternativas no launcher RC.2, validar ambos os intervalos em conjunto, verificar paridade, colisão e cobertura da política de peers, preservar os defaults e registrar a faixa e o argv vinculados ao MainPID. Em modo kernel, conferir o salto por porta para a chain e tabela de cada daemon. [Launcher RC.2](../../../installer/rtpengine_rc2.py) · [Argv do daemon](../../../installer/rtpengine-runtime.py) · [Renderizador nftables](../../../infrastructure/nftables/render-firewall.py)

A seleção do set deve ocorrer uma vez antes do engage e permanecer no contexto B2B até o último delete. O template atual chama o engage antes de criar a chave B2B. A primeira prova com um daemon por set deve instrumentar a decisão de admissão e conservar o set nos dois sentidos e no retry. A passagem para uso comercial exige uma identidade interna apropriada e separação explícita entre classe de engine e set. [Template P0](../../../engines/opensips/templates/p0.cfg) · [Afinidade RC.2](../../../engines/opensips/compile-trunks.py)

Os gates incluem rejeição de layout incompatível antes da partida, validação do OpenSIPS, tráfego NG no set esperado, alocação e drenagem sem sessões residuais por daemon e regressões de 503→200, CANCEL/487, re-INVITE, UPDATE, ACK com SDP, BYE, NAT, DTMF, RTCP e CDR. A reversão com admissão suspensa exige listas NG vazias. O artefato draft atual permanece sujeito ao gate de publicação comercial.
