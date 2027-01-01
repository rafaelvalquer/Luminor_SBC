import { expect, test, type Page, type Route } from "@playwright/test";

const revision = { id: 12, description: "SIP de laboratório", created_at: "2026-12-14T15:00:00Z" };
const profile = {
  listener: "192.168.50.20",
  trunks: [
    { id: "origem", address: "192.168.50.30", port: 5060, direction: "inbound" },
    { id: "operadora", address: "192.168.50.40", port: 5060, direction: "outbound" },
    { id: "filial", address: "192.168.50.41", port: 5060, direction: "inbound" },
    { id: "filial-out", address: "192.168.50.41", port: 5060, direction: "outbound" },
    { id: "operadora-tcp", address: "192.168.50.42", port: 5060, direction: "outbound", transport: "tcp" },
  ],
  trunk_pairs: { filial: { ingress: "filial", egress: "filial-out" } },
};
const registration = {
  available: true, configured: true, user: "1000", auth_user: "conta-1000", expiry: 120,
};

async function openSIPTrunks(page: Page, role: "admin" | "operator" = "admin") {
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: {
    access_token: "registration-fixture", expires_at: new Date(Date.now() + 120_000).toISOString(),
    user: { username: "lab", role },
  } }));
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: {
    active: { id: 7, revision_id: revision.id, status: "applied" }, latest: null,
  } }));
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile } }));
  await page.goto("/");
  await page.getByLabel("Usuário").fill("lab");
  await page.getByLabel("Senha", { exact: true }).fill("fixture");
  await page.getByRole("button", { name: "Entrar" }).click();
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
}

test("cadastro bidirecional coleta credenciais e envia somente após aplicar a publicação", async ({ page }) => {
  await openSIPTrunks(page);
  const target = { ...revision, id: 13 };
  const before = { id: 7, revision_id: revision.id, status: "applied" };
  const after = { id: 8, revision_id: target.id, operation: "publish" };
  const password = "register-fixture-123";
  let publication: "idle" | "pending" | "applied" = "idle";
  let writes = 0;
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: {
    active: publication === "applied" ? { ...after, status: "applied" } : before,
    latest: publication === "idle" ? null : { ...after, status: publication },
  } }));
  await page.route("**/api/v1/config/drafts", async (route) => {
    const draft = route.request().postDataJSON();
    expect(JSON.stringify(draft)).not.toContain(password);
    expect(JSON.stringify(draft)).not.toContain("autorizacao-novo");
    expect(draft.profile.trunk_pairs.novo.egress).toBe("novo-out");
    await page.route("**/api/v1/config/versions/13", (read) => read.fulfill({ json: { ...target, profile: draft.profile } }));
    await route.fulfill({ status: 201, json: target });
  });
  await page.route("**/api/v1/config/versions/13/compare?base=12", (route) => route.fulfill({ json: {
    base: revision, target, removed: [], added: [], restart_required: true,
  } }));
  await page.route("**/api/v1/config/validate", (route) => route.fulfill({ json: { id: 1, revision_id: target.id, result: "approved" } }));
  await page.route("**/api/v1/config/publish", (route) => {
    publication = "pending";
    return route.fulfill({ status: 202, json: { ...after, status: "pending" } });
  });
  await page.route("**/api/v1/sip/trunks/*/registration", (route) => {
    const req = route.request();
    expect(new URL(req.url()).pathname).toBe("/api/v1/sip/trunks/novo-out/registration");
    if (req.method() === "PUT") {
      expect(publication).toBe("applied");
      expect(req.postDataJSON()).toEqual({
        user: "novo", auth_user: "autorizacao-novo", password, expiry: 90, expected_active_deployment_id: 8,
      });
      writes++;
    }
    return route.fulfill({ json: { ...registration, status: "registered" } });
  });
  await page.getByRole("button", { name: "Adicionar SIP Trunk", exact: true }).click();
  const editor = page.getByRole("region", { name: "Adicionar SIP Trunk", exact: true });
  const direction = editor.getByLabel("Direção");
  const section = editor.getByRole("region", { name: "Registro", exact: true });
  const sipOptions = editor.getByRole("region", { name: "Opções SIP", exact: true });
  const limits = editor.getByRole("region", { name: "Limites e timeouts", exact: true });
  await expect(section.getByLabel("Enviar registro")).toBeVisible();
  await expect(sipOptions).toHaveCount(0);
  await expect(limits).toHaveCount(0);
  await direction.selectOption("inbound");
  await expect(section).toHaveCount(0);
  await expect(sipOptions).toBeVisible();
  await expect(limits).toBeVisible();
  await direction.selectOption("bidirectional");
  await expect(sipOptions).toBeVisible();
  await expect(limits).toBeVisible();
  await editor.getByLabel("Nome", { exact: true }).fill("novo");
  await editor.getByLabel("Domínio", { exact: true }).fill("192.168.50.63");
  await section.getByLabel("Enviar registro").check();
  await section.getByLabel("Usuário", { exact: true }).fill("novo");
  await section.getByLabel("Usuário de autorização").fill("autorizacao-novo");
  await section.getByLabel("Senha", { exact: true }).fill(password);
  await section.getByLabel("Expiração em segundos").fill("90");
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.getByText("Enviar após aplicar a revisão.")).toBeVisible();
  await expect(editor.getByText(password, { exact: true })).toHaveCount(0);
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await editor.getByRole("button", { name: "Validar com a engine" }).click();
  await editor.getByLabel("Autorizar reinício da sinalização para esta operação").check();
  await editor.getByRole("button", { name: "Publicar revisão #13" }).click();
  await expect.poll(() => publication).toBe("pending");
  expect(writes).toBe(0);
  publication = "applied";
  await expect(editor.getByText("Credenciais enviadas.", { exact: false })).toBeVisible();
  await expect(section.getByRole("status")).toHaveText("Registrado");
  expect(writes).toBe(1);
  const browserStorage = await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]));
  expect(browserStorage).not.toContain(password);
});

test("admin salva alteração do REGISTER sem enviar senha vazia e observa confirmação real", async ({ page }) => {
  await openSIPTrunks(page);
  let writes = 0;
  let readsSinceWrite = 0;
  await page.route("**/api/v1/sip/trunks/operadora/registration", (route) => {
    if (route.request().method() === "PUT") {
      writes++;
      expect(route.request().postDataJSON()).toEqual({ user: "1000", auth_user: "autorizacao-nova", expiry: 120 });
      return route.fulfill({ status: 204 });
    }
    const status = writes === 0 || ++readsSinceWrite > 1 ? "registered" : "pending";
    return route.fulfill({ json: { ...registration, auth_user: writes ? "autorizacao-nova" : registration.auth_user,
      status, password: "ignorar-resposta-impropria" } });
  });
  await page.getByRole("button", { name: "Registro SIP de operadora", exact: true }).click();
  const modal = page.getByRole("dialog", { name: "Registro SIP de operadora" });
  await expect(modal.getByText("Registrado", { exact: true })).toBeVisible();
  await expect(modal.getByText("ignorar-resposta-impropria")).toHaveCount(0);
  await modal.getByRole("button", { name: "Editar registro SIP" }).click();
  const password = modal.getByLabel("Senha", { exact: true });
  await expect(password).toHaveAttribute("type", "password");
  await expect(password).toHaveValue("");
  await expect(password).toHaveAttribute("autocomplete", "new-password");
  await expect(modal.getByLabel("Usuário", { exact: true })).toHaveAttribute("readonly", "");
  await modal.getByLabel("Usuário de autorização").fill("autorizacao-nova");
  await modal.getByRole("button", { name: "Aplicar registro SIP" }).click();
  await expect(modal.getByText("Aguardando confirmação do registrador")).toBeVisible();
  await expect(modal.getByText("Registrado", { exact: true })).toBeVisible({ timeout: 8000 });
  expect(writes).toBe(1);
});

test("trunk bidirecional usa o ID de saída, permite cancelamento e protege a senha nova", async ({ page }) => {
  await openSIPTrunks(page);
  const requests: string[] = [];
  let writes = 0;
  await page.route("**/api/v1/sip/trunks/*/registration", (route) => {
    const req = route.request();
    requests.push(new URL(req.url()).pathname);
    if (req.method() === "PUT") {
      writes++;
      expect(req.postDataJSON()).toEqual({ user: "2000", auth_user: "conta-2000", password: "fixture-!123", expiry: 60 });
      return route.fulfill({ json: { ...registration, status: "pending", password: "fixture-!123" } });
    }
    return route.fulfill({ json: writes ? { ...registration, status: "auth_failed" }
      : { available: true, configured: false, status: "not_configured" } });
  });
  await page.getByRole("button", { name: "Registro SIP de filial", exact: true }).click();
  const modal = page.getByRole("dialog", { name: "Registro SIP de filial" });
  await modal.getByRole("button", { name: "Configurar registro SIP" }).click();
  const password = modal.getByLabel("Senha", { exact: true });
  await password.fill("senha-descartada");
  await modal.getByRole("button", { name: "Cancelar" }).click();
  expect(writes).toBe(0);
  await modal.getByRole("button", { name: "Configurar registro SIP" }).click();
  await expect(password).toHaveValue("");
  await modal.getByLabel("Usuário", { exact: true }).fill("2000");
  await modal.getByLabel("Usuário de autorização").fill("conta-2000");
  await modal.getByLabel("Expiração em segundos").fill("60");
  await password.fill("fixture-!123");
  await modal.getByRole("button", { name: "Aplicar registro SIP" }).click();
  await expect(modal.getByText("Credenciais recusadas")).toBeVisible();
  await expect(modal.getByText("fixture-!123")).toHaveCount(0);
  expect(writes).toBe(1);
  expect(new Set(requests)).toEqual(new Set(["/api/v1/sip/trunks/filial-out/registration"]));
});

test("resposta de gravação incerta consulta novamente o OpenSIPS sem repetir a escrita", async ({ page }) => {
  await openSIPTrunks(page);
  const requests: string[] = [];
  let writes = 0;
  await page.route("**/api/v1/sip/trunks/operadora/registration", (route) => {
    const method = route.request().method();
    requests.push(method);
    if (method === "PUT") {
      writes++;
      return route.fulfill({ status: 504, json: {} });
    }
    return route.fulfill({ json: {
      ...registration, auth_user: writes ? "nova-conta" : registration.auth_user, status: "registered",
    } });
  });
  await page.getByRole("button", { name: "Registro SIP de operadora", exact: true }).click();
  const modal = page.getByRole("dialog", { name: "Registro SIP de operadora" });
  await modal.getByRole("button", { name: "Editar registro SIP" }).click();
  await modal.getByLabel("Usuário de autorização").fill("nova-conta");
  await modal.getByRole("button", { name: "Aplicar registro SIP" }).click();
  await expect(modal.getByText("A resposta da aplicação não foi confirmada.", { exact: false })).toBeVisible();
  await expect(modal.getByText("nova-conta", { exact: true })).toBeVisible();
  await expect(modal.getByLabel("Senha", { exact: true })).toHaveCount(0);
  expect(requests[0]).toBe("GET");
  expect(requests.slice(requests.indexOf("PUT") + 1)).toContain("GET");
  expect(writes).toBe(1);
});

test("registro indisponível tem motivo e operador consulta sem editar", async ({ page, context }) => {
  const reads: string[] = [];
  await openSIPTrunks(page, "operator");
  const register = (route: Route) => {
    reads.push(route.request().method());
    return route.fulfill({ json: { ...registration, status: "registered" } });
  };
  await page.route("**/api/v1/sip/trunks/operadora/registration", register);
  await page.getByRole("button", { name: "Registro SIP de operadora", exact: true }).click();
  const modal = page.getByRole("dialog", { name: "Registro SIP de operadora" });
  await expect(modal.getByText("Registrado", { exact: true })).toBeVisible();
  await expect(modal.getByRole("button", { name: "Editar registro SIP" })).toHaveCount(0);
  await expect(modal.getByLabel("Senha", { exact: true })).toHaveCount(0);
  expect(reads).toEqual(["GET"]);

  const other = await context.newPage();
  await openSIPTrunks(other);
  await other.route("**/api/v1/sip/trunks/operadora/registration", (route) => route.fulfill({ json: {
    available: false, configured: false, status: "unavailable", reason: "not_provisioned",
  } }));
  await expect(other.getByRole("button", { name: "Registro SIP de origem", exact: true })).toHaveCount(0);
  await expect(other.getByRole("button", { name: "Registro SIP de operadora-tcp", exact: true })).toHaveCount(0);
  await other.getByRole("button", { name: "Editar operadora", exact: true }).click();
  const editor = other.getByRole("region", { name: "Editar operadora", exact: true });
  await expect(editor.getByText("O serviço de registro SIP ainda não foi provisionado neste SBC.")).toBeVisible();
  await expect(editor.getByRole("button", { name: "Configurar registro SIP" })).toHaveCount(0);
});


test("admin desabilita o envio mantendo a conta e a senha existentes", async ({ page }) => {
  await openSIPTrunks(page);
  let enabled = true;
  let writes = 0;
  await page.route("**/api/v1/sip/trunks/operadora/registration", (route) => {
    if (route.request().method() === "PUT") {
      expect(route.request().postDataJSON()).toMatchObject({ enabled: false });
      expect(route.request().postDataJSON()).not.toHaveProperty("password");
      enabled = false;
      writes++;
    }
    return route.fulfill({ json: { ...registration, enabled, status: enabled ? "registered" : "disabled" } });
  });
  await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar operadora", exact: true });
  await editor.getByRole("button", { name: "Editar registro SIP" }).click();
  await expect(editor.getByLabel("Enviar registro")).toBeChecked();
  await editor.getByLabel("Enviar registro").uncheck();
  await editor.getByRole("button", { name: "Aplicar registro SIP" }).click();
  const section = editor.getByRole("region", { name: "Registro", exact: true });
  await expect(section.getByRole("status")).toHaveText("Desabilitado");
  expect(writes).toBe(1);
});
