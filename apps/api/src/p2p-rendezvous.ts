import crypto, { type KeyLike } from 'node:crypto';
import net from 'node:net';
import bs58 from 'bs58';

export const P2P_RENDEZVOUS_VERSION = 1 as const;
export const P2P_TICKET_DOMAIN = 'gpubnb-p2p-rendezvous-v1';
export const P2P_TICKET_MAX_TTL_MS = 120_000;
export const P2P_TICKET_DEFAULT_TTL_MS = 60_000;
export const P2P_MAX_CANDIDATES_PER_PEER = 12;

export type P2pCandidateKind = 'HOST' | 'SERVER_REFLEXIVE' | 'RELAY';
export type P2pRelayPolicy = 'DIRECT_ONLY' | 'FALLBACK_ONLY';

export interface P2pCandidate {
  kind: P2pCandidateKind;
  endpoint: string;
  priority: number;
}

export interface P2pRendezvousClaims {
  protocolVersion: 1;
  sessionId: string;
  machineId: string;
  leaseId: string;
  fencingToken: string;
  issuedAtMs: number;
  expiresAtMs: number;
  nonce: string;
  hostEphemeralKeyBase58: string;
  renterEphemeralKeyBase58: string;
  hostCandidates: P2pCandidate[];
  renterCandidates: P2pCandidate[];
  relayPolicy: P2pRelayPolicy;
}

export interface SignedP2pRendezvousTicket {
  claims: P2pRendezvousClaims;
  signatureHex: string;
}

const SAFE_ID = /^[A-Za-z0-9_-]{1,160}$/;
const FENCE = /^[1-9][0-9]{0,18}$/;
const HEX_NONCE = /^[a-f0-9]{32,128}$/;

function validateEndpoint(value: string): void {
  let host = '';
  let portText = '';
  if (value.startsWith('[')) {
    const closing = value.indexOf(']:');
    if (closing < 0) throw new Error('p2p_candidate_endpoint_invalid');
    host = value.slice(1, closing);
    portText = value.slice(closing + 2);
  } else {
    const separator = value.lastIndexOf(':');
    if (separator < 1) throw new Error('p2p_candidate_endpoint_invalid');
    host = value.slice(0, separator);
    portText = value.slice(separator + 1);
  }
  const port = Number(portText);
  if (!net.isIP(host) || host === '0.0.0.0' || host === '::' || !/^[1-9][0-9]{0,4}$/.test(portText)
    || !Number.isInteger(port) || port > 65535) throw new Error('p2p_candidate_endpoint_invalid');
}

function validateCandidates(peer: 'host' | 'renter', values: readonly P2pCandidate[]): void {
  if (!Array.isArray(values) || values.length > P2P_MAX_CANDIDATES_PER_PEER) {
    throw new Error(`p2p_${peer}_candidates_invalid`);
  }
  const seen = new Set<string>();
  for (const value of values) {
    if (!value || !['HOST', 'SERVER_REFLEXIVE', 'RELAY'].includes(value.kind)
      || !Number.isInteger(value.priority) || value.priority < 1 || value.priority > 0xffff_ffff) {
      throw new Error(`p2p_${peer}_candidate_invalid`);
    }
    validateEndpoint(value.endpoint);
    const identity = `${value.kind}|${value.endpoint}`;
    if (seen.has(identity)) throw new Error(`p2p_${peer}_candidate_duplicate`);
    seen.add(identity);
  }
}

export function validateP2pAdvertisement(input: {
  ephemeralKeyBase58: string;
  candidates: readonly P2pCandidate[];
}, peer: 'host' | 'renter'): void {
  validateEphemeralKey(input.ephemeralKeyBase58);
  validateCandidates(peer, input.candidates);
  if (peer === 'host' && (!input.candidates.length || input.candidates.every(item => item.kind === 'RELAY'))) {
    throw new Error('p2p_direct_host_candidate_required');
  }
}

function validateEphemeralKey(value: string): void {
  let decoded: Uint8Array;
  try { decoded = bs58.decode(value); } catch { throw new Error('p2p_ephemeral_key_invalid'); }
  if (value.length < 32 || value.length > 64 || decoded.length !== 32) {
    throw new Error('p2p_ephemeral_key_invalid');
  }
}

export function validateP2pRendezvousClaims(claims: P2pRendezvousClaims, nowMs = Date.now()): void {
  if (claims.protocolVersion !== P2P_RENDEZVOUS_VERSION) throw new Error('p2p_protocol_unsupported');
  for (const value of [claims.sessionId, claims.machineId, claims.leaseId]) {
    if (!SAFE_ID.test(value)) throw new Error('p2p_authority_id_invalid');
  }
  if (!FENCE.test(claims.fencingToken) || BigInt(claims.fencingToken) > 0x7fff_ffff_ffff_ffffn) {
    throw new Error('p2p_fencing_token_invalid');
  }
  if (!Number.isSafeInteger(claims.issuedAtMs) || !Number.isSafeInteger(claims.expiresAtMs)
    || claims.issuedAtMs < 0 || claims.expiresAtMs <= claims.issuedAtMs
    || claims.expiresAtMs - claims.issuedAtMs > P2P_TICKET_MAX_TTL_MS
    || claims.issuedAtMs > nowMs + 30_000 || nowMs >= claims.expiresAtMs) {
    throw new Error('p2p_ticket_time_invalid');
  }
  if (!HEX_NONCE.test(claims.nonce)) throw new Error('p2p_nonce_invalid');
  validateEphemeralKey(claims.hostEphemeralKeyBase58);
  validateEphemeralKey(claims.renterEphemeralKeyBase58);
  validateCandidates('host', claims.hostCandidates);
  validateCandidates('renter', claims.renterCandidates);
  if (!claims.hostCandidates.length || claims.hostCandidates.every(candidate => candidate.kind === 'RELAY')) {
    throw new Error('p2p_direct_host_candidate_required');
  }
  if (!['DIRECT_ONLY', 'FALLBACK_ONLY'].includes(claims.relayPolicy)) throw new Error('p2p_relay_policy_invalid');
  if (claims.relayPolicy === 'DIRECT_ONLY'
    && [...claims.hostCandidates, ...claims.renterCandidates].some(candidate => candidate.kind === 'RELAY')) {
    throw new Error('p2p_relay_forbidden');
  }
}

export function canonicalP2pRendezvousClaims(claims: P2pRendezvousClaims): Buffer {
  const lines = [
    P2P_TICKET_DOMAIN, String(claims.protocolVersion), claims.sessionId, claims.machineId,
    claims.leaseId, claims.fencingToken, String(claims.issuedAtMs), String(claims.expiresAtMs),
    claims.nonce, claims.hostEphemeralKeyBase58, claims.renterEphemeralKeyBase58,
    claims.relayPolicy, `host:${claims.hostCandidates.length}`,
    ...claims.hostCandidates.map(item => `${item.kind}|${item.endpoint}|${item.priority}`),
    `renter:${claims.renterCandidates.length}`,
    ...claims.renterCandidates.map(item => `${item.kind}|${item.endpoint}|${item.priority}`),
  ];
  return Buffer.from(`${lines.join('\n')}\n`, 'utf8');
}

export function issueP2pRendezvousTicket(
  claims: P2pRendezvousClaims,
  privateKey: KeyLike,
  nowMs = Date.now(),
): SignedP2pRendezvousTicket {
  validateP2pRendezvousClaims(claims, nowMs);
  const signature = crypto.sign(null, canonicalP2pRendezvousClaims(claims), privateKey);
  if (signature.length !== 64) throw new Error('p2p_signature_invalid');
  return { claims, signatureHex: signature.toString('hex') };
}

export function verifyP2pRendezvousTicketForTest(
  ticket: SignedP2pRendezvousTicket,
  publicKey: KeyLike,
  nowMs = Date.now(),
): boolean {
  try {
    validateP2pRendezvousClaims(ticket.claims, nowMs);
    return /^[a-f0-9]{128}$/i.test(ticket.signatureHex) && crypto.verify(
      null, canonicalP2pRendezvousClaims(ticket.claims), publicKey, Buffer.from(ticket.signatureHex, 'hex'),
    );
  } catch { return false; }
}
