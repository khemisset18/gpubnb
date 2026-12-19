import test from "node:test";
import assert from "node:assert/strict";
import { planRoute } from "../src/swap-routes.mjs";
import { PAIR_PROTOCOLS, pairSettlementAllowed } from "../src/pair-protocols.mjs";

const { HTLC_SECRET_HASH_V1: HTLC, ADAPTOR_SIG_XMR_V1: ADAPTOR } = PAIR_PROTOCOLS;

test("a tested pair is traded directly and atomically", () => {
  const r = planRoute("litecoin", "zcash");
  assert.equal(r.kind, "DIRECT");
  assert.equal(r.atomicEndToEnd, true);
  assert.equal(r.legs[0].protocol, HTLC);
});

test("XMR/DOGE has no direct protocol: two tested swaps through LTC, flagged as non-atomic end to end", () => {
  for (const [from, to] of [["monero", "dogecoin"], ["dogecoin", "monero"]]) {
    const r = planRoute(from, to);
    assert.equal(r.kind, "TWO_LEGS");
    assert.equal(r.via, "litecoin");
    assert.equal(r.atomicEndToEnd, false);
    assert.equal(r.custody, "NONE");
    assert.equal(r.directPair.status, "BLOCKED");
    assert.deepEqual(r.legs.map((l) => [l.from, l.to]), [[from, "litecoin"], ["litecoin", to]]);
    assert.ok(r.legs.every((l) => l.status === "LAB_TESTED"));
    assert.match(r.userExposure, /own wallet/);
  }
  const legs = planRoute("monero", "dogecoin").legs.map((l) => l.protocol);
  assert.deepEqual(legs, [ADAPTOR, HTLC]);
});

test("ZEC/XMR goes ZEC -> LTC by HTLC, then LTC -> XMR by adaptor signatures", () => {
  const r = planRoute("zcash", "monero");
  assert.equal(r.kind, "TWO_LEGS");
  assert.equal(r.via, "litecoin");
  assert.deepEqual(r.legs.map((l) => l.protocol), [HTLC, ADAPTOR]);
  assert.equal(r.directPair.status, "RESEARCH");
});

test("BCH and PRL: tested pairs only, and nothing is open to settlement", () => {
  for (const chain of ["bitcoin-cash", "pearl"]) {
    for (const other of ["bitcoin", "dogecoin", "litecoin", "zcash"]) {
      const r = planRoute(chain, other);
      assert.equal(r.kind, "DIRECT");
      assert.equal(r.legs[0].protocol, HTLC);
      assert.equal(pairSettlementAllowed(chain, other), false);
    }
    const xmr = planRoute(chain, "monero");
    assert.equal(xmr.kind, "TWO_LEGS");
    assert.equal(xmr.atomicEndToEnd, false);
    assert.equal(planRoute(chain, "solana").kind, "NONE");
  }
});

test("no route is invented when no qualified leg exists", () => {
  const r = planRoute("monero", "dogecoin", { minStatus: "AUDITED" });
  assert.equal(r.kind, "NONE");
  assert.equal(r.legs.length, 0);
  assert.match(r.reason, /no direct protocol/);
});
