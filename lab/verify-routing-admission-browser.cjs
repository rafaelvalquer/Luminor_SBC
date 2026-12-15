const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createRequire } = require("node:module");
const { resolve } = require("node:path");

const { chromium } = createRequire(resolve(__dirname, "../apps/web-console/package.json"))("playwright");
const path = "/api/v1/call-intelligence/routing-admissions";

function localInputTime(timestamp) {
  const date = new Date(timestamp);
  return new Date(timestamp - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

async function verify(port, password) {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROME_EXECUTABLE });
  try {
    const base = `http://127.0.0.1:${port}`;
    const page = await browser.newPage();
    page.setDefaultTimeout(12_000);
    assert.equal((await page.goto(base)).status(), 200);
    await page.getByLabel("Usuário", { exact: true }).fill("browser-admin");
    await page.getByLabel("Senha", { exact: true }).fill(password);
    const login = page.waitForResponse((response) => response.url() === base + "/api/v1/auth/login");
    await page.getByRole("button", { name: "Entrar", exact: true }).click();
    const authenticated = await login;
    assert.equal(authenticated.status(), 200);
    const { access_token: token } = await authenticated.json();
    assert.match(token, /^[A-Za-z0-9_-]{43}$/);
    await page.getByRole("button", { name: "Call Intelligence", exact: true }).click();
    const now = Date.now();
    await page.getByLabel("Início do período").fill(localInputTime(now - 10 * 60_000));
    await page.getByLabel("Fim do período").fill(localInputTime(now + 2 * 60_000));
    await page.getByLabel("Nó do período").fill("fixture-node");
    await page.getByRole("button", { name: "Pesquisar período" }).click();
    const admissions = page.waitForResponse((response) => new URL(response.url()).pathname === path);
    await page.getByRole("button", { name: "Consultar recusas do período" }).click();
    const response = await admissions;
    assert.equal(response.status(), 200);
    const report = await response.json();
    assert.equal(report.truncated, false);
    assert.equal(report.decisions.length, 6);
    const table = page.getByRole("table", { name: "Recusas de admissão no período" });
    await table.getByRole("columnheader", { name: "Resposta SIP local" }).waitFor();
    for (const cause of ["Quota atingida", "Reserva recusada · causa indeterminada", "Verificação de taxa recusada"]) {
      const rows = await table.getByRole("row").filter({ hasText: cause }).allTextContents();
      assert.equal(rows.length, 2);
      assert.ok(rows.every((row) => row.includes("503") && row.includes("fixture-node")));
    }
    const tokenHeaders = { Authorization: "Bearer " + token };
    assert.equal((await page.request.get(response.url(), { headers: tokenHeaders })).status(), 200);
    const logout = page.waitForResponse((reply) => reply.url() === base + "/api/v1/auth/logout");
    await page.getByRole("button", { name: "Sair", exact: true }).click();
    assert.equal((await logout).status(), 204);
    const revoked = await page.request.get(response.url(), { headers: tokenHeaders });
    assert.equal(revoked.status(), 401);
    console.log(JSON.stringify({ login: 200, admissions: 200, decisions: 6, logout: 204, revoked: 401 }));
  } finally {
    await browser.close();
  }
}

const port = process.argv[2];
const password = readFileSync(0, "utf8").trim();
assert.ok(/^\d{1,5}$/.test(port) && Number(port) >= 1024 && Number(port) <= 65535);
assert.ok(/^[0-9a-f]{48}$/.test(password));
verify(port, password).catch((error) => {
  // Playwright errors may contain actions involving the synthetic password.
  console.error(String(error).replaceAll(password, "[redacted]"));
  process.exitCode = 1;
});
