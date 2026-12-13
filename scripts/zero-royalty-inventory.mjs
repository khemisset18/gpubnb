#!/usr/bin/env node
// Writes the package inventories of the ecosystems that the npm License Guard does not
// cover, for the Zero Royalty rights registry (compliance/inventory/*.json):
//
//   cargo-<name>.json  every crate of a Cargo.lock reachable from the GPUbnb crates, with
//                      the licence declared in the Cargo.toml of its published .crate
//                      archive (verified against the Cargo.lock checksum);
//   python-agent.json  the exact set pip resolves for the agent's pinned requirements
//                      (Linux x86_64, CPython 3.12), with archive digests and the licence
//                      metadata of each distribution.
//
// It needs the network (static.crates.io, pypi.org) and is run by hand when a lockfile
// or a pin changes; `node scripts/zero-royalty.mjs check` then verifies offline that the
// inventories still match the lockfiles they were made from.
//
//   node scripts/zero-royalty-inventory.mjs [--cache DIR] [--cargo-only]
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { components } from './cargo-lock-components.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const sha256 = data => createHash('sha256').update(data).digest('hex');
const out = join(root, 'compliance', 'inventory');

// One inventory per distributed Rust artefact, so that each gets its own notices file.
export const CARGO_LOCKS = [
  { name: 'host-desktop', lock: 'Cargo.lock', roots: ['gpubnb-host-desktop'], context: 'host-desktop' },
  { name: 'gpu-escrow', lock: 'Cargo.lock', roots: ['gpu_escrow'], context: 'solana-program' },
  { name: 'control-gateway', lock: 'services/control-gateway/Cargo.lock', roots: ['gpubnb-control-gateway'], context: 'operator-service' },
];
export const PYTHON_SETS = [
  { name: 'agent', manifest: 'agent/pyproject.toml', also: ['requirements.txt'], context: 'agent' },
];

async function cargo(cacheDir) {
  for (const spec of CARGO_LOCKS) {
    const text = readFileSync(join(root, spec.lock), 'utf8');
    const all = await components({ lockText: text, roots: spec.roots, cacheDir });
    // GPUbnb's own workspace crates are not third-party components (INTELLECTUAL_PROPERTY_AUDIT.md).
    const crates = all.filter(c => c.source !== 'workspace').map(c => ({ ...c, contexts: [spec.context] }));
    const ownCrates = all.filter(c => c.source === 'workspace').map(c => `${c.name}@${c.version}`);
    const doc = { schema: 1, ecosystem: 'cargo', lock: spec.lock, lockSha256: sha256(Buffer.from(text)), roots: spec.roots, context: spec.context, ownCrates,
      note: 'Superset: Cargo.lock edges do not separate build dependencies, proc macros, optional features or other targets.', crates };
    writeFileSync(join(out, `cargo-${spec.name}.json`), JSON.stringify(doc, null, 1) + '\n');
    process.stderr.write(`cargo ${spec.name}: ${crates.length} crates\n`);
  }
}

function requirementsOf(spec) {
  const toml = readFileSync(join(root, spec.manifest), 'utf8');
  const block = /^dependencies\s*=\s*\[([\s\S]*?)\]/m.exec(toml)?.[1] ?? '';
  const pins = [...block.matchAll(/"([^"]+)"/g)].map(m => m[1]);
  for (const extra of spec.also) {
    for (const line of readFileSync(join(root, extra), 'utf8').split('\n')) if (line.trim() && !line.startsWith('#')) pins.push(line.trim());
  }
  return [...new Set(pins)];
}

function python() {
  for (const spec of PYTHON_SETS) {
    const pins = requirementsOf(spec);
    const work = mkdtempSync(join(tmpdir(), 'gpubnb-pip-'));
    const report = join(work, 'report.json');
    const run = spawnSync('python3', ['-m', 'pip', 'install', '--quiet', '--dry-run', '--ignore-installed',
      '--only-binary=:all:', '--platform', 'manylinux_2_28_x86_64', '--platform', 'manylinux_2_17_x86_64', '--platform', 'manylinux2014_x86_64', '--platform', 'linux_x86_64', '--python-version', '3.12', '--implementation', 'cp', '--target', join(work, 't'), '--report', report, ...pins], { encoding: 'utf8' });
    if (run.status !== 0) throw new Error(`pip resolution failed: ${run.stderr}`);
    const installs = JSON.parse(readFileSync(report, 'utf8')).install;
    const packages = [];
    for (const item of installs) {
      const md = item.metadata;
      const url = item.download_info.url;
      const expected = item.download_info.archive_info?.hashes?.sha256 ?? item.download_info.archive_info?.hash?.replace(/^sha256=/, '');
      // The licence is read from the METADATA of the wheel itself (pip's report drops
      // License-Expression), after checking the wheel against the index digest.
      const wheel = join(work, url.split('/').pop());
      const got = spawnSync('curl', ['-sSfL', '--max-time', '120', '-o', wheel, url]);
      if (got.status !== 0 || sha256(readFileSync(wheel)) !== expected) throw new Error(`wheel digest mismatch for ${md.name}`);
      const meta = spawnSync('python3', ['-I', '-c', `import sys,zipfile,json
z=zipfile.ZipFile(sys.argv[1]); n=[x for x in z.namelist() if x.endswith('.dist-info/METADATA')][0]
t=z.read(n).decode('utf-8','replace').split('\\n\\n',1)[0]
h={}
for line in t.split('\\n'):
  if ':' in line and not line.startswith(' '):
    k,v=line.split(':',1); h.setdefault(k.strip(),[]).append(v.strip())
print(json.dumps({'expr':(h.get('License-Expression') or [None])[0],'license':(h.get('License') or [None])[0],'files':h.get('License-File',[]),'classifiers':[c for c in h.get('Classifier',[]) if c.startswith('License ::')]}))`, wheel], { encoding: 'utf8' });
      if (meta.status !== 0) throw new Error(`cannot read METADATA of ${md.name}: ${meta.stderr}`);
      const lic = JSON.parse(meta.stdout);
      packages.push({ name: md.name.toLowerCase(), version: md.version, archive: url, sha256: expected,
        licenseExpression: lic.expr, license: lic.license && lic.license.length > 120 ? `${lic.license.slice(0, 120)}…` : lic.license,
        licenseFiles: lic.files, classifiers: lic.classifiers, requested: item.requested });
    }
    packages.sort((a, b) => a.name.localeCompare(b.name));
    const inputs = [spec.manifest, ...spec.also].map(path => ({ path, sha256: sha256(readFileSync(join(root, path))) }));
    const doc = { schema: 1, ecosystem: 'pypi', context: spec.context, inputs, platform: 'manylinux_2_28 x86_64, CPython 3.12', pins,
      note: 'Top-level requirements are pinned; transitive versions are what pip resolved on the date of generation and are not locked by the repository.', packages };
    writeFileSync(join(out, `python-${spec.name}.json`), JSON.stringify(doc, null, 1) + '\n');
    process.stderr.write(`python ${spec.name}: ${packages.length} distributions\n`);
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const args = process.argv.slice(2);
  const i = args.indexOf('--cache');
  const cacheDir = i >= 0 ? args[i + 1] : join(tmpdir(), 'gpubnb-crates');
  mkdirSync(cacheDir, { recursive: true });
  mkdirSync(out, { recursive: true });
  // Cargo inventories are deterministic for a given Cargo.lock and are re-derived in CI.
  // The Python set is not: only the top-level requirements are pinned, so pip may resolve
  // newer transitive versions later (recorded as a finding, see LICENSE_AUDIT.md).
  await cargo(cacheDir);
  if (!args.includes('--cargo-only')) python();
}
