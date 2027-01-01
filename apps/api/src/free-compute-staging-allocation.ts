import { admitBooking, admitLaunch, AdmissionDeniedError } from './admission-authority.js';
import { COMPUTE_BATCH_CONNECTION, computeStagingGate } from './compute-batch-contract.js';
import { JobType } from '@prisma/client';
import { FREE_COMPUTE_ACTIVATION_GRACE_MS, FreeRentalPersistenceError, INTERNET_SPACES, type AdmitAndAllocateFreeCompute } from './free-rental-request-service.js';
import { allocateBookingResourcesInTransaction, ResourceAllocationError } from './resource-allocation-service.js';

/**
 * Qualified adapter for the private free-request transaction. Do not register
 * it on the live service until the proof/preemption/activation handshake is ready.
 * This only creates a PREPARING work session and an exact reservation; neither
 * the booking nor the digest is evidence of physical GPU readiness.
 */
export function buildFreeComputeStagingAllocator(
  config: Parameters<typeof computeStagingGate>[0],
): AdmitAndAllocateFreeCompute | undefined {
  const gate = computeStagingGate(config);
  if (!gate) return undefined;
  return async (tx, input) => {
    const now = new Date();
    const startsAt = new Date(input.startsAtMs);
    const endsAt = new Date(input.endsAtMs + FREE_COMPUTE_ACTIVATION_GRACE_MS);
    if (input.quotedLamports !== 0n || startsAt <= now || endsAt <= startsAt
        || input.endsAtMs - startsAt.getTime() !== input.durationMinutes * 60_000) {
      throw new FreeRentalPersistenceError('invalid_free_rental_booking');
    }
    const listing = await tx.gpuListing.findFirst({
      where: { id: input.listingId, machineId: gate.machineId, freeRentalEnabled: true, status: 'ACTIVE',
        resourceMode: 'SELECTED_ACCELERATORS', accelerators: { some: { acceleratorId: input.acceleratorId } },
        machine: { connectivity: 'ONLINE', moderationStatus: 'CLEAR', lastCudaProbeOk: true,
          dockerAvailable: true, nvidiaRuntimeAvailable: true, lastHeartbeatAt: { gte: new Date(now.getTime() - 60_000) } } },
      select: { id: true },
    });
    if (!listing) throw new FreeRentalPersistenceError('listing_unavailable');
    const workspace = await tx.machineWorkspace.findFirst({
      where: { machineId: gate.machineId, enabledByOwner: true, state: { in: ['READY','LIMITED'] },
        workspace: { slug: input.workspaceSlug, release: 'BETA' } },
      select: { id: true },
    });
    if (!workspace) throw new FreeRentalPersistenceError('free_compute_runtime_not_qualified');
    try {
      const decision = await admitBooking(tx, { profile: 'EXPERIMENTAL', buyerId: input.renterId,
        listingId: listing.id, acceleratorIds: [input.acceleratorId], quotedLamports: 0n, endsAt,
        ...(input.workspaceSlug === 'compute' ? { freeComputeBeta: { imageDigest: gate.digest } } : {}) });
      // Reuse the same row lock / exact-resource allocator as paid bookings. This
      // transient status cannot be observed by a reconciler; it commits as FUNDED
      // with zero amount and no Payment, escrow, signature or external action.
      const booking = await tx.booking.create({
        data: { buyerId: input.renterId, listingId: listing.id, startsAt, endsAt, quotedLamports: 0n,
          status: 'AWAITING_DEPOSIT', expectedSeconds: input.durationMinutes * 60,
          admissionProfile: 'EXPERIMENTAL', admissionDecisionId: decision,
          idempotencyKey: `free-compute-request:${input.requestId}` },
        select: { id: true },
      });
      const allocation = await allocateBookingResourcesInTransaction(tx, {
        bookingId: booking.id, buyerId: input.renterId, acceleratorIds: [input.acceleratorId],
      });
      if (allocation.machineId !== gate.machineId || allocation.acceleratorIds.length !== 1
          || allocation.acceleratorIds[0] !== input.acceleratorId) {
        throw new FreeRentalPersistenceError('invalid_free_rental_booking');
      }
      await tx.booking.update({ where: { id: booking.id }, data: { status: 'FUNDED' } });
      const launch = await admitLaunch(tx, { bookingId: booking.id, machineWorkspaceId: workspace.id });
      // A checked-out card stays held past the calendar end if the agent goes
      // away. The exact mining resource is also the persistent admission
      // guard used by the catalog and allocator, not a TTL-only Redis lock.
      const holdCard = async (sessionId: string) => {
        const resource = await tx.miningResource.updateMany({
          where: { machineId: gate.machineId, acceleratorId: input.acceleratorId, kind: 'GPU',
            enabled: true, quarantined: false, activeRentalId: null },
          data: { activeRentalId: sessionId },
        });
        if (resource.count !== 1) throw new FreeRentalPersistenceError('time_slot_unavailable');
      };
      if (input.workspaceSlug !== 'compute') {
        // Same session and job as a rental that proved its GPU: the preparation job checks
        // the exact leased card itself, and the gateway then opens the editor. Left unopened,
        // the session expires at the end of the opening period; opening it restarts the clock.
        const created = await tx.workspaceSession.create({ select: { id: true }, data: {
          bookingId: booking.id, renterId: input.renterId, machineId: gate.machineId,
          machineWorkspaceId: workspace.id, admissionDecisionId: launch,
          status: 'PREPARING', isolationType: 'DOCKER', connectionType: 'GPUBNB_GATEWAY',
          // Only the spaces with a screen have Internet; their guard refuses the owner's home network.
          resourceLimits: { storageQuotaMiB: 10240, autoStopMinutes: 60, ...(INTERNET_SPACES.includes(input.workspaceSlug)
            ? { maxRamMiB: 4500, maxCpuCores: 6, networkAccess: 'RESTRICTED' } : { maxRamMiB: 4096, maxCpuCores: 2, networkAccess: 'NONE' }) },
          preparationProgress: 5, preparationStep: 'FREE_RENTAL_ACCEPTED', preparationRequestedAt: now, preparationAttempts: 1,
          expiresAt: new Date(startsAt.getTime() + FREE_COMPUTE_ACTIVATION_GRACE_MS),
        } });
        const job = await tx.job.create({ select: { id: true }, data: { bookingId: booking.id, renterId: input.renterId,
          machineId: gate.machineId, type: JobType.WORKSPACE_PREPARE, parameters: { workspaceSlug: input.workspaceSlug, timeoutSeconds: 1200 } } });
        await tx.workspaceSession.update({ where: { id: created.id }, data: { jobId: job.id } });
        await holdCard(created.id);
        return { bookingId: booking.id, reservedEndsAtMs: endsAt.getTime() };
      }
      const session=await tx.workspaceSession.create({ select:{id:true}, data: {
        bookingId: booking.id, renterId: input.renterId, machineId: gate.machineId,
        machineWorkspaceId: workspace.id, admissionDecisionId: launch,
        status: 'PREPARING', isolationType: 'DOCKER', connectionType: COMPUTE_BATCH_CONNECTION,
        resourceLimits: { networkAccess: 'NONE', maxRamMiB: 512, maxCpuCores: 1 },
        preparationStep: 'WAITING_FOR_SEPARATE_GPU_PROOF',
        preparationRequestedAt: now, expiresAt: endsAt,
      }});
      await holdCard(session.id);
      return {bookingId:booking.id,reservedEndsAtMs:endsAt.getTime()};
    } catch (error) {
      if (error instanceof AdmissionDeniedError) throw new FreeRentalPersistenceError('free_compute_runtime_not_qualified');
      if (error instanceof ResourceAllocationError && ['resource_conflict', 'accelerator_not_rentable'].includes(error.code)) {
        throw new FreeRentalPersistenceError('time_slot_unavailable');
      }
      if (error instanceof ResourceAllocationError && ['listing_not_available', 'machine_not_online'].includes(error.code)) {
        throw new FreeRentalPersistenceError('listing_unavailable');
      }
      throw error;
    }
  };
}
