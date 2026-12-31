import { createHash, timingSafeEqual } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { importSPKI } from 'jose';
import { KMSClient, SignCommand } from '@aws-sdk/client-kms';
import { S3Client, GetObjectCommand } from '@aws-sdk/client-s3';
import { getSignedUrl } from '@aws-sdk/s3-request-presigner';
import { formatResponse, parseCertificate, validateChallenge } from './response.mjs';
import { createBridgeAuthorizer } from './identity.mjs';

const uri = process.env.SUPPORT_SIGNER_CONFIG;
const secret = process.env.SUPPORT_GATEWAY_TOKEN ?? '';
if (!uri || secret.length < 32) throw new Error('Configuração do gateway ausente');
const config = JSON.parse(readFileSync(uri, 'utf8'));

function https(value) {
  const url = new URL(value);
  if (url.protocol !== 'https:' || url.username || url.password) throw new Error('A origem deve usar HTTPS');
  return url;
}

if (https(config.portalOrigin).origin !== config.portalOrigin || !config.identityBridgeKey ||
    !config.region || !config.operators) {
  throw new Error('Configuração incompleta do gateway');
}
const bridge = createBridgeAuthorizer(config, await importSPKI(readFileSync(config.identityBridgeKey, 'utf8'), 'EdDSA'));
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

async function sign(subject, challenge) {
  const operator = config.operators[subject];
  const authority = readFileSync(config.authority);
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
  const artifact = config.artifact;
  if (!artifact?.bucket || !artifact.key || !artifact.version ||
      typeof artifact.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(artifact.sha256)) {
    throw new Error('Instalador indisponível');
  }
  const artifactOrigin = https(artifact.origin).origin;
  const url = await getSignedUrl(s3, new GetObjectCommand({
    Bucket: artifact.bucket,
    Key: artifact.key,
    VersionId: artifact.version,
    ResponseContentDisposition: 'attachment; filename="Luminor-Suporte-Setup.exe"'
  }), { expiresIn: 90 });
  if (https(url).origin !== artifactOrigin) throw new Error('Origem do artefato divergente');
  console.info(JSON.stringify({ event: 'support.installer', subject }));
  return { url, sha256: artifact.sha256, expires_at: Math.floor(Date.now() / 1000) + 90 };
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
    const operation = req.url === '/v1/response' ? 'response' : 'installer-ticket';
    if (operation === 'response' && !validateChallenge(body.challenge)) {
      return reply(res, 400, { error: 'Desafio inválido' });
    }
    subject = await bridge(body.assertion, operation, body.challenge);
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
    return reply(res, 200, await sign(subject, body.challenge));
  } catch {
    console.error(JSON.stringify({ event: 'support.operation_failed', subject }));
    return reply(res, 503, { error: 'Operação indisponível' });
  }
});
server.listen(config.port ?? 9003, '127.0.0.1');
