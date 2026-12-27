import test from "node:test";
import assert from "node:assert/strict";
import { createUnsignedOffer, matchOffers, planRoute, routeTable, listPairProtocols, listDirectPairs, directPairAdmission,
  assertDirectOffer, DEFAULT_ROUTING_POLICY, TEST_ENVIRONMENTS, REAL_ENVIRONMENT } from "../src/index.mjs";
import { freeFeePolicy } from "../src/fee-policy.mjs";

const COINS = ["bitcoin", "bitcoin-cash", "dogecoin", "ethereum", "litecoin", "monero", "pearl", "solana", "zcash"];
const asset = (chainId, networkId = "regtest") => ({ chainId, networkId, assetType: "NATIVE", assetId: `${chainId}_native`, decimals: 8 });
let n = 0;
const offer = (maker, give, want) => createUnsignedOffer({ offerId: `offer-${String(++n).padStart(8, "0")}`,
  deploymentId: "ae-test-01", maker, giveAsset: give, giveAmountAtomic: "1000", wantAsset: want, wantAmountAtomic: "1000",
  expiryUnixMs: 2_000_000_000_000, nonce: `NONCE${String(n).padStart(12, "0")}`, policyEpoch: 1,
  feePolicy: freeFeePolicy(`${give.chainId}|${give.networkId}|NATIVE|${give.assetId}|8`) });

test("the registry covers exactly the 36 pairs of the 9 coins", () => {
  const known = new Set(listPairProtocols().map((p) => p.key));
  const wanted = COINS.flatMap((a, i) => COINS.slice(i + 1).map((b) => [a, b].sort().join("<>")));
  assert.equal(wanted.length, 36);
  assert.deepEqual([...known].sort(), wanted.sort());
});

test("DIRECT_ONLY is the default: every plan is one swap or a refusal, never another coin", () => {
  assert.equal(DEFAULT_ROUTING_POLICY, "DIRECT_ONLY");
  const rows = routeTable();
  assert.equal(rows.length, 72);
  for (const { from, to, plan } of rows) {
    const { admissible } = directPairAdmission(from, to);
    assert.equal(plan.kind, admissible ? "DIRECT" : "NONE", `${from} -> ${to}`);
    assert.equal(plan.legs.length, admissible ? 1 : 0);
    assert.deepEqual(plan.through, []);
    if (!admissible) assert.ok(plan.reason);
  }
});

test("an unavailable pair is refused with its reason, not replaced", () => {
  assert.match(planRoute("dogecoin", "monero").reason, /indirect routes are disabled/);
  assert.match(planRoute("bitcoin-cash", "monero").reason, /held/);
  assert.equal(directPairAdmission("dogecoin", "monero").reason, "NO_DIRECT_PROTOCOL");
  assert.equal(directPairAdmission("bitcoin-cash", "monero").reason, "HELD_RISK_OF_LOSS");
  assert.throws(() => planRoute("dogecoin", "monero", { policy: "ANYTHING" }), /routing policy/);
});

test("no pair against XMR is offered while an absent participant can lose coins", () => {
  for (const other of COINS.filter((c) => c !== "monero")) {
    for (const environment of TEST_ENVIRONMENTS) {
      assert.equal(directPairAdmission("monero", other, { environment }).admissible, false, other);
    }
  }
});

test("ETH and SOL: direct with every coin but XMR; in public only the pairs settled there", () => {
  const settled = ["bitcoin/ethereum", "bitcoin/solana", "ethereum/solana"];
  for (const chain of ["ethereum", "solana"]) {
    for (const other of COINS.filter((c) => c !== chain)) {
      assert.equal(directPairAdmission(chain, other).admissible, other !== "monero", `${chain}/${other}`);
      assert.equal(directPairAdmission(chain, other, { environment: "PUBLIC_TEST" }).admissible,
        settled.includes([chain, other].sort().join("/")), `${chain}/${other}`);
    }
  }
});

test("the matcher ignores offers of an unavailable pair", () => {
  for (const [a, b, matches] of [["dogecoin", "monero", 0], ["bitcoin-cash", "monero", 0], ["bitcoin", "litecoin", 1]]) {
    const book = [offer("maker:alice", asset(a), asset(b)), offer("maker:bob", asset(b), asset(a))];
    assert.equal(matchOffers(book, { nowUnixMs: 1_900_000_000_000 }).length, matches, `${a}/${b}`);
  }
});

test("each environment offers only the pairs run there, free of any commission", () => {
  const count = (environment) => {
    const pairs = listDirectPairs({ environment }).filter((p) => p.admissible);
    assert.ok(pairs.every((p) => p.intermediateAsset === null && p.platformFeeBps === 0));
    return pairs.length;
  };
  assert.deepEqual(TEST_ENVIRONMENTS, ["LABORATORY", "PUBLIC_TEST"]);
  assert.equal(count("PUBLIC_TEST"), 9, "BTC/XMR was run there but is held");
  assert.equal(count("LABORATORY"), 28, "36 pairs less the 8 against XMR");
  assert.throws(() => listDirectPairs({ environment: "MAINNET" }), /unknown test environment/);
});

test("the private real environment is no test environment, and opens only the coins that are ready", () => {
  assert.ok(!TEST_ENVIRONMENTS.includes(REAL_ENVIRONMENT));
  const open = listDirectPairs({ environment: REAL_ENVIRONMENT }).filter((p) => p.admissible).map((p) => [p.a, p.b].sort().join("/")).sort();
  const ready = ["bitcoin", "bitcoin-cash", "dogecoin", "ethereum", "litecoin", "pearl", "solana", "zcash"];
  assert.deepEqual(open, ready.flatMap((a, i) => ready.slice(i + 1).map((b) => [a, b].sort().join("/"))).sort());
  assert.equal(directPairAdmission("bitcoin", "monero", { environment: REAL_ENVIRONMENT }).reason, "HELD_RISK_OF_LOSS");
  const real = { giveAsset: asset("litecoin", "mainnet"), wantAsset: asset("dogecoin", "mainnet") };
  assertDirectOffer(real, { environment: REAL_ENVIRONMENT });
  for (const environment of TEST_ENVIRONMENTS) assert.throws(() => assertDirectOffer(real, { environment }), /not a network/);
  assert.throws(() => assertDirectOffer({ ...real, wantAsset: asset("dogecoin") }, { environment: REAL_ENVIRONMENT }), /not a network/);
});

test("an offer on a real-money network, or of the other environment, is refused", () => {
  const good = { giveAsset: asset("bitcoin"), wantAsset: asset("litecoin") };
  assertDirectOffer(good);
  for (const networkId of ["mainnet", "mainnet-beta", "signet"]) {
    assert.throws(() => assertDirectOffer({ ...good, giveAsset: asset("bitcoin", networkId) }), /not a network/);
  }
  assertDirectOffer({ giveAsset: asset("bitcoin", "signet"), wantAsset: asset("litecoin", "testnet") }, { environment: "PUBLIC_TEST" });
});
