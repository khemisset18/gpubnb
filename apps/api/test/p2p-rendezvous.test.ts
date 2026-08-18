import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import bs58 from 'bs58';

import {
  canonicalP2pRendezvousClaims, issueP2pRendezvousTicket,
  type P2pRendezvousClaims, verifyP2pRendezvousTicketForTest,
} from '../src/p2p-rendezvous.js';

const now=1_000_010;
function claims():P2pRendezvousClaims{return {
  protocolVersion:1,sessionId:'session_00000001',machineId:'machine_00000001',leaseId:'lease_00000001',
  fencingToken:'42',issuedAtMs:1_000_000,expiresAtMs:1_060_000,
  nonce:'0123456789abcdef0123456789abcdef',
  hostEphemeralKeyBase58:bs58.encode(Buffer.alloc(32,11)),renterEphemeralKeyBase58:bs58.encode(Buffer.alloc(32,12)),
  hostCandidates:[
    {kind:'RELAY',endpoint:'203.0.113.20:4433',priority:65535},
    {kind:'SERVER_REFLEXIVE',endpoint:'198.51.100.10:42000',priority:50},
    {kind:'HOST',endpoint:'192.168.1.10:42000',priority:10},
  ],
  renterCandidates:[{kind:'SERVER_REFLEXIVE',endpoint:'198.51.100.30:43000',priority:10}],relayPolicy:'FALLBACK_ONLY',
};}

test('Node signing bytes exactly match the Rust and Python P2P contract',()=>{
  const value=claims();
  const expected=`gpubnb-p2p-rendezvous-v1\n1\nsession_00000001\nmachine_00000001\nlease_00000001\n42\n1000000\n1060000\n0123456789abcdef0123456789abcdef\n${value.hostEphemeralKeyBase58}\n${value.renterEphemeralKeyBase58}\nFALLBACK_ONLY\nhost:3\nRELAY|203.0.113.20:4433|65535\nSERVER_REFLEXIVE|198.51.100.10:42000|50\nHOST|192.168.1.10:42000|10\nrenter:1\nSERVER_REFLEXIVE|198.51.100.30:43000|10\n`;
  assert.equal(canonicalP2pRendezvousClaims(value).toString('utf8'),expected);
});

test('ticket is Ed25519 signed and every authority mutation fails verification',()=>{
  const {privateKey,publicKey}=crypto.generateKeyPairSync('ed25519');
  const ticket=issueP2pRendezvousTicket(claims(),privateKey,now);
  assert.equal(verifyP2pRendezvousTicketForTest(ticket,publicKey,now),true);
  for(const field of ['sessionId','machineId','leaseId','fencingToken'] as const){
    const changed=structuredClone(ticket);
    changed.claims[field]=field==='fencingToken'?'43':`${changed.claims[field]}_changed`;
    assert.equal(verifyP2pRendezvousTicketForTest(changed,publicKey,now),false,field);
  }
});

test('tickets fail closed for relay-only, expiry, duplicates and invalid endpoints',()=>{
  const {privateKey}=crypto.generateKeyPairSync('ed25519');
  const relayOnly=claims(); relayOnly.hostCandidates=[relayOnly.hostCandidates[0]];
  assert.throws(()=>issueP2pRendezvousTicket(relayOnly,privateKey,now),/direct_host_candidate_required/);
  const expired=claims();
  assert.throws(()=>issueP2pRendezvousTicket(expired,privateKey,expired.expiresAtMs),/ticket_time_invalid/);
  const duplicate=claims(); duplicate.hostCandidates.push({...duplicate.hostCandidates[2]});
  assert.throws(()=>issueP2pRendezvousTicket(duplicate,privateKey,now),/candidate_duplicate/);
  const invalid=claims(); invalid.hostCandidates[2].endpoint='0.0.0.0:41000';
  assert.throws(()=>issueP2pRendezvousTicket(invalid,privateKey,now),/endpoint_invalid/);
});
