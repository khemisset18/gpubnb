// Cuts a live Ogg stream into Opus packets for the browser's own decoder.
const MAX_PENDING = 1 << 20;

export class OggOpusReader {
  constructor(onPacket) { this.onPacket = onPacket; this.pending = new Uint8Array(0); this.partial = []; this.headers = 2; }

  push(bytes) {
    const joined = new Uint8Array(this.pending.length + bytes.length);
    joined.set(this.pending); joined.set(bytes, this.pending.length);
    let at = 0;
    while (joined.length - at >= 27) {
      if (joined[at] !== 0x4f || joined[at + 1] !== 0x67 || joined[at + 2] !== 0x67 || joined[at + 3] !== 0x53) throw new Error('ogg_page_expected');
      const segments = joined[at + 26];
      if (joined.length - at < 27 + segments) break;
      const lengths = joined.subarray(at + 27, at + 27 + segments);
      const size = lengths.reduce((total, length) => total + length, 0);
      if (joined.length - at < 27 + segments + size) break;
      let body = at + 27 + segments;
      for (const length of lengths) {
        this.partial.push(joined.slice(body, body + length)); body += length;
        if (length < 255) this.finish();
      }
      at = body;
    }
    this.pending = joined.slice(at);
    if (this.pending.length > MAX_PENDING) throw new Error('ogg_page_too_large');
  }

  finish() {
    const packet = new Uint8Array(this.partial.reduce((total, part) => total + part.length, 0));
    let at = 0; for (const part of this.partial) { packet.set(part, at); at += part.length; }
    this.partial = [];
    if (this.headers > 0) this.headers -= 1; else if (packet.length) this.onPacket(packet);
  }
}
