import { expect, test, type Page, type Route } from "@playwright/test";

test.skip(process.env.VITE_ROUTING_V2 !== "1", "Editor disponível em builds opt-in");

const base = {
  id: 12, description: "Perfil base", created_at: "2026-12-01T12:00:00Z",
  profile_sha256: "a".repeat(64), opensips_sha256: "b".repeat(64),
};
const draft = { ...base, id: 13, description: "Plano V2", profile_sha256: "c".repeat(64), opensips_sha256: "d".repeat(64) };
const profile = {
  listener: "127.0.0.1",
  routes: [{ inbound: "pbx", outbound: "carrier", match: "771234" }],
  trunks: [
    { id: "pbx", direction: "inbound", address: "192.0.2.10", port: 5060 },
    { id: "carrier", direction: "outbound", address: "192.0.2.20", port: 5060 },
    { id: "alt", direction: "outbound", address: "192.0.2.21", port: 5060, transport: "tcp" },
  ],
  media_profiles: { voz: { caller: "rtp", callee: "rtp" }, seguro: { caller: "sdes", callee: "sdes" } },
  header_rules: [{ name: "legado" }],
};
const plan = {
  id: "ddd-sp", name: "DDD São Paulo", description: "", enabled: true, priority: 100,
  period: {}, direction: "outbound", inbound: "pbx", target: { trunk: "carrier" }, media_profile: "voz",
  a: { filter: { source: "original", kind: "any" }, manipulation: { source: "original", kind: "keep" } },
  b: { filter: { source: "normalized", kind: "length", minimum: 8, maximum: 8 },
    manipulation: { source: "normalized", kind: "affix", strip: 0, prepend: "11", append: "" } },
};

async function openManager(page: Page, options: {
  role?: "operator" | "viewer"; persisted?: boolean; override?: (path: string, route: Route) => Promise<boolean>;
} = {}) {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/auth/login") return route.fulfill({ json: {
      access_token: "local-fixture", expires_at: new Date(Date.now() + 3600000).toISOString(),
      user: { username: "operador", role: options.role ?? "admin" },
    } });
    expect(route.request().headers().authorization).toBe("Bearer local-fixture");
    if (await options.override?.(path, route)) return;
    if (path === "/api/v1/system/status") return route.fulfill({ json: { healthy: true, units: [] } });
    if (path === "/api/v1/media/sessions") return route.fulfill({ json: { calls: [] } });
    if (path === "/api/v1/config/deployments") return route.fulfill({ json: { active: null, latest: null } });
    if (path === "/api/v1/config/versions") {
      return options.role === "viewer" ? route.fulfill({ status: 403 }) : route.fulfill({ json: [base] });
    }
    if (path === "/api/v1/config/versions/12") return route.fulfill({ json: {
      ...base,
      profile: options.persisted ? { ...profile, routes: undefined, routing_v2: { routes: [plan] } } : profile,
    } });
    return route.fulfill({ status: 404 });
  });
  await page.goto("/");
  await signInManager(page);
}

async function signInManager(page: Page) {
  await page.getByLabel("Usuário").fill("operador");
  await page.getByLabel("Senha").fill("senha-ficticia");
  await page.getByLabel("Código TOTP").fill("975310");
  await page.getByRole("button", { name: "Entrar" }).press("Enter");
  await page.getByRole("button", { name: "Gerenciador de rotas" }).press("Enter");
}

test("edita uma engine RC.2 e mantém as demais configurações da revisão", async ({ page }) => {
  const expectedProfile = {
    ...profile,
    media_profiles: {
      ...profile.media_profiles,
      voz: { ...profile.media_profiles.voz, transcoding_engine: "luminor_optimized" },
    },
  };
  let saved = false;
  await openManager(page, { override: async (path, route) => {
    if (path === "/api/v1/config/drafts") {
      expect(route.request().postDataJSON().profile).toEqual(expectedProfile);
      saved = true;
      await route.fulfill({ status: 201, json: draft });
    } else if (path === "/api/v1/config/versions" && saved) {
      await route.fulfill({ json: [draft, base] });
    } else if (path === "/api/v1/config/versions/13") {
      await route.fulfill({ json: { ...draft, profile: expectedProfile } });
    } else if (path === "/api/v1/config/versions/13/compare") {
      await route.fulfill({ json: { base, target: draft, removed: [], added: [], restart_required: true } });
    } else if (path === "/api/v1/config/validate") {
      expect(route.request().postDataJSON()).toEqual({ revision_id: 13 });
      await route.fulfill({ json: { id: 17, result: "approved", revision_id: 13 } });
    } else if (path === "/api/v1/config/publish") {
      throw new Error("A UI tentou publicar um rascunho RC.2");
    } else return false;
    return true;
  } });

  const engine = page.getByRole("combobox", { name: "Engine do perfil voz" });
  const compile = page.getByRole("button", { name: "Compilar e criar rascunho" });
  await expect(engine.locator("option")).toHaveText(["STANDARD ENGINE", "LUMINOR OPTIMIZED ENGINE"]);
  await expect(engine).toHaveValue("standard");
  await engine.selectOption("luminor_optimized");
  await expect(compile).toBeEnabled();
  await engine.selectOption("standard");
  await expect(compile).toBeDisabled();
  await engine.selectOption("luminor_optimized");
  await page.getByLabel("Descrição da revisão").fill(draft.description);
  await compile.press("Enter");
  await expect(page.getByText("Rascunho #13 criado.")).toBeVisible();
  await page.getByRole("button", { name: "Validar com a engine" }).press("Enter");
  await expect(page.getByText("Validação aprovada.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Publicar revisão #13" })).toHaveCount(0);
  await page.getByRole("button", { name: "Atualizar revisões" }).press("Enter");
  await page.getByRole("combobox", { name: "Revisão", exact: true }).selectOption("13");
  await expect(engine).toHaveValue("luminor_optimized");
  await expect(page.getByRole("combobox", { name: "Engine do perfil seguro" })).toHaveValue("standard");
  await page.getByRole("button", { name: "Revisar rascunho RC.2 #13" }).press("Enter");
  await expect(page.getByText("A publicação deste rascunho RC.2 está bloqueada", { exact: false })).toBeVisible();
});

test("consulta a biblioteca medida e o motivo de indisponibilidade por instância", async ({ page }) => {
  const hash = "d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d";
  let checks = 0;
  await openManager(page, { persisted: true, override: async (path, route) => {
    if (path !== "/api/v1/media/transcoding/instances") return false;
    checks++;
    await route.fulfill({ json: { instances: [
      { engine: "standard", active_state: "active", status: "ready", startup_verified: true,
        version: "1.0.0-rc.2", library_path: "/opt/luminor/transcoding-engine/1.0.0-rc.2/reference/lib/libbcg729.so.0",
        library_sha256: hash },
      { engine: "luminor_optimized", active_state: "inactive", status: "not_running", startup_verified: false },
    ] } });
    return true;
  } });
  await page.getByRole("button", { name: "Consultar diagnóstico das instâncias" }).press("Enter");
  await expect(page.getByText(hash, { exact: true })).toBeVisible();
  await expect(page.getByText("Unidade RTPengine fora de execução")).toBeVisible();
  await page.getByRole("button", { name: "Atualizar diagnóstico das instâncias" }).press("Enter");
  await expect.poll(() => checks).toBe(2);
});

test("compila e valida o rascunho com NAPs da revisão e números A/B independentes", async ({ page }) => {
  let posts = 0;
  await openManager(page, { override: async (path, route) => {
    if (path === "/api/v1/config/drafts") {
      posts++;
      expect(route.request().postDataJSON()).toEqual({
        description: draft.description,
        profile: { ...profile, routes: [], routing_v2: { routes: [plan] } },
      });
      await route.fulfill({ status: 201, json: draft });
    } else if (path === "/api/v1/config/versions/13/compare") {
      expect(new URL(route.request().url()).searchParams.get("base")).toBe("12");
      await route.fulfill({ json: { base, target: draft, first_changed_line: 4, removed: ["old"], added: ["new"], restart_required: true } });
    } else if (path === "/api/v1/config/validate") {
      expect(route.request().postDataJSON()).toEqual({ revision_id: 13 });
      await route.fulfill({ json: { id: 17, result: "approved", revision_id: 13 } });
    } else if (path === "/api/v1/routing/simulate-v2") {
      expect(route.request().postDataJSON()).toEqual({ revision_id: 13, inbound: "pbx", number_a: "551140400001", number_b: "22040303" });
      await route.fulfill({ json: { revision_id: 13, decision: {
        a: { original: "551140400001", normalized: null, egress: "551140400001" },
        b: { original: "22040303", normalized: "22040303", egress: "1122040303" },
        selected: plan.id, evaluated_at_unix: 1796212800,
        evaluations: [{ route_id: plan.id, reason: "selected" }],
        attempts: [{ outbound: "carrier", uri: "sip:1122040303@192.0.2.20", from: "<sip:551140400001@127.0.0.1>",
          a: "551140400001", b: "1122040303", attempt: 1 }],
        profile_sha256: draft.profile_sha256, artifact_sha256: draft.opensips_sha256,
      } } });
    } else return false;
    return true;
  } });

  const create = page.getByRole("button", { name: "Nova rota" });
  const mediaEngine = page.getByRole("combobox", { name: "Engine do perfil voz" });
  await mediaEngine.selectOption("luminor_optimized");
  await mediaEngine.selectOption("standard");
  await create.press("Enter");
  await expect(page.getByRole("heading", { name: "Nova rota" })).toBeFocused();
  await page.getByLabel("Identificador").fill(plan.id);
  await page.getByLabel("Nome", { exact: true }).fill(plan.name);
  await page.getByLabel("NAP Origem", { exact: true }).selectOption("pbx");
  await expect(page.getByLabel("NAP Destino", { exact: true }).locator("option")).toHaveText(["Selecione um destino", "carrier"]);
  await page.getByLabel("NAP Destino", { exact: true }).selectOption("carrier");
  await expect(page.getByLabel("Perfil de mídia").locator("option")).toHaveText(["Selecione um perfil", "voz"]);
  await page.getByLabel("Perfil de mídia").selectOption("voz");
  await page.getByLabel("Ativo na revisão").check();
  const filter = page.getByRole("group", { name: "Filtro do número B" });
  await filter.getByLabel("Representação do filtro").selectOption("normalized");
  await filter.getByLabel("Tipo de filtro").selectOption("length");
  await filter.getByLabel("Comprimento mínimo").fill("8");
  await filter.getByLabel("Comprimento máximo").fill("8");
  await expect(filter.getByText("^.{8}$", { exact: true })).toBeVisible();
  const manipulation = page.getByRole("group", { name: "Manipulação do número B" });
  await manipulation.getByLabel("Representação da manipulação").selectOption("normalized");
  await manipulation.getByLabel("Tipo de manipulação").selectOption("affix");
  await manipulation.getByLabel("Prepend · prefixo").fill("11");
  await page.getByRole("button", { name: "Aplicar ao rascunho" }).press("Enter");
  await page.getByLabel("Descrição da revisão").fill(draft.description);
  const compile = page.getByRole("button", { name: "Compilar e criar rascunho" });
  await compile.press("Enter");
  await expect(page.getByRole("alert")).toHaveText(/Confirme a substituição/);
  expect(posts).toBe(0);
  await page.getByLabel("Substituir as rotas legadas de pbx pelas rotas V2 nesta cópia").check();
  await compile.press("Enter");
  await expect(page.getByText("Rascunho #13 criado.")).toBeVisible();
  await expect(page.getByText("Os artefatos comparados são diferentes.")).toBeVisible();
  await page.getByRole("button", { name: "Validar com a engine" }).press("Enter");
  await expect(page.getByText("Validação aprovada.")).toBeVisible();
  await page.getByLabel("NAP Origem da simulação").selectOption("pbx");
  await page.getByLabel("Número A recebido").fill("551140400001");
  await page.getByLabel("Número B recebido").fill("22040303");
  await page.getByRole("button", { name: "Simular revisão" }).press("Enter");
  await expect(page.getByText("1122040303", { exact: true })).toBeVisible();
  await expect(page.getByText("Rota selecionada ddd-sp")).toBeVisible();
});

test("preserva a origem e o rascunho local ao atualizar a lista de revisões", async ({ page }) => {
  let reads = 0;
  let finishRefresh!: () => void;
  const refreshing = new Promise<void>((resolve) => { finishRefresh = resolve; });
  await openManager(page, { persisted: true, override: async (path, route) => {
    if (path !== "/api/v1/config/versions" || ++reads === 1) return false;
    await refreshing;
    await route.fulfill({ json: [draft, base] });
    return true;
  } });

  const edit = page.getByRole("button", { name: "Editar DDD São Paulo" });
  await edit.press("Enter");
  await page.getByLabel("Prioridade").fill("55");
  await page.getByRole("button", { name: "Aplicar ao rascunho" }).press("Enter");
  await page.getByLabel("Descrição da revisão").fill("Ajuste local de prioridade");
  await edit.press("Enter");
  await page.getByLabel("Nome", { exact: true }).fill("Rota ainda em edição");

  const refresh = page.getByRole("button", { name: "Atualizar revisões" });
  await refresh.press("Enter");
  try {
    await expect(page.getByText("Carregando…", { exact: true })).toBeVisible();
    await expect(page.getByLabel("Nome", { exact: true })).toHaveValue("Rota ainda em edição");
    await expect(refresh).toBeFocused();
  } finally {
    finishRefresh();
  }

  const revision = page.getByRole("combobox", { name: "Revisão", exact: true });
  await expect(revision.locator("option")).toHaveText(["#13 · Plano V2", "#12 · Perfil base"]);
  await expect(revision).toHaveValue("12");
  await expect(page.getByRole("heading", { name: "Rotas da revisão #12" })).toBeVisible();
  await expect(page.getByLabel("Nome", { exact: true })).toHaveValue("Rota ainda em edição");
  await expect(page.getByLabel("Prioridade")).toHaveValue("55");
  await expect(page.getByLabel("Descrição da revisão")).toHaveValue("Ajuste local de prioridade");
  await expect(page.getByText("Alterações locais na cópia da revisão #12.")).toBeVisible();
});

test("vincula a rejeição do compilador ao campo e conserva a expressão avançada", async ({ page }) => {
  await openManager(page, { persisted: true, override: async (path, route) => {
    if (path !== "/api/v1/config/drafts") return false;
    expect(route.request().postDataJSON().profile.routing_v2.routes[0].b.manipulation.expression).toBe("/^([0-9]{8})$/11$2/");
    await route.fulfill({ status: 422, json: { error: "profile rejected by compiler", diagnostics: [
      { field: "routing_v2.routes[0].b.manipulation.expression", code: "invalid_number_policy", message: "replacement references an undefined capture" },
    ] } });
    return true;
  } });
  await page.getByRole("button", { name: "Editar DDD São Paulo" }).press("Enter");
  await page.getByLabel("Modo de numeração").selectOption("regex");
  const manipulation = page.getByRole("group", { name: "Manipulação do número B" });
  await manipulation.getByLabel("Tipo de manipulação").selectOption("regex");
  await expect(page.getByRole("option", { name: "Modo Fácil" })).toBeDisabled();
  await manipulation.getByLabel("Expressão de substituição").fill("/^([0-9]{8})$/11$2/");
  await page.getByRole("button", { name: "Aplicar ao rascunho" }).press("Enter");
  await page.getByLabel("Descrição da revisão").fill("Expressão com captura ausente");
  await page.getByRole("button", { name: "Compilar e criar rascunho" }).press("Enter");
  const expression = manipulation.getByLabel("Expressão de substituição");
  await expect(expression).toHaveValue("/^([0-9]{8})$/11$2/");
  await expect(expression).toHaveAttribute("aria-invalid", "true");
  await expect(expression).toHaveAccessibleDescription("replacement references an undefined capture");
});

test("trata autorização da listagem e mantém a consulta do operador sem ações de escrita", async ({ page }) => {
  await openManager(page, { role: "viewer" });
  await expect(page.getByRole("alert").getByText(/Seu papel não tem permissão/)).toBeVisible();
  await page.unrouteAll({ behavior: "wait" });
  await openManager(page, { role: "operator", persisted: true });
  const media = page.getByRole("region", { name: "Perfis de mídia" });
  await expect(media.getByText("STANDARD ENGINE", { exact: true })).toHaveCount(2);
  await expect(media.getByRole("combobox")).toHaveCount(0);
  await page.getByRole("button", { name: "Consultar DDD São Paulo" }).press("Enter");
  await expect(page.getByLabel("Identificador")).toBeDisabled();
  await expect(page.getByRole("button", { name: "Nova rota" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Validar com a engine" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Simulação da revisão #12" })).toBeVisible();
});

test("duplica inativa e preserva o bloco V2 ao excluir todas as rotas", async ({ page }) => {
  await openManager(page, { persisted: true, override: async (path, route) => {
    if (path === "/api/v1/config/drafts") {
      const { profile: profileBody } = route.request().postDataJSON();
      expect(profileBody.routing_v2).toEqual({ routes: [] });
      expect(profileBody).not.toHaveProperty("routes");
      await route.fulfill({ status: 201, json: draft });
    } else if (path === "/api/v1/config/versions/13/compare") {
      await route.fulfill({ json: { base, target: draft, removed: ["old"], added: [], restart_required: true } });
    } else return false;
    return true;
  } });
  await page.getByRole("button", { name: "Duplicar DDD São Paulo" }).press("Enter");
  await expect(page.getByLabel("Identificador")).toHaveValue("ddd-sp-copia-1");
  await expect(page.getByLabel("Ativo na revisão")).not.toBeChecked();
  await page.getByRole("button", { name: "Aplicar ao rascunho" }).press("Enter");
  await page.getByRole("button", { name: "Excluir DDD São Paulo (cópia)", exact: true }).press("Enter");
  await page.getByRole("button", { name: "Excluir DDD São Paulo", exact: true }).press("Enter");
  await page.getByLabel("Descrição da revisão").fill("Plano sem encaminhamento");
  await page.getByRole("button", { name: "Compilar e criar rascunho" }).press("Enter");
  await expect(page.getByText("Rascunho #13 criado.")).toBeVisible();
});

test("retoma o 202 após atualizar revisões e recarregar a página", async ({ page }) => {
  test.skip(process.env.VITE_ROUTING_V2_DEPLOY !== "1", "Publicação disponível em builds opt-in");
  let operationReads = 0;
  let applied = false;
  let latestID = 30;
  const deployment = { id: 31, revision_id: 13, previous_revision_id: 11, operation: "publish", requested_at: "2026-12-01T13:00:00Z" };
  const previous = { ...deployment, id: 30, revision_id: 11, previous_revision_id: undefined, status: "applied" };
  await openManager(page, { persisted: true, override: async (path, route) => {
    if (path === "/api/v1/config/drafts") await route.fulfill({ status: 201, json: draft });
    else if (path === "/api/v1/config/versions/13/compare") {
      await route.fulfill({ json: { base, target: draft, removed: ["old"], added: ["new"], restart_required: true } });
    } else if (path === "/api/v1/config/validate") await route.fulfill({ json: { id: 17, result: "approved", revision_id: 13 } });
    else if (path === "/api/v1/config/publish") {
      expect(route.request().postDataJSON()).toEqual({ revision_id: 13, restart_authorized: true, expected_active_deployment_id: 30 });
      latestID = 31;
      await route.fulfill({ status: 202, json: { ...deployment, status: "pending" } });
    } else if (path === "/api/v1/config/deployments") {
      const current = { ...deployment, status: applied ? "applied" : operationReads === 0 ? "pending" : "applying" };
      if (latestID === 31) operationReads++;
      const latest = latestID === 30 ? previous : latestID === 31 ? current
        : { ...deployment, id: latestID, revision_id: 11, operation: "rollback", status: "failed", finished_at: "2026-12-01T13:10:03Z" };
      await route.fulfill({ json: { active: applied ? current : previous, latest } });
    } else if (path === "/api/v1/config/deployments/31") {
      await route.fulfill({ json: { ...deployment, status: "applied" } });
    } else if (path === "/api/v1/config/rollback") {
      expect(route.request().postDataJSON()).toEqual({ revision_id: 11, restart_authorized: true, expected_active_deployment_id: 31 });
      latestID = 33;
      await route.fulfill({ status: 202, json: { ...deployment, id: 33, revision_id: 11, operation: "rollback", status: "pending" } });
    } else return false;
    return true;
  } });
  await page.getByRole("button", { name: "Desativar DDD São Paulo" }).press("Enter");
  await page.getByLabel("Descrição da revisão").fill(draft.description);
  await page.getByRole("button", { name: "Compilar e criar rascunho" }).press("Enter");
  await page.getByRole("button", { name: "Validar com a engine" }).press("Enter");
  const publish = page.getByRole("button", { name: "Publicar revisão #13" });
  await expect(publish).toBeDisabled();
  await page.getByLabel("Autorizar reinício da sinalização para esta operação").check();
  await publish.press("Enter");
  await expect(page.getByText("Solicitação recebida. Aguarda aplicação.")).toBeVisible();
  await expect(page.getByText("Aplicação em andamento.")).toBeVisible();
  await expect(page.getByText("Última revisão aplicada: #11")).toBeVisible();
  await page.getByRole("button", { name: "Atualizar revisões" }).press("Enter");
  await expect(page.getByText("Aplicação em andamento.")).toBeVisible();
  const readsBeforeReload = operationReads;
  await page.reload();
  await signInManager(page);
  await expect(page.getByText("Aplicação em andamento.")).toBeVisible();
  expect(operationReads).toBeGreaterThan(readsBeforeReload);
  applied = true;
  latestID = 32;
  await expect(page.getByText("Operação solicitada nesta aba #31 · Revisão #13 · Revisão aplicada.")).toBeVisible();
  await page.getByLabel("Autorizar reinício da sinalização para restauração").check();
  await page.getByRole("button", { name: "Restaurar revisão #11" }).press("Enter");
  await expect(page.getByText("Operação #33 · Revisão #11")).toBeVisible();
  await expect(page.getByText("A operação falhou.", { exact: true })).toBeVisible();
});

test("reconsulta o estado após perder a resposta HTTP de uma operação aceita", async ({ page }) => {
  test.skip(process.env.VITE_ROUTING_V2_DEPLOY !== "1", "Publicação disponível em builds opt-in");
  let rollbackRequests = 0;
  let applied = false;
  const first = { id: 31, revision_id: 13, previous_revision_id: 11, operation: "publish", status: "applied" };
  await openManager(page, { override: async (path, route) => {
    if (path === "/api/v1/config/deployments") {
      const latest = rollbackRequests ? { id: 32, revision_id: 11, previous_revision_id: 13, operation: "rollback",
        status: applied ? "applied" : "pending" } : first;
      await route.fulfill({ json: { active: applied ? latest : first, latest } });
    } else if (path === "/api/v1/config/rollback") {
      rollbackRequests++;
      await route.abort();
    } else return false;
    return true;
  } });
  await page.getByLabel("Autorizar reinício da sinalização para restauração").check();
  await page.getByRole("button", { name: "Restaurar revisão #11" }).press("Enter");
  await expect(page.getByText("Solicitação recebida. Aguarda aplicação.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Restaurar revisão #11" })).toBeDisabled();
  applied = true;
  await expect(page.getByText("Última revisão aplicada: #11")).toBeVisible();
  expect(rollbackRequests).toBe(1);
});

test("invalida a autorização de restauração se outro operador publicou primeiro", async ({ page }) => {
  test.skip(process.env.VITE_ROUTING_V2_DEPLOY !== "1", "Publicação disponível em builds opt-in");
  let rollbackRequests = 0;
  const first = { id: 31, revision_id: 13, previous_revision_id: 11, operation: "publish", status: "applied" };
  const second = { ...first, id: 32, revision_id: 14, previous_revision_id: 13 };
  await openManager(page, { override: async (path, route) => {
    if (path === "/api/v1/config/deployments") {
      const current = rollbackRequests ? second : first;
      await route.fulfill({ json: { active: current, latest: current } });
    } else if (path === "/api/v1/config/rollback") {
      expect(route.request().postDataJSON()).toEqual({ revision_id: 11, restart_authorized: true, expected_active_deployment_id: 31 });
      rollbackRequests++;
      await route.fulfill({ status: 409, json: { code: "active_deployment_changed" } });
    } else return false;
    return true;
  } });
  await page.getByLabel("Autorizar reinício da sinalização para restauração").check();
  await page.getByRole("button", { name: "Restaurar revisão #11" }).press("Enter");
  await expect(page.getByRole("alert")).toHaveText("A publicação foi recusada. Confira a revisão aplicada e o estado da última operação.");
  await expect(page.getByRole("button", { name: "Restaurar revisão #11" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Restaurar revisão #13" })).toBeDisabled();
  expect(rollbackRequests).toBe(1);
});

test("simula um plano V2 vazio e exclui os ingressos legados", async ({ page }) => {
  await openManager(page, { override: async (path, route) => {
    if (path === "/api/v1/config/versions/12") {
      await route.fulfill({ json: {
        ...base,
        profile: {
          ...profile, routing_v2: { routes: [] },
          trunks: [...profile.trunks, { id: "pbx_v2", direction: "inbound", address: "192.0.2.30", port: 5060 }],
        },
      } });
    } else if (path === "/api/v1/routing/simulate-v2") {
      expect(route.request().postDataJSON()).toEqual({ revision_id: 12, inbound: "pbx_v2", number_a: "1234", number_b: "5678" });
      await route.fulfill({ json: { revision_id: 12, decision: {
        selected: null, attempts: [], evaluations: [],
        a: { original: "1234", normalized: null, egress: null },
        b: { original: "5678", normalized: null, egress: null },
        rejection: { code: 404, reason: "no_matching_route" },
        profile_sha256: base.profile_sha256, artifact_sha256: base.opensips_sha256,
      } } });
    } else return false;
    return true;
  } });
  const ingress = page.getByLabel("NAP Origem da simulação");
  await expect(ingress.getByRole("option")).toHaveText(["Selecione um ingresso", "pbx_v2"]);
  await ingress.selectOption("pbx_v2");
  await page.getByLabel("Número A recebido").fill("1234");
  await page.getByLabel("Número B recebido").fill("5678");
  await page.getByRole("button", { name: "Simular revisão" }).press("Enter");
  await expect(page.getByRole("alert")).toHaveText("404 · Nenhuma rota elegível");
});

test("edita a política de NAP direta no rascunho e reabre o diagnóstico no campo", async ({ page }) => {
  let posts = 0;
  const trunk = "carrier-main";
  const saved = {
    ...profile,
    trunks: [...profile.trunks, { id: trunk, direction: "outbound", address: "192.0.2.22", port: 5060 }],
    routes: [],
    routing_v2: { routes: [{ ...plan, target: { trunk } }] },
    egress_number_policies: { alt: { a: { mode: "inherit" } } },
  };
  const invalid = "/^([0-9]{8})$/9$2/";
  const corrected = "/^([0-9]{8})$/9$1/";
  await openManager(page, { override: async (path, route) => {
    if (path === "/api/v1/config/versions/12") {
      await route.fulfill({ json: { ...base, profile: saved } });
    } else if (path === "/api/v1/config/drafts") {
      posts++;
      expect(route.request().postDataJSON()).toEqual({
        description: "Política de teste",
        profile: {
          ...saved,
          egress_number_policies: {
            ...saved.egress_number_policies,
            [trunk]: {
              a: { mode: "replace", manipulation: { source: "normalized", kind: "replace", value: "6100" } },
              b: { mode: "compose", manipulation: { kind: "regex", expression: posts === 1 ? invalid : corrected } },
            },
          },
        },
      });
      if (posts === 1) {
        await route.fulfill({ status: 422, json: { error: "profile rejected by compiler", diagnostics: [
          { field: `egress_number_policies.${trunk}.b.manipulation.expression`, code: "invalid_number_policy",
            message: "replacement references an undefined capture" },
        ] } });
      } else await route.fulfill({ status: 201, json: draft });
    } else if (path === "/api/v1/config/versions/13/compare") {
      await route.fulfill({ json: { base, target: draft, removed: [], added: ["egress"], restart_required: true } });
    } else return false;
    return true;
  } });

  const picker = page.getByRole("combobox", { name: "NAP de egresso", exact: true });
  await expect(picker.locator("option")).toHaveText(["Selecione uma NAP", "carrier", trunk]);
  await expect(page.getByRole("button", { name: "Editar política de alt" })).toBeVisible();
  await picker.selectOption(trunk);
  await page.getByRole("button", { name: "Nova política de egresso" }).press("Enter");
  const heading = page.getByRole("heading", { name: `Política de egresso de ${trunk}` });
  await expect(heading).toBeFocused();
  const a = page.getByRole("group", { name: "Número A no egresso" });
  const b = page.getByRole("group", { name: "Número B no egresso" });
  await a.getByLabel("Política do número").selectOption("replace");
  await a.getByLabel("Representação da manipulação").selectOption("normalized");
  await a.getByLabel("Tipo de manipulação").selectOption("replace");
  await a.getByLabel("Novo número").fill("6100");
  await b.getByLabel("Política do número").selectOption("compose");
  await expect(b.getByLabel("Representação da manipulação")).toHaveCount(0);
  await b.getByLabel("Tipo de manipulação").selectOption("regex");
  const expression = b.getByLabel("Expressão de substituição");
  await expression.fill(invalid);
  const apply = page.getByRole("button", { name: "Aplicar política ao rascunho" });
  await apply.press("Enter");
  expect(posts).toBe(0);
  await page.getByLabel("Descrição da revisão").fill("Política de teste");
  const compile = page.getByRole("button", { name: "Compilar e criar rascunho" });
  await compile.press("Enter");
  await expect(heading).toBeFocused();
  await expect(expression).toHaveValue(invalid);
  await expect(expression).toHaveAttribute("aria-invalid", "true");
  await expect(expression).toHaveAccessibleDescription("replacement references an undefined capture");
  await expression.fill(corrected);
  await apply.press("Enter");
  await compile.press("Enter");
  await expect(page.getByText("Rascunho #13 criado.")).toBeVisible();
  expect(posts).toBe(2);
});

test("operador consulta política de egresso da revisão sem editar", async ({ page }) => {
  await openManager(page, { role: "operator", override: async (path, route) => {
    if (path !== "/api/v1/config/versions/12") return false;
    await route.fulfill({ json: { ...base, profile: {
      ...profile, routes: [], routing_v2: { routes: [plan] },
      egress_number_policies: { carrier: { b: { mode: "compose", manipulation: { kind: "regex", expression: "/^(.*)$/9$1/" } } } },
    } } });
    return true;
  } });
  const consult = page.getByRole("button", { name: "Consultar política de carrier" });
  await consult.press("Enter");
  const expression = page.getByRole("group", { name: "Número B no egresso" }).getByLabel("Expressão de substituição");
  await expect(expression).toHaveValue("/^(.*)$/9$1/");
  await expect(expression).toBeDisabled();
  await expect(page.getByRole("button", { name: "Nova política de egresso" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Aplicar política ao rascunho" })).toHaveCount(0);
  await page.getByRole("button", { name: "Fechar política" }).press("Enter");
  await expect(consult).toBeFocused();
});

test("explica a alternativa bloqueada fora da lista de destinos previstos", async ({ page }) => {
  await openManager(page, { persisted: true, override: async (path, route) => {
    if (path !== "/api/v1/routing/simulate-v2") return false;
    await route.fulfill({ json: { revision_id: 12, decision: {
      selected: plan.id, evaluations: [],
      a: { original: "6000", normalized: "6000", egress: "6000" },
      b: { original: "7700", normalized: "7700", egress: "97700" },
      attempts: [{ outbound: "carrier", uri: "sip:97700@192.0.2.20:5060", from: "<sip:6000@127.0.0.1>",
        a: "6000", b: "97700", attempt: 1 }],
      blocked_attempt: { attempt: 2, outbound: "alt", reason: "invalid_egress_number",
        field: "egress_number_policies.alt.b.manipulation", message: "strip requires leading digits" },
      profile_sha256: base.profile_sha256, artifact_sha256: base.opensips_sha256,
    } } });
    return true;
  } });
  await page.getByLabel("NAP Origem da simulação").selectOption("pbx");
  await page.getByLabel("Número A recebido").fill("6000");
  await page.getByLabel("Número B recebido").fill("7700");
  await page.getByRole("button", { name: "Simular revisão" }).press("Enter");
  await expect(page.getByRole("heading", { name: "Tentativa 2 bloqueada" })).toBeVisible();
  await expect(page.getByText("alt · Número de egresso inválido")).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "alt" })).toHaveCount(0);
});

test("mostra as expressões avaliadas na tentativa correspondente", async ({ page }) => {
  await openManager(page, { persisted: true, override: async (path, route) => {
    if (path !== "/api/v1/routing/simulate-v2") return false;
    await route.fulfill({ json: { revision_id: 12, decision: {
      selected: plan.id, evaluations: [],
      a: { original: "6000", normalized: "6000", egress: "6000" },
      b: { original: "22040303", normalized: "22040303", egress: "1122040303" },
      attempts: [
        { outbound: "carrier", uri: "sip:1122040303@192.0.2.20:5060", from: "<sip:6000@127.0.0.1>",
          a: "6000", b: "1122040303", attempt: 1,
          expressions: [{ side: "b", stage: "egress", expression: "/^([0-9]{8})$/11$1/", matched: true }] },
        { outbound: "alt", uri: "sip:22040303@192.0.2.21:5060", from: "<sip:6000@127.0.0.1>",
          a: "6000", b: "22040303", attempt: 2,
          expressions: [{ side: "b", stage: "egress", expression: "/^55([0-9]{8})$/$1/", matched: false }] },
      ],
      profile_sha256: base.profile_sha256, artifact_sha256: base.opensips_sha256,
    } } });
    return true;
  } });
  await page.getByLabel("NAP Origem da simulação").selectOption("pbx");
  await page.getByLabel("Número A recebido").fill("6000");
  await page.getByLabel("Número B recebido").fill("22040303");
  await page.getByRole("button", { name: "Simular revisão" }).press("Enter");
  const primary = page.getByRole("listitem").filter({ hasText: "carrier" });
  const alternate = page.getByRole("listitem").filter({ hasText: "alt" });
  await expect(primary).toContainText("Manipulação da NAP · B");
  await expect(primary).toContainText("/^([0-9]{8})$/11$1/ · Correspondência");
  await expect(alternate).toContainText("/^55([0-9]{8})$/$1/ · Sem correspondência");
  await expect(alternate).not.toContainText("11$1");
});

test("mostra o rastreio ERE das rotas descartadas sem atribuir filtros não avaliados", async ({ page }) => {
  await openManager(page, { persisted: true, override: async (path, route) => {
    if (path !== "/api/v1/routing/simulate-v2") return false;
    await route.fulfill({ json: { revision_id: 12, decision: {
      selected: null,
      evaluations: [
        { route_id: "filtrada-a", reason: "number_a_mismatch", expressions: [
          { side: "a", stage: "filter", expression: "^7000$", matched: false },
        ] },
        { route_id: "filtrada-b", reason: "number_b_mismatch", expressions: [
          { side: "a", stage: "filter", expression: "^6000$", matched: true },
          { side: "b", stage: "filter", expression: "^[0-9]{9}$", matched: false },
        ] },
        { route_id: "inativa", reason: "disabled" },
      ],
      a: { original: "6000", normalized: "6000", egress: null },
      b: { original: "22040303", normalized: "22040303", egress: null },
      attempts: [], rejection: { code: 404, reason: "no_matching_route" },
      profile_sha256: base.profile_sha256, artifact_sha256: base.opensips_sha256,
    } } });
    return true;
  } });
  await page.getByLabel("NAP Origem da simulação").selectOption("pbx");
  await page.getByLabel("Número A recebido").fill("6000");
  await page.getByLabel("Número B recebido").fill("22040303");
  await page.getByRole("button", { name: "Simular revisão" }).press("Enter");
  await expect(page.getByText("Nenhuma rota selecionada.")).toBeVisible();
  const evaluations = page.locator("details").filter({ hasText: "Rotas avaliadas" });
  const rows = evaluations.locator(":scope > dl > div");
  await expect(rows.locator(":scope > dt")).toHaveText(["filtrada-a", "filtrada-b", "inativa"]);
  await expect(rows.nth(0)).toContainText("Filtro A sem correspondência");
  await expect(rows.nth(0)).toContainText("^7000$ · Sem correspondência");
  await expect(rows.nth(0)).not.toContainText("Filtro da rota · B");
  await expect(rows.nth(1)).toContainText("Filtro B sem correspondência");
  await expect(rows.nth(1)).toContainText("^6000$ · Correspondência");
  await expect(rows.nth(1)).toContainText("^[0-9]{9}$ · Sem correspondência");
  await expect(rows.nth(2)).toContainText("Rota desativada");
  await expect(rows.nth(2).locator("dl")).toHaveCount(0);
});
