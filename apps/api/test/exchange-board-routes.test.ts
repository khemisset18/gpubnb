import assert from 'node:assert/strict';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';
import Fastify from 'fastify';
import { registerExchangeBoardRoutes } from '../src/exchange-board-routes.js';

const root = path.resolve(process.cwd(), '../../asset-exchange');
const load = (file: string) => import(pathToFileURL(path.join(root, file)).href);

test('the shared book answers its author only, and survives a restart of the server', async () => {
  const { writeAsk, writeMessage } = await load('app/messages.mjs');
  const { generateMakerKey } = await load('wallet-agent/p2p-book-signer.mjs');
  const [a, b] = [generateMakerKey(), generateMakerKey()];
  const kept = new Map<string, string>();
  const store = { get: async (k: string) => kept.get(k) ?? null, set: async (k: string, v: string) => kept.set(k, v) };
  const start = () => { const app = Fastify(); registerExchangeBoardRoutes(app, store); return app; };
  const post = async (app: ReturnType<typeof start>, url: string, payload: object) => { const r = await app.inject({ method: 'POST', url, payload }); return { code: r.statusCode, body: r.json() }; };

  const first = start();
  assert.equal((await post(first, '/exchange/board/sync', {})).code, 400);
  const forged = { ...writeAsk(a.maker, a.signingKeyPem), me: b.maker };
  assert.equal((await post(first, '/exchange/board/sync', { ask: forged })).code, 400);
  assert.deepEqual((await post(first, '/exchange/board/sync', { ask: writeAsk(a.maker, a.signingKeyPem, Date.now() - 3_600_000) })).body, { error: 'clock' });
  const mail = [writeMessage({ from: a.maker, to: b.maker, kind: 'TAKE', id: 'ab'.repeat(16), body: '{}' }, a.signingKeyPem)];
  assert.equal((await post(first, '/exchange/board/sync', { ask: writeAsk(a.maker, a.signingKeyPem), mail })).code, 200);
  await first.close();

  const second = start();
  const seen = await post(second, '/api/exchange/board/sync', { ask: writeAsk(b.maker, b.signingKeyPem) });
  assert.equal(seen.body.mail.length, 1);
  await second.close();
});

test('without the files of the exchange, the rest of the site still answers', async () => {
  const app = Fastify({ logger: false });
  registerExchangeBoardRoutes(app, { get: async () => null, set: async () => null }, path.join(root, 'absent'));
  app.get('/health', async () => ({ ok: true }));
  assert.equal((await app.inject({ method: 'POST', url: '/exchange/board/sync', payload: {} })).statusCode, 503);
  assert.equal((await app.inject('/health')).statusCode, 200);
  await app.close();
});

test('sync waits for storage, discards uncommitted changes and reconciles a lost reply', async t => {
  const { writeAsk, writeMessage } = await load('app/messages.mjs');
  const { generateMakerKey } = await load('wallet-agent/p2p-book-signer.mjs');
  const [a, b] = [generateMakerKey(), generateMakerKey()];
  let raw: string | null = null;
  let mode = 'before';
  const store = {
    get: async () => raw,
    set: async (_key: string, value: string) => {
      if (mode === 'before') throw Error('unavailable');
      raw = value;
      if (mode === 'after') throw Error('reply lost');
    },
  };
  const app = Fastify();
  t.after(() => app.close());
  registerExchangeBoardRoutes(app, store);
  const mail = [writeMessage({ from: a.maker, to: b.maker, kind: 'TAKE', id: 'ab'.repeat(16), body: '{}' }, a.signingKeyPem)];
  const post = (who: typeof a, messages: unknown[]) => app.inject({ method: 'POST', url: '/exchange/board/sync',
    payload: { ask: writeAsk(who.maker, who.signingKeyPem), mail: messages } });
  assert.equal((await post(a, mail)).statusCode, 503);
  assert.deepEqual((await post(b, [])).json().mail, []);
  mode = 'after';
  assert.equal((await post(a, mail)).statusCode, 503);
  mode = 'ok';
  assert.equal((await post(a, mail)).statusCode, 200);
  assert.equal((await post(b, [])).json().mail.length, 1);
  raw = '{}';
  assert.equal((await post(a, mail)).statusCode, 503);
  assert.equal(raw, '{}');
});

test('two API workers preserve simultaneous messages, and contention fails closed', async t => {
  const { writeAsk, writeMessage } = await load('app/messages.mjs');
  const { generateMakerKey } = await load('wallet-agent/p2p-book-signer.mjs');
  const [a, b] = [generateMakerKey(), generateMakerKey()];
  let raw = '', conflicts = 0, busy = false;
  let release!: () => void;
  const barrier = new Promise<void>(resolve => { release = resolve; });
  let reads = 0;
  const store = {
    async get() {
      const current = raw;
      if (++reads === 2) release();
      await barrier;
      return current || null;
    },
    async set() { throw Error('unconditional write'); },
    async eval(_script: string, count: number, key: string, previous: string, next: string) {
      assert.equal(count, 1);
      assert.equal(key, 'exchange:board:v1');
      if (busy || raw !== previous) { conflicts++; return 0; }
      raw = next;
      return 1;
    },
  };
  const first = Fastify(), second = Fastify();
  for (const app of [first, second]) {
    registerExchangeBoardRoutes(app, store);
    t.after(() => app.close());
  }
  const send = (app: typeof first, id: string) => app.inject({ method: 'POST', url: '/exchange/board/sync',
    payload: { ask: writeAsk(a.maker, a.signingKeyPem), mail: [
      writeMessage({ from: a.maker, to: b.maker, kind: 'TAKE', id: id.repeat(16), body: '{}' }, a.signingKeyPem)
    ] } });
  const results = await Promise.all([send(first, 'ab'), send(second, 'cd')]);
  assert.deepEqual(results.map(r => r.statusCode), [200, 200]);
  assert.equal(conflicts, 1);
  busy = true;
  assert.equal((await send(first, 'ef')).statusCode, 503);
  assert.equal(conflicts, 5);
  for (const app of [first, second]) {
    const reply = await app.inject({ method: 'POST', url: '/exchange/board/sync', payload: { ask: writeAsk(b.maker, b.signingKeyPem) } });
    assert.equal(reply.json().mail.length, 2);
  }
});

test('Exchange book commits concurrent signed messages to the CI Valkey service', {
  skip: process.env.GITHUB_ACTIONS !== 'true' || process.env.REDIS_URL !== 'redis://localhost:6379',
  timeout: 15000,
}, async t => {
  const { Redis } = await import('ioredis');
  const { randomUUID } = await import('node:crypto');
  const { writeAsk, writeMessage } = await load('app/messages.mjs');
  const { generateMakerKey } = await load('wallet-agent/p2p-book-signer.mjs');
  const [a, b] = [generateMakerKey(), generateMakerKey()];
  const keyPrefix = 'exchange-test:' + randomUUID() + ':';
  const client = new Redis('redis://localhost:6379', { keyPrefix, maxRetriesPerRequest: 1 });
  const first = Fastify(), second = Fastify(), restarted = Fastify();
  t.after(async () => {
    try {
      await Promise.all([first.close(), second.close(), restarted.close()]);
      await client.del('exchange:board:v1');
    } finally { client.disconnect(); }
  });
  for (const app of [first, second]) registerExchangeBoardRoutes(app, client);
  const post = (app: typeof first, who: typeof a, mail: unknown[]) => app.inject({
    method: 'POST', url: '/exchange/board/sync',
    payload: { ask: writeAsk(who.maker, who.signingKeyPem), mail },
  });
  const messages = ['ab','cd'].map(id => writeMessage({ from: a.maker, to: b.maker, kind: 'TAKE',
    id: id.repeat(16), body: '{}' }, a.signingKeyPem));
  const results = await Promise.all([post(first, a, [messages[0]]), post(second, a, [messages[1]])]);
  assert.deepEqual(results.map(r => r.statusCode), [200, 200]);
  assert.equal((await post(first, a, messages)).statusCode, 200);
  registerExchangeBoardRoutes(restarted, client);
  const seen = await post(restarted, b, []);
  assert.equal(seen.statusCode, 200);
  assert.deepEqual(seen.json().mail.map((m: { env: { signature: string } }) => m.env.signature).sort(),
    messages.map(m => m.signature).sort());
});
