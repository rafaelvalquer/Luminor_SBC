# Integração da Alpha

As frentes partem de `9f2af514c472e5b5eaccc308113dd5e93435f233`. O Lead controla as branches de publicação, a fila exclusiva da Lightsail e o compilador compartilhado. Durante este lote, a Frente C ficou com o compilador OpenSIPS. Cada alteração dos especialistas partiu de uma worktree com responsabilidade por arquivos definida antes da execução.

| Frente | Responsável | Branch e commit local | Entrega e verificação | Dependência ou pendência |
| --- | --- | --- | --- | --- |
| A | `media-engineer` | `feature/p2-media-cac-completion`, `dbd3b40` | Ensaio NG e RTP em `lab/check-p2-codec-transitions.py`, repetido em contêiner e na Lightsail. Revisão `code-reviewer` | Reserva por conversão efetiva, CANCEL concorrente à criação B2B e rota SIP alternativa compatível |
| B | `network-engineer` | `feature/network-listeners-nat`, `026936e` | Inventário em `internal/network/` e `apps/node-agent/`, exercitado por socket local. Proxy HTTP e permissões validados com API e PostgreSQL reais. Revisões de código e segurança | Transações de rede, associação de listeners, VLAN, PBR, Media Interface e NAT Profile |
| C | `routing-engineer` | `feature/advanced-number-routing`, `3e8b0ee` | Seletores de numeração no compilador e regressão SIP isolada. Revisão `code-reviewer` confirmou precedência estática | Transformações em três estágios, Caller ID e demais campos SIP |
| D | `frontend-engineer` | `feature/web-management-console`, `8eb8221` | Console React e TypeScript em `apps/web-console/`, com build para entrega estática pela API. Revisão `security-reviewer` | Edição de trunks, configuração de rede, publicação e rollback pela interface |

## Contratos desta entrega

- O inventário de rede é uma observação do Node Agent. `GET /v1/network/interfaces` no socket Unix retorna `interfaces`, uma lista com `index`, `name`, `mtu`, `hardware_address`, `flags` e `addresses`. Cada endereço contém `family` (`ipv4` ou `ipv6`), `address` e `prefix_length`. A API expõe o mesmo formato em `GET /api/v1/network/interfaces` para admin e operator via `network:read`. Função administrativa e topologia desejada entrarão na revisão de configuração. O inventário preserva a configuração do host.
- O perfil JSON de trunks continua sendo a entrada do compilador e o conteúdo da revisão imutável. Os seletores de rota são opcionais, e a simulação usa o mesmo compilador da publicação. O resultado estático informa a política selecionada e os hashes da revisão. A admissão efetiva continua no OpenSIPS e RTPengine.
- O console usa a Management API na mesma origem. Login, status, sessões, interfaces, revisões e simulação usam os contratos existentes. O token fica na memória da sessão web. As decisões de RBAC são da API. O número retornado na listagem NG pode estar truncado pelo limite de listagem.
- As estruturas `VLANInterface`, `SIPListener`, `MediaInterface` e `NATProfile` ficam pendentes de um contrato operável pelo Node Agent e validado pelo compilador. O esquema de revisão segue rejeitando campos desconhecidos.
- `AdmissionPolicy` e `MediaPolicy` continuam representadas pelos limites e perfis já suportados no perfil JSON. A capacidade atual e o modo real de mídia exigem observação das engines. Um rascunho aprovado representa configuração disponível para publicação, e uma versão ativa depende da aplicação pelo executor.

## Integração administrativa local

Com Go 1.24.13 e PostgreSQL 17.12, os três binários de controle foram compilados e `lab/verify-alpha-control-plane.sh` passou em um contêiner com rede `none`. A suíte inicializa um banco descartável, aplica as migrações, cria um administrador e executa Node Agent e Management API reais. Ela confirmou a entrega do HTML e do JavaScript, acesso anônimo recusado, inventário real da loopback IPv4 e IPv6, API de status e revisões, 403 para o viewer no inventário e revogação do token no logout. O status da API mostrou as engines indisponíveis no contêiner administrativo.

Com Node.js 22.17.0, o build de produção gerou o `index.html` com SHA-256 `ed40dbf33a3b5f45b5bcae13962dd70d2a4efbcfb169c3a0803184c01861b8a9`. Três testes Playwright passaram no Chrome com fixtures, incluindo login com OTP, 401 e 403, inventário, histórico, simulação e logout. A suíte HTTP usa o mesmo build com o backend real. A conexão de um navegador ao conjunto de serviços instalado e a publicação pela interface continuam pendentes.

O diretório estático é entregue pelo processo Go, com API disponível somente em loopback. [Instalação da Management API e do console](../installation/management-api.md#distribuir-o-console-estático-da-alpha)

### Comparação no histórico

Na página **Revisões**, selecione a revisão base e a de destino entre as revisões da página atual. O console consulta `GET /api/v1/config/versions/{id}/compare?base={base}` com a permissão existente de leitura da configuração. A comparação mostra os hashes do perfil e do artefato para ambas, indica se a troca exige reinício da sinalização e apresenta as linhas removidas e adicionadas. Se o serviço estiver temporariamente indisponível, a mesma seleção pode ser consultada novamente. A comparação fica disponível também no build padrão do Alpha.

O Playwright passou 11 testes no build padrão e 27 no build com o Routing Manager e publicação opt-in. O controle do histórico conferiu a consulta `base=11` para o destino `#12`, a rejeição da seleção da mesma revisão, os hashes, o diff e a repetição após `503`. Os testes dos pacotes Go de configuração e da Management API passaram em contêiner offline.
