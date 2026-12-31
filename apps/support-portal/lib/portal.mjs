import { X509Certificate } from 'node:crypto';
import { validateChallenge, validateResponse } from './contract.mjs';
import { createIdentity, readCookie, sessionCookie, sessionHeader } from './identity.mjs';

const headers = {
  'cache-control': 'no-store',
  'referrer-policy': 'no-referrer',
  'strict-transport-security': 'max-age=31536000',
  'x-content-type-options': 'nosniff',
};
const routes = new Map([
  ['/api/support/login', 'GET'],
  ['/api/support/callback', 'GET'],
  ['/api/support/session', 'GET'],
  ['/api/support/response', 'POST'],
  ['/api/support/installer', 'POST'],
  ['/api/support/logout', 'POST'],
]);

function requireValue(env, key) {
  if (typeof env[key] !== 'string' || !env[key].trim()) throw new Error('Configuração ausente');
  return env[key].trim();
}

function httpsURL(value) {
  const url = new URL(value);
  if (url.protocol !== 'https:' || url.username || url.password || url.hash) {
    throw new Error('URL inválida');
  }
  return url;
}

function requireOrigin(env, key) {
  const url = httpsURL(requireValue(env, key));
  if (url.pathname !== '/' || url.search) throw new Error('Origem inválida');
  return url.origin;
}

export function readConfig(env) {
  const authority = new X509Certificate(requireValue(env, 'SUPPORT_CA_PEM'));
  if (!authority.ca) throw new Error('CA inválida');

  const issuer = requireValue(env, 'SUPPORT_OIDC_ISSUER');
  httpsURL(issuer);
  const requireMfa = env.SUPPORT_OIDC_REQUIRE_MFA ?? "0";
  if (!["0", "1"].includes(requireMfa)) throw new Error("Política MFA inválida");
  const scope = env.SUPPORT_OIDC_SCOPE?.trim() || 'openid';
  if (!scope.split(/\s+/).includes('openid')) throw new Error('Escopo inválido');

  const gatewayToken = requireValue(env, 'SUPPORT_GATEWAY_TOKEN');
  if (gatewayToken.length < 32) throw new Error('Credencial de integração inválida');

  return {
    origin: requireOrigin(env, 'SUPPORT_ORIGIN'),
    gatewayOrigin: requireOrigin(env, 'SUPPORT_GATEWAY_ORIGIN'),
    installerOrigin: requireOrigin(env, 'SUPPORT_INSTALLER_ORIGIN'),
    issuer,
    clientId: requireValue(env, 'SUPPORT_OIDC_CLIENT_ID'),
    clientSecret: requireValue(env, 'SUPPORT_OIDC_CLIENT_SECRET'),
    groupClaim: env.SUPPORT_OIDC_GROUP_CLAIM?.trim() || 'groups',
    group: requireValue(env, 'SUPPORT_OIDC_GROUP'),
    requireMfa: requireMfa === "1",
    gatewayToken,
    scope,
    authority,
  };
}

function json(data, status = 200, extraHeaders) {
  return Response.json(data, { status, headers: { ...headers, ...extraHeaders } });
}

function failure(message, status, extraHeaders) {
  return json({ error: message }, status, extraHeaders);
}

function redirect(location, cookies = []) {
  const response = new Response(null, { status: 303, headers: { ...headers, location } });
  for (const cookie of cookies) response.headers.append('set-cookie', cookie);
  return response;
}

async function boundedJSON(message, maximum) {
  if (
    !message.body ||
    message.headers.get('content-type')?.split(';', 1)[0]?.trim().toLowerCase() !== 'application/json'
  ) {
    throw new Error('Formato inválido');
  }
  const reader = message.body.getReader();
  const chunks = [];
  let bytes = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      if (bytes > maximum) {
        await reader.cancel();
        throw new Error('Corpo excede o limite');
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  return JSON.parse(Buffer.concat(chunks).toString('utf8'));
}

function installerTicket(data, config, now) {
  const url = httpsURL(data.url);
  if (
    url.origin !== config.installerOrigin ||
    !Number.isSafeInteger(data.expires_at) ||
    data.expires_at <= Math.floor(now / 1000) ||
    data.expires_at > Math.floor(now / 1000) + 120 ||
    typeof data.sha256 !== 'string' ||
    !/^[0-9a-f]{64}$/.test(data.sha256)
  ) {
    throw new Error('Download inválido');
  }
  return { url: url.href, sha256: data.sha256 };
}

export function createHandler({
  env = process.env,
  fetchGateway = fetch,
  identityFactory = createIdentity,
  now = Date.now,
} = {}) {
  let runtime;

  async function gateway(config, route, idToken, payload) {
    const response = await fetchGateway(config.gatewayOrigin + route, {
      method: 'POST',
      headers: {
        authorization: 'Bearer ' + config.gatewayToken,
        'content-type': 'application/json',
        accept: 'application/json',
      },
      body: JSON.stringify({ id_token: idToken, ...payload }),
      redirect: 'error',
      signal: AbortSignal.timeout(7000),
    });
    if (!response.ok) {
      await response.body?.cancel();
      return null;
    }
    return boundedJSON(response, 4096);
  }

  return async request => {
    const url = new URL(request.url);
    const method = routes.get(url.pathname);
    if (!method) return failure('Recurso indisponível.', 404);
    if (request.method !== method) return failure('Método não permitido.', 405, { allow: method });

    try {
      if (!runtime) {
        const config = readConfig(env);
        runtime = { config, identity: identityFactory(config) };
      }
    } catch {
      return failure('Portal ainda não configurado.', 503);
    }
    const { config, identity } = runtime;
    if (url.origin !== config.origin) return failure('Acesso recusado.', 403);
    if (method === 'POST' && request.headers.get('origin') !== config.origin) {
      return failure('Origem não autorizada.', 403);
    }
    if (url.pathname === '/api/support/login') {
      try {
        const { location, cookie } = await identity.start();
        return redirect(location, [cookie]);
      } catch {
        return failure('O provedor de identidade está indisponível.', 503);
      }
    }
    if (url.pathname === '/api/support/callback') {
      try {
        return redirect('/', await identity.finish(request));
      } catch {
        return redirect('/?acesso=recusado');
      }
    }
    if (url.pathname === '/api/support/logout') {
      return json({ ok: true }, 200, { 'set-cookie': sessionHeader('', 0) });
    }

    const token = readCookie(request, sessionCookie);
    try {
      await identity.authenticate(token);
    } catch {
      return failure('Entre com uma conta autorizada da Luminor.', 401);
    }
    if (url.pathname === '/api/support/session') return json({ authorized: true });

    let challenge;
    if (url.pathname === '/api/support/response') {
      try {
        ({ challenge } = await boundedJSON(request, 256));
        validateChallenge(challenge, now());
      } catch {
        return failure('Cole um desafio válido da sessão SSH aberta.', 400);
      }
    }

    try {
      if (url.pathname === '/api/support/response') {
        const data = await gateway(config, '/v1/response', token, { challenge });
        if (!data) return failure('Solicitação recusada pelo serviço de suporte.', 403);
        validateChallenge(challenge, now());
        validateResponse(data.response, challenge, config.authority, now());
        return json({ response: data.response });
      }

      const data = await gateway(config, '/v1/installer-ticket', token, {});
      if (!data) return failure('Solicitação recusada pelo serviço de suporte.', 403);
      return json(installerTicket(data, config, now()));
    } catch {
      return failure('O serviço de suporte não entregou um resultado válido. Tente novamente.', 502);
    }
  };
}
