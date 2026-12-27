import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import test from 'node:test';
import {PrismaClient, type Prisma} from '@prisma/client';
import {admitBooking, setAdmissionRegistryForTests} from '../src/admission-authority.js';
import {
  persistFreeRentalDecision, persistFreeRentalRequest, setFreeRentalOptIn,
  type AdmitAndAllocateFreeCompute,
} from '../src/free-rental-request-service.js';
import {fixtureRegistry, loaded, seed} from './admission-fixtures.js';

const database=process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const safeLocal=process.env.NODE_ENV==='test' && database?.hostname==='localhost';

test('free consent uses real database defaults, locks and transactional rollback on an unqualified runtime', {skip:!safeLocal}, async()=>{
  const db=new PrismaClient();
  const s=await seed(db,randomUUID().slice(0,8));
  const nowMs=Date.now();
  const request = (durationMinutes: number, renterId=s.renter.id)=>persistFreeRentalRequest(db,{
    listingId:s.listing.id,renterId,nowMs,durationMinutes,
    startsAtMs:nowMs+120_000,expiresAtMs:nowMs+60_000,
  });
  const enable = (enabled:boolean, actorId=s.host.id)=>setFreeRentalOptIn(db,{listingId:s.listing.id,enabled,actorId});
  const decide = (requestId:string, decision:'ACCEPT'|'REFUSE', actorId=s.host.id, adapter?: AdmitAndAllocateFreeCompute)=>
    persistFreeRentalDecision(db,{requestId,actorId,decision,nowMs:nowMs+1_000},adapter);
  const registry=fixtureRegistry();
  setAdmissionRegistryForTests(loaded(registry));
  // Isolated fixture only, not a production admission/allocator and never exported.
  const fixtureAdapter: AdmitAndAllocateFreeCompute=async(tx:Prisma.TransactionClient,data)=>{
    const endsAt=new Date(data.endsAtMs);
    const startsAt=new Date(data.startsAtMs);
    const admissionDecisionId=await admitBooking(tx,{profile:'EXPERIMENTAL',buyerId:data.renterId,
      listingId:data.listingId,quotedLamports:0n,endsAt});
    const booking=await tx.booking.create({data:{
      buyerId:data.renterId,listingId:data.listingId,idempotencyKey:data.requestId,admissionProfile:'EXPERIMENTAL',
      admissionDecisionId,startsAt,endsAt,quotedLamports:0n,expectedSeconds:data.durationMinutes*60,status:'AWAITING_DEPOSIT',
    }});
    await tx.acceleratorAllocation.create({data:{bookingId:booking.id,acceleratorId:data.acceleratorId,startsAt,endsAt}});
    await tx.booking.update({where:{id:booking.id},data:{status:'FUNDED'}});
    return booking.id;
  };
  try{
    await assert.rejects(request(30), /free_rental_disabled/);
    await assert.rejects(enable(true,s.other.id), /owner_required/);
    await enable(true);
    await assert.rejects(request(1601), /invalid_duration/);
    const short=await request(5);
    const long=await request(1600,s.other.id);
    assert.equal(short.status,'PENDING');
    assert.equal(long.endsAt.getTime()-long.startsAt.getTime(),1600*60_000);
    assert.equal(await db.booking.count({where:{listingId:s.listing.id}}),0);
    assert.equal(await db.acceleratorAllocation.count({where:{acceleratorId:s.accelerator.id}}),0);
    await assert.rejects(decide(short.id,'ACCEPT',s.renter.id), /request_not_found/);
    await assert.rejects(decide(short.id,'ACCEPT'), /free_compute_runtime_not_qualified/);
    await assert.rejects(decide(short.id,'ACCEPT',s.host.id,async()=> 'not-a-booking'), /invalid_free_rental_booking/);
    assert.equal((await db.freeGpuRentalRequest.findUniqueOrThrow({where:{id:short.id}})).status,'PENDING');
    const conflictingDecisions=await Promise.allSettled([decide(short.id,'REFUSE'),decide(short.id,'REFUSE')]);
    assert.equal(conflictingDecisions.filter(x=>x.status==='fulfilled').length,1);
    assert.equal(conflictingDecisions.filter(x=>x.status==='rejected').length,1);
    assert.equal((await db.freeGpuRentalRequest.findUniqueOrThrow({where:{id:short.id}})).bookingId,null);
    await enable(false);
    await assert.rejects(decide(long.id,'ACCEPT',s.host.id,fixtureAdapter), /free_rental_disabled/);
    await enable(true);
    const concurrent=await request(30);
    const attempts=await Promise.allSettled([
      decide(long.id,'ACCEPT',s.host.id,fixtureAdapter),
      decide(concurrent.id,'ACCEPT',s.host.id,fixtureAdapter),
    ]);
    const result=attempts.find(a=>a.status==='fulfilled');
    assert.ok(result?.status==='fulfilled');
    assert.equal(attempts.filter(x=>x.status==='rejected').length,1);
    assert.match(String((attempts.find(x=>x.status==='rejected') as PromiseRejectedResult).reason), /time_slot_unavailable/);
    assert.equal(result.value.status,'ACCEPTED');
    assert.ok(result.value.bookingId);
    const booking=await db.booking.findUniqueOrThrow({where:{id:result.value.bookingId},include:{payment:true}});
    assert.equal(booking.payment,null);
    assert.equal(booking.depositSignature,null);
    assert.equal(booking.escrowAddress,null);
    assert.equal(booking.quotedLamports,0n);
    assert.equal(await db.booking.count({where:{listingId:s.listing.id}}),1);
    assert.equal(await db.acceleratorAllocation.count({where:{acceleratorId:s.accelerator.id,status:'CONFIRMED'}}),1);
    await assert.rejects(db.freeGpuRentalRequest.create({data:{
      listingId:s.listing.id,ownerId:s.host.id,renterId:s.renter.id,durationMinutes:5,
      requestedAt:new Date(nowMs),startsAt:new Date(nowMs+10_000),endsAt:new Date(nowMs+310_000),
      expiresAt:new Date(nowMs+5_000),status:'ACCEPTED',decidedBy:s.host.id,decidedAt:new Date(nowMs+1_000),
    }}), /FreeGpuRentalRequest_decision/);
  }finally{
    await db.freeGpuRentalRequest.deleteMany({where:{listingId:s.listing.id}});
    await s.cleanup();
    setAdmissionRegistryForTests(null);
    await db.$disconnect();
  }
});
