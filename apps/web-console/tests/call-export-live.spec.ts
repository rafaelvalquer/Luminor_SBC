import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { promisify } from "node:util";
import { expect, test } from "@playwright/test";

const run = promisify(execFile);
const container = process.env.LUMINOR_CALL_TIMELINE_BROWSER_CONTAINER;

type Identity = { node: string; boot: string; logical_call: string };
type Overview = {
  state: string;
  started_us: number | null; progressed_us: number | null; answered_us: number | null;
  ended_us: number | null; observation_lost_us: number | null; setup_us: number | null;
  total_us: number | null; billable_us: number | null; pdd_us: number | null;
  answer_sip_code: number | null; final_sip_code: number | null;
};
type SearchCall = { identity: Identity; search_started_us: number; overview: Overview };
type SearchReply = {
  status: number; scope: { from: string; to: string; node: string };
  controls: { anonymous: number; viewer: number };
  body: { calls: SearchCall[]; next: string };
};

test.use({ timezoneId: "UTC" });

// The fixture uses ASCII correlation keys and state, so CSV fields contain no delimiters.
function parseFixtureRow(row: string) {
  return row.split(",").map((field) => {
    if (!field.startsWith('"')) return field;
    expect(field).toMatch(/^"[^"\r\n]*"$/);
    return field.slice(1, -1);
  });
}

function expectUTC(value: string, us: number | null) {
  if (us === null) {
    expect(value).toBe("");
    return;
  }
  expect(value).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$/);
  const ms = Date.parse(`${value.slice(0, -4)}Z`);
  const subMs = Number(value.slice(-4, -1));
  expect(ms * 1000 + subMs).toBe(us);
}

test("Call Intelligence exporta o CDR da chamada real do failover", async ({ page }, testInfo) => {
  test.skip(!container, "requer a fixture de failover com PostgreSQL e Management API reais");
  if (!container || !/^luminor-timeline-[0-9]{14}$/.test(container)) throw new Error("Contêiner de teste inválido");
  const identified = await run("docker", ["exec", container, "cat", "/run/luminor-timeline/identity.json"], { timeout: 5000 });
  const identity: Identity = JSON.parse(identified.stdout);
  const detail = await run("docker", ["exec", container, "python3", "-B", "/src/lab/call_timeline_browser_fixture.py", "detail"], { timeout: 5000 });
  const detailResult: { status: number; body: { identity: Identity; overview: Overview } } = JSON.parse(detail.stdout);
  expect(detailResult.status).toBe(200);
  expect(detailResult.body.identity).toEqual(identity);
  const began = detailResult.body.overview.started_us;
  expect(began).not.toBeNull();
  const from = new Date(Math.floor(began! / 60_000_000) * 60_000).toISOString();
  const to = new Date(Date.parse(from) + 60_000).toISOString();
  const scope = { from, to, node: identity.node };

  let search: SearchReply | undefined;
  const requests: string[] = [];
  const apiRequests: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    apiRequests.push(url.pathname);
    if (url.pathname === "/api/v1/auth/login") {
      return route.fulfill({ json: {
        access_token: "timeline-browser",
        expires_at: new Date(Date.now() + 60_000).toISOString(),
        user: { username: "timeline-operator", role: "operator" },
      } });
    }
    if (url.pathname !== "/api/v1/call-intelligence/calls") return route.fulfill({ status: 503 });
    expect(route.request().method()).toBe("GET");
    expect(route.request().headers().authorization).toBe("Bearer timeline-browser");
    expect(Object.fromEntries(url.searchParams)).toEqual(scope);
    requests.push(url.pathname);
    const response = await run("docker", ["exec", container, "python3", "-B", "/src/lab/call_timeline_browser_fixture.py", "search"], { timeout: 10000 });
    search = JSON.parse(response.stdout) as SearchReply;
    expect(search.status).toBe(200);
    expect(search.scope).toEqual(scope);
    expect(search.controls).toEqual({ anonymous: 401, viewer: 403 });
    return route.fulfill({ status: search.status, json: search.body });
  });

  await page.goto("/");
  await page.getByLabel("Usuário").fill("timeline-operator");
  await page.getByLabel("Senha").fill("fixture");
  await page.getByRole("button", { name: "Entrar" }).click();
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Início do período").fill(from.slice(0, 16));
  await page.getByLabel("Fim do período").fill(to.slice(0, 16));
  await page.getByLabel("Nó do período").fill(identity.node);
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await expect(page.getByText("Página 1 · 1 chamada")).toBeVisible();
  await expect(page.getByRole("table", { name: "Chamadas no período" }).getByRole("row")).toHaveCount(2);
  expect(search!.body.next).toBe("");
  expect(search!.body.calls).toHaveLength(1);
  const call = search!.body.calls[0];
  expect(call.identity).toEqual(identity);
  expect(call.overview).toEqual(detailResult.body.overview);

  const beforeExport = [...apiRequests];
  const pending = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar página CSV" }).press("Enter");
  const download = await pending;
  expect(download.suggestedFilename()).toBe("luminor-chamadas-pagina.csv");
  const artifact = testInfo.outputPath("exported-calls.csv");
  await download.saveAs(artifact);
  const bytes = await readFile(artifact);
  const lines = bytes.toString("utf8").split("\r\n");
  expect(lines).toHaveLength(3);
  expect(lines[2]).toBe("");
  const columns = parseFixtureRow(lines[0]);
  const values = parseFixtureRow(lines[1]);
  expect(columns).toEqual([
    "node", "boot", "logical_call", "search_started_utc", "state", "started_utc", "progressed_utc",
    "answered_utc", "ended_utc", "observation_lost_utc", "setup_us", "total_us", "billable_us", "pdd_us",
    "answer_sip_code", "final_sip_code",
  ]);
  expect(values).toHaveLength(columns.length);
  const csv = Object.fromEntries(columns.map((column, index) => [column, values[index]]));
  expect({ node: csv.node, boot: csv.boot, logical_call: csv.logical_call }).toEqual(identity);
  expect(csv.state).toBe(call.overview.state);
  expectUTC(csv.search_started_utc, call.search_started_us);
  for (const event of ["started", "progressed", "answered", "ended", "observation_lost"] as const) {
    expectUTC(csv[`${event}_utc`], call.overview[`${event}_us`]);
  }
  for (const field of ["setup_us", "total_us", "billable_us", "pdd_us", "answer_sip_code", "final_sip_code"] as const) {
    const value = call.overview[field];
    expect(csv[field]).toBe(value === null ? "" : String(value));
  }
  expect(requests).toEqual(["/api/v1/call-intelligence/calls"]);
  expect(apiRequests).toEqual(beforeExport);
  await testInfo.attach("search-response", { body: JSON.stringify(search, null, 2), contentType: "application/json" });
  await testInfo.attach("exported-csv", { body: bytes, contentType: "text/csv;charset=utf-8" });
  console.log(`CALL_EXPORT_LIVE rows=1 columns=${columns.length} bytes=${bytes.length} sha256=${createHash("sha256").update(bytes).digest("hex")} search_requests=${requests.length} controls=401,403,200`);
});
