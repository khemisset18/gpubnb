#!/usr/bin/env node
// Lab bridge between the serverless order book and the Regtest swap harness.
// Two order-book nodes (Alice, Bob) run as separate TCP peers on this machine. Alice signs an
// offer giving the long-leg asset, Bob signs the opposite offer; the offers travel over the
// gossip protocol, and each node computes the match on its own. The script checks that both
// nodes found the same match, then prints the amounts the swap harness must use (PAIR_MATCH).
//
//   node regtest-match.mjs --long bitcoin --short dogecoin --long-amount 400000000 --short-amount 100000000000
import { createUnsignedOffer } from "../../core/src/index.mjs";
import { freeFeePolicy } from "../../core/src/fee-policy.mjs";
import { generateMakerKey, signOffer } from "../../wallet-agent/p2p-book-signer.mjs";
import { createGossipNode, waitForConvergence } from "../src/gossip-node.mjs";

const TICKER = { litecoin: "LTC", bitcoin: "BTC", dogecoin: "DOGE", zcash: "ZEC_TRANSPARENT", "bitcoin-cash": "BCH", pearl: "PRL",
  ethereum: "ETH", solana: "SOL" };
const DECIMALS = { ethereum: 18, solana: 9 };
const NETWORK = { ethereum: "private", solana: "localnet" };

function arg(name) {
  const i = process.argv.indexOf(`--${name}`);
  if (i < 0 || i + 1 >= process.argv.length) throw new Error(`--${name} required`);
  return process.argv[i + 1];
}

const longChain = arg("long");
const shortChain = arg("short");
const longAmount = arg("long-amount");
const shortAmount = arg("short-amount");
const asset = (chainId) => ({ chainId, networkId: NETWORK[chainId] ?? "regtest", assetType: "NATIVE",
  assetId: chainId === "zcash" ? "ZEC_TRANSPARENT" : `${TICKER[chainId]}_NATIVE`, decimals: DECIMALS[chainId] ?? 8 });
const key = (a) => `${a.chainId}|${a.networkId}|${a.assetType}|${a.assetId}|${a.decimals}`;
const nonce = () => `LAB${Date.now().toString(36).toUpperCase()}${Math.random().toString(36).slice(2, 10).toUpperCase()}`;

function makeOffer(maker, give, giveAmt, want, wantAmt, id) {
  return createUnsignedOffer({ offerId: id, deploymentId: "ae-p2p-regtest", maker,
    giveAsset: give, giveAmountAtomic: giveAmt, wantAsset: want, wantAmountAtomic: wantAmt,
    expiryUnixMs: Date.now() + 3_600_000, nonce: nonce(), policyEpoch: 0, feePolicy: freeFeePolicy(key(give)) });
}

const aliceKey = generateMakerKey();
const bobKey = generateMakerKey();
const aliceNode = createGossipNode();
const bobNode = createGossipNode();
const port = (await aliceNode.listen()).port;
await bobNode.listen();
await bobNode.connect(port);

const L = asset(longChain);
const S = asset(shortChain);
aliceNode.publishOffer(signOffer(makeOffer(aliceKey.maker, L, longAmount, S, shortAmount, "lab-alice-offer"), aliceKey.signingKeyPem));
bobNode.publishOffer(signOffer(makeOffer(bobKey.maker, S, shortAmount, L, longAmount, "lab-bob-offer"), bobKey.signingKeyPem));
const digest = await waitForConvergence([aliceNode, bobNode]);

const now = Date.now();
const seenByAlice = aliceNode.book.matches({ nowUnixMs: now });
const seenByBob = bobNode.book.matches({ nowUnixMs: now });
await Promise.all([aliceNode.close(), bobNode.close()]);
if (seenByAlice.length !== 1 || JSON.stringify(seenByAlice) !== JSON.stringify(seenByBob)) {
  console.error("the two nodes did not compute the same single match");
  process.exit(1);
}
const m = seenByAlice[0];
const longLeg = m.legs.find((l) => l.assetKey === key(L));
const shortLeg = m.legs.find((l) => l.assetKey === key(S));
console.log(JSON.stringify({
  matchId: m.matchId,
  bookDigest: digest,
  transport: "tcp-gossip",
  protocol: m.protocol,
  pairStatus: m.pairStatus,
  custody: m.custody,
  feesAtomic: m.fees.map((f) => f.feeAtomic),
  settlementAllowedCommercially: m.settlementAllowed,
  long: { chain: longChain, amountAtomic: longLeg.amountAtomic },
  short: { chain: shortChain, amountAtomic: shortLeg.amountAtomic }
}));
