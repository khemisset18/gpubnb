import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { PublicKey, isOnCurve } from '../src/solana-address.js';
import { compileLegacyMessage, deriveEscrowAddresses, encodeCompactU16, decodeCompactU16, serializeUnsignedTransaction } from '../src/solana.js';
import { SYSTEM_PROGRAM_ID } from '../src/solana-address.js';

// Generated once with @solana/web3.js 1.98.4 before it was removed from the API.
const vectors = JSON.parse(readFileSync(new URL('./fixtures/solana-web3-reference-vectors.json', import.meta.url), 'utf8')) as {
  pda: { program: string; booking: string; config: string; configBump: number; escrow: string; escrowBump: number }[];
  onCurve: [string, boolean][];
  tx: { buyer: string; provider: string; program: string; config: string; escrow: string; blockhash: string; data: string; wire: string }[];
  invalid: [string, boolean][];
};

test('ed25519 curve membership matches @solana/web3.js on 256 hashes', () => {
  assert.equal(vectors.onCurve.length, 256);
  for (const [hex, expected] of vectors.onCurve) assert.equal(isOnCurve(Buffer.from(hex, 'hex')), expected, hex);
});

test('program derived addresses and bumps match @solana/web3.js', () => {
  for (const vector of vectors.pda) {
    const programId = new PublicKey(vector.program);
    const derived = deriveEscrowAddresses(programId, vector.booking);
    assert.equal(derived.config.toBase58(), vector.config);
    assert.equal(derived.escrow.toBase58(), vector.escrow);
    assert.equal(PublicKey.findProgramAddressSync([Buffer.from('config')], programId)[1], vector.configBump);
  }
});

test('unsigned legacy transactions are byte-identical to @solana/web3.js', () => {
  for (const vector of vectors.tx) {
    const message = compileLegacyMessage({
      feePayer: new PublicKey(vector.buyer), recentBlockhash: vector.blockhash,
      instructions: [{ programId: new PublicKey(vector.program), data: Buffer.from(vector.data, 'hex'), keys: [
        { pubkey: new PublicKey(vector.config), isSigner: false, isWritable: false },
        { pubkey: new PublicKey(vector.buyer), isSigner: true, isWritable: true },
        { pubkey: new PublicKey(vector.provider), isSigner: false, isWritable: false },
        { pubkey: new PublicKey(vector.escrow), isSigner: false, isWritable: true },
        { pubkey: SYSTEM_PROGRAM_ID, isSigner: false, isWritable: false },
      ] }],
    });
    assert.equal(serializeUnsignedTransaction(message).toString('base64'), vector.wire);
  }
});

test('invalid addresses are rejected like @solana/web3.js', () => {
  for (const [input, valid] of vectors.invalid) {
    assert.equal((() => { try { new PublicKey(input); return true; } catch { return false; } })(), valid, input);
  }
  assert.throws(() => new PublicKey(new Uint8Array(31)));
  assert.equal(new PublicKey(new Uint8Array(32)).toBase58(), '11111111111111111111111111111111');
});

test('compact-u16 round-trips and rejects out-of-range values', () => {
  for (const value of [0, 1, 127, 128, 255, 16383, 16384, 65535]) {
    const encoded = encodeCompactU16(value);
    assert.deepEqual(decodeCompactU16(encoded, 0), [value, encoded.length]);
  }
  assert.throws(() => encodeCompactU16(65536));
  assert.throws(() => encodeCompactU16(-1));
});
