// Run against an isolated API and PostgreSQL with the console build enabled.
const { readFileSync } = require("node:fs");
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");

const root = process.argv[2];
const fromConsole = createRequire(`${root}/apps/web-console/package.json`);
const { chromium } = fromConsole("@playwright/test");

async function run() {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROME_EXECUTABLE });
  try {
    const page = await browser.newPage({ baseURL: "http://127.0.0.1:8080" });
    await page.goto("/");
    await page.getByLabel("Usuário").fill("admin");
    await page.getByLabel("Senha").fill(readFileSync(process.argv[3], "utf8").trim());
    const login = page.waitForResponse((response) => response.url().endsWith("/api/v1/auth/login"));
    await page.getByRole("button", { name: "Entrar" }).press("Enter");
    const session = await (await login).json();
    const headers = { Authorization: `Bearer ${session.access_token}` };

    const profile = JSON.parse(readFileSync(`${root}/engines/opensips/templates/p1-trunks.example.json`, "utf8"));
    delete profile.routes;
    profile.trunks[0].caller_id = { allowed: ["1133334444"] };
    profile.media_profiles = {
      voz: { caller: "rtp", callee: "rtp", allowed_codecs: ["PCMA", "G729"], preferred_codecs: ["PCMA"] },
      alternativo: { caller: "rtp", callee: "rtp", telephone_event: false },
    };
    const keep = { filter: { source: "original", kind: "any" }, manipulation: { source: "original", kind: "keep" } };
    profile.routing_v2 = { routes: [{
      id: "laboratorio", name: "RC.2 de laboratório", description: "", enabled: true, priority: 10, period: {},
      direction: "outbound", inbound: "pbx", target: { trunk: "operator_a" }, media_profile: "voz", a: keep, b: keep,
    }] };
    const source = await page.request.post("/api/v1/config/drafts", {
      headers, data: { profile, description: "Perfil legado de laboratório" },
    });
    assert.equal(source.status(), 201);
    const baseline = await source.json();

    await page.getByRole("button", { name: "Gerenciador de rotas" }).press("Enter");
    const selector = page.getByRole("combobox", { name: "Engine do perfil voz" });
    await selector.waitFor();
    assert.equal((await page.request.get("/api/v1/media/transcoding/instances")).status(), 401);
    const diagnostics = page.waitForResponse((response) => response.url().endsWith("/api/v1/media/transcoding/instances"));
    await page.getByRole("button", { name: "Consultar diagnóstico das instâncias" }).press("Enter");
    const diagnosticResponse = await diagnostics;
    assert.equal(diagnosticResponse.status(), 200);
    const { instances } = await diagnosticResponse.json();
    assert.deepEqual(instances.map(({ engine }) => engine), ["standard", "luminor_optimized"]);
    assert(instances.every(({ startup_verified, status }) => !startup_verified &&
      ["not_installed", "status_unavailable"].includes(status)));
    assert.deepEqual(await selector.locator("option").allTextContents(), ["STANDARD ENGINE", "LUMINOR OPTIMIZED ENGINE"]);
    assert.equal(await selector.inputValue(), "standard");
    await selector.selectOption("luminor_optimized");
    await page.getByLabel("Descrição da revisão").fill("Escolha RC.2 pelo console");
    const created = page.waitForResponse((response) =>
      response.url().endsWith("/api/v1/config/drafts") && response.request().method() === "POST");
    await page.getByRole("button", { name: "Compilar e criar rascunho" }).press("Enter");
    const draftResponse = await created;
    assert.equal(draftResponse.status(), 201);
    const draft = await draftResponse.json();
    await page.getByText(`Rascunho #${draft.id} criado.`, { exact: true }).waitFor();
    await page.getByRole("button", { name: "Validar com a engine" }).press("Enter");
    await page.getByText("Validação aprovada.").waitFor();
    assert.equal(await page.getByRole("button", { name: `Publicar revisão #${draft.id}` }).count(), 0);

    await page.getByLabel("NAP Origem da simulação").selectOption("pbx");
    await page.getByLabel("Número A recebido").fill("1133334444");
    await page.getByLabel("Número B recebido").fill("7000");
    const simulated = page.waitForResponse((response) => response.url().endsWith("/api/v1/routing/simulate-v2"));
    await page.getByRole("button", { name: "Simular revisão" }).press("Enter");
    const simulation = await (await simulated).json();
    assert.equal(simulation.decision.requested_transcoding_engine, "luminor_optimized");
    assert.equal(simulation.decision.artifact_sha256, draft.opensips_sha256);
    await page.getByText("Engine solicitada", { exact: true }).last().waitFor();
    await page.locator("dd").getByText("LUMINOR OPTIMIZED ENGINE", { exact: true }).waitFor();

    await page.getByRole("button", { name: "Atualizar revisões" }).press("Enter");
    await page.getByRole("combobox", { name: "Revisão", exact: true }).selectOption(String(draft.id));
    await page.getByRole("button", { name: `Revisar rascunho RC.2 #${draft.id}` }).waitFor();
    assert.equal(await selector.inputValue(), "luminor_optimized");
    const persisted = await (await page.request.get(`/api/v1/config/versions/${draft.id}`, { headers })).json();
    const original = await (await page.request.get(`/api/v1/config/versions/${baseline.id}`, { headers })).json();
    assert.deepEqual(original.profile, profile);
    assert.deepEqual(persisted.profile, {
      ...profile,
      media_profiles: { ...profile.media_profiles, voz: { ...profile.media_profiles.voz, transcoding_engine: "luminor_optimized" } },
    });
    assert.equal(original.opensips_sha256, baseline.opensips_sha256);
    console.log("PASS: seleção, validação, simulação e reabertura no Chromium com PostgreSQL");
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
