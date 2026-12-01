import { expect, test, type Page } from "@playwright/test";

const token = "test-session";

async function simulateAPI(page: Page, settings: {
  role?: "admin" | "viewer";
  expiredRevisions?: boolean;
} = {}) {
  const role = settings.role ?? "admin";
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/v1/auth/login") {
      expect(request.method()).toBe("POST");
      const body = request.postDataJSON();
      if (body.password === "rejeitada") return route.fulfill({ status: 401 });
      expect(body).toEqual({ username: "operador-teste", password: "senha-ficticia", otp: "975310" });
      return route.fulfill({ json: {
        access_token: token,
        user: { username: "operador-teste", role },
        expires_at: new Date(Date.now() + 3600000).toISOString(),
      } });
    }
    expect(request.headers().authorization).toBe(`Bearer ${token}`);
    if (path === "/api/v1/system/status") return route.fulfill({ json: {
      healthy: true,
      units: [
        { unit: "luminor-sbc-signaling.service", active_state: "active", sub_state: "running" },
        { unit: "luminor-sbc-media.service", active_state: "active", sub_state: "running" },
      ],
    } });
    if (path === "/api/v1/media/sessions") {
      if (role === "viewer") return route.fulfill({ status: 403 });
      return route.fulfill({ json: { calls: ["sessao-de-teste"], limit: 1, limit_reached: true } });
    }
    if (path === "/api/v1/config/versions") {
      if (settings.expiredRevisions) return route.fulfill({ status: 401 });
      if (role === "viewer") return route.fulfill({ status: 403 });
      return route.fulfill({ json: [{ id: 12, created_at: "2026-12-01T09:00:00Z",
        description: "Rota de homologação", profile_sha256: "a".repeat(64) }] });
    }
    if (path === "/api/v1/network/interfaces") {
      if (role === "viewer") return route.fulfill({ status: 403 });
      return route.fulfill({ json: { interfaces: [{
        index: 1, name: "lo", mtu: 65536, flags: ["up", "loopback", "running"],
        addresses: [{ family: "ipv4", address: "127.0.0.1", prefix_length: 8 }],
      }] } });
    }
    if (path === "/api/v1/routing/simulate") {
      expect(request.method()).toBe("POST");
      const { number } = request.postDataJSON();
      expect(request.postDataJSON()).toEqual({ revision_id: 12, inbound: "pbx-lab", number });
      expect(["771234", "77234", "7812345", "781234", "(78)12.345", "(11)3245-1234"]).toContain(number);
      if (number === "(11)3245-1234") return route.fulfill({ json: { revision_id: 12, decision: {
        original_number: number, normalized_number: "+551132451234",
        ingress_normalization: { remove_characters: "-.()", number: "551132451234", e164: "+551132451234" },
        selected: { outbound: "e1", uri: "sip:+551132451234@192.168.56.30:5060" },
      } } });
      const routingNumber = number === "(78)12.345" ? "7812345" : number;
      const usesRegex = routingNumber.startsWith("78");
      const normalized = ({ "771234": "55234", "7812345": "345012" } as Record<string, string>)[routingNumber] ?? routingNumber;
      const applied = normalized !== routingNumber;
      const manipulation = usesRegex
        ? { regex_replace: { pattern: "^78([0-9]{2})([0-9]{3,4})$", replacement: "$20$1" }, applied }
        : { replace_prefix: { from: "771", to: "55" }, applied };
      return route.fulfill({ json: { revision_id: 12, decision: {
        original_number: number,
        normalized_number: normalized,
        ingress_normalization: routingNumber !== number ? { remove_characters: "-.()", number: routingNumber } : undefined,
        selected: { outbound: "e1", uri: `sip:${normalized}@192.168.56.30:5060`,
          manipulation },
      } } });
    }
    if (path === "/api/v1/auth/logout") {
      expect(request.method()).toBe("POST");
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ status: 404 });
  });
}

async function signIn(page: Page) {
  await page.getByLabel("Usuário").fill("operador-teste");
  await page.getByLabel("Senha").fill("senha-ficticia");
  await page.getByLabel("Código TOTP").fill("975310");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeVisible();
}

test("login com OTP, dados do relay, revisão, simulação e logout", async ({ page }) => {
  await simulateAPI(page);
  await page.goto("/");
  await signIn(page);
  await expect(page.getByText("OpenSIPS")).toBeVisible();
  await expect(page.getByText("RTPengine", { exact: true })).toBeVisible();
  await expect(page.getByText("≥ 1", { exact: true })).toBeVisible();
  await expect(page.getByText(/contagem é parcial/)).toBeVisible();
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);

  await page.getByRole("button", { name: "Rede" }).click();
  await expect(page.getByText("127.0.0.1/8", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Revisões" }).press("Enter");
  await expect(page.getByRole("cell", { name: "Rota de homologação" })).toBeVisible();
  await page.getByRole("button", { name: "Simulador de rotas" }).click();
  await page.getByLabel("Revisão", { exact: true }).fill("12");
  await page.getByLabel("Trunk de ingresso").fill("pbx-lab");
  await page.getByLabel("Número recebido").fill("771234");
  await page.getByRole("button", { name: "Simular", exact: true }).click();
  await expect(page.getByText("771234 → 55234")).toBeVisible();
  await expect(page.getByText("771 → 55", { exact: true })).toBeVisible();
  await expect(page.getByText("sip:55234@192.168.56.30:5060")).toBeVisible();
  await page.getByLabel("Número recebido").fill("77234");
  await page.getByRole("button", { name: "Simular", exact: true }).click();
  await expect(page.getByText("Prefixo 771 ausente")).toBeVisible();
  await expect(page.getByText("77234 → 77234")).toBeVisible();
  await page.getByLabel("Número recebido").fill("7812345");
  await page.getByRole("button", { name: "Simular", exact: true }).click();
  await expect(page.getByText("7812345 → 345012")).toBeVisible();
  await expect(page.getByText("^78([0-9]{2})([0-9]{3,4})$ → $20$1", { exact: true })).toBeVisible();
  await page.getByLabel("Número recebido").fill("781234");
  await page.getByRole("button", { name: "Simular", exact: true }).click();
  await expect(page.getByText("781234 → 781234")).toBeVisible();
  await expect(page.getByText("(sem correspondência)", { exact: true })).toBeVisible();
  await page.getByLabel("Número recebido").fill("(78)12.345");
  await page.getByRole("button", { name: "Simular", exact: true }).click();
  await expect(page.getByText("(78)12.345 → 345012")).toBeVisible();
  await expect(page.getByText("Após remover separadores", { exact: true })).toBeVisible();
  await expect(page.getByText("7812345", { exact: true })).toBeVisible();
  await page.getByLabel("Número recebido").fill("(11)3245-1234");
  await page.getByRole("button", { name: "Simular", exact: true }).click();
  await expect(page.getByText("Número E.164", { exact: true })).toBeVisible();
  await expect(page.getByText("sip:+551132451234@192.168.56.30:5060", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sair", exact: true }).click();
  await expect(page.getByText("Sessão encerrada.")).toBeVisible();
});

test("credencial recusada e papel de leitura sem acesso a mídia ou revisões", async ({ page }) => {
  await simulateAPI(page, { role: "viewer" });
  await page.goto("/");
  await page.getByLabel("Usuário").fill("operador-teste");
  await page.getByLabel("Senha").fill("rejeitada");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("alert")).toContainText("Credenciais inválidas");
  await expect(page.getByLabel("Senha")).toHaveValue("");
  await signIn(page);
  await expect(page.getByText("OpenSIPS")).toBeVisible();
  await expect(page.getByRole("alert")).toContainText("Seu papel não tem permissão");
  await page.getByRole("button", { name: "Revisões" }).click();
  await expect(page.getByRole("alert")).toContainText("Seu papel não tem permissão");
  await expect(page.getByRole("heading", { name: "Revisões" })).toBeFocused();
});

test("401 em leitura protegida remove a sessão em memória", async ({ page }) => {
  await simulateAPI(page, { expiredRevisions: true });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Revisões" }).click();
  await expect(page.getByText("Sua sessão expirou. Entre novamente.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Acessar o console" })).toBeVisible();
});
