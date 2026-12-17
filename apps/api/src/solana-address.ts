import crypto from 'node:crypto';
import bs58 from 'bs58';

// Minimal Solana address primitives used by the API. They replace @solana/web3.js 1.x,
// whose dependency tree carried components with undetermined or copyleft licensing
// (see docs/qualification/npm-license-qualification.md). Behaviour is pinned to
// reference vectors produced by @solana/web3.js 1.98.4 in test/solana-address.test.ts.

const P = 2n ** 255n - 19n;
const D = (-121665n * modInverse(121666n)) % P;
const SQRT_M1 = modPow(2n, (P - 1n) / 4n);
const PDA_MARKER = Buffer.from('ProgramDerivedAddress');
const MAX_SEED_LENGTH = 32;
const MAX_SEEDS = 16;

function mod(value: bigint): bigint {
  const result = value % P;
  return result >= 0n ? result : result + P;
}

function modPow(base: bigint, exponent: bigint): bigint {
  let result = 1n;
  let b = mod(base);
  let e = exponent;
  while (e > 0n) {
    if (e & 1n) result = (result * b) % P;
    b = (b * b) % P;
    e >>= 1n;
  }
  return result;
}

function modInverse(value: bigint): bigint {
  return modPow(value, P - 2n);
}

// RFC 8032 §5.1.3 point decoding with ZIP-215 acceptance of the y coordinate, which is
// the rule applied by @solana/web3.js (noble-curves ExtendedPoint.fromHex).
export function isOnCurve(bytes: Uint8Array): boolean {
  if (bytes.length !== 32) return false;
  const copy = Buffer.from(bytes);
  copy[31] = copy[31]! & 0x7f;
  let y = 0n;
  for (let i = 31; i >= 0; i -= 1) y = (y << 8n) | BigInt(copy[i]!);
  const y2 = mod(y * y);
  const u = mod(y2 - 1n);
  const v = mod(D * y2 + 1n);
  const v3 = mod(v * v * v);
  const v7 = mod(v3 * v3 * v);
  let x = mod(u * v3 * modPow(u * v7, (P - 5n) / 8n));
  const vx2 = mod(v * x * x);
  if (vx2 === u) return true;
  if (vx2 === mod(-u)) {
    x = mod(x * SQRT_M1);
    return true;
  }
  return false;
}

export class PublicKey {
  private readonly bytes: Buffer;

  constructor(value: string | Uint8Array | PublicKey) {
    if (value instanceof PublicKey) {
      this.bytes = Buffer.from(value.bytes);
      return;
    }
    let decoded: Uint8Array;
    if (typeof value === 'string') {
      try {
        decoded = bs58.decode(value);
      } catch {
        throw new Error('Invalid public key input');
      }
    } else {
      decoded = value;
    }
    if (decoded.length !== 32) throw new Error('Invalid public key input');
    this.bytes = Buffer.from(decoded);
  }

  static isOnCurve(value: Uint8Array | PublicKey): boolean {
    return isOnCurve(value instanceof PublicKey ? value.toBytes() : value);
  }

  static createProgramAddressSync(seeds: Uint8Array[], programId: PublicKey): PublicKey {
    if (seeds.length > MAX_SEEDS) throw new Error('Max seeds exceeded');
    const hash = crypto.createHash('sha256');
    for (const seed of seeds) {
      if (seed.length > MAX_SEED_LENGTH) throw new TypeError('Max seed length exceeded');
      hash.update(seed);
    }
    hash.update(programId.toBytes()).update(PDA_MARKER);
    const digest = hash.digest();
    if (isOnCurve(digest)) throw new Error('Invalid seeds, address must fall off the curve');
    return new PublicKey(digest);
  }

  static findProgramAddressSync(seeds: Uint8Array[], programId: PublicKey): [PublicKey, number] {
    for (let bump = 255; bump >= 0; bump -= 1) {
      try {
        return [PublicKey.createProgramAddressSync([...seeds, Uint8Array.of(bump)], programId), bump];
      } catch (error) {
        if (error instanceof TypeError) throw error;
      }
    }
    throw new Error('Unable to find a viable program address nonce');
  }

  equals(other: PublicKey): boolean {
    return this.bytes.equals(other.bytes);
  }

  toBase58(): string {
    return bs58.encode(this.bytes);
  }

  toString(): string {
    return this.toBase58();
  }

  toJSON(): string {
    return this.toBase58();
  }

  toBytes(): Uint8Array {
    return new Uint8Array(this.bytes);
  }

  toBuffer(): Buffer {
    return Buffer.from(this.bytes);
  }
}

export const SYSTEM_PROGRAM_ID = new PublicKey('11111111111111111111111111111111');
