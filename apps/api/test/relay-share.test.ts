import assert from 'node:assert/strict';
import test from 'node:test';
import { RelayShare } from '../src/relay-share.js';

test('pictures through the site stop at their monthly share, and a lost count is kept', async () => {
  let total = 0, away = false;
  const redis = { incrby: async (_key: string, bytes: number) => { if (away) throw new Error('away'); return total += bytes; }, expire: async () => 1 };
  const share = new RelayShare(redis as never, 1000);
  share.add(600);
  assert.equal(await share.spent(), false);
  away = true; share.add(500);
  assert.equal(await share.spent(), false);
  away = false;
  assert.equal(await share.spent(), true);
  assert.equal(total, 1100);
});
