import { once } from 'node:events';
import { readFileSync } from 'node:fs';
import { randomBytes, X509Certificate } from 'node:crypto';
import assert from 'node:assert/strict';
import test from 'node:test';
import { createLocalServer } from './server.mjs';

const authority = new X509Certificate(readFileSync(new URL('../../installer/support-ssh/authority.pem', import.meta.url)));
const challenge = 'LSC1.' + 'a'.repeat(64) + '.' + Math.floor(Date.now() / 1000) + '.' + randomBytes(32).toString('base64url');

test('serve interface local e recusa pedidos externos antes de chamar o assinador', async context => {
  let received = 0;
  const server = createLocalServer({ authority, sign: async () => { received++; return 'resposta inválida'; } });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  context.after(() => { server.closeAllConnections(); server.close(); });
  const origin = 'http://127.0.0.1:' + server.address().port;
  const post = headers => fetch(origin + '/api/response', {
    method: 'POST', headers: { Origin: origin, 'Content-Type': 'application/json', 'X-Luminor-Local': '1', ...headers },
    body: JSON.stringify({ challenge }),
  });
  const page = await fetch(origin);
  assert.equal(page.status, 200);
  assert.match(page.headers.get('content-security-policy'), /frame-ancestors 'none'/);
  assert.match(await page.text(), /Suporte SSH local/);
  assert.equal((await post({ Origin: 'https://example.test' })).status, 403);
  assert.equal((await post({ 'X-Luminor-Local': '0' })).status, 403);
  assert.equal(received, 0);
  assert.equal((await post({})).status, 422);
  assert.equal(received, 1);
});
