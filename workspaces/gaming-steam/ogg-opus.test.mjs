import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
const source = readFileSync(new URL('./ogg-opus.js', import.meta.url), 'utf8');
const { OggOpusReader } = await import(`data:text/javascript,${encodeURIComponent(source)}`);

const page = (...packets) => {
  const lengths = packets.flatMap(({ bytes, open }) => {
    const out = []; let left = bytes.length;
    while (left >= 255) { out.push(255); left -= 255; }
    if (!open) out.push(left);
    return out;
  });
  const header = new Uint8Array(27); header.set([0x4f, 0x67, 0x67, 0x53]); header[26] = lengths.length;
  return Buffer.concat([header, Uint8Array.from(lengths), ...packets.map(packet => packet.bytes)]);
};
const bytes = (length, value) => ({ bytes: new Uint8Array(length).fill(value) });

test('sound packets come out whole, whatever the network cuts', () => {
  const stream = Buffer.concat([page(bytes(19, 1)), page(bytes(40, 2)), page(bytes(100, 3), bytes(255, 4)),
    page({ bytes: new Uint8Array(510).fill(5), open: true }), page(bytes(7, 5))]);
  for (const cut of [1, 13, 4096]) {
    const got = []; const reader = new OggOpusReader(packet => got.push([packet.length, packet[0]]));
    for (let at = 0; at < stream.length; at += cut) reader.push(new Uint8Array(stream.subarray(at, at + cut)));
    assert.deepEqual(got, [[100, 3], [255, 4], [517, 5]]);
  }
});
test('anything but Ogg is refused', () => assert.throws(() => new OggOpusReader(() => {}).push(new Uint8Array(40)), /ogg_page_expected/));
