// Cuts the sound stream into packets: two bytes of length, then the packet.
export class PacketReader {
  constructor(onPacket) { this.onPacket = onPacket; this.pending = new Uint8Array(0); }

  push(bytes) {
    const joined = new Uint8Array(this.pending.length + bytes.length);
    joined.set(this.pending); joined.set(bytes, this.pending.length);
    let at = 0;
    while (joined.length - at >= 2) {
      const size = joined[at] * 256 + joined[at + 1];
      if (joined.length - at < 2 + size) break;
      if (size) this.onPacket(joined.slice(at + 2, at + 2 + size));
      at += 2 + size;
    }
    this.pending = joined.slice(at);
  }
}
