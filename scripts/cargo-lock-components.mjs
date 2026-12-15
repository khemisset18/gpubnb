#!/usr/bin/env node
// Lists the crates that can be linked into a Rust artefact from the upstream Cargo.lock
// at the exact release commit, with the licence each crate declares in the Cargo.toml
// of its published .crate archive. The archive is fetched from static.crates.io and
// verified against the Cargo.lock checksum before it is read.
//
//   node scripts/cargo-lock-components.mjs CARGO_LOCK_URL SHA256 ROOT_CRATE[,ROOT...] [--cache DIR]
//
// The result is a superset: dependency edges in Cargo.lock do not distinguish build
// dependencies, procedural macros, optional features or other targets.
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gunzipSync } from 'node:zlib';

const sha256 = data => createHash('sha256').update(data).digest('hex');

export function parseCargoLock(text) {
  const packages = [];
  let current = null;
  let inDeps = false;
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (line === '[[package]]') { current = { dependencies: [] }; packages.push(current); inDeps = false; continue; }
    if (!current) continue;
    if (line.startsWith('[') && line !== '[[package]]') { current = null; continue; }
    if (inDeps) {
      if (line === ']') { inDeps = false; continue; }
      const dep = /^"([^"]+)",?$/.exec(line);
      if (dep) current.dependencies.push(dep[1]);
      continue;
    }
    const kv = /^(\w+)\s*=\s*(.*)$/.exec(line);
    if (!kv) continue;
    if (kv[1] === 'dependencies') {
      if (kv[2] === '[') inDeps = true;
      else current.dependencies.push(...[...kv[2].matchAll(/"([^"]+)"/g)].map(match => match[1]));
    } else if (/^".*"$/.test(kv[2])) {
      current[kv[1]] = kv[2].slice(1, -1);
    }
  }
  return packages;
}

export function reachable(packages, roots) {
  const byName = new Map();
  for (const pkg of packages) {
    if (!byName.has(pkg.name)) byName.set(pkg.name, []);
    byName.get(pkg.name).push(pkg);
  }
  const resolveDep = spec => {
    const [name, version] = spec.split(' ');
    const candidates = byName.get(name) ?? [];
    const found = version ? candidates.find(pkg => pkg.version === version) : candidates[0];
    if (!found || (!version && candidates.length !== 1)) throw new Error(`cannot resolve ${spec}`);
    return found;
  };
  const seen = new Set();
  const queue = roots.map(name => {
    const found = byName.get(name);
    if (!found || found.length !== 1) throw new Error(`root crate ${name} not unique in Cargo.lock`);
    return found[0];
  });
  while (queue.length) {
    const pkg = queue.pop();
    const key = `${pkg.name}@${pkg.version}`;
    if (seen.has(key)) continue;
    seen.add(key);
    for (const dep of pkg.dependencies) queue.push(resolveDep(dep));
  }
  return packages.filter(pkg => seen.has(`${pkg.name}@${pkg.version}`));
}

function tarFile(buffer, wanted) {
  const tar = gunzipSync(buffer);
  for (let offset = 0; offset + 512 <= tar.length;) {
    const header = tar.subarray(offset, offset + 512);
    if (header.every(byte => byte === 0)) break;
    const name = header.subarray(0, 100).toString('utf8').replace(/\0.*$/s, '');
    const prefix = header.subarray(345, 500).toString('utf8').replace(/\0.*$/s, '');
    const size = Number.parseInt(header.subarray(124, 136).toString('utf8').replace(/\0.*$/s, '').trim() || '0', 8);
    const path = prefix ? `${prefix}/${name}` : name;
    if (wanted(path)) return { path, data: tar.subarray(offset + 512, offset + 512 + size) };
    offset += 512 + Math.ceil(size / 512) * 512;
  }
  return null;
}

async function crateLicense(pkg, cacheDir) {
  const file = join(cacheDir, `${pkg.name}-${pkg.version}.crate`);
  let bytes = existsSync(file) ? readFileSync(file) : null;
  if (!bytes || sha256(bytes) !== pkg.checksum) {
    const url = `https://static.crates.io/crates/${pkg.name}/${pkg.name}-${pkg.version}.crate`;
    for (let attempt = 1; ; attempt += 1) {
      try {
        const response = await fetch(url, { headers: { 'User-Agent': 'license-inventory-script' } });
        if (!response.ok) throw new Error(`HTTP ${response.status} ${url}`);
        bytes = Buffer.from(await response.arrayBuffer());
        break;
      } catch (error) {
        if (attempt >= 4) throw error;
        await new Promise(done => setTimeout(done, 1000 * attempt));
      }
    }
    if (sha256(bytes) !== pkg.checksum) throw new Error(`checksum mismatch for ${pkg.name} ${pkg.version}`);
    writeFileSync(file, bytes);
  }
  const manifest = tarFile(bytes, path => path === `${pkg.name}-${pkg.version}/Cargo.toml`);
  if (!manifest) throw new Error(`no Cargo.toml in ${pkg.name} ${pkg.version}`);
  const text = manifest.data.toString('utf8');
  const packageSection = text.split(/^\[(?!package\])/m)[0];
  const license = /^license\s*=\s*"([^"]+)"/m.exec(packageSection)?.[1] ?? null;
  const licenseFile = /^license-file\s*=\s*"([^"]+)"/m.exec(packageSection)?.[1] ?? null;
  return { license, licenseFile };
}

export async function components({ lockText, roots, cacheDir }) {
  const packages = reachable(parseCargoLock(lockText), roots);
  const result = [];
  const queue = [...packages];
  const workers = Array.from({ length: 8 }, async () => {
    for (let pkg = queue.shift(); pkg; pkg = queue.shift()) {
      if (!pkg.source) { result.push({ name: pkg.name, version: pkg.version, source: 'workspace', license: null }); continue; }
      if (!pkg.source.startsWith('registry+https://github.com/rust-lang/crates.io-index')) {
        result.push({ name: pkg.name, version: pkg.version, source: pkg.source, license: null });
        continue;
      }
      const { license, licenseFile } = await crateLicense(pkg, cacheDir);
      result.push({ name: pkg.name, version: pkg.version, source: 'crates.io', checksum: pkg.checksum, license, ...(licenseFile ? { licenseFile } : {}) });
    }
  });
  await Promise.all(workers);
  return result.sort((a, b) => a.name.localeCompare(b.name) || a.version.localeCompare(b.version));
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const cacheIndex = args.indexOf('--cache');
  const cacheDir = cacheIndex >= 0 ? resolve(args.splice(cacheIndex, 2)[1]) : join(tmpdir(), 'gpubnb-crates');
  const [url, expected, roots] = args;
  if (!url || !/^[a-f0-9]{64}$/.test(expected ?? '') || !roots) throw new Error('Usage: cargo-lock-components.mjs URL SHA256 ROOTS');
  mkdirSync(cacheDir, { recursive: true });
  const response = await fetch(url, { redirect: 'error' });
  const lockText = Buffer.from(await response.arrayBuffer());
  if (sha256(lockText) !== expected) throw new Error(`Cargo.lock digest ${sha256(lockText)} does not match`);
  const list = await components({ lockText: lockText.toString('utf8'), roots: roots.split(','), cacheDir });
  process.stdout.write(JSON.stringify({ cargoLock: url, sha256: expected, roots: roots.split(','), crates: list }, null, 2) + '\n');
}
