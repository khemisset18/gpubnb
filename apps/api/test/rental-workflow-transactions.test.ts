import assert from 'node:assert/strict';
import test from 'node:test';
import { prepareComputeRental, stopRentalSession } from '../src/rental-workflow-transactions.js';
import { parseAdmissionRegistry } from '../src/admission-registry.js';
import { setAdmissionRegistryForTests } from '../src/admission-authority.js';

const evidence = { sha256: 'a'.repeat(64), uri: 'test:fixture' };
const emptyProfile = { commercial: true, hardware: [], drivers: [], engines: [], images: [] };
// The fixture GPU, its driver, the Compute engine and an Open image are qualified for
// the Open profile only.
function qualifyFixture() {
  setAdmissionRegistryForTests(parseAdmissionRegistry(Buffer.from(JSON.stringify({
    schema: 1,
    profiles: {
      OPEN: {
        commercial: true,
        hardware: [{ id: 'hw-fixture', vendor: 'NVIDIA', model: 'Fixture GPU', minVramMiB: 8192, evidence }],
        drivers: [{ id: 'drv-fixture', vendor: 'NVIDIA', version: '550.10', hardware: ['hw-fixture'], evidence }],
        engines: [{ id: 'engine-compute', workspace: 'compute', version: '1', hardware: ['hw-fixture'], drivers: ['drv-fixture'], evidence }],
        images: [{ id: 'image-compute', workspace: 'compute', engine: 'engine-compute', digest: `sha256:${'b'.repeat(64)}`, licences: { policy: 'open', report: evidence, grants: [] }, evidence }],
      },
      LICENSED: emptyProfile,
      EXPERIMENTAL: { ...emptyProfile, commercial: false },
    },
    revocations: [],
  })), null));
}
const fixtureAccelerator = { id: 'acc-fixture', vendor: 'NVIDIA', model: 'Fixture GPU', vramMiB: 16384, driverVersion: '550.10', status: 'RESERVED', moderationStatus: 'CLEAR' };

const ids = {
  booking: 'cm000000000000000000001',
  renter: 'cm000000000000000000002',
  listing: 'cm000000000000000000003',
  machine: 'cm000000000000000000004',
  workspace: 'cm000000000000000000005',
  session: 'cm000000000000000000006',
  job: 'cm000000000000000000007',
};

test('prepareComputeRental writes session, job, outbox and machine command in one transaction', async () => {
  const writes: string[] = [];
  const startsAt = new Date(Date.now() + 60_000);
  const endsAt = new Date(Date.now() + 3_600_000);
  const tx = {
    workspaceSession: {
      findFirst: async () => null,
      create: async () => ({
        id: ids.session,
        status: 'PREPARING',
        expiresAt: endsAt,
        resourceLimits: {},
        preparationProgress: 5,
        preparationStep: 'RESERVATION_CONFIRMED',
      }),
      update: async () => { writes.push('session.update'); return {}; },
    },
    booking: {
      findFirst: async () => ({
        id: ids.booking,
        buyerId: ids.renter,
        listingId: ids.listing,
        startsAt,
        endsAt,
        expectedSeconds: 1800,
        listing: { id: ids.listing, machineId: ids.machine },
      }),
      findUnique: async () => ({
        id: ids.booking, buyerId: ids.renter, listingId: ids.listing, endsAt, quotedLamports: 1_000_000n,
        admissionProfile: 'OPEN', admissionDecision: { revokedAt: null, expiresAt: endsAt },
      }),
    },
    machineWorkspace: {
      findFirst: async () => ({ id: ids.workspace, configuration: null }),
      findUnique: async () => ({ workspace: { slug: 'compute' } }),
    },
    acceleratorAllocation: {
      findMany: async () => [{ accelerator: fixtureAccelerator }],
    },
    admissionDecision: {
      create: async ({ data }: { data: { scope: string; imageDigest: string | null } }) => { writes.push(`admission.${data.scope}:${data.imageDigest}`); return { id: 'decision-launch' }; },
    },
    job: {
      create: async () => { writes.push('job.create'); return { id: ids.job }; },
    },
    $queryRaw: async () => [{ sequence: 1n }],
    $executeRaw: async (parts: TemplateStringsArray) => {
      const sql = parts.join('');
      writes.push(sql.includes('OutboxEvent') ? 'outbox' : sql.includes('MachineCommand') ? 'command' : 'sql');
      return 1;
    },
  };
  const db = { $transaction: async (handler: (value: typeof tx) => unknown) => handler(tx) };

  qualifyFixture();
  const result = await prepareComputeRental(db as never, ids.booking, ids.renter);

  assert.equal(result.id, ids.session);
  assert.deepEqual(writes, [`admission.LAUNCH:sha256:${'b'.repeat(64)}`, 'job.create', 'session.update', 'outbox', 'command']);
});

test('prepareComputeRental is idempotent for an existing renter session', async () => {
  let transactionWrites = 0;
  const startsAt = new Date(Date.now() + 60_000);
  const endsAt = new Date(Date.now() + 3_600_000);
  const existing = {
    id: ids.session,
    renterId: ids.renter,
    status: 'PREPARING',
    expiresAt: new Date(),
    resourceLimits: {},
    preparationProgress: 10,
    preparationStep: 'DOWNLOADING',
  };
  const tx = {
    booking: {
      findFirst: async () => ({
        id: ids.booking,
        buyerId: ids.renter,
        listingId: ids.listing,
        startsAt,
        endsAt,
        expectedSeconds: 1800,
        listing: { id: ids.listing, machineId: ids.machine },
      }),
    },
    machineWorkspace: {
      findFirst: async () => ({ id: ids.workspace, configuration: null }),
    },
    workspaceSession: { findFirst: async () => existing },
  };
  const db = {
    $transaction: async (handler: (value: typeof tx) => unknown) => {
      const result = await handler(tx);
      transactionWrites += 1;
      return result;
    },
  };

  const result = await prepareComputeRental(db as never, ids.booking, ids.renter);
  assert.equal(result.id, ids.session);
  assert.equal(transactionWrites, 1);
});

test('stopRentalSession atomically requests cancellation and emits a runtime-bound stop command', async () => {
  const writes: string[] = [];
  const values: unknown[] = [];
  const tx = {
    workspaceSession: {
      findFirst: async () => ({
        id: ids.session,
        renterId: ids.renter,
        jobId: ids.job,
        status: 'RUNNING',
        booking: {
          id: ids.booking,
          listingId: ids.listing,
          startsAt: new Date(Date.now() - 60_000),
          endsAt: new Date(Date.now() + 60_000),
        },
        machine: { id: ids.machine, ownerId: 'cm000000000000000000099' },
        machineWorkspace: { workspace: { slug: 'developer' } },
      }),
      update: async () => { writes.push('session.stop'); return {}; },
    },
    job: {
      updateMany: async () => { writes.push('job.cancel'); return { count: 1 }; },
    },
    $queryRaw: async () => [{ sequence: 2n }],
    $executeRaw: async (parts: TemplateStringsArray, ...parameters: unknown[]) => {
      const sql = parts.join('');
      values.push(...parameters);
      writes.push(sql.includes('OutboxEvent') ? 'outbox' : sql.includes('MachineCommand') ? 'command' : 'sql');
      return 1;
    },
  };
  const db = { $transaction: async (handler: (value: typeof tx) => unknown) => handler(tx) };

  const result = await stopRentalSession(db as never, ids.session, ids.renter);

  assert.equal(result.status, 'STOP_REQUESTED');
  assert.deepEqual(writes, ['session.stop', 'job.cancel', 'outbox', 'command']);
  assert(values.some((value) => typeof value === 'string' && value.includes('developer')));
});

test('prepareComputeRental retries the whole transaction after a serialization failure', async () => {
  const { Prisma } = await import('@prisma/client');
  const endsAt = new Date(Date.now() + 3_600_000);
  let attempts = 0;
  const conflict = new Prisma.PrismaClientKnownRequestError('write conflict', { code: 'P2034', clientVersion: 'test' });
  const tx = {
    workspaceSession: {
      findFirst: async () => ({ id: ids.session, renterId: ids.renter, status: 'PREPARING', expiresAt: endsAt, resourceLimits: {}, preparationProgress: 5, preparationStep: 'RESERVATION_CONFIRMED' }),
    },
    booking: {
      findFirst: async () => ({ id: ids.booking, buyerId: ids.renter, listingId: ids.listing, startsAt: new Date(), endsAt, expectedSeconds: 1800, listing: { id: ids.listing, machineId: ids.machine } }),
    },
    machineWorkspace: { findFirst: async () => ({ id: ids.workspace, configuration: null }) },
  };
  const db = {
    $transaction: async (handler: (value: typeof tx) => unknown, options?: { isolationLevel?: string }) => {
      attempts += 1;
      assert.equal(options?.isolationLevel, 'Serializable');
      if (attempts === 1) throw conflict;
      return handler(tx);
    },
  };
  const result = await prepareComputeRental(db as never, ids.booking, ids.renter);
  assert.equal(result.id, ids.session);
  assert.equal(attempts, 2);
});
