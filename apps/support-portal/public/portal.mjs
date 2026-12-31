const field = id => document.getElementById(id);
const base = '/api/support';
let responseTimer;

function setStatus(message) {
  field('status').textContent = message;
}

function clearResponse() {
  clearTimeout(responseTimer);
  field('response').value = '';
  field('result').hidden = true;
}

function showTarget() {
  const challenge = field('challenge').value.trim();
  const target = /^LSC1\.([0-9a-f]{64})\.[1-9][0-9]{0,14}\.([A-Za-z0-9_-]{43})$/.exec(challenge);
  field('target').hidden = !target;
  if (!target) return;
  let reference = 0;
  for (const character of target[2]) {
    reference = (reference * 33 + character.charCodeAt(0)) % 1_000_000;
  }
  field('fingerprint').textContent = target[1];
  field('reference').textContent = String(reference).padStart(6, '0');
}

function authState(authorized) {
  field('login').hidden = authorized;
  field('workspace').hidden = !authorized;
  field('logout').hidden = !authorized;
  if (!authorized) {
    clearResponse();
    field('response-form').reset();
    showTarget();
    field('digest').hidden = true;
  }
}

async function call(route, body) {
  const options = body === undefined
    ? {}
    : { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) };
  const response = await fetch(base + route, { ...options, cache: 'no-store' });
  const data = await response.json();
  if (response.status === 401) authState(false);
  if (!response.ok) throw new Error(data.error ?? 'Tente novamente.');
  return data;
}

field('response-form').addEventListener('submit', async event => {
  event.preventDefault();
  clearResponse();
  setStatus('');
  const button = field('generate');
  const challenge = field('challenge').value.trim();
  const issuedAt = Number(challenge.split('.')[2]);
  button.disabled = true;
  field('challenge').readOnly = true;
  field('confirm-target').disabled = true;

  try {
    const { response } = await call('/response', { challenge });
    if (field('workspace').hidden) return;
    const ttl = (issuedAt + 90) * 1000 - Date.now();
    if (ttl <= 0) throw new Error('Desafio expirado. Gere outro no SSH.');
    field('response').value = response;
    field('result').hidden = false;
    setStatus('Contrachave gerada.');
    responseTimer = setTimeout(() => {
      clearResponse();
      setStatus('Contrachave expirada. Gere outro desafio no SSH.');
    }, ttl);
  } catch (error) {
    setStatus(error.message);
  } finally {
    button.disabled = false;
    field('challenge').readOnly = false;
    field('confirm-target').disabled = false;
  }
});

field('challenge').addEventListener('input', () => {
  clearResponse();
  field('confirm-target').checked = false;
  showTarget();
});

field('copy').addEventListener('click', async () => {
  const response = field('response');
  try {
    await navigator.clipboard.writeText(response.value);
    setStatus('Contrachave copiada.');
  } catch {
    response.focus();
    response.select();
    setStatus('Copie a contrachave selecionada.');
  }
});

field('download').addEventListener('click', async () => {
  const button = field('download');
  button.disabled = true;
  setStatus('');
  try {
    const { url, sha256 } = await call('/installer', {});
    field('digest').textContent = 'SHA-256 do instalador · ' + sha256;
    field('digest').hidden = false;
    window.location.assign(url);
  } catch (error) {
    setStatus(error.message);
  } finally {
    button.disabled = false;
  }
});

field('logout').addEventListener('click', async () => {
  try {
    await call('/logout', {});
    authState(false);
    setStatus('Sessão do portal encerrada.');
  } catch (error) {
    setStatus(error.message);
  }
});

try {
  await call('/session');
  authState(true);
} catch (error) {
  authState(false);
  const refused = new URLSearchParams(window.location.search).get('acesso') === 'recusado';
  setStatus(refused ? 'A conta precisa ter autorização de suporte da Luminor.' : error.message);
}
