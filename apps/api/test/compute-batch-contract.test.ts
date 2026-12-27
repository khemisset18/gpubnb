import assert from 'node:assert/strict';
import test from 'node:test';
import { acceptsComputeBatchResult, computeBatchInput, computeStagingGate } from '../src/compute-batch-contract.js';

const gate = {NODE_ENV:'development', SOLANA_CLUSTER:'devnet', ALLOW_MAINNET:'false',
  ESCROW_PROGRAM_ID:'NOT_DEPLOYED_YET', STAGING_COMPUTE_MACHINE_ID:'machine',
  STAGING_COMPUTE_IMAGE_DIGEST:'sha256:' + 'a'.repeat(64)};
const batch = {operation:'vector-add-i32', a:[-1, 200], b:[2,-20]};
const params = {workspaceSlug:'compute', batch, deadlineAt:'2026-12-27T23:00:00.000Z'};
const metrics = {operation:'vector-add-i32',valuesJson:'[1,180]', elements:2, gpuMemoryBytes:24,
  containerCleaned:true,gpuQuiescent:true};

test('private gate requires development/test, Devnet, exact machine/digest, and no escrow',()=>{
  assert.equal(computeStagingGate(gate)?.machineId,'machine');
  for(const changed of [{NODE_ENV:'production'}, {ALLOW_MAINNET:'true'}, {ESCROW_PROGRAM_ID:'something'},
    {SOLANA_CLUSTER:'mainnet-beta'}, {STAGING_COMPUTE_IMAGE_DIGEST:'latest'}, {STAGING_COMPUTE_MACHINE_ID:''}]){
    assert.equal(computeStagingGate({...gate,...changed}),null);
  }
});
test('the public opening needs its own explicit flag and keeps every other condition',()=>{
  const open={...gate,NODE_ENV:'production',FREE_COMPUTE_PUBLIC_ENABLED:'true'};
  assert.equal(computeStagingGate(open)?.machineId,'machine');
  for(const changed of [{FREE_COMPUTE_PUBLIC_ENABLED:'false'}, {FREE_COMPUTE_PUBLIC_ENABLED:undefined}, {ALLOW_MAINNET:'true'},
    {ESCROW_PROGRAM_ID:'something'}, {SOLANA_CLUSTER:'mainnet-beta'}, {STAGING_COMPUTE_IMAGE_DIGEST:'latest'},
    {STAGING_COMPUTE_MACHINE_ID:''}, {NODE_ENV:'preview'}]){
    assert.equal(computeStagingGate({...open,...changed}),null);
  }
});
test('batch accepts only fixed bounded integer input and rejects shell or unexpected options',()=>{
  assert.equal(computeBatchInput.safeParse(batch).success,true);
  for(const changed of [{operation:'shell'}, {a:[1]}, {a:[1.5,2]}, {a:[0,1000001]}, {a:[true,2]}, {image:'something'}]){
    assert.equal(computeBatchInput.safeParse({...batch,...changed}).success,false);
  }
});
test('successful work result must agree with the inputs and explicitly attest clean quiescence',()=>{
  assert.equal(acceptsComputeBatchResult(params,{gpuDetected:true, metrics}),true);
  assert.equal(acceptsComputeBatchResult(params,{gpuDetected:false, metrics}),false);
  for(const changed of [{valuesJson:'[1,181]'}, {valuesJson:'not json'}, {containerCleaned:false}, {gpuQuiescent:false},
    {gpuMemoryBytes:25}, {elements:1}]){
    assert.equal(acceptsComputeBatchResult(params,{gpuDetected:true, metrics:{...metrics,...changed}}),false);
  }
});
