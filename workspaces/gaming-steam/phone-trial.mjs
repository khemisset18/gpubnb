// Trial: node phone-trial.mjs <port of a Mobile space>. A false phone is lent to the real Android tools of the space.
import { Phone, fromSpace } from './phone.js';
import { FakePhone } from './fake-phone.mjs';

const device = new FakePhone(), socket = new WebSocket(`ws://127.0.0.1:${process.argv[2]}/websockify?token=telephone`);
socket.binaryType = 'arraybuffer';
const phone = new Phone(device, bytes => socket.send(bytes), what => console.log('page:', what));
await phone.open();
const reader = fromSpace(phone, () => console.log('page: no tools yet'));
socket.onopen = () => socket.send(new TextEncoder().encode('h\n'));
socket.onmessage = event => reader.push(new Uint8Array(event.data));
setInterval(() => { if (device.weight !== device.shown) { device.shown = device.weight; console.log('phone: received', device.weight, 'bytes', device.hash.copy().digest('hex')); } }, 1000);
setTimeout(() => process.exit(), Number(process.argv[3] ?? 50) * 1000);
