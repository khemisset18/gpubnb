import assert from 'node:assert/strict';
import test from 'node:test';
import { freeComputeBetaForListing, validFreeComputePeriod } from '../src/free-compute-beta.js';
import { assertFreeComputeAdmission, AdmissionDeniedError, type AcceleratorSubject } from '../src/admission-authority.js';
import { EMPTY_REGISTRY } from '../src/admission-registry.js';
import { fixtureRegistry, loaded, FIXTURE_GPU } from './admission-fixtures.js';

const NOW = new Date('2026-12-27T19:16:00Z');
const gpu: AcceleratorSubject = { id: 'test-gpu', ...FIXTURE_GPU, status: 'AVAILABLE', moderationStatus: 'CLEAR' };
const registry = fixtureRegistry();
const digest = registry.profiles.EXPERIMENTAL.images[0]!.digest;
const settings = {
  BETA_TEST_DEV_BYPASS: 'true', ALLOW_MAINNET: 'false', SOLANA_CLUSTER: 'devnet',
  ESCROW_PROGRAM_ID: 'NOT_DEPLOYED_YET', BETA_FREE_COMPUTE_LISTING_ID: 'demo-listing',
  BETA_FREE_COMPUTE_IMAGE_DIGEST: digest,
};

test('only a configured exact demo listing exposes the zero-cost profile', () => {
  assert.deepEqual(freeComputeBetaForListing(settings, 'demo-listing'), { maxMinutes: 30, workspaceSlug: 'compute', imageDigest: digest });
  assert.equal(freeComputeBetaForListing(settings, 'another-listing'), null);
  const disallowed = [
    { BETA_TEST_DEV_BYPASS: 'false' }, { ALLOW_MAINNET: 'true' }, { SOLANA_CLUSTER: 'mainnet-beta' },
    { SOLANA_CLUSTER: 'testnet' }, { ESCROW_PROGRAM_ID: 'real-escrow' }, { BETA_FREE_COMPUTE_LISTING_ID: undefined },
    { BETA_FREE_COMPUTE_IMAGE_DIGEST: undefined }, { BETA_FREE_COMPUTE_IMAGE_DIGEST: 'latest' },
  ];
  for (const change of disallowed) assert.equal(freeComputeBetaForListing({ ...settings, ...change }, 'demo-listing'), null);
});

test('one trial can start now or shortly ahead and lasts from 5 to 30 minutes', () => {
  const offset = (seconds: number) => new Date(+NOW + seconds * 1000);
  assert.equal(validFreeComputePeriod(offset(60), offset(1860), NOW), true);
  assert.equal(validFreeComputePeriod(NOW, offset(300), NOW), true);
  assert.equal(validFreeComputePeriod(NOW, offset(299), NOW), false);
  assert.equal(validFreeComputePeriod(NOW, offset(1801), NOW), false);
  assert.equal(validFreeComputePeriod(offset(301), offset(601), NOW), false);
  assert.equal(validFreeComputePeriod(offset(-61), offset(240), NOW), false);
});

test('zero-cost Compute still requires exact, qualified, unrevoked hardware and an admitted image', () => {
  const subject = { profile: 'EXPERIMENTAL', quotedLamports: 0n, accelerators: [gpu], imageDigest: digest };
  const authorized = loaded(registry);
  const reject = (candidate: typeof subject, reasons: string[], current = authorized) =>
    assert.throws(() => assertFreeComputeAdmission(current, candidate, +NOW), (err: unknown) =>
      err instanceof AdmissionDeniedError && reasons.some(reason => err.reasons.some(x => x.split(':')[0] === reason)));
  assert.doesNotThrow(() => assertFreeComputeAdmission(authorized, subject, +NOW));
  reject({ ...subject, profile: 'OPEN' }, ['free_compute_scope_mismatch']);
  reject({ ...subject, quotedLamports: 1n }, ['free_compute_scope_mismatch']);
  reject({ ...subject, accelerators: [] }, ['free_compute_scope_mismatch']);
  reject({ ...subject, accelerators: [gpu, gpu] }, ['free_compute_scope_mismatch']);
  reject({ ...subject, imageDigest: `sha256:${'f'.repeat(64)}` }, ['free_compute_image_mismatch']);
  reject({ ...subject, accelerators: [{ ...gpu, driverVersion: 'wrong-driver' }] }, ['driver_not_qualified']);
  reject({ ...subject, accelerators: [{ ...gpu, moderationStatus: 'QUARANTINED' }] }, ['accelerator_moderated']);
  reject(subject, ['hardware_not_qualified'], loaded(EMPTY_REGISTRY));
});
