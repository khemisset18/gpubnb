import Fastify from 'fastify';
import { registerStagingComputeAssignments } from '../src/compute-work-assignments.js';
import { confirmComputeLocalRelease, recordComputeAgentReady, recordComputeCleanupEvidence } from '../src/compute-agent-readiness.js';
import { releaseRentalResourceAuthority } from '../src/rental-resource-authority.js';
import type { Redis } from 'ioredis';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import test from 'node:test';
import { PrismaClient } from '@prisma/client';
import { setAdmissionRegistryForTests } from '../src/admission-authority.js';
import { computeStagingGate } from '../src/compute-batch-contract.js';
import { activateStagingComputeWork } from '../src/compute-work-activation.js';
import { buildFreeComputeStagingAllocator } from '../src/free-compute-staging-allocation.js';
import { FREE_COMPUTE_ACTIVATION_GRACE_MS, setFreeRentalOptIn, persistFreeRentalRequest,
  persistFreeRentalDecision } from '../src/free-rental-request-service.js';
import { ensureCompatibleMachineWorkspace } from '../src/machine-workspace-catalog.js';
import { fixtureRegistry, loaded, seed } from './admission-fixtures.js';

const url=process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const local=process.env.NODE_ENV==='test'&&url?.hostname==='localhost';
const safe = {NODE_ENV:'test',SOLANA_CLUSTER:'devnet',ALLOW_MAINNET:'false',ESCROW_PROGRAM_ID:'NOT_DEPLOYED_YET'};

test('a configured production process cannot construct the private acceptance adapter',()=>{
  assert.equal(buildFreeComputeStagingAllocator({...safe,NODE_ENV:'production',
    STAGING_COMPUTE_MACHINE_ID:'machine',STAGING_COMPUTE_IMAGE_DIGEST:'sha256:'+'1'.repeat(64)}),undefined);
});

test('acceptance and exact allocation are atomic at 0 SOL; activation waits for independent agent readiness', {skip:!local}, async()=>{
  const db=new PrismaClient();
  const fixture=fixtureRegistry();
  const s=await seed(db,randomUUID().slice(0,8));
  const options={...safe,STAGING_COMPUTE_MACHINE_ID:s.machine.id,
    STAGING_COMPUTE_IMAGE_DIGEST:fixture.profiles.EXPERIMENTAL.images[0]!.digest};
  const real=buildFreeComputeStagingAllocator(options)!;
  const gate=computeStagingGate(options)!;
  setAdmissionRegistryForTests(loaded(fixture));
  try{
    const work=await ensureCompatibleMachineWorkspace(db,s.machine.id,'compute');
    await db.machineWorkspace.update({where:{id:work.id},data:{enabledByOwner:true}});
    await setFreeRentalOptIn(db,{actorId:s.host.id,listingId:s.listing.id,enabled:true});
    const now=Date.now(), start=now+20_000, end=start+300_000;
    const pending=await persistFreeRentalRequest(db,{
      listingId:s.listing.id,renterId:s.renter.id,durationMinutes:5,
      startsAtMs:start,expiresAtMs:start,nowMs:now,
    });
    const wrong=buildFreeComputeStagingAllocator({...options,STAGING_COMPUTE_IMAGE_DIGEST:'sha256:'+'b'.repeat(64)})!;
    await assert.rejects(()=>persistFreeRentalDecision(db,{requestId:pending.id,actorId:s.host.id,decision:'ACCEPT',nowMs:now+1},wrong),
      /free_compute_runtime_not_qualified/);
    assert.equal(await db.booking.count({where:{listingId:s.listing.id}}),0);
    const accepted=await persistFreeRentalDecision(db,{requestId:pending.id,actorId:s.host.id,decision:'ACCEPT',nowMs:now+1},real);
    assert.ok(accepted.bookingId);
    const booking=await db.booking.findUniqueOrThrow({where:{id:accepted.bookingId},
      include:{payment:true,acceleratorAllocations:true,workspaceSessions:true}});
    assert.equal(booking.payment,null);
    assert.equal(booking.depositSignature,null);
    assert.equal(booking.quotedLamports,0n);
    assert.equal(booking.endsAt.getTime(),end+FREE_COMPUTE_ACTIVATION_GRACE_MS);
    assert.equal(booking.acceleratorAllocations.length,1);
    assert.equal(booking.acceleratorAllocations[0]!.acceleratorId,s.accelerator.id);
    assert.equal(booking.acceleratorAllocations[0]!.status,'CONFIRMED');
    const session=booking.workspaceSessions[0]!;
    const api=Fastify();
    const assignmentPath=`/agent/compute/${s.machine.id}/assignments`;
    const signedPaths:string[]=[];
    registerStagingComputeAssignments(api,db,gate,async(machine,method,path,headers,raw)=>{
      signedPaths.push(`${machine}|${method}|${path}|${raw?.length}`);
      return headers['x-test-agent']==='verified-fixture';
    });
    try {
      assert.equal((await api.inject(assignmentPath)).statusCode,401);
      const assigned=await api.inject({method:'GET',url:assignmentPath,headers:{'x-test-agent':'verified-fixture'}});
      assert.equal(assigned.statusCode,200,assigned.body);
      assert.deepEqual(assigned.json().assignments,[{sessionId:session.id,phase:'PREPARING',
        admittedImageDigest:gate.digest,deadlineMs:booking.endsAt.getTime()}]);
      assert.equal(signedPaths[1],`${s.machine.id}|GET|${assignmentPath}|0`);
    } finally {await api.close();}

    const hardwareUuid='GPU-12345678-9abc-4def-b012-123456789abc';
    const resource=await db.miningResource.findUniqueOrThrow({where:{acceleratorId:s.accelerator.id}});
    assert.equal(resource.activeRentalId,session.id);
    await db.accelerator.update({where:{id:s.accelerator.id},data:{hardwareUuid}});
    const receipt={resourceId:resource.id,hardwareUuid,holderId:`rental:${session.id}`,leaseId:'gpubnb-lease-test',
      fencingToken:'1',imageDigest:gate.digest,gpuQuiescent:true as const,
      proofResult:{operation:'vector-add-i32' as const,values:[3] as [3],gpuMemoryBytes:12 as const,containerCleaned:true as const}};
    let live={leaseId:receipt.leaseId,holderId:receipt.holderId,idempotencyKey:'request-fixture',fencingToken:'1'};
    let releases=0;
    const redis={async hgetall(){return live;},async pttl(){return releases? -2:30_000;},async eval(){
      releases++;
      return releases===1?[1,'0']:[0,'MISSING'];
    }};

    assert.equal(session.status,'PREPARING');
    // No physical READY evidence. This verifies the actual API function refuses.
    const rejected=await activateStagingComputeWork(db,gate,session.id,s.renter.id,redis,new Date(start+1000));
    assert.deepEqual(rejected,{error:'compute_work_not_ready'});
    // Synthetic proof reports & Redis state; same server transition as signed production adapter.
    assert.equal(await recordComputeAgentReady(db,redis,gate,session.id,{...receipt,fencingToken:'2'}),false);
    assert.equal(await recordComputeAgentReady(db,redis,gate,session.id,{...receipt,hardwareUuid:'GPU-12345678-9abc-4def-b012-123456789aaa'}),false);
    assert.equal(await recordComputeAgentReady(db,redis,gate,session.id,receipt),true);
    assert.equal(await recordComputeAgentReady(db,redis,gate,session.id,receipt),true);
    await assert.rejects(releaseRentalResourceAuthority(db,redis as unknown as Redis,s.machine.id,session.id,[receipt]), /compute_cleanup_ack_required/);
    live={...live,fencingToken:'2'};
    assert.deepEqual(await activateStagingComputeWork(db,gate,session.id,s.renter.id,redis,new Date(start+1000)),{error:'compute_lease_unavailable'});
    live={...live,fencingToken:'1'};
    await db.machine.update({where:{id:s.machine.id},data:{lastHeartbeatAt:new Date(start+FREE_COMPUTE_ACTIVATION_GRACE_MS+1000)}});
    const late=await activateStagingComputeWork(db,gate,session.id,s.renter.id,redis,new Date(start+FREE_COMPUTE_ACTIVATION_GRACE_MS+1000));
    assert.deepEqual(late,{error:'compute_full_duration_unavailable'});
    await db.machine.update({where:{id:s.machine.id},data:{lastHeartbeatAt:new Date(now)}});
    const ready=await activateStagingComputeWork(db,gate,session.id,s.renter.id,redis,new Date(start+1000));
    assert.ok('startedAt' in ready);
    assert.equal(ready.status,'RUNNING');
    assert.equal(ready.expiresAt.getTime(),end+1000);
    const reconnect=await activateStagingComputeWork(db,gate,session.id,s.renter.id,redis,new Date(start+2000));
    assert.deepEqual(reconnect,ready);
    assert.equal(await db.payment.count({where:{bookingId:booking.id}}),0);
    const cleanup={sessionId:session.id,resourceId:receipt.resourceId,holderId:receipt.holderId,
      leaseId:receipt.leaseId,fencingToken:receipt.fencingToken,runtimeAbsent:true as const,
      sessionStorageAbsent:true as const,gpuQuiescent:true as const};
    assert.equal(await recordComputeCleanupEvidence(db,redis,gate,session.id,cleanup),false);
    await db.workspaceSession.update({where:{id:session.id},data:{status:'STOP_REQUESTED'}});
    const queued=await db.job.create({data:{bookingId:booking.id,renterId:s.renter.id,machineId:s.machine.id,
      type:'COMPUTE_BATCH',computeBatchSessionId:session.id,parameters:{}}});
    try{
      assert.equal(await recordComputeCleanupEvidence(db,redis,gate,session.id,cleanup),false);
      await db.job.update({where:{id:queued.id},data:{status:'CANCELLED'}});
      assert.equal(await recordComputeCleanupEvidence(db,redis,gate,session.id,cleanup),true);
      assert.equal((await db.workspaceSession.findUniqueOrThrow({where:{id:session.id}})).status,'STOPPING');
      assert.equal(await db.acceleratorAllocation.count({where:{bookingId:booking.id,status:'ACTIVE'}}),1);
      const confirmation={...cleanup,localClaimReleased:true as const};
      assert.deepEqual(await confirmComputeLocalRelease(db,redis,gate,session.id,{...confirmation,fencingToken:'2'}),{accepted:false});
      assert.equal(releases,0);
      assert.deepEqual(await confirmComputeLocalRelease(db,redis,gate,session.id,confirmation),
        {accepted:true,sessionId:session.id,resourceReleased:true});
      assert.equal((await db.booking.findUniqueOrThrow({where:{id:booking.id}})).status,'COMPLETED');
      assert.equal(await db.acceleratorAllocation.count({where:{bookingId:booking.id,status:'RELEASED'}}),1);
      assert.equal((await db.miningResource.findUniqueOrThrow({where:{id:resource.id}})).activeRentalId,null);
      assert.deepEqual(await confirmComputeLocalRelease(db,redis,gate,session.id,confirmation),
        {accepted:true,sessionId:session.id,resourceReleased:true});

    }finally{ await db.job.delete({where:{id:queued.id}}); }

  }finally{
    await db.freeGpuRentalRequest.deleteMany({where:{listingId:s.listing.id}});
    await s.cleanup();
    await db.$disconnect();
    setAdmissionRegistryForTests(null);
  }
});
