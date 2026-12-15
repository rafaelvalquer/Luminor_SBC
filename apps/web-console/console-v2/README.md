# Luminor SBC Console 2.0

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

[Plano, status e matriz](../../../docs/development/console-v2/PROJECT_STATUS.md)
