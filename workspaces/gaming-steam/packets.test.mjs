import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
const source = readFileSync(new URL('./packets.js', import.meta.url), 'utf8');
const { PacketReader } = await import(`data:text/javascript,${encodeURIComponent(source)}`);

test('sound packets come out whole, whatever the network cuts', () => {
  const sizes = [1, 3, 255, 256, 900];
  for (const header of [2, 4]) {
  const stream = Buffer.concat(sizes.map((size, index) => Buffer.concat([Buffer.from([0, 0, size >> 8, size & 255].slice(4 - header)), Buffer.alloc(size, index + 1)])));
  for (const cut of [1, 7, 4096]) {
    const got = []; const reader = new PacketReader(packet => got.push([packet.length, packet[0], packet.at(-1)]), header);
    for (let at = 0; at < stream.length; at += cut) reader.push(new Uint8Array(stream.subarray(at, at + cut)));
    assert.deepEqual(got, sizes.map((size, index) => [size, index + 1, index + 1]));
  }
  }
});
