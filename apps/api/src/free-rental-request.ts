export const FREE_RENTAL_MIN_MINUTES = 5;
export const FREE_RENTAL_MAX_MINUTES = 1_600;
const MINUTE_MS = 60_000;
const LAST_EPOCH_MS = 8_640_000_000_000_000;

type ErrorCode = 'invalid_identity' | 'self_rental' | 'free_rental_disabled' |
  'invalid_duration' | 'invalid_time' | 'request_not_pending' |
  'request_expired' | 'owner_required' | 'listing_changed' | 'invalid_decision';

export class FreeRentalRequestError extends Error {
  constructor(public readonly code: ErrorCode) {
    super(code);
    this.name = 'FreeRentalRequestError';
  }
}

// Supply a current database snapshot, not fields provided by the caller.
export interface FreeRentalListing {
  readonly id: string;
  readonly ownerId: string;
  readonly freeRentalEnabled: boolean;
  readonly active: boolean;
}

interface FreeRentalRequestBase {
  readonly listingId: string;
  readonly ownerId: string;
  readonly renterId: string;
  readonly requestedAtMs: number;
  readonly startsAtMs: number;
  readonly endsAtMs: number;
  readonly expiresAtMs: number;
  readonly durationMinutes: number;
  readonly quotedLamports: 0n;
}
export interface PendingFreeRentalRequest extends FreeRentalRequestBase {
  readonly status: 'PENDING';
}
export interface DecidedFreeRentalRequest extends FreeRentalRequestBase {
  readonly status: 'ACCEPTED' | 'REFUSED';
  readonly decidedAtMs: number;
  readonly decidedBy: string;
}
export type FreeRentalRequest = PendingFreeRentalRequest | DecidedFreeRentalRequest;

function validId(id: string): boolean {
  return typeof id === 'string' && id.length > 0 && id.length <= 256 && id.trim() === id;
}

function validTime(value: number): boolean {
  return Number.isSafeInteger(value) && value >= 0 && value <= LAST_EPOCH_MS;
}

export function createFreeRentalRequest(input: {
  listing: FreeRentalListing;
  renterId: string;
  durationMinutes: number;
  startsAtMs: number;
  expiresAtMs: number;
  nowMs: number;
}): PendingFreeRentalRequest {
  const {listing, renterId, durationMinutes, nowMs, startsAtMs, expiresAtMs} = input;
  if (![listing.id, listing.ownerId, renterId].every(validId)) throw new FreeRentalRequestError('invalid_identity');
  if (listing.ownerId === renterId) throw new FreeRentalRequestError('self_rental');
  if (listing.freeRentalEnabled !== true || listing.active !== true) throw new FreeRentalRequestError('free_rental_disabled');
  if (!Number.isInteger(durationMinutes) || durationMinutes < FREE_RENTAL_MIN_MINUTES || durationMinutes > FREE_RENTAL_MAX_MINUTES) {
    throw new FreeRentalRequestError('invalid_duration');
  }
  const endsAtMs = startsAtMs + durationMinutes * MINUTE_MS;
  if (![nowMs, startsAtMs, endsAtMs, expiresAtMs].every(validTime) || expiresAtMs <= nowMs || expiresAtMs > startsAtMs) {
    throw new FreeRentalRequestError('invalid_time');
  }
  return {status: 'PENDING', listingId: listing.id, ownerId: listing.ownerId, renterId,
    requestedAtMs: nowMs, startsAtMs, endsAtMs, expiresAtMs, durationMinutes, quotedLamports: 0n};
}

// Validation only. Load request and listing under transaction, then atomically
// claim PENDING and recheck overlap, qualified capacity, and current opt-in
// before persisting ownership and allocating the exact accelerator.
export function decideFreeRentalRequest(input: {
  request: FreeRentalRequest;
  listing: FreeRentalListing;
  actorId: string;
  decision: 'ACCEPT' | 'REFUSE';
  nowMs: number;
}): DecidedFreeRentalRequest {
  const {request, listing, actorId, decision, nowMs} = input;
  if (actorId !== request.ownerId || actorId !== listing.ownerId || actorId === request.renterId || !validId(actorId)) {
    throw new FreeRentalRequestError('owner_required');
  }
  if (listing.id !== request.listingId) throw new FreeRentalRequestError('listing_changed');
  if (decision !== 'ACCEPT' && decision !== 'REFUSE') throw new FreeRentalRequestError('invalid_decision');
  if (request.status !== 'PENDING') throw new FreeRentalRequestError('request_not_pending');
  if (!validTime(nowMs) || nowMs < request.requestedAtMs) throw new FreeRentalRequestError('invalid_time');
  if (decision === 'ACCEPT') {
    if (nowMs >= request.expiresAtMs) throw new FreeRentalRequestError('request_expired');
    if (listing.freeRentalEnabled !== true || listing.active !== true) throw new FreeRentalRequestError('free_rental_disabled');
  }
  // An owner can refuse even when the offer was disabled or the pending
  // request expired; refusal never books, charges, or claims any capacity.
  return {...request, status: decision === 'ACCEPT' ? 'ACCEPTED' : 'REFUSED',
    quotedLamports: 0n, decidedAtMs: nowMs, decidedBy: actorId};
}
