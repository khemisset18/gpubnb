import assert from 'node:assert/strict';
import { createHmac, randomBytes } from 'node:crypto';
import test from 'node:test';
import Fastify from 'fastify';
import cookie from '@fastify/cookie';
import { PrismaClient } from '@prisma/client';
import {
  openConnectorToken, parseConnectorKeyring, parseConnectorProfiles, projectConnectorResponse, sealConnectorToken,
  type ConnectorReader,
} from '../src/agentos-connectors.js';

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
const profile = { id: 'project', label: 'Approved project', url: 'https://api.example.com/v1/project', fields: ['name', 'active'] };
const bearerFixture = () => randomBytes(24).toString('base64url');
const keyFixture = () => randomBytes(32).toString('base64');
const keyringFixture = () => JSON.stringify({ active: 'current', keys: { current: keyFixture() } });

test('connector credentials authenticate the exact account, endpoint and version', () => {
  const old = keyFixture(), current = keyFixture();
  const initial = parseConnectorKeyring(JSON.stringify({ active: 'old', keys: { old } }), true)!;
  const rotated = parseConnectorKeyring(JSON.stringify({ active: 'current', keys: { current, old } }), true)!;
  const token = bearerFixture();
  const sealed = sealConnectorToken(initial, 'owner-a', profile, token);
  const next = sealConnectorToken(rotated, 'owner-a', profile, token);
  assert.equal(openConnectorToken(rotated, sealed), token);
  assert.equal(openConnectorToken(rotated, next), token);
  assert.notDeepEqual(sealed.nonce, next.nonce);
  assert.notDeepEqual(sealed.version, next.version);
  assert.ok(!Buffer.from(sealed.ciphertext).includes(token));
  for (const changed of [{ ownerId: 'owner-b' }, { endpointId: 'other' }, { endpointUrl: profile.url + '-old' },
    { version: next.version }, { keyId: next.keyId }, { tag: next.tag }, { projectionHash: 'other-fields' }]) {
    assert.throws(() => openConnectorToken(rotated, { ...sealed, ...changed }));
  }
  const retired = parseConnectorKeyring(JSON.stringify({ active: 'current', keys: { current } }), true)!;
  assert.throws(() => openConnectorToken(retired, sealed), /connector_credential_unavailable/);
  assert.throws(() => parseConnectorKeyring('', true), /invalid_agentos_connector_keyring/);
  assert.equal(parseConnectorKeyring('', false), null);
});

test('connector profile constrains upstream destinations and returned fields', () => {
  assert.deepEqual(parseConnectorProfiles(JSON.stringify([profile])), [profile]);
  for (const entries of [[profile, profile], [{ ...profile, fields: ['constructor'] }],
    [{ ...profile, url: 'http://api.example.com/v1/project' }], [{ ...profile, url: profile.url + '?extra=true' }]]) {
    assert.throws(() => parseConnectorProfiles(JSON.stringify(entries)), /invalid_agentos_connector_registry/);
  }
  const token = bearerFixture();
  assert.deepEqual(projectConnectorResponse(JSON.stringify({ name: 'Project', active: true, excluded: token }), profile.fields, token),
    { name: 'Project', active: true });
  for (const body of [{ name: token, active: true }, { name: 'Project', active: {} }, { name: 'Project' }]) {
    assert.throws(() => projectConnectorResponse(JSON.stringify(body), profile.fields, token), /invalid_connector_response/);
  }
});

test('connector reads use private rotated credentials, scoped grants and the shared quota', { skip: !hasLocalDb }, async t => {
  const storedConfig = [config.AGENTOS_COLLABORATION_ENABLED, config.AGENTOS_CONNECTORS_JSON,
    config.AGENTOS_CONNECTOR_KEYRING_JSON, config.AGENTOS_READ_ENDPOINTS_JSON] as const;
  config.AGENTOS_COLLABORATION_ENABLED = 'true';
  config.AGENTOS_CONNECTORS_JSON = JSON.stringify([profile]);
  config.AGENTOS_CONNECTOR_KEYRING_JSON = keyringFixture();
  config.AGENTOS_READ_ENDPOINTS_JSON = JSON.stringify([{ id: 'public', label: 'Public', url: 'https://api.example.com/v1/public', type: 'json' }]);
  const db = new PrismaClient();
  const sessions = new Map<string,string>(), users: string[] = [], applications: ReturnType<typeof Fastify>[] = [];
  const calls: Array<{url: string; token: string}> = [];
  let echoesSecret = false;
  const reader: ConnectorReader = async (endpoint, token) => {
    calls.push({ url: endpoint.url, token });
    return { text: JSON.stringify({ name: echoesSecret ? token : 'Projected project', active: true, excluded: 'Other field' }) };
  };
  const makeApp = async () => {
    const app = Fastify();
    applications.push(app);
    await app.register(cookie);
    registerAgentosRoutes(app, db, { get: async (key: string) => sessions.get(key) ?? null } as never,
      async () => ({ contentType: 'application/json', text: '{}', bytes: 2 }), reader);
    return app;
  };
  t.after(async () => {
    [config.AGENTOS_COLLABORATION_ENABLED, config.AGENTOS_CONNECTORS_JSON,
      config.AGENTOS_CONNECTOR_KEYRING_JSON, config.AGENTOS_READ_ENDPOINTS_JSON] = storedConfig;
    await Promise.all(applications.map(app => app.close()));
    try { await db.user.deleteMany({ where: { id: { in: users } } }); }
    finally { await db.$disconnect(); }
  });
  const app = await makeApp();
  const human = async () => {
    const name = 'connector-fixture-' + randomBytes(8).toString('hex');
    const user = await db.user.create({ data: { wallet: name, pseudonym: name } });
    users.push(user.id);
    const token = bearerFixture(), now = new Date().toISOString();
    const hash = createHmac('sha256', config.SESSION_SECRET).update(token).digest('hex');
    sessions.set('session:' + hash, JSON.stringify({ userId: user.id, wallet: user.wallet, createdAt: now, lastSeenAt: now }));
    return { id: user.id, headers: { cookie: config.SESSION_COOKIE_NAME + '=' + token } };
  };
  const send = (method: 'GET'|'POST'|'PUT'|'DELETE', url: string, headers: Record<string,string>, payload?: object) =>
    app.inject({ method, url, headers, ...(payload === undefined ? {} : { payload }) });
  const alice = await human(), bob = await human();
  const agent = async (owner: typeof alice, name: string) => {
    const created = await send('POST', '/agentos/agents', owner.headers, {
      name, description: '', authorizeCollaboration: true, allowedSpaces: ['tools'],
    });
    assert.equal(created.statusCode, 201);
    const { agent, token } = created.json();
    return { id: agent.id, headers: { authorization: 'Bearer ' + token } };
  };
  const worker = await agent(alice, 'Connector delegate'), foreign = await agent(bob, 'Other delegate');
  const root = '/agentos/workspaces/tools/connectors', route = root + '/project';
  const credential = (token: string, version: string | null) => ({ token, version, authorizeCredentialUse: true });
  const approval = { authorizeRead: true };
  const token = bearerFixture();
  assert.equal((await send('GET', root, {})).statusCode, 401);
  assert.equal((await send('PUT', route + '/credential', worker.headers, credential(token, null))).statusCode, 403);
  assert.equal((await send('PUT', route + '/credential', alice.headers, credential(worker.headers.authorization.slice(7), null))).statusCode, 400);
  assert.equal((await send('POST', route + '/read', alice.headers, approval)).statusCode, 404);
  const created = await send('PUT', route + '/credential', alice.headers, credential(token, null));
  assert.equal(created.statusCode, 200);
  const version = created.json().version;
  assert.ok(!created.body.includes(token));
  assert.equal(created.headers['cache-control'], 'no-store');
  const row = await db.agentosConnectorCredential.findUniqueOrThrow({ where: { ownerId_endpointId: { ownerId: alice.id, endpointId: profile.id } } });
  assert.ok(!Buffer.from(row.ciphertext).includes(token));
  assert.equal((await send('GET', root, bob.headers)).json().connectors[0].credential, null);
  assert.deepEqual((await send('GET', root, worker.headers)).json().connectors, []);
  assert.equal((await send('POST', route + '/read', worker.headers, approval)).statusCode, 404);
  assert.equal((await send('POST', route + '/read', alice.headers, { ...approval, url: profile.url })).statusCode, 400);
  const grant = (agentId: string, forVersion = version) => ({
    agentId, version: forVersion, minutes: 10, authorizeReadOnly: true,
  });
  assert.equal((await send('POST', route + '/grants', alice.headers, grant(foreign.id))).statusCode, 404);
  assert.equal((await send('POST', route + '/grants', alice.headers, grant(worker.id))).statusCode, 200);
  const discovered = await send('GET', root, worker.headers);
  assert.deepEqual(discovered.json().connectors, [profile]);
  const used = await send('POST', route + '/read', worker.headers, approval);
  assert.equal(used.statusCode, 200);
  assert.deepEqual(used.json().values, { name: 'Projected project', active: true });
  assert.equal(calls.length, 1);
  assert.equal(calls[0]?.url, profile.url);
  assert.ok(calls[0]?.token === token);
  assert.ok(!used.body.includes(token));
  assert.equal((await send('POST', route + '/read', foreign.headers, approval)).statusCode, 404);
  echoesSecret = true;
  const echo = await send('POST', route + '/read', worker.headers, approval);
  assert.equal(echo.statusCode, 502);
  assert.ok(!echo.body.includes(token));
  echoesSecret = false;

  const replacements = await Promise.all([bearerFixture(), bearerFixture()].map(value =>
    send('PUT', route + '/credential', alice.headers, credential(value, version))));
  assert.deepEqual(replacements.map(response => response.statusCode).sort(), [200, 409]);
  const updated = replacements.find(response => response.statusCode === 200)!.json();
  assert.equal(await db.agentosConnectorGrant.count({ where: { ownerId: alice.id } }), 0);
  assert.equal((await send('POST', route + '/read', worker.headers, approval)).statusCode, 404);
  assert.equal((await send('POST', route + '/grants', alice.headers, grant(worker.id))).statusCode, 409);
  assert.equal((await send('DELETE', route + '/credential', alice.headers, { version })).statusCode, 409);
  assert.equal((await send('POST', route + '/grants', alice.headers, grant(worker.id, updated.version))).statusCode, 200);
  assert.equal((await send('DELETE', route + '/grants/' + worker.id, bob.headers)).statusCode, 404);
  const day = new Date().toISOString().slice(0, 10);
  await db.agentosReadQuota.update({ where: { ownerId: alice.id }, data: { day, count: 29 } });
  const racers = await Promise.all([
    send('POST', route + '/read', worker.headers, approval),
    send('POST', '/agentos/workspaces/tools/read-endpoints/public/read', alice.headers, approval),
  ]);
  assert.deepEqual(racers.map(response => response.statusCode).sort(), [200, 429]);
  assert.equal((await send('DELETE', route + '/grants/' + worker.id, alice.headers)).statusCode, 200);
  assert.equal((await send('POST', route + '/read', worker.headers, approval)).statusCode, 404);

  const requestsBefore = calls.length;
  // A new destination or an expanded response projection requires fresh consent.
  for (const change of [{ url: profile.url + '-new' }, { fields: [...profile.fields, 'other'] }]) {
    config.AGENTOS_CONNECTORS_JSON = JSON.stringify([{ ...profile, ...change }]);
    const modified = await makeApp();
    assert.equal((await modified.inject({ method: 'POST', url: route + '/read', headers: alice.headers, payload: approval })).statusCode, 404);
  }
  assert.equal(calls.length, requestsBefore);
  config.AGENTOS_CONNECTORS_JSON = '[]';
  const retired = await makeApp();
  const list = await retired.inject({ url: root, headers: alice.headers });
  assert.deepEqual(list.json().retired, [{ id: 'project', version: updated.version }]);
  assert.equal((await retired.inject({ method: 'DELETE', url: route + '/credential', headers: alice.headers, payload: { version: updated.version } })).statusCode, 200);
  assert.equal(await db.agentosConnectorCredential.count({ where: { ownerId: alice.id } }), 0);
});
