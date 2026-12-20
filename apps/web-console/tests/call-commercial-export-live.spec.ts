import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { promisify } from "node:util";
import { expect, test } from "@playwright/test";

const run = promisify(execFile);
const container = process.env.LUMINOR_CALL_TIMELINE_BROWSER_CONTAINER;
const withQuality = process.env.LUMINOR_CALL_TIMELINE_BROWSER_QUALITY === "1";
const withProvenance = process.env.LUMINOR_CALL_TIMELINE_BROWSER_PROVENANCE === "1";

type Identity = { node: string; boot: string; logical_call: string };
type Overview = {
  state: string;
  started_us: number | null; progressed_us: number | null; answered_us: number | null;
  ended_us: number | null; observation_lost_us: number | null; setup_us: number | null;
  total_us: number | null; billable_us: number | null; pdd_us: number | null;
  answer_sip_code: number | null; final_sip_code: number | null;
};
type Milestone = { phase: string; sip_response: number | null };
type CallAttempt = { leg: string; attempt: number; milestones: Milestone[] };
type RoutingAttempt = {
  attempt: number; ingress: string; route: string; group?: string; strategy: string;
  next_hop_host: string; next_hop_port?: number; media_profile?: string;
  requested_media_engine?: string; retry_sip_code?: number;
  egress_trunk?: string; profile_sha256?: string;
};
type Quality = { mos_tenths: number; reported_loss_percent: number; jitter_ms: number };
type MediaAttempt = { attempt: number; ingress: { rtcp_quality?: Quality }; egress: { rtcp_quality?: Quality } };
type Observation = {
  search: { identity: Identity; search_started_us: number; overview: Overview };
  detail: { identity: Identity; overview: Overview; attempts: CallAttempt[] };
  routing: { attempts: RoutingAttempt[] };
  media: { attempts: MediaAttempt[] };
};
type ExportReply = {
  status: number; content_type: string; disposition: string; csv_base64: string;
  scope: { from: string; to: string; node: string };
  controls: { anonymous: number; viewer: number }; observations: Observation[];
};

test.use({ timezoneId: "UTC" });

// The synthetic engine fixture uses ASCII identifiers, policy names and addresses.
// General CSV quoting and arbitrary historical identifiers are covered in the Go tests.
function fixtureRow(row: string) {
  return row.split(",").map((cell) => cell.startsWith('"') ? cell.slice(1, -1) : cell);
}

function expectInstant(value: string, us: number | null) {
  if (us === null) {
    expect(value).toBe("");
    return;
  }
  expect(value).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$/);
  expect(Date.parse(`${value.slice(0, -4)}Z`) * 1000 + Number(value.slice(-4, -1))).toBe(us);
}

function expectCell(value: string, expected: string | number | null | undefined) {
  expect(value).toBe(expected == null ? "" : String(expected));
}

test("exportação comercial do período usa CDR, roteamento e mídia da API real", async ({ page }, testInfo) => {
  test.skip(!container, "requer a fixture isolada com PostgreSQL e Management API reais");
  if (!container || !/^luminor-timeline-[0-9]{14}$/.test(container)) throw new Error("Contêiner de teste inválido");
  const queryFixture = (source: "detail" | "search" | "commercial") => run("docker", ["exec", container, "python3", "-B",
    "/src/lab/call_timeline_browser_fixture.py", source], { timeout: 10000 });
  const detail = JSON.parse((await queryFixture("detail")).stdout);
  expect(detail.status).toBe(200);
  const identity = detail.body.identity as Identity;
  const started = detail.body.overview.started_us as number;
  const from = new Date(Math.floor(started / 60_000_000) * 60_000).toISOString();
  const to = new Date(Date.parse(from) + 60_000).toISOString();
  const scope = { from, to, node: identity.node };
  const profileSHA = withProvenance ? (await run("docker", ["exec", container, "cat", "/proof/profile.sha256"], { timeout: 5000 })).stdout.trim() : undefined;
  if (withProvenance) expect(profileSHA).toMatch(/^[a-f0-9]{64}$/);
  const requests: string[] = [];
  let exportReply: ExportReply | undefined;

  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/v1/auth/login") {
      return route.fulfill({ json: { access_token: "timeline-browser", expires_at: new Date(Date.now() + 60_000).toISOString(),
        user: { username: "timeline-operator", role: "operator" } } });
    }
    if (!/^\/api\/v1\/call-intelligence\/calls(?:\/export)?$/.test(url.pathname)) return route.fulfill({ status: 503 });
    expect(route.request().method()).toBe("GET");
    expect(route.request().headers().authorization).toBe("Bearer timeline-browser");
    expect(Object.fromEntries(url.searchParams)).toEqual(scope);
    requests.push(url.pathname);
    if (url.pathname.endsWith("/export")) {
      exportReply = JSON.parse((await queryFixture("commercial")).stdout) as ExportReply;
      expect(exportReply.scope).toEqual(scope);
      expect(exportReply.controls).toEqual({ anonymous: 401, viewer: 403 });
      expect(exportReply.status).toBe(200);
      return route.fulfill({ status: exportReply.status, contentType: exportReply.content_type,
        headers: { "content-disposition": exportReply.disposition }, body: Buffer.from(exportReply.csv_base64, "base64") });
    }
    const reply = JSON.parse((await queryFixture("search")).stdout);
    expect(reply.status).toBe(200);
    expect(reply.scope).toEqual(scope);
    return route.fulfill({ status: reply.status, json: reply.body });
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
  const expectedRows = withQuality ? 2 : 1;
  await expect(page.getByRole("table", { name: "Chamadas no período" }).getByRole("row")).toHaveCount(expectedRows + 1);
  expect(requests).toEqual(["/api/v1/call-intelligence/calls"]);
  const downloadPending = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar período CSV" }).click();
  const download = await downloadPending;
  expect(download.suggestedFilename()).toBe("luminor-cdr-periodo.csv");
  const bytes = await readFile((await download.path())!);
  expect(exportReply).toBeDefined();
  const reply = exportReply!;
  expect(bytes).toEqual(Buffer.from(reply.csv_base64, "base64"));
  const lines = bytes.toString("utf8").trimEnd().split("\n");
  const columns = fixtureRow(lines[0]);
  const rows = lines.slice(1).map((line) => fixtureRow(line));
  expect(rows).toHaveLength(expectedRows);
  expect(reply.observations).toHaveLength(expectedRows);
  expect(columns.slice(0, 16)).toEqual([
    "node", "boot", "logical_call", "search_started_utc", "state", "started_utc", "progressed_utc",
    "answered_utc", "ended_utc", "observation_lost_utc", "setup_us", "total_us", "billable_us", "pdd_us",
    "answer_sip_code", "final_sip_code",
  ]);
  for (const [i, row] of rows.entries()) {
    expect(row).toHaveLength(columns.length);
    const csv = Object.fromEntries(columns.map((column, index) => [column, row[index]]));
    const evidence = reply.observations[i];
    const overview = evidence.search.overview;
    expect(evidence.detail.overview).toEqual(overview);
    expect({ node: csv.node, boot: csv.boot, logical_call: csv.logical_call }).toEqual(evidence.search.identity);
    expect(csv.state).toBe(overview.state);
    expectInstant(csv.search_started_utc, evidence.search.search_started_us);
    for (const event of ["started", "progressed", "answered", "ended", "observation_lost"] as const) {
      expectInstant(csv[`${event}_utc`], overview[`${event}_us`]);
    }
    for (const field of ["setup_us", "total_us", "billable_us", "pdd_us", "answer_sip_code", "final_sip_code"] as const) {
      expectCell(csv[field], overview[field]);
    }
    const attempts = evidence.detail.attempts.filter((attempt) => attempt.leg === "egress" && attempt.attempt > 0);
    const successful = attempts.filter((attempt) => attempt.milestones.some((m) =>
      m.phase === "cdr.ended" && m.sip_response !== null && m.sip_response >= 200 && m.sip_response <= 299));
    expect(attempts).toHaveLength(2);
    expect(successful).toHaveLength(1);
    expectCell(csv.observed_egress_attempts, attempts.length);
    expectCell(csv.successful_egress_attempt_count, successful.length);
    expectCell(csv.successful_egress_attempt, successful[0].attempt);
    const route = evidence.routing.attempts.find((entry) => entry.attempt === successful[0].attempt)!;
    expect(csv.routing_basis).toBe("successful_egress");
    expectCell(csv.routing_attempt, route.attempt);
    expectCell(csv.ingress_trunk, route.ingress);
    expectCell(csv.route_rule, route.route);
    expectCell(csv.route_group, route.group);
    expectCell(csv.routing_strategy, route.strategy);
    expectCell(csv.next_hop_host, route.next_hop_host);
    expectCell(csv.next_hop_port, route.next_hop_port);
    expectCell(csv.media_profile, route.media_profile);
    expectCell(csv.requested_media_engine, route.requested_media_engine);
    expectCell(csv.routing_retry_sip_code, 503);
    expectCell(csv.selected_egress_trunk, route.egress_trunk);
    expectCell(csv.configuration_profile_sha256, route.profile_sha256);
    if (withProvenance) {
      expect(route.egress_trunk).toBe("operator_b");
      expect(evidence.routing.attempts.map((entry) => entry.egress_trunk)).toEqual(["operator_a", "operator_b"]);
      expect(evidence.routing.attempts.map((entry) => entry.profile_sha256)).toEqual([profileSHA, profileSHA]);
    } else {
      expect(route.egress_trunk).toBeUndefined();
      expect(route.profile_sha256).toBeUndefined();
    }
    const media = evidence.media.attempts.find((entry) => entry.attempt === successful[0].attempt);
    expect(Boolean(media)).toBe(withQuality);
    expectCell(csv.media_attempt, media?.attempt);
    for (const leg of ["ingress", "egress"] as const) {
      const quality = media?.[leg].rtcp_quality;
      if (withQuality) expect(quality).toBeDefined();
      expectCell(csv[`${leg}_mos_tenths`], quality?.mos_tenths);
      expectCell(csv[`${leg}_loss_percent`], quality?.reported_loss_percent);
      expectCell(csv[`${leg}_jitter_ms`], quality?.jitter_ms);
    }
  }
  expect(requests).toEqual(["/api/v1/call-intelligence/calls", "/api/v1/call-intelligence/calls/export"]);
  await download.saveAs(testInfo.outputPath("commercial-cdr.csv"));
  console.log(`COMMERCIAL_CDR_LIVE rows=${rows.length} columns=${columns.length} bytes=${bytes.length} sha256=${createHash("sha256").update(bytes).digest("hex")} browser_requests=${requests.length} quality=${withQuality}`);
});
