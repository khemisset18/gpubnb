import RFB from './core/rfb.js';
import { WindowsNativeGamepadBridge } from './gamepad.js';
import { PacketReader } from './packets.js';
import { offered, openDirect } from './direct.js';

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
// Every channel takes the direct link when there is one, the GPUbnb relay otherwise.
let direct = null;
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
let screen;
function connect() {
  screen?._sock?.off?.('close');
  const own = screen = new RFB(element('ecran'), channel('ecran'));
  screen.scaleViewport = true; screen.background = 'transparent';
  screen.addEventListener('connect', () => { screen.focus(); openMouse(); });
  screen.addEventListener('disconnect', () => {
    gamepad.release();
    if (own !== screen) return;
    say('Connexion perdue, nouvel essai…'); setTimeout(connect, 2000);
  });
}

// Picture: VP8, a royalty-free format.
const picture = element('image'), canvas = picture.getContext('2d', { alpha: false, desynchronized: true });
let video, stopVideo = () => {}, frames = 0;
function sendVideo(kind, value) { if (isOpen(video)) video.send(encoder.encode(`${kind} ${value}\n`)); }
function watch() {
  let ready = false, shown = 0;
  const decoder = new VideoDecoder({ error: () => video.close(), output: frame => {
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
  decoder.configure({ codec: 'vp8', optimizeForLatency: true,
    colorSpace: { primaries: 'bt709', transfer: 'bt709', matrix: 'smpte170m', fullRange: false } });
  const reader = new PacketReader(packet => {
    const whole = packet[0] === 1, number = new DataView(packet.buffer).getUint32(1);
    if (!whole && !ready) return;
    ready = true;
    if (decoder.state === 'configured') decoder.decode(new EncodedVideoChunk({ type: whole ? 'key' : 'delta', timestamp: number, data: packet.subarray(5) }));
  }, 4);
  const socket = video = channel('image'); socket.binaryType = 'arraybuffer';
  socket.onopen = () => applyFlow();
  socket.onmessage = event => reader.push(new Uint8Array(event.data));
  stopVideo = () => { socket.onclose = null; socket.close(); if (decoder.state !== 'closed') decoder.close(); };
  socket.onclose = () => {
    if (decoder.state !== 'closed') decoder.close();
    if (socket !== video) return;
    say('Image perdue, nouvel essai…'); setTimeout(() => { if (socket === video) watch(); }, 2000);
  };
}

// Game mouse: relative movement while the pointer is captured.
let mouse;
function openMouse() {
  if (!isOver(mouse)) return;
  mouse = channel('souris'); mouse.binaryType = 'arraybuffer';
  mouse.onmessage = event => {
    for (const line of new TextDecoder().decode(event.data).split('\n')) {
      if (line.startsWith('p ')) delay = Math.round(performance.now() - Number(line.slice(2)));
    }
  };
}
const encoder = new TextEncoder();
function sendMouse(kind, first, second) {
  if (!isOpen(mouse) || mouse.bufferedAmount > 4096) return false;
  mouse.send(encoder.encode(`${kind} ${Math.round(first)} ${Math.round(second)}\n`)); return true;
}
const capture = element('capture');
let moveX = 0, moveY = 0;
capture.addEventListener('mousemove', event => { moveX += event.movementX; moveY += event.movementY; });
for (const [name, down] of [['mousedown', 1], ['mouseup', 0]]) capture.addEventListener(name, event => {
  event.preventDefault(); sendMouse('b', event.button + 1, down); screen.focus(); });
capture.addEventListener('contextmenu', event => event.preventDefault());
capture.addEventListener('wheel', event => { const button = event.deltaY < 0 ? 4 : 5; sendMouse('b', button, 1); sendMouse('b', button, 0); }, { passive: true });
document.addEventListener('pointerlockchange', () => {
  const active = document.pointerLockElement === capture;
  if (!active) { capture.hidden = true; for (const button of [1, 2, 3]) sendMouse('b', button, 0); }
  else say('Souris de jeu activée. Appuyez sur Échap pour la libérer.', 4);
  screen.focus();
});
element('souris').addEventListener('click', () => { openMouse(); capture.hidden = false; capture.requestPointerLock(); });
element('plein').addEventListener('click', () => { document.documentElement.requestFullscreen(); screen.focus(); });

// Picture settings, and what the renter really receives.
let delay = null;
const quality = element('qualite');
function applyFlow() { sendVideo('b', quality.value === 'auto' ? 0 : Number(quality.value)); }
quality.addEventListener('change', () => { applyFlow(); screen.focus(); });
element('taille').addEventListener('change', event => {
  if (isOpen(mouse)) mouse.send(encoder.encode(`r ${event.target.value}\n`));
  screen.focus();
});
// A screen that does not change is not sent again: few pictures then mean a still screen, not a slow one.
setInterval(() => {
  const connected = isOpen(mouse);
  element('mesure').textContent = `${frames > 4 ? `${Math.round(frames / 2)} images/s` : 'écran immobile'} · ${connected && delay !== null ? `${delay} ms` : '…'}${direct?.usable ? ' · direct' : ''}`;
  frames = 0;
  if (!connected) { openMouse(); return; }
  mouse.send(encoder.encode(`p ${Math.round(performance.now())}\n`));
}, 2000);

// Gamepad, as keyboard and mouse.
const gamepad = new WindowsNativeGamepadBridge({
  key: (code, up) => { screen.sendKey(KEYS[code], code, !up); return true; },
  pointerButton: (button, up) => sendMouse('b', button + 1, up ? 0 : 1),
  mouseRelative: (x, y) => sendMouse('m', x, y),
});
addEventListener('gamepadconnected', () => { openMouse(); say('Manette connectée.', 4); });
addEventListener('blur', () => gamepad.release());
function frame(time) {
  if (moveX || moveY) { sendMouse('m', moveX, moveY); moveX = 0; moveY = 0; }
  if (document.hasFocus()) gamepad.update(navigator.getGamepads?.() ?? [], time);
  requestAnimationFrame(frame);
}

// Sound: Opus, a royalty-free format.
let audio;
element('son').addEventListener('click', () => {
  if (audio) { audio.stop(); audio = null; element('son').textContent = 'Activer le son'; return; }
  const context = new AudioContext({ sampleRate: 48000, latencyHint: 'interactive' });
  let next = 0, stopped = false;
  const decoder = new AudioDecoder({ error: error => console.error('son', error), output: data => {
    const buffer = context.createBuffer(data.numberOfChannels, data.numberOfFrames, data.sampleRate);
    for (let channel = 0; channel < data.numberOfChannels; channel++) data.copyTo(buffer.getChannelData(channel), { planeIndex: channel, format: 'f32-planar' });
    data.close();
    const now = context.currentTime;
    if (next < now + 0.02 || next > now + 0.4) next = now + 0.08;
    const source = context.createBufferSource(); source.buffer = buffer; source.connect(context.destination); source.start(next);
    next += buffer.duration;
  } });
  decoder.configure({ codec: 'opus', sampleRate: 48000, numberOfChannels: 2 });
  let time = 0;
  const reader = new PacketReader(packet => {
    if (decoder.state === 'configured') decoder.decode(new EncodedAudioChunk({ type: 'key', timestamp: time, data: packet })); time += 20000; });
  const socket = channel('son'); socket.binaryType = 'arraybuffer';
  socket.onmessage = event => reader.push(new Uint8Array(event.data));
  socket.onclose = () => { if (!stopped) element('son').click(); };
  audio = { stop() { stopped = true; socket.close(); decoder.close(); context.close(); } };
  element('son').textContent = 'Couper le son'; screen.focus();
});

// Direct link: moves every channel to it, and back to the relay when it ends.
function move() {
  stopVideo(); watch(); mouse?.close(); mouse = null;
  if (audio) { element('son').click(); element('son').click(); }
  const old = screen; connect(); old.disconnect();
}
const directly = element('direct');
offered().then(yes => { directly.hidden = !yes; });
directly.addEventListener('click', async () => {
  directly.disabled = true; say('Ouverture de la liaison directe…');
  try {
    direct = await openDirect(() => { direct = null; directly.hidden = false; directly.disabled = false; say('Liaison directe terminée, retour au relais GPUbnb.', 6); move(); });
    directly.hidden = true; say('Liaison directe activée.', 4); move();
  } catch { directly.disabled = false; say('Liaison directe impossible ici. Le relais GPUbnb continue.', 6); }
  screen.focus();
});

window.espacePret = true; // index.html loads the page again when this never comes
connect(); requestAnimationFrame(frame);
if (window.VideoDecoder) watch(); else say('Ce navigateur ne sait pas lire la vidéo. Utilisez Chrome, Edge ou Firefox à jour.');
