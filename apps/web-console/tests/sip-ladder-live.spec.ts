import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { expect, test } from "@playwright/test";

const run = promisify(execFile);
const container = process.env.LUMINOR_SIP_LADDER_BROWSER_CONTAINER;
const withDiagnostic = process.env.LUMINOR_SIP_LADDER_BROWSER_DIAGNOSTIC === "1";

test("SIP Ladder apresenta failover e re-INVITE a partir da API e do PostgreSQL reais", async ({ page }) => {
  test.skip(!container, "requer o laboratório isolado com as duas chamadas de referência");
  if (!container || !/^luminor-ladder-[a-z0-9-]+$/.test(container)) throw new Error("Contêiner de teste inválido");
  // The disposable container owns the synthetic RBAC credential. The browser
  // receives only a fixture login and every Ladder request goes to the real API.
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/v1/auth/login") {
      return route.fulfill({ json: { access_token: "ladder-lab", expires_at: new Date(Date.now() + 60_000).toISOString(),
        user: { username: "ladder-browser", role: "operator" } } });
    }
    if (!/^\/api\/v1\/sip-traces(?:\/[a-f0-9]{64})?$/.test(url.pathname)) {
      return route.fulfill({ status: 503 });
    }
    const reply = await run("docker", ["exec", container, "curl", "-fsS", "--max-time", "5",
      "-H", "@/lab/e2e-header", `http://127.0.0.1:8080${url.pathname}${url.search}`], { timeout: 7_000 });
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
