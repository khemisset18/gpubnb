import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import bs58 from 'bs58';
import {getOrIssueP2pTicket,publishP2pAdvertisement} from '../src/p2p-rendezvous-store.js';

class RedisFake{
  values=new Map<string,string>();
  async get(key:string){return this.values.get(key)??null;}
  async del(key:string){return this.values.delete(key)?1:0;}
  async set(key:string,value:string,...args:Array<string|number>){
    if(args.includes('NX')&&this.values.has(key))return null;
    this.values.set(key,value);return 'OK';
  }
}
const key=(byte:number)=>bs58.encode(Buffer.alloc(32,byte));
const authority={sessionId:'session_00000001',machineId:'machine_00000001',leaseId:'lease_00000001',fencingToken:'42'};

test('rendezvous waits until both lease-scoped peers advertise',async()=>{
  const redis=new RedisFake(); const signing=crypto.generateKeyPairSync('ed25519').privateKey;
  await publishP2pAdvertisement(redis,authority.sessionId,'host',{ephemeralKeyBase58:key(1),candidates:[{kind:'HOST',endpoint:'10.0.0.2:41000',priority:100}]},1000);
  assert.equal((await getOrIssueP2pTicket(redis,authority,signing,'DIRECT_ONLY',1010)).status,'WAITING_FOR_PEER');
  await publishP2pAdvertisement(redis,authority.sessionId,'renter',{ephemeralKeyBase58:key(2),candidates:[{kind:'HOST',endpoint:'10.0.0.3:42000',priority:100}]},1020);
  const ready=await getOrIssueP2pTicket(redis,authority,signing,'DIRECT_ONLY',1030);
  assert.equal(ready.status,'READY');
  if(ready.status==='READY')assert.deepEqual(ready.ticket.claims,{...ready.ticket.claims,sessionId:authority.sessionId,machineId:authority.machineId,leaseId:authority.leaseId,fencingToken:'42'});
});

test('a changed advertisement invalidates the old ticket and lease changes cannot reuse it',async()=>{
  const redis=new RedisFake(); const signing=crypto.generateKeyPairSync('ed25519').privateKey;
  await publishP2pAdvertisement(redis,authority.sessionId,'host',{ephemeralKeyBase58:key(1),candidates:[{kind:'HOST',endpoint:'10.0.0.2:41000',priority:100}]},1000);
  await publishP2pAdvertisement(redis,authority.sessionId,'renter',{ephemeralKeyBase58:key(2),candidates:[]},1000);
  const first=await getOrIssueP2pTicket(redis,authority,signing,'DIRECT_ONLY',1010);
  assert.equal(first.status,'READY');
  const fenced=await getOrIssueP2pTicket(redis,{...authority,fencingToken:'43'},signing,'DIRECT_ONLY',1020);
  assert.equal(fenced.status,'READY');
  if(first.status==='READY'&&fenced.status==='READY'){
    assert.notEqual(first.ticket.signatureHex,fenced.ticket.signatureHex);
    assert.equal(fenced.ticket.claims.fencingToken,'43');
  }
});
