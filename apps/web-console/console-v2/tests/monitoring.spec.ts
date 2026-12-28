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
  await page.getByLabel("Código SIP final").fill("486");
  await page.getByRole("button", { name: "Pesquisar período" }).click();
  await page.getByRole("button", { name: "Próxima", exact: true }).click();
  await page.getByRole("button", { name: "Detalhes de bbbbbbbbbbbb" }).click();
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
  const events = page.getByRole("region", { name: "Eventos observados" });
  await expect(events.getByRole("status")).toHaveText("Carregando…");
  denial.resolve();
  await expect(events.getByRole("alert")).toHaveText("Seu papel não tem permissão para esta operação.");
  await expect(decisions).toHaveCount(0);
  await expect(evaluationSummary).toHaveCount(0);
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
  await expect(page.getByRole("row", { name: /OpenSIPS.*Em execução.*Desconhecido.*Degradado/ })).toBeVisible();
  await expect(page.getByText("Node Agent retomado")).toBeVisible();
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
