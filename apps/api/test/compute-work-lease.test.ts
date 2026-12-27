import assert from 'node:assert/strict';
import test from 'node:test';
import { activateComputeWork, recordComputeCleanup, recordComputeQualification, recordComputeReady,
  requestComputeWorkStop, stopComputeWorkWhenDue, type ComputeWorkLease } from '../src/compute-work-lease.js';

const base: ComputeWorkLease = {
  status: 'WAITING_FOR_PROOF', bookingId: 'booking', ownerId: 'owner', renterId: 'renter',
  acceleratorId: 'exact-card', proofJobId: 'qualification', workId: 'workspace',
  fence: 'current-attempt', durationMinutes: 30, slotStartsAtMs: 1000, hardWorkEndMs: 99_000_000,
  startedAtMs: null, deadlineMs: null,
};
const qualification = { jobId: base.proofJobId, acceleratorId: base.acceleratorId,
  verified: true, proofContainerCleaned: true };
const work = { workId: base.workId, acceleratorId: base.acceleratorId, fence: base.fence };
const readyReport = {...work, workspaceReady:true, gpuAttached:true, isolationVerified:true };
const cleanReport = {...work, runtimeAbsent:true, sessionStorageAbsent:true, gpuQuiescent:true };

function ready(overrides:Partial<ComputeWorkLease>={}) {
  return recordComputeReady(recordComputeQualification({...base,...overrides},qualification),readyReport);
}

test('proof cannot start a work lease, change timing, or be used as the work receipt',()=>{
  assert.throws(()=>recordComputeQualification(base,{...qualification,proofContainerCleaned:false}),/proof_not_accepted/);
  const preparing=recordComputeQualification(base,qualification);
  assert.equal(preparing.startedAtMs,null);
  assert.throws(()=>activateComputeWork(preparing,base.renterId,1000),/work_not_ready/);
  assert.throws(()=>recordComputeReady(preparing,{...readyReport,workId:base.proofJobId}),/work_not_ready/);
});

test('5, 30 and 1600 minutes start at first access and reconnect never extends them',()=>{
  for(const durationMinutes of [5,30,1600]){
    const running=activateComputeWork(ready({durationMinutes}),base.renterId,5000);
    assert.equal(running.deadlineMs,5000+durationMinutes*60_000);
    assert.strictEqual(activateComputeWork(running,base.renterId,9000),running);
    assert.throws(()=>activateComputeWork(running,base.renterId,running.deadlineMs!),/work_expired/);
  }
  for(const durationMinutes of [4,5.5,1601]){
    assert.throws(()=>activateComputeWork(ready({durationMinutes}),base.renterId,5000),/invalid_duration/);
  }
  assert.throws(()=>activateComputeWork(ready({hardWorkEndMs:9000}),base.renterId,5000),/full_duration_not_available/);
});

test('either party can stop, expired or disconnected work must stop, only cleaned work releases',()=>{
  const running=activateComputeWork(ready(),base.renterId,5000);
  assert.throws(()=>requestComputeWorkStop(running,'unrelated-account'),/stop_not_authorized/);
  assert.equal(requestComputeWorkStop(running,base.ownerId).status,'STOPPING');
  assert.equal(requestComputeWorkStop(running,base.renterId).status,'STOPPING');
  assert.equal(stopComputeWorkWhenDue(running,6000,true).status,'STOPPING');
  assert.equal(stopComputeWorkWhenDue(running,running.deadlineMs!-1,false).status,'RUNNING');
  const stopping=stopComputeWorkWhenDue(running,running.deadlineMs!,false);
  assert.equal(stopping.status,'STOPPING');
  assert.throws(()=>recordComputeCleanup(running,cleanReport),/cleanup_out_of_scope/);
  assert.throws(()=>recordComputeCleanup(stopping,{...cleanReport,fence:'before-restart'}),/cleanup_out_of_scope/);
  assert.equal(recordComputeCleanup(stopping,{...cleanReport,gpuQuiescent:false}).status,'QUARANTINED');
  assert.equal(recordComputeCleanup(stopping,cleanReport).status,'RELEASED');
});
