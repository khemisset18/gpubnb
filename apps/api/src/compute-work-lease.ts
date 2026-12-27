import { FREE_RENTAL_MAX_MINUTES, FREE_RENTAL_MIN_MINUTES } from './free-rental-request.js';

/**
 * Pure transitions for a separate, admitted Compute work lease. These functions
 * are not authorization or persistence: the caller must use an authenticated
 * actor, verify the agent report, and perform a transactional compare-and-set
 * against the exact booking/allocation and current agent fence.
 */
export type ComputeWorkLease = {
  status: 'WAITING_FOR_PROOF' | 'PREPARING' | 'READY' | 'RUNNING' | 'STOPPING' | 'RELEASED' | 'QUARANTINED';
  bookingId: string;
  ownerId: string;
  renterId: string;
  acceleratorId: string;
  proofJobId: string;
  workId: string;
  fence: string;
  durationMinutes: number;
  slotStartsAtMs: number;
  hardWorkEndMs: number; // The allocator must preserve a separate cleanup margin.
  startedAtMs: number | null;
  deadlineMs: number | null;
};

function ensureTime(nowMs: number): void {
  if (!Number.isSafeInteger(nowMs) || nowMs < 0) throw new RangeError('invalid_time');
}

export function recordComputeQualification(lease: ComputeWorkLease, report: {
  jobId: string; acceleratorId: string; verified: boolean; proofContainerCleaned: boolean;
}): ComputeWorkLease {
  if (lease.status !== 'WAITING_FOR_PROOF' || report.jobId !== lease.proofJobId
      || report.acceleratorId !== lease.acceleratorId || !report.verified || !report.proofContainerCleaned) {
    throw new Error('proof_not_accepted');
  }
  return {...lease, status: 'PREPARING'};
}

type WorkReport = { workId: string; acceleratorId: string; fence: string };
function sameWork(lease: ComputeWorkLease, report: WorkReport): boolean {
  return report.workId === lease.workId && report.acceleratorId === lease.acceleratorId && report.fence === lease.fence;
}

export function recordComputeReady(lease: ComputeWorkLease, report: WorkReport & {
  workspaceReady: boolean; gpuAttached: boolean; isolationVerified: boolean;
}): ComputeWorkLease {
  if (lease.status !== 'PREPARING' || !sameWork(lease, report)
      || !report.workspaceReady || !report.gpuAttached || !report.isolationVerified) throw new Error('work_not_ready');
  return {...lease, status: 'READY'};
}

export function activateComputeWork(lease: ComputeWorkLease, renterId: string, nowMs: number): ComputeWorkLease {
  ensureTime(nowMs);
  if (renterId !== lease.renterId) throw new Error('renter_required');
  if (lease.status === 'RUNNING') {
    if (lease.deadlineMs === null || nowMs >= lease.deadlineMs) throw new Error('work_expired');
    return lease; // Reload/reconnect cannot extend the lease.
  }
  if (lease.status !== 'READY') throw new Error('work_not_ready');
  if (!Number.isInteger(lease.durationMinutes) || lease.durationMinutes < FREE_RENTAL_MIN_MINUTES
      || lease.durationMinutes > FREE_RENTAL_MAX_MINUTES) throw new Error('invalid_duration');
  const deadlineMs = nowMs + lease.durationMinutes * 60_000;
  if (!Number.isSafeInteger(deadlineMs) || nowMs < lease.slotStartsAtMs || deadlineMs > lease.hardWorkEndMs) {
    throw new Error('full_duration_not_available');
  }
  return {...lease, status: 'RUNNING', startedAtMs: nowMs, deadlineMs};
}

export function requestComputeWorkStop(lease: ComputeWorkLease, actorId: string): ComputeWorkLease {
  if (actorId !== lease.renterId && actorId !== lease.ownerId) throw new Error('stop_not_authorized');
  return stop(lease);
}

export function stopComputeWorkWhenDue(lease: ComputeWorkLease, nowMs: number, authenticatedHostUnavailable: boolean): ComputeWorkLease {
  ensureTime(nowMs);
  const due = nowMs >= (lease.deadlineMs ?? lease.hardWorkEndMs);
  return due || authenticatedHostUnavailable ? stop(lease) : lease;
}

function stop(lease: ComputeWorkLease): ComputeWorkLease {
  if (['STOPPING','RELEASED','QUARANTINED'].includes(lease.status)) return lease;
  return {...lease, status: 'STOPPING'};
}

export function recordComputeCleanup(lease: ComputeWorkLease, receipt: WorkReport & {
  runtimeAbsent: boolean; sessionStorageAbsent: boolean; gpuQuiescent: boolean;
}): ComputeWorkLease {
  if (lease.status !== 'STOPPING' || !sameWork(lease, receipt)) throw new Error('cleanup_out_of_scope');
  return {...lease, status: receipt.runtimeAbsent && receipt.sessionStorageAbsent && receipt.gpuQuiescent
    ? 'RELEASED' : 'QUARANTINED'};
}
