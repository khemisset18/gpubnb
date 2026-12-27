'use strict';

const base = (window.GPUBNB_API_URL || '').replace(/\/$/, '');
const message = document.querySelector('#freeMessage');
const listing = document.querySelector('#freeListing');
const start = document.querySelector('#freeStart');
const duration = document.querySelector('#freeDuration');
const send = document.querySelector('#freeSend');
const enable = document.querySelector('#freeOn');
const disable = document.querySelector('#freeOff');
const requests = document.querySelector('#freeRows');
const endpoint = '/staging/free-rental-requests';
const listingEndpoint = value => `/staging/free-rental-listings/${encodeURIComponent(value)}`;
let busy = false;
let ready = false;
listing.value = new URLSearchParams(location.search).get('listing') || '';

async function call(path, method = 'GET', data) {
  const request = data === undefined ? { method } : { method, headers: { 'content-type':'application/json' }, body: JSON.stringify(data) };
  const response = await fetch(base + path, { ...request, credentials:'include', cache:'no-store' });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const details = {
      free_compute_runtime_not_qualified:'Le matériel, le pilote ou l’image Compute n’est pas qualifié. Aucune réservation créée.',
      time_slot_unavailable:'Le GPU est déjà réservé sur ce créneau.',
      request_not_pending:'Cette demande a déjà été traitée.',
      request_expired:'Ce créneau ne peut plus être accepté. Crée une autre demande.',
      free_rental_disabled:'Le propriétaire n’accepte pas les demandes gratuites sur cette annonce.',
      invalid_free_rental_request:'Choisis un début valide et une durée entière entre 5 et 1 600 minutes.',
      listing_unavailable:'Cette annonce n’est plus disponible.',
    };
    throw new Error(details[body.error] || (response.status === 401 ? 'Connectez-vous à GPUbnb.' : 'Le serveur n’a pas accepté la demande.'));
  }
  return response.json();
}
function render(result) {
  requests.replaceChildren(...result.requests.map(req => {
    const row = document.createElement('article');
    const info = document.createElement('p');
    info.textContent = `${req.durationMinutes} min à 0 SOL · ${new Date(req.startsAt).toLocaleString('fr-FR')} · ${req.status}`;
    row.append(info);
    if (req.status === 'PENDING' && req.role === 'owner') {
      for (const [decision,label] of [['ACCEPT','Accepter'],['REFUSE','Refuser']]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label;
        button.disabled = decision === 'ACCEPT' && !result.acceptanceAvailable;
        button.addEventListener('click', () => void run(async() => {
          await call(`${endpoint}/${encodeURIComponent(req.id)}/decision`,'POST',{decision});
        }, 'Décision enregistrée.'));
        row.append(button);
      }
    }
    return row;
  }));
  message.textContent = result.acceptanceAvailable
    ? 'Seul le propriétaire peut accepter une réservation.'
    : 'Les demandes sont enregistrées, mais la réservation réelle est désactivée tant que Compute n’est pas qualifié.';
}
function controls() {
  for (const button of [send, enable, disable]) button.disabled = busy || !ready;
}
async function run(action, successMessage) {
  if (busy) return;
  busy = true;
  controls();
  try {
    await action();
    const result = await call(endpoint);
    ready = true;
    render(result);
    if (successMessage) message.textContent = `${successMessage} ${message.textContent}`;
  } catch (error) {
    message.textContent = error.message;
  } finally { busy = false; controls(); }
}

document.querySelector('#freeRequest').addEventListener('submit', event => {
  event.preventDefault();
  void run(async()=>{
    await call(`${listingEndpoint(listing.value.trim())}/requests`,'POST',
      {startsAt:new Date(start.value).toISOString(),durationMinutes:Number(duration.value)});
  }, 'Demande envoyée.');
});
for (const [button,enabled] of [[enable,true],[disable,false]]) button.addEventListener('click', () => {
  if (!listing.value.trim()) { message.textContent = 'Saisissez une annonce.'; return; }
  void run(async()=>{ await call(`${listingEndpoint(listing.value.trim())}/opt-in`,'PUT',{enabled}); }, 'Préférence enregistrée.');
});
void run(async()=>{});
