const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const { once } = require("node:events");
const { createRequire } = require("node:module");
const { resolve } = require("node:path");
const { createInterface } = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");

const consoleRequire = createRequire(resolve(__dirname, "../apps/web-console/package.json"));
const { chromium } = consoleRequire("playwright");
const { expect } = consoleRequire("@playwright/test");
const host = "luminor-sbc-lab";
const port = 19090;
const origin = `http://127.0.0.1:${port}`;
const password = randomBytes(24).toString("hex");

function response(page, endpoint, method) {
  return page.waitForResponse((reply) => reply.url() === `${origin}/api/v1/${endpoint}` &&
    reply.request().method() === method);
}

async function clickForJSON(page, button, endpoint, status) {
  const [reply] = await Promise.all([response(page, endpoint, "POST"), button.click()]);
  assert.equal(reply.status(), status, endpoint);
  return { reply, body: await reply.json() };
}

async function verifyBrowser() {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROME_EXECUTABLE });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(30000);
    await page.goto(origin);
    await page.getByLabel("Usuário", { exact: true }).fill("admin");
    await page.getByLabel("Senha", { exact: true }).fill(password);
    const { body: login } = await clickForJSON(page, page.getByRole("button", { name: "Entrar", exact: true }), "auth/login", 200);
    await page.getByRole("button", { name: "Gerenciador de rotas", exact: true }).click();
    const source = page.getByRole("option", { name: /Routing V2 browser source/ });
    await expect.poll(async () => {
      if (await source.count()) return true;
      await page.getByRole("button", { name: "Atualizar revisões" }).click();
      return false;
    }, { timeout: 60000 }).toBe(true);
    const revisionPicker = page.getByRole("combobox").filter({ has: source });
    await revisionPicker.selectOption(await source.getAttribute("value"));
    const authorization = { headers: { Authorization: `Bearer ${login.access_token}` } };
    const activeReply = await page.request.get(`${origin}/api/v1/config/deployments`, authorization);
    assert.equal(activeReply.status(), 200);
    const { active } = await activeReply.json();
    const baseline = active.revision_id;
    assert.ok(baseline > 0);
    const activeRevision = (id) => page.getByText(`Última revisão aplicada: #${id}`, { exact: true });
    await activeRevision(baseline).waitFor();

    await page.getByRole("button", { name: "Editar política de operator_b", exact: true }).click();
    await page.getByRole("group", { name: "Número B no egresso" }).getByLabel("Prepend · prefixo", { exact: true }).fill("96");
    await page.getByRole("button", { name: "Aplicar política ao rascunho", exact: true }).click();
    await page.getByLabel("Descrição da revisão").fill("Routing V2 browser draft");
    const { body: draft } = await clickForJSON(page, page.getByRole("button", { name: "Compilar e criar rascunho" }), "config/drafts", 201);

    await page.getByLabel("NAP Origem da simulação").selectOption("pbx");
    await page.getByLabel("Número A recebido").fill("6000");
    await page.getByLabel("Número B recebido").fill("7000");
    const { body: simulation } = await clickForJSON(page, page.getByRole("button", { name: "Simular revisão" }), "routing/simulate-v2", 200);
    assert.equal(simulation.revision_id, draft.id);
    assert.equal(simulation.decision.profile_sha256, draft.profile_sha256);
    assert.equal(simulation.decision.artifact_sha256, draft.opensips_sha256);
    assert.deepEqual(simulation.decision.attempts.map(({ a, b, uri }) => [a, b, uri]),
      [["6100", "967000", "sip:967000@192.168.56.31:5060"]]);
    await page.getByText("Rota selecionada publish-ab").waitFor();

    const { body: validation } = await clickForJSON(page, page.getByRole("button", { name: "Validar com a engine" }), "config/validate", 200);
    assert.equal(validation.result, "approved");
    assert.equal(validation.revision_id, draft.id);
    await page.getByRole("heading", { name: `Comparação com a revisão #${baseline}` }).waitFor();
    await page.getByText("A aplicação exige reinício da sinalização.").waitFor();
    const publish = page.getByRole("button", { name: `Publicar revisão #${draft.id}` });
    await expect(publish).toBeDisabled();
    await page.getByLabel("Autorizar reinício da sinalização para esta operação").check();
    const { body: publication, reply } = await clickForJSON(page, publish, "config/publish", 202);
    assert.equal(publication.status, "pending");
    assert.equal(reply.request().postDataJSON().expected_active_deployment_id, active.id);
    assert.equal(reply.request().postDataJSON().restart_authorized, true);
    const applied = (operation, revision) => page.getByRole("status").filter({
      has: page.getByText(`Operação #${operation} · Revisão #${revision}`, { exact: true }),
    }).getByText("Revisão aplicada.", { exact: true });
    await activeRevision(draft.id).waitFor({ timeout: 90000 });
    await applied(publication.id, draft.id).waitFor();

    const rollback = page.getByRole("button", { name: `Restaurar revisão #${baseline}` });
    await expect(rollback).toBeDisabled();
    await page.getByLabel("Autorizar reinício da sinalização para restauração").check();
    const restored = await clickForJSON(page, rollback, "config/rollback", 202);
    assert.equal(restored.body.status, "pending");
    assert.equal(restored.reply.request().postDataJSON().expected_active_deployment_id, publication.id);
    assert.equal(restored.reply.request().postDataJSON().restart_authorized, true);
    await activeRevision(baseline).waitFor({ timeout: 120000 });
    await applied(restored.body.id, baseline).waitFor();

    const [logout] = await Promise.all([
      response(page, "auth/logout", "POST"),
      page.getByRole("button", { name: "Sair", exact: true }).click(),
    ]);
    assert.equal(logout.status(), 204);
    await page.getByRole("button", { name: "Entrar", exact: true }).waitFor();
    const revoked = await page.request.get(`${origin}/api/v1/config/deployments`, authorization);
    assert.equal(revoked.status(), 401);
    console.log("PASS: Chromium, rascunho, simulação, validação, comparação, publicação, rollback e sessão revogada");
  } finally {
    await browser.close();
  }
}

async function confirmForward(tunnel) {
  const lines = createInterface({ input: tunnel.stderr });
  try {
    for await (const line of lines) {
      if (line.includes(`Local forwarding listening on 127.0.0.1 port ${port}.`)) {
        tunnel.stderr.resume();
        return;
      }
    }
    throw new Error("SSH did not confirm the local port forward");
  } finally {
    lines.close();
  }
}

async function main() {
  const command = process.argv[2];
  if (!command) throw new Error("Provide the SSH command that starts the isolated systemd suite");
  const ssh = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=10"];
  const lab = spawn("ssh", [...ssh, host, command], { stdio: ["pipe", "pipe", "inherit"] });
  const exited = once(lab, "exit");
  lab.stdin.on("error", () => {});
  lab.stdin.write(`${password}\n`);
  let tunnel;
  let browserError;
  try {
    for await (const line of createInterface({ input: lab.stdout })) {
      const match = /^BROWSER_SOCKET (\/var\/lib\/luminor-routing-v2\.[A-Za-z0-9]+\/browser\.sock)$/.exec(line);
      if (!match) {
        console.log(line);
        continue;
      }
      try {
        assert.equal(tunnel, undefined);
        tunnel = spawn("ssh", [...ssh, "-v", "-o", "ExitOnForwardFailure=yes", "-N",
          "-L", `127.0.0.1:${port}:${match[1]}`, host], { stdio: ["ignore", "ignore", "pipe"] });
        await Promise.race([confirmForward(tunnel), once(tunnel, "error").then(([error]) => { throw error; })]);
        for (let attempt = 0; ; attempt++) {
          const ready = await fetch(origin, { signal: AbortSignal.timeout(1000) }).then((result) => result.ok, () => false);
          if (ready) break;
          if (attempt === 19 || tunnel.exitCode !== null) throw new Error("The isolated console did not answer over SSH");
          await delay(500);
        }
        assert.equal(tunnel.exitCode, null);
        await verifyBrowser();
        lab.stdin.end("PASS\n");
      } catch (error) {
        browserError = error;
        lab.stdin.end("FAIL\n");
      }
    }
    const [code] = await exited;
    if (browserError) throw browserError;
    assert.equal(code, 0, "systemd suite");
    assert.ok(tunnel, "isolated console");
  } finally {
    lab.stdin.end();
    if (tunnel) tunnel.kill();
    if (lab.exitCode === null) lab.kill();
  }
}

main().catch((error) => {
  console.error(String(error.message).replaceAll(password, "[redacted]"));
  process.exitCode = 1;
});
