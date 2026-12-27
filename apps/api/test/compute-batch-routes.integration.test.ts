import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import test from 'node:test';
import Fastify from 'fastify';
import { PrismaClient } from '@prisma/client';
import { registerComputeBatchRoutes } from '../src/compute-batch-routes.js';
import { registerFreeRentalRequestRoutes } from '../src/free-rental-request-routes.js';
import { sweepStaleJobs } from '../src/job-staleness-sweep.js';
import { claimNextAgentJob } from '../src/agent-job-claim.js';
import { admitBooking, admitLaunch, setAdmissionRegistryForTests } from '../src/admission-authority.js';
import { allocateBookingResources } from '../src/resource-allocation-service.js';
import { ensureCompatibleMachineWorkspace } from '../src/machine-workspace-catalog.js';
import { bookingData, fixtureRegistry, loaded, seed } from './admission-fixtures.js';

const dbConfig=process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const local=process.env.NODE_ENV==='test'&&dbConfig?.hostname==='localhost';

test('private HTTP creates a free request but cannot accept with no qualified adapter', {skip:!local}, async()=>{
  const db=new PrismaClient();
  const s=await seed(db,randomUUID().slice(0,8));
  const app=Fastify();
  registerFreeRentalRequestRoutes(app,db,async(req,reply)=>{
    const userId=req.headers['x-test-user'];
    if(typeof userId!=='string'){ await reply.code(401).send();return null; }
    return {userId};
  },s.machine.id);
  const headers=(user:string)=>({'x-test-user':user});
  try{
    const opt=await app.inject({method:'PUT',url:`/staging/free-rental-listings/${s.listing.id}/opt-in`,headers:headers(s.host.id),payload:{enabled:true}});
    assert.equal(opt.statusCode,200,opt.body);
    const submit=await app.inject({method:'POST',url:`/staging/free-rental-listings/${s.listing.id}/requests`,headers:headers(s.renter.id),
      payload:{durationMinutes:1600,startsAt:new Date(Date.now()+60_000).toISOString()}});
    assert.equal(submit.statusCode,201,submit.body);
    const id=submit.json().id;
    const outsider=await app.inject({method:'GET',url:'/staging/free-rental-requests',headers:headers(s.other.id)});
    assert.deepEqual(outsider.json().requests,[]);
    const accept=await app.inject({method:'POST',url:`/staging/free-rental-requests/${id}/decision`,headers:headers(s.host.id),payload:{decision:'ACCEPT'}});
    assert.equal(accept.statusCode,409);
    assert.deepEqual(accept.json(),{error:'free_compute_runtime_not_qualified'});
    assert.equal(await db.booking.count({where:{listingId:s.listing.id}}),0);
    const refuse=await app.inject({method:'POST',url:`/staging/free-rental-requests/${id}/decision`,headers:headers(s.host.id),payload:{decision:'REFUSE'}});
    assert.equal(refuse.statusCode,200,refuse.body);
    assert.equal(refuse.json().status,'REFUSED');
  }finally{
    await app.close();
    await db.freeGpuRentalRequest.deleteMany({where:{listingId:s.listing.id}});
    await s.cleanup();
    await db.$disconnect();
  }
});

test('private HTTP queues a batch only for the already active test work session and claim is gated', {skip:!local}, async()=>{
  const db=new PrismaClient();
  const suffix=randomUUID().slice(0,8);
  const s=await seed(db,suffix);
  const fixture=fixtureRegistry();
  const digest=fixture.profiles.EXPERIMENTAL.images[0]!.digest;
  setAdmissionRegistryForTests(loaded(fixture));
  const app=Fastify();
  const flags={machineId:s.machine.id,digest};
  registerComputeBatchRoutes(app,db,async(req,reply)=>{
    const userId=req.headers['x-test-user'];
    if(typeof userId!=='string'){ await reply.code(401).send();return null; }
    return {userId};
  },flags);
  try{
    // Deliberately synthetic active separate session: this fixture is NOT evidence that
    // the real agent prepared/activated a work session or that the GPU has run a job.
    const startsAt=new Date(Date.now()-1000),endsAt=new Date(Date.now()+300_000);
    const admissionDecisionId=await admitBooking(db,{profile:'EXPERIMENTAL',buyerId:s.renter.id,listingId:s.listing.id,
      quotedLamports:0n,endsAt,freeComputeBeta:{imageDigest:digest}});
    const booking=await db.booking.create({data:bookingData(s,suffix,{startsAt,endsAt,quotedLamports:0n,
      admissionProfile:'EXPERIMENTAL',admissionDecisionId,expectedSeconds:300})});
    await allocateBookingResources(db,{bookingId:booking.id,buyerId:s.renter.id});
    await db.booking.update({where:{id:booking.id},data:{status:'ACTIVE',workspaceActivatedAt:startsAt}});
    const compute=await ensureCompatibleMachineWorkspace(db,s.machine.id,'compute');
    const launch=await admitLaunch(db,{bookingId:booking.id,machineWorkspaceId:compute.id});
    const session=await db.workspaceSession.create({data:{bookingId:booking.id,renterId:s.renter.id,machineId:s.machine.id,
      machineWorkspaceId:compute.id,admissionDecisionId:launch,status:'RUNNING',isolationType:'DOCKER',
      connectionType:'GPUBNB_COMPUTE_BATCH',expiresAt:endsAt,startedAt:startsAt,resourceLimits:{}}});
    const url=`/workspace-sessions/${session.id}/compute-batches`;
    const payload={operation:'vector-add-i32',a:[1,2],b:[3,4]};
    const outsider=await app.inject({method:'GET',url,headers:{'x-test-user':s.other.id}});
    assert.equal(outsider.statusCode,404);
    const renter=({'x-test-user':s.renter.id});
    const submitted=await app.inject({method:'POST',url,payload,headers:renter});
    assert.equal(submitted.statusCode,202,submitted.body);
    const duplicate=await app.inject({method:'POST',url,payload,headers:renter});
    assert.equal(duplicate.statusCode,409);
    const options={machineId:s.machine.id,agentVersion:'fixture',reclaimAfterSeconds:90};
    assert.equal(await claimNextAgentJob(db,options),null);
    const claimed=await claimNextAgentJob(db,{...options,stagingComputeDigest:digest});
    assert.equal(claimed?.id,submitted.json().id);
    assert.equal(claimed?.type,'COMPUTE_BATCH');
    assert.deepEqual(claimed?.workspaceSession,{id:session.id,admittedImageDigest:digest});
    const jobs=await app.inject({method:'GET',url,headers:renter});
    assert.equal(jobs.json().jobs[0].status,'ASSIGNED');
    assert.equal((await db.workspaceSession.findUniqueOrThrow({where:{id:session.id}})).status,'RUNNING');
    // A never-claimed batch, unlike a never-claimed legacy whole-session job,
    // doesn't own the rental and its timeout must not free a still-active GPU.
    await db.job.update({where:{id:claimed!.id},data:{status:'QUEUED',leaseExpiresAt:null,
      updatedAt:new Date(Date.now()-120_000)}});
    const sweep=await sweepStaleJobs(db,new Date(),60);
    assert.equal(sweep.jobsTimedOut,1);
    assert.equal(sweep.machinesReleased,0);
    assert.equal((await db.booking.findUniqueOrThrow({where:{id:booking.id}})).status,'ACTIVE');
    assert.equal((await db.workspaceSession.findUniqueOrThrow({where:{id:session.id}})).status,'RUNNING');

  }finally{
    await app.close();
    setAdmissionRegistryForTests(null);
    await db.job.deleteMany({where:{machineId:s.machine.id}});
    await s.cleanup();
    await db.$disconnect();
  }
});
