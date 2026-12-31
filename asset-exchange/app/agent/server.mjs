#!/usr/bin/env node
// The exchange on the user's computer: serves the GPUbnb exchange page, keeps the order book, negotiates with the other
// trader and starts the wallet. TEST MODE, coins without value.
//
//   node server.mjs <directory> [port]
//
// Holds the account key (it signs offers and messages), never a blockchain key: those are in vault.py. The page is only
// reachable from this computer; requests from other web sites are refused (Host, Origin and a custom header).
import { createServer } from "node:http";
import { spawn } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, renameSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { createUnsignedOffer, offerDigestHex } from "../../core/src/offer.mjs";
import { assetKey, createAssetIdentity } from "../../core/src/asset.mjs";
import { freeFeePolicy } from "../../core/src/fee-policy.mjs";
import { createOfferBook } from "../../core/src/p2p-offer-book.mjs";
import { REAL_ENVIRONMENT, assertDirectOffer, listDirectPairs } from "../../core/src/exchange-policy.mjs";
import { generateMakerKey, signCancellation, signOffer } from "../../wallet-agent/p2p-book-signer.mjs";
import { isClosed } from "../closed.mjs";
import { openMessage, writeAsk, writeMessage } from "../messages.mjs";
import { askSocketText, readBody } from "../hub/gateway.mjs";
import { askLink, LOOPBACK, PIN, saveJson, usable } from "../link.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = join(HERE, "../../../apps/web");
const FILES = { "/exchange.html": "text/html; charset=utf-8", "/exchange.js": "text/javascript; charset=utf-8",
  "/exchange-wallets.js": "text/javascript; charset=utf-8", "/exchange-qr.js": "text/javascript; charset=utf-8",
  "/exchange.css": "text/css; charset=utf-8", "/styles.css": "text/css; charset=utf-8",
  "/i18n.js": "text/javascript; charset=utf-8", "/i18n.css": "text/css; charset=utf-8" };
const LOCALE = /^\/locales\/[a-z]{2}\.json$/;
export const TICKERS = Object.freeze({ bitcoin: "BTC", litecoin: "LTC", dogecoin: "DOGE", zcash: "ZEC", "bitcoin-cash": "BCH",
  pearl: "PRL", ethereum: "ETH", solana: "SOL", monero: "XMR" });
const DECIMALS = { ethereum: 18, solana: 9 };
// Same profiles as common.py; anything else stops the program there.
export const PROFILE = process.env.GPUBNB_NETWORKS ?? "lab";
export const PUBLIC = PROFILE === "public-test";
export const REAL = PROFILE === "main-private"; // real coins of the owner: common.py also asks for a second setting
const NETWORKS = REAL ? Object.fromEntries(["bitcoin", "litecoin", "dogecoin", "bitcoin-cash", "zcash", "pearl", "ethereum", "solana"].map((c) => [c, "mainnet"])) : PUBLIC ? { bitcoin: "signet", ethereum: "sepolia", solana: "devnet" } : { pearl: "simnet", ethereum: "private", solana: "localnet" };
const ENVIRONMENT = { environment: REAL ? REAL_ENVIRONMENT : PUBLIC ? "PUBLIC_TEST" : "LABORATORY" };
// Qualification only: a pair tested in the laboratory may be tried once on public test networks, before the policy opens
// it. "bitcoin:ethereum bitcoin:solana". Never a held pair, never one without a protocol.
const TRIALS = new Set(PUBLIC ? (process.env.GPUBNB_TRIAL ?? "").split(" ").filter(Boolean).map((x) => x.split(":").sort().join(":")) : []);
const onTrial = (p) => p.reason === "NOT_TESTED_ON_PUBLIC_NETWORK" && TRIALS.has([p.a, p.b].sort().join(":"));
const directPairs = () => listDirectPairs(ENVIRONMENT).map((p) => (onTrial(p) ? { ...p, admissible: true, reason: null, detail: null } : p));
function assertOpen(offer) {
  const pair = directPairs().find((p) => [p.a, p.b].includes(offer.giveAsset.chainId) && [p.a, p.b].includes(offer.wantAsset.chainId));
  if (!pair || !onTrialNames(pair)) { assertDirectOffer(offer, ENVIRONMENT); return; }
  for (const a of [offer.giveAsset, offer.wantAsset]) if (a.networkId !== asset(a.chainId).networkId) throw new Error("another network");
}
const onTrialNames = (p) => p.admissible && TRIALS.has([p.a, p.b].sort().join(":"));
export const PLANS = Object.freeze(["rapide", "normal"]);
const ANSWER_MS = 5 * 60_000;
// The book shared by everybody (board.mjs), for real coins. "off": the book of this computer only, for private trials.
const BOARD = process.env.GPUBNB_BOARD ?? "https://gpubnb.onrender.com/exchange/board";
const boardUrl = (text) => {
  if (text === "off") return null;
  const u = new URL(text);
  if (u.protocol !== "https:" && !(u.protocol === "http:" && LOOPBACK.includes(u.hostname))) throw new Error("the shared book must be reached through https");
  return u.href.replace(/\/$/, "");
};
// Nobody touched the page for so long, and nothing needs a signature: the keys are forgotten.
const LOCK_MS = Number(process.env.GPUBNB_LOCK_MINUTES ?? 15) * 60_000;

const LATER = /portefeuille (démarre|est verrouillé)/; // nothing wrong with the message itself

export class Refused extends Error {}
const need = (ok, text) => { if (!ok) throw new Refused(text); };

export function toAtomic(text, chain) {
  const decimals = DECIMALS[chain] ?? 8;
  const m = /^(\d{1,12})(?:[.,](\d+))?$/.exec(String(text ?? "").trim());
  need(m, "Montant invalide.");
  need((m[2] ?? "").length <= decimals, `Trop de décimales pour ${TICKERS[chain]} (${decimals} au plus).`);
  const value = BigInt(m[1] + (m[2] ?? "").padEnd(decimals, "0"));
  need(value > 0n, "Le montant doit être supérieur à zéro.");
  return value.toString();
}

export const asset = (chain) => createAssetIdentity({ chainId: chain, networkId: NETWORKS[chain] ?? "regtest", assetType: "NATIVE",
  assetId: `${TICKERS[chain]}_NATIVE`, decimals: DECIMALS[chain] ?? 8 });

export function readLink(code) {
  let links;
  try {
    // g: public key of the guardian, checked on each of its answers. f: SHA-256 of the certificate, for another computer.
    // w: other guardians that run by themselves.
    const { h, p, t, g, f, w = [] } = JSON.parse(Buffer.from(String(code).trim(), "base64url").toString("utf8"));
    links = [{ h, p, t, g, f }, ...w].map((x) => {
      need(/^[A-Za-z0-9.-]{1,253}$/.test(x.h) && Number.isInteger(x.p) && x.p > 0 && x.p < 65536 && /^[A-Za-z0-9_-]{16,64}$/.test(x.t)
        && (x.g === undefined || PIN.test(x.g)) && (x.f === undefined || PIN.test(x.f)), "x");
      return { host: x.h, port: x.p, token: x.t, ...(x.g && { guardian: x.g }), ...(x.f && { pin: x.f }) };
    });
  } catch {
    throw new Refused("Code de liaison illisible. Copiez-le en entier.");
  }
  need(links.every(usable), "Liaison refusée : ce carnet est sur un autre ordinateur, et la liaison ne serait pas chiffrée.");
  need(links.every((x) => x.guardian), "Ce code de liaison est ancien : il ne dit pas qui est le gardien. Demandez-en un nouveau.");
  need(new Set(links.map((x) => x.guardian)).size === links.length, "Le même gardien est compté deux fois dans ce code de liaison.");
  return links.length > 1 ? { ...links[0], guardians: links.slice(1) } : links[0];
}

// An offer of another network has the same names of coins: it is neither shown nor accepted.
const ours = (offer) => [offer.giveAsset, offer.wantAsset].every((a) => Object.hasOwn(TICKERS, a.chainId) && assetKey(a) === assetKey(asset(a.chainId)));

// The terms travel as JSON text written by Python: amounts of ETH are larger than what JavaScript numbers hold. They are
// passed on untouched, as text, and only ever interpreted by the wallet.
const splice = (request, name, rawJson) => `${JSON.stringify(request).slice(0, -1)},"${name}":${rawJson}}`;

export class Exchange {
  constructor(directory, { wallet = null, hub = null, vault = null, board = REAL ? BOARD : "off" } = {}) {
    this.dir = directory;
    this.path = (name) => join(directory, name);
    // A damaged file is put aside, never thrown away: this program must start, or no swap could be finished.
    this.damaged = [];
    const read = (name, otherwise) => {
      if (!existsSync(this.path(name))) return otherwise;
      try { return JSON.parse(readFileSync(this.path(name), "utf8")); } catch {
        renameSync(this.path(name), this.path(`${name}.damaged-${Date.now()}`));
        this.damaged.push(name);
        return otherwise;
      }
    };
    this.touched = Date.now();
    this.account = read("account.json", null);
    this.deals = read("deals.json", {});
    this.outbox = read("outbox.json", []);
    this.cursor = read("cursor.json", 0);
    this.#tidy(read("book.json", {}));
    this.boardUrl = boardUrl(board);
    this.seen = read("board.json", {}); // of the shared book: which one, and what we have of it
    this.link = read("hub.json", null);
    this.hubState = { ok: false, problem: this.link ? "connexion en cours" : "non relié" };
    this.askWallet = wallet ?? ((r) => this.#socket("wallet.sock", r));
    this.askVault = vault ?? (wallet ? async () => ({ state: "ready" }) : async (r) => (await this.#socket("vault/vault.sock", r)).value);
    this.askHub = hub ?? ((url, body, timeout) => this.#hubHttp(url, body, timeout));
    this.cache = {};
    this.children = [];
    this.busy = false;
  }

  async #socket(name, request) {
    let reply;
    try { reply = await askSocketText(this.path(name), typeof request === "string" ? request : JSON.stringify(request)); } catch {
      throw new Refused("Le portefeuille démarre. Réessayez dans quelques secondes.");
    }
    const parsed = JSON.parse(reply);
    if (parsed.error) throw new Refused(explain(parsed.error));
    return { value: parsed.result, raw: reply.trim().slice('{"result": '.length, -1) };
  }

  async #hubHttp(url, body, timeout = 20_000) {
    if (!usable(this.link)) throw new Refused("Liaison refusée : elle ne serait pas chiffrée.");
    const { status, text } = await askLink(this.link, url, JSON.stringify(body), timeout);
    if (status === 401) throw new Refused("Code de liaison refusé.");
    const value = JSON.parse(text);
    if (value.error) throw new Error(value.error);
    return value;
  }

  // Offers that ended yesterday are forgotten, with their cancellations.
  #tidy(all) {
    const kept = (all.offers ?? []).filter((e) => e?.offer?.expiryUnixMs > Date.now() - 86_400_000);
    const known = new Set(kept.map((e) => offerDigestHex(e.offer)));
    this.book = createOfferBook();
    this.book.merge({ offers: kept, cancellations: (all.cancellations ?? []).filter((e) => known.has(e?.cancel?.offerDigest)) });
    this.tidied = Date.now();
  }

  async #askBoard(path, body, timeout) {
    const r = await fetch(this.boardUrl + path, { method: "POST", redirect: "error", signal: AbortSignal.timeout(timeout), headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, ask: writeAsk(this.account.maker, this.account.signingKeyPem) }) })
      .catch(() => { throw new Refused("Le carnet commun ne répond pas. Il se réveille en une minute environ."); });
    const value = await r.json().catch(() => ({}));
    if (value.error === "clock") throw new Refused("L'horloge de cet ordinateur n'est pas à l'heure. Réglez-la, puis réessayez.");
    if (!r.ok) throw new Refused(`Le carnet commun ne répond pas (${r.status}).`);
    return value;
  }

  save(name, value) { saveJson(this.path(name), value); }

  saveDeals() { this.save("deals.json", this.deals); }

  // --- account and link ----------------------------------------------------------------------
  createAccount(name) {
    need(!this.account, "Un compte existe déjà sur cet ordinateur.");
    const clean = String(name ?? "").trim();
    need(/^[\p{L}\p{N} ._-]{2,24}$/u.test(clean), "Choisissez un pseudo de 2 à 24 lettres ou chiffres.");
    const key = generateMakerKey();
    this.account = { name: clean, maker: key.maker, signingKeyPem: key.signingKeyPem, createdAt: Date.now() };
    this.save("account.json", this.account);
  }

  async setLink(code) {
    const link = readLink(code);
    const previous = this.link;
    if (previous?.guardians && !link.guardians) link.guardians = previous.guardians.filter((x) => x.guardian !== link.guardian); // added one by one
    if (link.guardians) link.needed = link.guardians.length + 1;
    this.link = link;
    try {
      const { result } = await this.askHub("/node", { op: "info" }, 8000);
      need((result?.profile ?? "lab") === PROFILE, "Ce code de liaison est celui d'autres réseaux.");
    } catch (error) {
      this.link = previous;
      throw error instanceof Refused ? error : new Refused(`Carnet d'offres injoignable à l'adresse ${link.host}.`);
    }
    this.save("hub.json", link);
    this.hubState = { ok: true, problem: null };
    this.children[1]?.kill(); // the wallet restarts by itself and reads the new address
  }

  // One more guardian, on another computer: its own link code. From then on every guardian must look after each new swap.
  async addGuardian(code) {
    need(this.link, "Reliez d'abord ce portefeuille au carnet d'offres.");
    const { guardians: more = [], ...one } = readLink(code);
    const known = [this.link, ...(this.link.guardians ?? [])];
    need(!more.length && one.guardian && this.link.guardian !== one.guardian, "Ce gardien est déjà connu.");
    const { status, text } = await askLink(one, "/node", JSON.stringify({ op: "info" }), 8000).catch(() => ({ status: 0, text: "" }));
    need(status === 200 && JSON.parse(text).result?.guardian === one.guardian, "Ce gardien ne répond pas. Vérifiez qu'il est démarré.");
    const others = known.slice(1).filter((x) => x.guardian !== one.guardian); // the same one, at a new address: replaced
    this.link = { ...this.link, guardians: [...others, one], needed: others.length + 2 };
    this.save("hub.json", this.link);
    this.children[1]?.kill(); // the wallet restarts by itself and reads the list
  }

  async removeGuardian(guardian) {
    const rest = (this.link?.guardians ?? []).filter((x) => x.guardian !== guardian);
    need(rest.length < (this.link?.guardians ?? []).length, "Ce gardien n'est pas dans la liste.");
    const { swaps } = await this.running();
    need(!swaps, "Un échange est en cours : son gardien ne peut pas être retiré.");
    this.link = { ...this.link, guardians: rest, needed: rest.length + 1 };
    this.save("hub.json", this.link);
    this.children[1]?.kill();
  }

  // What still needs this wallet open.
  async running() {
    const swaps = (await this.askWallet({ op: "swaps" })).value.filter((s) => s.phase !== "done").length;
    return { swaps, deals: Object.values(this.deals).filter((d) => ["REQUESTED", "TERMS_SENT"].includes(d.status)).length };
  }

  async lockWhenIdle(now = Date.now()) {
    if (!(LOCK_MS > 0) || now - this.touched < LOCK_MS || !this.account || !this.link || this.locking) return false;
    this.locking = true;
    try {
      if ((await this.askVault({ op: "status" })).state !== "ready") return false;
      const { swaps, deals } = await this.running();
      if (swaps || deals) return false;
      await this.lockVault();
      return true;
    } catch { return false; } finally { this.locking = false; }
  }

  // Closed for everybody while a problem is looked into (closed.mjs). What already runs goes on to its end.
  needOpen(a, b) { need(!this.boardUrl || !isClosed(this.seen.closed, a, b), `${TICKERS[a]}/${TICKERS[b]} est fermée pour le moment, le temps de régler un problème.`); }

  // --- offers --------------------------------------------------------------------------------
  async publish({ give, giveAmount, want, wantAmount, hours, outside }) {
    need(this.account, "Créez d'abord votre compte.");
    need(Object.hasOwn(TICKERS, give) && Object.hasOwn(TICKERS, want) && give !== want, "Choisissez deux monnaies différentes.");
    const [giveAsset, wantAsset] = [asset(give), asset(want)];
    try { assertOpen({ giveAsset, wantAsset }); } catch { throw new Refused(`${TICKERS[give]}/${TICKERS[want]} n'est pas proposée : aucun échange direct assez sûr.`); }
    this.needOpen(give, want);
    need(!REAL || want !== "pearl", "En argent réel, une offre peut donner des PRL, pas en demander. Pour recevoir des PRL, acceptez une offre qui en donne.");
    const life = Number(hours);
    need(Number.isInteger(life) && life >= 1 && life <= 72, "Durée de l'offre : 1 à 72 heures.");
    const [giveAmountAtomic, wantAmountAtomic] = [toAtomic(giveAmount, give), toAtomic(wantAmount, want)];
    await this.askWallet({ op: "affordable", give, amount: giveAmountAtomic, get: want, getAmount: wantAmountAtomic, outside: outside === true });
    const offer = createUnsignedOffer({ offerId: `offer-${randomBytes(12).toString("hex")}`, deploymentId: "ae-test-01", maker: this.account.maker,
      giveAsset, giveAmountAtomic, wantAsset, wantAmountAtomic, expiryUnixMs: Date.now() + life * 3_600_000,
      nonce: randomBytes(16).toString("hex"), policyEpoch: 0, feePolicy: freeFeePolicy(assetKey(giveAsset)) });
    if (this.boardUrl) {
      const mine = this.#mine();
      need(mine.offers.length < 40 && mine.offers.length - mine.cancellations.length < 10, "Vous avez déjà trop d'offres dans le carnet commun. Attendez que les anciennes se terminent.");
    }
    const digest = this.book.addOffer(signOffer(offer, this.account.signingKeyPem));
    this.save("book.json", this.book.export());
    return { digest };
  }

  offer(digest) {
    return this.book.liveOffers().find((o) => offerDigestHex(o) === digest && o.expiryUnixMs > Date.now());
  }

  withdraw(digest) {
    const offer = this.offer(digest);
    need(offer && offer.maker === this.account?.maker, "Cette offre n'est plus dans le carnet.");
    this.book.addCancellation(signCancellation(offer, this.account.signingKeyPem));
    this.save("book.json", this.book.export());
  }

  // --- negotiation ---------------------------------------------------------------------------
  send(to, kind, id, body) {
    this.outbox.push(writeMessage({ from: this.account.maker, to, kind, id, body: typeof body === "string" ? body : JSON.stringify(body) }, this.account.signingKeyPem));
    this.save("outbox.json", this.outbox);
  }

  // What the wallet needs to know of an offer: the maker locks first, on the `long` side.
  swapOf(offer, id, plan) {
    return { id, plan, long: offer.giveAsset.chainId, short: offer.wantAsset.chainId, longAmount: offer.giveAmountAtomic, shortAmount: offer.wantAmountAtomic };
  }

  // Where the coins of this swap go in the end: this wallet, or an address typed by the user with the password.
  // `home`: where the deposit goes if it is refunded.
  async payout(id, get, give, { payout, home, password }) {
    await this.askWallet({ op: "payout", id });
    for (const [chain, text, back] of [[get, payout, false], [give, home, true]]) {
      const to = String(text ?? "").trim();
      if (to) await this.askWallet({ op: "payout", id, chain, to, back, password: String(password ?? "") });
    }
  }

  // `outside`: the user pays the contract of the swap from another wallet; the wallet here shows the address when it is safe.
  async accept({ digest, plan, outside, ...where }) {
    need(this.account, "Créez d'abord votre compte.");
    const offer = this.offer(digest);
    need(offer, "Cette offre n'est plus disponible.");
    need(offer.maker !== this.account.maker, "C'est votre propre offre.");
    need(ours(offer), "Cette offre est pour un autre réseau.");
    need(PLANS.includes(plan), "Choisissez un délai de remboursement.");
    need(!Object.values(this.deals).some((d) => d.digest === digest && ["REQUESTED"].includes(d.status)), "Vous avez déjà demandé cette offre.");
    assertOpen(offer);
    this.needOpen(offer.giveAsset.chainId, offer.wantAsset.chainId);
    need(!REAL || offer.wantAsset.chainId !== "pearl", "Cette offre demande des PRL : ce sens n'est pas ouvert en argent réel.");
    await this.askWallet({ op: "affordable", give: offer.wantAsset.chainId, amount: offer.wantAmountAtomic, get: offer.giveAsset.chainId, getAmount: offer.giveAmountAtomic, outside: outside === true });
    const id = randomBytes(16).toString("hex");
    const { value: identity } = await this.askWallet({ op: "identity", id });
    await this.payout(id, offer.giveAsset.chainId, offer.wantAsset.chainId, where);
    this.deals[id] = { id, digest, offer, plan, side: "taker", outside: outside === true, peer: offer.maker, peerName: null, status: "REQUESTED", at: Date.now() };
    this.saveDeals();
    this.send(offer.maker, "TAKE", id, { digest, plan, taker: identity, name: this.account.name });
    return { id };
  }

  async confirm({ id, outside, ...where }) {
    const deal = this.deals[id];
    need(deal?.side === "maker" && deal.status === "TO_CONFIRM", "Cette demande n'attend plus de réponse.");
    need(this.offer(deal.digest), "Votre offre n'est plus dans le carnet.");
    const o = deal.offer;
    this.needOpen(o.giveAsset.chainId, o.wantAsset.chainId);
    await this.askWallet({ op: "affordable", give: o.giveAsset.chainId, amount: o.giveAmountAtomic, get: o.wantAsset.chainId, getAmount: o.wantAmountAtomic, outside: outside === true });
    await this.payout(id, o.wantAsset.chainId, o.giveAsset.chainId, where);
    const { raw } = await this.askWallet({ op: "make-terms", ...this.swapOf(o, id, deal.plan), taker: deal.taker });
    this.withdraw(deal.digest); // one offer, one swap
    Object.assign(deal, { status: "TERMS_SENT", outside: outside === true, terms: raw, at: Date.now() });
    this.send(deal.peer, "TERMS", id, raw);
    for (const other of Object.values(this.deals)) {
      if (other !== deal && other.digest === deal.digest && other.status === "TO_CONFIRM") this.#close(other, "DECLINED", true);
    }
    this.saveDeals();
  }

  #close(deal, status, tell = false) {
    deal.status = status;
    deal.at = Date.now();
    if (tell) this.send(deal.peer, "DECLINE", deal.id, "{}");
    this.saveDeals();
  }

  decline(id) {
    const deal = this.deals[id];
    need(deal && ["TO_CONFIRM", "REQUESTED"].includes(deal.status), "Trop tard pour refuser.");
    this.#close(deal, "DECLINED", true);
  }

  async receive(envelope) {
    const m = openMessage(envelope);
    if (m.to !== this.account.maker) return;
    const deal = this.deals[m.id];
    if (m.kind === "TAKE") {
      const body = JSON.parse(m.body);
      const offer = this.offer(body.digest);
      if (deal || !offer || offer.maker !== this.account.maker || !PLANS.includes(body.plan) || Date.now() - m.at > 3_600_000) {
        if (!deal) this.send(m.from, "DECLINE", m.id, "{}");
        return;
      }
      need(/^0[23][0-9a-f]{64}$/.test(body.taker?.public ?? ""), "clé invalide");
      this.deals[m.id] = { id: m.id, digest: body.digest, offer, plan: body.plan, side: "maker", peer: m.from, peerName: String(body.name ?? "").slice(0, 24),
        taker: { public: body.taker.public, accounts: { ethereum: String(body.taker.accounts?.ethereum), solana: String(body.taker.accounts?.solana) } }, status: "TO_CONFIRM", at: Date.now() };
      this.saveDeals();
      return;
    }
    if (!deal || deal.peer !== m.from) return;
    if (m.kind === "TERMS" && deal.side === "taker" && deal.status === "REQUESTED") {
      const swap = this.swapOf(deal.offer, deal.id, deal.plan);
      JSON.parse(m.body);
      try {
        need(Date.now() - m.at < ANSWER_MS, "réponse trop ancienne");
        this.needOpen(swap.long, swap.short);
        await this.askWallet(splice({ op: "check-terms", ...swap }, "terms", m.body));
      } catch (error) {
        if (LATER.test(error.message)) throw error;
        deal.reason = `Conditions refusées par votre portefeuille : ${error.message}`;
        this.#close(deal, "REFUSED", true);
        return;
      }
      await this.askWallet(splice({ op: "start", id: deal.id, role: "bob", outside: deal.outside === true, plan: deal.plan, peer: deal.offer.maker }, "terms", m.body));
      this.send(m.from, "AGREE", deal.id, { sha256: createHash("sha256").update(m.body).digest("hex") });
      this.#close(deal, "STARTED");
    } else if (m.kind === "AGREE" && deal.side === "maker" && deal.status === "TERMS_SENT") {
      if (JSON.parse(m.body).sha256 !== createHash("sha256").update(deal.terms).digest("hex")) return;
      if (Date.now() - deal.at > ANSWER_MS) { this.#close(deal, "EXPIRED", true); return; }
      await this.askWallet(splice({ op: "start", id: deal.id, role: "alice", outside: deal.outside === true, plan: deal.plan, peer: deal.peerName }, "terms", deal.terms));
      this.#close(deal, "STARTED");
    } else if (m.kind === "DECLINE") {
      if (["REQUESTED", "TO_CONFIRM", "TERMS_SENT"].includes(deal.status)) this.#close(deal, "DECLINED");
      else if (deal.status === "STARTED") await this.askWallet({ op: "cancel", id: deal.id }).catch(() => {}); // refused by the wallet once a deposit exists
    }
  }

  // Our own offers that have not ended, and their cancellations.
  #mine() {
    const { offers, cancellations } = this.book.export();
    const mine = offers.filter((e) => e.offer.maker === this.account.maker && e.offer.expiryUnixMs > Date.now());
    const known = new Set(mine.map((e) => offerDigestHex(e.offer)));
    return { offers: mine, cancellations: cancellations.filter((e) => known.has(e.cancel.offerDigest)) };
  }

  async #exchangeWithBook(sending) {
    if (this.boardUrl) {
      const answer = await this.#askBoard("/sync", { ...this.#mine(), mail: sending, after: this.cursor, epoch: this.seen.epoch, digest: this.seen.digest }, 75_000);
      if (answer.epoch !== this.seen.epoch) { this.cursor = 0; this.save("cursor.json", 0); }
      this.seen = { epoch: answer.epoch, digest: answer.digest, closed: Array.isArray(answer.closed) ? answer.closed.slice(0, 60).map(String) : [] };
      return answer;
    }
    const mine = this.book.export();
    return this.askHub("/sync", { digest: this.book.stateDigest(), offers: mine.offers.filter((e) => e.offer.maker === this.account.maker),
      cancellations: mine.cancellations.filter((e) => e.cancel.maker === this.account.maker), mail: sending, after: this.cursor, me: this.account.maker });
  }

  // Until the next look at the book: the shared one answers as soon as something is new.
  async pause() {
    const rest = (ms) => new Promise((r) => { setTimeout(r, ms); });
    if (!this.boardUrl || !this.account || !this.link) return rest(1500);
    if (!this.hubState.ok) return rest(5000);
    await rest(1500);
    if (this.again || this.outbox.length) return undefined;
    return this.#askBoard("/wait", { after: this.cursor, epoch: this.seen.epoch, digest: this.seen.digest }, 40_000).then(() => {}, () => rest(5000));
  }

  async sync() {
    this.again = this.busy;
    if (!this.account || !this.link || this.busy) return;
    this.busy = true;
    try {
      const sending = this.outbox.slice(0, 50);
      const answer = await this.#exchangeWithBook(sending);
      if (sending.length) { this.outbox = this.outbox.filter((e) => !sending.includes(e)); this.save("outbox.json", this.outbox); }
      if (answer.book) { this.book.merge(answer.book); this.save("book.json", this.book.export()); }
      if (Date.now() - this.tidied > 3_600_000) this.#tidy(this.book.export());
      if (this.boardUrl) this.save("board.json", this.seen); // after the book: a stop in between asks for it again
      for (const { seq, env } of answer.mail) {
        try { await this.receive(env); } catch (error) {
          if (LATER.test(error.message)) throw error; // try the same message again later
          console.error(`message ignored: ${error.message}`);
        }
        this.cursor = seq;
        this.save("cursor.json", seq);
      }
      if (answer.next <= this.cursor) { this.cursor = 0; this.save("cursor.json", 0); } // the hub was reset
      for (const d of Object.values(this.deals)) {
        const old = Date.now() - d.at;
        if (d.status === "TERMS_SENT" && old > ANSWER_MS) this.#close(d, "EXPIRED", true);
        if (["REQUESTED", "TO_CONFIRM"].includes(d.status) && old > 3_600_000) this.#close(d, "EXPIRED", true);
      }
      this.hubState = { ok: true, problem: null };
    } catch (error) {
      this.hubState = { ok: false, problem: String(error.message).slice(0, 200) };
    } finally {
      this.busy = false;
    }
  }

  // --- page ----------------------------------------------------------------------------------
  async #cached(name, ms, load) {
    const c = this.cache[name] ??= { at: 0, value: null, error: null, running: null };
    if (Date.now() - c.at > ms && !c.running) {
      c.running = load().then((v) => { c.value = v; c.error = null; }, (e) => { c.error = e.message; }).finally(() => { c.at = Date.now(); c.running = null; });
    }
    if (c.running && c.value === null) await Promise.race([c.running, new Promise((r) => { setTimeout(r, 1500); })]);
    return c;
  }

  async state() {
    const base = { mode: REAL ? "REAL" : "TEST", realFunds: REAL, platformFeeBps: 0, tickers: TICKERS, now: Date.now(), profile: PROFILE, linked: Boolean(this.link), hub: this.hubState, sharedBook: Boolean(this.boardUrl),
      asked: Object.values(this.deals).filter((d) => d.status === "TO_CONFIRM").length,
      account: this.account && { name: this.account.name, id: this.account.maker.slice(8, 20) } };
    if (!this.account || !this.link) return base;
    base.vault = await this.askVault({ op: "status" }).then((v) => v.state, () => "starting");
    if (base.vault !== "ready") return base;
    const [info, balances, limits, swaps, sent, safety] = await Promise.all([
      this.#cached("info", 4000, async () => (await this.askWallet({ op: "info" })).value),
      this.#cached("balances", 4000, async () => (await this.askWallet({ op: "balances" })).value),
      this.#cached("limits", 3_600_000, async () => (await this.askWallet({ op: "limits" })).value),
      this.#cached("swaps", 1200, async () => (await this.askWallet({ op: "swaps" })).value),
      this.#cached("sent", 10_000, async () => (await this.askWallet({ op: "sent" })).value),
      this.#cached("safety", 2500, async () => (await this.askWallet({ op: "safety" })).value)]);
    if (limits.error) limits.at = 0;
    const chains = info.value?.chains ?? {};
    const pairs = directPairs().map(({ a, b, admissible, reason, detail }) => ({ a, b, reason, detail,
      admissible: admissible && Object.hasOwn(chains, a) && Object.hasOwn(chains, b),
      stopped: [...(this.boardUrl && isClosed(this.seen.closed, a, b) ? [{ key: "closed", code: "closed", kept: false }] : []), ...(safety.error ? [{ key: "all", code: "watch", kept: false }] : safety.value?.pairs[[a, b].sort().join("+")] ?? [])]
        .map(({ key, code, kept }) => ({ key, kept, text: STOPS[code] ?? code })) }));
    const offers = this.book.liveOffers().filter((o) => o.expiryUnixMs > Date.now() && ours(o) && pairs.some((p) => p.admissible
      && [p.a, p.b].includes(o.giveAsset.chainId) && [p.a, p.b].includes(o.wantAsset.chainId)))
      .map((o) => ({ digest: offerDigestHex(o), mine: o.maker === this.account.maker, maker: o.maker.slice(8, 20), give: o.giveAsset.chainId,
        giveAmount: o.giveAmountAtomic, want: o.wantAsset.chainId, wantAmount: o.wantAmountAtomic, expires: o.expiryUnixMs }));
    const deals = Object.values(this.deals).sort((a, b) => b.at - a.at).slice(0, 50).map((d) => ({ id: d.id, side: d.side, status: d.status, plan: d.plan, at: d.at,
      peerName: d.peerName, peer: d.peer.slice(8, 20), reason: d.reason ?? null, give: d.offer.giveAsset.chainId, giveAmount: d.offer.giveAmountAtomic,
      want: d.offer.wantAsset.chainId, wantAmount: d.offer.wantAmountAtomic }));
    return { ...base, networks: chains, speed: info.value?.speed ?? null, networksProblem: info.error, balances: balances.value ?? {}, walletProblem: balances.error ?? swaps.error,
      limits: limits.value ?? {}, pairs, offers, deals, swaps: swaps.value ?? [], sent: sent.value ?? [], damaged: this.damaged,
      guardians: [this.link, ...(this.link.guardians ?? [])].map((x) => ({ id: x.guardian, place: `${x.host}:${x.port}`, encrypted: Boolean(x.pin),
        fees: (safety.value?.fees ?? []).filter((f) => f.guardian === x.guardian).map(({ chain, address, enough }) => ({ chain, address, enough })) })) };
  }

  async act(path, body) {
    this.touched = Date.now();
    this.cache.swaps && (this.cache.swaps.at = 0);
    switch (path) {
      case "/api/account": this.createAccount(body.name); return {};
      case "/api/link": await this.setLink(body.code); this.startWallet(); return {};
      case "/api/offer": { const out = await this.publish(body); await this.sync(); return out; }
      case "/api/offer/cancel": this.withdraw(body.digest); await this.sync(); return {};
      case "/api/accept": { const out = await this.accept(body); await this.sync(); return out; }
      case "/api/confirm": await this.confirm(body); await this.sync(); return {};
      case "/api/decline": this.decline(body.id); await this.sync(); return {};
      case "/api/swap/cancel": return (await this.askWallet({ op: "cancel", id: body.id })).value;
      case "/api/begin-payment": {
        const { chain, amount, to, data, before, outputScript } = body.expected ?? {};
        const phone = REAL && body.payer === "trust-qr" && typeof outputScript === "string" && data === undefined &&
          ((chain === "dogecoin" && /^a914[0-9a-f]{40}87$/.test(outputScript)) ||
           (chain === "litecoin" && /^0020[0-9a-f]{64}$/.test(outputScript)));
        need(typeof body.id === "string" && body.realFunds === REAL && body.profile === PROFILE &&
          this.account && body.account === this.account.maker.slice(8, 20) &&
          (phone || ["ethereum", "solana", "pearl"].includes(chain)) && typeof amount === "string" && /^[1-9][0-9]{0,77}$/.test(amount) &&
          typeof to === "string" && Number.isSafeInteger(before) && before > Date.now() / 1000 &&
          typeof body.payer === "string" && body.payer.length > 0 && body.payer.length <= 160,
          "Demande périmée ou compte modifié. Actualisez cet échange.");
        return (await this.askWallet({ op: "begin-payment", id: number(body.id), payer: body.payer,
          expected: { chain, amount, to, data, before, ...(phone ? { outputScript } : {}) } })).value;
      }
      case "/api/refused-payment":
        need(typeof body.id === "string" && typeof body.attempt === "string", "Demande incorrecte.");
        return (await this.askWallet({ op: "refused-payment", id: number(body.id), attempt: number(body.attempt) })).value;
      case "/api/guard": return (await this.askWallet({ op: "guard-state", id: body.id })).value;
      case "/api/faucet": { const v = (await this.askWallet({ op: "faucet", chain: body.chain })).value; this.cache.balances && (this.cache.balances.at = 0); return v; }
      case "/api/quote": return (await this.askWallet({ op: "quote", chain: body.chain, to: String(body.to ?? ""), amount: amountOf(body) })).value;
      case "/api/address": return (await this.askWallet({ op: "check-address", chain: body.chain, to: String(body.to ?? "") })).value;
      case "/api/send": {
        const value = (await this.askWallet({ op: "send", chain: body.chain, to: String(body.to ?? ""), amount: atomic(body.amount), fee: atomic(body.fee), order: number(body.order), network: String(body.network ?? ""), password: String(body.password ?? "") })).value;
        for (const k of ["balances", "sent"]) if (this.cache[k]) this.cache[k].at = 0;
        return value;
      }
      case "/api/order": {
        const value = (await this.askWallet({ op: "order", order: number(body.order) })).value;
        for (const k of ["balances", "sent"]) if (this.cache[k]) this.cache[k].at = 0;
        return value;
      }
      case "/api/vault/create": return this.askVault({ op: "create", password: String(body.password ?? ""), code: String(body.code ?? "").trim() || null, file: String(body.file ?? "") || null });
      case "/api/check-backup":
        need(typeof body.file === "string" && body.file.length > 0 && body.file.length <= 3 * 1024 * 1024, "Fichier absent ou trop volumineux.");
        return this.askVault({ op: "check-backup", file: body.file });
      case "/api/backup-file": return this.askVault({ op: "backup-file" });
      case "/api/guardian": await this.addGuardian(body.code); return {};
      case "/api/guardian/remove": await this.removeGuardian(body.guardian); return {};
      case "/api/pause": case "/api/resume": {
        const { value } = await this.askWallet({ op: path.slice(5), a: body.a ?? null, b: body.b ?? null, password: String(body.password ?? "") });
        if (this.cache.safety) this.cache.safety.at = 0;
        return value;
      }
      case "/api/vault/unlock": return this.askVault({ op: "unlock", password: String(body.password ?? "") });
      case "/api/vault/password": return this.askVault({ op: "password", password: String(body.password ?? ""), new: String(body.next ?? "") });
      case "/api/vault/lock": await this.lockVault(); return {};
      case "/api/backup": return { code: await this.askVault({ op: "backup", password: String(body.password ?? "") }) };
      default: return null;
    }
  }

  // --- programs ------------------------------------------------------------------------------
  startWallet() {
    if (this.children.length || !this.link) return;
    mkdirSync(this.path("vault"), { recursive: true, mode: 0o700 });
    if (!existsSync(this.path("hub.json"))) this.save("hub.json", this.link);
    const run = (index, args) => {
      if (this.stopping) return;
      const child = spawn("python3", ["-B", ...args], { cwd: HERE, stdio: ["ignore", "inherit", "inherit"], env: { ...process.env, GPUBNB_PARENT: String(process.pid) } });
      this.children[index] = child;
      child.once("exit", () => { if (!this.stopping) setTimeout(() => run(index, args), 1500); }); // same files: it goes on where it was
    };
    run(0, [join(HERE, "vault.py"), this.path("vault")]);
    run(1, [join(HERE, "wallet.py"), this.dir, this.path("hub.json")]);
  }

  // Closing the program is what forgets the keys; it starts again, locked. Refused while a swap still needs signatures.
  async lockVault() {
    const swaps = (await this.askWallet({ op: "swaps" })).value;
    need(swaps.every((s) => s.phase === "done"), "Un échange est en cours : le portefeuille doit rester ouvert jusqu'à la fin.");
    this.children[0]?.kill();
    for (let i = 0; i < 40; i += 1) { // say "locked" only once it is
      if (i === 20) this.children[0]?.kill("SIGKILL"); // the next start removes the keys left in memory
      const state = await this.askVault({ op: "status" }).then((v) => v.state, () => null);
      if (state && state !== "ready") return;
      await new Promise((r) => { setTimeout(r, 250); });
    }
    throw new Refused("Le portefeuille ne s'est pas verrouillé. Arrêtez l'échange avec ARRETER.");
  }

  stop() {
    this.stopping = true;
    for (const c of this.children) c?.kill();
  }
}

// The reasons of safety.py, in the words of the page.
const STOPS = { closed: "fermée pour tout le monde, le temps de régler un problème.", paused: "arrêtée par vous.", guardian: "un gardien nécessaire ne répond pas ou n'a plus de pièces pour les frais.", servers: "les deux sources de la blockchain ne sont pas d'accord, ou l'une ne répond pas.",
  old: "pas de bloc récent.", fees: "les frais de réseau sont trop élevés en ce moment.", unseen: "contrôle en cours.", watch: "le contrôle de sécurité a échoué.", networks: "les réseaux ne répondent pas.",
  disk: "le disque est presque plein.", file: "le fichier de sécurité était abîmé.", journal: "un journal d'échange était abîmé.", "swap-file": "un fichier d'échange était abîmé.", vault: "un fichier du coffre était abîmé.",
  reorganised: "la blockchain a remplacé des blocs déjà confirmés.", contract: "le contrat trouvé sur ce réseau n'est pas le nôtre.", lost: "un échange s'est mal terminé." };
const stopped = (text) => [...new Set([...text.matchAll(/(?:^suspended for safety: |; )\S+ ([a-z-]+): /g)].map((m) => STOPS[m[1]] ?? m[1]))].map((t) => t[0].toUpperCase() + t.slice(1)).join(" ");

export function explain(text) {
  const short = (c) => TICKERS[c] ?? c;
  let m;
  if ((m = /^([a-z-]+): not enough coins/.exec(text))) return `Solde ${short(m[1])} insuffisant, frais de réseau compris.`;
  if ((m = /^([a-z-]+): amount outside/.exec(text))) return `Montant ${short(m[1])} hors des limites de l'essai.`;
  if (/too short for this coin/.test(text)) return "Délai « rapide » trop court pour cette monnaie : choisissez « normal ».";
  if (/too late: this swap/.test(text)) return "Trop tard pour changer l'adresse : l'échange a commencé.";
  if (/two distinct refund guardians required/.test(text)) return "Ajoutez un deuxième gardien sur une autre machine avant de lancer un échange DOGE ou LTC.";
  if (/fund the local wallet before swapping/.test(text)) return "Utilisez Recevoir dans le portefeuille local pour les DOGE et LTC. Ne payez pas directement le contrat.";
  if (/outside payment guardian unavailable/.test(text)) return "Suivi par les gardiens non confirmé. Paiement bloqué.";
  if (/external payment already requested/.test(text)) return "Une demande existe déjà. Vérifiez le portefeuille avant toute autre action.";
  if (/not the moment to pay/.test(text)) return "Ce n'est pas le moment de payer cet échange. Rien n'a été demandé à votre portefeuille.";
  if (/cannot be paid from another wallet yet/.test(text)) return "Cette monnaie ne peut pas encore être payée depuis un autre portefeuille.";
  if (/too late to cancel/.test(text)) return "Trop tard pour annuler : votre dépôt est déjà signé. Si l'autre disparaît, il vous revient automatiquement.";
  if (/no faucet/.test(text)) return "Pas de robinet sur les réseaux publics : envoyez des pièces à votre adresse.";
  if (/one payment per minute/.test(text)) return "Robinet : une demande par minute et par monnaie.";
  if (/^suspended for safety/.test(text)) return `Paire suspendue par sécurité : ${stopped(text)} Rien n'est engagé. Vos échanges en cours continuent.`;
  if (/too many wrong passwords/.test(text)) return "Trop de mots de passe faux. Attendez une minute.";
  if (/backup file: made by another/.test(text)) return "Ce fichier de sauvegarde ne va pas avec ce code, ou il est abîmé.";
  if (/backup file/.test(text)) return "Fichier de sauvegarde illisible.";
  if (/wrong password/.test(text)) return "Mot de passe incorrect.";
  if (/password too weak/.test(text)) return "Mot de passe trop simple : 10 caractères au moins, et variés.";
  if (/this is the address of this wallet/.test(text)) return "C'est l'adresse de votre propre portefeuille.";
  if (/bad address: typing error/.test(text)) return "Adresse incorrecte : il y a une faute de frappe. Copiez-la de nouveau.";
  if (/bad address: not of this network/.test(text)) return "Cette adresse n'est pas sur ce réseau. Rien n'a été envoyé.";
  if (/bad address: nobody/.test(text)) return "Personne ne possède cette adresse : les pièces seraient perdues.";
  if (/bad address/.test(text)) return "Adresse incorrecte pour cette monnaie.";
  if (/amount too small|remainder would be too small/.test(text)) return "Montant refusé par ce réseau : trop petit, ou il laisserait trop peu. Changez-le ou envoyez tout.";
  if (/nothing to send/.test(text)) return "Indiquez un montant.";
  if (/network fee has changed/.test(text)) return "Les frais de réseau ont changé. Vérifiez de nouveau. Rien n'a été envoyé.";
  if (/network refused this payment/.test(text)) return "Le réseau a refusé ce paiement. Rien n'est sorti du portefeuille.";
  if (/order number was used/.test(text)) return "Cet ordre existe déjà avec d'autres détails. Rien n'a été envoyé.";
  if (/same payment signed a moment ago/.test(text)) return "Le même paiement vient d'être signé. Attendez une minute avant d'en faire un second.";
  if (/another network/.test(text)) return "Cet ordre est pour un autre réseau. Rien n'a été envoyé.";
  if (/clock of this computer is late/.test(text)) return "L'horloge de cet ordinateur est en retard. Réglez l'heure, puis réessayez. Rien n'est risqué en attendant.";
  if (/out of date/.test(text)) return "Un réseau n'a pas produit de bloc récemment. Réessayez dans quelques minutes : rien n'est engagé.";
  if (/vault is locked/.test(text)) return "Le portefeuille est verrouillé.";
  if (/wallet already exists/.test(text)) return "Un portefeuille existe déjà sur cet ordinateur.";
  if (/backup code/.test(text)) return "Code de sauvegarde incorrect : 72 caractères, chiffres et lettres de a à f.";
  if (/PC 1 does not answer/.test(text)) return "Le carnet d'offres ne répond pas. Vos échanges reprendront dès son retour.";
  return text;
}

function atomic(value) {
  need(/^[1-9][0-9]{0,29}$/.test(String(value ?? "")), "Montant incorrect.");
  return String(value);
}
function number(value) {
  need(/^[0-9a-f]{32}$/.test(String(value ?? "")), "Numéro d'ordre incorrect.");
  return value;
}
const amountOf = (body) => (body.amount === "all" ? "all" : toAtomic(body.amount, body.chain));

export function createExchangeServer(exchange, port) {
  const hosts = new Set([`127.0.0.1:${port}`, `localhost:${port}`]);
  return createServer(async (request, response) => {
    const send = (status, type, body, more = {}) => {
      response.writeHead(status, { "Content-Type": type, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer", "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'", ...more });
      response.end(body);
    };
    const json = (status, value) => send(status, "application/json", JSON.stringify(value));
    try {
      if (!hosts.has(request.headers.host)) return json(403, { error: "Adresse refusée." });
      const path = new URL(request.url, "http://localhost").pathname;
      if (request.method === "GET") {
        if (path === "/" || path === "/exchange") return send(302, "text/plain", "", { Location: "/exchange.html" });
        if (path === "/api/state") return json(200, await exchange.state());
        if (Object.hasOwn(FILES, path)) return send(200, FILES[path], readFileSync(join(WEB, path.slice(1))));
        if (LOCALE.test(path) && existsSync(join(WEB, path.slice(1)))) return send(200, "application/json", readFileSync(join(WEB, path.slice(1))));
        if (/^\/[a-z-]+\.html$/.test(path)) return send(302, "text/plain", "", { Location: `https://gpubnb.netlify.app${path}` });
        if (path === "/favicon.ico") return send(204, "image/x-icon", "");
        return json(404, { error: "Page inconnue." });
      }
      const origin = request.headers.origin;
      if (request.method !== "POST" || request.headers["x-gpubnb-exchange"] !== "1" || !origin || !hosts.has(origin.replace(/^http:\/\//, ""))) {
        return json(403, { error: "Requête refusée." });
      }
      const result = await exchange.act(path, await readBody(request, 4 * 1024 * 1024));
      return result === null ? json(404, { error: "Action inconnue." }) : json(200, result);
    } catch (error) {
      if (!(error instanceof Refused)) console.error(error);
      return json(error instanceof Refused ? 409 : 500, { error: error instanceof Refused ? error.message : "Erreur interne. Voir le journal." });
    }
  });
}

if (process.argv[1]?.endsWith("server.mjs")) {
  const [directory, port = "7411"] = process.argv.slice(2);
  process.umask(0o077);
  mkdirSync(directory, { recursive: true, mode: 0o700 });
  const exchange = new Exchange(directory);
  const loop = async () => { await exchange.sync(); await exchange.lockWhenIdle(); await exchange.pause(); setImmediate(loop); };
  const server = createExchangeServer(exchange, Number(port));
  // The port first: a second start of the same program must not touch the wallet of the first one.
  server.once("error", (error) => { console.error(error.code === "EADDRINUSE" ? `Déjà démarré, ou port ${port} occupé.` : error); process.exit(1); });
  server.listen(Number(port), "127.0.0.1", () => { console.log(`ready http://127.0.0.1:${port}/`); exchange.startWallet(); loop(); });
  for (const s of ["SIGINT", "SIGTERM"]) process.on(s, () => { exchange.stop(); process.exit(0); });
}
