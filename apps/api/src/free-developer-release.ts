import { BookingStatus, JobStatus, JobType, MachineOperational, ModerationStatus, Prisma, ResourceAllocationStatus, WorkspaceSessionStatus, type PrismaClient } from '@prisma/client';
import { runBookingTransaction } from './booking-transaction-retry.js';
import { FREE_EDITOR_SPACES } from './free-rental-request-service.js';

const LIVE_ALLOCATIONS = [ResourceAllocationStatus.HELD, ResourceAllocationStatus.CONFIRMED, ResourceAllocationStatus.ACTIVE];
const LIVE_BOOKINGS = [BookingStatus.FUNDED, BookingStatus.STARTING, BookingStatus.ACTIVE, BookingStatus.DEGRADED];
const LIVE_SESSIONS = [WorkspaceSessionStatus.RESERVED, WorkspaceSessionStatus.PREPARING, WorkspaceSessionStatus.READY,
  WorkspaceSessionStatus.RUNNING, WorkspaceSessionStatus.STOP_REQUESTED, WorkspaceSessionStatus.STOPPING];
const LIVE_JOBS = [JobStatus.QUEUED, JobStatus.ASSIGNED, JobStatus.DOWNLOADING, JobStatus.PREPARING, JobStatus.RUNNING,
  JobStatus.UPLOADING_RESULTS, JobStatus.CANCEL_REQUESTED];

/**
 * Stopping a space while it is being prepared asks its preparation job to stop. The agent then
 * drops the job, cleans the space and reports only that cleanup, so nobody would ever close the
 * job and the card would stay held. It is closed here, once the agent proved the cleanup and the
 * lease of the job is over.
 */
async function closeAbandonedPreparations(db: PrismaClient, machineId: string, now: Date) {
  await db.job.updateMany({
    where: { machineId, type: JobType.WORKSPACE_PREPARE, status: JobStatus.CANCEL_REQUESTED,
      OR: [{ leaseExpiresAt: null }, { leaseExpiresAt: { lt: now } }],
      booking: { quotedLamports: 0n, payment: null, freeRentalRequest: { workspaceSlug: { in: [...FREE_EDITOR_SPACES] } },
        workspaceSessions: { none: { status: { in: [...LIVE_SESSIONS, WorkspaceSessionStatus.QUARANTINED] } },
          some: { events: { some: { actorType: 'AGENT', actorId: machineId,
            action: { in: ['INTERACTIVE_CONNECTION_NEVER_ESTABLISHED', 'GATEWAY_CLEANUP_VERIFIED'] } } } } } } },
    data: { status: JobStatus.CANCELLED, finishedAt: now, leaseExpiresAt: null },
  });
}

/**
 * Gives the card back after a free rental of a VS Code space. A paid rental releases it when its
 * payment is settled; a free one has no payment, so nothing else would. The session only
 * leaves its live statuses once the agent proved the cleanup (or never started anything).
 * An unproven cleanup quarantines session and machine: the card then stays held until the
 * owner's diagnostic has cleared the machine.
 */
export async function releaseFinishedFreeDeveloperRentals(db: PrismaClient, machineId: string, now = new Date()): Promise<number> {
  await closeAbandonedPreparations(db, machineId, now);
  const finished = {
    machineId, machineWorkspace: { workspace: { slug: { in: [...FREE_EDITOR_SPACES] } } },
    OR: [{ status: { notIn: [...LIVE_SESSIONS, WorkspaceSessionStatus.QUARANTINED] } },
      { status: WorkspaceSessionStatus.QUARANTINED, machine: { moderationStatus: ModerationStatus.CLEAR } }],
    booking: { quotedLamports: 0n, payment: null, freeRentalRequest: { workspaceSlug: { in: [...FREE_EDITOR_SPACES] } },
      jobs: { none: { status: { in: LIVE_JOBS } } }, workspaceSessions: { none: { status: { in: LIVE_SESSIONS } } } },
  } satisfies Prisma.WorkspaceSessionWhereInput;
  const held = await db.miningResource.findMany({ where: { machineId, activeRentalId: { not: null } }, select: { activeRentalId: true } });
  const candidates = await db.workspaceSession.findMany({
    where: { AND: [finished, { OR: [
      { id: { in: held.map(row => row.activeRentalId!) } },
      { booking: { status: { in: LIVE_BOOKINGS } } },
      { booking: { acceleratorAllocations: { some: { status: { in: LIVE_ALLOCATIONS } } } } },
    ] }] },
    select: { id: true, bookingId: true }, take: 25, orderBy: { createdAt: 'asc' },
  });
  let released = 0;
  for (const session of candidates) {
    released += await runBookingTransaction(db, async tx => {
      if (await tx.workspaceSession.count({ where: { AND: [{ id: session.id }, finished] } }) !== 1) return 0;
      await tx.booking.updateMany({ where: { id: session.bookingId, status: { in: LIVE_BOOKINGS } }, data: { status: BookingStatus.COMPLETED } });
      const allocation = { where: { bookingId: session.bookingId, status: { in: LIVE_ALLOCATIONS } }, data: { status: ResourceAllocationStatus.RELEASED, releasedAt: now } };
      await tx.machineAllocation.updateMany(allocation);
      await tx.acceleratorAllocation.updateMany(allocation);
      await tx.miningResource.updateMany({ where: { machineId, activeRentalId: session.id }, data: { activeRentalId: null } });
      await tx.machine.updateMany({
        where: { id: machineId, moderationStatus: ModerationStatus.CLEAR, workspaceSessions: { none: { status: { in: LIVE_SESSIONS } } },
          operational: { in: [MachineOperational.RESERVED, MachineOperational.DEGRADED] } },
        data: { operational: MachineOperational.AVAILABLE },
      });
      return 1;
    }, { isolationLevel: Prisma.TransactionIsolationLevel.Serializable, maxWait: 5_000, timeout: 10_000 });
  }
  return released;
}
