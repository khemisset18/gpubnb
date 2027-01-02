import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ANDROID, CONNECTED, AUTHORISE, Phone, fromSpace, head } from './phone.js';
import { FakePhone, message } from './fake-phone.mjs';

const settle = () => new Promise(done => setTimeout(done, 20));
const packet = (kind, data = new Uint8Array(0)) => {
  const all = new Uint8Array(5 + data.length);
  new DataView(all.buffer).setUint32(0, data.length + 1); all[4] = kind.charCodeAt(0); all.set(data, 5); return all;
};
async function plugged(options) {
  const device = new FakePhone(options), sent = [], told = [];
  const phone = new Phone(device, bytes => sent.push(...bytes), what => told.push(what));
  await phone.open();
  return { device, phone, sent, told, space: fromSpace(phone, () => told.push('no tools')) };
}

test('messages cut in any way reach the phone whole, and its answers come back', async () => {
  const { device, sent, told, space } = await plugged();
  const hello = message(CONNECTED, 1, 4096, new TextEncoder().encode('host::')), full = message(0x45545257, 1, 2, new Uint8Array(1024).fill(7));
  const stream = [packet('n'), packet('d', hello), packet('d', full.subarray(0, 30)), packet('d', full.subarray(30))];
  for (const part of stream) for (let at = 0; at < part.length; at += 7) space.push(part.slice(at, at + 7));
  await settle();
  // The second one fills its last parcel exactly: an empty one follows.
  assert.deepEqual(device.received.map(one => one.length), [24, 6, 24, 1024, 0]);
  assert.equal(head(Uint8Array.from(sent.slice(0, 24))).kind, CONNECTED);
  assert.deepEqual(told, ['ready']);
});

test('the renter is told when the phone asks, when it leaves, and when the tools are missing', async () => {
  const { device, told, space } = await plugged({ asks: true });
  space.push(packet('w')); space.push(packet('n')); space.push(packet('d', message(CONNECTED, 1, 4096)));
  await settle();
  assert.deepEqual(told, ['no tools', 'accept']);
  device.unplug(); await settle();
  assert.deepEqual(told, ['no tools', 'accept', 'lost']);
});

test('half a message of an older conversation is forgotten, and nonsense never reaches the phone', async () => {
  const { device, told, space } = await plugged();
  space.push(packet('d', message(CONNECTED, 1, 1).subarray(0, 10))); space.push(packet('n')); space.push(packet('d', message(CONNECTED, 1, 1)));
  await settle();
  assert.equal(device.received.length, 1);
  space.push(packet('d', new Uint8Array(24).fill(9))); await settle();
  assert.equal(device.received.length, 1);
  assert.equal(told.at(-1), 'lost');
  assert.equal(device.opened, false);
});

test('only the Android debugging part of a device is used', async () => {
  const device = new FakePhone(); device.configurations[0].interfaces.splice(1);
  await assert.rejects(new Phone(device, () => {}, () => {}).open());
  const busy = new FakePhone(); busy.claimInterface = async () => { throw new Error('busy'); };
  await assert.rejects(new Phone(busy, () => {}, () => {}).open());
  assert.equal(busy.opened, false);
  assert.deepEqual([ANDROID.classCode, AUTHORISE], [255, 0x48545541]);
});
