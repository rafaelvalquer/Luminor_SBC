# Estado do projeto

| Phase | Task | Status | Implementation | Tests | Evidence | Blockers | Next Steps |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P0 | Continuidade | IMPLEMENTED | AGENTS, backlog, estado e matriz | Inspeção do workspace e do log Git | Commit `063294c` na branch dedicada | — | Atualizar a cada etapa |
| P0 | Preflight do laboratório | IMPLEMENTED | `lab/preflight.ps1` por SSH | P0-STATIC aprovado, P0-ENV pendente | Parser do PowerShell | VM sem destino SSH fornecido | Executar na VM e guardar a saída |
| P0 | Engines e primeira chamada | IN_PROGRESS | OpenSIPS B2BUA com rota fixa, RTPengine em userspace e par SIPp PCMA | P0-XML aprovado, P0-CFG, P0-SIP, P0-RTP e P0-ACL pendentes | Configurações em `engines/`, cenários em `lab/sipp/` e guia em `docs/development/` | VM Debian 13 amd64 sem destino SSH fornecido | Validar configuração nas engines, executar a chamada e verificar sinalização e mídia |
| P0 | Transcoding | IMPLEMENTED | Perfil opcional PCMA ↔ G.729, cenário UAS e gerador de tom G.729 via bcg729 | P0-XCODE pendente | Arquivos do laboratório e procedimento de captura | Execução de testes adiada e build G.729 por confirmar | Compilar gerador e confirmar SDP, RTP e tons na bancada |
| P0 | Coleta de baseline | IMPLEMENTED | `lab/collect-p0.py` guarda inventário e amostras brutas de recursos | P0-BASE e P0-BASE-COLLECT pendentes | Coletor e guia P0 | Execução de testes adiada | Comparar coleta ociosa com uma chamada e anexar PCAP e logs |
| P0 | Verificação objetiva do áudio | IMPLEMENTED | Porta SDP alocada pelo SIPp, capturas nas duas pontas e verificador de tons nos WAVs | XML e P0-RTP-CHECK aprovados, P0-RTP pendente | Verificador aceitou ambos os tons de referência e rejeitou frequências trocadas | Captura real indisponível | Executar no Debian 13 com as capturas das pontas |
| P0 | Verificação da sinalização | IMPLEMENTED | `lab/sipp/check-sip-dialogs.py` confirma transações e Call-IDs nas duas pernas | P0-SIP-CHECK aprovado, P0-SIP pendente | Registros de referência aceitos, ausência de 200 ao BYE rejeitada | Captura real indisponível | Executar com o PCAP da VM |
| P0 | Extração de áudio PCMA | TESTED | `lab/sipp/extract-pcma.py` gera WAV a partir de uma captura por ponta | P0-RTP-EXTRACT aprovado com dados de referência | Reordenação, duplicatas, lacunas e rollover verificados | Integração com tshark e PCAP real pendente | Rodar na bancada Debian |
| P0 | Regressão local dos utilitários de captura | TESTED | Suíte reproduzível em `lab/sipp/test_capture_tools.py` | P0-OFFLINE aprovado | Quatro testes locais passaram | — | Reexecutar ao alterar os utilitários |
| P0 | Configuração da topologia privada | IMPLEMENTED | `lab/render-p0.py` gera as configurações das duas engines e registra os IPs usados | P0-TOPOLOGY pendente | Gerador e guia de execução | Execução de testes adiada | Validar a geração e carregar as configurações na bancada |
| P0 | Inicialização da bancada | IMPLEMENTED | `lab/run-p0-sbc.py` valida o OpenSIPS, inicia as engines, verifica listeners e coleta logs | P0-LAUNCH pendente | Launcher e procedimento no guia | Execução de testes adiada | Executar na VM e verificar inicialização, falha e encerramento |
| P1–P9 | Backlog | NOT_STARTED | `DEVELOPMENT_PLAN.md` | Matriz inicial | Pendente | Dependências por fase | Avançar a partir do laboratório |

Ambiente de desenvolvimento observado em 28/11/2026: Windows NT 10.0.19045, `ssh.exe` disponível, Git 2.56.1.windows.1 invocado por caminho absoluto e repositório inicializado. Plano fornecido como `MASTER_DEVELOPMENT_PLAN.md.txt`.
