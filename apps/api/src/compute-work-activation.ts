import { assertCurrentComputeReadyFence } from './compute-agent-readiness.js';
import type { ResourceLeaseRedis } from './resource-lease.js';
import { Prisma, type PrismaClient } from '@prisma/client';
import { assertBookingStillAdmitted } from './admission-authority.js';
import { runBookingTransaction } from './booking-transaction-retry.js';
import { COMPUTE_BATCH_CONNECTION, computeStagingGate } from './compute-batch-contract.js';

type Gate = NonNullable<ReturnType<typeof computeStagingGate>>;

export async function activateStagingComputeWork(
  db: Pick<PrismaClient, '$transaction'>, gate: Gate, sessionId: string, renterId: string, redis: ResourceLeaseRedis, now = new Date(),
) {
  return runBookingTransaction(db, async tx => {
    const row = await tx.workspaceSession.findFirst({
      where: { id: sessionId, renterId, machineId: gate.machineId, connectionType: COMPUTE_BATCH_CONNECTION,
        machineWorkspace: { workspace: { slug: 'compute' } },
        machine: { connectivity: 'ONLINE', moderationStatus: 'CLEAR', lastHeartbeatAt: { gte: new Date(now.getTime() - 60_000) } },
        admissionDecision: { scope: 'LAUNCH', workspaceSlug: 'compute', imageDigest: gate.digest,
          revokedAt: null, expiresAt: { gt: now } },
        booking: { buyerId: renterId, quotedLamports: 0n, escrowAddress: null, depositSignature: null,
          admissionProfile: 'EXPERIMENTAL' } },
      select: { id: true, bookingId: true, status: true, preparationStep: true, connectionMetadata: true,
        startedAt: true, expiresAt: true, booking: { select: {
          status: true, startsAt: true, endsAt: true, expectedSeconds: true, workspaceActivatedAt: true,
        }} },
    });
    if (!row) return { error: 'compute_session_unavailable' } as const;
    await assertBookingStillAdmitted(tx, row.bookingId);
    if (row.status === 'RUNNING' && row.startedAt && row.booking.status === 'ACTIVE' && row.expiresAt > now) {
      return { id: row.id, status: row.status, startedAt: row.startedAt, expiresAt: row.expiresAt } as const;
    }
    // Only the distinct signed agent readiness workflow may persist this step.
    // The browser and the allocation adapter cannot mark their own work ready.
    if (row.status !== 'READY' || row.preparationStep !== 'COMPUTE_BATCH_READY'
        || row.booking.status !== 'FUNDED' || row.booking.workspaceActivatedAt
        || row.booking.startsAt > now) return { error: 'compute_work_not_ready' } as const;
    const meta = row.connectionMetadata;
    if (!meta || typeof meta !== 'object' || Array.isArray(meta)
        || typeof meta.computeResourceId !== 'string' || typeof meta.leaseBinding !== 'string'
        || !await assertCurrentComputeReadyFence(redis, row.id, meta.computeResourceId, meta.leaseBinding)) {
      return { error: 'compute_lease_unavailable' } as const;
    }
    const duration = row.booking.expectedSeconds;
    const expiresAt = new Date(now.getTime() + duration * 1000);
    if (!Number.isInteger(duration) || duration % 60 !== 0 || duration < 300 || duration > 96_000
        || expiresAt > row.booking.endsAt || expiresAt > row.expiresAt) {
      return { error: 'compute_full_duration_unavailable' } as const;
    }
    const allocations = await tx.acceleratorAllocation.findMany({
      where: { bookingId: row.bookingId, status: 'CONFIRMED', startsAt: { lte: now },
        endsAt: { gte: expiresAt }, accelerator: { machineId: gate.machineId, moderationStatus: 'CLEAR' } },
      select: { id: true }, take: 2,
    });
    if (allocations.length !== 1) return { error: 'compute_allocation_unavailable' } as const;
    const updated = await tx.booking.updateMany({
      where: { id: row.bookingId, status: 'FUNDED', workspaceActivatedAt: null },
      data: { status: 'ACTIVE', workspaceActivatedAt: now },
    });
    if (updated.count !== 1) return { error: 'compute_activation_conflict' } as const;
    return tx.workspaceSession.update({ where: { id: row.id },
      data: { status: 'RUNNING', startedAt: now, expiresAt, preparationStep: 'RENTER_CONNECTED',
        events: { create: { actorType: 'RENTER', actorId: renterId, action: 'COMPUTE_WORK_ACTIVATED' } } },
      select: { id: true, status: true, startedAt: true, expiresAt: true },
    });
  }, { isolationLevel: Prisma.TransactionIsolationLevel.Serializable, maxAttempts: 6 });
}
