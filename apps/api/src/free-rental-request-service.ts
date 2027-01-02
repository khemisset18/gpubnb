import {Prisma, type FreeGpuRentalRequest, type PrismaClient} from '@prisma/client';
import {runBookingTransaction} from './booking-transaction-retry.js';
import {
  createFreeRentalRequest, decideFreeRentalRequest,
  FreeRentalRequestError, type PendingFreeRentalRequest,
} from './free-rental-request.js';

type Db = Pick<PrismaClient, '$transaction'>;
export const FREE_RENTAL_SPACES = ['compute', 'developer', 'data', 'ai', 'video', 'audio', 'security-lab', 'gaming', 'cloud-desktop', 'creator', 'mobile', 'cad'] as const;
// Spaces that open in the browser and run the renter's own programs.
export const FREE_EDITOR_SPACES = ['developer', 'data', 'ai', 'video', 'audio', 'security-lab', 'gaming', 'cloud-desktop', 'creator', 'mobile', 'cad'] as const;
// The same image with a screen; only these reach the Internet, through the owner's connection.
export const INTERNET_SPACES: readonly string[] = FREE_EDITOR_SPACES;
export type FreeRentalSpace = typeof FREE_RENTAL_SPACES[number];
const transaction = {isolationLevel: Prisma.TransactionIsolationLevel.Serializable} as const;
const listingSelect = {
  id: true, ownerId: true, status: true, freeRentalEnabled: true, resourceMode: true,
  accelerators: {select: {acceleratorId: true}},
} as const;

export class FreeRentalPersistenceError extends Error {
  constructor(public readonly code: 'listing_unavailable' | 'renter_not_eligible' |
    'request_not_found' | 'free_compute_runtime_not_qualified' |
    'time_slot_unavailable' | 'invalid_free_rental_booking') {
    super(code);
    this.name = 'FreeRentalPersistenceError';
  }
}

function fromListing(listing: Prisma.GpuListingGetPayload<{select: typeof listingSelect}>) {
  return {...listing, active: listing.status === 'ACTIVE'};
}

// actorId/renterId must be taken from the authenticated session by future routes.
export function setFreeRentalOptIn(db: Db, input: {listingId: string; actorId: string; enabled: boolean}) {
  if (typeof input.enabled !== 'boolean') throw new TypeError('enabled must be boolean');
  return runBookingTransaction(db, async tx => {
    const changed = await tx.gpuListing.updateMany({
      where: {id: input.listingId, ownerId: input.actorId, owner: {canHost: true}},
      data: {freeRentalEnabled: input.enabled},
    });
    if (changed.count !== 1) throw new FreeRentalRequestError('owner_required');
    return {listingId: input.listingId, freeRentalEnabled: input.enabled};
  }, transaction);
}

export function persistFreeRentalRequest(db: Db, input: {
  listingId: string; renterId: string; durationMinutes: number;
  startsAtMs: number; expiresAtMs: number; nowMs: number; startsOnAcceptance?: boolean;
  workspaceSlug?: FreeRentalSpace; renterLabel?: string | undefined;
}) {
  return runBookingTransaction(db, async tx => {
    const listing = await tx.gpuListing.findUnique({where: {id: input.listingId}, select: listingSelect});
    if (!listing) throw new FreeRentalPersistenceError('listing_unavailable');
    const renter = await tx.user.findUnique({where: {id: input.renterId}, select: {canRent: true}});
    if (!renter?.canRent) throw new FreeRentalPersistenceError('renter_not_eligible');
    const request = createFreeRentalRequest({...input, listing: fromListing(listing)});
    // Consent requests do not create a booking or hold any capacity.
    return tx.freeGpuRentalRequest.create({data: {
      listingId: request.listingId, ownerId: request.ownerId, renterId: request.renterId,
      durationMinutes: request.durationMinutes, requestedAt: new Date(request.requestedAtMs),
      startsAt: new Date(request.startsAtMs), endsAt: new Date(request.endsAtMs),
      expiresAt: new Date(request.expiresAtMs), startsOnAcceptance: input.startsOnAcceptance === true,
      workspaceSlug: input.workspaceSlug ?? 'compute', renterLabel: input.renterLabel ?? null,
    }});
  }, transaction);
}

function asPending(row: FreeGpuRentalRequest): PendingFreeRentalRequest {
  if (row.status !== 'PENDING') throw new FreeRentalRequestError('request_not_pending');
  return {status: row.status, ownerId: row.ownerId, renterId: row.renterId, listingId: row.listingId,
    requestedAtMs: row.requestedAt.getTime(), startsAtMs: row.startsAt.getTime(),
    endsAtMs: row.endsAt.getTime(), expiresAtMs: row.expiresAt.getTime(),
    durationMinutes: row.durationMinutes, quotedLamports: 0n};
}

// Disabled by default: only the internal composition root may provide this
// dependency once the distinct Compute work image and allocator are qualified.
// The adapter must use the SAME transaction and perform only rollback-safe DB
// operations: current admission + create booking + exact allocation. Never
// call payment, queue external work, or run a command from this callback.
export type AdmitAndAllocateFreeCompute = (tx: Prisma.TransactionClient, input: Readonly<{
  requestId: string; listingId: string; renterId: string; acceleratorId: string;
  startsAtMs: number; endsAtMs: number; durationMinutes: number; quotedLamports: 0n; workspaceSlug: FreeRentalSpace;
}>) => Promise<string | { bookingId: string; reservedEndsAtMs: number }>;

// Private Compute may reserve a bounded grace period before the first access.
// The renter still gets exactly the requested duration, not this extra time.
// Two minutes were not enough for the agent to prepare the card and for a person to
// come back to the page. An unopened session is stopped at the end of this period.
export const FREE_COMPUTE_ACTIVATION_GRACE_MS = 15 * 60_000;
// Start of an immediate request after its acceptance: long enough for the transaction
// (and its serializable retries) to commit before the slot begins.
const IMMEDIATE_START_DELAY_MS = 10_000;

export function persistFreeRentalDecision(db: Db, input: {
  requestId: string; actorId: string; decision: 'ACCEPT' | 'REFUSE'; nowMs: number; automatic?: boolean;
}, admitAndAllocate?: AdmitAndAllocateFreeCompute) {
  return runBookingTransaction(db, async tx => {
    // serialize all decisions on the request, including requests from two tabs.
    const locked = await tx.$queryRaw<{id: string}[]>`
      SELECT "id" FROM "FreeGpuRentalRequest" WHERE "id" = ${input.requestId} AND "ownerId" = ${input.actorId} FOR UPDATE
    `;
    if (locked.length !== 1) throw new FreeRentalPersistenceError('request_not_found');
    let row = await tx.freeGpuRentalRequest.findUniqueOrThrow({where: {id: input.requestId}});
    // Rolled back with the rest of the transaction when the acceptance is refused.
    if (input.decision === 'ACCEPT' && row.startsOnAcceptance && row.status === 'PENDING'
        && input.nowMs < row.expiresAt.getTime()) {
      const startsAt = new Date(Math.max(input.nowMs, Date.now()) + IMMEDIATE_START_DELAY_MS);
      row = await tx.freeGpuRentalRequest.update({where: {id: row.id}, data: {
        startsAt, expiresAt: startsAt, endsAt: new Date(startsAt.getTime() + row.durationMinutes * 60_000),
      }});
    }
    // Serialize opt-ins and free acceptances for the same listing. Existing
    // paid/existing listings on the same GPU must still go through the database
    // resource exclusion constraints in the adapter.
    await tx.$queryRaw`SELECT "id" FROM "GpuListing" WHERE "id" = ${row.listingId} FOR UPDATE`;
    const listing = await tx.gpuListing.findUniqueOrThrow({where: {id: row.listingId}, select: listingSelect});
    const decision = decideFreeRentalRequest({...input, request: asPending(row), listing: fromListing(listing)});
    let bookingId: string | null = null;
    if (decision.status === 'ACCEPTED') {
      if (!admitAndAllocate || listing.resourceMode !== 'SELECTED_ACCELERATORS' || listing.accelerators.length !== 1) {
        throw new FreeRentalPersistenceError('free_compute_runtime_not_qualified');
      }
      const renter = await tx.user.findUnique({where: {id: row.renterId}, select: {canRent: true}});
      if (!renter?.canRent) throw new FreeRentalPersistenceError('renter_not_eligible');
      const overlapping = await tx.booking.count({where: {
        listingId: row.listingId, startsAt: {lt: row.endsAt}, endsAt: {gt: row.startsAt},
        status: {in: ['CREATED','AWAITING_DEPOSIT','FUNDED','STARTING','ACTIVE']},
      }});
      if (overlapping > 0) throw new FreeRentalPersistenceError('time_slot_unavailable');
      const acceleratorId = listing.accelerators[0]!.acceleratorId;
      const allocated = await admitAndAllocate(tx, {requestId: row.id, listingId: row.listingId, renterId: row.renterId,
        acceleratorId, startsAtMs: decision.startsAtMs, endsAtMs: decision.endsAtMs,
        durationMinutes: row.durationMinutes, quotedLamports: 0n,
        workspaceSlug: row.workspaceSlug as FreeRentalSpace}); // The database only accepts known spaces.
      bookingId = typeof allocated === 'string' ? allocated : allocated.bookingId;
      const reservedEndsAtMs = typeof allocated === 'string' ? decision.endsAtMs : allocated.reservedEndsAtMs;
      if (!Number.isSafeInteger(reservedEndsAtMs) || reservedEndsAtMs < decision.endsAtMs
          || reservedEndsAtMs > decision.endsAtMs + FREE_COMPUTE_ACTIVATION_GRACE_MS) {
        throw new FreeRentalPersistenceError('invalid_free_rental_booking');
      }
      const booking = await tx.booking.findUnique({where: {id: bookingId}, select: {
        buyerId: true, listingId: true, status: true, quotedLamports: true, expectedSeconds: true,
        startsAt: true, endsAt: true, escrowAddress: true, depositSignature: true,
        payment: {select: {id: true}},
        admissionProfile: true,
        admissionDecision: {select: {scope: true, revokedAt: true, expiresAt: true}},
        acceleratorAllocations: {select: {acceleratorId: true, status: true, startsAt: true, endsAt: true}},
      }});
      const allocation = booking?.acceleratorAllocations[0];
      if (!booking || booking.buyerId !== row.renterId || booking.listingId !== row.listingId ||
          booking.status !== 'FUNDED' || booking.quotedLamports !== 0n || booking.expectedSeconds !== row.durationMinutes * 60 ||
          booking.startsAt.getTime() !== decision.startsAtMs || booking.endsAt.getTime() !== reservedEndsAtMs ||
          booking.escrowAddress !== null || booking.depositSignature !== null || booking.payment !== null ||
          booking.admissionProfile !== 'EXPERIMENTAL' || booking.admissionDecision?.scope !== 'BOOKING' ||
          booking.admissionDecision.revokedAt !== null || booking.admissionDecision.expiresAt.getTime() <= input.nowMs ||
          booking.acceleratorAllocations.length !== 1 || allocation?.acceleratorId !== acceleratorId ||
          allocation.status !== 'CONFIRMED' || allocation.startsAt.getTime() !== decision.startsAtMs ||
          allocation.endsAt.getTime() !== reservedEndsAtMs) {
        throw new FreeRentalPersistenceError('invalid_free_rental_booking');
      }
    }
    const changed = await tx.freeGpuRentalRequest.updateMany({
      where: {id: row.id, ownerId: input.actorId, status: 'PENDING'},
      data: {status: decision.status, decidedBy: decision.decidedBy, decidedAt: new Date(decision.decidedAtMs), bookingId,
        acceptedAutomatically: decision.status === 'ACCEPTED' && input.automatic === true},
    });
    if (changed.count !== 1) throw new FreeRentalRequestError('request_not_pending');
    return tx.freeGpuRentalRequest.findUniqueOrThrow({where: {id: row.id}});
  }, transaction);
}
