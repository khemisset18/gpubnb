import { invariant } from "./errors.mjs";
import { PAIR_STATUSES, getPairProtocol, listPairProtocols } from "./pair-protocols.mjs";

// Owner decision of 2026-12-24: a coin is exchanged directly against another one, or not at all.
// DIRECT_ONLY is the default everywhere (planner, matcher, API, interface). A pair that is not
// available is refused with its reason; it is never replaced by a route through another coin.
// INDIRECT_HISTORICAL only keeps the older two-swap research reproducible. It must be asked for by
// name in a call; no configuration, environment variable or HTTP request can select it.
export const ROUTING_POLICIES = Object.freeze({
  DIRECT_ONLY: "DIRECT_ONLY",
  INDIRECT_HISTORICAL: "INDIRECT_HISTORICAL"
});
export const DEFAULT_ROUTING_POLICY = ROUTING_POLICIES.DIRECT_ONLY;

// Test environments. A pair is offered in one of them when it was run there against real nodes.
export const TEST_ENVIRONMENTS = Object.freeze(["LABORATORY", "PUBLIC_TEST"]);

// Owner decision of 2026-12-27: real networks, for the owner alone, a few euros, before any audit. It is not a test
// environment and never a default: a caller must name it. The commercial decision stays NO-GO.
export const REAL_ENVIRONMENT = "MAIN_PRIVATE";
// Ethereum and Solana also need our contract on their real network: until then their programs do not open them (common.py).
const REAL_CHAINS = Object.freeze(["bitcoin", "litecoin", "dogecoin", "bitcoin-cash", "zcash", "pearl", "ethereum", "solana"]);

// The networks an offer may name in each environment. Real-money networks are in none of the test ones.
const NETWORKS = Object.freeze({
  LABORATORY: Object.freeze(["regtest", "simnet", "fakechain", "private", "localnet"]),
  PUBLIC_TEST: Object.freeze(["signet", "testnet", "testnet2", "testnet4", "stagenet", "chipnet", "sepolia", "devnet"]),
  MAIN_PRIVATE: Object.freeze(["mainnet"])
});

const LAB_RANK = PAIR_STATUSES.indexOf("LAB_TESTED");

function requireEnvironment(environment) {
  invariant(TEST_ENVIRONMENTS.includes(environment) || environment === REAL_ENVIRONMENT, "PAIR_ENVIRONMENT", "unknown test environment");
}

export function requireRoutingPolicy(policy) {
  invariant(Object.hasOwn(ROUTING_POLICIES, policy), "ROUTING_POLICY", "unknown routing policy");
  return policy;
}

// { admissible, reason }: reason is a stable code, detail the recorded blocker.
export function directPairAdmission(chainA, chainB, { environment = "LABORATORY", pair = null } = {}) {
  requireEnvironment(environment);
  const p = pair ?? getPairProtocol(chainA, chainB);
  const refuse = (reason, detail) => Object.freeze({ admissible: false, reason, detail });
  if (p.protocol === "NONE" || PAIR_STATUSES.indexOf(p.status) < LAB_RANK) {
    return refuse("NO_DIRECT_PROTOCOL", p.blocker);
  }
  if (p.hold) return refuse("HELD_RISK_OF_LOSS", p.hold);
  if (environment === "PUBLIC_TEST" && p.publicTest !== true) {
    return refuse("NOT_TESTED_ON_PUBLIC_NETWORK", "not run on public test networks");
  }
  if (environment === REAL_ENVIRONMENT && !(REAL_CHAINS.includes(p.a) && REAL_CHAINS.includes(p.b))) {
    return refuse("NOT_READY_ON_REAL_NETWORK", "no reader, server or contract for the real network of this coin yet");
  }
  return Object.freeze({ admissible: true, reason: null, detail: null });
}

export function assertDirectPair(chainA, chainB, options) {
  const verdict = directPairAdmission(chainA, chainB, options);
  invariant(verdict.admissible, "PAIR_NOT_DIRECT",
    `${chainA}/${chainB} cannot be exchanged directly (${verdict.reason}); no other route is proposed`);
}

// An offer names both networks: they must belong to the selected test environment.
export function assertDirectOffer(offer, { environment = "LABORATORY" } = {}) {
  requireEnvironment(environment);
  for (const asset of [offer.giveAsset, offer.wantAsset]) {
    invariant(NETWORKS[environment].includes(asset.networkId), "OFFER_NETWORK",
      `${asset.chainId} ${asset.networkId} is not a network of ${environment}`);
  }
  assertDirectPair(offer.giveAsset.chainId, offer.wantAsset.chainId, { environment });
}

// Every recorded pair with its verdict; the interface may only propose the admissible ones.
export function listDirectPairs({ environment = "LABORATORY" } = {}) {
  requireEnvironment(environment);
  return Object.freeze(listPairProtocols().map((p) => {
    const { admissible, reason, detail } = directPairAdmission(p.a, p.b, { environment, pair: p });
    return Object.freeze({ a: p.a, b: p.b, protocol: p.protocol, status: p.status, direct: true,
      intermediateAsset: null, platformFeeBps: 0, admissible, reason, detail });
  }));
}
