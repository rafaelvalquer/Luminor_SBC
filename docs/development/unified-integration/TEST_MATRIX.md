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
| I4-TERMINAL | CLI de `e3f97fc`, Debian descartável | PASS. PuTTY 0.83 em X11, OpenSSH Linux interativo e não interativo, SCP em dois modos, SFTP, rsync, Unicode, ASCII e sem cor. O guest QEMU confirmou agetty. PuTTY Windows, OpenSSH Windows e bancada física seguem pendentes de evidência do candidato. |
| I5-QEMU PCMA | CLI de `e3f97fc`, Debian 13.7, OpenSIPS 3.6.10, RTPengine 12.5.1.31 | PASS no recorte PCMA. Áudio bilateral, duas chamadas concorrentes por condição e zero sessões residuais. O conjunto completo falhou no diagnóstico SIP Ladder com `profile_skipped`. |
| I5-QEMU ADMIN | Mesmo guest inicial | PASS nos passos observados de CDR com saturação e replay, publicação e rollback autenticados, hashes, TLS local e mTLS. O resultado global do ensaio inicial foi FAIL pelo Ladder. |
| I5-QEMU REPETIÇÃO | `85e3575f734e523bfbd955248aed3f703f9cfc85`, Debian 13.7, QEMU sem placa de rede, `--cdr --ladder --tls` | PASS, `CLI_VM_RESULT=0`. Ladder persistiu 2 registros, observou 6 descartes no cenário de pressão e isolou a nova execução após restart. CDR, deploy, rollback, mTLS, PCMA e banner passaram no mesmo ensaio. |
| I5-RC2 | Composição em contêiner Debian, duas instâncias licenciadas, OpenSIPS lab2 | FAIL no critério de áudio da primeira execução. Admissão, recusa, readmissão e drenagem NG passaram. Foram observados 193/192 pacotes de 200 esperados e zero duplicatas. |
| I5-RC2-G729 | `f14f67dcc134ec864f14adfec87e20cbbe62754f`, Debian 13 isolado, Standard e Optimized | PASS no ensaio de contabilização PCMA/G.729 e PCMU/G.729. Cada variante reproduziu os tons nas 20 janelas por direção. As capturas internas ficam em `rc2-PCMA` e `rc2-PCMU` na área privada de evidências. A falha no cenário de quota permanece registrada. |
| I5-INSTALAÇÃO LIMPA | Composição reconciliada em QEMU Debian 13 | PENDENTE. Confirmar a execução do instalador, os testes reais e a volta ao Alpha. |
| I5-MATRIZ OPERACIONAL | Composição final instalada | PENDENTE. Repetir os transportes, codecs e controles restantes, incluindo G.729/Opus, SRTP, NAT, failover, re-INVITE, CANCEL e quotas. Validar backup e restauração, TOTP real e os casos de observabilidade do perfil instalado. |
| I6-CAPACIDADE E 72 H | Bancada dedicada | BLOCKED. Requer o ambiente e a matriz comparativa do [relatório](PERFORMANCE_REPORT.md). |
| I7-QG6-CATÁLOGO | SHA do PR | PENDENTE. Requer govulncheck vigente e verificação de CI. |
| I7-NPM | Lockfile compartilhado, Windows, catálogo npm | PASS. `npm audit --audit-level=high` retornou zero ocorrências. |

O aceite anterior da CLI sobre `f4639a0` e a revalidação do Console 2.0 sobre as composições de sua frente são evidências históricas. [CLI](../cli-v2/TEST_MATRIX.md) · [Console](../console-v2/TEST_MATRIX.md)

| Quality Gate | Disposição do candidato |
| --- | --- |
| QG1 Arquitetura | PASS no escopo das fronteiras da integração. Revisão independente do versionamento e da ativação das duas interfaces. |
| QG2 Correção | PASS nos recortes de CLI, API e build. A homologação aguarda a matriz operacional. |
| QG3 SIP/SDP/RTP | FAIL no cenário de áudio sob quota RC.2 da primeira execução. Evidência funcional de PCMA e G.729 permanece vinculada aos cenários aprovados. |
| QG4 Memória | N/A para alteração nativa das engines. A integração não alterou fontes de OpenSIPS ou RTPengine. |
| QG5 Concorrência | PASS para a suíte Go com race. As contrapartidas de telefonia e replay operacional permanecem na matriz. |
| QG6 Segurança | BLOCKED para fechamento até o catálogo corrente do PR e a cobertura defensiva restante. |
| QG7 Desempenho | BLOCKED para capacidade e estabilidade. |
| QG8 Regressões | PASS nos recortes listados. Testes de bancada e combinações dependentes da instalação continuam identificados. |
| QG9 Manutenção | PASS para a revisão do empacotamento. Lockfile compartilhado, mecanismos do Core reaproveitados e proteções dos builds distintas conforme o uso. |
| QG10 Integração | BLOCKED para homologação até evidência dos testes obrigatórios pendentes. |
