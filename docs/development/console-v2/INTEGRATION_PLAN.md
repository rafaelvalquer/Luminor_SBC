# Plano de integração do Console 2.0

## Compatibilidade verificada

O código foi desenvolvido a partir de `5d2efb193b502278b2d5cd307f29be90225a5dab`. A preparação C8 comparou a frente principal em `23607c93ea07e87cc304cb52302a78a7d91e04ad`, obtida de `origin/feature/luminor-sbc-v0.1`. Uma extração descartável desse commit recebeu o frontend isolado e os dois adaptadores opcionais de projeção de artefato. Os adaptadores preservam o valor padrão do Alpha. A cópia reteve os componentes recentes de diagnóstico de roteamento, incidentes, disponibilidade e saúde. A prova usou o fonte extraído sem alterar a base Git da branch exclusiva.

TypeScript, build estática e Playwright passaram na cópia, com 28 casos do Console 2.0 e 31 do Alpha. O caso Alpha que exige duas chamadas ficou reservado ao laboratório de telefonia. Tanto o candidato da branch exclusiva quanto o build da cópia passaram separadamente com a Management API, Node Agent, migrações e PostgreSQL 17.12. Os contêineres usaram rede desabilitada e nenhuma porta publicada. As validações cobriram HTML, MIME e CSP de assets, login, ACL, revogação, inventário IPv4/IPv6 e compilação de rascunhos com simulação legada e A/B.

A frente principal avançou para `678c8bce2b833f584f7d6ac390ab3dcd293d2fbf` durante a entrega. A comparação confirmou conteúdo idêntico de frontend e migrações em relação a `23607c9`. O pacote extraído e a build de compatibilidade passaram novamente com a API, Node Agent e compilador de trunks de `678c8bc`.

## Artefato e pré-requisitos

- A build estática usa o lockfile do Alpha, Node.js 22.12+ na compilação e `VITE_ROUTING_V2_DEPLOY` desabilitada. A execução serve somente o HTML e os assets. Node.js fica restrito ao build e às ferramentas de teste.
- A Management API serve o diretório pelo argumento `-web-root`. A UI usa `/api/v1` na mesma origem e URLs relativas para assets. Preserve a CSP, o acesso autenticado e os papéis existentes.
- O pacote `luminor-sbc-console-v2-candidato.tar.gz` tem 107.976 bytes e inclui `index.html`, `assets/` e `SHA256SUMS`. Todos os 15 arquivos estáticos foram conferidos após a extração. SHA-256 do pacote `719df87230a2d147087a60b1a1ce11cd06e10589f6d9af2f6bcc6cda9ae1e45b`. [Manifesto estático](evidence/candidate-SHA256SUMS)
- A visibilidade de cada área depende dos contratos e escopos da API. [Contratos e dependências](API_CONTRACTS.md)

## Ativação após decisão do responsável

1. Registre o commit e os hashes do Alpha em execução, o caminho atual de `-web-root` e a configuração usada para iniciar a Management API. Preserve o artefato atual em um diretório versionado disponível para retorno.
2. Compare o alvo aprovado com `678c8bc`. Se houver diferenças nos módulos compartilhados ou nos contratos, repita TypeScript, builds, regressões dos dois consoles e o ensaio com API real nesse alvo.
3. Extraia o candidato em diretório separado, valide o manifesto e confira HTML, JavaScript, CSS e CSP com a Management API em uma instância isolada. Confirme login, logout, ACL e a ausência dos controles de ativação. Use as contas e escopos do ambiente aprovado.
4. Faça a troca de `-web-root` para o novo diretório no mecanismo de inicialização autorizado. Verifique novamente HTML, assets, login, logout e leitura operacional. Registre a versão servida e o resultado da verificação.

## Retorno ao Alpha

Se a verificação após a troca falhar, restaure o valor anterior de `-web-root` e a configuração salva e reinicie a unidade administrativa pelo mecanismo aprovado. Confira o manifesto do Alpha e abra um novo contexto de navegador para validar HTML, assets e CSP, login, ACL, logout e uma consulta operacional. A troca do bundle mantém o esquema e as revisões da Management API. Preserve os logs da tentativa e o pacote candidato para diagnóstico.

Até a decisão de integração, as builds, os testes e a publicação permanecem na frente exclusiva.
