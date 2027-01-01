import { expect, test, type Page } from "@playwright/test";

const now = new Date("2026-12-14T19:00:00Z");
const timestamp = (offsetMs: number) => new Date(now.getTime() + offsetMs).toISOString();
const token = "dashboard-fixture-token";

function overview() {
  return {
    sampled_at: timestamp(0), window_start: timestamp(-3_600_000), interface: "ens3",
    points: [
      { at: timestamp(-3_600_001), active_calls: 9999 },
      { at: timestamp(-3_600_000), active_calls: 10, cpu_percent: 9 },
      { at: timestamp(-45_000), active_calls: 23, cpu_percent: 12 },
      { at: timestamp(-30_000), active_calls: 24 },
      { at: timestamp(-15_000), active_calls: 25, cpu_percent: 17, memory_percent: 48 },
      { at: timestamp(0), active_calls: 26, cpu_percent: 18.5, rx_mbps: 0, tx_mbps: 23.6 },
    ],
    disk: { mount: "/var/lib/luminor-observability", used_bytes: 95e9, total_bytes: 200e9 },
    health: [
      { id: "w2", label: "RTPengine W2", process: "running", probe: "failed", health: "unavailable" },
      { id: "standard", label: "RTPengine Standard", process: "running", probe: "responding", health: "healthy" },
    ],
    trunks: [
      { name: "Operadora A", status: "active", sessions: 0, asr: 98.5 },
      { name: "Operadora B", status: "disabled" },
    ],
  };
}

async function setup(page: Page, role = "admin") {
  await page.clock.install({ time: now });
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: {
    access_token: token, expires_at: timestamp(600_000), user: { username: "noc", role },
  } }));
  await page.route("**/api/v1/system/status", (route) => route.fulfill({ json: { healthy: true, units: [] } }));
  await page.route("**/api/v1/system/overview", (route) => route.fulfill({ json: overview() }));
}

async function login(page: Page) {
  await page.goto("/");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("fixture-password");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeVisible();
}

test("usa o histórico de uma hora da API, preserva lacunas e navega à configuração SIP", async ({ page }) => {
  await setup(page);
  await login(page);

  const main = page.getByRole("main");
  await expect(main.getByText("Última hora")).toBeVisible();
  await expect(main.getByText("Atualizado", { exact: true })).toBeVisible();
  await expect(main.getByText("Última coleta", { exact: false }).locator("time")).toHaveAttribute("datetime", timestamp(0));
  await expect(main.getByRole("region", { name: "Chamadas ativas" })).toContainText("26");
  await expect(main.getByRole("img", { name: /Chamadas ativas na última hora. 5 amostras, com interrupções na série indicadas por linhas tracejadas/ })).toBeVisible();
  await expect(main.getByRole("img", { name: /Uso de CPU na última hora. 4 amostras, com interrupções/ })).toBeVisible();
  await expect(main.getByRole("region", { name: "Uso de CPU" })).toContainText("18,5%");
  await expect(main.getByRole("region", { name: "Uso de memória" })).toContainText("—");
  await expect(main.getByRole("region", { name: "Tráfego de entrada" })).toContainText("0 Mbps");
  await expect(main.getByRole("region", { name: "Tráfego de entrada" })).toContainText("ens3");
  const disk = main.getByRole("region", { name: "Uso de disco" });
  await expect(disk).toContainText("95 / 200");
  await expect(disk.getByRole("progressbar")).toHaveAttribute("value", "47.5");

  const health = main.getByRole("table", { name: "Saúde operacional" });
  await expect(health.getByRole("row", { name: /RTPengine W2/ }).getByRole("cell"))
    .toHaveText(["RTPengine W2", "Em execução", "Sem resposta", "Indisponível"]);
  await expect(health.getByText("RC.2", { exact: false })).toHaveCount(0);
  const trunks = main.getByRole("table", { name: "SIP Trunks" });
  await expect(trunks.getByRole("row", { name: /Operadora A/ }).getByRole("cell")).toHaveText(["Operadora A", "Ativo", "0", "98,5%"]);
  await expect(trunks.getByRole("row", { name: /Operadora B/ }).getByRole("cell")).toHaveText(["Operadora B", "Desabilitado", "—", "—"]);
  await expect(main.getByRole("link", { name: /Ver todos os SIP Trunks/ })).toHaveAttribute("href", "#/configuration");
  await main.getByRole("link", { name: /Ver todos os SIP Trunks/ }).press("Enter");
  await expect(page.getByRole("heading", { name: "SIP Trunks", exact: true })).toBeFocused();
});

test("centraliza a coleta, atualiza pelo teclado e interrompe o polling ao sair", async ({ page }) => {
  await setup(page);
  let reads = 0;
  const legacyReads: string[] = [];
  page.on("request", (request) => {
    if (/\/api\/v1\/(media\/|system\/metrics|system\/health\/history|sip\/metrics)/.test(request.url())) legacyReads.push(request.url());
  });
  let complete = () => {};
  const holdResponse = new Promise<void>((resolve) => { complete = resolve; });
  await page.route("**/api/v1/system/overview", async (route) => {
    expect(route.request().headers().authorization).toBe(`Bearer ${token}`);
    if (++reads === 2) await holdResponse;
    await route.fulfill({ json: overview() });
  });

  await login(page);
  await expect(page.getByText("Atualizado", { exact: true })).toBeVisible();
  expect(reads).toBe(1);
  const update = page.getByRole("button", { name: "Atualizar" });
  await update.press("Enter");
  await expect(page.getByText("Atualizando…", { exact: true })).toBeVisible();
  await expect(update).toBeFocused();
  await expect(update).toBeDisabled();
  complete();
  await expect(update).toBeEnabled();
  await expect(page.getByText("Atualizado", { exact: true })).toBeVisible();
  expect(reads).toBe(2);
  await page.clock.fastForward(16_000);
  await expect.poll(() => reads).toBe(3);
  await page.getByRole("link", { name: "Ajuda", exact: true }).click();
  await page.clock.fastForward(45_000);
  expect(reads).toBe(3);
  expect(legacyReads).toEqual([]);
});

test("mostra falha com a última coleta e remove a série ao receber 403", async ({ page }) => {
  await setup(page, "viewer");
  let response = 200;
  let reads = 0;
  await page.route("**/api/v1/system/overview", (route) => {
    reads++;
    return route.fulfill({ status: response, json: response === 200 ? overview() : {} });
  });

  await login(page);
  const calls = page.getByRole("region", { name: "Chamadas ativas" });
  await expect(calls).toContainText("26");
  await expect(page.getByRole("link", { name: /Ver todos os SIP Trunks/ })).toHaveCount(0);
  response = 503;
  const update = page.getByRole("button", { name: "Atualizar" });
  await update.click();
  await expect(page.getByRole("alert")).toContainText("A última coleta continua visível");
  await expect(page.getByText("Desatualizado", { exact: true })).toBeVisible();
  await expect(calls).toContainText("26");
  response = 403;
  await update.click();
  await expect(page.getByRole("status").filter({ hasText: "Acesso restrito" }).first()).toBeVisible();
  await expect(calls).toHaveCount(0);
  await expect(page.getByRole("table", { name: "SIP Trunks" })).toHaveCount(0);
  const deniedReads = reads;
  await page.clock.fastForward(45_000);
  expect(reads).toBe(deniedReads);
});

test("exibe carregamento e encerra a sessão quando a API responde 401", async ({ page }) => {
  await setup(page);
  let complete = () => {};
  const holdResponse = new Promise<void>((resolve) => { complete = resolve; });
  await page.route("**/api/v1/system/overview", async (route) => {
    await holdResponse;
    await route.fulfill({ status: 401, json: {} });
  });
  await login(page);
  await expect(page.getByText("Carregando…", { exact: true })).toBeVisible();
  complete();
  await expect(page.getByRole("button", { name: "Entrar" })).toBeVisible();
});

test("recarrega a série no login seguinte e diferencia ausência de coleta de zero", async ({ page }) => {
  await setup(page);
  let available = true;
  await page.route("**/api/v1/system/overview", (route) => route.fulfill({ json: available ? overview() : {
    window_start: timestamp(-3_600_000), points: [], health: [], trunks: [],
  } }));

  await login(page);
  const series = page.getByRole("img", { name: /Chamadas ativas na última hora. 5 amostras/ });
  await expect(series).toBeVisible();
  await login(page);
  await expect(series).toBeVisible();
  available = false;
  await page.getByRole("button", { name: "Atualizar" }).click();
  await expect(page.getByText("Aguardando coleta", { exact: true })).toBeVisible();
  await expect(page.getByRole("img", { name: /Chamadas ativas na última hora. Sem amostras/ })).toBeVisible();
  await expect(page.getByRole("region", { name: "Chamadas ativas" })).toContainText("—");
});

test("estado operacional do cabeçalho acompanha nova amostra e perda da fonte", async ({ page }) => {
  await setup(page);
  let status: "ok" | "degraded" | "missing" = "ok";
  await page.route("**/api/v1/system/overview", (route) => status === "missing" ? route.fulfill({ status: 503, json: {} }) :
    route.fulfill({ json: { ...overview(), health: [
      { id: "opensips", label: "OpenSIPS", process: "running",
        probe: status === "ok" ? "responding" : "failed", health: status === "ok" ? "healthy" : "degraded" },
    ] } }));
  await login(page);
  const header = page.getByRole("banner");
  await expect(header.getByText("Operacional", { exact: true })).toBeVisible();
  status = "degraded";
  await page.clock.fastForward(16_000);
  await expect(header.getByText("Degradado", { exact: true })).toBeVisible();
  status = "missing";
  await page.clock.fastForward(16_000);
  await expect(header.getByText("Estado desconhecido", { exact: true })).toBeVisible();
});

for (const { width, theme, columns, tableColumns } of [
  { width: 1440, theme: "dark", columns: 3, tableColumns: 2 },
  { width: 390, theme: "light", columns: 1, tableColumns: 1 },
]) {
  test(`layout de ${width}px com tema ${theme}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 950 });
    await setup(page);
    await login(page);
    await page.getByRole("combobox", { name: "Tema" }).selectOption(theme);
    await expect(page.locator("#console-v2")).toHaveAttribute("data-theme", theme);
    const metrics = page.getByRole("region", { name: "Indicadores operacionais" });
    await expect(metrics.getByRole("region")).toHaveCount(6);
    await expect(metrics.getByRole("img")).toHaveCount(5);
    await expect(page.getByRole("table", { name: "Saúde operacional" })).toBeVisible();
    expect(await metrics.evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(" ").length)).toBe(columns);
    expect(await page.locator(".v2-overview-tables").evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(" ").length))
      .toBe(tableColumns);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    const tables = page.locator(".v2-overview-tables .v2-table-wrap");
    expect(await tables.evaluateAll((elements) => elements.every((element) => element.scrollWidth === element.clientWidth))).toBe(true);
  });
}
