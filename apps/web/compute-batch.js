'use strict';

const base = (window.GPUBNB_API_URL || '').replace(/\/$/, '');
const sessionId = new URLSearchParams(location.search).get('id');
const notice = document.querySelector('#computeNotice');
const run = document.querySelector('#computeRun');
const stop = document.querySelector('#computeStop');
const activate = document.querySelector('#computeActivate');
const jobs = document.querySelector('#computeJobs');
let updating = false;
let sending = false;
let session = null;
let poll = null;
const terminal = new Set(['COMPLETED','FAILED','CANCELLED','TIMED_OUT','QUARANTINED']);

function parseVector(input) {
  const values = input.split(',').map(part => part.trim());
  if (!values.length || values.length > 4096 || values.some(part => !/^-?\d{1,7}$/.test(part)
    || Math.abs(Number(part)) > 1000000)) throw new Error('Entrez de 1 à 4 096 entiers compris entre -1 000 000 et 1 000 000.');
  return values.map(Number);
}

async function request(path, data) {
  const opts = data === undefined ? {} : { method: 'POST', headers: { 'content-type':'application/json' }, body: JSON.stringify(data) };
  const response = await fetch(base + path, { ...opts, credentials:'include', cache:'no-store' });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(({401:'Connectez-vous à GPUbnb.',404:'Session Compute introuvable.',409:'Session indisponible ou traitement déjà en cours.'})[response.status]
      || `Demande impossible (${body.error || response.status}).`);
  }
  return response.json();
}

function element(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}

function render(header) {
  session = header.session;
  const seconds = Math.max(0, Math.ceil((Date.parse(session.expiresAt) - Date.now()) / 1000));
  const pending = header.jobs.some(job => !terminal.has(job.status) && job.status !== 'REJECTED');
  activate.disabled = sending || session.status !== 'READY';
  run.disabled = sending || pending || session.status !== 'RUNNING' || seconds < 40;
  stop.disabled = sending || terminal.has(session.status) || ['STOPPING','STOP_REQUESTED'].includes(session.status);
  notice.textContent = session.status === 'RUNNING'
    ? `Session active · ${Math.floor(seconds / 60)} min ${seconds % 60} s restantes.`
    : `État de la session : ${session.status}.`;
  jobs.replaceChildren(...header.jobs.map(job => {
    const item = element('article', '');
    item.append(element('h3', `Traitement : ${job.status}`));
    const metrics = job.result?.metrics;
    if (job.status === 'COMPLETED' && metrics?.containerCleaned === true && metrics?.gpuQuiescent === true) {
      item.append(element('p', `${metrics.elements} résultats · ${metrics.gpuMemoryBytes} octets de buffers GPU.`),
        element('pre', metrics.valuesJson));
    }
    if (job.errorCode) item.append(element('p', job.errorCode));
    if (job.logs?.length) item.append(element('pre', job.logs.map(log => `${log.level} : ${log.message}`).join('\n')));
    return item;
  }));
  if (terminal.has(session.status) && poll) clearInterval(poll);
}

const path = sessionId ? `/workspace-sessions/${encodeURIComponent(sessionId)}` : null;
async function refresh() {
  if (!path || updating) return;
  updating = true;
  try {
    render(await request(`${path}/compute-batches`));
  } catch (error) {
    run.disabled = true;
    activate.disabled = true;
    if (!session) stop.disabled = true;
    notice.textContent = error.message;
  } finally { updating = false; }
}

document.querySelector('#computeForm').addEventListener('submit',async event => {
  event.preventDefault();
  if (sending || run.disabled || !path) return;
  try {
    const a = parseVector(document.querySelector('#computeA').value);
    const b = parseVector(document.querySelector('#computeB').value);
    if (a.length !== b.length) throw new Error('Les deux vecteurs doivent avoir la même longueur.');
    sending = true;
    run.disabled = true;
    await request(`${path}/compute-batches`, { operation:'vector-add-i32', a, b });
    sending = false;
    await refresh();
  } catch (error) {
    sending = false;
    notice.textContent = error.message;
    // Leave the button disabled after a network error until the authoritative refresh.
  }
});

activate.addEventListener('click',async () => {
  if (sending || activate.disabled || !path) return;
  sending = true;
  activate.disabled = true;
  try {
    await request(`${path}/compute-activate`, {});
    sending = false;
    await refresh();
  } catch (error) {
    sending = false;
    notice.textContent = error.message;
  }
});

stop.addEventListener('click',async () => {
  if (sending || stop.disabled || !path || !confirm('Arrêter cette session Compute ?')) return;
  sending = true;
  stop.disabled = true;
  run.disabled = true;
  try {
    await request(`${path}/stop`, {});
    sending = false;
    await refresh();
  } catch (error) {
    sending = false;
    notice.textContent = error.message;
  }
});

if (path) {
  poll = setInterval(refresh, 3000);
  void refresh();
} else notice.textContent = 'Aucune session Compute sélectionnée.';
