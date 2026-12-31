import { createHash } from 'node:crypto';
import { jwtVerify } from 'jose';

const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const audience = 'luminor-support-signer';

export function createBridgeAuthorizer(config, key) {
  const used = new Map();
  return async (token, operation, challenge, now = Date.now()) => {
    if (typeof token !== 'string' || token.length > 2048) throw new Error('Prova de identidade inválida');
    const { payload } = await jwtVerify(token, key, {
      algorithms: ['EdDSA'], issuer: config.portalOrigin, audience,
      requiredClaims: ['sub', 'iat', 'exp', 'jti'], maxTokenAge: 30,
      currentDate: new Date(now), clockTolerance: 3,
    });
    const challengeHash = operation === 'response'
      ? createHash('sha256').update(challenge, 'ascii').digest('base64url')
      : undefined;
    if (payload.aud !== audience || payload.role !== 'luminor-support' ||
        typeof payload.sub !== 'string' || !uuid.test(payload.sub) ||
        !Object.hasOwn(config.operators, payload.sub) ||
        typeof payload.jti !== 'string' || !uuid.test(payload.jti) ||
        payload.exp <= payload.iat || payload.exp - payload.iat > 30 ||
        payload.op !== operation || payload.challenge_hash !== challengeHash) {
      throw new Error('Operador não autorizado');
    }
    for (const [id, deadline] of used) {
      if (deadline <= now) used.delete(id);
    }
    if (used.has(payload.jti) || used.size >= 2048) throw new Error('Prova já utilizada ou limite excedido');
    used.set(payload.jti, (payload.exp + 3) * 1000);
    return payload.sub;
  };
}
