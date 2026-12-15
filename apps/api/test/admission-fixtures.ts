// Registry fixtures shared by the admission tests (not a test file: no .test suffix).
import { createHash, randomBytes } from 'node:crypto';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Prisma, PrismaClient } from '@prisma/client';
import { parseAdmissionRegistry, type AdmissionRegistry } from '../src/admission-registry.js';
import { ensureCompatibleMachineWorkspace } from '../src/machine-workspace-catalog.js';
import { syncGpuMiningResourcesFromAccelerators } from '../src/mining-resource-inventory.js';
import { createExactGpuListing } from '../src/rental-listing-service.js';

export const FIXTURE_GPU = { vendor: 'NVIDIA', model: 'GPUbnb Fixture GPU', vramMiB: 16_384, driverVersion: '550.54.15' };
export const DIGEST = (label: string) => `sha256:${createHash('sha256').update(label).digest('hex')}`;

// Evidence documents are content-addressed: the registry cites them by SHA-256.
export class EvidenceStore {
  readonly documents = new Map<string, Buffer>();
  cite(label: string) {
    const body = Buffer.from(`evidence fixture: ${label}\n`);
    const sha256 = createHash('sha256').update(body).digest('hex');
    this.documents.set(sha256, body);
    return { sha256, uri: `fixture:${label}` };
  }
  writeTo(dir: string) {
    mkdirSync(dir, { recursive: true });
    for (const [sha256, body] of this.documents) writeFileSync(join(dir, sha256), body);
  }
}

// OPEN: the fixture GPU with one driver, the Compute and Developer engines and an
// open image for each. LICENSED: the same hardware, Compute only, with a commercial
// grant that expires at `grantExpiresAt`. EXPERIMENTAL: non-commercial, Compute only.
export function fixtureRegistry(evidence = new EvidenceStore(), options: { grantExpiresAt?: string } = {}): AdmissionRegistry {
  const hw = { id: 'hw-fixture', vendor: FIXTURE_GPU.vendor, model: FIXTURE_GPU.model, minVramMiB: 16_000, evidence: evidence.cite('hw-fixture') };
  const drv = { id: 'drv-fixture', vendor: FIXTURE_GPU.vendor, version: FIXTURE_GPU.driverVersion, hardware: ['hw-fixture'], evidence: evidence.cite('drv-fixture') };
  const engine = (workspace: string) => ({ id: `engine-${workspace}`, workspace, version: '1.0.0', hardware: ['hw-fixture'], drivers: ['drv-fixture'], evidence: evidence.cite(`engine-${workspace}`) });
  const openImage = (workspace: string) => ({
    id: `image-${workspace}`, workspace, engine: `engine-${workspace}`, digest: DIGEST(`open-${workspace}`),
    licences: { policy: 'open' as const, report: evidence.cite(`licences-${workspace}`), grants: [] }, evidence: evidence.cite(`image-${workspace}`),
  });
  return {
    schema: 1,
    profiles: {
      OPEN: { commercial: true, hardware: [hw], drivers: [drv], engines: [engine('compute'), engine('developer')], images: [openImage('compute'), openImage('developer')] },
      LICENSED: {
        commercial: true, hardware: [hw], drivers: [drv], engines: [engine('compute')],
        images: [{
          id: 'image-compute-licensed', workspace: 'compute', engine: 'engine-compute', digest: DIGEST('licensed-compute'),
          licences: {
            policy: 'licensed', report: evidence.cite('licences-compute-licensed'),
            grants: [{ component: 'Fixture proprietary runtime', licensor: 'Fixture Licensor', scopes: ['commercial-hosting', 'redistribution'], expiresAt: options.grantExpiresAt ?? '2099-01-01T00:00:00.000Z', evidence: evidence.cite('grant-compute') }],
          },
          evidence: evidence.cite('image-compute-licensed'),
        }],
      },
      EXPERIMENTAL: { commercial: false, hardware: [hw], drivers: [drv], engines: [engine('compute')], images: [openImage('compute')] },
    },
    revocations: [],
  };
}

export function loaded(registry: AdmissionRegistry) {
  const result = parseAdmissionRegistry(Buffer.from(JSON.stringify(registry)), null);
  if (result.invalid) throw new Error(`fixture registry rejected: ${result.invalid}`);
  return result;
}

// Writes a registry and its evidence the way it is deployed (registry.json with an
// evidence/ directory next to it) and returns the registry path.
export function writeRegistry(registry: AdmissionRegistry, evidence: EvidenceStore) {
  const dir = mkdtempSync(join(tmpdir(), 'gpubnb-admission-'));
  evidence.writeTo(join(dir, 'evidence'));
  const path = join(dir, 'registry.json');
  writeFileSync(path, JSON.stringify(registry, null, 2));
  return path;
}

// A host with one online, verified machine carrying one GPU, published as an exact-GPU
// listing, with a compatible Developer workspace; a renter and an unrelated user.
export async function seed(db: PrismaClient, suffix: string, gpuOverrides: Partial<typeof FIXTURE_GPU> = {}) {
  const now = new Date();
  const host = await db.user.create({ data: { wallet: `adm_host_${suffix}`, pseudonym: `adm_host_${suffix}`, canHost: true } });
  const renter = await db.user.create({ data: { wallet: `adm_renter_${suffix}`, pseudonym: `adm_renter_${suffix}` } });
  const other = await db.user.create({ data: { wallet: `adm_other_${suffix}`, pseudonym: `adm_other_${suffix}` } });
  const machine = await db.machine.create({ data: {
    ownerId: host.id, agentPublicKey: `adm_key_${suffix}`, agentVersion: '0.6.2', connectivity: 'ONLINE', operational: 'AVAILABLE', moderationStatus: 'CLEAR',
    lastHeartbeatAt: now, lastCudaProbeOk: true, cudaVersion: '12.4', dockerAvailable: true, nvidiaRuntimeAvailable: true,
    virtualizationAvailable: true, verifiedAt: now, ramTotalMiB: 32_768, diskTotalMiB: 102_400, cpuCount: 8,
  } });
  const gpuSpec = { ...FIXTURE_GPU, ...gpuOverrides };
  const hardwareUuid = `GPU-adm-${suffix}`;
  await db.$transaction(tx => syncGpuMiningResourcesFromAccelerators(tx, machine.id, [{
    schemaVersion: 1, kind: 'GPU', vendor: gpuSpec.vendor, model: gpuSpec.model, deviceId: hardwareUuid, busAddress: null,
    driverVersion: gpuSpec.driverVersion, runtimeVersion: '12.4', memoryTotalMiB: gpuSpec.vramMiB, memoryUsedMiB: null,
    utilizationPercent: null, temperatureC: null, powerWatts: null, available: true, throttling: false, capabilities: {}, metrics: {},
  }]));
  const accelerator = await db.accelerator.update({ where: { machineId_hardwareUuid: { machineId: machine.id, hardwareUuid } }, data: { isolationVerified: true, verifiedAt: now, lastSeenAt: now } });
  const listing = await createExactGpuListing(db, {
    ownerId: host.id, machineId: machine.id, acceleratorId: accelerator.id, title: `admission ${suffix}`, description: 'admission test',
    hourlySol: 0.001, now, heartbeatStaleAfterSeconds: 60,
  });
  await db.machine.update({ where: { id: machine.id }, data: { vramMiB: gpuSpec.vramMiB, gpuModel: gpuSpec.model, gpuVendor: gpuSpec.vendor, driverVersion: gpuSpec.driverVersion } });
  const machineWorkspace = await ensureCompatibleMachineWorkspace(db, machine.id, 'developer');
  const cleanup = async () => {
    await db.workspaceSession.deleteMany({ where: { machineId: machine.id } }).catch(() => {});
    await db.acceleratorAllocation.deleteMany({ where: { acceleratorId: accelerator.id } }).catch(() => {});
    await db.machineAllocation.deleteMany({ where: { machineId: machine.id } }).catch(() => {});
    await db.booking.deleteMany({ where: { listingId: listing.id } }).catch(() => {});
    await db.machineWorkspace.deleteMany({ where: { machineId: machine.id } }).catch(() => {});
    await db.gpuListing.deleteMany({ where: { id: listing.id } }).catch(() => {});
    await db.machine.deleteMany({ where: { id: machine.id } }).catch(() => {});
    await db.user.deleteMany({ where: { id: { in: [host.id, renter.id, other.id] } } }).catch(() => {});
  };
  return { host, renter, other, machine, accelerator, listing, machineWorkspace, cleanup };
}

export type Seeded = Awaited<ReturnType<typeof seed>>;
export const bookingData = (s: Seeded, suffix: string, extra: Partial<Prisma.BookingUncheckedCreateInput> = {}): Prisma.BookingUncheckedCreateInput => ({
  buyerId: s.renter.id, listingId: s.listing.id, idempotencyKey: `adm_${suffix}_${randomBytes(4).toString('hex')}`,
  startsAt: new Date(Date.now() + 60_000), endsAt: new Date(Date.now() + 3_660_000), quotedLamports: 1_000_000n, expectedSeconds: 3_600,
  status: 'AWAITING_DEPOSIT', ...extra,
});

// Zero Royalty offer over the OPEN fixture entries: one combination (fixture GPU,
// fixture driver, Compute engine and image) whose components all carry an approved
// rights decision that must be reviewed again at `reviewBy`.
export function withZeroRoyaltyOffer(registry: AdmissionRegistry, evidence: EvidenceStore, options: { reviewBy?: string; image?: string; engine?: string } = {}): AdmissionRegistry {
  const reviewBy = options.reviewBy ?? '2027-06-30T00:00:00.000Z';
  const part = (component: string) => ({
    component, digest: DIGEST(component),
    rights: { status: 'APPROVED' as const, registrySha256: createHash('sha256').update('license-registry fixture').digest('hex'), reviewBy, evidence: evidence.cite(`rights-${component}`) },
  });
  return {
    ...registry,
    offer: {
      mode: 'zero-royalty',
      combinations: [{
        id: 'zr-fixture-compute', hardware: 'hw-fixture', driver: 'drv-fixture',
        engine: options.engine ?? 'engine-compute', image: options.image ?? 'image-compute',
        firmware: [part('firmware:fixture-gpu@1')], system: part('os:gpubnb-os-open@1'),
        models: [], codecs: [part('codec:opus@1.5')],
        virtualisation: 'container', usage: 'commercial-rental', evidence: evidence.cite('combination-zr-fixture-compute'),
      }],
    },
  };
}
