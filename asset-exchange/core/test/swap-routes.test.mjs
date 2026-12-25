import test from "node:test";
import assert from "node:assert/strict";
import { listRouteChains, planRoute as plan, routeTable as table } from "../src/swap-routes.mjs";
import { PAIR_PROTOCOLS, getPairProtocol, listPairProtocols, pairSettlementAllowed } from "../src/pair-protocols.mjs";

// This file keeps the historical indirect planner honest; DIRECT_ONLY, the default, is in exchange-policy.test.mjs.
const policy = "INDIRECT_HISTORICAL";
// The records as they were before every pair against XMR was held (2026-12-25): only BCH/XMR was.
const pairs = listPairProtocols().map((p) => (p.a === "bitcoin-cash" && p.b === "monero" ? p : { ...p, hold: undefined }));
const planRoute = (from, to, options = {}) => plan(from, to, { policy, pairs, ...options });
const routeTable = (options = {}) => table({ policy, pairs, ...options });

test("with today's records no policy plans anything to or from XMR", () => {
  for (const { from, to, plan: p } of table({ policy })) {
    if (from === "monero" || to === "monero") assert.equal(p.kind, "NONE", `${from} -> ${to}`);
    assert.ok(!p.through.includes("monero"));
  }
});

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

test("BCH and PRL: tested pairs only, and nothing is open to settlement", () => {
  for (const chain of ["bitcoin-cash", "pearl"]) {
    for (const other of ["bitcoin", "dogecoin", "litecoin", "zcash"]) {
      const r = planRoute(chain, other);
      assert.equal(r.kind, "DIRECT");
      assert.equal(r.legs[0].protocol, HTLC);
      assert.equal(pairSettlementAllowed(chain, other), false);
    }
    assert.equal(pairSettlementAllowed(chain, "monero"), false);
    assert.equal(planRoute(chain, "tron").kind, "NONE");
  }
});

test("PRL and ZEC are traded directly with XMR, both ways; BCH/XMR is held and never planned directly", () => {
  for (const [from, to] of [["pearl", "monero"], ["monero", "pearl"], ["zcash", "monero"], ["monero", "zcash"]]) {
    const r = planRoute(from, to);
    assert.equal(r.kind, "DIRECT");
    assert.equal(r.atomicEndToEnd, true);
    assert.equal(r.legs[0].protocol, ADAPTOR);
  }
});

test("historical policy: every known coin can be reached from every other one, each leg a tested pair", () => {
  const chains = listRouteChains();
  assert.deepEqual(chains, ["bitcoin", "bitcoin-cash", "dogecoin", "ethereum", "litecoin", "monero", "pearl", "solana", "zcash"]);
  const rows = routeTable();
  assert.equal(rows.length, chains.length * (chains.length - 1));
  for (const { from, to, plan } of rows) {
    assert.notEqual(plan.kind, "NONE", `${from} -> ${to}`);
    assert.equal(plan.legs[0].from, from);
    assert.equal(plan.legs.at(-1).to, to);
    plan.legs.forEach((l, i) => {
      if (i > 0) assert.equal(l.from, plan.legs[i - 1].to, "legs are chained");
      assert.equal(getPairProtocol(l.from, l.to).protocol, l.protocol, "a leg never borrows another pair's protocol");
      assert.equal(l.status, "LAB_TESTED");
    });
    assert.equal(plan.atomicEndToEnd, plan.legs.length === 1);
    assert.equal(plan.custody, "NONE");
    assert.equal(new Set([from, ...plan.through, to]).size, plan.legs.length + 1, "no chain visited twice");
  }
});

test("the reverse route uses the same chains in reverse order", () => {
  for (const { from, to, plan } of routeTable()) {
    const back = planRoute(to, from);
    assert.deepEqual(back.through, [...plan.through].reverse(), `${from} -> ${to}`);
  }
});

test("a route needing more swaps than allowed is refused, not shortened", () => {
  assert.equal(planRoute("monero", "dogecoin", { maxLegs: 1 }).kind, "NONE");
  assert.equal(planRoute("monero", "dogecoin", { maxLegs: 2 }).kind, "TWO_LEGS");
  assert.throws(() => planRoute("monero", "dogecoin", { maxLegs: 0 }), /maxLegs/);
});

test("no route is invented when no qualified leg exists", () => {
  const r = planRoute("monero", "dogecoin", { minStatus: "AUDITED" });
  assert.equal(r.kind, "NONE");
  assert.equal(r.legs.length, 0);
  assert.match(r.reason, /no direct protocol/);
});

test("a new coin tested against one chain only is reached in three swaps when needed", () => {
  // Made-up records: "newcoin" has one tested pair, with ZEC; ZEC reaches XMR only through LTC.
  const pairs = [
    { a: "newcoin", b: "zcash", protocol: HTLC, status: "LAB_TESTED" },
    { a: "litecoin", b: "zcash", protocol: HTLC, status: "LAB_TESTED" },
    { a: "litecoin", b: "monero", protocol: ADAPTOR, status: "LAB_TESTED" },
    { a: "bitcoin", b: "monero", protocol: ADAPTOR, status: "IMPLEMENTED" }
  ];
  const r = planRoute("newcoin", "monero", { pairs });
  assert.equal(r.kind, "MULTI_LEGS");
  assert.deepEqual(r.through, ["zcash", "litecoin"]);
  assert.deepEqual(r.legs.map((l) => l.protocol), [HTLC, HTLC, ADAPTOR]);
  assert.match(r.userExposure, /zcash, then litecoin/);
  assert.equal(planRoute("newcoin", "monero", { pairs, maxLegs: 2 }).kind, "NONE");
  assert.equal(planRoute("newcoin", "bitcoin", { pairs }).kind, "NONE", "a pair below the floor is no leg");
  assert.equal(planRoute("newcoin", "bitcoin", { pairs, minStatus: "IMPLEMENTED", maxLegs: 4 }).legs.length, 4);
});

test("only the chains at hand: DOGE to XMR goes through BTC when LTC is not available", () => {
  const r = planRoute("dogecoin", "monero", { only: ["bitcoin", "dogecoin", "monero"] });
  assert.equal(r.kind, "TWO_LEGS");
  assert.equal(r.via, "bitcoin");
  assert.equal(planRoute("dogecoin", "monero", { only: ["dogecoin", "bitcoin-cash", "monero"] }).kind, "NONE");
  assert.equal(planRoute("pearl", "zcash", { only: ["pearl", "zcash"] }).kind, "DIRECT");
  assert.throws(() => planRoute("zcash", "monero", { only: ["zcash"] }), /only/);
});
