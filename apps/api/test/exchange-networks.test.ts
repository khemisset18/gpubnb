import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import Fastify from 'fastify';
import { checkBranch, compareViews, inspect, registerNetworkReads } from '../src/exchange-networks.js';

const tx = { txid: '12'.repeat(32), height: 100 };
const now = () => 1800000000000;
const block = Buffer.alloc(80);
block.writeUInt32LE(now()/1000,68);
const proof = { pos: 1, block_height: 100, merkle: ['34'.repeat(32)] };
const sha = (v: Buffer) => createHash('sha256').update(v).digest();
sha(sha(Buffer.from(proof.merkle[0]! + tx.txid, 'hex'))).copy(block,36);
const other = Buffer.from(block);
other[79] = 1;
function peer(height = 101, tip = block, change = false) {
  let reads = 0;
  return { close() {}, async call(method: string, n?: number|string) {
    if (method === 'blockchain.headers.subscribe') return { height, hex: tip.toString('hex') };
    if (method === 'blockchain.block.header') return (change && ++reads > 1 ? other : block).toString('hex');
    if (method === 'blockchain.transaction.get_merkle' && n === tx.txid) return proof;
    throw Error('unexpected');
  } };
}

test('proof binds transaction, height, position and branch to the reported block', () => {
  assert.ok(checkBranch(tx,block,proof));
  for (const change of [{pos:0},{pos:3},{block_height:99},{merkle:['ab']},{merkle:[]}])
    assert.equal(checkBranch(tx,block,{...proof,...change}),false);
  assert.equal(checkBranch({...tx,txid:'43'.repeat(32)},block,proof),false);
});

test('both mainnet peers must identify their network before any transaction lookup', async () => {
  let closed = 0;
  const methods: string[] = [];
  await assert.rejects(inspect('litecoin',tx,() => ({ close() { closed++; }, async call(method) {
    methods.push(method);
    return block.toString('hex');
  } })), /wrong network/);
  assert.equal(closed,2);
  assert.ok(!methods.includes('blockchain.transaction.get_merkle'));
});

test('agree at lower tip, reject stale, divergent, unavailable and reorganised views', async () => {
  const result = await compareViews('dogecoin',[peer(),peer(102)],tx,now);
  assert.equal(result.confirmations,2);
  assert.equal(result.receiptHash,createHash("sha256").update("dogecoin:100:"+tx.txid).digest("hex"));
  assert.equal(result.height,101);
  for (const second of [peer(105),peer(101,other),peer(101,block,true),{ close() {},async call(){throw Error('offline');} }])
    await assert.rejects(compareViews('dogecoin',[peer(),second],tx,now));
  await assert.rejects(compareViews('litecoin',[peer(),peer()],tx,()=>now()+3600001));
  await assert.rejects(compareViews('litecoin',[peer(),peer()],{...tx,height:110},now));
});

test('public endpoint coalesces tip checks, refuses extra input, never caches receipts', async t => {
  const app = Fastify();
  t.after(() => app.close());
  let calls = 0;
  registerNetworkReads(app, async (chain,receipt) => {
    calls++;
    return compareViews(chain,[peer(),peer()],receipt,now);
  });
  const post = (payload: object, site = 'same-origin') => app.inject({method:'POST',url:'/exchange/networks/check',
    headers:{'sec-fetch-site':site,'x-exchange-read':'1'},payload});
  const body = {chain:'dogecoin'};
  for (const invalid of [{chain:'abc'},{...body,host:'invalid'},{...body,address:'invalid'},
      {...body,txid:tx.txid},{...body,...tx,height:-1},{...body,...tx,txid:'x'}])
    assert.equal((await post(invalid)).statusCode,400);
  assert.equal((await post(body,'cross-site')).statusCode,400);
  assert.equal(calls,0);
  const responses = await Promise.all([post(body),post(body)]);
  assert.equal(calls,1);
  assert.equal(responses[0]!.json().height,101);
  const direct = await app.inject({method:'POST',url:'/api/exchange/networks/check',
    headers:{'sec-fetch-site':'same-origin','x-exchange-read':'1'},payload:body});
  assert.equal(direct.json().height,101);
  assert.equal(calls,1);
  for (let i=0;i<2;i++) {
    const r = await post({...body,...tx});
    assert.equal(r.json().confirmations,2);
    assert.equal(r.headers['cache-control'],'no-store');
    assert.ok(!r.body.includes(tx.txid));
  }
  assert.equal(calls,3);
  assert.equal((await post({...body,...tx,height:300})).statusCode,503);
});

test('temporary peer failure does not poison the tip cache', async t => {
  const app = Fastify();
  t.after(() => app.close());
  let calls = 0;
  registerNetworkReads(app, async chain => {
    if (++calls === 1) throw Error('offline');
    return compareViews(chain,[peer(),peer()],undefined,now);
  });
  const post = () => app.inject({method:'POST',url:'/api/exchange/networks/check',
    headers:{'sec-fetch-site':'same-origin','x-exchange-read':'1'},payload:{chain:'litecoin'}});
  assert.equal((await post()).statusCode,503);
  assert.equal((await post()).statusCode,200);
  assert.equal((await post()).statusCode,200);
  assert.equal(calls,2);
});
