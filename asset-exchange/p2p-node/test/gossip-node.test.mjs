import test from "node:test";
import assert from "node:assert/strict";
import net from "node:net";
import { createUnsignedOffer } from "../../core/src/index.mjs";
import { freeFeePolicy } from "../../core/src/fee-policy.mjs";
import { generateMakerKey, signCancellation, signOffer } from "../../wallet-agent/p2p-book-signer.mjs";
import { MAX_INVALID_PER_PEER, createGossipNode, waitForConvergence } from "../src/gossip-node.mjs";

const ZEC = { chainId: "zcash", networkId: "regtest", assetType: "NATIVE", assetId: "ZEC_TRANSPARENT", decimals: 8 };
const LTC = { chainId: "litecoin", networkId: "regtest", assetType: "NATIVE", assetId: "LTC_NATIVE", decimals: 8 };
const BTC = { chainId: "bitcoin", networkId: "regtest", assetType: "NATIVE", assetId: "BTC_NATIVE", decimals: 8 };
const key = (a) => `${a.chainId}|${a.networkId}|${a.assetType}|${a.assetId}|${a.decimals}`;
const NOW = 1_900_000_000_000;
let n = 0;
function offer(maker, give, giveAmt, want, wantAmt) {
  n += 1;
  return createUnsignedOffer({ offerId: `gossip-offer-${String(n).padStart(6, "0")}`, deploymentId: "ae-p2p-01", maker,
    giveAsset: give, giveAmountAtomic: giveAmt, wantAsset: want, wantAmountAtomic: wantAmt,
    expiryUnixMs: 2_000_000_000_000, nonce: `GOSSIPNONCE${String(n).padStart(9, "0")}`, policyEpoch: 0,
    feePolicy: freeFeePolicy(key(give)) });
}
const alice = generateMakerKey();
const bob = generateMakerKey();
const mallory = generateMakerKey();

async function line(count) {
  const nodes = Array.from({ length: count }, () => createGossipNode());
  const ports = [];
  for (const node of nodes) ports.push((await node.listen()).port);
  for (let i = 1; i < count; i += 1) await nodes[i].connect(ports[i - 1]);
  return { nodes, ports };
}

test("an offer published at one end of a 5-node line reaches every node and both sides match locally", async () => {
  const { nodes } = await line(5);
  try {
    const a = signOffer(offer(alice.maker, LTC, "400000000", BTC, "1000000"), alice.signingKeyPem);
    const b = signOffer(offer(bob.maker, BTC, "1000000", LTC, "400000000"), bob.signingKeyPem);
    nodes[0].publishOffer(a);
    nodes[4].publishOffer(b);
    await waitForConvergence(nodes);
    const expected = nodes[0].book.matches({ nowUnixMs: NOW });
    assert.equal(expected.length, 1);
    assert.equal(expected[0].custody, "NONE");
    assert.equal(expected[0].protocol, "HTLC_SECRET_HASH_V1");
    for (const node of nodes) assert.deepEqual(node.book.matches({ nowUnixMs: NOW }), expected);
  } finally {
    await Promise.all(nodes.map((x) => x.close()));
  }
});

test("a node that joins late, and a split network that heals, catch up through snapshots", async () => {
  const left = createGossipNode();
  const right = createGossipNode();
  const lport = (await left.listen()).port;
  await right.listen();
  try {
    left.publishOffer(signOffer(offer(alice.maker, ZEC, "100000000", LTC, "250000000"), alice.signingKeyPem));
    const bobOffer = signOffer(offer(bob.maker, LTC, "250000000", ZEC, "100000000"), bob.signingKeyPem);
    right.publishOffer(bobOffer);
    right.publishCancellation(signCancellation(bobOffer.offer, bob.signingKeyPem));
    assert.notEqual(left.book.stateDigest(), right.book.stateDigest());
    await right.connect(lport); // partition heals
    await waitForConvergence([left, right]);
    assert.equal(left.book.liveOffers().length, 1, "Bob's cancellation travelled with the snapshot");
  } finally {
    await Promise.all([left.close(), right.close()]);
  }
});

test("relays cannot forge: an offer signed with the wrong key is dropped and never forwarded", async () => {
  const { nodes, ports } = await line(3);
  try {
    const raw = net.connect(ports[0]);
    await new Promise((r) => raw.once("connect", r));
    raw.resume();
    const forged = signOffer(offer(alice.maker, LTC, "1", BTC, "1"), mallory.signingKeyPem);
    raw.write(`${JSON.stringify({ t: "offer", env: forged })}\n`);
    const genuine = signOffer(offer(alice.maker, LTC, "2", BTC, "2"), alice.signingKeyPem);
    raw.write(`${JSON.stringify({ t: "offer", env: genuine })}\n`);
    await waitForConvergence(nodes);
    await new Promise((r) => setTimeout(r, 100));
    for (const node of nodes) {
      const ids = node.book.liveOffers().map((o) => o.offerId);
      assert.deepEqual(ids, [genuine.offer.offerId], "only the genuinely signed offer spreads");
    }
    assert.ok(nodes[0].stats.invalid >= 1);
    raw.destroy();
  } finally {
    await Promise.all(nodes.map((x) => x.close()));
  }
});

test("a peer that floods garbage is disconnected; honest peers keep their link", async () => {
  const { nodes, ports } = await line(2);
  try {
    const raw = net.connect(ports[0]);
    await new Promise((r) => raw.once("connect", r));
    raw.resume();
    const closed = new Promise((r) => raw.once("close", r));
    for (let i = 0; i <= MAX_INVALID_PER_PEER + 1; i += 1) raw.write("{not json\n");
    await closed;
    assert.equal(nodes[0].peerCount(), 1, "only the honest neighbour stays connected");
    assert.ok(nodes[0].stats.disconnectedPeers >= 1);
  } finally {
    await Promise.all(nodes.map((x) => x.close()));
  }
});

test("duplicate deliveries do not echo forever (each item is forwarded once per node)", async () => {
  // Triangle: A-B, B-C, C-A. Without dedupe a flood would loop.
  const [a, b, c] = [createGossipNode(), createGossipNode(), createGossipNode()];
  const [pa, pb] = [(await a.listen()).port, (await b.listen()).port];
  await c.listen();
  try {
    await b.connect(pa);
    await c.connect(pb);
    await c.connect(pa);
    a.publishOffer(signOffer(offer(alice.maker, LTC, "7", BTC, "7"), alice.signingKeyPem));
    await waitForConvergence([a, b, c]);
    await new Promise((r) => setTimeout(r, 150));
    for (const node of [a, b, c]) assert.equal(node.stats.forwarded, 1);
  } finally {
    await Promise.all([a, b, c].map((x) => x.close()));
  }
});
