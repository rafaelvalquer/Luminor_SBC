# Luminor SBC Console 2.0

[Guia de operação, integração, empacotamento e retorno ao Alpha](../../../docs/development/console-v2/operacao.md) · [Capturas com dados simulados](../../../docs/development/console-v2/CAPTURAS.md)

Execute na pasta `apps/web-console`, com Node.js 22.12+ e o lockfile do Alpha.

```sh
npm ci
npm exec -- vite --config console-v2/vite.config.js
npm exec -- tsc -p console-v2/tsconfig.json
npm exec -- vite build --config console-v2/vite.config.js
npm exec -- playwright test --config console-v2/playwright.config.ts
npm exec -- vite preview --config console-v2/vite.config.js
```

O desenvolvimento usa `127.0.0.1:4270`. A prévia estática usa `127.0.0.1:4280` e lê `console-v2/dist/`. O Vite do Console 2.0 mantém o isolamento de origem e não configura proxy para a Management API.

A galeria em `http://127.0.0.1:4270/design.html` serve de referência durante o desenvolvimento. O build estático inclui somente o entrypoint principal.

Para executar os testes simulados de rollback, use `VITE_ROUTING_V2_DEPLOY=1` no build **e** no Playwright. O build de entrega usa o valor padrão e mantém essa ação desativada. Nenhum executor é iniciado pelos testes de navegador.

O ensaio real com Management API, PostgreSQL e Chromium usa `tools/run-api-smoke.sh` em contêiner descartável com `--network none` e sem portas publicadas. Monte o compilador da revisão em `/opt/luminor/sbc/lib/opensips` em modo leitura, identifique o Chromium local em `PLAYWRIGHT_CHROME_EXECUTABLE` e passe os binários do baseline, o `dist` e as migrações como argumentos. O ensaio verifica ativos estáticos, CSP, login, inventário, rascunhos compilados, simulações, ACL e revogação com um banco descartável.

O script `node console-v2/tools/measure.cjs <dist-alpha> <dist-console-v2> <saída>` usa dois servidores temporários em loopback, Chrome e dados sintéticos. Passe `PLAYWRIGHT_CHROME_EXECUTABLE` para escolher o navegador. O JSON identifica os artefatos, amostras e medianas.

[Plano, status e matriz](../../../docs/development/console-v2/PROJECT_STATUS.md)
