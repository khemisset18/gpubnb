import { createHash } from 'node:crypto';
import { Prisma, type PrismaClient } from '@prisma/client';
import type { FastifyInstance, FastifyRequest } from 'fastify';
import { z } from 'zod';
import { assertBookingStillAdmitted, AdmissionDeniedError } from './admission-authority.js';
import { runBookingTransaction } from './booking-transaction-retry.js';
import { COMPUTE_BATCH_CONNECTION, computeStagingGate } from './compute-batch-contract.js';
import { readResourceLease, releaseResourceLease, type ResourceLeaseRedis, type ResourceLeaseSnapshot } from './resource-lease.js';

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
  redis: ResourceLeaseRedis, sessionId: string, resourceId: string, savedBinding: string, minimumTtlMs = 3000,
) {
  const lease = await readResourceLease(redis, resourceId);
  return !!lease && lease.ttlMs > minimumTtlMs && lease.holderId === `rental:${sessionId}` && binding(lease) === savedBinding;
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
          miningResource: { id: receipt.resourceId, machineId: gate.machineId, kind: 'GPU', enabled: true, quarantined: false, activeRentalId: sessionId } } },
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
    if(changed.count!==1)return false;
    await tx.miningResource.updateMany({where:{id:receipt.resourceId,activeRentalId:sessionId},
      data:{runtimeState:'RENTAL_BLOCKED'}});
    return true;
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
  app.post('/agent/compute/:machineId/sessions/:sessionId/release-confirmed', {
    bodyLimit:4096, config:{rateLimit:{max:20,timeWindow:'1 minute'}},
  }, async(request,reply)=>{
    const {machineId,sessionId}=z.object({machineId:z.string().cuid(),sessionId:z.string().cuid()}).parse(request.params);
    const path=`/agent/compute/${machineId}/sessions/${sessionId}/release-confirmed`;
    if(machineId!==gate.machineId||!await authenticate(machineId,'POST',path,request.headers,request.rawBody)){
      return reply.code(401).send({error:'invalid_agent_request'});
    }
    const body=computeReleaseConfirmation.safeParse(request.body);
    if(!body.success)return reply.code(400).send({error:'invalid_compute_release_confirmation'});
    const result=await confirmComputeLocalRelease(db,redis,gate,sessionId,body.data);
    if(!result.accepted)return reply.code(409).send({error:'compute_release_not_accepted'});
    return result;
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
    if(!row)return false;
    // The proof is bound to the lease this session holds NOW (checked below), which
    // may be newer than the READY one after an agent outage, or the first one if the
    // session was stopped before READY. The card must be the one held for it.
    const saved=row.connectionMetadata;
    const metadata=saved&&typeof saved==='object'&&!Array.isArray(saved)?saved:{};
    if(metadata.computeResourceId!==undefined&&metadata.computeResourceId!==receipt.resourceId)return false;
    if(await tx.miningResource.count({where:{id:receipt.resourceId,machineId:gate.machineId,activeRentalId:sessionId}})!==1)return false;
    // A runtime start may have been queued before dispatch closed. Do not
    // approve cleanup until every job is terminal (including cancellation).
    const alive=await tx.job.count({where:{computeBatchSessionId:row.id,status:{in:[
      'QUEUED','ASSIGNED','DOWNLOADING','PREPARING','RUNNING','UPLOADING_RESULTS','CANCEL_REQUESTED',
    ]}}});
    if(alive||!await assertCurrentComputeReadyFence(redis,sessionId,receipt.resourceId,binding(receipt))) return false;
    const updated=await tx.workspaceSession.updateMany({
      where:{id:row.id,status:{in:['STOP_REQUESTED','STOPPING']}},
      data:{status:'STOPPING',preparationStep:'COMPUTE_CLEANUP_EVIDENCE_RECEIVED',
        connectionMetadata:{...metadata,computeResourceId:receipt.resourceId,leaseBinding:binding(receipt),
          computeCleanupEvidenceAccepted:true}},
    });
    return updated.count===1;
  },{isolationLevel:Prisma.TransactionIsolationLevel.Serializable,maxAttempts:6});
}

export const computeReleaseConfirmation=computeCleanupReceipt.extend({localClaimReleased:z.literal(true)});
type ReleaseConfirmation=z.infer<typeof computeReleaseConfirmation>;

export async function confirmComputeLocalRelease(
  db:Pick<PrismaClient,'$transaction'>,redis:ResourceLeaseRedis,gate:Gate,sessionId:string,receipt:ReleaseConfirmation,
){
  if(receipt.sessionId!==sessionId||receipt.holderId!==`rental:${sessionId}`)return {accepted:false} as const;
  const accepted=await runBookingTransaction(db,async tx=>{
    const row=await tx.workspaceSession.findFirst({
      where:{id:sessionId,machineId:gate.machineId,connectionType:COMPUTE_BATCH_CONNECTION,status:{in:['STOPPING','COMPLETED']}},
      select:{id:true,bookingId:true,status:true,connectionMetadata:true},
    });
    const metadata=row?.connectionMetadata;
    if(!row||!metadata||typeof metadata!=='object'||Array.isArray(metadata)
        ||metadata.computeResourceId!==receipt.resourceId||metadata.leaseBinding!==binding(receipt)
        ||metadata.computeCleanupEvidenceAccepted!==true)return false;
    if(row.status==='COMPLETED')return metadata.computeLocalReleaseConfirmed===true;
    // The accepted evidence is already bound to this exact receipt. The lease may
    // have expired or been renewed for this same session meanwhile; anyone else's refuses.
    const lease=await readResourceLease(redis,receipt.resourceId);
    if(lease&&lease.holderId!==`rental:${sessionId}`)return false;
    if(await tx.job.count({where:{computeBatchSessionId:row.id,status:{in:[
      'QUEUED','ASSIGNED','DOWNLOADING','PREPARING','RUNNING','UPLOADING_RESULTS','CANCEL_REQUESTED',
    ]}}}))return false;
    const now=new Date();
    const update=await tx.booking.updateMany({where:{id:row.bookingId,quotedLamports:0n,escrowAddress:null,
      depositSignature:null,status:{in:['FUNDED','ACTIVE','DEGRADED']}},data:{status:'COMPLETED'}});
    if(update.count!==1)return false;
    const cleared=await tx.miningResource.updateMany({where:{id:receipt.resourceId,activeRentalId:sessionId,
      machineId:gate.machineId,quarantined:false},data:{activeRentalId:null,runtimeState:'STOPPED'}});
    if(cleared.count!==1)throw new Error('compute_rental_resource_conflict');
    await tx.workspaceSession.update({where:{id:row.id},data:{status:'COMPLETED',endedAt:now,
      preparationStep:'COMPUTE_LOCAL_RELEASE_CONFIRMED',connectionMetadata:{...metadata,computeLocalReleaseConfirmed:true}}});
    return true;
  },{isolationLevel:Prisma.TransactionIsolationLevel.Serializable,maxAttempts:6});
  if(!accepted)return {accepted:false} as const;

  // PostgreSQL has durable, authenticated confirmation of a clean local release.
  // Delete only the OLD redis lease by CAS AFTER committing, never a new holder.
  // A dropped reply is retryable. If Redis loses this lease first, no evidence is
  // fabricated: this branch is reachable only after the above committed receipt.
  try{
    const released=await releaseResourceLease(redis,receipt);
    return {accepted:true,sessionId,resourceReleased:released.accepted||released.reason==='MISSING'} as const;
  }catch{
    return {accepted:true,sessionId,resourceReleased:false} as const;
  }
}
