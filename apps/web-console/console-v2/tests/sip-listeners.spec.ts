import { expect, test, type Page } from "@playwright/test";

const primary = "192.168.60.20";
const other = "192.168.60.21";
const revision = { id: 12, description: "Listeners de teste", created_at: "2026-12-14T15:00:00Z",
  profile_sha256: "a".repeat(64), opensips_sha256: "b".repeat(64) };
const nextRevision = { ...revision, id: 13 };
const active = { id: 7, revision_id: 12, status: "applied", operation: "publish", requested_at: revision.created_at };
const candidate = { ...active, id: 8, revision_id: 13, previous_revision_id: 12 };
const legacy = {
  listener: primary,
  trunks: [
    { id: "pbx", direction: "inbound", address: "192.168.60.10", port: 5060, transport: "udp" },
    { id: "operadora", direction: "outbound", address: "192.168.60.30", port: 5060, transport: "udp" },
  ],
  routes: [{ inbound: "pbx", outbound: "operadora", number: "7000", media_profile: "plain" }],
  media_profiles: { plain: { caller: "rtp", callee: "rtp" } },
};
const profile = {
  ...legacy,
  trunks: legacy.trunks.map((trunk) => ({ ...trunk, listener: "local" })),
  sip_listeners: {
    local: { transport: "udp", bind: primary, port: 5060 },
    reserva: { transport: "tcp", bind: primary, port: 5060 },
  },
};

async function open(page: Page, { role = "admin", initial = profile as object } = {}) {
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: { access_token: "listeners-fixture",
    expires_at: new Date(Date.now() + 120_000).toISOString(), user: { username: "noc", role } } }));
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: { active, latest: null } }));
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: initial } }));
  await page.route("**/api/v1/network/interfaces", (route) => route.fulfill({ json: { interfaces: [
    { index: 2, name: "ens5", flags: ["up"], addresses: [{ family: "ipv4", address: primary, prefix_length: 24 }] },
    { index: 3, name: "ens6", flags: ["up"], addresses: [{ family: "ipv4", address: other, prefix_length: 24 }] },
  ] } }));
  await page.goto("/");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("dummy");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("button", { name: "Sair", exact: true })).toBeVisible();
  const mobileMenu = page.getByRole("button", { name: "Menu", exact: true });
  if (await mobileMenu.isVisible()) await mobileMenu.click();
  await page.getByRole("link", { name: "Listeners SIP", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Listeners SIP", exact: true })).toBeFocused();
  await expect(page.getByRole("table", { name: "Listeners SIP" })).toBeVisible();
}

test("listeners SIP criam UDP 5050 no mesmo IP, validam e publicam a revisão", async ({ page }, testInfo) => {
  await open(page);
  let drafts = 0;
  let deployed = false;
  const proposed = { ...profile, sip_listeners: { ...profile.sip_listeners,
    filial: { bind: primary, port: 5050, transport: "udp" } } };
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: deployed
    ? { active: candidate, latest: candidate } : { active, latest: null } }));
  await page.route("**/api/v1/config/versions/13", (route) => route.fulfill({ json: { ...nextRevision, profile: proposed } }));
  await page.route("**/api/v1/config/versions/13/compare?base=12", (route) =>
    route.fulfill({ json: { base: revision, target: nextRevision, removed: [], added: [], restart_required: true } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    drafts++;
    expect(route.request().postDataJSON().profile).toEqual(proposed);
    return route.fulfill({ status: 201, json: nextRevision });
  });
  await page.route("**/api/v1/config/validate", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision_id: 13 });
    return route.fulfill({ json: { id: 10, revision_id: 13, result: "approved" } });
  });
  await page.route("**/api/v1/config/publish", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision_id: 13, expected_active_deployment_id: 7, restart_authorized: true });
    deployed = true;
    return route.fulfill({ status: 202, json: { ...candidate, status: "pending" } });
  });
  const list = page.getByRole("table", { name: "Listeners SIP" });
  await expect(list.getByRole("row").filter({ hasText: "UDP" })).toContainText("ens5");
  await page.getByRole("button", { name: "Adicionar listener", exact: true }).focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Nome do listener").fill("filial");
  await dialog.getByLabel("Interface local").selectOption("ens5");
  await expect(dialog.getByLabel("Endereço IPv4 local").locator("option", { hasText: other })).toHaveCount(0);
  await dialog.getByLabel("Endereço IPv4 local").selectOption(primary);
  await dialog.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Já existe um listener deste transporte");
  expect(drafts).toBe(0);
  await dialog.getByLabel("Porta local de escuta SIP").fill("5050");
  await dialog.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(dialog.getByText(primary + ":5050 · UDP")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("listeners-sip-revisao.png") });
  expect(drafts).toBe(0);
  await dialog.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(dialog.getByText("Rascunho #13 criado.")).toBeVisible();
  await expect(list).not.toContainText("filial");
  await dialog.getByRole("button", { name: "Validar com a engine" }).click();
  const publish = dialog.getByRole("button", { name: "Publicar revisão #13" });
  await expect(publish).toBeDisabled();
  await dialog.getByLabel("Autorizar reinício da sinalização para esta operação").check();
  await publish.click();
  await expect(dialog.getByText("Revisão #13 aplicada.")).toBeVisible();
  await dialog.getByRole("button", { name: "Fechar" }).click();
  await expect(list.getByRole("row").filter({ hasText: "filial" })).toContainText("Sem vínculo");
  await page.screenshot({ path: testInfo.outputPath("listeners-sip-lista.png") });
  expect(drafts).toBe(1);
});

test("listeners SIP mostram a dependência compartilhada e preservam as outras NAPs", async ({ page }) => {
  await open(page);
  const local = { ...profile.sip_listeners.local, advertised_ip: "198.51.100.3", advertised_port: 6060 };
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({ ...profile, sip_listeners: { ...profile.sip_listeners, local } });
    return route.fulfill({ json: nextRevision, status: 201 });
  });
  await expect(page.getByRole("button", { name: "Excluir listener local", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Editar listener local" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/NAPs afetadas nesta revisão: operadora, pbx/)).toBeVisible();
  await expect(dialog.getByLabel("Transporte de sinalização")).toBeDisabled();
  await dialog.getByLabel("Interface local").selectOption("ens6");
  await dialog.getByLabel("Endereço IPv4 local").selectOption(other);
  await dialog.getByRole("button", { name: "Revisar alterações" }).click();
  // The TCP socket "reserva" still retains the profile's primary bind, so the edit can be reviewed.
  await expect(dialog.getByText(other + ":5060 · UDP")).toBeVisible();
  await dialog.getByRole("button", { name: "Voltar à edição" }).click();
  await expect(dialog.getByLabel("Endereço IPv4 local")).toHaveValue(other);
  await dialog.getByLabel("Interface local").selectOption("ens5");
  await dialog.getByLabel("Endereço IPv4 local").selectOption(primary);
  await dialog.getByLabel("Anunciar endereço e porta SIP").check();
  await dialog.getByLabel("Endereço SIP anunciado").fill(local.advertised_ip);
  await dialog.getByLabel("Porta SIP anunciada").fill(String(local.advertised_port));
  await dialog.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(dialog.getByText("198.51.100.3:6060")).toBeVisible();
  await dialog.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(dialog.getByText("Rascunho #13 criado.")).toBeVisible();
});

test("listeners SIP permitem remover só o socket sem vínculo", async ({ page }) => {
  await open(page);
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({ ...profile, sip_listeners: { local: profile.sip_listeners.local } });
    return route.fulfill({ json: nextRevision, status: 201 });
  });
  await page.getByRole("button", { name: "Excluir listener reserva" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Revisar alterações" }).click();
  await dialog.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(dialog.getByText("Rascunho #13 criado.")).toBeVisible();
});

test("listeners SIP mostram perfil legado sem oferecer mudanças ao operador", async ({ page }) => {
  await open(page, { initial: legacy, role: "operator" });
  const list = page.getByRole("table", { name: "Listeners SIP" });
  await expect(list).toContainText("Automático");
  await expect(list).toContainText(primary + ":5060 · UDP");
  await expect(page.getByRole("button", { name: "Adicionar listener" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Editar listener|Excluir listener/ })).toHaveCount(0);
});
