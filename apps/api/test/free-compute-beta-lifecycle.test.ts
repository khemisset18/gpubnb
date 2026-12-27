import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import test from 'node:test';
import { PrismaClient } from '@prisma/client';
import { admitBooking, admitLaunch, setAdmissionRegistryForTests } from '../src/admission-authority.js';
import { EvidenceStore, bookingData, fixtureRegistry, loaded, seed } from './admission-fixtures.js';

const database=process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const local=process.env.NODE_ENV==='test' && database?.hostname==='localhost';

test('free Compute allocates a 30-minute reservation and releases it after the bounded proof without a Developer handoff', {skip:!local}, async()=>{
  process.env.REDIS_URL='redis://localhost:6379';
  process.env.SESSION_SECRET='test-session-secret-0123456789abcdef';
  process.env.INTERNAL_SERVICE_TOKEN='test-internal-token-0123456789abcdef';
  process.env.PLATFORM_WALLET='11111111111111111111111111111111';
  process.env.ALLOW_MAINNET='false';
  process.env.SOLANA_CLUSTER='devnet';
  process.env.ESCROW_PROGRAM_ID='NOT_DEPLOYED_YET';
  process.env.BETA_TEST_DEV_BYPASS='true';
  const {reconcileDevelopmentBookings}=await import('../src/dev-booking-reconciler.js');
  const {completeGpuProofJob}=await import('../src/gpu-proof-completion.js');
  const {allocateBookingResources}=await import('../src/resource-allocation-service.js');
  const {ensureCompatibleMachineWorkspace}=await import('../src/machine-workspace-catalog.js');
  const db=new PrismaClient();
  const suffix=randomUUID().slice(0,8);
  const registry=fixtureRegistry(new EvidenceStore());
  const imageDigest=registry.profiles.EXPERIMENTAL.images[0]!.digest;
  const s=await seed(db,suffix);
  setAdmissionRegistryForTests(loaded(registry));
  try{
    const compute=await ensureCompatibleMachineWorkspace(db,s.machine.id,'compute');
    await db.machineWorkspace.update({where:{id:compute.id},data:{enabledByOwner:true}});
    const startsAt=new Date();
    const endsAt=new Date(startsAt.getTime()+1_800_000);
    const booking=await db.$transaction(async tx=>{
      const admissionDecisionId=await admitBooking(tx,{profile:'EXPERIMENTAL',buyerId:s.renter.id,listingId:s.listing.id,quotedLamports:0n,endsAt,freeComputeBeta:{imageDigest}});
      return tx.booking.create({data:bookingData(s,suffix,{startsAt,endsAt,expectedSeconds:1800,quotedLamports:0n,admissionProfile:'EXPERIMENTAL',admissionDecisionId})});
    });
    await allocateBookingResources(db,{bookingId:booking.id,buyerId:s.renter.id});
    await reconcileDevelopmentBookings(db);
    const funded=await db.booking.findUniqueOrThrow({where:{id:booking.id},include:{payment:true}});
    assert.equal(funded.status,'FUNDED');
    assert.equal(funded.quotedLamports,0n);
    assert.equal(funded.payment?.grossLamports,0n);
    assert.match(funded.depositSignature??'',/^dev-bypass:/);
    assert.equal(funded.endsAt.getTime(),endsAt.getTime());
    const launchId=await admitLaunch(db,{bookingId:booking.id,machineWorkspaceId:compute.id});
    const launch=await db.admissionDecision.findUniqueOrThrow({where:{id:launchId}});
    assert.equal(launch.imageDigest,imageDigest);
    assert.equal(launch.workspaceSlug,'compute');
    // Simulate the already-verified proof callback only. Physical CUDA and signed
    // jobs are deliberately not claimed as exercised by this PostgreSQL fixture.
    const final=await completeGpuProofJob(db,booking.id,s.machine.id);
    assert.equal(final.changed,true);
    assert.equal(final.developerPreparationQueued,false);
    assert.equal(final.bookingStatus,'COMPLETED');
    assert.equal(await db.acceleratorAllocation.count({where:{bookingId:booking.id,status:'RELEASED'}}),1);
  }finally{
    setAdmissionRegistryForTests(null);
    await s.cleanup();
    await db.$disconnect();
  }
});
