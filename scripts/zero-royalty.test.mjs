// Tests of the Zero Royalty guard: one positive and one negative case per refusal type,
// then repository-level checks on a copy of the working tree.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { buildRegistry, check, classify, decide, decideFirmwareProfiles, RIGHTS } from './zero-royalty.mjs';

const ROOT = fileURLToPath(new URL('../', import.meta.url));
const policy = JSON.parse(readFileSync(join(ROOT, 'compliance/open-policy.json'), 'utf8'));
const TODAY = '2026-12-13';
const all = value => Object.fromEntries(RIGHTS.map(r => [r, value]));
const base = (overrides = {}) => ({
  id: 'npm:example@1.0.0', name: 'example', version: '1.0.0', licenseClass: 'permissive', spdx: 'MIT', rights: all('ALLOWED'),
  obligations: ['notice'], contexts: ['operator-service'], digest: `sha256:${'a'.repeat(64)}`, evidence: [], evidenceLevel: 'archive', reviewBy: '2027-12-13', ...overrides,
});
const run = (entry, options = {}) => decide(entry, policy, { evidenceIds: new Set(['ev-1']), today: TODAY, notices: () => true, ...options });
const codes = decision => [...new Set(decision.reasons.map(r => r.split(':')[0]))].sort();

test('SPDX expressions: OR elects the most permissive alternative, AND keeps the strictest', () => {
  assert.equal(classify('MIT', policy).class, 'permissive');
  assert.equal(classify('MIT OR Apache-2.0', policy).class, 'permissive');
  assert.equal(classify('MIT/Apache-2.0', policy).class, 'permissive');
  assert.equal(classify('Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT', policy).class, 'permissive');
  assert.equal(classify('(MIT OR Apache-2.0) AND Unicode-3.0', policy).class, 'permissive');
  assert.equal(classify('MIT OR Apache-2.0 OR LGPL-2.1-or-later', policy).class, 'permissive');
  assert.equal(classify('MPL-2.0', policy).class, 'weak-copyleft');
  assert.equal(classify('GPL-3.0-or-later', policy).class, 'strong-copyleft');
  assert.equal(classify('GPL-2.0-only WITH Linux-syscall-note', policy).class, 'strong-copyleft');
  assert.equal(classify('AGPL-3.0-only', policy).class, 'network-copyleft');
  assert.equal(classify('SSPL-1.0 OR AGPL-3.0-only', policy).class, 'network-copyleft');
});

test('non-commercial, source-available and unqualified custom licences are refused', () => {
  for (const id of ['SSPL-1.0', 'BUSL-1.1', 'Elastic-2.0', 'PolyForm-Noncommercial-1.0.0', 'CC-BY-NC-4.0', 'LicenseRef-Commons-Clause', 'LicenseRef-RSALv2', 'MIT AND SSPL-1.0', 'LicenseRef-Acme-Source-Available']) {
    assert.equal(classify(id, policy).class, 'blocked', id);
    assert.deepEqual(codes(run(base({ licenseClass: classify(id, policy).class, spdx: id, rights: all('DENIED') }))).includes('BLOCKED_LICENSE'), true, id);
  }
  for (const id of ['Foo-1.0', 'LicenseRef-acme', '(MIT', 'MIT AND', '', null]) assert.equal(classify(id, policy).class, 'unknown', String(id));
});

test('an entry whose twelve rights are established, pinned and evidenced is ALLOWED', () => {
  assert.deepEqual(run(base()), { status: 'ALLOWED', reasons: [] });
});

test('UNKNOWN_LICENSE and RIGHT_UNKNOWN: anything unknown is refused', () => {
  assert.deepEqual(codes(run(base({ licenseClass: 'unknown', spdx: null }))), ['UNKNOWN_LICENSE']);
  assert.equal(run(base({ licenseClass: 'unknown', spdx: null })).status, 'UNKNOWN');
  for (const right of RIGHTS) {
    const decision = run(base({ rights: { ...all('ALLOWED'), [right]: 'UNKNOWN' } }));
    assert.equal(decision.status, 'UNKNOWN', right);
    assert.deepEqual(decision.reasons, [`RIGHT_UNKNOWN:${right}`]);
  }
  assert.equal(run(base({ rights: { ...all('ALLOWED'), rental: 'MAYBE' } })).status, 'UNKNOWN');
  const missing = base(); delete missing.rights.remoteAccess;
  assert.equal(run(missing).status, 'UNKNOWN');
});

test('HOSTING_RESTRICTED: hosting, rental, customer workloads or remote access refused', () => {
  for (const right of ['thirdPartyHosting', 'rental', 'customerWorkloads', 'remoteAccess']) {
    const decision = run(base({ rights: { ...all('ALLOWED'), [right]: 'DENIED' } }));
    assert.equal(decision.status, 'DENIED');
    assert.deepEqual(decision.reasons, [`HOSTING_RESTRICTED:${right}`]);
  }
});

test('ROYALTY and EXTRA_AUTHORIZATION: a fee, a contract or a prior authorisation refuses', () => {
  assert.deepEqual(run(base({ rights: { ...all('ALLOWED'), noRoyalty: 'DENIED' } })), { status: 'DENIED', reasons: ['ROYALTY'] });
  for (const right of ['noExtraContract', 'noPriorAuthorisation']) {
    assert.deepEqual(run(base({ rights: { ...all('ALLOWED'), [right]: 'DENIED' } })), { status: 'DENIED', reasons: [`EXTRA_AUTHORIZATION:${right}`] });
    assert.deepEqual(run(base({ rights: { ...all('ALLOWED'), [right]: 'CONDITIONAL' } })), { status: 'DENIED', reasons: [`EXTRA_AUTHORIZATION:${right}`] });
  }
  assert.deepEqual(run(base({ rights: { ...all('ALLOWED'), modification: 'DENIED' } })), { status: 'DENIED', reasons: ['RIGHT_DENIED:modification'] });
});

test('MISSING_NOTICE: a distributed context needs the notice; a service that is not distributed does not', () => {
  const shipped = base({ contexts: ['host-desktop'] });
  assert.deepEqual(run(shipped, { notices: () => false }), { status: 'CONDITIONAL', reasons: ['MISSING_NOTICE:host-desktop'] });
  assert.deepEqual(run(shipped, { notices: () => true }), { status: 'ALLOWED', reasons: [] });
  assert.deepEqual(run(base({ contexts: ['operator-service'] }), { notices: () => false }), { status: 'ALLOWED', reasons: [] });
});

test('MISSING_SOURCE: copyleft distributed without a kept source archive, AGPL served without a source offer', () => {
  const gpl = base({ licenseClass: 'strong-copyleft', spdx: 'GPL-3.0-only', obligations: ['notice', 'corresponding-source'], contexts: ['iso'] });
  assert.deepEqual(run(gpl), { status: 'CONDITIONAL', reasons: ['MISSING_SOURCE:corresponding-source'] });
  assert.deepEqual(run({ ...gpl, sourceArchive: { url: 'https://example.invalid/src.tar.xz', sha256: 'b'.repeat(64) } }), { status: 'ALLOWED', reasons: [] });
  const agpl = base({ licenseClass: 'network-copyleft', spdx: 'AGPL-3.0-only', obligations: ['network-source-offer'], contexts: ['operator-service'] });
  assert.deepEqual(run(agpl), { status: 'CONDITIONAL', reasons: ['MISSING_SOURCE:network-source-offer'] });
  assert.deepEqual(run({ ...agpl, sourceOffer: 'https://example.invalid/source' }), { status: 'ALLOWED', reasons: [] });
});

test('UNPINNED and UNQUALIFIED_DOWNLOAD: a component must be pinned by digest; a download must be checked', () => {
  assert.deepEqual(run(base({ digest: null })), { status: 'UNKNOWN', reasons: ['UNPINNED'] });
  assert.deepEqual(run(base({ digest: 'sha256:short' })), { status: 'UNKNOWN', reasons: ['UNPINNED'] });
  assert.deepEqual(run(base({ digest: null, gitCommit: 'c'.repeat(40) })), { status: 'ALLOWED', reasons: [] });
  assert.deepEqual(codes(run(base({ category: 'dynamic-download', digestVerifiedInSource: false }))), ['UNQUALIFIED_DOWNLOAD']);
  assert.deepEqual(run(base({ category: 'dynamic-download', digestVerifiedInSource: true })), { status: 'ALLOWED', reasons: [] });
});

test('EVIDENCE_MISSING, EVIDENCE_EXPIRED and REVOKED refuse', () => {
  assert.deepEqual(run(base({ evidence: ['ev-1'] })), { status: 'ALLOWED', reasons: [] });
  assert.deepEqual(run(base({ evidence: ['ev-2'] })), { status: 'UNKNOWN', reasons: ['EVIDENCE_MISSING:ev-2'] });
  assert.deepEqual(run(base({ evidence: [], evidenceLevel: 'none: page not reachable' })), { status: 'UNKNOWN', reasons: ['EVIDENCE_MISSING:none'] });
  assert.deepEqual(run(base({ reviewBy: '2026-12-12' })), { status: 'UNKNOWN', reasons: ['EVIDENCE_EXPIRED:2026-12-12'] });
  assert.deepEqual(run(base({ reviewBy: null })), { status: 'UNKNOWN', reasons: ['EVIDENCE_EXPIRED:none'] });
  assert.deepEqual(run(base({ revoked: 'licence changed upstream' })), { status: 'DENIED', reasons: ['REVOKED:licence changed upstream'] });
});

test('NOT_APPLICABLE needs a justification and CONDITIONAL needs an obligation', () => {
  assert.deepEqual(run(base({ rights: { ...all('ALLOWED'), imageDistribution: 'NOT_APPLICABLE' } })), { status: 'UNKNOWN', reasons: ['RIGHT_UNJUSTIFIED:imageDistribution'] });
  assert.deepEqual(run(base({ rights: { ...all('ALLOWED'), imageDistribution: 'NOT_APPLICABLE' }, notApplicable: { imageDistribution: 'never shipped in an image' } })), { status: 'ALLOWED', reasons: [] });
  assert.deepEqual(run(base({ obligations: [], rights: { ...all('ALLOWED'), binaryDistribution: 'CONDITIONAL' } })), { status: 'CONDITIONAL', reasons: ['RIGHT_CONDITIONAL:binaryDistribution'] });
});

// ---------------------------------------------------------------------------------------
// Repository level: a copy of the working tree, altered one way at a time.
// ---------------------------------------------------------------------------------------
const workingTree = () => {
  const dir = mkdtempSync(join(tmpdir(), 'gpubnb-zr-'));
  const files = execFileSync('git', ['ls-files', '--cached', '--others', '--exclude-standard', '-z'], { cwd: ROOT }).toString().split('\0').filter(Boolean);
  for (const file of files) {
    try { mkdirSync(dirname(join(dir, file)), { recursive: true }); cpSync(join(ROOT, file), join(dir, file)); } catch { /* deleted in the working tree */ }
  }
  return dir;
};
let tree;
test.before(() => { tree = workingTree(); });
test.after(() => rmSync(tree, { recursive: true, force: true }));
const altered = (change, fn) => {
  const dir = mkdtempSync(join(tmpdir(), 'gpubnb-zr-alt-'));
  cpSync(tree, dir, { recursive: true });
  try { change(dir); return fn(check(dir, { today: TODAY })); } finally { rmSync(dir, { recursive: true, force: true }); }
};
const edit = (dir, path, fn) => writeFileSync(join(dir, path), fn(readFileSync(join(dir, path), 'utf8')));

test('the repository as committed passes: the registry matches its inputs', () => {
  assert.deepEqual(check(tree, { today: TODAY }).problems, []);
});

test('DIGEST_CHANGED: a lockfile that changed after its inventory fails', () => {
  altered(dir => edit(dir, 'services/control-gateway/Cargo.lock', t => `${t}\n`), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('DIGEST_CHANGED: services/control-gateway/Cargo.lock')), problems.join('\n')));
  altered(dir => edit(dir, 'agent/pyproject.toml', t => t.replace('"base58==2.1.1"', '"base58==2.1.2"')), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('DIGEST_CHANGED: agent/pyproject.toml')), problems.join('\n')));
});

test('DIGEST_CHANGED and NOT_IN_REGISTRY: a new base image or runtime image digest fails', () => {
  altered(dir => edit(dir, 'workspaces/gaming/Dockerfile', t => t.replace(/FROM linuxserver\/webtop@sha256:[a-f0-9]{64}/, `FROM linuxserver/webtop@sha256:${'d'.repeat(64)}`)), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('DIGEST_CHANGED: base image linuxserver/webtop@sha256:dddd')), problems.join('\n')));
  altered(dir => edit(dir, 'Dockerfile', t => `FROM alpine:3.21\n${t}`), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('NOT_IN_REGISTRY: base image alpine:3.21')), problems.join('\n')));
  altered(dir => edit(dir, 'agent/gpubnb_agent/runtime_images.py', t => t.replace('20cbe280416d58b27e5fa1353a6ab849853103eca05f9e310608370f266c3dc4', 'e'.repeat(64))), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('DIGEST_CHANGED: runtime image for data')), problems.join('\n')));
});

test('no silent exception: a hand-edited registry or list fails', () => {
  altered(dir => edit(dir, 'compliance/license-registry.json', t => t.replace('"id":"miner:lolminer@1.98a"', '"id":"miner:lolminer@1.98a","x":1').replace(/("id":"miner:lolminer@1.98a".*?"status":)"DENIED"/, '$1"ALLOWED"')), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('stale or edited: compliance/license-registry.json')), problems.join('\n')));
  altered(dir => edit(dir, 'compliance/approved-artifacts.json', t => t.replace('"artifacts": [', '"artifacts": [\n  { "id": "miner:lolminer@1.98a" },')), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('stale or edited: compliance/approved-artifacts.json')), problems.join('\n')));
  altered(dir => edit(dir, 'compliance/blocked-artifacts.json', t => t.replace(/\{\s*"id": "miner:lolminer@1\.98a"[\s\S]*?\n  \},?\n/, '')), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('stale or edited: compliance/blocked-artifacts.json')), problems.join('\n')));
});

test('an un-inventoried download or an unpinned CDN script changes the registry and fails until it is recorded', () => {
  altered(dir => edit(dir, 'workspaces/developer/Dockerfile', t => `${t}\nRUN curl -fsSLo /tmp/tool.tar.gz https://downloads.example.org/tool-1.0.tar.gz\n`), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('stale or edited: compliance/license-registry.json')), problems.join('\n')));
  altered(dir => edit(dir, 'apps/web/auth.html', t => t.replace('<head>', '<head><script src="https://cdn.example.org/lib.js"></script>')), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('stale or edited: compliance/blocked-artifacts.json')), problems.join('\n')));
});

test('altered or missing evidence fails', () => {
  const sources = JSON.parse(readFileSync(join(ROOT, 'compliance/evidence/sources.json'), 'utf8'));
  const first = sources.sources[0].file;
  altered(dir => edit(dir, first, t => `${t} `), ({ problems }) => assert.ok(problems.includes(`evidence altered: ${first}`), problems.join('\n')));
  altered(dir => rmSync(join(dir, first)), ({ problems }) => assert.ok(problems.includes(`evidence file missing: ${first}`), problems.join('\n')));
});

test('expired review dates change the decisions and fail until the evidence is reviewed again', () => {
  const dir = mkdtempSync(join(tmpdir(), 'gpubnb-zr-late-'));
  cpSync(tree, dir, { recursive: true });
  try {
    const { problems } = check(dir, { today: '2028-01-01' });
    assert.ok(problems.some(p => p.startsWith('stale or edited: compliance/approved-artifacts.json')), problems.join('\n'));
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('the admission offer cannot cite a component that is not ALLOWED, or another registry', () => {
  const component = { component: 'miner:lolminer@1.98a', digest: 'sha256:0b8078299654a12846e4967f1db3506409cfb8b1031687a910965d1a99c6f270',
    rights: { status: 'APPROVED', registrySha256: 'f'.repeat(64), reviewBy: '2027-06-01T00:00:00.000Z', evidence: { sha256: 'f'.repeat(64), uri: 'x' } } };
  altered(dir => edit(dir, 'apps/api/admission/registry.json', t => {
    const reg = JSON.parse(t);
    reg.offer.combinations.push({ id: 'zr', hardware: 'h', driver: 'd', engine: 'e', image: 'i', firmware: [], system: component, models: [], codecs: [], virtualisation: 'container', usage: 'commercial-rental', evidence: component.rights.evidence });
    return JSON.stringify(reg);
  }), ({ problems }) => {
    assert.ok(problems.includes('admission combination zr offers miner:lolminer@1.98a, which is DENIED'), problems.join('\n'));
    assert.ok(problems.includes('admission combination zr cites another license-registry.json'), problems.join('\n'));
  });
});

test('Host Desktop notices count only when the installer bundles them', () => {
  altered(dir => edit(dir, 'apps/host-desktop/src-tauri/tauri.conf.json', t => { const c = JSON.parse(t); delete c.bundle.resources; return JSON.stringify(c, null, 2); }), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('stale or edited: compliance/license-registry.json')), problems.join('\n')));
});

test('evidence files are named by the SHA-256 of their bytes', () => {
  const sources = JSON.parse(readFileSync(join(ROOT, 'compliance/evidence/sources.json'), 'utf8'));
  for (const s of sources.sources) assert.equal(createHash('sha256').update(readFileSync(join(ROOT, s.file))).digest('hex'), s.sha256, s.id);
});

test('GPUbnb OS packages: copyleft needs its source, a missing copyright file or digest refuses, the reference must come from CI', () => {
  const os = 'compliance/os/gpubnb-os-open.packages.json';
  const withPackage = (dir, change) => edit(dir, os, t => { const r = JSON.parse(t); change(r.packages.find(p => p.name === 'adduser'), r); return `${JSON.stringify(r, null, 1)}\n`; });
  const reasonsOf = (dir, id) => buildRegistry(dir, { today: TODAY }).registry.components.find(c => c.id === id).reasons;
  const scratch = mkdtempSync(join(tmpdir(), 'gpubnb-zr-os-'));
  try {
    cpSync(tree, scratch, { recursive: true });
    const id = `deb:adduser@${JSON.parse(readFileSync(join(scratch, os), 'utf8')).packages.find(p => p.name === 'adduser').version}`;
    // GPL-2.0-or-later, copyright file in the image, archive digest recorded: only the source is missing.
    withPackage(scratch, p => { p.licences = ['GPL-2.0-or-later']; p.debSha256 = 'f'.repeat(64); p.copyright = true; });
    assert.deepEqual(reasonsOf(scratch, id), ['MISSING_SOURCE:corresponding-source']);
    withPackage(scratch, p => { p.copyright = false; p.debSha256 = null; });
    assert.deepEqual(reasonsOf(scratch, id), ['MISSING_NOTICE:iso', 'MISSING_SOURCE:corresponding-source', 'UNPINNED']);
    withPackage(scratch, p => { p.licences = null; p.copyright = true; p.debSha256 = 'f'.repeat(64); });
    assert.ok(reasonsOf(scratch, id).includes('UNKNOWN_LICENSE:none'), 'a free-text copyright file needs a human reading');
  } finally { rmSync(scratch, { recursive: true, force: true }); }
  altered(dir => withPackage(dir, (p, r) => { delete r.provenance; }), ({ problems }) =>
    assert.ok(problems.includes('compliance/os/gpubnb-os-open.packages.json has no CI provenance (regenerate it from a CI build)'), problems.join('\n')));
  altered(dir => withPackage(dir, p => { p.version = '9.9'; }), ({ problems }) =>
    assert.ok(problems.some(p => p.startsWith('stale or edited: compliance/license-registry.json')), problems.join('\n')));
});

test('firmware profile FW_R1 waives only modification rights, only for GPU firmware', () => {
  const firmware = base({ id: 'gpu-firmware:x', category: 'gpu-firmware', licenseClass: 'custom', spdx: 'LicenseRef-x', evidence: ['ev-1'],
    rights: { ...all('ALLOWED'), modification: 'DENIED', modifiedRedistribution: 'DENIED' } });
  const strict = run(firmware);
  assert.equal(strict.status, 'DENIED');
  const fw = decideFirmwareProfiles(firmware, policy, strict).OPEN_ZERO_ROYALTY_FW_R1;
  assert.equal(fw.status, 'ALLOWED');
  assert.deepEqual(fw.waived, ['RIGHT_DENIED:modification', 'RIGHT_DENIED:modifiedRedistribution']);
  // A rental restriction is never waived (NVIDIA LICENCE.nvidia: "No Rental").
  const noRental = { ...firmware, rights: { ...firmware.rights, rental: 'DENIED' } };
  assert.equal(decideFirmwareProfiles(noRental, policy, run(noRental)).OPEN_ZERO_ROYALTY_FW_R1.status, 'DENIED');
  // A royalty is never waived.
  const royalty = { ...firmware, rights: { ...firmware.rights, noRoyalty: 'DENIED' } };
  assert.equal(decideFirmwareProfiles(royalty, policy, run(royalty)).OPEN_ZERO_ROYALTY_FW_R1.status, 'DENIED');
  // Other reasons (here: no pin) still refuse.
  const unpinned = { ...firmware, digest: null };
  assert.equal(decideFirmwareProfiles(unpinned, policy, run(unpinned)).OPEN_ZERO_ROYALTY_FW_R1.status, 'UNKNOWN');
  // A driver or any other category is never judged by the firmware profile.
  const driver = { ...firmware, category: 'gpu-driver' };
  assert.deepEqual(decideFirmwareProfiles(driver, policy, run(driver)), {});
});

test('the committed registry: AMD and Intel firmware pass FW_R1 rights, NVIDIA GSP does not', () => {
  const registry = JSON.parse(readFileSync(join(ROOT, 'compliance/license-registry.json'), 'utf8'));
  const byId = id => registry.components.find(c => c.id === id);
  for (const id of ['gpu-firmware:amdgpu-linux-firmware', 'gpu-firmware:intel-guc-huc-dmc']) {
    assert.equal(byId(id).status, 'DENIED', id);
    assert.ok(!byId(id).profiles.OPEN_ZERO_ROYALTY_FW_R1.reasons.some(r => /^(RIGHT_|HOSTING_|ROYALTY|EXTRA_)/.test(r)), id);
  }
  assert.equal(byId('gpu-firmware:nvidia-gsp-linux-firmware').profiles.OPEN_ZERO_ROYALTY_FW_R1.status, 'DENIED');
});
