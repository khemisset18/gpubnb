// Same PC, two systems: a GPUbnb OS machine and its Windows companion
// (src/boot-companion.ts, docs/HOST_WINDOWS.md §4 bis). Real PostgreSQL.
import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';
import test from 'node:test';
import { PrismaClient, type Prisma } from '@prisma/client';
import {
  applyBootSwitchReport,
  bootReturnHint,
  BOOT_SWITCH_LEAD_SECONDS,
  BootCompanionError,
  pendingBootSwitch,
  reachableMachineWhere,
  STANDBY_MAX_LAST_SEEN_SECONDS,
  standbyListable,
} from '../src/boot-companion.js';
import { bookingData, seed, type Seeded } from './admission-fixtures.js';

const localDb = process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const hasLocalTestDb = process.env.NODE_ENV !== 'production' && localDb?.hostname === 'localhost';
const STALE = 60;

test('standby listing needs a ready Windows and a GPUbnb OS seen within the last week', () => {
  const now = new Date('2026-12-18T00:00:00.000Z');
  const base = { lastHeartbeatAt: new Date(now.getTime() - 3600_000), moderationStatus: 'CLEAR', lifecycleStatus: 'ACTIVE', lastCudaProbeOk: true } as const;
  assert.equal(standbyListable(base, true, now), true);
  assert.equal(standbyListable(base, false, now), false);
  assert.equal(standbyListable({ ...base, moderationStatus: 'QUARANTINED' as never }, true, now), false);
  assert.equal(standbyListable({ ...base, lifecycleStatus: 'RETIRED' as never }, true, now), false);
  assert.equal(standbyListable({ ...base, lastHeartbeatAt: new Date(now.getTime() - (STANDBY_MAX_LAST_SEEN_SECONDS + 1) * 1000) }, true, now), false);
  assert.equal(standbyListable({ ...base, lastHeartbeatAt: null }, true, now), false);
});

interface World { db: PrismaClient; s: Seeded; suffix: string; windows: { id: string; ownerId: string } }

function withDb(name: string, run: (w: World) => Promise<void>) {
  test(name, { skip: !hasLocalTestDb }, async () => {
    const db = new PrismaClient();
    const suffix = randomBytes(6).toString('hex');
    const s = await seed(db, suffix);
    const windows = await db.machine.create({ data: {
      ownerId: s.host.id, agentPublicKey: `win_key_${suffix}`, agentVersion: '0.6.6', connectivity: 'ONLINE', operational: 'AVAILABLE',
      moderationStatus: 'CLEAR', lastHeartbeatAt: new Date(), operatingSystem: 'Windows',
    } });
    try {
      await run({ db, s, suffix, windows });
    } finally {
      await db.machine.update({ where: { id: s.machine.id }, data: { bootCompanionId: null } }).catch(() => {});
      await db.job.deleteMany({ where: { machineId: s.machine.id } }).catch(() => {});
      await db.machine.deleteMany({ where: { id: windows.id } }).catch(() => {});
      await s.cleanup();
      await db.$disconnect();
    }
  });
}

const link = (w: World, report: Parameters<typeof applyBootSwitchReport>[2], machineId = w.s.machine.id) => w.db.$transaction(async tx => {
  const machine = await tx.machine.findUniqueOrThrow({ where: { id: machineId }, select: { id: true, ownerId: true, bootCompanionId: true } });
  await applyBootSwitchReport(tx, machine, report, new Date());
});

const goOffline = (w: World) => w.db.machine.update({ where: { id: w.s.machine.id }, data: { connectivity: 'OFFLINE', operational: 'UNAVAILABLE' } });
const listingStatus = async (w: World) => (await w.db.gpuListing.findUniqueOrThrow({ where: { id: w.s.listing.id } })).status;
const reachable = async (w: World) => Boolean(await w.db.machine.findFirst({ where: { id: w.s.machine.id, ...reachableMachineWhere(new Date(), STALE) } }));

withDb('GPUbnb OS links to a Windows machine of the same owner only', async w => {
  const stranger = await w.db.machine.create({ data: { ownerId: w.s.other.id, agentPublicKey: `stranger_${w.suffix}`, connectivity: 'ONLINE' } });
  try {
    await assert.rejects(link(w, { companionMachineId: stranger.id }), (e: unknown) => e instanceof BootCompanionError && e.message === 'boot_companion_not_found');
    await assert.rejects(link(w, { companionMachineId: w.s.machine.id }), /boot_companion_self/);
    await link(w, { companionMachineId: w.windows.id });
    assert.equal((await w.db.machine.findUniqueOrThrow({ where: { id: w.s.machine.id } })).bootCompanionId, w.windows.id);
    // Windows cannot in turn point to another machine (no chains).
    await assert.rejects(link(w, { companionMachineId: w.s.machine.id }, w.windows.id), /boot_companion_chain|boot_companion_taken/);
    // The database refuses a self-link even outside the API.
    await assert.rejects(w.db.machine.update({ where: { id: w.windows.id }, data: { bootCompanionId: w.windows.id } }), /Machine_bootCompanion_not_self|constraint/);
  } finally {
    await w.db.machine.delete({ where: { id: stranger.id } }).catch(() => {});
  }
});

withDb('an offline GPUbnb OS stays listed and bookable only while Windows can boot it', async w => {
  await link(w, { companionMachineId: w.windows.id });
  await goOffline(w);
  await w.db.gpuListing.update({ where: { id: w.s.listing.id }, data: { status: 'HIDDEN_OFFLINE' } });
  assert.equal(await reachable(w), false);

  await link(w, { ready: true }, w.windows.id);
  assert.equal(await listingStatus(w), 'ACTIVE');
  assert.equal(await reachable(w), true);

  await link(w, { ready: false }, w.windows.id);
  assert.equal(await listingStatus(w), 'HIDDEN_OFFLINE');
  assert.equal(await reachable(w), false);

  // Windows itself offline: not reachable, whatever it said last.
  await link(w, { ready: true }, w.windows.id);
  await w.db.machine.update({ where: { id: w.windows.id }, data: { lastHeartbeatAt: new Date(Date.now() - 10 * 60_000) } });
  assert.equal(await reachable(w), false);
});

withDb('a quarantined or long-unseen GPUbnb OS is never listed on demand', async w => {
  await link(w, { companionMachineId: w.windows.id });
  await goOffline(w);
  await w.db.machine.update({ where: { id: w.s.machine.id }, data: { lastHeartbeatAt: new Date(Date.now() - (STANDBY_MAX_LAST_SEEN_SECONDS + 60) * 1000) } });
  await link(w, { ready: true }, w.windows.id);
  assert.equal(await listingStatus(w), 'HIDDEN_OFFLINE');
  assert.equal(await reachable(w), false);
});

withDb('Windows is told to boot GPUbnb OS when a booking is due, not before, not when it is already up', async w => {
  await link(w, { companionMachineId: w.windows.id });
  await link(w, { ready: true }, w.windows.id);
  const decision = await w.db.admissionDecision.create({ data: {
    scope: 'BOOKING', profile: 'OPEN', buyerId: w.s.renter.id, listingId: w.s.listing.id, registrySha256: 'a'.repeat(64), subject: {},
    expiresAt: new Date(Date.now() + 3_600_000),
  } });
  const later = new Date(Date.now() + (BOOT_SWITCH_LEAD_SECONDS + 600) * 1000);
  const booking = await w.db.booking.create({ data: bookingData(w.s, w.suffix, {
    admissionProfile: 'OPEN', admissionDecisionId: decision.id, status: 'FUNDED', startsAt: later, endsAt: new Date(later.getTime() + 3_600_000),
  } as Partial<Prisma.BookingUncheckedCreateInput>) });

  // GPUbnb OS is up: nothing to do.
  assert.equal(await pendingBootSwitch(w.db, w.windows.id, new Date(), STALE), null);
  await goOffline(w);
  // Booking far away: nothing yet.
  assert.equal(await pendingBootSwitch(w.db, w.windows.id, new Date(), STALE), null);
  // Within the lead time: boot now.
  const due = await pendingBootSwitch(w.db, w.windows.id, new Date(later.getTime() - 60_000), STALE);
  assert.deepEqual(due, { target: 'gpubnb-os', companionMachineId: w.s.machine.id, reason: 'booking_due', bookingId: booking.id, startsAt: later.toISOString() });
  // A machine with no companion is never told anything.
  assert.equal(await pendingBootSwitch(w.db, w.s.machine.id, new Date(), STALE), null);
});

test('the heartbeat applies a boot-switch report only from a fully signed body and answers with the instruction', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = (await readFile(new URL('../src/server.ts', import.meta.url), 'utf8')).replace(/\s+/g, '');
  // Linking or readiness from the legacy canonical signature alone (which does not cover
  // these fields) would let a replayed body change them: the V2 body signature is required.
  assert.match(source, /if\(b\.bootSwitch&&b\.telemetry\)\{try\{awaitapplyBootSwitchReport\(tx,/);
  assert.match(source, /pendingBootSwitch\(db,m\.id,bootNow,config\.HEARTBEAT_OFFLINE_SECONDS\),bootReturnHint\(db,/);
  assert.match(source, /return\{ok:true,publishable:heartbeatResult\.publishable,bootSwitch,bootReturn,/);
  // Listings and bookings use the same reachability rule.
  assert.equal(source.match(/reachableMachineWhere\(/g)?.length, 3);
});

withDb('GPUbnb OS learns when a rental is live and when the next one starts', async w => {
  assert.equal(await bootReturnHint(w.db, { id: w.s.machine.id, bootCompanionId: null }, new Date()), null);
  const linked = { id: w.s.machine.id, bootCompanionId: w.windows.id };
  assert.deepEqual(await bootReturnHint(w.db, linked, new Date()), { rentalActive: false, nextBookingStartsAt: null });
  const decision = await w.db.admissionDecision.create({ data: {
    scope: 'BOOKING', profile: 'OPEN', buyerId: w.s.renter.id, listingId: w.s.listing.id, registrySha256: 'a'.repeat(64), subject: {},
    expiresAt: new Date(Date.now() + 3_600_000),
  } });
  const startsAt = new Date(Date.now() + 30 * 60_000);
  await w.db.booking.create({ data: bookingData(w.s, w.suffix, {
    admissionProfile: 'OPEN', admissionDecisionId: decision.id, status: 'FUNDED', startsAt, endsAt: new Date(startsAt.getTime() + 3_600_000),
  }) });
  assert.deepEqual(await bootReturnHint(w.db, linked, new Date()), { rentalActive: false, nextBookingStartsAt: startsAt.toISOString() });
  assert.deepEqual(await bootReturnHint(w.db, linked, new Date(startsAt.getTime() + 60_000)), { rentalActive: true, nextBookingStartsAt: null });
});

test('companion link code: same redis key as /machines/link-code, valid 30 days, retried on collision', async () => {
  const { issueCompanionLinkCode, COMPANION_LINK_CODE_TTL_SECONDS } = await import('../src/boot-companion.js');
  const calls: unknown[][] = [];
  let first = true;
  const store = { set: async (...args: unknown[]) => { calls.push(args); if (first) { first = false; return null; } return 'OK'; } };
  const result = await issueCompanionLinkCode(store, 'owner_1', n => Buffer.alloc(n, calls.length + 1), v => `h(${v})`);
  assert.equal(COMPANION_LINK_CODE_TTL_SECONDS, 30 * 24 * 3600);
  assert.equal(calls.length, 2);
  assert.match(result.code, /^[A-F0-9]{10}$/);
  assert.deepEqual(calls[1], [`machine-link:h(${result.code})`, 'owner_1', 'EX', COMPANION_LINK_CODE_TTL_SECONDS, 'NX']);
  assert.equal(result.expiresIn, COMPANION_LINK_CODE_TTL_SECONDS);
  const never = { set: async () => null };
  await assert.rejects(issueCompanionLinkCode(never, 'o', n => Buffer.alloc(n), v => v), BootCompanionError);
});
