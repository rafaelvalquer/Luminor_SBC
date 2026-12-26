# Canário 3.0 no Ryzen

Bridge PCMA c128, 10 CAPS, janela sustentada de 20 s, quatro pollers e quatro epolls verificados. O executor 5bdf3376 retornou PASS com 380/380 chamadas, concorrência média de 128, zero retransmissões de entrada, zero sessões NG após drenagem e zero erros de encaminhamento NG. O p99 de setup SIP foi 23,106 ms.

Os três PCAPs RTP tiveram zero descartes de captura e zero perda interna estimada. A comparação independente de payload encontrou 84.469 pares com bytes idênticos e 14 pacotes sem par nas amostras. Cada arquivo conferiu em tamanho e SHA-256 com o resultado. A prova de bytes cobre os pares observados.

O resultado está em `benchmarks/capacity-cps10/results/profiling/v3-canary-20261225-215510`. O SHA-256 de result.json é `41275696538e9ec7087edceca26d87befb29bbafbc31874ef83f91cdd975c254`, conferido com o manifesto.

Na etapa seguinte da fila, a imagem do guest falhou ao solicitar uma versão de rtpengine-iptables. No Debian 13, esse nome designa um pacote virtual fornecido por rtpengine-daemon. O Dockerfile passou a fixar os dois pacotes instaláveis, rtpengine-daemon e rtpengine-kernel-dkms. O novo build e o boot usam diretório de evidência separado. [Pacote virtual no Debian](https://packages.debian.org/trixie/rtpengine-iptables)

A primeira VM inicializada após essa correção carregou xt_RTPENGINE no kernel Debian 6.12.122, verificou as duas regras e iniciou os dois daemons. A sonda NG parou no import de secrets, ausente de python3-minimal. O teste de encaminhamento permanece pendente até o boot com python3. Os logs dessa tentativa estão em `.work/p3-qemu-retry-20261225-231953/kernel-proof.vNVzhKTu`.

O verificador audit_pcma_payload.py reproduziu a comparação de bytes do canário nas três amostras. Os pares por amostra foram 28.227, 28.012 e 28.230. A auditoria separou sete pacotes só no ingresso e sete só no egresso. Confirmou os hashes e não achou divergência de payload, inversão temporal ou candidatos duplicados nos pares. Os controles em memória identificaram payload alterado, egresso duplicado e falta da direção reversa. A comparação usa SSRC, sequência e timestamp dentro de cada direção e shard. A conclusão cobre somente os pares das janelas capturadas.
