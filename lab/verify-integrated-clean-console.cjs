const { chromium } = require(process.env.LUMINOR_PLAYWRIGHT_PACKAGE);

async function verify() {
  const browser = await chromium.launch({ executablePath: process.env.LUMINOR_CHROME_PATH });
  try {
    const page = await browser.newPage({ locale: 'pt-BR' });
    await page.goto('http://127.0.0.1:48183/', { waitUntil: 'domcontentloaded' });
    await page.getByLabel('Usuário').fill('admin');
    await page.getByLabel('Senha', { exact: true }).fill(process.env.LUMINOR_GUEST_PASSWORD);
    await page.getByRole('button', { name: 'Entrar' }).click();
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
    await page.screenshot({ path: process.env.LUMINOR_SCREENSHOT, fullPage: true });
    await page.getByRole('button', { name: 'Sair' }).click();
    await page.getByLabel('Usuário').waitFor();
    console.log(JSON.stringify({ login: true, ladder_rows: ladderRows, cdr_entries: entries, logout: true }));
  } finally {
    await browser.close();
  }
}

verify().catch((error) => { console.error(error.message); process.exitCode = 1; });
