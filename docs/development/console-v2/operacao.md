# Console 2.0 para operação do SBC

## Diagnóstico da revisão 2273f352

A branch de benchmark aberta inicialmente em `3dc39222` só continha o Alpha. A feature já tem o Console 2.0 integrado. O pacote npm compartilhado ainda se identifica como `0.1.0-alpha`. A documentação inicial de uma prévia separada descreve uma etapa anterior. As provas instaladas em `97215e6d` e `66e10c64` no [relatório de qualificação](../../installation/v0.1.0-qualification-report.md) pertencem às respectivas composições.

| Área e testes Playwright | Contrato sob /api/v1 e componentes reutilizados | Limites observados antes da mudança |
| --- | --- | --- |
| Sessão, prévia e design | auth/login, auth/logout, system/status, api.ts, resources.tsx, theme, controles e PageBoundary | Sessão em memória, TOTP e logout já implementados. O cabeçalho sempre dizia “Prévia” e “Nó local”. O menu repetia símbolos e redirecionava links restritos em silêncio. |
| Dashboard | system/metrics, sip/metrics, media/metrics, media/sessions, system/health/history, useSample | Intervalo de 15 s, até 12 amostras, pausa em segundo plano e fallback de sessões. Faltavam horário e sinalização consistente de falhas. Nenhuma contagem confiável de chamadas lógicas ativas. |
| Monitoramento | call-intelligence/calls, detail, routing, media, media/rtcp, incidents, SIP Ladder, Health Intelligence, media/metrics/stream, media/transcoding/instances | Busca por período ou identidade. O CDR não fornece os dois números telefônicos. Mídia e incidentes sob demanda. A retenção, a cobertura e a permissão de sinalização limitam a investigação. |
| Configuração | network/interfaces, config/versions, config/drafts, routing/simulate-v2, Routing Manager e simuladores compartilhados | Inventário Linux e revisão são fontes distintas. Faltava visualizar o conjunto de rotas e alternativas. O cadastro não atesta a disponibilidade do trunk. |
| Captura | packet-captures, options, stop, download e DELETE por ID | Histórico a cada 2 s, permissões de administrador, parâmetros limitados pela API. Tabela extensa e confirmação de remoção sem identificar a captura. |
| Administração e histórico | users, roles, config/versions, validações, comparação e implantação. Relatórios usam a mesma busca paginada de chamadas | Assistente local e rascunhos não publicam automaticamente. Relatório usava hora local em consulta UTC e descrevia CSV como ausente apesar da exportação em Chamadas. |

O empacotador `installer/packages/build-alpha-admin-bundle.ps1` detecta a pasta V2 no commit, compila ambos os consoles com o lockfile compartilhado, gera o SBOM e inclui `web/`, `web-console-v2/` e `frontend.env`. O instalador confere o manifesto. O serviço lê o arquivo de ambiente e passa `--web-root` à Management API. O handler em `apps/management-api/web.go` aceita GET e HEAD para a raiz, index.html e arquivos diretamente sob assets. A CSP usa a mesma origem. A galeria de design fica fora da distribuição.

## Critérios de revisão

QG1 preserva API, autenticação e limites de coleta. QG2 e QG6 exigem zero, parcial, falha, 401, 403, controles por papel e ausência de credenciais persistentes. QG8 e QG9 cobrem TypeScript, builds, Playwright, teclado, larguras, temas e ausência de dependências novas. QG10 exige revisão independente e verificação dos arquivos servidos. QG3, QG4, QG5 de telefonia e QG7 ficam fora desta alteração de interface. A homologação instalada permanece separada.


## Operação

Use **Ctrl+K** para buscar no menu por tela ou atividade, inclusive por “trunks”, “saúde”, “PCAP” ou “CDR”. Enter abre o primeiro resultado e Esc limpa a busca ou fecha o menu móvel. A escolha de tema fica no navegador. Recarregar exige novo login. O cabeçalho mostra o resultado de `/system/status` e a hora da última resposta. A classificação por componente vem do histórico de saúde e pode ter outra idade.

- **Visão geral** mostra sessões RTP, fluxos em conversão e pacotes por segundo. Se faltarem as métricas, o inventário pode fornecer apenas a contagem ou um limite inferior. A memória deriva de total menos disponível. A CPU requer dois conjuntos de contadores válidos. O histórico só existe enquanto o painel permanece montado, com até 12 observações por fonte. As classes SIP são contadores de transações acumulados. O painel de saúde resume até cinco eventos e cinco incidentes. Consulte Health Intelligence para ver a cobertura e as lacunas.
- **Chamadas e CDRs → Pernas SIP** consulta o OpenSIPS sob demanda. O filtro local pesquisa apenas a página recebida. From, To e alvo descrevem a perna. Uma mesma chamada pode gerar múltiplas pernas. Em caso de cursor expirado, reinicie a consulta. Os identificadores SIP e Luminor têm escopos diferentes.
- **Call Intelligence** permite pesquisar por período, nó e SIP final ou abrir a identidade exata. Consulte Routing Trace para ingresso, rota, destino e fallback observado. Confira as tentativas e o resultado do CDR. Abra a linha do tempo e as fontes de mídia e incidentes quando necessário. A sobreposição temporal com um incidente não estabelece causalidade. O Ladder depende de permissão, associação e retenção. A mídia por tentativa depende do registro do relay e dos relatórios RTCP. Não há cálculo adicional de MOS.
- **Rede e configuração SIP** separam as interfaces do Node Agent da revisão escolhida. Pesquise endereço, porta, grupo ou listener. Confira o anúncio de NAT, as políticas e o IPv4 aprovado no detalhe. Para mudanças autorizadas, revise o novo rascunho. A disponibilidade do trunk em tempo real continua sem fonte nesta tela.
- **Gerenciador de rotas → Catálogo da revisão** pesquisa regras V2 e legadas. Escolha uma regra V2 para consultar prioridades, filtros e transformações A/B, destinos e fallback. Use Editor e simulação V2 ou Simulação e cabeçalhos para testar as decisões da revisão. A simulação não comprova capacidade ou disponibilidade em tempo real. Diferencie a política de transcodificação do perfil, o relay Standard/W2 registrado na tentativa e o diagnóstico das instâncias RC.2.
- **Packet Capture** fica restrito ao administrador. Selecione a interface, o tráfego, os limites e os filtros. Confira o estado no histórico, abra Detalhes para consultar descartes, filtros e expiração, e baixe o PCAP apenas quando a API o disponibilizar. Encerrar o navegador não interrompe uma captura. Trate os arquivos como confidenciais.
- **Relatórios** mostra o intervalo UTC submetido, os filtros e a página. O dia final informado é incluído até a meia-noite seguinte, exclusiva. As exportações estão em Call Intelligence. O histórico distingue a revisão aplicada da última operação e permite comparar revisões. A restauração depende do build opt-in, de autorização e de confirmação. A página de usuários mostra permissões por papel e mantém a confirmação de criação.

## Visualização e empacotamento

Com Node 22.12 ou superior em `apps/web-console`, use o [roteiro de build e preview](../../../apps/web-console/console-v2/README.md). No PowerShell, use `npm.cmd` para que a opção `-p` chegue ao TypeScript. A prévia em http://127.0.0.1:4280 mostra a entrada. O Vite não simula o backend nem faz proxy. Para operação autenticada, sirva `console-v2/dist` pela própria API com `--web-root`, PostgreSQL migrado e Node Agent.

A partir da raiz de um checkout com os fontes, use uma pasta de saída nova e um shell sem as variáveis de publicação. O exemplo usa a distribuição WSL local com Go 1.26.12. O script também suporta Docker quando o parâmetro WSL é omitido.

```powershell
./installer/packages/build-alpha-admin-bundle.ps1 -OutputDirectory ../bundle-console -Revision 2887dc71 -WslDistribution LuminorP7Recovery
```

Use o tar administrativo com a [distribuição Debian](../../installation/unified-debian13.md). Preserve o manifesto. O [retorno ao Alpha](../unified-integration/ROLLBACK_PLAN.md) utiliza o diretório `web` por drop-in do serviço da API e preserva o banco e as engines. Remover esse drop-in restaura a seleção de `frontend.env`. Não houve instalação externa nesta etapa.

## Evidência local de 31/12/2026

Diagnóstico em `2273f352`, integrado após os registros documentais até `af97e891`. Alterações em `a5b9b696` (shell e dashboard), `3cb58af2` (investigação e mídia), `a67ead6f` (configuração e simulação) e `2887dc71` (administração e prova da API). Sem alterações em engines, contratos HTTP, lockfile ou dependências do produto. O merge de `c0072544` incorporou somente registros documentais paralelos. Publicação limitada à feature por decisão do responsável.

| Verificação | Evidência |
| --- | --- |
| QG1 e QG9 | Revisão independente do diff. Incorporados inventário SIP, estado de séries ausentes, horário das operações, janela de disponibilidade, distinção entre relay e política e contraste dos controles. `git diff --check af97e891..2887dc71` passou. |
| QG2, QG6 e QG8 | Windows, Chrome 159.0.8154.113, Node 22.17, Playwright 1.65.1, TypeScript 5.9.3, Vite 7.3.8. `npm.cmd run build`, tipagem e build V2 passaram. No V2 de entrega, 37 casos passaram e dois de deploy ficaram desativados. Com `VITE_ROUTING_V2=1` e `VITE_ROUTING_V2_DEPLOY=1` no build e no teste, 39/39 no V2 e 45 no Alpha, cinco externos pulados. Testes com respostas simuladas, incluindo 401/403, 409, 503, entrada, expiração, teclado, temas, larguras de 360 a 2560 px, filtros, download PCAP e rollback. [Capturas de fixtures](CAPTURAS.md). |
| QG10 | Bundle administrativo SHA-256 `2099e38acd1f5dc9c2052c89a3996469ac8d1b7bb525c87a7d9d77e717508605`. 75 entradas de [SHA256SUMS](evidence/operacao/SHA256SUMS) verificadas após extração. Todos os arquivos de frontend conferiram byte a byte com os builds locais, 18 no V2 e três no Alpha. V2 index.html SHA-256 `22d23bfb7738210f53178c959ae4a00d58d1abf8cd0cc3b77babf0fc97958fbb`. |
| Integração real local | WSL Debian 13, apenas loopback em namespace de rede isolado. `go test -count=1 ./apps/management-api ./internal/sipsessions` passou. PostgreSQL 17.12 descartável, Goose até schema 23, binários do tar, Chromium 156.0.8078.159. [Log da integração](evidence/operacao/api-smoke.txt). Assets, CSP sem violações observadas, login, ACL, IPv4/IPv6, edição FQDN, grupo de origens, catálogo, simulações legada e V2, usuário de consulta e revogação passaram. Inventário SIP retornou 401 anônimo, 403 viewer e 503 autorizado sem OpenSIPS, com indisponibilidade visível. |

Para reproduzir os casos simulados, rode `npm.cmd test -- --workers=2` e `npm.cmd exec -- playwright test --config console-v2/playwright.config.ts --workers=2` em `apps/web-console`. Para reproduzir a integração em Linux, use `LUMINOR_VERIFY_PUBLIC_TRUNKS=1 sh apps/web-console/console-v2/tools/run-api-smoke.sh "$release/bin" "$release/web-console-v2" "$release/migrations"` com as montagens do README e Chromium local. Nesta execução, como o Docker Desktop estava parado, uma cópia temporária do runner usou `unshare` com rede e mounts privados, PostgreSQL sem privilégios via `runuser`, disponibilidade por Python em vez de wget e as bibliotecas locais do Chromium. As asserções de `verify-api.cjs` foram executadas integralmente.

## Pendências de telefonia

Não houve homologação instalada com chamadas, áudio, disponibilidade por trunk ou captura real. O namespace de integração não contém as engines em execução, o executor de capturas ou os replays das cinco fixtures externas do Alpha. Para completar em laboratório autorizado, use os [procedimentos de Call e Health Intelligence](../call-health-intelligence.md) e o [roteiro de qualificação](../../installation/v0.1.0-qualification-report.md).

1. Em Debian descartável, execute os runners de `lab/` para cada cenário e passe o nome do respectivo contêiner ao Playwright. Para timeline e exportações use `verify-call-timeline-live.sh` com `LUMINOR_CALL_TIMELINE_BROWSER_CONTAINER`. Para RTCP use `verify-call-rtcp-browser.sh` com `LUMINOR_RTCP_BROWSER_CONTAINER`. Para Ladder use `verify-sip-trace-export-live.sh` com `LUMINOR_SIP_LADDER_BROWSER_CONTAINER`. Execute os respectivos `tests/*-live.spec.ts`.
2. Durante uma chamada de controle, confira From/To e estado por perna no OpenSIPS, mídia no relay, captura em volume dedicado e downloads autorizados. Após BYE, confira drenagem, CDR e tentativas, Ladder, codec e RTCP efetivamente disponíveis. Repita com failover e compare o tráfego autorizado com o [runner de captura](../../../lab/verify-packet-capture.sh).
3. Valide o retorno ao Alpha e a restauração do V2 na instalação descartável, conferindo a revisão e os PIDs como previsto no plano de rollback. A contagem global de chamadas lógicas continua dependente de fonte própria.


## Integração com a base atual do SBC

O merge `4d586df9` reuniu o Console 2.0 de `2f214018` e a composição `ba57c544`. A comparação Git confirmou a igualdade dos arquivos do frontend com a origem e do backend, das engines, das migrações e do instalador com a base. Os builds passaram em Node 22.17. Com a API simulada e o opt-in de roteamento, passaram 39 testes do Console 2.0 e 45 testes do Alpha. Cinco testes do Alpha com dependências externas ficaram fora da execução.

O empacotador do repositório gerou `luminor-alpha-4d586df98ab564a465d18fb08a7577545415aaca.tar.gz` com Go 1.26.12 para Linux amd64. O SHA-256 do arquivo é `acd5a6bd8ed3a62f2d78e71ea16e45c5dd7e6e8c6a94dc6d68e8401a271fb94c`. As 75 entradas do manifesto conferiram. O arquivo contém a API, o Node Agent e os dois frontends. `frontend.env` seleciona o Console 2.0. Esta evidência cobre o empacotamento e a regressão local da branch de desenvolvimento.

A atualização da branch com a integração do SBC em `d9fafd62` reuniu os checkpoints de rede, segurança e documentação. A comparação Git confirmou que as entradas de código, dependências e empacotamento da branch do Console permanecem iguais às de `7cb6e7e0`. Os builds e a checagem TypeScript passaram e produziram três arquivos Alpha e 18 arquivos V2 idênticos aos do pacote administrativo de `4d586df9`.

## Distribuição integrada do merge 4803a120

A composição de homologação mantém os pacotes Debian de `43a924bf` e seleciona o Console 2.0 do merge `4803a120`. O empacotador agora monta o arquivo Alpha em um filesystem Linux para atribuir o modo 0755 aos executáveis antes de arquivar. O primeiro ensaio no Debian recusou o Node Agent sem essa permissão. Com o arquivo corrigido, a instalação limpa, o failover convencional, o retorno ao Alpha anterior e a reaplicação passaram no Ryzen. O login, o inventário SIP e o logout passaram nas três etapas, com os processos de sinalização e mídia preservados durante as trocas.

| Elemento | SHA-256 |
| --- | --- |
| Manifesto do bundle | `9493c21f96038aa01d70b42efbee425e6d497c8085d66b62a7c58d6aa0f6934e` |
| Arquivo de instalação | `52dd6059b9bc9cac5f56fcea15784c6cd035b354ebcc16a6523e3405512a0742` |
| Pacote de recuperação | `2b2ac3f394be1a24eb15ad273dcb6332ee01acf7169f23753858761f9895f636` |
| SBOM da distribuição | `962a59836025b63beb6cb36c5f09b7e668f297f160bf80a2f31de2416a128eed` |
| Índice do ensaio Ryzen | `42625ccdda7ab3b1538e10331c2d2489aaf1b4086e1663470593f1e5e6eb5340` |

O diretório de montagem fica em `LuminorP7Recovery:/root/luminor-p7/v010-console-4803-linux.Ta7nCp`. O arquivo completo `luminor-sbc-console-4803a120-debian13.tar` reúne instalação, recuperação, fontes correspondentes, SBOM, instruções e cache APT para a imagem Debian 13 amd64 ensaiada. Seu SHA-256 é `f2256f9e4d9ee87aae5a757dd2caea538076a8b0328a281b266f00e50afab195`. [Instalação e retorno](../../installation/unified-debian13.md)

A Hostinger passou a verificação do Alpha `4803a120` com os ativos JavaScript e CSS do bundle e login, inventário SIP e logout. Os hashes da configuração, os PIDs e os identificadores das engines, as rotas e as regras locais conferiram antes e depois da troca. O ponto de retorno privado da troca bem-sucedida está em `/root/luminor-v010-console-linux.WBsuWQ/backup.YQTGEz`, com índice SHA-256 `8991f2759e89f3549fbdab1d2cfa273738593767371794cfbd088c5b1521f22d`. A primeira tentativa retornou ao Alpha anterior após uma asserção que recusava URLs relativas dos ativos. A segunda aceitou essas URLs e conferiu o conteúdo por hash.

A primeira chamada após a troca expirou antes do SIP 200 no chamador. O retorno ao Alpha anterior passou, seguido de uma chamada de controle com a mesma fixture. Após a reaplicação, a chamada final confirmou SIP 200 para INVITE e BYE, 200 pacotes RTP PCMA por direção, tons de 880 Hz e 440 Hz em 20 de 20 janelas por perna, uma sessão comercial, cinco marcos CDR, dez mensagens Ladder e zero sessões nos dois relays. O índice da Hostinger é `6fffc7efbc889c5e63d6af465f6c400ba6d6d5dc294ef162d42c8a401e5b434e` em `/root/luminor-v010-w2v5-hostinger/evidence/console-4803-final-audio/SHA256SUMS`. O índice da Lightsail é `c36d1d455b88f20f39e95b2ca9a8f4898c335995d6a0bd052487d94da0ec5add` em `/var/tmp/luminor-persistent-wg-call.muYKcJ/SHA256SUMS`. O REGISTER gerenciado não está configurado na VPS.

## Visão geral operacional

A rota autenticada GET /api/v1/system/overview entrega o recorte das últimas 60 min. A Management API mantém até 241 amostras em memória e coleta a cada 15 s, mesmo com o Console fechado. A janela permanece acessível ao recarregar, sair, entrar ou trocar de computador. Um reinício da API inicia uma janela nova. Intervalos sem coleta aparecem como lacunas. A página consulta a rota uma vez por ciclo enquanto estiver visível.

- Chamadas ativas são chaves de chamada lógicas distintas em estado inicial ou confirmado no inventário do OpenSIPS. Pernas e novas tentativas com a mesma chave contam uma vez. Uma leitura paginada só é utilizada quando duas travessias completas concordam dentro do prazo da coleta.
- CPU usa a variação dos contadores agregados e trata iowait como tempo ocioso. Memória ocupada é a diferença entre RAM total e disponível. Disco usa a montagem de observabilidade quando dedicada, ou a montagem que contém /opt/luminor/sbc. A interface de entrada e saída é a única interface física com portadora, se identificável. Com várias, o operador pode definir LUMINOR_SBC_OVERVIEW_INTERFACE no ambiente da unidade da API. A taxa usa a diferença dos contadores de bytes e o tempo real entre amostras.
- A saúde combina estado systemd e sonda. O OpenSIPS tem a leitura do inventário, cada relay usa a própria resposta NG, o Node Agent usa o socket de controle e o PostgreSQL usa SELECT 1. O estado do processo da API é consultado independentemente da resposta HTTP que serve a coleta.
- A tabela de trunks usa a revisão aplicada no banco. O ASR de saída usa tentativas INVITE elegíveis finalizadas por trunk e o de entrada usa uma tentativa lógica elegível por chamada, com a identidade do perfil conferida nas duas direções. Sem tentativas elegíveis, o valor fica vazio. A revisão instalada apenas por arquivo pode não ter registro no banco. O inventário SIP não identifica com segurança o trunk efetivo de uma perna e a interface autorizada atual não expõe o estado de OPTIONS ou REGISTER por trunk. Nesses casos a tabela mostra estado desconhecido e mantém sessões em branco durante chamadas. O zero só é exibido quando o inventário confirma ausência de chamadas.
- A rota exige system:read. Permissões existentes de rede, inventário SIP e configuração limitam a visibilidade dos campos correspondentes.

### Publicação da Visão Geral na Hostinger

O arquivo Alpha de 0487c150 foi construído para Linux amd64 com Go 1.26.12. As 81 entradas do manifesto e o modo executável da API e do Agent conferiram. O SHA-256 do arquivo administrativo é a50e984eccca19b6f0f137c053c333aa1a748b58fb8026811c073fe226bbff79.

A atualização na Hostinger aplicou somente o Alpha, partindo de c4b3b3bf, com checkpoint de retorno. Os PIDs do OpenSIPS e dos dois relays, os hashes da configuração e do certificado, as rotas e a comparação das regras locais conferiram. Da estação externa, o HTTPS público na porta 8080 entregou HTML e JavaScript idênticos aos ativos empacotados. A rota recusou o acesso anônimo. A sessão administrativa existente confirmou a API, seis componentes, disco e eth0. Uma nova sessão recebeu as amostras anteriores e outra amostra coletada durante o intervalo entre as sessões. Nenhuma revisão SIP aplicada no banco foi retornada pela tabela desta instalação.

Na VM Debian 13 isolada, uma chamada SIP estabelecida fez a contagem lógica passar de zero para um. A geração de tráfego entre namespaces produziu taxas de 0,004575 Mbps em cada direção na amostra. O SIPp de destino encerrou a espera de BYE antes da pausa configurada no chamador. O ensaio cobre a contagem durante a chamada e o tráfego real. A drenagem após BYE ficou fora da evidência deste ensaio. O índice SHA-256 da VM é bd9a9848937778094de8bc1380fead7d3f8511bb22de0a5cbb5ec16f87070108.

## Chamadas e CDRs

O histórico consulta chamadas lógicas em um intervalo de até 31 dias, com início inclusivo e fim exclusivo. A pesquisa combina número de origem, número de destino, nó e código SIP de encerramento de 200 a 699 no PostgreSQL antes de paginar. O catálogo de nós vem dos inícios registrados no período, inclusive fora da página exibida. A entrada manual de nó continua disponível se o catálogo falhar.

A origem recebida vem da parte numérica de From e representa o valor recebido na sinalização. O destino recebido vem do usuário da Request-URI inicial. A coleta ocorre antes de HMR, transformação do número e seleção de tentativas. Se houver um cabeçalho Privacy diferente de none, a origem fica ausente. A busca é por igualdade após remover espaços, parênteses e hífens. O sinal + e todos os zeros são preservados. Por exemplo, +55 (11) 4000-0102 corresponde a +551140000102. Os CDRs históricos e as chamadas com identificação ausente mostram um traço.

O painel de investigação usa as fontes existentes para resumo, tentativas e roteamento, SIP Ladder, mídia e RTCP, eventos e linha do tempo. A lista e os filtros permanecem ao fechar o detalhe. O inventário de Pernas SIP tem acesso próprio na tela. O CSV identifica página atual ou período filtrado. A exportação de todo o período tem o limite existente de 1.000 chamadas e solicita um intervalo menor se excedido.

A migração 25 é aditiva. Os números são projetados em colunas anuláveis do marco inicial lógico e protegidos pela permissão siptrace:read. Ambos os formatos privados de journal e o envelope EVI conservam sua forma. Os números só ocupam o campo diagnóstico reservado no marco de início lógico, que não possui socket de recepção. O evento CDR legado gravado no banco mantém os mesmos bytes e a projeção dos números ocorre na mesma transação. A guarda e o acesso seguem os controles do CDR, inclusive nas filas e nos journals privados.

Para instalação limpa, use o Alpha com a migração 25 e o pacote luminor-sbc-cdr-spool identificado com X-Luminor-CDR-Numbers v1. Para uma instalação existente, preserve um backup verificável, aplique a migração, atualize o coletor e publique a configuração SIP gerada com o compilador atual. A ativação da captura requer recarregar a configuração da sinalização conforme o fluxo de publicação. Espere as chamadas existentes terminarem antes dessa etapa.

### Publicação de Chamadas e CDRs na Hostinger

O Alpha 9c73853c foi conferido pelo manifesto de 82 arquivos. SHA-256 do Alpha 53448b2cedf27f2a4bcf57dfc4aefd768dec6ac7dca2faa44ba0fea8f21aeb00. SHA-256 do pacote Debian do coletor 0f59f197078ff1a2d94b67a1a39bd944ccb6969c1e9055df0830a4eb81586cc4.

A atualização preservou o banco existente em backup verificável. O modo isolado recusou a mudança de esquema e confirmou retorno à revisão anterior. O modo com migrações instalou o Alpha e o schema 25, seguido do coletor v1. A configuração passou no launcher com as opções Standard/W2 do serviço ativo. Antes de reiniciar a sinalização, duas travessias completas do inventário confirmaram ausência de pernas SIP. Os dois relays mantiveram seus PIDs. As configurações de mídia, as rotas, as regras locais e o certificado conferiram.

De uma estação externa, o HTTPS público na porta 8080 entregou os ativos conferidos. O teste autenticado confirmou o catálogo de nós, o histórico, a busca combinada e o CSV no PostgreSQL da própria VPS. A API recusou o catálogo sem sessão e um filtro de número inválido. A verificação da VPS usou apenas consultas.

Em uma rede isolada no Debian 13, OpenSIPS 3.6.11 e RTPengine estabeleceram dois diálogos SIP, com BYE e resposta 200 nas duas pernas. O coletor gravou os números esperados na primeira chamada. Com Privacy id, gravou somente o destino. O PostgreSQL 17 descartável também verificou o replay do evento legado, a migração repetível e as restaurações 24→25 e 25→25.

### Leitura de trunks publicados

A Visão Geral lê o perfil da revisão aplicada como os bytes JSON armazenados no PostgreSQL e projeta os nomes dos trunks. O teste de integração com PostgreSQL valida a leitura de uma revisão publicada. O estado das sondas OPTIONS continua disponível no OpenSIPS. A lista da Visão Geral sinaliza estado desconhecido quando a fonte da API não fornece a sonda por trunk.

## Health Intelligence — painel operacional

A página do Console 2.0 reúne a coleta de `/system/overview` com os eventos e incidentes de `/system/health/history`, preservando suas origens e o diagnóstico detalhado. A lista de serviços depende dos componentes retornados; a indisponibilidade e a desatualização não são tratadas como saúde. A coleta da tela é renovada a cada 15 segundos enquanto visível. O contador de incidentes reflete o histórico observado e informa quando está desatualizado ou sem persistência.

TypeScript, build Vite e dez testes da suíte de monitoramento no Chrome passaram. A tela atualiza a referência de horário ao receber uma coleta, o que evita classificar uma amostra nova como desconhecida até o próximo pulso do relógio. A suíte verificou estados desconhecidos, lacunas, incidentes e detalhes dos serviços. O caso de rollback opt-in ficou desabilitado na build padrão.

Na Hostinger, o Alpha `bd1ebaf5` passou pelo HTTPS público em 1440 e 390 px. A tabela coincidiu com os estados reais de OpenSIPS, RTPengine Standard, RTPengine W2, Management API, Node Agent e PostgreSQL. Os seis processos estavam em execução, com sondas respondendo. O detalhe W2 abriu e a próxima amostra da Visão Geral chegou 15 segundos depois. As APIs de visão geral e histórico responderam 401 sem sessão. O histórico estava atualizado, com armazenamento disponível e um incidente crítico de sinalização aberto desde 31/12/2026 às 16h52 no horário de Brasília. A última ocorrência registrada foi no próprio início, e a sonda atual do OpenSIPS respondeu normalmente.

O pacote usado teve SHA-256 `37069bd930d51bf5909c203b157544cee55ae2d0592aad715f32edfbfa1b2ab0`. Os PIDs de sinalização e mídia, as configurações, as rotas e o firewall conferiram entre o início e o fim da instalação. O JavaScript servido pelo HTTPS conferiu com o pacote instalado.

## Health Intelligence — layout operacional revisado

A revisão `9a4c3256` apresenta faixa de estado, quatro cartões, tabelas compactas e linha do tempo com recortes de uma hora, 24 horas, sete e 30 dias. Uma única consulta de histórico alimenta a linha do tempo e o diagnóstico detalhado. O painel distingue ausência de medição, coleta desatualizada, cobertura parcial e retenção limitada. A coluna **Desde** só recebe o horário de um incidente aberto quando o componente e a janela de observação correspondem. A coluna **Última observação** mostra o horário da coleta de Visão Geral.

TypeScript e Vite passaram. No Chrome, passaram 14 testes, incluindo estados saudáveis, degradação, indisponibilidade, estado desconhecido, cobertura parcial, fonte sem acesso, retenção, ausência de persistência, filtros, tema escuro, tema claro, detalhes por teclado, adaptação móvel e contagem de consultas. O teste de publicação SIP opt-in ficou desabilitado. A comparação lado a lado usou capturas com dados controlados, sinalizadas como ilustrativas.

Na Hostinger, a mesma revisão exibiu seis serviços saudáveis e um incidente histórico aberto, com armazenamento disponível. O Chrome confirmou telas desktop e móvel, detalhes do W2, histórico, atualização manual, avanço automático da coleta em 15 segundos e persistência da habilitação da página Rede com o perfil vazio. Os endpoints de saúde responderam 401 sem sessão.

O pacote tem SHA-256 `479eb6aec16fafbcafbdaf760ee0cd2537ca5f8e8f05191ee75d99c2aa6b63a5`. O checkpoint da instalação é `/root/luminor-health-console-9a4c3256.5MqMiwDz`, com retorno para `62bc47ef`. O procedimento comparou o binário e o PID do executor de Rede, os PIDs SIP/RTP, endereços, rotas, firewall, Netplan e WireGuard.

## Administração de rede

A página **Rede** mostra interfaces, gateways e rotas IP realmente observados pelo Node Agent. Quando o executor foi qualificado e habilitado, administradores podem revisar e aplicar rascunhos de recursos virtuais gerenciados. Na Hostinger, a ativação autorizada conferiu os controles com o perfil vazio e sem enviar mudanças de rede. [Escopo, recuperação e evidências](network-administration.md)
