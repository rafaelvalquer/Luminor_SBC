import { expect, test, type Page } from "@playwright/test";

const started = 1797253200000000;
const observedAt = "2026-12-14T20:00:00Z";
const revisions = [12, 11].map((id) => ({ id, created_by: 7, description: `Perfil ${id}`, created_at: observedAt,
  profile_sha256: "a".repeat(64), opensips_sha256: "b".repeat(64) }));
const active = { id: 5, revision_id: 12, previous_revision_id: 11, status: "applied", operation: "publish", requested_at: observedAt };

async function login(page: Page, role = "operator") {
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: {
    access_token: "monitoring-fixture-token", expires_at: new Date(Date.now() + 120_000).toISOString(), user: { username: "noc", role },
  } }));
  await page.goto("/");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("fixture");
  await page.getByRole("button", { name: "Entrar" }).click();
}

test("chamadas usam cursor opaco e detalhe com tentativas de cada rota", async ({ page }) => {
  await login(page);
  const identity = { node: "lab", boot: "a".repeat(32), logical_call: "b".repeat(64) };
  const overview = { state: "failed", started_us: started, answered_us: null, ended_us: started + 200_000,
    setup_us: null, total_us: 200_000, billable_us: null, pdd_us: null, answer_sip_code: null, final_sip_code: 486 };
  let paged = false;
  let evaluation: {
    excluded_candidates: { trunk: string; reason: string }[];
    passed_admission_checks: { policy: string; scope: string }[];
  } | undefined;
  await page.route(/\/call-intelligence\/calls\?/, (route) => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("final_sip_code")).toBe("486");
    if (params.has("after")) {
      expect(params.get("after")).toBe("opaque-fixture");
      paged = true;
    }
    return route.fulfill({ json: { calls: [{ identity, overview, search_started_us: started }], next: paged ? "" : "opaque-fixture" } });
  });
  await page.route(/\/call-intelligence\/calls\/detail\?/, (route) => route.fulfill({ json: {
    identity, overview, milestones: [], legs: [], attempts: [{ leg: "egress", attempt: 1,
      milestones: [{ phase: "cdr.ended", observed_us: started + 200_000, sip_response: 486 }] }], sip_trace: null, next: "",
  } }));
  await page.route(/\/call-intelligence\/calls\/routing\?/, (route) => {
    expect(Object.fromEntries(new URL(route.request().url()).searchParams)).toEqual(identity);
    const routeFields = { ingress: "pbx", route: "r1", group: "operators", strategy: "priority", profile_sha256: "c".repeat(64) };
    return route.fulfill({ json: { truncated: false, attempts: [
      { ...routeFields, attempt: 1, observed_us: started, next_hop_host: "192.0.2.30", egress_trunk: "operator_a", evaluation },
      { ...routeFields, attempt: 2, observed_us: started + 100_000, next_hop_host: "192.0.2.40", egress_trunk: "operator_d", retry_sip_code: 503 },
    ] } });
  });
  await page.getByRole("link", { name: "Chamadas e CDRs" }).click();
  await page.getByLabel("Início do período").fill("2026-12-14T18:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T19:00");
  await page.getByLabel("Código SIP final", { exact: true }).selectOption("486");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await expect(page.getByText("Página 1 · 1 registro exibido · Há outra página")).toBeVisible();
  await page.getByRole("button", { name: "Próxima", exact: true }).click();
  await expect(page.getByText("Página 2 · 1 registro exibido · Fim dos resultados")).toBeVisible();
  const openDetails = page.getByRole("button", { name: "Detalhes de bbbbbbbbbbbb" });
  await openDetails.press("Enter");
  await expect(page.getByRole("heading", { name: "Investigação da chamada" })).toBeFocused();
  await expect(openDetails).toHaveAttribute("aria-current", "true");
  await page.getByRole("tab", { name: "Resumo" }).press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Tentativas e roteamento" })).toBeFocused();
  await expect(page.getByRole("table", { name: "Marcos da tentativa 1" })).toContainText("486");
  expect(paged).toBe(true);

  const showRouting = page.getByRole("button", { name: "Consultar Routing Trace" });
  const hideRouting = page.getByRole("button", { name: "Ocultar Routing Trace" });
  const decisions = page.getByRole("table", { name: "Decisões de roteamento por tentativa" });
  const evaluationSummary = page.getByText("Avaliação de roteamento da tentativa 1", { exact: true });
  await showRouting.press("Enter");
  await expect(decisions).toContainText("192.0.2.30");
  await expect(decisions).toContainText("192.0.2.40");
  await expect(evaluationSummary).toHaveCount(0);

  await hideRouting.press("Enter");
  evaluation = {
    excluded_candidates: [{ trunk: "operator_c", reason: "probe_ineligible" }, { trunk: "operator_b", reason: "number_policy" }],
    passed_admission_checks: [{ policy: "rate", scope: "global" }, { policy: "session", scope: "ip_group" }],
  };
  await showRouting.press("Enter");
  await expect(evaluationSummary).toBeVisible();
  await expect(page.getByText("operator_c · Indisponível na sondagem")).toBeHidden();
  await evaluationSummary.press("Enter");
  await expect(page.getByText("operator_c · Indisponível na sondagem")).toBeVisible();
  await expect(page.getByText("operator_b · Regra de numeração")).toBeVisible();
  await expect(page.getByText("Taxa de chamadas · Global")).toBeVisible();
  await expect(page.getByText("Reserva de sessão · Grupo de IP")).toBeVisible();
  await expect(page.getByText("Avaliação de roteamento da tentativa 2", { exact: true })).toHaveCount(0);

  await hideRouting.press("Enter");
  evaluation = { excluded_candidates: [], passed_admission_checks: [] };
  await showRouting.press("Enter");
  await expect(evaluationSummary).toBeVisible();
  await evaluationSummary.press("Enter");
  await expect(page.getByText("Nenhum tronco descartado.")).toBeVisible();
  await expect(page.getByText("Nenhuma verificação de admissão aprovada.")).toBeVisible();

  await hideRouting.press("Enter");
  const denial = Promise.withResolvers<void>();
  await page.route(/\/call-intelligence\/calls\/routing\?/, async (route) => {
    await denial.promise;
    await route.fulfill({ status: 403, json: {} });
  });
  await showRouting.press("Enter");
  const events = page.getByRole("region", { name: "Routing Trace", exact: true });
  await expect(events.getByRole("status")).toHaveText("Carregando…");
  denial.resolve();
  await expect(events.getByRole("alert")).toHaveText("Seu papel não tem permissão para esta operação.");
  await expect(decisions).toHaveCount(0);
  await expect(evaluationSummary).toHaveCount(0);
  await page.getByRole("button", { name: "Fechar investigação" }).press("Enter");
  await expect(openDetails).toBeFocused();
  await expect(page.getByRole("heading", { name: "Investigação da chamada" })).toHaveCount(0);
});

test("investigação em viewport estreita informa captura parcial e consulta Ladder sob demanda", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 820 });
  await login(page);
  const identity = { node: "lab", boot: "generation", logical_call: "fixture-call" };
  const traceID = "a".repeat(64);
  let ladderReads = 0;
  await page.route(/\/call-intelligence\/calls\/detail\?/, (route) => {
    expect(Object.fromEntries(new URL(route.request().url()).searchParams)).toEqual(identity);
    return route.fulfill({ json: {
      identity,
      overview: { state: "establishing", started_us: started, progressed_us: null, answered_us: null,
        ended_us: null, observation_lost_us: null, setup_us: null, total_us: null, billable_us: null, pdd_us: null,
        answer_sip_code: null, final_sip_code: null },
      milestones: [], legs: [], attempts: [], sip_trace: { id: traceID, partial: true }, next: "",
    } });
  });
  await page.route(new RegExp(`/api/v1/sip-traces/${traceID}\\?`), (route) => {
    ladderReads++;
    return route.fulfill({ status: 403, json: {} });
  });
  await page.route(/\/call-intelligence\/calls\/media\?/, (route) => route.fulfill({ json: {
    attempts: [{ attempt: 1, observed_us: started + 200_000, ingress: {
      received_audio_codec: "PCMA",
      rtp: { packets: 0, bytes: 0, errors: 0 },
    }, egress: {} }],
    truncated: true,
  } }));
  await page.evaluate(() => { window.location.hash = "#/calls"; });
  await page.getByText("Busca avançada por identidade", { exact: true }).click();
  await page.getByLabel("Nó da chamada", { exact: true }).fill(identity.node);
  await page.getByLabel("Geração do OpenSIPS").fill(identity.boot);
  await page.getByLabel("Luminor Call ID").fill(identity.logical_call);
  await page.getByRole("button", { name: "Consultar chamada" }).press("Enter");
  const overview = page.getByRole("region", { name: "Resumo da chamada" });
  await expect(overview.getByText("Em estabelecimento")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole("tab", { name: "SIP Ladder" }).click();
  await expect(page.getByRole("heading", { name: "SIP Ladder" })).toBeVisible();
  await expect(page.getByText("Captura SIP parcial.")).toBeVisible();
  expect(ladderReads).toBe(0);
  await page.getByRole("button", { name: "Abrir SIP Ladder" }).press("Enter");
  await expect(page.getByRole("region", { name: "Captura SIP associada" }).getByRole("alert"))
    .toHaveText("Seu papel não tem permissão para esta operação.");
  expect(ladderReads).toBe(1);
  await page.getByRole("tab", { name: "Mídia e RTCP", exact: true }).click();
  await page.getByRole("button", { name: "Consultar mídia por tentativa" }).press("Enter");
  await expect(page.getByText("Exibindo apenas as primeiras tentativas com observações de mídia registradas.")).toBeVisible();
  await expect(page.getByText("Codec de áudio recebido predominante · Entrada: PCMA · Saída: Sem medição")).toBeVisible();
  const media = page.getByRole("table", { name: "Contadores de mídia da tentativa 1" });
  await expect(media.getByRole("row", { name: "Entrada RTP 0 0 0", exact: true })).toBeVisible();
  await expect(media.getByRole("row", { name: "Saída RTP Sem medição", exact: true })).toBeVisible();
  await expect(page.getByText("Sem indicadores de qualidade RTCP nesta tentativa.")).toBeVisible();
  await expect(page.getByRole("table", { name: "Qualidade RTCP da tentativa 1" })).toHaveCount(0);
});

test("mídia indica limite do inventário e consulta RC.2 sob demanda", async ({ page }) => {
  await login(page);
  await page.route("**/api/v1/media/sessions", (route) => route.fulfill({ json: {
    calls: ["rtp-fixture"], limit: 1, limit_reached: true,
  } }));
  let instancesReads = 0;
  await page.route("**/api/v1/media/transcoding/instances", (route) => {
    instancesReads++;
    return route.fulfill({ json: { instances: [
      { engine: "standard", status: "not_installed", startup_verified: false },
      { engine: "luminor_optimized", status: "not_running", startup_verified: false },
    ] } });
  });
  await page.evaluate(() => { window.location.hash = "#/media"; });
  await page.getByRole("tab", { name: "Telemetria" }).press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Sessões RTP" })).toBeFocused();
  await expect(page.getByText("1 sessão RTP retornada · listagem parcial (limite da API: 1)")).toBeVisible();
  await expect(page.getByRole("table", { name: "Sessões de mídia do RTPengine" })).toContainText("rtp-fixture");
  await page.getByRole("tab", { name: "Sessões RTP" }).press("ArrowRight");
  await expect(page.getByRole("heading", { name: "Relays Standard e W2" })).toBeVisible();
  expect(instancesReads).toBe(0);
  await page.getByRole("button", { name: "Consultar diagnóstico das instâncias" }).press("Enter");
  await expect(page.getByText("Unidade RC.2 ausente")).toBeVisible();
  await expect(page.getByText("Unidade RTPengine fora de execução")).toBeVisible();
  expect(instancesReads).toBe(1);
});

test("SIP Ladder conserva perna, parcialidade e retenção da API", async ({ page }) => {
  await login(page);
  const trace = { id: "a".repeat(64), node: "lab", first_us: started, partial: true };
  let expired = false;
  await page.route(/\/api\/v1\/sip-traces\?/, (route) => route.fulfill({ json: { traces: [trace], next: "" } }));
  await page.route(new RegExp(`/api/v1/sip-traces/${trace.id}\\?`), (route) => expired ? route.fulfill({ status: 410, json: {} }) :
    route.fulfill({ json: { trace, next: "", milestones: [], messages: [{ id: "1", observed_us: started, leg: "egress",
      direction: "in", attempt: 2, method: "INVITE", cseq: 1, status: 200 }] } }));
  await page.getByRole("link", { name: "SIP Ladder" }).click();
  await page.getByRole("button", { name: /Abrir ladder/ }).click();
  await expect(page.getByRole("row", { name: /Destino 2 → SBC.*200/ })).toBeVisible();
  await expect(page.getByText("Captura parcial.", { exact: false })).toBeVisible();
  expired = true;
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Esta captura expirou");
});

test("Health Intelligence preserva estado funcional desconhecido e lacunas", async ({ page }) => {
  await login(page, "viewer");
  await page.route("**/api/v1/system/health/history", (route) => route.fulfill({ json: {
    observed_at: observedAt, stale: false, storage_available: true, history_truncated: false,
    components: [{ unit: "luminor-sbc-signaling.service", process: "running", functional: "unknown",
      reason: "sip_metrics_probe_failed", assessment: { state: "degraded", phase: "sustained" } }],
    history: [{ kind: "observation_gap", observed_at: "2026-12-14T18:00:00Z", reason: "agent_resumed" }],
  } }));
  await page.getByRole("link", { name: "Health Intelligence" }).click();
  await page.getByText("Histórico e diagnóstico detalhado").click();
  await expect(page.getByRole("row", { name: /OpenSIPS.*Em execução.*Desconhecido.*Degradado/ })).toBeVisible();
  await expect(page.getByText("Node Agent retomado").first()).toBeVisible();
  await expect(page.getByRole("link", { name: "SIP Ladder" })).toHaveCount(0);
});

test("histórico compara revisões sem exibir material de autenticação", async ({ page }) => {
  await login(page);
  await page.route("**/api/v1/config/versions", (route) => route.fulfill({ json: revisions }));
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: { active, latest: active } }));
  await page.route("**/api/v1/config/versions/12/validations", (route) => route.fulfill({ json: [{ id: 1,
    checked_at: observedAt, actor_id: 7, result: "approved" }] }));
  await page.route("**/api/v1/config/versions/12/compare?base=11", (route) => route.fulfill({ json: {
    base: revisions[1], target: revisions[0], first_changed_line: 22, restart_required: true,
    removed: ["transport=udp", "secret_env = FIXTURE_PRIVATE_REF", 'modparam("tls_mgm", "certificate", "/fixture-ca.pem")'], added: ["transport=tls"],
  } }));
  await page.getByRole("link", { name: "Histórico de configuração" }).click();
  await expect(page.getByRole("region", { name: "Implantação" }).getByText("#12", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "#12", exact: true }).click();
  await expect(page.getByRole("table", { name: "Validações registradas" })).toContainText("Aprovada");
  await page.getByLabel("Revisão base").selectOption("11");
  await page.getByLabel("Revisão de destino").selectOption("12");
  await expect(page.getByText("transport=tls")).toBeVisible();
  await expect(page.getByText("[linha sensível oculta]", { exact: false })).toBeVisible();
  await expect(page.getByText("FIXTURE_PRIVATE_REF")).toHaveCount(0);
  await expect(page.getByText("fixture-ca.pem", { exact: false })).toHaveCount(0);
});

test("rollback opt-in exige confirmação e vincula o pedido à implantação ativa", async ({ page }) => {
  test.skip(process.env.VITE_ROUTING_V2_DEPLOY !== "1", "Ação de deploy habilitada somente no build de teste opt-in");
  await login(page, "admin");
  let rollbacks = 0;
  let latest = active;
  await page.route("**/api/v1/config/versions", (route) => route.fulfill({ json: revisions }));
  await page.route("**/api/v1/config/deployments", (route) => route.fulfill({ json: { active, latest } }));
  await page.route("**/api/v1/config/rollback", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision_id: 11, restart_authorized: true, expected_active_deployment_id: 5 });
    rollbacks++;
    latest = { ...active, id: 6, operation: "rollback", status: "pending", revision_id: 11 };
    return route.fulfill({ status: 202, json: latest });
  });
  await page.getByRole("link", { name: "Histórico de configuração" }).click();
  await page.getByRole("button", { name: "Restaurar revisão #11" }).click();
  await expect(page.getByRole("button", { name: "Solicitar restauração" })).toBeDisabled();
  await page.getByRole("button", { name: "Cancelar", exact: true }).click();
  expect(rollbacks).toBe(0);
  await page.getByRole("button", { name: "Restaurar revisão #11" }).click();
  await page.getByRole("checkbox", { name: "Autorizar reinício da sinalização" }).check();
  await page.getByRole("button", { name: "Solicitar restauração" }).click();
  await expect(page.getByRole("region", { name: "Implantação" })).toContainText("Pendente");
  expect(rollbacks).toBe(1);
});


test("inventário SIP é consultado sob demanda, com cursor opaco, expiração e recusa", async ({ page }) => {
  let reads = 0;
  let denied = false;
  await login(page);
  await page.route("**/api/v1/sip/sessions?*", (route) => {
    reads++;
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("limit")).toBe("16");
    if (denied) return route.fulfill({ status: 403, json: {} });
    if (params.has("cursor")) {
      expect(params.get("cursor")).toBe("opaque.1");
      return route.fulfill({ status: 409, json: {} });
    }
    return route.fulfill({ json: { version: 1, next_cursor: "opaque.1", legs: [
      { call_id: "leg-01", call_key: "sample", direction: "ingress", from_tag: "a", to_tag: "b",
        from_uri: "sip:100@pbx.invalid", to_uri: "sip:200@trunk.invalid", state: "confirmed", age_seconds: 0 },
    ] } });
  });
  await page.getByRole("link", { name: "Chamadas e CDRs" }).click();
  const inventory = page.getByRole("tab", { name: "Pernas SIP" });
  await expect(inventory).toBeVisible();
  expect(reads).toBe(0);
  await inventory.click();
  const table = page.getByRole("table", { name: "Pernas do OpenSIPS" });
  await expect(table).toContainText("sip:100@pbx.invalid");
  await expect(table).toContainText("0 s");
  await page.getByLabel("Pesquisar nesta página").fill("ausente");
  await expect(page.getByText(/0 de 1 pernas nesta página/)).toBeVisible();
  await page.getByRole("button", { name: "Próxima" }).click();
  await expect(page.getByRole("alert")).toContainText("cursor expirou");
  await page.getByRole("button", { name: "Tentar novamente" }).click();
  await expect(table).toBeVisible();
  denied = true;
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("não tem permissão");
  await expect(table).toHaveCount(0);
});

test("pesquisa por números aplica escopo no cursor e nas duas exportações", async ({ page }) => {
  await login(page);
  const node = "sbc-historico";
  const source = "+551140000102";
  const destination = "002140000201";
  const overview = { state: "failed", started_us: started, progressed_us: null, answered_us: null,
    ended_us: started + 2_000_000, observation_lost_us: null, setup_us: null, total_us: 2_000_000,
    billable_us: null, pdd_us: null, answer_sip_code: null, final_sip_code: 699 };
  const expectedFilters = { node, origin_number: source, destination_number: destination, final_sip_code: "699" };
  const identity = { node, boot: "boot-antigo", logical_call: "fixture-call-numbers" };
  let pagesRead = 0;
  await page.route(/\/call-intelligence\/calls\/nodes\?/, (route) => {
    expect([...new URL(route.request().url()).searchParams.keys()]).toEqual(["from", "to"]);
    return route.fulfill({ json: { nodes: ["sbc-atual", node] } });
  });
  await page.route(/\/call-intelligence\/calls\?/, (route) => {
    const params = Object.fromEntries(new URL(route.request().url()).searchParams);
    expect(params).toMatchObject(expectedFilters);
    pagesRead++;
    return route.fulfill({ json: { calls: [{
      identity, overview, origin_number: source, destination_number: destination, search_started_us: started,
    }], next: params.after ? "" : "cursor-opaco" } });
  });
  await page.route(/\/call-intelligence\/calls\/detail\?/, (route) => route.fulfill({ json: {
    identity, overview, origin_number: source, destination_number: destination, milestones: [], legs: [], attempts: [], sip_trace: null, next: "",
  } }));
  await page.route(/\/call-intelligence\/calls\/export\?/, (route) => {
    const params = Object.fromEntries(new URL(route.request().url()).searchParams);
    expect(params).toMatchObject(expectedFilters);
    expect(params.after).toBeUndefined();
    return route.fulfill({ contentType: "text/csv", body: "origin_number,destination_number\n" + source + "," + destination + "\n" });
  });
  await page.getByRole("link", { name: "Chamadas e CDRs" }).click();
  await page.getByLabel("Início do período").fill("2026-12-14T18:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T19:00");
  await page.getByLabel("Número de origem").fill("+55 (11) 4000-0102");
  await page.getByLabel("Número de destino").fill("00 (21) 4000-0201");
  await page.getByLabel("Nó", { exact: true }).selectOption(node);
  const code = page.getByLabel("Código SIP final", { exact: true });
  await expect(code.locator("option")).toHaveCount(502);
  await code.selectOption("manual");
  await page.getByLabel("Código SIP final manual").fill("699");
  await page.getByRole("button", { name: "Pesquisar período" }).press("Enter");
  await expect(page.getByRole("table", { name: "Chamadas no período" })).toContainText(source);
  await page.getByRole("button", { name: "Próxima", exact: true }).click();
  await expect(page.getByText("Página 2 · 1 registro exibido · Fim dos resultados")).toBeVisible();
  await page.getByRole("button", { name: "Detalhes de fixture-call" }).click();
  await expect(page.getByRole("region", { name: "Resumo da chamada" })).toContainText(destination);
  await page.getByRole("button", { name: "Fechar investigação" }).click();
  await expect(page.getByRole("button", { name: "Detalhes de fixture-call" })).toBeFocused();
  expect(pagesRead).toBe(2);
  const currentFile = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar página CSV" }).click();
  expect((await currentFile).suggestedFilename()).toBe("luminor-chamadas-pagina.csv");
  await page.getByLabel("Escopo do CSV").selectOption("period");
  const fullFile = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar período CSV" }).click();
  expect((await fullFile).suggestedFilename()).toBe("luminor-cdr-periodo.csv");
});

test("lista de nós indisponível permite consulta manual sem alterar históricos", async ({ page }) => {
  await login(page);
  await page.route(/\/call-intelligence\/calls\/nodes\?/, (route) => route.fulfill({ status: 503, json: {} }));
  await page.route(/\/call-intelligence\/calls\?/, (route) => {
    expect(new URL(route.request().url()).searchParams.get("node")).toBe("sbc-legado");
    return route.fulfill({ json: { calls: [], next: "" } });
  });
  await page.getByRole("link", { name: "Chamadas e CDRs" }).click();
  await page.getByLabel("Início do período").fill("2026-12-14T18:00");
  await page.getByLabel("Fim do período").fill("2026-12-14T19:00");
  await expect(page.getByText(/Lista de nós indisponível/)).toBeVisible();
  await page.getByLabel("Nó exato").fill("sbc-legado");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await expect(page.getByText("Sem chamadas com início observado no período.")).toBeVisible();
  await page.getByRole("button", { name: "Limpar filtros" }).click();
  await expect(page.getByLabel("Início do período")).toHaveValue("");
  await expect(page.getByRole("region", { name: "Resultados da pesquisa" })).toHaveCount(0);
});

test("saúde destaca serviços e distingue incidentes observados", async ({ page }) => {
  await login(page);
  await page.route("**/api/v1/system/overview", (route) => route.fulfill({ json: {
    sampled_at: new Date().toISOString(), health: [
      { id: "opensips", label: "OpenSIPS", process: "running", probe: "responding", health: "healthy" },
      { id: "w2", label: "RTPengine W2", process: "running", probe: "failed", health: "degraded" },
    ], points: [], trunks: [], window_start: new Date().toISOString(),
  } }));
  await page.route("**/api/v1/system/health/history", (route) => route.fulfill({ json: {
    observed_at: new Date().toISOString(), stale: false, history: [], components: [], storage_available: true,
    history_truncated: false, operations: { storage_available: true, incidents_truncated: false,
      incidents: [{ status: "open" }], availability: [] },
  } }));
  await page.getByRole("link", { name: "Health Intelligence" }).click();
  await expect(page.getByRole("region", { name: "Estado geral" })).toContainText("Atenção");
  await expect(page.getByRole("region", { name: "Serviços observados" })).toContainText("1 com falha");
  await expect(page.getByRole("region", { name: "Incidentes abertos" })).toContainText("1");
  await expect(page.getByRole("row", { name: /RTPengine W2.*Em execução.*Sem resposta.*Degradado/ })).toBeVisible();
  await page.getByRole("button", { name: "Abrir RTPengine W2" }).click();
  await expect(page.getByRole("heading", { name: "Detalhes · RTPengine W2" })).toBeVisible();
});
