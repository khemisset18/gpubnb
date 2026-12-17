// Direct API bypass attempts against the real API process: the server is started as
// it runs in production (src/server.ts, its own registry file, PostgreSQL, Redis) and
// is called over HTTP with a renter's session cookie, without the web client.
import assert from 'node:assert/strict';
import { spawn, type ChildProcess } from 'node:child_process';
import { createHmac, randomBytes, randomUUID } from 'node:crypto';
import { createServer } from 'node:net';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { PrismaClient } from '@prisma/client';
import { Redis } from 'ioredis';
import { revokeStaleAdmissions } from '../src/admission-authority.js';
import { EvidenceStore, fixtureRegistry, loaded, seed, writeRegistry } from './admission-fixtures.js';

const apiDir = join(dirname(fileURLToPath(import.meta.url)), '..');
const localDb = process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const runnable = process.env.NODE_ENV !== 'production' && localDb?.hostname === 'localhost' && Boolean(process.env.REDIS_URL);

const freePort = () => new Promise<number>((resolve, reject) => {
  const server = createServer();
  server.listen(0, '127.0.0.1', () => {
    const address = server.address();
    server.close(() => (address && typeof address === 'object' ? resolve(address.port) : reject(new Error('no port'))));
  });
});

async function startApi(env: Record<string, string>, log: string[]): Promise<{ child: ChildProcess; base: string }> {
  const port = await freePort();
  const child = spawn(process.execPath, ['--import', 'tsx', 'src/server.ts'], {
    cwd: apiDir, env: { ...process.env, ...env, PORT: String(port), API_BIND_HOST: '127.0.0.1' }, stdio: ['ignore', 'pipe', 'pipe'],
  });
  child.stdout!.on('data', chunk => log.push(String(chunk)));
  child.stderr!.on('data', chunk => log.push(String(chunk)));
  const base = `http://127.0.0.1:${port}`;
  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) throw new Error(`API exited with ${child.exitCode}:\n${log.join('').slice(-4000)}`);
    try {
      if ((await fetch(`${base}/health`)).ok) return { child, base };
    } catch { /* not listening yet */ }
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  child.kill('SIGKILL');
  throw new Error(`API did not start:\n${log.join('').slice(-4000)}`);
}

test('direct API calls cannot book or act on a rental that the admission registry does not qualify', { skip: !runnable, timeout: 240_000 }, async t => {
  const db = new PrismaClient();
  const redis = new Redis(process.env.REDIS_URL!);
  const suffix = randomBytes(6).toString('hex');
  const qualified = await seed(db, `q${suffix}`);
  const unqualified = await seed(db, `u${suffix}`, { model: 'Unqualified Fixture GPU' });
  const evidence = new EvidenceStore();
  const registry = fixtureRegistry(evidence);
  const registryPath = writeRegistry(registry, evidence);
  const sessionSecret = process.env.SESSION_SECRET ?? `admission-bypass-${randomBytes(16).toString('hex')}`;
  const log: string[] = [];
  const { child, base } = await startApi({
    NODE_ENV: 'test', ADMISSION_REGISTRY_PATH: registryPath, SESSION_SECRET: sessionSecret,
    INTERNAL_SERVICE_TOKEN: process.env.INTERNAL_SERVICE_TOKEN ?? randomBytes(24).toString('hex'),
    PLATFORM_WALLET: process.env.PLATFORM_WALLET ?? '11111111111111111111111111111111',
  }, log);
  const tokens: string[] = [];
  t.after(async () => {
    child.kill('SIGTERM');
    await new Promise(resolve => { child.once('exit', resolve); setTimeout(resolve, 10_000); });
    for (const token of tokens) await redis.del(`session:${createHmac('sha256', sessionSecret).update(token).digest('hex')}`);
    await qualified.cleanup();
    await unqualified.cleanup();
    await redis.quit();
    await db.$disconnect();
  });

  try {
    const login = async (userId: string, wallet: string) => {
      const token = randomBytes(32).toString('base64url');
      tokens.push(token);
      const now = new Date().toISOString();
      await redis.set(`session:${createHmac('sha256', sessionSecret).update(token).digest('hex')}`, JSON.stringify({ userId, wallet, createdAt: now, lastSeenAt: now }), 'EX', 900);
      return `gpubnb_session=${token}`;
    };
    const renter = await login(qualified.renter.id, qualified.renter.wallet);
    const stranger = await login(qualified.other.id, qualified.other.wallet);
    const call = async (method: string, path: string, cookie: string | null, body?: unknown) => {
      const response = await fetch(`${base}${path}`, {
        method, headers: { ...(cookie ? { cookie } : {}), ...(body === undefined ? {} : { 'content-type': 'application/json' }) },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      const text = await response.text();
      return { status: response.status, body: text ? JSON.parse(text) : null };
    };
    const window = () => ({ startsAt: new Date(Date.now() + 120_000).toISOString(), endsAt: new Date(Date.now() + 3_720_000).toISOString(), idempotencyKey: randomUUID() });
    const bookingsFor = (listingId: string) => db.booking.count({ where: { listingId } });

    // The profile is mandatory and limited to the three GPUbnb profiles.
    assert.equal((await call('POST', '/bookings', renter, { listingId: qualified.listing.id, ...window() })).status, 400);
    assert.equal((await call('POST', '/bookings', renter, { listingId: qualified.listing.id, admissionProfile: 'COMMERCIAL', ...window() })).status, 400);
    assert.equal((await call('POST', '/bookings', null, { listingId: qualified.listing.id, admissionProfile: 'OPEN', ...window() })).status, 401);

    // Hardware that is not in the registry cannot be booked under any profile.
    for (const admissionProfile of ['OPEN', 'LICENSED', 'EXPERIMENTAL']) {
      const denied = await call('POST', '/bookings', renter, { listingId: unqualified.listing.id, admissionProfile, ...window() });
      assert.equal(denied.status, 403, admissionProfile);
      assert.equal(denied.body.error, 'admission_denied');
      assert.ok(denied.body.reasons.includes('hardware_not_qualified'), JSON.stringify(denied.body));
    }
    assert.equal(await bookingsFor(unqualified.listing.id), 0);
    assert.equal(await db.admissionDecision.count({ where: { listingId: unqualified.listing.id } }), 0);

    // Experimental is never sold.
    const experimental = await call('POST', '/bookings', renter, { listingId: qualified.listing.id, admissionProfile: 'EXPERIMENTAL', ...window() });
    assert.deepEqual(experimental, { status: 403, body: { error: 'admission_denied', reasons: ['profile_not_commercial'] } });

    // Accelerators of another machine cannot be smuggled into a qualified listing.
    const smuggled = await call('POST', '/bookings', renter, { listingId: qualified.listing.id, admissionProfile: 'OPEN', acceleratorIds: [unqualified.accelerator.id], ...window() });
    assert.deepEqual(smuggled, { status: 403, body: { error: 'admission_denied', reasons: ['accelerator_not_in_listing_machine'] } });

    // The qualified hardware is admitted for Open; the decision is recorded server-side.
    const admitted = await call('POST', '/bookings', renter, { listingId: qualified.listing.id, admissionProfile: 'OPEN', ...window() });
    assert.equal(admitted.status, 200, JSON.stringify(admitted.body));
    assert.equal(admitted.body.admissionProfile, 'OPEN');
    const decision = await db.admissionDecision.findUniqueOrThrow({ where: { id: admitted.body.admissionDecisionId } });
    assert.deepEqual(decision.subject, { accelerators: [qualified.accelerator.id], hardware: ['hw-fixture'], drivers: ['drv-fixture'] });

    // A decision id copied into a request body grants nothing.
    const replayed = await call('POST', '/bookings', renter, { listingId: unqualified.listing.id, admissionProfile: 'OPEN', admissionDecisionId: decision.id, ...window() });
    assert.equal(replayed.status, 403);
    assert.equal(await bookingsFor(unqualified.listing.id), 0);

    // The driver is withdrawn from the registry: the sweep revokes the decision and every
    // route that would fund or launch the rental refuses it; ending it stays possible.
    const withdrawn = JSON.parse(JSON.stringify(registry));
    withdrawn.revocations.push({ id: 'drv-fixture', reason: 'driver regression', evidence: new EvidenceStore().cite('drv-regression') });
    await revokeStaleAdmissions(db, loaded(withdrawn));
    const bookingId = admitted.body.id as string;
    for (const path of [`/bookings/${bookingId}/confirm-deposit`, `/bookings/${bookingId}/payment-intent`, `/bookings/${bookingId}/workspace/developer`, `/bookings/${bookingId}/workspace/ai/access`, `/bookings/${bookingId}/workspace-sessions`]) {
      const refused = await call('POST', path, renter, {});
      assert.deepEqual(refused, { status: 403, body: { error: 'admission_denied', reasons: ['booking_admission_revoked'] } }, path);
      assert.deepEqual(await call('POST', path, stranger, {}), { status: 404, body: { error: 'booking_not_found' } }, path);
      assert.deepEqual(await call('POST', path, null, {}), { status: 401, body: { error: 'authentication_required' } }, path);
    }
    const cancelled = await call('POST', `/bookings/${bookingId}/cancel`, renter, {});
    assert.equal(cancelled.status, 200, JSON.stringify(cancelled.body));
    assert.equal((await db.booking.findUniqueOrThrow({ where: { id: bookingId } })).status, 'CANCELLED');
    // Writing to the database directly does not revive it either.
    await assert.rejects(db.booking.update({ where: { id: bookingId }, data: { status: 'FUNDED' } }), /booking_admission_required|cannot enter FUNDED|cannot transition/);
  } catch (error) {
    console.error(log.join('').slice(-6000));
    throw error;
  }
});
