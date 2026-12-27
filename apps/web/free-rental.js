'use strict';

const base = (window.GPUBNB_API_URL || '').replace(/\/$/, '');
const find = id => document.querySelector('#' + id);
const message = find('freeMessage');
const send = find('freeSend');
const listingId = new URLSearchParams(location.search).get('listing') || '';
const endpoint = '/staging/free-rental-requests';
const listingEndpoint = value => `/staging/free-rental-listings/${encodeURIComponent(value)}`;
let busy = false;
let stopped = false;
// Requests this page has seen waiting: only those open by themselves once ready.
const awaited = new Set();

const errors = {
  free_compute_runtime_not_qualified:'Ce GPU, son pilote ou l’image Compute n’est pas qualifié. Aucune réservation créée.',
  time_slot_unavailable:'Le GPU est déjà réservé sur ce créneau.',
  request_not_pending:'Cette demande a déjà été traitée.',
  request_expired:'Cette demande a expiré. Le locataire doit en créer une autre.',
  free_rental_disabled:'Le propriétaire n’accepte pas les demandes gratuites sur cette annonce.',
  self_rental:'Vous ne pouvez pas louer votre propre carte. Connectez-vous avec un autre compte.',
  invalid_time:'Choisissez une heure de début dans le futur.',
  invalid_free_rental_request:'Choisissez une durée entière entre 5 et 1 600 minutes.',
  listing_unavailable:'Cette annonce n’est plus disponible, ou son ordinateur est hors ligne.',
  renter_not_eligible:'Activez le rôle locataire dans votre compte.',
};
const statusLabel = {
  PENDING:'En attente du propriétaire', ACCEPTED:'Acceptée', REFUSED:'Refusée',
};
const sessionLabel = {
  PREPARING:'Le GPU se prépare (environ une minute).', READY:'Le GPU est prêt.', RUNNING:'Session en cours.',
  STOP_REQUESTED:'Arrêt et nettoyage en cours.', STOPPING:'Arrêt et nettoyage en cours.',
  COMPLETED:'Session terminée, GPU libéré.', QUARANTINED:'Nettoyage non confirmé : machine à vérifier.',
};

async function call(path, method = 'GET', data) {
  const options = data === undefined ? { method }
    : { method, headers:{ 'content-type':'application/json' }, body:JSON.stringify(data) };
  const response = await fetch(base + path, { ...options, credentials:'include', cache:'no-store' });
  if (response.ok) return response.json();
  const body = await response.json().catch(() => ({}));
  const known = errors[body.error];
  throw Object.assign(new Error(known || `Le serveur n’a pas accepté la demande (HTTP ${response.status}).`),
    { status:response.status, known:Boolean(known) });
}
function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}
function button(label, action, done, primary = true) {
  const item = node('button', label, `button ${primary ? 'button-primary' : 'button-secondary'}`);
  item.type = 'button';
  item.disabled = busy;
  item.addEventListener('click', () => void run(action, done));
  return item;
}

function requestRow(req, acceptanceAvailable) {
  const row = node('article', undefined, 'card');
  const expired = req.status === 'PENDING' && Date.parse(req.expiresAt) <= Date.now();
  row.append(node('h3', `${req.durationMinutes} min · 0 SOL · ${req.listingTitle}`));
  if (req.role === 'owner') row.append(node('p', `Demandé par ${req.renterName}`));
  row.append(node('p', expired ? 'Expirée' : statusLabel[req.status] || req.status));
  if (req.status === 'PENDING' && !req.startsOnAcceptance) {
    row.append(node('p', `Début : ${new Date(req.startsAt).toLocaleString('fr-FR')}`));
  }
  if (req.session) row.append(node('p', sessionLabel[req.session.status] || req.session.status));
  if (req.status === 'PENDING' && !expired && req.role === 'owner') {
    const decide = decision => () => call(`${endpoint}/${encodeURIComponent(req.id)}/decision`, 'POST', { decision });
    const accept = button('Accepter', decide('ACCEPT'), 'Demande acceptée : le GPU se prépare.');
    accept.disabled = busy || !acceptanceAvailable;
    row.append(accept, button('Refuser', decide('REFUSE'), 'Demande refusée.', false));
  }
  const live = req.session && ['PREPARING','READY','RUNNING'].includes(req.session.status);
  if (live && req.role === 'renter') {
    const open = node('a', 'Ouvrir mon espace', 'button button-primary');
    open.href = sessionUrl(req.session.id);
    row.append(open);
  }
  if (live) {
    row.append(button('Arrêter la session', () => call(`/workspace-sessions/${encodeURIComponent(req.session.id)}/stop`, 'POST', {}),
      'Arrêt demandé.', false));
  }
  return row;
}
function listingRow(listing) {
  const row = node('article', undefined, 'card');
  row.append(node('h3', listing.title), node('p', listing.freeRentalEnabled
    ? 'Les demandes gratuites sont ouvertes.' : 'Les demandes gratuites sont fermées.'));
  const enabled = !listing.freeRentalEnabled;
  row.append(button(enabled ? 'Ouvrir aux demandes gratuites' : 'Fermer les demandes gratuites',
    () => call(`${listingEndpoint(listing.id)}/opt-in`, 'PUT', { enabled }), 'Préférence enregistrée.', enabled));
  return row;
}
const sessionUrl = id => `compute-batch.html?id=${encodeURIComponent(id)}`;
function openWhenReady(requests) {
  for (const req of requests) {
    if (req.role !== 'renter') continue;
    const status = req.session?.status;
    if (status === 'READY' && awaited.delete(req.id)) {
      stopped = true;
      location.assign(sessionUrl(req.session.id));
      return;
    }
    if (req.status === 'PENDING' || status === 'PREPARING') awaited.add(req.id);
  }
}
function render(result) {
  const own = result.listings.some(listing => listing.id === listingId);
  find('freeRequestSection').hidden = !listingId || own;
  find('freeOwnerSection').hidden = !result.listings.length;
  find('freeListings').replaceChildren(...result.listings.map(listingRow));
  find('freeRows').replaceChildren(...(result.requests.length
    ? result.requests.map(req => requestRow(req, result.acceptanceAvailable)) : [node('p', 'Aucune demande.')]));
  send.disabled = busy;
  openWhenReady(result.requests);
}
function problem(error) {
  if (error.status === 401) {
    stopped = true;
    message.textContent = 'Connectez-vous pour demander ou accepter une location gratuite. ';
    const link = node('a', 'Se connecter');
    link.href = 'auth.html?next=' + encodeURIComponent('free-rental.html' + (listingId ? `?listing=${listingId}` : ''));
    message.append(link);
  } else if (error.status === 404 && !error.known) {
    stopped = true;
    message.textContent = 'La location gratuite n’est pas ouverte sur ce serveur.';
  } else message.textContent = error.message;
}
async function refresh() { render(await call(endpoint)); }
async function run(action, done) {
  if (busy) return;
  busy = true;
  send.disabled = true;
  try {
    if (action) await action();
    busy = false;
    await refresh();
    message.textContent = done || 'Compte connecté.';
  } catch (error) {
    busy = false;
    problem(error);
    if (!stopped) await refresh().catch(() => {});
  }
}

find('freeRequest').addEventListener('submit', event => {
  event.preventDefault();
  const start = find('freeStart').value;
  void run(() => call(`${listingEndpoint(listingId)}/requests`, 'POST', {
    durationMinutes:Number(find('freeDuration').value),
    ...(start ? { startsAt:new Date(start).toISOString() } : {}),
  }), 'Demande envoyée. Gardez cette page ouverte : votre espace s’ouvrira tout seul quand il sera prêt.');
});
// Both sides wait on each other; the page follows without a manual reload.
setInterval(() => { if (!busy && !stopped && !document.hidden) refresh().catch(() => {}); }, 5000);
void run();
