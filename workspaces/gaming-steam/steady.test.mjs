import test from 'node:test';
import assert from 'node:assert/strict';
import { Movement, Pauses, Silence, SoundLine } from './steady.js';

test('movement leaves at once, then at most every 8 ms, and nothing is lost', () => {
  let now = 0, timer = null; const sent = [];
  const mouse = new Movement((x, y) => { sent.push([now, x, y]); }, 8, () => now, (run, wait) => { timer = { run, at: now + wait }; });
  for (; now < 1000; now++) { if (timer && now >= timer.at) { const { run } = timer; timer = null; run(); } mouse.add(1, -1); }
  if (timer) timer.run();
  assert.deepEqual(sent[0], [0, 1, -1]);
  assert.ok(sent.length >= 110 && sent.length <= 127, `${sent.length} messages`);
  assert.equal(sent.reduce((sum, [, x]) => sum + x, 0), 1000);
  assert.equal(sent.reduce((sum, [, , y]) => sum + y, 0), -1000);
});

test('the end of a movement leaves with the timer of a real browser, which refuses to be called on another object', () => {
  const real = globalThis.setTimeout; let run = null; const sent = [];
  globalThis.setTimeout = function (job) { if (this !== undefined && this !== globalThis) throw new TypeError('Illegal invocation'); run = job; };
  try {
    const mouse = new Movement((x, y) => { sent.push([x, y]); }, 8, () => 0);
    mouse.add(1, 0); mouse.add(2, 0); run();
  } finally { globalThis.setTimeout = real; }
  assert.deepEqual(sent, [[1, 0], [2, 0]]);
});

test('movement refused by a full link leaves later; parts of a point add up', () => {
  let open = false, now = 0; const sent = [];
  const mouse = new Movement((x, y) => { if (!open) return false; sent.push([x, y]); }, 8, () => now, () => {});
  mouse.add(5, 0); assert.deepEqual(sent, []);
  open = true; now = 10; mouse.add(0.6, 0.6); now = 20; mouse.waiting = false; mouse.add(0.6, 0.6);
  assert.deepEqual(sent, [[5, 0], [1, 1]]);
});

test('silence is seen after three seconds, never before the first answer', () => {
  let now = 0; const link = new Silence(3000, () => now);
  now = 60000; assert.equal(link.lost, false);
  link.hear(); now += 2900; assert.equal(link.lost, false);
  now += 200; assert.equal(link.lost, true);
  link.restart(); assert.equal(link.lost, false);
  now += 3100; assert.equal(link.lost, true); // still nothing: open again
  link.hear(); assert.equal(link.lost, false);
});

test('sound stays 20 to 80 ms ahead, follows a rough link and never piles up', () => {
  const line = new SoundLine(); let now = 1;
  for (let piece = 0; piece < 6000; piece++, now += 0.02) assert.ok(line.place(now, 0.02) >= now);
  assert.ok(line.ahead <= 0.021, 'a calm link needs little');
  for (let hole = 0; hole < 8; hole++) { now += 0.3; line.place(now, 0.02); }
  assert.ok(Math.abs(line.ahead - 0.08) < 1e-9, 'a rough one gets the most');
  let skipped = 0;
  for (let piece = 0; piece < 50; piece++) { const at = line.place(now, 0.02); if (at === null) skipped++; else assert.ok(at - now <= 0.16); }
  assert.ok(skipped > 40);
});

test('the direct link is tried again at once, then less and less often, and quickly again once it worked', () => {
  const pauses = new Pauses();
  assert.deepEqual([1, 2, 3, 4, 5, 6].map(() => pauses.next()), [500, 30_000, 60_000, 120_000, 300_000, 300_000]);
  pauses.worked();
  assert.equal(pauses.next(), 500);
});
