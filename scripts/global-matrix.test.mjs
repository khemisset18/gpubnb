import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { comparePairs, validate } from './global-matrix.mjs';

const matrix = JSON.parse(readFileSync(new URL('../compliance/global-matrix.json', import.meta.url), 'utf8'));
const clone = () => structuredClone(matrix);

test('the committed matrix is valid and NO-GO', () => {
  assert.deepEqual(validate(matrix), []);
  assert.equal(matrix.decision, 'NO-GO');
});

test('the matrix and the exchange registry agree on the 36 pairs', () => {
  assert.deepEqual(comparePairs(matrix), []);
  const wrong = clone();
  wrong.items.find((i) => i.id === 'pair-xmr-doge').status = 'TESTÉ EN LABORATOIRE';
  wrong.items.find((i) => i.id === 'pair-bch-xmr').blockers = [];
  wrong.items = wrong.items.filter((i) => i.id !== 'pair-ltc-btc');
  assert.equal(comparePairs(wrong).length, 3);
});

test('covers the 29 Workspaces individually (13 rental + 16 AgentOS)', () => {
  assert.equal(matrix.items.filter((i) => i.domain === 'workspace-agentos').length, 16);
  assert.ok(matrix.items.filter((i) => i.domain === 'workspace-location').length >= 13);
});

test('refuses a real-conditions, audited or production status without matching evidence', () => {
  for (const status of ['VALIDÉ EN CONDITIONS RÉELLES', 'AUDITÉ', 'PRÊT POUR LA PRODUCTION']) {
    const m = clone();
    m.items[0].status = status;
    assert.ok(validate(m).some((e) => e.includes('requires')), status);
  }
});

test('refuses missing evidence files, unknown statuses and a premature GO', () => {
  const m = clone();
  m.items[0].evidence = [{ kind: 'test', ref: 'does/not/exist.test.ts' }];
  m.items[1].status = 'TERMINÉ';
  m.decision = 'GO';
  const errors = validate(m);
  assert.ok(errors.some((e) => e.includes('evidence not found')));
  assert.ok(errors.some((e) => e.includes('unknown status')));
  assert.ok(errors.some((e) => e.includes('NO-GO')));
});
