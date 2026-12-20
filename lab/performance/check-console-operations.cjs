/* Exercise the pinned Console in a disposable headless browser. */
const { readFileSync } = require("node:fs");
const { performance } = require("node:perf_hooks");

function periodicSampleTargets(workloadSeconds) {
  if (workloadSeconds === undefined) {
    return [];
  }
  if (!Number.isInteger(workloadSeconds) || workloadSeconds < 10 || workloadSeconds > 1800) {
    throw new Error("A duração do benchmark deve ser um inteiro de 10 a 1800 segundos");
  }
  if (workloadSeconds <= 300) {
    return [];
  }
  const last = (workloadSeconds - 60) * 1000;
  const targets = [];
  for (let elapsed = 60_000; elapsed < last; elapsed += 60_000) {
    targets.push(elapsed);
  }
  targets.push(last);
  return targets;
}

async function main() {
  const { base, password, executablePath, workloadSeconds } = JSON.parse(readFileSync(0, "utf8"));
  const periodicTargets = periodicSampleTargets(workloadSeconds);
  const longWindow = periodicTargets.length > 0;
  const { chromium } = require("playwright");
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
    // The datetime-local fields use whole minutes; round the horizon up.
    const forwardMs = Math.ceil(Math.max(20 * 60, (workloadSeconds ?? 0) + 5 * 60) / 60) * 60_000;
    const from = inputDate(-5 * 60_000);
    const to = inputDate(forwardMs);
    await page.getByLabel("Início do período").fill(from);
    await page.getByLabel("Fim do período").fill(to);
    await page.getByLabel("Nó do período").fill("fixture-node");
    const readyAt = performance.now();
    process.stdout.write("BROWSER_READY\n");

    let count = 0;
    const sampleElapsedMs = [];
    const searchWindowSeconds = (forwardMs + 5 * 60_000) / 1000;
    async function sample() {
      const responsePromise = page.waitForResponse((response) =>
        new URL(response.url()).pathname === "/api/v1/call-intelligence/calls" &&
        response.request().method() === "GET");
      const button = sampleElapsedMs.length === 0 ? "Pesquisar período" : "Atualizar";
      await page.getByRole("button", { name: button, exact: true }).click();
      const response = await responsePromise;
      if (response.status() !== 200) {
        throw new Error("A consulta da interface falhou");
      }
      if (longWindow) {
        const query = new URL(response.url()).searchParams;
        if (Date.parse(query.get("from")) !== Date.parse(from + ":00Z") ||
            Date.parse(query.get("to")) !== Date.parse(to + ":00Z") ||
            query.get("node") !== "fixture-node") {
          throw new Error("A consulta da interface perdeu o período integral do benchmark");
        }
      }
      const payload = await response.json();
      if (payload.calls.length) {
        const table = page.getByRole("table", { name: "Chamadas no período" });
        await table.waitFor({ state: "visible" });
        count = Math.max(count, (await table.getByRole("row").count()) - 1);
      }
      if (longWindow && sampleElapsedMs.length >= 5 && !payload.calls.length) {
        throw new Error("A consulta periódica não retornou chamadas durante a carga");
      }
      sampleElapsedMs.push(Math.floor(performance.now() - readyAt));
    }

    for (let index = 0; index < 5; index++) {
      await sample();
      if (index < 4) {
        await new Promise((resolve) => setTimeout(resolve, 1800));
      }
    }
    for (const targetMs of periodicTargets) {
      let remainingMs;
      while ((remainingMs = targetMs - (performance.now() - readyAt)) > 0) {
        await new Promise((resolve) => setTimeout(resolve, Math.ceil(remainingMs)));
      }
      await sample();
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
      samples: sampleElapsedMs.length,
      ...(longWindow ? {
        workload_seconds: workloadSeconds,
        search_window_seconds: searchWindowSeconds,
        sample_elapsed_ms: sampleElapsedMs,
      } : {}),
    }) + "\n");
  } finally {
    await browser.close();
  }
}

if (require.main === module) {
  main().catch((error) => {
    process.stderr.write(`Falha na prova do Console (${error.name}).\n`);
    process.exitCode = 1;
  });
}

module.exports = { periodicSampleTargets };
