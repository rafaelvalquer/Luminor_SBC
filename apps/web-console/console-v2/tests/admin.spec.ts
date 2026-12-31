import { expect, test, type Page } from "@playwright/test";

async function login(page: Page, role = "admin") {
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: {
    access_token: "admin-fixture-token", expires_at: new Date(Date.now() + 120_000).toISOString(), user: { username: "noc", role },
  } }));
  await page.goto("/");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("fixture");
  await page.getByRole("button", { name: "Entrar" }).click();
}

test("assistente preserva o rascunho ao voltar e conclui a prévia sem publicar", async ({ page }) => {
  const posts: string[] = [];
  page.on("request", (request) => { if (request.method() === "POST") posts.push(new URL(request.url()).pathname); });
  await login(page);
  await page.route("**/api/v1/network/interfaces", (route) => route.fulfill({ json: { interfaces: [
    { index: 1, name: "ens5", addresses: [{ address: "192.168.50.20", prefix_length: 24 }] },
  ] } }));
  await page.getByRole("link", { name: "Configuração inicial" }).click();
  const next = page.getByRole("button", { name: "Continuar" });
  await next.click();
  await expect(page.getByLabel("Nome do ambiente")).toBeFocused();
  await page.getByLabel("Nome do ambiente").fill("Bancada");
  await next.click();
  await page.getByRole("button", { name: "Voltar" }).click();
  await expect(page.getByLabel("Nome do ambiente")).toHaveValue("Bancada");
  await next.click();
  await page.getByLabel("Identificador do nó").fill("sbc-lab");
  await next.click();
  await page.getByLabel("Equipe responsável").fill("Operação");
  await next.click();
  await expect(page.getByText("ens5 · 192.168.50.20/24")).toBeVisible();
  await next.click();
  await page.getByLabel("Endereço local do listener").fill("203.0.113.8");
  await next.click();
  await expect(page.getByLabel("Endereço local do listener")).toHaveAttribute("aria-invalid", "true");
  await page.getByLabel("Endereço local do listener").fill("192.168.50.20");
  await next.click();
  await page.getByLabel("Identificador de ingresso").fill("pbx");
  await page.getByLabel("IPv4 de origem").fill("192.168.50.10");
  await next.click();
  await page.getByLabel("Identificador de egresso").fill("operadora");
  await page.getByLabel("IPv4 de destino").fill("192.168.50.30");
  await next.click();
  await page.getByLabel("Nome do perfil de mídia").fill("pcma");
  await next.click();
  await page.getByLabel("Prefixo recebido").fill("55");
  await next.click();
  await page.getByLabel("Nome do grupo de roteamento").fill("principal");
  await next.click();
  await expect(page.getByText("Os campos do formulário foram verificados.", { exact: false })).toBeVisible();
  await next.click();
  await expect(page.getByRole("region", { name: "Revisão", exact: true })).toContainText("192.168.50.30");
  await next.click();
  await next.click();
  await page.getByRole("button", { name: "Concluir prévia" }).click();
  await expect(page.getByText("Revisão do rascunho concluída nesta sessão.")).toBeVisible();
  expect(posts).toEqual(["/api/v1/auth/login"]);
});

test("relatório pagina registros por UTC sem calcular um total do sistema", async ({ page }) => {
  await login(page, "operator");
  let paged = false;
  await page.route(/\/call-intelligence\/calls\?/, (route) => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("from")).toBe("2026-12-14T00:00:00.000Z");
    expect(params.get("to")).toBe("2026-12-15T00:00:00.000Z");
    if (params.get("after") === "opaque") paged = true;
    return route.fulfill({ json: { calls: [{ identity: { node: "lab", boot: "a".repeat(32), logical_call: "c".repeat(64) },
      search_started_us: 1797253200000000, overview: { state: "completed", final_sip_code: 200, billable_us: 2_000_000 } }], next: paged ? "" : "opaque" } });
  });
  await page.getByRole("link", { name: "Relatórios" }).click();
  await page.getByLabel("De", { exact: true }).fill("2026-12-14");
  await page.getByLabel("Até", { exact: true }).fill("2026-12-14");
  await page.getByRole("button", { name: "Consultar" }).click();
  await expect(page.getByRole("table", { name: "Registros de chamadas no período" })).toContainText("2 s");
  await expect(page.getByText("1 registro nesta página")).toBeVisible();
  await page.getByRole("button", { name: "Próxima" }).click();
  await expect(page.getByRole("button", { name: "Próxima" })).toBeDisabled();
  expect(paged).toBe(true);
  await expect(page.getByText("Página 2", { exact: true })).toBeVisible();
  await page.getByLabel("Nó", { exact: true }).fill("outro");
  await expect(page.getByText("Nó · Todos · SIP final · Todos")).toBeVisible();
  await page.getByRole("button", { name: "Consultar" }).click();
  await expect(page.getByText("Nó · outro · SIP final · Todos")).toBeVisible();
  await expect(page.getByText("Página 1", { exact: true })).toBeVisible();
});

test("administrador confirma criação de usuário com papel vindo da API", async ({ page }) => {
  await login(page);
  let created = false;
  const user = { id: 2, username: "operador.lab", role: "operator", enabled: true };
  await page.route("**/api/v1/roles", (route) => route.fulfill({ json: [
    { name: "viewer", permissions: ["system:read"] }, { name: "operator", permissions: ["system:read", "network:read"] },
  ] }));
  await page.route(/\/api\/v1\/users(?:\?|$)/, (route) => {
    if (route.request().method() === "POST") {
      expect(route.request().postDataJSON()).toEqual({ username: user.username, role: user.role, password: "fixture-password-2026" });
      created = true;
      return route.fulfill({ status: 201, json: user });
    }
    return route.fulfill({ json: { users: created ? [user] : [] } });
  });
  await page.getByRole("link", { name: "Usuários e permissões" }).click();
  await page.getByRole("button", { name: "Novo usuário" }).click();
  const dialog = page.getByRole("dialog", { name: "Criar usuário" });
  await dialog.getByLabel("Nome de usuário").fill(user.username);
  await dialog.getByLabel("Papel", { exact: true }).selectOption(user.role);
  await dialog.getByLabel("Senha inicial").fill("fixture-password-2026");
  await dialog.getByRole("button", { name: "Criar usuário" }).click();
  expect(created).toBe(false);
  await dialog.getByRole("checkbox").check();
  await dialog.getByRole("button", { name: "Criar usuário" }).click();
  await expect(page.getByRole("table", { name: "Usuários" })).toContainText(user.username);
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toContain("fixture-password");
});
