import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { decideBooking, decideLaunch, publicReasons, type AcceleratorSubject } from '../src/admission-authority.js';
import { loadAdmissionRegistry } from '../src/admission-registry.js';
import { EvidenceStore, fixtureRegistry, writeRegistry } from './admission-fixtures.js';

// This checks the existing admission rules. Synthetic fixtures never ship in the runtime registry.
const NOW = Date.parse('2026-12-27T19:09:00Z');
const gpu: AcceleratorSubject = {
  id: 'fixture-only-gtx1650', vendor: 'NVIDIA', model: 'NVIDIA GeForce GTX 1650',
  vramMiB: 4096, driverVersion: '610.91', status: 'AVAILABLE', moderationStatus: 'CLEAR',
};
const zero = { accelerators: [gpu], quotedLamports: 0n };
const deny = (result: ReturnType<typeof decideBooking>, reason: string) => {
  assert.equal(result.allowed, false);
  assert.ok(publicReasons(result.reasons).includes(reason), result.reasons.join(', '));
};

test('the shipped registry allows only the free experiment on the exact card, driver and image that were run', () => {
  const installed = loadAdmissionRegistry(fileURLToPath(new URL('../admission/registry.json', import.meta.url)));
  assert.equal(installed.invalid, null);
  const halfHourQuote = (10_000_000n * 1800n) / 3600n;
  assert.equal(halfHourQuote, 5_000_000n);
  // Paid rentals stay closed under every profile.
  deny(decideBooking(installed, 'OPEN', { ...zero, quotedLamports: halfHourQuote }, NOW), 'hardware_not_qualified');
  deny(decideBooking(installed, 'OPEN', zero, NOW), 'hardware_not_qualified');
  deny(decideBooking(installed, 'LICENSED', zero, NOW), 'hardware_not_qualified');
  assert.equal(decideBooking(installed, 'EXPERIMENTAL', { ...zero, quotedLamports: 1n }, NOW).allowed, false);
  // The free experiment is admitted, and bound to the image the server is configured with.
  assert.equal(decideBooking(installed, 'EXPERIMENTAL', zero, NOW).allowed, true);
  const launch = decideLaunch(installed, 'EXPERIMENTAL', { ...zero, workspaceSlug: 'compute' }, NOW);
  assert.equal(launch.allowed, true);
  const render = readFileSync(fileURLToPath(new URL('../../../render.yaml', import.meta.url)), 'utf8');
  const configured = /STAGING_COMPUTE_IMAGE_DIGEST\s+value: (sha256:[a-f0-9]{64})/.exec(render)?.[1];
  assert.equal(launch.allowed && launch.bound.imageDigest, configured);
  deny(decideBooking(installed, 'EXPERIMENTAL', { ...zero, accelerators: [{ ...gpu, driverVersion: '611.00' }] }, NOW), 'driver_not_qualified');
  deny(decideBooking(installed, 'EXPERIMENTAL', { ...zero, accelerators: [{ ...gpu, model: 'NVIDIA GeForce GTX 1660' }] }, NOW), 'hardware_not_qualified');
  // VS Code: only the image without Copilot that was read and run, and only for free.
  const editor = decideLaunch(installed, 'EXPERIMENTAL', { ...zero, workspaceSlug: 'developer' }, NOW);
  assert.equal(editor.allowed && editor.bound.imageDigest, 'sha256:d0030e51ed51cf763f821f5d0c8ca6a3a73ff4c9010d2f5a350318a07f3a4181');
  assert.equal(decideLaunch(installed, 'EXPERIMENTAL', { ...zero, quotedLamports: 1n, workspaceSlug: 'developer' }, NOW).allowed, false);
  assert.equal(decideLaunch(installed, 'OPEN', { ...zero, workspaceSlug: 'developer' }, NOW).allowed, false);
  // The three spaces of the free-software image that was read and run: only for free too.
  for (const workspaceSlug of ['data', 'ai', 'security-lab']) {
    const space = decideLaunch(installed, 'EXPERIMENTAL', { ...zero, workspaceSlug }, NOW);
    assert.equal(space.allowed && space.bound.imageDigest, 'sha256:1dd16037ab350299e05713e2056f381871ca8816d24f64f5fe9e0f8ab23462f1');
    assert.equal(decideLaunch(installed, 'EXPERIMENTAL', { ...zero, quotedLamports: 1n, workspaceSlug }, NOW).allowed, false);
    assert.equal(decideLaunch(installed, 'OPEN', { ...zero, workspaceSlug }, NOW).allowed, false);
  }
  // Spaces with a screen: only the published image that was read and run, and only for free.
  for (const workspaceSlug of ['gaming', 'cloud-desktop', 'creator', 'video', 'audio']) {
    const space = decideLaunch(installed, 'EXPERIMENTAL', { ...zero, workspaceSlug }, NOW);
    assert.equal(space.allowed && space.bound.imageDigest, 'sha256:03883b7f9aaa987be18957a2c60efdfb8513cf010aa158cca4f37ec183fe18b8');
    assert.equal(decideLaunch(installed, 'EXPERIMENTAL', { ...zero, quotedLamports: 1n, workspaceSlug }, NOW).allowed, false);
    assert.equal(decideLaunch(installed, 'OPEN', { ...zero, workspaceSlug }, NOW).allowed, false);
  }
  for (const workspaceSlug of ['api', 'mobile', 'cad', 'vm-gpu']) {
    deny(decideLaunch(installed, 'EXPERIMENTAL', { ...zero, workspaceSlug }, NOW), 'engine_not_qualified');
  }
});

test('with complete synthetic evidence only, zero-cost Compute can pass while paid or unqualified launches cannot', () => {
  const evidence = new EvidenceStore();
  const registry = fixtureRegistry(evidence);
  // A test fixture, NOT approval for real equipment or a registry to deploy.
  const exp = registry.profiles.EXPERIMENTAL;
  Object.assign(exp.hardware[0]!, { vendor: gpu.vendor, model: gpu.model, minVramMiB: 4096 });
  Object.assign(exp.drivers[0]!, { vendor: gpu.vendor, version: gpu.driverVersion });
  registry.offer = { mode: 'zero-royalty', combinations: [] };
  const lab = loadAdmissionRegistry(writeRegistry(registry, evidence));
  assert.equal(lab.invalid, null);
  assert.equal(decideBooking(lab, 'EXPERIMENTAL', zero, NOW).allowed, true);
  const launch = decideLaunch(lab, 'EXPERIMENTAL', { ...zero, workspaceSlug: 'compute' }, NOW);
  assert.equal(launch.allowed, true);
  assert.equal(launch.allowed && launch.bound.imageDigest, exp.images[0]!.digest);
  deny(decideBooking(lab, 'EXPERIMENTAL', { ...zero, quotedLamports: 1n }, NOW), 'profile_disabled_in_zero_royalty_offer');
  deny(decideBooking(lab, 'EXPERIMENTAL', { ...zero, accelerators: [{ ...gpu, driverVersion: '592.82' }] }, NOW), 'driver_not_qualified');
  deny(decideLaunch(lab, 'EXPERIMENTAL', { ...zero, workspaceSlug: 'developer' }, NOW), 'engine_not_qualified');
});
