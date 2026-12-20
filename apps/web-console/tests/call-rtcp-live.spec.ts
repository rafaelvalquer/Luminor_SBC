import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { expect, test } from "@playwright/test";

const run = promisify(execFile);
const container = process.env.LUMINOR_RTCP_BROWSER_CONTAINER;

test("Call Intelligence exibe o histórico RTCP gravado pela captura real", async ({ page }) => {
  test.skip(!container, "requer a fixture RTCP com PostgreSQL e Management API reais");
  if (!container || !/^luminor-rtcp-browser-[0-9]{14}$/.test(container)) throw new Error("Contêiner de teste inválido");
  const identify = await run("docker", ["exec", container, "cat", "/run/luminor-timeline/identity.json"], { timeout: 5000 });
  const identity: { node: string; boot: string; logical_call: string } = JSON.parse(identify.stdout);
  const requests: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/v1/auth/login") {
      return route.fulfill({ json: {
        access_token: "rtcp-fixture-session",
        expires_at: new Date(Date.now() + 60_000).toISOString(),
        user: { username: "fixture-rtcp-operator", role: "operator" },
      } });
    }
    const path = url.pathname;
    const source = path.endsWith("/media/rtcp") ? "rtcp" :
      /^\/api\/v1\/call-intelligence\/calls\/(detail|media)$/.exec(path)?.[1];
    if (!source) return route.fulfill({ status: 503 });
    expect(Object.fromEntries(url.searchParams)).toEqual(source === "rtcp" ? { ...identity, attempt: "2" } : identity);
    requests.push(source);
    const response = await run("docker", ["exec", container, "python3", "-B", "/src/lab/call_rtcp_console_fixture.py", source],
      { timeout: 5000 });
    const result = JSON.parse(response.stdout);
    expect(result.status).toBe(200);
    return route.fulfill({ status: result.status, json: result.body });
  });
  await page.goto("/");
  await page.getByLabel("Usuário").fill("fixture-rtcp-operator");
  await page.getByLabel("Senha").fill("fixture");
  await page.getByRole("button", { name: "Entrar" }).click();
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Nó", { exact: true }).fill(identity.node);
  await page.getByLabel("Geração do OpenSIPS").fill(identity.boot);
  await page.getByLabel("Luminor Call ID").fill(identity.logical_call);
  await page.getByRole("button", { name: "Consultar chamada" }).click();
  await page.getByRole("button", { name: "Consultar mídia por tentativa" }).click();
  expect(requests).toEqual(["detail", "media"]);
  await page.getByRole("button", { name: "Consultar histórico RTCP da tentativa 2" }).click();
  const history = page.getByRole("table", { name: "Histórico RTCP da tentativa 2" });
  await expect(history.getByRole("row")).toHaveCount(9);
  await expect(history.getByRole("cell", { name: "SR", exact: true })).toHaveCount(4);
  await expect(history.getByRole("cell", { name: "RR", exact: true })).toHaveCount(4);
  await expect(history).toContainText("ticks RTP");
  await expect(history).toContainText("Perda acumulada");
  expect(requests).toEqual(["detail", "media", "rtcp"]);
});
