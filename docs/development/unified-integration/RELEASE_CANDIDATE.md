# Candidato à integração

O candidato reúne a baseline do Core, as histórias preservadas da CLI e do Console, o empacotamento unificado e a documentação de instalação e rollback. O [estado do projeto](PROJECT_STATUS.md) identifica o checkout compilado e a [matriz](TEST_MATRIX.md) vincula as verificações às revisões.

| Artefato | Procedência |
| --- | --- |
| CLI Linux amd64 | Recompilar `./apps/luminorctl` com Go 1.26.12, `CGO_ENABLED=0`, `-mod=readonly -trimpath -buildvcs=false` e `-ldflags '-s -w -X main.version=0.1.0-unified-rc'`. |
| Console 2.0 e Alpha | Build estática da mesma revisão, com lockfile compartilhado e publicação desabilitada. |
| Bundle Debian | Tar administrativo, sete pacotes .deb, scripts e manifestos. RC.2 segue o fluxo de artefatos licenciados. |

O commit compilado é `b8dec367ac4168125e018ece0685319884ded442`. O bundle local fica em `.worktrees/unified-integration-evidence/luminor-sbc-unified-b8dec36.tar.gz`. Compare o digest externo antes da extração e o digest do manifesto raiz antes da instalação.

| Arquivo | SHA-256 |
| --- | --- |
| `luminor-sbc-unified-b8dec36.tar.gz` | `3aaffdc18257f679237919791f7555b08b757bc53529d4b86dcc9256dd5ae759` |
| `SHA256SUMS` raiz | `a4b97c6d9e01671215e20b8bab8dba0c25446ad0eb215bd4e1e8142d901836d6` |
| `alpha.tar.gz` | `95b20a69776ddf810915c0e8c2d26e55c8fa0955e1c3789d77f2e56950268ef1` |
| `installer/install-v0.1.sh` | `b8cd2ca61f29b72a293e53ccf77c6bebdd781fd1a13df7c1338da19148512b66` |
| `bin/luminorctl` no tar administrativo | `dff36b7f3ed1788c17bd326b08de3b2b1874a511039f93ea70d5926f3d0f6da2` |
| `luminor-cdr-spool` no pacote Debian | `d4234850c07e4110b3c34d75e2edfba39587ee504de30b11042c701ab3237ceb` |

O pacote de configuração é `0.1.0~unified5`, o spool é `0.1.0~unified4` e o SIP Trace é `0.1.0~unified2`. Os quatro pacotes-base conferiram com o inventário existente, incluindo OpenSIPS `3.6.10-1` e a dependência RTPengine `12.5.1.31-1`. Os manifestos interno e externo e a leitura consultiva da CLI conferiram. Na reconstrução do tar administrativo, os hashes de todos os arquivos fora `COMMIT` permaneceram iguais aos de `e270175`.

A instalação em Debian 13 limpo retornou `CLEAN_INSTALL_RESULT=0` com este bundle, chamada PCM A-law, CDR, Ladder e rollback do frontend verificado. A saída serial `guest-b8.serial.log` tem SHA-256 `0497b5213a909937d6f36cdb784e037742ed5552fd8474fe2b1775eb3b21de7c`. Os relatórios ficam em `clean-b8/evidence` na área local.

A disponibilidade comercial depende da homologação integral e das decisões de release do responsável. O PR segue em draft enquanto houver bloqueios da [matriz](TEST_MATRIX.md).
