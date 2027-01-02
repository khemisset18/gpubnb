// For the trials only: a phone as the browser shows one, which answers as Android does.
import { createHash } from 'node:crypto';
import { CONNECTED, AUTHORISE, head } from './phone.js';

const OPEN = 0x4e45504f, OKAY = 0x59414b4f, WRITE = 0x45545257, CLOSE = 0x45534c43;
export function message(kind, first, second, data = new Uint8Array(0)) {
  const all = new Uint8Array(24 + data.length), view = new DataView(all.buffer);
  [kind, first, second, data.length, data.reduce((sum, one) => (sum + one) >>> 0, 0), (kind ^ 0xffffffff) >>> 0].forEach((value, index) => view.setUint32(index * 4, value, true));
  all.set(data, 24); return all;
}

export class FakePhone {
  constructor({ asks = false } = {}) {
    this.asks = asks; this.opened = false; this.received = []; this.parcels = []; this.waiting = null; this.hash = createHash('sha256'); this.weight = 0; this.coming = null;
    const android = { alternateSetting: 0, interfaceClass: 255, interfaceSubclass: 0x42, interfaceProtocol: 1,
      endpoints: [{ type: 'bulk', direction: 'in', endpointNumber: 1, packetSize: 512 }, { type: 'bulk', direction: 'out', endpointNumber: 2, packetSize: 512 }] };
    this.configurations = [{ configurationValue: 1, interfaces: [{ interfaceNumber: 0, alternates: [{ interfaceClass: 6, interfaceSubclass: 1, interfaceProtocol: 1, endpoints: [] }] }, { interfaceNumber: 1, alternates: [android] }] }];
    this.configuration = null;
  }

  async open() { this.opened = true; }
  async close() { this.opened = false; this.unplug(); }
  async selectConfiguration() { this.configuration = this.configurations[0]; }
  async claimInterface(number) { if (number !== 1) throw new Error('wrong part'); }
  unplug() { this.gone = true; this.waiting?.fail(new Error('unplugged')); this.waiting = null; }

  async transferIn(_end, size) {
    if (this.gone) throw new Error('unplugged');
    while (!this.parcels.length) await new Promise((done, fail) => { this.waiting = { done, fail }; });
    const bytes = this.parcels[0], part = bytes.slice(0, size);
    if (part.length === bytes.length) this.parcels.shift(); else this.parcels[0] = bytes.slice(size);
    return { status: 'ok', data: new DataView(part.buffer) };
  }

  say(...words) { const all = message(...words); this.parcels.push(all.slice(0, 24)); if (all.length > 24) this.parcels.push(all.slice(24)); this.waiting?.done(); this.waiting = null; }

  async transferOut(_end, bytes) {
    this.received.push(bytes);
    if (!this.coming) { if (!bytes.length) return; this.coming = { ...head(bytes), view: new DataView(bytes.buffer, bytes.byteOffset) }; if (this.coming.size) return; }
    const { kind, view } = this.coming, data = this.coming.size ? bytes : new Uint8Array(0); this.coming = null;
    const theirs = view.getUint32(4, true);
    if (kind === CONNECTED) this.say(...(this.asks ? [AUTHORISE, 1, 0, new Uint8Array(20)] : [CONNECTED, 0x01000001, 256 * 1024, new TextEncoder().encode('device::ro.product.name=essai;ro.product.model=Essai;ro.product.device=essai;features=cmd')]));
    else if (kind === OPEN) {
      const asked = this.asked = new TextDecoder().decode(data).replace(/\0$/, '');
      this.say(OKAY, 7, theirs);
      if (/^(shell|exec):echo/.test(asked)) { this.say(WRITE, 7, theirs, new TextEncoder().encode('bonjour du telephone\n')); this.say(CLOSE, 7, theirs); }
    } else if (kind === WRITE) { this.hash.update(data); this.weight += data.length; this.say(OKAY, 7, theirs); } else if (kind === CLOSE) this.say(CLOSE, 7, theirs);
  }
}
