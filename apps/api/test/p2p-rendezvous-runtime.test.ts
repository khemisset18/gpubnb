import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import bs58 from 'bs58';

import {loadP2pRendezvousRuntime} from '../src/p2p-rendezvous-runtime.js';

test('P2P rendezvous is disabled by default and malformed enablement fails closed',()=>{
  assert.equal(loadP2pRendezvousRuntime({}),null);
  assert.throws(()=>loadP2pRendezvousRuntime({GPUBNB_P2P_RENDEZVOUS_ENABLED:'maybe'}),/invalid_boolean/);
});

test('P2P rendezvous requires exact-release qualification and an Ed25519 key',()=>{
  const sha='a'.repeat(40);
  assert.throws(()=>loadP2pRendezvousRuntime({
    GPUBNB_P2P_RENDEZVOUS_ENABLED:'true',GPUBNB_RELEASE_SHA:sha,
    GPUBNB_DATA_PLANE_QUALIFIED_SHA:'b'.repeat(40),
  }),/data_plane_release_not_qualified/);
  const rsa=crypto.generateKeyPairSync('rsa',{modulusLength:2048}).privateKey.export({format:'pem',type:'pkcs8'});
  assert.throws(()=>loadP2pRendezvousRuntime({
    GPUBNB_P2P_RENDEZVOUS_ENABLED:'true',GPUBNB_RELEASE_SHA:sha,GPUBNB_DATA_PLANE_QUALIFIED_SHA:sha,
    GPUBNB_P2P_SIGNING_PRIVATE_KEY_PEM_B64:Buffer.from(rsa).toString('base64'),
  }),/not_ed25519/);
});

test('runtime derives only the public Ed25519 key for peer verification',()=>{
  const sha='a'.repeat(40);
  const pair=crypto.generateKeyPairSync('ed25519');
  const pem=pair.privateKey.export({format:'pem',type:'pkcs8'});
  const runtime=loadP2pRendezvousRuntime({
    GPUBNB_P2P_RENDEZVOUS_ENABLED:'true',GPUBNB_RELEASE_SHA:sha,GPUBNB_DATA_PLANE_QUALIFIED_SHA:sha,
    GPUBNB_P2P_SIGNING_PRIVATE_KEY_PEM_B64:Buffer.from(pem).toString('base64'),
  });
  assert.ok(runtime);
  assert.equal(bs58.decode(runtime.publicKeyBase58).length,32);
  assert.equal(runtime.privateKey.type,'private');
});
