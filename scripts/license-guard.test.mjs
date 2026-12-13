import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import test from 'node:test';
import { auditNpmLocks } from './license-guard.mjs';
import { inventoryLock } from './open-runtime-inventory.mjs';

const notice = Buffer.from('Copyright Example Contributors. Permission is granted...');
const noticeHash = createHash('sha256').update(notice).digest('hex');
const lock = (overrides = {}) => inventoryLock(Buffer.from(JSON.stringify({ packages: {
  '': { name: 'fixture' },
  'node_modules/example': {
    version: '1.0.0', license: 'MIT', resolved: 'https://registry.npmjs.org/example/-/example-1.0.0.tgz',
    integrity: `sha512-${createHash('sha512').update('tarball').digest('base64')}`, ...overrides,
  },
} })), 'fixture/package-lock.json');
const review = {
  ...lock().packages[0], license: 'MIT', commercialUse: true, hosting: true, redistribution: true,
  mandatoryRoyalties: false, upstreamEvidence: 'https://example.org/source/LICENSE',
  evidence: { notice: noticeHash },
};
const audit = (options = {}) => auditNpmLocks({
  locks: [lock()], readEvidence: hash => hash === noticeHash ? notice : null,
  policy: { schema: 1, profile: 'open', licenseRequirements: {
    MIT: [], 'AGPL-3.0-only': ['copyleft-review', 'corresponding-source', 'network-source-offer'],
  }, reviews: options.reviews ?? [review] },
  ...options,
});

test('allows an exact reviewed dependency and compiles its verified notice once', () => {
  const result = audit({ locks: [lock(), lock()] });
  assert.equal(result.passed, true);
  assert.deepEqual(result.notices, [notice.toString()]);
});

test('unknown metadata and changed provenance block a release', () => {
  assert.deepEqual(audit({ locks: [lock({ license: null })] }).findings[0].reasons, ['license-unknown']);
  assert.equal(audit({ locks: [lock({ resolved: 'https://example.org/other.tgz' })] }).passed, false);
  assert.equal(audit({ locks: [lock({ version: '1.0.1' })] }).passed, false);
});

test('hosting, redistribution, royalties and notice integrity are enforced', () => {
  for (const [field, value] of [['hosting', false], ['redistribution', false], ['mandatoryRoyalties', true]]) {
    assert.ok(audit({ reviews: [{ ...review, [field]: value }] }).findings[0].reasons.includes('rights-incomplete-or-restricted'));
  }
  const result = audit({ readEvidence: () => Buffer.from('modified notice') });
  assert.deepEqual(result.findings[0].reasons, ['invalid-evidence:notice']);
  assert.deepEqual(result.notices, []);
});

test('restrictive licenses and incomplete copyleft evidence are blocked', () => {
  const restricted = lock({ license: 'BUSL-1.1' });
  assert.ok(audit({ locks: [restricted], reviews: [{ ...review, ...restricted.packages[0], license: 'BUSL-1.1' }] })
    .findings[0].reasons.includes('license-not-approved-for-open'));
  const agpl = lock({ license: 'AGPL-3.0-only' });
  const result = audit({ locks: [agpl], reviews: [{ ...review, ...agpl.packages[0], license: 'AGPL-3.0-only' }] });
  assert.deepEqual(result.findings[0].reasons, [
    'invalid-evidence:copyleft-review', 'invalid-evidence:corresponding-source', 'invalid-evidence:network-source-offer',
  ]);
});

test('incremental checks inherit only exact entries and never grant release approval', () => {
  assert.equal(audit({ baseline: [lock()], reviews: [] }).inheritedEntries, 1);
  assert.equal(audit({ baseline: [lock({ dev: true })], reviews: [] }).passed, false);
  assert.equal(audit({ reviews: [] }).passed, false);
});
