const { chromium } = require(process.env.LUMINOR_PLAYWRIGHT_PACKAGE);

async function verifyFailover(page, origin, identity) {
  const { node, boot, logical_call: logicalCall } = identity;
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(node) ||
      !/^[a-f0-9]{32}$/.test(boot) || !/^[a-f0-9]{64}$/.test(logicalCall)) {
    throw new Error('identidade da chamada inválida');
  }
  const params = new URLSearchParams(identity);
  const detailPath = '/api/v1/call-intelligence/calls/detail';
  const anonymous = await page.request.get(origin + detailPath + '?' + params);
  if (anonymous.status() !== 401) throw new Error('consulta sem sessão deveria retornar 401');

  async function expectCallResponse(path, action) {
    const [response] = await Promise.all([
      page.waitForResponse(reply => {
        const url = new URL(reply.url());
        return url.origin === origin && url.pathname === path &&
          Object.entries(identity).every(([key, value]) => url.searchParams.get(key) === value);
      }),
      action(),
    ]);
    if (!response.ok()) throw new Error('a API instalada rejeitou a consulta da chamada');
  }

  await page.getByRole('button', { name: 'Call Intelligence', exact: true }).click();
  await page.getByLabel('Nó', { exact: true }).fill(node);
  await page.getByLabel('Geração do OpenSIPS').fill(boot);
  await page.getByLabel('Luminor Call ID').fill(logicalCall);
  await expectCallResponse(detailPath, () => page.getByRole('button', { name: 'Consultar chamada' }).click());
  await page.getByText('Encerrada', { exact: true }).waitFor();

  await expectCallResponse('/api/v1/call-intelligence/calls/routing',
    () => page.getByRole('button', { name: 'Consultar Routing Trace' }).click());
  const routes = page.getByRole('table', { name: 'Decisões de roteamento por tentativa' });
  await routes.getByRole('row', { name: /1 .*operator_a.*192\.168\.56\.30:5060/ }).waitFor();
  await routes.getByRole('row', { name: /2 .*operator_b.*192\.168\.56\.31:5060.*503/ }).waitFor();
  if (await routes.getByRole('row').count() !== 3) throw new Error('quantidade inesperada de tentativas');

  await page.getByRole('button', { name: 'Abrir SIP Ladder' }).click();
  const ladder = page.getByRole('table', { name: 'Sequência SIP' });
  await ladder.getByRole('row', { name: /Destino 1 → SBC.*INVITE.*503/ }).waitFor();
  await ladder.getByRole('row', { name: /Destino 2 → SBC.*INVITE.*200/ }).waitFor();
  await ladder.getByRole('row', { name: /SBC → Chamador.*BYE.*200/ }).waitFor();
  const ladderRows = await ladder.getByRole('row').count() - 1;
  if (ladderRows !== 13 || await ladder.getByRole('row', { name: /Sentido indeterminado/ }).count()) {
    throw new Error('sequência SIP do failover incompleta');
  }
  const cdr = page.getByRole('heading', { name: 'Desfecho registrado no CDR' }).locator('xpath=following-sibling::ul[1]');
  const entries = await cdr.getByRole('listitem').count();
  if (entries < 3) throw new Error('faltam marcos CDR');
  return { ladder_rows: ladderRows, cdr_entries: entries, routing_attempts: 2, anonymous_status: 401 };
}

async function verifyPrimary(page) {
  await page.getByRole('button', { name: 'SIP Ladder' }).click();
  const prefix = process.env.LUMINOR_EXPECTED_TRACE_PREFIX;
  if (prefix && !/^[a-f0-9]{8}$/.test(prefix)) throw new Error('prefixo de captura inválido');
  await page.getByRole('button', { name: prefix ? new RegExp('Abrir ladder ' + prefix) : /Abrir ladder/ }).click();
  await page.getByRole('heading', { name: 'Ladder da chamada' }).waitFor();
  await page.getByRole('heading', { name: 'Desfecho registrado no CDR' }).waitFor();
  await page.getByRole('row', { name: /Chamador → SBC.*INVITE/ }).waitFor();
  await page.getByRole('row', { name: /SBC → Destino 1.*INVITE/ }).waitFor();
  await page.getByRole('row', { name: /Destino 1 → SBC.*INVITE.*200/ }).waitFor();
  await page.getByRole('row', { name: /SBC → Chamador.*BYE.*200/ }).waitFor();
  const table = page.getByRole('table', { name: 'Sequência SIP' });
  const ladderRows = await table.getByRole('row').count() - 1;
  if (ladderRows < 8) throw new Error('sequência SIP incompleta');
  if (await page.getByRole('row', { name: /Sentido indeterminado/ }).count()) throw new Error('perna SIP ausente');
  const cdr = page.getByRole('heading', { name: 'Desfecho registrado no CDR' }).locator('xpath=following-sibling::ul[1]');
  const entries = await cdr.getByRole('listitem').count();
  if (entries < 3) throw new Error('faltam marcos CDR');
  return { ladder_rows: ladderRows, cdr_entries: entries };
}

async function verify() {
  const browser = await chromium.launch({ executablePath: process.env.LUMINOR_CHROME_PATH });
  try {
    const page = await browser.newPage({ locale: 'pt-BR' });
    const origin = 'http://127.0.0.1:48183';
    await page.goto(origin + '/', { waitUntil: 'domcontentloaded' });
    await page.getByLabel('Usuário').fill('admin');
    await page.getByLabel('Senha', { exact: true }).fill(process.env.LUMINOR_GUEST_PASSWORD);
    await page.getByRole('button', { name: 'Entrar' }).click();
    const identity = process.env.LUMINOR_EXPECTED_FAILOVER_IDENTITY;
    const result = identity ? await verifyFailover(page, origin, JSON.parse(identity)) : await verifyPrimary(page);
    await page.screenshot({ path: process.env.LUMINOR_SCREENSHOT, fullPage: true });
    await page.getByRole('button', { name: 'Sair' }).click();
    await page.getByLabel('Usuário').waitFor();
    console.log(JSON.stringify({ login: true, ...result, logout: true }));
  } finally {
    await browser.close();
  }
}

verify().catch((error) => { console.error(error.message); process.exitCode = 1; });
