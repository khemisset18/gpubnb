import { invariant } from "./errors.mjs";

// Qualification ladder required by the owner (mission of 2026-12-15).
// Each step requires the evidence of all previous steps.
export const PAIR_STATUSES = Object.freeze([
  "BLOCKED",            // no safe non-custodial protocol identified yet
  "RESEARCH",           // protocol identified, nothing executed
  "IMPLEMENTED",        // code exists, not run against real nodes
  "LAB_TESTED",         // run against real Regtest/Testnet/Stagenet nodes
  "INTERNAL_QUALIFIED", // full adversarial matrix + independent recovery
  "AUDITED",            // independent external review
  "COMMERCIAL"          // owner + legal authorisation (MiCA/AMLR)
]);

// Protocol families. A pair never borrows another pair's protocol silently.
export const PAIR_PROTOCOLS = Object.freeze({
  // Both chains have hash-locks + time-locks in script: classic HTLC.
  HTLC_SECRET_HASH_V1: "HTLC_SECRET_HASH_V1",
  // One side is Monero (no script): 2-of-2 lock on the scripted chain,
  // adaptor signatures revealing the XMR spend key share (Gugger 2020,
  // implemented by BasicSwap). Never a transposed HTLC on Monero.
  ADAPTOR_SIG_XMR_V1: "ADAPTOR_SIG_XMR_V1",
  NONE: "NONE"
});

// publicTest: settled at least once on public test networks (evidence folders 2026-12-19 to 2026-12-26).
// hold: tested, but kept closed because of an observed risk of loss; no policy may offer it.
// Every pair against Monero is held (2026-12-25): the holder of the other coin who stays offline past the second delay
// loses it, by design of the protocol. A warning is not a protection; no watcher that cannot steal is qualified yet.
const XMR_HOLD = "the holder of the other coin loses it when offline past the second delay; no qualified protection";
const RECORDS = [
  { a: "bitcoin", b: "monero", hold: XMR_HOLD, publicTest: true, protocol: "ADAPTOR_SIG_XMR_V1", status: "LAB_TESTED",
    evidence: "run 49444350719 job btc-xmr: BasicSwap TestBTC 7/7 on Regtest (full swap both ways, leader and follower refunds, recovery when the XMR lock never comes, bad prevouts, fee validation); chain-A lock reorg mid-swap: safe stall, no XMR lock sent, leader coins unspent (run 49685741897); with the GPUbnb lock watcher the same reorg completes the swap, and a Monero-side reorg of the XMR lock (pop_blocks on every monerod) completes too (run 49688790683); sidecar attached via BasicSwap's JSON API rebroadcasts the lock end to end, and a Monero reorg after the A-lock release still completes (run 49696806692)",
    blocker: "independent recovery tool, external signer, Mainnet fee policy, external audit; sidecar not yet run against a public testnet or Mainnet node" },
  { a: "litecoin", b: "monero", hold: XMR_HOLD, protocol: "ADAPTOR_SIG_XMR_V1", status: "LAB_TESTED",
    evidence: "run 49444350719 job ltc-xmr: BasicSwap TestLTC 6/6 swap scenarios on Regtest; fee-validation test is Bitcoin-specific (relay fee 100 vs LTC 1000) and still to qualify for LTC; chain-A lock reorg mid-swap: safe stall, no XMR lock sent, leader coins unspent (run 49685741897); with the GPUbnb lock watcher the same reorg completes the swap, and a Monero-side reorg of the XMR lock (pop_blocks on every monerod) completes too (run 49688790683); sidecar attached via BasicSwap's JSON API rebroadcasts the lock end to end, and a Monero reorg after the A-lock release still completes (run 49696806692)",
    blocker: "same as BTC/XMR; MWEB lock outputs not qualified; sidecar not yet run against a public testnet or Mainnet node" },
  { a: "bitcoin-cash", b: "monero", hold: "a late refund let the other party take the BCH in the laboratory (2026-12-22)", protocol: "ADAPTOR_SIG_XMR_V1", status: "LAB_TESTED",
    evidence: "2026-12-22-direct-bch-xmr: BasicSwap TestBCH on Regtest with BCH Node 29.2.0: full swap both ways, leader and follower refunds, mercy recovery after a restart; the BCH side is a covenant script, not SegWit",
    blocker: "with one block per second the leader refunded too late and the follower took the BCH: the leader must stay online and the Mainnet time-locks must be checked; public test network not tried, chain reorganisations not tried, external signer, independent audit" },
  { a: "pearl", b: "monero", hold: XMR_HOLD, protocol: "ADAPTOR_SIG_XMR_V1", status: "LAB_TESTED",
    evidence: "2026-12-24-direct-xmr-engine: crash-safe engine, one program per party, on pearld 1.6.3 Simnet (two nodes) and Monero 0.18.5.5 Regtest: 21/21 (settlement, refunds, SIGKILL at every durable step, reorganisations, outages, lost or altered messages, lost journal, delays enforced by the nodes); first bench in 2026-12-24-direct-prl-xmr",
    blocker: "the Taproot adaptor signature is our own code, not audited and not constant-time: laboratory only; the PRL holder must be online before the second delay or loses the PRL; pre-signed refund has a fixed fee, congestion not tried; no public test network run; external signer; PRL: asset identity pending" },
  { a: "dogecoin", b: "monero", protocol: "ADAPTOR_SIG_XMR_V1", status: "BLOCKED",
    evidence: "BasicSwap ba9db2e refuses DOGE->XMR and XMR->DOGE on Regtest (run 49454189123): 'not currently supported'; still refused in its release 0.19.7 (source read 2026-12-24)",
    blocker: "DOGE has no SegWit: the pre-signed refund chain spends a malleable lock txid; needs a malleability-safe design and audit" },
  { a: "zcash", b: "monero", hold: XMR_HOLD, protocol: "ADAPTOR_SIG_XMR_V1", status: "LAB_TESTED",
    evidence: "2026-12-24-direct-xmr-engine: same engine, ECDSA adaptor signatures and cross-curve proof of the BasicSwap libsecp256k1 fork, on Zebra 8.0.1 Regtest (two nodes) and Monero 0.18.5.5 Regtest: 22/22 with absolute time-locks, and no money moves when a network upgrade is ahead",
    blocker: "no independent audit of the engine and contracts; a network upgrade not announced by the node would void the pre-signed refund; the ZEC holder must be online before the second delay or loses the ZEC; pre-signed refund has a fixed fee, congestion not tried; no public test network run; external signer; AMLR Art. 79 (ZEC, XMR)" },
  { a: "bitcoin", b: "dogecoin", publicTest: true, protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "BTC/DOGE end to end on Bitcoin Core 31.1 + Dogecoin Core 1.14.9 Regtest, 10/10 including reorgs, fee ladder and external signer, with amounts taken from a match computed by two P2P order-book nodes over TCP gossip (run 50141736275); BasicSwap adaptor signatures also passed 5/5 (run 49444350719 job btc-doge)",
    blocker: "no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" },
  { a: "bitcoin", b: "litecoin", publicTest: true, protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "run 49444835052 job ltc-btc-swap: one-harness HTLC swap on two Regtest nodes, 6/6 (swap, time-lock ordering, refunds, under-funded lock); hardening run 49680768598: cross-chain reorgs, fee floor, RBF/CPFP; external signer (LTC/BTC, LTC/DOGE)",
    blocker: "no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" },
  { a: "dogecoin", b: "litecoin", protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "LTC/DOGE end to end on Litecoin Core 0.21.5.8 + Dogecoin Core 1.14.9 Regtest, 6/6 (run 49448860668); hardening run 49680768598: cross-chain reorgs, fee floor, RBF/CPFP; external signer (LTC/BTC, LTC/DOGE)",
    blocker: "no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" },
  { a: "bitcoin", b: "zcash", publicTest: true, protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "BTC/ZEC end to end on Bitcoin Core 31.1 + Zebra 7.1.0 Regtest, 4/4 (run 49447910374); hardening run 49680768598: cross-chain reorgs, fee floor, RBF/CPFP",
    blocker: "no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified; AMLR Art. 79 (ZEC)" },
  { a: "litecoin", b: "zcash", protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "LTC/ZEC end to end on Litecoin Core 0.21.5.8 + Zebra 7.1.0 Regtest, 4/4 (run 49447188367); hardening run 49680768598: cross-chain reorgs, fee floor, RBF/CPFP",
    blocker: "no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified; AMLR Art. 79 (ZEC)" },
  { a: "dogecoin", b: "zcash", protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "DOGE/ZEC end to end on Dogecoin Core 1.14.9 + Zebra 7.1.0 Regtest, 4/4 (run 49448860668); hardening run 49680768598: cross-chain reorgs, fee floor, RBF/CPFP",
    blocker: "no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified; AMLR Art. 79 (ZEC)" },
  { a: "bitcoin", b: "bitcoin-cash", publicTest: true, protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "asset-exchange/qualification/evidence/2026-12-19: swap_engine on real Regtest/Simnet nodes (settlement, refunds, SIGKILL at every durable step, reorgs, lost journal and order book, dead signer)",
    blocker: "BCH: no SegWit and no replacement by fee; no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" },
  { a: "bitcoin-cash", b: "dogecoin", protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "asset-exchange/qualification/evidence/2026-12-19: swap_engine on real Regtest/Simnet nodes (settlement, refunds, SIGKILL at every durable step, reorgs, lost journal and order book, dead signer)",
    blocker: "BCH: no SegWit and no replacement by fee; no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" },
  { a: "bitcoin-cash", b: "litecoin", protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "asset-exchange/qualification/evidence/2026-12-19: swap_engine on real Regtest/Simnet nodes (settlement, refunds, SIGKILL at every durable step, reorgs, lost journal and order book, dead signer)",
    blocker: "BCH: no SegWit and no replacement by fee; no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" },
  { a: "bitcoin-cash", b: "zcash", protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "asset-exchange/qualification/evidence/2026-12-19: swap_engine on real Regtest/Simnet nodes (settlement, refunds, SIGKILL at every durable step, reorgs, lost journal and order book, dead signer)",
    blocker: "BCH: no SegWit and no replacement by fee; no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified; AMLR Art. 79 (ZEC)" },
  { a: "bitcoin", b: "pearl", publicTest: true, protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "asset-exchange/qualification/evidence/2026-12-19: swap_engine on real Regtest/Simnet nodes (settlement, refunds, SIGKILL at every durable step, reorgs, lost journal and order book, dead signer)",
    blocker: "PRL: asset identity pending, young network, incompatible node releases on one chain; no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" },
  { a: "dogecoin", b: "pearl", protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "asset-exchange/qualification/evidence/2026-12-19: swap_engine on real Regtest/Simnet nodes (settlement, refunds, SIGKILL at every durable step, reorgs, lost journal and order book, dead signer)",
    blocker: "PRL: asset identity pending, young network, incompatible node releases on one chain; no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" },
  { a: "litecoin", b: "pearl", protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "asset-exchange/qualification/evidence/2026-12-19: swap_engine on real Regtest/Simnet nodes (settlement, refunds, SIGKILL at every durable step, reorgs, lost journal and order book, dead signer)",
    blocker: "PRL: asset identity pending, young network, incompatible node releases on one chain; no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" },
  { a: "pearl", b: "zcash", publicTest: true, protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "asset-exchange/qualification/evidence/2026-12-19: swap_engine on real Regtest/Simnet nodes (settlement, refunds, SIGKILL at every durable step, reorgs, lost journal and order book, dead signer)",
    blocker: "PRL: asset identity pending, young network, incompatible node releases on one chain; no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified; AMLR Art. 79 (ZEC)" },
  { a: "bitcoin-cash", b: "pearl", protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED",
    evidence: "asset-exchange/qualification/evidence/2026-12-19: swap_engine on real Regtest/Simnet nodes (settlement, refunds, SIGKILL at every durable step, reorgs, lost journal and order book, dead signer)",
    blocker: "PRL: asset identity pending, young network, incompatible node releases on one chain; no independent audit; Mainnet fee and congestion behaviour not measured; hardware signer not qualified" }
];

// Ether and SOL (2026-12-25): same HTLC, held by a contract. One campaign, one engine, so one record for all.
const ACCOUNT_EVIDENCE = "asset-exchange/qualification/evidence/2026-12-25-eth-sol: swap_engine on real private nodes (geth + reth, Agave test validator): settlement, refunds, SIGKILL at every durable step, outages, reorganisations of Ethereum, congestion, lost deposits, attacks on both contracts";
const ACCOUNT_BLOCKER = {
  ethereum: "ETH: unmodified Boltz EtherSwap contract, our deployment and engine not audited; the buyer needs a little ETH for the claim",
  solana: "SOL: our own program, not audited; laboratory with a single validator; the buyer needs a little SOL for the claim"
};
// Settled both ways on Signet, Sepolia and Devnet: 2026-12-25-eth-sol and 2026-12-26-public-app.
const PUBLIC_ACCOUNT_PAIRS = new Set(["bitcoin/ethereum", "bitcoin/solana", "ethereum/solana"]);
const COMMON_BLOCKER = "Mainnet fee and congestion behaviour not measured; hardware signer not qualified";
const HTLC_CHAINS = ["bitcoin", "bitcoin-cash", "dogecoin", "litecoin", "pearl", "zcash"];
for (const [a, b] of [...HTLC_CHAINS.flatMap((c) => [[c, "ethereum"], [c, "solana"]]), ["ethereum", "solana"]]) {
  const publicTest = PUBLIC_ACCOUNT_PAIRS.has(`${a}/${b}`);
  RECORDS.push({ a, b, publicTest, protocol: "HTLC_SECRET_HASH_V1", status: "LAB_TESTED", evidence: ACCOUNT_EVIDENCE,
    blocker: [ACCOUNT_BLOCKER[a], ACCOUNT_BLOCKER[b], a === "pearl" ? "PRL: asset identity pending" : null,
      a === "zcash" ? "AMLR Art. 79 (ZEC)" : null,
      publicTest ? null : "no public test network run", COMMON_BLOCKER].filter(Boolean).join("; ") });
}
RECORDS.push(
  { a: "ethereum", b: "monero", protocol: "ADAPTOR_SIG_XMR_V1", status: "RESEARCH", evidence: null,
    blocker: "a published implementation exists (AthanorLabs/atomic-swap) but its last release dates from December 2023; not run here; needs a maintained and audited contract" },
  { a: "monero", b: "solana", protocol: "ADAPTOR_SIG_XMR_V1", status: "BLOCKED", evidence: null,
    blocker: "no published and independently audited protocol found; writing one would be new cryptography" });

function pairKey(chainA, chainB) {
  return [chainA, chainB].sort().join("<>");
}

const INDEX = new Map();
for (const r of RECORDS) {
  invariant(PAIR_STATUSES.includes(r.status), "PAIR_STATUS", `invalid status for ${r.a}/${r.b}`);
  invariant(Object.hasOwn(PAIR_PROTOCOLS, r.protocol), "PAIR_PROTOCOL", `invalid protocol for ${r.a}/${r.b}`);
  const key = pairKey(r.a, r.b);
  invariant(!INDEX.has(key), "PAIR_DUPLICATE", `duplicate pair ${key}`);
  INDEX.set(key, Object.freeze({ ...r, key }));
}

export function listPairProtocols() {
  return [...INDEX.values()];
}

export function getPairProtocol(chainA, chainB) {
  invariant(typeof chainA === "string" && typeof chainB === "string" && chainA !== chainB,
    "PAIR_CHAINS", "two distinct chain ids required");
  return INDEX.get(pairKey(chainA, chainB)) ?? Object.freeze({
    a: chainA, b: chainB, key: pairKey(chainA, chainB), protocol: "NONE", status: "BLOCKED",
    evidence: null, blocker: "no qualified non-custodial protocol recorded for this pair"
  });
}

// Settlement may only start for a pair that is commercially authorised.
// No pair is today: matching still works, settlement stays closed.
export function pairSettlementAllowed(chainA, chainB) {
  return getPairProtocol(chainA, chainB).status === "COMMERCIAL";
}
