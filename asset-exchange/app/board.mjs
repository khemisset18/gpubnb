// The order book shared by everybody, on the Internet. It holds signed offers and signed messages, never a coin, a key or
// a secret, and it is not trusted: each program checks the signatures again and recomputes the terms of its swap.
// What it could do at worst is to hide offers or to stay silent. A running swap does not need it.
//
// Anybody may write, so: each request is signed by its author, who can only add their own offers and read their own
// messages; everything has a size, a number and an end.
import { randomBytes } from "node:crypto";
import { createOfferBook } from "../core/src/p2p-offer-book.mjs";
import { offerDigestHex } from "../core/src/offer.mjs";
import { isClosed } from "./closed.mjs";
import { openMessage, readAsk } from "./messages.mjs";
export { readClosed } from "./closed.mjs";

const HOUR = 3_600_000;
export const LIMITS = Object.freeze({ offers: 300, live: 10, each: 40, offerBytes: 2500, life: 73 * HOUR, mailBytes: 8000, mailEach: 30, mailAll: 400_000, mailLife: HOUR, waiting: 300 });
const NAME = /^(mainnet)$/;

export function createBoard({ saved = null, save = () => {}, now = Date.now, limits = LIMITS, closed = [] } = {}) {
  let { epoch = randomBytes(8).toString("hex"), next = 1, mail = [] } = saved ?? {};
  let book = createOfferBook();
  const fresh = (e) => e.offer.expiryUnixMs > now();
  const fill = ({ offers = [], cancellations = [] }) => {
    const kept = offers.filter(fresh);
    const known = new Set(kept.map((e) => offerDigestHex(e.offer)));
    book = createOfferBook();
    book.merge({ offers: kept, cancellations: cancellations.filter((e) => known.has(e.cancel.offerDigest)) }); // an offer and its end leave together
  };
  fill(saved ?? {});
  let cleaned = now();
  const waiters = new Map(); // author -> wake up
  const size = (x) => JSON.stringify(x).length;

  function clean() {
    if (now() - cleaned < 60_000) return;
    cleaned = now();
    const all = book.export();
    if (!all.offers.every(fresh)) fill(all);
    mail = mail.filter((m) => m.at > now() - limits.mailLife);
  }
  const changed = (me, digest, after) => digest !== book.stateDigest() || mail.some((m) => m.seq > after && m.env.message.to === me);

  function addOffers(me, body) {
    let refused = 0;
    const { offers, cancellations } = book.export();
    const known = new Set(offers.map((e) => offerDigestHex(e.offer)));
    const ended = new Set(cancellations.map((e) => e.cancel.offerDigest));
    const mine = offers.filter((e) => e.offer.maker === me).map((e) => offerDigestHex(e.offer));
    for (const env of (body.offers ?? []).slice(0, limits.each)) {
      try {
        const digest = offerDigestHex(env.offer);
        if (known.has(digest)) continue;
        const left = env.offer.expiryUnixMs - now();
        if (env.offer.maker !== me || !(left > 0 && left < limits.life) || size(env) > limits.offerBytes || known.size >= limits.offers
          || mine.length >= limits.each || mine.filter((d) => !ended.has(d)).length >= limits.live
          || isClosed(closed, env.offer.giveAsset.chainId, env.offer.wantAsset.chainId)
          || ![env.offer.giveAsset, env.offer.wantAsset].every((a) => NAME.test(a.networkId))) throw new Error("refused");
        book.addOffer({ offer: env.offer, signature: env.signature });
        known.add(digest);
        mine.push(digest);
      } catch { refused += 1; }
    }
    for (const env of (body.cancellations ?? []).slice(0, limits.each)) {
      try { if (env.cancel.maker === me && known.has(env.cancel.offerDigest)) book.addCancellation(env); } catch { refused += 1; }
    }
    return refused;
  }

  function addMail(me, list) {
    let refused = 0;
    for (const env of (list ?? []).slice(0, 50)) {
      try {
        const m = openMessage(env);
        if (mail.some((x) => x.env.signature === env.signature)) continue;
        if (m.from !== me || size(env) > limits.mailBytes || Math.abs(now() - m.at) > limits.mailLife) throw new Error("refused");
        if (mail.filter((x) => x.env.message.from === me).length >= limits.mailEach || size(mail) + size(env) > limits.mailAll) throw new Error("full");
        mail.push({ seq: next, at: now(), env: { message: m, signature: env.signature } });
        next += 1;
      } catch { refused += 1; }
    }
    return refused;
  }

  function sync(body) {
    const me = readAsk(body.ask, now());
    clean();
    const [before, first, count] = [book.stateDigest(), next, mail.length];
    const after = body.epoch === epoch && Number.isSafeInteger(body.after) ? body.after : 0;
    if (after) mail = mail.filter((m) => m.env.message.to !== me || m.seq > after); // read: no longer kept
    const refused = addOffers(me, body);
    const refusedMail = addMail(me, body.mail);
    const digest = book.stateDigest();
    if (digest !== before || next !== first || mail.length !== count) save({ ...book.export(), mail, next, epoch });
    if (digest !== before || next !== first) for (const wake of [...waiters.values()]) wake();
    return { epoch, next, digest, closed, refused, refusedMail, book: body.digest === digest ? null : book.export(),
      mail: mail.filter((m) => m.seq > after && m.env.message.to === me).slice(0, 50).map(({ seq, env }) => ({ seq, env })) };
  }

  // Answers when something is new for this person, or after a while: nobody has to ask every second.
  function wait(body, ms = 25_000) {
    const me = readAsk(body.ask, now());
    const isNew = () => body.epoch !== epoch || changed(me, body.digest, Number(body.after) || 0);
    if (isNew()) return Promise.resolve({ changed: true });
    waiters.get(me)?.(true);
    if (waiters.size >= limits.waiting) throw new Error("full");
    return new Promise((resolve) => {
      const end = (value) => { clearTimeout(timer); if (waiters.get(me) === wake) waiters.delete(me); resolve({ changed: value }); };
      const wake = (force) => { if (force === true || isNew()) end(force !== true); };
      const timer = setTimeout(() => end(false), ms);
      timer.unref?.();
      waiters.set(me, wake);
    });
  }
  return Object.freeze({ sync, wait, export: () => ({ ...book.export(), mail, next, epoch }) });
}
