#!/usr/bin/env node
// Global qualification matrix (owner's mission of 16 December 2026).
//   node scripts/global-matrix.mjs check   validate compliance/global-matrix.json and the rendered table
//   node scripts/global-matrix.mjs write   re-render docs/compliance/GLOBAL_QUALIFICATION_MATRIX.md
// Rules enforced: allowed statuses only; every entry beyond NON COMMENCÉ cites evidence that exists
// in the repository (or a CI run id); nothing is VALIDÉ, AUDITÉ or PRÊT without physical/audit/legal
// evidence kinds; the decision stays NO-GO while any entry is below PRÊT POUR LA PRODUCTION.
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';
import { listPairProtocols } from '../asset-exchange/core/src/pair-protocols.mjs';

const repo = resolve(fileURLToPath(new URL('..', import.meta.url)));
const matrixPath = resolve(repo, 'compliance/global-matrix.json');
const docPath = resolve(repo, 'docs/compliance/GLOBAL_QUALIFICATION_MATRIX.md');
const STATUSES = ['NON COMMENCÉ', 'EN DÉVELOPPEMENT', 'IMPLÉMENTÉ', 'TESTÉ EN LABORATOIRE',
  'VALIDÉ EN CONDITIONS RÉELLES', 'AUDITÉ', 'PRÊT POUR LA PRODUCTION'];
const REQUIRED_KIND = { 'VALIDÉ EN CONDITIONS RÉELLES': 'physical', 'AUDITÉ': 'audit', 'PRÊT POUR LA PRODUCTION': 'legal' };
const FIELDS = ['domain', 'id', 'name', 'status', 'initialState', 'recovered', 'changes', 'tests', 'results', 'evidence', 'licences', 'blockers'];

// The matrix entry that covers each of the 36 pairs of the exchange registry.
const TICKERS = { bitcoin: 'btc', litecoin: 'ltc', dogecoin: 'doge', zcash: 'zec', monero: 'xmr', 'bitcoin-cash': 'bch', pearl: 'prl', ethereum: 'eth', solana: 'sol' };
const REGISTRY_RANKS = { BLOCKED: [0, 1], RESEARCH: [0, 1], IMPLEMENTED: [2, 2], LAB_TESTED: [3, 3], INTERNAL_QUALIFIED: [3, 3], AUDITED: [5, 5], COMMERCIAL: [6, 6] };

function pairItem(items, pair) {
  const [a, b] = [TICKERS[pair.a], TICKERS[pair.b]];
  const exact = items.find((i) => i.id === `pair-${a}-${b}` || i.id === `pair-${b}-${a}`);
  if (exact || [a, b].includes('xmr')) return exact;
  const account = ['eth', 'sol'].find((t) => [a, b].includes(t)); // ETH/SOL is in the ETH entry
  if (account) return items.find((i) => i.id === `pair-${account}`);
  return items.find((i) => i.id === ([a, b].includes('prl') ? 'pair-prl' : [a, b].includes('bch') ? 'pair-bch' : null));
}

// The code decides what is offered from the registry, people read the matrix: they must agree.
export function comparePairs(matrix, pairs = listPairProtocols()) {
  const errors = [];
  for (const pair of pairs) {
    const name = `${pair.a}/${pair.b}`;
    const item = pairItem(matrix.items.filter((i) => i.domain === 'exchange'), pair);
    if (!item) { errors.push(`${name}: no matrix entry`); continue; }
    const [low, high] = REGISTRY_RANKS[pair.status];
    const rank = STATUSES.indexOf(item.status);
    if (rank < low || rank > high) errors.push(`${name}: registry ${pair.status}, matrix ${item.status}`);
    if (pair.hold && !item.blockers.some((b) => b.startsWith('SUSPENDUE'))) errors.push(`${name}: held in the registry, not in the matrix`);
  }
  return errors;
}

export function validate(matrix, exists = (p) => existsSync(resolve(repo, p))) {
  const errors = [];
  if (matrix.schema !== 1) errors.push('schema must be 1');
  if (JSON.stringify(matrix.statuses) !== JSON.stringify(STATUSES)) errors.push('status list differs from the mission');
  const ids = new Set();
  for (const item of matrix.items ?? []) {
    const key = `${item.domain}/${item.id}`;
    for (const f of FIELDS) if (!(f in item)) errors.push(`${key}: missing ${f}`);
    if (ids.has(key)) errors.push(`${key}: duplicate`);
    ids.add(key);
    const rank = STATUSES.indexOf(item.status);
    if (rank < 0) { errors.push(`${key}: unknown status ${item.status}`); continue; }
    if (rank >= 2 && !(item.evidence ?? []).length) errors.push(`${key}: ${item.status} without evidence`);
    for (const ev of item.evidence ?? []) {
      if (['test', 'doc'].includes(ev.kind) && !exists(ev.ref)) errors.push(`${key}: evidence not found ${ev.ref}`);
      if (ev.kind === 'ci-run' && !/^\d{8,}$/.test(ev.ref)) errors.push(`${key}: bad CI run id ${ev.ref}`);
    }
    for (const [status, kind] of Object.entries(REQUIRED_KIND)) {
      if (rank >= STATUSES.indexOf(status) && !(item.evidence ?? []).some((e) => e.kind === kind)) {
        errors.push(`${key}: ${item.status} requires ${kind} evidence`);
      }
    }
    if (rank < STATUSES.length - 1 && !(item.blockers ?? []).length && rank < 3) {
      errors.push(`${key}: below lab-tested without a stated blocker`);
    }
  }
  const allReady = (matrix.items ?? []).length > 0 && matrix.items.every((i) => i.status === STATUSES.at(-1));
  if (matrix.decision !== 'NO-GO' && !allReady) errors.push('decision must stay NO-GO while an entry is not production-ready');
  return errors;
}

const cell = (v) => String(Array.isArray(v) ? v.join(' ; ') : v ?? '').replaceAll('|', '\\|').replaceAll('\n', ' ');
const evCell = (evs) => evs.map((e) => e.kind === 'ci-run' ? `run ${e.ref}` : `\`${e.ref}\``).join(', ');

export function render(matrix) {
  const lines = ['# Matrice globale de qualification GPUbnb', '',
    `Mise à jour : ${matrix.updated}. **Décision : ${matrix.decision}.** Fichier généré depuis \`compliance/global-matrix.json\` par \`node scripts/global-matrix.mjs write\` ; la CI (\`license-guard\`, job \`zero-royalty\`) refuse un fichier modifié à la main, un statut hors échelle, une preuve absente du dépôt et tout statut « VALIDÉ », « AUDITÉ » ou « PRÊT » sans preuve physique, d'audit ou juridique.`,
    '', 'Échelle : ' + STATUSES.join(' → ') + '.', '', '## Synthèse', '', '| Domaine | ' + STATUSES.join(' | ') + ' |', '|---|' + STATUSES.map(() => '---').join('|') + '|'];
  const domains = [...new Set(matrix.items.map((i) => i.domain))];
  for (const d of domains) lines.push(`| ${d} | ` + STATUSES.map((s) => matrix.items.filter((i) => i.domain === d && i.status === s).length || '').join(' | ') + ' |');
  for (const d of domains) {
    lines.push('', `## ${d}`, '', '| Fonctionnalité | Statut | État initial | Travaux récupérés | Modifications | Tests | Résultats | Preuves | Licences | Blocages restants |', '|---|---|---|---|---|---|---|---|---|---|');
    for (const i of matrix.items.filter((x) => x.domain === d)) {
      lines.push(`| ${cell(i.name)} | **${i.status}** | ${cell(i.initialState)} | ${cell(i.recovered)} | ${cell(i.changes)} | ${cell(i.tests)} | ${cell(i.results)} | ${evCell(i.evidence)} | ${cell(i.licences)} | ${cell(i.blockers)} |`);
    }
  }
  return lines.join('\n') + '\n';
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const matrix = JSON.parse(readFileSync(matrixPath, 'utf8'));
  const errors = [...validate(matrix), ...comparePairs(matrix)];
  for (const e of errors) console.error(`::error::global matrix: ${e}`);
  if (errors.length) process.exit(1);
  const text = render(matrix);
  if (process.argv[2] === 'write') writeFileSync(docPath, text);
  else if (!existsSync(docPath) || readFileSync(docPath, 'utf8') !== text) {
    console.error('::error::docs/compliance/GLOBAL_QUALIFICATION_MATRIX.md is stale (run node scripts/global-matrix.mjs write)');
    process.exit(1);
  }
  console.log(`global matrix: ${matrix.items.length} entries valid, decision ${matrix.decision}`);
}
