import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { createGateway } from './gateway.mjs';

const uri = process.env.SUPPORT_SIGNER_CONFIG;
if (!uri) throw new Error('Configuração do gateway ausente');
const config = JSON.parse(readFileSync(uri, 'utf8'));
const gateway = await createGateway(config, process.env.SUPPORT_GATEWAY_TOKEN);

async function readBody(req, maximum) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > maximum) throw new Error('Pedido muito grande');
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}

const server = createServer({ requestTimeout: 8000, headersTimeout: 5000 }, async (req, res) => {
  const { statusCode, headers, body } = await gateway({
    method: req.method,
    path: req.url,
    authorization: req.headers.authorization,
    contentType: req.headers['content-type'],
    readBody: maximum => readBody(req, maximum),
  });
  res.writeHead(statusCode, headers);
  res.end(body);
});
server.listen(config.port ?? 9003, '127.0.0.1');
