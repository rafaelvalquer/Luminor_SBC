import { createGateway } from './gateway.mjs';

function readConfiguration(env) {
  try {
    return JSON.parse(env.SUPPORT_SIGNER_CONFIG_JSON);
  } catch {
    throw new Error('Configuração da Lambda ausente ou inválida');
  }
}

function readBody(event, maximum) {
  const value = event.body;
  if (typeof value !== 'string') throw new Error('Corpo inválido');
  if (!event.isBase64Encoded) {
    if (value.length > maximum || Buffer.byteLength(value, 'utf8') > maximum) {
      throw new Error('Pedido muito grande');
    }
    return value;
  }
  if (value.length > 4 * Math.ceil(maximum / 3)) throw new Error('Pedido muito grande');
  const decoded = Buffer.from(value, 'base64');
  if (decoded.length > maximum || decoded.toString('base64') !== value) throw new Error('Corpo inválido');
  return decoded;
}

export function createLambdaHandler(env = process.env) {
  let gateway;
  return async event => {
    gateway ??= createGateway(readConfiguration(env), env.SUPPORT_GATEWAY_TOKEN);
    const request = event?.version === '2.0' ? event : {};
    const path = request.rawQueryString ? request.rawPath + '?' + request.rawQueryString : request.rawPath;
    return (await gateway)({
      method: request.requestContext?.http?.method,
      path,
      authorization: request.headers?.authorization,
      contentType: request.headers?.['content-type'],
      readBody: maximum => readBody(request, maximum),
    });
  };
}

export const handler = createLambdaHandler();
