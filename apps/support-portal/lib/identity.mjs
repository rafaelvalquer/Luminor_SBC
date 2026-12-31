import { createHash, randomUUID } from 'node:crypto';
import { admin, getUser } from '@netlify/identity';
import { SignJWT } from 'jose';

export const supportRole = 'luminor-support';
const bridgeAudience = 'luminor-support-signer';
const identityUUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export function createIdentity(sdk = { getUser, admin }) {
  return {
    async authorize() {
      const session = await sdk.getUser();
      if (typeof session?.id !== 'string' || !identityUUID.test(session.id)) return null;

      const account = await sdk.admin.getUser(session.id);
      if (
        account?.id !== session.id ||
        typeof account.confirmedAt !== 'string' ||
        !Number.isFinite(Date.parse(account.confirmedAt)) ||
        !Array.isArray(account.roles) ||
        !account.roles.includes(supportRole)
      ) return null;

      return account.id;
    },
  };
}

export function signAssertion(config, subject, operation, challenge, now) {
  const issuedAt = Math.floor(now / 1000);
  const claims = { role: supportRole, op: operation };
  if (operation === 'response') {
    claims.challenge_hash = createHash('sha256').update(challenge, 'utf8').digest('base64url');
  }

  return new SignJWT(claims)
    .setProtectedHeader({ alg: 'EdDSA', typ: 'JWT' })
    .setIssuer(config.origin)
    .setAudience(bridgeAudience)
    .setSubject(subject)
    .setIssuedAt(issuedAt)
    .setExpirationTime(issuedAt + 30)
    .setJti(randomUUID())
    .sign(config.bridgeKey);
}
