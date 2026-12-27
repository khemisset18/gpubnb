import type { ResourceLeaseRedis } from './resource-lease.js';
import { activateStagingComputeWork } from './compute-work-activation.js';
import { Prisma, type PrismaClient } from '@prisma/client';
import type { FastifyInstance, FastifyRequest, FastifyReply } from 'fastify';
import { z } from 'zod';
import { assertBookingStillAdmitted } from './admission-authority.js';
import { runBookingTransaction } from './booking-transaction-retry.js';
import { COMPUTE_BATCH_CONNECTION, computeBatchInput, computeStagingGate } from './compute-batch-contract.js';

type Gate = NonNullable<ReturnType<typeof computeStagingGate>>;
type Identify = (request: FastifyRequest, reply: FastifyReply) => Promise<{ userId: string } | null | undefined>;
const liveJob = ['QUEUED','ASSIGNED','DOWNLOADING','PREPARING','RUNNING','UPLOADING_RESULTS','CANCEL_REQUESTED'] as const;
const route = '/workspace-sessions/:id/compute-batches';
const ids = z.object({ id: z.string().cuid() });

export function registerComputeBatchRoutes(app: FastifyInstance, db: PrismaClient, identify: Identify, gate: Gate, redis?: ResourceLeaseRedis) {
  // This route consumes a separate already-active work session; it does not
  // create a READY session or interpret a proof-only rental as real access.
  app.post(route, { bodyLimit: 80_000, config: { rateLimit: { max: 10, timeWindow: '1 minute' } } }, async (request, reply) => {
    const user = await identify(request, reply);
    if (!user) return;
    const { id } = ids.parse(request.params);
    const input = computeBatchInput.safeParse(request.body);
    if (!input.success) return reply.code(400).send({ error: 'invalid_compute_batch' });
    const output = await runBookingTransaction(db, async tx => {
      const now = new Date();
      const session = await tx.workspaceSession.findFirst({
        where: {
          id, renterId: user.userId, machineId: gate.machineId, status: 'RUNNING',
          connectionType: COMPUTE_BATCH_CONNECTION, startedAt: { lte: now },
          expiresAt: { gte: new Date(now.getTime() + 40_000) },
          machineWorkspace: { workspace: { slug: 'compute' } },
          admissionDecision: { scope: 'LAUNCH', workspaceSlug: 'compute',
            imageDigest: gate.digest, revokedAt: null, expiresAt: { gt: now } },
          booking: { buyerId: user.userId, status: 'ACTIVE', quotedLamports: 0n,
            escrowAddress: null, workspaceActivatedAt: { not: null }, admissionProfile: 'EXPERIMENTAL',
            endsAt: { gte: new Date(now.getTime() + 40_000) } },
        },
        select: { id: true, bookingId: true, expiresAt: true, booking: { select: { endsAt: true } } },
      });
      if (!session) return { error: 'compute_session_unavailable' } as const;
      await assertBookingStillAdmitted(tx, session.bookingId);
      const allocation = await tx.acceleratorAllocation.findMany({
        where: { bookingId: session.bookingId, status: 'ACTIVE', accelerator: { machineId: gate.machineId } },
        select: { id: true }, take: 2,
      });
      if (allocation.length !== 1) return { error: 'compute_allocation_unavailable' } as const;
      if (await tx.job.count({ where: { computeBatchSessionId: id, status: { in: [...liveJob] } } })) {
        return { error: 'compute_batch_already_pending' } as const;
      }
      const deadlineAt = new Date(Math.min(session.expiresAt.getTime(), session.booking.endsAt.getTime())).toISOString();
      const job = await tx.job.create({
        data: { bookingId: session.bookingId, renterId: user.userId, machineId: gate.machineId,
          type: 'COMPUTE_BATCH', computeBatchSessionId: id,
          parameters: { workspaceSlug: 'compute', deadlineAt, batch: input.data } },
        select: { id: true, status: true },
      });
      return { job } as const;
    }, { isolationLevel: Prisma.TransactionIsolationLevel.Serializable, maxAttempts: 6 });
    if ('error' in output) return reply.code(409).send(output);
    return reply.code(202).send(output.job);
  });

  app.post('/workspace-sessions/:id/compute-activate', {config:{ rateLimit:{max:10,timeWindow:'1 minute'} }}, async(request,reply)=>{
    const user = await identify(request,reply);
    if (!user) return;
    const {id} = ids.parse(request.params);
    if(!redis) return reply.code(503).send({error:'compute_lease_unavailable'});
    const result = await activateStagingComputeWork(db,gate,id,user.userId,redis);
    if ('error' in result) return reply.code(409).send(result);
    return result;
  });

  app.get(route, async (request, reply) => {
    const user = await identify(request, reply);
    if (!user) return;
    const { id } = ids.parse(request.params);
    const session = await db.workspaceSession.findFirst({
      where: { id, renterId: user.userId, machineId: gate.machineId, connectionType: COMPUTE_BATCH_CONNECTION },
      select:{ id: true, status: true, expiresAt: true },
    });
    if (!session) return reply.code(404).send({ error: 'compute_session_not_found' });
    const jobs = await db.job.findMany({
      where: { computeBatchSessionId: id, renterId: user.userId, type: 'COMPUTE_BATCH' },
      orderBy: { createdAt: 'desc' }, take: 12,
      select: { id: true, status: true, result: true, errorCode: true, createdAt: true,
        logs: { orderBy: { createdAt: 'desc' }, take: 10, select: { level: true, message: true } } },
    });
    return { session, jobs };
  });
}
