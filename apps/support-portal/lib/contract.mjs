import { verify, X509Certificate } from 'node:crypto';

export const challengeLifetime = 90;
const maximumCertificateBytes = 690;
const maximumResponseBytes = 1023;
const certificateLifetimeMs = 7 * 24 * 60 * 60 * 1000;
const challengePattern = /^LSC1\.([0-9a-f]{64})\.([1-9][0-9]{0,14})\.([A-Za-z0-9_-]{43})$/;
const responsePattern = /^LSR1\.([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]{86})$/;

function decodeBase64Url(value) {
  const bytes = Buffer.from(value, 'base64url');
  if (bytes.toString('base64url') !== value) throw new Error('Codificação inválida');
  return bytes;
}

export function validateChallenge(value, now = Date.now()) {
  if (typeof value !== 'string' || value.length > 128) throw new Error('Desafio inválido');
  const match = challengePattern.exec(value);
  if (!match || match[0] !== value || decodeBase64Url(match[3]).length !== 32) throw new Error('Desafio inválido');

  const issuedAt = Number(match[2]);
  const nowSeconds = Math.floor(now / 1000);
  if (issuedAt > nowSeconds + 10 || nowSeconds >= issuedAt + challengeLifetime) {
    throw new Error('Desafio expirado ou com horário inválido');
  }
  return match[1];
}

export function validateResponse(value, challenge, authority, now = Date.now()) {
  if (typeof value !== 'string' || value.length > maximumResponseBytes) {
    throw new Error('Contrachave inválida');
  }
  const match = responsePattern.exec(value);
  if (!match || match[0] !== value) throw new Error('Contrachave inválida');
  const der = decodeBase64Url(match[1]);
  const signature = decodeBase64Url(match[2]);
  if (der.length > maximumCertificateBytes || signature.length !== 64) {
    throw new Error('Contrachave inválida');
  }

  const certificate = new X509Certificate(der);
  const key = certificate.publicKey;
  const notBefore = Date.parse(certificate.validFrom);
  const notAfter = Date.parse(certificate.validTo);
  if (
    !certificate.raw.equals(der) ||
    !(Date.parse(authority.validFrom) <= now && now < Date.parse(authority.validTo)) ||
    certificate.ca ||
    key.asymmetricKeyType !== 'ec' ||
    key.asymmetricKeyDetails.namedCurve !== 'prime256v1' ||
    !certificate.keyUsage?.includes('1.3.6.1.5.5.7.3.2') ||
    !(notBefore <= now && now < notAfter && notAfter - notBefore <= certificateLifetimeMs) ||
    !certificate.checkIssued(authority) ||
    !certificate.verify(authority.publicKey) ||
    !verify('sha256', Buffer.from(challenge), { key, dsaEncoding: 'ieee-p1363' }, signature)
  ) {
    throw new Error('Contrachave inválida');
  }
}
