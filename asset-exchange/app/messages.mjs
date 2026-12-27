// Messages between two traders, signed with the same Ed25519 key as their offers. They carry public keys, amounts and
// time-locks, never a secret. A message changes nothing by itself: each side recomputes the terms before it agrees.
import { createPrivateKey, createPublicKey, sign, verify } from "node:crypto";
import { canonicalBytes } from "../core/src/canonical.mjs";
import { invariant } from "../core/src/errors.mjs";
import { ED25519_SPKI_DER_PREFIX_HEX, P2P_MAKER_PREFIX } from "../core/src/p2p-offer-book.mjs";

export const MESSAGE_DOMAIN = "GPUBNB:ASSET-EXCHANGE:P2P-MESSAGE:v1";
export const KINDS = Object.freeze(["TAKE", "TERMS", "AGREE", "DECLINE"]);
const AUTHOR = /^ed25519:[0-9a-f]{64}$/;

const bytes = (message) => Buffer.concat([Buffer.from(`${MESSAGE_DOMAIN}\n`), canonicalBytes(message)]);

function check(m) {
  invariant(m && typeof m === "object" && Object.keys(m).sort().join() === "at,body,from,id,kind,to", "MESSAGE_FIELDS", "unknown message");
  invariant(KINDS.includes(m.kind) && AUTHOR.test(m.from) && AUTHOR.test(m.to) && m.from !== m.to, "MESSAGE_KIND", "invalid message");
  invariant(/^[0-9a-f]{32}$/.test(m.id) && Number.isSafeInteger(m.at), "MESSAGE_ID", "invalid message id");
  // Amounts in wei do not fit a JavaScript number: the body travels as text, signed as it is.
  invariant(typeof m.body === "string" && m.body.length <= 20_000, "MESSAGE_BODY", "invalid message body");
  return m;
}

export function writeMessage({ from, to, kind, id, body }, signingKeyPem) {
  const message = check({ from, to, kind, id, body, at: Date.now() });
  return Object.freeze({ message, signature: sign(null, bytes(message), createPrivateKey(signingKeyPem)).toString("hex") });
}

export function openMessage(envelope) {
  const message = check(envelope?.message);
  const key = createPublicKey({ key: Buffer.from(ED25519_SPKI_DER_PREFIX_HEX + message.from.slice(P2P_MAKER_PREFIX.length), "hex"),
    format: "der", type: "spki" });
  invariant(/^[0-9a-f]{128}$/.test(envelope.signature ?? "") && verify(null, bytes(message), key, Buffer.from(envelope.signature, "hex")),
    "MESSAGE_SIGNATURE", "message not signed by its author");
  return message;
}

// Who asks the shared book, and when: so that nobody reads the messages of somebody else, nor adds offers in their name.
const ASK_DOMAIN = "GPUBNB:ASSET-EXCHANGE:P2P-ASK:v1";
const askBytes = ({ me, at }) => Buffer.concat([Buffer.from(`${ASK_DOMAIN}\n`), canonicalBytes({ me, at })]);
export const writeAsk = (me, signingKeyPem, at = Date.now()) => ({ me, at, signature: sign(null, askBytes({ me, at }), createPrivateKey(signingKeyPem)).toString("hex") });
export function readAsk(ask, now = Date.now()) {
  invariant(ask && AUTHOR.test(ask.me) && Number.isSafeInteger(ask.at) && /^[0-9a-f]{128}$/.test(ask.signature ?? ""), "ASK_FIELDS", "invalid request");
  invariant(Math.abs(now - ask.at) < 5 * 60_000, "ASK_CLOCK", "clock");
  const key = createPublicKey({ key: Buffer.from(ED25519_SPKI_DER_PREFIX_HEX + ask.me.slice(P2P_MAKER_PREFIX.length), "hex"), format: "der", type: "spki" });
  invariant(verify(null, askBytes(ask), key, Buffer.from(ask.signature, "hex")), "ASK_SIGNATURE", "not signed by its author");
  return ask.me;
}
