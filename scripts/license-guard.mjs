#!/usr/bin/env node
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { inventoryLock, npmLockPaths } from './open-runtime-inventory.mjs';

const digest = value => createHash('sha256').update(value).digest('hex');
const sha256 = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const https = value => typeof value === 'string' && URL.canParse(value) && new URL(value).protocol === 'https:'
  && !new URL(value).username && !new URL(value).password;
const packageIdentity = entry => JSON.stringify([entry.name, entry.version, entry.source, entry.integrity, entry.declaredLicense]);
const baselineIdentity = (lock, entry) => JSON.stringify([lock.path, entry.path, entry.devOnly, packageIdentity(entry)]);

export function auditNpmLocks({ locks, baseline = [], policy, readEvidence }) {
  if (policy.schema !== 1 || policy.profile !== 'open' || !policy.licenseRequirements || !Array.isArray(policy.reviews)) {
    throw new Error('Unsupported npm Open policy');
  }
  if (!locks.length || locks.some(lock => !lock.packages.length)) throw new Error('Empty npm inventory');
  const reviews = new Map();
  for (const review of policy.reviews) {
    const identity = packageIdentity(review);
    if (reviews.has(identity)) throw new Error('Duplicate npm review');
    reviews.set(identity, review);
  }
  const prior = new Set(baseline.flatMap(lock => lock.packages.map(entry => baselineIdentity(lock, entry))));
  const findings = [];
  const notices = new Map();
  let inheritedEntries = 0;
  for (const lock of locks) {
    for (const entry of lock.packages) {
      if (prior.has(baselineIdentity(lock, entry))) {
        inheritedEntries += 1;
        continue;
      }
      const review = reviews.get(packageIdentity(entry));
      const reasons = [];
      if (!entry.name || !entry.version || !https(entry.source) || !/^sha(256|384|512)-[A-Za-z0-9+/]+=*$/.test(entry.integrity ?? '')) {
        reasons.push('unverifiable-package-provenance');
      }
      if (!review) reasons.push(entry.declaredLicense ? 'package-review-required' : 'license-unknown');
      if (review) {
        const requires = Object.hasOwn(policy.licenseRequirements, review.license) && policy.licenseRequirements[review.license];
        if (!Array.isArray(requires)) reasons.push('license-not-approved-for-open');
        if (entry.declaredLicense && review.license !== entry.declaredLicense) reasons.push('license-conflicts-with-lock');
        if (review.commercialUse !== true || review.hosting !== true || review.redistribution !== true || review.mandatoryRoyalties !== false) {
          reasons.push('rights-incomplete-or-restricted');
        }
        if (!https(review.upstreamEvidence)) reasons.push('upstream-evidence-required');
        for (const obligation of ['notice', ...(Array.isArray(requires) ? requires : [])]) {
          const hash = Object.hasOwn(review.evidence ?? {}, obligation) && review.evidence[obligation];
          const content = sha256(hash) ? readEvidence(hash) : null;
          if (!content?.length || digest(content) !== hash || !content.toString('utf8').trim()) {
            reasons.push(`invalid-evidence:${obligation}`);
          } else if (obligation === 'notice') {
            notices.set(hash, content.toString('utf8').trimEnd());
          }
        }
      }
      if (reasons.length) findings.push({ lock: lock.path, ...entry, reasons });
    }
  }
  return {
    passed: findings.length === 0,
    inheritedEntries,
    findings,
    notices: findings.length === 0 ? [...notices.values()] : [],
  };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [mode, output, base, extra] = process.argv.slice(2);
  if (!output || extra || !(
    (mode === 'release' && !base) || (mode === 'changes' && /^[a-f0-9]{40}$/.test(base ?? ''))
  )) throw new Error('Usage: license-guard.mjs release OUTPUT | changes OUTPUT BASE_SHA');
  const root = fileURLToPath(new URL('../', import.meta.url));
  const policyPath = join(root, 'config', 'license-guard');
  const policyBytes = readFileSync(join(policyPath, 'npm-open-policy.json'));
  const locks = npmLockPaths.map(path => inventoryLock(readFileSync(join(root, path)), path));
  const baseline = mode === 'changes' ? npmLockPaths.map(path => {
    const bytes = execFileSync('git', ['show', `${base}:${path}`], { cwd: root });
    return inventoryLock(bytes, path);
  }) : [];
  const result = auditNpmLocks({
    locks, baseline, policy: JSON.parse(policyBytes),
    readEvidence: hash => {
      try {
        return readFileSync(join(policyPath, 'evidence', `${hash}.txt`));
      } catch (error) {
        if (error.code === 'ENOENT') return null;
        throw error;
      }
    },
  });
  const { notices, ...report } = result;
  mkdirSync(output);
  writeFileSync(join(output, 'npm-license-report.json'), JSON.stringify({
    schema: 1, profile: 'open', scope: 'npm-lockfiles', mode, baseline: base ?? null,
    policySha256: digest(policyBytes), locks: locks.map(({ path, sha256 }) => ({ path, sha256 })), ...report,
  }, null, 2) + '\n');
  if (mode === 'release' && result.passed) {
    writeFileSync(join(output, 'THIRD-PARTY-NOTICES.txt'), notices.join('\n\n') + '\n');
  }
  console.log(`npm Open license guard (${mode}): ${result.findings.length} blocked entries; ${result.inheritedEntries} inherited`);
  process.exitCode = result.passed ? 0 : 1;
}
