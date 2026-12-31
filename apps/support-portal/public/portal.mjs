import { acceptInvite, login, logout, recoverPassword, requestPasswordRecovery } from '@netlify/identity';
const field = id => document.getElementById(id);
const base = '/api/support';
let responseTimer;
let passwordRequest;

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
  const showWorkspace = authorized && !passwordRequest;
  field('login').hidden = showWorkspace || Boolean(passwordRequest);
  field('set-password').hidden = !passwordRequest;
  field('workspace').hidden = !showWorkspace;
  field('logout').hidden = !showWorkspace;
  if (!showWorkspace) {
    clearResponse();
    field('response-form').reset();
    showTarget();
    field('digest').textContent = '';
    field('digest').hidden = true;
  }
}

async function call(route, body) {
  const options = body === undefined
    ? {}
    : { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) };
  const response = await fetch(base + route, { ...options, cache: 'no-store' });
  const data = await response.json();
  if (response.status === 401 || response.status === 403) authState(false);
  if (!response.ok) throw new Error(data.error ?? 'Tente novamente.');
  return data;
}

async function verifySession() {
  try {
    await call('/session');
    authState(true);
    setStatus('');
  } catch (error) {
    authState(false);
    setStatus(error.message);
  }
}

field('login-form').addEventListener('submit', async event => {
  event.preventDefault();
  const button = field('login-submit');
  const password = field('password');
  button.disabled = true;
  setStatus('');
  try {
    await login(field('email').value.trim(), password.value);
    await verifySession();
  } catch {
    setStatus('Não foi possível entrar. Confira o e-mail e a senha.');
  } finally {
    button.disabled = false;
    password.value = '';
  }
});

field('recover').addEventListener('click', async () => {
  const email = field('email');
  if (!email.reportValidity()) return;
  const button = field('recover');
  button.disabled = true;
  try {
    await requestPasswordRecovery(email.value.trim());
  } catch {
    // The response must not disclose whether the account exists.
  } finally {
    button.disabled = false;
  }
  setStatus('Se a conta puder ser recuperada, você receberá um link por e-mail.');
});

field('set-password-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!passwordRequest) return;
  const request = passwordRequest;
  const button = field('set-password-submit');
  const password = field('new-password');
  button.disabled = true;
  field('return-login').disabled = true;
  setStatus('');
  try {
    const updatePassword = request.type === 'invite' ? acceptInvite : recoverPassword;
    const account = await updatePassword(request.token, password.value);
    passwordRequest = undefined;
    field('email').value = account.email ?? '';
    try {
      await login(field('email').value, password.value);
    } catch {
      authState(false);
      setStatus('Senha salva. Entre com o e-mail e a nova senha.');
      return;
    }
    await verifySession();
  } catch {
    setStatus('Não foi possível usar o link. Solicite um novo convite ou link de recuperação.');
  } finally {
    button.disabled = false;
    field('return-login').disabled = false;
    password.value = '';
  }
});

field('return-login').addEventListener('click', () => {
  passwordRequest = undefined;
  field('new-password').value = '';
  authState(false);
  setStatus('');
});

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
    await logout();
    field('login-form').reset();
    authState(false);
    setStatus('Sessão do portal encerrada.');
  } catch (error) {
    setStatus(error.message);
  }
});

function readPasswordLink() {
  const emailLink = new URLSearchParams(window.location.hash.slice(1));
  const invites = emailLink.getAll('invite_token');
  const recovery = emailLink.getAll('recovery_token');
  if (!invites.length && !recovery.length) return false;

  window.history.replaceState(null, '', window.location.pathname + window.location.search);
  field('set-password-form').reset();
  const token = invites[0] ?? recovery[0];
  if (invites.length + recovery.length !== 1 || !token || token.length > 4096) {
    passwordRequest = undefined;
    authState(false);
    setStatus('O link de convite ou recuperação é inválido.');
    return true;
  }

  const type = invites.length ? 'invite' : 'recovery';
  passwordRequest = { token, type };
  field('set-password-title').textContent = type === 'invite' ? 'Aceitar convite' : 'Redefinir senha';
  authState(false);
  setStatus('');
  field('new-password').focus();
  return true;
}

window.addEventListener('hashchange', readPasswordLink);
if (!readPasswordLink()) await verifySession();
