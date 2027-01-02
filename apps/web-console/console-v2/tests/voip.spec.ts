import { expect, test, type Page } from "@playwright/test";

const revision = { id: 12, description: "Laboratório VoIP", created_at: "2026-12-14T15:00:00Z",
  profile_sha256: "a".repeat(64), opensips_sha256: "b".repeat(64) };
const candidate = { ...revision, id: 13 };
const active = { id: 7, revision_id: 12, status: "applied", operation: "publish", requested_at: revision.created_at };
const profile = {
  listener: "192.168.60.20",
  trunks: [
    { id: "pbx", direction: "inbound", address: "192.168.60.10", port: 5060, transport: "udp" },
    { id: "operadora", direction: "outbound", address: "192.168.60.30", port: 5060, transport: "udp" },
  ],
  routes: [{ inbound: "pbx", outbound: "operadora", number: "7000", media_profile: "plain" }],
  media_profiles: {
    plain: { caller: "rtp", callee: "rtp" },
    alaw: { caller: "rtp", callee: "rtp", allowed_codecs: ["PCMA"], preferred_codecs: ["PCMA"] },
  },
};

async function open(page: Page, title: string, role = "admin", relayInventory?: unknown[], currentProfile = profile) {
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: { access_token: "voip-fixture",
    expires_at: new Date(Date.now() + 120_000).toISOString(), user: { username: "noc", role } } }));
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: { active, latest: null } }));
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: currentProfile } }));
  await page.route("**/api/v1/config/versions/13/compare?base=12", (route) =>
    route.fulfill({ json: { base: revision, target: candidate, removed: [], added: [], restart_required: true } }));
  if (relayInventory) {
    await page.route("**/api/v1/media/relays", (route) => route.fulfill({ json: relayInventory }));
  }
  await page.goto("/");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("dummy");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("button", { name: "Sair", exact: true })).toBeVisible();
  const mobileMenu = page.getByRole("button", { name: "Menu", exact: true });
  if (await mobileMenu.isVisible()) await mobileMenu.click();
  await page.getByRole("link", { name: title, exact: true }).click();
  await expect(page.getByRole("heading", { name: title, exact: true })).toBeFocused();
}

test("Configurações VoIP revisa modo global sem reescrever as rotas", async ({ page }, testInfo) => {
  await open(page, "Configurações VoIP");
  let saves = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    saves++;
    expect(route.request().postDataJSON().profile).toEqual({ ...profile, voip_mode: "pass_through" });
    return route.fulfill({ status: 201, json: candidate });
  });
  const mode = page.getByLabel("Modo de operação proposto");
  await expect(mode).toHaveValue("legacy");
  await mode.selectOption("pass_through");
  await page.getByRole("button", { name: "Revisar mudança" }).click();
  await expect(page.getByText("Política por rota (legado) → Pass-through")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("configuracoes-voip.png") });
  expect(saves).toBe(0);
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByRole("heading", { name: "Validação da revisão #13" })).toBeVisible();
  expect(saves).toBe(1);
});

test("Configurações VoIP distingue faixa observada de relay indisponível", async ({ page }) => {
  await open(page, "Configurações VoIP", "admin", [
    { role: "primary", observed: true, interfaces: [{ name: "internal", address: "192.168.60.20",
      port_pool: { min: 20000, max: 20999 } }] },
    { role: "standard", observed: false, interfaces: null },
  ]);
  const inventory = page.getByRole("table", { name: "Faixas RTP observadas" });
  await expect(inventory.getByRole("row", { name: /Relay primário/ })).toContainText("192.168.60.20 · 20000–20999");
  await expect(inventory.getByRole("row", { name: /Standard/ })).toContainText("Indisponível");
});

test("Transcoding sob demanda cria revisão com modo explícito e preserva os perfis", async ({ page }, testInfo) => {
  await open(page, "Configurações VoIP");
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({ ...profile, voip_mode: "transcoding" });
    return route.fulfill({ status: 201, json: candidate });
  });
  await page.getByLabel("Modo de operação proposto").selectOption("transcoding");
  await page.getByRole("button", { name: "Revisar mudança" }).click();
  await expect(page.getByText(/usa primeiro um codec comum ofertado/)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("transcoding-sob-demanda.png") });
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByRole("heading", { name: "Validação da revisão #13" })).toBeVisible();
});

const sharedProfile = {
  ...profile,
  trunks: [{ ...profile.trunks[0], voip_profile: "alaw" }, profile.trunks[1]],
};

test("Perfis VoIP impede que a edição invalide NAPs vinculadas", async ({ page }) => {
  await open(page, "Perfis VoIP", "admin", undefined, sharedProfile);
  let saves = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    saves++;
    expect(route.request().postDataJSON().profile).toEqual({
      ...sharedProfile, media_profiles: {
        ...sharedProfile.media_profiles, alaw: { ...sharedProfile.media_profiles.alaw, allowed_codecs: ["PCMA", "PCMU"] },
      },
    });
    return route.fulfill({ status: 201, json: candidate });
  });
  await page.getByRole("button", { name: "Editar alaw" }).click();
  await expect(page.getByText("NAPs vinculadas: pbx", { exact: true })).toBeVisible();

  const review = page.getByRole("button", { name: "Revisar perfil" });
  const allowed = page.getByLabel("Codecs permitidos");
  const preferred = page.getByLabel("Ordem de preferência");
  await allowed.clear();
  await preferred.clear();
  await review.click();
  await expect(page.getByRole("alert")).toContainText("As NAPs vinculadas exigem");
  await expect(page.getByRole("button", { name: "Criar rascunho" })).toHaveCount(0);

  await allowed.fill("PCMA, PCMU");
  await preferred.fill("PCMA");
  await review.click();
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByRole("heading", { name: "Validação da revisão #13" })).toBeVisible();
  expect(saves).toBe(1);
});

test("Perfis VoIP copia política sem alterar o perfil compartilhado", async ({ page }, testInfo) => {
  await open(page, "Perfis VoIP", "admin", undefined, sharedProfile);
  await expect(page.getByRole("table", { name: "Perfis VoIP" })).toContainText("1 rotas ou membros");
  await page.screenshot({ path: testInfo.outputPath("perfis-voip-lista.png") });
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({ ...sharedProfile, media_profiles: {
      ...profile.media_profiles, novo: { ...profile.media_profiles.alaw,
        allowed_codecs: ["PCMA", "PCMU"], preferred_codecs: ["PCMU"], callee: "sdes" },
    } });
    return route.fulfill({ status: 201, json: candidate });
  });
  await page.getByRole("button", { name: "Copiar alaw" }).click();
  await page.getByLabel("Nome do perfil").fill("novo");
  await page.getByLabel("Transporte RTP no destino").selectOption("sdes");
  await page.getByLabel("Codecs permitidos").fill("PCMA, PCMU");
  await page.getByLabel("Ordem de preferência").fill("PCMU");
  await page.getByRole("button", { name: "Revisar perfil" }).click();
  await page.screenshot({ path: testInfo.outputPath("perfis-voip-edicao.png") });
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByRole("heading", { name: "Validação da revisão #13" })).toBeVisible();
});

test("SIP Trunks associa perfil VoIP à NAP sem alterar o perfil da rota", async ({ page }, testInfo) => {
  await open(page, "SIP Trunks");
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...profile, trunks: [{ ...profile.trunks[0], voip_profile: "alaw" }, profile.trunks[1]],
    });
    return route.fulfill({ status: 201, json: candidate });
  });
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  await page.getByLabel("Perfil VoIP de entrada").selectOption("alaw");
  await expect(page.getByLabel("Perfil VoIP de entrada").locator("option[value=plain]")).toHaveCount(0);
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(page.locator("dd").getByText("alaw", { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("nap-perfil-voip.png"), fullPage: true });
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByRole("heading", { name: "Validação da revisão #13" })).toBeVisible();
});

test("NAP consulta interfaces observadas e referências aos perfis", async ({ page }) => {
  const linked = { ...profile, trunks: profile.trunks.map((trunk) => ({ ...trunk, voip_profile: "alaw" })) };
  await open(page, "SIP Trunks", "admin", [
    { role: "primary", observed: true, interfaces: [{ name: "internal", address: "192.168.60.20",
      port_pool: { min: 20000, max: 20999 } }] },
    { role: "standard", observed: false, interfaces: null },
  ], linked);
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const media = page.getByRole("region", { name: "Mídia", exact: true });
  const inventory = media.getByRole("table", { name: "Faixas RTP observadas" });
  await expect(inventory.getByRole("row", { name: /Relay primário/ })).toContainText("internal · 192.168.60.20 · 20000–20999");
  await expect(inventory.getByRole("row", { name: /Standard/ })).toContainText("Indisponível");
  const profiles = media.getByRole("table", { name: "Perfis de mídia da revisão" });
  await expect(profiles.getByRole("row", { name: /alaw/ })).toContainText("Compartilhado em 0 destinos de rota · 2 pernas de NAP");
  await expect(profiles.getByRole("row", { name: /plain/ })).toContainText("1 destino de rota · 0 pernas de NAP");
});

test("operador consulta perfis e modo VoIP sem editar", async ({ page }) => {
  await open(page, "Configurações VoIP", "operator");
  await expect(page.getByText("Política por rota (legado)", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Modo de operação proposto")).toHaveCount(0);
  await page.evaluate(() => { location.hash = "#/voip-profiles"; });
  await expect(page.getByRole("table", { name: "Perfis VoIP" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Adicionar perfil" })).toHaveCount(0);
});
