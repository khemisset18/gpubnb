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
  const seen = await post(second, '/exchange/board/sync', { ask: writeAsk(b.maker, b.signingKeyPem) });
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
