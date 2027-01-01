import { expect, test, type Page } from "@playwright/test";

const basePath = "**/api/v1/network/configuration";
const installed = {
  inventory: {
    interfaces: [
      { index: 2, name: "ens5", mtu: 1500, kind: "physical", vlan_parent: true,
        administrative_up: true, operational_state: "UP", flags: ["up"],
        addresses: [{ family: "ipv4", address: "192.0.2.20", prefix_length: 24 }] },
      { index: 3, name: "wg-gestao", mtu: 1420, kind: "wireguard", vlan_parent: false,
        administrative_up: true, operational_state: "UNKNOWN", flags: ["up"],
        addresses: [{ family: "ipv4", address: "198.51.100.20", prefix_length: 30 }] },
    ],
    routes: [
      { destination: "0.0.0.0/0", interface: "ens5", gateway: "192.0.2.1", metric: 100, protocol: "dhcp" },
      { destination: "0.0.0.0/0", interface: "ens5", gateway: "192.0.2.2", metric: 110, protocol: "static" },
      { destination: "::/0", interface: "ens5", gateway: "fe80::1", metric: 450, protocol: "ra" },
    ],
  },
  writable: true, revision: "before", configuration: { interfaces: [], routes: [] },
};

async function enter(page: Page, role = "admin") {
  await page.route("**/api/v1/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/v1/auth/login", (route) => route.fulfill({ json: {
    access_token: "network-fixture-token", expires_at: new Date(Date.now() + 120_000).toISOString(),
    user: { username: "noc", role },
  } }));
}

async function openNetwork(page: Page) {
  await page.goto("/#/network");
  await page.getByLabel("Usuário").fill("noc");
  await page.getByLabel("Senha", { exact: true }).fill("dummy");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("heading", { name: "Rede", exact: true })).toBeVisible();
}

test("revisa o conjunto, aguarda o Linux e confirma uma VLAN com endereços IPv4 e IPv6", async ({ page }) => {
  await enter(page);
  const proposed = {
    interfaces: [{ name: "lum-v42", kind: "vlan", parent: "ens5", vlan_id: 42, up: true,
      addresses: ["203.0.113.8/24", "2001:db8:42::8/64"] }],
    routes: [{ destination: "0.0.0.0/0", interface: "lum-v42", gateway: "203.0.113.1", metric: 1000 },
      { destination: "2001:db8:43::/64", interface: "lum-v42", metric: 2000 }],
  };
  const operation = { id: "test-42", status: "awaiting_confirmation", deadline: new Date(Date.now() + 90_000).toISOString() };
  const changed = { ...installed, proposal: proposed, operation, inventory: {
    interfaces: [...installed.inventory.interfaces, { index: 4, name: "lum-v42", mtu: 1500, kind: "vlan",
      vlan_parent: false, administrative_up: true, operational_state: "UP", flags: ["up"], vlan: { id: 42, parent: "ens5" },
      addresses: [{ family: "ipv4", address: "203.0.113.8", prefix_length: 24 },
        { family: "ipv6", address: "2001:db8:42::8", prefix_length: 64 }] }],
    routes: [...installed.inventory.routes, ...proposed.routes],
  } };
  const requests: string[] = [];
  let snapshot: object = installed;
  await page.route(basePath, (route) => route.fulfill({ json: snapshot }));
  await page.route(basePath + "/validate", (route) => {
    requests.push("validate");
    expect(route.request().postDataJSON()).toEqual({ revision: "before", configuration: proposed });
    return route.fulfill({ status: 204 });
  });
  await page.route(basePath + "/apply", (route) => {
    requests.push("apply");
    expect(route.request().postDataJSON()).toEqual({ revision: "before", configuration: proposed });
    snapshot = { ...installed, proposal: proposed, operation: { ...operation, status: "applying" } };
    setTimeout(() => { snapshot = changed; }, 180);
    return route.fulfill({ status: 202, json: { revision: "before", operation: { ...operation, status: "applying" } } });
  });
  await page.route(basePath + "/confirm", (route) => {
    requests.push("confirm");
    expect(route.request().postDataJSON()).toEqual({ id: "test-42" });
    snapshot = { ...changed, proposal: undefined, revision: "after", configuration: proposed,
      operation: { ...operation, status: "confirmed" } };
    return route.fulfill({ json: { revision: "after", operation: { ...operation, status: "confirmed" } } });
  });
  await openNetwork(page);
  const interfaces = page.getByRole("table", { name: "Interfaces de rede" });
  await expect(interfaces.getByRole("row").filter({ hasText: "wg-gestao" })).toContainText("Somente leitura");
  await expect(page.getByRole("table", { name: "Rotas padrão observadas" }).getByRole("row")).toHaveCount(4);

  await page.getByRole("button", { name: "Nova interface" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Nome da interface").fill("lum-v42");
  await dialog.getByLabel("Tipo de interface").selectOption("vlan");
  await expect(dialog.getByRole("option", { name: "wg-gestao" })).toHaveCount(0);
  await dialog.getByLabel("Interface pai").selectOption("ens5");
  await dialog.getByLabel("VLAN ID").fill("42");
  await dialog.getByRole("button", { name: "Adicionar endereço IP" }).click();
  await dialog.getByLabel("Endereço IP 1").fill("203.0.113.8");
  await dialog.getByLabel("Máscara ou prefixo 1").fill("255.255.255.0");
  await dialog.getByRole("button", { name: "Adicionar endereço IP" }).click();
  await dialog.getByLabel("Endereço IP 2").fill("2001:db8:42::8");
  await dialog.getByLabel("Máscara ou prefixo 2").fill("64");
  await dialog.getByRole("button", { name: "Salvar no rascunho" }).click();
  await expect(interfaces.getByRole("row").filter({ hasText: "lum-v42" })).toContainText("Ainda não observada");

  await page.getByRole("button", { name: "Nova rota padrão" }).click();
  await dialog.getByLabel("Interface de saída").selectOption("lum-v42");
  await dialog.getByLabel("Gateway", { exact: true }).fill("203.0.113.1");
  await dialog.getByLabel("Métrica").fill("1000");
  await dialog.getByRole("button", { name: "Salvar no rascunho" }).click();

  await page.getByRole("button", { name: "Nova rota estática" }).click();
  await dialog.getByLabel("Endereço IP", { exact: true }).fill("2001:db8:43::/64");
  await dialog.getByLabel("Interface de saída").selectOption("lum-v42");
  await dialog.getByLabel("Métrica").fill("2000");
  await dialog.getByRole("button", { name: "Salvar no rascunho" }).click();

  expect(requests).toEqual([]);
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(dialog.getByRole("table", { name: "Comparação antes e depois" })).toContainText("2001:db8:42::8/64");
  expect(requests).toEqual(["validate"]);
  await dialog.getByRole("button", { name: "Aplicar temporariamente" }).click();
  await expect(page.getByText("Aplicada · aguarda confirmação")).toBeVisible();
  await expect(interfaces.getByRole("row").filter({ hasText: "lum-v42" })).toContainText("203.0.113.8/24");
  await expect(interfaces.getByRole("row").filter({ hasText: "lum-v42" })).toContainText("Temporária");
  await expect(page.getByRole("button", { name: "Nova interface" })).toHaveCount(0);
  await page.getByRole("button", { name: "Confirmar e manter alteração" }).click();
  await expect(page.getByText("Alteração confirmada")).toBeVisible();
  expect(requests).toEqual(["validate", "apply", "confirm"]);
});

test("uma sessão reconectada distingue falha de leitura, prazo encerrado e retorno confirmado pelo SBC", async ({ page }) => {
  await enter(page);
  let connected = false;
  const operation = { id: "test-recovery", status: "awaiting_confirmation", deadline: "2000-01-01T00:00:00Z" };
  let snapshot = { ...installed, operation };
  await page.route(basePath, (route) => connected ?
    route.fulfill({ json: snapshot }) : route.fulfill({ status: 503, json: {} }));
  await openNetwork(page);
  await expect(page.getByText("O serviço solicitado está indisponível.")).toBeVisible();
  connected = true;
  await page.getByRole("button", { name: "Atualizar", exact: true }).click();
  await expect(page.getByText("Prazo encerrado. Aguardando verificação do retorno pelo SBC.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirmar e manter alteração" })).toBeDisabled();
  snapshot = { ...installed, operation: { ...operation, status: "rolled_back" } };
  await expect(page.getByText("Retorno automático concluído")).toBeVisible();
  await expect(page.getByRole("button", { name: "Nova interface" })).toBeVisible();
});

test("exibe a razão de somente leitura e mantém as áreas utilizáveis em celular", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await enter(page);
  await page.route(basePath, (route) => route.fulfill({ json: {
    ...installed, writable: false, reason: "Rede gerenciada pelo provedor. Somente leitura.",
  } }));
  await openNetwork(page);
  await expect(page.getByText("Rede gerenciada pelo provedor. Somente leitura.")).toBeVisible();
  for (const heading of ["Interfaces", "DNS da máquina", "Gateways", "Rotas estáticas"]) {
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await expect(page.getByRole("button", { name: "Nova interface" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Nova rota padrão" })).toHaveCount(0);
});

test("operador consulta dados protegidos sem controles de alteração", async ({ page }) => {
  await enter(page, "operator");
  await page.route(basePath, (route) => route.fulfill({ json: installed }));
  await openNetwork(page);
  await expect(page.getByText("Somente administradores podem aplicar alterações.", { exact: false })).toBeVisible();
  await expect(page.getByRole("table", { name: "Interfaces de rede" })).toContainText("192.0.2.20/24");
  await expect(page.getByRole("button", { name: "Nova interface" })).toHaveCount(0);
});

test("rejeição da validação mostra o motivo do executor e preserva o rascunho", async ({ page }) => {
  await enter(page);
  await page.route(basePath, (route) => route.fulfill({ json: installed }));
  await page.route(basePath + "/validate", (route) => route.fulfill({
    status: 422, json: { error: "O prefixo conflita com uma rede observada no Linux." },
  }));
  await openNetwork(page);
  await page.getByRole("button", { name: "Nova interface" }).click();
  const dialog = page.getByRole("dialog", { name: "Nova interface" });
  await dialog.getByLabel("Nome da interface").fill("lum-teste");
  await dialog.getByRole("button", { name: "Adicionar endereço IP" }).click();
  await dialog.getByLabel("Endereço IP 1").fill("192.0.2.30");
  await dialog.getByLabel("Máscara ou prefixo 1").fill("24");
  await dialog.getByRole("button", { name: "Salvar no rascunho" }).click();
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(page.getByRole("alert")).toContainText("O prefixo conflita com uma rede observada no Linux.");
  await expect(page.getByRole("heading", { name: "Rascunho de rede" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Aplicar temporariamente" })).toHaveCount(0);
});

test("cria e edita rotas estáticas nas interfaces física e WireGuard existentes", async ({ page }) => {
  await enter(page);
  await page.route(basePath, (route) => route.fulfill({ json: installed }));
  await page.route(basePath + "/validate", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision: "before", configuration: {
      interfaces: [], routes: [{ destination: "10.44.0.0/24", interface: "wg-gestao", metric: 1200 }],
    } });
    return route.fulfill({ status: 204 });
  });
  await openNetwork(page);
  await expect(page.getByText("Os endereços e gateways do provedor permanecem protegidos neste nó.", { exact: false })).toBeVisible();
  await expect(page.getByRole("button", { name: "Editar ens5" })).toHaveCount(0);
  await page.getByRole("button", { name: "Nova rota estática" }).click();
  const modal = page.getByRole("dialog");
  await modal.getByLabel("Endereço IP", { exact: true }).fill("10.44.0.0/24");
  await modal.getByLabel("Interface de saída").selectOption("ens5");
  await modal.getByLabel("Gateway", { exact: true }).fill("192.0.2.1");
  await modal.getByLabel("Métrica").fill("1000");
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await page.getByRole("button", { name: /Editar 10\.44\.0\.0/ }).click();
  await modal.getByLabel("Interface de saída").selectOption("wg-gestao");
  await modal.getByLabel("Gateway", { exact: true }).fill("");
  await modal.getByLabel("Métrica").fill("1200");
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(modal.getByRole("table", { name: "Comparação antes e depois" })).toContainText("wg-gestao");
});

test("cadastra IP com máscara separada e ignora gateway sem autorização explícita", async ({ page }) => {
  await enter(page);
  await page.route(basePath, (route) => route.fulfill({ json: { ...installed, base_writable: true, base_interfaces: ["ens5"] } }));
  await page.route(basePath + "/validate", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision: "before", configuration: {
      interfaces: [], routes: [], base: { addresses: [{ interface: "ens5", address: "192.0.2.30/24" }],
        defaults: [], removed_defaults: [] },
    } });
    return route.fulfill({ status: 204 });
  });
  await openNetwork(page);
  await page.getByRole("button", { name: "Editar ens5" }).click();
  const modal = page.getByRole("dialog");
  await modal.getByLabel("Endereço a editar").selectOption("");
  await modal.getByLabel("Endereço IP", { exact: true }).fill("192.0.2.30");
  await modal.getByLabel("Máscara ou prefixo").fill("255.255.0.255");
  await modal.getByLabel("Gateway", { exact: true }).fill("192.0.2.1");
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await expect(modal.getByRole("alert")).toContainText("máscara contígua");
  await modal.getByLabel("Máscara ou prefixo").fill("255.255.255.0");
  await expect(modal.getByLabel("Usar como gateway padrão")).not.toBeChecked();
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(modal.getByRole("table")).toContainText("192.0.2.30/24");
  await expect(modal.getByRole("table")).not.toContainText("192.0.2.1");
});

test("exige gateway substituto ao desmarcar o último da família e revisa novo IP principal", async ({ page }) => {
  await enter(page);
  await page.route(basePath, (route) => route.fulfill({ json: { ...installed, base_writable: true, base_interfaces: ["ens5"],
    inventory: { ...installed.inventory, routes: installed.inventory.routes.map((item) =>
      item.protocol === "dhcp" ? { ...item, protocol: "static" } : item) },
  } }));
  await page.route(basePath + "/validate", (route) => {
    const payload = route.request().postDataJSON();
    expect(payload).toMatchObject({ configuration: { base: {
      addresses: [{ interface: "ens5", address: "192.0.2.50/24", replaces: "192.0.2.20/24" }],
      defaults: [{ interface: "ens5", destination: "0.0.0.0/0", gateway: "192.0.2.254" }],
      removed_defaults: [{ interface: "ens5", destination: "0.0.0.0/0", gateway: "192.0.2.1" },
        { interface: "ens5", destination: "0.0.0.0/0", gateway: "192.0.2.2" }],
    } } });
    return route.fulfill({ status: 204 });
  });
  await openNetwork(page);
  const modal = page.getByRole("dialog");
  await page.getByRole("button", { name: "Editar ens5" }).click();
  await expect(modal.getByLabel("Endereço IP", { exact: true })).toHaveValue("192.0.2.20");
  await expect(modal.getByLabel("Máscara ou prefixo")).toHaveValue("24");
  await expect(modal.getByLabel("Gateway", { exact: true })).toHaveValue("192.0.2.1");
  await expect(modal.getByLabel("Usar como gateway padrão")).toBeChecked();
  await modal.getByLabel("Usar como gateway padrão").uncheck();
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await expect(page.getByRole("button", { name: "Revisar alterações" })).toBeDisabled();
  await expect(page.getByText("Adicione outra rota padrão IPv4 neste rascunho", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Editar ens5" }).click();
  await modal.getByLabel("Endereço IP", { exact: true }).fill("192.0.2.50");
  await modal.getByLabel("Gateway", { exact: true }).fill("192.0.2.254");
  await modal.getByLabel("Usar como gateway padrão").check();
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  const diff = modal.getByRole("table");
  await expect(diff).toContainText("192.0.2.20/24");
  await expect(diff).toContainText("192.0.2.50/24");
  await expect(diff).toContainText("192.0.2.254");
});

test("exige acesso ao novo endereço quando o executor envia uma origem de confirmação", async ({ page }) => {
  await enter(page);
  await page.route(basePath, (route) => route.fulfill({ json: { ...installed, operation: {
    id: "troca-ip", status: "awaiting_confirmation", deadline: new Date(Date.now() + 90_000).toISOString(),
    confirmation_url: "https://192.0.2.50:8080",
  } } }));
  await openNetwork(page);
  await expect(page.getByRole("link", { name: "Acessar o novo endereço para confirmar" })).toHaveAttribute("href", "https://192.0.2.50:8080/#/network");
  await expect(page.getByRole("button", { name: "Confirmar e manter alteração" })).toBeDisabled();
});

test("edita e exclui rotas já configuradas e preserva rotas externas", async ({ page }) => {
  await enter(page);
  const routeA = { destination: "10.44.0.0/24", interface: "ens5", gateway: "192.0.2.1", metric: 1200 };
  const routeB = { destination: "10.45.0.0/24", interface: "wg-gestao", metric: 1300 };
  const external = { destination: "10.46.0.0/24", interface: "ens5", gateway: "192.0.2.1", metric: 1400, protocol: "static" };
  await page.route(basePath, (route) => route.fulfill({ json: {
    ...installed, configuration: { interfaces: [], routes: [routeA, routeB] },
    inventory: { ...installed.inventory, routes: [...installed.inventory.routes, routeA, routeB, external] },
  } }));
  await page.route(basePath + "/validate", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision: "before", configuration: {
      interfaces: [], routes: [{ ...routeA, metric: 1201 }],
    } });
    return route.fulfill({ status: 204 });
  });
  await openNetwork(page);
  const modal = page.getByRole("dialog");
  const configured = page.getByRole("table", { name: "Rotas estáticas gerenciadas pelo Luminor" });
  await configured.getByRole("button", { name: /Editar 10\.44\.0\.0/ }).click();
  await expect(modal.getByLabel("Endereço IP", { exact: true })).toHaveValue(routeA.destination);
  await modal.getByLabel("Métrica").fill("1201");
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await configured.getByRole("button", { name: /Excluir 10\.45\.0\.0/ }).click();
  await expect(configured).not.toContainText(routeB.destination);
  const observed = page.getByRole("table", { name: "Rotas IP observadas no Linux" });
  await expect(observed).toContainText(external.destination);
  await expect(observed.getByRole("button", { name: /Editar|Excluir/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(modal.getByRole("table")).toContainText("métrica 1201");
});

test("configura DNS manual e preserva a ordem para a revisão", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await enter(page);
  await page.route(basePath, (route) => route.fulfill({ json: {
    ...installed, dns: { writable: true, servers: ["192.0.2.53"] },
  } }));
  await page.route(basePath + "/validate", (route) => {
    expect(route.request().postDataJSON()).toEqual({ revision: "before", configuration: {
      interfaces: [], routes: [], dns: { mode: "manual", servers: ["2001:db8::53", "203.0.113.53"] },
    } });
    return route.fulfill({ status: 204 });
  });
  await openNetwork(page);
  const panel = page.getByRole("region", { name: "DNS da máquina" });
  await expect(panel).toContainText("192.0.2.53");
  await panel.getByRole("button", { name: "Editar DNS" }).click();
  const modal = page.getByRole("dialog");
  await modal.getByLabel("Modo de DNS").selectOption("manual");
  await modal.getByLabel("Servidor DNS 1", { exact: true }).fill("dns.exemplo.invalid");
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await expect(modal.getByRole("alert")).toContainText("endereço IPv4 ou IPv6 válido");
  await modal.getByLabel("Servidor DNS 1", { exact: true }).fill("203.0.113.53");
  await modal.getByRole("button", { name: "Adicionar servidor DNS" }).click();
  await modal.getByLabel("Servidor DNS 2", { exact: true }).fill("2001:0db8::53");
  await modal.getByRole("button", { name: "Subir servidor DNS 2" }).click();
  await expect(modal.getByLabel("Servidor DNS 1", { exact: true })).toHaveValue("2001:0db8::53");
  await modal.getByRole("button", { name: "Adicionar servidor DNS" }).click();
  await expect(modal.getByRole("button", { name: "Adicionar servidor DNS" })).toBeDisabled();
  await modal.getByRole("button", { name: "Excluir servidor DNS 3" }).click();
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await expect(panel).toContainText("Em rascunho");
  await expect(panel).toContainText("192.0.2.53");
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(modal.getByRole("table")).toContainText("Manual · 2001:db8::53, 203.0.113.53");
});

test("a troca para DNS automático envia lista manual vazia", async ({ page }) => {
  await enter(page);
  await page.route(basePath, (route) => route.fulfill({ json: {
    ...installed, dns: { writable: true, servers: ["203.0.113.53"] },
    configuration: { ...installed.configuration, dns: { mode: "manual", servers: ["203.0.113.53"] } },
  } }));
  await page.route(basePath + "/validate", (route) => {
    expect(route.request().postDataJSON().configuration.dns).toEqual({ mode: "automatic", servers: [] });
    return route.fulfill({ status: 204 });
  });
  await openNetwork(page);
  await page.getByRole("button", { name: "Editar DNS" }).click();
  const modal = page.getByRole("dialog");
  await expect(modal.getByLabel("Servidor DNS 1", { exact: true })).toHaveValue("203.0.113.53");
  await modal.getByLabel("Modo de DNS").selectOption("automatic");
  await modal.getByRole("button", { name: "Salvar no rascunho" }).click();
  await page.getByRole("button", { name: "Revisar alterações" }).click();
  await expect(modal.getByRole("table")).toContainText("Automático");
});

