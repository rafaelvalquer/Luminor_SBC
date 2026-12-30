import { expect, test, type Page } from "@playwright/test";

const revision = { id: 12, description: "Perfil de referência", created_at: "2026-12-14T15:00:00Z",
  profile_sha256: "a".repeat(64), opensips_sha256: "b".repeat(64) };
const numberPolicy = { filter: { kind: "any", source: "original" }, manipulation: { kind: "keep", source: "original" } };
const profile = {
  listener: "192.168.60.20",
  trunks: [
    { id: "pbx", direction: "inbound", address: "192.168.60.10", port: 5060,
      digest: { username: "identidade-fixture-privada", secret_env: "LUMINOR_FIXTURE_ENV_REF" }, max_sessions: 20, max_caps: 10 },
    { id: "operadora", direction: "outbound", address: "192.168.60.30", port: 5060 },
  ],
  ip_groups: { filiais: { members: ["pbx"], max_sessions: 20 } },
  media_profiles: {
    pcma: { caller: "rtp", callee: "rtp", allowed_codecs: ["PCMA"], preferred_codecs: ["PCMA"] },
    sem_dtmf: { caller: "rtp", callee: "rtp", telephone_event: false },
    info_origem: { caller: "rtp", callee: "rtp", dtmf_info_leg: "caller" },
    info_destino: { caller: "rtp", callee: "rtp", dtmf_info_leg: "callee" },
    info_para_rtp: { caller: "rtp", callee: "rtp", sip_info_to_rtp: true },
    rtp_para_info: { caller: "rtp", callee: "rtp", rtp_to_sip_info: true },
  },
  routing_v2: { routes: [{ id: "principal", name: "Rota principal", description: "", enabled: true, priority: 100,
    period: {}, direction: "outbound", inbound: "pbx", target: { trunk: "operadora" }, media_profile: "pcma", a: numberPolicy, b: numberPolicy }] },
};

async function login(page: Page, role = "admin") {
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: { access_token: "config-fixture-token",
    expires_at: new Date(Date.now() + 120_000).toISOString(), user: { username: "noc", role } } }));
  await page.route("**/api/v1/config/versions", (route) => route.fulfill({ json: [revision] }));
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile, opensips_config: "artefato-fixture-privado" } }));
  await page.route("**/api/v1/network/interfaces", (route) => route.fulfill({ json: { interfaces: [{ index: 2, name: "ens5", mtu: 1500,
    flags: ["up"], addresses: [{ family: "ipv4", address: "192.168.60.20", prefix_length: 24 },
      { family: "ipv6", address: "fd00::2", prefix_length: 64 }] },
    { index: 3, name: "telefonia", mtu: 1500, flags: ["up"], addresses: [], vlan: { id: 40, parent: "ens5" } },
    { index: 4, name: "prioridade", mtu: 1500, flags: [], addresses: [], vlan: { id: 0 } },
  ] } }));
  await page.goto("/");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("dummy");
  await page.getByRole("button", { name: "Entrar" }).click();
}

test("inventário observado e configuração por revisão têm fontes distintas", async ({ page }) => {
  await login(page, "operator");
  await page.getByRole("link", { name: "Rede", exact: true }).click();
  const network = page.getByRole("table", { name: "Interfaces do Node Agent" });
  await expect(network).toContainText("fd00::2/64");
  await expect(network).toContainText("ens5");
  await expect(network.getByRole("row").filter({ hasText: "telefonia" })).toContainText("VLAN 40 sobre ens5");
  await expect(network.getByRole("row").filter({ hasText: "prioridade" })).toContainText("VLAN 0");
  await expect(network.getByRole("row").filter({ has: page.getByRole("cell", { name: "ens5", exact: true }) }))
    .not.toContainText("VLAN");
  await page.getByRole("link", { name: "Configuração SIP" }).click();
  const trunks = page.getByRole("table", { name: "Trunks da revisão" });
  await expect(trunks).toContainText("operadora");
  await page.getByLabel("Direção").selectOption("inbound");
  await expect(trunks).not.toContainText("operadora");
  await page.getByRole("button", { name: "pbx", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("Digest SHA-256");
  await expect(page.getByRole("dialog")).not.toContainText(/identidade-fixture-privada|LUMINOR_FIXTURE_ENV_REF|artefato-fixture-privado/);
  await expect(page.getByLabel("IPv4 privado ou FQDN", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Fechar" }).click();
  await page.getByRole("tab", { name: "SIP Listeners" }).click();
  await expect(page.getByRole("table", { name: "Listeners da revisão" })).toContainText("5060");
  await page.getByRole("tab", { name: "IP Groups" }).click();
  await expect(page.getByRole("table", { name: "Grupos IP da revisão" })).toContainText("filiais");
  await page.getByRole("tab", { name: "Perfis de mídia" }).click();
  const media = page.getByRole("table", { name: "Perfis de mídia da revisão" });
  await expect(media).toContainText("PCMA");
  for (const [name, label] of [
    ["pcma", "RFC 4733"],
    ["sem_dtmf", "DTMF desabilitado"],
    ["info_origem", "SIP INFO na origem · RFC 4733 no destino"],
    ["info_destino", "RFC 4733 na origem · SIP INFO no destino"],
    ["info_para_rtp", "SIP INFO → RFC 4733"],
    ["rtp_para_info", "RFC 4733 → SIP INFO"],
  ]) {
    const row = media.getByRole("row").filter({ has: page.getByRole("cell", { name, exact: true }) });
    await expect(row.getByRole("cell", { name: label, exact: true })).toBeVisible();
  }
});

test("edição de trunk valida IPv4, exige revisão e preserva o restante do perfil", async ({ page }) => {
  let drafts = 0;
  await login(page);
  await page.route("**/api/v1/config/drafts", (route) => {
    drafts++;
    const body = route.request().postDataJSON();
    expect(body.profile).toEqual({ ...profile, trunks: [{ ...profile.trunks[0], address: "192.168.60.11" }, profile.trunks[1]] });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "Configuração SIP" }).click();
  await page.getByRole("button", { name: "pbx", exact: true }).click();
  await page.getByLabel("IPv4 privado ou FQDN", { exact: true }).fill("203.0.113.8");
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(page.getByRole("alert")).toContainText("IPv4 privado");
  await page.getByLabel("IPv4 privado ou FQDN", { exact: true }).fill("192.168.60.11");
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  expect(drafts).toBe(0);
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByText("Rascunho #13 criado.")).toBeVisible();
  expect(drafts).toBe(1);
});

test("trunk FQDN revisa o IPv4 aprovado e bloqueia alteração compartilhada", async ({ page }) => {
  const shared = "operadora.example";
  const replacement = "nova.example";
  const current = {
    ...profile,
    trunks: [profile.trunks[0], { ...profile.trunks[1], address: shared }, {
      ...profile.trunks[1], id: "operadora-secundaria", address: shared,
    }],
    resolved_endpoints: { [shared]: "192.168.60.30" },
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  let drafts = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    drafts++;
    expect(route.request().postDataJSON().profile).toEqual({
      ...current,
      trunks: [current.trunks[0], { ...current.trunks[1], address: replacement }, current.trunks[2]],
      resolved_endpoints: { ...current.resolved_endpoints, [replacement]: "192.168.60.31" },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "Configuração SIP" }).click();
  await page.getByRole("button", { name: "operadora", exact: true }).click();
  const hostname = page.getByLabel("IPv4 privado ou FQDN", { exact: true });
  const approved = page.getByLabel("IPv4 privado aprovado", { exact: true });
  await expect(hostname).toHaveValue(shared);
  await expect(approved).toHaveValue("192.168.60.30");
  await approved.fill("192.168.60.99");
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(page.getByRole("alert")).toContainText("FQDN é usado por outros trunks");
  expect(drafts).toBe(0);

  await hostname.fill(replacement);
  await approved.fill("192.168.60.31");
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(page.getByText(`${replacement}:5060`)).toBeVisible();
  await expect(page.getByText("192.168.60.31", { exact: true })).toBeVisible();
  expect(drafts).toBe(0);
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByText("Rascunho #13 criado.")).toBeVisible();
  expect(drafts).toBe(1);
});

test("perfil nomeado mostra os binds e preserva o FQDN usado no grupo de origens", async ({ page }) => {
  const current = {
    ...profile,
    allow_public_sip_peers: true,
    sip_listeners: {
      acesso: { bind: profile.listener, port: 5062, transport: "udp", advertised_ip: "192.0.2.20", advertised_port: 6062 },
      operadora: { bind: "192.168.60.21", port: 5072, transport: "udp" },
    },
    network_groups: { regional: ["pbx.invalid", "198.51.100.32/28"] },
    trunks: [{ ...profile.trunks[0], address: "pbx.invalid", listener: "acesso", source_group: "regional" },
      { ...profile.trunks[1], listener: "operadora" }],
    resolved_endpoints: { "pbx.invalid": "192.0.2.10" },
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  let drafts = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    drafts++;
    expect(route.request().postDataJSON().profile).toEqual({
      ...current,
      trunks: [{ ...current.trunks[0], address: "203.0.113.10", source_group: "regional" }, current.trunks[1]],
      network_groups: { regional: [...current.network_groups.regional, "site.invalid"] },
      resolved_endpoints: { ...current.resolved_endpoints, "site.invalid": "203.0.113.14" },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "Configuração SIP" }).click();
  await page.getByRole("tab", { name: "SIP Listeners" }).click();
  const listeners = page.getByRole("table", { name: "Listeners da revisão" });
  await expect(listeners.getByRole("row", { name: /acesso/ })).toContainText("192.0.2.20:6062");
  await expect(listeners.getByRole("row", { name: /operadora/ })).toContainText("5072");
  await page.getByRole("tab", { name: "IP Groups" }).click();
  await expect(page.getByRole("table", { name: "Grupos de origens da revisão" })).toContainText("198.51.100.32/28");
  await page.getByRole("tab", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "pbx", exact: true }).click();
  await page.getByLabel("IPv4 ou FQDN", { exact: true }).fill("203.0.113.10");
  await expect(page.getByLabel("Grupo de origens adicional", { exact: true })).toHaveValue("regional");
  await page.getByLabel("Origens do grupo").fill([...current.network_groups.regional, "site.invalid=203.0.113.14"].join("\n"));
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(page.getByText("203.0.113.10:5060", { exact: true })).toBeVisible();
  expect(drafts).toBe(0);
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByText("Rascunho #13 criado.")).toBeVisible();
  expect(drafts).toBe(1);
});

test("Routing Manager reutilizado e diagrama derivado da revisão", async ({ page }) => {
  await login(page, "operator");
  await page.getByRole("link", { name: "Gerenciador de rotas" }).click();
  await expect(page.getByRole("heading", { name: "Revisão de origem" })).toBeVisible();
  await page.getByRole("tab", { name: "Diagrama da revisão" }).click();
  const diagram = page.getByRole("list", { name: "Estrutura configurada da rota" });
  await expect(diagram).toContainText("pbx");
  await expect(diagram).toContainText("operadora");
  await expect(page.getByText("Prioridade 100")).toBeVisible();
});

test("HMR usa a API de simulação e mantém valor sensível fora da prévia", async ({ page }) => {
  await login(page, "operator");
  const message = "INVITE sip:demo@example.invalid SIP/2.0\nAuthorization: Digest fixture-ref\n\n";
  await page.route("**/api/v1/routing/simulate-headers", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision_id: 12, inbound: "pbx", message });
    return route.fulfill({ json: { revision_id: 12, decision: { original: message, result: message, added: [], removed: [],
      changed: [{ header: "Authorization", before: ["fixture-ref"], after: ["fixture-ref"], rule: null }],
      profile_sha256: revision.profile_sha256, artifact_sha256: revision.opensips_sha256 } } });
  });
  await page.getByRole("link", { name: "Simulação e cabeçalhos" }).click();
  await page.getByLabel("Tipo de simulação").selectOption("invite");
  await page.getByLabel("Revisão", { exact: true }).fill("12");
  await page.getByLabel("Trunk de ingresso").fill("pbx");
  await page.getByLabel("Mensagem SIP", { exact: true }).fill(message);
  await page.getByRole("button", { name: "Simular" }).click();
  const preview = page.getByRole("region", { name: "Prévia HMR · Revisão #12" });
  await expect(preview).toContainText("Authorization: [oculto]");
  await expect(preview).not.toContainText("fixture-ref");
});

test("editor compartilhado projeta o diff antes de mostrar o artefato", async ({ page }) => {
  test.skip(process.env.VITE_ROUTING_V2_DEPLOY !== "1", "Revisão de publicação opt-in");
  await login(page);
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: {
    active: { id: 1, revision_id: 11, operation: "publish", status: "applied" }, latest: null,
  } }));
  await page.route("**/api/v1/config/versions/12/compare?base=11", (route) => route.fulfill({ json: {
    base: { ...revision, id: 11 }, target: revision, first_changed_line: 4, restart_required: true,
    removed: ["socket=udp:192.168.60.20:5060"], added: ['modparam("tls_mgm", "ca_list", "/fixture-private-ca.pem")'],
  } }));
  await page.getByRole("link", { name: "Gerenciador de rotas" }).click();
  await page.getByRole("button", { name: "Revisar publicação da revisão #12" }).click();
  await page.getByText("Diferenças do artefato a partir da linha 4").click();
  await expect(page.getByText("[linha sensível oculta]", { exact: true })).toBeVisible();
  await expect(page.getByText("fixture-private-ca.pem", { exact: false })).toHaveCount(0);
});
