#!/usr/bin/env node
// Legal admission matrix by business model (docs/compliance/MARKETPLACE_LEGAL_VIABILITY.md).
//
//   node scripts/marketplace-matrix.mjs check
//
// Fails when a row cites evidence that is not stored under compliance/evidence/, when a status
// is not CANDIDATE, UNCERTAIN or DENIED (a row can never claim QUALIFIED), when a model or a row
// is missing or duplicated, or when a row has no reason. CANDIDATE is not a qualification: the
// admission registry still requires hardware tests and ALLOWED components with exact digests.
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('../', import.meta.url));
export const STATUSES = ['CANDIDATE', 'UNCERTAIN', 'DENIED'];
export const MODELS = ['physical-hardware', 'remote-machine', 'compute-sale', 'task-execution'];

export function validate(matrix, evidenceFiles) {
  const problems = [];
  if (matrix.schema !== 1) problems.push('schema must be 1');
  if (JSON.stringify(matrix.statuses) !== JSON.stringify(STATUSES)) problems.push(`statuses must be ${STATUSES.join(', ')}`);
  for (const m of [...MODELS, 'decentralised-matching']) if (!matrix.models?.[m]) problems.push(`model ${m} is not described`);
  const ids = new Set();
  const stacks = new Map();
  for (const row of matrix.rows ?? []) {
    const where = row.id ?? '(row without id)';
    if (ids.has(row.id)) problems.push(`${where}: duplicated`);
    ids.add(row.id);
    if (!MODELS.includes(row.model)) problems.push(`${where}: unknown model ${row.model}`);
    if (!STATUSES.includes(row.status)) problems.push(`${where}: status ${row.status} is not allowed`);
    if (!row.reason?.trim()) problems.push(`${where}: no reason`);
    if (!row.license?.trim()) problems.push(`${where}: no licence`);
    if (!row.jurisdictions?.length) problems.push(`${where}: no jurisdiction`);
    if (!row.evidence?.length) problems.push(`${where}: no evidence`);
    for (const prefix of row.evidence ?? []) {
      const hits = evidenceFiles.filter(f => /^[a-f0-9]{12}$/.test(prefix) && f.startsWith(prefix));
      if (hits.length !== 1) problems.push(`${where}: evidence ${prefix} is not exactly one file of compliance/evidence/`);
    }
    const stack = row.id?.split('/').slice(1).join('/');
    if (!stacks.has(stack)) stacks.set(stack, new Set());
    stacks.get(stack).add(row.model);
  }
  for (const [stack, models] of stacks) for (const m of MODELS) if (!models.has(m)) problems.push(`${stack}: no row for model ${m}`);
  return problems;
}

export function check(root = ROOT) {
  const matrix = JSON.parse(readFileSync(join(root, 'compliance/marketplace/admission-matrix.json'), 'utf8'));
  return validate(matrix, readdirSync(join(root, 'compliance/evidence')).filter(f => f.endsWith('.txt')));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  if (process.argv[2] !== 'check') { process.stderr.write('usage: node scripts/marketplace-matrix.mjs check\n'); process.exit(2); }
  const problems = check();
  if (problems.length) { process.stderr.write(`${problems.join('\n')}\n`); process.exit(1); }
  process.stdout.write('Marketplace admission matrix: consistent; no row is qualified.\n');
}
