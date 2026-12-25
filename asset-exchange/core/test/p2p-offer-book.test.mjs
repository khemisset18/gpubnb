import test from "node:test";
import assert from "node:assert/strict";
import { createUnsignedOffer } from "../src/index.mjs";
import { freeFeePolicy } from "../src/fee-policy.mjs";
import { createOfferBook } from "../src/p2p-offer-book.mjs";
import { generateMakerKey, signCancellation, signOffer } from "../../wallet-agent/p2p-book-signer.mjs";

const ZEC = { chainId: "zcash", networkId: "regtest", assetType: "NATIVE", assetId: "ZEC_TRANSPARENT", decimals: 8 };
const LTC = { chainId: "litecoin", networkId: "regtest", assetType: "NATIVE", assetId: "LTC_NATIVE", decimals: 8 };
const DOGE = { chainId: "dogecoin", networkId: "regtest", assetType: "NATIVE", assetId: "DOGE_NATIVE", decimals: 8 };
const key = (a) => `${a.chainId}|${a.networkId}|${a.assetType}|${a.assetId}|${a.decimals}`;
const NOW = 1_900_000_000_000;
let n = 0;
function offer(maker, give, giveAmt, want, wantAmt, extra = {}) {
  n += 1;
  return createUnsignedOffer({ offerId: `p2p-offer-${String(n).padStart(6, "0")}`, deploymentId: "ae-p2p-01", maker,
    giveAsset: give, giveAmountAtomic: giveAmt, wantAsset: want, wantAmountAtomic: wantAmt,
    expiryUnixMs: 2_000_000_000_000, nonce: `P2PNONCE${String(n).padStart(10, "0")}`, policyEpoch: 0,
    feePolicy: freeFeePolicy(key(give)), ...extra });
}

const alice = generateMakerKey();
const bob = generateMakerKey();
const carol = generateMakerKey();

test("two peers receiving the same messages in any order converge to the same book and matches", () => {
  const a = signOffer(offer(alice.maker, LTC, "5000000000", DOGE, "20000000000000"), alice.signingKeyPem);
  const b = signOffer(offer(bob.maker, DOGE, "20000000000000", LTC, "5000000000"), bob.signingKeyPem);
  const c = signOffer(offer(carol.maker, LTC, "1000", ZEC, "100"), carol.signingKeyPem);
  const cancelC = signCancellation(c.offer, carol.signingKeyPem);

  const p1 = createOfferBook();
  const p2 = createOfferBook();
  for (const env of [a, b, c]) p1.addOffer(env);
  p1.addCancellation(cancelC);
  // p2 learns in another order, with duplicates, partly through a third peer.
  const p3 = createOfferBook();
  p3.addCancellation(cancelC);
  p3.addOffer(c);
  p2.addOffer(b);
  p2.merge(p3.export());
  p2.addOffer(a);
  p2.merge(p1.export());
  p1.merge(p2.export());

  assert.equal(p1.stateDigest(), p2.stateDigest());
  assert.deepEqual(p1.liveOffers().map((o) => o.offerId).sort(), [a.offer.offerId, b.offer.offerId].sort());
  const m1 = p1.matches({ nowUnixMs: NOW });
  assert.deepEqual(m1, p2.matches({ nowUnixMs: NOW }));
  assert.equal(m1.length, 1);
  assert.equal(m1[0].custody, "NONE");
  assert.equal(m1[0].protocol, "HTLC_SECRET_HASH_V1");
  assert.ok(m1[0].fees.every((f) => f.feeAtomic === "0"));
});

test("nobody can publish, alter or cancel an offer in someone else's name", () => {
  const book = createOfferBook();
  const forged = signOffer(offer(alice.maker, ZEC, "100", LTC, "1000"), bob.signingKeyPem);
  assert.throws(() => book.addOffer(forged), /signature/);

  const genuine = signOffer(offer(alice.maker, ZEC, "100", LTC, "1000"), alice.signingKeyPem);
  book.addOffer(genuine);
  const altered = { ...genuine, offer: { ...genuine.offer, giveAmountAtomic: "1" } };
  assert.throws(() => book.addOffer(altered));

  const fakeCancel = signCancellation(genuine.offer, bob.signingKeyPem);
  assert.throws(() => book.addCancellation(fakeCancel), /signature/);
  book.addCancellation(signCancellation({ ...genuine.offer, maker: bob.maker }, bob.signingKeyPem));
  assert.equal(book.liveOffers().length, 1, "a tombstone from another key never removes Alice's offer");

  const rejected = createOfferBook().merge({ offers: [forged, altered, genuine], cancellations: [fakeCancel] });
  assert.equal(rejected, 3);
});

test("the book refuses any offer that pays a platform fee", () => {
  const paid = { policyId: "taker-35bps-v1", version: 1, rateBps: 35, payerRole: "TAKER", feeAssetKey: key(ZEC), recipient: "treasury:test" };
  const env = signOffer(offer(alice.maker, ZEC, "100", LTC, "1000", { feePolicy: paid }), alice.signingKeyPem);
  assert.throws(() => createOfferBook().addOffer(env), /free/);
});

test("a maker's own cancellation removes the offer everywhere it propagates", () => {
  const env = signOffer(offer(alice.maker, ZEC, "100", LTC, "1000"), alice.signingKeyPem);
  const counter = signOffer(offer(bob.maker, LTC, "1000", ZEC, "100"), bob.signingKeyPem);
  const p1 = createOfferBook();
  p1.addOffer(env); p1.addOffer(counter);
  assert.equal(p1.matches({ nowUnixMs: NOW }).length, 1);
  const p2 = createOfferBook();
  p2.addCancellation(signCancellation(env.offer, alice.signingKeyPem));
  p1.merge(p2.export());
  assert.equal(p1.matches({ nowUnixMs: NOW }).length, 0);
  // Re-gossiping the old offer cannot resurrect it.
  p1.addOffer(env);
  assert.equal(p1.liveOffers().length, 1);
});
