const assert = require("node:assert/strict");
const { createServer } = require("node:http");
const { mkdir, readFile, readdir, writeFile } = require("node:fs/promises");
const { join, extname } = require("node:path");
const { gzipSync } = require("node:zlib");
const { chromium } = require("playwright");

const [alpha, candidate, output] = process.argv.slice(2);
if (!alpha || !candidate || !output) throw new Error("Informe os diretórios Alpha, Console 2.0 e evidências.");
const viewport = { width: 1366, height: 900 };
const observed = "2026-12-14T20:00:00Z";
const opensips = "luminor-sbc-signaling.service";
const rtpengine = "luminor-sbc-media.service";
const revisions = [{ id: 12, description: "Filiais e operadora SIP", created_at: observed,
  profile_sha256: "a".repeat(64), opensips_sha256: "b".repeat(64) }];
const trunks = [
  { id: "pbx-matriz", direction: "inbound", address: "192.168.50.10", port: 5060, transport: "udp", max_sessions: 120 },
  { id: "pbx-filial", direction: "inbound", address: "192.168.50.11", port: 5060, transport: "udp" },
  { id: "operadora-principal", direction: "outbound", address: "192.168.50.30", port: 5060, transport: "udp" },
  { id: "operadora-alternativa", direction: "outbound", address: "192.168.50.31", port: 5060, transport: "udp" },
];
const unit = (name, functional, reason) => ({ unit: name, process: "running", functional, reason,
  observed_at: observed, last_valid_at: observed, assessment: { state: functional, phase: "confirmed" } });

const payloads = {
  "/api/v1/auth/login": () => ({ access_token: "visual-benchmark-fixture", expires_at: new Date(Date.now() + 180000).toISOString(),
    user: { username: "operador.lab", role: "admin" } }),
  "/api/v1/system/status": { healthy: true, rtpengine_ng: "pong", units: [opensips, rtpengine].map((name) => ({
    unit: name, active_state: "active", sub_state: "running", load_state: "loaded",
  })) },
  "/api/v1/system/health/history": { observed_at: observed, stale: false, storage_available: true, history_truncated: false,
    components: [unit(opensips, "healthy", "sip_metrics_ok"), unit(rtpengine, "healthy", "ng_pong")],
    history: [{ kind: "unit_restarted", unit: opensips, observed_at: "2026-12-14T18:20:00Z", reason: "systemd_invocation_changed" },
      { kind: "observation_gap", observed_at: "2026-12-14T17:20:00Z", reason: "sampling_gap" }],
  },
  "/api/v1/media/sessions": { calls: ["relay-a", "relay-b"], limit: 64, limit_reached: false },
  "/api/v1/media/metrics": "luminor_sbc_rtpengine_sessions 28\nluminor_sbc_rtpengine_transcoded_media 6\nluminor_sbc_rtpengine_packets_per_second 2860\n",
  "/api/v1/sip/metrics": [820, 28, 96, 39, 4].map((count, index) => `luminor_sbc_sip_tm_transactions_${index + 2}xx_total ${count}`).join("\n"),
  "/api/v1/system/metrics": [
    'luminor_sbc_linux_cpu_ticks_total{mode="user"} 817', 'luminor_sbc_linux_cpu_ticks_total{mode="nice"} 0',
    'luminor_sbc_linux_cpu_ticks_total{mode="system"} 300', 'luminor_sbc_linux_cpu_ticks_total{mode="idle"} 9400',
    'luminor_sbc_linux_cpu_ticks_total{mode="irq"} 0', 'luminor_sbc_linux_cpu_ticks_total{mode="softirq"} 5',
    'luminor_sbc_linux_cpu_ticks_total{mode="steal"} 0', "luminor_sbc_linux_memory_total_bytes 8589934592",
    "luminor_sbc_linux_memory_available_bytes 5127536640",
  ].join("\n"),
  "/api/v1/config/versions": revisions,
  "/api/v1/config/versions/12": { ...revisions[0], profile: { listener: "192.168.50.20", trunks,
    ip_groups: { filiais: { members: ["pbx-matriz", "pbx-filial"], max_sessions: 160 } },
    media_profiles: { voz: { caller: "rtp", callee: "rtp", allowed_codecs: ["PCMA", "PCMU"], preferred_codecs: ["PCMA"] } },
  } },
};

async function server(root) {
  const requests = new Map();
  const instance = createServer(async (req, res) => {
    const path = new URL(req.url, "http://127.0.0.1").pathname;
    const fixture = payloads[path];
    if (path.startsWith("/api/")) {
      requests.set(path, (requests.get(path) ?? 0) + 1);
      if (fixture === undefined) return res.writeHead(503).end();
      const value = typeof fixture === "function" ? fixture() : fixture;
      return res.writeHead(200, { "Content-Type": typeof value === "string" ? "text/plain" : "application/json" })
        .end(typeof value === "string" ? value : JSON.stringify(value));
    }
    const file = path === "/" ? "index.html" : /^\/assets\/[a-z0-9_.-]+$/i.test(path) ? path.slice(1) : "";
    if (!file) return res.writeHead(404).end();
    try {
      const body = await readFile(join(root, file));
      const type = { ".html": "text/html", ".js": "application/javascript", ".css": "text/css" }[extname(file)] ?? "application/octet-stream";
      return res.writeHead(200, { "Content-Type": type, "Content-Security-Policy": "default-src 'self'; base-uri 'none'; object-src 'none'" }).end(body);
    } catch {
      return res.writeHead(404).end();
    }
  });
  await new Promise((resolve) => instance.listen(0, "127.0.0.1", resolve));
  return { origin: `http://127.0.0.1:${instance.address().port}`, requests,
    close: () => { instance.closeAllConnections(); return new Promise((resolve) => instance.close(resolve)); } };
}

async function bytes(root) {
  const files = ["index.html", ...(await readdir(join(root, "assets"))).map((entry) => `assets/${entry}`)];
  const items = await Promise.all(files.map(async (file) => {
    const data = await readFile(join(root, file));
    return { file, bytes: data.length, gzip: gzipSync(data).length };
  }));
  return { count: items.length, total: items.reduce((sum, item) => sum + item.bytes, 0),
    gzip: items.reduce((sum, item) => sum + item.gzip, 0), items };
}

async function cold(browser, origin) {
  const context = await browser.newContext({ viewport });
  try {
    const page = await context.newPage();
    const start = performance.now();
    await page.goto(origin, { waitUntil: "domcontentloaded" });
    await page.getByLabel("Usuário", { exact: true }).waitFor();
    const loginFieldVisibleMs = performance.now() - start;
    await page.waitForFunction(() => performance.getEntriesByName("first-contentful-paint").length > 0);
    return { loginFieldVisibleMs, ...await page.evaluate(() => ({
      domInteractiveMs: performance.getEntriesByType("navigation")[0].domInteractive,
      firstPaintMs: performance.getEntriesByName("first-contentful-paint")[0].startTime,
      initialAssetBytes: performance.getEntriesByType("resource").reduce((sum, entry) => sum + entry.encodedBodySize, 0),
      heapBytes: performance.memory?.usedJSHeapSize ?? null,
    })) };
  } finally {
    await context.close();
  }
}

const median = (values) => values.slice().sort((a, b) => a - b)[Math.floor(values.length / 2)];
const summarize = (items) => Object.fromEntries(Object.keys(items[0]).map((key) => [key,
  items[0][key] === null ? null : Number(median(items.map((item) => item[key])).toFixed(1))]));

async function captures(browser, target) {
  const page = await browser.newPage({ viewport, colorScheme: "dark" });
  try {
    const start = performance.now();
    await page.goto(target.origin);
    await page.getByLabel("Usuário", { exact: true }).waitFor();
    await page.emulateMedia({ colorScheme: "light" });
    await page.screenshot({ path: join(output, "login-claro.png") });
    await page.emulateMedia({ colorScheme: "dark" });
    await page.getByLabel("Usuário", { exact: true }).fill("operador.lab");
    await page.getByLabel("Senha", { exact: true }).fill("fixture");
    const before = performance.now();
    await page.getByRole("button", { name: "Entrar", exact: true }).click();
    await page.getByRole("list", { name: "Transações SIP por classe de resposta" }).waitFor();
    const dashboardMs = performance.now() - before;
    const bars = page.locator(".v2-bar-track > span").first();
    assert.ok(await bars.evaluate((element) => element.getBoundingClientRect().width > 0));
    await page.screenshot({ path: join(output, "dashboard-escuro.png"), fullPage: true });
    const chartRequestCounts = Object.fromEntries(target.requests);

    const tableStart = performance.now();
    await page.getByRole("link", { name: "Configuração SIP" }).click();
    await page.getByRole("table", { name: "Trunks da revisão" }).waitFor();
    const trunksTableMs = performance.now() - tableStart;
    await page.screenshot({ path: join(output, "configuracao-sip.png"), fullPage: true });
    await page.getByRole("link", { name: "Health Intelligence" }).click();
    await page.getByRole("table", { name: "Estado dos componentes" }).waitFor();
    await page.screenshot({ path: join(output, "health-intelligence.png"), fullPage: true });
    await page.getByRole("link", { name: "Configuração inicial" }).click();
    await page.getByLabel("Nome do ambiente").waitFor();
    await page.screenshot({ path: join(output, "assistente.png"), fullPage: true });

    return { dashboardMs: Number(dashboardMs.toFixed(1)), trunksTableMs: Number(trunksTableMs.toFixed(1)), chartRequestCounts,
      screenshotFlowMs: Number((performance.now() - start).toFixed(1)) };
  } finally {
    await page.close();
  }
}

async function run() {
  await mkdir(output, { recursive: true });
  const old = await server(alpha);
  let next;
  let browser;
  try {
    next = await server(candidate);
    browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROME_EXECUTABLE,
      args: ["--enable-precise-memory-info"] });
    const a = [], b = [];
    for (let run = 0; run < 7; run++) {
      a.push(await cold(browser, old.origin));
      b.push(await cold(browser, next.origin));
    }
    const result = { browser: browser.version(), node: process.version, viewport, repetitions: 7,
      alpha: { cold: summarize(a), build: await bytes(alpha), observations: a },
      consoleV2: { cold: summarize(b), build: await bytes(candidate), observations: b },
      operatorFlow: await captures(browser, next) };
    await writeFile(join(output, "benchmark.json"), `${JSON.stringify(result, null, 2)}\n`);
  } finally {
    await browser?.close();
    await old.close();
    await next?.close();
  }
}

run().catch((error) => { console.error(error); process.exitCode = 1; });
