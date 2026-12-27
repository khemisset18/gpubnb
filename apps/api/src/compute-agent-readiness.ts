import { createHash } from 'node:crypto';
import { Prisma, type PrismaClient } from '@prisma/client';
import type { FastifyInstance, FastifyRequest } from 'fastify';
import { z } from 'zod';
import { assertBookingStillAdmitted, AdmissionDeniedError } from './admission-authority.js';
import { runBookingTransaction } from './booking-transaction-retry.js';
import { COMPUTE_BATCH_CONNECTION, computeStagingGate } from './compute-batch-contract.js';
import { readResourceLease, type ResourceLeaseRedis, type ResourceLeaseSnapshot } from './resource-lease.js';

type Gate = NonNullable<ReturnType<typeof computeStagingGate>>;
const safeId = z.string().regex(/^[A-Za-z0-9][A-Za-z0-9:._-]{7,191}$/);
const token = z.string().regex(/^[1-9]\d{0,18}$/);
const digest = z.string().regex(/^sha256:[a-f0-9]{64}$/);
export const computeReadyReceipt = z.object({
  resourceId: safeId, hardwareUuid: z.string().regex(/^GPU-[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}$/),
  holderId: safeId, leaseId: safeId, fencingToken: token, imageDigest: digest,
  gpuQuiescent: z.literal(true),
  proofResult: z.object({ operation: z.literal('vector-add-i32'), values: z.tuple([z.literal(3)]),
    gpuMemoryBytes: z.literal(12), containerCleaned: z.literal(true) }).strict(),
}).strict();
type Receipt = z.infer<typeof computeReadyReceipt>;
type Auth = (machineId: string, method: string, path: string, headers: FastifyRequest['headers'], rawBody: FastifyRequest['rawBody']) => Promise<unknown>;

function binding(lease: Pick<ResourceLeaseSnapshot,'resourceId'|'holderId'|'leaseId'|'fencingToken'>) {
  return createHash('sha256').update(JSON.stringify([lease.resourceId, lease.holderId, lease.leaseId, lease.fencingToken])).digest('hex');
}

export async function assertCurrentComputeReadyFence(
  redis: ResourceLeaseRedis, sessionId: string, resourceId: string, savedBinding: string,
) {
  const lease = await readResourceLease(redis, resourceId);
  return !!lease && lease.ttlMs > 3000 && lease.holderId === `rental:${sessionId}` && binding(lease) === savedBinding;
}

export async function recordComputeAgentReady(
  db: Pick<PrismaClient,'$transaction'>, redis: ResourceLeaseRedis, gate: Gate, sessionId: string, receipt: Receipt,
) {
  if (receipt.imageDigest !== gate.digest || receipt.holderId !== `rental:${sessionId}`) return false;
  return runBookingTransaction(db, async tx => {
    const now = new Date();
    const row = await tx.workspaceSession.findFirst({
      where: { id: sessionId, machineId: gate.machineId, status: { in: ['PREPARING','READY'] },
        connectionType: COMPUTE_BATCH_CONNECTION, expiresAt: { gt: now },
        machine: { connectivity: 'ONLINE', moderationStatus: 'CLEAR', lastHeartbeatAt: { gte: new Date(now.getTime()-60_000) } },
        machineWorkspace: { workspace: { slug: 'compute' } },
        admissionDecision: { scope: 'LAUNCH', workspaceSlug: 'compute', imageDigest: gate.digest,
          revokedAt: null, expiresAt: { gt: now } },
        booking: { status: 'FUNDED', quotedLamports: 0n, escrowAddress: null, depositSignature: null,
          admissionProfile: 'EXPERIMENTAL' } },
      select:{ id:true, bookingId:true, status:true, preparationStep:true, connectionMetadata:true },
    });
    if (!row) return false;
    await assertBookingStillAdmitted(tx, row.bookingId);
    const allocation = await tx.acceleratorAllocation.findMany({
      where: { bookingId: row.bookingId, status: 'CONFIRMED', endsAt: { gt: now },
        accelerator: { machineId: gate.machineId, moderationStatus: 'CLEAR',
          miningResource: { id: receipt.resourceId, machineId: gate.machineId, kind: 'GPU', enabled: true, quarantined: false } } },
      select: { accelerator: { select: { hardwareUuid: true } } }, take:2,
    });
    if (allocation.length !== 1 || allocation[0]!.accelerator.hardwareUuid.toLowerCase() !== receipt.hardwareUuid.toLowerCase()) return false;
    const leaseBinding = binding(receipt);
    if (!await assertCurrentComputeReadyFence(redis, sessionId, receipt.resourceId, leaseBinding)) return false;
    if (row.status === 'READY') {
      const current = row.connectionMetadata;
      return row.preparationStep === 'COMPUTE_BATCH_READY' && !!current && typeof current === 'object'
        && !Array.isArray(current) && current.leaseBinding === leaseBinding;
    }
    const changed = await tx.workspaceSession.updateMany({
      where:{id:row.id,status:'PREPARING',preparationStep:'WAITING_FOR_SEPARATE_GPU_PROOF'},
      data:{status:'READY',preparationStep:'COMPUTE_BATCH_READY',readyAt:now,preparationCompletedAt:now,
        preparationProgress:100,connectionMetadata:{computeResourceId:receipt.resourceId,leaseBinding}},
    });
    return changed.count === 1;
  }, { isolationLevel: Prisma.TransactionIsolationLevel.Serializable, maxAttempts: 6 });
}

export function registerComputeAgentReadiness(
  app: FastifyInstance, db: PrismaClient, redis: ResourceLeaseRedis, gate: Gate, authenticate: Auth,
) {
  app.post('/agent/compute/:machineId/sessions/:sessionId/ready', {
    bodyLimit:4096, config:{rateLimit:{max:20,timeWindow:'1 minute'}},
  }, async(request,reply)=>{
    const {machineId,sessionId}=z.object({machineId:z.string().cuid(), sessionId:z.string().cuid()}).parse(request.params);
    const path=`/agent/compute/${machineId}/sessions/${sessionId}/ready`;
    if(machineId!==gate.machineId || !await authenticate(machineId,'POST',path,request.headers,request.rawBody)){
      return reply.code(401).send({error:'invalid_agent_request'});
    }
    const body=computeReadyReceipt.safeParse(request.body);
    if(!body.success) return reply.code(400).send({error:'invalid_compute_readiness'});
    try {
      if(!await recordComputeAgentReady(db,redis,gate,sessionId,body.data)) return reply.code(409).send({error:'compute_readiness_not_accepted'});
      return {accepted:true,sessionId};
    } catch (error) {
      if(error instanceof AdmissionDeniedError) return reply.code(409).send({error:'compute_readiness_not_accepted'});
      throw error;
    }
  });
  app.post('/agent/compute/:machineId/sessions/:sessionId/cleanup', {
    bodyLimit:4096, config:{rateLimit:{max:20,timeWindow:'1 minute'}},
  }, async(request,reply)=>{
    const {machineId,sessionId}=z.object({machineId:z.string().cuid(),sessionId:z.string().cuid()}).parse(request.params);
    const path=`/agent/compute/${machineId}/sessions/${sessionId}/cleanup`;
    if(machineId!==gate.machineId||!await authenticate(machineId,'POST',path,request.headers,request.rawBody)){
      return reply.code(401).send({error:'invalid_agent_request'});
    }
    const body=computeCleanupReceipt.safeParse(request.body);
    if(!body.success)return reply.code(400).send({error:'invalid_compute_cleanup'});
    if(!await recordComputeCleanupEvidence(db,redis,gate,sessionId,body.data)){
      return reply.code(409).send({error:'compute_cleanup_not_accepted'});
    }
    return {accepted:true,sessionId,resourceReleased:false};
  });
}

export const computeCleanupReceipt = z.object({
  sessionId:z.string().cuid(), resourceId:safeId, holderId:safeId, leaseId:safeId, fencingToken:token,
  runtimeAbsent:z.literal(true), sessionStorageAbsent:z.literal(true), gpuQuiescent:z.literal(true),
}).strict();
type CleanupReceipt = z.infer<typeof computeCleanupReceipt>;

/** First phase only: accept signed evidence, but retain both allocation and fence. */
export async function recordComputeCleanupEvidence(
  db: Pick<PrismaClient,'$transaction'>, redis: ResourceLeaseRedis, gate: Gate, sessionId: string, receipt: CleanupReceipt,
) {
  if(receipt.sessionId!==sessionId || receipt.holderId!==`rental:${sessionId}`) return false;
  return runBookingTransaction(db,async tx=>{
    const row=await tx.workspaceSession.findFirst({
      where:{id:sessionId,machineId:gate.machineId,connectionType:COMPUTE_BATCH_CONNECTION,
        status:{in:['STOP_REQUESTED','STOPPING']}},
      select:{id:true,connectionMetadata:true},
    });
    const metadata=row?.connectionMetadata;
    if(!row||!metadata||typeof metadata!=='object'||Array.isArray(metadata)
        ||metadata.computeResourceId!==receipt.resourceId||metadata.leaseBinding!==binding(receipt)) return false;
    // A runtime start may have been queued before dispatch closed. Do not
    // approve cleanup until every job is terminal (including cancellation).
    const alive=await tx.job.count({where:{computeBatchSessionId:row.id,status:{in:[
      'QUEUED','ASSIGNED','DOWNLOADING','PREPARING','RUNNING','UPLOADING_RESULTS','CANCEL_REQUESTED',
    ]}}});
    if(alive||!await assertCurrentComputeReadyFence(redis,sessionId,receipt.resourceId,binding(receipt))) return false;
    const updated=await tx.workspaceSession.updateMany({
      where:{id:row.id,status:{in:['STOP_REQUESTED','STOPPING']}},
      data:{status:'STOPPING',preparationStep:'COMPUTE_CLEANUP_EVIDENCE_RECEIVED',
        connectionMetadata:{...metadata,computeCleanupEvidenceAccepted:true}},
    });
    return updated.count===1;
  },{isolationLevel:Prisma.TransactionIsolationLevel.Serializable,maxAttempts:6});
}
