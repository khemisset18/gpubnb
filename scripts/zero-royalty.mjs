#!/usr/bin/env node
// Zero Royalty rights registry and guard (OPEN_ZERO_ROYALTY profile, compliance/open-policy.json).
//
//   node scripts/zero-royalty.mjs write   regenerate compliance/license-registry.json,
//                                         approved-artifacts.json, blocked-artifacts.json and
//                                         the registry SBOMs from the inventories, the curated
//                                         decisions and the policy (offline);
//   node scripts/zero-royalty.mjs check   fail when the committed registry differs from what
//                                         the inputs produce, when an input is stale (lockfile,
//                                         pin, Dockerfile base, download, workflow action), when
//                                         evidence is missing or altered, or when the admission
//                                         registry's Zero Royalty offer cites a component that is
//                                         not ALLOWED with the same digest.
//
// Nothing is approved by hand: a component is ALLOWED only when the policy derives it from
// its licence and evidence. Every other component is listed in blocked-artifacts.json with
// the reasons, so an exception can never be silent.
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('../', import.meta.url));
const sha256 = data => createHash('sha256').update(data).digest('hex');
const readJson = (root, path) => JSON.parse(readFileSync(join(root, path), 'utf8'));
export const RIGHTS = ['commercialUse', 'thirdPartyHosting', 'rental', 'customerWorkloads', 'binaryDistribution', 'imageDistribution',
  'modification', 'modifiedRedistribution', 'remoteAccess', 'noRoyalty', 'noExtraContract', 'noPriorAuthorisation'];
const VALUES = new Set(['ALLOWED', 'DENIED', 'CONDITIONAL', 'UNKNOWN', 'NOT_APPLICABLE']);

// Refusal codes (docs/compliance/LICENSE_AUDIT.md lists them with their tests).
export const REASONS = {
  UNKNOWN_LICENSE: 'unknown', BLOCKED_LICENSE: 'denied', RIGHT_DENIED: 'denied', RIGHT_UNKNOWN: 'unknown',
  HOSTING_RESTRICTED: 'denied', ROYALTY: 'denied', EXTRA_AUTHORIZATION: 'denied', REVOKED: 'denied',
  RIGHT_UNJUSTIFIED: 'unknown', UNPINNED: 'unknown', EVIDENCE_MISSING: 'unknown', EVIDENCE_EXPIRED: 'unknown',
  UNQUALIFIED_DOWNLOAD: 'unknown', MISSING_NOTICE: 'conditional', MISSING_SOURCE: 'conditional', RIGHT_CONDITIONAL: 'conditional',
};

// ---------------------------------------------------------------------------------------
// SPDX expressions: OR elects the most permissive alternative, AND keeps the strictest.
// ---------------------------------------------------------------------------------------
const RANK = { permissive: 0, 'weak-copyleft': 1, 'strong-copyleft': 2, 'network-copyleft': 3, unknown: 8, blocked: 9 };
const EXCEPTIONS = new Set(['LLVM-exception', 'Linux-syscall-note', 'Classpath-exception-2.0']);

export function tokenize(expression) {
  return expression.replace(/\s*\/\s*/g, ' OR ').replace(/[()]/g, m => ` ${m} `).split(/\s+/).filter(Boolean);
}

export function classify(expression, policy) {
  if (!expression || typeof expression !== 'string') return { class: 'unknown', leaves: [] };
  const tokens = tokenize(expression);
  let i = 0;
  const leafClass = id => {
    const blocked = policy.blockedLicenses;
    if (blocked.spdx.includes(id) || blocked.patterns.some(p => id.includes(p))) return 'blocked';
    for (const [name, cls] of Object.entries(policy.licenseClasses)) if (cls.spdx.includes(id)) return name;
    const [base, exception] = id.split(' WITH ');
    if (exception && EXCEPTIONS.has(exception)) return leafClass(base);
    return 'unknown';
  };
  const worst = (a, b) => (RANK[a.class] >= RANK[b.class] ? a : b);
  const best = (a, b) => (RANK[a.class] <= RANK[b.class] ? a : b);
  const primary = () => {
    const token = tokens[i++];
    if (token === '(') { const inner = or(); if (tokens[i++] !== ')') throw new Error('unbalanced'); return inner; }
    if (!token || ['AND', 'OR', 'WITH', ')'].includes(token)) throw new Error('unexpected token');
    let id = token;
    if (tokens[i] === 'WITH') { id = `${token} WITH ${tokens[i + 1]}`; i += 2; }
    return { class: leafClass(id), leaves: [id] };
  };
  const and = () => { let left = primary(); while (tokens[i] === 'AND') { i++; const r = primary(); left = { ...worst(left, r), leaves: [...left.leaves, ...r.leaves] }; } return left; };
  const or = () => { let left = and(); while (tokens[i] === 'OR') { i++; left = best(left, and()); } return left; };
  try {
    const result = or();
    return i === tokens.length ? result : { class: 'unknown', leaves: [] };
  } catch {
    return { class: 'unknown', leaves: [] };
  }
}

// ---------------------------------------------------------------------------------------
// Decision for one registry entry.
// ---------------------------------------------------------------------------------------
export function decide(entry, policy, { evidenceIds, today, notices = () => true }) {
  const reasons = [];
  const push = (code, detail) => reasons.push(detail ? `${code}:${detail}` : code);
  if (entry.licenseClass === 'blocked') push('BLOCKED_LICENSE', entry.spdx);
  if (entry.licenseClass === 'unknown') push('UNKNOWN_LICENSE', entry.spdx ?? 'none');
  for (const right of RIGHTS) {
    const value = entry.rights?.[right];
    if (!VALUES.has(value) || value === 'UNKNOWN') { push('RIGHT_UNKNOWN', right); continue; }
    if (value === 'NOT_APPLICABLE' && !(entry.notApplicable?.[right] || entry.notApplicable?.['*'])) push('RIGHT_UNJUSTIFIED', right);
    if (value === 'DENIED') {
      if (right === 'thirdPartyHosting' || right === 'rental' || right === 'customerWorkloads' || right === 'remoteAccess') push('HOSTING_RESTRICTED', right);
      else if (right === 'noRoyalty') push('ROYALTY');
      else if (right === 'noExtraContract' || right === 'noPriorAuthorisation') push('EXTRA_AUTHORIZATION', right);
      else push('RIGHT_DENIED', right);
    }
    if (value === 'CONDITIONAL') {
      if (right === 'noExtraContract' || right === 'noPriorAuthorisation' || right === 'noRoyalty') push('EXTRA_AUTHORIZATION', right);
      else if (!(entry.obligations ?? []).length) push('RIGHT_CONDITIONAL', right);
    }
  }
  const distributed = (entry.contexts ?? []).filter(ctx => policy.contexts[ctx]?.distributed);
  const network = (entry.contexts ?? []).filter(ctx => policy.contexts[ctx]?.networkService);
  for (const obligation of entry.obligations ?? []) {
    if (obligation === 'notice') for (const ctx of distributed) if (!notices(entry, ctx)) push('MISSING_NOTICE', ctx);
    if (obligation === 'corresponding-source' && distributed.length && !entry.sourceArchive?.sha256) push('MISSING_SOURCE', 'corresponding-source');
    if (obligation === 'network-source-offer' && network.length && !entry.sourceOffer) push('MISSING_SOURCE', 'network-source-offer');
  }
  if (entry.category === 'dynamic-download' && !entry.digestVerifiedInSource) push('UNQUALIFIED_DOWNLOAD');
  if ((!entry.digest || !/^sha256:[a-f0-9]{64}$/.test(entry.digest)) && !/^[a-f0-9]{40}$/.test(entry.gitCommit ?? '')) push('UNPINNED');
  for (const id of entry.evidence ?? []) if (!evidenceIds.has(id)) push('EVIDENCE_MISSING', id);
  if (!(entry.evidence ?? []).length && entry.evidenceLevel?.startsWith('none')) push('EVIDENCE_MISSING', 'none');
  if (!entry.reviewBy || entry.reviewBy < today) push('EVIDENCE_EXPIRED', entry.reviewBy ?? 'none');
  if (entry.revoked) push('REVOKED', entry.revoked);
  const kinds = new Set(reasons.map(reason => REASONS[reason.split(':')[0]]));
  const status = kinds.has('denied') ? 'DENIED' : kinds.has('unknown') ? 'UNKNOWN' : kinds.has('conditional') ? 'CONDITIONAL' : 'ALLOWED';
  return { status, reasons: [...new Set(reasons)].sort() };
}

// Versioned firmware profiles (open-policy.json, firmwareProfiles): the strict decision is
// recomputed with only the waived rights forgiven, and only for the listed categories. A
// waived right that the licence restricts in any other way still refuses the component.
export function decideFirmwareProfiles(entry, policy, strict) {
  const out = {};
  for (const [name, profile] of Object.entries(policy.firmwareProfiles ?? {})) {
    if (!profile.categories.includes(entry.category)) continue;
    const waived = new Set(profile.waivedRights.map(right => `RIGHT_DENIED:${right}`));
    const reasons = strict.reasons.filter(reason => !waived.has(reason));
    const kinds = new Set(reasons.map(reason => REASONS[reason.split(':')[0]]));
    const status = kinds.has('denied') ? 'DENIED' : kinds.has('unknown') ? 'UNKNOWN' : kinds.has('conditional') ? 'CONDITIONAL' : 'ALLOWED';
    out[name] = { version: profile.version, status, reasons, waived: strict.reasons.filter(reason => waived.has(reason)) };
  }
  return out;
}

// ---------------------------------------------------------------------------------------
// Inputs: inventories (npm License Guard, Cargo, PyPI), curated decisions, repository scans.
// ---------------------------------------------------------------------------------------
const NOTICE_FILES = {
  'host-desktop': ['apps/host-desktop/THIRD-PARTY-NOTICES.txt', 'apps/host-desktop/THIRD-PARTY-NOTICES.rust.txt'],
  'solana-program': ['programs/gpu_escrow/THIRD-PARTY-NOTICES.rust.txt'],
  'workspace-image': ['workspaces/compute-open/THIRD-PARTY-NOTICES.txt'],
};
// A Workspace notice only counts when its image copies it (COPY in the Dockerfile).
const NOTICE_IMAGES = { 'workspaces/compute-open/THIRD-PARTY-NOTICES.txt': 'workspaces/compute-open/Dockerfile' };

function packageEntry(policy, base) {
  const cls = classify(base.spdx, policy);
  const known = cls.class !== 'unknown' && cls.class !== 'blocked';
  const rights = Object.fromEntries(RIGHTS.map(r => [r, known ? 'ALLOWED' : cls.class === 'blocked' ? 'DENIED' : 'UNKNOWN']));
  const obligations = new Set();
  const spec = policy.licenseClasses[cls.class]?.obligations ?? {};
  if (base.contexts.some(ctx => policy.contexts[ctx]?.distributed)) for (const o of spec.distributed ?? []) obligations.add(o);
  if (base.contexts.some(ctx => policy.contexts[ctx]?.networkService)) for (const o of spec.networkService ?? []) obligations.add(o);
  return {
    ...base, licenseClass: cls.class, elected: cls.leaves, licenseKind: 'source', rights, obligations: [...obligations].sort(),
    restrictions: { geographic: 'none stated in the licence', usage: 'none stated in the licence', hardware: 'none stated in the licence', datacenter: 'none stated in the licence' },
    patents: cls.leaves.some(id => id.startsWith('Apache-2.0') || id.startsWith('MPL') || id.includes('GPL-3.0') || id.startsWith('EPL')) ? 'express patent licence in the elected licence' : 'no express patent licence',
    trademarks: 'not granted by the licence', royalties: known ? 'none (royalty-free licence)' : 'unknown',
    extraAuthorisations: known ? 'none' : 'unknown', transitive: 'listed as separate entries of the same inventory',
  };
}

export function loadInputs(root = ROOT) {
  const policy = readJson(root, 'compliance/open-policy.json');
  const sources = readJson(root, 'compliance/evidence/sources.json');
  const curated = readJson(root, 'compliance/curated-components.json');
  const asOf = sources.retrieved;
  const review = new Date(Date.parse(asOf) + policy.rules.evidenceReviewMaxDays * 86_400_000).toISOString().slice(0, 10);
  const entries = new Map();
  const put = entry => {
    const previous = entries.get(entry.id);
    if (previous) { previous.contexts = [...new Set([...previous.contexts, ...entry.contexts])].sort(); return; }
    entries.set(entry.id, entry);
  };
  // npm: the License Guard inventory already verified archives and licence texts.
  const npm = readJson(root, 'config/license-guard/npm-inventory.json');
  const npmContext = o => (o.devOnly ? 'build' : o.lock.startsWith('apps/host-desktop/') ? 'host-desktop' : 'operator-service');
  for (const pkg of npm.packages) {
    put(packageEntry(policy, {
      id: `npm:${pkg.name}@${pkg.version}`, ecosystem: 'npm', name: pkg.name, version: pkg.version, category: 'package', usage: 'in-use',
      supplier: 'npm registry publisher', rightsHolder: 'as stated in the licence files of the archive', spdx: pkg.decision?.license ?? pkg.declaredLicense ?? null,
      sourceUrl: pkg.source, licenseUrl: pkg.source, digest: pkg.archive?.sha256 ? `sha256:${pkg.archive.sha256}` : null,
      sourceArchive: pkg.archive?.sha256 ? { url: pkg.source, sha256: pkg.archive.sha256 } : null,
      contexts: [...new Set(pkg.occurrences.map(npmContext))].sort(),
      evidence: [], licenseText: pkg.decision?.evidence ?? null, evidenceLevel: `npm License Guard: ${pkg.decision?.basis ?? 'no decision'}`,
      justification: pkg.decision?.status === 'qualified' ? 'Licence text read from the verified archive by the npm License Guard.' : 'Not qualified by the npm License Guard.',
      reviewBy: review, consulted: asOf,
    }));
  }
  const inventories = existsSync(join(root, 'compliance/inventory')) ? readdirSync(join(root, 'compliance/inventory')).filter(f => f.endsWith('.json')).sort() : [];
  for (const file of inventories) {
    const inv = readJson(root, `compliance/inventory/${file}`);
    if (inv.ecosystem === 'cargo') {
      for (const crate of inv.crates) {
        if (crate.source === 'workspace') continue; // GPUbnb's own crates: see INTELLECTUAL_PROPERTY_AUDIT.md
        const url = `https://static.crates.io/crates/${crate.name}/${crate.name}-${crate.version}.crate`;
        put(packageEntry(policy, {
          id: `cargo:${crate.name}@${crate.version}`, ecosystem: 'cargo', name: crate.name, version: crate.version, category: 'package', usage: 'in-use',
          supplier: 'crates.io publisher', rightsHolder: 'as stated in the licence files of the archive', spdx: crate.license ?? (crate.licenseFile ? `LicenseRef-file:${crate.licenseFile}` : null),
          sourceUrl: url, licenseUrl: url, digest: crate.checksum ? `sha256:${crate.checksum}` : null,
          sourceArchive: crate.checksum ? { url, sha256: crate.checksum } : null, contexts: [...crate.contexts].sort(),
          evidence: [], licenseText: null, evidenceLevel: 'licence declared in Cargo.toml of the archive verified against Cargo.lock',
          justification: `Inventory ${file} (${inv.lock}).`, reviewBy: review, consulted: asOf,
        }));
      }
    }
    if (inv.ecosystem === 'pypi') {
      for (const dist of inv.packages) {
        const spdx = dist.licenseExpression ?? (dist.license && classify(dist.license, policy).class !== 'unknown' ? dist.license : null)
          ?? (dist.license === 'Apache License 2.0' ? 'Apache-2.0' : null);
        put(packageEntry(policy, {
          id: `pypi:${dist.name}@${dist.version}`, ecosystem: 'pypi', name: dist.name, version: dist.version, category: 'package', usage: 'in-use',
          supplier: 'PyPI publisher', rightsHolder: 'as stated in the licence files of the archive', spdx,
          sourceUrl: dist.archive, licenseUrl: dist.archive, digest: dist.sha256 ? `sha256:${dist.sha256}` : null,
          sourceArchive: null, contexts: ['provider-installed'],
          evidence: [], licenseText: null, evidenceLevel: `licence metadata of the wheel verified against the index digest${dist.licenseExpression ? '' : ' (no License-Expression; free-text licence field)'}`,
          justification: `Inventory ${file}; installed on the provider's machine from PyPI by agent/install.sh, not redistributed by GPUbnb.`, reviewBy: review, consulted: asOf,
        }));
      }
    }
  }
  // Debian packages of GPUbnb OS Open, as measured in the booted image by CI
  // (scripts/os-sbom-compare.mjs). The licence expression is every licence the DEP-5
  // copyright file names, combined with AND; a free-text copyright file gives none.
  const osPath = 'compliance/os/gpubnb-os-open.packages.json';
  if (existsSync(join(root, osPath))) {
    const os = readJson(root, osPath);
    const built = os.provenance ? `CI run ${os.provenance.run} of ${os.provenance.commit}` : 'no CI provenance';
    for (const pkg of os.packages) {
      put(packageEntry(policy, {
        id: `deb:${pkg.name}@${pkg.version}`, ecosystem: 'debian', name: pkg.name, version: pkg.version, category: 'package', usage: 'in-use',
        supplier: `Debian ${os.distribution} (${pkg.area})`, rightsHolder: 'as stated in /usr/share/doc/<package>/copyright', spdx: pkg.licences?.length ? pkg.licences.join(' AND ') : null,
        sourceUrl: `https://sources.debian.org/src/${pkg.source}/`, licenseUrl: `/usr/share/doc/${pkg.name}/copyright`, digest: pkg.debSha256 ? `sha256:${pkg.debSha256}` : null,
        sourceArchive: null, contexts: ['iso'], copyrightInImage: pkg.copyright === true, area: pkg.area,
        evidence: [], licenseText: null, evidenceLevel: `DEP-5 copyright file read in the booted image (${built})${pkg.licences ? '' : '; free-text copyright file, no machine-readable licence'}`,
        justification: `${osPath}: ${pkg.debSha256 ? 'archive digest from the apt indices of the image' : 'no archive digest in the image'}; the ISO is built from the moving Debian mirror, so a rebuild may take other versions; Debian source packages are not yet published with the ISO.`,
        reviewBy: review, consulted: asOf,
      }));
    }
  }
  // A custom licence (LicenseRef-) has no class: its rights are the curated ones, which
  // must cite evidence; without evidence it stays an unknown licence.
  const curatedClass = item => {
    if (!item.spdx) return 'unknown';
    const cls = classify(item.spdx, policy).class;
    return cls === 'unknown' && item.spdx.startsWith('LicenseRef-') && (item.evidence ?? []).length ? 'custom' : cls;
  };
  for (const item of curated.components) {
    put({ ecosystem: 'curated', licenseClass: curatedClass(item), ...item, contexts: [...(item.contexts ?? [])].sort(), consulted: curated.reviewed });
  }
  // Overrides adjust a package entry from a recorded determination; they never add one.
  for (const [id, override] of Object.entries(curated.overrides ?? {})) {
    const entry = entries.get(id);
    if (!entry) throw new Error(`override for a component that is not inventoried: ${id}`);
    Object.assign(entry, override);
  }
  return { policy, sources, curated, entries, asOf };
}

// ---------------------------------------------------------------------------------------
// Repository scans: what the repository uses, to detect components missing from the registry.
// ---------------------------------------------------------------------------------------
function gitFiles(root) {
  const out = [];
  const walk = dir => {
    for (const name of readdirSync(join(root, dir), { withFileTypes: true })) {
      if (['.git', 'node_modules', 'target', 'dist', '.venv'].includes(name.name)) continue;
      const path = dir ? `${dir}/${name.name}` : name.name;
      if (name.isDirectory()) walk(path); else out.push(path);
    }
  };
  walk('');
  return out;
}

export function scanRepository(root = ROOT) {
  const files = gitFiles(root);
  const found = { baseImages: [], runtimeImages: [], downloads: [], actions: [], scripts: [] };
  for (const path of files.filter(f => /(^|\/)Dockerfile[^/]*$/.test(f))) {
    for (const line of readFileSync(join(root, path), 'utf8').split('\n')) {
      const m = /^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)/i.exec(line);
      if (m && !/^(scratch|deps|builder|base|runtime|build)$/i.test(m[1])) found.baseImages.push({ path, ref: m[1] });
    }
  }
  const runtime = readFileSync(join(root, 'agent/gpubnb_agent/runtime_images.py'), 'utf8').replace(/"\s*\n\s*"/g, '');
  for (const m of runtime.matchAll(/DEFAULT_([A-Z_]+)_IMAGE\s*=\s*\(\s*"([^"]+@sha256:[a-f0-9]{64})"/g)) found.runtimeImages.push({ workspace: m[1].toLowerCase().replace(/_/g, '-'), ref: m[2] });
  const scanned = files.filter(f => /(Dockerfile[^/]*|\.sh|\.ps1|\.ya?ml|\.html|\.mjs|\.py|\.rs)$/.test(f) && !/(^docs\/|^compliance\/|test|fixture|node_modules)/.test(f));
  for (const path of scanned) {
    const text = readFileSync(join(root, path), 'utf8');
    const lines = text.split('\n');
    lines.forEach((line, n) => {
      for (const m of line.matchAll(/https:\/\/[A-Za-z0-9._~:/%+-]+\.(?:tar\.gz|tgz|tar\.xz|tar\.bz2|zip|deb|whl|run|exe|msi|AppImage|dmg|jar|gguf|safetensors|onnx)\b/g)) {
        const near = lines.slice(Math.max(0, n - 6), n + 7).join('\n');
        found.downloads.push({ path, line: n + 1, url: m[0], verified: /\b[a-f0-9]{64}\b/.test(near) || /sha256/i.test(near) });
      }
      const script = /<script[^>]+src=["'](https?:\/\/[^"']+)["'][^>]*>/i.exec(line);
      if (script) found.scripts.push({ path, line: n + 1, url: script[1], integrity: /integrity=/.test(line) });
    });
    if (/^\.github\/workflows\/.+\.ya?ml$/.test(path)) {
      for (const m of text.matchAll(/uses:\s*([^\s#]+)/g)) if (!m[1].startsWith('./')) found.actions.push({ path, ref: m[1] });
    }
  }
  return found;
}

export function scanEntries(found, policy, review, asOf) {
  const entries = [];
  const unpinnedRights = Object.fromEntries(RIGHTS.map(r => [r, 'UNKNOWN']));
  const actions = new Map();
  for (const a of found.actions) { const list = actions.get(a.ref) ?? []; list.push(a.path); actions.set(a.ref, list); }
  for (const [ref, paths] of [...actions].sort()) {
    const [name, version] = ref.split('@');
    entries.push({ id: `ci-action:${ref}`, ecosystem: 'github-actions', name, version, category: 'build-tool', usage: 'in-use', supplier: name.split('/')[0], rightsHolder: null, spdx: null,
      licenseClass: 'unknown', sourceUrl: `https://github.com/${name}`, licenseUrl: null, digest: null, gitCommit: /^[a-f0-9]{40}$/.test(version ?? '') ? version : null,
      contexts: ['build'], rights: unpinnedRights, obligations: [], restrictions: {}, evidence: [], evidenceLevel: 'none: licence not read (the GitHub API of this session is limited to the GPUbnb repository)',
      justification: `Used by ${[...new Set(paths)].sort().join(', ')}.${/^[a-f0-9]{40}$/.test(version ?? '') ? ' Pinned by commit.' : ' Referenced by a mutable tag.'}`, reviewBy: review, consulted: asOf });
  }
  const downloads = new Map();
  for (const d of [...found.downloads, ...found.scripts.map(s => ({ ...s, verified: s.integrity }))]) {
    const list = downloads.get(d.url) ?? []; list.push(d); downloads.set(d.url, list);
  }
  for (const [url, uses] of [...downloads].sort()) {
    const verified = uses.every(u => u.verified);
    entries.push({ id: `download:${url}`, ecosystem: 'download', name: url, version: null, category: 'dynamic-download', usage: 'in-use', supplier: new URL(url).host, rightsHolder: null, spdx: null,
      licenseClass: 'unknown', sourceUrl: url, licenseUrl: null, digest: null, digestVerifiedInSource: verified,
      contexts: ['build'], rights: unpinnedRights, obligations: [], restrictions: {}, evidence: [], evidenceLevel: verified ? 'a digest is checked next to the download; the content is qualified by its component entry' : 'none: no digest or integrity check next to the download',
      justification: `${uses.map(u => `${u.path}:${u.line}`).join(', ')}.`, reviewBy: review, consulted: asOf });
  }
  return entries;
}

// ---------------------------------------------------------------------------------------
// Registry build.
// ---------------------------------------------------------------------------------------
export function shippedNoticeFiles(root, ctx) {
  const files = (NOTICE_FILES[ctx] ?? []).filter(f => existsSync(join(root, f)));
  if (ctx === 'workspace-image') return files.filter(f => NOTICE_IMAGES[f] && existsSync(join(root, NOTICE_IMAGES[f]))
    && new RegExp(`^COPY\\b.*\\s${f.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(\\s|$)`, 'm').test(readFileSync(join(root, NOTICE_IMAGES[f]), 'utf8')));
  if (ctx !== 'host-desktop') return files;
  // A notice only counts for the installers when the Tauri bundle carries it.
  const bundled = Object.keys(readJson(root, 'apps/host-desktop/src-tauri/tauri.conf.json').bundle?.resources ?? {});
  return files.filter(f => bundled.includes(`../${f.split('/').pop()}`));
}
function noticeIndex(root) {
  const texts = {};
  for (const ctx of Object.keys(NOTICE_FILES)) texts[ctx] = shippedNoticeFiles(root, ctx).map(f => readFileSync(join(root, f), 'utf8')).join('\n');
  return (entry, ctx) => {
    // The ISO carries each Debian package's copyright file; its presence is measured in CI.
    if (entry.ecosystem === 'debian' && ctx === 'iso') return entry.copyrightInImage === true;
    const text = texts[ctx];
    if (!text) return false;
    return text.includes(`\n${entry.name}@${entry.version}\n`) || text.includes(`\n${entry.name} ${entry.version} ·`);
  };
}

export function buildRegistry(root = ROOT, { today = new Date().toISOString().slice(0, 10) } = {}) {
  const { policy, sources, entries, asOf } = loadInputs(root);
  const review = new Date(Date.parse(asOf) + policy.rules.evidenceReviewMaxDays * 86_400_000).toISOString().slice(0, 10);
  const found = scanRepository(root);
  for (const entry of scanEntries(found, policy, review, asOf)) if (!entries.has(entry.id)) entries.set(entry.id, entry);
  const evidenceIds = new Set(sources.sources.map(s => s.id));
  const notices = noticeIndex(root);
  const components = [...entries.values()].sort((a, b) => a.id.localeCompare(b.id)).map(entry => {
    const decision = decide(entry, policy, { evidenceIds, today, notices });
    const profiles = decideFirmwareProfiles(entry, policy, decision);
    const rights = Object.fromEntries(RIGHTS.map(r => [r, entry.rights?.[r] ?? 'UNKNOWN']));
    return {
      id: entry.id, ecosystem: entry.ecosystem, name: entry.name, version: entry.version ?? null, category: entry.category, usage: entry.usage,
      digest: entry.digest ?? null, supplier: entry.supplier ?? null, sourceUrl: entry.sourceUrl ?? null, licenseUrl: entry.licenseUrl ?? null,
      licenseText: entry.licenseText ?? (entry.evidence ?? []).map(id => sources.sources.find(s => s.id === id)).filter(Boolean).map(s => ({ id: s.id, sha256: s.sha256, retrieved: s.retrieved })),
      consulted: entry.consulted ?? null, spdx: entry.spdx ?? null, licenseClass: entry.licenseClass ?? 'unknown', rightsHolder: entry.rightsHolder ?? null,
      transitive: entry.transitive ?? null, licenseKind: entry.licenseKind ?? null, contexts: entry.contexts ?? [], rights,
      notApplicable: entry.notApplicable ?? {}, obligations: entry.obligations ?? [], sourceArchive: entry.sourceArchive ?? null,
      restrictions: { geographic: entry.restrictions?.geographic ?? 'not assessed', usage: entry.restrictions?.usage ?? 'not assessed', hardware: entry.restrictions?.hardware ?? 'not assessed', datacenter: entry.restrictions?.datacenter ?? 'not assessed' },
      patents: entry.patents ?? 'not assessed', trademarks: entry.trademarks ?? 'not assessed', royalties: entry.royalties ?? 'not assessed', extraAuthorisations: entry.extraAuthorisations ?? 'not assessed',
      evidence: entry.evidence ?? [], evidenceLevel: entry.evidenceLevel ?? null, status: decision.status, reasons: decision.reasons,
      justification: entry.justification ?? null, reviewBy: entry.reviewBy ?? null,
      ...(entry.image ? { image: entry.image, published: entry.published } : {}), ...(entry.gitCommit ? { gitCommit: entry.gitCommit } : {}),
      ...(Object.keys(profiles).length ? { profiles } : {}),
    };
  });
  const totals = {};
  for (const c of components) totals[c.status] = (totals[c.status] ?? 0) + 1;
  const registry = { schema: 1, profile: policy.profile, asOf, policySha256: sha256(readFileSync(join(root, 'compliance/open-policy.json'))),
    note: 'Generated by scripts/zero-royalty.mjs write. Do not edit: change the inventories, compliance/curated-components.json or the policy, then regenerate.',
    totals, components };
  const approved = { schema: 1, profile: policy.profile, asOf, note: 'Components whose twelve rights are established for the exact digest. Generated; never edited by hand.',
    artifacts: components.filter(c => c.status === 'ALLOWED').map(c => ({ id: c.id, digest: c.digest, contexts: c.contexts })) };
  const blocked = { schema: 1, profile: policy.profile, asOf, note: 'Every component that is not ALLOWED, with the reasons. Generated; an exception cannot be added by hand.',
    artifacts: components.filter(c => c.status !== 'ALLOWED').map(c => ({ id: c.id, status: c.status, digest: c.digest, contexts: c.contexts, reasons: c.reasons })) };
  return { registry, approved, blocked, found, policy };
}

// CycloneDX 1.6 and SPDX 2.3 views of the registry (inventory with licence and decision).
export function sboms(registry) {
  const purl = c => c.ecosystem === 'npm' ? `pkg:npm/${c.name.replace('@', '%40')}@${c.version}` : c.ecosystem === 'cargo' ? `pkg:cargo/${c.name}@${c.version}`
    : c.ecosystem === 'pypi' ? `pkg:pypi/${c.name}@${c.version}` : c.ecosystem === 'debian' ? `pkg:deb/debian/${c.name}@${encodeURIComponent(c.version)}?distro=trixie` : c.category === 'workspace-image' && c.image ? `pkg:oci/${c.image.split('/').pop().split('@')[0]}@${c.digest?.replace(':', '%3A')}` : undefined;
  const cdx = { bomFormat: 'CycloneDX', specVersion: '1.6', version: 1, serialNumber: `urn:uuid:${uuidFrom(registry)}`,
    metadata: { timestamp: `${registry.asOf}T00:00:00Z`, component: { type: 'application', name: 'GPUbnb', 'bom-ref': 'gpubnb' }, properties: [{ name: 'gpubnb:profile', value: registry.profile }] },
    components: registry.components.map(c => ({ type: c.category === 'package' ? 'library' : c.category.includes('firmware') ? 'firmware' : c.category.includes('image') ? 'container' : c.category === 'external-service' ? 'data' : 'application',
      'bom-ref': c.id, name: c.name, ...(c.version ? { version: String(c.version) } : {}), ...(purl(c) ? { purl: purl(c) } : {}),
      ...(c.digest ? { hashes: [{ alg: 'SHA-256', content: c.digest.replace('sha256:', '') }] } : {}),
      ...(c.spdx ? { licenses: [classifyExpressionForCdx(c.spdx)] } : {}),
      properties: [{ name: 'gpubnb:status', value: c.status }, ...c.reasons.map(r => ({ name: 'gpubnb:reason', value: r })), ...c.contexts.map(x => ({ name: 'gpubnb:context', value: x }))] })) };
  const spdx = { spdxVersion: 'SPDX-2.3', dataLicense: 'CC0-1.0', SPDXID: 'SPDXRef-DOCUMENT', name: 'gpubnb-zero-royalty-registry',
    documentNamespace: `https://github.com/khemisset18/gpubnb/compliance/license-registry/${uuidFrom(registry)}`,
    creationInfo: { created: `${registry.asOf}T00:00:00Z`, creators: ['Tool: scripts/zero-royalty.mjs'] },
    packages: registry.components.map((c, i) => ({ SPDXID: `SPDXRef-C${i}`, name: c.name, versionInfo: c.version ? String(c.version) : 'NOASSERTION',
      downloadLocation: c.sourceUrl ?? 'NOASSERTION', filesAnalyzed: false, licenseConcluded: 'NOASSERTION',
      licenseDeclared: c.spdx && /^[A-Za-z0-9.+\-() ]+$/.test(c.spdx) && c.licenseClass !== 'unknown' ? c.spdx.replace(/\s*\/\s*/g, ' OR ') : 'NOASSERTION',
      copyrightText: 'NOASSERTION', ...(c.digest ? { checksums: [{ algorithm: 'SHA256', checksumValue: c.digest.replace('sha256:', '') }] } : {}),
      comment: `GPUbnb ${registry.profile}: ${c.status}${c.reasons.length ? ` (${c.reasons.join(', ')})` : ''}` })) };
  return { cdx, spdx };
}
function classifyExpressionForCdx(spdx) {
  if (spdx.startsWith('LicenseRef-') && !/\s/.test(spdx)) return { license: { name: spdx } };
  return /^[A-Za-z0-9.+\-]+$/.test(spdx) ? { license: { id: spdx } } : { expression: spdx.replace(/\s*\/\s*/g, ' OR ') };
}
function uuidFrom(registry) { const h = sha256(JSON.stringify(registry.components.map(c => [c.id, c.digest, c.status]))); return `${h.slice(0, 8)}-${h.slice(8, 12)}-5${h.slice(13, 16)}-8${h.slice(17, 20)}-${h.slice(20, 32)}`; }

const OUTPUTS = registryParts => ({
  'compliance/license-registry.json': registryParts.registry,
  'compliance/approved-artifacts.json': registryParts.approved,
  'compliance/blocked-artifacts.json': registryParts.blocked,
  'compliance/sbom/gpubnb-registry.cdx.json': sboms(registryParts.registry).cdx,
  'compliance/sbom/gpubnb-registry.spdx.json': sboms(registryParts.registry).spdx,
});
const serialise = (path, value) => (path === 'compliance/license-registry.json'
  ? `{\n${Object.entries(value).map(([k, v]) => k === 'components' ? ` "components": [\n${v.map(c => `  ${JSON.stringify(c)}`).join(',\n')}\n ]` : ` ${JSON.stringify(k)}: ${JSON.stringify(v)}`).join(',\n')}\n}\n`
  : `${JSON.stringify(value, null, 1)}\n`);

// ---------------------------------------------------------------------------------------
// Checks run in CI.
// ---------------------------------------------------------------------------------------
export function check(root = ROOT, options = {}) {
  const problems = [];
  const sources = readJson(root, 'compliance/evidence/sources.json');
  for (const s of sources.sources) {
    const path = join(root, s.file);
    if (!existsSync(path)) problems.push(`evidence file missing: ${s.file}`);
    else if (sha256(readFileSync(path)) !== s.sha256 || !s.file.endsWith(`${s.sha256}.txt`)) problems.push(`evidence altered: ${s.file}`);
  }
  // Inventories must describe the lockfiles as they are now.
  const npm = readJson(root, 'config/license-guard/npm-inventory.json');
  for (const lock of npm.locks) if (sha256(readFileSync(join(root, lock.path))) !== lock.sha256) problems.push(`DIGEST_CHANGED: ${lock.path} differs from the npm inventory`);
  for (const file of readdirSync(join(root, 'compliance/inventory')).filter(f => f.endsWith('.json'))) {
    const inv = readJson(root, `compliance/inventory/${file}`);
    if (inv.lock && sha256(readFileSync(join(root, inv.lock))) !== inv.lockSha256) problems.push(`DIGEST_CHANGED: ${inv.lock} differs from compliance/inventory/${file}`);
    for (const input of inv.inputs ?? []) if (sha256(readFileSync(join(root, input.path))) !== input.sha256) problems.push(`DIGEST_CHANGED: ${input.path} differs from compliance/inventory/${file}`);
  }
  const osPath = join(root, 'compliance/os/gpubnb-os-open.packages.json');
  if (existsSync(osPath)) {
    const os = JSON.parse(readFileSync(osPath, 'utf8'));
    if (!/^[a-f0-9]{40}$/.test(os.provenance?.commit ?? '') || !Number.isInteger(os.provenance?.run)) problems.push('compliance/os/gpubnb-os-open.packages.json has no CI provenance (regenerate it from a CI build)');
  }
  const built = buildRegistry(root, options);
  const ids = new Set(built.registry.components.map(c => c.id));
  const curated = built.registry.components.filter(c => c.ecosystem === 'curated');
  // Every base image and runtime image the repository uses must have a curated entry
  // with the same digest (or, for a tag, an entry that records the tag).
  for (const base of built.found.baseImages) {
    const [ref, digest] = base.ref.split('@');
    // A digest-pinned reference is matched by its digest first, so that a pinned use of an
    // image also referenced by tag elsewhere is checked against its own entry.
    const match = (digest && curated.find(c => c.digest === digest && ['base-image', 'workspace-image'].includes(c.category)))
      || curated.find(c => c.id === `base-image:${ref}`);
    if (!match) problems.push(`NOT_IN_REGISTRY: base image ${base.ref} (${base.path})`);
    else if (digest && match.digest !== digest) problems.push(`DIGEST_CHANGED: base image ${base.ref} (${base.path})`);
  }
  for (const img of built.found.runtimeImages) {
    const entry = curated.find(c => c.id === `workspace-image:${img.workspace}`);
    if (!entry) problems.push(`NOT_IN_REGISTRY: runtime image for ${img.workspace}`);
    else if (`${entry.image}@${entry.digest}` !== img.ref) problems.push(`DIGEST_CHANGED: runtime image for ${img.workspace} is ${img.ref}, registry has ${entry.image}@${entry.digest}`);
  }
  // The committed outputs must be exactly what the inputs produce: no hand edits.
  for (const [path, value] of Object.entries(OUTPUTS(built))) {
    const full = join(root, path);
    if (!existsSync(full) || readFileSync(full, 'utf8') !== serialise(path, value)) problems.push(`stale or edited: ${path} (run node scripts/zero-royalty.mjs write)`);
  }
  // The admission registry may only offer combinations of ALLOWED components.
  const admissionPath = join(root, 'apps/api/admission/registry.json');
  const registryDigest = existsSync(join(root, 'compliance/license-registry.json')) ? sha256(readFileSync(join(root, 'compliance/license-registry.json'))) : null;
  const admission = JSON.parse(readFileSync(admissionPath, 'utf8'));
  for (const combo of admission.offer?.combinations ?? []) {
    const fwProfile = combo.profile ?? 'OPEN_ZERO_ROYALTY';
    if (fwProfile !== 'OPEN_ZERO_ROYALTY' && !built.policy.firmwareProfiles?.[fwProfile]) problems.push(`admission combination ${combo.id} names unknown profile ${fwProfile}`);
    for (const part of [...combo.firmware, combo.system, ...combo.models, ...combo.codecs]) {
      const entry = built.registry.components.find(c => c.id === part.component);
      // Only firmware may rely on a firmware profile; everything else stays strict.
      const status = combo.firmware.includes(part) && fwProfile !== 'OPEN_ZERO_ROYALTY' ? entry?.profiles?.[fwProfile]?.status ?? entry?.status : entry?.status;
      if (!entry) problems.push(`NOT_IN_REGISTRY: ${part.component} (admission combination ${combo.id})`);
      else if (status !== 'ALLOWED') problems.push(`admission combination ${combo.id} offers ${part.component}, which is ${status}${fwProfile !== 'OPEN_ZERO_ROYALTY' ? ` under ${fwProfile}` : ''}`);
      else if (entry.digest !== part.digest) problems.push(`DIGEST_CHANGED: ${part.component} in admission combination ${combo.id}`);
      if (part.rights.registrySha256 !== registryDigest) problems.push(`admission combination ${combo.id} cites another license-registry.json`);
    }
  }
  return { problems, totals: built.registry.totals, ids };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const command = process.argv[2];
  if (command === 'write') {
    const built = buildRegistry(ROOT);
    for (const [path, value] of Object.entries(OUTPUTS(built))) writeFileSync(join(ROOT, path), serialise(path, value));
    process.stdout.write(`${JSON.stringify(built.registry.totals)}\n`);
  } else if (command === 'check') {
    const { problems, totals } = check(ROOT);
    process.stdout.write(`registry totals: ${JSON.stringify(totals)}\n`);
    for (const p of problems) process.stdout.write(`::error::${p}\n`);
    if (problems.length) process.exit(1);
    process.stdout.write('Zero Royalty registry: consistent with the repository; blocked components are listed in compliance/blocked-artifacts.json.\n');
  } else {
    process.stderr.write('Usage: zero-royalty.mjs write|check\n');
    process.exit(2);
  }
}
