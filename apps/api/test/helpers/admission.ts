// Test fixtures for the admission authority. Tests that build bookings and sessions
// by hand record an admission decision the way the authority would, and register
// the hardware of their machine in a test registry so that application code paths
// that call the real authority (automatic launches) admit it.
import { createHash } from 'node:crypto';
import type { Prisma, PrismaClient } from '@prisma/client';
import { parseAdmissionRegistry, type AdmissionRegistry } from '../../src/admission-registry.js';
import { setAdmissionRegistryForTests } from '../../src/admission-authority.js';
import { workspaceManifests } from '../../src/workspace-manifests.js';

type Db = PrismaClient | Prisma.TransactionClient;
const evidence = (label: string) => ({ sha256: createHash('sha256').update(label).digest('hex'), uri: `test:${label}` });
const slug = (value: string) => createHash('sha256').update(value).digest('hex').slice(0, 16);
const WORKSPACE_SLUG = /^[a-z0-9][a-z0-9-]{0,63}$/;
const SLUGS = [...new Set(['compute', 'developer', ...workspaceManifests.map(item => item.slug)])];

const registry: AdmissionRegistry = {
  schema: 1,
  profiles: {
    OPEN: { commercial: true, hardware: [], drivers: [], engines: [], images: [] },
    LICENSED: { commercial: true, hardware: [], drivers: [], engines: [], images: [] },
    EXPERIMENTAL: { commercial: false, hardware: [], drivers: [], engines: [], images: [] },
  },
  revocations: [],
};

function publish() {
  const loaded = parseAdmissionRegistry(Buffer.from(JSON.stringify(registry)), null);
  if (loaded.invalid) throw new Error(`test admission registry rejected: ${loaded.invalid}`);
  setAdmissionRegistryForTests(loaded);
}

// Qualifies, for every profile, the GPUs of a machine as the test created them, with
// every workspace engine and an Open image.
export async function qualifyMachineForTests(db: Db, machineId: string) {
  const accelerators = await db.accelerator.findMany({ where: { machineId }, select: { vendor: true, model: true, vramMiB: true, driverVersion: true } });
  const machine = await db.machine.findUnique({ where: { id: machineId }, select: { gpuVendor: true, gpuModel: true, vramMiB: true, driverVersion: true } });
  const gpus = accelerators.length ? accelerators
    : machine?.gpuModel && machine.vramMiB ? [{ vendor: machine.gpuVendor, model: machine.gpuModel, vramMiB: machine.vramMiB, driverVersion: machine.driverVersion }] : [];
  const known = await db.workspaceDefinition.findMany({ select: { slug: true } });
  const slugs = [...new Set([...SLUGS, ...known.map(item => item.slug)])].filter(item => WORKSPACE_SLUG.test(item));
  for (const name of ['OPEN', 'LICENSED', 'EXPERIMENTAL'] as const) {
    const p = registry.profiles[name];
    for (const gpu of gpus) {
      const hwId = `hw-${slug(`${gpu.vendor}|${gpu.model}`)}`;
      if (!p.hardware.some(item => item.id === hwId)) p.hardware.push({ id: hwId, vendor: gpu.vendor ?? '', model: gpu.model, minVramMiB: 1, evidence: evidence(hwId) });
      const drvId = `drv-${slug(`${gpu.vendor}|${gpu.driverVersion}`)}`;
      let driver = p.drivers.find(item => item.id === drvId);
      if (!driver && gpu.driverVersion) { driver = { id: drvId, vendor: gpu.vendor ?? '', version: gpu.driverVersion.trim(), hardware: [], evidence: evidence(drvId) }; p.drivers.push(driver); }
      if (driver && !driver.hardware.includes(hwId)) driver.hardware.push(hwId);
    }
    for (const workspace of slugs) {
      const engineId = `engine-${slug(workspace)}`;
      let engine = p.engines.find(item => item.id === engineId);
      if (!engine) { engine = { id: engineId, workspace, version: 'test', hardware: [], drivers: [], evidence: evidence(engineId) }; p.engines.push(engine); }
      engine.hardware = p.hardware.map(item => item.id);
      engine.drivers = p.drivers.map(item => item.id);
      if (!p.images.some(item => item.engine === engineId)) {
        p.images.push({ id: `image-${slug(workspace)}`, workspace, engine: engineId, digest: `sha256:${createHash('sha256').update(workspace).digest('hex')}`,
          licences: { policy: 'open', report: evidence(`licences-${workspace}`), grants: [] }, evidence: evidence(`image-${workspace}`) });
      }
    }
  }
  if (registry.profiles.OPEN.engines.some(engine => !engine.hardware.length || !engine.drivers.length)) {
    // No GPU or driver known yet: leave engines empty-handed rather than publish an
    // invalid registry; admissions then fail closed as they would in production.
    for (const name of ['OPEN', 'LICENSED', 'EXPERIMENTAL'] as const) {
      registry.profiles[name].engines = registry.profiles[name].engines.filter(engine => engine.hardware.length && engine.drivers.length);
      registry.profiles[name].images = registry.profiles[name].images.filter(image => registry.profiles[name].engines.some(engine => engine.id === image.engine));
    }
  }
  publish();
}

// Records the booking admission the authority would have granted. Spread the result
// into the data of a booking created by hand.
export function resetAdmissionRegistryForTests() {
  for (const name of ['OPEN', 'LICENSED', 'EXPERIMENTAL'] as const) {
    Object.assign(registry.profiles[name], { hardware: [], drivers: [], engines: [], images: [] });
  }
  registry.revocations = [];
  publish();
}

export async function admitBookingForTest(db: Db, input: { buyerId: string; listingId: string; profile?: 'OPEN' | 'LICENSED' | 'EXPERIMENTAL' }) {
  const listing = await db.gpuListing.findUnique({ where: { id: input.listingId }, select: { machineId: true } });
  if (listing) await qualifyMachineForTests(db, listing.machineId);
  const profile = input.profile ?? 'OPEN';
  const decision = await db.admissionDecision.create({ data: {
    scope: 'BOOKING', profile, buyerId: input.buyerId, listingId: input.listingId,
    registrySha256: '0'.repeat(64), subject: { test: true }, expiresAt: new Date(Date.now() + 7 * 24 * 3600_000),
  } });
  return { admissionProfile: profile, admissionDecisionId: decision.id };
}

// Records the launch admission for a session created by hand.
export async function admitLaunchForTest(db: Db, input: { bookingId: string; machineWorkspaceId: string }) {
  const booking = await db.booking.findUniqueOrThrow({ where: { id: input.bookingId }, select: { buyerId: true, listingId: true, admissionProfile: true } });
  const mw = await db.machineWorkspace.findUniqueOrThrow({ where: { id: input.machineWorkspaceId }, select: { workspace: { select: { slug: true } } } });
  const decision = await db.admissionDecision.create({ data: {
    scope: 'LAUNCH', profile: booking.admissionProfile ?? 'OPEN', buyerId: booking.buyerId, listingId: booking.listingId,
    bookingId: input.bookingId, machineWorkspaceId: input.machineWorkspaceId, workspaceSlug: mw.workspace.slug,
    imageDigest: `sha256:${createHash('sha256').update(mw.workspace.slug).digest('hex')}`,
    registrySha256: '0'.repeat(64), subject: { test: true }, expiresAt: new Date(Date.now() + 7 * 24 * 3600_000),
  } });
  return decision.id;
}
