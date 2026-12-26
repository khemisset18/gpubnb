#!/usr/bin/env node
// Qualifies every npm archive locked by the repository for the GPUbnb Open profile.
//
//   node scripts/npm-qualify.mjs build [--cache DIR]   regenerate inventory, evidence, reviews, notices
//   node scripts/npm-qualify.mjs check [--cache DIR]   recompute from the registry and fail on any drift
//
// Each archive is downloaded from registry.npmjs.org and verified against the
// lockfile integrity before anything is read. Licence texts are matched against
// SPDX License List templates (word for word, see scripts/lib/license-text.mjs).
// Anything that is not matched automatically needs a recorded determination tied to
// the exact file hashes; otherwise the package stays blocked.
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { fetchArchive, inspectArchive, sha256 } from './lib/npm-archive.mjs';
import { classifyLicenseFile, createTemplateMatcher, parseSpdxExpression } from './lib/license-text.mjs';
import { inventoryLock, npmLockPaths } from './open-runtime-inventory.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const guardDir = join(root, 'config', 'license-guard');
const spdxDir = join(guardDir, 'spdx');
const evidenceDir = join(guardDir, 'evidence');
const files = {
  policy: join(guardDir, 'npm-open-policy.json'),
  inventory: join(guardDir, 'npm-inventory.json'),
  upstream: join(guardDir, 'npm-upstream-licenses.json'),
  determinations: join(guardDir, 'npm-determinations.json'),
  binaries: join(guardDir, 'npm-binary-components.json'),
};
export const noticeTargets = [
  { lock: 'apps/api/package-lock.json', output: 'apps/api/THIRD-PARTY-NOTICES.txt', scope: 'production', title: 'GPUbnb API container (runtime dependencies)' },
  { lock: 'apps/host-desktop/package-lock.json', output: 'apps/host-desktop/THIRD-PARTY-NOTICES.txt', scope: 'production', title: 'GPUbnb Host Desktop web assets (runtime dependencies)' },
];

// Licences the Open profile accepts, with the evidence each one requires beyond the
// notice. Copyleft licences remain in the policy but every use needs the listed pieces.
export const PERMISSIVE_ORDER = ['MIT', 'ISC', '0BSD', 'BSD-2-Clause', 'BSD-3-Clause', 'BlueOak-1.0.0', 'Unlicense', 'MIT-0', 'CC0-1.0', 'Zlib', 'Apache-2.0'];

const readJson = (path, fallback) => existsSync(path) ? JSON.parse(readFileSync(path, 'utf8')) : fallback;
const stable = value => JSON.stringify(value, null, 2) + '\n';

export function loadTemplates() {
  const source = readJson(join(spdxDir, 'SOURCE.json'));
  const templates = {};
  for (const [name, meta] of Object.entries(source.files)) {
    const bytes = readFileSync(join(spdxDir, name));
    if (sha256(bytes) !== meta.sha256) throw new Error(`SPDX reference ${name} does not match SOURCE.json`);
    const match = /^(.+?)(\.header)?\.template\.txt$/.exec(name);
    if (match) templates[`${match[1]}${match[2] ? '#header' : ''}`] = bytes.toString('utf8');
  }
  return templates;
}

function referenceText(id) {
  const path = join(spdxDir, 'text', `${id}.txt`);
  if (!existsSync(path)) throw new Error(`no SPDX reference text stored for ${id}`);
  return readFileSync(path, 'utf8');
}

function declaredExpression(manifest) {
  if (typeof manifest.license === 'string' && manifest.license.trim()) return manifest.license.trim();
  if (manifest.license && typeof manifest.license.type === 'string') return manifest.license.type;
  if (Array.isArray(manifest.licenses)) {
    const types = manifest.licenses.map(entry => typeof entry === 'string' ? entry : entry?.type).filter(Boolean);
    if (types.length) return types.length === 1 ? types[0] : `(${types.join(' OR ')})`;
  }
  return null;
}

export function uniquePackages(locks) {
  const byIntegrity = new Map();
  const byNameVersion = new Map();
  const conflicts = [];
  for (const lock of locks) {
    for (const entry of lock.packages) {
      const key = entry.integrity ?? `missing:${lock.path}:${entry.path}`;
      const current = byIntegrity.get(key);
      if (current) {
        if (current.name !== entry.name || current.version !== entry.version || current.source !== entry.source) {
          conflicts.push({ integrity: key, a: `${current.name}@${current.version}`, b: `${entry.name}@${entry.version}` });
        }
        current.occurrences.push({ lock: lock.path, path: entry.path, devOnly: entry.devOnly, declaredLicense: entry.declaredLicense });
      } else {
        byIntegrity.set(key, {
          name: entry.name, version: entry.version, source: entry.source, integrity: entry.integrity,
          occurrences: [{ lock: lock.path, path: entry.path, devOnly: entry.devOnly, declaredLicense: entry.declaredLicense }],
        });
      }
      const nameVersion = `${entry.name}@${entry.version}`;
      const seen = byNameVersion.get(nameVersion);
      if (seen && seen !== key) conflicts.push({ nameVersion, integrities: [seen, key] });
      byNameVersion.set(nameVersion, key);
    }
  }
  return { packages: [...byIntegrity.values()].sort((a, b) => `${a.name}@${a.version}`.localeCompare(`${b.name}@${b.version}`)), conflicts };
}

async function fetchUpstream(entry) {
  let response = await fetch(entry.url, { redirect: 'error' });
  // A busy server is asked again; any other refusal, and any changed text, still fails at once.
  for (let wait = 5; (response.status === 429 || response.status >= 500) && wait <= 40; wait *= 2) {
    await new Promise((resolve) => { setTimeout(resolve, wait * 1000); });
    response = await fetch(entry.url, { redirect: 'error' });
  }
  if (!response.ok) throw new Error(`HTTP ${response.status} for ${entry.url}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  if (sha256(bytes) !== entry.sha256) throw new Error(`upstream licence ${entry.url} changed: ${sha256(bytes)}`);
  return bytes.toString('utf8');
}

function approvedExpression(expression, approved) {
  const parsed = parseSpdxExpression(expression);
  if (!parsed) return null;
  if (parsed.operator === 'OR') {
    const options = parsed.licenses.filter(id => approved.has(id));
    return options.length ? { parsed, options } : null;
  }
  return parsed.licenses.every(id => approved.has(id)) ? { parsed, options: parsed.licenses } : null;
}

const electFrom = candidates => [...candidates].sort((a, b) => {
  const rank = id => PERMISSIVE_ORDER.includes(id) ? PERMISSIVE_ORDER.indexOf(id) : 100;
  return rank(a) - rank(b) || a.localeCompare(b);
})[0];

export async function qualify({ cacheDir, offlineUpstream = false } = {}) {
  const policy = readJson(files.policy);
  const upstream = readJson(files.upstream, {});
  const determinations = readJson(files.determinations, {});
  const binaryReviews = readJson(files.binaries, {});
  const approved = new Set(Object.keys(policy.licenseRequirements));
  const matchTemplate = createTemplateMatcher(loadTemplates());
  const isApproved = expression => Boolean(approvedExpression(expression.replace(/^\((.*)\)$/, '$1'), approved));
  const locks = npmLockPaths.map(path => inventoryLock(readFileSync(join(root, path)), path));
  const { packages, conflicts } = uniquePackages(locks);
  if (conflicts.length) throw new Error(`lockfiles disagree on package identity: ${JSON.stringify(conflicts)}`);

  const records = [];
  const evidence = new Map();
  const addEvidence = text => {
    const bytes = Buffer.from(text.endsWith('\n') ? text : `${text}\n`, 'utf8');
    const hash = sha256(bytes);
    evidence.set(hash, bytes);
    return hash;
  };
  const used = { upstream: new Set(), determinations: new Set(), binaries: new Set() };

  for (const pkg of packages) {
    const id = `${pkg.name}@${pkg.version}`;
    const reasons = [];
    if (!pkg.source || !pkg.integrity) {
      records.push({ id, ...pkg, decision: { status: 'blocked', reasons: ['unverifiable-package-provenance'] } });
      continue;
    }
    const archive = inspectArchive(await fetchArchive(pkg, cacheDir));
    if (archive.manifest.name !== pkg.name || archive.manifest.version !== pkg.version) reasons.push('manifest-identity-mismatch');
    if (archive.unsupported.length) reasons.push('archive-contains-links-or-special-files');
    const declared = declaredExpression(archive.manifest);

    const licenseSources = archive.licenseFiles.map(file => ({ origin: 'archive', path: file.path, sha256: file.sha256, text: file.text }));
    for (const item of upstream[id] ?? []) {
      used.upstream.add(id);
      const text = offlineUpstream ? null : await fetchUpstream(item);
      licenseSources.push({ origin: 'upstream', path: item.url, sha256: item.sha256, text, note: item.note ?? null });
    }
    const classified = licenseSources.map(source => {
      const result = source.text === null ? { licenses: [], segments: [], unresolved: ['offline'] } : classifyLicenseFile(source.text, { matchTemplate, isApproved });
      return { ...source, licenses: result.licenses, unresolved: result.unresolved.length,
        declaredBundled: result.segments.filter(segment => segment.kind === 'declared').flatMap(segment => segment.expressions) };
    });
    const textLicenses = new Set(classified.flatMap(source => source.licenses.map(license => license.replace(/#header$/, ''))));
    const headerOnly = new Set(classified.flatMap(source => source.licenses.filter(license => license.endsWith('#header')).map(license => license.replace(/#header$/, ''))));
    for (const license of classified.flatMap(source => source.licenses)) {
      if (!license.endsWith('#header')) headerOnly.delete(license);
    }

    const determination = determinations[id] ?? null;
    let license = declared;
    let elected = null;
    let basis = null;
    if (determination) {
      used.determinations.add(id);
      const expected = determination.files ?? {};
      const actual = { ...archive.fileHashes, ...Object.fromEntries(classified.map(source => [source.path, source.sha256])) };
      const stale = Object.entries(expected).filter(([path, hash]) => actual[path] !== hash);
      if (stale.length || !Object.keys(expected).length) reasons.push('determination-does-not-match-archive');
      if (determination.status === 'blocked') reasons.push(`determination-blocked:${determination.reason}`);
      license = determination.license;
      const approval = approvedExpression(license, approved);
      if (!approval) reasons.push('license-not-approved-for-open');
      elected = determination.elected ?? (approval ? electFrom(approval.options) : null);
      basis = 'recorded-determination';
    } else {
      const approval = declared ? approvedExpression(declared, approved) : null;
      const unresolved = classified.reduce((sum, source) => sum + source.unresolved, 0);
      const bundled = classified.flatMap(source => source.declaredBundled);
      if (!declared) reasons.push('license-undeclared');
      else if (!approval) reasons.push('license-not-approved-for-open');
      if (!classified.length) reasons.push('license-text-missing');
      if (unresolved) reasons.push('license-text-not-matched');
      const unapproved = [...textLicenses].filter(item => !approved.has(item));
      if (unapproved.length) reasons.push(`license-text-not-approved:${unapproved.join('+')}`);
      if (bundled.some(expression => !isApproved(expression))) reasons.push('bundled-license-not-approved');
      if (approval) {
        const present = approval.options.filter(item => textLicenses.has(item));
        if (approval.parsed.operator === 'AND' && present.length !== approval.parsed.licenses.length) reasons.push('license-text-missing-for-conjunct');
        if (!present.length) reasons.push('declared-license-text-not-found');
        elected = approval.parsed.operator === 'OR' ? electFrom(present.length ? present : approval.options) : approval.parsed.licenses.join(' AND ');
      }
      basis = classified.every(source => source.origin === 'archive') ? 'archive-license-text-matches-spdx-template' : 'upstream-license-text-matches-spdx-template';
    }

    // Notice: every licence and notice text exactly as published, plus the SPDX reference
    // text when the archive carries only a licence header.
    const noticeParts = [
      `${id}`,
      `Archive: ${pkg.source}`,
      `Integrity: ${pkg.integrity} (verified)`,
      `License: ${license ?? 'UNDETERMINED'}${elected && elected !== license ? ` (elected: ${elected})` : ''}`,
      '',
    ];
    for (const source of classified) {
      noticeParts.push(`--- ${source.origin === 'archive' ? `package/${source.path}` : source.path} (sha256 ${source.sha256})`, (source.text ?? '').trimEnd(), '');
    }
    for (const file of archive.noticeFiles) noticeParts.push(`--- package/${file.path} (sha256 ${file.sha256})`, file.text.trimEnd(), '');
    for (const id2 of [...headerOnly].sort()) noticeParts.push(`--- SPDX reference text for ${id2} (licence header only in the archive)`, referenceText(id2).trimEnd(), '');
    if (determination?.attribution) noticeParts.push(`--- Attribution recorded in the licence determination`, determination.attribution.trimEnd(), '');
    if (determination?.noticeAppendix) for (const ref of determination.noticeAppendix) noticeParts.push(`--- SPDX reference text for ${ref}`, referenceText(ref).trimEnd(), '');
    for (const item of binaryReviews[id]?.noticeTexts ?? []) {
      const text = offlineUpstream ? '' : await fetchUpstream(item);
      noticeParts.push(`--- ${item.url} (sha256 ${item.sha256}; component statically linked into the binaries of this package)`, text.trimEnd(), '');
    }
    if (binaryReviews[id]?.componentInventory) noticeParts.push(`--- Notices of the Rust crates compiled into this package: see the crate notices file shipped with the product (component inventory ${binaryReviews[id].componentInventory.file}, sha256 ${binaryReviews[id].componentInventory.sha256})`, '');
    if (binaryReviews[id]?.downloads) noticeParts.push(`--- Engines downloaded at install time (${binaryReviews[id].downloads.file}): built from prisma/prisma-engines ${binaryReviews[id].downloads.commit}; Apache-2.0 text above, crate notices in the crate notices file shipped with the product`, '');
    const notice = noticeParts.join('\n');
    const evidenceHashes = { notice: addEvidence(notice) };

    const requirementLicenses = elected ? elected.split(' AND ') : [];
    const requirements = new Set(requirementLicenses.flatMap(item => policy.licenseRequirements[item] ?? []));
    if (requirements.has('upstream-notice-review')) {
      const noticeFiles = archive.noticeFiles.filter(file => /^notice/i.test(file.path.split('/').at(-1)));
      evidenceHashes['upstream-notice-review'] = addEvidence([
        `${id} · Apache-2.0 section 4(d) NOTICE review`,
        `Archive: ${pkg.source}`,
        `Archive tree sha256: ${archive.treeSha256}`,
        noticeFiles.length
          ? `NOTICE files distributed in the archive (reproduced in the package notice): ${noticeFiles.map(file => `${file.path} sha256 ${file.sha256}`).join(', ')}`
          : 'The archive distributed by the licensor contains no NOTICE file. Section 4(d) therefore adds no attribution text; the licence text and copyright notices are reproduced in the package notice.',
        'Redistribution keeps the archive unmodified; GPUbnb does not add a NOTICE of its own to this component.',
      ].join('\n'));
    }
    for (const requirement of requirements) {
      if (requirement === 'upstream-notice-review') continue;
      const text = determination?.evidence?.[requirement];
      if (text) evidenceHashes[requirement] = addEvidence(`${id} · ${requirement}\n${text}`);
      else reasons.push(`missing-requirement:${requirement}`);
    }
    if (determination) {
      evidenceHashes['license-determination'] = addEvidence([
        `${id} · licence determination`,
        `Declared in package.json: ${declared ?? 'none'}`,
        `Determined licence: ${license}`,
        `Archive: ${pkg.source} (${pkg.integrity})`,
        `Files examined: ${Object.entries(determination.files ?? {}).map(([path, hash]) => `${path} sha256 ${hash}`).join(', ')}`,
        determination.rationale,
      ].join('\n'));
    }

    if (archive.binaries.length) {
      const review = binaryReviews[id];
      if (review) used.binaries.add(id);
      const missing = archive.binaries.filter(binary => review?.binaries?.[binary.path]?.sha256 !== binary.sha256);
      if (!review || missing.length) reasons.push('binary-components-unreviewed');
      else if (review.status !== 'reviewed') reasons.push(`binary-components-${review.status}`);
      evidenceHashes['binary-components'] = addEvidence([
        `${id} · binaries distributed in the archive`,
        ...archive.binaries.map(binary => `${binary.path} ${binary.format} ${binary.size} bytes sha256 ${binary.sha256}${binary.go ? ` go=${binary.go.goVersions.join('/')} main=${binary.go.path} deps=${binary.go.deps.map(dep => `${dep.path}@${dep.version}`).join(',') || 'none'}` : ''}`),
        '',
        review ? `Review (${review.status}): ${review.summary}` : 'No component review recorded.',
        ...(review?.components ?? []).map(component => `component ${component.name} ${component.version ?? ''} licence ${component.license} source ${component.source}`),
      ].join('\n'));
    }
    if (archive.installScripts.length) {
      const review = binaryReviews[id]?.installScripts ?? null;
      if (review) used.binaries.add(id);
      const pinned = Object.entries(review?.files ?? {});
      const drift = pinned.filter(([path, hash]) => archive.fileHashes[path] !== hash).map(([path]) => path);
      const unpinned = archive.installScriptFiles.filter(file => review?.files?.[file.path] !== file.sha256).map(file => file.path);
      const unresolvedCommand = archive.installScripts.length > archive.installScriptFiles.length;
      if (!review || !pinned.length) reasons.push('install-scripts-unreviewed');
      else if (drift.length || unpinned.length || unresolvedCommand) reasons.push('install-scripts-changed');
      evidenceHashes['install-scripts'] = addEvidence([
        `${id} · install-time scripts`,
        ...archive.installScripts.map(script => `${script.name}: ${script.command}`),
        ...pinned.map(([path, hash]) => `pinned file ${path} sha256 ${hash}${archive.fileHashes[path] === hash ? '' : ' (DOES NOT MATCH THE ARCHIVE)'}`),
        '',
        review ? `Review: ${review.review}` : 'No review recorded.',
        ...(binaryReviews[id]?.downloads ? ['', `Artefacts downloaded at install time, pinned in ${binaryReviews[id].downloads.file} (sha256 ${binaryReviews[id].downloads.sha256}):`, ...binaryReviews[id].downloads.artefacts] : []),
      ].join('\n'));
    }

    records.push({
      id, name: pkg.name, version: pkg.version, source: pkg.source, integrity: pkg.integrity,
      occurrences: pkg.occurrences,
      archive: {
        sha256: sha256(await fetchArchive(pkg, cacheDir)), files: archive.fileCount, treeSha256: archive.treeSha256,
        licenseFiles: classified.map(source => ({ origin: source.origin, path: source.path, sha256: source.sha256, licenses: source.licenses, unresolvedSegments: source.unresolved, bundledDeclarations: source.declaredBundled })),
        noticeFiles: archive.noticeFiles.map(file => ({ path: file.path, sha256: file.sha256 })),
        binaries: archive.binaries.map(({ go, ...binary }) => ({ ...binary, ...(go ? { go: { path: go.path, goVersions: go.goVersions, deps: go.deps } } : {}) })),
        installScripts: archive.installScripts,
      },
      declaredLicense: declared,
      decision: {
        status: reasons.length ? 'blocked' : 'qualified', license, elected, basis,
        reasons: [...new Set(reasons)].sort(), evidence: evidenceHashes,
      },
    });
  }
  const unusedConfig = {
    upstream: Object.keys(upstream).filter(key => !used.upstream.has(key)),
    determinations: Object.keys(determinations).filter(key => !used.determinations.has(key)),
    binaries: Object.keys(binaryReviews).filter(key => !used.binaries.has(key)),
  };
  return { policy, locks, records, evidence, unusedConfig };
}

export function buildReviews(policy, locks, records) {
  const byIntegrity = new Map(records.map(record => [record.integrity, record]));
  const reviews = [];
  const seen = new Set();
  for (const lock of locks) {
    for (const entry of lock.packages) {
      const record = byIntegrity.get(entry.integrity);
      if (!record || record.decision.status !== 'qualified') continue;
      const identity = JSON.stringify([entry.name, entry.version, entry.source, entry.integrity, entry.declaredLicense]);
      if (seen.has(identity)) continue;
      seen.add(identity);
      reviews.push({
        name: entry.name, version: entry.version, source: entry.source, integrity: entry.integrity,
        declaredLicense: entry.declaredLicense,
        manifestLicense: record.declaredLicense,
        license: record.decision.license,
        ...(record.decision.elected && record.decision.elected !== record.decision.license ? { electedLicense: record.decision.elected } : {}),
        commercialUse: true, hosting: true, redistribution: true, mandatoryRoyalties: false,
        upstreamEvidence: entry.source,
        basis: record.decision.basis,
        contents: { treeSha256: record.archive.treeSha256, binaries: record.archive.binaries.length, installScripts: record.archive.installScripts.length },
        evidence: record.decision.evidence,
      });
    }
  }
  return reviews.sort((a, b) => `${a.name}@${a.version}`.localeCompare(`${b.name}@${b.version}`) || String(a.declaredLicense).localeCompare(String(b.declaredLicense)));
}

export function buildNotices(records, evidence, target) {
  const lock = inventoryLock(readFileSync(join(root, target.lock)), target.lock);
  const byIntegrity = new Map(records.map(record => [record.integrity, record]));
  const included = new Map();
  const blocked = [];
  for (const entry of lock.packages) {
    if (target.scope === 'production' && entry.devOnly) continue;
    const record = byIntegrity.get(entry.integrity);
    if (!record || record.decision.status !== 'qualified') { blocked.push(`${entry.name}@${entry.version}`); continue; }
    included.set(record.id, evidence.get(record.decision.evidence.notice).toString('utf8').trimEnd());
  }
  const header = [
    `THIRD-PARTY NOTICES · ${target.title}`,
    `Generated by scripts/npm-qualify.mjs from ${target.lock} (sha256 ${lock.sha256}).`,
    `Components: ${included.size}. Each section reproduces the licence and notice texts published with the exact archive.`,
    '',
  ].join('\n');
  const body = [...included.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([, text]) => `${'='.repeat(78)}\n${text}`).join('\n\n');
  return { text: `${header}\n${body}\n`, blocked };
}

function outputs(result) {
  const { policy, locks, records, evidence } = result;
  const inventory = {
    schema: 1,
    profile: 'open',
    generator: 'scripts/npm-qualify.mjs',
    locks: locks.map(lock => ({ path: lock.path, sha256: lock.sha256, entries: lock.packageEntries })),
    totals: {
      lockEntries: locks.reduce((sum, lock) => sum + lock.packageEntries, 0),
      uniquePackages: records.length,
      qualified: records.filter(record => record.decision.status === 'qualified').length,
      blocked: records.filter(record => record.decision.status === 'blocked').length,
    },
    packages: records,
  };
  const nextPolicy = { ...policy, reviews: buildReviews(policy, locks, records) };
  const notices = noticeTargets.map(target => ({ ...target, ...buildNotices(records, evidence, target) }));
  return { inventory, nextPolicy, notices };
}

function parseArgs(argv) {
  const [mode, ...rest] = argv;
  const options = { mode, cacheDir: join(tmpdir(), 'gpubnb-npm-archives') };
  for (let i = 0; i < rest.length; i += 1) {
    if (rest[i] === '--cache') options.cacheDir = resolve(rest[++i]);
    else throw new Error(`unknown argument ${rest[i]}`);
  }
  if (!['build', 'check'].includes(mode)) throw new Error('Usage: npm-qualify.mjs build|check [--cache DIR]');
  return options;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const options = parseArgs(process.argv.slice(2));
  const result = await qualify({ cacheDir: options.cacheDir });
  const { inventory, nextPolicy, notices } = outputs(result);
  const expected = new Map([
    [files.inventory, stable(inventory)],
    [files.policy, stable(nextPolicy)],
    ...notices.map(notice => [join(root, notice.output), notice.text]),
    ...[...result.evidence].map(([hash, bytes]) => [join(evidenceDir, `${hash}.txt`), bytes]),
  ]);
  const staleEvidence = readdirSync(evidenceDir).filter(name => name.endsWith('.txt') && !result.evidence.has(name.slice(0, -4)));
  const summary = `npm qualification: ${inventory.totals.lockEntries} lock entries, ${inventory.totals.uniquePackages} unique archives, ${inventory.totals.qualified} qualified, ${inventory.totals.blocked} blocked`;
  if (options.mode === 'build') {
    mkdirSync(evidenceDir, { recursive: true });
    for (const [path, content] of expected) writeFileSync(path, content);
    for (const name of staleEvidence) rmSync(join(evidenceDir, name));
    console.log(summary);
    for (const notice of notices) if (notice.blocked.length) console.log(`${notice.output}: ${notice.blocked.length} production components blocked`);
    for (const [kind, keys] of Object.entries(result.unusedConfig)) if (keys.length) console.log(`unused ${kind} entries: ${keys.join(', ')}`);
  } else {
    const drift = [...expected].filter(([path, content]) => !existsSync(path) || !readFileSync(path).equals(Buffer.from(content)))
      .map(([path]) => path.slice(root.length));
    drift.push(...staleEvidence.map(name => `config/license-guard/evidence/${name} (stale)`));
    for (const [kind, keys] of Object.entries(result.unusedConfig)) if (keys.length) drift.push(`unused ${kind} configuration: ${keys.join(', ')}`);
    console.log(summary);
    if (drift.length) {
      console.error(`Qualification outputs differ from a fresh computation:\n${drift.map(item => `  ${item}`).join('\n')}`);
      process.exitCode = 1;
    }
  }
}
