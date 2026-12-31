import { X509Certificate, verify } from 'node:crypto';

const challengePattern = /^LSC1\.[0-9a-f]{64}\.([0-9]{1,12})\.([A-Za-z0-9_-]{43})$/;

export function validateChallenge(value, now = Date.now()) {
  const match = typeof value === 'string' && challengePattern.exec(value);
  if (!match || Buffer.from(match[2], 'base64url').toString('base64url') !== match[2]) {
    return false;
  }
  const age = Math.floor(now / 1000) - Number(match[1]);
  return age >= -10 && age < 90;
}

export function parseCertificate(pem, authority, now = Date.now()) {
  const cert = new X509Certificate(pem);
  const signer = new X509Certificate(authority);
  if (!signer.ca || cert.ca || !cert.checkIssued(signer) || !cert.verify(signer.publicKey) ||
      cert.publicKey.asymmetricKeyDetails?.namedCurve !== 'prime256v1' ||
      !cert.keyUsage?.includes('1.3.6.1.5.5.7.3.2') ||
      cert.raw.length > 690 || cert.validToDate - cert.validFromDate > 7 * 86400000 ||
      now < cert.validFromDate.getTime() || now >= cert.validToDate.getTime()) {
    throw new Error('Certificado de suporte inválido');
  }
  return cert;
}

function convertDer(value) {
  if (value[0] !== 0x30 || value[1] !== value.length - 2 || value.length > 72) {
    throw new Error('Assinatura DER inválida');
  }
  const result = Buffer.alloc(64);
  let offset = 2;
  for (const index of [0, 32]) {
    const length = value[offset + 1];
    if (value[offset] !== 2 || length < 1 || length > 33 || offset + 2 + length > value.length) {
      throw new Error('Inteiro DER inválido');
    }
    const unsigned = value.subarray(offset + 2 + (length === 33 ? 1 : 0), offset + 2 + length);
    unsigned.copy(result, index + 32 - unsigned.length);
    offset += 2 + length;
  }
  if (offset !== value.length) throw new Error('Assinatura DER inválida');
  return result;
}

export function formatResponse(challenge, cert, signature) {
  const data = Buffer.from(challenge, 'ascii');
  const der = Buffer.from(signature);
  if (!verify('sha256', data, cert.publicKey, der)) {
    throw new Error('Assinatura incompatível com o certificado');
  }
  const proof = convertDer(der);
  if (!verify('sha256', data, { key: cert.publicKey, dsaEncoding: 'ieee-p1363' }, proof)) {
    throw new Error('Conversão da assinatura inválida');
  }
  const result = 'LSR1.' + cert.raw.toString('base64url') + '.' + proof.toString('base64url');
  if (result.length > 1023) throw new Error('Resposta longa demais');
  return result;
}


export function authorizedSubject(user, config, now = Date.now()) {
  const audience = Array.isArray(user.aud) ? user.aud : [user.aud];
  const groupClaim = config.groupClaim ?? 'groups';
  const elapsed = Math.floor(now / 1000) - user.auth_time;
  if (audience.length !== 1 || audience[0] !== config.clientId ||
      (user.azp !== undefined && user.azp !== config.clientId) ||
      typeof user.sub !== 'string' || !user.sub || user.sub.length > 255 ||
      !Number.isInteger(user.auth_time) || elapsed < -10 || elapsed >= 600 ||
      (config.requireMfa && (!Array.isArray(user.amr) || !user.amr.includes('mfa'))) ||
      !Object.hasOwn(user, groupClaim) || !Array.isArray(user[groupClaim]) || !user[groupClaim].includes(config.group) ||
      !Object.hasOwn(config.operators, user.sub)) {
    throw new Error('Operador não autorizado');
  }
  return user.sub;
}
