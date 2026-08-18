import crypto, { type KeyLike } from 'node:crypto';

import {
  issueP2pRendezvousTicket, type P2pCandidate, type P2pRelayPolicy,
  type SignedP2pRendezvousTicket, validateP2pAdvertisement,
} from './p2p-rendezvous.js';

export interface P2pExchangeRedis {
  get(key:string):Promise<string|null>;
  set(key:string,value:string,mode:'EX',duration:number):Promise<unknown>;
  set(key:string,value:string,mode:'PX',duration:number,condition:'NX'):Promise<unknown>;
  del(key:string):Promise<number>;
}

export interface P2pAdvertisement {
  ephemeralKeyBase58:string;
  candidates:P2pCandidate[];
  publishedAtMs:number;
}

export interface P2pLeaseAuthority {
  sessionId:string;
  machineId:string;
  leaseId:string;
  fencingToken:string;
}

const ADVERTISEMENT_TTL_SECONDS=120;
const TICKET_TTL_MS=30_000;
const SAFE_ID=/^[A-Za-z0-9_-]{1,160}$/;

function key(sessionId:string,suffix:string):string{
  if(!SAFE_ID.test(sessionId))throw new Error('p2p_session_id_invalid');
  return `gpubnb:p2p:{${sessionId}}:${suffix}:v1`;
}

function decodeAdvertisement(raw:string|null,role:'host'|'renter'):P2pAdvertisement|null{
  if(!raw)return null;
  let value:unknown;
  try{value=JSON.parse(raw);}catch{throw new Error('p2p_advertisement_corrupt');}
  if(!value||typeof value!=='object')throw new Error('p2p_advertisement_corrupt');
  const record=value as P2pAdvertisement;
  if(!Number.isSafeInteger(record.publishedAtMs)||record.publishedAtMs<0)throw new Error('p2p_advertisement_corrupt');
  validateP2pAdvertisement(record,role);
  return record;
}

export async function publishP2pAdvertisement(
  redis:P2pExchangeRedis,sessionId:string,role:'host'|'renter',
  input:{ephemeralKeyBase58:string;candidates:P2pCandidate[]},nowMs=Date.now(),
):Promise<void>{
  validateP2pAdvertisement(input,role);
  const value:P2pAdvertisement={...input,publishedAtMs:nowMs};
  await redis.set(key(sessionId,role),JSON.stringify(value),'EX',ADVERTISEMENT_TTL_SECONDS);
  // Any changed candidate/key invalidates the cached ticket.
  await redis.del(key(sessionId,'ticket'));
}

export async function getOrIssueP2pTicket(
  redis:P2pExchangeRedis,authority:P2pLeaseAuthority,signingKey:KeyLike,
  relayPolicy:P2pRelayPolicy='FALLBACK_ONLY',nowMs=Date.now(),
):Promise<{status:'WAITING_FOR_PEER';ticket:null}|{status:'READY';ticket:SignedP2pRendezvousTicket}>{
  const ticketKey=key(authority.sessionId,'ticket');
  const cached=await redis.get(ticketKey);
  if(cached){
    try{
      const ticket=JSON.parse(cached) as SignedP2pRendezvousTicket;
      if(ticket.claims.sessionId===authority.sessionId&&ticket.claims.machineId===authority.machineId
        && ticket.claims.leaseId===authority.leaseId&&ticket.claims.fencingToken===authority.fencingToken
        && nowMs<ticket.claims.expiresAtMs)return {status:'READY',ticket};
    }catch{/* stale/corrupt cache is replaced from authoritative advertisements */}
    await redis.del(ticketKey);
  }
  const [host,renter]=await Promise.all([
    redis.get(key(authority.sessionId,'host')).then(raw=>decodeAdvertisement(raw,'host')),
    redis.get(key(authority.sessionId,'renter')).then(raw=>decodeAdvertisement(raw,'renter')),
  ]);
  if(!host||!renter)return {status:'WAITING_FOR_PEER',ticket:null};
  const ticket=issueP2pRendezvousTicket({
    protocolVersion:1,sessionId:authority.sessionId,machineId:authority.machineId,
    leaseId:authority.leaseId,fencingToken:authority.fencingToken,issuedAtMs:nowMs,
    expiresAtMs:nowMs+TICKET_TTL_MS,nonce:crypto.randomBytes(32).toString('hex'),
    hostEphemeralKeyBase58:host.ephemeralKeyBase58,renterEphemeralKeyBase58:renter.ephemeralKeyBase58,
    hostCandidates:host.candidates,renterCandidates:renter.candidates,relayPolicy,
  },signingKey,nowMs);
  const stored=await redis.set(ticketKey,JSON.stringify(ticket),'PX',TICKET_TTL_MS,'NX');
  if(stored===null){
    const winner=await redis.get(ticketKey);
    if(winner)return {status:'READY',ticket:JSON.parse(winner) as SignedP2pRendezvousTicket};
  }
  return {status:'READY',ticket};
}
