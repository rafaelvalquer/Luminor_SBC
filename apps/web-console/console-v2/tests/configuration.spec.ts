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
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: {
    active: { id: 7, revision_id: 12, status: "applied", operation: "publish", requested_at: revision.created_at }, latest: null,
  } }));
  await page.route("**/api/v1/config/versions", (route) => route.fulfill({ json: [revision] }));
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile, opensips_config: "artefato-fixture-privado" } }));
  await page.route("**/api/v1/network/configuration", (route) => route.fulfill({ json: {
    inventory: { routes: [], interfaces: [{ index: 2, name: "ens5", mtu: 1500, kind: "physical",
      flags: ["up"], addresses: [{ family: "ipv4", address: "192.168.60.20", prefix_length: 24 },
        { family: "ipv6", address: "fd00::2", prefix_length: 64 }] },
      { index: 3, name: "telefonia", mtu: 1500, flags: ["up"], addresses: [], vlan: { id: 40, parent: "ens5" } },
      { index: 4, name: "prioridade", mtu: 1500, flags: [], addresses: [], vlan: { id: 0 } },
    ] }, writable: false, revision: "r0", configuration: { interfaces: [], routes: [] },
  } }));
  await page.goto("/");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("dummy");
  await page.getByRole("button", { name: "Entrar" }).click();
}

test("inventário observado e configuração por revisão têm fontes distintas", async ({ page }) => {
  await login(page, "operator");
  await page.getByRole("link", { name: "Rede", exact: true }).click();
  const network = page.getByRole("table", { name: "Interfaces de rede" });
  await expect(network).toContainText("fd00::2/64");
  await expect(network).toContainText("ens5");
  await expect(network.getByRole("row").filter({ hasText: "telefonia" })).toContainText("VLAN 40 sobre ens5");
  await expect(network.getByRole("row").filter({ hasText: "prioridade" })).toContainText("VLAN 0");
  await expect(network.getByRole("row").filter({ has: page.getByRole("cell", { name: /ens5.*Ethernet/ }) }))
    .not.toContainText("VLAN");
  await expect(page.getByLabel("Pesquisar interface")).toHaveCount(0);
  await page.getByRole("link", { name: "Abrir SIP Trunks", exact: true }).click();
  const trunks = page.getByRole("table", { name: "SIP Trunks" });
  await expect(trunks).toContainText("operadora");
  await page.getByLabel("Direção").selectOption("inbound");
  await expect(trunks).not.toContainText("operadora");
  await expect(page.getByText("1 de 2 trunks na revisão.")).toBeVisible();
  await page.getByLabel("Pesquisar trunk").fill("192.168.60.10");
  await page.getByRole("button", { name: "pbx", exact: true }).press("Enter");
  await expect(page.getByRole("dialog")).toContainText("Digest SHA-256");
  await expect(page.getByRole("table", { name: "Mídia por rota e tentativa" }).getByRole("cell", { name: "pcma", exact: true })).toBeVisible();
  await expect(page.getByRole("dialog")).not.toContainText(/identidade-fixture-privada|LUMINOR_FIXTURE_ENV_REF|artefato-fixture-privado/);
  await expect(page.getByRole("button", { name: "Editar", exact: true })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "SIP Listeners" })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "IP Groups" })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "Perfis de mídia" })).toHaveCount(0);
  await expect(page.getByRole("table", { name: "Listeners compatíveis" })).toContainText("5060");
  await expect(page.getByRole("table", { name: "Grupos IP de admissão" })).toContainText("filiais");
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
  await expect(media).toContainText("Padrão do compilador (Standard)");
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
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  await expect(page.getByLabel("Encaminhar HOLD iniciado pela perna de entrada")).toBeChecked();
  await expect(page.getByLabel("Encaminhar HOLD iniciado pela perna de saída")).toHaveCount(0);
  await expect(page.getByLabel("Solicitar RTCP mux na saída")).toHaveCount(0);
  await page.getByLabel("Domínio", { exact: true }).fill("203.0.113.8");
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(page.getByRole("alert")).toContainText("IPv4 privado");
  await expect(page.getByText("Inventário RTP indisponível.")).toBeVisible();
  await page.getByLabel("Domínio", { exact: true }).fill("192.168.60.11");
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  expect(drafts).toBe(0);
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByText(/Rascunho #13 criado/)).toBeVisible();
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
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
  const hostname = page.getByLabel("Domínio", { exact: true });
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
  await expect(page.getByText(/Rascunho #13 criado/)).toBeVisible();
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
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  await expect(page).toHaveURL(/#\/configuration\/trunks\/edit\/pbx$/);
  const listeners = page.getByRole("table", { name: "Listeners compatíveis" });
  await expect(listeners.getByRole("row", { name: /acesso/ })).toContainText("192.0.2.20:6062");
  await expect(listeners.getByRole("row", { name: /operadora/ })).toContainText("5072");
  await expect(page.getByText(/regional · .*198.51.100.32\/28/)).toBeVisible();
  await page.getByLabel("Domínio", { exact: true }).fill("203.0.113.10");
  await expect(page.getByLabel("Grupo de origens adicional", { exact: true })).toHaveValue("regional");
  await page.getByLabel("Origens do grupo").fill([...current.network_groups.regional, "site.invalid=203.0.113.14"].join("\n"));
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(page.getByText("203.0.113.10:5060", { exact: true })).toBeVisible();
  expect(drafts).toBe(0);
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByText(/Rascunho #13 criado/)).toBeVisible();
  expect(drafts).toBe(1);
});

test("Routing Manager reutilizado e catálogo com prioridades, fallback e rotas legadas", async ({ page }, testInfo) => {
  await login(page, "operator");
  const mainRoute = profile.routing_v2.routes[0];
  const catalog = {
    ...profile,
    routes: [{ inbound: "pbx-legado", prefix: "5500", outbound: "operadora", number_profile: "legado" }],
    route_groups: { emergencia: { strategy: "priority", currency: "BRL",
      members: [{ trunk: "operadora", priority: 1, cost_micros_per_minute: 0 }],
      failover: { retries: 1, responses: [503] } } },
    routing_v2: { routes: [mainRoute, { ...mainRoute, id: "contingencia", name: "Contingência", priority: 150,
      target: { group: "emergencia" }, a: { ...mainRoute.a, filter: { kind: "prefix", source: "normalized", value: "55" } } }] },
  };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: catalog } }));
  await page.getByRole("link", { name: "Gerenciador de rotas" }).click();
  await expect(page.getByRole("heading", { name: "Rotas cadastradas" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Revisão de origem" })).toHaveCount(0);
  await page.getByRole("tab", { name: "Editor e simulação V2" }).press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Catálogo da revisão" })).toBeFocused();
  const diagram = page.getByRole("list", { name: "Estrutura configurada da rota" });
  await expect(diagram).toContainText("pbx");
  await expect(diagram).toContainText("operadora");
  await expect(page.getByText("Prioridade 100")).toBeVisible();
  await expect(page.getByRole("table", { name: "Rotas legadas da revisão" })).toContainText("5500");
  await page.getByRole("button", { name: "Contingência", exact: true }).press("Enter");
  await expect(diagram).toContainText("Sobre o número normalizado · Prefixo: 55");
  await expect(page.getByText("Herdado do grupo · 1 retentativa(s) · respostas SIP 503")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("gerenciador-de-rotas.png") });
  await page.getByLabel("Pesquisar rota").fill("pbx-legado");
  await expect(page.getByText("1 de 3 rotas na revisão.")).toBeVisible();
  await expect(diagram).toHaveCount(0);
});

test("simulação legada usa decisão da API e separa recusa de autorização", async ({ page }) => {
  let allowed = true;
  await login(page, "operator");
  await page.route("**/api/v1/routing/simulate", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision_id: 12, inbound: "pbx", number: "55-11-7000" });
    if (!allowed) return route.fulfill({ status: 403, json: {} });
    return route.fulfill({ json: { revision_id: 12, decision: {
      original_number: "55-11-7000", ingress_normalization: { remove_characters: "-", number: "55117000" },
      normalized_number: "90117000", selected: {
        outbound: "operadora", uri: "sip:90117000@192.168.60.30:5060", media_profile: "pcma", number_profile: "regional",
        effective_voip: { allowed_codecs: ["PCMA"], preferred_codecs: ["PCMA"], transcode_to: null },
        manipulation: { replace_prefix: { from: "55", to: "90" }, applied: true },
        group: { id: "principal", alternatives: ["reserva"],
          failover: { retries: 1, responses: [503], trunks: ["reserva"] } },
      }, discarded: [{ outbound: "descartado", reason: "lower_precedence" }],
    } } });
  });
  await page.getByRole("link", { name: "Simulação e cabeçalhos" }).click();
  await page.getByLabel("Revisão", { exact: true }).fill("12");
  await page.getByLabel("Trunk de ingresso").fill("pbx");
  await page.getByLabel("Número recebido").fill("55-11-7000");
  await page.getByRole("button", { name: "Simular" }).press("Enter");
  const decision = page.getByRole("region", { name: "Decisão simulada · Revisão #12" });
  await expect(decision.getByText("Destino selecionado: operadora")).toBeVisible();
  await expect(decision.getByText("55117000", { exact: true })).toBeVisible();
  await expect(decision.getByText("PCMA", { exact: true })).toBeVisible();
  await expect(decision.getByText("90117000", { exact: true })).toBeVisible();
  await expect(decision.getByText("55 → 90", { exact: true })).toBeVisible();
  await expect(decision.getByRole("heading", { name: "Retentativas previstas" })).toBeVisible();
  await expect(decision.getByRole("table", { name: "Rotas descartadas" })).toContainText("Menor precedência");
  allowed = false;
  await page.getByRole("button", { name: "Simular" }).press("Enter");
  await expect(page.getByRole("alert")).toContainText("Seu papel não tem permissão");
  await expect(decision).toHaveCount(0);
});

test("gerenciador restaura Fácil e publica somente o rascunho visível", async ({ page }) => {
  await login(page);
  const original = { ...profile.routing_v2.routes[0], period: { starts_at: "2026-12-01T00:00:00Z" },
    direction: "inbound", failover: { mode: "disabled" } };
  const current = { ...profile, routing_v2: { routes: [original] }, egress_number_policies: { operadora: { a: { mode: "inherit" } } } };
  let drafts = 0;
  let published = false;
  const expected = { ...current, routing_v2: { routes: [{
    ...original, priority: 0, b: { ...original.b, filter: { kind: "prefix", value: "55", source: "original" } },
  }] } };
  const next = { ...revision, id: 13 };
  const oldDeployment = { id: 7, revision_id: 12, status: "applied", operation: "publish" };
  const nextDeployment = { id: 8, revision_id: 13, status: "applied", operation: "publish", previous_revision_id: 12 };
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: {
    active: published ? nextDeployment : oldDeployment, latest: published ? nextDeployment : null,
  } }));
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/config/versions/13", (route) => route.fulfill({ json: { ...next, profile: expected } }));
  await page.route("**/api/v1/config/versions/13/compare?base=12", (route) => route.fulfill({ json: {
    base: revision, target: next, restart_required: true, removed: [], added: [],
  } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    drafts++;
    const body = route.request().postDataJSON();
    expect(body.routing_base_revision_id).toBe(12);
    expect(body.profile).toEqual(expected);
    return route.fulfill({ status: 201, json: next });
  });
  await page.route("**/api/v1/config/validate", (route) => route.fulfill({ json: { id: 21, revision_id: 13, result: "approved" } }));
  await page.route("**/api/v1/config/publish", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision_id: 13, restart_authorized: true, expected_active_deployment_id: 7 });
    published = true;
    return route.fulfill({ status: 202, json: { ...nextDeployment, status: "pending" } });
  });
  await page.getByRole("link", { name: "Gerenciador de rotas" }).click();
  const edit = page.getByRole("button", { name: "Editar Rota principal" });
  await expect(page.getByRole("heading", { name: "Gerenciador de rotas" })).toBeVisible();
  const search = page.getByLabel("Buscar rotas");
  await search.fill("inexistente");
  await expect(page.getByText("Nenhuma rota corresponde à busca.")).toBeVisible();
  await search.fill("operadora");
  await expect(edit).toBeVisible();
  if (process.env.ROUTING_SCREENSHOTS) await page.screenshot({ path: process.env.ROUTING_SCREENSHOTS + "/rotas.png" });
  await edit.press("Enter");
  const mode = page.getByLabel("Modo de numeração");
  const b = page.getByRole("group", { name: "Número B", exact: true });
  for (const label of ["Direção comercial", "Início do funcionamento", "Fim do funcionamento"]) {
    await expect(page.getByLabel(label)).toHaveCount(0);
  }
  await expect(page.getByRole("heading", { name: "Política de egresso de local_lab" })).toHaveCount(0);
  await page.getByLabel("Prioridade", { exact: true }).fill("100");
  await page.getByLabel("Prioridade", { exact: true }).fill("101");
  await page.getByRole("button", { name: "Salvar no rascunho" }).click();
  await expect(mode).toBeVisible();
  await page.getByLabel("Prioridade", { exact: true }).fill("0");
  await b.getByLabel("Tipo de filtro").selectOption("prefix");
  await b.getByLabel("Prefixo do filtro").fill("55");
  if (process.env.ROUTING_SCREENSHOTS) await page.screenshot({ path: process.env.ROUTING_SCREENSHOTS + "/facil.png", fullPage: true });
  await mode.selectOption("regex");
  await expect(page.getByLabel("Tipo de filtro")).toHaveCount(0);
  await expect(page.getByLabel("Tipo de manipulação")).toHaveCount(0);
  await expect(b.getByLabel("Expressão de correspondência")).toHaveValue("^55.*$");
  await mode.selectOption("easy");
  await expect(b.getByLabel("Prefixo do filtro")).toHaveValue("55");
  await mode.selectOption("regex");
  await b.getByLabel("Expressão de correspondência").fill("^99[0-9]{2}$");
  await page.getByRole("group", { name: "Alterar número de B" }).getByLabel("Expressão de substituição").fill("/^(99)([0-9]{2})$/55$2/");
  if (process.env.ROUTING_SCREENSHOTS) await page.screenshot({ path: process.env.ROUTING_SCREENSHOTS + "/expressao-regular.png", fullPage: true });
  await mode.selectOption("easy");
  await expect(page.getByText(/Os valores anteriores do modo Fácil foram restaurados/)).toBeVisible();
  await expect(b.getByLabel("Prefixo do filtro")).toHaveValue("55");
  await mode.selectOption("regex");
  await expect(b.getByLabel("Expressão de correspondência")).toHaveValue("^99[0-9]{2}$");
  await mode.selectOption("easy");
  await page.getByRole("button", { name: "Salvar no rascunho" }).click();
  expect(drafts).toBe(0);
  await page.getByRole("button", { name: "Compilar e criar rascunho" }).click();
  await expect(page.getByText(/Rascunho #13 salvo e compilado/)).toBeVisible();
  await page.getByRole("link", { name: "Simulação e cabeçalhos" }).click();
  await page.getByRole("link", { name: "Gerenciador de rotas" }).click();
  await page.getByRole("button", { name: "Retomar rascunho #13" }).click();
  await page.getByRole("button", { name: "Validar com a engine" }).click();
  await expect(page.getByText("Validação aprovada.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Publicar revisão #13" })).toBeDisabled();
  await page.getByLabel("Autorizar reinício da sinalização para esta operação").check();
  await page.getByRole("button", { name: "Publicar revisão #13" }).click();
  await expect(page.getByText("Revisão aplicada.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Carregar rotas atuais" }).click();
  await expect(page.getByRole("row", { name: /Rota principal/ }).getByRole("cell", { name: "0", exact: true })).toBeVisible();
  expect(drafts).toBe(1);
});

test("rota histórica com ERE restaura o original ao cancelar e permite salvar ERE", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  const original = { ...profile.routing_v2.routes[0], b: {
    filter: { kind: "regex", pattern: "^7[0-9]+$", source: "original" },
    manipulation: { kind: "regex", expression: "/^(7)([0-9]+)$/9$2/", source: "original" },
  } };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: {
    ...revision, profile: { ...profile, routing_v2: { routes: [original] } },
  } }));
  let draft = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    draft++;
    const b = route.request().postDataJSON().profile.routing_v2.routes[0].b;
    expect(b).toEqual({ ...original.b, filter: { ...original.b.filter, pattern: "^8[0-9]+$" } });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("button", { name: "Menu", exact: true }).click();
  await page.getByRole("link", { name: "Gerenciador de rotas" }).click();
  const edit = page.getByRole("button", { name: "Editar Rota principal" });
  await edit.click();
  const mode = page.getByLabel("Modo de numeração");
  const b = page.getByRole("group", { name: "Número B", exact: true });
  await expect(mode).toHaveValue("regex");
  await mode.selectOption("easy");
  await expect(b.getByLabel("Tipo de filtro")).toHaveValue("any");
  await expect(page.getByText(/Os campos que usavam expressão regular/)).toBeVisible();
  await page.getByRole("button", { name: "Cancelar edição" }).click();
  await expect(edit).toBeFocused();
  await edit.press("Enter");
  await expect(mode).toHaveValue("regex");
  await expect(b.getByLabel("Expressão de correspondência")).toHaveValue("^7[0-9]+$");
  await b.getByLabel("Expressão de correspondência").fill("^8[0-9]+$");
  await page.getByRole("button", { name: "Salvar no rascunho" }).click();
  await page.getByRole("button", { name: "Compilar e criar rascunho" }).click();
  await expect(page.getByText(/Rascunho #13 salvo e compilado/)).toBeVisible();
  expect(draft).toBe(1);
});

test("adição parte da lista vazia e reabre a regra que o compilador recusa", async ({ page }) => {
  await login(page);
  const empty = { ...profile, routing_v2: { routes: [] } };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: empty } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    const added = route.request().postDataJSON().profile.routing_v2.routes[0];
    expect(added).toEqual({
      id: "saida-regional", name: "Saída regional", description: "", enabled: false, priority: 99,
      direction: "outbound", period: {}, inbound: "pbx", target: { trunk: "operadora" }, media_profile: "pcma",
      a: numberPolicy, b: { ...numberPolicy, filter: { source: "original", kind: "regex", pattern: "[0-9]+" } },
    });
    return route.fulfill({ status: 422, json: { error: "profile rejected by compiler", diagnostics: [{
      field: "routing_v2.routes[0].b.filter.pattern", code: "invalid_number_policy", message: "Use uma expressão POSIX com âncoras.",
    }] } });
  });
  await page.getByRole("link", { name: "Gerenciador de rotas" }).click();
  await expect(page.getByText("Nenhuma rota cadastrada.")).toBeVisible();
  await page.getByRole("button", { name: "Adicionar rota", exact: true }).press("Enter");
  await page.getByLabel("Nome", { exact: true }).fill("Saída regional");
  await page.getByLabel("Prioridade", { exact: true }).fill("99");
  await page.getByLabel("SIP Trunk de origem").selectOption("pbx");
  await page.getByLabel("SIP Trunk de destino").selectOption("operadora");
  await page.getByLabel("Perfil de mídia", { exact: true }).selectOption("pcma");
  await page.getByLabel("Modo de numeração").selectOption("regex");
  const expression = page.getByRole("group", { name: "Número B", exact: true }).getByLabel("Expressão de correspondência");
  await expression.fill("[0-9]+");
  await page.getByRole("button", { name: "Salvar no rascunho" }).click();
  await page.getByRole("button", { name: "Compilar e criar rascunho" }).click();
  await expect(expression).toHaveAttribute("aria-invalid", "true");
  await expect(expression).toHaveValue("[0-9]+");
  await expect(page.getByRole("alert")).toContainText("Use uma expressão POSIX com âncoras.");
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
  await login(page);
  await page.route("**/api/v1/config/drafts", (route) => route.fulfill({ status: 201, json: { ...revision, id: 13 } }));
  await page.route("**/api/v1/config/versions/13/compare?base=12", (route) => route.fulfill({ json: {
    base: revision, target: { ...revision, id: 13 }, first_changed_line: 4, restart_required: true,
    removed: ["socket=udp:192.168.60.20:5060"], added: ['modparam("tls_mgm", "ca_list", "/fixture-private-ca.pem")'],
  } }));
  await page.getByRole("link", { name: "Gerenciador de rotas" }).click();
  await page.getByRole("button", { name: "Editar Rota principal" }).click();
  await page.getByLabel("Nome", { exact: true }).fill("Rota atualizada");
  await page.getByRole("button", { name: "Salvar no rascunho" }).click();
  await page.getByRole("button", { name: "Compilar e criar rascunho" }).click();
  await page.getByText("Diferenças do artefato a partir da linha 4").click();
  await expect(page.getByText("[linha sensível oculta]", { exact: true })).toBeVisible();
  await expect(page.getByText("fixture-private-ca.pem", { exact: false })).toHaveCount(0);
});

test("lista configuração aplicada e cria trunk de saída preservando o perfil e o keep alive dos demais", async ({ page }) => {
  const active = { ...profile, trunk_probes: { interval: 90, trunks: ["operadora"] } };
  await login(page);
  await page.route("**/api/v1/config/versions", (route) => route.fulfill({ json: [{ ...revision, id: 99 }] }));
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: active } }));
  let created = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    created++;
    expect(route.request().postDataJSON().profile).toEqual({
      ...active,
      trunks: [...active.trunks, { id: "novo", direction: "outbound", address: "192.168.60.40", port: 5060, transport: "tcp" }],
      trunk_probes: { interval: 90, trunks: ["operadora", "novo"], intervals: { novo: 2 } },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await expect(page.getByText("Configuração aplicada · Revisão #12.")).toBeVisible();
  await expect(page.getByText("Configuração por revisão", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("table", { name: "SIP Trunks" })).toContainText("SIP OPTIONS · 90 s");
  await page.getByRole("button", { name: "Adicionar SIP Trunk" }).click();
  await expect(page).toHaveURL(/#\/configuration\/trunks\/new$/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const editor = page.getByRole("region", { name: "Adicionar SIP Trunk", exact: true });
  await expect(editor.getByLabel("Direção")).toHaveValue("outbound");
  await editor.getByLabel("Nome").fill("novo");
  await editor.getByLabel("Domínio", { exact: true }).fill("192.168.60.40");
  await editor.getByLabel("Tipo de transporte SIP").selectOption("tcp");
  await expect(editor.getByLabel("Intervalo entre verificações")).toHaveCount(0);
  await editor.getByLabel("Modo de operação").selectOption("options");
  await editor.getByLabel("Intervalo entre verificações").fill("2");
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.getByText("SIP OPTIONS a cada 2 s")).toBeVisible();
  expect(created).toBe(0);
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
  expect(created).toBe(1);
});

test("Keep Alive mostra somente a observação da revisão aplicada", async ({ page }) => {
  const active = { ...profile, trunk_probes: { interval: 30, trunks: ["operadora"], report_state: true } };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: active } }));
  await page.route("**/api/v1/system/overview", (route) => route.fulfill({ json: { trunks: [
    { name: "operadora", status: "unavailable", probe_revision: 11 },
    { name: "operadora", status: "active", probe_revision: 12 },
  ] } }));
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  const row = page.getByRole("row", { name: /operadora/ });
  await expect(row).toContainText("SIP OPTIONS · 30 s · Respondendo");
  await expect(row).not.toContainText("Falha na sonda");
});

test("Keep Alive de Entrada é exibido e continua ativo ao converter para Bidirecional", async ({ page }) => {
  const current = { ...profile, trunk_probes: { interval: 30, trunks: ["pbx"], intervals: { pbx: 7 }, report_state: true } };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/system/overview", (route) => route.fulfill({ json: {
    trunks: [{ name: "pbx", probe_revision: 12, status: "active" }],
  } }));
  let drafts = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    drafts++;
    const draft = route.request().postDataJSON().profile;
    expect(draft.trunk_pairs.pbx).toEqual({ ingress: "pbx", egress: "pbx-out" });
    expect(draft.trunk_probes).toEqual({
      interval: 30, trunks: ["pbx-out"], intervals: { "pbx-out": 7 }, report_state: true,
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  const row = page.getByRole("row").filter({ has: page.getByRole("button", { name: "pbx", exact: true }) });
  await expect(row).toContainText("SIP OPTIONS · 7 s · Respondendo");
  await row.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  const keepAlive = editor.getByRole("region", { name: "Keep Alive", exact: true });
  await expect(keepAlive.getByLabel("Modo de operação")).toHaveValue("options");
  await expect(keepAlive.getByLabel("Intervalo entre verificações")).toHaveValue("7");
  await editor.getByLabel("Direção").selectOption("bidirectional");
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
  expect(drafts).toBe(1);
});

test("habilita a exibição das sondas sem alterar os intervalos ou os trunks", async ({ page }) => {
  await login(page);
  const legacy = { ...profile, trunk_probes: { interval: 90, trunks: ["operadora"] } };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: legacy } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    const next = route.request().postDataJSON().profile;
    expect(next.trunk_probes).toEqual({ ...legacy.trunk_probes, report_state: true });
    expect(next.trunks.map((trunk: {id: string}) => trunk.id)).toEqual(legacy.trunks.map((trunk) => trunk.id));
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
  await page.getByLabel("Mostrar estado das sondas no Console").check();
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(page.getByText("Exibir em todos os trunks com SIP OPTIONS")).toBeVisible();
  await page.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(page.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("Direção oferece Entrada, Saída e Bidirecional e cadastra ambas as pernas", async ({ page }) => {
  await login(page);
  await page.route("**/api/v1/config/drafts", (route) => {
    const next = route.request().postDataJSON().profile;
    expect(next.trunks).toEqual([
      profile.trunks[0],
      { ...profile.trunks[1], transport: "udp" },
      { id: "operadora-in", direction: "inbound", address: "192.168.60.30", port: 5060, transport: "udp",
        max_session_duration_seconds: 43200, called_number_source: "to" },
    ]);
    expect(next.trunk_pairs).toEqual({ operadora: { ingress: "operadora-in", egress: "operadora" } });
    expect(next.trunk_probes).toEqual({ interval: 30, trunks: ["operadora"], intervals: { operadora: 7 }, report_state: true });
    expect(next.routing_v2).toEqual(profile.routing_v2);
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.route("**/api/v1/config/versions/13/compare?base=12", (route) => route.fulfill({ json: {
    base: revision, target: { ...revision, id: 13 }, restart_required: true, first_changed_line: 1, removed: [], added: [],
  } }));
  await page.route("**/api/v1/config/validate", (route) => route.fulfill({ json: { id: 52, revision_id: 13, result: "approved" } }));
  let published = 0;
  await page.route("**/api/v1/config/publish", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision_id: 13, restart_authorized: true, expected_active_deployment_id: 7 });
    published++;
    return route.fulfill({ status: 202, json: { id: 8, revision_id: 13, status: "pending", operation: "publish" } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Adicionar SIP Trunk" }).click();
  const newTrunk = page.getByRole("region", { name: "Adicionar SIP Trunk", exact: true });
  await expect(newTrunk.getByLabel("Direção", { exact: true }).locator("option")).toHaveText(["Entrada", "Saída", "Bidirecional"]);
  await newTrunk.getByRole("button", { name: "Cancelar" }).click();
  await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
  const dialog = page.getByRole("region", { name: "Editar operadora", exact: true });
  const selector = dialog.getByLabel("Direção", { exact: true });
  await expect(selector.locator("option")).toHaveText(["Saída", "Bidirecional"]);
  const duration = dialog.getByLabel("Duração máxima após atendimento (s)");
  const requestUri = dialog.getByRole("checkbox", { name: "Utilizar número chamado da Request-URI", exact: true });
  await expect(duration).toHaveCount(0);
  await expect(requestUri).toHaveCount(0);
  await selector.selectOption("bidirectional");
  await expect(dialog.getByRole("heading", { name: "Limites e timeouts" })).toBeVisible();
  await expect(requestUri).toBeChecked();
  await requestUri.press("Space");
  await duration.fill("43200");
  await dialog.getByLabel("Modo de operação").selectOption("options");
  await dialog.getByLabel("Intervalo entre verificações").fill("7");
  await dialog.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(dialog.locator("dd").getByText("Bidirecional", { exact: true })).toBeVisible();
  await expect(dialog.locator("dd").getByText("43200 s", { exact: true })).toBeVisible();
  await expect(dialog.locator("dd").getByText("Usuário do cabeçalho To", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(dialog.getByText(/Rascunho #13 criado/)).toBeVisible();
  await dialog.getByRole("button", { name: "Validar com a engine" }).click();
  const publish = dialog.getByRole("button", { name: "Publicar revisão #13" });
  await expect(publish).toBeDisabled();
  await dialog.getByText("Autorizar reinício da sinalização para esta operação").click();
  await expect(publish).toBeEnabled();
  await publish.click();
  await expect.poll(() => published).toBe(1);
});


test("editor integrado altera apenas o listener exclusivo e as opções de ingresso solicitadas", async ({ page }) => {
  const current = {
    ...profile,
    sip_listeners: {
      acesso: { bind: profile.listener, port: 5062, transport: "udp", advertised_ip: "192.0.2.20", advertised_port: 6062 },
      operadora: { bind: "192.168.60.21", port: 5072, transport: "udp" },
    },
    trunks: [{ ...profile.trunks[0], listener: "acesso" }, { ...profile.trunks[1], listener: "operadora" }],
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/network/interfaces", (route) => route.fulfill({ json: { interfaces: [
    { index: 2, name: "ens5", flags: ["up"], addresses: [{ address: "192.168.60.20" }, { address: "192.168.60.21" }] },
  ] } }));
  let created = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    created++;
    expect(route.request().postDataJSON().profile).toEqual({
      ...current,
      trunks: [{ ...current.trunks[0], source_user_match: "request_uri", ignore_source_port: true }, current.trunks[1]],
      sip_listeners: { ...current.sip_listeners, acesso: { ...current.sip_listeners.acesso, port: 5063, advertised_port: 6063 } },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });

  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const edit = page.getByRole("region", { name: "Editar pbx", exact: true });
  await expect(edit.getByRole("heading", { name: "Rede, listeners e NAT", exact: true })).toBeVisible();
  await expect(edit.getByRole("table", { name: "Listeners compatíveis" })).toContainText("ens5");
  await expect(edit.getByLabel("Aceitar entrada por outro transporte SIP")).toBeDisabled();
  await expect(edit.getByText("A entrada adicional exige um listener SIP TCP nomeado na revisão.")).toBeVisible();
  await edit.getByLabel("Editar o listener deste trunk").check();
  await expect(edit.getByLabel("Interface e endereço IP de sinalização")).toHaveValue("192.168.60.20");
  await edit.getByLabel("Porta local de escuta SIP").fill("5063");
  await edit.getByLabel("Porta SIP anunciada").fill("6063");
  await edit.getByLabel("Aceitar este SIP Trunk como origem").selectOption("request_uri");
  await edit.getByLabel("Ignorar porta de origem").check();
  await edit.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(edit.getByText("192.168.60.20:5063 · Anúncio 192.0.2.20:6063")).toBeVisible();
  await edit.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(edit.getByText(/Rascunho #13 criado/)).toBeVisible();
  expect(created).toBe(1);
});

test("cria listener com anúncio fixo ao editar NAP com listener exclusivo", async ({ page }, testInfo) => {
  const current = {
    ...profile,
    sip_listeners: {
      acesso: { bind: profile.listener, port: 5062, transport: "udp" },
      operadora: { bind: "192.168.60.21", port: 5072, transport: "udp" },
    },
    trunks: [{ ...profile.trunks[0], listener: "acesso" }, { ...profile.trunks[1], listener: "operadora" }],
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/network/interfaces", (route) => route.fulfill({ json: { interfaces: [
    { index: 2, name: "ens5", flags: ["up"], addresses: [{ address: "192.168.60.20" }, { address: "192.168.60.21" }] },
  ] } }));
  let created = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    created++;
    expect(route.request().postDataJSON().profile).toEqual({
      ...current,
      trunks: [{ ...current.trunks[0], listener: "acesso_nat" }, current.trunks[1]],
      sip_listeners: {
        ...current.sip_listeners,
        acesso_nat: { bind: profile.listener, port: 5063, transport: "udp", advertised_ip: "192.0.2.20", advertised_port: 6063 },
      },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.goto("/#/configuration");
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const edit = page.getByRole("region", { name: "Editar pbx", exact: true });
  await edit.getByLabel("Listener SIP", { exact: true }).selectOption({ label: "Criar listener" });
  await edit.getByLabel("Nome do listener").fill("acesso_nat");
  await edit.getByLabel("Interface e endereço IP de sinalização").selectOption(profile.listener);
  await edit.getByLabel("Porta local de escuta SIP").fill("5062");
  await edit.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(edit.getByText(/Já existe um listener deste transporte/)).toBeVisible();
  expect(created).toBe(0);
  await edit.getByLabel("Porta local de escuta SIP").fill("5063");
  await edit.getByLabel("Anunciar endereço e porta SIP").check();
  await edit.getByLabel("Endereço SIP anunciado").fill("192.0.2.20");
  await edit.getByLabel("Porta SIP anunciada").fill("6063");
  await edit.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(edit.getByText("192.168.60.20:5063 · Anúncio 192.0.2.20:6063")).toBeVisible();
  await edit.screenshot({ path: testInfo.outputPath("listener-com-anuncio-fixo.png") });
  await edit.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(edit.getByText(/Rascunho #13 criado/)).toBeVisible();
  expect(created).toBe(1);
});

test("preserva listener compartilhado e copia perfil apenas para a rota direta selecionada", async ({ page }) => {
  const baseRoute = profile.routing_v2.routes[0];
  const current = {
    ...profile,
    trunks: profile.trunks.map((trunk) => ({ ...trunk, listener: "acesso" })),
    sip_listeners: { acesso: { bind: profile.listener, port: 5062, transport: "udp" } },
    routing_v2: { routes: [baseRoute, { ...baseRoute, name: "Rota adicional", id: "adicional", priority: 110 }] },
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  let created = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    created++;
    expect(route.request().postDataJSON().profile).toEqual({
      ...current,
      media_profiles: { ...current.media_profiles, pcma_ajustado: { ...current.media_profiles.pcma, telephone_event: false } },
      routing_v2: { routes: [{ ...baseRoute, media_profile: "pcma_ajustado" }, current.routing_v2.routes[1]] },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const edit = page.getByRole("region", { name: "Editar pbx", exact: true });
  await expect(edit.getByText("Este listener é compartilhado.", { exact: false })).toBeVisible();
  await expect(edit.getByLabel("Editar o listener deste trunk")).toHaveCount(0);
  await expect(edit.getByRole("table", { name: "Perfis de mídia da revisão" })).toContainText("Compartilhado em 2 destinos de rota");
  await edit.getByLabel("Rota direta para ajustar mídia").selectOption({ label: "Rota principal · pbx → operadora" });
  await edit.getByLabel("Perfil da rota selecionada").selectOption({ label: "Criar cópia do perfil para esta rota" });
  await edit.getByLabel("Nome da cópia do perfil").fill("pcma_ajustado");
  await edit.getByLabel("Formato DTMF").selectOption("off");
  await edit.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(edit.getByText("pcma_ajustado · pbx → operadora")).toBeVisible();
  await edit.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(edit.getByText(/Rascunho #13 criado/)).toBeVisible();
  expect(created).toBe(1);
});

test("cria o primeiro grupo de admissão no formulário da NAP", async ({ page }) => {
  await login(page);
  const { ip_groups: omitted, ...current } = profile;
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({
    json: { ...revision, profile: current },
  }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...current, ip_groups: { recepcao: { members: ["pbx"], max_sessions: 2 } },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.goto("/#/configuration");
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  await editor.getByLabel("Grupo de admissão IP", { exact: true }).selectOption({ label: "Criar grupo de admissão" });
  await editor.getByLabel("Nome do novo grupo de admissão").fill("recepcao");
  const limit = editor.getByLabel("Limite de sessões do grupo");
  const review = editor.getByRole("button", { name: "Revisar alterações" });
  await limit.fill("0");
  await review.press("Enter");
  await expect(limit).toBeFocused();
  await expect(editor.getByRole("button", { name: "Criar rascunho" })).toHaveCount(0);
  await limit.fill("2");
  await review.press("Enter");
  await expect(editor.getByText("recepcao · 2 sessões compartilhadas", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("grupo de admissão novo preserva o grupo compartilhado e valida nomes duplicados", async ({ page }) => {
  await login(page);
  const incoming = { id: "filial", direction: "inbound", address: "192.168.60.40", port: 5060 };
  const current = {
    ...profile, trunks: [...profile.trunks, incoming],
    ip_groups: { filiais: { members: ["pbx", "filial"], max_sessions: 20 } },
  };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({
    json: { ...revision, profile: current },
  }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...current, ip_groups: {
        filiais: { members: ["filial"], max_sessions: 20 },
        recepcao: { members: ["pbx"], max_sessions: 2 },
      },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.goto("/#/configuration");
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  await editor.getByLabel("Grupo de admissão IP", { exact: true }).selectOption({ label: "Criar grupo de admissão" });
  const name = editor.getByLabel("Nome do novo grupo de admissão");
  await name.fill("filiais");
  await editor.getByLabel("Limite de sessões do grupo").fill("2");
  const review = editor.getByRole("button", { name: "Revisar alterações" });
  await review.press("Enter");
  await expect(editor.getByText(/Informe um nome único para o grupo de admissão/)).toBeVisible();
  await name.fill("recepcao");
  await review.press("Enter");
  await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("Ilimitado remove apenas o teto individual de sessões da NAP", async ({ page }) => {
  await login(page);
  let created = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    created++;
    const expectedIngress: Partial<typeof profile.trunks[0]> = { ...profile.trunks[0] };
    delete expectedIngress.max_sessions;
    expect(route.request().postDataJSON().profile).toEqual({
      ...profile, trunks: [expectedIngress, profile.trunks[1]],
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.goto("/#/configuration");
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const edit = page.getByRole("region", { name: "Editar pbx", exact: true });
  const unlimited = edit.getByRole("checkbox", { name: "Ilimitado", exact: true });
  const cap = edit.getByLabel("Limite de canais alocados");
  await expect(cap).toHaveValue("20");
  await unlimited.check();
  await expect(cap).toBeDisabled();
  await expect(unlimited).toHaveAccessibleDescription(/limites de grupo e de CPS continuam aplicáveis/);
  await unlimited.uncheck();
  await expect(cap).toBeEnabled();
  await expect(cap).toHaveValue("20");
  await unlimited.check();
  await expect(edit.getByLabel("Limite de CPS")).toHaveValue("10");
  await edit.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(edit.getByText("Sem limite configurado", { exact: true })).toBeVisible();
  await edit.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(edit.getByText(/Rascunho #13 criado/)).toBeVisible();
  expect(created).toBe(1);
});

test("página completa funciona em celular e o cancelamento mantém a lista", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  await page.goto("/#/configuration");
  await expect(page.getByRole("table", { name: "SIP Trunks" })).toBeVisible();
  if (process.env.NAP_SCREENSHOTS) {
    await page.screenshot({ path: process.env.NAP_SCREENSHOTS + "/trunks-lista-celular.png" });
  }
  await page.getByRole("button", { name: "Adicionar SIP Trunk", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const editor = page.getByRole("region", { name: "Adicionar SIP Trunk", exact: true });
  await expect(editor.getByLabel("Nome", { exact: true })).toBeVisible();
  await expect(editor.getByText("Configuração em edição", { exact: true })).toHaveCount(0);
  await expect(editor.getByRole("navigation", { name: "Seções do SIP Trunk" })).toHaveCount(0);
  await expect(editor.getByRole("heading", { name: "Geral", exact: true })).toBeVisible();
  await expect(editor.getByRole("heading", { name: "Avançado", exact: true })).toBeVisible();
  expect(await page.locator("body").evaluate((body) => body.scrollWidth <= window.innerWidth)).toBe(true);
  if (process.env.NAP_SCREENSHOTS) {
    await page.screenshot({ path: process.env.NAP_SCREENSHOTS + "/trunk-editor-celular.png" });
  }
  await editor.getByLabel("Nome", { exact: true }).fill("rascunho-local");
  await editor.getByRole("button", { name: "Cancelar", exact: true }).click();
  await expect(page).toHaveURL(/#\/configuration$/);
  await expect(page.getByRole("table", { name: "SIP Trunks" })).not.toContainText("rascunho-local");
});

test("o HOLD é configurado e revisado separadamente em cada perna bidirecional", async ({ page }) => {
  const ingress = { id: "par", direction: "inbound", address: "192.168.60.40", port: 5060, transport: "udp" };
  const egress = { ...ingress, id: "par-out", direction: "outbound", hold_forwarding: false };
  const current = {
    ...profile,
    trunk_pairs: { par: { ingress: ingress.id, egress: egress.id } },
    trunks: [...profile.trunks, ingress, egress],
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  let created = 0;
  await page.route("**/api/v1/config/drafts", (route) => {
    created++;
    expect(route.request().postDataJSON().profile).toEqual({
      ...current,
      trunks: [...profile.trunks, { ...ingress, hold_forwarding: false }, { ...egress, hold_forwarding: true }],
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar par", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar par", exact: true });
  const inbound = editor.getByLabel("Encaminhar HOLD iniciado pela perna de entrada");
  const outbound = editor.getByLabel("Encaminhar HOLD iniciado pela perna de saída");
  await expect(inbound).toBeChecked();
  await expect(outbound).not.toBeChecked();
  await inbound.uncheck();
  await outbound.check();
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.getByText("HOLD iniciado pela perna de entrada", { exact: true })).toBeVisible();
  await expect(editor.getByText("Recusar", { exact: true })).toBeVisible();
  await expect(editor.getByText("HOLD iniciado pela perna de saída", { exact: true })).toBeVisible();
  await expect(editor.getByText("Encaminhar", { exact: true })).toBeVisible();
  expect(created).toBe(0);
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
  expect(created).toBe(1);
});

for (const enabled of [false, true]) {
  test(`RTCP mux é ${enabled ? "desativado" : "ativado"} somente na perna de saída do par`, async ({ page }) => {
    const ingress = { id: "par", direction: "inbound", address: "192.168.60.40", port: 5060, transport: "tcp" };
    const egress = { ...ingress, id: "par-out", direction: "outbound", ...(enabled ? { rtcp_mux: true } : {}) };
    const current = {
      ...profile,
      trunk_pairs: { par: { ingress: ingress.id, egress: egress.id } },
      trunks: [...profile.trunks, ingress, egress],
    };
    await login(page);
    await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
    await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
    await page.getByRole("button", { name: "Editar par", exact: true }).click();
    const editor = page.getByRole("region", { name: "Editar par", exact: true });
    const sipOptions = editor.getByRole("region", { name: "Opções SIP", exact: true });
    const control = sipOptions.getByLabel("Solicitar RTCP mux na saída");
    await expect(control).toBeChecked({ checked: enabled });
    await control.setChecked(!enabled);
    await editor.getByRole("button", { name: "Revisar alterações" }).click();
    const summary = editor.getByText("RTCP mux na saída", { exact: true }).locator("..");
    await expect(summary.locator("dd")).toHaveText(enabled ? "Desativado" : "Solicitar ao destino");

    await page.route("**/api/v1/config/drafts", (route) =>
      route.fulfill({ status: 201, json: { ...revision, id: 13 } }));
    const payload = page.waitForRequest((request) => request.method() === "POST" &&
      request.url().endsWith("/api/v1/config/drafts"));
    await editor.getByRole("button", { name: "Criar rascunho" }).click();
    expect((await payload).postDataJSON().profile).toEqual({
      ...current,
      trunks: [...profile.trunks, ingress, { ...egress, rtcp_mux: !enabled }],
    });
    await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
  });
}

test("From no destino é revisado e gravado somente na perna de saída", async ({ page }) => {
  await login(page);
  const identity = "sip:551140001234@operadora.example";
  await page.route("**/api/v1/config/drafts", (route) => {
    const next = route.request().postDataJSON().profile;
    expect(next.trunks[0]).toEqual(profile.trunks[0]);
    expect(next.trunks[1]).toMatchObject({ id: "operadora", egress_from: identity });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar operadora", exact: true });
  const from = editor.getByLabel("Sobrescrever From no destino");
  await from.fill("sip:1234@operadora.example;tag=unsafe");
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.getByText(/Informe uma URI SIP ou SIPS/)).toBeVisible();
  await from.fill(identity);
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.locator("dd").getByText(identity, { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("User-Agent é revisado e configurado separadamente nas duas pernas", async ({ page }) => {
  const ingress = { id: "par", direction: "inbound", address: "192.168.60.40", port: 5060, transport: "udp" };
  const egress = { ...ingress, id: "par-out", direction: "outbound",
    user_agent: { sent: "Legado" } };
  const current = {
    ...profile,
    trunk_pairs: { par: { ingress: ingress.id, egress: egress.id } },
    trunks: [...profile.trunks, ingress, egress],
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    const { user_agent: _previous, ...cleared } = egress;
    expect(route.request().postDataJSON().profile.trunks).toEqual([
      ...profile.trunks, { ...ingress, user_agent: { forward: true, received: "Origem SIP/2.0" } }, cleared,
    ]);
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar par", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar par", exact: true });
  const incoming = editor.getByRole("group", { name: "User-Agent da perna de entrada" });
  const outgoing = editor.getByRole("group", { name: "User-Agent da perna de saída" });
  await incoming.getByLabel("Encaminhar User-Agent recebido").check();
  await incoming.getByLabel("Sobrescrever User-Agent recebido").fill("Origem SIP/2.0");
  await expect(outgoing.getByLabel("Sobrescrever User-Agent enviado")).toHaveValue("Legado");
  await outgoing.getByLabel("Sobrescrever User-Agent enviado").clear();
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.locator("dd").getByText(/Origem SIP\/2\.0/)).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("P-Asserted-Identity exige autenticação de ingresso e revisa os números autorizados", async ({ page }) => {
  await login(page);
  const digest = { username: "pbx", realm: "trunk-test", secret_env: "LUMINOR_SIP_FIXTURE" };
  const current = { ...profile, trunks: [{ ...profile.trunks[0], digest }, profile.trunks[1]] };
  const { digest: _configuredDigest, ...plainIngress } = profile.trunks[0];
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({
    json: { ...revision, profile: { ...profile, trunks: [plainIngress, profile.trunks[1]] } },
  }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...current,
      trunks: [{
        ...current.trunks[0],
        trust_asserted_identity: true,
        caller_id: { allowed: ["6000", "+55116100"] },
      }, current.trunks[1]],
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  const check = editor.getByLabel("Usar P-Asserted-Identity como número de origem");
  await expect(check).toBeDisabled();
  await editor.getByRole("button", { name: "Cancelar", exact: true }).click();
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  await check.check();
  const numbers = editor.getByLabel("Números de origem autorizados, um por linha");
  await numbers.fill("6000\n6000");
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.getByText(/confira a autenticação e informe os números/)).toBeVisible();
  await numbers.fill("6000\n+55116100");
  if (process.env.NAP_SCREENSHOTS) {
    await page.screenshot({ path: process.env.NAP_SCREENSHOTS + "/trunk-editor-pai-desktop.png", fullPage: true });
  }
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.locator("dd").getByText("6000, +55116100", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("timeout de fallback é revisado em milissegundos na perna de entrada", async ({ page }) => {
  await login(page);
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...profile,
      trunks: [{ ...profile.trunks[0], fallback_timeout_ms: 5000 }, profile.trunks[1]],
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  await editor.getByLabel("Timeout de fallback (ms)").fill("5000");
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.locator("dd").getByText("5000 ms", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("duração máxima rejeita valores inválidos e permite restaurar o padrão da engine", async ({ page }) => {
  await login(page);
  const incoming = { ...profile.trunks[0], max_session_duration_seconds: 120 };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({
    json: { ...revision, profile: { ...profile, trunks: [incoming, profile.trunks[1]] } },
  }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual(profile);
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  const duration = editor.getByLabel("Duração máxima após atendimento (s)");
  const review = editor.getByRole("button", { name: "Revisar alterações" });
  await expect(duration).toHaveValue("120");
  for (const invalid of ["0", "1.5", "43201"]) {
    await duration.fill(invalid);
    await review.press("Enter");
    await expect(duration).toBeFocused();
    await expect(editor.getByRole("button", { name: "Criar rascunho" })).toHaveCount(0);
  }
  await duration.fill("");
  await review.press("Enter");
  await expect(editor.locator("dd").getByText("Duração padrão", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("inatividade SIP da NAP é revisada sem alterar a duração máxima", async ({ page }) => {
  await login(page);
  const ingress = { ...profile.trunks[0], max_session_duration_seconds: 120 };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({
    json: { ...revision, profile: { ...profile, trunks: [ingress, profile.trunks[1]] } },
  }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...profile, trunks: [{ ...ingress, sip_idle_timeout_seconds: 45 }, profile.trunks[1]],
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.goto("/#/configuration");
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  const idle = editor.getByLabel("Inatividade SIP após atendimento (s)");
  const review = editor.getByRole("button", { name: "Revisar alterações" });
  for (const invalid of ["0", "1.5", "43201"]) {
    await idle.fill(invalid);
    await review.press("Enter");
    await expect(idle).toBeFocused();
    await expect(editor.getByRole("button", { name: "Criar rascunho" })).toHaveCount(0);
  }
  await idle.fill("45");
  await review.press("Enter");
  const change = editor.locator("dl div").filter({ hasText: "Inatividade SIP após atendimento" });
  await expect(change.getByText("45 s", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("esvaziar inatividade SIP mantém a duração máxima e remove o prazo ocioso", async ({ page }) => {
  await login(page);
  const ingress = { ...profile.trunks[0], max_session_duration_seconds: 120 };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({
    json: { ...revision, profile: {
      ...profile, trunks: [{ ...ingress, sip_idle_timeout_seconds: 45 }, profile.trunks[1]],
    } },
  }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({ ...profile, trunks: [ingress, profile.trunks[1]] });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.goto("/#/configuration");
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  await expect(editor.getByLabel("Inatividade SIP após atendimento (s)")).toHaveValue("45");
  await editor.getByLabel("Inatividade SIP após atendimento (s)").fill("");
  await editor.getByRole("button", { name: "Revisar alterações" }).press("Enter");
  const change = editor.locator("dl div").filter({ hasText: "Inatividade SIP após atendimento" });
  await expect(change.getByText("Desativada", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

for (const source of ["request_uri", "to"] as const) {
  test(`número chamado preserva o perfil ao trocar a origem configurada de ${source}`, async ({ page }) => {
    await login(page);
    const incoming = {
      ...profile.trunks[0], source_user_match: "from", called_number_source: source,
    };
    await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({
      json: { ...revision, profile: { ...profile, trunks: [incoming, profile.trunks[1]] } },
    }));
    const useRequestUri = source === "to";
    const { called_number_source: _, ...baseIngress } = incoming;
    const changed = useRequestUri ? baseIngress : { ...baseIngress, called_number_source: "to" };
    await page.route("**/api/v1/config/drafts", (route) => {
      expect(route.request().postDataJSON().profile).toEqual({
        ...profile, trunks: [changed, profile.trunks[1]],
      });
      return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
    });
    await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
    await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
    const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
    const checkbox = editor.getByRole("checkbox", { name: "Utilizar número chamado da Request-URI", exact: true });
    await expect(checkbox).toBeChecked({ checked: !useRequestUri });
    await checkbox.press("Space");
    await editor.getByRole("button", { name: "Revisar alterações" }).press("Enter");
    await expect(editor.locator("dd").getByText(
      useRequestUri ? "Usuário da Request-URI" : "Usuário do cabeçalho To", { exact: true },
    )).toBeVisible();
    await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
    await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
  });
}

const ingressListeners = {
  acesso_udp: { bind: profile.listener, port: 5062, transport: "udp" },
  acesso_tcp: { bind: profile.listener, port: 5072, transport: "tcp" },
};

test("trunk bidirecional em TCP recebe também por UDP sem mudar o listener de saída", async ({ page }) => {
  await login(page);
  const incoming = { ...profile.trunks[0], transport: "tcp", listener: "acesso_tcp" };
  const existingOutbound = { ...profile.trunks[1], transport: "udp", listener: "acesso_udp" };
  const current = { ...profile, sip_listeners: ingressListeners, trunks: [incoming, existingOutbound] };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...current,
      trunks: [
        { ...incoming, additional_ingress_listener: "acesso_udp", ignore_source_port: true, route_requests_to_source: true },
        existingOutbound,
        { id: "pbx-out", direction: "outbound", address: incoming.address, port: incoming.port,
          transport: "tcp", listener: "acesso_tcp" },
      ],
      trunk_pairs: { pbx: { ingress: "pbx", egress: "pbx-out" } },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  await editor.getByLabel("Direção", { exact: true }).selectOption("bidirectional");
  await expect(editor.getByLabel("Ignorar porta de origem")).toHaveCount(0);
  const routeToSource = editor.getByLabel("Enviar requisições ao IP e porta de origem", { exact: true });
  await expect(routeToSource).toHaveCount(0);
  await editor.getByLabel("Aceitar entrada por outro transporte SIP").press("Space");
  const additional = editor.getByLabel("Listener SIP adicional de entrada", { exact: true });
  const review = editor.getByRole("button", { name: "Revisar alterações" });
  await expect(additional.locator("option")).toHaveText(["Selecione", "acesso_udp · 192.168.60.20:5062 · UDP"]);
  await review.press("Enter");
  await expect(editor.getByText(/Selecione um listener SIP adicional com o transporte oposto/)).toBeVisible();
  await additional.selectOption("acesso_udp");
  await editor.getByLabel("Ignorar porta de origem").check();
  await expect(routeToSource).not.toBeChecked();
  await routeToSource.press("Space");
  await review.press("Enter");
  await expect(editor.locator("dd").getByText("acesso_udp · UDP", { exact: true })).toBeVisible();
  await expect(editor.locator("dd").getByText("IP e porta de origem", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("mudar o transporte principal exige resolver o listener adicional incompatível", async ({ page }) => {
  await login(page);
  const incoming = { ...profile.trunks[0], transport: "udp", listener: "acesso_udp", additional_ingress_listener: "acesso_tcp" };
  const existingOutbound = { ...profile.trunks[1], transport: "udp", listener: "acesso_udp" };
  const current = { ...profile, sip_listeners: ingressListeners, trunks: [incoming, existingOutbound] };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...current,
      trunks: [{ ...incoming, transport: "tcp", listener: "acesso_tcp", additional_ingress_listener: "acesso_udp" }, existingOutbound],
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  const enabled = editor.getByLabel("Aceitar entrada por outro transporte SIP");
  const additional = editor.getByLabel("Listener SIP adicional de entrada", { exact: true });
  const review = editor.getByRole("button", { name: "Revisar alterações" });
  await expect(additional).toHaveValue("acesso_tcp");
  await editor.getByLabel("Tipo de transporte SIP").selectOption("tcp");
  await expect(enabled).toBeChecked();
  await expect(additional).toHaveValue("");
  await expect(editor.getByText(/listener adicional selecionado é incompatível/)).toBeVisible();
  await editor.getByLabel("Listener SIP", { exact: true }).selectOption("acesso_tcp");
  await review.press("Enter");
  await expect(editor.getByRole("button", { name: "Criar rascunho" })).toHaveCount(0);
  await additional.selectOption("acesso_udp");
  await review.press("Enter");
  await expect(editor.locator("dd").getByText("acesso_udp · UDP", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

for (const shared of [true, false]) {
  test("desativar listener adicional " + (shared ? "preserva socket compartilhado e limpa a política UDP" : "preserva socket sem vínculo"), async ({ page }) => {
    await login(page);
    const incoming = { ...profile.trunks[0], transport: "tcp", listener: "acesso_tcp",
      additional_ingress_listener: "acesso_udp", ignore_source_port: true, route_requests_to_source: true };
    const existingOutbound = { ...profile.trunks[1], transport: shared ? "udp" : "tcp",
      listener: shared ? "acesso_udp" : "acesso_tcp" };
    const current = { ...profile, sip_listeners: ingressListeners, trunks: [incoming, existingOutbound] };
    await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
    const { additional_ingress_listener: _ingress, ignore_source_port: _port,
      route_requests_to_source: _route, ...primaryOnly } = incoming;
    await page.route("**/api/v1/config/drafts", (route) => {
      expect(route.request().postDataJSON().profile).toEqual({
        ...current, trunks: [primaryOnly, existingOutbound],
      });
      return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
    });
    await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
    if (shared) {
      await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
      const outbound = page.getByRole("region", { name: "Editar operadora", exact: true });
      await expect(outbound.getByLabel("Aceitar entrada por outro transporte SIP")).toHaveCount(0);
      await expect(outbound.getByLabel("Enviar requisições ao IP e porta de origem")).toHaveCount(0);
      await expect(outbound.getByLabel("Editar o listener deste trunk")).toHaveCount(0);
      await expect(outbound.getByText(/Este listener é compartilhado/)).toBeVisible();
      await expect(outbound.getByRole("table", { name: "Listeners compatíveis" })).toContainText("pbx");
      await outbound.getByRole("button", { name: "Cancelar" }).press("Enter");
    }
    await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
    const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
    const routeToSource = editor.getByLabel("Enviar requisições ao IP e porta de origem", { exact: true });
    await expect(editor.getByLabel("Ignorar porta de origem")).toBeChecked();
    await expect(routeToSource).toBeChecked();
    await editor.getByLabel("Aceitar entrada por outro transporte SIP").press("Space");
    await expect(editor.getByLabel("Ignorar porta de origem")).toHaveCount(0);
    await expect(routeToSource).toHaveCount(0);
    await editor.getByRole("button", { name: "Revisar alterações" }).press("Enter");
    for (const label of ["Listener SIP adicional de entrada", "Destino de requisições no ingresso UDP"]) {
      await expect(editor.locator("dl.v2-details > div").filter({ has: page.getByText(label, { exact: true }) }))
        .toContainText("Desativado");
    }
    await expect(editor.locator("dd").getByText("Não", { exact: true })).toBeVisible();
    await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
    await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
  });
}

test("destino pelo IP de origem pode ser desativado sem perder outras opções do ingresso UDP", async ({ page }) => {
  await login(page);
  const expectedIngress = { ...profile.trunks[0], source_user_match: "from", ignore_source_port: true };
  const incoming = { ...expectedIngress, route_requests_to_source: true };
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({
    json: { ...revision, profile: { ...profile, trunks: [incoming, profile.trunks[1]] } },
  }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...profile, trunks: [expectedIngress, profile.trunks[1]],
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  const routeToSource = editor.getByLabel("Enviar requisições ao IP e porta de origem", { exact: true });
  await expect(routeToSource).toBeChecked();
  await expect(routeToSource).toHaveAccessibleDescription(/Record-Route.*Request-URI/);
  await routeToSource.press("Space");
  await editor.getByRole("button", { name: "Revisar alterações" }).press("Enter");
  await expect(editor.locator("dd").getByText("Desativado", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

const ingressProxyGroup = "proxy";
const ingressProxySIP = {
  acesso: { bind: profile.listener, port: 5062, transport: "udp" },
  operadora: { bind: "192.168.60.21", port: 5072, transport: "udp" },
};
const proxyProfile = {
  ...profile,
  sip_listeners: ingressProxySIP,
  trunks: [
    { ...profile.trunks[0], listener: "acesso", source_group: ingressProxyGroup },
    { ...profile.trunks[1], listener: "operadora" },
  ],
};

for (const proxy of ["192.168.60.12", "192.168.60.12/32", "proxy.invalid"]) {
  test("proxy de entrada aceita origem única fixada " + proxy, async ({ page }) => {
    await login(page);
    const current = {
      ...proxyProfile, network_groups: { [ingressProxyGroup]: [proxy] },
      ...(proxy === "proxy.invalid" ? { resolved_endpoints: { "proxy.invalid": "192.168.60.12" } } : {}),
      trunk_probes: { interval: 30, trunks: ["pbx"], intervals: { pbx: 7 }, report_state: true },
    };
    await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
    let drafts = 0;
    await page.route("**/api/v1/config/drafts", (route) => {
      drafts++;
      expect(route.request().postDataJSON().profile).toEqual({
        ...current,
        trunks: [{ ...current.trunks[0], force_ingress_proxy: true }, current.trunks[1]],
      });
      return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
    });
    await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
    await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
    const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
    const force = editor.getByLabel("Forçar chamadas de entrada pelo proxy configurado", { exact: true });
    const review = editor.getByRole("button", { name: "Revisar alterações" });
    await expect(force).not.toBeChecked();
    await expect(force).toHaveAccessibleDescription(/ACL, Digest e os requisitos de TLS/);
    await force.press("Space");
    await expect(editor.getByText("Em trunks só de Entrada, a sonda mede o proxy configurado.")).toBeVisible();
    if (proxy === "proxy.invalid") {
      const entry = editor.getByLabel("Origens do grupo");
      for (const invalid of [
        "192.168.60.0/24",
        "192.168.60.12\n192.168.60.13",
        "192.168.60.10/32",
        "alias.invalid=192.168.60.10",
      ]) {
        await entry.fill(invalid);
        await review.press("Enter");
        await expect(editor.getByText(/Configure exatamente um proxy no grupo/)).toBeVisible();
        await expect(editor.getByRole("button", { name: "Criar rascunho" })).toHaveCount(0);
      }
      await entry.fill(proxy);
    }
    await review.press("Enter");
    await expect(editor.locator("dd").getByText(proxy === "proxy.invalid" ? "proxy.invalid · 192.168.60.12" : proxy, { exact: true })).toBeVisible();
    await expect(editor.locator("dd").getByText("Proxy configurado", { exact: true })).toBeVisible();
    await expect(editor.getByText(/Somente o proxy poderá iniciar chamadas/)).toBeVisible();
    await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
    await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
    expect(drafts).toBe(1);
  });
}

test("remover proxy obrigatório no bidirecional preserva grupo, Digest e sonda de saída", async ({ page }) => {
  await login(page);
  const ingress = { ...proxyProfile.trunks[0], force_ingress_proxy: true, transport: "udp" };
  const egress = { id: "pbx-out", direction: "outbound", address: ingress.address, port: ingress.port, transport: "udp", listener: "acesso" };
  const current = {
    ...proxyProfile,
    trunks: [ingress, egress, proxyProfile.trunks[1]],
    trunk_pairs: { pbx: { ingress: ingress.id, egress: egress.id } },
    network_groups: { [ingressProxyGroup]: ["192.168.60.12"] },
    trunk_probes: { interval: 30, trunks: [egress.id], intervals: { [egress.id]: 7 }, report_state: true },
  };
  const { force_ingress_proxy: _force, ...nextIngress } = ingress;
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...current, trunks: [nextIngress, egress, proxyProfile.trunks[1]],
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
  const outbound = page.getByRole("region", { name: "Editar operadora", exact: true });
  await expect(outbound.getByLabel("Forçar chamadas de entrada pelo proxy configurado")).toHaveCount(0);
  await outbound.getByRole("button", { name: "Cancelar" }).press("Enter");
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar pbx", exact: true });
  const force = editor.getByLabel("Forçar chamadas de entrada pelo proxy configurado", { exact: true });
  await expect(force).toBeChecked();
  await expect(editor.getByText("Em trunks bidirecionais, a sonda mede o destino da saída.")).toBeVisible();
  await force.press("Space");
  await editor.getByRole("button", { name: "Revisar alterações" }).press("Enter");
  await expect(editor.locator("dd").getByText("Desativado", { exact: true })).toBeVisible();
  await expect(editor.getByText(/O endereço direto volta a ser elegível/)).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).press("Enter");
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("Route de saída usa o IPv4 aprovado do proxy e preserva a entrada", async ({ page, isMobile }) => {
  const endpoint = "proxy.invalid";
  const outbound = { ...profile.trunks[1], address: endpoint };
  const current = {
    ...profile,
    trunks: [profile.trunks[0], outbound],
    resolved_endpoints: { [endpoint]: "192.168.60.30" },
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...current, trunks: [current.trunks[0], { ...outbound, include_proxy_route: true }],
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  if (isMobile) await page.getByRole("button", { name: "Menu", exact: true }).click();
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar pbx", exact: true }).click();
  const ingress = page.getByRole("region", { name: "Editar pbx", exact: true });
  await expect(ingress.getByLabel("Incluir proxy no cabeçalho Route")).toHaveCount(0);
  await ingress.getByRole("button", { name: "Cancelar" }).click();

  await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar operadora", exact: true });
  await expect(editor.getByRole("region", { name: "Opções SIP", exact: true })).toHaveCount(0);
  const checkbox = editor.getByRole("region", { name: "Avançado", exact: true }).getByLabel("Incluir proxy no cabeçalho Route");
  await expect(checkbox).not.toBeChecked();
  await checkbox.check();
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.locator("dd").getByText(`Usar 192.168.60.30:${outbound.port} no INVITE inicial`, { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("Route de saída pode ser desativado no par TCP sem alterar a entrada", async ({ page, isMobile }) => {
  const ingress = { id: "par", direction: "inbound", address: "192.168.60.40", port: 5060, transport: "tcp" };
  const egress = { ...ingress, id: "par-out", direction: "outbound" };
  const current = {
    ...profile,
    trunk_pairs: { par: { ingress: ingress.id, egress: egress.id } },
    trunks: [...profile.trunks, ingress, { ...egress, include_proxy_route: true }],
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({ ...current, trunks: [...profile.trunks, ingress, egress] });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  if (isMobile) await page.getByRole("button", { name: "Menu", exact: true }).click();
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar par", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar par", exact: true });
  const checkbox = editor.getByLabel("Incluir proxy no cabeçalho Route");
  await expect(checkbox).toBeChecked();
  await checkbox.uncheck();
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.getByText("Proxy no cabeçalho Route", { exact: true }).locator("..").locator("dd")).toHaveText("Desativado");
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("pool de saída valida os proxies, revisa e preserva pools de outras NAPs", async ({ page, isMobile }) => {
  const other = { id: "outra", direction: "outbound", address: "192.168.60.90", port: 5060 };
  const current = {
    ...profile, trunks: [...profile.trunks, other],
    egress_proxy_pools: { outra: { interval: 15, endpoints: [
      { address: "192.168.60.91", port: 5060 }, { address: "192.168.60.92", port: 5060 },
    ] } },
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({
      ...current, egress_proxy_pools: { ...current.egress_proxy_pools, operadora: { interval: 12, endpoints: [
        { address: "192.168.60.21", port: 5060 }, { address: "192.168.60.22", port: 5075 },
      ] } },
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  if (isMobile) await page.getByRole("button", { name: "Menu", exact: true }).click();
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar operadora", exact: true });
  await editor.getByLabel("Balancear chamadas entre proxies disponíveis").check();
  await editor.getByLabel("Intervalo de sondagem do pool (segundos)").fill("12");
  await editor.getByLabel("Endereço IPv4 do proxy 1").fill("192.168.60.21");
  await editor.getByLabel("Endereço IPv4 do proxy 2").fill("192.168.60.21");
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.getByText("Cadastre endereços e portas de proxy distintos.")).toBeVisible();
  await editor.getByLabel("Endereço IPv4 do proxy 2").fill("192.168.60.22");
  await editor.getByLabel("Porta SIP do proxy 2").fill("5075");
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.locator("dd").getByText("192.168.60.22:5075", { exact: true })).toBeVisible();
  await editor.getByRole("button", { name: "Voltar", exact: true }).click();
  await expect(editor.getByLabel("Porta SIP do proxy 2")).toHaveValue("5075");
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

test("edita pool de saída com sondas da revisão aplicada e desativa só a NAP editada", async ({ page, isMobile }, testInfo) => {
  const pool = { interval: 5, endpoints: [
    { address: "192.168.60.21", port: 5060 }, { address: "192.168.60.22", port: 5060 },
  ] };
  const other = { id: "outra", direction: "outbound", address: "192.168.60.90", port: 5060 };
  const current = {
    ...profile, trunks: [...profile.trunks, other],
    egress_proxy_pools: { operadora: pool, outra: pool },
  };
  await login(page);
  await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
  let observedRevision = 11;
  await page.route("**/api/v1/config/egress-proxy-health", (route) => route.fulfill({ json: {
    revision_id: observedRevision, observed_at: "2026-06-20T14:30:00Z", pools: [{ trunk: "operadora", endpoints: [
      { ...pool.endpoints[0], state: "up" }, { ...pool.endpoints[1], state: "down" },
    ] }],
  } }));
  await page.route("**/api/v1/config/drafts", (route) => {
    expect(route.request().postDataJSON().profile).toEqual({ ...current, egress_proxy_pools: { outra: pool } });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  if (isMobile) await page.getByRole("button", { name: "Menu", exact: true }).click();
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
  const editor = page.getByRole("region", { name: "Editar operadora", exact: true });
  await expect(editor.getByText("Sonda do proxy 1 · Sem observação")).toBeVisible();
  observedRevision = 12;
  await editor.getByRole("button", { name: "Atualizar sondas dos proxies" }).click();
  await expect(editor.getByText("Sonda do proxy 1 · Disponível")).toBeVisible();
  await expect(editor.getByText("Sonda do proxy 2 · Indisponível")).toBeVisible();
  await expect(editor.locator('time[datetime="2026-06-20T14:30:00Z"]')).toBeVisible();
  if (process.env.NAP_PROXY_SCREENSHOTS) {
    await editor.getByRole("region", { name: "Avançado", exact: true }).screenshot({
      path: testInfo.outputPath(isMobile ? "pool-proxy-mobile.png" : "pool-proxy-desktop.png"),
    });
  }
  const transport = editor.getByLabel("Tipo de transporte SIP");
  await transport.selectOption("tcp");
  await expect(editor.getByText("Sonda do proxy 1 · Disponível")).toHaveCount(0);
  await expect(editor.locator('time[datetime="2026-06-20T14:30:00Z"]')).toHaveCount(0);
  await transport.selectOption("udp");
  await editor.getByLabel("Balancear chamadas entre proxies disponíveis").uncheck();
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(editor.getByText("Pool de proxies de saída").locator("..").locator("dd")).toHaveText("Desativado");
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});

for (const availability of ["static", "probe"]) {
  test("pool de saída respeita a disponibilidade do grupo prioritário " + availability, async ({ page, isMobile }) => {
    const current = {
      ...profile,
      routes: [{ inbound: "pbx", number: "6000", route_group: "terminacao" }],
      route_groups: { terminacao: { strategy: "priority", availability, currency: "BRL", members: [
        { trunk: "operadora", priority: 1, cost_micros_per_minute: 0 },
      ] } },
    };
    await login(page);
    await page.route("**/api/v1/config/versions/12", (route) => route.fulfill({ json: { ...revision, profile: current } }));
    if (isMobile) await page.getByRole("button", { name: "Menu", exact: true }).click();
    await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
    await page.getByRole("button", { name: "Editar operadora", exact: true }).click();
    const editor = page.getByRole("region", { name: "Editar operadora", exact: true });
    const checkbox = editor.getByLabel("Balancear chamadas entre proxies disponíveis");
    const notice = editor.getByText(/grupo de rotas ativo terminacao/);
    if (availability === "probe") {
      await expect(checkbox).toBeEnabled();
      await expect(notice).toHaveCount(0);
    } else {
      await expect(checkbox).toBeDisabled();
      await expect(notice).toBeVisible();
    }
  });
}

test("permite desativar o pool de saída ao mudar a direção do novo trunk para entrada", async ({ page, isMobile }) => {
  await login(page);
  await page.route("**/api/v1/config/drafts", (route) => {
    const proposed = route.request().postDataJSON().profile;
    expect(proposed.egress_proxy_pools).toBeUndefined();
    expect(proposed.trunks).toContainEqual({
      id: "entrada", direction: "inbound", transport: "udp", address: "192.168.60.45", port: 5060,
    });
    return route.fulfill({ status: 201, json: { ...revision, id: 13 } });
  });
  if (isMobile) await page.getByRole("button", { name: "Menu", exact: true }).click();
  await page.getByRole("link", { name: "SIP Trunks", exact: true }).click();
  await page.getByRole("button", { name: "Adicionar SIP Trunk" }).click();
  const editor = page.getByRole("region", { name: "Adicionar SIP Trunk", exact: true });
  await editor.getByLabel("Nome").fill("entrada");
  await editor.getByLabel("Domínio", { exact: true }).fill("192.168.60.45");
  const balance = editor.getByLabel("Balancear chamadas entre proxies disponíveis");
  await balance.check();
  await editor.getByLabel("Direção", { exact: true }).selectOption("inbound");
  await expect(balance).toBeChecked();
  await expect(balance).toBeEnabled();
  await balance.click();
  await expect(balance).toHaveCount(0);
  await editor.getByRole("button", { name: "Revisar alterações" }).click();
  await editor.getByRole("button", { name: "Criar rascunho" }).click();
  await expect(editor.getByText(/Rascunho #13 criado/)).toBeVisible();
});
