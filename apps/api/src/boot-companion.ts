import {
  BookingStatus,
  JobStatus,
  ListingStatus,
  MachineConnectivity,
  MachineLifecycleStatus,
  ModerationStatus,
  type Prisma,
  type PrismaClient,
} from '@prisma/client';

// Same PC, two systems (docs/HOST_WINDOWS.md §4 bis). The provider uses the PC
// under Windows; a whole-GPU rental runs on GPUbnb OS, which Windows boots once
// on demand. Each system has its own agent key and Machine row:
//
//   GPUbnb OS machine --bootCompanionId--> Windows machine (same owner)
//
// While Windows is up and reports bootSwitchReady (owner opted in, inside the
// availability window), the GPUbnb OS machine is "reachable on demand": its
// legacy listing stays visible and bookable, and the Windows heartbeat receives
// a bootSwitch instruction as soon as a booking or job is due on it. Nothing here
// marks the GPUbnb OS machine ONLINE: sessions still start only once it has
// booted and heartbeated itself (workspace-sessions/start, job claim).

/** The GPUbnb OS side must have proven itself recently to stay listed on demand. */
export const STANDBY_MAX_LAST_SEEN_SECONDS = 7 * 24 * 3600;
/** Windows is asked to reboot this long before a booking starts. */
export const BOOT_SWITCH_LEAD_SECONDS = 10 * 60;

const DUE_BOOKING_STATUSES = [BookingStatus.FUNDED, BookingStatus.STARTING, BookingStatus.ACTIVE, BookingStatus.DEGRADED];
const DUE_JOB_STATUSES = [JobStatus.ASSIGNED, JobStatus.DOWNLOADING, JobStatus.PREPARING, JobStatus.RUNNING];

export interface BootSwitchReport {
  /** Sent by GPUbnb OS: the Windows machine it shares the PC with. */
  companionMachineId?: string | undefined;
  /** Sent by Windows: may this PC reboot into GPUbnb OS for a rental now? */
  ready?: boolean | undefined;
}

export class BootCompanionError extends Error {}

/**
 * Prisma filter for a machine a renter may book now: online and fresh, or on
 * demand through a ready, online Windows companion.
 */
export function reachableMachineWhere(now: Date, staleAfterSeconds: number): Prisma.MachineWhereInput {
  const fresh = new Date(now.getTime() - staleAfterSeconds * 1000);
  return {
    OR: [
      { connectivity: MachineConnectivity.ONLINE, lastHeartbeatAt: { gte: fresh } },
      {
        lastHeartbeatAt: { gte: new Date(now.getTime() - STANDBY_MAX_LAST_SEEN_SECONDS * 1000) },
        lifecycleStatus: MachineLifecycleStatus.ACTIVE,
        bootCompanion: {
          is: {
            connectivity: MachineConnectivity.ONLINE,
            lastHeartbeatAt: { gte: fresh },
            bootSwitchReady: true,
            moderationStatus: ModerationStatus.CLEAR,
            lifecycleStatus: MachineLifecycleStatus.ACTIVE,
          },
        },
      },
    ],
  };
}

interface StandbyFacts {
  lastHeartbeatAt: Date | null;
  moderationStatus: ModerationStatus;
  lifecycleStatus: MachineLifecycleStatus;
  lastCudaProbeOk: boolean;
}

/** Pure: may the GPUbnb OS machine stay listed while Windows runs? */
export function standbyListable(gpubnbOs: StandbyFacts, windowsReady: boolean, now: Date): boolean {
  return windowsReady &&
    gpubnbOs.moderationStatus === ModerationStatus.CLEAR &&
    gpubnbOs.lifecycleStatus === MachineLifecycleStatus.ACTIVE &&
    gpubnbOs.lastCudaProbeOk &&
    gpubnbOs.lastHeartbeatAt !== null &&
    gpubnbOs.lastHeartbeatAt.getTime() >= now.getTime() - STANDBY_MAX_LAST_SEEN_SECONDS * 1000;
}

/**
 * Applies a heartbeat's boot-switch report. Call only for a heartbeat whose whole
 * body is signed (V2), inside its transaction.
 */
export async function applyBootSwitchReport(
  tx: Prisma.TransactionClient,
  machine: { id: string; ownerId: string; bootCompanionId: string | null },
  report: BootSwitchReport,
  now: Date,
): Promise<void> {
  if (report.companionMachineId !== undefined && report.companionMachineId !== machine.bootCompanionId) {
    const target = report.companionMachineId;
    if (target === machine.id) throw new BootCompanionError('boot_companion_self');
    const companion = await tx.machine.findUnique({
      where: { id: target },
      select: { ownerId: true, lifecycleStatus: true, bootCompanionId: true, bootCompanionOf: { select: { id: true } } },
    });
    // Same owner only: a provider can never attach a machine to someone else's PC.
    if (!companion || companion.ownerId !== machine.ownerId) throw new BootCompanionError('boot_companion_not_found');
    if (companion.lifecycleStatus !== MachineLifecycleStatus.ACTIVE) throw new BootCompanionError('boot_companion_retired');
    // No chains: the companion is a Windows machine, not another GPUbnb OS one.
    if (companion.bootCompanionId !== null) throw new BootCompanionError('boot_companion_chain');
    if (companion.bootCompanionOf && companion.bootCompanionOf.id !== machine.id) throw new BootCompanionError('boot_companion_taken');
    await tx.machine.update({ where: { id: machine.id }, data: { bootCompanionId: target } });
  }

  if (report.ready !== undefined) {
    await tx.machine.update({ where: { id: machine.id }, data: { bootSwitchReady: report.ready, bootSwitchReportedAt: now } });
    await syncCompanionListings(tx, machine.id, report.ready, now);
  }
}

/** Windows keeps its GPUbnb OS companion's legacy listings visible only while it can boot it. */
async function syncCompanionListings(tx: Prisma.TransactionClient, windowsMachineId: string, ready: boolean, now: Date) {
  const gpubnbOs = await tx.machine.findUnique({
    where: { bootCompanionId: windowsMachineId },
    select: { id: true, connectivity: true, lastHeartbeatAt: true, moderationStatus: true, lifecycleStatus: true, lastCudaProbeOk: true },
  });
  // An online GPUbnb OS manages its own listings through its own heartbeats.
  if (!gpubnbOs || gpubnbOs.connectivity === MachineConnectivity.ONLINE) return;
  if (standbyListable(gpubnbOs, ready, now)) {
    await tx.gpuListing.updateMany({
      where: { machineId: gpubnbOs.id, status: ListingStatus.HIDDEN_OFFLINE },
      data: { status: ListingStatus.ACTIVE },
    });
  } else {
    await tx.gpuListing.updateMany({
      where: { machineId: gpubnbOs.id, status: ListingStatus.ACTIVE },
      data: { status: ListingStatus.HIDDEN_OFFLINE },
    });
  }
}

export interface BootSwitchInstruction {
  target: 'gpubnb-os';
  companionMachineId: string;
  reason: 'booking_due' | 'job_pending';
  bookingId: string | null;
  startsAt: string | null;
}

/**
 * For a Windows heartbeat: is a rental due on its GPUbnb OS companion, which is
 * not running? Then Windows must reboot into it (boot_switch.py decides when).
 */
export async function pendingBootSwitch(
  db: PrismaClient | Prisma.TransactionClient,
  windowsMachineId: string,
  now: Date,
  staleAfterSeconds: number,
): Promise<BootSwitchInstruction | null> {
  const gpubnbOs = await db.machine.findUnique({
    where: { bootCompanionId: windowsMachineId },
    select: { id: true, connectivity: true, lastHeartbeatAt: true },
  });
  if (!gpubnbOs) return null;
  const up = gpubnbOs.connectivity === MachineConnectivity.ONLINE &&
    gpubnbOs.lastHeartbeatAt !== null &&
    gpubnbOs.lastHeartbeatAt.getTime() >= now.getTime() - staleAfterSeconds * 1000;
  if (up) return null;

  const booking = await db.booking.findFirst({
    where: {
      listing: { machineId: gpubnbOs.id },
      status: { in: DUE_BOOKING_STATUSES },
      startsAt: { lte: new Date(now.getTime() + BOOT_SWITCH_LEAD_SECONDS * 1000) },
      endsAt: { gt: now },
    },
    select: { id: true, startsAt: true },
    orderBy: { startsAt: 'asc' },
  });
  if (booking) {
    return { target: 'gpubnb-os', companionMachineId: gpubnbOs.id, reason: 'booking_due', bookingId: booking.id, startsAt: booking.startsAt.toISOString() };
  }
  const job = await db.job.findFirst({
    where: { machineId: gpubnbOs.id, status: { in: DUE_JOB_STATUSES } },
    select: { id: true },
  });
  if (job) return { target: 'gpubnb-os', companionMachineId: gpubnbOs.id, reason: 'job_pending', bookingId: null, startsAt: null };
  return null;
}

export interface BootReturnHint {
  /** A booking is in its window or a workspace session is live on this machine. */
  rentalActive: boolean;
  /** Start of the next booking not yet in its window, if any. */
  nextBookingStartsAt: string | null;
}

const LIVE_SESSION_STATUSES = ['RESERVED', 'PREPARING', 'READY', 'RUNNING', 'STOP_REQUESTED', 'STOPPING'] as const;

/**
 * For a GPUbnb OS heartbeat: what the agent needs to decide when to give the PC
 * back to Windows (boot_switch.decide_return). Null for a machine with no companion.
 */
export async function bootReturnHint(
  db: PrismaClient | Prisma.TransactionClient,
  machine: { id: string; bootCompanionId: string | null },
  now: Date,
): Promise<BootReturnHint | null> {
  if (machine.bootCompanionId === null) return null;
  const [current, next, session] = await Promise.all([
    db.booking.findFirst({
      where: { listing: { machineId: machine.id }, status: { in: DUE_BOOKING_STATUSES }, startsAt: { lte: now }, endsAt: { gt: now } },
      select: { id: true },
    }),
    db.booking.findFirst({
      where: { listing: { machineId: machine.id }, status: { in: DUE_BOOKING_STATUSES }, startsAt: { gt: now } },
      select: { startsAt: true },
      orderBy: { startsAt: 'asc' },
    }),
    db.workspaceSession.findFirst({
      where: { machineId: machine.id, status: { in: [...LIVE_SESSION_STATUSES] } },
      select: { id: true },
    }),
  ]);
  return { rentalActive: current !== null || session !== null, nextBookingStartsAt: next ? next.startsAt.toISOString() : null };
}

// Installing GPUbnb OS next to Windows (scripts/windows/Install-GpubnbOs.ps1):
// the Windows agent, already linked and signed, asks for a link code that the
// GPUbnb OS agent uses on its first boot (POST /agent/link). Same code format
// and redis key as POST /machines/link-code, so /agent/link is unchanged, but
// valid for 30 days: the owner may restart into GPUbnb OS much later.
export const COMPANION_LINK_CODE_TTL_SECONDS = 30 * 24 * 3600;

export interface LinkCodeStore {
  set(key: string, value: string, mode: 'EX', seconds: number, flag: 'NX'): Promise<unknown>;
}

export async function issueCompanionLinkCode(
  store: LinkCodeStore,
  ownerId: string,
  random: (bytes: number) => Buffer,
  sha256: (value: string) => string,
): Promise<{ code: string; expiresIn: number }> {
  for (let attempt = 0; attempt < 3; attempt++) {
    const code = random(5).toString('hex').toUpperCase();
    const stored = await store.set(`machine-link:${sha256(code)}`, ownerId, 'EX', COMPANION_LINK_CODE_TTL_SECONDS, 'NX');
    if (stored) return { code, expiresIn: COMPANION_LINK_CODE_TTL_SECONDS };
  }
  throw new BootCompanionError('link_code_unavailable');
}
