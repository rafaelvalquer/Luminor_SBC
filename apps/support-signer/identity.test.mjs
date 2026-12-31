import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import { generateKeyPair, SignJWT } from 'jose';
import { createBridgeAuthorizer } from './identity.mjs';

const portalOrigin = 'https://portal.example';
const operator = '2e513516-24ea-4319-9ca5-b07f47724f13';
const config = { portalOrigin, operators: { [operator]: {} } };
const challenge = 'LSC1.' + 'a'.repeat(64) + '.1798720000.' + Buffer.alloc(32, 1).toString('base64url');
const now = 1798720000000;
const issued = now / 1000;
const keys = await generateKeyPair('EdDSA');

async function assertion(changes = {}, privateKey = keys.privateKey) {
  return new SignJWT({
    iss: portalOrigin,
    aud: 'luminor-support-signer',
    sub: operator,
    iat: issued,
    exp: issued + 30,
    jti: randomUUID(),
    role: 'luminor-support',
    op: 'response',
    challenge_hash: createHash('sha256').update(challenge, 'ascii').digest('base64url'),
    ...changes,
  }).setProtectedHeader({ alg: 'EdDSA' }).sign(privateKey);
}

test('autoriza conta individual e recusa reutilização da prova', async () => {
  const authorize = createBridgeAuthorizer(config, keys.publicKey);
  const token = await assertion();
  assert.equal(await authorize(token, 'response', challenge, now), operator);
  await assert.rejects(authorize(token, 'response', challenge, now), /já utilizada/);
});

test('vincula autorização à operação, sessão, equipe, emissor e prazo', async () => {
  const authorize = createBridgeAuthorizer(config, keys.publicKey);
  for (const variant of [
    { iss: 'https://outra.example' }, { aud: ['luminor-support-signer', 'outro'] },
    { sub: randomUUID() }, { role: 'luminor-owner' }, { jti: 'inválido' }, { exp: issued + 40 },
  ]) {
    await assert.rejects(authorize(await assertion(variant), 'response', challenge, now));
  }
  const foreign = await generateKeyPair('EdDSA');
  await assert.rejects(authorize(await assertion({}, foreign.privateKey), 'response', challenge, now));
  await assert.rejects(authorize(await assertion(), 'response', challenge + 'A', now));
  await assert.rejects(authorize(await assertion(), 'response', challenge, now + 35_000));
  await assert.rejects(authorize(await assertion(), 'installer-ticket', undefined, now));
  const ticket = await assertion({ op: 'installer-ticket', challenge_hash: undefined });
  assert.equal(await authorize(ticket, 'installer-ticket', undefined, now), operator);
});
