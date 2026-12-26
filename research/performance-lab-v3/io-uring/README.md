# P7 · Triagem ABBA nativa

A campanha compara epoll compartilhado e io_uring com 512 buffers no mesmo binário. Bridge PCMA c500, 10 CAPS, 60 s sustentados, quatro pollers em duas vCPUs do SBC, SIPp nas outras duas. A ordem é epoll, io_uring, io_uring, epoll em cada um dos três blocos. Cada rodada exige três amostras RTP, ptime e proveniência verificáveis.

O runner usa uma trava exclusiva da Hostinger e cria um namespace de rede por rodada. O plano, hashes, log e resultado de cada rodada ficam em /tmp/luminor-codex-uring.ySgpSQ. status.tsv registra a classificação efetiva e saída. done só aparece após as 12 rodadas. O processo 397226 iniciou o primeiro controle em 26/12/2026 00:59:16Z.

Para analisar, recupere result.json e manifest.sha256 das doze pastas block*-* e preserve a estrutura. Execute analyze_abba.py apontando para o diretório que contém os blocos. Falha ou medição inadequada invalida o bloco para o IC. O relatório usa CPU sustentada, delta médio pareado por bloco e IC95%. A triagem em VPS não homologa capacidade. O comparativo com o melhor epoll do Ryzen continua dependente da seleção do P1.
