const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createRequire } = require("node:module");
const { resolve } = require("node:path");
const consoleRequire = createRequire(resolve(__dirname, "../apps/web-console/package.json"));
const { chromium } = consoleRequire("playwright");

async function verify() {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROME_EXECUTABLE });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(12000);
    await page.goto("http://127.0.0.1:8080/");
    await page.getByLabel("Usuário", { exact: true }).fill("admin");
    await page.getByLabel("Senha", { exact: true }).fill(readFileSync(0, "utf8").trim());
    const telemetry = process.env.LUMINOR_LAB_BROWSER_MEDIA_STREAM === "1"
      ? page.waitForResponse((reply) => reply.url().endsWith("/api/v1/media/metrics/stream"))
      : null;
    await page.getByRole("button", { name: "Entrar", exact: true }).click();
    if (telemetry) {
      const response = await telemetry;
      assert.equal(response.status(), 200);
      assert.match(response.headers()["content-type"], /^text\/event-stream/);
      assert.match(response.request().headers().authorization ?? "", /^Bearer /);
      const panel = page.getByRole("region", { name: "Telemetria de mídia" });
      await panel.getByRole("status").filter({ hasText: "Telemetria de mídia indisponível" }).waitFor();
      assert.equal(await panel.locator("dd").count(), 0);
      console.log("PASS: Chromium received the authenticated SSE and showed unavailable media without numeric values");
    }
    const listing = page.waitForResponse((reply) => reply.url().endsWith("/api/v1/config/versions"));
    await page.getByRole("button", { name: "Gerenciador de rotas", exact: true }).click();
    const versions = await (await listing).json();
    const original = versions.find(({ description }) => description === "Routing V2 direct egress");
    await page.locator("select").first().selectOption(String(original.id));
    await page.getByRole("button", { name: "Editar política de operator-direct", exact: true }).click();
    const b = page.getByRole("group", { name: "Número B no egresso" });
    const expression = "/^([0-9]{8})$/67$1/";
    await b.getByLabel("Tipo de manipulação", { exact: true }).selectOption("regex");
    await b.getByLabel("Expressão de substituição", { exact: true }).fill(expression);
    const refreshed = page.waitForResponse((reply) => reply.url().endsWith("/api/v1/config/versions"));
    await page.getByRole("button", { name: "Atualizar revisões", exact: true }).click();
    assert.equal((await refreshed).status(), 200);
    assert.equal(await page.locator("select").first().inputValue(), String(original.id));
    assert.equal(await b.getByLabel("Expressão de substituição", { exact: true }).inputValue(), expression);
    await page.getByRole("button", { name: "Aplicar política ao rascunho", exact: true }).click();
    await page.getByLabel("Descrição da revisão").fill("Aceite Chromium da NAP direta");
    const created = page.waitForResponse((reply) => reply.url().endsWith("/api/v1/config/drafts"));
    await page.getByRole("button", { name: "Compilar e criar rascunho", exact: true }).click();
    const draft = await created;
    assert.equal(draft.status(), 201);
    const revision = await draft.json();
    assert.notEqual(revision.id, original.id);
    const payload = draft.request().postDataJSON().profile.egress_number_policies["operator-direct"];
    assert.equal(payload.a.mode, "compose");
    assert.equal(Object.hasOwn(payload.a.manipulation, "source"), false);
    assert.equal(payload.b.manipulation.expression, expression);

    await page.getByLabel("NAP Origem da simulação").selectOption("pbx");
    await page.getByLabel("Número A recebido").fill("1133334444");
    await page.getByLabel("Número B recebido").fill("22040303");
    const calculated = page.waitForResponse((reply) => reply.url().endsWith("/api/v1/routing/simulate-v2"));
    await page.getByRole("button", { name: "Simular revisão", exact: true }).click();
    const simulation = await calculated;
    assert.equal(simulation.status(), 200);
    const { revision_id, decision } = await simulation.json();
    assert.equal(revision_id, revision.id);
    assert.equal(decision.artifact_sha256, revision.opensips_sha256);
    assert.equal(decision.profile_sha256, revision.profile_sha256);
    assert.deepEqual(decision.attempts.map(({ outbound, a, b }) => [outbound, a, b]),
      [["operator-direct", "2133334444", "6722040303"]]);
    assert.deepEqual(decision.attempts[0].expressions, [
      { side: "b", stage: "egress", expression, matched: true },
    ]);
    await page.getByText("Rota selecionada number-translation").waitFor();
    await page.getByText(expression, { exact: true }).waitFor();

    const grouped = versions.find(({ description }) => description === "Routing V2 group egress");
    await page.locator("select").first().selectOption(String(grouped.id));
    await page.getByRole("heading", { name: `Simulação da revisão #${grouped.id}` }).waitFor();
    await page.getByLabel("NAP Origem da simulação").selectOption("pbx");
    await page.getByLabel("Número A recebido").fill("1133334444");
    await page.getByLabel("Número B recebido").fill("22040303");
    const groupRequest = page.waitForResponse((reply) => reply.url().endsWith("/api/v1/routing/simulate-v2"));
    await page.getByRole("button", { name: "Simular revisão", exact: true }).click();
    const groupReply = await groupRequest;
    assert.equal(groupReply.status(), 200);
    const group = (await groupReply.json()).decision;
    assert.equal(group.artifact_sha256, grouped.opensips_sha256);
    assert.equal(group.profile_sha256, grouped.profile_sha256);
    assert.deepEqual(group.attempts.map(({ outbound, a, b }) => [outbound, a, b]),
      [["operator_a", "2133334444", "4422040303"]]);
    assert.equal(group.blocked_attempt.outbound, "operator_b");
    await page.getByRole("heading", { name: "Tentativa 2 bloqueada" }).waitFor();
    await page.getByText("operator_b · Número de egresso inválido").waitFor();

    await page.getByRole("button", { name: "Sair", exact: true }).click();
    await page.getByRole("button", { name: "Entrar", exact: true }).waitFor();
    console.log("PASS: Chromium, atualização de revisões preservou a ERE em edição, simulação individual e de grupo, logout");
  } finally {
    await browser.close();
  }
}

verify().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
