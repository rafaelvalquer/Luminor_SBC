import assert from 'node:assert/strict';
import { createHash, generateKeyPairSync } from 'node:crypto';
import { jwtVerify } from 'jose';
import { test } from 'node:test';
import { createIdentity, signAssertion, supportRole } from '../lib/identity.mjs';

const id = '39adc042-530f-45ff-8bc6-61191851f399';
const confirmedAt = '2026-12-31T13:00:00.000Z';
const origin = 'https://portal.example';
const staleRole = { id, roles: [supportRole] };
const granted = { id, confirmedAt, roles: [supportRole, 'luminor-owner'] };

function sdk(session, account) {
  return {
    async getUser() { return session; },
    admin: {
      async getUser(requested) {
        assert.equal(requested, id);
        if (account instanceof Error) throw account;
        return account;
      },
    },
  };
}

test('autoriza o papel de suporte do registro atualizado, incluindo o proprietário', async () => {
  const identity = createIdentity(sdk({ id }, granted));
  assert.equal(await identity.authorize(), id);
});

test('recusa sessão ausente e identificador inválido antes de consultar o cadastro', async () => {
  for (const session of [null, { id: '../../other' }]) {
    const identity = createIdentity(sdk(session, granted));
    assert.equal(await identity.authorize(), null);
  }
});

test('recusa conta sem papel atual, papel declarado pelo usuário ou conta pendente', async () => {
  for (const account of [
    { id, confirmedAt, roles: [], userMetadata: { roles: [supportRole] } },
    { id, roles: [supportRole] },
    { ...granted, id: 'a46bf824-e902-46b5-ad08-346569fefb59' },
  ]) {
    const identity = createIdentity(sdk(staleRole, account));
    assert.equal(await identity.authorize(), null);
  }
});

test('falha de consulta do cadastro recusa a autorização e não usa a sessão antiga', async () => {
  const identity = createIdentity(sdk(staleRole, new Error('Identity indisponível')));
  await assert.rejects(identity.authorize());
});

test('asserções EdDSA vinculam identidade individual, operação, prazo e conteúdo', async () => {
  const { privateKey: bridgeKey, publicKey } = generateKeyPairSync('ed25519');
  const config = { origin, bridgeKey };
  const now = Date.now();
  const issued = Math.floor(now / 1000);
  const challenge = 'desafio original';
  const assertion = await signAssertion(config, id, 'response', challenge, now);
  const options = { issuer: origin, audience: 'luminor-support-signer', algorithms: ['EdDSA'] };
  const { payload, protectedHeader } = await jwtVerify(assertion, publicKey, options);
  assert.deepEqual(protectedHeader, { alg: 'EdDSA', typ: 'JWT' });
  assert.equal(payload.sub, id);
  assert.equal(payload.role, supportRole);
  assert.equal(payload.op, 'response');
  assert.equal(payload.iat, issued);
  assert.equal(payload.exp, issued + 30);
  assert.match(payload.jti, /^[0-9a-f-]{36}$/);
  assert.equal(payload.challenge_hash, createHash('sha256').update(challenge).digest('base64url'));
  await assert.rejects(jwtVerify(assertion, publicKey, { ...options, currentDate: new Date((issued + 30) * 1000) }));

  const installer = await signAssertion(config, id, 'installer-ticket', undefined, now);
  const decoded = await jwtVerify(installer, publicKey, options);
  assert.equal(decoded.payload.op, 'installer-ticket');
  assert.equal(Object.hasOwn(decoded.payload, 'challenge_hash'), false);
  assert.notEqual(decoded.payload.jti, payload.jti);
});
