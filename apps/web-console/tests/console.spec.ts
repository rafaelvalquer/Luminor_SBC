import { expect, test, type Page, type Route } from "@playwright/test";
import { readFile } from "node:fs/promises";
import type { Revision } from "../src/api";

const token = "test-session";

async function simulateAPI(page: Page, settings: {
  role?: "admin" | "viewer";
  expiredRevisions?: boolean;
  headerPreview?: (route: Route) => Promise<void>;
  revisions?: Revision[];
  compare?: (route: Route) => Promise<void>;
  sipTrace?: (route: Route) => Promise<void>;
  callIntelligence?: (route: Route) => Promise<void>;
  callIncidents?: (route: Route) => Promise<void>;
  callRouting?: (route: Route) => Promise<void>;
  callMedia?: (route: Route) => Promise<void>;
  callRTCP?: (route: Route) => Promise<void>;
  callSearch?: (route: Route) => Promise<void>;
  callExport?: (route: Route) => Promise<void>;
  routingAdmissions?: (route: Route) => Promise<void>;
  health?: (route: Route) => Promise<void>;
  mediaSessions?: (route: Route) => Promise<void>;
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
    if (path.startsWith("/api/v1/sip-traces") && settings.sipTrace) return settings.sipTrace(route);
    if (path === "/api/v1/call-intelligence/calls/detail" && settings.callIntelligence) return settings.callIntelligence(route);
    if (path === "/api/v1/call-intelligence/calls/incidents" && settings.callIncidents) return settings.callIncidents(route);
    if (path === "/api/v1/call-intelligence/calls/routing" && settings.callRouting) return settings.callRouting(route);
    if (path === "/api/v1/call-intelligence/calls/media" && settings.callMedia) return settings.callMedia(route);
    if (path === "/api/v1/call-intelligence/calls/media/rtcp" && settings.callRTCP) return settings.callRTCP(route);
    if (path === "/api/v1/call-intelligence/calls" && settings.callSearch) return settings.callSearch(route);
    if (path === "/api/v1/call-intelligence/calls/export" && settings.callExport) return settings.callExport(route);
    if (path === "/api/v1/call-intelligence/routing-admissions" && settings.routingAdmissions) return settings.routingAdmissions(route);
    if (path === "/api/v1/system/health/history" && settings.health) return settings.health(route);
    if (path === "/api/v1/system/status") return route.fulfill({ json: {
      healthy: true,
      units: [
        { unit: "luminor-sbc-signaling.service", active_state: "active", sub_state: "running" },
        { unit: "luminor-sbc-media.service", active_state: "active", sub_state: "running" },
      ],
    } });
    if (path === "/api/v1/media/sessions") {
      if (role === "viewer") return route.fulfill({ status: 403 });
      if (settings.mediaSessions) return settings.mediaSessions(route);
      return route.fulfill({ json: { calls: ["sessao-de-teste"], limit: 1, limit_reached: true } });
    }
    if (path === "/api/v1/config/versions") {
      if (settings.expiredRevisions) return route.fulfill({ status: 401 });
      if (role === "viewer") return route.fulfill({ status: 403 });
      return route.fulfill({ json: settings.revisions ?? [{ id: 12, created_at: "2026-12-01T09:00:00Z",
        description: "Rota de homologação", profile_sha256: "a".repeat(64) }] });
    }
    if (/^\/api\/v1\/config\/versions\/\d+\/compare$/.test(path) && settings.compare) {
      expect(request.method()).toBe("GET");
      return settings.compare(route);
    }
    if (path === "/api/v1/network/interfaces") {
      if (role === "viewer") return route.fulfill({ status: 403 });
      return route.fulfill({ json: { interfaces: [{
        index: 1, name: "lo", mtu: 65536, flags: ["up", "loopback", "running"],
        addresses: [{ family: "ipv4", address: "127.0.0.1", prefix_length: 8 }],
      }] } });
    }
    if (path === "/api/v1/routing/simulate-headers" && settings.headerPreview) {
      expect(request.method()).toBe("POST");
      return settings.headerPreview(route);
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

test("SIP Ladder mostra a sequência por perna e sinaliza retenção expirada", async ({ page }) => {
  const trace = { id: "a".repeat(64), node: "lab", first_us: 1797253200000000, partial: true };
  let expired = false;
  await simulateAPI(page, { sipTrace: async (route) => {
    if (new URL(route.request().url()).pathname.endsWith("/sip-traces")) {
      return route.fulfill({ json: { traces: [trace], next: "" } });
    }
    if (expired) return route.fulfill({ status: 410 });
    return route.fulfill({ json: { trace, next: "", milestones: [], messages: [
      { id: "1", observed_us: trace.first_us, leg: "ingress", direction: "in", attempt: null, method: "INVITE", cseq: 1, status: null },
      { id: "2", observed_us: trace.first_us + 1000, leg: "egress", direction: "in", attempt: 1, method: "INVITE", cseq: 1, status: 503,
        diagnostic: { transport: "udp", sip_bytes: 432 } },
      { id: "3", observed_us: trace.first_us + 2000, leg: "egress", direction: "in", attempt: 2, method: "INVITE", cseq: 1, status: 200,
        diagnostic: { transport: "tls", sip_bytes: 512 } },
    ] } });
  } });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "SIP Ladder" }).click();
  await page.getByRole("button", { name: /Abrir ladder/ }).click();
  await expect(page.getByRole("row", { name: /Chamador → SBC.*INVITE/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Destino 1 → SBC.*503/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Destino 2 → SBC.*200/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Destino 1 → SBC.*503/ })).toContainText("UDP · 432 bytes SIP");
  await expect(page.getByRole("row", { name: /Destino 2 → SBC.*200/ })).toContainText("TLS · 512 bytes SIP");
  await expect(page.getByText("bytes SIP", { exact: false })).toHaveCount(2);
  await expect(page.getByText("Captura parcial.", { exact: false })).toBeVisible();
  expired = true;
  await page.getByRole("button", { name: "Atualizar" }).click();
  await expect(page.getByRole("alert")).toContainText("Esta captura expirou");
});

test("SIP Ladder exporta os bytes originais dos metadados retidos somente sob demanda", async ({ page }) => {
  const trace = { id: "a".repeat(64), node: "lab", first_us: 1797253200000000, partial: true };
  const file = `{"trace":{"id":"${trace.id}","node":"lab","first_us":1797253200000000,"last_us":1797253200000001,"partial":true},"messages":[{"id":"9223372036854775807","observed_us":9223372036854775807,"leg":"ingress","direction":"in","attempt":null,"method":"INVITE","cseq":1,"status":null}],"milestones":[],"next":""}\n`;
  let exports = 0;
  await simulateAPI(page, { sipTrace: async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/v1/sip-traces") return route.fulfill({ json: { traces: [trace], next: "" } });
    if (url.pathname === `/api/v1/sip-traces/${trace.id}/export`) {
      exports++;
      expect(route.request().method()).toBe("GET");
      expect(url.search).toBe("");
      return route.fulfill({ contentType: "application/json", body: file });
    }
    expect(url.pathname).toBe(`/api/v1/sip-traces/${trace.id}`);
    return route.fulfill({ json: { trace, next: "", milestones: [], messages: [] } });
  } });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "SIP Ladder" }).click();
  const button = page.getByRole("button", { name: "Exportar captura JSON" });
  await expect(button).toHaveCount(0);
  await page.getByRole("button", { name: /Abrir ladder/ }).click();
  await expect(button).toBeVisible();
  await expect(page.getByText("Captura parcial.", { exact: false })).toBeVisible();
  await expect(page.getByText("Limite de 1.000 mensagens e 256 marcos.", { exact: false })).toBeVisible();
  expect(exports).toBe(0);
  const downloading = page.waitForEvent("download");
  await button.press("Enter");
  const download = await downloading;
  expect(download.suggestedFilename()).toBe("luminor-sip-trace.json");
  expect(await readFile((await download.path())!)).toEqual(Buffer.from(file));
  expect(exports).toBe(1);
});

test("SIP Ladder trata limites, retenção e autorização da exportação sem salvar erros", async ({ page }) => {
  const trace = { id: "a".repeat(64), node: "lab", first_us: 1797253200000000, partial: false };
  let status = 413;
  let downloads = 0;
  page.on("download", () => { downloads++; });
  await simulateAPI(page, { sipTrace: async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/sip-traces") return route.fulfill({ json: { traces: [trace], next: "" } });
    if (path.endsWith("/export")) return route.fulfill({ status, json: { error: "fixture" } });
    return route.fulfill({ json: { trace, next: "", milestones: [], messages: [] } });
  } });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "SIP Ladder" }).click();
  await page.getByRole("button", { name: /Abrir ladder/ }).click();
  const button = page.getByRole("button", { name: "Exportar captura JSON" });
  for (const [code, message] of [
    [413, "A captura excede o limite de exportação"],
    [410, "Esta captura expirou pela política de retenção"],
    [403, "Seu papel não tem permissão para esta operação"],
    [404, "O registro solicitado não foi encontrado"],
    [503, "O serviço solicitado está indisponível"],
  ] as const) {
    status = code;
    await button.click();
    await expect(page.getByRole("alert")).toContainText(message);
    await expect(button).toBeEnabled();
  }
  status = 401;
  await button.click();
  await expect(page.getByRole("button", { name: "Entrar" })).toBeVisible();
  expect(downloads).toBe(0);
});

for (const action of ["trocar de captura", "atualizar"] as const) test(`SIP Ladder cancela exportação pendente ao ${action} e impede duplicidade`, async ({ page }) => {
  const first = { id: "a".repeat(64), node: "lab", first_us: 1797253200000000, partial: false };
  const second = { ...first, id: "b".repeat(64) };
  let releaseFirst!: () => void;
  const gate = new Promise<void>((resolve) => { releaseFirst = resolve; });
  let finishFirst!: () => void;
  const firstFinished = new Promise<void>((resolve) => { finishFirst = resolve; });
  let exports = 0;
  let downloads = 0;
  page.on("download", () => { downloads++; });
  await simulateAPI(page, { sipTrace: async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/sip-traces") return route.fulfill({ json: { traces: [first, second], next: "" } });
    const trace = path.includes(first.id) ? first : second;
    if (path.endsWith("/export")) {
      exports++;
      if (exports === 1) {
        await gate;
        try {
          await route.fulfill({ json: { trace, messages: [], milestones: [], next: "" } });
        } catch {
          // The browser can already have cancelled this interception.
        } finally {
          finishFirst();
        }
        return;
      }
    }
    return route.fulfill({ json: { trace, messages: [], milestones: [], next: "" } });
  } });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "SIP Ladder" }).click();
  await page.getByRole("button", { name: `Abrir ladder ${first.id.slice(0, 8)}` }).click();
  const button = page.getByRole("button", { name: "Exportar captura JSON" });
  const firstRequest = page.waitForRequest(`**/sip-traces/${first.id}/export`);
  await button.click();
  await firstRequest;
  await expect(button).toBeDisabled();
  await expect(page.getByRole("status").filter({ hasText: "Preparando exportação" })).toBeVisible();
  await expect.poll(() => exports).toBe(1);
  if (action === "trocar de captura") {
    await page.getByRole("button", { name: "Voltar às capturas" }).click();
    await page.getByRole("button", { name: `Abrir ladder ${second.id.slice(0, 8)}` }).click();
  } else {
    await page.getByRole("button", { name: "Atualizar" }).click();
  }
  await expect(button).toBeEnabled();
  releaseFirst();
  await firstFinished;
  const pendingDownload = page.waitForEvent("download");
  await button.press("Enter");
  const download = await pendingDownload;
  const exported = JSON.parse(await readFile((await download.path())!, "utf8"));
  expect(exported.trace.id).toBe(action === "trocar de captura" ? second.id : first.id);
  expect(exports).toBe(2);
  expect(downloads).toBe(1);
});

test("Call Intelligence distingue zeros medidos de fluxos de mídia indisponíveis", async ({ page }) => {
  const identity = { node: " lab ", boot: "b".repeat(32), logical_call: "a".repeat(64) };
  const observed = 1797253200000000;
  let mediaRequests = 0;
  let completeMedia = () => {};
  const pendingMedia = new Promise<void>((resolve) => { completeMedia = resolve; });
  await simulateAPI(page, {
    callIntelligence: async (route) => route.fulfill({ json: {
      identity,
      overview: { state: "ended", started_us: observed, answered_us: observed, ended_us: observed,
        setup_us: 0, total_us: 0, billable_us: 0, pdd_us: null, answer_sip_code: 200, final_sip_code: 200 },
      milestones: [{ phase: "cdr.ended", observed_us: observed - 1, sip_response: 200 }], attempts: [], legs: [], sip_trace: null, next: "",
    } }),
    callMedia: async (route) => {
      expect(Object.fromEntries(new URL(route.request().url()).searchParams)).toEqual(identity);
      ++mediaRequests;
      if (mediaRequests === 1) return route.fulfill({ status: 403 });
      await pendingMedia;
      return route.fulfill({ json: {
        truncated: true,
        attempts: [
          { attempt: 2, observed_us: observed, ng_session_sha256: "d".repeat(64),
            ingress: { rtp: { packets: 0, bytes: 0, errors: 0 } },
            egress: { rtcp: { packets: 1, bytes: 80, errors: 0 } } },
          { attempt: 4, observed_us: observed + 2,
            ingress: { rtp: { packets: 8, bytes: 1376, errors: 0 }, rtcp: { packets: 2, bytes: 60, errors: 0 },
              received_audio_codec: "PCMA/8000",
              rtcp_quality: { reporter_ssrc: 0, reported_source_ssrc: 4294967295, samples: 2,
                jitter_ms: 0, reported_loss_percent: 0, mos_tenths: 41 } },
            egress: { rtp: { packets: 8, bytes: 1376, errors: 0 }, rtcp: { packets: 1, bytes: 32, errors: 0 },
              received_audio_codec: "opus/48000/2",
              rtcp_quality: { reporter_ssrc: 4294967295, reported_source_ssrc: 0, samples: 1,
                jitter_ms: 25, reported_loss_percent: 9, mos_tenths: 34, round_trip_leg_us: 25470 } } },
          { attempt: 3, observed_us: observed + 1, ingress: {},
            egress: { rtp: { packets: 10, bytes: 1600, errors: 2 }, received_audio_codec: "PCMU/8000" } },
          { attempt: 5, observed_us: observed + 3, ingress: {}, egress: {}, offer_refusal: "transcoding_quota" },
        ],
      } });
    },
  });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Nó", { exact: true }).fill(identity.node);
  await page.getByLabel("Geração do OpenSIPS").fill(identity.boot);
  await page.getByLabel("Luminor Call ID").fill(identity.logical_call);
  await page.getByRole("button", { name: "Consultar chamada" }).click();

  const media = page.getByRole("region", { name: "Mídia por tentativa" });
  const toggle = media.getByRole("button", { name: "Consultar mídia por tentativa" });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", { name: "Consultar linha do tempo" }).click();
  const timeline = page.getByRole("region", { name: "Linha do tempo da chamada" });
  const category = timeline.getByLabel("Categoria");
  const events = timeline.getByRole("table", { name: "Eventos da linha do tempo" });
  await category.selectOption("Mídia");
  await expect(timeline.getByText(/Use “Consultar mídia por tentativa”/)).toBeVisible();
  expect(mediaRequests).toBe(0);
  await toggle.focus();
  await toggle.press("Enter");
  await expect(media.getByRole("alert")).toContainText("Seu papel não tem permissão");
  await expect(page.getByText("Encerrada", { exact: true })).toBeVisible();
  await expect(timeline.getByText(/Medições de mídia indisponíveis/)).toContainText("Seu papel não tem permissão");
  await category.selectOption("Sinalização");
  await expect(events).toContainText("Fim · SIP 200");
  await category.selectOption("Mídia");

  await media.getByRole("button", { name: "Ocultar mídia por tentativa" }).click();
  await toggle.click();
  await expect(media.getByRole("status")).toContainText("Carregando");
  await expect(timeline.getByText("Consultando medições de mídia…")).toBeVisible();
  completeMedia();
  await expect(media.getByRole("button", { name: "Ocultar mídia por tentativa" })).toHaveAttribute("aria-expanded", "true");
  const table = media.getByRole("table", { name: "Contadores de mídia da tentativa 2" });
  await expect(table.getByRole("row", { name: "Entrada RTP 0 0 0", exact: true })).toBeVisible();
  await expect(table.getByRole("row", { name: "Entrada RTCP Sem medição", exact: true })).toBeVisible();
  await expect(table.getByRole("row", { name: "Saída RTP Sem medição", exact: true })).toBeVisible();
  await expect(table.getByRole("row", { name: "Saída RTCP 1 80 0", exact: true })).toBeVisible();
  await expect(media.getByRole("status")).toContainText("primeiras tentativas");
  await expect(media.getByRole("table", { name: "Qualidade RTCP da tentativa 2" })).toHaveCount(0);
  await expect(media.getByText("Codec de áudio recebido predominante · Entrada: PCMA/8000 · Saída: opus/48000/2", { exact: true })).toBeVisible();
  await expect(media.getByText("Codec de áudio recebido predominante · Entrada: Sem medição · Saída: PCMU/8000", { exact: true })).toBeVisible();
  await expect(media.getByRole("heading", { name: "Tentativa 2", exact: true }).locator("..")
    .getByText("Codec de áudio recebido predominante", { exact: false })).toHaveCount(0);
  const refused = media.getByRole("heading", { name: "Tentativa 5", exact: true }).locator("..");
  await expect(refused).toContainText("Oferta de mídia recusada por quota de transcodificação.");
  await expect(refused.getByRole("table")).toHaveCount(0);
  await expect(refused.getByRole("button")).toHaveCount(0);
  const quality = media.getByRole("table", { name: "Qualidade RTCP da tentativa 4" });
  await expect(quality.getByRole("row", { name: "Entrada Saída 2 0 ms 0% Sem medição 4,1", exact: true })).toBeVisible();
  await expect(quality.getByRole("row", { name: "Saída Entrada 1 25 ms 9% 25,47 ms 3,4", exact: true })).toBeVisible();
  await expect(media.getByText("d".repeat(64))).toHaveCount(0);
  await expect(timeline.getByText("Cobertura parcial das medições de mídia.")).toBeVisible();
  await expect(events.getByRole("row").nth(1)).toContainText("Tentativa 2");
  await expect(events.getByRole("row").nth(1)).toContainText("Informativa");
  await expect(events.getByRole("row").nth(2)).toContainText("Tentativa 3");
  await expect(events.getByRole("row").nth(2)).toContainText("Aviso");
  await timeline.getByLabel("Severidade").selectOption("Aviso");
  await expect(events.getByRole("row")).toHaveCount(3);
  await expect(events).toContainText("Medição final de mídia com erros registrados");
  await expect(events).toContainText("Oferta de mídia recusada por quota de transcodificação.");
  await expect(events).not.toContainText("Tentativa 2");
  await expect(events).not.toContainText("d".repeat(64));
  await media.getByRole("button", { name: "Ocultar mídia por tentativa" }).click();
  await expect(events).toHaveCount(0);
  await expect(timeline.getByText(/Use “Consultar mídia por tentativa”/)).toBeVisible();
  expect(mediaRequests).toBe(2);
});

test("Call Intelligence pagina o histórico RTCP por tentativa sob demanda", async ({ page }) => {
  const identity = { node: " lab ", boot: "b".repeat(32), logical_call: "a".repeat(64) };
  const observed = 1797253200123456;
  const cursor = "opaque/next+page?";
  const queries: Array<{ attempt: string | null; after: string | null }> = [];
  let denyHistory = false;
  let failNext = false;
  await simulateAPI(page, {
    callIntelligence: async (route) => route.fulfill({ json: {
      identity,
      overview: { state: "ended", started_us: observed, answered_us: observed, ended_us: observed,
        setup_us: 0, total_us: 0, billable_us: 0, pdd_us: null, answer_sip_code: 200, final_sip_code: 200 },
      milestones: [], attempts: [], legs: [], sip_trace: null, next: "",
    } }),
    callMedia: async (route) => route.fulfill({ json: {
      truncated: false, attempts: [2, 4].map((attempt) => ({ attempt, observed_us: observed, ingress: {}, egress: {} })),
    } }),
    callRTCP: async (route) => {
      const params = new URL(route.request().url()).searchParams;
      const attempt = params.get("attempt");
      const after = params.get("after");
      queries.push({ attempt, after });
      for (const [key, value] of Object.entries(identity)) expect(params.get(key)).toBe(value);
      if (denyHistory) return route.fulfill({ status: 403 });
      if (attempt === "4") return route.fulfill({ json: { attempt: 4, items: [], next: "" } });
      expect(attempt).toBe("2");
      if (after !== null) {
        expect(after).toBe(cursor);
        if (failNext) return route.fulfill({ status: 503 });
        return route.fulfill({ json: {
          attempt: 2, next: "",
          items: [{ observed_us: observed + 1, leg: "egress", reporter_ssrc: 9, packet_type: 200,
            sender: { packets: 12, octets: 1600 }, reports: [] }],
        } });
      }
      return route.fulfill({ json: {
        attempt: 2, next: cursor,
        items: [{ observed_us: observed, leg: "ingress", reporter_ssrc: 0, packet_type: 201,
          reports: [{ source_ssrc: 4294967295, highest_sequence: 44, jitter_ticks: 0, fraction_lost: 32, cumulative_loss: -1 }] }],
      } });
    },
  });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Nó", { exact: true }).fill(identity.node);
  await page.getByLabel("Geração do OpenSIPS").fill(identity.boot);
  await page.getByLabel("Luminor Call ID").fill(identity.logical_call);
  await page.getByRole("button", { name: "Consultar chamada" }).click();
  await page.getByRole("button", { name: "Consultar mídia por tentativa" }).click();

  const media = page.getByRole("region", { name: "Mídia por tentativa" });
  const first = media.getByRole("button", { name: "Consultar histórico RTCP da tentativa 2" });
  const other = media.getByRole("button", { name: "Consultar histórico RTCP da tentativa 4" });
  await expect(first).toHaveAttribute("aria-expanded", "false");
  expect(queries).toEqual([]);
  await first.click();
  const history = media.getByRole("table", { name: "Histórico RTCP da tentativa 2" });
  await expect(history).toContainText(".123456Z");
  await expect(history).toContainText("Entrada");
  await expect(history).toContainText("SSRC reportado 4294967295");
  await expect(history).toContainText("Jitter 0 ticks RTP");
  await expect(history).toContainText("Perda no intervalo 12,5%");
  await expect(history).toContainText("Perda acumulada -1");
  await media.getByRole("button", { name: "Próxima página do RTCP" }).click();
  await expect(history).toContainText("Saída");
  await expect(history).toContainText("Pacotes enviados 12");
  await expect(history).toContainText("Bytes enviados 1600");
  await expect(media.getByRole("button", { name: "Próxima página do RTCP" })).toBeDisabled();
  await media.getByRole("button", { name: "Página anterior do RTCP" }).click();
  await expect(history).toContainText("Perda acumulada -1");
  failNext = true;
  await media.getByRole("button", { name: "Próxima página do RTCP" }).click();
  await expect(media.getByRole("alert")).toBeVisible();
  await media.getByRole("button", { name: "Página anterior do RTCP" }).click();
  await expect(history).toContainText("Perda acumulada -1");
  await other.click();
  await expect(history).toHaveCount(0);
  await expect(media.getByText("Sem observações RTCP registradas nesta página.")).toBeVisible();
  denyHistory = true;
  await first.click();
  await expect(media.getByRole("alert")).toContainText("Seu papel não tem permissão");
  await expect(media.getByRole("table", { name: "Contadores de mídia da tentativa 2" })).toBeVisible();
  expect(queries).toEqual([
    { attempt: "2", after: null }, { attempt: "2", after: cursor }, { attempt: "2", after: null },
    { attempt: "2", after: cursor }, { attempt: "2", after: null },
    { attempt: "4", after: null }, { attempt: "2", after: null },
  ]);
});

test("Call Intelligence consulta os marcos sem depender de uma captura SIP", async ({ page }) => {
  const identity = { node: " lab ", boot: "b".repeat(32), logical_call: "a".repeat(64) };
  const started = 1797253200000000;
  let incidentRequests = 0;
  let routingRequests = 0;
  await simulateAPI(page, { callIntelligence: async (route) => {
    const query = new URL(route.request().url()).searchParams;
    const after = query.get("after");
    expect(after === null || after === "page2").toBeTruthy();
    query.delete("after");
    expect(Object.fromEntries(query)).toEqual(identity);
    return route.fulfill({ json: {
      identity,
      overview: {
        state: "answered", started_us: started, answered_us: started + 500000,
        ended_us: null, setup_us: 500000, total_us: null, billable_us: null,
        pdd_us: null, answer_sip_code: 200, final_sip_code: null,
      },
      milestones: [
        { phase: "cdr.observation_lost", observed_us: started + 900000, sip_response: null },
        { phase: "cdr.answered", observed_us: started + 500000, sip_response: 200 },
      ],
      legs: [],
      attempts: after ? [] : [
        { leg: "egress", attempt: 1, milestones: [{ phase: "cdr.ended", observed_us: started + 200000, sip_response: 503 }] },
        { leg: "egress", attempt: 2, milestones: [{ phase: "cdr.ended", observed_us: started + 500000, sip_response: 200 }] },
      ],
      sip_trace: null, next: after ? "" : "page2",
    } });
  }, callRouting: async (route) => {
    expect(Object.fromEntries(new URL(route.request().url()).searchParams)).toEqual(identity);
    routingRequests++;
    if (routingRequests === 1) return route.fulfill({ status: 503, json: { error: "Routing Trace indisponível." } });
    return route.fulfill({ json: { truncated: true, attempts: [{
      attempt: 2, observed_us: started + 250000, ingress: "pbx", route: "legacy-1", group: "operators",
      strategy: "least_cost", next_hop_host: "192.0.2.30", next_hop_port: 5060, retry_sip_code: 503,
      egress_trunk: "operator_b", profile_sha256: "b".repeat(64),
    }] } });
  }, callIncidents: async (route) => {
    expect(Object.fromEntries(new URL(route.request().url()).searchParams)).toEqual(identity);
    incidentRequests++;
    if (incidentRequests === 1) return route.fulfill({ status: 503, json: { error: "Histórico de incidentes indisponível." } });
    if (incidentRequests === 3) return route.fulfill({ status: 403, json: { error: "forbidden" } });
    const observed = new Date(started / 1000).toISOString();
    return route.fulfill({ json: { status: "available", partial: true, matches: [{
      incident: { id: "a".repeat(32), unit: "luminor-sbc-media.service", severity: "critical",
        started_at: observed, last_occurrence_at: observed, reason: "ng_probe_failed" },
      phases: ["setup"], component_basis: "node_media_window",
      observed_points_us: [started + 300000, started + 400000],
    }, {
      incident: { id: "b".repeat(32), unit: "luminor-sbc-signaling.service", severity: "warning",
        started_at: observed, last_occurrence_at: observed, reason: "sip_metrics_probe_failed" },
      phases: ["setup"], component_basis: "cdr_signaling", observed_points_us: [],
    }] } });
  } });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Nó", { exact: true }).fill(identity.node);
  await page.getByLabel("Geração do OpenSIPS").fill(identity.boot);
  await page.getByLabel("Luminor Call ID").fill(identity.logical_call);
  await page.getByRole("button", { name: "Consultar chamada" }).click();
  await expect(page.getByText("Atendida", { exact: true })).toBeVisible();
  await expect(page.getByRole("table", { name: "Marcos da tentativa 1" })).toContainText("503");
  await expect(page.getByRole("table", { name: "Marcos da tentativa 2" })).toContainText("200");
  await expect(page.getByText("Captura SIP indisponível para esta chamada.")).toBeVisible();
  expect(routingRequests).toBe(0);
  await page.getByRole("button", { name: "Consultar linha do tempo" }).click();
  const timeline = page.getByRole("region", { name: "Linha do tempo da chamada" });
  const events = timeline.getByRole("table", { name: "Eventos da linha do tempo" });
  await expect(timeline.getByRole("alert"))
    .toContainText("O serviço solicitado está indisponível.");
  await expect(events.getByRole("row")).toHaveCount(5);
  await expect(events.getByRole("row").nth(1)).toContainText("Fim · SIP 503");
  await page.getByRole("button", { name: "Ocultar linha do tempo" }).click();
  await page.getByRole("button", { name: "Consultar linha do tempo" }).click();
  await expect(timeline.getByText(/Cobertura parcial/)).toBeVisible();
  await expect(events.getByRole("row")).toHaveCount(6);
  await expect(events.getByRole("row").nth(1)).toContainText("Fim · SIP 503");
  await expect(events.getByRole("row").nth(2)).toContainText("legacy-1");
  await expect(events.getByRole("row").nth(3)).toContainText("200");
  await expect(timeline.getByText(/interrupção na observação/)).toBeVisible();
  await timeline.getByLabel("Severidade").selectOption("Aviso");
  await expect(events.getByRole("row")).toHaveCount(2);
  await expect(events.getByRole("row").nth(1)).toContainText("Observação interrompida");
  await timeline.getByLabel("Severidade").selectOption("");
  await timeline.getByLabel("Categoria").selectOption("Roteamento");
  await expect(events.getByRole("row")).toHaveCount(2);
  await expect(events.getByRole("row").nth(1)).toContainText("SIP anterior 503");
  await timeline.getByLabel("Severidade").selectOption("Erro");
  await expect(timeline.getByText("Sem eventos para os filtros selecionados.")).toBeVisible();
  await timeline.getByLabel("Categoria").selectOption("");
  await expect(events.getByRole("row")).toHaveCount(2);
  await expect(events.getByRole("row").nth(1)).toContainText("Fim · SIP 503");
  await page.getByRole("button", { name: "Próxima", exact: true }).click();
  await expect(timeline.getByLabel("Severidade")).toHaveValue("Erro");
  await expect(timeline.getByText("Sem eventos para os filtros selecionados.")).toBeVisible();
  await expect(timeline.getByText(/Cobertura parcial/)).toBeVisible();
  await page.getByRole("button", { name: "Anterior", exact: true }).click();
  await expect(events.getByRole("row").nth(1)).toContainText("Fim · SIP 503");
  await page.getByRole("button", { name: "Consultar Routing Trace" }).click();
  await expect(page.getByRole("table", { name: "Decisões de roteamento por tentativa" }))
    .toContainText("192.0.2.30:5060");
  await expect(page.getByRole("table", { name: "Decisões de roteamento por tentativa" })).toContainText("operator_b");
  await expect(page.getByRole("table", { name: "Decisões de roteamento por tentativa" })).toContainText("b".repeat(64));
  expect(routingRequests).toBe(2);
  expect(incidentRequests).toBe(0);
  await timeline.getByLabel("Categoria").selectOption("Sistema");
  await expect(timeline.getByText(/Use “Consultar possíveis relações”/)).toBeVisible();
  await timeline.getByLabel("Categoria").selectOption("");
  await page.getByRole("button", { name: "Consultar possíveis relações" }).click();
  await expect(page.getByRole("region", { name: "Incidentes no período da chamada" }).getByRole("alert"))
    .toContainText("O serviço solicitado está indisponível.");
  await expect(page.getByText("Atendida", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Ocultar incidentes" }).click();
  await page.getByRole("button", { name: "Consultar possíveis relações" }).click();
  await expect(page.getByRole("table", { name: "Possíveis relações temporais" })).toContainText("RTPengine");
  await expect(page.getByText("Engine de mídia do nó, com participação na chamada ainda por confirmar.")).toBeVisible();
  await timeline.getByLabel("Severidade").selectOption("");
  await expect(events.getByRole("row")).toHaveCount(8);
  await expect(events.getByRole("row").nth(3)).toContainText("Coincidência temporal");
  await expect(events.getByRole("row").nth(4)).toContainText("Coincidência temporal");
  await expect(events.getByRole("row").nth(5)).toContainText("200");
  await timeline.getByLabel("Categoria").selectOption("Sistema");
  await expect(events.getByRole("row")).toHaveCount(3);
  await expect(events).toContainText("RTPengine do nó");
  await expect(events).toContainText("Abertura do incidente");
  await expect(events).toContainText("Erro (incidente)");
  await expect(events).not.toContainText("OpenSIPS");
  await expect(timeline.getByText(/apenas no painel de incidentes/)).toBeVisible();
  await timeline.getByLabel("Severidade").selectOption("Erro");
  await expect(events.getByRole("row")).toHaveCount(3);
  await page.getByRole("button", { name: "Próxima", exact: true }).click();
  await expect(events.getByRole("row")).toHaveCount(3);
  expect(incidentRequests).toBe(2);
  await page.getByRole("button", { name: "Ocultar incidentes" }).click();
  await expect(timeline.getByRole("table")).toHaveCount(0);
  await page.getByRole("button", { name: "Consultar possíveis relações" }).click();
  await expect(page.getByRole("region", { name: "Incidentes no período da chamada" }).getByRole("alert"))
    .toContainText("Seu papel não tem permissão");
  await expect(timeline.getByText(/Consulte a situação do histórico/)).toBeVisible();
  await expect(timeline.getByRole("table")).toHaveCount(0);
});


test("Health Intelligence distingue o processo do estado funcional e mostra a lacuna", async ({ page }) => {
  let includeRC2 = true;
  await simulateAPI(page, { health: async (route) => route.fulfill({ json: {
    observed_at: "2026-12-14T20:00:00Z", stale: false, storage_available: true, history_truncated: false,
    operations: {
      node: "fixture-node", storage_available: true, incidents_truncated: false,
      incidents: [{
        id: "a".repeat(32), unit: "luminor-sbc-media.service", severity: "critical", status: "resolved",
        initial_state: "unavailable", final_state: "healthy", started_at: "2026-12-14T18:45:00Z",
        last_occurrence_at: "2026-12-14T18:50:00Z", recovered_at: "2026-12-14T18:55:00Z",
        observed_ms: 20_000, reason: "ng_probe_failed", latest_evidence: "ng_pong",
      }, {
        id: "b".repeat(32), unit: "luminor-sbc-media-rc2@optimized.service", severity: "critical", status: "dismissed",
        initial_state: "unavailable", final_state: "unknown", started_at: "2026-12-14T18:45:00Z",
        last_occurrence_at: "2026-12-14T18:50:00Z", dismissed_at: "2026-12-14T18:56:00Z",
        observed_ms: 20_000, reason: "rc2_not_running", latest_evidence: "rc2_not_configured",
      }],
      availability: [{
        unit: "luminor-sbc-media.service", from: "2026-12-14T18:00:00Z", through: "2026-12-14T20:00:00Z",
        available_ms: 60_000, unavailable_ms: 20_000, unknown_ms: 30_000,
      }],
    },
    components: [
      { unit: "luminor-sbc-signaling.service", process: "running", functional: "unknown", reason: "sip_metrics_probe_failed",
        assessment: { state: "degraded", phase: "sustained" } },
      { unit: "luminor-sbc-media.service", process: "running", functional: "unavailable", reason: "ng_probe_failed" },
    ],
    history: [
      { kind: "observation_gap", observed_at: "2026-12-14T18:00:00Z", reason: "agent_resumed" },
      { unit: "luminor-sbc-media.service", kind: "unit_restarted", observed_at: "2026-12-14T18:30:00Z", reason: "systemd_invocation_changed" },
    ],
    transcoding: includeRC2 ? {
      components: [
        { unit: "luminor-sbc-media-rc2@reference.service", process: "running", functional: "healthy", reason: "rc2_ready" },
        { unit: "luminor-sbc-media-rc2@optimized.service", process: "stopped", functional: "unavailable", reason: "rc2_not_running" },
      ],
      history: [
        { kind: "observation_gap", observed_at: "2026-12-14T18:00:00Z", reason: "agent_resumed" },
        { kind: "observation_gap", observed_at: "2026-12-14T18:05:00Z", reason: "agent_resumed" },
        { unit: "luminor-sbc-media-rc2@optimized.service", kind: "unit_restarted", observed_at: "2026-12-14T18:15:00Z", reason: "systemd_invocation_changed" },
      ],
      history_truncated: false, storage_available: true,
    } : undefined,
  } }) });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Health Intelligence" }).click();
  await expect(page.getByRole("row", { name: /RTPengine.*Em execução.*Indisponível.*NG sem resposta/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /OpenSIPS.*Em execução.*Desconhecido.*Exportador SIP sem resposta válida.*Degradado.*Falha sustentada/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /RC.2 Standard.*Em execução.*Saudável.*resposta NG recebida/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /RC.2 Luminor Optimized.*Unidade reiniciada/ })).toBeVisible();
  const history = page.getByRole("table", { name: "Eventos de saúde" });
  const filter = page.getByLabel("Componente do histórico");
  await expect(history.getByText("Node Agent retomado")).toHaveCount(2);
  await filter.selectOption("luminor-sbc-media.service");
  await expect(history.getByRole("row")).toHaveCount(3);
  await expect(history.getByRole("row", { name: /RTPengine.*Unidade reiniciada/ })).toBeVisible();
  await expect(history.getByText("Node Agent retomado")).toHaveCount(1);
  await expect(history).not.toContainText("RC.2");
  await filter.selectOption("luminor-sbc-media-rc2@optimized.service");
  await expect(history.getByRole("row")).toHaveCount(4);
  await expect(history.getByRole("row", { name: /RC.2 Luminor Optimized.*Unidade reiniciada/ })).toBeVisible();
  await expect(history.getByText("Node Agent retomado")).toHaveCount(2);
  await expect(history).not.toContainText("RTPengine");
  await expect(page.getByRole("table", { name: "Incidentes de saúde" })).toContainText("Crítica · Resolvido");
  await expect(page.getByRole("table", { name: "Incidentes de saúde" })
    .getByRole("row", { name: /RC.2 Luminor Optimized/ })).toContainText("Crítica · Fora de escopo");
  await expect(page.getByRole("table", { name: "Disponibilidade observada" })).toContainText("30 s");
  await expect(page.getByRole("table", { name: "Disponibilidade observada" })).toContainText("75%");
  await page.getByLabel("Período").selectOption("1");
  await expect(page.getByText("Nenhum evento disponível no período observado.")).toBeVisible();
  includeRC2 = false;
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(page.getByText("O componente selecionado está ausente do histórico recebido.")).toBeVisible();
  await expect(filter).toHaveValue("luminor-sbc-media-rc2@optimized.service");
  await expect(page.getByLabel("Período")).toHaveValue("1");
  await expect(history).toHaveCount(0);
});

test("Call Intelligence passa o período e abre a chamada escolhida", async ({ page }) => {
  const identity = { node: "lab", boot: "c".repeat(32), logical_call: "d".repeat(64) };
  const started = 1797253200000000;
  const overview = {
    state: "failed", started_us: started, answered_us: null, ended_us: started + 500000,
    setup_us: null, total_us: 500000, billable_us: null, pdd_us: null,
    answer_sip_code: null, final_sip_code: 486,
  };
  await simulateAPI(page, {
    callSearch: async (route) => {
      const params = new URL(route.request().url()).searchParams;
      expect(params.get("node")).toBe("lab");
      expect(params.get("final_sip_code")).toBe("486");
      expect(Date.parse(params.get("to")!) - Date.parse(params.get("from")!)).toBe(3600000);
      return route.fulfill({ json: { calls: [{ identity, overview, search_started_us: started }], next: "" } });
    },
    callIntelligence: async (route) => route.fulfill({ json: {
      identity, overview, milestones: [], legs: [], attempts: [], sip_trace: null, next: "",
    } }),
  });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Início do período").fill("2026-12-14T19:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T20:00");
  await page.getByLabel("Nó do período").fill("lab");
  await page.getByLabel("Código SIP final").fill("486");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await page.getByRole("button", { name: "Detalhes de dddddddddddd" }).click();
  await expect(page.getByRole("region", { name: "Resumo da chamada" })).toContainText(identity.logical_call);
});

test("Call Intelligence exporta apenas a página autorizada da busca como CSV", async ({ page }) => {
  const identity = { node: 'nó,"laboratório"\r\nlinha', boot: " =1+1", logical_call: "\tidentidade" };
  const secondIdentity = { node: "página-2", boot: "boot-2", logical_call: "@chamada-2" };
  const started = 1797253200000123;
  const overview = {
    state: "ended", started_us: started, progressed_us: started, answered_us: null, ended_us: null,
    observation_lost_us: started + 1000000, setup_us: 0, total_us: null, billable_us: 0, pdd_us: null,
    answer_sip_code: null, final_sip_code: 486,
  };
  let requests = 0;
  let releaseSecondPage = () => {};
  const secondPageReady = new Promise<void>((resolve) => { releaseSecondPage = resolve; });
  await simulateAPI(page, {
    callSearch: async (route) => {
      requests++;
      const params = new URL(route.request().url()).searchParams;
      if (params.get("node") === "restrito") return route.fulfill({ status: 403, json: { error: "Busca negada." } });
      if (params.get("node") === "vazio") return route.fulfill({ json: { calls: [], next: "" } });
      const secondPage = params.get("after") === "cursor-segunda-pagina";
      if (secondPage) await secondPageReady;
      return route.fulfill({ json: {
        calls: [{ identity: secondPage ? secondIdentity : identity, overview, search_started_us: started,
          unrecognized_private_field: "não exportar" }],
        next: secondPage ? "" : "cursor-segunda-pagina",
      } });
    },
  });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  const exportButton = page.getByRole("button", { name: "Exportar página CSV" });
  await expect(exportButton).toHaveCount(0);
  await page.getByLabel("Início do período").fill("2026-12-14T19:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T20:00");
  await page.getByRole("button", { name: "Pesquisar período" }).click();

  const header = '"node","boot","logical_call","search_started_utc","state","started_utc","progressed_utc","answered_utc","ended_utc","observation_lost_utc","setup_us","total_us","billable_us","pdd_us","answer_sip_code","final_sip_code"\r\n';
  const overviewCells = '"2026-12-14T13:00:00.000123Z","ended","2026-12-14T13:00:00.000123Z","2026-12-14T13:00:00.000123Z",,,"2026-12-14T13:00:01.000123Z",0,,0,,,486\r\n';
  async function exportCSV() {
    const pending = page.waitForEvent("download");
    await exportButton.focus();
    await exportButton.press("Enter");
    const download = await pending;
    expect(download.suggestedFilename()).toBe("luminor-chamadas-pagina.csv");
    return readFile((await download.path())!, "utf8");
  }
  await expect(page.getByText("Página 1 · 1 chamada")).toBeVisible();
  expect(await exportCSV()).toBe(header + `"nó,""laboratório""\r\nlinha","' =1+1","'\tidentidade",${overviewCells}`);
  expect(requests).toBe(1);

  await page.getByRole("button", { name: "Próxima", exact: true }).click();
  await expect(exportButton).toHaveCount(0);
  releaseSecondPage();
  await expect(page.getByText("Página 2 · 1 chamada")).toBeVisible();
  expect(await exportCSV()).toBe(header + `"página-2","boot-2","'@chamada-2",${overviewCells}`);
  expect(requests).toBe(2);

  await page.getByRole("button", { name: "Anterior", exact: true }).click();
  await expect(page.getByText("Página 1 · 1 chamada")).toBeVisible();
  expect(await exportCSV()).toBe(header + `"nó,""laboratório""\r\nlinha","' =1+1","'\tidentidade",${overviewCells}`);
  expect(requests).toBe(3);

  await page.getByLabel("Nó do período").fill("vazio");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await expect(page.getByText("Sem chamadas com início observado no período.")).toBeVisible();
  await expect(exportButton).toHaveCount(0);
  await page.getByLabel("Nó do período").fill("restrito");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await expect(page.getByText("Seu papel não tem permissão para esta operação.")).toBeVisible();
  await expect(exportButton).toHaveCount(0);
});

test("Call Intelligence exporta o período submetido sem cursor e preserva os bytes do CSV", async ({ page }) => {
  const identity = { node: "lab", boot: "boot", logical_call: "chamada" };
  const started = 1797253200000123;
  const overview = { state: "ended", final_sip_code: 486 };
  const header = "node,logical_call,total_us\n";
  const csv = header + "lab,chamada,9223372036854775807\n";
  let submitted = "";
  let exports = 0;
  let searches = 0;
  let releaseSecond!: () => void;
  const secondPage = new Promise<void>((resolve) => { releaseSecond = resolve; });
  await simulateAPI(page, {
    callSearch: async (route) => {
      searches++;
      const params = new URL(route.request().url()).searchParams;
      const second = params.has("after");
      if (!second) submitted = params.toString();
      expect(["lab & nó", "vazio"]).toContain(params.get("node"));
      expect(params.get("final_sip_code")).toBe("486");
      expect(Date.parse(params.get("to")!) - Date.parse(params.get("from")!)).toBe(3600000);
      if (second) await secondPage;
      return route.fulfill({ json: {
        calls: params.get("node") === "vazio" ? [] : [{ identity, overview, search_started_us: started }],
        next: second || params.get("node") === "vazio" ? "" : "cursor=segunda",
      } });
    },
    callExport: async (route) => {
      exports++;
      const url = new URL(route.request().url());
      expect(route.request().method()).toBe("GET");
      expect(route.request().headers().accept).toBe("text/csv");
      expect(url.searchParams.has("after")).toBe(false);
      expect(url.searchParams.toString()).toBe(submitted);
      return route.fulfill({ contentType: "text/csv; charset=utf-8", body: url.searchParams.get("node") === "vazio" ? header : csv });
    },
  });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  const button = page.getByRole("button", { name: "Exportar período CSV" });
  await expect(button).toHaveCount(0);
  await page.getByLabel("Início do período").fill("2026-12-14T19:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T20:00");
  await page.getByLabel("Nó do período").fill("lab & nó");
  await page.getByLabel("Código SIP final").fill("486");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await expect(page.getByText("Página 1 · 1 chamada")).toBeVisible();
  await expect(button).toBeVisible();
  expect(exports).toBe(0);
  await page.getByRole("button", { name: "Próxima", exact: true }).click();
  await expect(button).toHaveCount(0);
  releaseSecond();
  await expect(page.getByText("Página 2 · 1 chamada")).toBeVisible();
  // Edits to the form must not change the filters of the displayed result.
  await page.getByLabel("Nó do período").fill("vazio");
  async function exportPeriod(expected: string) {
    const pendingDownload = page.waitForEvent("download");
    await button.press("Enter");
    const download = await pendingDownload;
    expect(download.suggestedFilename()).toBe("luminor-cdr-periodo.csv");
    expect(await readFile((await download.path())!)).toEqual(Buffer.from(expected));
  }
  await expect(page.getByRole("button", { name: "Exportar página CSV" })).toBeVisible();
  await exportPeriod(csv);
  expect(exports).toBe(1);
  expect(searches).toBe(2);
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await expect(page.getByText("Sem chamadas com início observado no período.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Exportar página CSV" })).toHaveCount(0);
  await exportPeriod(header);
  expect(exports).toBe(2);
  expect(searches).toBe(3);
});

test("Call Intelligence informa erros da exportação de período sem gerar arquivos", async ({ page }) => {
  let status = 413;
  let downloads = 0;
  page.on("download", () => { downloads++; });
  await simulateAPI(page, {
    callSearch: async (route) => {
      if (new URL(route.request().url()).searchParams.get("node") === "negado") return route.fulfill({ status: 403 });
      return route.fulfill({ json: { calls: [], next: "" } });
    },
    callExport: async (route) => route.fulfill({ status, json: { error: "fixture" } }),
  });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Início do período").fill("2026-12-14T19:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T20:00");
  await page.getByLabel("Nó do período").fill("negado");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  const button = page.getByRole("button", { name: "Exportar período CSV" });
  await expect(page.getByRole("alert")).toContainText("Seu papel não tem permissão para esta operação");
  await expect(button).toHaveCount(0);
  await page.getByLabel("Nó do período").fill("lab");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await expect(button).toBeVisible();
  for (const [code, message] of [
    [413, "Reduza o período e pesquise novamente"],
    [400, "Confira os dados informados"],
    [403, "Seu papel não tem permissão para esta operação"],
    [503, "O serviço solicitado está indisponível"],
    [200, "Não foi possível acessar a Management API"],
  ] as const) {
    status = code;
    await button.click();
    await expect(page.getByRole("alert")).toContainText(message);
    await expect(button).toBeEnabled();
  }
  status = 401;
  await button.click();
  await expect(page.getByRole("button", { name: "Entrar" })).toBeVisible();
  expect(downloads).toBe(0);
});

for (const action of ["alterar os filtros", "atualizar"] as const) test(`Call Intelligence cancela a exportação pendente ao ${action}`, async ({ page }) => {
  let releaseFirst!: () => void;
  const gate = new Promise<void>((resolve) => { releaseFirst = resolve; });
  let finishFirst!: () => void;
  const finished = new Promise<void>((resolve) => { finishFirst = resolve; });
  let exports = 0;
  let downloads = 0;
  page.on("download", () => { downloads++; });
  await simulateAPI(page, {
    callSearch: async (route) => route.fulfill({ json: { calls: [], next: "" } }),
    callExport: async (route) => {
      exports++;
      const node = new URL(route.request().url()).searchParams.get("node");
      if (exports === 1) {
        await gate;
        try {
          await route.fulfill({ contentType: "text/csv", body: "node\nantigo\n" });
        } catch {
          // The browser can already have cancelled the interception.
        } finally {
          finishFirst();
        }
        return;
      }
      return route.fulfill({ contentType: "text/csv", body: `node\n${node}\n` });
    },
  });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Início do período").fill("2026-12-14T19:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T20:00");
  await page.getByLabel("Nó do período").fill("lab");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  const button = page.getByRole("button", { name: "Exportar período CSV" });
  const firstRequest = page.waitForRequest(/\/call-intelligence\/calls\/export\?/);
  await button.click();
  await firstRequest;
  await expect(button).toBeDisabled();
  await expect(page.getByRole("status").filter({ hasText: "Preparando exportação" })).toBeVisible();
  await expect.poll(() => exports).toBe(1);
  if (action === "alterar os filtros") {
    await page.getByLabel("Nó do período").fill("outro");
    await page.getByRole("button", { name: "Pesquisar período" }).click();
  } else {
    await page.getByRole("button", { name: "Atualizar" }).click();
  }
  await expect(button).toBeEnabled();
  releaseFirst();
  await finished;
  const pendingDownload = page.waitForEvent("download");
  await button.click();
  const download = await pendingDownload;
  expect(await readFile((await download.path())!, "utf8")).toBe(`node\n${action === "alterar os filtros" ? "outro" : "lab"}\n`);
  expect(exports).toBe(2);
  expect(downloads).toBe(1);
});

test("Call Intelligence recusa exportação quando a precisão numérica está indisponível", async ({ page }) => {
  const identity = { node: "lab", boot: "boot", logical_call: "chamada" };
  const started = 1797253200000123;
  const unsafe = Number.MAX_SAFE_INTEGER + 1;
  const overview = {
    state: "ended", started_us: started, progressed_us: null, answered_us: null, ended_us: started,
    observation_lost_us: null, setup_us: 0, total_us: 0, billable_us: null, pdd_us: null,
    answer_sip_code: null, final_sip_code: 486,
  };
  await page.addInitScript(() => {
    const create = URL.createObjectURL.bind(URL);
    let count = 0;
    Object.defineProperty(URL, "exportProbe", { get: () => count });
    URL.createObjectURL = (blob) => { count++; return create(blob); };
  });
  await simulateAPI(page, {
    callSearch: async (route) => {
      const params = new URL(route.request().url()).searchParams;
      const secondPage = params.get("after") === "cursor";
      const valid = params.get("node") === "seguro";
      const values = valid ? overview : { ...overview,
        ended_us: secondPage ? started : unsafe, total_us: secondPage ? unsafe : 0,
      };
      return route.fulfill({ json: {
        calls: [{ identity, overview: values, search_started_us: started }],
        next: valid || secondPage ? "" : "cursor",
      } });
    },
  });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Início do período").fill("2026-12-14T19:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T20:00");
  await page.getByRole("button", { name: "Pesquisar período" }).click();

  const exportButton = page.getByRole("button", { name: "Exportar página CSV" });
  const warning = page.getByText("Não foi possível exportar a página sem perder precisão numérica.");
  const objectURLCount = () => page.evaluate(() => (URL as typeof URL & { exportProbe: number }).exportProbe);
  await exportButton.click();
  await expect(warning).toBeVisible();
  expect(await objectURLCount()).toBe(0);
  await page.getByRole("button", { name: "Próxima", exact: true }).click();
  await expect(page.getByText("Página 2 · 1 chamada")).toBeVisible();
  await expect(warning).toHaveCount(0);
  await exportButton.click();
  await expect(warning).toBeVisible();
  expect(await objectURLCount()).toBe(0);

  await page.getByLabel("Nó do período").fill("seguro");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await expect(page.getByText("Página 1 · 1 chamada")).toBeVisible();
  await expect(warning).toHaveCount(0);
  const pending = page.waitForEvent("download");
  await exportButton.click();
  expect((await pending).suggestedFilename()).toBe("luminor-chamadas-pagina.csv");
  expect(await objectURLCount()).toBe(1);
  await expect(warning).toHaveCount(0);
});

test("Call Intelligence consulta recusas sob demanda com período e nó", async ({ page }) => {
  let requests = 0;
  const admission = {
    node: "lab", boot: "c".repeat(32), transaction_digest: "e".repeat(64), observed_us: 1797253200000000,
    ingress: "pbx", route: "legacy-1", group: "operators", policy: "session", scope: "route_group", sip_code: 503,
  };
  await simulateAPI(page, {
    callSearch: async (route) => {
      expect(new URL(route.request().url()).searchParams.get("final_sip_code")).toBe("486");
      return route.fulfill({ json: { calls: [], next: "" } });
    },
    routingAdmissions: async (route) => {
      requests++;
      const params = new URL(route.request().url()).searchParams;
      expect([...params.keys()].sort()).toEqual(["from", "node", "to"]);
      expect(Date.parse(params.get("to")!) - Date.parse(params.get("from")!)).toBe(3600000);
      if (params.get("node") === "restrito") {
        return route.fulfill({ status: 403, json: { error: "Acesso às recusas negado." } });
      }
      if (params.get("node") === "vazio") return route.fulfill({ json: { decisions: [], truncated: false } });
      expect(params.get("node")).toBe("lab");
      return route.fulfill({ json: { decisions: [
        { ...admission, cause: "quota_exhausted" },
        { ...admission, transaction_digest: "f".repeat(64), cause: "reservation_denied" },
        { ...admission, transaction_digest: "a".repeat(64), route: undefined, group: undefined,
          policy: "routing", scope: "destination", cause: "no_matching_route", sip_code: 404 },
        { ...admission, transaction_digest: "b".repeat(64), policy: "routing", cause: "no_healthy_trunk" },
      ], truncated: true } });
    },
  });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Call Intelligence" }).click();
  await page.getByLabel("Início do período").fill("2026-12-14T19:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T20:00");
  await page.getByLabel("Código SIP final").fill("486");
  const search = async (node: string) => {
    await page.getByLabel("Nó do período").fill(node);
    await page.getByRole("button", { name: "Pesquisar período" }).click();
  };
  const calls = page.getByRole("region", { name: "Chamadas por período" });
  const panel = page.getByRole("region", { name: "Recusas de admissão" });
  const open = panel.getByRole("button", { name: "Consultar recusas do período" });
  await search("lab");
  await expect(calls).toContainText("Sem chamadas com início observado no período.");
  await expect(open).toHaveAttribute("aria-expanded", "false");
  expect(requests).toBe(0);
  await open.click();
  const table = panel.getByRole("table", { name: "Recusas de admissão no período" });
  await expect(table.getByRole("row")).toHaveCount(5);
  await expect(table.getByRole("columnheader", { name: "Resposta SIP local" })).toBeVisible();
  await expect(table.getByRole("row").filter({ hasText: "Quota atingida" })).toContainText("Reserva de sessão · Grupo de rotas");
  await expect(table.getByRole("row").filter({ hasText: "causa indeterminada" })).toContainText("503");
  const unmatched = table.getByRole("row").filter({ hasText: "Nenhuma rota correspondente" });
  await expect(unmatched).toContainText("Roteamento · Destino");
  await expect(unmatched.getByRole("cell").nth(3)).toHaveText("Indisponível");
  await expect(unmatched).toContainText("404");
  const unavailable = table.getByRole("row").filter({ hasText: "Nenhum tronco elegível pelas sondas" });
  await expect(unavailable).toContainText("Roteamento · Grupo de rotas");
  await expect(unavailable).toContainText("legacy-1 · operators");
  await expect(unavailable).toContainText("503");
  await expect(panel.getByRole("status")).toContainText("64 recusas mais recentes");
  await search("restrito");
  await expect(table).toHaveCount(0);
  await open.click();
  await expect(panel.getByRole("alert")).toContainText("Seu papel não tem permissão para esta operação.");
  await expect(calls).toContainText("Sem chamadas com início observado no período.");
  await search("vazio");
  await open.click();
  await expect(panel.getByRole("status")).toHaveText("Sem recusas registradas no período.");
  expect(requests).toBe(3);
});


test("lista sessões individuais de mídia e atualiza a visão ao encerrar", async ({ page }) => {
  const activeId = "B2B.4718@relay";
  let calls = [activeId, "B2B.4719@relay"];
  let unavailable = false;
  await simulateAPI(page, { mediaSessions: (route) => unavailable
    ? route.fulfill({ status: 503 })
    : route.fulfill({ json: { calls, limit: 2, limit_reached: calls.length === 2 } }) });
  await page.goto("/");
  await signIn(page);

  const sessions = page.getByRole("region", { name: "Sessões de mídia" });
  const list = sessions.getByRole("list", { name: "Identificadores de sessão do RTPengine" });
  await expect(list.getByRole("listitem")).toHaveText([activeId, "B2B.4719@relay"]);
  await expect(sessions.getByText("Limite de listagem atingido. A contagem é parcial.")).toBeVisible();

  unavailable = true;
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(sessions.getByRole("alert")).toBeVisible();
  await expect(list).toHaveCount(0);
  await expect(sessions.getByText("Nenhuma sessão de mídia listada.")).toHaveCount(0);

  unavailable = false;
  calls = [];
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(sessions.getByText("Nenhuma sessão de mídia listada.")).toBeVisible();
  await expect(list).toHaveCount(0);
});

async function signIn(page: Page) {
  await page.getByLabel("Usuário").fill("operador-teste");
  await page.getByLabel("Senha").fill("senha-ficticia");
  await page.getByLabel("Código TOTP").fill("975310");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("heading", { name: "Visão geral" })).toBeVisible();
}

test("compara duas revisões distintas no histórico e apresenta as diferenças", async ({ page }) => {
  const base = { id: 11, description: "Rota anterior", created_at: "2026-12-01T09:00:00Z",
    profile_sha256: "a".repeat(64), opensips_sha256: "b".repeat(64) };
  const target = { id: 12, description: "Rota atual", created_at: "2026-12-01T10:00:00Z",
    profile_sha256: "c".repeat(64), opensips_sha256: "d".repeat(64) };
  const comparisons: string[] = [];
  await simulateAPI(page, { revisions: [target, base], compare: async (route) => {
    const { pathname, search } = new URL(route.request().url());
    comparisons.push(pathname + search);
    if (comparisons.length === 1) return route.fulfill({ status: 503, json: { error: "Comparação indisponível" } });
    await route.fulfill({ json: { base, target, first_changed_line: 42,
      removed: ["destino anterior"], added: ["destino atual"], restart_required: true } });
  } });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Revisões" }).click();
  await page.getByRole("combobox", { name: "Revisão base", exact: true }).selectOption("11");
  const destination = page.getByRole("combobox", { name: "Revisão de destino", exact: true });
  await expect(destination.locator('option[value="11"]')).toBeDisabled();
  expect(comparisons).toEqual([]);
  await destination.selectOption("12");
  await expect(page.getByRole("alert")).toContainText("O serviço solicitado está indisponível.");
  await page.getByRole("button", { name: "Recarregar comparação" }).click();
  await expect(page.getByText("A troca exige reinício", { exact: false })).toBeVisible();
  const hashes = page.getByRole("region", { name: "Hashes das revisões comparadas" });
  await expect(hashes.getByRole("row", { name: `#11 ${base.profile_sha256} ${base.opensips_sha256}` })).toBeVisible();
  await expect(hashes.getByRole("row", { name: `#12 ${target.profile_sha256} ${target.opensips_sha256}` })).toBeVisible();
  await page.getByText("Diferenças do artefato a partir da linha 42").click();
  await expect(page.getByText("destino anterior", { exact: true })).toBeVisible();
  await expect(page.getByText("destino atual", { exact: true })).toBeVisible();
  expect(comparisons).toEqual(Array(2).fill("/api/v1/config/versions/12/compare?base=11"));
});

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
  const mediaRequests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/v1/media/metrics/stream") mediaRequests.push(request.url());
  });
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
  await expect(page.getByRole("region", { name: "Telemetria de mídia" })).toHaveCount(0);
  expect(mediaRequests).toEqual([]);
});

test("401 em leitura protegida remove a sessão em memória", async ({ page }) => {
  await simulateAPI(page, { expiredRevisions: true });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Revisões" }).click();
  await expect(page.getByText("Sua sessão expirou. Entre novamente.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Acessar o console" })).toBeVisible();
});

type MediaFixture = {
  requests: { authorization: string | null; url: string }[];
  aborted: number;
  push: (chunk: string) => void;
  close: () => void;
};

declare global {
  interface Window { mediaFixture: MediaFixture }
}

async function addMediaFixture(page: Page) {
  await page.addInitScript(() => {
    const originalFetch = window.fetch.bind(window);
    const encoder = new TextEncoder();
    let controller: ReadableStreamDefaultController<Uint8Array> | undefined;
    const fixture: MediaFixture = {
      requests: [],
      aborted: 0,
      push: (chunk) => { controller?.enqueue(encoder.encode(chunk)); },
      close: () => { controller?.close(); controller = undefined; },
    };
    window.mediaFixture = fixture;
    window.fetch = async (input, init) => {
      if (typeof input !== "string" || !input.startsWith("/api/v1/media/metrics/stream")) {
        return originalFetch(input, init);
      }
      fixture.requests.push({ authorization: new Headers(init?.headers).get("Authorization"), url: input });
      const body = new ReadableStream<Uint8Array>({
        start(current) {
          controller = current;
          init?.signal?.addEventListener("abort", () => {
            if (controller !== current) return;
            fixture.aborted += 1;
            current.error(new DOMException("Stream interrupted", "AbortError"));
            controller = undefined;
          }, { once: true });
        },
      });
      return new Response(body, { headers: { "Content-Type": "text/event-stream; charset=utf-8" } });
    };
  });
}

function statisticsFrame(sessions: number) {
  return "event: statistics\r\ndata: " + JSON.stringify({
    sessions, transcoded_media: 0, packets_per_second: 20, bytes_per_second: 2048,
    relayed_packets: 123, relay_errors: 2, rejected_sessions: 0,
  }) + "\r\n\r\n";
}

test("telemetria SSE atualiza a amostra, sinaliza falha e encerra a conexão no logout", async ({ page }) => {
  await simulateAPI(page);
  await addMediaFixture(page);
  await page.goto("/");
  await signIn(page);
  const telemetry = page.getByRole("region", { name: "Telemetria de mídia" });
  const sessions = telemetry.getByText("Total de sessões no relay", { exact: true }).locator("..").locator("dd");
  await expect(telemetry.getByRole("status")).toContainText("Aguardando a primeira amostra");
  await expect.poll(() => page.evaluate(() => window.mediaFixture.requests)).toEqual([
    { authorization: `Bearer ${token}`, url: "/api/v1/media/metrics/stream" },
  ]);

  const first = statisticsFrame(0);
  await page.evaluate((chunk) => window.mediaFixture.push(chunk), first.slice(0, -1));
  await expect(sessions).toHaveCount(0);
  await page.evaluate((chunk) => window.mediaFixture.push(chunk), first.slice(-1));
  await expect(sessions).toHaveText("0");
  await page.evaluate((chunk) => window.mediaFixture.push(chunk), ": heartbeat\n\n" + statisticsFrame(1));
  await expect(sessions).toHaveText("1");
  await page.evaluate(() => window.mediaFixture.push("event: unavailable\ndata: {}\n\n"));
  await expect(telemetry.getByRole("status")).toContainText("Telemetria de mídia indisponível");
  await expect(sessions).toHaveCount(0);
  await page.evaluate(() => window.mediaFixture.close());
  await expect.poll(() => page.evaluate(() => window.mediaFixture.requests.length)).toBe(2);
  await page.evaluate((chunk) => window.mediaFixture.push(chunk), statisticsFrame(1));
  await expect(sessions).toHaveText("1");

  await page.getByRole("button", { name: "Sair" }).press("Enter");
  await expect(page.getByText("Sessão encerrada.")).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.mediaFixture.aborted)).toBe(1);
  await expect(telemetry).toHaveCount(0);
});

test("evento de autorização removida encerra o stream sem reconectar", async ({ page }) => {
  await page.clock.install();
  await simulateAPI(page);
  await addMediaFixture(page);
  await page.goto("/");
  await signIn(page);
  await expect.poll(() => page.evaluate(() => window.mediaFixture.requests.length)).toBe(1);
  await page.evaluate(() => window.mediaFixture.push("event: forbidden\ndata: {}\n\n"));
  await expect(page.getByRole("region", { name: "Telemetria de mídia" }).getByRole("status"))
    .toContainText("perdeu a permissão de leitura de mídia");
  await expect.poll(() => page.evaluate(() => window.mediaFixture.aborted)).toBe(1);
  await page.clock.fastForward(16000);
  expect(await page.evaluate(() => window.mediaFixture.requests.length)).toBe(1);
});

test("evento de sessão revogada encerra o stream e remove a sessão", async ({ page }) => {
  await simulateAPI(page);
  await addMediaFixture(page);
  await page.goto("/");
  await signIn(page);
  await expect.poll(() => page.evaluate(() => window.mediaFixture.requests.length)).toBe(1);
  await page.evaluate(() => window.mediaFixture.push("event: unauthorized\ndata: {}\n\n"));
  await expect(page.getByText("Sua sessão expirou. Entre novamente.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Acessar o console" })).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.mediaFixture.aborted)).toBe(1);
});

test("telemetria pausa em aba oculta e retoma quando volta a ficar visível", async ({ page }) => {
  await simulateAPI(page);
  await addMediaFixture(page);
  await page.goto("/");
  await signIn(page);
  const telemetry = page.getByRole("region", { name: "Telemetria de mídia" });
  await expect.poll(() => page.evaluate(() => window.mediaFixture.requests.length)).toBe(1);
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect(telemetry.getByRole("status")).toContainText("atualização pausada", { ignoreCase: true });
  await expect.poll(() => page.evaluate(() => window.mediaFixture.aborted)).toBe(1);
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, value: false });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect.poll(() => page.evaluate(() => window.mediaFixture.requests.length)).toBe(2);
  await page.getByRole("button", { name: "Rede" }).press("Enter");
  await expect.poll(() => page.evaluate(() => window.mediaFixture.aborted)).toBe(2);
});

test("401 ao abrir o stream remove a sessão", async ({ page }) => {
  await simulateAPI(page);
  await page.route("**/api/v1/media/metrics/stream", async (route) => {
    expect(route.request().headers().authorization).toBe(`Bearer ${token}`);
    return route.fulfill({ status: 401 });
  });
  await page.goto("/");
  await page.getByLabel("Usuário").fill("operador-teste");
  await page.getByLabel("Senha").fill("senha-ficticia");
  await page.getByLabel("Código TOTP").fill("975310");
  await page.getByRole("button", { name: "Entrar" }).press("Enter");
  await expect(page.getByText("Sua sessão expirou. Entre novamente.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Acessar o console" })).toBeVisible();
});

async function openSimulator(page: Page) {
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: "Simulador de rotas" }).click();
  await page.getByLabel("Revisão", { exact: true }).fill("12");
  await page.getByLabel("Trunk de ingresso").fill("pbx-lab");
}

test("prévia HMR preserva mensagem colada, alterações e hashes da revisão", async ({ page }) => {
  const marker = '<b data-fixture="sip">valor literal</b>';
  const invite = [
    "INVITE sip:7000@example.test SIP/2.0", "To: <sip:7000@example.test>", "CSeq: 1 INVITE",
    "X-Lab-Result: before", "X-Lab-Private: internal", "Content-Length: 4", "", "a", "b",
  ].join("\r\n");
  const reply = [
    "SIP/2.0 503 Service Unavailable", "To: <sip:7000@example.test>;tag=test", "CSeq: 1 INVITE",
    "Content-Length: 0", "", "",
  ].join("\n");
  const resultInvite = invite.replace("X-Lab-Result: before\r\nX-Lab-Private: internal", `x-lab-result: after\r\nx-lab-marker: ${marker}`);
  const resultReply = reply.replace("503 Service Unavailable", "502 Bad Gateway");
  const hashes = { profile_sha256: "a".repeat(64), artifact_sha256: "b".repeat(64) };
  await simulateAPI(page, { headerPreview: async (route) => {
    const body = route.request().postDataJSON();
    if (body.number === undefined) {
      expect(body).toEqual({ revision_id: 12, inbound: "pbx-lab", message: invite });
      return route.fulfill({ json: { revision_id: 12, decision: {
        ...hashes, original: invite, result: resultInvite, errors: [],
        added: [{ header: "x-lab-marker", before: [], after: [marker], rule: "marker" }],
        changed: [{ header: "x-lab-result", before: ["before"], after: ["after"], rule: "normalize" }],
        removed: [{ header: "x-lab-private", before: ["internal"], after: [], rule: null }],
      } } });
    }
    expect(body).toEqual({ revision_id: 12, inbound: "pbx-lab", number: "7000", message: reply });
    return route.fulfill({ json: { revision_id: 12, decision: {
      ...hashes, original: reply, result: resultReply, errors: [], added: [], removed: [], changed: [],
      status_mapping: { before: 503, after: 502 },
    } } });
  } });
  await openSimulator(page);
  const mode = page.getByLabel("Tipo de simulação");
  await mode.selectOption("invite");
  const message = page.getByLabel("Mensagem SIP");
  const preview = page.getByRole("button", { name: "Gerar prévia" });
  await expect(page.getByLabel("Número recebido")).toHaveCount(0);
  await message.evaluate((editor, text) => {
    const data = new DataTransfer();
    data.setData("text/plain", text);
    editor.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true }));
  }, invite);
  await message.fill(invite);
  await preview.press("Enter");
  await expect(page.getByRole("heading", { name: "Prévia HMR da revisão #12" })).toBeVisible();
  expect(await page.getByLabel("Mensagem original").textContent()).toBe(invite);
  expect(await page.getByLabel("Mensagem resultante").textContent()).toBe(resultInvite);
  await expect(page.getByText(marker, { exact: true })).toBeVisible();
  await expect(page.locator("b[data-fixture]")).toHaveCount(0);
  for (const title of ["Cabeçalhos adicionados", "Cabeçalhos alterados", "Cabeçalhos removidos"]) {
    await expect(page.getByRole("heading", { name: title })).toBeVisible();
  }
  await expect(page.getByText(hashes.profile_sha256, { exact: true })).toBeVisible();
  await expect(page.getByText(hashes.artifact_sha256, { exact: true })).toBeVisible();

  await mode.selectOption("response");
  await expect(page.getByRole("heading", { name: "Prévia HMR da revisão #12" })).toHaveCount(0);
  await page.getByLabel("Número recebido no INVITE").fill("7000");
  await message.fill(reply);
  await preview.click();
  await expect(page.getByText("503 → 502", { exact: true })).toBeVisible();
  await expect(page.getByText("Nenhum cabeçalho alterado.")).toBeVisible();
  expect(await page.getByLabel("Mensagem resultante").textContent()).toBe(resultReply);
});

test("prévia HMR valida o tamanho em UTF-8 e exibe os detalhes do 422 como texto", async ({ page }) => {
  const detail = 'expected a non-100 response <b data-fixture="error">to an initial INVITE</b>';
  const message = "SIP/2.0 100 Trying\n\n";
  await simulateAPI(page, { headerPreview: async (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision_id: 12, inbound: "pbx-lab", number: "7000", message });
    return route.fulfill({ status: 422, json: { errors: [detail] } });
  } });
  await openSimulator(page);
  await page.getByLabel("Tipo de simulação").selectOption("response");
  await page.getByLabel("Número recebido no INVITE").fill("7000");
  const input = page.getByLabel("Mensagem SIP");
  const preview = page.getByRole("button", { name: "Gerar prévia" });
  await input.fill("é".repeat(32768));
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("65.535 bytes em UTF-8");
  await input.fill(message);
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("A API rejeitou os dados informados.");
  await expect(page.getByText(detail, { exact: true })).toBeVisible();
  await expect(page.locator("b[data-fixture]")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Prévia HMR da revisão #12" })).toHaveCount(0);
});
