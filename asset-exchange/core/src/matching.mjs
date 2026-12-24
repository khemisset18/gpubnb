import { createHash } from "node:crypto";
import { parseSignedOffer, offerDigestHex } from "./offer.mjs";
import { parseAtomicAmount } from "./amount.mjs";
import { calculateFee, isFreeFeePolicy } from "./fee-policy.mjs";
import { invariant } from "./errors.mjs";
import { getPairProtocol, pairSettlementAllowed } from "./pair-protocols.mjs";
import { directPairAdmission } from "./exchange-policy.mjs";

// Non-custodial automatic matching of whole offers.
//
// The matcher never holds funds or keys: it only proposes a match between two
// signed offers. Each party then runs the pair's own settlement protocol from
// its own wallet. A match requires, for offers A and B:
//   A.give == B.want and A.want == B.give (same chain, network, asset);
//   B.giveAmount >= A.wantAmount and A.giveAmount >= B.wantAmount
//     (each side receives at least what it asked for, amounts are exact);
//   same deployment, distinct makers, neither expired;
//   both offers carry the free fee policy: the protocol never matches an offer
//   that pays anyone a platform fee (the exchange is free, 16 December 2026).
//   the pair is exchanged directly: DIRECT_ONLY, an unavailable pair is never matched.
// Candidates are ranked by the surplus they give the offer being matched,
// then by offer digest, so the result is deterministic and replayable.

export const MATCH_DOMAIN = "GPUBNB:ASSET-EXCHANGE:MATCH:v1";

function feeFor(offer, side, amountAtomic) {
  // The fee policy is signed inside the offer: it is shown, never hidden.
  const p = offer.feePolicy;
  const applies = (p.payerRole === "MAKER" && side === "MAKER") ||
    (p.payerRole === "TAKER" && side === "TAKER") ||
    p.payerRole === "SELLER" || p.payerRole === "BUYER";
  return {
    policyId: p.policyId,
    rateBps: p.rateBps,
    payerRole: p.payerRole,
    feeAssetKey: p.feeAssetKey,
    recipient: p.recipient,
    feeAtomic: applies ? calculateFee(amountAtomic, p) : "0"
  };
}

export function matchOffers(rawOffers, { nowUnixMs, usedOfferIds = new Set() } = {}) {
  invariant(Number.isSafeInteger(nowUnixMs) && nowUnixMs > 0, "MATCH_NOW", "nowUnixMs required");
  invariant(Array.isArray(rawOffers), "MATCH_OFFERS", "offers must be an array");
  const offers = rawOffers.map((o) => parseSignedOffer(o))
    .filter((o) => o.expiryUnixMs > nowUnixMs && !usedOfferIds.has(o.offerId))
    .filter((o) => isFreeFeePolicy(o.feePolicy))
    .filter((o) => directPairAdmission(o.giveAsset.chainId, o.wantAsset.chainId).admissible);
  const ids = new Set();
  for (const o of offers) {
    invariant(!ids.has(o.offerId), "MATCH_DUPLICATE_OFFER", `duplicate offer ${o.offerId}`);
    ids.add(o.offerId);
  }
  const digest = new Map(offers.map((o) => [o.offerId, offerDigestHex(o)]));
  // Neutral, replayable order: by offer digest (no first-come advantage to game).
  const ordered = [...offers].sort((x, y) => (digest.get(x.offerId) < digest.get(y.offerId) ? -1 : 1));
  const taken = new Set();
  const matches = [];

  for (const maker of ordered) {
    if (taken.has(maker.offerId)) continue;
    const mg = parseAtomicAmount(maker.giveAmountAtomic);
    const mw = parseAtomicAmount(maker.wantAmountAtomic);
    let best = null;
    for (const taker of ordered) {
      if (taker === maker || taken.has(taker.offerId)) continue;
      if (taker.deploymentId !== maker.deploymentId || taker.maker === maker.maker) continue;
      if (taker.giveAssetKey !== maker.wantAssetKey || taker.wantAssetKey !== maker.giveAssetKey) continue;
      const tg = parseAtomicAmount(taker.giveAmountAtomic);
      const tw = parseAtomicAmount(taker.wantAmountAtomic);
      if (tg < mw || mg < tw) continue;
      // Surplus for the maker grows with tg (mw is fixed): largest tg wins, ties by digest.
      if (best === null || tg > best.tg ||
          (tg === best.tg && digest.get(taker.offerId) < digest.get(best.taker.offerId))) {
        best = { taker, tg };
      }
    }
    if (!best) continue;
    const taker = best.taker;
    taken.add(maker.offerId);
    taken.add(taker.offerId);
    const pair = getPairProtocol(maker.giveAsset.chainId, maker.wantAsset.chainId);
    const body = {
      domain: MATCH_DOMAIN,
      makerOfferId: maker.offerId,
      makerOfferDigest: digest.get(maker.offerId),
      takerOfferId: taker.offerId,
      takerOfferDigest: digest.get(taker.offerId),
      legs: [
        { from: maker.maker, to: taker.maker, assetKey: maker.giveAssetKey, amountAtomic: maker.giveAmountAtomic },
        { from: taker.maker, to: maker.maker, assetKey: taker.giveAssetKey, amountAtomic: taker.giveAmountAtomic }
      ],
      fees: [feeFor(maker, "MAKER", maker.giveAmountAtomic), feeFor(taker, "TAKER", taker.giveAmountAtomic)],
      protocol: pair.protocol,
      pairStatus: pair.status,
      settlementAllowed: pairSettlementAllowed(maker.giveAsset.chainId, maker.wantAsset.chainId),
      custody: "NONE"
    };
    const matchId = createHash("sha256").update(JSON.stringify(body)).digest("hex");
    matches.push(Object.freeze({ matchId, ...body }));
  }
  return matches;
}

