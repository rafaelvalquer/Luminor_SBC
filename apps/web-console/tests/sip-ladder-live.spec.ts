import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { promisify } from "node:util";
import { expect, test } from "@playwright/test";

const run = promisify(execFile);
const container = process.env.LUMINOR_SIP_LADDER_BROWSER_CONTAINER;
const withDiagnostic = process.env.LUMINOR_SIP_LADDER_BROWSER_DIAGNOSTIC === "1";
const withExport = process.env.LUMINOR_SIP_LADDER_BROWSER_EXPORT === "1";

test("SIP Ladder apresenta failover e re-INVITE a partir da API e do PostgreSQL reais", async ({ page }) => {
  test.skip(!container, "requer o laboratório isolado com as duas chamadas de referência");
  if (!container || !/^luminor-ladder-[a-z0-9-]+$/.test(container)) throw new Error("Contêiner de teste inválido");
  // The disposable container owns the synthetic RBAC credential. The browser
  // receives only a fixture login and every Ladder request goes to the real API.
  let detail: string | undefined;
  let exported: string | undefined;
  let exportRequests = 0;
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/v1/auth/login") {
      return route.fulfill({ json: { access_token: "ladder-lab", expires_at: new Date(Date.now() + 60_000).toISOString(),
        user: { username: "ladder-browser", role: "operator" } } });
    }
    const traceExport = /^\/api\/v1\/sip-traces\/[a-f0-9]{64}\/export$/.test(url.pathname);
    if (!/^\/api\/v1\/sip-traces(?:\/[a-f0-9]{64})?$/.test(url.pathname) && !(withExport && traceExport)) {
      return route.fulfill({ status: 503 });
    }
    const reply = await run("docker", ["exec", container, "curl", "-fsS", "--max-time", "5",
      "-H", "@/lab/e2e-header", `http://127.0.0.1:8080${url.pathname}${url.search}`], { timeout: 7_000 });
    if (traceExport) {
      exportRequests++;
      expect(url.search).toBe("");
      exported = reply.stdout;
    } else if (/^\/api\/v1\/sip-traces\/[a-f0-9]{64}$/.test(url.pathname)) {
      detail = reply.stdout;
    }
    return route.fulfill({ status: 200, contentType: "application/json", body: reply.stdout });
  });
  await page.goto("/");
  await page.getByLabel("Usuário").fill("ladder-browser");
  await page.getByLabel("Senha", { exact: true }).fill("teste-local");
  await page.getByRole("button", { name: "Entrar" }).click();
  await page.getByRole("button", { name: "SIP Ladder" }).click();
  const captured = page.getByRole("button", { name: /Abrir ladder/ });
  await expect(captured).toHaveCount(withDiagnostic ? 3 : 2);
  await captured.last().click();
  await expect(page.getByRole("row", { name: /Destino 1 → SBC.*INVITE.*503/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Destino 2 → SBC.*INVITE.*200/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Desfecho registrado no CDR" })).toBeVisible();
  if (withExport) {
    expect(exportRequests).toBe(0);
    const downloadReady = page.waitForEvent("download");
    await page.getByRole("button", { name: "Exportar captura JSON" }).click();
    const download = await downloadReady;
    expect(download.suggestedFilename()).toBe("luminor-sip-trace.json");
    const bytes = await readFile((await download.path())!);
    expect(exportRequests).toBe(1);
    expect(exported).toBeDefined();
    expect(bytes).toEqual(Buffer.from(exported!, "utf8"));
    const result = JSON.parse(exported!);
    const displayed = JSON.parse(detail!);
    expect(result.trace).toEqual(displayed.trace);
    expect(result.messages).toEqual(displayed.messages);
    expect(result.milestones).toEqual(displayed.milestones);
    expect(result.next).toBe("");
    expect(result.messages.some((message: { attempt: number; status: number }) => message.attempt === 1 && message.status === 503)).toBe(true);
    expect(result.messages.some((message: { attempt: number; status: number }) => message.attempt === 2 && message.status === 200)).toBe(true);
    await download.saveAs(test.info().outputPath("exported-trace.json"));
    console.log(`SIP_TRACE_EXPORT_LIVE messages=${result.messages.length} milestones=${result.milestones.length} bytes=${bytes.length} sha256=${createHash("sha256").update(bytes).digest("hex")} export_requests=${exportRequests}`);
  }
  if (withDiagnostic) {
    await expect(page.getByRole("row", { name: /SBC → Destino 2.*BYE/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Sentido indeterminado/ })).toHaveCount(0);
    await expect(page.getByText("bytes SIP", { exact: false })).toHaveCount(0);
  }
  await page.getByRole("button", { name: "Voltar às capturas" }).click();
  if (withDiagnostic) {
    await captured.nth(1).click();
    await expect(page.getByRole("row", { name: /Destino 2 → SBC.*INVITE.*200/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Sentido indeterminado/ })).toHaveCount(0);
    await expect(page.getByRole("row", { name: /Destino 1 → SBC.*INVITE.*503/ }))
      .toContainText(/UDP · [1-9][0-9]* bytes SIP/);
    await page.getByRole("button", { name: "Voltar às capturas" }).click();
  }
  await captured.first().click();
  await expect(page.getByRole("row", { name: /SBC → Destino 1.*INVITE.*488/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Sentido indeterminado/ })).toHaveCount(0);
  await expect(page.getByText("bytes SIP", { exact: false })).toHaveCount(0);
});
