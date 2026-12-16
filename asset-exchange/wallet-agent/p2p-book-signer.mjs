import { createPrivateKey, generateKeyPairSync, sign } from "node:crypto";
import {
  ED25519_SPKI_DER_PREFIX_HEX,
  P2P_MAKER_PREFIX,
  cancellationFor,
  cancellationSigningBytes,
  offerSigningBytes
} from "../core/src/p2p-offer-book.mjs";
import { parseSignedOffer } from "../core/src/offer.mjs";

// Runs on the user's own device. The book key signs offers and cancellations only; it is not a
// blockchain key and never leaves this process. Nothing here is sent to GPUbnb.

export function generateMakerKey() {
  const { privateKey, publicKey } = generateKeyPairSync("ed25519");
  const raw = publicKey.export({ format: "der", type: "spki" }).subarray(ED25519_SPKI_DER_PREFIX_HEX.length / 2);
  return Object.freeze({
    maker: P2P_MAKER_PREFIX + raw.toString("hex"),
    signingKeyPem: privateKey.export({ format: "pem", type: "pkcs8" })
  });
}

export function signOffer(offer, signingKeyPem) {
  const body = parseSignedOffer(offer);
  const signature = sign(null, offerSigningBytes(body), createPrivateKey(signingKeyPem)).toString("hex");
  return Object.freeze({ offer: body, signature });
}

export function signCancellation(offer, signingKeyPem) {
  const cancel = cancellationFor(offer);
  const signature = sign(null, cancellationSigningBytes(cancel), createPrivateKey(signingKeyPem)).toString("hex");
  return Object.freeze({ cancel, signature });
}
