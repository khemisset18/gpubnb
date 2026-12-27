import { existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { Prisma } from '@prisma/client';
import { ADMISSION_PROFILES, combinationComponents, loadAdmissionRegistry, type AdmissionProfileName, type LoadedAdmissionRegistry, type ProfileRegistry, type ZeroRoyaltyCombination } from './admission-registry.js';

// Admission authority for bookings and workspace launches.
//
// A booking, and every workspace session created for it, is allowed only when the
// hardware, the driver, the engine, the image and the licences named for its profile
// (Open, Licensed or Experimental) are qualified in the server-side registry and not
// revoked. Anything unknown, missing or ambiguous is refused. The decision is stored
// and bound to the booking or session row; PostgreSQL triggers refuse a booking or a
// session without a matching, unrevoked decision, so a code path or a direct API call
// that skips this module cannot create one either.

export type AcceleratorSubject = {
  id: string;
  vendor: string | null;
  model: string;
  vramMiB: number;
  driverVersion: string | null;
  status: string;
  moderationStatus: string;
};
export type AdmissionBound = { hardware: string[]; drivers: string[]; engine?: string; image?: string; imageDigest?: string; combination?: string };
export type AdmissionOutcome =
  | { allowed: true; reasons: []; bound: AdmissionBound }
  | { allowed: false; reasons: string[] };

export class AdmissionDeniedError extends Error {
  readonly statusCode = 403;
  constructor(readonly reasons: string[]) {
    super('admission_denied');
    this.name = 'AdmissionDeniedError';
  }
}

// Reason codes returned to API clients: identifiers of accelerators and registry
// entries stay in the server logs.
export const publicReasons = (reasons: string[]) => [...new Set(reasons.map(reason => reason.split(':')[0]!))];

const normalise = (value: string | null | undefined) => (value ?? '').trim().replace(/\s+/g, ' ').toLowerCase();
const USABLE_ACCELERATOR = new Set(['AVAILABLE', 'RESERVED', 'RUNNING', 'VERIFYING', 'DISCOVERED']);

function revokedSet(loaded: LoadedAdmissionRegistry) {
  return new Set(loaded.registry.revocations.map(entry => entry.id));
}

function profileOf(loaded: LoadedAdmissionRegistry, profile: string): { reasons: string[]; p: ProfileRegistry | null } {
  if (loaded.invalid) return { reasons: [`admission_registry_invalid:${loaded.invalid}`], p: null };
  if (!(ADMISSION_PROFILES as readonly string[]).includes(profile)) return { reasons: ['profile_unknown'], p: null };
  return { reasons: [], p: loaded.registry.profiles[profile as AdmissionProfileName] };
}

function matchAccelerators(p: ProfileRegistry, accelerators: AcceleratorSubject[], revoked: Set<string>) {
  const reasons: string[] = [];
  const hardware = new Set<string>();
  const drivers = new Set<string>();
  if (!accelerators.length) reasons.push('no_accelerator_inventory');
  for (const accelerator of accelerators) {
    if (!USABLE_ACCELERATOR.has(accelerator.status)) reasons.push(`accelerator_not_usable:${accelerator.id}`);
    if (accelerator.moderationStatus !== 'CLEAR') reasons.push(`accelerator_moderated:${accelerator.id}`);
    const hw = p.hardware.find(entry => normalise(entry.vendor) === normalise(accelerator.vendor)
      && normalise(entry.model) === normalise(accelerator.model) && accelerator.vramMiB >= entry.minVramMiB);
    if (!hw) { reasons.push(`hardware_not_qualified:${accelerator.id}`); continue; }
    if (revoked.has(hw.id)) { reasons.push(`revoked:${hw.id}`); continue; }
    hardware.add(hw.id);
    const drv = p.drivers.find(entry => normalise(entry.vendor) === normalise(accelerator.vendor)
      && entry.version === (accelerator.driverVersion ?? '').trim() && entry.hardware.includes(hw.id));
    if (!drv) { reasons.push(`driver_not_qualified:${accelerator.id}`); continue; }
    if (revoked.has(drv.id)) { reasons.push(`revoked:${drv.id}`); continue; }
    drivers.add(drv.id);
  }
  return { reasons, hardware: [...hardware].sort(), drivers: [...drivers].sort() };
}

function licencesValid(profile: AdmissionProfileName, image: ProfileRegistry['images'][number], nowMs: number) {
  const { policy, grants } = image.licences;
  if (grants.some(grant => Date.parse(grant.expiresAt) <= nowMs)) return false;
  if (profile === 'OPEN') return policy === 'open' && grants.length === 0;
  if (profile === 'LICENSED') return policy !== 'evaluation' && grants.every(grant => grant.scopes.includes('commercial-hosting'));
  return true;
}

function qualifiedLaunch(p: ProfileRegistry, profile: AdmissionProfileName, workspace: string | null, hardware: string[], drivers: string[], revoked: Set<string>, nowMs: number) {
  const engines = p.engines.filter(entry => (workspace === null || entry.workspace === workspace) && !revoked.has(entry.id)
    && hardware.every(item => entry.hardware.includes(item)) && drivers.every(item => entry.drivers.includes(item)));
  for (const engine of engines) {
    const image = p.images.find(entry => entry.engine === engine.id && entry.workspace === engine.workspace
      && !revoked.has(entry.id) && licencesValid(profile, entry, nowMs));
    if (image) return { engine, image };
  }
  return { engine: engines[0] ?? null, image: null };
}

// Zero Royalty offer: a paid booking runs only on OPEN and only on a listed combination
// whose every component still has an approved, unexpired and unrevoked rights decision.
// Licensed and Experimental are refused for paid bookings instead of being tried next.
function zeroRoyaltyGate(loaded: LoadedAdmissionRegistry, profile: string, quotedLamports: bigint) {
  const offer = loaded.registry.offer;
  if (!offer || quotedLamports <= 0n) return { active: false, reasons: [] as string[] };
  return { active: true, reasons: profile === 'OPEN' ? [] : [`profile_disabled_in_zero_royalty_offer:${profile}`] };
}
function combinationProblems(item: ZeroRoyaltyCombination, revoked: Set<string>, nowMs: number) {
  const problems: string[] = [];
  for (const id of [item.id, item.hardware, item.driver, item.engine, item.image]) if (revoked.has(id)) problems.push(`revoked:${id}`);
  for (const entry of combinationComponents(item)) {
    if (revoked.has(entry.component)) problems.push(`component_revoked:${entry.component}`);
    if (Date.parse(entry.rights.reviewBy) <= nowMs) problems.push(`rights_evidence_expired:${entry.component}`);
  }
  return problems;
}
function zeroRoyaltyCombinations(loaded: LoadedAdmissionRegistry, hardware: string[], drivers: string[], revoked: Set<string>, nowMs: number) {
  const reasons: string[] = [];
  const usable: ZeroRoyaltyCombination[] = [];
  // Every accelerator of the booking must be covered: with several GPUs, each hardware
  // and driver pair has to appear in a combination that is itself usable.
  for (const item of loaded.registry.offer?.combinations ?? []) {
    if (!hardware.includes(item.hardware) || !drivers.includes(item.driver)) continue;
    const problems = combinationProblems(item, revoked, nowMs);
    if (problems.length) reasons.push(...problems);
    else usable.push(item);
  }
  const covered = hardware.every(hw => usable.some(item => item.hardware === hw)) && drivers.every(drv => usable.some(item => item.driver === drv));
  if (!covered) reasons.push('no_zero_royalty_combination');
  return { reasons: covered ? [] : reasons, usable };
}

export function decideBooking(loaded: LoadedAdmissionRegistry, profile: string, subject: { accelerators: AcceleratorSubject[]; quotedLamports: bigint }, nowMs: number): AdmissionOutcome {
  const { reasons, p } = profileOf(loaded, profile);
  if (!p) return { allowed: false, reasons };
  const gate = zeroRoyaltyGate(loaded, profile, subject.quotedLamports);
  if (gate.reasons.length) return { allowed: false, reasons: gate.reasons };
  const matched = matchAccelerators(p, subject.accelerators, revokedSet(loaded));
  reasons.push(...matched.reasons);
  if (!p.commercial && subject.quotedLamports > 0n) reasons.push('profile_not_commercial');
  if (!matched.reasons.length) {
    if (gate.active) {
      const zr = zeroRoyaltyCombinations(loaded, matched.hardware, matched.drivers, revokedSet(loaded), nowMs);
      reasons.push(...zr.reasons);
    } else {
      const launch = qualifiedLaunch(p, profile as AdmissionProfileName, null, matched.hardware, matched.drivers, revokedSet(loaded), nowMs);
      if (!launch.image) reasons.push('no_qualified_workspace_for_hardware');
    }
  }
  return reasons.length ? { allowed: false, reasons } : { allowed: true, reasons: [], bound: { hardware: matched.hardware, drivers: matched.drivers } };
}

// The isolation a Workspace launch runs under: the vm-gpu Workspace gives the whole
// card to one KVM virtual machine through VFIO; every other Workspace is a container.
export function launchVirtualisation(workspaceSlug: string): ZeroRoyaltyCombination['virtualisation'] {
  return workspaceSlug === 'vm-gpu' ? 'kvm-vfio' : 'container';
}

export function decideLaunch(loaded: LoadedAdmissionRegistry, profile: string, subject: { accelerators: AcceleratorSubject[]; quotedLamports: bigint; workspaceSlug: string }, nowMs: number): AdmissionOutcome {
  const { reasons, p } = profileOf(loaded, profile);
  if (!p) return { allowed: false, reasons };
  const gate = zeroRoyaltyGate(loaded, profile, subject.quotedLamports);
  if (gate.reasons.length) return { allowed: false, reasons: gate.reasons };
  const revoked = revokedSet(loaded);
  const matched = matchAccelerators(p, subject.accelerators, revoked);
  reasons.push(...matched.reasons);
  if (!p.commercial && subject.quotedLamports > 0n) reasons.push('profile_not_commercial');
  if (matched.reasons.length) return { allowed: false, reasons };
  if (gate.active) {
    // The launch must use the engine and image of combinations covering every GPU.
    const zr = zeroRoyaltyCombinations(loaded, matched.hardware, matched.drivers, revoked, nowMs);
    if (zr.reasons.length) return { allowed: false, reasons: zr.reasons };
    // A kvm-vfio combination (whole card in a VM) only ever launches the VM Workspace,
    // and a container combination never launches it.
    const mode = launchVirtualisation(subject.workspaceSlug);
    const forWorkspace = zr.usable.filter(item => item.virtualisation === mode && p.images.some(entry => entry.id === item.image && entry.workspace === subject.workspaceSlug));
    const chosen = forWorkspace.find(item => matched.hardware.every(hw => forWorkspace.some(other => other.hardware === hw && other.image === item.image)));
    const image = chosen && p.images.find(entry => entry.id === chosen.image && !revoked.has(entry.id) && licencesValid('OPEN', entry, nowMs));
    if (!chosen || !image) return { allowed: false, reasons: [`image_not_in_zero_royalty_combination:${subject.workspaceSlug}`] };
    return { allowed: true, reasons: [], bound: { hardware: matched.hardware, drivers: matched.drivers, engine: chosen.engine, image: image.id, imageDigest: image.digest, combination: chosen.id } };
  }
  const { engine, image } = qualifiedLaunch(p, profile as AdmissionProfileName, subject.workspaceSlug, matched.hardware, matched.drivers, revoked, nowMs);
  if (!engine) reasons.push(`engine_not_qualified:${subject.workspaceSlug}`);
  else if (!image) reasons.push(`image_or_licence_not_qualified:${subject.workspaceSlug}`);
  if (reasons.length || !engine || !image) return { allowed: false, reasons };
  return { allowed: true, reasons: [], bound: { hardware: matched.hardware, drivers: matched.drivers, engine: engine.id, image: image.id, imageDigest: image.digest } };
}

// ---------------------------------------------------------------------------
// Registry instance. ADMISSION_REGISTRY_PATH overrides the registry shipped with the
// API (apps/api/admission/registry.json). Reloaded only on restart.
// ---------------------------------------------------------------------------
let cached: LoadedAdmissionRegistry | null = null;
export function admissionRegistry(): LoadedAdmissionRegistry {
  if (!cached) {
    const here = dirname(fileURLToPath(import.meta.url));
    const fallback = [join(here, '..', 'admission', 'registry.json'), join(here, '..', '..', 'admission', 'registry.json')].find(path => existsSync(path)) ?? join(here, '..', 'admission', 'registry.json');
    cached = loadAdmissionRegistry(resolve(process.env.ADMISSION_REGISTRY_PATH || fallback));
  }
  return cached;
}
export function setAdmissionRegistryForTests(loaded: LoadedAdmissionRegistry | null) {
  cached = loaded;
}

// ---------------------------------------------------------------------------
// Database bindings.
// ---------------------------------------------------------------------------
type Tx = Prisma.TransactionClient;
const acceleratorSelect = { id: true, vendor: true, model: true, vramMiB: true, driverVersion: true, status: true, moderationStatus: true } as const;

// A machine reported before per-accelerator inventory existed is described by its
// machine-level GPU fields; it is evaluated as one GPU with the same rules, and an
// incomplete description (no model or VRAM) qualifies nothing.
async function machineLevelGpu(tx: Tx, machineId: string): Promise<AcceleratorSubject[]> {
  const machine = await tx.machine.findUnique({ where: { id: machineId }, select: { id: true, gpuVendor: true, gpuModel: true, vramMiB: true, driverVersion: true, moderationStatus: true, lifecycleStatus: true, quarantineReasonCode: true } });
  if (!machine?.gpuModel || !machine.vramMiB) return [];
  const status = machine.lifecycleStatus !== 'ACTIVE' ? 'RETIRED' : machine.quarantineReasonCode ? 'QUARANTINED' : 'AVAILABLE';
  return [{ id: `machine:${machine.id}`, vendor: machine.gpuVendor, model: machine.gpuModel, vramMiB: machine.vramMiB, driverVersion: machine.driverVersion,
    status, moderationStatus: machine.moderationStatus }];
}

async function listingAccelerators(tx: Tx, listingId: string, acceleratorIds?: string[]): Promise<AcceleratorSubject[]> {
  const listing = await tx.gpuListing.findUnique({ where: { id: listingId }, select: { machineId: true, accelerators: { select: { accelerator: { select: acceleratorSelect } } } } });
  if (!listing) return [];
  if (acceleratorIds?.length) {
    return tx.accelerator.findMany({ where: { id: { in: acceleratorIds }, machineId: listing.machineId }, select: acceleratorSelect });
  }
  if (listing.accelerators.length) return listing.accelerators.map(item => item.accelerator);
  // A full-machine listing without explicit accelerators exposes every accelerator of
  // the machine: all of them must be qualified.
  const all = await tx.accelerator.findMany({ where: { machineId: listing.machineId }, select: acceleratorSelect });
  return all.length ? all : machineLevelGpu(tx, listing.machineId);
}

async function bookingAccelerators(tx: Tx, bookingId: string, listingId: string): Promise<AcceleratorSubject[]> {
  const allocated = await tx.acceleratorAllocation.findMany({ where: { bookingId }, select: { accelerator: { select: acceleratorSelect } } });
  return allocated.length ? allocated.map(item => item.accelerator) : listingAccelerators(tx, listingId);
}

const DECISION_TTL_MS = 10 * 60_000;

export function assertFreeComputeAdmission(loaded: LoadedAdmissionRegistry, subject: {
  profile: string; quotedLamports: bigint; accelerators: AcceleratorSubject[]; imageDigest: string;
}, nowMs: number): void {
  if (subject.profile !== 'EXPERIMENTAL' || subject.quotedLamports !== 0n || subject.accelerators.length !== 1) {
    throw new AdmissionDeniedError(['free_compute_scope_mismatch']);
  }
  const compute = decideLaunch(loaded, 'EXPERIMENTAL', { ...subject, workspaceSlug: 'compute' }, nowMs);
  if (!compute.allowed) throw new AdmissionDeniedError(compute.reasons);
  if (compute.bound.imageDigest !== subject.imageDigest) throw new AdmissionDeniedError(['free_compute_image_mismatch']);
}

function freeComputeDigest(subject: unknown): string | null {
  if (!subject || typeof subject !== 'object' || !('freeComputeBeta' in subject)) return null;
  const beta = subject.freeComputeBeta;
  if (!beta || typeof beta !== 'object' || !('imageDigest' in beta)
      || typeof beta.imageDigest !== 'string' || !/^sha256:[a-f0-9]{64}$/.test(beta.imageDigest)) {
    throw new AdmissionDeniedError(['free_compute_scope_mismatch']);
  }
  return beta.imageDigest;
}

export async function admitBooking(tx: Tx, input: { profile: string; buyerId: string; listingId: string; acceleratorIds?: string[]; quotedLamports: bigint; endsAt: Date; freeComputeBeta?: { imageDigest: string } }, loaded = admissionRegistry(), nowMs = Date.now()): Promise<string> {
  const accelerators = await listingAccelerators(tx, input.listingId, input.acceleratorIds);
  if (input.acceleratorIds?.length && accelerators.length !== new Set(input.acceleratorIds).size) throw new AdmissionDeniedError(['accelerator_not_in_listing_machine']);
  const outcome = decideBooking(loaded, input.profile, { accelerators, quotedLamports: input.quotedLamports }, nowMs);
  if (!outcome.allowed) throw new AdmissionDeniedError(outcome.reasons);
  if (input.freeComputeBeta) assertFreeComputeAdmission(loaded, { ...input, accelerators, imageDigest: input.freeComputeBeta.imageDigest }, nowMs);
  const decision = await tx.admissionDecision.create({ data: {
    scope: 'BOOKING', profile: input.profile as AdmissionProfileName, buyerId: input.buyerId, listingId: input.listingId,
    registrySha256: loaded.sha256, subject: { accelerators: accelerators.map(item => item.id).sort(), ...outcome.bound, ...(input.freeComputeBeta ? {freeComputeBeta: input.freeComputeBeta} : {}) },
    expiresAt: new Date(Math.max(input.endsAt.getTime(), nowMs + DECISION_TTL_MS)),
  } });
  return decision.id;
}

export async function admitLaunch(tx: Tx, input: { bookingId: string; machineWorkspaceId: string }, loaded = admissionRegistry(), nowMs = Date.now()): Promise<string> {
  const booking = await tx.booking.findUnique({ where: { id: input.bookingId }, select: {
    id: true, buyerId: true, listingId: true, endsAt: true, quotedLamports: true, admissionProfile: true,
    admissionDecision: { select: { revokedAt: true, expiresAt: true, subject: true } },
  } });
  if (!booking) throw new AdmissionDeniedError(['booking_not_found']);
  if (!booking.admissionProfile || !booking.admissionDecision) throw new AdmissionDeniedError(['booking_not_admitted']);
  if (booking.admissionDecision.revokedAt) throw new AdmissionDeniedError(['booking_admission_revoked']);
  const machineWorkspace = await tx.machineWorkspace.findUnique({ where: { id: input.machineWorkspaceId }, select: { workspace: { select: { slug: true } } } });
  if (!machineWorkspace) throw new AdmissionDeniedError(['workspace_not_found']);
  const accelerators = await bookingAccelerators(tx, booking.id, booking.listingId);
  const pinnedFreeCompute = freeComputeDigest(booking.admissionDecision.subject);
  if (pinnedFreeCompute) {
    if (machineWorkspace.workspace.slug !== 'compute') throw new AdmissionDeniedError(['free_compute_scope_mismatch']);
    assertFreeComputeAdmission(loaded, { profile: booking.admissionProfile, quotedLamports: booking.quotedLamports, accelerators, imageDigest: pinnedFreeCompute }, nowMs);
  }
  const outcome = decideLaunch(loaded, booking.admissionProfile, { accelerators, quotedLamports: booking.quotedLamports, workspaceSlug: machineWorkspace.workspace.slug }, nowMs);
  if (!outcome.allowed) throw new AdmissionDeniedError(outcome.reasons);
  const decision = await tx.admissionDecision.create({ data: {
    scope: 'LAUNCH', profile: booking.admissionProfile, buyerId: booking.buyerId, listingId: booking.listingId,
    bookingId: booking.id, machineWorkspaceId: input.machineWorkspaceId, workspaceSlug: machineWorkspace.workspace.slug,
    imageDigest: outcome.bound.imageDigest ?? null, registrySha256: loaded.sha256,
    subject: { accelerators: accelerators.map(item => item.id).sort(), ...outcome.bound },
    expiresAt: new Date(Math.max(booking.endsAt.getTime(), nowMs + DECISION_TTL_MS)),
  } });
  return decision.id;
}

// Re-evaluates an existing booking against the current registry and inventory, for
// routes that act on a booking already created (launch, access, start).
export async function assertBookingStillAdmitted(tx: Tx, bookingId: string, loaded = admissionRegistry(), nowMs = Date.now()): Promise<void> {
  const booking = await tx.booking.findUnique({ where: { id: bookingId }, select: {
    id: true, listingId: true, quotedLamports: true, admissionProfile: true,
    admissionDecision: { select: { revokedAt: true, subject: true } },
  } });
  if (!booking) throw new AdmissionDeniedError(['booking_not_found']);
  if (!booking.admissionProfile || !booking.admissionDecision) throw new AdmissionDeniedError(['booking_not_admitted']);
  if (booking.admissionDecision.revokedAt) throw new AdmissionDeniedError(['booking_admission_revoked']);
  const accelerators = await bookingAccelerators(tx, booking.id, booking.listingId);
  const outcome = decideBooking(loaded, booking.admissionProfile, { accelerators, quotedLamports: booking.quotedLamports }, nowMs);
  if (!outcome.allowed) throw new AdmissionDeniedError(outcome.reasons);
  const pinnedFreeCompute = freeComputeDigest(booking.admissionDecision.subject);
  if (pinnedFreeCompute) assertFreeComputeAdmission(loaded, {profile: booking.admissionProfile,
    quotedLamports: booking.quotedLamports, accelerators, imageDigest: pinnedFreeCompute}, nowMs);
}

// Revokes every live decision whose subject is no longer admitted by the current
// registry (entry removed or revoked, licence grant expired, hardware or driver changed).
// The database triggers then refuse to move the affected bookings or sessions into an
// active state; sessions already running are asked to stop.
export async function revokeStaleAdmissions(db: { $transaction: <T>(fn: (tx: Tx) => Promise<T>) => Promise<T> } & Tx, loaded = admissionRegistry(), nowMs = Date.now()) {
  const live = await db.admissionDecision.findMany({ where: { revokedAt: null, expiresAt: { gt: new Date(nowMs) } }, select: { id: true, scope: true, bookingId: true, machineWorkspaceId: true, booking: { select: { id: true } }, session: { select: { id: true } } } });
  let revoked = 0;
  for (const decision of live) {
    const bookingId = decision.scope === 'BOOKING' ? decision.booking?.id : decision.bookingId;
    if (!bookingId) continue;
    try {
      await db.$transaction(async tx => {
        if (decision.scope === 'BOOKING') await assertBookingStillAdmitted(tx, bookingId, loaded, nowMs);
        else if (decision.machineWorkspaceId) {
          const booking = await tx.booking.findUnique({ where: { id: bookingId }, select: { listingId: true, quotedLamports: true, admissionProfile: true } });
          const mw = await tx.machineWorkspace.findUnique({ where: { id: decision.machineWorkspaceId }, select: { workspace: { select: { slug: true } } } });
          if (!booking?.admissionProfile || !mw) throw new AdmissionDeniedError(['launch_subject_missing']);
          const outcome = decideLaunch(loaded, booking.admissionProfile, { accelerators: await bookingAccelerators(tx, bookingId, booking.listingId), quotedLamports: booking.quotedLamports, workspaceSlug: mw.workspace.slug }, nowMs);
          if (!outcome.allowed) throw new AdmissionDeniedError(outcome.reasons);
        }
      });
    } catch (error) {
      if (!(error instanceof AdmissionDeniedError)) throw error;
      await db.admissionDecision.update({ where: { id: decision.id }, data: { revokedAt: new Date(nowMs), revocationReason: error.reasons.join(',').slice(0, 120) } });
      if (decision.session?.id) {
        await db.workspaceSession.updateMany({ where: { id: decision.session.id, status: { in: ['RESERVED', 'PREPARING', 'READY', 'RUNNING'] } }, data: { status: 'STOP_REQUESTED', terminationReason: 'SECURITY_POLICY' } });
      }
      revoked += 1;
    }
  }
  return { checked: live.length, revoked };
}
