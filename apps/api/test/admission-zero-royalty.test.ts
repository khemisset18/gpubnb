import assert from 'node:assert/strict';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { loadAdmissionRegistry, parseAdmissionRegistry, type AdmissionRegistry } from '../src/admission-registry.js';
import { decideBooking, decideLaunch, launchVirtualisation, publicReasons, type AcceleratorSubject } from '../src/admission-authority.js';
import { EvidenceStore, FIXTURE_GPU, fixtureRegistry, loaded, withZeroRoyaltyOffer, writeRegistry } from './admission-fixtures.js';

// Zero Royalty commercial offer: paid bookings run only on OPEN, only on an exact,
// evidenced combination whose rights decisions are approved, unexpired and unrevoked.

const NOW = Date.parse('2026-12-13T12:00:00.000Z');
const PAID = 1_000_000n;
const gpu = (overrides: Partial<AcceleratorSubject> = {}): AcceleratorSubject => ({
  id: 'acc-1', vendor: FIXTURE_GPU.vendor, model: FIXTURE_GPU.model, vramMiB: FIXTURE_GPU.vramMiB,
  driverVersion: FIXTURE_GPU.driverVersion, status: 'AVAILABLE', moderationStatus: 'CLEAR', ...overrides,
});
const clone = (registry: AdmissionRegistry): AdmissionRegistry => JSON.parse(JSON.stringify(registry));
const denied = (outcome: { allowed: boolean; reasons: string[] }) => (assert.equal(outcome.allowed, false), publicReasons(outcome.reasons));
const offerRegistry = (options?: Parameters<typeof withZeroRoyaltyOffer>[2]) => {
  const evidence = new EvidenceStore();
  return { evidence, registry: withZeroRoyaltyOffer(fixtureRegistry(evidence), evidence, options) };
};

test('the shipped registry enables the Zero Royalty offer with no combination: every paid booking is refused', () => {
  const shipped = loadAdmissionRegistry(join(dirname(fileURLToPath(import.meta.url)), '..', 'admission', 'registry.json'));
  assert.equal(shipped.invalid, null);
  assert.equal(shipped.registry.offer?.mode, 'zero-royalty');
  assert.deepEqual(shipped.registry.offer?.combinations, []);
  assert.deepEqual(denied(decideBooking(shipped, 'OPEN', { accelerators: [gpu()], quotedLamports: PAID }, NOW)), ['hardware_not_qualified']);
  for (const profile of ['LICENSED', 'EXPERIMENTAL']) {
    assert.deepEqual(denied(decideBooking(shipped, profile, { accelerators: [gpu()], quotedLamports: PAID }, NOW)), ['profile_disabled_in_zero_royalty_offer']);
  }
});

test('a paid booking on an exact, approved combination is admitted and the launch is bound to it', () => {
  const { registry } = offerRegistry();
  const outcome = decideBooking(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: PAID }, NOW);
  assert.equal(outcome.allowed, true);
  const launch = decideLaunch(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: PAID, workspaceSlug: 'compute' }, NOW);
  assert.equal(launch.allowed, true);
  assert.equal(launch.allowed && launch.bound.combination, 'zr-fixture-compute');
  assert.equal(launch.allowed && launch.bound.image, 'image-compute');
});

test('Licensed and Experimental are refused for paid bookings, with no fallback to another profile', () => {
  const { registry } = offerRegistry();
  for (const profile of ['LICENSED', 'EXPERIMENTAL']) {
    assert.deepEqual(denied(decideBooking(loaded(registry), profile, { accelerators: [gpu()], quotedLamports: PAID }, NOW)), ['profile_disabled_in_zero_royalty_offer']);
    assert.deepEqual(denied(decideLaunch(loaded(registry), profile, { accelerators: [gpu()], quotedLamports: PAID, workspaceSlug: 'compute' }, NOW)), ['profile_disabled_in_zero_royalty_offer']);
  }
});

test('OPEN hardware without a combination cannot be booked for money even if an OPEN image exists', () => {
  const evidence = new EvidenceStore();
  const registry = { ...fixtureRegistry(evidence), offer: { mode: 'zero-royalty' as const, combinations: [] } };
  assert.deepEqual(denied(decideBooking(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: PAID }, NOW)), ['no_zero_royalty_combination']);
  // Free (unpaid) use keeps the profile rules.
  assert.equal(decideBooking(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: 0n }, NOW).allowed, true);
});

test('expired rights evidence refuses the combination', () => {
  const { registry } = offerRegistry({ reviewBy: '2026-12-01T00:00:00.000Z' });
  assert.deepEqual(denied(decideBooking(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: PAID }, NOW)), ['rights_evidence_expired', 'no_zero_royalty_combination']);
});

test('revoking a component, an entry or the combination refuses it', () => {
  for (const id of ['codec:opus@1.5', 'firmware:fixture-gpu@1', 'os:gpubnb-os-open@1']) {
    const { evidence, registry } = offerRegistry();
    registry.revocations.push({ id, reason: 'licence changed', evidence: evidence.cite(`revoke-${id}`) });
    assert.deepEqual(denied(decideBooking(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: PAID }, NOW)), ['component_revoked', 'no_zero_royalty_combination']);
  }
  const { evidence, registry } = offerRegistry();
  registry.revocations.push({ id: 'zr-fixture-compute', reason: 'withdrawn', evidence: evidence.cite('revoke-combination') });
  assert.deepEqual(denied(decideBooking(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: PAID }, NOW)), ['revoked', 'no_zero_royalty_combination']);
});

test('a launch of a workspace outside the combination is refused', () => {
  const { registry } = offerRegistry();
  assert.deepEqual(denied(decideLaunch(loaded(registry), 'OPEN', { accelerators: [gpu()], quotedLamports: PAID, workspaceSlug: 'developer' }, NOW)), ['image_not_in_zero_royalty_combination']);
});

test('a different driver version is not covered by the combination', () => {
  const { registry } = offerRegistry();
  assert.deepEqual(denied(decideBooking(loaded(registry), 'OPEN', { accelerators: [gpu({ driverVersion: '999.1' })], quotedLamports: PAID }, NOW)), ['driver_not_qualified']);
});

test('the registry refuses combinations that name Licensed entries, mismatched entries, non-approved rights or duplicate components', () => {
  const parse = (registry: AdmissionRegistry) => parseAdmissionRegistry(Buffer.from(JSON.stringify(registry)), null).invalid;
  const { registry } = offerRegistry();
  const licensed = clone(registry); licensed.offer!.combinations[0]!.image = 'image-compute-licensed';
  assert.equal(parse(licensed), 'combination_references_entry_outside_open');
  const mismatched = clone(registry); mismatched.offer!.combinations[0]!.engine = 'engine-developer';
  assert.equal(parse(mismatched), 'combination_entries_do_not_match');
  const unknown = clone(registry) as unknown as { offer: { combinations: { system: { rights: { status: string } } }[] } };
  unknown.offer.combinations[0]!.system.rights.status = 'UNKNOWN';
  assert.equal(parse(unknown as unknown as AdmissionRegistry), 'registry_schema_invalid');
  const conditional = clone(registry) as unknown as { offer: { combinations: { system: { rights: { status: string } } }[] } };
  conditional.offer.combinations[0]!.system.rights.status = 'CONDITIONAL';
  assert.equal(parse(conditional as unknown as AdmissionRegistry), 'registry_schema_invalid');
  const duplicate = clone(registry); duplicate.offer!.combinations[0]!.codecs.push(duplicate.offer!.combinations[0]!.system);
  assert.equal(parse(duplicate), 'duplicate_component_in_combination');
  const grant = clone(registry);
  grant.profiles.OPEN.images[0]!.licences.policy = 'licensed';
  assert.equal(parse(grant), 'open_image_requires_open_licences_only');
  const bareMetal = clone(registry) as unknown as { offer: { combinations: { virtualisation: string }[] } };
  bareMetal.offer.combinations[0]!.virtualisation = 'vgpu';
  assert.equal(parse(bareMetal as unknown as AdmissionRegistry), 'registry_schema_invalid');
});

test('rights evidence of every component must be present with its SHA-256', () => {
  const { evidence, registry } = offerRegistry();
  const path = writeRegistry(registry, evidence);
  assert.equal(loadAdmissionRegistry(path).invalid, null);
  const missing = new EvidenceStore();
  const incomplete = withZeroRoyaltyOffer(fixtureRegistry(missing), new EvidenceStore());
  assert.match(loadAdmissionRegistry(writeRegistry(incomplete, missing)).invalid ?? '', /^evidence_missing:/);
});

test('a combination names its firmware rights profile: strict by default, FW_R1 accepted, anything else refused', () => {
  const parse = (registry: AdmissionRegistry) => parseAdmissionRegistry(Buffer.from(JSON.stringify(registry)), null);
  const { registry } = offerRegistry();
  const strict = parse(registry);
  assert.equal(strict.invalid, null);
  assert.equal(strict.registry.offer!.combinations[0]!.profile, 'OPEN_ZERO_ROYALTY');
  const fw = clone(registry); fw.offer!.combinations[0]!.profile = 'OPEN_ZERO_ROYALTY_FW_R1';
  assert.equal(parse(fw).registry.offer!.combinations[0]!.profile, 'OPEN_ZERO_ROYALTY_FW_R1');
  const other = clone(registry) as unknown as { offer: { combinations: { profile: string }[] } };
  other.offer.combinations[0]!.profile = 'LICENSED';
  assert.equal(parse(other as unknown as AdmissionRegistry).invalid, 'registry_schema_invalid');
});

test('a kvm-vfio combination launches only the whole-GPU VM Workspace, a container combination never does',()=>{
  const evidence = new EvidenceStore();
  const base = fixtureRegistry(evidence);
  const vmImage = {
    id: 'image-vm-gpu', workspace: 'vm-gpu', engine: 'engine-vm-gpu', digest: `sha256:${'b'.repeat(64)}`,
    licences: { policy: 'open' as const, report: evidence.cite('licences-vm-gpu'), grants: [] }, evidence: evidence.cite('image-vm-gpu'),
  };
  base.profiles.OPEN.engines.push({ id: 'engine-vm-gpu', workspace: 'vm-gpu', version: '1.0.0', hardware: ['hw-fixture'], drivers: ['drv-fixture'], evidence: evidence.cite('engine-vm-gpu') });
  base.profiles.OPEN.images.push(vmImage);
  const withContainer = withZeroRoyaltyOffer(base, evidence);
  const vmOffer = clone(withContainer);
  vmOffer.offer!.combinations.push({ ...clone(withContainer).offer!.combinations[0]!, id: 'zr-fixture-vm-gpu', engine: 'engine-vm-gpu', image: 'image-vm-gpu', virtualisation: 'kvm-vfio' });
  const subject = (workspaceSlug: string) => ({ accelerators: [gpu()], quotedLamports: PAID, workspaceSlug });
  const vm = decideLaunch(loaded(vmOffer), 'OPEN', subject('vm-gpu'), NOW);
  assert.equal(vm.allowed, true);
  assert.equal(vm.allowed && vm.bound.combination, 'zr-fixture-vm-gpu');
  assert.equal(vm.allowed && vm.bound.imageDigest, vmImage.digest);
  // The container combination still launches Compute, never the VM.
  assert.equal(decideLaunch(loaded(vmOffer), 'OPEN', subject('compute'), NOW).allowed, true);
  assert.deepEqual(denied(decideLaunch(loaded(withContainer), 'OPEN', subject('vm-gpu'), NOW)), ['image_not_in_zero_royalty_combination']);
  // A combination that names the VM image but claims container isolation is refused.
  const mislabelled = clone(vmOffer);
  mislabelled.offer!.combinations[1]!.virtualisation = 'container';
  assert.deepEqual(denied(decideLaunch(loaded(mislabelled), 'OPEN', subject('vm-gpu'), NOW)), ['image_not_in_zero_royalty_combination']);
  assert.equal(launchVirtualisation('vm-gpu'), 'kvm-vfio');
  assert.equal(launchVirtualisation('developer'), 'container');
});
