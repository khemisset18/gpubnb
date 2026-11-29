import test from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createServer } from 'node:http';
import { Keypair, PublicKey, Transaction } from '@solana/web3.js';
import bs58 from 'bs58';
import {
  bookingDigest, buildOpenEscrowTransaction, deriveEscrowAddresses, verifyOpenEscrowTransaction,
} from '../src/solana.js';

test('booking digest is deterministic and domain separated',()=>{
  assert.equal(bookingDigest('abc').length,32);
  assert.deepEqual(bookingDigest('abc'),bookingDigest('abc'));
  assert.notDeepEqual(bookingDigest('abc'),bookingDigest('abcd'));
});

test('escrow PDA is deterministic',()=>{
  const id=new PublicKey('Fg6PaFpoGXkYsidMpWxTWqkZq26fPRmKZX54C9V8uB9m');
  const a=deriveEscrowAddresses(id,'booking-1');
  const b=deriveEscrowAddresses(id,'booking-1');
  assert.equal(a.escrow.toBase58(),b.escrow.toBase58());
  assert.notEqual(a.escrow.toBase58(),a.config.toBase58());
});

test('Solana HTTP RPC transports escrow blockhash, transaction, and account requests', async t => {
  const buyer = Keypair.generate();
  const provider = Keypair.generate().publicKey;
  const programId = new PublicKey('Fg6PaFpoGXkYsidMpWxTWqkZq26fPRmKZX54C9V8uB9m');
  const blockhash = Keypair.generate().publicKey.toBase58();
  const bookingId = 'rpc-escrow';
  const { escrow } = deriveEscrowAddresses(programId, bookingId);
  const amount = 250_000n;
  const expectedSeconds = 120;
  const accountData = Buffer.alloc(129);
  buyer.publicKey.toBuffer().copy(accountData, 40);
  provider.toBuffer().copy(accountData, 72);
  accountData.writeBigUInt64LE(amount, 104);
  accountData.writeUInt32LE(expectedSeconds, 112);

  type RpcRequest = { jsonrpc: string; id: string; method: string; params: unknown[] };
  const requests: RpcRequest[] = [];
  const server = createServer(async (request, response) => {
    try {
      const chunks: Buffer[] = [];
      for await (const chunk of request) chunks.push(chunk);
      const rpc: RpcRequest = JSON.parse(Buffer.concat(chunks).toString('utf8'));
      requests.push(rpc);

      let result: unknown;
      switch (rpc.method) {
        case 'getLatestBlockhash':
          result = { context: { slot: 123 }, value: { blockhash, lastValidBlockHeight: 245 } };
          break;
        case 'getTransaction':
          result = {
            slot: 123,
            version: 'legacy',
            blockTime: null,
            transaction: {
              signatures: [rpc.params[0]],
              message: {
                recentBlockhash: blockhash,
                instructions: [],
                accountKeys: [
                  { pubkey: buyer.publicKey.toBase58(), signer: true, writable: true },
                  { pubkey: programId.toBase58(), signer: false, writable: false },
                  { pubkey: escrow.toBase58(), signer: false, writable: true },
                ],
              },
            },
            meta: {
              err: null, fee: 5_000, preBalances: [], postBalances: [],
              logMessages: ['Program log: Instruction: Open'],
            },
          };
          break;
        case 'getAccountInfo':
          result = {
            context: { slot: 123 },
            value: {
              executable: false, owner: programId.toBase58(), lamports: 1_000_000, rentEpoch: 42,
              data: [accountData.toString('base64'), 'base64'],
            },
          };
          break;
        default:
          response.writeHead(400).end();
          return;
      }
      response.setHeader('Content-Type', 'application/json');
      response.end(JSON.stringify({ jsonrpc: '2.0', id: rpc.id, result }));
    } catch {
      response.writeHead(400).end();
    }
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise<void>((resolve, reject) => {
    server.close(error => error ? reject(error) : resolve());
  }));
  const address = server.address();
  assert(address && typeof address === 'object');

  const input = {
    rpcUrl: `http://127.0.0.1:${address.port}`, programId, buyer: buyer.publicKey, provider,
    amount, expectedSeconds, commitment: 'confirmed' as const,
  };
  const open = await buildOpenEscrowTransaction({ ...input, bookingId, expiresAtUnix: 2_000_000_000n });
  const tx = Transaction.from(Buffer.from(open.transactionBase64, 'base64'));
  assert.equal(tx.recentBlockhash, blockhash);
  assert.equal(tx.feePayer?.toBase58(), buyer.publicKey.toBase58());
  assert.equal(tx.instructions[0]?.programId.toBase58(), programId.toBase58());
  assert.equal(open.escrow.toBase58(), escrow.toBase58());
  tx.partialSign(buyer);
  assert(tx.signature);
  assert(tx.verifySignatures());
  const signature = bs58.encode(tx.signature);

  assert.equal(await verifyOpenEscrowTransaction({ ...input, signature, escrow }), true);
  assert.equal(await verifyOpenEscrowTransaction({ ...input, signature, escrow, amount: amount + 1n }), false);
  assert(requests.every(request => request.jsonrpc === '2.0' && typeof request.id === 'string'));
  assert.deepEqual(requests.map(({ method, params }) => [method, params]), [
    ['getLatestBlockhash', [{ commitment: 'confirmed' }]],
    ['getTransaction', [signature, { commitment: 'confirmed', encoding: 'jsonParsed', maxSupportedTransactionVersion: 0 }]],
    ['getAccountInfo', [escrow.toBase58(), { commitment: 'confirmed', encoding: 'base64' }]],
    ['getTransaction', [signature, { commitment: 'confirmed', encoding: 'jsonParsed', maxSupportedTransactionVersion: 0 }]],
    ['getAccountInfo', [escrow.toBase58(), { commitment: 'confirmed', encoding: 'base64' }]],
  ]);
});
