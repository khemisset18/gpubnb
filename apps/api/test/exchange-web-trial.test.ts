import test from 'node:test';
import assert from 'node:assert/strict';
import Fastify from 'fastify';
import cookie from '@fastify/cookie';
import { registerWebTrial } from '../src/exchange-web-trial.js';

test('web trials isolate reservations, enforce deadlines and never accept payment fields', async t => {
  const app = Fastify();
  await app.register(cookie);
  t.after(() => app.close());
  let raw = '';
  registerWebTrial(app, {
    async get(key) {
      assert.equal(key, 'exchange:web-trial:v1');
      return raw || null;
    },
    async eval(_script, count, key, before, next) {
      assert.equal(count, 1);
      assert.equal(key, 'exchange:web-trial:v1');
      if (before !== raw) return 0;
      raw = next!;
      return 1;
    },
  });
  const post = (who: string, payload: object, site = 'same-origin') => app.inject({
    method: 'POST', url: who === 'b' ? '/api/exchange/web-trial' : '/exchange/web-trial', payload,
    headers: { 'x-exchange-trial': '1', 'sec-fetch-site': site, cookie: '__Host-gpubnb-exchange-trial=' + who.repeat(64) },
  });
  const id = '1'.repeat(32);
  const offer = { action: 'publish', id, a: 'pearl', b: 'ethereum', x: '150000000', y: '1' };
  const list = { action: 'list' };
  assert.equal((await post('a', offer, 'cross-site')).statusCode, 400);
  assert.equal((await post('a', { ...offer, address: 'unexpected' })).statusCode, 400);
  assert.equal((await post('a', { ...offer, x: '1e10' })).statusCode, 409);
  const published = (await post('a', offer)).json();
  assert.equal(published.trial, true);
  assert.equal(published.rows[0].maker, undefined);
  assert.equal((await post('a', offer)).json().rows.length, 1);
  assert.equal((await post('a', { ...offer, id: '7'.repeat(32) })).statusCode, 409);
  assert.equal((await post('d', { action: 'backup', id })).statusCode, 409);
  const old = (await post('a', { action: 'backup', id })).json().code;
  const fresh = (await post('a', { action: 'backup', id })).json().code;
  assert.match(fresh, /^ESSAI-[0-9a-f]{64}$/);
  assert.notEqual(old, fresh);
  assert.ok(!raw.includes(fresh));
  const visitor = (await post('d', list)).json();
  assert.equal(visitor.rows[0].makerRecovery, undefined);
  assert.equal(visitor.code, undefined);
  assert.equal((await post('d', { action: 'recover', code: old })).statusCode, 409);
  const take = { ...offer, action: 'reserve', expires: published.rows[0].expires };
  assert.equal((await post('a', take)).statusCode, 409);
  assert.equal((await post('b', { ...take, y: '2' })).statusCode, 409);
  const race = await Promise.all(['b', 'c'].map(who => post(who, take)));
  assert.deepEqual(race.map(r => r.statusCode).sort(), [200, 409]);
  assert.equal((await post('d', list)).json().rows.length, 0);
  assert.equal((await post('d', { action: 'cancel', id })).statusCode, 409);
  assert.equal((await post('b', { action: 'confirm', id })).statusCode, 409);
  const taker = race[0]!.statusCode === 200 ? 'b' : 'c';
  assert.equal((await post(taker, { action: 'recover', code: fresh })).statusCode, 409);
  const transfer = await Promise.all(['e', 'f'].map(who => post(who, { action: 'recover', code: fresh })));
  assert.deepEqual(transfer.map(r => r.statusCode).sort(), [200, 409]);
  const maker = transfer[0]!.statusCode === 200 ? 'e' : 'f';
  assert.equal((await post('a', { action: 'confirm', id })).statusCode, 409);
  assert.equal((await post('a', { action: 'recover', code: fresh })).statusCode, 409);
  assert.equal((await post(maker, { action: 'confirm', id })).json().rows[0].status, 'confirmed');
  assert.equal((await post('a', { action: 'cancel', id })).statusCode, 409);
  const second = { ...offer, id: '2'.repeat(32) };
  await post('a', second);
  assert.equal((await post('a', { action: 'cancel', id: second.id })).json().rows[0].status, 'cancelled');
  const third = { ...offer, id: '3'.repeat(32) };
  const expires = (await post('a', third)).json().rows[1].expires;
  const held = (await post('c', { ...third, action: 'reserve', expires })).json().rows.at(-1);
  assert.ok(held.expires < expires);
  const rows = JSON.parse(raw);
  rows[2].expires = Date.now() - 1;
  raw = JSON.stringify(rows);
  assert.equal((await post('a', { action: 'confirm', id: third.id })).statusCode, 409);
  assert.equal((await post('a', list)).json().rows.length, 1);
});
