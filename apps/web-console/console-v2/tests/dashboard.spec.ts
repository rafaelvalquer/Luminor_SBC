import { expect, test, type Page } from "@playwright/test";

const now = new Date("2026-12-14T19:00:00Z");
const observed = now.toISOString();
const token = "dashboard-fixture-token";
const openSIPS = "luminor-sbc-signaling.service";
const standard = "luminor-sbc-media-standard.service";

async function setup(page: Page, role = "admin") {
  await page.clock.install({ time: now });
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: {
    access_token: token, expires_at: new Date(now.getTime() + 600_000).toISOString(), user: { username: "noc", role },
  } }));
  await page.route("**/api/v1/system/status", (route) => route.fulfill({ json: {
    healthy: true, units: [{ unit: openSIPS, active_state: "active", sub_state: "running" }],
  } }));
}

async function login(page: Page) {
  await page.goto("/");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("fixture-password");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeVisible();
}

const cpuModes = ["user", "nice", "system", "idle", "irq", "softirq", "steal"];
function linuxSample(counters: number[]) {
  return [...cpuModes.map((mode, index) => `luminor_sbc_linux_cpu_ticks_total{mode="${mode}"} ${counters[index]}`),
    "luminor_sbc_linux_memory_total_bytes 1073741824", "luminor_sbc_linux_memory_available_bytes 536870912",
  ].join("\n");
}

test("dashboard distingue chamadas de mídia, mede CPU por delta e respeita a coleta de saúde", async ({ page }) => {
  await setup(page);
  let reads = 0;
  let secondSample = false;
  await page.route("**/api/v1/media/metrics", (route) => {
    expect(route.request().headers().authorization).toBe(`Bearer ${token}`);
    return route.fulfill({ contentType: "text/plain", body: ["luminor_sbc_rtpengine_sessions 24",
      "luminor_sbc_rtpengine_transcoded_media 4", "luminor_sbc_rtpengine_packets_per_second 2400"].join("\n") });
  });
  await page.route("**/api/v1/system/metrics", (route) => {
    reads++;
    return route.fulfill({ contentType: "text/plain", body: secondSample ?
      linuxSample([25, 0, 10, 165, 0, 0, 0]) : linuxSample([10, 0, 0, 90, 0, 0, 0]) });
  });
  await page.route("**/api/v1/sip/metrics", (route) => route.fulfill({ contentType: "text/plain",
    body: [100, 1, 13, 2, 0].map((value, index) => `luminor_sbc_sip_tm_transactions_${index + 2}xx_total ${value}`).join("\n"),
  }));
  await page.route("**/api/v1/system/health/history", (route) => route.fulfill({ json: {
    observed_at: observed, stale: true, components: [{ unit: openSIPS, process: "unknown", functional: "unknown" }],
    history: [{ kind: "observation_gap", observed_at: observed }],
    standard_media: {
      components: [{ unit: standard, process: "running", functional: "unavailable" }],
      history: [{ kind: "unit_restarted", unit: standard, observed_at: observed }],
    },
    operations: { node: "sbc-lab", observed_at: "2026-12-14T18:59:45Z", storage_available: true, incidents_truncated: false,
      incidents: [{ id: "fixture-incident", unit: openSIPS, severity: "critical", status: "open", last_occurrence_at: observed }],
      availability: [{ unit: openSIPS, from: "2026-12-14T18:57:20Z", through: "2026-12-14T18:59:45Z", available_ms: 120000, unavailable_ms: 15000, unknown_ms: 10000 }],
    },
  } }));
  await login(page);
  await expect(page.getByRole("region", { name: "Chamadas ativas" })).toContainText("Contagem de chamadas lógicas indisponível");
  await expect(page.getByRole("region", { name: "Sessões de mídia" })).toContainText("24");
  await expect(page.getByRole("region", { name: "Recursos do sistema" })).toContainText("512 MiB");
  await expect(page.getByText("CPU aguardando duas amostras", { exact: false })).toBeVisible();
  await expect(page.getByRole("list", { name: "Transações SIP por classe de resposta" })).toContainText("4xx");
  await expect(page.getByText("Coleta desatualizada")).toBeVisible();
  await expect(page.getByText("Lacuna de observação")).toBeVisible();
  await expect(page.getByRole("table", { name: "Saúde por componente" })
    .getByRole("row", { name: /RTPengine Standard/ })).toContainText("Indisponível");
  await expect(page.getByRole("region", { name: "Eventos de disponibilidade" })).toContainText("RTPengine Standard");
  await expect(page.getByRole("region", { name: "Incidentes reportados" })).toContainText("Incidente aberto");
  await expect(page.getByRole("table", { name: "Tempo observado por serviço" })).toContainText("120 s");
  await expect(page.getByRole("region", { name: "Incidentes reportados" }).locator("header time"))
    .toHaveAttribute("datetime", "2026-12-14T18:59:45Z");
  await expect(page.getByRole("table", { name: "Tempo observado por serviço" })).toContainText("até");
  secondSample = true;
  await page.clock.fastForward(16_000);
  await expect(page.getByRole("meter", { name: "CPU ocupada" })).toHaveAttribute("value", "25");
  await page.getByRole("link", { name: "Ajuda" }).click();
  const before = reads;
  await page.clock.fastForward(45_000);
  expect(reads).toBe(before);
});

test("contagem parcial conserva o limite inferior e passa a desatualizada após perda da coleta", async ({ page }) => {
  await setup(page);
  let healthy = true;
  await page.route("**/api/v1/media/sessions", (route) => route.fulfill(healthy ? { json: {
    calls: Array.from({ length: 64 }, (_, index) => `dialog-${index}`), limit: 64, limit_reached: true,
  } } : { status: 503, json: {} }));
  await login(page);
  const sessions = page.getByRole("region", { name: "Sessões de mídia" });
  await expect(sessions).toContainText("≥ 64");
  await expect(sessions).toContainText("Contagem parcial");
  await expect(page.getByText("Indisponível no inventário")).toHaveCount(2);
  healthy = false;
  await page.getByRole("button", { name: "Atualizar" }).click();
  await expect(sessions).toContainText("Desatualizado");
  await expect(sessions).toContainText("≥ 64");
  await expect(page.getByRole("region", { name: "Recursos do sistema" })).toContainText("Fonte indisponível");
});

test("perfil de consulta não inicia coletas restritas ao operador", async ({ page }) => {
  await setup(page, "viewer");
  const restricted: string[] = [];
  page.on("request", (request) => {
    if (/\/api\/v1\/(media\/|system\/metrics)/.test(request.url())) restricted.push(request.url());
  });
  await login(page);
  await expect(page.getByRole("region", { name: "Recursos do sistema" })).toContainText("Acesso restrito");
  await page.clock.fastForward(31_000);
  expect(restricted).toEqual([]);
});

test("estado operacional do cabeçalho acompanha nova amostra e perda da fonte", async ({ page }) => {
  await setup(page);
  let status: "ok" | "degraded" | "missing" = "ok";
  await page.route("**/api/v1/system/status", (route) => status === "missing" ? route.fulfill({ status: 503, json: {} }) :
    route.fulfill({ json: { healthy: status === "ok", units: [] } }));
  await login(page);
  const header = page.getByRole("banner");
  await expect(header.getByText("Operacional", { exact: true })).toBeVisible();
  status = "degraded";
  await page.clock.fastForward(16_000);
  await expect(header.getByText("Degradado", { exact: true })).toBeVisible();
  status = "missing";
  await page.clock.fastForward(16_000);
  await expect(header.getByText("Estado desconhecido", { exact: true })).toBeVisible();
});


test("taxa zero é uma medição e 403 descarta valores e histórico do relay", async ({ page }) => {
  await setup(page);
  let denied = false;
  await page.route("**/api/v1/media/metrics", (route) => route.fulfill(denied ? { status: 403 } : {
    contentType: "text/plain", body: "luminor_sbc_rtpengine_sessions 42\nluminor_sbc_rtpengine_packets_per_second 0",
  }));
  await login(page);
  const traffic = page.getByRole("region", { name: "Tráfego de mídia" });
  await expect(traffic.locator(".v2-metric")).toHaveText("0");
  await expect(page.getByRole("region", { name: "Transcodificação" })).toContainText("Indisponível");
  await page.clock.fastForward(16_000);
  await expect(page.getByText("2 amostras nesta aba", { exact: false })).toBeVisible();
  denied = true;
  await page.getByRole("button", { name: "Atualizar" }).click();
  await expect(traffic).toContainText("Acesso restrito");
  await expect(page.getByRole("region", { name: "Sessões de mídia" })).not.toContainText("42");
  await expect(page.getByText("2 amostras nesta aba", { exact: false })).toHaveCount(0);
});
