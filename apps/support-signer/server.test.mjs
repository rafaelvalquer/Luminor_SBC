import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { createHash, generateKeyPairSync, randomUUID, sign, X509Certificate } from 'node:crypto';
import { once } from 'node:events';
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmdirSync, unlinkSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { setTimeout } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { SignJWT } from 'jose';

const gitOpenSSL = 'C:/Program Files/Git/mingw64/bin/openssl.exe';
const openssl = process.env.SUPPORT_TEST_OPENSSL || (existsSync(gitOpenSSL) ? gitOpenSSL : 'openssl');
const gateway = fileURLToPath(new URL('./server.mjs', import.meta.url));

async function listen(server) {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return server.address().port;
}

async function reservePort() {
  const server = createServer();
  const port = await listen(server);
  server.close();
  await once(server, 'close');
  return port;
}

test('gateway assina com KMS sem instalador e mantém o download indisponível', async t => {
  const directory = mkdtempSync(join(tmpdir(), 'luminor-gateway-test-'));
  t.after(() => {
    for (const file of readdirSync(directory)) unlinkSync(join(directory, file));
    rmdirSync(directory);
  });
  const shell = (...args) => execFileSync(openssl, args, { cwd: directory, stdio: 'pipe' });
  shell('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', 'ca.key');
  shell('req', '-new', '-x509', '-key', 'ca.key', '-out', 'ca.pem', '-subj', '/CN=Gateway test CA',
    '-days', '8', '-addext', 'basicConstraints=critical,CA:TRUE', '-addext', 'keyUsage=critical,keyCertSign');
  shell('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', 'tech.key');
  shell('req', '-new', '-key', 'tech.key', '-out', 'tech.csr', '-subj', '/CN=Fixture technician',
    '-addext', 'basicConstraints=critical,CA:FALSE', '-addext', 'keyUsage=critical,digitalSignature',
    '-addext', 'extendedKeyUsage=clientAuth');
  shell('x509', '-req', '-in', 'tech.csr', '-CA', 'ca.pem', '-CAkey', 'ca.key', '-set_serial', '1',
    '-copy_extensions', 'copy', '-out', 'tech.pem', '-days', '7');
  const certificate = join(directory, 'tech.pem');
  const fingerprint = createHash('sha256').update(new X509Certificate(readFileSync(certificate)).raw).digest('hex');
  const keyId = 'arn:aws:kms:us-east-1:111122223333:key/00000000-0000-0000-0000-000000000001';
  const calls = [];
  const kms = createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const data = JSON.parse(Buffer.concat(chunks));
    const message = Buffer.from(data.Message, 'base64');
    calls.push({ ...data, Message: message.toString('ascii') });
    const signature = sign('sha256', message, readFileSync(join(directory, 'tech.key')));
    res.writeHead(200, { 'content-type': 'application/x-amz-json-1.1' });
    res.end(JSON.stringify({ KeyId: keyId, Signature: signature.toString('base64'), SigningAlgorithm: 'ECDSA_SHA_256' }));
  });
  const kmsPort = await listen(kms);
  t.after(() => new Promise(resolve => kms.close(resolve)));

  const port = await reservePort();
  const subject = randomUUID();
  const portalOrigin = 'https://portal.example';
  const secret = 'local-fixture-only-no-production-secret';
  const bridge = generateKeyPairSync('ed25519');
  const identityBridgeKey = join(directory, 'bridge.pem');
  writeFileSync(identityBridgeKey, bridge.publicKey.export({ type: 'spki', format: 'pem' }));
  const configPath = join(directory, 'config.json');
  writeFileSync(configPath, JSON.stringify({
    port, portalOrigin, identityBridgeKey, region: 'us-east-1', authority: join(directory, 'ca.pem'),
    operators: { [subject]: { key: keyId, certificate, fingerprint } },
  }));

  const logs = [];
  const child = spawn(process.execPath, [gateway], {
    env: {
      ...process.env,
      SUPPORT_SIGNER_CONFIG: configPath,
      SUPPORT_GATEWAY_TOKEN: secret,
      AWS_ENDPOINT_URL_KMS: 'http://127.0.0.1:' + kmsPort,
      AWS_IGNORE_CONFIGURED_ENDPOINT_URLS: 'false',
      AWS_ACCESS_KEY_ID: 'LOCALTEST',
      AWS_SECRET_ACCESS_KEY: 'local-fixture-only',
      AWS_SESSION_TOKEN: '',
      AWS_PROFILE: '',
    },
    stdio: ['ignore', 'ignore', 'pipe'],
  });
  child.stderr.on('data', value => logs.push(value));
  const exited = once(child, 'exit');
  t.after(async () => {
    if (child.exitCode === null && child.signalCode === null) child.kill();
    await exited;
  });

  const origin = 'http://127.0.0.1:' + port;
  const headers = { authorization: 'Bearer ' + secret, 'content-type': 'application/json' };
  for (let attempt = 0; ; attempt++) {
    assert.equal(child.exitCode, null, Buffer.concat(logs).toString());
    try {
      await fetch(origin + '/ready', { headers, signal: AbortSignal.timeout(500) });
      break;
    } catch (error) {
      if (attempt >= 80) throw error;
      await setTimeout(50);
    }
  }

  const epoch = Math.floor(Date.now() / 1000);
  const challenge = 'LSC1.' + 'a'.repeat(64) + '.' + epoch + '.' + Buffer.alloc(32, 1).toString('base64url');
  async function call(operation, challenge) {
    const hash = challenge && createHash('sha256').update(challenge, 'ascii').digest('base64url');
    const assertion = await new SignJWT({ op: operation, role: 'luminor-support', challenge_hash: hash })
      .setProtectedHeader({ alg: 'EdDSA', typ: 'JWT' }).setIssuer(portalOrigin)
      .setAudience('luminor-support-signer').setSubject(subject).setIssuedAt().setExpirationTime('30s')
      .setJti(randomUUID()).sign(bridge.privateKey);
    return fetch(origin + '/v1/' + operation, { method: 'POST', headers, body: JSON.stringify({ assertion, challenge }) });
  }
  const unavailable = await call('installer-ticket');
  assert.equal(unavailable.status, 503);
  await unavailable.json();
  const proof = await call('response', challenge);
  assert.equal(proof.status, 200);
  assert.match((await proof.json()).response, /^LSR1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/);
  assert.deepEqual(calls, [{ KeyId: keyId, SigningAlgorithm: 'ECDSA_SHA_256', MessageType: 'RAW', Message: challenge }]);
});
