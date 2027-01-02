const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createRequire } = require("node:module");
const { resolve } = require("node:path");
const { chromium } = createRequire(resolve(__dirname, "../../package.json"))("playwright");

const base = "http://127.0.0.1:8080";
const api = `${base}/api/v1`;
const password = readFileSync(0, "utf8").trim();

async function authenticate(page, username) {
  const login = page.waitForResponse((response) => response.url() === `${api}/auth/login`);
  await page.getByLabel("Usuário", { exact: true }).fill(username);
  await page.getByLabel("Senha", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
  const response = await login;
  assert.equal(response.status(), 200);
  await page.getByRole("heading", { name: "Visão geral", exact: true }).waitFor();
  return (await response.json()).access_token;
}

async function verifyPublicGroup(page, headers, profile) {
  const configured = {
    ...profile, listener: "198.51.100.20", allow_public_sip_peers: true,
    sip_listeners: {
      acesso: { bind: "198.51.100.20", transport: "udp", port: 5062 },
      egresso: { bind: "198.51.100.21", transport: "udp", port: 5072 },
    },
    trunks: profile.trunks.map((trunk, index) => ({ ...trunk,
      address: index === 0 ? "198.51.100.10" : "203.0.113." + (29 + index),
      ...(index === 0 ? { listener: "acesso", source_group: "filiais" } : { listener: "egresso" }),
    })),
    network_groups: { filiais: ["198.51.100.64/29"] },
  };
  const drafts = api + "/config/drafts";
  const created = await page.request.post(drafts, { headers, data: { description: "Grupo SIP de laboratório", profile: configured } });
  assert.equal(created.status(), 201);
  const source = await created.json();
  await page.getByRole("link", { name: "Configuração SIP", exact: true }).click();
  await page.getByLabel("Revisão", { exact: true }).selectOption(String(source.id));
  await page.getByRole("table", { name: "Trunks da revisão" }).getByRole("button", { name: "pbx", exact: true }).click();
  await page.getByLabel("Origens do grupo").fill("198.51.100.64/29\nfilial.invalid=198.51.100.16");
  await page.getByRole("button", { name: "Revisar alterações", exact: true }).click();
  const sent = page.waitForResponse((reply) => reply.url() === drafts && reply.request().method() === "POST");
  await page.getByRole("button", { name: "Criar rascunho", exact: true }).click();
  const response = await sent;
  assert.equal(response.status(), 201);
  const draft = await response.json();
  const stored = await page.request.get(api + "/config/versions/" + draft.id, { headers });
  assert.equal(stored.status(), 200);
  const snapshot = await stored.json();
  assert.deepEqual(snapshot.profile.network_groups, { filiais: ["198.51.100.64/29", "filial.invalid"] });
  assert.deepEqual(snapshot.profile.resolved_endpoints, { "filial.invalid": "198.51.100.16" });
  assert.match(snapshot.opensips_config, /\$si == 198\.51\.100\.64\/29/);
  assert.match(snapshot.opensips_config, /198\.51\.100\.16/);
  await page.keyboard.press("Escape");
  await page.getByRole("dialog").waitFor({ state: "hidden" });
  console.log("PASS: grupo de origens e associação FQDN persistidos e compilados pela API real");
}

async function verifyRoutingManager(page, headers, profile) {
  const v2 = structuredClone(profile);
  delete v2.routes;
  v2.trunks.find((trunk) => trunk.id === "pbx").caller_id = { allowed: ["6000"] };
  v2.media_profiles = { voz: { caller: "rtp", callee: "rtp" } };
  const keep = { source: "original", kind: "keep" };
  v2.routing_v2 = { routes: [{ id: "rota-7000", name: "Rota 7000", description: "", enabled: true, priority: 100,
    period: {}, direction: "outbound", inbound: "pbx", target: { trunk: "operator_a" }, media_profile: "voz",
    a: { filter: { source: "original", kind: "any" }, manipulation: keep },
    b: { filter: { source: "original", kind: "exact", value: "7000" }, manipulation: keep },
  }] };
  const modern = await page.request.post(`${api}/config/drafts`, { headers, data: { description: "Console V2 A/B smoke", profile: v2 } });
  if (modern.status() !== 201) {
    const failure = await modern.json();
    throw new Error(`Draft V2 HTTP ${modern.status()}: ${(failure.diagnostics ?? []).map(({ field, code }) => `${field}/${code}`).join(", ")}`);
  }
  const baseline = await modern.json();
  const invalidPriority = structuredClone(v2);
  invalidPriority.routing_v2.routes[0].priority = 101;
  const rejected = await page.request.post(`${api}/config/drafts`, { headers, data: {
    description: "Prioridade fora da faixa", routing_base_revision_id: baseline.id, profile: invalidPriority,
  } });
  assert.equal(rejected.status(), 422);
  assert.equal((await rejected.json()).diagnostics[0].field, "routing_v2.routes[0].priority");
  await page.getByRole("link", { name: "Gerenciador de rotas" }).click();
  await page.getByRole("button", { name: "Editar Rota 7000" }).click();
  await page.getByLabel("Prioridade", { exact: true }).fill("99");
  await page.getByRole("button", { name: "Salvar no rascunho" }).click();
  const routeDraftResponse = page.waitForResponse((response) => response.url() === `${api}/config/drafts`);
  await page.getByRole("button", { name: "Compilar e criar rascunho" }).click();
  const persisted = await routeDraftResponse;
  assert.equal(persisted.status(), 201);
  const candidate = await persisted.json();
  const savedRoute = await page.request.get(`${api}/config/versions/${candidate.id}`, { headers });
  assert.equal(savedRoute.status(), 200);
  assert.equal((await savedRoute.json()).profile.routing_v2.routes[0].priority, 99);
  await page.getByLabel("NAP Origem da simulação").selectOption("pbx");
  await page.getByLabel("Número A recebido", { exact: true }).fill("6000");
  await page.getByLabel("Número B recebido", { exact: true }).fill("7000");
  const result = page.waitForResponse((response) => response.url() === `${api}/routing/simulate-v2`);
  await page.getByRole("button", { name: "Simular revisão", exact: true }).click();
  const simulation = await result;
  assert.equal(simulation.status(), 200);
  assert.equal((await simulation.json()).decision.selected, "rota-7000");
  await page.getByRole("tab", { name: "Catálogo da revisão" }).click();
  await page.getByRole("table", { name: "Rotas V2 da revisão" }).getByText("Rota 7000", { exact: true }).waitFor();
  const deployments = await page.request.get(`${api}/config/deployments`, { headers });
  assert.equal(deployments.status(), 200);
  assert.deepEqual(await deployments.json(), { active: null, latest: null });
  console.log("PASS: rascunho do gerenciador persistido, prioridade inválida recusada e decisão simulada pela API real");
}

async function verify() {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROME_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1366, height: 900 } });
    page.setDefaultTimeout(12_000);
    const outbound = [];
    await page.addInitScript(() => {
      window.blockedDirectives = [];
      document.addEventListener("securitypolicyviolation", (event) => window.blockedDirectives.push(event.effectiveDirective));
    });
    page.on("request", (request) => {
      if (!request.url().startsWith(`${base}/`)) outbound.push(new URL(request.url()).origin);
    });
    const response = await page.goto(base);
    assert.match(response.headers()["content-security-policy"], /default-src 'self'/);
    for (const [selector, attribute, type] of [["script[src]", "src", /javascript/], ["link[rel=stylesheet]", "href", /text\/css/]]) {
      const path = await page.locator(selector).first().getAttribute(attribute);
      assert.match(path, /^\.\/assets\//);
      const asset = await page.request.get(new URL(path, base).href);
      assert.equal(asset.status(), 200);
      assert.match(asset.headers()["content-type"], type);
    }
    assert.equal((await page.request.get(`${api}/network/interfaces`)).status(), 401);
    assert.equal((await page.request.get(`${base}/design.html`)).status(), 404);
    assert.equal((await page.request.get(`${api}/sip/sessions`)).status(), 401);
    const token = await authenticate(page, "admin");
    const headers = { Authorization: `Bearer ${token}` };

    const profile = JSON.parse(readFileSync("/opt/luminor/sbc/lib/opensips/templates/p1-trunks.example.json"));
    if (process.env.LUMINOR_VERIFY_ROUTING_EDITOR_ONLY === "1") {
      await verifyRoutingManager(page, headers, profile);
      return;
    }

    await page.getByRole("link", { name: "Rede", exact: true }).click();
    const interfaces = page.getByRole("table", { name: "Interfaces do Node Agent" });
    await interfaces.getByText("127.0.0.1/8", { exact: true }).waitFor();
    await interfaces.getByText("::1/128", { exact: true }).waitFor();

    const draftResponse = await page.request.post(`${api}/config/drafts`, { headers, data: { description: "Console V2 smoke", profile } });
    if (draftResponse.status() !== 201) {
      const failure = await draftResponse.json();
      throw new Error(`Draft HTTP ${draftResponse.status()}: ${(failure.diagnostics ?? []).map(({ field, code }) => `${field}/${code}`).join(", ")}`);
    }
    const draft = await draftResponse.json();
    assert.match(draft.profile_sha256, /^[a-f0-9]{64}$/);
    await page.getByRole("link", { name: "Configuração SIP", exact: true }).click();
    const trunks = page.getByRole("table", { name: "Trunks da revisão" });
    await trunks.getByRole("button", { name: "operator_a", exact: true }).click();
    const endpoint = "operadora.invalid";
    const approved = profile.trunks.find((trunk) => trunk.id === "operator_a").address;
    const before = await page.request.get(`${api}/config/versions`, { headers });
    assert.equal(before.status(), 200);
    await page.getByLabel("IPv4 privado ou FQDN", { exact: true }).fill(endpoint);
    await page.getByLabel("IPv4 privado aprovado", { exact: true }).fill(approved);
    await page.getByRole("button", { name: "Revisar alterações", exact: true }).click();
    await page.getByText(`${endpoint}:5060`, { exact: true }).waitFor();
    const reviewed = await page.request.get(`${api}/config/versions`, { headers });
    assert.deepEqual(await reviewed.json(), await before.json());
    const submitted = page.waitForResponse((reply) => reply.url() === `${api}/config/drafts` && reply.request().method() === "POST");
    await page.getByRole("button", { name: "Criar rascunho", exact: true }).click();
    const saved = await submitted;
    assert.equal(saved.status(), 201);
    const pinned = await saved.json();
    assert.notEqual(pinned.profile_sha256, draft.profile_sha256);
    assert.equal(pinned.opensips_sha256, draft.opensips_sha256);
    const stored = await page.request.get(`${api}/config/versions/${pinned.id}`, { headers });
    assert.equal(stored.status(), 200);
    const storedProfile = (await stored.json()).profile;
    assert.equal(storedProfile.trunks.find((trunk) => trunk.id === "operator_a").address, endpoint);
    assert.deepEqual(storedProfile.resolved_endpoints, { [endpoint]: approved });
    await page.keyboard.press("Escape");
    await page.getByRole("dialog").waitFor({ state: "hidden" });

    await page.getByRole("link", { name: "Simulação e cabeçalhos", exact: true }).click();
    const legacy = page.getByRole("region", { name: "Simulação por revisão", exact: true });
    await legacy.getByLabel("Revisão", { exact: true }).fill(String(pinned.id));
    await legacy.getByLabel("Trunk de ingresso").fill("pbx");
    await legacy.getByLabel("Número recebido").fill("7000");
    await legacy.getByRole("button", { name: "Simular", exact: true }).click();
    await page.getByRole("region", { name: /Decisão simulada/ }).getByText("operator_a", { exact: true }).waitFor();

    await verifyRoutingManager(page, headers, profile);
    if (process.env.LUMINOR_VERIFY_PUBLIC_TRUNKS === "1") await verifyPublicGroup(page, headers, profile);

    await page.getByRole("link", { name: "Chamadas e CDRs", exact: true }).click();
    const inventory = page.waitForResponse((reply) => reply.url() === `${api}/sip/sessions?limit=16`);
    await page.getByRole("tab", { name: "Pernas SIP" }).click();
    const legs = await inventory;
    if (legs.status() === 503) {
      await page.getByRole("alert").filter({ hasText: "indisponível" }).waitFor();
    } else {
      assert.equal(legs.status(), 200);
      const result = await legs.json();
      await page.getByText(`Página 1 · ${result.legs.length} de ${result.legs.length} pernas nesta página`, { exact: true }).waitFor();
    }
    console.log("Inventário de pernas SIP · HTTP", legs.status());

    const created = await page.request.post(`${api}/users`, { headers, data: { username: "viewer", role: "viewer", password } });
    assert.equal(created.status(), 201);
    await page.getByRole("button", { name: "Sair", exact: true }).click();
    await page.getByText("Sessão encerrada.", { exact: true }).waitFor();
    assert.equal((await page.request.get(`${api}/network/interfaces`, { headers })).status(), 401);
    const viewer = await authenticate(page, "viewer");
    assert.equal((await page.request.get(`${api}/network/interfaces`, { headers: { Authorization: `Bearer ${viewer}` } })).status(), 403);
    assert.equal(await page.getByRole("link", { name: "Rede", exact: true }).count(), 0);
    assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
    assert.equal((await page.request.get(`${api}/sip/sessions`, { headers: { Authorization: `Bearer ${viewer}` } })).status(), 403);
    assert.deepEqual(await page.evaluate(() => window.blockedDirectives), []);
    assert.deepEqual(outbound, []);
    console.log("PASS: assets e CSP, login, inventário IPv4/IPv6, rascunho FQDN, simulações legada e A/B, ACL de viewer e revogação");
  } finally {
    await browser.close();
  }
}

verify().catch((error) => { console.error(error.message); process.exitCode = 1; });
