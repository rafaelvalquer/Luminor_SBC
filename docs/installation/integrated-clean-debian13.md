# Instalação integrada em Debian 13 limpo

Em 14/12/2026, a Hostinger executou um guest Debian 13.8 amd64 criado do zero com `debootstrap --variant=minbase` e inicializado com `systemd-nspawn`. O guest rodou systemd como PID 1, sem ambiente gráfico e sem rota padrão IPv4 ou IPv6 durante a validação. O console foi acessado por uma ponte temporária de loopback e túnel SSH. [Verificador do guest](../../lab/verify-integrated-clean-debian.sh) · [Verificador do navegador](../../lab/verify-integrated-clean-console.cjs)

## Artefatos e instalação

O verificador usou o bundle `21c3645eb3c42979590cebc9cc2af0f6281e948d`, com SHA-256 `1d0a4bb82ddaf526fb500c4a54666620cfd2c9ba8f80c1c7fe2400d053b17d65`. Os SHA-256 de todos os `.deb` conferiram e `dpkg --audit` retornou vazio.

| Componente | Versão |
| --- | --- |
| OpenSIPS e módulos de autenticação | `3.6.10-1` |
| Módulos OpenSIPS do Luminor | `0.1.0~lab2` |
| RTPengine Debian / Luminor | `12.5.1.31-1` / `0.1.0~pilot1` |
| Configuração Luminor | `0.1.0~pilot1` |
| CDR spool e coletor SIP Ladder | `0.1.0~integrated1` |
| PostgreSQL | `17.12-0+deb13u1` |
| FFmpeg | `7:7.1.6-0+deb13u1` |

Os pacotes do guest foram instalados durante a preparação, com início automático de serviços desabilitado nessa etapa. O repositório Debian Security forneceu as bibliotecas FFmpeg 7.1.6 exigidas pelo pacote de mídia. A instalação offline do Alpha aplicou as nove migrações a um banco novo. O verificador integrou as credenciais Unix do CDR e do Ladder e reaplicou `installer/install.sh --start` ao pacote de configuração já instalado e ao perfil preparado. O fluxo cobre a composição dos componentes empacotados. A automação completa a partir de um único instalador continua pendente.

Para reproduzir o ambiente, prepare a raiz Debian com modo `0755` sob um diretório externo privado. Inicie o guest com `--private-network` e monte o conjunto de entrada como somente leitura. O verificador cria o cluster PostgreSQL `17/main` quando necessário e mantém `ProtectSystem=strict` para o spool, liberando escrita somente no diretório do socket EVI. Os serviços de sinalização, mídia, spool CDR, coletor SIP Ladder, API, Node Agent e PostgreSQL ficaram ativos.

## Chamada e consulta no console

O SIPp estabeleceu e encerrou uma chamada PCMA pela sinalização B2BUA empacotada. As duas pernas receberam 200 pacotes RTP, sem duplicatas ou lacunas na sequência extraída. Cada ponta recebeu quatro segundos de áudio, com o tom esperado em 20 de 20 janelas. O UAC recebeu 880 Hz e o UAS, 440 Hz. Houve zero descartes da captura e zero sessões NG após o BYE. A captura excluiu as portas HEP e tem SHA-256 `4d53ca8591d75f0466173699a28373c18dd99bf17488e350b9acdccbea0b2cc0`.

O PostgreSQL registrou uma sessão lógica compartilhada entre CDR e Ladder, cinco marcos CDR e dez mensagens SIP, cinco em cada perna e nenhuma sem atribuição. No Chrome, o verificador autenticou com a conta provisionada pelo instalador, abriu a Ladder do próprio guest, confirmou as dez linhas SIP e os três desfechos CDR visíveis e encerrou a sessão. A captura de tela privada tem SHA-256 `6193bb63e22f90f1d0e4f4f1d12cb731cfe242ff49dbc71347a6113878e907d8`.

O guest e a ponte temporária foram encerrados após a conferência. Os dois contêineres do ensaio de 72 horas continuaram ativos com os mesmos horários de início. O resultado cobre uma instalação funcional em guest limpo com geradores SIPp isolados. O cenário integral da v0.1.0 ainda inclui a VM candidata, os troncos autorizados, failover, recuperação e a campanha de capacidade.
