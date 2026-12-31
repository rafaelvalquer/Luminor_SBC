import { createRemoteJWKSet, customFetch, jwtVerify } from 'jose';
import * as oidc from 'openid-client';

const flowMaxAgeSeconds = 300;
export const sessionMaxAgeSeconds = 600;
const attemptCookie = '__Host-luminor_oidc';
export const sessionCookie = '__Host-luminor_support';
const secureCookie = 'Path=/; Secure; HttpOnly';
const flowValue = /^[A-Za-z0-9_-]{43}$/;

export function readCookie(request, name) {
  const values = (request.headers.get('cookie') ?? '').split(';').map(value => value.trim());
  const matches = values.filter(value => value.startsWith(name + '='));
  return matches.length === 1 ? matches[0].slice(name.length + 1) : undefined;
}

export function sessionHeader(value, maxAge = sessionMaxAgeSeconds) {
  return sessionCookie + '=' + value + '; ' + secureCookie + '; SameSite=Strict; Max-Age=' + maxAge;
}

function attemptHeader(value, maxAge = flowMaxAgeSeconds) {
  return attemptCookie + '=' + value + '; ' + secureCookie + '; SameSite=Lax; Max-Age=' + maxAge;
}

function decodeAttempt(request) {
  const value = readCookie(request, attemptCookie);
  if (typeof value !== 'string' || value.length > 250 || !/^[A-Za-z0-9_-]+$/.test(value)) {
    throw new Error('Sessão OIDC inválida');
  }
  const flow = JSON.parse(Buffer.from(value, 'base64url').toString('utf8'));
  if (![flow.verifier, flow.state, flow.nonce].every(item => typeof item === 'string' && flowValue.test(item))) {
    throw new Error('Sessão OIDC inválida');
  }
  return flow;
}

export function isSupportMember(claims, config, now = Date.now()) {
  const seconds = Math.floor(now / 1000);
  const audiences = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  const group = claims[config.groupClaim];
  return (
    audiences.length === 1 &&
    audiences[0] === config.clientId &&
    (claims.azp === undefined || claims.azp === config.clientId) &&
    typeof claims.sub === 'string' &&
    claims.sub.length > 0 &&
    Number.isSafeInteger(claims.auth_time) &&
    claims.auth_time <= seconds + 10 &&
    seconds < claims.auth_time + sessionMaxAgeSeconds &&
    (!config.requireMfa || (Array.isArray(claims.amr) && claims.amr.includes('mfa'))) &&
    Array.isArray(group) &&
    group.includes(config.group)
  );
}

export function createIdentity(config, webFetch = fetch) {
  let provider;
  let jwks;

  function discover() {
    if (!provider) {
      provider = oidc
        .discovery(
          new URL(config.issuer),
          config.clientId,
          config.clientSecret,
          oidc.ClientSecretBasic(config.clientSecret),
          { [oidc.customFetch]: webFetch },
        )
        .then(client => {
          client.timeout = 5;
          // Discovery is anchored to the configured issuer. Refuse cleartext, credentials and fragments.
          const keysetURL = new URL(client.serverMetadata().jwks_uri);
          if (keysetURL.protocol !== 'https:' || keysetURL.username || keysetURL.password || keysetURL.hash) {
            throw new Error('JWKS inválido');
          }
          jwks = createRemoteJWKSet(keysetURL, { timeoutDuration: 5000, [customFetch]: webFetch });
          return client;
        })
        .catch(error => {
          provider = undefined;
          throw error;
        });
    }
    return provider;
  }

  async function authenticate(token) {
    if (typeof token !== 'string' || token.length > 3600 || !/^[\w-]+\.[\w-]+\.[\w-]+$/.test(token)) {
      throw new Error('Sessão inválida');
    }
    await discover();
    const { payload } = await jwtVerify(token, jwks, {
      issuer: config.issuer,
      audience: config.clientId,
      algorithms: ['RS256'],
      requiredClaims: ['sub', 'exp', 'iat', 'auth_time'],
      maxTokenAge: sessionMaxAgeSeconds,
      clockTolerance: 10,
    });
    if (!isSupportMember(payload, config)) throw new Error('Acesso não autorizado');
    return payload;
  }

  return {
    authenticate,
    async start() {
      const client = await discover();
      const verifier = oidc.randomPKCECodeVerifier();
      const state = oidc.randomState();
      const nonce = oidc.randomNonce();
      const location = oidc.buildAuthorizationUrl(client, {
        redirect_uri: config.origin + '/api/support/callback',
        scope: config.scope,
        code_challenge: await oidc.calculatePKCECodeChallenge(verifier),
        code_challenge_method: 'S256',
        state,
        nonce,
        max_age: String(sessionMaxAgeSeconds),
      });
      const cookie = Buffer.from(JSON.stringify({ verifier, state, nonce })).toString('base64url');
      return { location: location.href, cookie: attemptHeader(cookie) };
    },
    async finish(request) {
      const flow = decodeAttempt(request);
      const client = await discover();
      const tokens = await oidc.authorizationCodeGrant(client, new URL(request.url), {
        expectedState: flow.state,
        expectedNonce: flow.nonce,
        pkceCodeVerifier: flow.verifier,
        maxAge: sessionMaxAgeSeconds,
      });
      const claims = await authenticate(tokens.id_token);
      const remaining = claims.auth_time + sessionMaxAgeSeconds - Math.floor(Date.now() / 1000);
      return [attemptHeader('', 0), sessionHeader(tokens.id_token, Math.min(remaining, sessionMaxAgeSeconds))];
    },
  };
}
