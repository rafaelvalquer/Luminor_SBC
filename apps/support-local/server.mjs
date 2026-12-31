import { execFile } from 'node:child_process';
import { X509Certificate } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { validateChallenge, validateResponse } from '../support-portal/lib/contract.mjs';

const listenAddress = '127.0.0.1';
const certificatePath = fileURLToPath(new URL('../../installer/support-ssh/authority.pem', import.meta.url));
const certificateFingerprint = 'EF:03:07:1E:37:97:C9:FB:42:AA:B9:D8:03:C8:9E:3A:C3:FE:EA:8C:9C:31:E2:35:8B:D1:0D:B3:04:D6:E4:CD';
const assets = new Map([
  ['/', ['index.html', 'text/html; charset=utf-8']],
  ['/local.js', ['local.js', 'text/javascript; charset=utf-8']],
  ['/style.css', ['style.css', 'text/css; charset=utf-8']],
].map(([path, [name, contentType]]) => [path, {
  contentType, content: readFileSync(new URL('./' + name, import.meta.url)),
}]));
const securityHeaders = {
  'Cache-Control': 'no-store',
  'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
  'Cross-Origin-Resource-Policy': 'same-origin',
  'Referrer-Policy': 'no-referrer',
  'X-Content-Type-Options': 'nosniff',
};

function json(res, status, body) {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify(body));
}

class SignerError extends Error {}

async function readChallenge(request) {
  if (Number(request.headers['content-length']) > 512) throw new Error('Pedido muito grande');
  const chunks = [];
  let length = 0;
  for await (const chunk of request) {
    length += chunk.length;
    if (length > 512) throw new Error('Pedido muito grande');
    chunks.push(chunk);
  }
  const { challenge } = JSON.parse(Buffer.concat(chunks));
  validateChallenge(challenge);
  return challenge;
}

export function createLocalServer({ authority, sign }) {
  let signing = false;
  return createServer({ maxHeaderSize: 8192, requestTimeout: 10000 }, async (req, res) => {
    const host = listenAddress + ':' + req.socket.localPort;
    const origin = 'http://' + host;
    for (const [key, value] of Object.entries(securityHeaders)) res.setHeader(key, value);
    if (req.headers.host !== host || req.socket.remoteAddress !== listenAddress) {
      return json(res, 403, { error: 'Acesso restrito ao computador local.' });
    }
    const asset = req.method === 'GET' && assets.get(req.url);
    if (asset) {
      res.writeHead(200, { 'Content-Type': asset.contentType });
      return res.end(asset.content);
    }
    if (req.url !== '/api/response' || req.method !== 'POST') {
      return json(res, 404, { error: 'Recurso indisponível.' });
    }
    if (req.headers.origin !== origin || req.headers['x-luminor-local'] !== '1' ||
        req.headers['content-type'] !== 'application/json') {
      return json(res, 403, { error: 'Origem recusada.' });
    }
    if (signing) return json(res, 409, { error: 'Confirme ou cancele o pedido aberto no Windows.' });

    let challenge;
    try {
      challenge = await readChallenge(req);
    } catch (error) {
      return json(res, 400, { error: error instanceof SyntaxError ? 'Pedido inválido.' : 'Desafio inválido ou expirado.' });
    }
    if (signing) return json(res, 409, { error: 'Confirme ou cancele o pedido aberto no Windows.' });
    signing = true;
    try {
      const response = await sign(challenge);
      validateResponse(response, challenge, authority);
      return json(res, 200, { response });
    } catch (error) {
      const message = error instanceof SignerError ? error.message : 'Não foi possível confirmar a contrachave.';
      return json(res, 422, { error: message });
    } finally {
      signing = false;
    }
  });
}

async function start() {
  if (process.platform !== 'win32') throw new Error('A operação usa a credencial TPM ou smart card do Windows.');
  const port = Number(process.env.LUMINOR_LOCAL_PORT ?? 8788);
  if (!Number.isSafeInteger(port) || port < 1024 || port > 65535) throw new Error('Porta local inválida.');
  const authority = new X509Certificate(readFileSync(certificatePath));
  if (!authority.ca || authority.fingerprint256 !== certificateFingerprint) {
    throw new Error('O certificado público da CA não corresponde à autoridade Luminor esperada.');
  }
  const runtime = fileURLToPath(new URL('./runtime/', import.meta.url));
  mkdirSync(runtime, { recursive: true });
  const executable = join(runtime, 'Luminor-Suporte-Local.exe');
  const run = promisify(execFile);
  const compiler = join(process.env.WINDIR, 'Microsoft.NET', 'Framework64', 'v4.0.30319', 'csc.exe');
  await run(compiler, ['/nologo', '/target:exe', '/optimize+', '/codepage:65001', '/out:' + executable,
    fileURLToPath(new URL('../support-windows/SupportTool.cs', import.meta.url))], { windowsHide: true });
  function sign(challenge) {
    const deadline = (Number(challenge.split('.')[2]) + 90) * 1000;
    return new Promise((resolve, reject) => {
      const child = execFile(executable, ['--local-portal', certificatePath], {
        windowsHide: true, maxBuffer: 4096, timeout: Math.max(1, deadline - Date.now()),
      }, (error, stdout, stderr) => {
        if (!error) return resolve(stdout.trim());
        if (error.code === 2) return reject(new SignerError('Pedido cancelado no Windows.'));
        const known = [
          'Nenhuma credencial individual de suporte foi provisionada neste notebook.',
          'Falha ao usar a credencial. Verifique o token, PIN ou provisionamento.',
          'Desafio expirado ou relógio divergente. Inicie uma nova sessão.',
        ];
        const message = known.find(value => stderr.trim() === value);
        reject(new SignerError(message ?? 'Geração encerrada. Confira o diálogo do Windows ou abra uma nova sessão SSH.'));
      });
      child.stdin.on('error', () => {});
      child.stdin.end(challenge + '\n');
    });
  }

  const server = createLocalServer({ authority, sign });
  const origin = 'http://' + listenAddress + ':' + port;
  server.on('error', error => {
    console.error(error.code === 'EADDRINUSE' ? 'A porta local já está em uso.' : 'Falha ao iniciar o servidor local.');
    process.exitCode = 1;
  });
  server.listen(port, listenAddress, () => {
    console.log('Luminor Suporte disponível em ' + origin + '. Use Ctrl+C para encerrar.');
    if (process.env.LUMINOR_NO_BROWSER !== '1') execFile('explorer.exe', [origin], { windowsHide: true }, () => {});
  });
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  start().catch(error => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
