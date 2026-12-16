import { createHash, createPrivateKey, createPublicKey, generateKeyPairSync, sign, verify } from "node:crypto";
import { canonicalBytes } from "./canonical.mjs";
import { invariant } from "./errors.mjs";
import { isFreeFeePolicy } from "./fee-policy.mjs";
import { matchOffers } from "./matching.mjs";
import { offerDigestHex, parseSignedOffer } from "./offer.mjs";

// Serverless order book: every user's client holds a copy, exchanges it with peers over any
// transport (BasicSwap SMSG, Nostr relays, files, LAN) and computes the matches itself.
//
// Design rules, so the book keeps working if GPUbnb disappears:
// - an offer is valid only with its maker's Ed25519 signature; the maker id IS the public key,
//   so nobody (GPUbnb included) can publish, change or cancel someone else's offer;
// - the state is a grow-only set of signed offers plus a grow-only set of signed cancellations
//   (tombstones). Merging is a set union, so peers converge whatever the order or duplication
//   of the messages they receive (commutative, associative, idempotent);
// - matching is the deterministic matchOffers() run locally: honest peers with the same book
//   compute the same matches, and no server decides who trades with whom;
// - only free offers are accepted: no fee recipient, no operator revenue.
// Settlement then runs between the two wallets with the pair's own protocol (HTLC or adaptor
// signatures); this module never sees keys of any blockchain, only the maker's book key.

export const P2P_OFFER_DOMAIN = "GPUBNB:ASSET-EXCHANGE:P2P-OFFER:v1";
export const P2P_CANCEL_DOMAIN = "GPUBNB:ASSET-EXCHANGE:P2P-CANCEL:v1";
const MAKER_PREFIX = "ed25519:";
const ED25519_SPKI_PREFIX = Buffer.from("302a300506032b6570032100", "hex");

function publicKeyFromMaker(maker) {
  invariant(typeof maker === "string" && maker.startsWith(MAKER_PREFIX), "P2P_MAKER", "maker must be an ed25519 public key");
  const hex = maker.slice(MAKER_PREFIX.length);
  invariant(/^[0-9a-f]{64}$/.test(hex), "P2P_MAKER", "maker must be 32 hex-encoded bytes");
  return createPublicKey({ key: Buffer.concat([ED25519_SPKI_PREFIX, Buffer.from(hex, "hex")]), format: "der", type: "spki" });
}

function signedBytes(domain, body) {
  return Buffer.concat([Buffer.from(`${domain}\n`, "utf8"), canonicalBytes(body)]);
}

/** Creates a book identity. The private key never leaves the user's device. */
export function generateMakerKey() {
  const { privateKey, publicKey } = generateKeyPairSync("ed25519");
  const raw = publicKey.export({ format: "der", type: "spki" }).subarray(ED25519_SPKI_PREFIX.length);
  return Object.freeze({
    maker: MAKER_PREFIX + raw.toString("hex"),
    privateKeyPem: privateKey.export({ format: "pem", type: "pkcs8" })
  });
}

export function signOffer(offer, privateKeyPem) {
  const body = parseSignedOffer(offer);
  publicKeyFromMaker(body.maker);
  const signature = sign(null, signedBytes(P2P_OFFER_DOMAIN, body), createPrivateKey(privateKeyPem)).toString("hex");
  return Object.freeze({ offer: body, signature });
}

export function signCancellation(offer, privateKeyPem) {
  const body = parseSignedOffer(offer);
  const cancel = Object.freeze({ offerId: body.offerId, offerDigest: offerDigestHex(body), maker: body.maker });
  const signature = sign(null, signedBytes(P2P_CANCEL_DOMAIN, cancel), createPrivateKey(privateKeyPem)).toString("hex");
  return Object.freeze({ cancel, signature });
}

function verifyEnvelope(domain, body, signature, maker) {
  invariant(typeof signature === "string" && /^[0-9a-f]{128}$/.test(signature), "P2P_SIGNATURE", "malformed signature");
  invariant(verify(null, signedBytes(domain, body), publicKeyFromMaker(maker), Buffer.from(signature, "hex")),
    "P2P_SIGNATURE", "signature does not match the maker key");
}

export function createOfferBook() {
  const offers = new Map();       // offerDigest -> envelope
  const cancelled = new Map();    // offerDigest -> cancellation envelope

  function addOffer(envelope) {
    invariant(envelope && typeof envelope === "object", "P2P_ENVELOPE", "offer envelope required");
    const body = parseSignedOffer(envelope.offer);
    verifyEnvelope(P2P_OFFER_DOMAIN, body, envelope.signature, body.maker);
    invariant(isFreeFeePolicy(body.feePolicy), "P2P_FEE", "the exchange is free: offers with a platform fee are refused");
    const digest = offerDigestHex(body);
    if (!offers.has(digest)) offers.set(digest, Object.freeze({ offer: body, signature: envelope.signature }));
    return digest;
  }

  function addCancellation(envelope) {
    invariant(envelope && typeof envelope === "object" && envelope.cancel, "P2P_ENVELOPE", "cancellation envelope required");
    const { offerId, offerDigest, maker } = envelope.cancel;
    invariant(typeof offerId === "string" && /^[0-9a-f]{64}$/.test(offerDigest ?? ""), "P2P_CANCEL", "malformed cancellation");
    const cancel = Object.freeze({ offerId, offerDigest, maker });
    verifyEnvelope(P2P_CANCEL_DOMAIN, cancel, envelope.signature, maker);
    // A tombstone binds the maker key: it only ever removes an offer signed by that same key.
    if (!cancelled.has(offerDigest)) cancelled.set(offerDigest, Object.freeze({ cancel, signature: envelope.signature }));
    return offerDigest;
  }

  function live() {
    return [...offers.entries()]
      .filter(([digest, env]) => !(cancelled.get(digest)?.cancel.maker === env.offer.maker))
      .sort(([a], [b]) => (a < b ? -1 : 1))
      .map(([, env]) => env.offer);
  }

  return Object.freeze({
    addOffer,
    addCancellation,
    /** Everything this peer knows, to gossip to another peer. */
    export() {
      const byKey = (m) => [...m.entries()].sort(([a], [b]) => (a < b ? -1 : 1)).map(([, v]) => v);
      return Object.freeze({ offers: byKey(offers), cancellations: byKey(cancelled) });
    },
    /** Merges a peer's export; invalid items are skipped and counted, never trusted. */
    merge(snapshot) {
      let rejected = 0;
      for (const env of snapshot?.offers ?? []) { try { addOffer(env); } catch { rejected += 1; } }
      for (const env of snapshot?.cancellations ?? []) { try { addCancellation(env); } catch { rejected += 1; } }
      return rejected;
    },
    liveOffers: live,
    /** Deterministic local matching: same book, same matches, on every peer. */
    matches({ nowUnixMs, usedOfferIds } = {}) {
      return matchOffers(live(), { nowUnixMs, usedOfferIds });
    },
    stateDigest() {
      return createHash("sha256").update(canonicalBytes(this.export())).digest("hex");
    }
  });
}
