#!/usr/bin/env node
// Writes the notices of the Rust crates listed by one or more component inventories
// (config/license-guard/components/*.json). Licence and notice files are read from the
// published .crate archives, verified against the Cargo.lock checksum; crates that
// come from the upstream workspace or a pinned git commit use the files named below.
//
//   node scripts/crate-notices.mjs OUTPUT TITLE INVENTORY... [--cache DIR] [--check]
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gunzipSync } from 'node:zlib';

const root = fileURLToPath(new URL('../', import.meta.url));
const sha256 = data => createHash('sha256').update(data).digest('hex');
const LICENSE_NAME = /^(licen[cs]e|copying|notice|copyright|unlicense)([-_.].*)?$/i;

// Licence files for crates that are not published on crates.io, pinned by commit and digest.
const PINNED = {
  'workspace:prisma-engines': [{ url: 'https://raw.githubusercontent.com/prisma/prisma-engines/c2990dca591cba766e3b7ef5d9e8a84796e47ab7/LICENSE' }],
  'git+https://github.com/prisma/cuid-rust': [{ url: 'https://raw.githubusercontent.com/prisma/cuid-rust/dc68c4f47a3dbcd511f605135ac7c948775a3ab9/LICENSE' }],
  'git+https://github.com/prisma/rust-postgres': [
    { url: 'https://raw.githubusercontent.com/prisma/rust-postgres/278641fa1a08b7e7d35841342ab4426c5b063d9a/LICENSE-MIT' },
    { url: 'https://raw.githubusercontent.com/prisma/rust-postgres/278641fa1a08b7e7d35841342ab4426c5b063d9a/LICENSE-APACHE' },
  ],
  'git+https://github.com/prisma/graphql-parser': [
    { url: 'https://raw.githubusercontent.com/prisma/graphql-parser/6a3f58bd879065588e710cb02b5bd30c1ce182c3/LICENSE-MIT' },
    { url: 'https://raw.githubusercontent.com/prisma/graphql-parser/6a3f58bd879065588e710cb02b5bd30c1ce182c3/LICENSE-APACHE' },
  ],
  'git+https://github.com/prisma/mysql_async': [
    { url: 'https://raw.githubusercontent.com/prisma/mysql_async/c4c841c9d03e361df7377264a075335a823534ee/LICENSE-MIT' },
    { url: 'https://raw.githubusercontent.com/prisma/mysql_async/c4c841c9d03e361df7377264a075335a823534ee/LICENSE-APACHE' },
  ],
  // The fork declares "MIT/Apache-2.0" in Cargo.toml and carries no licence file at this
  // commit: Apache-2.0 is elected and its SPDX reference text is reproduced.
  'git+https://github.com/prisma/tiberius': [{ spdxText: 'Apache-2.0', note: 'Cargo.toml at 59db57960a14b422fb3a1309aa4aa47880896ff8 declares MIT/Apache-2.0; Apache-2.0 elected' }],
};

// Published crates whose archive carries no licence file: the licence file of the upstream
// repository at a pinned commit is reproduced instead, checked against its SHA-256.
const ARCHIVE_WITHOUT_TEXT = {
  'alloc-stdlib@0.2.4': { url: 'https://raw.githubusercontent.com/dropbox/rust-alloc-no-stdlib/0a81fd6928ea3b33c8cd484aa4575d50ffb98012/LICENSE', sha256: 'c0c56f26d9c051cac4d200c34c84e7ae9aaa853e01a982a1df08b09931e518ae' },
};

function tarEntries(buffer) {
  const tar = gunzipSync(buffer);
  const entries = [];
  let longName = null;
  for (let offset = 0; offset + 512 <= tar.length;) {
    const header = tar.subarray(offset, offset + 512);
    if (header.every(byte => byte === 0)) break;
    const field = (start, length) => header.subarray(start, start + length).toString('utf8').replace(/\0.*$/s, '');
    const size = Number.parseInt(field(124, 12).trim() || '0', 8);
    const type = String.fromCharCode(header[156] || 0x30);
    const data = tar.subarray(offset + 512, offset + 512 + size);
    offset += 512 + Math.ceil(size / 512) * 512;
    if (type === 'L') { longName = data.toString('utf8').replace(/\0.*$/s, ''); continue; }
    if (type === 'x' || type === 'g') continue;
    const prefix = field(345, 155);
    const name = longName ?? (prefix ? `${prefix}/${field(0, 100)}` : field(0, 100));
    longName = null;
    if (type === '0' || type === '\0') entries.push({ path: name, data });
  }
  return entries;
}

async function download(url) {
  for (let attempt = 1; ; attempt += 1) {
    try {
      const response = await fetch(url, { headers: { 'User-Agent': 'license-inventory-script' }, redirect: 'follow' });
      if (!response.ok) throw new Error(`HTTP ${response.status} ${url}`);
      return Buffer.from(await response.arrayBuffer());
    } catch (error) {
      if (attempt >= 4) throw error;
      await new Promise(done => setTimeout(done, 1000 * attempt));
    }
  }
}

async function crateTexts(crate, cacheDir) {
  const file = join(cacheDir, `${crate.name}-${crate.version}.crate`);
  let bytes = existsSync(file) ? readFileSync(file) : null;
  if (!bytes || sha256(bytes) !== crate.checksum) {
    bytes = await download(`https://static.crates.io/crates/${crate.name}/${crate.name}-${crate.version}.crate`);
    if (sha256(bytes) !== crate.checksum) throw new Error(`checksum mismatch for ${crate.name} ${crate.version}`);
    writeFileSync(file, bytes);
  }
  const prefix = `${crate.name}-${crate.version}/`;
  const entries = tarEntries(bytes);
  const found = entries
    .filter(entry => entry.path.startsWith(prefix) && entry.path.slice(prefix.length).split('/').length === 1
      && LICENSE_NAME.test(entry.path.slice(prefix.length)))
    .map(entry => ({ origin: `${crate.name}-${crate.version}.crate:${entry.path.slice(prefix.length)}`, text: entry.data.toString('utf8') }));
  if (found.length) return found;
  // No licence file in the published archive: reproduce the SPDX reference text of the
  // licence elected from the Cargo.toml declaration, attributed to the declared authors.
  const manifest = entries.find(entry => entry.path === `${prefix}Cargo.toml`)?.data.toString('utf8') ?? '';
  const authors = [...(/^authors\s*=\s*\[([^\]]*)\]/m.exec(manifest)?.[1] ?? '').matchAll(/"([^"]+)"/g)].map(match => match[1]);
  const options = (crate.license ?? '').replace(/\//g, ' OR ').split(/\s+OR\s+/).map(item => item.trim());
  const elected = ['Apache-2.0', 'MIT', 'BSD-2-Clause', 'MPL-2.0'].find(id => options.includes(id));
  if (!elected) return [];
  const reference = readFileSync(join(root, 'config', 'license-guard', 'spdx', 'text', `${elected}.txt`), 'utf8');
  const attribution = authors.length ? `Copyright (c) ${authors.join(', ')}` : `Copyright (c) the ${crate.name} authors`;
  const text = elected === 'Apache-2.0' || elected === 'MPL-2.0' ? reference
    : reference.replace(/^Copyright \(c\) <year> <copyright holders>$/m, attribution).replace(/^Copyright \(c\) <year> <owner>\.?[ \t]*$/m, attribution);
  return [{ origin: `SPDX ${elected} reference text; ${crate.name}-${crate.version}.crate has no licence file and declares "${crate.license}"${elected === 'Apache-2.0' || elected === 'MPL-2.0' ? '' : `; ${attribution}`}`, text }];
}

export async function crateNotices({ inventories, title, cacheDir }) {
  const crates = new Map();
  for (const path of inventories) {
    for (const crate of JSON.parse(readFileSync(path, 'utf8')).crates) crates.set(`${crate.name}@${crate.version}@${crate.source}`, crate);
  }
  const texts = new Map();
  const listing = [];
  const pinnedCache = new Map();
  const missing = [];
  for (const crate of [...crates.values()].sort((a, b) => a.name.localeCompare(b.name) || a.version.localeCompare(b.version))) {
    let sources;
    if (crate.source === 'crates.io') {
      sources = await crateTexts(crate, cacheDir);
      const fallback = ARCHIVE_WITHOUT_TEXT[`${crate.name}@${crate.version}`];
      if (!sources.length && fallback) {
        if (!pinnedCache.has(fallback.url)) pinnedCache.set(fallback.url, await download(fallback.url));
        const bytes = pinnedCache.get(fallback.url);
        if (sha256(bytes) !== fallback.sha256) throw new Error(`pinned licence text changed: ${fallback.url}`);
        sources = [{ origin: `${fallback.url} (archive carries no licence file)`, text: bytes.toString('utf8') }];
      }
    } else {
      const key = crate.source === 'workspace' ? 'workspace:prisma-engines' : Object.keys(PINNED).find(item => crate.source.startsWith(item));
      if (!key) { missing.push(`${crate.name}@${crate.version}`); continue; }
      sources = [];
      for (const pinned of PINNED[key]) {
        if (pinned.spdxText) {
          sources.push({ origin: `SPDX ${pinned.spdxText} (${pinned.note})`, text: readFileSync(join(root, 'config', 'license-guard', 'spdx', 'text', `${pinned.spdxText}.txt`), 'utf8') });
          continue;
        }
        if (!pinnedCache.has(pinned.url)) pinnedCache.set(pinned.url, (await download(pinned.url)).toString('utf8'));
        sources.push({ origin: pinned.url, text: pinnedCache.get(pinned.url) });
      }
    }
    if (!sources.length) missing.push(`${crate.name}@${crate.version}`);
    const hashes = [];
    for (const source of sources) {
      const hash = sha256(source.text.trim());
      hashes.push(hash);
      if (!texts.has(hash)) texts.set(hash, { text: source.text.trimEnd(), crates: [] });
      texts.get(hash).crates.push(`${crate.name} ${crate.version}`);
    }
    listing.push(`${crate.name} ${crate.version} · ${crate.license ?? 'see licence files'} · ${crate.source === 'crates.io' ? `https://static.crates.io/crates/${crate.name}/${crate.name}-${crate.version}.crate` : crate.source} · texts ${hashes.map(hash => hash.slice(0, 12)).join(',') || 'none'}${sources.filter(source => source.origin.startsWith('SPDX')).map(source => ` [${source.origin}]`).join('')}`);
  }
  const body = [
    `THIRD-PARTY NOTICES · ${title}`,
    'Generated by scripts/crate-notices.mjs from the component inventories:',
    ...inventories.map(path => `  ${path.slice(root.length)} (sha256 ${sha256(readFileSync(path))})`),
    'The list is the set of crates reachable from the root crates named by each inventory in its Cargo.lock; it is a superset of the code linked into each binary.',
    'Source code of every crate is available at the archive or commit named on its line.',
    '',
    'COMPONENTS',
    ...listing,
    '',
    'LICENCE AND NOTICE TEXTS (identical texts are reproduced once, with the crates they belong to)',
    ...[...texts.entries()].sort(([, a], [, b]) => a.crates[0].localeCompare(b.crates[0])).map(([hash, entry]) => `${'='.repeat(78)}\n[${hash.slice(0, 12)}] ${entry.crates.join(', ')}\n\n${entry.text}`),
  ].join('\n') + '\n';
  return { text: body, missing, crates: crates.size };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const check = args.includes('--check');
  const cacheIndex = args.indexOf('--cache');
  const cacheDir = cacheIndex >= 0 ? resolve(args[cacheIndex + 1]) : join(tmpdir(), 'gpubnb-crates');
  const positional = args.filter((arg, i) => arg !== '--check' && (cacheIndex < 0 || (i !== cacheIndex && i !== cacheIndex + 1)));
  const [output, title, ...inventories] = positional;
  if (!output || !title || !inventories.length) throw new Error('Usage: crate-notices.mjs OUTPUT TITLE INVENTORY... [--cache DIR] [--check]');
  mkdirSync(cacheDir, { recursive: true });
  const result = await crateNotices({ inventories: inventories.map(path => resolve(root, path)), title, cacheDir });
  if (result.missing.length) { console.error(`crates without licence text: ${result.missing.join(', ')}`); process.exitCode = 1; }
  const target = resolve(root, output);
  if (check) {
    if (!existsSync(target) || readFileSync(target, 'utf8') !== result.text) { console.error(`${output} is out of date`); process.exitCode = 1; }
  } else {
    writeFileSync(target, result.text);
  }
  console.log(`${output}: ${result.crates} crates, ${result.text.length} bytes`);
}
