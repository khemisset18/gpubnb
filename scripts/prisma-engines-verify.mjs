#!/usr/bin/env node
// Pins the native Prisma engines that @prisma/engines downloads at install time.
//
//   node scripts/prisma-engines-verify.mjs fetch [--cache DIR]
//     Downloads every pinned engine from binaries.prisma.sh, checks the compressed and
//     uncompressed SHA-256, the prisma-engines commit embedded in the binary, and that
//     every crate path compiled into it belongs to the reviewed component inventory.
//   node scripts/prisma-engines-verify.mjs installed NODE_MODULES_DIR
//     After `npm ci`, refuses any engine file in @prisma/engines or .prisma/client whose
//     digest is not pinned, and requires the schema engine and the query engine library.
import { createHash } from 'node:crypto';
import { gunzipSync } from 'node:zlib';
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const pinnedPath = join(root, 'config/license-guard/components/prisma-engines-c2990dca-downloads.json');
const ENGINE_FILE = /^(libquery_engine-.+\.(so|dylib)\.node|query_engine-.+\.dll\.node|schema-engine-.+|query-engine-.+)$/;

const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');

export function embeddedCrates(bytes) {
  const text = bytes.toString('latin1');
  const found = new Set();
  for (const match of text.matchAll(/(?:cargo\/registry\/src\/[^/]+|cargo\/git\/checkouts\/[^/]+\/[0-9a-f]+)\/([A-Za-z0-9_-]+-\d+\.\d+\.\d+[A-Za-z0-9.+-]*)\//g)) found.add(match[1]);
  return [...found].sort();
}

export function checkEngine(bytes, artefact, inventory) {
  const problems = [];
  if (sha256(bytes) !== artefact.sha256) problems.push(`sha256 ${sha256(bytes)} != pinned ${artefact.sha256}`);
  if (!bytes.includes(Buffer.from(inventory.commit))) problems.push(`prisma-engines commit ${inventory.commit} not embedded`);
  const known = new Set(inventory.crates.map(crate => `${crate.name}-${crate.version}`));
  const outside = embeddedCrates(bytes).filter(name => !known.has(name));
  if (outside.length) problems.push(`crates outside the reviewed inventory: ${outside.join(', ')}`);
  return problems;
}

async function download(url) {
  for (let attempt = 1; ; attempt += 1) {
    try {
      const response = await fetch(url, { redirect: 'error' });
      if (!response.ok) throw new Error(`HTTP ${response.status} for ${url}`);
      return Buffer.from(await response.arrayBuffer());
    } catch (error) {
      if (attempt >= 4) throw error;
      await new Promise(done => setTimeout(done, 2000 * 2 ** attempt));
    }
  }
}

async function fetchMode(cacheDir) {
  const pinned = JSON.parse(readFileSync(pinnedPath, 'utf8'));
  const inventory = JSON.parse(readFileSync(join(root, pinned.componentInventory), 'utf8'));
  const failures = [];
  for (const artefact of pinned.artefacts) {
    const cached = cacheDir ? join(cacheDir, `${artefact.gzSha256}.gz`) : null;
    let gz = cached && existsSync(cached) ? readFileSync(cached) : null;
    if (!gz || sha256(gz) !== artefact.gzSha256) {
      gz = await download(artefact.url);
      if (cached) { mkdirSync(cacheDir, { recursive: true }); writeFileSync(cached, gz); }
    }
    if (sha256(gz) !== artefact.gzSha256) { failures.push(`${artefact.url}: gzip sha256 ${sha256(gz)} != pinned ${artefact.gzSha256}`); continue; }
    const problems = checkEngine(gunzipSync(gz), artefact, { commit: pinned.commit, crates: inventory.crates });
    if (problems.length) failures.push(`${artefact.url}: ${problems.join('; ')}`);
    else console.log(`ok ${artefact.target}/${artefact.file} sha256 ${artefact.sha256}`);
  }
  return failures;
}

function installedMode(nodeModules) {
  const pinned = JSON.parse(readFileSync(pinnedPath, 'utf8'));
  const allowed = new Map(pinned.artefacts.map(artefact => [artefact.sha256, artefact]));
  const failures = [];
  const seen = new Set();
  for (const dir of ['@prisma/engines', '.prisma/client', 'prisma']) {
    const path = join(nodeModules, dir);
    if (!existsSync(path)) continue;
    for (const name of readdirSync(path)) {
      if (!ENGINE_FILE.test(name)) continue;
      const hash = sha256(readFileSync(join(path, name)));
      const artefact = allowed.get(hash);
      if (!artefact || artefact.installedAs !== name) failures.push(`${dir}/${name}: sha256 ${hash} is not a pinned prisma-engines ${pinned.commit} artefact`);
      else { seen.add(artefact.file); console.log(`ok ${dir}/${name} sha256 ${hash}`); }
    }
  }
  for (const file of ['schema-engine', 'libquery_engine.so.node']) {
    if (!seen.has(file)) failures.push(`no pinned ${file} found under ${nodeModules}`);
  }
  return failures;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [mode, arg] = process.argv.slice(2);
  const cacheIndex = process.argv.indexOf('--cache');
  const failures = mode === 'fetch' ? await fetchMode(cacheIndex > 0 ? process.argv[cacheIndex + 1] : null)
    : mode === 'installed' && arg ? installedMode(resolve(arg))
    : (() => { throw new Error('usage: prisma-engines-verify.mjs fetch [--cache DIR] | installed NODE_MODULES_DIR'); })();
  for (const failure of failures) console.error(failure);
  if (failures.length) process.exitCode = 1;
}
