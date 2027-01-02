import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import test from 'node:test';
import Fastify from 'fastify';
import { PrismaClient } from '@prisma/client';
import { setAdmissionRegistryForTests } from '../src/admission-authority.js';
import { confirmComputeLocalRelease, recordComputeAgentReady, recordComputeCleanupEvidence } from '../src/compute-agent-readiness.js';
import { computeStagingGate } from '../src/compute-batch-contract.js';
import { reconcileStagingComputeStops, registerStagingComputeAssignments } from '../src/compute-work-assignments.js';
import { buildFreeComputeStagingAllocator } from '../src/free-compute-staging-allocation.js';
import { AUTOMATIC_ACCEPTANCE_MAX_MINUTES, registerFreeRentalRequestRoutes } from '../src/free-rental-request-routes.js';
import { FREE_COMPUTE_ACTIVATION_GRACE_MS } from '../src/free-rental-request-service.js';
import { fixtureRegistry, loaded, seed } from './admission-fixtures.js';

const url = process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const skip = !(process.env.NODE_ENV === 'test' && url?.hostname === 'localhost');

// Real PostgreSQL and the real routes; only the browser session, the signed agent
// request and the Redis lease are stand-ins.
async function rental(run: (context: Awaited<ReturnType<typeof open>>) => Promise<void>) {
  const context = await open();
  try { await run(context); } finally { await context.close(); }
}
async function open() {
  const db = new PrismaClient(), registry = fixtureRegistry(), s = await seed(db, randomUUID().slice(0, 8));
  const config = { NODE_ENV: 'production', FREE_COMPUTE_PUBLIC_ENABLED: 'true', SOLANA_CLUSTER: 'devnet', ALLOW_MAINNET: 'false',
    ESCROW_PROGRAM_ID: 'NOT_DEPLOYED_YET', STAGING_COMPUTE_MACHINE_ID: s.machine.id,
    STAGING_COMPUTE_IMAGE_DIGEST: registry.profiles.EXPERIMENTAL.images[0]!.digest };
  const gate = computeStagingGate(config)!;
  setAdmissionRegistryForTests(loaded(registry));
  const hardwareUuid = 'GPU-12345678-9abc-4def-b012-123456789abc';
  await db.accelerator.update({ where: { id: s.accelerator.id }, data: { hardwareUuid } });
  const resource = await db.miningResource.findUniqueOrThrow({ where: { acceleratorId: s.accelerator.id } });
  const lease = { live: null as null | { leaseId: string; holderId: string; idempotencyKey: string; fencingToken: string }, deleted: 0 };
  const redis = { async hgetall() { return lease.live ?? {}; }, async pttl() { return lease.live ? 30_000 : -2; },
    async eval() { lease.deleted += 1; return [0, 'MISSING']; } } as never;
  const app = Fastify();
  registerFreeRentalRequestRoutes(app, db, async request => ({ userId: String(request.headers['x-user']) }), s.machine.id, buildFreeComputeStagingAllocator(config));
  registerStagingComputeAssignments(app, db, gate, async () => true, redis);
  const call = async (method: 'GET' | 'POST' | 'PUT', path: string, user: string, payload?: object) => {
    const response = await app.inject({ method, url: path, headers: { 'x-user': user }, ...(payload ? { payload } : {}) });
    return { status: response.statusCode, body: response.json() };
  };
  const enabled = await call('PUT', `/staging/free-rental-listings/${s.listing.id}/opt-in`, s.host.id, { enabled: true });
  assert.equal(enabled.status, 200);
  async function accept(durationMinutes = 5) {
    const asked = await call('POST', `/staging/free-rental-listings/${s.listing.id}/requests`, s.renter.id, { durationMinutes });
    assert.equal(asked.status, 201, JSON.stringify(asked.body));
    // A short request that starts now needs no click once the owner has accepted this person; a longer one does.
    if (durationMinutes > AUTOMATIC_ACCEPTANCE_MAX_MINUTES) assert.equal(asked.body.status, 'PENDING');
    const decided = asked.body.status === 'ACCEPTED' ? asked
      : await call('POST', `/staging/free-rental-requests/${asked.body.id}/decision`, s.host.id, { decision: 'ACCEPT' });
    assert.ok(decided.status < 300, JSON.stringify(decided.body));
    return db.workspaceSession.findFirstOrThrow({ where: { bookingId: decided.body.bookingId }, include: { booking: true } });
  }
  const hold = (sessionId: string, fencingToken: string) => {
    lease.live = { leaseId: `lease_fixture_${fencingToken}`, holderId: `rental:${sessionId}`, idempotencyKey: 'fixture-key', fencingToken };
    return { resourceId: resource.id, holderId: `rental:${sessionId}`, leaseId: lease.live.leaseId, fencingToken };
  };
  const ready = (sessionId: string, held: ReturnType<typeof hold>) => recordComputeAgentReady(db, redis, gate, sessionId, { ...held, hardwareUuid,
    imageDigest: gate.digest, gpuQuiescent: true, proofResult: { operation: 'vector-add-i32', values: [3], gpuMemoryBytes: 12, containerCleaned: true } });
  const clean = (sessionId: string, held: ReturnType<typeof hold>) => ({ ...held, sessionId, runtimeAbsent: true as const, sessionStorageAbsent: true as const, gpuQuiescent: true as const });
  const status = async (id: string) => (await db.workspaceSession.findUniqueOrThrow({ where: { id } })).status;
  const holder = async () => (await db.miningResource.findUniqueOrThrow({ where: { id: resource.id } })).activeRentalId;
  const close = async () => {
    await app.close();
    await db.freeGpuRentalRequest.deleteMany({ where: { listingId: s.listing.id } });
    await s.cleanup();
    await db.$disconnect();
    setAdmissionRegistryForTests(null);
  };
  return { db, s, gate, redis, lease, call, accept, hold, ready, clean, status, holder, close };
}

test('a request without a date starts at the acceptance, with its full duration and room to open it', { skip }, () => rental(async c => {
  const session = await c.accept(30);
  const wait = session.booking.startsAt.getTime() - Date.now();
  assert.ok(wait > 0 && wait <= 10_000, `starts in ${wait} ms`);
  assert.equal(session.booking.endsAt.getTime() - session.booking.startsAt.getTime(), 30 * 60_000 + FREE_COMPUTE_ACTIVATION_GRACE_MS);
  assert.equal(session.booking.quotedLamports, 0n);
  const renter = await c.call('GET', '/staging/free-rental-requests', c.s.renter.id);
  assert.deepEqual(renter.body.requests[0].session, { id: session.id, status: 'PREPARING' });
  assert.equal(renter.body.requests[0].role, 'renter');
  assert.deepEqual(renter.body.listings, []);
  assert.deepEqual((await c.call('GET', '/staging/free-rental-requests', c.s.other.id)).body.requests, []);
  // The card is taken: a second immediate request reaches the owner, whose yes is refused and books nothing.
  const late = await c.call('POST', `/staging/free-rental-listings/${c.s.listing.id}/requests`, c.s.other.id, { durationMinutes: 5 });
  assert.equal(late.body.status, 'PENDING');
  const lateYes = await c.call('POST', `/staging/free-rental-requests/${late.body.id}/decision`, c.s.host.id, { decision: 'ACCEPT' });
  assert.deepEqual(lateYes, { status: 409, body: { error: 'time_slot_unavailable' } });
  assert.equal(await c.db.booking.count({ where: { listingId: c.s.listing.id } }), 1);
  // A long one waits for the owner; refusing its acceptance leaves it pending, unmoved.
  const second = await c.call('POST', `/staging/free-rental-listings/${c.s.listing.id}/requests`, c.s.other.id, { durationMinutes: 61 });
  assert.equal(second.body.status, 'PENDING');
  const refused = await c.call('POST', `/staging/free-rental-requests/${second.body.id}/decision`, c.s.host.id, { decision: 'ACCEPT' });
  assert.deepEqual(refused, { status: 409, body: { error: 'time_slot_unavailable' } });
  const untouched = await c.db.freeGpuRentalRequest.findUniqueOrThrow({ where: { id: second.body.id } });
  assert.equal(untouched.status, 'PENDING');
  assert.equal(untouched.startsAt.toISOString(), second.body.startsAt);
}));

test('a session nobody opens is stopped after the opening period, not held for its whole duration', { skip }, () => rental(async c => {
  const session = await c.accept(1600);
  await c.ready(session.id, c.hold(session.id, '1'));
  assert.equal(await c.status(session.id), 'READY');
  const end = session.booking.startsAt.getTime() + FREE_COMPUTE_ACTIVATION_GRACE_MS;
  await reconcileStagingComputeStops(c.db, c.gate, new Date(end - 1000));
  assert.equal(await c.status(session.id), 'READY');
  await reconcileStagingComputeStops(c.db, c.gate, new Date(end + 1000));
  assert.equal(await c.status(session.id), 'STOPPING');
  assert.equal(await c.holder(), session.id);
}));

test('a READY session that lost its lease must be proven again', { skip }, () => rental(async c => {
  const session = await c.accept();
  await c.ready(session.id, c.hold(session.id, '1'));
  const poll = async () => (await c.call('GET', `/agent/compute/${c.s.machine.id}/assignments`, 'agent')).body.assignments[0].phase;
  assert.equal(await poll(), 'READY');
  c.lease.live = null;
  assert.equal(await poll(), 'PREPARING');
  assert.equal(await c.ready(session.id, c.hold(session.id, '2')), true);
  assert.equal(await poll(), 'READY');
}));

test('cleanup follows a renewed lease of the same session only', { skip }, () => rental(async c => {
  const session = await c.accept();
  const old = c.hold(session.id, '1');
  await c.ready(session.id, old);
  await c.db.workspaceSession.update({ where: { id: session.id }, data: { status: 'STOP_REQUESTED' } });
  const renewed = c.hold(session.id, '2');
  assert.equal(await recordComputeCleanupEvidence(c.db, c.redis, c.gate, session.id, c.clean(session.id, old)), false);
  assert.equal(await recordComputeCleanupEvidence(c.db, c.redis, c.gate, session.id, { ...c.clean(session.id, renewed), resourceId: 'resource_other_card' }), false);
  assert.equal(await recordComputeCleanupEvidence(c.db, c.redis, c.gate, session.id, c.clean(session.id, renewed)), true);
  assert.equal(await c.holder(), session.id);
  const confirm = (held: typeof renewed) => confirmComputeLocalRelease(c.db, c.redis, c.gate, session.id, { ...c.clean(session.id, held), localClaimReleased: true });
  assert.deepEqual(await confirm(old), { accepted: false });
  c.lease.live = { leaseId: 'lease_someone_else', holderId: 'rental:another-session', idempotencyKey: 'other-key', fencingToken: '3' };
  assert.deepEqual(await confirm(renewed), { accepted: false });
  assert.equal(await c.holder(), session.id);
  c.lease.live = null; // Expired while the confirmation was travelling.
  assert.equal((await confirm(renewed)).accepted, true);
  assert.equal(await c.status(session.id), 'COMPLETED');
  assert.equal(await c.holder(), null);
}));

test('a session stopped before READY can be cleaned with the proof of the lease it holds', { skip }, () => rental(async c => {
  const session = await c.accept();
  await c.db.workspaceSession.update({ where: { id: session.id }, data: { status: 'STOP_REQUESTED' } });
  const held = c.hold(session.id, '1');
  assert.equal(await recordComputeCleanupEvidence(c.db, c.redis, c.gate, session.id, c.clean(session.id, held)), true);
  assert.equal((await confirmComputeLocalRelease(c.db, c.redis, c.gate, session.id, { ...c.clean(session.id, held), localClaimReleased: true })).accepted, true);
  assert.equal(await c.holder(), null);
}));

test('a host that disappears is quarantined once, keeps the card held, and may still prove its cleanup later', { skip }, () => rental(async c => {
  const session = await c.accept();
  const held = c.hold(session.id, '1');
  await c.ready(session.id, held);
  const late = new Date(session.expiresAt.getTime() + 601_000);
  await reconcileStagingComputeStops(c.db, c.gate, late);
  await reconcileStagingComputeStops(c.db, c.gate, late);
  const machine = () => c.db.machine.findUniqueOrThrow({ where: { id: c.s.machine.id } });
  assert.equal((await machine()).moderationStatus, 'QUARANTINED');
  assert.equal(await c.db.machineQuarantineEvent.count({ where: { machineId: c.s.machine.id } }), 1);
  assert.equal(await c.status(session.id), 'STOPPING');
  assert.equal(await c.holder(), session.id);
  assert.equal(await recordComputeCleanupEvidence(c.db, c.redis, c.gate, session.id, c.clean(session.id, held)), true);
  await confirmComputeLocalRelease(c.db, c.redis, c.gate, session.id, { ...c.clean(session.id, held), localClaimReleased: true });
  assert.equal(await c.holder(), null);
  // Releasing the card does not lift the quarantine: only the owner's diagnostic does.
  assert.equal((await machine()).moderationStatus, 'QUARANTINED');
}));
