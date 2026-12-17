import assert from 'node:assert/strict';
import { createHmac, randomBytes } from 'node:crypto';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';
import test, { type TestContext } from 'node:test';
import Fastify from 'fastify';
import cookie from '@fastify/cookie';
import { PrismaClient } from '@prisma/client';
import { runAgentosInference, embedAgentosText, parseAgentosModelProfiles } from '../src/agentos-model-runtime.js';

const localDb = process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const hasLocalDb = process.env.NODE_ENV !== 'production'
  && localDb?.hostname === 'localhost' && localDb.pathname === '/gpubnb';
process.env.NODE_ENV ??= 'test';
process.env.DATABASE_URL ??= 'postgresql://postgres:postgres@localhost:5432/gpubnb';
process.env.REDIS_URL ??= 'redis://localhost:6379';
process.env.SESSION_SECRET ??= 'test-session-secret-0123456789abcdef';
process.env.INTERNAL_SERVICE_TOKEN ??= 'test-internal-token-0123456789abcdef';
process.env.PLATFORM_WALLET ??= '11111111111111111111111111111111';
const { config } = await import('../src/config.js');
const { registerAgentosRoutes } = await import('../src/agentos-routes.js');

async function listen(t: TestContext, handle: (req: IncomingMessage, res: ServerResponse) => void) {
  const server = createServer(handle);
  await new Promise<void>((ready, failed) => {
    server.once('error', failed);
    server.listen(0, '127.0.0.1', ready);
  });
  t.after(() => new Promise<void>((done, failed) => {
    server.close(error => error ? failed(error) : done());
  }));
  const address = server.address();
  assert.ok(address && typeof address === 'object');
  return address.port;
}
const chat = { id: 'chat-test', label: 'Chat test', model: 'chat-test', revision: '1'.repeat(64), kind: 'chat' as const };
const embedding = { id: 'embedding-test', label: 'Embedding test', model: 'embed-test', revision: '2'.repeat(64), kind: 'embedding' as const, dimensions: 3 };
const json = (res: ServerResponse, payload: object) =>
  res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify(payload));

test('local model transport checks registry, identity and response boundaries', async t => {
  let response = 'redirect';
  const paths: string[] = [];
  const port = await listen(t, (req, res) => {
    paths.push(req.url ?? '');
    req.resume();
    if (response === 'redirect') return res.writeHead(302, { location: '/not-an-approved-path' }).end();
    if (response === 'oversize') return res.writeHead(200, { 'content-type': 'application/json' }).end(' '.repeat(131073));
    if (response === 'encoding') return res.writeHead(200, { 'content-type': 'application/json', 'content-encoding': 'gzip' }).end('{}');
    if (response === 'identity') return json(res, { model: 'wrong', choices: [{ message: { content: 'Test' } }] });
    return json(res, { model: embedding.model, data: [{ embedding: response === 'zero' ? [0, 0, 0] : [1, 2] }] });
  });
  assert.deepEqual(parseAgentosModelProfiles(JSON.stringify([{ ...chat, port }])), [{ ...chat, port }]);
  for (const selection of [[{ ...chat, port, url: 'https://example.invalid' }], [{ ...chat, port: 443 }], [{ ...chat, port }, { ...chat, port }]]) {
    assert.throws(() => parseAgentosModelProfiles(JSON.stringify(selection)), /invalid_agentos_model_registry/);
  }
  for (const invalidResponse of ['redirect', 'oversize', 'encoding', 'identity']) {
    response = invalidResponse;
    await assert.rejects(runAgentosInference({ ...chat, port }, 'Test', 5, 0));
  }
  for (response of ['zero', 'dimensions']) await assert.rejects(embedAgentosText({ ...embedding, port }, 'Test'));
  assert.deepEqual(paths, ['/v1/chat/completions', '/v1/chat/completions', '/v1/chat/completions',
    '/v1/chat/completions', '/v1/embeddings', '/v1/embeddings']);
});

test('local models enforce permissions and quotas and persist only current private embeddings', { skip: !hasLocalDb }, async t => {
  const calls: Array<{ path: string | undefined; headers: IncomingMessage['headers']; data: { input?: string; model?: string; messages?: object[] } }> = [];
  let callStarted!: () => void;
  const indexStarted = new Promise<void>(resolve => { callStarted = resolve; });
  let finishCall!: () => void;
  const indexHeld = new Promise<void>(resolve => { finishCall = resolve; });
  const port = await listen(t, (req, res) => {
    let body = '';
    req.setEncoding('utf8').on('data', chunk => { body += chunk; }).on('end', async () => {
      const data = JSON.parse(body);
      calls.push({ path: req.url, headers: req.headers, data });
      if (req.url === '/v1/chat/completions') {
        json(res, { model: chat.model, choices: [{ message: { content: 'Output from the HTTP fixture' } }],
          usage: { prompt_tokens: 5, completion_tokens: 3 } });
        return;
      }
      if (data.input === 'Paused indexing') { callStarted(); await indexHeld; }
      const vector = data.input === 'Canine' ? [9, 1, 0] : data.input === 'PostgreSQL' ? [0, 1, 0] : [1, 0, 0];
      json(res, { model: embedding.model, data: [{ embedding: vector }] });
    });
  });
  const prior = [config.AGENTOS_COLLABORATION_ENABLED, config.AGENTOS_LOCAL_MODELS_JSON] as const;
  config.AGENTOS_COLLABORATION_ENABLED = 'true';
  config.AGENTOS_LOCAL_MODELS_JSON = JSON.stringify([{ ...chat, port }, { ...embedding, port }]);
  const app = Fastify();
  const db = new PrismaClient();
  const ids: string[] = [];
  const sessions = new Map<string, string>();
  t.after(async () => {
    finishCall();
    [config.AGENTOS_COLLABORATION_ENABLED, config.AGENTOS_LOCAL_MODELS_JSON] = prior;
    await app.close();
    try { await db.user.deleteMany({ where: { id: { in: ids } } }); }
    finally { await db.$disconnect(); }
  });
  await app.register(cookie);
  registerAgentosRoutes(app, db, { get: async (key: string) => sessions.get(key) ?? null } as never);
  const human = async () => {
    const name = 'agentos-model-' + randomBytes(10).toString('hex');
    const user = await db.user.create({ data: { wallet: name, pseudonym: name } });
    ids.push(user.id);
    const token = randomBytes(32).toString('base64url');
    const hash = createHmac('sha256', config.SESSION_SECRET).update(token).digest('hex');
    const now = new Date().toISOString();
    sessions.set('session:' + hash, JSON.stringify({ userId: user.id, wallet: user.wallet, createdAt: now, lastSeenAt: now }));
    return { id: user.id, headers: { cookie: config.SESSION_COOKIE_NAME + '=' + token } };
  };
  const alice = await human(), bob = await human();
  const inject = (method: 'GET'|'POST'|'PUT'|'DELETE', url: string, headers: Record<string,string>, payload?: object) =>
    app.inject({ method, url, headers, ...(payload === undefined ? {} : { payload }) });
  const enrolled = await inject('POST', '/agentos/agents', alice.headers, {
    name: 'Model agent', description: '', authorizeCollaboration: true, allowedSpaces: ['memory', 'models'],
  });
  assert.equal(enrolled.statusCode, 201, enrolled.body);
  const { agent, token } = enrolled.json();
  const bearer = { authorization: 'Bearer ' + token };
  const modelBase = '/agentos/workspaces/models/local-models';
  const embedBase = '/agentos/workspaces/memory/local-models';
  const records = '/agentos/workspaces/memory/records';
  const infer = modelBase + '/' + chat.id + '/infer';
  const index = embedBase + '/' + embedding.id + '/index';
  const search = embedBase + '/' + embedding.id + '/search';
  assert.equal((await inject('GET', modelBase, {})).statusCode, 401);
  const registry = (await inject('GET', modelBase, bearer)).json();
  assert.deepEqual(registry.models, [{ id: chat.id, label: chat.label, revision: chat.revision }]);
  assert.equal((await inject('POST', infer, alice.headers, { prompt: 'Hello' })).statusCode, 400);
  assert.equal((await inject('POST', infer, bearer, { prompt: 'Hello', authorizeLocalModel: true, tools: [] })).statusCode, 400);
  assert.equal(calls.length, 0);
  const prompt = { prompt: 'Hello', maxTokens: 12, authorizeLocalModel: true };
  const response = await inject('POST', infer, bearer, prompt);
  assert.equal(response.statusCode, 200, response.body);
  assert.deepEqual(response.json().usage, { inputTokens: 5, outputTokens: 3 });
  assert.equal(response.json().text, 'Output from the HTTP fixture');
  assert.equal(calls[0]!.headers.authorization, undefined);
  assert.equal(calls[0]!.headers.cookie, undefined);
  assert.deepEqual(calls[0]!.data.messages, [{ role: 'user', content: 'Hello' }]);

  const create = async (headers: Record<string,string>, content: string) => {
    const created = await inject('POST', records, headers, { title: content, payload: { content } });
    assert.equal(created.statusCode, 201, created.body);
    return created.json();
  };
  const dog = await create(alice.headers, 'Canine');
  const database = await create(alice.headers, 'PostgreSQL');
  const privateNote = await create(bearer, 'Agent note');
  const indexRecord = (headers: Record<string,string>, row: { id: string; version: number }) =>
    inject('POST', index, headers, { recordId: row.id, version: row.version, authorizeLocalModel: true });
  assert.equal((await indexRecord(bob.headers, dog)).statusCode, 404);
  assert.equal((await indexRecord(alice.headers, privateNote)).statusCode, 404);
  for (const row of [dog, database]) assert.equal((await indexRecord(alice.headers, row)).statusCode, 200);
  assert.equal((await indexRecord(bearer, privateNote)).statusCode, 200);
  const query = { query: 'Dog', authorizeLocalModel: true };
  const ranked = await inject('POST', search, alice.headers, query);
  assert.deepEqual(ranked.json().matches.map((item: { id: string }) => item.id), [dog.id, database.id]);
  assert.deepEqual((await inject('POST', search, bearer, query)).json().matches.map((item: { id: string }) => item.id), [privateNote.id]);
  assert.deepEqual((await inject('POST', search, bob.headers, query)).json().matches, []);
  await db.agentosMemoryEmbedding.update({ where: { recordId: dog.id }, data: { revision: 'a'.repeat(64) } });
  assert.deepEqual((await inject('POST', search, alice.headers, query)).json().matches.map((item: { id: string }) => item.id), [database.id]);

  const hold = await create(alice.headers, 'Paused indexing');
  const pending = indexRecord(alice.headers, hold);
  try {
    await Promise.race([indexStarted, pending.then(res => {
      throw new Error('Expected indexing to reach the held model request, got HTTP ' + res.statusCode);
    })]);
    const edited = await inject('PUT', records + '/' + hold.id, alice.headers, {
      title: 'Edited', payload: { content: 'Edited' }, version: hold.version,
    });
    assert.equal(edited.statusCode, 200, edited.body);
  } finally { finishCall(); }
  assert.equal((await pending).statusCode, 409);
  assert.equal(await db.agentosMemoryEmbedding.count({ where: { recordId: hold.id } }), 0);
  assert.equal((await inject('DELETE', records + '/' + database.id, alice.headers, { version: database.version })).statusCode, 200);
  assert.equal(await db.agentosMemoryEmbedding.count({ where: { recordId: database.id } }), 0);
  const day = new Date().toISOString().slice(0, 10);
  await db.agentosModelQuota.update({ where: { ownerId: alice.id }, data: { day, count: 29 } });
  const proposals = await Promise.all([alice.headers, bearer].map(headers => inject('POST', infer, headers, prompt)));
  assert.deepEqual(proposals.map(reply => reply.statusCode).sort(), [200, 429]);
  assert.equal((await inject('POST', infer, bob.headers, prompt)).statusCode, 200);
  const restricted = await inject('PUT', '/agentos/agents/' + agent.id + '/permissions', alice.headers, { allowedSpaces: [] });
  assert.equal(restricted.statusCode, 200);
  assert.equal((await inject('POST', search, bearer, query)).statusCode, 403);
});
