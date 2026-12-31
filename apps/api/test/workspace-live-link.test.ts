import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import { once } from 'node:events';
import type { AddressInfo } from 'node:net';
import test, { type TestContext } from 'node:test';
import Fastify from 'fastify';
import bs58 from 'bs58';
import nacl from 'tweetnacl';
import WebSocket from 'ws';

process.env.NODE_ENV ??= 'test';
process.env.DATABASE_URL ??= 'postgresql://postgres:postgres@localhost:5432/gpubnb';
process.env.REDIS_URL ??= 'redis://localhost:6379';
process.env.SESSION_SECRET ??= 'test-session-secret-0123456789abcdef';
process.env.INTERNAL_SERVICE_TOKEN ??= 'test-internal-token-0123456789abcdef';
process.env.PLATFORM_WALLET ??= '11111111111111111111111111111111';

const { registerWorkspaceGatewayRoutes } = await import('../src/workspace-gateway.js');
const { decodeLiveFrame } = await import('../src/workspace-live-link.js');

const MACHINE = 'machine-live-1', SESSION = 'session-live-1', COOKIE = 'c'.repeat(43);
const uuidBytes = (id: string) => Buffer.from(id.replaceAll('-', ''), 'hex');
const frame = (kind: number, channelId: string, payload = '') => Buffer.concat([Buffer.from([kind]), uuidBytes(channelId), Buffer.from(payload)]);
const wait = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));

// The real routes on a real port; only the database and Redis are replaced.
async function site(context: TestContext) {
  const keys = nacl.sign.keyPair(), values = new Map<string, string>();
  const state = { activation: { activated: true, expiresAt: new Date(Date.now() + 600_000) } as object | null, activations: 0, queued: 0, relayed: 0, rentals: [] as object[], machine: {
    agentPublicKey: bs58.encode(keys.publicKey), keyRevokedAt: null as Date | null, moderationStatus: 'CLEAR' } };
  const db = {
    machine: { findUnique: async ({ where }: { where: { id: string } }) => where.id === MACHINE ? state.machine : null },
    workspaceSession: { findMany: async () => state.rentals, findFirst: async () => ({ id: SESSION, renterId: 'renter', machineId: MACHINE, bookingId: 'booking', jobId: 'job', expiresAt: new Date(Date.now() + 600_000) }) },
    $transaction: async () => { state.activations++; await wait(20); return state.activation; },
  };
  const redis = {
    get: async (key: string) => values.get(key) ?? null,
    getdel: async (key: string) => { const value = values.get(key) ?? null; values.delete(key); return value; },
    set: async (key: string, value: string, ...options: unknown[]) => { if (options.includes('NX') && values.has(key)) return null; values.set(key, value); return 'OK'; },
    del: async (...keys: string[]) => { for (const key of keys) values.delete(key); return keys.length; },
    incrby: async (_key: string, bytes: number) => state.relayed += bytes,
    expire: async () => 1, ttl: async () => 600, exists: async () => 0, rpop: async () => null, eval: async () => { state.queued++; return 1; },
  };
  values.set(`workspace-gateway-session:${crypto.createHash('sha256').update(COOKIE).digest('hex')}`, JSON.stringify({ userId: 'renter', sessionId: SESSION }));
  const app = Fastify();
  registerWorkspaceGatewayRoutes(app, db as never, redis as never);
  await app.listen({ port: 0, host: '127.0.0.1' });
  const port = (app.server.address() as AddressInfo).port, open: WebSocket[] = [];
  context.after(async () => { for (const ws of open) ws.terminate(); await app.close(); });

  const connect = (path: string, headers: Record<string, string>) => {
    const ws = new WebSocket(`ws://127.0.0.1:${port}${path}`, { headers });
    ws.on('error', () => {}); open.push(ws);
    return ws;
  };
  const host = (change: Record<string, string> = {}, secret = keys.secretKey) => {
    const path = `/agent/workspace-gateway/${MACHINE}/live`, timestamp = String(Date.now()), nonce = crypto.randomBytes(16).toString('hex');
    const empty = crypto.createHash('sha256').update('').digest('hex');
    const signature = bs58.encode(nacl.sign.detached(Buffer.from(`GET|${path}|${MACHINE}|${timestamp}|${nonce}|${empty}`), secret));
    const headers = { 'x-agent-timestamp': timestamp, 'x-agent-signature-version': '2', 'x-agent-nonce': nonce, 'x-agent-body-sha256': empty, 'x-agent-signature-v2': signature, ...change };
    return { ws: connect(path, headers), headers, path };
  };
  const browser = () => connect(`/workspace-gateway/${SESSION}/websockify?token=image`, { cookie: `gpubnb_workspace=${COOKIE}` });
  return { host, browser, connect, state };
}
const status = (ws: WebSocket) => new Promise<number>((resolve, reject) => {
  ws.on('unexpected-response', (_request, response) => resolve(response.statusCode!)); ws.on('open', () => reject(new Error('accepted')));
});
const orders = (ws: WebSocket) => {
  const seen: any[] = [];
  ws.on('message', data => seen.push(JSON.parse(String(data))));
  return async (kind: string) => { for (let turn = 0; turn < 200; turn++) { const found = seen.find(item => item.kind === kind); if (found) return found; await wait(10); } throw new Error(`no ${kind}`); };
};

test('a message is refused unless it names a known kind and a whole channel', () => {
  const id = crypto.randomUUID();
  assert.deepEqual(decodeLiveFrame(frame(1, id, 'abc')), { kind: 1, channelId: id, payload: Buffer.from('abc') });
  assert.equal(decodeLiveFrame(frame(5, id)), null);
  assert.equal(decodeLiveFrame(frame(4, id, 'x')), null);
  assert.equal(decodeLiveFrame(frame(3, id, 'x')), null);
  assert.equal(decodeLiveFrame(frame(1, id).subarray(0, 16)), null);
});

test('only the Host of the machine opens the link, once per signature', async context => {
  const { host, connect, state } = await site(context);
  assert.equal(await status(host({}, nacl.sign.keyPair().secretKey).ws), 401);
  assert.equal(await status(host({ 'x-agent-signature-version': '1' }).ws), 401);
  const good = host();
  await once(good.ws, 'open');
  assert.equal(await status(connect(good.path, good.headers)), 401, 'a copied signature must not open a second link');
  state.machine.keyRevokedAt = new Date();
  assert.equal(await status(host().ws), 401);
});

test('pictures and keys cross in order, without Redis, and the rental starts at the first real frame', async context => {
  const { host, browser, state } = await site(context);
  const { ws: link } = host(); const order = orders(link);
  await once(link, 'open');
  const page = browser(), received: string[] = [];
  page.on('message', data => received.push(`${typeof data === 'string' ? 'text' : 'binary'}:${data}`));
  const { channelId, path } = await order('ws_open');
  assert.equal(path, '/websockify?token=image');
  assert.equal(state.activations, 0);
  for (let number = 0; number < 50; number++) link.send(frame(1, channelId, `picture ${number}`));
  link.send(frame(2, channelId, 'words'));
  link.send(frame(1, crypto.randomUUID(), 'someone else'));
  page.send(Buffer.from('a 1\n'));
  assert.equal(Buffer.from((await order('ws_send')).dataBase64, 'base64').toString(), 'a 1\n');
  while (received.length < 51) await wait(10);
  assert.deepEqual(received, [...Array.from({ length: 50 }, (_, number) => `binary:picture ${number}`), 'text:words']);
  assert.equal(state.activations, 1);
  assert.equal(state.queued, 0);
  link.send(frame(3, channelId));
  assert.equal((await once(page, 'close'))[0], 1000);
});

test('a picture is not relayed once the monthly share of the site is spent', async context => {
  const { host, browser, state } = await site(context);
  state.relayed = 2_500_000_000;
  const { ws: link } = host(); const order = orders(link);
  await once(link, 'open');
  const page = browser(); let received = 0;
  page.on('message', () => received++);
  const { channelId } = await order('ws_open');
  link.send(frame(1, channelId, 'picture'));
  assert.equal((await once(page, 'close'))[0], 4008);
  assert.equal(received, 0);
});

test('the Host is called when a rental changes, and never when it did not ask for it', async context => {
  const { host, state } = await site(context);
  const calls: any[] = [], old: any[] = [];
  const { ws: silent } = host(); silent.on('message', data => old.push(String(data)));
  await once(silent, 'open'); await wait(100); silent.terminate();
  const { ws } = host({ 'x-gpubnb-live-wake': '1' }); ws.on('message', data => calls.push(JSON.parse(String(data))));
  await once(ws, 'open'); await wait(200);
  assert.deepEqual(calls, [{ kind: 'wake', active: false }]);
  state.rentals = [{ id: SESSION, status: 'READY', expiresAt: new Date() }];
  await wait(3300);
  assert.deepEqual(calls.slice(1), [{ kind: 'wake', active: true }]);
  assert.deepEqual(old, []);
});

test('an idle link stays open while the Host answers, and ends when it is silent', { concurrency: false }, async context => {
  const { host } = await site(context);
  context.mock.timers.enable({ apis: ['setInterval', 'Date'], now: Date.now() });
  const run = async (headers: Record<string, string>, answers: boolean, seconds: number) => {
    const { ws } = host(headers); let asked = 0, closed = false;
    ws.on('close', () => { closed = true; });
    ws.on('message', data => { assert.equal(String(data), '{"kind":"alive"}'); asked++; if (answers) ws.send(Buffer.concat([Buffer.from([4]), Buffer.alloc(16)])); });
    await once(ws, 'open'); await wait(20);
    for (let turn = 0; turn < seconds / 10; turn++) { context.mock.timers.tick(10_000); await wait(15); }
    ws.terminate();
    return { asked, closed };
  };
  assert.deepEqual(await run({ 'x-gpubnb-live-alive': '1' }, true, 300), { asked: 30, closed: false });
  assert.equal((await run({ 'x-gpubnb-live-alive': '1' }, false, 60)).closed, true);
  assert.deepEqual(await run({}, false, 300), { asked: 0, closed: false }, 'the first Hosts with this link do not know the question');
});

test('a rental that cannot start shows nothing', async context => {
  const { host, browser, state } = await site(context);
  state.activation = null;
  const { ws: link } = host(); const order = orders(link);
  await once(link, 'open');
  const page = browser(); let shown = 0; page.on('message', () => shown++);
  link.send(frame(1, (await order('ws_open')).channelId, 'picture'));
  assert.equal((await once(page, 'close'))[0], 1008);
  assert.equal(shown, 0);
  await order('ws_close');
});

test('a lost link closes its pages at once, and the next page uses the signed requests', async context => {
  const { host, browser, state } = await site(context);
  const { ws: link } = host(); const order = orders(link);
  await once(link, 'open');
  const page = browser();
  await order('ws_open');
  link.terminate();
  assert.equal((await once(page, 'close'))[0], 1012);
  assert.equal(state.queued, 0);
  await once(browser(), 'open');
  for (let turn = 0; turn < 100 && !state.queued; turn++) await wait(10);
  assert.equal(state.queued, 1);
});

test('a Host that comes back replaces its old link; nonsense ends one', async context => {
  const { host } = await site(context);
  const first = host().ws; await once(first, 'open');
  const second = host().ws; await Promise.all([once(second, 'open'), once(first, 'close')]);
  second.send('nonsense');
  await once(second, 'close');
});
