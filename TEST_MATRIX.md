# Matriz de testes

| Test ID | Description | Environment | Expected Result | Actual Result | Status | Evidence | Commit |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P0-STATIC | Sintaxe do preflight | Windows PowerShell | Parser sem erros | Parser sem erros | PASS | System.Management.Automation.Language.Parser | Commit que introduz o script |
| P0-ENV | Preflight e inventário | VM Debian 13 amd64 | Requisitos mínimos, identificação das ferramentas e relatório com código de saída coerente | Pendente | PENDING | Saída do preflight | — |
| P0-XML | Estrutura dos cenários SIPp | Windows PowerShell | XML válido para o parser genérico, SDP PCMA e ação de streaming em cada cenário | Os dois arquivos passaram | PASS | Parser XML e seletores XPath | Commit de introdução dos cenários |
| P0-CFG | Configuração e listeners das engines | VM Debian 13 amd64 | `opensips -C` aprovado, OpenSIPS em UDP 5060 no IP de laboratório e RTPengine NG em loopback | Pendente | PENDING | Saída de validação, logs e `ss -lunp` | — |
| P0-LAUNCH | Inicialização e encerramento pelo launcher | VM Debian 13 amd64 | Aguardar os dois listeners, preservar logs, detectar porta ocupada e encerrar os processos que iniciou | Execução adiada | PENDING | Logs e estado dos listeners antes e depois | — |
| P0-TOPOLOGY | Gerar configuração com IPs privados alternativos | Python 3 e VM Debian 13 para validar as engines | Endereços consistentes em todos os arquivos, controle NG em loopback, rejeição de endereços públicos ou repetidos | Execução adiada | PENDING | Arquivos gerados, códigos de saída e validação das engines | — |
| P0-SIP | INVITE, ACK e BYE UDP com duas pernas | VM SBC e endpoints SIPp | Chamada estabelecida e encerrada, Call-IDs distintos | Pendente | PENDING | PCAP e logs das duas pernas | — |
| P0-RTP | PCMA nas duas pernas | VM SBC e endpoints de mídia | Tons distintos decodificados nos dois sentidos através do relay | Pendente | PENDING | PCAP, SDP e análise de áudio | — |
| P0-NG | Inicialização e liberação da sessão RTPengine | VM Debian 13 amd64 em bancada isolada | `pong`, sessão ativa durante a chamada e listagem vazia após BYE | Execução adiada | PENDING | Respostas NG e PCAP da chamada | — |
| P0-RTP-EXTRACT | Reconstrução do sinal PCMA | Python 3 local com campos RTP de referência | Ordenar por timestamp, tratar rollover, contar duplicatas e perdas, rejeitar fluxos inválidos | Casos aprovados | PASS | Execução local da função de reconstrução | Commit do extrator |
| P0-RTP-CHECK | Verificador de tom nos WAVs decodificados | Python 3 local com WAVs de referência | Aceitar 880 Hz no UAC e 440 Hz no UAS, rejeitar tom trocado | Ambos os tons aceitos em 20/20 janelas e ambos rejeitados quando trocados | PASS | Saída de execução local do verificador | — |
| P0-SIP-CHECK | Verificador da sequência SIP | Python 3 local com registros de referência | Aceitar as transações nas duas pernas e rejeitar BYE sem resposta correspondente | As duas pernas passaram e o BYE sem 200 foi rejeitado | PASS | Saída de execução local do verificador | — |
| P0-OFFLINE | Regressão dos utilitários de captura | Python 3 local | Quatro testes de RTP, SIP e análise de tons aprovados | 4/4 aprovados | PASS | `python3 -B lab/sipp/test_capture_tools.py -v` | Commit da suíte |
| P0-XCODE | PCMA ↔ G.729 | VM SBC e endpoints de mídia | Codecs confirmados em cada perna, sinais decodificados nas duas pontas e recursos liberados | Pendente | PENDING | SDP, análise do áudio e contadores da engine | — |
| P0-ACL | Origem e destino fora da política | Rede isolada | Rejeição sem INVITE na perna de saída | Pendente | PENDING | Log e captura nos dois lados | — |
| P0-BASE | Baseline do laboratório | VM SBC e geradores externos | Registrar cenário, versões, CPU, RAM e resultados brutos | Pendente | PENDING | Relatório reproduzível | — |
| P0-BASE-COLLECT | Coleta local de baseline | VM Debian 13 com sysstat | Gerar inventário, amostras de CPU/RAM das engines, CPU/RAM/rede da VM e registrar falhas de coleta | Execução adiada | PENDING | `run.txt`, `host-sar.txt` e `engines-pidstat.txt` | — |
| P1-TRUNKS | Compilar e aplicar rotas de dois trunks de saída | VM Debian 13 e três endpoints SIPp | Discagem chega ao trunk previsto, origem divergente recebe 403 e rota ausente recebe 404 sem saída | Execução adiada | PENDING | Configuração renderizada, log do OpenSIPS e PCAP | — |
| P1-SIGNALING-GUARDS | OPTIONS, Max-Forwards e correlação B2BUA | VM Debian 13 e endpoints SIPp | OPTIONS local autorizado retorna 200, INVITE com Max-Forwards zero retorna 483 e INVITE válido gera Call-ID independente com header de correlação | Execução adiada | PENDING | PCAP das duas pernas e logs de sinalização | — |
| P1-DIGEST-IN | Autenticação de INVITE por trunk | VM Debian 13 e cliente SIP RFC 8760 | 407 SHA-256 sem credencial ou com senha errada, 503 sem segredo e roteamento apenas com credencial válida | Execução adiada | PENDING | PCAP com credenciais mascaradas e logs de sinalização | — |

A seção 41 do plano mestre é a referência para os testes SIP, mídia, roteamento, segurança, operações e desempenho ainda a detalhar. A seção 50 define o cenário integral de homologação.
