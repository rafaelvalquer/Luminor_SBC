import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash, generateKeyPairSync, sign } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmdirSync, unlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, test } from 'node:test';
import { jwtVerify } from 'jose';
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
const keys = generateKeyPairSync('ed25519');
const env = {
  SUPPORT_ORIGIN: origin,
  SUPPORT_GATEWAY_ORIGIN: 'https://support.example',
  SUPPORT_INSTALLER_ORIGIN: 'https://download.example',
  SUPPORT_BRIDGE_PRIVATE_KEY: keys.privateKey.export({ type: 'pkcs8', format: 'pem' }),
  SUPPORT_CA_PEM: readFileSync(join(pki, 'ca.pem'), 'utf8'),
  SUPPORT_GATEWAY_TOKEN: 'fixture-only-not-a-production-secret',
};
const subject = '39adc042-530f-45ff-8bc6-61191851f399';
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

function setup(payload, { authenticated = true, settings = env, gatewayStatus = 200 } = {}) {
  const calls = [];
  const handler = createHandler({
    env: settings,
    now: () => now,
    identity: {
      async authorize() { return authenticated ? subject : null; },
    },
    async fetchGateway(url, options) {
      calls.push({ url, options });
      return Response.json(payload, { status: gatewayStatus });
    },
  });
  return { handler, calls };
}

function request(route, { headers = {}, body } = {}) {
  const requestHeaders = new Headers(headers);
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
  const { handler, calls } = setup({}, { authenticated: false });
  assert.equal((await handler(request('/session'))).status, 401);
  assert.equal((await handler(request('/installer', { body: {} }))).status, 401);
  const foreign = request('/response', {
    headers: { origin: 'https://foreign.example' },
    body: { challenge },
  });
  assert.equal((await handler(foreign)).status, 403);
  assert.equal(calls.length, 0);
});

test('permite conferir sessão do Identity antes de provisionar gateway e CA', async () => {
  const { handler, calls } = setup({}, { settings: { URL: origin } });
  const session = await handler(request('/session'));
  assert.equal(session.status, 200);
  assert.deepEqual(await session.json(), { authorized: true });
  assert.equal((await handler(request('/response', { body: { challenge } }))).status, 503);
  assert.equal((await handler(request('/installer', { body: {} }))).status, 503);
  assert.equal(calls.length, 0);
});

async function assertionFrom(call) {
  const body = JSON.parse(call.options.body);
  const verified = await jwtVerify(body.assertion, keys.publicKey, {
    issuer: origin,
    audience: 'luminor-support-signer',
    algorithms: ['EdDSA'],
    currentDate: new Date(now),
  });
  assert.equal(verified.payload.sub, subject);
  return { body, claims: verified.payload };
}

test('confere o comprimento, codificação e a vigência do desafio', async () => {
  assert.equal(validateChallenge(challenge, now), fingerprint);
  assert.throws(() => validateChallenge(challenge + '\n', now));
  assert.throws(() => validateChallenge(challenge, now + 90_000));
  assert.throws(() => validateChallenge(challenge, now - 11_000));
  const { handler, calls } = setup({});
  for (const payload of ['invalid', challenge + 'A'.repeat(300)]) {
    const response = await handler(request('/response', { body: { challenge: payload } }));
    assert.equal(response.status, 400);
  }
  assert.equal(calls.length, 0);
});

test('encaminha asserção individual e devolve somente uma prova válida para o desafio', async () => {
  const proof = makeProof(challenge);
  assert.ok(proof.length <= 1023);
  const { handler, calls } = setup({ response: proof });
  const result = await handler(request('/response', { body: { challenge } }));
  assert.equal(result.status, 200);
  assert.equal(result.headers.get('cache-control'), 'no-store');
  assert.deepEqual(await result.json(), { response: proof });
  assert.equal(calls[0].url, env.SUPPORT_GATEWAY_ORIGIN + '/v1/response');
  assert.equal(calls[0].options.redirect, 'error');
  assert.equal(calls[0].options.headers.authorization, 'Bearer ' + env.SUPPORT_GATEWAY_TOKEN);
  const { body, claims } = await assertionFrom(calls[0]);
  assert.deepEqual(Object.keys(body).sort(), ['assertion', 'challenge']);
  assert.equal(body.challenge, challenge);
  assert.equal(claims.op, 'response');
  assert.equal(claims.challenge_hash, createHash('sha256').update(challenge).digest('base64url'));
});

test('recusa prova assinada para outro desafio e respostas acima do limite', async () => {
  for (const response of [makeProof(challenge + 'x'), 'x'.repeat(1024)]) {
    const { handler } = setup({ response });
    const result = await handler(request('/response', { body: { challenge } }));
    assert.equal(result.status, 502);
  }
});

test('entrega URL temporária do instalador apenas após autorização', async () => {
  const { handler, calls } = setup({ url: installerURL, sha256, expires_at: epoch + 60 });
  const result = await handler(request('/installer', { body: {} }));
  assert.equal(result.status, 200);
  assert.deepEqual(await result.json(), { url: installerURL, sha256 });
  assert.equal(calls[0].url, env.SUPPORT_GATEWAY_ORIGIN + '/v1/installer-ticket');
  const { body, claims } = await assertionFrom(calls[0]);
  assert.deepEqual(Object.keys(body), ['assertion']);
  assert.equal(claims.op, 'installer-ticket');
  assert.equal(Object.hasOwn(claims, 'challenge_hash'), false);
});

test('recusa origem ou expiração inesperada do instalador', async () => {
  for (const ticket of [
    { url: 'https://foreign.example/installer.msi', sha256, expires_at: epoch + 60 },
    { url: installerURL, sha256, expires_at: epoch + 121 },
  ]) {
    const { handler } = setup(ticket);
    const result = await handler(request('/installer', { body: {} }));
    assert.equal(result.status, 502);
  }
});

test('emite contrachave sem configuração de download', async () => {
  const { SUPPORT_INSTALLER_ORIGIN: _, ...settings } = env;
  const proof = makeProof(challenge);
  const { handler, calls } = setup({ response: proof }, { settings });
  const response = await handler(request('/response', { body: { challenge } }));
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { response: proof });
  assert.equal((await handler(request('/installer', { body: {} }))).status, 503);
  assert.deepEqual(calls.map(call => call.url), [env.SUPPORT_GATEWAY_ORIGIN + '/v1/response']);
});

test('entrega instalador autorizado sem configuração de CA', async () => {
  const { SUPPORT_CA_PEM: _, ...settings } = env;
  const { handler, calls } = setup({ url: installerURL, sha256, expires_at: epoch + 60 }, { settings });
  const download = await handler(request('/installer', { body: {} }));
  assert.equal(download.status, 200);
  assert.deepEqual(await download.json(), { url: installerURL, sha256 });
  assert.equal((await handler(request('/response', { body: { challenge } }))).status, 503);
  assert.deepEqual(calls.map(call => call.url), [env.SUPPORT_GATEWAY_ORIGIN + '/v1/installer-ticket']);
});

test('propaga indisponibilidade do artefato informada pelo gateway', async () => {
  const { handler, calls } = setup({ error: 'indisponível' }, { gatewayStatus: 503 });
  const download = await handler(request('/installer', { body: {} }));
  assert.equal(download.status, 503);
  assert.deepEqual(await download.json(), { error: 'O download do instalador está indisponível.' });
  assert.equal(calls.length, 1);
});
