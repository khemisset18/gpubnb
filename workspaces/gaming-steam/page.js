import RFB from './core/rfb.js';
import { WindowsNativeGamepadBridge } from './gamepad.js';
import { OggOpusReader } from './ogg-opus.js';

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
let hiding;
function say(text, seconds) {
  clearTimeout(hiding); status.textContent = text; status.hidden = !text;
  if (seconds) hiding = setTimeout(() => { status.hidden = true; }, seconds * 1000);
}

// Screen and keyboard.
let screen;
function connect() {
  screen = new RFB(element('ecran'), link('ecran'));
  screen.scaleViewport = true; screen.qualityLevel = 5; screen.compressionLevel = 2;
  screen.addEventListener('connect', () => { say(''); screen.focus(); });
  screen.addEventListener('disconnect', () => { gamepad.release(); say('Connexion perdue, nouvel essai…'); setTimeout(connect, 2000); });
}

// Game mouse: relative movement while the pointer is captured.
let mouse;
function openMouse() {
  if (mouse && mouse.readyState <= WebSocket.OPEN) return;
  mouse = new WebSocket(link('souris')); mouse.binaryType = 'arraybuffer';
}
const encoder = new TextEncoder();
function sendMouse(kind, first, second) {
  if (mouse?.readyState !== WebSocket.OPEN || mouse.bufferedAmount > 4096) return false;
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
  const reader = new OggOpusReader(packet => {
    if (decoder.state === 'configured') decoder.decode(new EncodedAudioChunk({ type: 'key', timestamp: time, data: packet })); time += 20000; });
  const socket = new WebSocket(link('son')); socket.binaryType = 'arraybuffer';
  socket.onmessage = event => reader.push(new Uint8Array(event.data));
  socket.onclose = () => { if (!stopped) element('son').click(); };
  audio = { stop() { stopped = true; socket.close(); decoder.close(); context.close(); } };
  element('son').textContent = 'Couper le son'; screen.focus();
});

connect(); requestAnimationFrame(frame);
