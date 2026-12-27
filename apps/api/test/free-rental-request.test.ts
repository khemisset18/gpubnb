import assert from 'node:assert/strict';
import test from 'node:test';
import {createFreeRentalRequest, decideFreeRentalRequest, FreeRentalRequestError} from '../src/free-rental-request.js';

const nowMs = 1_800_000_000_000;
const listing = {id: 'listing', ownerId: 'owner', active: true, freeRentalEnabled: true};
const input = {listing, renterId: 'renter', durationMinutes: 30, nowMs, startsAtMs: nowMs + 120_000, expiresAtMs: nowMs + 60_000};
const pending = createFreeRentalRequest(input);
const decision = {request: pending, listing, actorId: 'owner', decision: 'ACCEPT' as const, nowMs: nowMs + 30_000};
function rejects(call: () => unknown, code: string) {
  assert.throws(call, error => error instanceof FreeRentalRequestError && error.code === code);
}

test('5, 30 and 1600 minutes inclusive, precisely 0 lamports', () => {
  for (const durationMinutes of [5, 30, 1600]) {
    const row = createFreeRentalRequest({...input, durationMinutes});
    assert.equal(row.status, 'PENDING');
    assert.equal(row.endsAtMs - row.startsAtMs, durationMinutes * 60_000);
    assert.equal(row.quotedLamports, 0n);
  }
});
test('duration rejects fractions, NaN, infinity and both outer bounds', () => {
  for (const durationMinutes of [0, 4, 5.5, 1601, NaN, Infinity]) {
    rejects(() => createFreeRentalRequest({...input, durationMinutes}), 'invalid_duration');
  }
});
test('requires a separate renter and an enabled, active listing', () => {
  rejects(() => createFreeRentalRequest({...input, renterId: listing.ownerId}), 'self_rental');
  rejects(() => createFreeRentalRequest({...input, renterId: ''}), 'invalid_identity');
  rejects(() => createFreeRentalRequest({...input, listing: {...listing, freeRentalEnabled: false}}), 'free_rental_disabled');
  rejects(() => createFreeRentalRequest({...input, listing: {...listing, active: false}}), 'free_rental_disabled');
});
test('rejects invalid epochs, overflow, and expiry after start or at creation', () => {
  for (const override of [{startsAtMs: NaN}, {startsAtMs: 8_640_000_000_000_000},
    {startsAtMs: nowMs - 1}, {expiresAtMs: nowMs}, {expiresAtMs: input.startsAtMs + 1}]) {
    rejects(() => createFreeRentalRequest({...input, ...override}), 'invalid_time');
  }
});
test('only the current, originally recorded owner may decide on the matching listing', () => {
  rejects(() => decideFreeRentalRequest({...decision, actorId: 'renter'}), 'owner_required');
  rejects(() => decideFreeRentalRequest({...decision, actorId: 'third-party'}), 'owner_required');
  rejects(() => decideFreeRentalRequest({...decision, listing: {...listing, ownerId: 'third-party'}}), 'owner_required');
  rejects(() => decideFreeRentalRequest({...decision, listing: {...listing, id: 'other'}}), 'listing_changed');
});
test('accepts once before expiry at zero cost and cannot re-decide terminal state', () => {
  const accepted = decideFreeRentalRequest(decision);
  assert.equal(accepted.status, 'ACCEPTED');
  assert.equal(accepted.quotedLamports, 0n);
  assert.equal(accepted.decidedBy, listing.ownerId);
  assert.equal(accepted.startsAtMs, pending.startsAtMs);
  rejects(() => decideFreeRentalRequest({...decision, request: accepted}), 'request_not_pending');
  rejects(() => decideFreeRentalRequest({...decision, nowMs: pending.expiresAtMs}), 'request_expired');
  rejects(() => decideFreeRentalRequest({...decision, nowMs: nowMs - 1}), 'invalid_time');
});
test('withdrawn opt-in prevents acceptance while allowing refusal', () => {
  const disabled = {...listing, freeRentalEnabled: false};
  rejects(() => decideFreeRentalRequest({...decision, listing: disabled}), 'free_rental_disabled');
  const refused = decideFreeRentalRequest({...decision, decision: 'REFUSE', listing: disabled, nowMs: pending.expiresAtMs});
  assert.equal(refused.status, 'REFUSED');
  assert.equal(refused.quotedLamports, 0n);
  rejects(() => decideFreeRentalRequest({...decision, request: refused}), 'request_not_pending');
});
