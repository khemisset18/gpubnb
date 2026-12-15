import assert from 'node:assert/strict';
import test from 'node:test';
import { check, validate } from './marketplace-matrix.mjs';

const ev = ['bc5225a57f49aaaa.txt'];
const row = (o = {}) => ({ id: 'compute-sale/x', model: 'compute-sale', status: 'UNCERTAIN', reason: 'r', license: 'l', jurisdictions: ['FR'], evidence: ['bc5225a57f49'], ...o });
const matrix = rows => ({ schema: 1, statuses: ['CANDIDATE', 'UNCERTAIN', 'DENIED'],
  models: { 'physical-hardware': 1, 'remote-machine': 1, 'compute-sale': 1, 'task-execution': 1, 'decentralised-matching': 1 }, rows });
const full = (o = {}) => ['physical-hardware', 'remote-machine', 'compute-sale', 'task-execution'].map(m => row({ id: `${m}/x`, model: m, ...o }));

test('the committed matrix is consistent', () => assert.deepEqual(check(), []));
test('a complete matrix passes', () => assert.deepEqual(validate(matrix(full()), ev), []));
test('QUALIFIED is never accepted', () => assert.match(validate(matrix(full({ status: 'QUALIFIED' })), ev).join('\n'), /status QUALIFIED/));
test('unknown evidence is refused', () => assert.match(validate(matrix(full({ evidence: ['000000000000'] })), ev).join('\n'), /evidence 000000000000/));
test('a row without evidence or reason is refused', () => {
  const p = validate(matrix(full({ evidence: [], reason: '' })), ev).join('\n');
  assert.match(p, /no evidence/); assert.match(p, /no reason/);
});
test('a stack missing a model is refused', () => assert.match(validate(matrix(full().slice(1)), ev).join('\n'), /no row for model physical-hardware/));
test('duplicated rows are refused', () => assert.match(validate(matrix([...full(), row()]), ev).join('\n'), /duplicated/));
