import assert from 'node:assert/strict';
import { generateKeyPairSync, randomUUID } from 'node:crypto';
import { test } from 'node:test';
import { SignJWT } from 'jose';
import { createLambdaHandler } from './lambda.mjs';

const key = generateKeyPairSync('ed25519');
const subject = randomUUID();
const portalOrigin = 'https://portal.example';
const secret = 'local-fixture-only-no-production-secret';
const env = {
  SUPPORT_GATEWAY_TOKEN: secret,
  SUPPORT_SIGNER_CONFIG_JSON: JSON.stringify({
    portalOrigin,
    identityBridgePublicKey: key.publicKey.export({ type: 'spki', format: 'pem' }),
    operators: { [subject]: {} },
    region: 'us-east-1',
  }),
};

function event(body) {
  return {
    version: '2.0',
    rawPath: '/v1/installer-ticket',
    rawQueryString: '',
    headers: { authorization: 'Bearer ' + secret, 'content-type': 'application/json' },
    requestContext: { http: { method: 'POST' } },
    isBase64Encoded: false,
    body,
  };
}

function assertion() {
  return new SignJWT({ op: 'installer-ticket', role: 'luminor-support' })
    .setProtectedHeader({ alg: 'EdDSA' }).setIssuer(portalOrigin).setAudience('luminor-support-signer')
    .setSubject(subject).setIssuedAt().setExpirationTime('30s').setJti(randomUUID()).sign(key.privateKey);
}

test('Lambda valida bearer, método, caminho, query string e asserção', async () => {
  const handle = createLambdaHandler(env);
  const request = event('{}');
  assert.equal((await handle({ ...request, headers: {} })).statusCode, 401);
  assert.equal((await handle({ ...request, rawQueryString: 'test=1' })).statusCode, 404);
  assert.equal((await handle({ ...request, rawPath: '/v1/invalid' })).statusCode, 404);
  assert.equal((await handle({ ...request, requestContext: { http: { method: 'GET' } } })).statusCode, 404);
  assert.equal((await handle(request)).statusCode, 403);

  const authorized = event(JSON.stringify({ assertion: await assertion() }));
  const unavailable = await handle(authorized);
  assert.equal(unavailable.statusCode, 503);
  assert.equal(unavailable.headers['Cache-Control'], 'no-store');
  assert.deepEqual(JSON.parse(unavailable.body), { error: 'Operação indisponível' });
  assert.equal((await handle(authorized)).statusCode, 403);
});

test('Lambda limita o corpo em 8192 bytes para UTF-8 e Base64', async () => {
  const handle = createLambdaHandler(env);
  const compact = JSON.stringify({ assertion: await assertion() });
  const plain = compact + ' '.repeat(8192 - Buffer.byteLength(compact));
  assert.equal((await handle(event(plain + ' '))).statusCode, 403);
  assert.equal((await handle(event(plain))).statusCode, 503);

  const json = JSON.stringify({ assertion: await assertion(), utf8: 'á'.repeat(4096) });
  assert.ok(json.length < 8192 && Buffer.byteLength(json) > 8192);
  assert.equal((await handle(event(json))).statusCode, 403);

  const encodedJson = JSON.stringify({ assertion: await assertion() });
  const encodedPlain = encodedJson + ' '.repeat(8192 - Buffer.byteLength(encodedJson));
  const base64 = value => ({ ...event(Buffer.from(value).toString('base64')), isBase64Encoded: true });
  assert.equal((await handle(base64(encodedPlain + ' '))).statusCode, 403);
  const encoded = base64(encodedPlain);
  assert.equal((await handle({ ...encoded, body: encoded.body.replace(/=$/, '!') })).statusCode, 403);
  assert.equal((await createLambdaHandler(env)(encoded)).statusCode, 503);
});
