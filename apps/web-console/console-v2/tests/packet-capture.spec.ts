import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";

const routePath = "/api/v1/packet-captures";
const token = "capture-fixture-token";
const id = "a".repeat(32);
const pcap = Buffer.from("d4c3b2a1020004000000000000000000ffff000001000000", "hex");
const options = {
  node: "lab", allow_full: false, profiles: ["sip", "rtp", "tcp", "general"],
  interfaces: [{ name: "vlan50", addresses: ["192.0.2.20/24"], up: true }, { name: "eth4", addresses: [], up: false },
    { name: "any", addresses: [], up: true }],
  limits: { default_seconds: 60, max_seconds: 300, default_bytes: 100_000_000, max_bytes: 500_000_000,
    total_bytes: 1_000_000_000, retention_seconds: 86400 },
};

async function login(page: Page, role = "admin") {
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: {
    access_token: token, expires_at: new Date(Date.now() + 120_000).toISOString(), user: { username: "suporte", role },
  } }));
  await page.goto("/");
  await page.getByLabel("Usuário").fill("suporte");
  await page.getByLabel("Senha", { exact: true }).fill("fixture");
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
}

test("inicia por teclado, retoma o histórico, para, baixa PCAP autenticado e exclui", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(window, "showSaveFilePicker", { value: undefined }));
  await login(page);
  let state = "";
  let stopCount = 0;
  const input = { node: "lab", interface: "vlan50", profile: "sip", duration_seconds: 60, max_bytes: 100_000_000,
    filters: { source_ip: "192.0.2.10", port_from: 5061, port_to: 5062, protocol: "tcp" } };
  const capture = () => ({ ...input, id, owner_id: 9, status: state, size_bytes: state === "completed" ? pcap.length : 0,
    packets: state === "completed" ? 0 : undefined, dropped: state === "completed" ? 0 : undefined,
    created_at: "2026-12-15T15:00:00Z", started_at: "2026-12-15T15:00:00Z",
    ended_at: state === "completed" ? "2026-12-15T15:00:08Z" : null, expires_at: "2026-12-16T15:00:08Z",
    reason: state === "completed" ? "user_stop" : state === "expired" ? "retention_expired" : null, downloadable: state === "completed" });
  await page.route(`**${routePath}**`, (route) => {
    const req = route.request();
    const url = new URL(req.url());
    expect(req.headers()["authorization"]).toBe(`Bearer ${token}`);
    expect(url.search).toBe("");
    if (url.pathname === `${routePath}/options`) return route.fulfill({ json: options });
    if (url.pathname === `${routePath}/${id}/stop`) {
      expect(req.method()).toBe("POST");
      stopCount++;
      state = "completed";
      return route.fulfill({ json: capture() });
    }
    if (url.pathname === `${routePath}/${id}/download`) {
      expect(req.method()).toBe("GET");
      return route.fulfill({ contentType: "application/vnd.tcpdump.pcap", body: pcap });
    }
    if (url.pathname === `${routePath}/${id}`) {
      if (req.method() === "DELETE") {
        state = "";
        return route.fulfill({ status: 204 });
      }
      return route.fulfill({ json: capture() });
    }
    if (req.method() === "POST") {
      expect(req.postDataJSON()).toEqual(input);
      state = "running";
      return route.fulfill({ status: 202, json: capture() });
    }
    return route.fulfill({ json: { captures: state ? [capture()] : [] } });
  });
  await page.getByRole("link", { name: "Packet Capture" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Packet Capture" })).toBeFocused();
  const network = page.getByLabel("Interface de rede");
  await expect(network.locator("option")).toHaveText(["Selecione a interface", "vlan50"]);
  await expect(page.getByLabel("Tipo de tráfego")).toHaveValue("sip");
  await expect(page.getByLabel("Tipo de tráfego").locator("option")).toHaveText(["Selecione o tipo de tráfego", "Somente SIP"]);
  await page.getByText("Interfaces observadas", { exact: true }).click();
  await expect(page.getByRole("row", { name: /eth4.*Inativa/ })).toBeVisible();
  await network.selectOption("vlan50");
  await expect(page.getByText(/Interface ativa.*192\.0\.2\.20/)).toBeVisible();
  await page.getByLabel("IP de origem").fill("192.0.2.10");
  await page.getByLabel("Início da faixa de portas").fill("5061");
  await page.getByRole("button", { name: "Iniciar captura" }).click();
  await expect(page.getByRole("alert")).toContainText("Preencha as duas portas");
  await page.getByLabel("Fim da faixa de portas").fill("5062");
  await page.getByLabel("Protocolo", { exact: true }).selectOption("tcp");
  await page.getByRole("button", { name: "Iniciar captura" }).press("Enter");
  await expect(page.getByRole("row", { name: /vlan50.*Em execução/ })).toBeVisible();
  await page.getByRole("link", { name: "Visão geral", exact: true }).click();
  await page.getByRole("link", { name: "Packet Capture" }).click();
  await expect(page.getByRole("row", { name: /vlan50.*Em execução/ })).toBeVisible();
  expect(stopCount).toBe(0);
  await page.getByRole("button", { name: "Parar", exact: true }).click();
  await expect(page.getByRole("row", { name: /8 s.*Concluída.*Parada pelo usuário/ })).toBeVisible();
  await page.getByLabel("Filtrar capturas").selectOption("active");
  await expect(page.getByText("Nenhum registro encontrado")).toBeVisible();
  await page.getByLabel("Filtrar capturas").selectOption("all");
  await page.getByRole("button", { name: "Detalhes", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("Pacotes descartados0");
  await page.keyboard.press("Escape");
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Baixar PCAP", exact: true }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe(`luminor-${id}.pcap`);
  expect(await readFile((await download.path())!)).toEqual(pcap);
  state = "expired";
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(page.getByRole("row", { name: /Expirada.*Retenção expirada/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Baixar PCAP", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Excluir", exact: true }).click();
  await expect(page.getByRole("button", { name: "Cancelar", exact: true })).toBeFocused();
  await expect(page.getByRole("dialog")).toContainText(id);
  await page.getByRole("button", { name: "Excluir PCAP", exact: true }).press("Enter");
  await expect(page.getByText("Nenhum registro encontrado")).toBeVisible();
});

test("expõe indisponibilidade e recusa sem habilitar o formulário", async ({ page }) => {
  await login(page);
  let status = 503;
  await page.route(`**${routePath}**`, (route) => route.fulfill({ status, json: {} }));
  await page.getByRole("link", { name: "Packet Capture" }).click();
  await expect(page.getByRole("alert")).toContainText("indisponível");
  status = 403;
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Seu papel não tem permissão");
  await expect(page.getByRole("button", { name: "Iniciar captura" })).toHaveCount(0);
});

test("omite navegação e solicitacões de captura de um operador", async ({ page }) => {
  let calls = 0;
  page.on("request", (event) => { if (event.url().includes(routePath)) calls++; });
  await login(page, "operator");
  await expect(page.getByRole("link", { name: "Packet Capture" })).toHaveCount(0);
  await page.evaluate(() => { location.hash = "#/packet-capture"; });
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeVisible();
  expect(calls).toBe(0);
});
