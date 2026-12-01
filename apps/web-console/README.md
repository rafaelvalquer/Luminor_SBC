# Console Luminor SBC Alpha

Este console disponibiliza login com TOTP opcional, logout, diagnóstico das engines, sessões de mídia, inventário de rede, histórico de revisões e simulação de rotas. Os dados vêm da Management API e os códigos HTTP de autorização continuam sob controle da API. A sessão existe somente na memória da página. Recarregar o console exige novo login.

## Build e teste

Use Node.js 22.12 ou posterior com npm.

```bash
npm ci
npm run build
npx playwright install chromium
npm test
```

Os testes Playwright executam o build de produção em loopback e usam respostas controladas da API. Eles verificam login com OTP, ausência de sessão persistida no navegador, navegação, rede, simulação, logout, 401 e 403. Para usar um Chrome local, defina `PLAYWRIGHT_CHROME_EXECUTABLE` com o caminho do executável.

O build gera apenas arquivos estáticos em `dist/`. Entregue esse diretório à Management API pela opção `-web-root`. O servidor permanece em loopback e o console chama a API na mesma origem. O servidor Debian 13 usa os binários Go e os arquivos estáticos. Node.js e npm são dependências do build.

Para desenvolver, `npm run dev` inicia o Vite em loopback e encaminha `/api` para `127.0.0.1:8080`. Use apenas o ambiente de desenvolvimento com a API local. Os testes de contrato não substituem a validação com a API e os serviços reais.

React e Vite usam licença MIT. TypeScript e Playwright usam Apache-2.0. As versões resolvidas ficam em `package-lock.json`.
