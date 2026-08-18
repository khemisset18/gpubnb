import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../src');

test('Host and renter rendezvous routes are registered on the real API surface',async()=>{
  const source=await readFile(path.join(root,'rental-resource-routes.ts'),'utf8');
  assert.match(source,/agent\/p2p\/:machineId\/sessions\/:sessionId\/advertisement/);
  assert.match(source,/agent\/p2p\/:machineId\/sessions\/:sessionId\/ticket/);
  assert.match(source,/p2p\/sessions\/:sessionId\/advertisement/);
  assert.match(source,/p2p\/sessions\/:sessionId\/ticket/);
});

test('P2P routes bind Agent identity, renter ownership and current resource fencing',async()=>{
  const source=await readFile(path.join(root,'rental-resource-routes.ts'),'utf8');
  assert.match(source,/authenticateAgent\(db,redis,machineId,request,route\)/);
  assert.match(source,/renterId:auth\.userId/);
  assert.match(source,/buildRentalResourceAuthority\(db,redis,machineId\)/);
  assert.match(source,/leaseId:primary\.leaseId,fencingToken:primary\.fencingToken/);
  assert.match(source,/expiresAt:\{gt:new Date\(\)\}/);
});

test('P2P production enablement requires exact qualified release and a secret key',async()=>{
  const runtime=await readFile(path.join(root,'p2p-rendezvous-runtime.ts'),'utf8');
  assert.match(runtime,/assertDataPlaneReleaseQualified\(env\)/);
  assert.match(runtime,/GPUBNB_P2P_SIGNING_PRIVATE_KEY_PEM_B64/);
  assert.doesNotMatch(runtime,/BEGIN PRIVATE KEY/);
});
