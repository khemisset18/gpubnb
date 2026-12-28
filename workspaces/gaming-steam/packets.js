// Cuts a stream into packets: a length on some bytes (two for sound, four for the picture), then the packet.
export class PacketReader {
  constructor(onPacket, header = 2) { this.onPacket = onPacket; this.header = header; this.parts = []; this.held = 0; }

  push(bytes) {
    this.parts.push(bytes); this.held += bytes.length;
    if (this.held < (this.needed ?? this.header)) return;
    const joined = new Uint8Array(this.held);
    let at = 0;
    for (const part of this.parts) { joined.set(part, at); at += part.length; }
    at = 0; this.needed = undefined;
    while (joined.length - at >= this.header) {
      let size = 0;
      for (let index = 0; index < this.header; index++) size = size * 256 + joined[at + index];
      if (joined.length - at < this.header + size) { this.needed = this.header + size; break; }
      if (size) this.onPacket(joined.slice(at + this.header, at + this.header + size));
      at += this.header + size;
    }
    this.parts = [joined.slice(at)]; this.held = joined.length - at;
  }
}
