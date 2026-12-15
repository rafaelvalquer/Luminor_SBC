import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { expect, test } from "@playwright/test";

const run = promisify(execFile);
const container = process.env.LUMINOR_CALL_TIMELINE_BROWSER_CONTAINER;
const withQuality = process.env.LUMINOR_CALL_TIMELINE_BROWSER_QUALITY === "1";
const withMedia = withQuality || process.env.LUMINOR_CALL_TIMELINE_BROWSER_MEDIA === "1";

test("Call Intelligence reúne o failover real do CDR e do Routing Trace", async ({ page }) => {
  test.skip(!container, "requer a fixture de failover com PostgreSQL e Management API reais");
  if (!container || !/^luminor-timeline-[0-9]{14}$/.test(container)) throw new Error("Contêiner de teste inválido");

  const identify = await run("docker", ["exec", container, "cat", "/run/luminor-timeline/identity.json"], { timeout: 5000 });
  const identity: { node: string; boot: string; logical_call: string } = JSON.parse(identify.stdout);
  const requests: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/v1/auth/login") {
      // The isolated fixture owns the real PostgreSQL sessions. The browser receives a placeholder.
      return route.fulfill({ json: {
        access_token: "timeline-browser",
        expires_at: new Date(Date.now() + 60_000).toISOString(),
        user: { username: "timeline-operator", role: "operator" },
      } });
    }
    const source = /^\/api\/v1\/call-intelligence\/calls\/(detail|routing|media)$/.exec(url.pathname)?.[1];
    if (!source || (source === "media" && !withMedia)) return route.fulfill({ status: 503 });
    expect(Object.fromEntries(url.searchParams)).toEqual(identity);
    requests.push(source);
    const reply = await run("docker", ["exec", container, "python3", "-B", "/src/lab/call_timeline_browser_fixture.py", source], { timeout: 5000 });
    const result = JSON.parse(reply.stdout);
    expect(result.status).toBe(200);
    return route.fulfill({ status: result.status, json: result.body });
  });

  await page.goto("/");
  await page.getByLabel("Usuário").fill("timeline-operator");
  await page.getByLabel("Senha").fill("fixture");
  await page.getByRole("button", { name: "Entrar" }).click();
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Nó", { exact: true }).fill(identity.node);
  await page.getByLabel("Geração do OpenSIPS").fill(identity.boot);
  await page.getByLabel("Luminor Call ID").fill(identity.logical_call);
  await page.getByRole("button", { name: "Consultar chamada" }).click();
  await expect(page.getByText("Encerrada", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Consultar linha do tempo" }).click();
  const timeline = page.getByRole("region", { name: "Linha do tempo da chamada" });
  const events = timeline.getByRole("table", { name: "Eventos da linha do tempo" });
  await expect(events.getByRole("row")).toHaveCount(10);
  const rows = await events.getByRole("row").allTextContents();
  const rejected = rows.findIndex((row) => row.includes("Fim · SIP 503"));
  const answered = rows.findIndex((row) => row.includes("Atendimento · SIP 200"));
  expect(rejected).toBeGreaterThan(0);
  expect(answered).toBeGreaterThan(rejected);

  await timeline.getByLabel("Categoria").selectOption("Roteamento");
  await expect(events.getByRole("row")).toHaveCount(3);
  await expect(events.getByRole("row").nth(1)).toContainText("Tentativa 1");
  await expect(events.getByRole("row").nth(2)).toContainText("Tentativa 2");
  await expect(events.getByRole("row").nth(2)).toContainText("SIP anterior 503");
  await page.getByRole("button", { name: "Consultar Routing Trace" }).click();
  const routes = page.getByRole("table", { name: "Decisões de roteamento por tentativa" }).getByRole("row");
  await expect(routes.nth(1)).toContainText("192.168.56.30:5060");
  await expect(routes.nth(2)).toContainText("192.168.56.31:5060");
  if (withMedia) {
    await page.getByRole("button", { name: "Consultar mídia por tentativa" }).click();
    const media = page.getByRole("table", { name: "Contadores de mídia da tentativa 2" });
    await expect(media.getByRole("row").nth(1).getByRole("cell")).toHaveText(["Entrada", "RTP", "8", "1376", "0"]);
    await expect(media.getByRole("row").nth(4).getByRole("cell"))
      .toHaveText(["Saída", "RTCP", withQuality ? "2" : "1", withQuality ? "60" : "8", "0"]);
    await expect(page.getByRole("table", { name: "Contadores de mídia da tentativa 1" })).toHaveCount(withQuality ? 1 : 0);
    await expect(page.getByRole("table", { name: "Qualidade RTCP da tentativa 1" })).toHaveCount(0);
    if (withQuality) {
      const quality = page.getByRole("table", { name: "Qualidade RTCP da tentativa 2" });
      const rows = quality.getByRole("row");
      await expect(rows.nth(1).getByRole("cell")).toHaveText(["Saída", "1", "20 ms", "6%", /[0-9]+(?:,[0-9]+)? ms/, /[1-5](?:,[0-9])?/]);
      await expect(rows.nth(2).getByRole("cell")).toHaveText(["Entrada", "1", "25 ms", "9%", /[0-9]+(?:,[0-9]+)? ms/, /[1-5](?:,[0-9])?/]);
    }
    await timeline.getByLabel("Categoria").selectOption("Mídia");
    await expect(events.getByRole("row")).toHaveCount(withQuality ? 3 : 2);
    const answeredMedia = events.getByRole("row").filter({ hasText: "Tentativa 2" });
    await expect(answeredMedia).toContainText("Medição final de mídia");
    await expect(answeredMedia).toContainText("Informativa");
  }
  expect(requests).toEqual(withMedia ? ["detail", "routing", "media"] : ["detail", "routing"]);
});
