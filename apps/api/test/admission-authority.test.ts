import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import Fastify from 'fastify';
import { PrismaClient, type Prisma } from '@prisma/client';
import { loadAdmissionRegistry, parseAdmissionRegistry, type AdmissionRegistry } from '../src/admission-registry.js';
import {
  AdmissionDeniedError, admitBooking, admitLaunch, decideBooking, decideLaunch, publicReasons, revokeStaleAdmissions,
  setAdmissionRegistryForTests, type AcceleratorSubject,
} from '../src/admission-authority.js';
import { admissionGuardedRoute, registerAdmissionGuard } from '../src/admission-guard.js';
import { allocateBookingResources } from '../src/resource-allocation-service.js';
import { bookingData, DIGEST, EvidenceStore, FIXTURE_GPU, fixtureRegistry, loaded, seed, writeRegistry, type Seeded } from './admission-fixtures.js';

const NOW = Date.parse('2026-12-13T12:00:00.000Z');
const gpu = (overrides: Partial<AcceleratorSubject> = {}): AcceleratorSubject => ({
  id: 'acc-1', vendor: FIXTURE_GPU.vendor, model: FIXTURE_GPU.model, vramMiB: FIXTURE_GPU.vramMiB,
  driverVersion: FIXTURE_GPU.driverVersion, status: 'AVAILABLE', moderationStatus: 'CLEAR', ...overrides,
});
const clone = (registry: AdmissionRegistry): AdmissionRegistry => JSON.parse(JSON.stringify(registry));
const reasonsOf = (outcome: { allowed: boolean; reasons: string[] }) => (assert.equal(outcome.allowed, false), publicReasons(outcome.reasons));

// ---------------------------------------------------------------------------
// Registry: only a complete, consistent, evidenced registry is trusted.
// ---------------------------------------------------------------------------

test('the registry shipped with the API is valid and qualifies nothing: every profile is denied', () => {
  const shipped = join(dirname(fileURLToPath(import.meta.url)), '..', 'admission', 'registry.json');
  const registry = loadAdmissionRegistry(shipped);
  assert.equal(registry.invalid, null);
  for (const profile of ['OPEN', 'LICENSED', 'EXPERIMENTAL']) {
    assert.deepEqual(reasonsOf(decideBooking(registry, profile, { accelerators: [gpu()], quotedLamports: 0n }, NOW)), ['hardware_not_qualified']);
    assert.deepEqual(reasonsOf(decideLaunch(registry, profile, { accelerators: [gpu()], quotedLamports: 0n, workspaceSlug: 'compute' }, NOW)), ['hardware_not_qualified']);
  }
});

test('a missing, unreadable or malformed registry denies everything', () => {
  const missing = loadAdmissionRegistry(join(tmpdir(), `absent-${randomBytes(6).toString('hex')}`, 'registry.json'));
  assert.equal(missing.invalid, 'registry_missing');
  assert.deepEqual(reasonsOf(decideBooking(missing, 'OPEN', { accelerators: [gpu()], quotedLamports: 1n }, NOW)), ['admission_registry_invalid']);
  assert.equal(parseAdmissionRegistry(Buffer.from('{not json'), null).invalid, 'registry_not_json');
  const extra = { ...fixtureRegistry(), trustProviderClaims: true };
  assert.equal(parseAdmissionRegistry(Buffer.from(JSON.stringify(extra)), null).invalid, 'registry_schema_invalid');
  const noEvidence = clone(fixtureRegistry());
  delete (noEvidence.profiles.OPEN.hardware[0] as Partial<typeof noEvidence.profiles.OPEN.hardware[0]>).evidence;
  assert.equal(parseAdmissionRegistry(Buffer.from(JSON.stringify(noEvidence)), null).invalid, 'registry_schema_invalid');
});

test('the registry refuses inconsistent profiles', () => {
  const invalid = (mutate: (registry: AdmissionRegistry) => void) => {
    const registry = clone(fixtureRegistry());
    mutate(registry);
    return parseAdmissionRegistry(Buffer.from(JSON.stringify(registry)), null).invalid;
  };
  assert.equal(invalid(r => { r.profiles.EXPERIMENTAL.commercial = true; }), 'experimental_profile_cannot_be_commercial');
  assert.equal(invalid(r => { r.profiles.OPEN.images[0]!.licences.grants = clone(fixtureRegistry()).profiles.LICENSED.images[0]!.licences.grants; }), 'open_image_requires_open_licences_only');
  assert.equal(invalid(r => { r.profiles.OPEN.images[0]!.licences.policy = 'licensed'; }), 'open_image_requires_open_licences_only');
  assert.equal(invalid(r => { r.profiles.LICENSED.images[0]!.licences.policy = 'evaluation'; }), 'licensed_image_cannot_use_evaluation_licences');
  assert.equal(invalid(r => { r.profiles.LICENSED.images[0]!.licences.grants[0]!.scopes = ['redistribution']; }), 'grant_without_commercial_hosting_in_LICENSED');
  assert.equal(invalid(r => { r.profiles.OPEN.drivers[0]!.hardware = ['hw-unknown']; }), 'driver_references_unknown_hardware_in_OPEN');
  assert.equal(invalid(r => { r.profiles.OPEN.engines[0]!.drivers = ['drv-unknown']; }), 'engine_references_unknown_entry_in_OPEN');
  assert.equal(invalid(r => { r.profiles.OPEN.images[0]!.engine = 'engine-developer'; }), 'image_references_unknown_engine_in_OPEN');
  assert.equal(invalid(r => { r.profiles.OPEN.hardware.push({ ...r.profiles.OPEN.hardware[0]! }); }), 'duplicate_id_in_OPEN');
});

test('every cited evidence document must be present with the cited SHA-256', () => {
  const evidence = new EvidenceStore();
  const registry = fixtureRegistry(evidence);
  const path = writeRegistry(registry, evidence);
  assert.equal(loadAdmissionRegistry(path).invalid, null);
  const [first] = [...evidence.documents.keys()];
  writeFileSync(join(dirname(path), 'evidence', first!), 'tampered evidence\n');
  assert.equal(loadAdmissionRegistry(path).invalid, `evidence_missing:${first}`);
  const bare = mkdtempSync(join(tmpdir(), 'gpubnb-admission-bare-'));
  writeFileSync(join(bare, 'registry.json'), JSON.stringify(registry));
  assert.match(String(loadAdmissionRegistry(join(bare, 'registry.json')).invalid), /^evidence_missing:/);
});

// ---------------------------------------------------------------------------
// Decisions: hardware, driver, engine, image and licences, per profile.
// ---------------------------------------------------------------------------

test('a booking is admitted only for qualified, usable, unmoderated hardware with a qualified driver', () => {
  const registry = loaded(fixtureRegistry());
  const allowed = decideBooking(registry, 'OPEN', { accelerators: [gpu()], quotedLamports: 1_000n }, NOW);
  assert.deepEqual(allowed, { allowed: true, reasons: [], bound: { hardware: ['hw-fixture'], drivers: ['drv-fixture'] } });
  const deny = (accelerator: Partial<AcceleratorSubject>) => reasonsOf(decideBooking(registry, 'OPEN', { accelerators: [gpu(accelerator)], quotedLamports: 1_000n }, NOW));
  assert.deepEqual(deny({ model: 'Unknown GPU' }), ['hardware_not_qualified']);
  assert.deepEqual(deny({ vendor: 'AMD' }), ['hardware_not_qualified']);
  assert.deepEqual(deny({ vramMiB: 8_192 }), ['hardware_not_qualified']);
  assert.deepEqual(deny({ driverVersion: '550.54.14' }), ['driver_not_qualified']);
  assert.deepEqual(deny({ driverVersion: null }), ['driver_not_qualified']);
  assert.deepEqual(deny({ status: 'QUARANTINED' }), ['accelerator_not_usable']);
  assert.deepEqual(deny({ status: 'RETIRED' }), ['accelerator_not_usable']);
  assert.deepEqual(deny({ moderationStatus: 'SUSPENDED' }), ['accelerator_moderated']);
  // Model and vendor names are compared without case or spacing differences only.
  assert.equal(decideBooking(registry, 'OPEN', { accelerators: [gpu({ model: '  gpubnb   fixture gpu ' })], quotedLamports: 1n }, NOW).allowed, true);
  // Every accelerator of the booking must be qualified, not just one.
  assert.deepEqual(reasonsOf(decideBooking(registry, 'OPEN', { accelerators: [gpu(), gpu({ id: 'acc-2', model: 'Unknown GPU' })], quotedLamports: 1n }, NOW)), ['hardware_not_qualified']);
  assert.deepEqual(reasonsOf(decideBooking(registry, 'OPEN', { accelerators: [], quotedLamports: 1n }, NOW)), ['no_accelerator_inventory']);
  assert.deepEqual(reasonsOf(decideBooking(registry, 'COMMERCIAL', { accelerators: [gpu()], quotedLamports: 1n }, NOW)), ['profile_unknown']);
  // Reason codes sent to clients do not carry internal identifiers.
  assert.deepEqual(decideBooking(registry, 'OPEN', { accelerators: [gpu({ id: 'acc-secret', model: 'x' })], quotedLamports: 1n }, NOW).reasons, ['hardware_not_qualified:acc-secret']);
});

test('profiles are separate: qualification in one profile does not admit another', () => {
  const registry = clone(fixtureRegistry());
  registry.profiles.LICENSED = { commercial: true, hardware: [], drivers: [], engines: [], images: [] };
  assert.equal(decideBooking(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: 1n }, NOW).allowed, true);
  assert.deepEqual(reasonsOf(decideBooking(loaded(registry), 'LICENSED', { accelerators: [gpu()], quotedLamports: 1n }, NOW)), ['hardware_not_qualified']);
});

test('the Experimental profile is never commercial', () => {
  const registry = loaded(fixtureRegistry());
  assert.equal(decideBooking(registry, 'EXPERIMENTAL', { accelerators: [gpu()], quotedLamports: 0n }, NOW).allowed, true);
  assert.deepEqual(reasonsOf(decideBooking(registry, 'EXPERIMENTAL', { accelerators: [gpu()], quotedLamports: 1n }, NOW)), ['profile_not_commercial']);
  assert.deepEqual(reasonsOf(decideLaunch(registry, 'EXPERIMENTAL', { accelerators: [gpu()], quotedLamports: 1n, workspaceSlug: 'compute' }, NOW)), ['profile_not_commercial']);
});

test('hardware with no qualified engine and image for its profile cannot be booked', () => {
  const registry = clone(fixtureRegistry());
  registry.profiles.OPEN.images = [];
  assert.deepEqual(reasonsOf(decideBooking(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: 1n }, NOW)), ['no_qualified_workspace_for_hardware']);
});

test('a launch needs an engine for the workspace, the hardware and the driver, and an image with valid licences', () => {
  const registry = loaded(fixtureRegistry());
  const launch = (profile: string, workspaceSlug: string, reg = registry, now = NOW) => decideLaunch(reg, profile, { accelerators: [gpu()], quotedLamports: 1n, workspaceSlug }, now);
  const open = launch('OPEN', 'developer');
  assert.equal(open.allowed, true);
  assert.equal(open.allowed && open.bound.imageDigest, DIGEST('open-developer'));
  assert.deepEqual(reasonsOf(launch('OPEN', 'gaming')), ['engine_not_qualified']);
  assert.deepEqual(reasonsOf(launch('LICENSED', 'developer')), ['engine_not_qualified']);
  const licensed = launch('LICENSED', 'compute');
  assert.equal(licensed.allowed && licensed.bound.imageDigest, DIGEST('licensed-compute'));
  // The licence grant expires: the image is no longer admissible for Licensed.
  assert.deepEqual(reasonsOf(launch('LICENSED', 'compute', registry, Date.parse('2099-01-01T00:00:00.000Z'))), ['image_or_licence_not_qualified']);
  // An engine qualified for other drivers does not cover this one.
  const narrowed = clone(fixtureRegistry());
  narrowed.profiles.OPEN.drivers.push({ ...narrowed.profiles.OPEN.drivers[0]!, id: 'drv-other', version: '560.1' });
  narrowed.profiles.OPEN.engines = narrowed.profiles.OPEN.engines.map(engine => ({ ...engine, drivers: ['drv-other'] }));
  assert.deepEqual(reasonsOf(launch('OPEN', 'compute', loaded(narrowed))), ['engine_not_qualified']);
});

test('revocations withdraw hardware, drivers, engines and images', () => {
  for (const [id, expected] of [['hw-fixture', 'revoked'], ['drv-fixture', 'revoked'], ['engine-compute', 'engine_not_qualified'], ['image-compute', 'image_or_licence_not_qualified']] as const) {
    const registry = clone(fixtureRegistry());
    registry.revocations.push({ id, reason: 'fixture withdrawal', evidence: new EvidenceStore().cite(`revoke-${id}`) });
    assert.deepEqual(reasonsOf(decideLaunch(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: 1n, workspaceSlug: 'compute' }, NOW)), [expected], id);
  }
});

test('the guard covers every mutating booking and session route except those that end a rental', () => {
  const guarded = [
    'POST /bookings/:id/confirm-deposit', 'POST /bookings/:id/payment-intent', 'POST /bookings/:bookingId/workspace/developer',
    'POST /bookings/:bookingId/workspace/ai/access', 'POST /bookings/:bookingId/workspace-sessions', 'POST /bookings/:bookingId/workspace/retry',
    'POST /workspace-sessions/:id/start', 'PUT /bookings/:id/anything-new', 'PATCH /bookings/:bookingId', 'DELETE /workspace-sessions/:id',
  ];
  for (const route of guarded) assert.equal(admissionGuardedRoute(...(route.split(' ') as [string, string])), true, route);
  const open = ['POST /bookings/:id/cancel', 'POST /workspace-sessions/:id/stop', 'GET /bookings/:bookingId/workspace', 'GET /workspace-sessions/:id', 'POST /bookings'];
  for (const route of open) assert.equal(admissionGuardedRoute(...(route.split(' ') as [string, string])), false, route);
});

// ---------------------------------------------------------------------------
// Database: the triggers refuse whatever the application did not admit.
// ---------------------------------------------------------------------------

const localDb = process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const hasLocalTestDb = process.env.NODE_ENV !== 'production' && localDb?.hostname === 'localhost';

const decision = (db: PrismaClient, s: Seeded, extra: Partial<Prisma.AdmissionDecisionUncheckedCreateInput> = {}) => db.admissionDecision.create({ data: {
  scope: 'BOOKING', profile: 'OPEN', buyerId: s.renter.id, listingId: s.listing.id, registrySha256: 'a'.repeat(64), subject: {},
  expiresAt: new Date(Date.now() + 3_600_000), ...extra,
} });
const rejects = (promise: Promise<unknown>, code: string) => assert.rejects(promise, (error: unknown) => String((error as Error).message).includes(code));

function withDb(name: string, run: (db: PrismaClient, s: Seeded, suffix: string) => Promise<void>) {
  test(name, { skip: !hasLocalTestDb }, async () => {
    const db = new PrismaClient();
    const suffix = randomBytes(6).toString('hex');
    const s = await seed(db, suffix);
    setAdmissionRegistryForTests(loaded(fixtureRegistry()));
    try {
      await run(db, s, suffix);
    } finally {
      setAdmissionRegistryForTests(null);
      await s.cleanup();
      await db.$disconnect();
    }
  });
}

withDb('a booking cannot be inserted without a matching, live booking decision', async (db, s, suffix) => {
  await rejects(db.booking.create({ data: bookingData(s, suffix) }), 'booking_admission_required');
  await rejects(db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN' }) }), 'booking_admission_required');
  const forOther = await decision(db, s, { buyerId: s.other.id });
  await rejects(db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: forOther.id }) }), 'booking_admission_required');
  const otherListing = await decision(db, s, { listingId: 'cm0000000000000000000none' });
  await rejects(db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: otherListing.id }) }), 'booking_admission_required');
  const open = await decision(db, s);
  await rejects(db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'LICENSED', admissionDecisionId: open.id }) }), 'booking_admission_required');
  const launch = await decision(db, s, { scope: 'LAUNCH', bookingId: 'cm0000000000000000000none', machineWorkspaceId: s.machineWorkspace.id, workspaceSlug: 'developer', imageDigest: DIGEST('x') });
  await rejects(db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: launch.id }) }), 'booking_admission_required');
  const expired = await decision(db, s, { createdAt: new Date(Date.now() - 120_000), expiresAt: new Date(Date.now() - 60_000) });
  await rejects(db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: expired.id }) }), 'booking_admission_required');
  const stale = await decision(db, s, { createdAt: new Date(Date.now() - 11 * 60_000) });
  await rejects(db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: stale.id }) }), 'booking_admission_stale');
  const revoked = await decision(db, s);
  await db.admissionDecision.update({ where: { id: revoked.id }, data: { revokedAt: new Date(), revocationReason: 'test' } });
  await rejects(db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: revoked.id }) }), 'booking_admission_required');
  // Raw SQL is held to the same rule as the ORM.
  await rejects(db.$executeRawUnsafe(`INSERT INTO "Booking" ("id","buyerId","listingId","idempotencyKey","startsAt","endsAt","quotedLamports","expectedSeconds","status") VALUES ('raw_${suffix}','${s.renter.id}','${s.listing.id}','raw_${suffix}',now()+interval '1 minute',now()+interval '1 hour',1000000,3600,'AWAITING_DEPOSIT')`), 'booking_admission_required');
  // The right decision admits exactly one booking.
  const good = await decision(db, s);
  const booking = await db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: good.id }) });
  assert.equal(booking.admissionDecisionId, good.id);
  await rejects(db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: good.id, startsAt: new Date(Date.now() + 7_200_000), endsAt: new Date(Date.now() + 9_000_000) }) }), 'Unique constraint');
});

withDb('decisions are append-only and a booking keeps its admission; a revoked booking can only end', async (db, s, suffix) => {
  const good = await decision(db, s);
  const booking = await db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: good.id }) });
  await allocateBookingResources(db, { bookingId: booking.id, buyerId: s.renter.id });
  await rejects(db.admissionDecision.update({ where: { id: good.id }, data: { profile: 'LICENSED' } }), 'admission_decision_immutable');
  await rejects(db.admissionDecision.update({ where: { id: good.id }, data: { expiresAt: new Date(Date.now() + 365 * 86_400_000) } }), 'admission_decision_immutable');
  await rejects(db.admissionDecision.delete({ where: { id: good.id } }), 'admission_decision_immutable');
  await rejects(db.booking.update({ where: { id: booking.id }, data: { admissionProfile: 'LICENSED' } }), 'booking_admission_immutable');
  await rejects(db.booking.update({ where: { id: booking.id }, data: { admissionDecisionId: null } }), 'booking_admission_immutable');
  await rejects(db.booking.update({ where: { id: booking.id }, data: { buyerId: s.other.id } }), 'booking_admission_immutable');
  await db.admissionDecision.update({ where: { id: good.id }, data: { revokedAt: new Date(), revocationReason: 'hardware withdrawn' } });
  await rejects(db.admissionDecision.update({ where: { id: good.id }, data: { revokedAt: null } }), 'admission_decision_immutable');
  for (const status of ['FUNDED', 'STARTING', 'ACTIVE'] as const) {
    await rejects(db.booking.update({ where: { id: booking.id }, data: { status } }), 'booking_admission_required');
  }
  const cancelled = await db.booking.update({ where: { id: booking.id }, data: { status: 'CANCELLED' } });
  assert.equal(cancelled.status, 'CANCELLED');
});

withDb('a workspace session needs its own launch decision for the same booking, workspace and renter', async (db, s, suffix) => {
  const bookingDecision = await decision(db, s);
  const booking = await db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: bookingDecision.id }) });
  const session = (admissionDecisionId?: string, extra: Partial<Prisma.WorkspaceSessionUncheckedCreateInput> = {}) => db.workspaceSession.create({ data: {
    bookingId: booking.id, renterId: s.renter.id, machineId: s.machine.id, machineWorkspaceId: s.machineWorkspace.id, status: 'PREPARING',
    isolationType: 'DOCKER', resourceLimits: {}, expiresAt: booking.endsAt, ...(admissionDecisionId ? { admissionDecisionId } : {}), ...extra,
  } });
  const launch = (extra: Partial<Prisma.AdmissionDecisionUncheckedCreateInput> = {}) => decision(db, s, {
    scope: 'LAUNCH', bookingId: booking.id, machineWorkspaceId: s.machineWorkspace.id, workspaceSlug: 'developer', imageDigest: DIGEST('open-developer'), ...extra,
  });
  await rejects(session(), 'session_admission_required');
  await rejects(session(bookingDecision.id), 'session_admission_required');
  await rejects(session((await launch({ workspaceSlug: 'compute' })).id), 'session_admission_required');
  await rejects(session((await launch({ buyerId: s.other.id })).id), 'session_admission_required');
  await rejects(session((await launch({ profile: 'EXPERIMENTAL' })).id), 'session_admission_required');
  // Any inserted row needs a decision, whatever its status.
  await rejects(session(undefined, { status: 'COMPLETED' }), 'session_admission_required');
  const valid = await launch();
  const created = await session(valid.id);
  assert.equal(created.admissionDecisionId, valid.id);
  await rejects(session(valid.id), 'Unique constraint');
  // Once the booking admission is revoked, the session cannot (re)enter an active state.
  await db.workspaceSession.update({ where: { id: created.id }, data: { status: 'STOP_REQUESTED' } });
  await db.admissionDecision.update({ where: { id: bookingDecision.id }, data: { revokedAt: new Date(), revocationReason: 'test' } });
  await rejects(db.workspaceSession.update({ where: { id: created.id }, data: { status: 'READY' } }), 'session_admission_required');
  await rejects(db.workspaceSession.update({ where: { id: created.id }, data: { machineWorkspaceId: s.machineWorkspace.id, admissionDecisionId: null } }), 'session_admission_immutable');
});

withDb('admitBooking and admitLaunch record what they checked, and refuse what is not qualified', async (db, s, suffix) => {
  const endsAt = new Date(Date.now() + 3_660_000);
  const decisionId = await db.$transaction(tx => admitBooking(tx, { profile: 'OPEN', buyerId: s.renter.id, listingId: s.listing.id, quotedLamports: 1_000_000n, endsAt }));
  const stored = await db.admissionDecision.findUniqueOrThrow({ where: { id: decisionId } });
  assert.equal(stored.scope, 'BOOKING');
  assert.equal(stored.registrySha256, loaded(fixtureRegistry()).sha256);
  assert.deepEqual(stored.subject, { accelerators: [s.accelerator.id], hardware: ['hw-fixture'], drivers: ['drv-fixture'] });
  const booking = await db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: decisionId, endsAt }) });
  const launchId = await db.$transaction(tx => admitLaunch(tx, { bookingId: booking.id, machineWorkspaceId: s.machineWorkspace.id }));
  const launch = await db.admissionDecision.findUniqueOrThrow({ where: { id: launchId } });
  assert.equal(launch.imageDigest, DIGEST('open-developer'));
  assert.equal(launch.workspaceSlug, 'developer');
  // Licensed is not qualified for this listing's engine set: nothing is recorded.
  const before = await db.admissionDecision.count({ where: { listingId: s.listing.id } });
  await assert.rejects(db.$transaction(tx => admitBooking(tx, { profile: 'EXPERIMENTAL', buyerId: s.renter.id, listingId: s.listing.id, quotedLamports: 1n, endsAt })), (error: unknown) => error instanceof AdmissionDeniedError && error.reasons.includes('profile_not_commercial'));
  await db.accelerator.update({ where: { id: s.accelerator.id }, data: { driverVersion: '999.1' } });
  await assert.rejects(db.$transaction(tx => admitBooking(tx, { profile: 'OPEN', buyerId: s.renter.id, listingId: s.listing.id, quotedLamports: 1n, endsAt })), (error: unknown) => error instanceof AdmissionDeniedError && error.reasons.some(item => item.startsWith('driver_not_qualified')));
  await assert.rejects(db.$transaction(tx => admitLaunch(tx, { bookingId: booking.id, machineWorkspaceId: s.machineWorkspace.id })), AdmissionDeniedError);
  assert.equal(await db.admissionDecision.count({ where: { listingId: s.listing.id } }), before);
  // Accelerators named by the renter must belong to the listing's machine.
  await db.accelerator.update({ where: { id: s.accelerator.id }, data: { driverVersion: FIXTURE_GPU.driverVersion } });
  await assert.rejects(db.$transaction(tx => admitBooking(tx, { profile: 'OPEN', buyerId: s.renter.id, listingId: s.listing.id, acceleratorIds: ['cm0000000000000000000none'], quotedLamports: 1n, endsAt })), (error: unknown) => error instanceof AdmissionDeniedError && error.reasons.includes('accelerator_not_in_listing_machine'));
});

withDb('the revocation sweep withdraws stale decisions and stops their sessions', async (db, s, suffix) => {
  const endsAt = new Date(Date.now() + 3_660_000);
  const decisionId = await db.$transaction(tx => admitBooking(tx, { profile: 'OPEN', buyerId: s.renter.id, listingId: s.listing.id, quotedLamports: 1_000_000n, endsAt }));
  const booking = await db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: decisionId, endsAt }) });
  await allocateBookingResources(db, { bookingId: booking.id, buyerId: s.renter.id });
  const launchId = await db.$transaction(tx => admitLaunch(tx, { bookingId: booking.id, machineWorkspaceId: s.machineWorkspace.id }));
  const session = await db.workspaceSession.create({ data: {
    bookingId: booking.id, renterId: s.renter.id, machineId: s.machine.id, machineWorkspaceId: s.machineWorkspace.id, status: 'PREPARING',
    isolationType: 'DOCKER', resourceLimits: {}, expiresAt: endsAt, admissionDecisionId: launchId,
  } });
  const unchanged = await revokeStaleAdmissions(db, loaded(fixtureRegistry()));
  assert.equal((await db.admissionDecision.findUniqueOrThrow({ where: { id: decisionId } })).revokedAt, null);
  assert.ok(unchanged.checked >= 2);
  const withdrawn = clone(fixtureRegistry());
  withdrawn.revocations.push({ id: 'drv-fixture', reason: 'driver regression', evidence: new EvidenceStore().cite('drv-regression') });
  await revokeStaleAdmissions(db, loaded(withdrawn));
  const bookingDecision = await db.admissionDecision.findUniqueOrThrow({ where: { id: decisionId } });
  const launchDecision = await db.admissionDecision.findUniqueOrThrow({ where: { id: launchId } });
  assert.ok(bookingDecision.revokedAt && launchDecision.revokedAt);
  assert.match(String(launchDecision.revocationReason), /revoked:drv-fixture/);
  const stopped = await db.workspaceSession.findUniqueOrThrow({ where: { id: session.id } });
  assert.equal(stopped.status, 'STOP_REQUESTED');
  assert.equal(stopped.terminationReason, 'SECURITY_POLICY');
  await rejects(db.booking.update({ where: { id: booking.id }, data: { status: 'FUNDED' } }), 'booking_admission_required');
});

withDb('the route guard refuses routes added later, lets a revoked rental end, and resolves sessions to their booking', async (db, s, suffix) => {
  const app = Fastify();
  registerAdmissionGuard(app, db, async request => (request.headers['x-test-user'] as string | undefined) ?? null);
  const ok = async () => ({ ok: true });
  app.post('/bookings/:bookingId/feature-added-later', ok);
  app.post('/bookings/:id/cancel', ok);
  app.get('/bookings/:bookingId/workspace', ok);
  app.post('/workspace-sessions/:id/start', ok);
  app.post('/workspace-sessions/:id/stop', ok);
  await app.ready();
  try {
    const decisionId = await decision(db, s);
    const booking = await db.booking.create({ data: bookingData(s, suffix, { admissionProfile: 'OPEN', admissionDecisionId: decisionId.id }) });
    const launch = await decision(db, s, { scope: 'LAUNCH', bookingId: booking.id, machineWorkspaceId: s.machineWorkspace.id, workspaceSlug: 'developer', imageDigest: DIGEST('open-developer') });
    const session = await db.workspaceSession.create({ data: {
      bookingId: booking.id, renterId: s.renter.id, machineId: s.machine.id, machineWorkspaceId: s.machineWorkspace.id, status: 'PREPARING',
      isolationType: 'DOCKER', resourceLimits: {}, expiresAt: booking.endsAt, admissionDecisionId: launch.id,
    } });
    const call = (method: 'GET' | 'POST', url: string, user: string | null = s.renter.id) => app.inject({ method, url, headers: user ? { 'x-test-user': user } : {} });
    assert.equal((await call('POST', `/bookings/${booking.id}/feature-added-later`)).statusCode, 200);
    assert.equal((await call('POST', `/workspace-sessions/${session.id}/start`)).statusCode, 200);
    // The hardware loses its qualification: the booking is re-evaluated on every call.
    const withdrawn = clone(fixtureRegistry());
    withdrawn.revocations.push({ id: 'hw-fixture', reason: 'withdrawn', evidence: new EvidenceStore().cite('hw-withdrawn') });
    setAdmissionRegistryForTests(loaded(withdrawn));
    const denied = await call('POST', `/bookings/${booking.id}/feature-added-later`);
    assert.equal(denied.statusCode, 403);
    assert.deepEqual(denied.json(), { error: 'admission_denied', reasons: ['revoked'] });
    // The host of the booking is told too; anyone else, or an anonymous caller, is not.
    assert.equal((await call('POST', `/bookings/${booking.id}/feature-added-later`, s.host.id)).statusCode, 403);
    assert.deepEqual((await call('POST', `/bookings/${booking.id}/feature-added-later`, s.other.id)).json(), { error: 'booking_not_found' });
    assert.deepEqual((await call('POST', `/bookings/${booking.id}/feature-added-later`, null)).json(), { error: 'authentication_required' });
    assert.equal((await call('POST', `/workspace-sessions/${session.id}/start`, s.other.id)).statusCode, 404);
    assert.equal((await call('POST', `/workspace-sessions/${session.id}/start`)).statusCode, 403);
    assert.equal((await call('POST', `/bookings/${booking.id}/cancel`)).statusCode, 200);
    assert.equal((await call('POST', `/workspace-sessions/${session.id}/stop`)).statusCode, 200);
    assert.equal((await call('GET', `/bookings/${booking.id}/workspace`)).statusCode, 200);
    // A revoked decision is refused even when the registry qualifies the hardware again.
    setAdmissionRegistryForTests(loaded(fixtureRegistry()));
    await db.admissionDecision.update({ where: { id: decisionId.id }, data: { revokedAt: new Date(), revocationReason: 'test' } });
    assert.deepEqual((await call('POST', `/bookings/${booking.id}/feature-added-later`)).json(), { error: 'admission_denied', reasons: ['booking_admission_revoked'] });
  } finally {
    await app.close();
  }
});

// Bookings created before admission existed have no decision: they cannot be funded
// or started any more, only ended.
withDb('a booking without admission is refused by the guard', async (db, s, suffix) => {
  const app = Fastify();
  registerAdmissionGuard(app, db, async request => (request.headers['x-test-user'] as string | undefined) ?? null);
  app.post('/bookings/:id/payment-intent', async () => ({ ok: true }));
  await app.ready();
  try {
    await db.$executeRawUnsafe(`ALTER TABLE "Booking" DISABLE TRIGGER "Booking_require_admission"`);
    let legacyId: string;
    try {
      legacyId = (await db.booking.create({ data: bookingData(s, suffix) })).id;
    } finally {
      await db.$executeRawUnsafe(`ALTER TABLE "Booking" ENABLE TRIGGER "Booking_require_admission"`);
    }
    await allocateBookingResources(db, { bookingId: legacyId, buyerId: s.renter.id });
    const response = await app.inject({ method: 'POST', url: `/bookings/${legacyId}/payment-intent`, headers: { 'x-test-user': s.renter.id } });
    assert.equal(response.statusCode, 403);
    assert.deepEqual(response.json(), { error: 'admission_denied', reasons: ['booking_not_admitted'] });
    await rejects(db.booking.update({ where: { id: legacyId }, data: { status: 'FUNDED' } }), 'booking_admission_required');
  } finally {
    await app.close();
  }
});

