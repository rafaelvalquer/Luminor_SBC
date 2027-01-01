import { expect, test, type Page } from "@playwright/test";
import { resolve } from "node:path";

const now = new Date("2026-12-14T17:06:12Z");
const at = (minutes: number) => new Date(now.getTime() - minutes * 60_000).toISOString();
const names = [
  ["opensips", "OpenSIPS"], ["standard", "RTPengine Standard"], ["w2", "RTPengine W2"],
  ["api", "Management API"], ["agent", "Node Agent"], ["postgresql", "PostgreSQL"],
];
const mediaUnit = "luminor-sbc-media.service";
const event = (kind: string, minutes: number, reason: string, unit?: string, current?: string) =>
  ({ kind, observed_at: at(minutes), reason, unit, current });
const recent = event("unit_restarted", 3, "systemd_invocation_changed", mediaUnit);
const sampleEvents = [
  event("state_observed", 2, "ng_probe_failed", mediaUnit, "degraded"),
  recent,
  event("observation_gap", 4, "agent_resumed"),
  event("node_restarted", 8, "linux_boot_id_changed"),
  event("unit_restarted", 90, "systemd_invocation_changed", mediaUnit),
];

function service(id: string, label: string, health: string) {
  return { id, label, health, process: health === "unknown" ? "unknown" : "running",
    probe: health === "degraded" || health === "unavailable" ? "failed" : health === "healthy" ? "responding" : health };
}

function operational(health = "healthy", minutes = 0, includeAll = true) {
  return { sampled_at: at(minutes), window_start: at(60), points: [], trunks: [],
    health: (includeAll ? names : names.slice(0, 1)).map(([id, label]) => service(id, label, id === "w2" ? health : "healthy")) };
}

function history(options: { stale?: boolean; storage?: boolean; truncated?: boolean; incident?: boolean; missingIncidents?: boolean } = {}) {
  return {
    observed_at: at(0), stale: options.stale ?? false, storage_available: options.storage ?? true, history_truncated: options.truncated ?? false,
    components: [],
    history: sampleEvents,
    standard_media: { storage_available: true, components: [], history: [recent], history_truncated: false },
    operations: { node: "fixture", storage_available: options.storage ?? true, incidents_truncated: options.truncated ?? false, availability: [],
      incidents: options.missingIncidents ? undefined : options.incident ? [{
        id: "open-media", unit: mediaUnit, status: "open", severity: "warning", initial_state: "healthy", final_state: "degraded",
        started_at: at(2), last_occurrence_at: at(0), observed_ms: 120000, reason: "ng_probe_failed", latest_evidence: "ng_probe_failed",
      }] : [] },
  };
}

async function open(page: Page, overview: () => object | number, snapshot: () => object | number, role = "viewer") {
  await page.clock.install({ time: now });
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    const result = path.endsWith("/auth/login") ? { access_token: "health-test", expires_at: at(-10), user: { username: "noc", role } } :
      path.endsWith("/system/overview") ? overview() : path.endsWith("/system/health/history") ? snapshot() : 503;
    await route.fulfill(typeof result === "number" ? { status: result, json: {} } : { json: result });
  });
  await page.goto("/#/health");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("dados-ilustrativos");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("heading", { name: "Health Intelligence", exact: true })).toBeVisible();
}

test("expõe estados e distingue cobertura incompleta e dados antigos", async ({ page }) => {
  let overview: object | number = operational();
  await open(page, () => overview, () => history());
  const banner = page.getByRole("region", { name: "Situação operacional" });
  const update = page.getByRole("button", { name: "Atualizar", exact: true });
  await expect(banner).toContainText("Saudável");
  await expect(page.getByRole("region", { name: "Incidentes abertos" })).toContainText("0");
  for (const [value, expected] of [
    [operational("degraded"), "Atenção"], [operational("unavailable"), "Indisponibilidade observada"],
    [operational("unknown"), "Parcial"], [operational("healthy", 0, false), "Parcial"],
    [operational("disabled"), "Saudável"], [operational("healthy", 2), "Desconhecido"],
  ] as const) {
    overview = value;
    await expect(update).not.toHaveAttribute("aria-busy", "true");
    await update.click();
    await expect(banner).toContainText(expected);
  }
  overview = 503;
  await expect(update).not.toHaveAttribute("aria-busy", "true");
  await update.click();
  await expect(page.getByText("A última coleta continua visível e pode estar desatualizada.")).toBeVisible();
  await expect(page.getByRole("row", { name: /RTPengine W2/ })).toBeVisible();
});

test("período, cobertura, detalhes e diagnóstico compartilham a consulta", async ({ page }) => {
  let response: object | number = history({ incident: true, truncated: true, storage: false });
  const requests: string[] = [];
  page.on("request", (request) => { if (request.url().endsWith("/system/health/history")) requests.push(request.url()); });
  await open(page, () => operational("degraded"), () => response);
  const issues = page.getByRole("table", { name: "Serviços que precisam de atenção" });
  await expect(issues.getByRole("row", { name: /RTPengine W2.*Degradado/ }).locator("time")).toHaveAttribute("datetime", at(2));
  const trace = page.getByRole("region", { name: "Linha do tempo da saúde" });
  await expect(trace.getByText("Serviço reiniciado", { exact: true })).toHaveCount(1);
  await page.getByLabel("Período dos acontecimentos").selectOption("24");
  await expect(trace.getByText("Serviço reiniciado", { exact: true })).toHaveCount(2);
  await expect(page.getByText("Cobertura parcial no período selecionado.")).toBeVisible();
  await expect(page.getByText("Histórico ou incidentes com retenção limitada.")).toBeVisible();
  await expect(page.getByText("Persistência dos incidentes indisponível.", { exact: true })).toBeVisible();
  const details = page.getByRole("button", { name: "Ver detalhes de RTPengine W2" });
  await details.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Detalhes · RTPengine W2" })).toContainText("Sem resposta");
  await page.keyboard.press("Escape");
  await expect(details).toBeFocused();
  await page.getByText("Histórico e diagnóstico detalhado", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "Histórico de saúde", exact: true })).toBeVisible();
  expect(requests).toHaveLength(1);
  response = history({ stale: true, missingIncidents: true });
  await page.getByText("Histórico e diagnóstico detalhado", { exact: true }).click();
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(page.getByText("Histórico desatualizado.", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Incidentes abertos" })).toContainText("—");
  await expect(issues.locator("time")).toHaveCount(0);
  response = 403;
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(page.getByText("Acesso restrito", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Incidentes abertos" })).toContainText("—");
});

test("consulta as duas fontes automaticamente e pelo botão", async ({ page }) => {
  const count = { overview: 0, history: 0 };
  await open(page, () => { count.overview++; return operational(); }, () => { count.history++; return history(); });
  await expect(page.getByRole("region", { name: "Estado geral" })).toContainText("Saudável");
  await expect(page.getByRole("region", { name: "Incidentes abertos" })).toContainText("0");
  expect(count).toEqual({ overview: 1, history: 1 });
  await page.clock.fastForward(16_000);
  await expect.poll(() => ({ ...count })).toEqual({ overview: 2, history: 2 });
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect.poll(() => ({ ...count })).toEqual({ overview: 3, history: 3 });
});

test("captura os temas e a versão móvel com dados ilustrativos", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await open(page, () => operational("degraded"), () => history({ incident: true }), "admin");
  await expect(page.getByRole("region", { name: "Situação operacional" })).toContainText("Atenção");
  const artifact = process.env.LUMINOR_HEALTH_SCREENSHOTS;
  if (artifact) {
    await page.locator(".v2-health-dashboard").evaluate((element) => {
      const label = document.createElement("p");
      label.textContent = "Captura de teste · dados ilustrativos";
      label.style.cssText = "font-size:.75rem;text-align:right;color:var(--muted)";
      element.append(label);
    });
  }
  for (const theme of ["dark", "light"] as const) {
    await page.getByLabel("Tema", { exact: true }).selectOption(theme);
    await expect(page.locator(".console-v2")).toHaveAttribute("data-theme", theme);
    if (artifact) await page.screenshot({ path: resolve(artifact, "health-" + theme + ".png"), fullPage: true });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("table", { name: "Saúde dos serviços" })).toBeVisible();
  expect(await page.locator("body").evaluate((body) => body.scrollWidth <= window.innerWidth + 2)).toBe(true);
  if (artifact) await page.screenshot({ path: resolve(artifact, "health-celular.png"), fullPage: true });
});
