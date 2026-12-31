import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { sign } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmdirSync, unlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, test } from 'node:test';
import { validateChallenge } from '../lib/contract.mjs';
import { createHandler } from '../lib/portal.mjs';

const gitOpenSSL = 'C:/Program Files/Git/mingw64/bin/openssl.exe';
const openssl = process.env.SUPPORT_TEST_OPENSSL || (existsSync(gitOpenSSL) ? gitOpenSSL : 'openssl');
const pki = mkdtempSync(join(tmpdir(), 'luminor-portal-test-'));
after(() => {
  for (const name of readdirSync(pki)) unlinkSync(join(pki, name));
  rmdirSync(pki);
});
const shell = (...args) => execFileSync(openssl, args, { cwd: pki, stdio: 'pipe' });
shell('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', 'ca.key');
shell('req', '-new', '-x509', '-key', 'ca.key', '-out', 'ca.pem', '-subj', '/CN=Portal test CA',
  '-days', '8', '-addext', 'basicConstraints=critical,CA:TRUE', '-addext', 'keyUsage=critical,keyCertSign');
shell('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', 'tech.key');
shell('req', '-new', '-key', 'tech.key', '-out', 'tech.csr', '-subj', '/CN=Fixture technician',
  '-addext', 'basicConstraints=critical,CA:FALSE', '-addext', 'keyUsage=critical,digitalSignature',
  '-addext', 'extendedKeyUsage=clientAuth');
shell('x509', '-req', '-in', 'tech.csr', '-CA', 'ca.pem', '-CAkey', 'ca.key', '-set_serial', '1',
  '-copy_extensions', 'copy', '-outform', 'DER', '-out', 'tech.der', '-days', '7');

const now = Date.now();
const origin = 'https://portal.example';
const env = {
  SUPPORT_ORIGIN: origin,
  SUPPORT_GATEWAY_ORIGIN: 'https://support.example',
  SUPPORT_INSTALLER_ORIGIN: 'https://download.example',
  SUPPORT_OIDC_ISSUER: 'https://sso.example',
  SUPPORT_OIDC_CLIENT_ID: 'test-client',
  SUPPORT_OIDC_CLIENT_SECRET: 'fixture-only',
  SUPPORT_OIDC_GROUP_CLAIM: 'groups',
  SUPPORT_OIDC_GROUP: 'support',
  SUPPORT_CA_PEM: readFileSync(join(pki, 'ca.pem'), 'utf8'),
  SUPPORT_GATEWAY_TOKEN: 'fixture-only-not-a-production-secret',
};
const sessionValue = 'test.operator.token';
const epoch = Math.floor(now / 1000);
const fingerprint = 'ab'.repeat(32);
const nonce = Buffer.alloc(32, 7).toString('base64url');
const challenge = 'LSC1.' + fingerprint + '.' + epoch + '.' + nonce;
const installerURL = env.SUPPORT_INSTALLER_ORIGIN + '/installer.msi?ticket=test';
const sha256 = 'ab'.repeat(32);

function makeProof(message) {
  const certificate = readFileSync(join(pki, 'tech.der')).toString('base64url');
  const signature = sign('sha256', Buffer.from(message), {
    key: readFileSync(join(pki, 'tech.key')),
    dsaEncoding: 'ieee-p1363',
  }).toString('base64url');
  return 'LSR1.' + certificate + '.' + signature;
}

function setup(payload) {
  const calls = [];
  const handler = createHandler({
    env,
    now: () => now,
    identityFactory: () => ({
      authenticate(token) {
        if (token !== sessionValue) throw new Error('Sessão inválida');
      },
    }),
    async fetchGateway(url, options) {
      calls.push({ url, options });
      return Response.json(payload);
    },
  });
  return { handler, calls };
}

function request(route, { authenticated = false, headers = {}, body } = {}) {
  const requestHeaders = new Headers(headers);
  if (authenticated) requestHeaders.set('cookie', '__Host-luminor_support=' + sessionValue);
  if (body !== undefined) {
    requestHeaders.set('content-type', 'application/json');
    if (!requestHeaders.has('origin')) requestHeaders.set('origin', origin);
  }
  return new Request(origin + '/api/support' + route, {
    method: body === undefined ? 'GET' : 'POST',
    headers: requestHeaders,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

test('recusa configuração ausente, sessão anônima e origem cruzada', async () => {
  const unavailable = createHandler({ env: {} });
  assert.equal((await unavailable(request('/session'))).status, 503);
  const { handler, calls } = setup({ url: installerURL, sha256, expires_at: epoch + 60 });
  assert.equal((await handler(request('/session'))).status, 401);
  assert.equal((await handler(request('/installer', { body: {} }))).status, 401);
  const foreign = request('/response', {
    authenticated: true,
    headers: { origin: 'https://foreign.example' },
    body: { challenge },
  });
  assert.equal((await handler(foreign)).status, 403);
  assert.equal(calls.length, 0);
});

test('confere o comprimento, codificação e a vigência do desafio', async () => {
  assert.equal(validateChallenge(challenge, now), fingerprint);
  assert.throws(() => validateChallenge(challenge + '\n', now));
  assert.throws(() => validateChallenge(challenge, now + 90_000));
  assert.throws(() => validateChallenge(challenge, now - 11_000));
  const { handler, calls } = setup({});
  for (const payload of ['invalid', challenge + 'A'.repeat(300)]) {
    const response = await handler(request('/response', { authenticated: true, body: { challenge: payload } }));
    assert.equal(response.status, 400);
  }
  assert.equal(calls.length, 0);
});

test('encaminha a identidade original e devolve somente uma prova válida para o desafio', async () => {
  const proof = makeProof(challenge);
  assert.ok(proof.length <= 1023);
  const { handler, calls } = setup({ response: proof });
  const result = await handler(request('/response', { authenticated: true, body: { challenge } }));
  assert.equal(result.status, 200);
  assert.equal(result.headers.get('cache-control'), 'no-store');
  assert.deepEqual(await result.json(), { response: proof });
  assert.equal(calls[0].url, env.SUPPORT_GATEWAY_ORIGIN + '/v1/response');
  assert.equal(calls[0].options.redirect, 'error');
  assert.equal(calls[0].options.headers.authorization, 'Bearer ' + env.SUPPORT_GATEWAY_TOKEN);
  assert.deepEqual(JSON.parse(calls[0].options.body), { id_token: sessionValue, challenge });
});

test('recusa prova assinada para outro desafio e respostas acima do limite', async () => {
  for (const response of [makeProof(challenge + 'x'), 'x'.repeat(1024)]) {
    const { handler } = setup({ response });
    const result = await handler(request('/response', { authenticated: true, body: { challenge } }));
    assert.equal(result.status, 502);
  }
});

test('entrega URL temporária do instalador apenas após autorização', async () => {
  const { handler, calls } = setup({ url: installerURL, sha256, expires_at: epoch + 60 });
  const result = await handler(request('/installer', { authenticated: true, body: {} }));
  assert.equal(result.status, 200);
  assert.deepEqual(await result.json(), { url: installerURL, sha256 });
  assert.equal(calls[0].url, env.SUPPORT_GATEWAY_ORIGIN + '/v1/installer-ticket');
  assert.deepEqual(JSON.parse(calls[0].options.body), { id_token: sessionValue });
});

test('recusa origem ou expiração inesperada do instalador', async () => {
  for (const ticket of [
    { url: 'https://foreign.example/installer.msi', sha256, expires_at: epoch + 60 },
    { url: installerURL, sha256, expires_at: epoch + 121 },
  ]) {
    const { handler } = setup(ticket);
    const result = await handler(request('/installer', { authenticated: true, body: {} }));
    assert.equal(result.status, 502);
  }
});
