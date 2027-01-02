// The renter's own Android phone, plugged into their computer, lent to the programs of the Mobile space.
// Android speaks the same language on a cable and on a network: this page only carries the messages, and reads
// nothing but their first 24 bytes (what it is, and how long). The phone itself asks the renter to accept.
import { PacketReader } from './packets.js';

export const ANDROID = { classCode: 0xff, subclassCode: 0x42, protocolCode: 1 };
const HEAD = 24, MOST = 16 * 1024 * 1024, PIECE = 16 * 1024;
export const CONNECTED = 0x4e584e43, AUTHORISE = 0x48545541; // "CNXN" and "AUTH"

// What the message is and how many bytes follow; null when these are not the first bytes of a message.
export function head(bytes) {
  if (bytes.length !== HEAD) return null;
  const view = new DataView(bytes.buffer, bytes.byteOffset, HEAD), kind = view.getUint32(0, true), size = view.getUint32(12, true);
  return (kind ^ view.getUint32(20, true)) >>> 0 === 0xffffffff && size <= MOST ? { kind, size } : null;
}

function socketOf(device) {
  for (const configuration of device.configurations) for (const one of configuration.interfaces) for (const way of one.alternates) {
    if (way.interfaceClass !== ANDROID.classCode || way.interfaceSubclass !== ANDROID.subclassCode || way.interfaceProtocol !== ANDROID.protocolCode) continue;
    const bulk = side => way.endpoints.find(end => end.type === 'bulk' && end.direction === side);
    if (bulk('in') && bulk('out')) return { configuration: configuration.configurationValue, number: one.interfaceNumber, way: way.alternateSetting, into: bulk('in').endpointNumber, out: bulk('out') };
  }
  return null;
}

// send: bytes for the space. tell: 'accept' (the phone is asking), 'ready', 'lost' (unplugged or refused).
export class Phone {
  constructor(device, send, tell) { Object.assign(this, { device, send, tell, over: false, reading: false, held: new Uint8Array(0), last: Promise.resolve() }); }

  async open() {
    const place = this.place = socketOf(this.device);
    if (!place) throw new Error('not android');
    await this.device.open();
    try {
      if (this.device.configuration?.configurationValue !== place.configuration) await this.device.selectConfiguration(place.configuration);
      await this.device.claimInterface(place.number);
      if (place.way) await this.device.selectAlternateInterface(place.number, place.way);
    } catch (error) { await this.device.close().catch(() => {}); throw error; }
  }

  // The space starts a new conversation: half a message of the one before must not be glued to it.
  restart() { this.held = new Uint8Array(0); }

  push(bytes) {
    const all = new Uint8Array(this.held.length + bytes.length);
    all.set(this.held); all.set(bytes, this.held.length);
    let at = 0;
    while (all.length - at >= HEAD) {
      const about = head(all.subarray(at, at + HEAD));
      if (!about) { this.lose(); return; }
      if (all.length - at < HEAD + about.size) break;
      this.give(all.slice(at, at + HEAD), all.slice(at + HEAD, at + HEAD + about.size));
      at += HEAD + about.size;
    }
    this.held = all.slice(at);
  }

  give(first, rest) {
    const { out } = this.place;
    this.last = this.last.then(async () => {
      if (this.over) return;
      await this.device.transferOut(out.endpointNumber, first);
      if (!rest.length) return;
      await this.device.transferOut(out.endpointNumber, rest);
      // A piece that fills its last parcel exactly has no end that the phone can see: an empty one says it.
      if (rest.length % out.packetSize === 0) await this.device.transferOut(out.endpointNumber, new Uint8Array(0));
    }).catch(() => this.lose());
    if (!this.reading) { this.reading = true; this.read(); }
  }

  async take(size) {
    const { data, status } = await this.device.transferIn(this.place.into, size);
    if (status !== 'ok') throw new Error(status);
    return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  }

  async read() {
    try {
      while (!this.over) {
        const first = await this.take(HEAD), about = head(first);
        if (!about) continue; // an empty end, or what another program left behind
        const whole = new Uint8Array(HEAD + about.size);
        whole.set(first);
        for (let got = HEAD; got < whole.length;) {
          const more = await this.take(whole.length - got);
          whole.set(more, got); got += more.length;
        }
        if (about.kind === AUTHORISE) this.tell('accept');
        if (about.kind === CONNECTED) this.tell('ready');
        for (let at = 0; at < whole.length; at += PIECE) this.send(whole.subarray(at, at + PIECE));
      }
    } catch { this.lose(); }
  }

  lose() { if (!this.over) { this.close(); this.tell('lost'); } }

  async close() { this.over = true; await this.device.close().catch(() => {}); }
}

// What the space says on its channel: "n" a new conversation, "d" bytes for the phone, "w" no Android tools yet.
export const fromSpace = (phone, waiting) => new PacketReader(packet => {
  const kind = String.fromCharCode(packet[0]);
  if (kind === 'n') phone.restart();
  else if (kind === 'd') phone.push(packet.subarray(1));
  else if (kind === 'w') waiting();
}, 4);
