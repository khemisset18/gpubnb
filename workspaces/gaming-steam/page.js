import RFB from './core/rfb.js';
import { WindowsNativeGamepadBridge } from './gamepad.js';
import { PacketReader } from './packets.js';
import { filesOffered, offered, openDirect, phoneOffered } from './direct.js';
import { Receiver, offer } from './files.js';
import { ANDROID, Phone, fromSpace } from './phone.js';
import { Movement, Pauses, Silence, SoundLine } from './steady.js';

const element = id => document.getElementById(id);
const status = element('etat');
const KEYS = { Space: 0x20, Escape: 0xff1b, KeyE: 0x65, KeyR: 0x72, ShiftLeft: 0xffe1, ControlLeft: 0xffe3, Tab: 0xff09,
  KeyF: 0x66, KeyC: 0x63, KeyW: 0x77, KeyA: 0x61, KeyS: 0x73, KeyD: 0x64 };

function link(name) {
  const url = new URL('websockify', location.href);
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  url.searchParams.set('token', name);
  return url.href;
}
// Every channel takes the direct link when there is one, the relay of the site otherwise.
let direct = null, relayed = false;
const channel = name => (direct?.usable ? direct.open(name) : new WebSocket(link(name)));
const isOpen = one => one?.readyState === WebSocket.OPEN || one?.readyState === 'open';
const isOver = one => !one || one.readyState === 'closing' || one.readyState === 'closed' || one.readyState > WebSocket.OPEN;
let hiding;
function say(text, seconds) {
  clearTimeout(hiding); status.textContent = text; status.hidden = !text;
  if (seconds) hiding = setTimeout(() => { status.hidden = true; }, seconds * 1000);
}

// Keyboard and desktop mouse go through noVNC. The picture does not: cut into thousands of small pieces, it
// kept the browser too busy to play. noVNC is told to ask for none, and the video below shows it.
RFB.messages.fbUpdateRequest = () => {};
RFB.messages.enableContinuousUpdates = () => {};
let screen, over = false;
// Asked only when something was lost: the site refuses the page of a rental that has ended.
async function finished() {
  if (over) return true;
  try {
    const answer = await fetch('packets.js', { method: 'HEAD', cache: 'no-store', signal: AbortSignal.timeout(4000) });
    if (!over && [401, 403, 409].includes(answer.status)) {
      over = true; gamepad.release(); document.exitPointerLock?.();
      say('Votre location est terminée. Merci d\'avoir utilisé GPUunion !');
    }
  } catch { /* no network: the rental may still be there */ }
  return over;
}
async function retry(text, open) {
  if (over) return;
  say(text);
  // Between two direct links nothing opens: it would silently go through the site.
  if (!await finished()) setTimeout(() => { if (!over && (direct?.usable || relayed)) open(); }, 1000);
}
function connect() {
  screen?._sock?.off?.('close');
  const own = screen = new RFB(element('ecran'), channel('ecran'));
  screen.scaleViewport = true; screen.background = 'transparent';
  screen.addEventListener('connect', () => { screen?.focus(); openMouse(); });
  screen.addEventListener('disconnect', () => {
    gamepad.release();
    if (own !== screen) return;
    retry('Connexion perdue, nouvel essai…', () => { if (own === screen) connect(); });
  });
}

// Picture: VP9 when this browser reads it, else VP8. Both are royalty-free formats.
const colorSpace = { primaries: 'bt709', transfer: 'bt709', matrix: 'smpte170m', fullRange: false };
const format = nine => ({ codec: nine ? 'vp09.00.41.08' : 'vp8', optimizeForLatency: true, colorSpace });
let readsNine = window.VideoDecoder?.isConfigSupported(format(true)).then(answer => answer.supported === true, () => false);
const picture = element('image'), canvas = picture.getContext('2d', { alpha: false, desynchronized: true });
let video, stopVideo = () => {}, frames = 0;
let seen = null; // when the picture last gave a sign: it gives one every second, even when the screen is still
const FROZEN = 6000;
function sendVideo(kind, value) { if (isOpen(video)) video.send(encoder.encode(`${kind} ${value}\n`)); }
function watch() {
  let ready = false, shown = 0, nine = null;
  const decoder = new VideoDecoder({ error: () => { if (nine) readsNine = Promise.resolve(false); video.close(); }, output: frame => {
    if (picture.width !== frame.displayWidth || picture.height !== frame.displayHeight) {
      // The keyboard link learns a new size only when it opens again.
      if (shown) { const old = screen; connect(); old.disconnect(); }
      picture.width = frame.displayWidth; picture.height = frame.displayHeight;
    }
    canvas.drawImage(frame, 0, 0);
    const number = frame.timestamp; frame.close();
    if (!shown) say('');
    shown = number; frames++; sendVideo('a', number);
  } });
  const reader = new PacketReader(packet => {
    const whole = (packet[0] & 1) === 1, number = new DataView(packet.buffer).getUint32(1);
    if (!whole && !ready) return;
    ready = true;
    // The space may change format on a complete picture, when its owner's computer is busy.
    if (whole && decoder.state !== 'closed' && nine !== packet[0] > 1) { nine = packet[0] > 1; decoder.configure(format(nine)); element('mesure').title = `Images reçues par seconde et retard aller-retour. Format ${nine ? 'VP9' : 'VP8'}.`; }
    if (decoder.state === 'configured') decoder.decode(new EncodedVideoChunk({ type: whole ? 'key' : 'delta', timestamp: number, data: packet.subarray(5) }));
  }, 4);
  const socket = video = channel('image'); socket.binaryType = 'arraybuffer';
  socket.onopen = async () => { if (await readsNine && isOpen(socket)) socket.send(encoder.encode('c 9\n')); if (socket === video) applyFlow(); };
  seen = null;
  socket.onmessage = event => { silence.hear(); seen = performance.now(); reader.push(new Uint8Array(event.data)); };
  stopVideo = () => { socket.onclose = null; socket.close(); if (decoder.state !== 'closed') decoder.close(); };
  socket.onclose = event => {
    if (decoder.state !== 'closed') decoder.close();
    if (socket !== video) return;
    if (event.code === SPENT) {
      spent = true; relayed = false; say('Le site gratuit ne peut plus porter l\'image ce mois-ci : la liaison directe est nécessaire.');
      if (agreed()) goDirect(); else choice.hidden = false;
      return;
    }
    retry('Image perdue, nouvel essai…', () => { if (socket === video) watch(); });
  };
}

// Game mouse: relative movement while the pointer is captured.
let mouse;
function openMouse() {
  if (!isOver(mouse)) return;
  if (over) return;
  const own = mouse = channel('souris'); own.binaryType = 'arraybuffer';
  own.onopen = () => own.send(encoder.encode('n 0\n'));
  mouse.onmessage = event => {
    silence.hear();
    for (const line of new TextDecoder().decode(event.data).split('\n')) {
      if (line.startsWith('n ')) document.title = `${line.slice(2)} GPUunion`;
      if (line.startsWith('p ')) delay = Math.round(performance.now() - Number(line.slice(2)));
    }
  };
}
const encoder = new TextEncoder();

// Files the renter asks for in the window of the space: they come here, then go to the computer's own downloads.
let parcels, parcel;
const SITE_BYTES = 20e6; // through the free site, small files only
function openParcels() {
  parcel?.cut(); parcels?.close(); parcels = null;
  if (over || (direct?.usable && !filesOffered())) return; // an older Host would end the whole link
  const own = parcels = channel('fichiers'); own.binaryType = 'arraybuffer';
  parcel = new Receiver({
    answer: text => { if (isOpen(own)) own.send(encoder.encode(text)); }, tell: say,
    most: () => (direct?.usable ? Infinity : SITE_BYTES),
    save: (name, blob) => offer(element('fichiers'), name, blob, () => screen?.focus()),
  });
  own.onopen = () => own.send(encoder.encode('h\n'));
  own.onclose = () => setTimeout(() => { if (own === parcels && (direct?.usable || relayed)) openParcels(); }, 5000);
  own.onmessage = event => { silence.hear(); parcel.push(new Uint8Array(event.data)); };
}
// The renter's phone: on the direct link only, and only while this page is open.
const phoneButton = element('telephone'), phonePanel = element('lien-telephone');
let phone, cable;
const PHONE = { accept: ['Regardez votre téléphone et acceptez le débogage USB.', 0], ready: ['Téléphone connecté. Choisissez-le dans Android Studio, puis lancez votre application.', 10],
  lost: ['Téléphone déconnecté.', 6] };
function endPhone() {
  phone?.close(); phone = null; cable?.close(); cable = null;
  phoneButton.textContent = 'Connecter mon téléphone';
}
function openCable() {
  if (!phone) return;
  cable?.close();
  if (over || !direct?.usable) { cable = null; return; }
  const own = cable = channel('telephone'), using = phone; own.binaryType = 'arraybuffer';
  const reader = fromSpace(using, () => say('Téléphone prêt. Ouvrez Android Studio et terminez son installation : il le trouvera tout seul.', 10));
  own.onopen = () => own.send(encoder.encode('h\n'));
  own.onmessage = event => { silence.hear(); reader.push(new Uint8Array(event.data)); };
  own.onclose = () => setTimeout(() => { if (own === cable && phone) openCable(); }, 3000);
}
function showPhone() { phoneButton.hidden = !(direct?.usable && phoneOffered()); }
phoneButton.addEventListener('click', () => {
  if (phone) { endPhone(); say(PHONE.lost[0], 4); screen?.focus(); }
  else if (!navigator.usb) say('Pour connecter un téléphone, ouvrez cet espace avec Chrome ou Edge sur un ordinateur.', 10);
  else phonePanel.hidden = false;
});
element('fermer-telephone').addEventListener('click', () => { phonePanel.hidden = true; screen?.focus(); });
element('choisir-telephone').addEventListener('click', async () => {
  let device;
  try { device = await navigator.usb.requestDevice({ filters: [ANDROID] }); } catch { return; } // closed, or the phone is not in the list: the steps stay
  const own = phone = new Phone(device, bytes => { if (isOpen(cable)) cable.send(bytes); }, what => {
    if (own !== phone) return;
    say(...PHONE[what]); if (what === 'lost') endPhone();
  });
  try { await own.open(); } catch {
    endPhone(); phonePanel.hidden = true;
    say('Le téléphone est déjà utilisé par un autre programme de cet ordinateur (Android Studio, adb). Fermez-le, débranchez et rebranchez le téléphone.', 12);
    return;
  }
  phonePanel.hidden = true; phoneButton.textContent = 'Déconnecter mon téléphone';
  say('Connexion du téléphone…'); openCable(); screen?.focus();
});
addEventListener('pagehide', endPhone);
function sendMouse(kind, first, second) {
  // On a full link movement may be dropped, never the release of a button: it would stay down.
  const release = kind === 'b' && !second;
  if (!isOpen(mouse) || (mouse.bufferedAmount > 4096 && !release)) return false;
  mouse.send(encoder.encode(`${kind} ${Math.round(first)} ${Math.round(second)}\n`)); return true;
}
const capture = element('capture');
// Raw movement, up to 125 times a second: the usual event waits for the screen, which may show only 40 pictures a second.
const movement = new Movement((x, y) => sendMouse('m', x, y));
capture.addEventListener('onpointerrawupdate' in window ? 'pointerrawupdate' : 'mousemove', event => movement.add(event.movementX, event.movementY));
for (const [name, down] of [['mousedown', 1], ['mouseup', 0]]) capture.addEventListener(name, event => {
  event.preventDefault(); movement.flush(); sendMouse('b', event.button > 2 ? event.button + 5 : event.button + 1, down); // 4 to 7 are the wheel
  screen?.focus(); });
capture.addEventListener('contextmenu', event => event.preventDefault());
capture.addEventListener('wheel', event => { const button = event.deltaY < 0 ? 4 : 5; sendMouse('b', button, 1); sendMouse('b', button, 0); }, { passive: true });
document.addEventListener('pointerlockchange', () => {
  const active = document.pointerLockElement === capture;
  if (!active) { capture.hidden = true; for (const button of [1, 2, 3, 8, 9]) sendMouse('b', button, 0); }
  else say('Souris de jeu activée. Appuyez sur Échap pour la libérer.', 4);
  screen?.focus();
});
element('souris').addEventListener('click', () => { openMouse(); capture.hidden = false; capture.requestPointerLock(); });
element('plein').addEventListener('click', () => { document.documentElement.requestFullscreen(); screen?.focus(); });

// Picture settings, and what the renter really receives.
let delay = null;
const quality = element('qualite');
// The free site carries only a few gigabytes a month: through it, the picture stays light.
const SPENT = 4008; // the site's own answer when its monthly share is used
const RELAY_KBIT = 2500, DIRECT_KBIT = 15000;
function applyFlow() {
  sendVideo('l', direct?.usable ? DIRECT_KBIT : RELAY_KBIT);
  sendVideo('b', quality.value === 'auto' ? 0 : Number(quality.value));
}
quality.addEventListener('change', () => { applyFlow(); screen?.focus(); });
element('taille').addEventListener('change', event => {
  if (isOpen(mouse)) mouse.send(encoder.encode(`r ${event.target.value}\n`));
  screen?.focus();
});
// A screen that does not change is not sent again: few pictures then mean a still screen, not a slow one.
setInterval(() => {
  const connected = isOpen(mouse);
  element('mesure').textContent = `${frames > 4 ? `${Math.round(frames / 2)} images/s` : 'écran immobile'} · ${connected && delay !== null ? `${delay} ms` : '…'}${direct?.usable ? ' · direct' : relayed ? ' · secours' : ''}`;
  frames = 0;
}, 2000);

// After a network cut the browser alone notices only 20 seconds later or more. Here every second asks for an answer.
const silence = new Silence();
function again() {
  if (over) return;
  silence.restart(); say('Connexion coupée, reprise…'); finished();
  if (direct) direct.end(); else if (relayed) move(); // the end of the direct link opens another one
}
setInterval(() => {
  if (over) return;
  if (silence.lost) again();
  else if (isOpen(video) && seen !== null && performance.now() - seen > FROZEN) { say('Image figée, reprise…'); stopVideo(); watch(); }
  else if (isOpen(mouse)) mouse.send(encoder.encode(`p ${Math.round(performance.now())}\n`));
  else if (direct?.usable || relayed) openMouse();
}, 1000);
addEventListener('online', () => { if (silence.heard !== null) again(); });

// Gamepad, as keyboard and mouse.
const gamepad = new WindowsNativeGamepadBridge({
  key: (code, up) => { screen?.sendKey(KEYS[code], code, !up); return true; },
  pointerButton: (button, up) => sendMouse('b', button + 1, up ? 0 : 1),
  mouseRelative: (x, y) => sendMouse('m', x, y),
});
addEventListener('gamepadconnected', () => { openMouse(); say('Manette connectée.', 4); });
addEventListener('blur', () => gamepad.release());
function frame(time) {
  if (document.hasFocus()) gamepad.update(navigator.getGamepads?.() ?? [], time);
  requestAnimationFrame(frame);
}

// Sound: Opus, a royalty-free format.
let audio, soundLost = false;
element('son').addEventListener('click', () => {
  soundLost = false;
  if (audio) { audio.stop(); audio = null; element('son').textContent = 'Activer le son'; return; }
  const context = new AudioContext({ sampleRate: 48000, latencyHint: 'interactive' });
  const line = new SoundLine();
  let stopped = false;
  const decoder = new AudioDecoder({ error: error => console.error('son', error), output: data => {
    const buffer = context.createBuffer(data.numberOfChannels, data.numberOfFrames, data.sampleRate);
    for (let channel = 0; channel < data.numberOfChannels; channel++) data.copyTo(buffer.getChannelData(channel), { planeIndex: channel, format: 'f32-planar' });
    data.close();
    const at = line.place(context.currentTime, buffer.duration);
    if (at === null) return;
    const source = context.createBufferSource(); source.buffer = buffer; source.connect(context.destination); source.start(at);
  } });
  decoder.configure({ codec: 'opus', sampleRate: 48000, numberOfChannels: 2 });
  let time = 0;
  const reader = new PacketReader(packet => {
    if (decoder.state === 'configured') decoder.decode(new EncodedAudioChunk({ type: 'key', timestamp: time, data: packet })); time += 20000; });
  const socket = channel('son'); socket.binaryType = 'arraybuffer';
  socket.onmessage = event => reader.push(new Uint8Array(event.data));
  socket.onclose = () => { if (!stopped) { element('son').click(); soundLost = true; } };
  audio = { stop() { stopped = true; socket.close(); if (decoder.state !== 'closed') decoder.close(); context.close(); } };
  element('son').textContent = 'Couper le son'; screen?.focus();
});

// The direct link is the normal way: the site only introduces the two computers. Its relay is a rescue.
function move() {
  stopVideo(); watch(); mouse?.close(); mouse = null; openParcels(); showPhone(); openCable();
  if (audio) { element('son').click(); element('son').click(); } else if (soundLost) element('son').click();
  silence.restart();
  const old = screen; connect(); old?.disconnect();
}
// The rental starts when the site sees the space answer. Nothing else passes there: one question, once.
let known = false;
function knock() {
  if (known || over || !direct?.usable) return;
  const door = new WebSocket(link('souris'));
  door.onopen = () => door.send(encoder.encode('p 0\n'));
  door.onmessage = () => { known = true; door.close(); };
  door.onclose = () => { if (!known) setTimeout(knock, 3000); };
}
const directly = element('direct'), choice = element('choix');
// Agreed for this rental only: the next one may be with another owner.
const AGREED = 'gpubnb-liaison-directe', RENTAL = location.pathname;
const agreed = () => { try { return localStorage.getItem(AGREED) === RENTAL; } catch { return false; } };
const pauses = new Pauses();
let opening = false, later, spent = false; // spent: the site carries no more picture this month
function rescue() {
  if (over || relayed || spent) return;
  relayed = true; move(); say('Secours par le site, image allégée, en attendant la liaison directe.', 8);
}
async function goDirect() {
  if (opening || over || direct?.usable) return;
  clearTimeout(later); opening = true; directly.disabled = true;
  if (!relayed) say('Ouverture de la liaison directe entre les deux ordinateurs…');
  const relief = setTimeout(rescue, 8000); // the game must not wait: the site carries it meanwhile
  try {
    direct = await openDirect(() => {
      direct = null; relayed = false;
      if (over) return;
      say('Liaison directe coupée, reprise…'); goDirect();
    });
    relayed = false; pauses.worked(); directly.hidden = true;
    say('Liaison directe activée.', 4); move(); knock();
  } catch {
    if (await finished()) return;
    directly.hidden = false; rescue();
    later = setTimeout(goDirect, pauses.next());
  } finally { clearTimeout(relief); opening = false; directly.disabled = false; }
}
directly.addEventListener('click', () => { if (agreed()) goDirect(); else { choice.hidden = false; } screen?.focus(); });
element('accepter').addEventListener('click', () => {
  try { localStorage.setItem(AGREED, RENTAL); } catch { /* asked again next time */ }
  choice.hidden = true; goDirect();
});
element('refuser').addEventListener('click', () => { choice.hidden = true; directly.hidden = false; if (!direct?.usable) rescue(); });

window.espacePret = true; // index.html loads the page again when this never comes
requestAnimationFrame(frame);
if (window.VideoDecoder) {
  const slow = setTimeout(rescue, 8000); // the owner's computer is slow to answer: the site carries the picture meanwhile
  offered().then(yes => { clearTimeout(slow); if (!yes) rescue(); else if (agreed()) goDirect(); else { if (!relayed) say(''); choice.hidden = false; } });
} else say('Ce navigateur ne sait pas lire la vidéo. Utilisez Chrome, Edge ou Firefox à jour.');
