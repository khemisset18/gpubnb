'use strict';

const base = (window.GPUBNB_API_URL || '').replace(/\/$/, '');
const gateway = (window.GPUBNB_GATEWAY_URL || base).replace(/\/$/, '');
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

const ALPHABET = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
function encode58(bytes) {
  let value = 0n, out = '';
  for (const byte of bytes) value = value * 256n + BigInt(byte);
  while (value) { out = ALPHABET[Number(value % 58n)] + out; value /= 58n; }
  for (const byte of bytes) { if (byte) break; out = '1' + out; }
  return out;
}
// Signs a sign-in text only: no transaction, no amount, nothing to pay.
async function signInWithSolana() {
  const provider = window.phantom?.solana || window.solana || window.trustwallet?.solana;
  if (!provider?.signMessage) {
    throw new Error('Aucun portefeuille Solana trouvé dans ce navigateur. Installez Phantom, ou utilisez l’autre connexion.');
  }
  try {
    await provider.connect();
    const wallet = provider.publicKey.toString();
    const nonce = await call('/auth/nonce', 'POST', { wallet });
    const signed = await provider.signMessage(new TextEncoder().encode(nonce.message), 'utf8');
    await call('/auth/verify', 'POST', { wallet, message:nonce.message, signature:encode58(signed.signature || signed) });
  } catch (error) {
    if (error.status === 429) throw new Error('Trop d’essais de connexion. Attendez 15 minutes, puis recommencez.');
    if (error.status) throw new Error('Le serveur n’a pas accepté la connexion Solana. Recommencez.');
    throw new Error('Connexion annulée dans le portefeuille. Recommencez et acceptez les deux fenêtres.');
  }
}

const errors = {
  free_compute_runtime_not_qualified:'Ce GPU, son pilote ou l’image Compute n’est pas qualifié. Aucune réservation créée.',
  time_slot_unavailable:'La carte est déjà louée, ou pas encore libérée. Réessayez dans une minute.',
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
const spaceLabel = { developer:'Code (programmer)', ai:'Intelligence artificielle', data:'Données (calculs, graphiques)',
  video:'Vidéo (montage)', audio:'Audio (son, musique)', 'security-lab':'Sécurité (étudier des fichiers)', gaming:'Jeux',
  'cloud-desktop':'Bureau (Internet, textes, tableaux)', creator:'Création (images, 3D, vidéo, son)',
  mobile:'Mobile (applications Android) — pas encore testé en conditions réelles', cad:'Plans 3D (dessin, impression 3D)', compute:'Calcul simple' };
const spaceNote = {
  developer:'VSCodium, DBeaver, Firefox et un terminal avec Git, Python et C, pour écrire vos programmes. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  ai:'Jan, KoboldCpp, JupyterLab et VSCodium, pour discuter avec une IA qui calcule sur la carte graphique. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  data:'JupyterLab, LibreOffice, DBeaver et VSCodium, pour analyser des données et dessiner des graphiques. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  video:'Kdenlive, Shotcut, OpenShot, LosslessCut, Audacity, GIMP et Firefox pour monter vos vidéos. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  audio:'Audacity, MuseScore, Hydrogen, Sonic Visualiser et Firefox pour le son et la musique. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  'security-lab':'Ghidra, Cutter, ImHex et CyberChef, pour étudier des fichiers et des programmes que vous apportez. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  gaming:'Un bureau de jeu avec la carte graphique et un jeu libre. Vous pouvez y installer Steam vous-même, avec votre compte et vos jeux (moins de 5 Go par jeu).',
  'cloud-desktop':'Un bureau avec Firefox, LibreOffice, OnlyOffice, Thunderbird, Draw.io et GIMP. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  creator:'Blender, Krita, GIMP, FreeCAD, Audacity, Shotcut, Kdenlive et Firefox, avec la carte graphique pour la 3D. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  mobile:'Android Studio et VSCodium, pour créer des applications Android. Sans émulateur de téléphone. Cet espace n’a pas encore été testé en conditions réelles, surtout la connexion de votre téléphone : il peut y avoir des problèmes. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  cad:'FreeCAD, UltiMaker Cura et Blender, pour dessiner des pièces et préparer une impression 3D. Chaque logiciel s’installe d’un clic depuis le site de son éditeur.',
  compute:'Un calcul de vérification sur la carte graphique, sans programme à écrire.',
};
const opensEditor = space => Boolean(space) && space !== 'compute';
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
  row.append(node('p', spaceLabel[req.space] || req.space));
  if (req.role === 'owner') row.append(node('p', req.renterLabel ? `Demandé par « ${req.renterLabel} » (compte ${req.renterName}). Ce nom est écrit par la personne : en cas de doute, demandez-lui.` : `Demandé par ${req.renterName}`));
  if (req.role === 'owner' && opensEditor(req.space) && req.status === 'PENDING') {
    row.append(node('p', 'Cette personne utilisera votre connexion Internet pour télécharger, naviguer ou jouer. N’acceptez que quelqu’un en qui vous avez confiance.'));
  }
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
  if (live && req.role === 'renter' && opensEditor(req.space)) {
    if (req.session.status !== 'PREPARING') row.append(button('Ouvrir mon espace', () => openEditor(req), 'Ouverture de votre espace…'));
  } else if (live && req.role === 'renter') {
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
    ? 'Ouverte : toute personne connectée peut vous envoyer une demande. Vous voyez son nom et vous l’acceptez la première fois, pour chaque espace. Ensuite, ses locations du même espace jusqu’à 60 minutes démarrent sans vous demander. Ses programmes tournent dans un espace isolé de votre ordinateur.' : 'Fermée : personne ne peut louer votre carte gratuitement.'));
  const enabled = !listing.freeRentalEnabled;
  row.append(button(enabled ? 'Ouvrir à la location gratuite' : 'Fermer la location gratuite',
    () => call(`${listingEndpoint(listing.id)}/opt-in`, 'PUT', { enabled }), 'Préférence enregistrée.', enabled));
  return row;
}
const sessionUrl = id => `compute-batch.html?id=${encodeURIComponent(id)}`;
// The server hands out a single-use opening link, and only once the editor answers.
async function openEditor(req) {
  const { openPath } = await call(`/bookings/${encodeURIComponent(req.bookingId)}/workspace/access`, 'POST', {});
  if (typeof openPath !== 'string' || !/^\/[^/\\]/.test(openPath)) throw new Error('Le lien d’ouverture reçu n’est pas valable.');
  stopped = true;
  location.assign(gateway + openPath);
}
function openWhenReady(requests) {
  for (const req of requests) {
    if (req.role !== 'renter') continue;
    const status = req.session?.status;
    if (status === 'READY' && opensEditor(req.space) && awaited.has(req.id)) {
      // Opening links are rate limited: ask for one only when the editor answers. Until
      // then the request stays awaited and the next refresh looks again.
      call(`/bookings/${encodeURIComponent(req.bookingId)}/workspace`)
        .then(space => space.canOpen && awaited.delete(req.id) && openEditor(req)).catch(() => {});
      return;
    }
    if (status === 'READY' && awaited.delete(req.id)) {
      stopped = true;
      location.assign(sessionUrl(req.session.id));
      return;
    }
    if (req.status === 'PENDING' || status === 'PREPARING') awaited.add(req.id);
  }
}
let shownSpaces = '';
function explainSpace() {
  const space = find('freeSpace').value;
  find('freeSpaceNote').textContent = spaceNote[space] + ' La première fois, le propriétaire doit vous accepter.' + (opensEditor(space)
    ? ' L’espace s’ouvre dans votre navigateur en une minute environ, avec Internet, mais sans accès au réseau du propriétaire. Enregistrez votre travail chez vous : tout est effacé à la fin.' : '');
}
function render(result) {
  const own = result.listings.some(listing => listing.id === listingId);
  find('freeRequestSection').hidden = !listingId || own;
  find('freeOwnerSection').hidden = !result.listings.length;
  find('freeListings').replaceChildren(...result.listings.map(listingRow));
  find('freeRows').replaceChildren(...(result.requests.length
    ? result.requests.map(req => requestRow(req, result.acceptanceAvailable)) : [node('p', 'Aucune demande.')]));
  const spaces = Object.keys(spaceLabel).filter(space => (result.spaces || ['compute']).includes(space));
  if (spaces.join() !== shownSpaces) {
    shownSpaces = spaces.join();
    find('freeSpace').replaceChildren(...spaces.map(space => Object.assign(node('option', spaceLabel[space]), { value:space })),
      Object.assign(node('option', 'Machine virtuelle GPU — en création'), { value:'', disabled:true }));
    find('freeSpace').value = spaces[0];
    explainSpace();
  }
  send.disabled = busy;
  openWhenReady(result.requests);
}
function problem(error) {
  if (error.status === 401) {
    stopped = true;
    message.textContent = 'Connectez-vous pour louer la carte gratuitement. Un compte Google suffit : pas besoin de portefeuille. ';
    const link = node('a', 'Se connecter avec Google ou e-mail', 'button button-primary');
    link.href = 'auth.html?next=' + encodeURIComponent('free-rental.html' + (listingId ? `?listing=${listingId}` : ''));
    const wallet = node('button', 'Se connecter avec Solana (facultatif)', 'button button-secondary');
    wallet.type = 'button';
    wallet.addEventListener('click', async () => {
      wallet.disabled = true;
      try {
        await signInWithSolana();
        stopped = false;
        await run();
      } catch (failed) {
        wallet.disabled = false;
        detail.textContent = failed.message;
      }
    });
    const detail = node('p', '');
    message.append(link, wallet, detail);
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

find('freeSpace').addEventListener('change', explainSpace);
find('freeRequest').addEventListener('submit', event => {
  event.preventDefault();
  const start = find('freeStart').value;
  void run(() => call(`${listingEndpoint(listingId)}/requests`, 'POST', {
    durationMinutes:Number(find('freeDuration').value), space:find('freeSpace').value, name:find('freeName').value.trim(),
    ...(start ? { startsAt:new Date(start).toISOString() } : {}),
  }), 'Demande envoyée. Gardez cette page ouverte : après l’accord du propriétaire, votre espace s’ouvrira tout seul (environ une minute).');
});
// Both sides wait on each other; the page follows without a manual reload.
setInterval(() => { if (!busy && !stopped && !document.hidden) refresh().catch(() => {}); }, 5000);
void run();
