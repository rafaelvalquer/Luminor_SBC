import { createHash, timingSafeEqual } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { createRemoteJWKSet, jwtVerify } from 'jose';
import { KMSClient, SignCommand } from '@aws-sdk/client-kms';
import { S3Client, GetObjectCommand } from '@aws-sdk/client-s3';
import { getSignedUrl } from '@aws-sdk/s3-request-presigner';
import { authorizedSubject, formatResponse, parseCertificate, validateChallenge } from './response.mjs';

const uri = process.env.SUPPORT_SIGNER_CONFIG;
const secret = process.env.SUPPORT_GATEWAY_TOKEN ?? '';
if (!uri || secret.length < 32) throw new Error('Configuração do gateway ausente');
const config = JSON.parse(readFileSync(uri, 'utf8'));

function https(value) {
  const url = new URL(value);
  if (url.protocol !== 'https:' || url.username || url.password) throw new Error('A origem deve usar HTTPS');
  return url;
}

https(config.issuer);
const jwks = createRemoteJWKSet(https(config.jwks));
if ((config.requireMfa !== undefined && typeof config.requireMfa !== "boolean") ||
    !config.region || !config.clientId || !config.group || !config.operators ||
    !config.artifact?.bucket || !config.artifact.key || !config.artifact.version ||
    !/^[0-9a-f]{64}$/.test(config.artifact.sha256)) {
  throw new Error('Configuração incompleta do gateway');
}
const artifactOrigin = https(config.artifact.origin).origin;
const authority = readFileSync(config.authority);
const kms = new KMSClient({ region: config.region, maxAttempts: 1 });
const s3 = new S3Client({ region: config.region, maxAttempts: 1 });
const expectedSecret = createHash('sha256').update('Bearer ' + secret).digest();
const recentRequests = new Map();

function reply(res, code, data) {
  res.writeHead(code, { 'Cache-Control': 'no-store', 'Content-Type': 'application/json' });
  res.end(JSON.stringify(data));
}

async function payload(req) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 8192) throw new Error('Pedido muito grande');
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString('utf8'));
}

async function authenticate(token) {
  if (typeof token !== 'string') throw new Error('Credencial ausente');
  const { payload: user } = await jwtVerify(token, jwks, {
    issuer: config.issuer, audience: config.clientId, algorithms: ['RS256'],
    maxTokenAge: '10 min', requiredClaims: ['sub', 'iat', 'exp', 'auth_time']
  });
  return authorizedSubject(user, config);
}

async function sign(subject, challenge) {
  const operator = config.operators[subject];
  const cert = parseCertificate(readFileSync(operator.certificate), authority);
  const expected = operator.fingerprint.toLowerCase();
  if (cert.fingerprint256.replaceAll(':', '').toLowerCase() !== expected) {
    throw new Error('Certificado divergente do provisionamento');
  }
  const signed = await kms.send(new SignCommand({
    KeyId: operator.key,
    SigningAlgorithm: 'ECDSA_SHA_256',
    Message: Buffer.from(challenge, 'ascii'),
    MessageType: 'RAW'
  }), { abortSignal: AbortSignal.timeout(4000) });
  const response = formatResponse(challenge, cert, signed.Signature);
  console.info(JSON.stringify({ event: 'support.signed', subject, fingerprint: expected }));
  return { response };
}

async function installer(subject) {
  const url = await getSignedUrl(s3, new GetObjectCommand({
    Bucket: config.artifact.bucket,
    Key: config.artifact.key,
    VersionId: config.artifact.version,
    ResponseContentDisposition: 'attachment; filename="Luminor-Suporte-Setup.exe"'
  }), { expiresIn: 90 });
  if (https(url).origin !== artifactOrigin) throw new Error('Origem do artefato divergente');
  console.info(JSON.stringify({ event: 'support.installer', subject }));
  return { url, sha256: config.artifact.sha256, expires_at: Math.floor(Date.now() / 1000) + 90 };
}

const server = createServer({ requestTimeout: 8000, headersTimeout: 5000 }, async (req, res) => {
  const provided = createHash('sha256').update(req.headers.authorization ?? '').digest();
  if (!timingSafeEqual(provided, expectedSecret)) return reply(res, 401, { error: 'Acesso negado' });
  if (req.method !== 'POST' || !['/v1/response', '/v1/installer-ticket'].includes(req.url) ||
      req.headers['content-type'] !== 'application/json') {
    return reply(res, 404, { error: 'Recurso indisponível' });
  }
  let body;
  let subject;
  try {
    body = await payload(req);
    subject = await authenticate(body.id_token);
  } catch {
    return reply(res, 403, { error: 'Acesso negado' });
  }
  const rateKey = subject + '/' + req.url;
  if (Date.now() - (recentRequests.get(rateKey) ?? 0) < 1000) {
    return reply(res, 429, { error: 'Aguarde antes de tentar novamente' });
  }
  recentRequests.set(rateKey, Date.now());
  try {
    if (req.url === '/v1/installer-ticket') return reply(res, 200, await installer(subject));
    if (!validateChallenge(body.challenge)) return reply(res, 400, { error: 'Desafio inválido' });
    return reply(res, 200, await sign(subject, body.challenge));
  } catch {
    console.error(JSON.stringify({ event: 'support.operation_failed', subject }));
    return reply(res, 503, { error: 'Operação indisponível' });
  }
});
server.listen(config.port ?? 9003, '127.0.0.1');
