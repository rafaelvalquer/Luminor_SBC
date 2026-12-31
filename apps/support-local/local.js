const form = document.getElementById('form');
const input = document.getElementById('challenge');
const identity = document.getElementById('identity');
const generate = document.getElementById('generate');
const result = document.getElementById('result');
const proof = document.getElementById('proof');
const copy = document.getElementById('copy');
const status = document.getElementById('status');
const pattern = /^LSC1\.([0-9a-f]{64})\.[0-9]{1,15}\.([A-Za-z0-9_-]{43})$/;

input.addEventListener('input', () => {
  result.hidden = true;
  proof.value = '';
  status.textContent = '';
  const parts = pattern.exec(input.value.trim());
  identity.hidden = !parts;
  if (parts) {
    let reference = 0;
    for (const char of parts[2]) reference = (reference * 33 + char.charCodeAt(0)) % 1000000;
    identity.textContent = 'Referência ' + String(reference).padStart(6, '0') + ' · ' + parts[1];
  }
});

form.addEventListener('submit', async event => {
  event.preventDefault();
  const challenge = input.value.trim();
  result.hidden = true;
  proof.value = '';
  generate.disabled = true;
  input.readOnly = true;
  status.textContent = 'Confirme o equipamento e a credencial no diálogo do Windows.';
  try {
    const reply = await fetch('/api/response', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Luminor-Local': '1' },
      body: JSON.stringify({ challenge }),
      redirect: 'error',
    });
    const data = await reply.json();
    if (!reply.ok) throw new Error(data.error);
    proof.value = data.response;
    result.hidden = false;
    status.textContent = 'Cole a resposta na mesma sessão SSH.';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    generate.disabled = false;
    input.readOnly = false;
  }
});

copy.addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(proof.value);
    status.textContent = 'Contrachave copiada. Cole na sessão SSH.';
  } catch {
    proof.select();
    status.textContent = 'Selecione e copie a contrachave.';
  }
});
