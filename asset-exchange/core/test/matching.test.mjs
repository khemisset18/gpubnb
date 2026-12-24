import test from "node:test";
import assert from "node:assert/strict";
import { createUnsignedOffer, matchOffers, getPairProtocol, listPairProtocols, pairSettlementAllowed, PAIR_STATUSES } from "../src/index.mjs";
import { freeFeePolicy } from "../src/fee-policy.mjs";

const ZEC = { chainId: "zcash", networkId: "regtest", assetType: "NATIVE", assetId: "ZEC_TRANSPARENT", decimals: 8 };
const XMR = { chainId: "monero", networkId: "regtest", assetType: "NATIVE", assetId: "XMR_NATIVE", decimals: 12 };
const LTC = { chainId: "litecoin", networkId: "regtest", assetType: "NATIVE", assetId: "LTC_NATIVE", decimals: 8 };
const paid = (key) => ({ policyId: "taker-35bps-v1", version: 1, rateBps: 35, payerRole: "TAKER", feeAssetKey: key, recipient: "treasury:test" });
const fee = (key) => freeFeePolicy(key);
const key = (a) => `${a.chainId}|${a.networkId}|${a.assetType}|${a.assetId}|${a.decimals}`;
let n = 0;
function offer(maker, give, giveAmt, want, wantAmt, extra = {}) {
  n += 1;
  return createUnsignedOffer({ offerId: `offer-${String(n).padStart(8, "0")}`, deploymentId: "ae-test-01", maker,
    giveAsset: give, giveAmountAtomic: giveAmt, wantAsset: want, wantAmountAtomic: wantAmt,
    expiryUnixMs: 2_000_000_000_000, nonce: `NONCE${String(n).padStart(12, "0")}`, policyEpoch: 1,
    feePolicy: fee(key(give)), ...extra });
}
const NOW = 1_900_000_000_000;

test("50 LTC against XMR matches a compatible counter-offer, free of any fee and without custody", () => {
  const a = offer("maker:alice", LTC, "5000000000", XMR, "20000000000000");
  const b = offer("maker:bob", XMR, "20000000000000", LTC, "5000000000");
  const [m, ...rest] = matchOffers([a, b], { nowUnixMs: NOW });
  assert.equal(rest.length, 0);
  assert.equal(m.custody, "NONE");
  assert.equal(m.protocol, "ADAPTOR_SIG_XMR_V1");
  assert.equal(m.settlementAllowed, false);
  assert.deepEqual(m.legs.map((l) => l.amountAtomic).sort(), ["20000000000000", "5000000000"]);
  assert.ok(m.fees.every((f) => f.feeAtomic === "0" && f.rateBps === 0));
  assert.match(m.matchId, /^[0-9a-f]{64}$/);
});

test("price must satisfy both sides: an under-paying counter-offer is not matched", () => {
  const a = offer("maker:alice", ZEC, "5000000000", LTC, "40000000000");
  const b = offer("maker:bob", LTC, "39999999999", ZEC, "5000000000");
  assert.equal(matchOffers([a, b], { nowUnixMs: NOW }).length, 0);
});

test("matching is deterministic whatever the input order, and each offer is used once", () => {
  const a = offer("maker:alice", ZEC, "100", LTC, "1000");
  const b1 = offer("maker:bob", LTC, "1000", ZEC, "100");
  const b2 = offer("maker:carol", LTC, "1200", ZEC, "100");
  const r1 = matchOffers([a, b1, b2], { nowUnixMs: NOW });
  const r2 = matchOffers([b2, b1, a], { nowUnixMs: NOW });
  assert.deepEqual(r1, r2);
  assert.equal(r1.length, 1);
  const used = r1.flatMap((m) => [m.makerOfferId, m.takerOfferId]);
  assert.equal(new Set(used).size, used.length);
});

test("self-trade, expired, other deployment, other network and replayed offers are refused", () => {
  const a = offer("maker:alice", ZEC, "100", LTC, "1000");
  assert.equal(matchOffers([a, offer("maker:alice", LTC, "1000", ZEC, "100")], { nowUnixMs: NOW }).length, 0);
  assert.equal(matchOffers([a, offer("maker:bob", LTC, "1000", ZEC, "100", { expiryUnixMs: NOW })], { nowUnixMs: NOW }).length, 0);
  assert.equal(matchOffers([a, offer("maker:bob", LTC, "1000", ZEC, "100", { deploymentId: "ae-test-02" })], { nowUnixMs: NOW }).length, 0);
  assert.equal(matchOffers([a, offer("maker:bob", { ...LTC, networkId: "mainnet" }, "1000", ZEC, "100")], { nowUnixMs: NOW }).length, 0);
  const b = offer("maker:bob", LTC, "1000", ZEC, "100");
  assert.equal(matchOffers([a, b], { nowUnixMs: NOW, usedOfferIds: new Set([a.offerId]) }).length, 0);
  assert.throws(() => matchOffers([a, a], { nowUnixMs: NOW }));
});

test("tampered signed offers are refused before matching", () => {
  const a = offer("maker:alice", ZEC, "100", LTC, "1000");
  const b = offer("maker:bob", LTC, "1000", ZEC, "100");
  assert.throws(() => matchOffers([a, { ...b, giveAssetKey: key(ZEC) }], { nowUnixMs: NOW }));
});

test("pair registry: no pair is commercially open; XMR pairs never use HTLC; unknown pairs are blocked", () => {
  for (const p of listPairProtocols()) {
    assert.ok(PAIR_STATUSES.includes(p.status));
    assert.notEqual(p.status, "COMMERCIAL");
    if (p.a === "monero" || p.b === "monero") assert.equal(p.protocol, "ADAPTOR_SIG_XMR_V1");
  }
  assert.equal(pairSettlementAllowed("zcash", "monero"), false);
  assert.equal(getPairProtocol("solana", "monero").status, "BLOCKED");
  assert.equal(getPairProtocol("monero", "zcash").key, getPairProtocol("zcash", "monero").key);
});

test("an offer paying any platform fee is never matched: the exchange is free", () => {
  const a = offer("maker:alice", ZEC, "100", LTC, "1000");
  const b = offer("maker:bob", LTC, "1000", ZEC, "100", { feePolicy: paid(key(LTC)) });
  assert.equal(matchOffers([a, b], { nowUnixMs: NOW }).length, 0);
  const minimum = offer("maker:bob", LTC, "1000", ZEC, "100", {
    feePolicy: { ...freeFeePolicy(key(LTC)), minimumAtomic: "1" }
  });
  assert.equal(matchOffers([a, minimum], { nowUnixMs: NOW }).length, 0);
});
