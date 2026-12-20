/* Exercise the pinned Console in a disposable headless browser. */
const { readFileSync } = require("node:fs");
const { chromium } = require("playwright");

async function main() {
  const { base, password, executablePath } = JSON.parse(readFileSync(0, "utf8"));
  const target = new URL(base);
  if (target.protocol !== "http:" || target.hostname !== "127.0.0.1" || !target.port) {
    throw new Error("A prova do Console exige o encaminhamento privado em loopback");
  }
  const browser = await chromium.launch({ executablePath, headless: true });
  try {
    const context = await browser.newContext({ timezoneId: "UTC", serviceWorkers: "block" });
    await context.route("**/*", (route) => {
      if (new URL(route.request().url()).origin === target.origin) {
        return route.continue();
      }
      return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(8000);
    await page.goto(target.origin);
    await page.getByLabel("Usuário").fill("lab-admin");
    await page.getByLabel("Senha").fill(password);
    await page.getByRole("button", { name: "Entrar", exact: true }).click();
    await page.getByRole("button", { name: "Call Intelligence", exact: true }).click();
    const time = Date.now();
    const inputDate = (offset) => new Date(time + offset).toISOString().slice(0, 16);
    await page.getByLabel("Início do período").fill(inputDate(-5 * 60_000));
    await page.getByLabel("Fim do período").fill(inputDate(20 * 60_000));
    await page.getByLabel("Nó do período").fill("fixture-node");
    process.stdout.write("BROWSER_READY\n");

    let count = 0;
    const samples = 5;
    for (let index = 0; index < samples; index++) {
      const responsePromise = page.waitForResponse((response) =>
        new URL(response.url()).pathname === "/api/v1/call-intelligence/calls" &&
        response.request().method() === "GET");
      const button = index === 0 ? "Pesquisar período" : "Atualizar";
      await page.getByRole("button", { name: button, exact: true }).click();
      const response = await responsePromise;
      if (response.status() !== 200) {
        throw new Error("A consulta da interface falhou");
      }
      const payload = await response.json();
      if (payload.calls.length) {
        const table = page.getByRole("table", { name: "Chamadas no período" });
        await table.waitFor({ state: "visible" });
        count = Math.max(count, (await table.getByRole("row").count()) - 1);
      }
      if (index + 1 < samples) {
        await new Promise((resolve) => setTimeout(resolve, 1800));
      }
    }

    const logoutPromise = page.waitForResponse((response) =>
      new URL(response.url()).pathname === "/api/v1/auth/logout" && response.request().method() === "POST");
    await page.getByRole("button", { name: "Sair", exact: true }).click();
    const logout = await logoutPromise;
    await page.getByRole("button", { name: "Entrar", exact: true }).waitFor({ state: "visible" });
    if (count === 0 || logout.status() !== 204) {
      throw new Error("O Console não comprovou dados renderizados e encerramento da sessão");
    }
    process.stdout.write("BROWSER_PROOF " + JSON.stringify({
      calls_rendered: count,
      http_status: 200,
      logout_status: logout.status(),
      samples,
    }) + "\n");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  process.stderr.write(`Falha na prova do Console (${error.name}).\n`);
  process.exitCode = 1;
});
