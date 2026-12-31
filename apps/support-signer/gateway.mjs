import { createHash, timingSafeEqual } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { importSPKI } from 'jose';
import { KMSClient, SignCommand } from '@aws-sdk/client-kms';
import { S3Client, GetObjectCommand } from '@aws-sdk/client-s3';
import { getSignedUrl } from '@aws-sdk/s3-request-presigner';
import { formatResponse, parseCertificate, validateChallenge } from './response.mjs';
import { createBridgeAuthorizer } from './identity.mjs';

const maxBodyBytes = 8192;

function https(value) {
  const url = new URL(value);
  if (url.protocol !== 'https:' || url.username || url.password) throw new Error('A origem deve usar HTTPS');
  return url;
}

function readMaterial(pem, path) {
  return typeof pem === 'string' ? pem : readFileSync(path);
}

function reply(statusCode, data) {
  return {
    statusCode,
    headers: { 'Cache-Control': 'no-store', 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  };
}

export async function createGateway(config, secret) {
  if (typeof secret !== 'string' || secret.length < 32 ||
      !config || https(config.portalOrigin).origin !== config.portalOrigin ||
      !config.region || !config.operators) {
    throw new Error('Configuração incompleta do gateway');
  }

  const publicKey = readMaterial(config.identityBridgePublicKey, config.identityBridgeKey);
  const bridge = createBridgeAuthorizer(config, await importSPKI(publicKey.toString(), 'EdDSA'));
  const kms = new KMSClient({ region: config.region, maxAttempts: 1 });
  const s3 = new S3Client({ region: config.region, maxAttempts: 1 });
  const expectedSecret = createHash('sha256').update('Bearer ' + secret).digest();
  const recentRequests = new Map();

  async function sign(subject, challenge) {
    const operator = config.operators[subject];
    const authority = readMaterial(config.authorityPem, config.authority);
    const cert = parseCertificate(readMaterial(operator.certificatePem, operator.certificate), authority);
    const expected = operator.fingerprint.toLowerCase();
    if (cert.fingerprint256.replaceAll(':', '').toLowerCase() !== expected) {
      throw new Error('Certificado divergente do provisionamento');
    }
    const signed = await kms.send(new SignCommand({
      KeyId: operator.key,
      SigningAlgorithm: 'ECDSA_SHA_256',
      Message: Buffer.from(challenge, 'ascii'),
      MessageType: 'RAW',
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
      ResponseContentDisposition: 'attachment; filename="Luminor-Suporte-Setup.exe"',
    }), { expiresIn: 90 });
    if (https(url).origin !== artifactOrigin) throw new Error('Origem do artefato divergente');
    console.info(JSON.stringify({ event: 'support.installer', subject }));
    return { url, sha256: artifact.sha256, expires_at: Math.floor(Date.now() / 1000) + 90 };
  }

  return async ({ method, path, authorization, contentType, readBody }) => {
    const provided = createHash('sha256').update(typeof authorization === 'string' ? authorization : '').digest();
    if (!timingSafeEqual(provided, expectedSecret)) return reply(401, { error: 'Acesso negado' });
    if (method !== 'POST' || !['/v1/response', '/v1/installer-ticket'].includes(path) ||
        contentType !== 'application/json') {
      return reply(404, { error: 'Recurso indisponível' });
    }
    const operation = path === '/v1/response' ? 'response' : 'installer-ticket';
    let body;
    let subject;
    try {
      body = JSON.parse(await readBody(maxBodyBytes));
      if (operation === 'response' && !validateChallenge(body.challenge)) {
        return reply(400, { error: 'Desafio inválido' });
      }
      subject = await bridge(body.assertion, operation, body.challenge);
    } catch {
      return reply(403, { error: 'Acesso negado' });
    }
    const rateKey = subject + '/' + path;
    if (Date.now() - (recentRequests.get(rateKey) ?? 0) < 1000) {
      return reply(429, { error: 'Aguarde antes de tentar novamente' });
    }
    recentRequests.set(rateKey, Date.now());
    try {
      if (operation === 'installer-ticket') return reply(200, await installer(subject));
      return reply(200, await sign(subject, body.challenge));
    } catch {
      console.error(JSON.stringify({ event: 'support.operation_failed', subject }));
      return reply(503, { error: 'Operação indisponível' });
    }
  };
}
