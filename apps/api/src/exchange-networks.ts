import { createHash } from 'node:crypto';
import { connect } from 'node:tls';
import type { FastifyInstance } from 'fastify';

// Fixed mainnet peers from app/sources.py. Only block and inclusion queries.
// No wallet addresses, raw transactions, signing or broadcasting.
const chains = {
  dogecoin: {
    genesis: '1a91e3dace36e2be3bf030a65679fe821aa1d6ef92e7c9902eb318182c355691',
    peers: [['dogecoin.stackwallet.com', 50022], ['electrum1.cipig.net', 20060]],
  },
  litecoin: {
    genesis: '12a765e31ffd4059bada1e25190f6e98c99d9714d334efa41a195a7e7e04bfe2',
    peers: [['litecoin.stackwallet.com', 20063], ['ltc-electrum.cakewallet.com', 50002]],
  },
} as const;
type Chain = keyof typeof chains;
type Receipt = { txid: string; height: number; outputs?: true };
type Call = (method: string, ...args: (number | string)[]) => Promise<unknown>;
type Peer = { call: Call; close(): void };
const hash = (b: Buffer) => createHash('sha256').update(b).digest();
const double = (b: Buffer) => hash(hash(b));
const id = (b: Buffer) => double(b).reverse().toString('hex');
const isHash = (s: unknown): s is string => typeof s === 'string' && /^[a-f0-9]{64}$/.test(s);
function header(raw: unknown) {
  // Dogecoin may append AuxPoW. Only the first 80 bytes identify the block.
  if (typeof raw !== 'string' || raw.length < 160 || raw.length % 2 || !/^[a-f0-9]+$/i.test(raw)) throw Error('header');
  return Buffer.from(raw.slice(0,160), 'hex');
}

function openPeer([host, port]: readonly [string, number]): Peer {
  const socket = connect({ host, port, servername: host, rejectUnauthorized: true, minVersion: 'TLSv1.2' });
  let seq = 0, bytes = 0, buffer = '', closed = false;
  let pending: { ok(v: unknown): void; fail(e: Error): void } | undefined;
  const timer = setTimeout(close, 12000);
  function close() {
    closed = true;
    clearTimeout(timer);
    socket.destroy();
    pending?.fail(Error('peer unavailable'));
    pending = undefined;
  }
  socket.on('error', close).on('close', close);
  socket.on('data', (chunk: Buffer) => {
    bytes += chunk.length;
    if (bytes > 512 * 1024) return close();
    buffer += chunk.toString('latin1');
    while (buffer.includes('\n')) {
      const end = buffer.indexOf('\n');
      try {
        const msg = JSON.parse(buffer.slice(0,end));
        buffer = buffer.slice(end + 1);
        if (msg.id == null && msg.method === 'blockchain.headers.subscribe') continue;
        if (!pending || msg.id !== seq || msg.error != null || !Object.hasOwn(msg,'result')) return close();
        pending.ok(msg.result);
        pending = undefined;
      } catch { return close(); }
    }
  });
  const call: Call = (method, ...params) => new Promise((ok, fail) => {
    if (closed || pending) return fail(Error('peer closed'));
    pending = { ok, fail };
    socket.write(JSON.stringify({ jsonrpc: '2.0', id: ++seq, method, params }) + '\n');
  });
  return { call, close };
}

export function checkBranch(tx: Receipt, block: Buffer, proof: unknown) {
  const p = proof as { block_height: number; pos: number; merkle: unknown[] };
  if (!isHash(tx.txid) || !p || p.block_height !== tx.height || !Number.isSafeInteger(p.pos) || p.pos < 0 ||
      !Array.isArray(p.merkle) || p.merkle.length > 32 || block.length !== 80) return false;
  let pos = p.pos, node = Buffer.from(tx.txid,'hex').reverse();
  for (const sibling of p.merkle) {
    if (!isHash(sibling)) return false;
    const other = Buffer.from(sibling,'hex').reverse();
    node = double(Buffer.concat(pos % 2 ? [other,node] : [node,other]));
    pos = Math.floor(pos / 2);
  }
  return !pos && node.equals(block.subarray(36,68));
}

// Read standard DOGE and transparent LTC outputs. Do not return input data or
// scripts. Bind amounts to the non-witness transaction id used by the proof.
export function receiptOutputs(chain: Chain, txid: string, raw: unknown) {
  if (typeof raw !== 'string' || raw.length > 262144 || raw.length % 2 || !/^[a-f0-9]+$/i.test(raw)) throw Error('raw');
  const bytes = Buffer.from(raw, 'hex');
  let at = 0;
  function take(n: number) {
    if (at + n > bytes.length) throw Error('truncated');
    at += n;
    return bytes.subarray(at - n, at);
  }
  function size() {
    const n = take(1)[0]!;
    if (n < 253) return n;
    if (n !== 253) throw Error('unsupported size');
    const value = take(2).readUInt16LE();
    if (value < 253) throw Error('noncanonical');
    return value;
  }
  const version = take(4);
  const witness = bytes[at] === 0;
  if (witness && (chain !== 'litecoin' || take(2)[1] !== 1)) throw Error('unsupported flag');
  const start = at, inputs = size();
  if (!inputs || inputs > 1024) throw Error('inputs');
  for (let i = 0; i < inputs; i++) {
    take(36);
    take(size());
    take(4);
  }
  const count = size();
  if (!count || count > 256) throw Error('outputs');
  const outputs = [];
  for (let index = 0; index < count; index++) {
    const amount = take(8).readBigInt64LE();
    if (amount < 0n) throw Error('amount');
    outputs.push({ amount: amount.toString(), scriptHash: hash(take(size())).toString('hex') });
  }
  const body = bytes.subarray(start, at);
  if (witness) {
    let present = false;
    for (let i = 0; i < inputs; i++) {
      const items = size();
      if (items) present = true;
      for (let j = 0; j < items; j++) take(size());
    }
    if (!present) throw Error('empty witness');
  }
  const lock = take(4);
  if (at !== bytes.length || id(Buffer.concat([version,body,lock])) !== txid) throw Error('transaction mismatch');
  return outputs;
}

export async function inspect(chain: Chain, tx?: Receipt, dial = openPeer, now = Date.now) {
  const spec = chains[chain];
  const peers: Peer[] = [];
  try {
    for (const address of spec.peers) peers.push(dial(address));
    await Promise.all(peers.map(async ({call}) => {
      await call('server.version','GPUbnb-read','1.4');
      const genesis = header(await call('blockchain.block.header',0));
      if (id(genesis) !== spec.genesis) throw Error('wrong network');
    }));
    return await compareViews(chain, peers, tx, now);
  } finally { for (const peer of peers) peer.close(); }
}

export async function compareViews(chain: Chain, peers: Peer[], tx?: Receipt, now = Date.now) {
    const tips = await Promise.all(peers.map(async ({call}) => {
      const tip = await call('blockchain.headers.subscribe') as { height: number; hex: string };
      if (!Number.isSafeInteger(tip.height) || tip.height < 1) throw Error('height');
      return { height: tip.height, block: header(tip.hex) };
    }));
    const height = Math.min(...tips.map(t => t.height));
    if (tips.some(t => t.height - height > 2) || (tx && tx.height > height)) throw Error('lag');
    const read = async (peer: Peer, n: number) => header(await peer.call('blockchain.block.header',n));
    const views = await Promise.all(peers.map(async (peer,i) => {
      const tip = tips[i]!;
      const common = height === tip.height ? tip.block : await read(peer,height);
      const age = now() - common.readUInt32LE(68) * 1000;
      if (age > 3600000 || age < -600000) throw Error('stale');
      if (!tx) return { common, block: common, outputs: undefined };
      const block = tx.height === height ? common : await read(peer,tx.height);
      const proof = await peer.call('blockchain.transaction.get_merkle',tx.txid,tx.height);
      if (!checkBranch(tx,block,proof)) throw Error('proof');
      const outputs = tx.outputs ? receiptOutputs(chain, tx.txid,
        await peer.call('blockchain.transaction.get', tx.txid)) : undefined;
      if (!(await read(peer,height)).equals(common) || !(await read(peer,tx.height)).equals(block)) throw Error('reorg');
      return { common, block, outputs };
    }));
    const first = views[0]!;
    if (views.length !== 2 || !views.every(v => v.common.equals(first.common) && v.block.equals(first.block) &&
      JSON.stringify(v.outputs) === JSON.stringify(first.outputs))) throw Error('disagreement');
    return { chain, height, hash: id(first.common), checkedAt: now(),
      ...(tx ? { receiptHash: hash(Buffer.from([chain,tx.height,tx.txid].join(':'))).toString('hex'),
        ...(first.outputs ? { outputs: first.outputs } : {}), block: id(first.block), confirmations: height - tx.height + 1 } : {}) };
}

export function registerNetworkReads(app: FastifyInstance, probe = inspect) {
  const recent = new Map<Chain, { until: number; result: ReturnType<typeof inspect> }>();
  let active = 0;
  for (const route of ['/exchange/networks/check', '/api/exchange/networks/check']) app.post(route, { bodyLimit: 256, config: { rateLimit: { max: 12, timeWindow: '1 minute' } } }, async (req,reply) => {
    reply.header('Cache-Control','no-store');
    const body = req.body as Record<string,unknown>;
    if (req.headers['x-exchange-read'] !== '1' || req.headers['sec-fetch-site'] !== 'same-origin' ||
        !body || (body.chain !== 'dogecoin' && body.chain !== 'litecoin') ||
        Object.keys(body).some(k => !['chain','txid','height','outputs'].includes(k))) return reply.code(400).send({ error: 'invalid' });
    const chain = body.chain as Chain;
    let tx: Receipt | undefined;
    if ('txid' in body || 'height' in body || 'outputs' in body) {
      if (('outputs' in body && body.outputs !== true) || !isHash(body.txid) || typeof body.height !== 'number' || !Number.isSafeInteger(body.height) || body.height < 1 ||
          body.height > 100000000) return reply.code(400).send({ error: 'invalid' });
      tx = { txid: body.txid, height: body.height, ...(body.outputs ? { outputs: true as const } : {}) };
    }
    try {
      const cached = recent.get(chain);
      if (!tx && cached && cached.until > Date.now()) return await cached.result;
      if (active >= 6) return reply.code(503).send({ error: 'busy' });
      active++;
      const result = Promise.resolve().then(() => probe(chain,tx)).finally(() => { active--; });
      if (!tx) recent.set(chain, { until: Date.now()+30000, result });
      try { return await result; }
      catch (error) {
        // Keep concurrent reads coalesced, but never cache a failed probe.
        if (!tx && recent.get(chain)?.result === result) recent.delete(chain);
        throw error;
      }
    } catch { return reply.code(503).send({ error: 'unverified' }); }
  });
}
