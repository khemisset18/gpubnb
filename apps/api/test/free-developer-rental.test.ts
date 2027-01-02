import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import test from 'node:test';
import Fastify from 'fastify';
import { PrismaClient } from '@prisma/client';
import { setAdmissionRegistryForTests } from '../src/admission-authority.js';
import { buildFreeComputeStagingAllocator } from '../src/free-compute-staging-allocation.js';
import { releaseFinishedFreeDeveloperRentals } from '../src/free-developer-release.js';
import { registerFreeRentalRequestRoutes } from '../src/free-rental-request-routes.js';
import { FREE_COMPUTE_ACTIVATION_GRACE_MS } from '../src/free-rental-request-service.js';
import { DIGEST, EvidenceStore, fixtureRegistry, loaded, seed } from './admission-fixtures.js';

const url = process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const skip = !(process.env.NODE_ENV === 'test' && url?.hostname === 'localhost');

async function rental(run: (context: Awaited<ReturnType<typeof open>>) => Promise<void>, admitted = true) {
  const context = await open(admitted);
  try { await run(context); } finally { await context.close(); }
}
async function open(admitted: boolean) {
  const db = new PrismaClient(), registry = fixtureRegistry(new EvidenceStore()), s = await seed(db, randomUUID().slice(0, 8));
  if (admitted) {
    const { engines, images } = registry.profiles.OPEN;
    registry.profiles.EXPERIMENTAL.engines.push(engines.find(row => row.workspace === 'developer')!);
    registry.profiles.EXPERIMENTAL.images.push(images.find(row => row.workspace === 'developer')!);
  }
  setAdmissionRegistryForTests(loaded(registry));
  const app = Fastify();
  registerFreeRentalRequestRoutes(app, db, async request => ({ userId: String(request.headers['x-user']) }), s.machine.id,
    buildFreeComputeStagingAllocator({ NODE_ENV: 'production', FREE_COMPUTE_PUBLIC_ENABLED: 'true', SOLANA_CLUSTER: 'devnet', ALLOW_MAINNET: 'false',
      ESCROW_PROGRAM_ID: 'NOT_DEPLOYED_YET', STAGING_COMPUTE_MACHINE_ID: s.machine.id, STAGING_COMPUTE_IMAGE_DIGEST: DIGEST('open-compute') }));
  const call = async (method: 'GET' | 'POST' | 'PUT', path: string, user: string, payload?: object) => {
    const response = await app.inject({ method, url: path, headers: { 'x-user': user }, ...(payload ? { payload } : {}) });
    return { status: response.statusCode, body: response.json() };
  };
  await call('PUT', `/staging/free-rental-listings/${s.listing.id}/opt-in`, s.host.id, { enabled: true });
  const ask = (space?: string, user = s.renter.id, durationMinutes = 30) =>
    call('POST', `/staging/free-rental-listings/${s.listing.id}/requests`, user, { durationMinutes, ...(space ? { space } : {}) });
  const decide = (id: string) => call('POST', `/staging/free-rental-requests/${id}/decision`, s.host.id, { decision: 'ACCEPT' });
  const session = (bookingId: string) => db.workspaceSession.findFirstOrThrow({ where: { bookingId }, include: { booking: { include: { acceleratorAllocations: true } }, job: true, admissionDecision: true } });
  const holder = async () => (await db.miningResource.findUniqueOrThrow({ where: { acceleratorId: s.accelerator.id } })).activeRentalId;
  const finish = async (id: string, status: 'COMPLETED' | 'TIMED_OUT' | 'QUARANTINED') => {
    await db.job.updateMany({ where: { booking: { listingId: s.listing.id } }, data: { status: 'COMPLETED' } });
    await db.workspaceSession.update({ where: { id }, data: { status } });
  };
  const release = () => releaseFinishedFreeDeveloperRentals(db, s.machine.id);
  const close = async () => {
    await app.close();
    await db.freeGpuRentalRequest.deleteMany({ where: { listingId: s.listing.id } });
    await s.cleanup();
    await db.$disconnect();
    setAdmissionRegistryForTests(null);
  };
  return { db, s, call, ask, decide, session, holder, finish, release, close };
}

test('the owner accepts each VS Code renter once by hand; the next short rentals are automatic', { skip }, () => rental(async c => {
  // A yes for Compute is not the owner's word on running the renter's programs.
  const asked = await c.ask();
  assert.equal(asked.body.status, 'PENDING');
  const compute = await c.decide(asked.body.id);
  assert.equal(compute.body.status, 'ACCEPTED');
  await c.db.workspaceSession.updateMany({ where: { bookingId: compute.body.bookingId }, data: { status: 'COMPLETED' } });
  await c.db.booking.update({ where: { id: compute.body.bookingId }, data: { status: 'COMPLETED' } });
  await c.db.acceleratorAllocation.updateMany({ where: { bookingId: compute.body.bookingId }, data: { status: 'RELEASED' } });
  await c.db.miningResource.update({ where: { acceleratorId: c.s.accelerator.id }, data: { activeRentalId: null } });

  const first = await c.ask('developer');
  assert.equal(first.body.status, 'PENDING');
  assert.equal(await c.holder(), null);
  const accepted = await c.decide(first.body.id);
  assert.equal(accepted.body.status, 'ACCEPTED', JSON.stringify(accepted.body));
  assert.equal(accepted.body.acceptedAutomatically, false);
  await c.finish((await c.session(accepted.body.bookingId)).id, 'COMPLETED');
  assert.equal(await c.release(), 1);

  assert.equal((await c.ask('developer')).body.status, 'ACCEPTED');
  assert.equal((await c.ask('developer', c.s.other.id)).body.status, 'PENDING');
  assert.equal((await c.ask('developer', c.s.renter.id, 61)).body.status, 'PENDING');
}));

test('a VS Code rental costs nothing and prepares only the admitted image, on the held card', { skip }, () => rental(async c => {
  const view = await c.call('GET', '/staging/free-rental-requests', c.s.renter.id);
  assert.deepEqual(view.body.spaces, ['compute', 'developer']);
  const { body } = await c.decide((await c.ask('developer')).body.id);
  const row = await c.session(body.bookingId);
  assert.equal(row.booking.quotedLamports, 0n);
  assert.equal(await c.db.payment.count({ where: { bookingId: body.bookingId } }), 0);
  assert.equal(row.status, 'PREPARING');
  assert.equal(row.connectionType, 'GPUBNB_GATEWAY');
  assert.equal(row.admissionDecision!.imageDigest, DIGEST('open-developer'));
  assert.equal(row.job!.type, 'WORKSPACE_PREPARE');
  assert.equal(row.booking.expectedSeconds, 1800);
  assert.equal(row.expiresAt.getTime(), row.booking.startsAt.getTime() + FREE_COMPUTE_ACTIVATION_GRACE_MS);
  assert.equal(await c.holder(), row.id);
  assert.equal((await c.decide((await c.ask()).body.id)).body.error, 'time_slot_unavailable');
  const mine = (await c.call('GET', '/staging/free-rental-requests', c.s.renter.id)).body.requests.find((row: { space: string }) => row.space === 'developer');
  assert.deepEqual(mine.session, { id: row.id, status: 'PREPARING' });
}));

test('a machine whose driver hides the CUDA version needs a successful CUDA probe', { skip }, () => rental(async c => {
  const { body } = await c.ask('developer');
  const machine = (lastCudaProbeOk: boolean) => c.db.machine.update({ where: { id: c.s.machine.id }, data: { cudaVersion: null, lastCudaProbeOk } });
  await machine(false);
  assert.equal((await c.decide(body.id)).status, 409);
  await machine(true);
  assert.equal((await c.decide(body.id)).body.status, 'ACCEPTED');
}));

test('the card comes back only after the session has really ended', { skip }, () => rental(async c => {
  const { body } = await c.decide((await c.ask('developer')).body.id);
  const { id } = await c.session(body.bookingId);
  for (const status of ['PREPARING', 'READY', 'RUNNING', 'STOP_REQUESTED', 'STOPPING'] as const) {
    await c.db.workspaceSession.update({ where: { id }, data: { status } });
    assert.equal(await c.release(), 0, status);
  }
  await c.finish(id, 'TIMED_OUT');
  assert.equal(await c.release(), 1);
  assert.equal(await c.holder(), null);
  const row = await c.session(body.bookingId);
  assert.equal(row.booking.status, 'COMPLETED');
  assert.deepEqual(row.booking.acceleratorAllocations.map(item => item.status), ['RELEASED']);
  assert.equal(await c.release(), 0);
  assert.equal((await c.decide((await c.ask()).body.id)).body.status, 'ACCEPTED');
}));

test('the owner sees the name that a friend gives, beside the name of the account', { skip }, () => rental(async c => {
  const path = `/staging/free-rental-listings/${c.s.listing.id}/requests`, friend = c.s.renter.id;
  for (const name of ['', '   ', 'x'.repeat(41), 'a\u202eb', 'a\nb']) assert.equal((await c.call('POST', path, friend, { durationMinutes: 30, name })).status, 400);
  assert.equal((await c.call('POST', path, friend, { durationMinutes: 30, name: '  Léa (ta sœur) ' })).body.status, 'PENDING');
  const [seen] = (await c.call('GET', '/staging/free-rental-requests', c.s.host.id)).body.requests;
  assert.equal(seen.renterLabel, 'Léa (ta sœur)');
  assert.ok(seen.renterName);
}));

test('a space stopped while it was being prepared gives the card back once its cleanup is proven', { skip }, () => rental(async c => {
  const { body } = await c.decide((await c.ask('developer')).body.id);
  const { id, job } = await c.session(body.bookingId);
  const lease = (leaseExpiresAt: Date) => c.db.job.update({ where: { id: job!.id }, data: { status: 'CANCEL_REQUESTED', leaseExpiresAt } });
  await lease(new Date(Date.now() - 1000));
  assert.equal(await c.release(), 0, 'the session is still live');
  await c.db.workspaceSession.update({ where: { id }, data: { status: 'TIMED_OUT' } });
  assert.equal(await c.release(), 0, 'no cleanup proven');
  // Whoever asks meanwhile is told why, instead of a server error.
  const refused = await c.ask('developer');
  assert.equal(refused.status, 409);
  assert.equal(refused.body.error, 'time_slot_unavailable');
  await c.db.workspaceSessionEvent.create({ data: { sessionId: id, actorType: 'AGENT', actorId: c.s.machine.id, action: 'INTERACTIVE_CONNECTION_NEVER_ESTABLISHED' } });
  await lease(new Date(Date.now() + 60_000));
  assert.equal(await c.release(), 0, 'the agent may still be working');
  await lease(new Date(Date.now() - 1000));
  assert.equal(await c.release(), 1);
  assert.equal(await c.holder(), null);
  assert.equal((await c.session(body.bookingId)).job!.status, 'CANCELLED');
}));

test('an unproven cleanup keeps the card held until the owner has cleared the machine', { skip }, () => rental(async c => {
  const { body } = await c.decide((await c.ask('developer')).body.id);
  const { id } = await c.session(body.bookingId);
  await c.db.machine.update({ where: { id: c.s.machine.id }, data: { moderationStatus: 'QUARANTINED' } });
  await c.finish(id, 'QUARANTINED');
  assert.equal(await c.release(), 0);
  assert.equal(await c.holder(), id);
  await c.db.machine.update({ where: { id: c.s.machine.id }, data: { moderationStatus: 'CLEAR' } });
  assert.equal(await c.release(), 1);
  assert.equal(await c.holder(), null);
}));

test('without an admitted VS Code image nothing is offered and nothing is reserved', { skip }, () => rental(async c => {
  assert.deepEqual((await c.call('GET', '/staging/free-rental-requests', c.s.renter.id)).body.spaces, ['compute']);
  const asked = await c.ask('developer');
  const refused = await c.decide(asked.body.id);
  assert.deepEqual(refused, { status: 409, body: { error: 'free_compute_runtime_not_qualified' } });
  assert.equal(await c.holder(), null);
  assert.equal((await c.ask('desktop')).status, 400);
}, false));

test('each other work space prepares its own admitted image, needs the owner once, and gives the card back', { skip }, () => rental(async c => {
  const registry = fixtureRegistry(new EvidenceStore()), { engines, images } = registry.profiles.OPEN, lab = registry.profiles.EXPERIMENTAL;
  const editor = engines.find(row => row.workspace === 'developer')!, image = images.find(row => row.workspace === 'developer')!;
  const spaces = ['data', 'ai', 'video', 'audio', 'security-lab', 'gaming', 'cloud-desktop', 'creator', 'mobile', 'cad'];
  for (const workspace of spaces) {
    lab.engines.push({ ...editor, id: `lab-${workspace}`, workspace });
    // One image serves them all, as in the real registry.
    lab.images.push({ ...image, id: `lab-image-${workspace}`, workspace, engine: `lab-${workspace}` });
  }
  setAdmissionRegistryForTests(loaded(registry));
  assert.deepEqual((await c.call('GET', '/staging/free-rental-requests', c.s.renter.id)).body.spaces, ['compute', ...spaces]);
  assert.equal((await c.decide((await c.ask('developer')).body.id)).status, 409);
  await c.db.freeGpuRentalRequest.deleteMany({ where: { status: 'PENDING', listingId: c.s.listing.id } });
  for (const space of spaces) {
    const asked = (await c.ask(space)).body;
    // Every space uses the owner's Internet connection, so the owner says yes to each of them.
    assert.equal(asked.status, 'PENDING', `${space} ${JSON.stringify(asked)}`);
    const { body } = await c.decide(asked.id);
    assert.equal(body.status, 'ACCEPTED', `${space} ${JSON.stringify(body)}`);
    const row = await c.session(body.bookingId);
    assert.deepEqual(row.job!.parameters, { workspaceSlug: space, timeoutSeconds: 1200 });
    assert.equal(row.admissionDecision!.imageDigest, image.digest);
    assert.equal((row.resourceLimits as { networkAccess: string }).networkAccess, 'RESTRICTED');
    const [mine] = (await c.call('GET', '/staging/free-rental-requests', c.s.renter.id)).body.requests;
    assert.deepEqual([mine.space, mine.session.id], [space, row.id]);
    assert.equal(await c.holder(), row.id);
    await c.finish(row.id, 'COMPLETED');
    assert.equal(await c.release(), 1, space);
    assert.equal(await c.holder(), null);
  }
}));
