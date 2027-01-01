import { expect, test, type Page } from "@playwright/test";

const testToken = "console-v2-fixture-token";

async function enter(page: Page, options: {
  role?: string; otp?: string; loginStatus?: number; systemStatus?: number; expiresAt?: string;
} = {}) {
  const { role = "admin", otp, loginStatus = 200, systemStatus = 200,
    expiresAt = new Date(Date.now() + 60_000).toISOString() } = options;
  await page.route("**/api/v1/auth/login", (route) => {
    expect(route.request().postDataJSON()).toEqual({ username: "admin", password: "fixture-password", ...(otp ? { otp } : {}) });
    return route.fulfill({ status: loginStatus, json: loginStatus === 200 ? {
      access_token: testToken, expires_at: expiresAt, user: { username: "admin", role },
    } : {} });
  });
  await page.route("**/api/v1/system/overview", (route) => {
    expect(route.request().headers().authorization).toBe(`Bearer ${testToken}`);
    return route.fulfill({ status: systemStatus, json: systemStatus === 200 ? {
      window_start: new Date(Date.now() - 3_600_000).toISOString(), points: [], trunks: [],
      health: [{ id: "opensips", label: "OpenSIPS", process: "running", probe: "responding", health: "healthy" }],
    } : {} });
  });
  await page.goto("/");
  await page.getByLabel("Usuário").fill("admin");
  await page.getByLabel("Senha", { exact: true }).fill("fixture-password");
  if (otp) await page.getByLabel("Código TOTP").fill(otp);
  await page.getByRole("button", { name: "Entrar" }).click();
}

test("login com TOTP e logout revogam o acesso sem gravar credenciais", async ({ page }) => {
  let logoutCalls = 0;
  await page.route("**/api/v1/auth/logout", (route) => {
    expect(route.request().headers().authorization).toBe(`Bearer ${testToken}`);
    expect(route.request().method()).toBe("POST");
    logoutCalls++;
    return route.fulfill({ status: 204 });
  });
  await enter(page, { otp: "123456", expiresAt: new Date(Date.now() + 60_000).toISOString() });
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "OpenSIPS" })).toBeVisible();
  const storage = await page.evaluate(async () => ({
    local: Object.entries(localStorage), session: Object.entries(sessionStorage), databases: await indexedDB.databases(),
  }));
  expect(storage).toEqual({ local: [], session: [], databases: [] });
  expect(await page.context().cookies()).toEqual([]);
  await page.getByRole("button", { name: "Sair" }).click();
  await expect(page.getByText("Sessão encerrada.")).toBeVisible();
  expect(logoutCalls).toBe(1);
});

test("login inválido conserva o usuário e limpa credenciais", async ({ page }) => {
  await enter(page, { otp: "123456", loginStatus: 401 });
  await expect(page.getByRole("alert")).toContainText("Credenciais inválidas");
  await expect(page.getByLabel("Usuário")).toHaveValue("admin");
  await expect(page.getByLabel("Senha", { exact: true })).toHaveValue("");
  await expect(page.getByLabel("Código TOTP")).toHaveValue("");
});

test("primeiro acesso troca a senha antes de montar o painel", async ({ page }) => {
  const expiresAt = new Date(Date.now() + 60_000).toISOString();
  const replacementToken = "console-v2-replacement-token";
  let systemRequests = 0;
  await page.route("**/api/v1/auth/login", (route) => {
    expect(route.request().postDataJSON()).toEqual({ username: "admin", password: "luminor" });
    return route.fulfill({ json: {
      access_token: testToken, expires_at: expiresAt, user: { username: "admin", role: "admin" },
      password_change_required: true,
    } });
  });
  await page.route("**/api/v1/auth/initial-password", (route) => {
    expect(route.request().headers().authorization).toBe(`Bearer ${testToken}`);
    expect(route.request().postDataJSON()).toEqual({ password: "Frase longa de teste" });
    return route.fulfill({ json: {
      access_token: replacementToken, expires_at: expiresAt, user: { username: "admin", role: "admin" },
    } });
  });
  await page.route("**/api/v1/system/overview", (route) => {
    systemRequests++;
    expect(route.request().headers().authorization).toBe(`Bearer ${replacementToken}`);
    return route.fulfill({ json: { window_start: new Date(Date.now() - 3_600_000).toISOString(), points: [], health: [], trunks: [] } });
  });
  await page.goto("/#/users");
  await page.getByLabel("Usuário").fill("admin");
  await page.getByLabel("Senha", { exact: true }).fill("luminor");
  await expect(page.locator('[name="activation_code"]')).toHaveCount(0);
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("heading", { name: "Troque a senha inicial" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Console administrativo" })).toHaveCount(0);
  expect(systemRequests).toBe(0);
  await page.getByLabel("Nova senha", { exact: true }).fill("Frase longa de teste");
  await page.getByLabel("Confirme a nova senha").fill("Confirmação diferente");
  await page.getByRole("button", { name: "Alterar senha" }).click();
  await expect(page.getByRole("alert")).toContainText("As senhas informadas precisam ser iguais");
  await page.getByLabel("Confirme a nova senha").fill("Frase longa de teste");
  await page.getByRole("button", { name: "Alterar senha" }).click();
  await expect(page.getByRole("navigation", { name: "Console administrativo" })).toBeVisible();
  await page.getByRole("link", { name: "Visão geral", exact: true }).click();
  await expect.poll(() => systemRequests).toBe(1);
  expect(await page.evaluate(() => Object.entries(sessionStorage))).toEqual([]);
});

test("401 protegido encerra a sessão e 403 mantém o acesso ao shell", async ({ page }) => {
  await enter(page, { systemStatus: 401 });
  await expect(page.getByText("Sua sessão expirou. Entre novamente.")).toBeVisible();
  await page.unrouteAll();
  await enter(page, { role: "viewer", systemStatus: 403, expiresAt: new Date(Date.now() + 60_000).toISOString() });
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeVisible();
  await expect(page.getByText("Consulta", { exact: true })).toBeVisible();
  await expect(page.getByText("Seu papel não tem permissão", { exact: false })).toBeVisible();
});

test("expiração por prazo e recarga retornam ao login", async ({ page }) => {
  const now = new Date("2026-12-14T18:00:00Z");
  await page.clock.install({ time: now });
  await enter(page, { expiresAt: new Date(now.getTime() + 60_000).toISOString() });
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeVisible();
  await page.clock.fastForward(61_000);
  await expect(page.getByText("Sua sessão expirou. Entre novamente.")).toBeVisible();
  await page.unrouteAll();
  await enter(page, { expiresAt: new Date(now.getTime() + 180_000).toISOString() });
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Acessar o console" })).toBeVisible();
});

test("menu recolhível, navegação por teclado e dimensões de operador", async ({ page }) => {
  await enter(page, { expiresAt: new Date(Date.now() + 60_000).toISOString() });
  const nav = page.getByRole("navigation", { name: "Console administrativo" });
  await page.getByRole("button", { name: "Recolher menu" }).click();
  await expect(page.getByRole("button", { name: "Expandir menu" })).toHaveAttribute("aria-expanded", "false");
  await nav.getByRole("link", { name: "Ajuda" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Ajuda" })).toBeFocused();
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeFocused();
  for (const width of [1366, 1920, 2560, 820, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  }
  await expect(nav).toBeHidden();
  await page.getByRole("button", { name: "Menu", exact: true }).click();
  await nav.getByRole("link", { name: "Ajuda" }).click();
  await expect(nav).toBeHidden();
  await page.getByRole("button", { name: "Menu", exact: true }).click();
  await nav.getByRole("link", { name: "Ajuda" }).focus();
  await page.keyboard.press("Enter");
  await expect(nav).toBeHidden();
  await expect(page.getByRole("heading", { name: "Ajuda" })).toBeFocused();
});

test("falha em um módulo lazy mantém o shell, a navegação e o logout", async ({ page }) => {
  await page.route(/\/assets\/network-[\w-]+\.js$/, (route) => route.abort());
  await page.route("**/api/v1/auth/logout", (route) => route.fulfill({ status: 204 }));
  await enter(page);
  await page.getByRole("link", { name: "Rede", exact: true }).click();
  await expect(page.getByRole("region", { name: "Página indisponível" })).toBeVisible();
  await page.getByRole("link", { name: "Ajuda", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Ajuda", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sair", exact: true }).click();
  await expect(page.getByText("Sessão encerrada.")).toBeVisible();
});


test("busca do menu respeita o papel e devolve o foco pelo teclado", async ({ page }) => {
  await enter(page, { role: "viewer" });
  await page.getByRole("heading", { name: "Visão geral" }).waitFor();
  await page.keyboard.press("Control+k");
  const search = page.getByRole("searchbox", { name: "Buscar no menu" });
  await expect(search).toBeFocused();
  await search.fill("pcap");
  await expect(page.getByText("Nenhuma tela encontrada")).toBeVisible();
  await search.fill("preferencias");
  await search.press("Enter");
  await expect(page.getByRole("heading", { name: "Preferências" })).toBeFocused();
  await page.setViewportSize({ width: 360, height: 800 });
  const menu = page.getByRole("button", { name: "Menu", exact: true });
  await menu.click();
  await expect(search).toBeFocused();
  await search.press("Escape");
  await expect(menu).toBeFocused();
  await page.evaluate(() => { location.hash = "#/users"; });
  await expect(page.getByText("Seu papel não permite abrir a página solicitada.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Investigar chamada" })).toHaveCount(0);
});
