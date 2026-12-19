# Estado da integração unificada

## I0

O GitHub confirmou a baseline `dd1216c51883d25af4cbd831d2d6e975ba76f6e3` em ambas as branches do Core. A worktree exclusiva foi criada a partir desse commit. A ponta de integração ainda não existia no remoto na consulta inicial. Os dois workflows Quality First concluíram com sucesso para o SHA exato. [Execução 557](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49510491991) · [Execução 556](https://github.com/rafaelvalquer/Luminor_SBC/actions/runs/49510491711)

A primeira imagem Debian tentada localmente não continha Go. A repetição usa a imagem Go 1.26.12 com cache de módulos local e rede desabilitada. O laboratório remoto da frente principal fica fora destas execuções.

A [matriz de integração](INTEGRATION_MATRIX.md) registra os quatro commits, bases e classificação. A [matriz de testes](TEST_MATRIX.md) registra os resultados por ambiente e revisão.

## Composição

| Etapa | Commit integrado | Estado |
| --- | --- | --- |
| I1 | `e3f97fc731c00a222c07c8d6832e2c425de399fe` | CLI incorporada com histórico. Build Linux amd64, regressões Go e contrato real aprovados. |
| I2 | `3f3d9d4f23a7a62f5c29d2a49b528a3963d576bf` | Console incorporado com histórico. TypeScript, ambos os builds, fixtures Playwright e smoke com API real aprovados. |
| I3–I4 | `18c5ba23b29ff0ec91419cfce758793efda078e3` | Empacotamento integrado, manifesto e banner em Linux verificados. |
| I5 | `85e3575f734e523bfbd955248aed3f703f9cfc85` | Corrigida a leitura do SIP Ladder para o logger atual. A execução original encontrou o contador adicional e falhou ao interpretar a amostra válida. |
| I8 | `f14f67dcc134ec864f14adfec87e20cbbe62754f` | Core reconciliado com a recuperação do journal. Commit fonte `d7144bb10739f1e7ca5b7d4195471ddbad72bbe5`. |
| I8 | `e27017579380bcde4eabfe8790934c2808964176` | Novo replay CDR versionado incorporado de `09135c370c24086ec32728d2011fa8a78a41d26f`. |
| I9 | `b8dec367ac4168125e018ece0685319884ded442` | Corrigida a quebra de linha do executável de manutenção no pacote Debian. O cenário de rotação e recuperação passou com o pacote reconstruído. |
| I8–I9 | `538e692ca2fa54d3c04c9fd7b67218b51d1786bd` | Merge da emissão CDR v2 de `053fd03bf7350b15e83f1be8a0a6db728b0acdda`. O tar administrativo, o spool e o pacote de configuração foram reconstruídos juntos. |
| I8 | `296d6ef6d6e9abf4d0a65118e17ef9edc0cc80e9` | Incorpora a comparação de carga mista de `0ee55b35baacd936292111ac343989afeef20042`. O diff confirmou igualdade das fontes dos artefatos e do instalador com o commit compilado. |
| I8 | `7434e358b33dc2a12112a94cbb223f56de3ed6f2` | Incorpora o pré-requisito de armazenamento da Lightsail de `2776c1b8d0c9e6e8cf6966e47e9ede133ab3f4bb`, exclusivamente documental. |
| I9 | `538e692ca2fa54d3c04c9fd7b67218b51d1786bd` | Bundle aprovado no ensaio de instalação limpa Standard com CDR v2, replay, fallback sem volume e rollback do frontend. As evidências estão vinculadas ao SHA compilado. |

A referência inicial de comparação permanece `dd1216c`. O primeiro avanço sincronizado do Core, `df038dc81980c3d9f01af19e4453e2ebb5a46ba8`, registrou somente evidências. O segundo trouxe alterações em CDR e manutenção, sem interseção com os arquivos das duas frentes. O candidato recompila o spool e o pacote de configuração. A [instalação](INSTALLATION_GUIDE.md) e o [rollback](ROLLBACK_PLAN.md) descrevem os fluxos de operação e retorno.

A publicação usa o [PR #1 em rascunho](https://github.com/rafaelvalquer/Luminor_SBC/pull/1). O [candidato](RELEASE_CANDIDATE.md) identifica o commit compilado e o tar verificado. A resolução dos gates de bancada e a aprovação explícita do responsável condicionam a integração definitiva.

## Continuação da homologação

Em 15/12/2026, o inventário confirmou campanhas da frente principal ativas no host Docker. A bancada de referência e o gerador externo da integração aguardam reserva. O roteiro identifica a configuração exigida, a ordem dos blocos, os controles de isolamento, a coleta e a drenagem ao final do soak. O PR permanece em rascunho. [Procedimento de bancada](PERFORMANCE_REPORT.md#execução-na-bancada-reservada)

A revisão `5e16fe07690c89b6a863873abc6941bae17602b0` incluiu `htop` e `sngrep` no instalador Debian e no bundle offline. A CLI aceita os inventários legado e atual. O teste de instalação verifica a disponibilidade no terminal, a retenção no APT e os limites de privilégio. Os fluxos ISO e Cloud aguardam os pipelines de distribuição próprios. [Matriz](TEST_MATRIX.md) · [Bundle e hashes](RELEASE_CANDIDATE.md#bundle-com-ferramentas-de-diagnóstico)

## Diagnostics Toolkit e Packet Capture

O catálogo autenticado de 22 pacotes inclui as ferramentas existentes. A VM Debian 13 offline conferiu os binários, a retenção pelo APT, os privilégios e a chamada PCMA. A captura web usa um executor opt-in em volume dedicado, com `CAP_NET_RAW` somente no serviço, escopo de administrador do nó e arquivos privados por proprietário. A prova em Chromium usou PostgreSQL, API e `tcpdump` reais. O formulário é independente do Call Intelligence até que a API exponha os endpoints e as interfaces autorizadas da chamada. A comparação de CPU, disco e RTP sob carga simultânea e os pipelines ISO/Cloud permanecem pendentes. [Matriz](TEST_MATRIX.md#diagnostics-toolkit-e-packet-capture) · [Provisionamento](../../installation/packet-capture.md)
