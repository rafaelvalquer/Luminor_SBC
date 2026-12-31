import { test } from 'node:test';
import assert from 'node:assert/strict';
import { generateKeyPairSync, sign, verify } from 'node:crypto';
import { authorizedSubject, formatResponse, validateChallenge } from './response.mjs';

const now = 1798720000000;
const prefix = 'LSC1.' + 'b'.repeat(64) + '.';
const challenge = prefix + now / 1000 + '.' + Buffer.alloc(32, 17).toString('base64url');

test('valida versão, prazo e codificação canônica do desafio', () => {
  assert.equal(validateChallenge(challenge, now), true);
  assert.equal(validateChallenge(challenge, now + 90_000), false);
  assert.equal(validateChallenge(challenge, now - 11_000), false);
  assert.equal(validateChallenge(challenge.slice(0, -1) + 'F', now), false);
  assert.equal(validateChallenge(challenge.replace('LSC1', 'LSC2'), now), false);
});

test('converte assinatura DER do KMS para P1363 e recusa outra chave', () => {
  const key = generateKeyPairSync('ec', { namedCurve: 'prime256v1' });
  const cert = { publicKey: key.publicKey, raw: Buffer.alloc(510) };
  const message = Buffer.from(challenge);
  const der = sign('sha256', message, key.privateKey);
  const response = formatResponse(challenge, cert, der);
  const [version, encodedCert, encodedSignature] = response.split('.');
  const signature = Buffer.from(encodedSignature, 'base64url');
  assert.equal(version, 'LSR1');
  assert.equal(Buffer.from(encodedCert, 'base64url').length, 510);
  assert.equal(signature.length, 64);
  assert.equal(verify('sha256', message, { key: key.publicKey, dsaEncoding: 'ieee-p1363' }, signature), true);
  assert.throws(() => formatResponse(challenge + 'A', cert, der), /incompatível/);
  assert.throws(() => formatResponse(challenge, { ...cert, raw: Buffer.alloc(700) }, der), /longa demais/);
});


test('rejeita audiência adicional, ausência de MFA e técnico fora da autorização', () => {
  const config = { clientId: 'support', group: 'staff', groupClaim: 'teams', requireMfa: true, operators: { tech: {} } };
  const claim = { sub: 'tech', aud: ['support'], auth_time: now / 1000, amr: ['mfa'], teams: ['staff'] };
  assert.equal(authorizedSubject(claim, config, now), 'tech');
  const noMfa = { ...config, requireMfa: false };
  assert.equal(authorizedSubject({ ...claim, amr: ['pwd'] }, noMfa, now), 'tech');
  assert.throws(() => authorizedSubject({ ...claim, amr: ['pwd'], sub: 'unregistered' }, noMfa, now), /não autorizado/);
  for (const change of [
    { aud: ['support', 'other'], azp: 'support' },
    { azp: 'other' },
    { amr: ['pwd'] },
    { teams: ['other'] },
    { sub: 'unregistered' },
    { auth_time: now / 1000 - 600 },
  ]) {
    assert.throws(() => authorizedSubject({ ...claim, ...change }, config, now), /não autorizado/);
  }
});
