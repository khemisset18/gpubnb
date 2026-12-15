import crypto from 'node:crypto';
import { PublicKey, SYSTEM_PROGRAM_ID } from './solana-address.js';

export { PublicKey } from './solana-address.js';

const CONFIG_SEED = Buffer.from('config');
const ESCROW_SEED = Buffer.from('escrow');

function discriminator(name: string): Buffer {
  return crypto.createHash('sha256').update(`global:${name}`).digest().subarray(0, 8);
}

function u32le(value: number): Buffer {
  const b = Buffer.alloc(4); b.writeUInt32LE(value); return b;
}
function u64le(value: bigint): Buffer {
  const b = Buffer.alloc(8); b.writeBigUInt64LE(value); return b;
}
function i64le(value: bigint): Buffer {
  const b = Buffer.alloc(8); b.writeBigInt64LE(value); return b;
}

export function bookingDigest(bookingId: string): Buffer {
  return crypto.createHash('sha256').update(`gpubnb:${bookingId}`).digest();
}

export function deriveEscrowAddresses(programId: PublicKey, bookingId: string) {
  const booking = bookingDigest(bookingId);
  const [config] = PublicKey.findProgramAddressSync([CONFIG_SEED], programId);
  const [escrow] = PublicKey.findProgramAddressSync([ESCROW_SEED, booking], programId);
  return { booking, config, escrow };
}

export type AccountMeta = { pubkey: PublicKey; isSigner: boolean; isWritable: boolean };
export type Instruction = { programId: PublicKey; keys: AccountMeta[]; data: Buffer };

export function encodeCompactU16(value: number): Buffer {
  if (!Number.isInteger(value) || value < 0 || value > 0xffff) throw new RangeError('compact-u16 out of range');
  const bytes: number[] = [];
  let rest = value;
  for (;;) {
    const byte = rest & 0x7f;
    rest >>= 7;
    if (rest === 0) { bytes.push(byte); return Buffer.from(bytes); }
    bytes.push(byte | 0x80);
  }
}

export function decodeCompactU16(bytes: Uint8Array, offset: number): [number, number] {
  let value = 0;
  for (let size = 0; size < 3; size += 1) {
    const byte = bytes[offset + size];
    if (byte === undefined) throw new RangeError('truncated compact-u16');
    value |= (byte & 0x7f) << (size * 7);
    if ((byte & 0x80) === 0) return [value, size + 1];
  }
  throw new RangeError('compact-u16 too long');
}

// Legacy message compilation with the account ordering of @solana/web3.js 1.x
// (Transaction.compileMessage): signers, then writable accounts, then base58 order with
// the fee payer first. Reference vectors in test/solana-address.test.ts pin the bytes.
export function compileLegacyMessage(input: { feePayer: PublicKey; recentBlockhash: string; instructions: Instruction[] }): Buffer {
  const metas: AccountMeta[] = [];
  for (const ix of input.instructions) {
    metas.push(...ix.keys.map(meta => ({ ...meta })));
  }
  for (const ix of input.instructions) metas.push({ pubkey: ix.programId, isSigner: false, isWritable: false });
  const unique: AccountMeta[] = [];
  for (const meta of metas) {
    const existing = unique.find(candidate => candidate.pubkey.equals(meta.pubkey));
    if (existing) {
      existing.isWritable ||= meta.isWritable;
      existing.isSigner ||= meta.isSigner;
    } else {
      unique.push(meta);
    }
  }
  unique.sort((x, y) => {
    if (x.isSigner !== y.isSigner) return x.isSigner ? -1 : 1;
    if (x.isWritable !== y.isWritable) return x.isWritable ? -1 : 1;
    return x.pubkey.toBase58().localeCompare(y.pubkey.toBase58(), 'en', {
      localeMatcher: 'best fit', usage: 'sort', sensitivity: 'variant', ignorePunctuation: false, numeric: false, caseFirst: 'lower',
    });
  });
  const payerIndex = unique.findIndex(meta => meta.pubkey.equals(input.feePayer));
  if (payerIndex > -1) {
    const [payer] = unique.splice(payerIndex, 1);
    payer!.isSigner = true;
    payer!.isWritable = true;
    unique.unshift(payer!);
  } else {
    unique.unshift({ pubkey: input.feePayer, isSigner: true, isWritable: true });
  }
  let numRequiredSignatures = 0;
  let numReadonlySigned = 0;
  let numReadonlyUnsigned = 0;
  for (const meta of unique) {
    if (meta.isSigner) {
      numRequiredSignatures += 1;
      if (!meta.isWritable) numReadonlySigned += 1;
    } else if (!meta.isWritable) {
      numReadonlyUnsigned += 1;
    }
  }
  const index = (key: PublicKey) => unique.findIndex(meta => meta.pubkey.equals(key));
  const blockhash = new PublicKey(input.recentBlockhash);
  const instructions = input.instructions.map(ix => Buffer.concat([
    Buffer.of(index(ix.programId)),
    encodeCompactU16(ix.keys.length), Buffer.from(ix.keys.map(meta => index(meta.pubkey))),
    encodeCompactU16(ix.data.length), ix.data,
  ]));
  return Buffer.concat([
    Buffer.of(numRequiredSignatures, numReadonlySigned, numReadonlyUnsigned),
    encodeCompactU16(unique.length), ...unique.map(meta => meta.pubkey.toBuffer()),
    blockhash.toBuffer(),
    encodeCompactU16(instructions.length), ...instructions,
  ]);
}

// Wire format of an unsigned legacy transaction: one zeroed signature slot per signer.
export function serializeUnsignedTransaction(message: Buffer): Buffer {
  const signatures = message[0]!;
  return Buffer.concat([encodeCompactU16(signatures), Buffer.alloc(64 * signatures), message]);
}

type Commitment = 'confirmed' | 'finalized';

async function rpcCall<T>(rpcUrl: string, method: string, params: unknown[]): Promise<T> {
  const response = await fetch(rpcUrl, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ jsonrpc: '2.0', id: crypto.randomUUID(), method, params }),
    signal: AbortSignal.timeout(30_000),
  });
  if (!response.ok) throw new Error(`solana_rpc_http_${response.status}`);
  const body = await response.json() as { result?: T; error?: { code?: number; message?: string } };
  if (body.error) throw new Error(`solana_rpc_error_${body.error.code ?? 'unknown'}`);
  return body.result as T;
}

export async function buildOpenEscrowTransaction(input: {
  rpcUrl: string;
  programId: PublicKey;
  buyer: PublicKey;
  provider: PublicKey;
  bookingId: string;
  amount: bigint;
  expectedSeconds: number;
  commitment: Commitment;
  expiresAtUnix: bigint;
}) {
  const { booking, config, escrow } = deriveEscrowAddresses(input.programId, input.bookingId);
  const data = Buffer.concat([
    discriminator('open'), booking, u64le(input.amount), u32le(input.expectedSeconds), i64le(input.expiresAtUnix),
  ]);
  const ix: Instruction = {
    programId: input.programId,
    keys: [
      { pubkey: config, isSigner: false, isWritable: false },
      { pubkey: input.buyer, isSigner: true, isWritable: true },
      { pubkey: input.provider, isSigner: false, isWritable: false },
      { pubkey: escrow, isSigner: false, isWritable: true },
      { pubkey: SYSTEM_PROGRAM_ID, isSigner: false, isWritable: false },
    ],
    data,
  };
  const latest = await rpcCall<{ value: { blockhash: string; lastValidBlockHeight: number } }>(
    input.rpcUrl, 'getLatestBlockhash', [{ commitment: input.commitment }],
  );
  const message = compileLegacyMessage({ feePayer: input.buyer, recentBlockhash: latest.value.blockhash, instructions: [ix] });
  return { transactionBase64: serializeUnsignedTransaction(message).toString('base64'), escrow, config };
}

type ParsedAccountKey = { pubkey: string; signer: boolean; writable: boolean };
type ParsedTransaction = {
  transaction: { message: { accountKeys: ParsedAccountKey[] } };
  meta: { err: unknown; logMessages?: string[] | null } | null;
} | null;

export async function verifyOpenEscrowTransaction(input: {
  rpcUrl: string;
  programId: PublicKey;
  signature: string;
  buyer: PublicKey;
  escrow: PublicKey;
  provider: PublicKey;
  amount: bigint;
  expectedSeconds: number;
  commitment: Commitment;
}) {
  const tx = await rpcCall<ParsedTransaction>(input.rpcUrl, 'getTransaction', [
    input.signature, { commitment: input.commitment, encoding: 'jsonParsed', maxSupportedTransactionVersion: 0 },
  ]);
  if (!tx || !tx.meta || tx.meta.err) return false;
  const keys = tx.transaction.message.accountKeys.map(key => ({ ...key, address: new PublicKey(key.pubkey) }));
  const buyerSigned = keys.some(k => k.address.equals(input.buyer) && k.signer === true);
  const programPresent = keys.some(k => k.address.equals(input.programId));
  const escrowPresent = keys.some(k => k.address.equals(input.escrow) && k.writable === true);
  const opened = tx.meta.logMessages?.some(line => line.includes('Instruction: Open')) ?? false;
  if (!buyerSigned || !programPresent || !escrowPresent || !opened) return false;
  const account = await rpcCall<{ value: { owner: string; data: [string, string] } | null }>(input.rpcUrl, 'getAccountInfo', [
    input.escrow.toBase58(), { commitment: input.commitment, encoding: 'base64' },
  ]);
  if (!account.value || account.value.data[1] !== 'base64') return false;
  if (!new PublicKey(account.value.owner).equals(input.programId)) return false;
  const data = Buffer.from(account.value.data[0], 'base64');
  if (data.length < 129) return false;
  // Anchor discriminator (8), booking (32), buyer (32), provider (32), amount (8), expected_seconds (4).
  const buyerStored = new PublicKey(data.subarray(40, 72));
  const providerStored = new PublicKey(data.subarray(72, 104));
  const amountStored = data.readBigUInt64LE(104);
  const secondsStored = data.readUInt32LE(112);
  return buyerStored.equals(input.buyer) && providerStored.equals(input.provider) && amountStored === input.amount && secondsStored === input.expectedSeconds;
}
