import { createHash } from 'node:crypto';

/**
 * Structural validation of a payout address for each cryptocurrency the mining catalog knows.
 *
 * It refuses an address that obviously belongs to another network or is malformed (the most
 * common cause of lost mining rewards). Where the checksum can be verified with Node's standard
 * library (Base58Check with double SHA-256), it is. Monero (Keccak-256), Ergo (Blake2b-256),
 * Conflux (base32 BCH checksum) and Beam checksums are NOT verified here: the pool remains the
 * final judge and the owner must still check the address in their own wallet.
 *
 * Formats: compliance/mining/coin-registry.json (`addressFormats`).
 */

const BASE58_ALPHABET = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
const BASE58 = /^[1-9A-HJ-NP-Za-km-z]+$/;

export type AddressCheck = {
  valid: boolean;
  reason?: 'empty' | 'wrong_format' | 'bad_checksum' | 'unknown_cryptocurrency';
  checksumVerified: boolean;
};

function base58Decode(value: string): Uint8Array | undefined {
  let n = 0n;
  for (const char of value) {
    const digit = BASE58_ALPHABET.indexOf(char);
    if (digit < 0) return undefined;
    n = n * 58n + BigInt(digit);
  }
  const bytes: number[] = [];
  while (n > 0n) {
    bytes.unshift(Number(n % 256n));
    n /= 256n;
  }
  for (const char of value) {
    if (char !== '1') break;
    bytes.unshift(0);
  }
  return Uint8Array.from(bytes);
}

function base58CheckVersion(value: string): number | undefined {
  const raw = base58Decode(value);
  if (!raw || raw.length !== 25) return undefined;
  const payload = raw.subarray(0, 21);
  const checksum = raw.subarray(21);
  const first = createHash('sha256').update(payload).digest();
  const second = createHash('sha256').update(first).digest();
  if (!second.subarray(0, 4).equals(Buffer.from(checksum))) return undefined;
  return payload[0];
}

type Rule = (address: string) => AddressCheck;

const structural = (pattern: RegExp): Rule => (address) => (
  pattern.test(address)
    ? { valid: true, checksumVerified: false }
    : { valid: false, reason: 'wrong_format', checksumVerified: false }
);

const base58Check = (versions: readonly number[], firstChar: RegExp): Rule => (address) => {
  if (!BASE58.test(address) || address.length < 26 || address.length > 35 || !firstChar.test(address)) {
    return { valid: false, reason: 'wrong_format', checksumVerified: false };
  }
  const version = base58CheckVersion(address);
  if (version === undefined || !versions.includes(version)) {
    return { valid: false, reason: 'bad_checksum', checksumVerified: true };
  }
  return { valid: true, checksumVerified: true };
};

const RULES: Readonly<Record<string, Rule>> = {
  // Monero: standard (4…) or subaddress (8…) 95 characters, integrated (4…) 106 characters.
  XMR: structural(/^(?:[48][1-9A-HJ-NP-Za-km-z]{94}|4[1-9A-HJ-NP-Za-km-z]{105})$/),
  // Ethereum-style 20-byte account.
  ETC: structural(/^0x[0-9a-fA-F]{40}$/),
  CTXC: structural(/^0x[0-9a-fA-F]{40}$/),
  // Alephium: Base58 lockup script (P2PKH, P2MPKH, P2SH); length bounded loosely.
  ALPH: structural(/^[1-9A-HJ-NP-Za-km-z]{40,120}$/),
  // Conflux CIP-37 base32 address on the main network.
  CFX: structural(/^cfx:(?:type\.[a-z]+:)?[abcdefghjkmnprstuvwxyz0-9]{42}$/i),
  // Radiant kept Bitcoin's format: Base58Check, version 0 (1…) or 5 (3…).
  RXD: base58Check([0, 5], /^[13]/),
  // Nexa: CashAddr on the main network. GPUbnb Host verifies its checksum.
  NEXA: structural(/^nexa:[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{40,}$/),
  // Tari: Base58, main network (first character 1). GPUbnb Host verifies its checksum.
  XTM: structural(/^1[1-9A-HJ-NP-Za-km-z]{44,442}$/),
  // Ravencoin: Base58Check, P2PKH version 60 (R…) or P2SH version 122 (r…).
  RVN: base58Check([60, 122], /^[Rr]/),
  // Ergo: Base58, main-network P2PK addresses start with 9 (51 characters).
  ERG: structural(/^9[1-9A-HJ-NP-Za-km-z]{50}$/),
  // Beam: SBBS hexadecimal address.
  BEAM: structural(/^[0-9a-fA-F]{60,70}$/),
};

export function supportedPayoutCryptocurrencies(): string[] {
  return Object.keys(RULES).sort();
}

export function checkPayoutAddress(cryptocurrency: string, address: string | undefined): AddressCheck {
  const value = (address ?? '').trim();
  if (!value) return { valid: false, reason: 'empty', checksumVerified: false };
  const rule = RULES[cryptocurrency.toUpperCase()];
  if (!rule) return { valid: false, reason: 'unknown_cryptocurrency', checksumVerified: false };
  return rule(value);
}
