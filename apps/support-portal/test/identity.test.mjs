import assert from 'node:assert/strict';
import { test } from 'node:test';
import { exportJWK, generateKeyPair, SignJWT } from 'jose';
import { createIdentity, isSupportMember } from '../lib/identity.mjs';

const config = {
  origin: 'https://portal.example',
  issuer: 'https://idp.example',
  clientId: 'test-client',
  clientSecret: 'fixture-only',
  groupClaim: 'groups',
  group: 'luminor-support',
  scope: 'openid',
  requireMfa: true,
};
const { publicKey, privateKey } = await generateKeyPair('RS256');
const jwk = { ...await exportJWK(publicKey), kid: 'test', alg: 'RS256', use: 'sig' };
const epoch = Math.floor(Date.now() / 1000);
const claims = { auth_time: epoch, amr: ['pwd', 'mfa'], groups: ['luminor-support'] };

async function idToken(extra, { issuer = config.issuer, audience = config.clientId } = {}) {
  return new SignJWT({ ...claims, ...extra })
    .setProtectedHeader({ alg: 'RS256', kid: 'test' })
    .setSubject('operator')
    .setIssuer(issuer)
    .setAudience(audience)
    .setIssuedAt()
    .setExpirationTime('10m')
    .sign(privateKey);
}

function mockProvider() {
  let nonce;
  let called = 0;
  const identity = createIdentity(config, async (request, options) => {
    const url = new URL(request).href;
    if (url === config.issuer + '/.well-known/openid-configuration') {
      return Response.json({
        issuer: config.issuer,
        authorization_endpoint: config.issuer + '/authorize',
        token_endpoint: config.issuer + '/token',
        jwks_uri: config.issuer + '/jwks',
        response_types_supported: ['code'],
        code_challenge_methods_supported: ['S256'],
        subject_types_supported: ['public'],
        id_token_signing_alg_values_supported: ['RS256'],
      });
    }
    if (url === config.issuer + '/jwks') return Response.json({ keys: [jwk] });
    if (url === config.issuer + '/token') {
      called++;
      const body = new URLSearchParams(options.body);
      assert.ok(new Headers(options.headers).get('authorization').startsWith('Basic '));
      assert.equal(body.get('code'), 'test-code');
      assert.match(body.get('code_verifier'), /^[A-Za-z0-9_-]{43}$/);
      assert.equal(body.get('redirect_uri'), config.origin + '/api/support/callback');
      return Response.json({ token_type: 'Bearer', access_token: 'fixture', id_token: await idToken({ nonce }) });
    }
    assert.fail('Endpoint de teste incompatível');
  });
  return { identity, bindNonce: value => { nonce = value; }, called: () => called };
}

test('exige autorização individual, MFA e autenticação recente', () => {
  const active = { ...claims, aud: config.clientId, sub: 'operator' };
  assert.equal(isSupportMember(active, config), true);
  const withoutMfa = { ...active, amr: ['pwd'] };
  assert.equal(isSupportMember(withoutMfa, { ...config, requireMfa: false }), true);
  assert.equal(isSupportMember({ ...withoutMfa, groups: [] }, { ...config, requireMfa: false }), false);
  assert.equal(isSupportMember({ ...active, groups: [] }, config), false);
  assert.equal(isSupportMember({ ...active, amr: ['pwd'] }, config), false);
  assert.equal(isSupportMember({ ...active, auth_time: epoch - 600 }, config), false);
  assert.equal(isSupportMember({ ...active, aud: [config.clientId, 'other'] }, config), false);
});

test('verifica assinatura, destinatário e MFA antes de aceitar o token', async () => {
  const { identity } = mockProvider();
  assert.equal((await identity.authenticate(await idToken())).sub, 'operator');
  const foreign = await idToken({}, { issuer: 'https://foreign.example' });
  const invalidAudience = await idToken({}, { audience: 'other-client' });
  const withoutMFA = await idToken({ amr: ['pwd'] });
  const token = await idToken();
  const altered = token.split('.');
  altered[2] = (altered[2][0] === 'A' ? 'B' : 'A') + altered[2].slice(1);
  for (const rejected of [foreign, invalidAudience, withoutMFA, altered.join('.')]) {
    await assert.rejects(identity.authenticate(rejected));
  }
});

test('usa PKCE, state e nonce no login e grava sessão apenas em cookie HttpOnly', async () => {
  const { identity, bindNonce, called } = mockProvider();
  const { location, cookie } = await identity.start();
  const redirect = new URL(location);
  assert.equal(redirect.origin, config.issuer);
  assert.equal(redirect.searchParams.get('code_challenge_method'), 'S256');
  assert.match(cookie, /Secure; HttpOnly; SameSite=Lax/);
  bindNonce(redirect.searchParams.get('nonce'));

  const callback = new URL(config.origin + '/api/support/callback');
  callback.searchParams.set('code', 'test-code');
  callback.searchParams.set('state', 'foreign-state');
  const headers = { cookie: cookie.split(';', 1)[0] };
  await assert.rejects(identity.finish(new Request(callback, { headers })));
  assert.equal(called(), 0);
  callback.searchParams.set('state', redirect.searchParams.get('state'));
  const cookies = await identity.finish(new Request(callback, { headers }));
  assert.match(cookies[0], /Max-Age=0$/);
  assert.match(cookies[1], /^__Host-luminor_support=.+; Path=\/; Secure; HttpOnly; SameSite=Strict; Max-Age=\d+$/);
  assert.equal(called(), 1);
});
