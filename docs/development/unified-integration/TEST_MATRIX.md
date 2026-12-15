# Matriz de testes da integração

| Caso | Revisão/ambiente | Resultado |
| --- | --- | --- |
| I0-CI Quality First, incluindo Go, vet, race, govulncheck, Bash, Python e Alpha | `dd1216c51883d25af4cbd831d2d6e975ba76f6e3`, GitHub Actions | PASS. [Run 557](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49510491991) · [Run 556](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49510491711) |
| I0-LAB-OFFLINE `bash -n`, unittest e contrato POSIX | Mesmo SHA, Docker Linux amd64 sem rede, Python 3.11.2 | PASS. 78 testes de lab, cinco de SIPp e quatro de contrato POSIX. Sintaxe concluída. |
| I0-GO, `go test`, `go vet`, `go test -race` | Baseline `dd1216c`, Linux amd64, Go 1.26.12 | PASS. |
| I1-FONTE E BINÁRIO | `e3f97fc731c00a222c07c8d6832e2c425de399fe`, Linux amd64, Go 1.26.12 | PASS. Suíte Go, vet, race, build e SHA-256 verificados. O amostrador passou em oito casos. |
| I1-CLI/API/PG | Mesmo SHA, Debian descartável sem rede, `verify-contracts.sh` | PASS. API, Agent, banco, RBAC, trunks, config, fila, simulação e prévia HMR. |
| I2-ALPHA | `3f3d9d4f23a7a62f5c29d2a49b528a3963d576bf`, Node 22.17.0 e Playwright | PASS em 32 fixtures. Um caso com chamadas e PostgreSQL reais ficou reservado ao laboratório. |
| I2-V2 | Mesmo SHA e ambiente | PASS em TypeScript, build e 28 cenários Playwright com fixtures. A automação agora prepara um build opt-in antes dos testes de rollback. |
| I2-V2/API REAL | Mesmo SHA, Node/Chromium e PostgreSQL 17.12 em rede isolada | PASS. CSP, assets com publicação desabilitada, login, ACL e revogação, IPv4/IPv6, compilação e simulações legada e A/B. |
| I3-EMPACOTADOR E INTEGRIDADE | `85e3575f734e523bfbd955248aed3f703f9cfc85`, Linux amd64 e Windows, Go 1.26.12 e Node 22.17.0 | PASS. Manifestos interno e externo, rejeição de digest inválido e verificação de 14 arquivos no `upgrade --check`. O executor consultado continuou indisponível, conforme o contrato. |
| I8-REGRESSÃO E INTEGRIDADE | `e27017579380bcde4eabfe8790934c2808964176`, Linux amd64 | PASS. Go, vet, race, sintaxe Bash, 79 testes Python de lab, 5 de SIPp e 4 do contrato POSIX. Build administrativo, tar, manifestos, sete pacotes Debian e 14 arquivos no `upgrade --check` conferidos. [Hashes](RELEASE_CANDIDATE.md) |
| I4-TERMINAL | CLI de `e3f97fc`, Debian descartável | PASS. PuTTY 0.83 em X11, OpenSSH Linux interativo e não interativo, SCP em dois modos, SFTP, rsync, Unicode, ASCII e sem cor. O guest QEMU confirmou agetty. |
| I4-OPENSSH WINDOWS | CLI do bundle, OpenSSH for Windows 9.5p2, LibreSSL 3.8.2 | PASS. Chave fixada e divergência recusada, conteúdo institucional pré-login, SGR e Unicode pós-login, comando remoto, SCP e SFTP. Inspeção gráfica em PuTTY Windows e bancada física permanecem pendentes. |
| I5-QEMU PCMA | CLI de `e3f97fc`, Debian 13.7, OpenSIPS 3.6.10, RTPengine 12.5.1.31 | PASS no recorte PCMA. Áudio bilateral, duas chamadas concorrentes por condição e zero sessões residuais. O conjunto completo falhou no diagnóstico SIP Ladder com `profile_skipped`. |
| I5-QEMU ADMIN | Mesmo guest inicial | PASS nos passos observados de CDR com saturação e replay, publicação e rollback autenticados, hashes, TLS local e mTLS. O resultado global do ensaio inicial foi FAIL pelo Ladder. |
| I5-QEMU REPETIÇÃO | `85e3575f734e523bfbd955248aed3f703f9cfc85`, Debian 13.7, QEMU sem placa de rede, `--cdr --ladder --tls` | PASS, `CLI_VM_RESULT=0`. Ladder persistiu 2 registros, observou 6 descartes no cenário de pressão e isolou a nova execução após restart. CDR, deploy, rollback, mTLS, PCMA e banner passaram no mesmo ensaio. |
| I5-NAT/KERNEL | CLI de `b8dec367ac4168125e018ece0685319884ded442`, QEMU Debian 13, `--kernel --nat` | PASS, `CLI_VM_RESULT=0`. NAT traduziu os fluxos nos dois lados com 60 pacotes por direção e perna. O módulo kernel observou RTP nas duas pernas. Em kernel e userspace, a chamada PCMA teve áudio bilateral e zero sessões finais com e sem diagnósticos. [Procedimento CLI](../cli-v2/INTEGRATION_PLAN.md#verificação-local-com-systemd) |
| I5-RC2 | Composição em contêiner Debian, duas instâncias licenciadas, OpenSIPS lab2 | FAIL no critério de áudio da primeira execução. Admissão, recusa, readmissão e drenagem NG passaram. Foram observados 193/192 pacotes de 200 esperados e zero duplicatas. |
| I5-RC2-REPETIÇÃO | `e27017579380bcde4eabfe8790934c2808964176`, namespaces isolados, módulos do bundle | PASS, `RC2_RESULT=0`. Quotas, readmissão, CANCEL, timeout, BYE, drenagem NG e áudio passaram. Cada direção teve 200 pacotes, sem duplicatas nem lacunas e com 20/20 janelas de tom. PCAP SHA-256 `396ba99e8621af5bc5a2b8b70ca4af15582d26c7812e932bf4475163199c85a2`. A perda inicial permanece registrada. |
| I5-RC2-G729 | `f14f67dcc134ec864f14adfec87e20cbbe62754f`, Debian 13 isolado, Standard e Optimized | PASS no ensaio de contabilização PCMA/G.729 e PCMU/G.729. Cada variante reproduziu os tons nas 20 janelas por direção. As capturas internas ficam em `rc2-PCMA` e `rc2-PCMU` na área privada de evidências. |
| I5-CDR-RECUPERAÇÃO | `b8dec367ac4168125e018ece0685319884ded442`, pacote `0.1.0~unified5`, contêiner Debian com namespaces PID, rede e montagem privados | PASS no bloqueio do OpenSIPS e dos spools, rotação interrompida, recuperação com fronteira conferida, arquivo idempotente e frame sem LF. O primeiro pacote, montado de checkout Windows, falhou no shebang Python com CRLF. |
| I9-REEMPACOTAMENTO | Mesmo SHA, Docker offline e empacotador Windows | PASS. Manifesto do tar administrativo equivalente a `e270175` fora `COMMIT`. Manifestos final e de pacotes, SHA-256 do tar e verificação `upgrade --check` conferidos. |
| I5-INSTALAÇÃO LIMPA | `e27017579380bcde4eabfe8790934c2808964176`, QEMU Debian 13.8, APT offline, systemd e PostgreSQL 17.12 | PASS. Digest incorreto recusado, instalação e recusa de reinstalação, esquema 15, rede preservada, API e CLI locais. Chamada real B2BUA PCMA, tom em 20/20 janelas por direção, drenagem NG, cinco marcos CDR e dez mensagens Ladder. Volta ao Alpha por web-root com PIDs das engines e dez registros preservados. `CLEAN_INSTALL_RESULT=0`, PCAP SHA-256 `113af0647f5c7c1c30f8fd40c005186df614246ace10f688f1f1161edc894310`. |
| I9-INSTALAÇÃO LIMPA FINAL | `b8dec367ac4168125e018ece0685319884ded442`, QEMU Debian 13.8 amd64 sem interface de rede, systemd 257 e PostgreSQL 17.12 | PASS, `CLEAN_INSTALL_RESULT=0`. Repetidos o digest inválido, instalação, recusa de reinstalação e preservação de interfaces e rotas. PCMA com 200 pacotes por ponta, zero perdas ou duplicatas, tom em 20/20 janelas e zero sessões NG finais. Cinco marcos CDR e dez mensagens Ladder, cinco por perna. Volta ao Alpha com as mesmas engines e registros. PCAP SHA-256 `f331681992c76598ea54604f9e7a5a40b038d0c2c95cd8e32fc823bdd3ae9710`. A saída serial e os relatórios estão na área de evidências local. |
| I5-TOTP REAL | `e27017579380bcde4eabfe8790934c2808964176`, API e PostgreSQL descartáveis | PASS. Configuração, revogação da sessão anterior, login condicionado ao OTP, recusa de reutilização e logout. |
| I5-PG-CONTRATOS | `b8dec367ac4168125e018ece0685319884ded442`, PostgreSQL 17.12 descartável | PASS. Geração de revisões, reivindicação concorrente da fila, paginação e RBAC de Call Intelligence e SIP Ladder, reconciliação de mensagens fora de ordem, retenção e os negativos de rollback sem privilégio de atualização. Log interno `pg-b8.log`. |
| I5-RECUPERAÇÃO | Mesmo SHA, PostgreSQL 17.12 com dados sintéticos | PASS. Dump restaurado em banco descartável separado e contagens conferidas. `restore --check` validou nove arquivos e recusou uma revisão divergente. A restauração completa em host limpo mantém caso próprio. |
| I5-MATRIZ OPERACIONAL | Composição instalada | PENDENTE. Repetir os transportes, codecs e combinações restantes, incluindo Opus, SRTP, failover, re-INVITE, CANCEL e quotas nos perfis integrados aplicáveis. Validar os casos restantes de observabilidade por perfil e a recuperação integral em outra VM limpa. |
| I6-CAPACIDADE E 72 H | Bancada dedicada | BLOCKED. Requer o ambiente e a matriz comparativa do [relatório](PERFORMANCE_REPORT.md). |
| I7-QG6-CATÁLOGO | `e27017579380bcde4eabfe8790934c2808964176`, Go 1.26.12 | PASS no catálogo consultado por `govulncheck@v1.10.0 -test ./...`. Zero ocorrências. |
| I7-NPM | Lockfile compartilhado, Windows, catálogo npm | PASS. `npm audit --audit-level=high` retornou zero ocorrências. |
| I9-CI | `e6adaf80f45938c6dfe0a58d11f60e52c6f2cd13`, PR #1 | PASS. [Quality First 566](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49522029343) |
| I9-CI REEMPACOTAMENTO | `b8dec367ac4168125e018ece0685319884ded442`, PR #1 | PASS. [Quality First 567](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49523366042) |

O aceite anterior da CLI sobre `f4639a0` e a revalidação do Console 2.0 sobre as composições de sua frente são evidências históricas. [CLI](../cli-v2/TEST_MATRIX.md) · [Console](../console-v2/TEST_MATRIX.md)

| Quality Gate | Disposição do candidato |
| --- | --- |
| QG1 Arquitetura | PASS no escopo das fronteiras da integração. Revisão independente do versionamento e da ativação das duas interfaces. |
| QG2 Correção | PASS nos recortes de CLI, API e build. A homologação aguarda a matriz operacional. |
| QG3 SIP/SDP/RTP | PASS nos recortes verificados, incluindo a repetição de RC.2 com quotas. A matriz restante de telefonia exige prova separada. |
| QG4 Memória | N/A para alteração nativa das engines. A integração não alterou fontes de OpenSIPS ou RTPengine. |
| QG5 Concorrência | PASS para a suíte Go com race. As contrapartidas de telefonia e replay operacional permanecem na matriz. |
| QG6 Segurança | BLOCKED para fechamento até o catálogo corrente do PR e a cobertura defensiva restante. |
| QG7 Desempenho | BLOCKED para capacidade e estabilidade. |
| QG8 Regressões | PASS nos recortes listados. Testes de bancada e combinações dependentes da instalação continuam identificados. |
| QG9 Manutenção | PASS para a revisão do empacotamento. Lockfile compartilhado, mecanismos do Core reaproveitados e proteções dos builds distintas conforme o uso. |
| QG10 Integração | BLOCKED para homologação até evidência dos testes obrigatórios pendentes. |
