const assert = require('node:assert/strict');
const { readFileSync, writeFileSync } = require('node:fs');
const { chromium } = require(process.env.LUMINOR_PLAYWRIGHT_PACKAGE);

async function verify() {
  const browser = await chromium.launch({ executablePath: process.env.LUMINOR_CHROME_PATH });
  try {
    const page = await browser.newPage({ acceptDownloads: true, locale: 'pt-BR' });
    // Headless Chromium has no native dialog. Exercise the browser download path.
    await page.addInitScript(() => Object.defineProperty(window, 'showSaveFilePicker', { value: undefined }));
    page.setDefaultTimeout(12000);
    await page.goto('http://127.0.0.1:8080/');
    await page.getByLabel('Usuário', { exact: true }).fill('captureadmin');
    await page.getByLabel('Senha', { exact: true }).fill(readFileSync(process.env.LUMINOR_CAPTURE_PROOF_PASSWORD_FILE, 'utf8').trim());
    await page.getByRole('button', { name: 'Entrar', exact: true }).click();
    await page.getByRole('link', { name: 'Packet Capture' }).click();
    await page.getByLabel('Interface de rede', { exact: true }).selectOption('lo');
    await page.getByLabel('Duração máxima (s)', { exact: true }).fill('12');
    const created = page.waitForResponse(response => response.url().endsWith('/api/v1/packet-captures') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Iniciar captura', exact: true }).click();
    const creation = await created;
    assert.equal(creation.status(), 202);
    const capture = await creation.json();
    const row = page.getByRole('row').filter({ hasText: capture.id.slice(0, 12) });
    await row.getByRole('button', { name: 'Parar', exact: true }).waitFor();
    await page.waitForResponse(async response => {
      if (!response.url().endsWith('/api/v1/packet-captures') || response.request().method() !== 'GET') return false;
      const { captures } = await response.json();
      return captures.some(item => item.id === capture.id && item.packets >= 1);
    }, { timeout: 10000 });
    await row.getByRole('button', { name: 'Parar', exact: true }).click();
    const download = page.waitForEvent('download');
    await row.getByRole('button', { name: 'Baixar PCAP', exact: true }).click();
    const path = await (await download).path();
    const bytes = readFileSync(path);
    assert.ok(bytes.length > 24 && bytes.includes(Buffer.from('OPTIONS sip:fixture')));
    writeFileSync('/browser-result/PASS', 'Console → Management API → executor → PCAP\n');
    console.log('PASS Console 2.0 real, login, início, parada e download de PCAP SIP');
  } finally {
    await browser.close();
  }
}

verify().catch(error => { console.error(error.message); process.exitCode = 1; });
