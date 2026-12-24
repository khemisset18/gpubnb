import test from 'node:test';
import assert from 'node:assert/strict';
import { listDirectPairs } from '../../core/src/index.mjs';
import { coinName, coinsToGive, coinsToReceive, readDirectPairs } from '../preview/direct-pairs-core.mjs';

const answer = (environment = 'LABORATORY') => ({ policy: 'DIRECT_ONLY', environment, realFunds: false,
  pairs: listDirectPairs({ environment }).filter((p) => p.admissible) });

test('the interface proposes the admissible direct pairs and nothing else', () => {
  for (const environment of ['LABORATORY', 'PUBLIC_TEST']) {
    const book = readDirectPairs(answer(environment));
    const shown = new Set(coinsToGive(book).flatMap((a) => coinsToReceive(book, a).map((b) => [a, b].sort().join('<>'))));
    const allowed = listDirectPairs({ environment }).filter((p) => p.admissible).map((p) => [p.a, p.b].sort().join('<>'));
    assert.deepEqual([...shown].sort(), allowed.sort());
  }
  const lab = readDirectPairs(answer());
  assert.ok(!coinsToReceive(lab, 'monero').includes('dogecoin'));
  assert.ok(!coinsToReceive(lab, 'monero').includes('bitcoin-cash'), 'held pair');
  assert.equal(coinName('zcash'), 'ZEC');
});

test('another policy, real funds, a refused pair, an intermediate coin or a fee proposes nothing', () => {
  const good = answer();
  const first = good.pairs[0];
  for (const bad of [null, {}, { ...good, policy: 'INDIRECT_HISTORICAL' }, { ...good, realFunds: true }, { ...good, environment: 'MAINNET' },
    ...[{ admissible: false }, { direct: false }, { intermediateAsset: 'litecoin' }, { platformFeeBps: 1 }, { a: 'constructor' }]
      .map((change) => ({ ...good, pairs: [{ ...first, ...change }] }))]) {
    assert.throws(() => readDirectPairs(bad));
  }
});
