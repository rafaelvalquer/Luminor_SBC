# Guia do instalador integrado

Use uma instância descartável Debian 13 amd64 com systemd, endereços locais configurados, perfil SIP restrito e APT preparado conforme o modo escolhido. A CLI permanece em `/opt/luminor/sbc/bin/luminorctl`. O bundle inclui dois frontends estáticos versionados e o Console 2.0 é selecionado pelo arquivo `frontend.env` autenticado no manifesto. A API é servida no loopback.

O pacote RTPengine fixado exige bibliotecas FFmpeg a partir de 7.1.6. Na bancada, os índices autenticados de Trixie, Trixie Security e Trixie Updates foram carregados e as dependências foram baixadas antes de desligar a rede do guest. O recorte com apenas Trixie oferecia FFmpeg 7.1.5 e falhou na resolução.

1. Rode `installer/packages/build-alpha-admin-bundle.ps1 -OutputDirectory <novo-diretório> -Revision <SHA>` no ambiente Windows com Node.js 22.17.0, Docker e Go 1.26.12 na imagem de build. O script usa o lockfile e desabilita a publicação do frontend.
2. Reúna os sete pacotes do SBC e os 22 `.deb` do catálogo Diagnostics Toolkit indicados no [guia Debian](../../installation/unified-debian13.md). Confira a versão e os hashes das engines, e gere os pacotes de configuração, CDR e SIP Ladder pelos scripts existentes para a revisão candidata.
3. Monte o bundle com `installer/packages/build-unified-bundle.sh ADMIN_TAR_GZ PACKAGE_DIR OUTPUT_DIR`. Valide os manifestos internos e distribua o SHA-256 de referência do manifesto raiz por canal confiável. Confira a origem do próprio script antes de executá-lo.
4. Use o procedimento e opções de `install-v0.1.sh` do guia Debian. Use `--validate-input` para o inventário externo e confira o tar administrativo separadamente. Escolha os troncos de captura autorizados e o armazenamento dedicado quando exigido pelo perfil.
5. Confira API em loopback, PostgreSQL por socket, unidades, versão da CLI, login, ACL, captura SIP/RTP e CDR/Ladder da mesma chamada. Confira `htop --version` e `sngrep -V` com a conta sem privilégios. A homologação verifica também a marcação manual no APT, os modos e as capabilities dos binários e a ausência de processo `sngrep` iniciado automaticamente.
6. O binário e as unidades de Config Deploy ficam disponíveis para provisionamento. Para iniciar um deploy, configure a credencial PostgreSQL de menor privilégio e o `/etc/luminor/sbc/agent.env` sob controle de root. Use um arquivo vazio quando o Node Agent opera integralmente com os defaults e copie as opções reais quando houver ajustes. Siga o fluxo de aprovação e recuperação existente. [Executor local](../../installation/management-api.md#executor-local-de-publicação)

Para a emissão CDR v2, declare `observability.cdr_journal_format` igual a `v2` e forneça `--observability-storage` com um volume dedicado. O instalador exige o spool ativo com suporte ao frame e com o mesmo device e inode do journal provisionado. O compilador conserva o formato v1 em perfis sem seleção explícita. [Decisão de arquitetura](../../architecture/cdr-journal-v2.md)

Os runtimes Standard e Optimized RC.2 dependem dos artefatos licenciados e do procedimento específico. O pacote público existente instala a engine base e as unidades de instância. A matriz explicita o estado da distribuição e dos testes de cada modo. [Transcoding RC.2](../../installation/transcoding-rc2.md)

O bundle administrativo inclui os artefatos do executor de captura. Para optar pela ativação em um nó autorizado, prepare o volume dedicado e siga o [procedimento de Packet Capture](../../installation/packet-capture.md).
