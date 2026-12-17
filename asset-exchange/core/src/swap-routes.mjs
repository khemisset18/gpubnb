import { invariant } from "./errors.mjs";
import { PAIR_STATUSES, getPairProtocol } from "./pair-protocols.mjs";

// Route planning for pairs that have no direct non-custodial protocol (XMR/DOGE) or no
// implementation of one yet (ZEC/XMR). Such a trade is split into two independent swaps through
// an intermediate chain that has a tested protocol with both ends, for example
//   XMR -> LTC (adaptor signatures)  then  LTC -> DOGE (HTLC).
// Each leg is atomic and non-custodial on its own. The route as a whole is NOT atomic: between
// the two legs the user holds the intermediate coin in their own wallet, so they carry its price
// risk, and if no counterparty takes the second leg they simply keep it. Nobody else ever holds
// the funds. The planner says so explicitly; a UI must show it before the first leg starts.

export const INTERMEDIATE_CHAINS = Object.freeze(["litecoin", "bitcoin"]);
const rank = (status) => PAIR_STATUSES.indexOf(status);

export function planRoute(fromChain, toChain, { minStatus = "LAB_TESTED" } = {}) {
  invariant(typeof fromChain === "string" && typeof toChain === "string" && fromChain !== toChain,
    "ROUTE_CHAINS", "two distinct chain ids required");
  invariant(PAIR_STATUSES.includes(minStatus), "ROUTE_STATUS", "unknown status");
  const floor = rank(minStatus);
  const ok = (p) => p.protocol !== "NONE" && rank(p.status) >= floor;

  const direct = getPairProtocol(fromChain, toChain);
  if (ok(direct)) {
    return Object.freeze({ kind: "DIRECT", atomicEndToEnd: true, custody: "NONE",
      legs: [Object.freeze({ from: fromChain, to: toChain, protocol: direct.protocol, status: direct.status })] });
  }

  const candidates = [];
  for (const via of INTERMEDIATE_CHAINS) {
    if (via === fromChain || via === toChain) continue;
    const first = getPairProtocol(fromChain, via);
    const second = getPairProtocol(via, toChain);
    if (ok(first) && ok(second)) {
      candidates.push({ via, first, second, weakest: Math.min(rank(first.status), rank(second.status)) });
    }
  }
  if (candidates.length === 0) {
    return Object.freeze({ kind: "NONE", atomicEndToEnd: false, custody: "NONE", legs: [],
      reason: `no direct protocol for ${fromChain}/${toChain} (${direct.status}) and no route through ${INTERMEDIATE_CHAINS.join(" or ")} at ${minStatus} or above` });
  }
  // Prefer the route whose weakest leg is the most qualified, then the faster intermediate (LTC first).
  candidates.sort((a, b) => b.weakest - a.weakest || INTERMEDIATE_CHAINS.indexOf(a.via) - INTERMEDIATE_CHAINS.indexOf(b.via));
  const best = candidates[0];
  return Object.freeze({
    kind: "TWO_LEGS",
    atomicEndToEnd: false,
    custody: "NONE",
    via: best.via,
    directPair: Object.freeze({ status: direct.status, blocker: direct.blocker }),
    legs: [
      Object.freeze({ from: fromChain, to: best.via, protocol: best.first.protocol, status: best.first.status }),
      Object.freeze({ from: best.via, to: toChain, protocol: best.second.protocol, status: best.second.status })
    ],
    userExposure: `between the two swaps the user holds ${best.via} in their own wallet: price risk on it, and if the second swap finds no counterparty the user keeps it. Each swap is atomic on its own; no third party holds funds.`
  });
}
