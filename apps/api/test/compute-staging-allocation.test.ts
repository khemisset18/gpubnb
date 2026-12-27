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
    assert.equal(session.status,'PREPARING');
    // No physical READY evidence. This verifies the actual API function refuses.
    const rejected=await activateStagingComputeWork(db,gate,session.id,s.renter.id,new Date(start+1000));
    assert.deepEqual(rejected,{error:'compute_work_not_ready'});
    // Explicit synthetic readiness in PostgreSQL for transition coverage only.
    await db.workspaceSession.update({where:{id:session.id},data:{status:'READY',preparationStep:'COMPUTE_BATCH_READY'}});
    await db.machine.update({where:{id:s.machine.id},data:{lastHeartbeatAt:new Date(start+121_000)}});
    const late=await activateStagingComputeWork(db,gate,session.id,s.renter.id,new Date(start+121_000));
    assert.deepEqual(late,{error:'compute_full_duration_unavailable'});
    await db.machine.update({where:{id:s.machine.id},data:{lastHeartbeatAt:new Date(now)}});
    const ready=await activateStagingComputeWork(db,gate,session.id,s.renter.id,new Date(start+1000));
    assert.ok('startedAt' in ready);
    assert.equal(ready.status,'RUNNING');
    assert.equal(ready.expiresAt.getTime(),end+1000);
    const reconnect=await activateStagingComputeWork(db,gate,session.id,s.renter.id,new Date(start+2000));
    assert.deepEqual(reconnect,ready);
    assert.equal(await db.payment.count({where:{bookingId:booking.id}}),0);
  }finally{
    await db.freeGpuRentalRequest.deleteMany({where:{listingId:s.listing.id}});
    await s.cleanup();
    await db.$disconnect();
    setAdmissionRegistryForTests(null);
  }
});
