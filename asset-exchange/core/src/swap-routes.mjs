import { invariant } from "./errors.mjs";
import { PAIR_STATUSES, getPairProtocol, listPairProtocols } from "./pair-protocols.mjs";
import { DEFAULT_ROUTING_POLICY, ROUTING_POLICIES, requireRoutingPolicy } from "./exchange-policy.mjs";

// Route planning between any two chains. A pair with a tested non-custodial protocol is traded
// directly. Since 2026-12-24 the default policy is DIRECT_ONLY: any other pair is refused, and the
// rest of this file is history, reachable only with `policy: "INDIRECT_HISTORICAL"`.
// Under that policy the trade is split into several independent swaps through intermediate
// chains, each leg a pair with its own tested protocol, for example
//   XMR -> LTC (adaptor signatures)  then  LTC -> DOGE (HTLC).
// The chains and legs come from the pair records only: a chain added there with tested pairs is
// reachable from every other chain without touching this file.
// Each leg is atomic and non-custodial on its own. The route as a whole is NOT atomic: between
// two legs the user holds the intermediate coin in their own wallet, so they carry its price risk,
// and if no counterparty takes the next leg they simply keep it. Nobody else ever holds the funds.
// The planner says so explicitly; a UI must show it before the first leg starts.

// Preferred intermediates, most liquid and fastest first; any other chain may still be used.
export const INTERMEDIATE_CHAINS = Object.freeze(["litecoin", "bitcoin"]);
export const MAX_LEGS = 3;
const rank = (status) => PAIR_STATUSES.indexOf(status);
const preference = (chain) => {
  const i = INTERMEDIATE_CHAINS.indexOf(chain);
  return i === -1 ? INTERMEDIATE_CHAINS.length : i;
};

// `pairs` replaces the pair records, for tests only: same fields as listPairProtocols().
const lookup = (pairs) => (a, b) => pairs.find((p) => (p.a === a && p.b === b) || (p.a === b && p.b === a))
  ?? getPairProtocol(a, b);

export function listRouteChains(pairs = listPairProtocols()) {
  const chains = new Set();
  for (const p of pairs) {
    if (p.protocol !== "NONE") chains.add(p.a).add(p.b);
  }
  return [...chains].sort();
}

function usable(minStatus) {
  invariant(PAIR_STATUSES.includes(minStatus), "ROUTE_STATUS", "unknown status");
  const floor = rank(minStatus);
  return (p) => p.protocol !== "NONE" && rank(p.status) >= floor;
}

function leg(from, to, pair) {
  return Object.freeze({ from, to, protocol: pair.protocol, status: pair.status });
}

// Every simple path of at most maxLegs usable pairs, best first: the most qualified weakest leg,
// then the fewest legs, then the preferred intermediates, then by name so that the answer never
// depends on the order of the records.
function paths(fromChain, toChain, ok, maxLegs, pairs) {
  const edges = new Map();
  for (const p of pairs) {
    if (!ok(p) || p.hold) continue;
    for (const [x, y] of [[p.a, p.b], [p.b, p.a]]) {
      if (!edges.has(x)) edges.set(x, []);
      edges.get(x).push(y);
    }
  }
  const found = [];
  const walk = (path) => {
    const here = path[path.length - 1];
    if (here === toChain) {
      found.push(path);
      return;
    }
    if (path.length > maxLegs) return;
    for (const next of edges.get(here) ?? []) {
      if (!path.includes(next)) walk([...path, next]);
    }
  };
  walk([fromChain]);
  const scored = found.map((path) => {
    const legs = path.slice(1).map((to, i) => lookup(pairs)(path[i], to));
    return { path, pairs: legs, weakest: Math.min(...legs.map((p) => rank(p.status))),
      cost: path.slice(1, -1).map(preference), name: path.join(">") };
  });
  const compare = (a, b) => b.weakest - a.weakest || a.path.length - b.path.length
    || a.cost.reduce((s, c) => s + c, 0) - b.cost.reduce((s, c) => s + c, 0)
    || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
  return scored.sort(compare);
}

// `only`: the chains the user can hold (wallets or nodes at hand); no leg touches another chain.
export function planRoute(fromChain, toChain,
  { minStatus = "LAB_TESTED", maxLegs = MAX_LEGS, pairs = listPairProtocols(), only = null,
    policy = DEFAULT_ROUTING_POLICY } = {}) {
  requireRoutingPolicy(policy);
  invariant(typeof fromChain === "string" && typeof toChain === "string" && fromChain !== toChain,
    "ROUTE_CHAINS", "two distinct chain ids required");
  if (only !== null) {
    invariant(Array.isArray(only) && only.includes(fromChain) && only.includes(toChain), "ROUTE_ONLY",
      "only must list the chains at hand, both ends included");
    pairs = pairs.filter((p) => only.includes(p.a) && only.includes(p.b));
  }
  invariant(Number.isInteger(maxLegs) && maxLegs >= 1 && maxLegs <= 6, "ROUTE_LEGS", "maxLegs must be 1 to 6");
  const ok = usable(minStatus);

  const direct = lookup(pairs)(fromChain, toChain);
  if (ok(direct) && !direct.hold) {
    return Object.freeze({ kind: "DIRECT", policy, atomicEndToEnd: true, custody: "NONE", through: Object.freeze([]),
      legs: Object.freeze([leg(fromChain, toChain, direct)]) });
  }

  if (policy === ROUTING_POLICIES.DIRECT_ONLY) {
    return Object.freeze({ kind: "NONE", atomicEndToEnd: false, custody: "NONE", through: Object.freeze([]),
      legs: Object.freeze([]), policy,
      reason: direct.hold ? `${fromChain}/${toChain} is held: ${direct.hold}`
        : `no direct protocol for ${fromChain}/${toChain} (${direct.status}); indirect routes are disabled` });
  }

  const best = paths(fromChain, toChain, ok, maxLegs, pairs)[0];
  if (!best) {
    return Object.freeze({ kind: "NONE", atomicEndToEnd: false, custody: "NONE", through: Object.freeze([]),
      legs: Object.freeze([]),
      reason: `no direct protocol for ${fromChain}/${toChain} (${direct.status}) and no route of at most ${maxLegs} swaps at ${minStatus} or above` });
  }
  const through = Object.freeze(best.path.slice(1, -1));
  return Object.freeze({
    kind: through.length === 1 ? "TWO_LEGS" : "MULTI_LEGS",
    policy,
    atomicEndToEnd: false,
    custody: "NONE",
    via: through[0],
    through,
    directPair: Object.freeze({ status: direct.status, blocker: direct.blocker }),
    legs: Object.freeze(best.pairs.map((p, i) => leg(best.path[i], best.path[i + 1], p))),
    userExposure: `between the swaps the user holds ${through.join(", then ")} in their own wallet: price risk on it, and if a later swap finds no counterparty the user keeps it. Each swap is atomic on its own; no third party holds funds.`
  });
}

// One plan for every ordered pair of known chains: what "everything exchangeable" means today.
export function routeTable(options = {}) {
  const chains = listRouteChains(options.pairs);
  const table = [];
  for (const from of chains) {
    for (const to of chains) {
      if (from !== to) table.push(Object.freeze({ from, to, plan: planRoute(from, to, options) }));
    }
  }
  return Object.freeze(table);
}
