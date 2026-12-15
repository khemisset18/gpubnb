#!/usr/bin/env node
// Builds config/license-guard/npm-binary-components.json: one review per npm archive
// that ships executable code (ELF, PE, Mach-O, WebAssembly or Node addons).
//
//   node scripts/npm-binary-review.mjs            write the review file
//   node scripts/npm-binary-review.mjs --check    fail if the committed file differs
//
// Component evidence per binary family:
//  - Go programs (esbuild): the module graph embedded by the Go linker, read from the
//    exact binary, plus the Go toolchain version.
//  - Rust programs (rollup native, Tauri CLI, Prisma WebAssembly engines): the crates
//    reachable from the binary crate in the upstream Cargo.lock at the published
//    commit, with the licence of each published .crate archive
//    (config/license-guard/components/*.json, produced by cargo-lock-components.mjs).
//  - C addons (fsevents): sources and dynamic libraries named in the binary.
import { readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';

const root = fileURLToPath(new URL('../', import.meta.url));
const guard = join(root, 'config', 'license-guard');
const sha256 = data => createHash('sha256').update(data).digest('hex');

// Licences accepted for statically linked components. MPL-2.0 is file-level copyleft:
// accepted, with the obligation to tell recipients where the source of those files is.
const COMPONENT_LICENSES = new Map([
  ...['MIT', 'Apache-2.0', 'BSD-1-Clause', 'BSD-2-Clause', 'BSD-3-Clause', 'ISC', 'Zlib', '0BSD', 'Unlicense', 'CC0-1.0',
    'MIT-0', 'BSL-1.0', 'Unicode-3.0', 'Unicode-DFS-2016', 'BlueOak-1.0.0', 'CDLA-Permissive-2.0', 'NCSA', 'OpenSSL', 'SSLeay']
    .map(id => [id, 'permissive']),
  ['MPL-2.0', 'weak-copyleft'],
  ['MPL-2.0-or-later', 'weak-copyleft'],
]);
const EXCEPTIONS = new Set(['LLVM-exception']);

export function parseLicenseExpression(input) {
  const tokens = input.replace(/\//g, ' OR ').replace(/\(/g, ' ( ').replace(/\)/g, ' ) ').trim().split(/\s+/)
    .map(token => token === 'MPL-2.0+' ? 'MPL-2.0-or-later' : token);
  let index = 0;
  const peek = () => tokens[index];
  const factor = () => {
    if (peek() === '(') {
      index += 1;
      const node = disjunction();
      if (tokens[index++] !== ')') throw new Error(`unbalanced licence expression: ${input}`);
      return node;
    }
    const id = tokens[index++];
    if (!id || ['AND', 'OR', 'WITH', ')'].includes(id)) throw new Error(`invalid licence expression: ${input}`);
    if (peek() === 'WITH') { index += 1; return { id, exception: tokens[index++] }; }
    return { id };
  };
  const conjunction = () => {
    const parts = [factor()];
    while (peek() === 'AND') { index += 1; parts.push(factor()); }
    return parts.length === 1 ? parts[0] : { and: parts };
  };
  const disjunction = () => {
    const parts = [conjunction()];
    while (peek() === 'OR') { index += 1; parts.push(conjunction()); }
    return parts.length === 1 ? parts[0] : { or: parts };
  };
  const tree = disjunction();
  if (index !== tokens.length) throw new Error(`trailing tokens in licence expression: ${input}`);
  return tree;
}

// Returns the least demanding class that satisfies the expression, or null.
export function classify(node) {
  const rank = { permissive: 0, 'weak-copyleft': 1 };
  if (node.or) {
    const options = node.or.map(classify).filter(Boolean);
    return options.sort((a, b) => rank[a] - rank[b])[0] ?? null;
  }
  if (node.and) {
    const parts = node.and.map(classify);
    return parts.includes(null) ? null : parts.sort((a, b) => rank[b] - rank[a])[0];
  }
  if (node.exception && !EXCEPTIONS.has(node.exception)) return null;
  return COMPONENT_LICENSES.get(node.id) ?? null;
}

// Licences of crates that are not described by a crates.io licence field. Each entry was
// read at the pinned commit or in the published .crate archive.
const KNOWN_SOURCES = {
  'workspace:rollup': { license: 'MIT', evidence: 'https://raw.githubusercontent.com/rollup/rollup/8faa18777374582bb813d54ce3623f4acf1f9e0b/LICENSE.md' },
  'workspace:tauri': { license: 'Apache-2.0 OR MIT', evidence: 'https://raw.githubusercontent.com/tauri-apps/tauri/ed9e4396ed1d8706906b83d003bf8c8c3e1fbf5f/crates/tauri-cli/Cargo.toml' },
  'workspace:prisma-engines': { license: 'Apache-2.0', evidence: 'https://raw.githubusercontent.com/prisma/prisma-engines/c2990dca591cba766e3b7ef5d9e8a84796e47ab7/LICENSE' },
  'git+https://github.com/prisma/cuid-rust': { license: 'MIT', evidence: 'https://raw.githubusercontent.com/prisma/cuid-rust/dc68c4f47a3dbcd511f605135ac7c948775a3ab9/Cargo.toml' },
  'git+https://github.com/prisma/rust-postgres': { license: 'MIT OR Apache-2.0', evidence: 'https://raw.githubusercontent.com/prisma/rust-postgres/278641fa1a08b7e7d35841342ab4426c5b063d9a/tokio-postgres/Cargo.toml' },
  'git+https://github.com/prisma/graphql-parser': { license: 'MIT OR Apache-2.0', evidence: 'https://raw.githubusercontent.com/prisma/graphql-parser/6a3f58bd879065588e710cb02b5bd30c1ce182c3/Cargo.toml' },
  'git+https://github.com/prisma/mysql_async': { license: 'MIT OR Apache-2.0', evidence: 'https://raw.githubusercontent.com/prisma/mysql_async/c4c841c9d03e361df7377264a075335a823534ee/Cargo.toml' },
  'git+https://github.com/prisma/tiberius': { license: 'MIT OR Apache-2.0', evidence: 'https://raw.githubusercontent.com/prisma/tiberius/59db57960a14b422fb3a1309aa4aa47880896ff8/Cargo.toml' },
  'git+https://github.com/tauri-apps/schemars.git': { license: 'MIT', evidence: 'https://raw.githubusercontent.com/tauri-apps/schemars/c30f98480e6e4742aa72202d55d5264c6b2e6476/schemars_derive/Cargo.toml' },
  'crate:ring@0.17.8': { license: 'ISC AND OpenSSL AND SSLeay', evidence: 'LICENSE in ring-0.17.8.crate (sha256 76b39f9b371688eac9d8323f96ee80b3aef5ecbc2217f25377bd4e4a615296a9): ISC-style for ring code, OpenSSL and SSLeay licences for BoringSSL-derived files' },
  'crate:ring@0.17.7': { license: 'ISC AND OpenSSL AND SSLeay', evidence: 'LICENSE in ring-0.17.7.crate, byte-identical to ring 0.17.8 (sha256 76b39f9b371688eac9d8323f96ee80b3aef5ecbc2217f25377bd4e4a615296a9)' },
  'crate:english-numbers@0.3.3': { license: 'MIT', evidence: 'LICENCE in english-numbers-0.3.3.crate (MIT text)' },
  'crate:sublime_fuzzy@0.7.0': { license: 'Apache-2.0', evidence: 'LICENSE in sublime_fuzzy-0.7.0.crate (Apache-2.0 text)' },
  'crate:fuchsia-cprng@0.1.1': { license: 'BSD-3-Clause', evidence: 'LICENSE in fuchsia-cprng-0.1.1.crate (BSD-3-Clause text, The Fuchsia Authors)' },
};

function prismaDownloads() {
  const bytes = readFileSync(join(root, PRISMA_DOWNLOADS));
  const pinned = JSON.parse(bytes);
  return { file: PRISMA_DOWNLOADS, sha256: sha256(bytes), commit: pinned.commit, artefacts: pinned.artefacts.map(artefact => `${artefact.target}/${artefact.file} sha256 ${artefact.sha256}`) };
}

function crateLicense(crate, workspace) {
  if (crate.license) return { license: crate.license, evidence: 'Cargo.toml license field of the published .crate (checksum from Cargo.lock)' };
  if (crate.source === 'workspace') return KNOWN_SOURCES[`workspace:${workspace}`];
  const git = Object.keys(KNOWN_SOURCES).find(key => key.startsWith('git+') && crate.source.startsWith(key));
  if (git) return KNOWN_SOURCES[git];
  return KNOWN_SOURCES[`crate:${crate.name}@${crate.version}`] ?? null;
}

function rustReview(file, workspace) {
  const bytes = readFileSync(join(guard, 'components', file));
  const inventory = JSON.parse(bytes);
  const counts = {};
  const weakCopyleft = [];
  const unresolved = [];
  for (const crate of inventory.crates) {
    const known = crateLicense(crate, workspace);
    let category = null;
    try { category = known ? classify(parseLicenseExpression(known.license)) : null; } catch { category = null; }
    if (!category) { unresolved.push(`${crate.name}@${crate.version} (${known?.license ?? 'no licence data'})`); continue; }
    counts[category] = (counts[category] ?? 0) + 1;
    if (category === 'weak-copyleft') weakCopyleft.push(`${crate.name}@${crate.version} (${known.license})`);
  }
  return {
    componentInventory: { file: `config/license-guard/components/${file}`, sha256: sha256(bytes), cargoLock: inventory.cargoLock, cargoLockSha256: inventory.sha256, roots: inventory.roots, crates: inventory.crates.length },
    classification: counts,
    weakCopyleft,
    unresolved,
  };
}

// Install-time scripts: every file the script runs is pinned by SHA-256; npm-qualify refuses
// the package when the archive no longer contains exactly these files.
const PRISMA_DOWNLOADS = 'config/license-guard/components/prisma-engines-c2990dca-downloads.json';
const INSTALL_REVIEWS = {
  'esbuild@0.28.1': {
    files: { 'install.js': '612294e278914443bdcf81cb17f54afec34dbdd2ebd999a6ee187912320cc315' },
    review: 'postinstall runs install.js. It locates the binary of the locked platform package @esbuild/<platform>@0.28.1 and accepts it only if its SHA-256 equals the value recorded for that platform in esbuild.binaryHashes of package.json; it then runs it once to check the version. Only if the platform package is missing does it install it with npm or fetch the same archive from registry.npmjs.org, with the same SHA-256 check. GPUbnb installs with npm ci from the lockfile, so the locked, reviewed platform archive is used. esbuild is a development dependency and the API image prunes it.',
  },
  'prisma@6.19.3': {
    files: {
      'scripts/preinstall-entry.js': 'd6385b9abaee148d114260990efb85507429831b8e57ad7610d7afed08831dda',
      'preinstall/index.js': '90395c828b92a1756433f6388ac7f1ab26d3967c2d679d8e22c1a89b5768586c',
    },
    review: 'preinstall runs scripts/preinstall-entry.js, which calls preinstall/index.js main(): it prints a message and exits when the Node.js version is unsupported. The bundled file neither requires child_process, http, https nor calls fetch; it downloads and writes nothing.',
  },
  '@prisma/client@6.19.3': {
    files: {
      'scripts/postinstall.js': '26a1ee611276787062e1518a5dab6f22c580efa721864d8206cd6bad55a21983',
      'scripts/default-index.js': '8036a2646bbf3d6de5fa2fae2b284f5d8900d1000c35531cad1a8f2b92c40589',
    },
    review: 'postinstall writes a default client stub to node_modules/.prisma/client (scripts/default-index.js) and, when it finds a schema, runs the locally installed `prisma generate --postinstall`. Generation copies the query engine library downloaded by @prisma/engines (pinned in ' + PRISMA_DOWNLOADS + ') and the reviewed WebAssembly engine of prisma@6.19.3 into node_modules/.prisma/client. It downloads nothing itself.',
  },
  '@prisma/engines@6.19.3': {
    files: {
      'scripts/postinstall.js': 'c4219fdab06232498675a5372968a9eed209696a1a825c88ccc4f247a922f1b0',
      'dist/scripts/postinstall.js': '14bb8640afbce8a9cd1e7f05cf8676069a05d2058f704dfd1a272507a78f419e',
    },
    review: 'postinstall calls @prisma/fetch-engine to download, for the detected platform, the schema engine and the query engine Node-API library built from prisma/prisma-engines at c2990dca591cba766e3b7ef5d9e8a84796e47ab7 from binaries.prisma.sh, checking each against the .sha256 file published beside it. That check comes from the same server, so GPUbnb pins the expected artefacts itself in ' + PRISMA_DOWNLOADS + ': scripts/prisma-engines-verify.mjs fetch re-downloads them, checks both digests, the embedded engines commit and that every crate path compiled into them belongs to the reviewed inventory; scripts/prisma-engines-verify.mjs installed refuses any other engine file after npm ci, in CI and in the API image build. Licence: Apache-2.0 for prisma-engines; the crate notices are in apps/api/THIRD-PARTY-NOTICES.rust.txt, which the API image ships.',
  },
};

const ESBUILD = /^@esbuild\//;
const ROLLUP = /^@rollup\/rollup-/;
const TAURI = /^@tauri-apps\/cli-/;

export function buildReviews(inventory) {
  const rust = {
    rollup: rustReview('rollup-4.62.2-native.json', 'rollup'),
    tauri: rustReview('tauri-cli-2.0.0-native.json', 'tauri'),
    prisma: rustReview('prisma-engines-c2990dca-wasm.json', 'prisma-engines'),
  };
  const reviews = {};
  for (const pkg of inventory.packages) {
    const installReview = INSTALL_REVIEWS[pkg.id];
    if (!pkg.archive.binaries.length) {
      if (installReview) reviews[pkg.id] = { distribution: pkg.occurrences.some(occurrence => !occurrence.devOnly) ? 'runtime-dependency' : 'development-only', binaries: {}, status: 'reviewed', summary: 'No binary in the archive.', installScripts: installReview, ...(pkg.id.startsWith('@prisma/engines@') ? { downloads: prismaDownloads() } : {}) };
      continue;
    }
    const binaries = Object.fromEntries(pkg.archive.binaries.map(binary => [binary.path, { sha256: binary.sha256, format: binary.format }]));
    const shipped = pkg.occurrences.some(occurrence => !occurrence.devOnly);
    let review;
    if (ESBUILD.test(pkg.name)) {
      const go = pkg.archive.binaries.map(binary => binary.go);
      const consistent = go.every(info => info && info.path === 'github.com/evanw/esbuild/cmd/esbuild'
        && info.goVersions.length === 1 && info.goVersions[0] === 'go1.26.4'
        && info.deps.every(dep => dep.path === 'golang.org/x/sys' && dep.version === 'v0.0.0-20220715151400-c0bba94af5f8'));
      review = {
        status: consistent ? 'reviewed' : 'blocked',
        summary: consistent
          ? 'Go program github.com/evanw/esbuild/cmd/esbuild built with go1.26.4. The embedded module graph lists no dependency other than golang.org/x/sys at c0bba94af5f8 (linked only on the platforms that need it). Statically linked: esbuild (MIT), the Go runtime and standard library (BSD-3-Clause) and golang.org/x/sys (BSD-3-Clause); their licence texts are appended to the package notice.'
          : 'The embedded Go module graph differs from the reviewed esbuild 0.28.1 build.',
        components: [
          { name: 'github.com/evanw/esbuild', version: 'v0.28.1', license: 'MIT', source: 'https://raw.githubusercontent.com/evanw/esbuild/bb9db84c02433fbe37b3509f53f9f3e3cc48725e/LICENSE.md' },
          { name: 'Go runtime and standard library', version: 'go1.26.4', license: 'BSD-3-Clause', source: 'https://raw.githubusercontent.com/golang/go/go1.26.4/LICENSE' },
          { name: 'golang.org/x/sys', version: 'v0.0.0-20220715151400-c0bba94af5f8', license: 'BSD-3-Clause', source: 'https://raw.githubusercontent.com/golang/sys/c0bba94af5f8/LICENSE' },
        ],
        noticeTexts: [
          { url: 'https://raw.githubusercontent.com/golang/go/go1.26.4/LICENSE', sha256: '911f8f5782931320f5b8d1160a76365b83aea6447ee6c04fa6d5591467db9dad' },
          { url: 'https://raw.githubusercontent.com/golang/sys/c0bba94af5f8/LICENSE', sha256: '2d36597f7117c38b006835ae7f537487207d8ec407aa9d9980794b2030cbc067' },
        ],
      };
    } else if (ROLLUP.test(pkg.name) || TAURI.test(pkg.name) || pkg.name === 'prisma') {
      const key = ROLLUP.test(pkg.name) ? 'rollup' : TAURI.test(pkg.name) ? 'tauri' : 'prisma';
      const data = rust[key];
      const ok = data.unresolved.length === 0;
      review = {
        status: ok ? 'reviewed' : 'blocked',
        summary: `${key === 'prisma' ? 'Rust crates compiled to WebAssembly by prisma-engines' : 'Rust Node-API addon'}: ${data.componentInventory.crates} crates reachable from ${data.componentInventory.roots.join(', ')} in the upstream Cargo.lock (superset of what is linked). Licence classes: ${Object.entries(data.classification).map(([k, v]) => `${k} ${v}`).join(', ')}${data.unresolved.length ? `; unresolved: ${data.unresolved.join('; ')}` : ''}.`,
        componentInventory: data.componentInventory,
        weakCopyleft: data.weakCopyleft,
        obligations: [
          'Redistribution of the binary must carry the copyright and licence notices of the linked crates (texts are in each .crate archive named by the component inventory).',
          ...(data.weakCopyleft.length ? ['MPL-2.0 files: recipients must be told where the source of these crates is available (the crates.io archives named in the inventory).'] : []),
        ],
      };
    } else if (pkg.name === 'fsevents') {
      review = {
        status: 'reviewed',
        summary: 'macOS-only Node addon compiled from the fsevents C sources (MIT). Dynamic links named in the Mach-O image: CoreFoundation and CoreServices frameworks, libSystem and libc++ from macOS, none of which is redistributed. Installed only on darwin as an optional development dependency of the Host Desktop build.',
        components: [{ name: 'fsevents', version: '2.3.3', license: 'MIT', source: pkg.source }],
      };
    } else {
      review = { status: 'blocked', summary: 'No component analysis recorded for these binaries.' };
    }
    reviews[pkg.id] = { distribution: shipped ? 'runtime-dependency' : 'development-only', binaries, ...review, ...(installReview ? { installScripts: installReview } : {}) };
  }
  return Object.fromEntries(Object.entries(reviews).sort(([a], [b]) => a.localeCompare(b)));
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const inventory = JSON.parse(readFileSync(join(guard, 'npm-inventory.json'), 'utf8'));
  const text = JSON.stringify(buildReviews(inventory), null, 2) + '\n';
  const target = join(guard, 'npm-binary-components.json');
  if (process.argv.includes('--check')) {
    if (readFileSync(target, 'utf8') !== text) { console.error('npm-binary-components.json is out of date'); process.exitCode = 1; }
  } else {
    writeFileSync(target, text);
    const reviews = JSON.parse(text);
    console.log(`binary reviews: ${Object.keys(reviews).length}, blocked: ${Object.entries(reviews).filter(([, r]) => r.status !== 'reviewed').map(([id]) => id).join(', ') || 'none'}`);
  }
}
