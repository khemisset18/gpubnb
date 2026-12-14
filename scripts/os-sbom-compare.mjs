#!/usr/bin/env node
// Compares the packages actually installed in a built GPUbnb OS root filesystem with the
// reference list that the Zero Royalty registry is built from
// (compliance/os/gpubnb-os-open.packages.json).
//
//   node scripts/os-sbom-compare.mjs ROOTFS [--reference FILE] [--publication] [--write]
//                                         [--firmware-profile NAME]
//
// --firmware-profile admits, from non-free-firmware, only the packages that
// compliance/os/firmware-profiles.json names for that profile, and only when every file
// they install under the firmware directory is in one of their listed subdirectories.
// Always refused: a package outside Debian main (contrib, non-free, non-free-firmware), a
// package without /usr/share/doc/<package>/copyright, and a package added to or removed
// from the reference. With --publication a different version is refused as well, so an
// ISO is only published with exactly the packages, versions and licences the registry
// describes. --write rewrites the reference from the root filesystem instead.
import { existsSync, lstatSync, readdirSync, readFileSync, readlinkSync, writeFileSync } from 'node:fs';
import { join, posix } from 'node:path';
import { fileURLToPath } from 'node:url';

// DEP-5 short names used by Debian copyright files, mapped to SPDX identifiers.
export const DEP5_TO_SPDX = {
  'GPL-1+': 'GPL-1.0-or-later', 'GPL-2': 'GPL-2.0-only', 'GPL-2.0': 'GPL-2.0-only', 'GPL-2+': 'GPL-2.0-or-later', 'GPL-2.0+': 'GPL-2.0-or-later', 'GPL-2.0-or-later': 'GPL-2.0-or-later', 'GPL-2.0-only': 'GPL-2.0-only',
  'GPL-3': 'GPL-3.0-only', 'GPL-3.0': 'GPL-3.0-only', 'GPL-3+': 'GPL-3.0-or-later', 'GPL-3.0+': 'GPL-3.0-or-later', 'GPL-3.0-or-later': 'GPL-3.0-or-later', 'GPL-3.0-only': 'GPL-3.0-only',
  'LGPL-2': 'LGPL-2.0-only', 'LGPL-2+': 'LGPL-2.0-or-later', 'LGPL-2.1': 'LGPL-2.1-only', 'LGPL-2.1+': 'LGPL-2.1-or-later', 'LGPL-2.1-or-later': 'LGPL-2.1-or-later', 'LGPL-2.1-only': 'LGPL-2.1-only',
  'LGPL-3': 'LGPL-3.0-only', 'LGPL-3+': 'LGPL-3.0-or-later', 'LGPL-3.0+': 'LGPL-3.0-or-later', 'LGPL-3.0-or-later': 'LGPL-3.0-or-later',
  'AGPL-3': 'AGPL-3.0-only', 'AGPL-3+': 'AGPL-3.0-or-later', 'MPL-2.0': 'MPL-2.0', 'Expat': 'MIT', 'MIT': 'MIT', 'X11': 'X11', 'ISC': 'ISC', 'Zlib': 'Zlib', 'zlib': 'Zlib',
  'BSD-2-clause': 'BSD-2-Clause', 'BSD-2-Clause': 'BSD-2-Clause', 'BSD-3-clause': 'BSD-3-Clause', 'BSD-3-Clause': 'BSD-3-Clause', 'BSD-4-clause': 'BSD-4-Clause',
  'Apache-2.0': 'Apache-2.0', 'Apache-2': 'Apache-2.0', 'CC0-1.0': 'CC0-1.0', 'Unlicense': 'Unlicense', 'BSL-1.0': 'BSL-1.0', 'PSF-2': 'PSF-2.0', 'Python-2.0': 'Python-2.0',
  'OpenSSL': 'OpenSSL', 'curl': 'curl', 'Artistic': 'Artistic-1.0-Perl', 'Artistic-2.0': 'Artistic-2.0', 'GFDL-1.2+': 'GFDL-1.2-or-later', 'GFDL-1.3+': 'GFDL-1.3-or-later',
  'public-domain': 'LicenseRef-public-domain', 'MIT-0': 'MIT-0', '0BSD': '0BSD', 'Unicode-DFS-2016': 'Unicode-DFS-2016', 'Unicode-3.0': 'Unicode-3.0',
  'LGPL-2.0+': 'LGPL-2.0-or-later', 'LGPL-2.0-or-later': 'LGPL-2.0-or-later', 'BSD-4-Clause': 'BSD-4-Clause',
};
// SPDX identifiers are case-insensitive: 'isc' or 'bsd-3-clause' name the same licence.
// Names that only resemble one (BSD-3-clause-generic, GPL without a version) are not mapped.
const DEP5_LOWER = Object.fromEntries(Object.entries(DEP5_TO_SPDX).map(([k, v]) => [k.toLowerCase(), v]));
export const spdxOf = name => DEP5_TO_SPDX[name] ?? DEP5_LOWER[name.toLowerCase()] ?? `LicenseRef-debian-${name.replace(/[^A-Za-z0-9.+-]/g, '-')}`;

// SHA-256 of each .deb as the archive published it, from the apt indices kept in the image
// (Packages files of /var/lib/apt/lists). Empty when the image dropped its indices.
export function aptDigests(rootfs) {
  const dir = join(rootfs, 'var/lib/apt/lists');
  const digests = new Map();
  if (!existsSync(dir)) return digests;
  for (const file of readdirSync(dir).filter(f => f.endsWith('_Packages')).sort()) {
    for (const stanza of readFileSync(join(dir, file), 'utf8').split(/\n\n+/)) {
      const field = name => new RegExp(`^${name}: (.+)$`, 'm').exec(stanza)?.[1]?.trim();
      const [pkg, version, arch, sha] = [field('Package'), field('Version'), field('Architecture'), field('SHA256')];
      if (pkg && version && arch && /^[a-f0-9]{64}$/.test(sha ?? '')) digests.set(`${pkg}:${version}:${arch}`, sha);
    }
  }
  return digests;
}

export function parseStatus(text) {
  const packages = [];
  for (const stanza of text.split(/\n\n+/)) {
    const fields = {};
    let last = null;
    for (const line of stanza.split('\n')) {
      if (/^\s/.test(line) && last) { fields[last] += `\n${line}`; continue; }
      const m = /^([A-Za-z0-9-]+):\s?(.*)$/.exec(line);
      if (m) { fields[m[1]] = m[2]; last = m[1]; }
    }
    if (fields.Package && /\binstalled$/.test(fields.Status ?? '')) packages.push(fields);
  }
  return packages;
}

export function areaOf(section) {
  const prefix = (section ?? '').split('/')[0];
  return ['contrib', 'non-free', 'non-free-firmware', 'restricted', 'multiverse'].includes(prefix) ? prefix : 'main';
}

// Licence short names of a machine-readable (DEP-5) copyright file; null when the file is
// free text, which then needs a human reading before any right is established.
export function dep5Licences(text) {
  if (!/^Format:\s*https?:\/\/www\.debian\.org\/doc\/packaging-manuals\/copyright-format\/1\.0/m.test(text)) return null;
  const names = new Set();
  for (const m of text.matchAll(/^License:\s*(.+)$/gm)) {
    for (const part of m[1].trim().split(/\s+(?:or|and)\s+|\s*,\s*|\s*\|\s*/i)) {
      const name = part.replace(/[()]/g, '').replace(/\s+with\s+.*$/i, '').trim();
      if (name) names.add(name);
    }
  }
  return [...names].sort();
}

function docDir(rootfs, name) {
  let dir = join(rootfs, 'usr/share/doc', name);
  for (let i = 0; i < 4 && existsSync(dir) && lstatSync(dir).isSymbolicLink(); i++) {
    const target = readlinkSync(dir);
    dir = target.startsWith('/') ? join(rootfs, target) : join(rootfs, 'usr/share/doc', posix.normalize(target));
  }
  return dir;
}

export function inventory(rootfs) {
  const status = parseStatus(readFileSync(join(rootfs, 'var/lib/dpkg/status'), 'utf8'));
  const digests = aptDigests(rootfs);
  return status.map(fields => {
    const copyright = join(docDir(rootfs, fields.Package), 'copyright');
    const has = existsSync(copyright);
    const dep5 = has ? dep5Licences(readFileSync(copyright, 'utf8')) : null;
    return {
      name: fields.Package, version: fields.Version, arch: fields.Architecture, area: areaOf(fields.Section), section: fields.Section ?? null,
      source: (fields.Source ?? fields.Package).split(' ')[0], copyright: has,
      licences: dep5 ? [...new Set(dep5.map(spdxOf))].sort() : null,
      debSha256: digests.get(`${fields.Package}:${fields.Version}:${fields.Architecture}`) ?? null,
      ...(areaOf(fields.Section) === 'non-free-firmware' ? { firmwareFiles: firmwareFilesOf(rootfs, fields.Package, fields.Architecture) } : {}),
    };
  }).sort((a, b) => a.name.localeCompare(b.name) || a.arch.localeCompare(b.arch));
}

// Files a package installed under the firmware directory and still present, relative to it.
export function firmwareFilesOf(root, name, arch) {
  for (const file of [`${name}.list`, `${name}:${arch}.list`]) {
    const path = join(root, 'var/lib/dpkg/info', file);
    if (!existsSync(path)) continue;
    // Only what is on disk counts: the image build may drop blobs that the profile does
    // not cover, which leaves their paths in the dpkg list.
    return readFileSync(path, 'utf8').split('\n')
      .filter(line => { try { lstatSync(join(root, line)); return true; } catch { return false; } })
      .map(line => /^\/(?:usr\/)?lib\/firmware\/(.+)$/.exec(line)?.[1])
      .filter(Boolean).sort();
  }
  return null;
}

// Whether a non-free-firmware package is admitted by a firmware profile.
export function firmwareAdmitted(p, profile) {
  const rule = profile?.packages?.[p.name];
  if (!rule) return `NON_FREE_AREA: ${p.name} ${p.version} is in ${p.area}`;
  if (!p.firmwareFiles) return `MISSING_NOTICE: ${p.name} ${p.version} has no dpkg file list; its firmware cannot be checked`;
  const outside = p.firmwareFiles.filter(f => !rule.firmwareDirs.some(dir => f === dir || f.startsWith(`${dir}/`)));
  if (outside.length) return `FIRMWARE_OUTSIDE_PROFILE: ${p.name} ${p.version} installs ${outside.slice(0, 5).join(', ')}${outside.length > 5 ? ` and ${outside.length - 5} more` : ''} outside ${rule.firmwareDirs.join(', ')}`;
  return null;
}

export function compare(actual, reference, { publication = false, firmwareProfile = null } = {}) {
  const problems = [];
  const warnings = [];
  for (const p of actual) {
    if (p.area === 'non-free-firmware' && firmwareProfile) {
      const refusal = firmwareAdmitted(p, firmwareProfile);
      if (refusal) problems.push(refusal);
      else warnings.push(`FIRMWARE_PROFILE: ${p.name} ${p.version} admitted by ${firmwareProfile.name} (${p.firmwareFiles.length} files)`);
    } else if (p.area !== 'main') problems.push(`NON_FREE_AREA: ${p.name} ${p.version} is in ${p.area}`);
    if (!p.copyright) problems.push(`MISSING_NOTICE: ${p.name} has no /usr/share/doc/${p.name}/copyright`);
  }
  if (!reference) return { problems: [...problems, 'NOT_IN_REGISTRY: no reference package list (compliance/os/gpubnb-os-open.packages.json)'], warnings };
  const key = p => `${p.name}:${p.arch}`;
  const ref = new Map(reference.packages.map(p => [key(p), p]));
  const got = new Map(actual.map(p => [key(p), p]));
  for (const [k, p] of got) {
    const r = ref.get(k);
    if (!r) { problems.push(`NOT_IN_REGISTRY: ${p.name} ${p.version} (${p.arch})`); continue; }
    if (r.version !== p.version) { (publication ? problems : warnings).push(`DIGEST_CHANGED: ${p.name} ${r.version} -> ${p.version}`); continue; }
    // Same version, other bytes: never expected from the Debian archive, always refused.
    if (r.debSha256 && p.debSha256 && r.debSha256 !== p.debSha256) problems.push(`DIGEST_CHANGED: ${p.name} ${p.version} archive ${r.debSha256} -> ${p.debSha256}`);
    else if (!r.debSha256 && p.debSha256) warnings.push(`DIGEST_NOT_RECORDED: ${p.name} ${p.version} (the reference has no archive digest)`);
    // Checked on its own: a digest finding never hides a licence change.
    if (JSON.stringify(r.licences) !== JSON.stringify(p.licences)) problems.push(`LICENCE_CHANGED: ${p.name} ${p.version}`);
  }
  for (const [k, r] of ref) if (!got.has(k)) problems.push(`REMOVED: ${r.name} ${r.version} (${r.arch}) is in the reference but not in the image`);
  return { problems, warnings };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const args = process.argv.slice(2);
  const rootfs = args[0];
  const at = args.indexOf('--reference');
  const referencePath = at >= 0 ? args[at + 1] : fileURLToPath(new URL('../compliance/os/gpubnb-os-open.packages.json', import.meta.url));
  if (!rootfs) { process.stderr.write('Usage: os-sbom-compare.mjs ROOTFS [--reference FILE] [--publication] [--write]\n'); process.exit(2); }
  const actual = inventory(rootfs);
  if (args.includes('--write')) {
    writeFileSync(referencePath, `${JSON.stringify({ schema: 1, distribution: 'trixie', archiveAreas: ['main'],
      note: 'Packages of the GPUbnb OS Open root filesystem, read from its dpkg status and copyright files by scripts/os-sbom-compare.mjs. Regenerate from a CI build, never by hand.',
      provenance: process.env.GITHUB_RUN_ID ? { repository: process.env.GITHUB_REPOSITORY, commit: process.env.GITHUB_SHA, run: Number(process.env.GITHUB_RUN_ID), job: process.env.GITHUB_JOB } : null,
      packages: actual }, null, 1)}\n`);
    process.stdout.write(`${actual.length} packages written to ${referencePath}\n`);
    process.exit(0);
  }
  const reference = existsSync(referencePath) ? JSON.parse(readFileSync(referencePath, 'utf8')) : null;
  const fp = args.indexOf('--firmware-profile');
  let firmwareProfile = null;
  if (fp >= 0) {
    const name = args[fp + 1];
    const profiles = JSON.parse(readFileSync(fileURLToPath(new URL('../compliance/os/firmware-profiles.json', import.meta.url)), 'utf8')).profiles;
    if (!profiles[name]) { process.stderr.write(`Unknown firmware profile ${name}\n`); process.exit(2); }
    firmwareProfile = { name, ...profiles[name] };
  }
  const { problems, warnings } = compare(actual, reference, { publication: args.includes('--publication'), firmwareProfile });
  process.stdout.write(`${actual.length} packages in the image; ${actual.filter(p => p.area !== 'main').length} outside main; ${actual.filter(p => !p.copyright).length} without copyright file; ${actual.filter(p => !p.licences).length} with a free-text copyright file; ${actual.filter(p => !p.debSha256).length} without archive digest in the apt indices\n`);
  for (const w of warnings) process.stdout.write(`::warning::${w}\n`);
  for (const p of problems) process.stdout.write(`::error::${p}\n`);
  if (problems.length) process.exit(1);
}
