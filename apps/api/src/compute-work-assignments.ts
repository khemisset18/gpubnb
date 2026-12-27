import { enterQuarantine } from './quarantine-service.js';
import { Prisma, type PrismaClient } from '@prisma/client';
import type { FastifyInstance, FastifyRequest } from 'fastify';
import { z } from 'zod';
import { COMPUTE_BATCH_CONNECTION, computeStagingGate } from './compute-batch-contract.js';
import { assertCurrentComputeReadyFence } from './compute-agent-readiness.js';
import { FREE_COMPUTE_ACTIVATION_GRACE_MS } from './free-rental-request-service.js';
import type { ResourceLeaseRedis } from './resource-lease.js';
import { runBookingTransaction } from './booking-transaction-retry.js';

type Gate = NonNullable<ReturnType<typeof computeStagingGate>>;
type Auth = (machineId:string,method:string,path:string,headers:FastifyRequest['headers'],rawBody:FastifyRequest['rawBody']) => Promise<unknown>;

export async function reconcileStagingComputeStops(db:Pick<PrismaClient,'$transaction'>,gate:Gate,now=new Date()){
  return runBookingTransaction(db,async tx=>{
    const candidates=await tx.workspaceSession.findMany({
      where:{machineId:gate.machineId,connectionType:COMPUTE_BATCH_CONNECTION,
        status:{in:['PREPARING','READY','RUNNING','STOP_REQUESTED']},
        OR:[{status:'STOP_REQUESTED'},{expiresAt:{lte:now}},
          // Never opened: the full duration no longer fits, so give the card back now.
          {status:{in:['PREPARING','READY']},booking:{startsAt:{lte:new Date(now.getTime()-FREE_COMPUTE_ACTIVATION_GRACE_MS)}}},
          {machine:{connectivity:'OFFLINE'}},{admissionDecision:{revokedAt:{not:null}}}]},
      take:40,orderBy:{expiresAt:'asc'},select:{id:true,status:true},
    });
    let count=0;
    for(const row of candidates){
      const changed=await tx.workspaceSession.updateMany({where:{id:row.id,status:row.status},
        data:{status:'STOPPING',preparationStep:'COMPUTE_DISPATCH_CLOSED'}});
      if(!changed.count)continue;
      count++;
      await tx.job.updateMany({where:{computeBatchSessionId:row.id,status:'QUEUED'},data:{status:'CANCELLED',finishedAt:now}});
      await tx.job.updateMany({where:{computeBatchSessionId:row.id,status:{in:['ASSIGNED','DOWNLOADING','PREPARING','RUNNING','UPLOADING_RESULTS']}},
        data:{status:'CANCEL_REQUESTED',cancelRequestedAt:now}});
    }
    // A disconnected host may never submit clean quiescence. Leave the durable
    // rental hold intact and quarantine instead of letting the time slot free it.
    // The session stays STOPPING: when the agent comes back (a PC that slept, for
    // example) it can still prove the cleanup and return the card. The machine
    // itself stays quarantined until the owner's diagnostic clears it.
    const orphan=await tx.workspaceSession.findFirst({
      where:{machineId:gate.machineId,connectionType:COMPUTE_BATCH_CONNECTION,status:'STOPPING',
        preparationStep:{not:'COMPUTE_CLEANUP_UNVERIFIED'},
        expiresAt:{lte:new Date(now.getTime()-600_000)}},
      select:{id:true},
    });
    if(orphan){
      await enterQuarantine(tx,{machineId:gate.machineId,reasonCode:'WORKSPACE_CLEANUP_FAILED',
        reason:'La session Compute a expiré sans confirmation de restitution.',details:{sessionId:orphan.id},
        source:'compute-work-expiration',now});
      await tx.workspaceSession.updateMany({where:{id:orphan.id,status:'STOPPING'},
        data:{preparationStep:'COMPUTE_CLEANUP_UNVERIFIED'}});
    }
    return count; // The booking allocation is deliberately untouched.
  },{isolationLevel:Prisma.TransactionIsolationLevel.Serializable,maxAttempts:6});
}

/** READY was proven under one exact lease. If the agent was away long enough to lose
 * it, ask for the whole proof again instead of leaving a session nobody can open. */
async function requireFreshProofAfterLostLease(db:PrismaClient,gate:Gate,redis:ResourceLeaseRedis,now:Date){
  const ready=await db.workspaceSession.findMany({where:{machineId:gate.machineId,connectionType:COMPUTE_BATCH_CONNECTION,
    status:'READY',expiresAt:{gt:now}},select:{id:true,connectionMetadata:true},take:20});
  for(const row of ready){
    const meta=row.connectionMetadata;
    if(meta&&typeof meta==='object'&&!Array.isArray(meta)&&typeof meta.computeResourceId==='string'
        &&typeof meta.leaseBinding==='string'
        &&await assertCurrentComputeReadyFence(redis,row.id,meta.computeResourceId,meta.leaseBinding,0))continue;
    await db.workspaceSession.updateMany({where:{id:row.id,status:'READY'},
      data:{status:'PREPARING',preparationStep:'WAITING_FOR_SEPARATE_GPU_PROOF',readyAt:null}});
  }
}

export function registerStagingComputeAssignments(app:FastifyInstance,db:PrismaClient,gate:Gate,authenticate:Auth,redis?:ResourceLeaseRedis){
  app.get('/agent/compute/:machineId/assignments',{config:{rateLimit:{max:90,timeWindow:'1 minute'}}},async(req,reply)=>{
    const {machineId}=z.object({machineId:z.string().cuid()}).parse(req.params);
    const path=`/agent/compute/${machineId}/assignments`;
    if(machineId!==gate.machineId||!await authenticate(machineId,'GET',path,req.headers,req.rawBody??Buffer.alloc(0))){
      return reply.code(401).send({error:'invalid_agent_request'});
    }
    const now=new Date();
    await reconcileStagingComputeStops(db,gate,now);
    if(redis)await requireFreshProofAfterLostLease(db,gate,redis,now);
    const rows=await db.workspaceSession.findMany({
      where:{machineId,connectionType:COMPUTE_BATCH_CONNECTION,
        OR:[
          {status:'STOPPING'},
          {status:{in:['PREPARING','READY','RUNNING']},expiresAt:{gt:now},
            admissionDecision:{scope:'LAUNCH',workspaceSlug:'compute',imageDigest:gate.digest,revokedAt:null,expiresAt:{gt:now}},
            booking:{quotedLamports:0n,escrowAddress:null,depositSignature:null,
              admissionProfile:'EXPERIMENTAL',status:{in:['FUNDED','ACTIVE']},
              startsAt:{lte:new Date(now.getTime()+300_000)},endsAt:{gt:now}}},
        ]},
      select:{id:true,status:true,expiresAt:true},take:20,orderBy:{expiresAt:'asc'},
    });
    return {assignments:rows.map(row=>({sessionId:row.id,phase:row.status,
      admittedImageDigest:gate.digest,deadlineMs:row.expiresAt.getTime()}))};
  });
}
