// GPUbnb direct exchange page. Coins without value, unless the program of this computer was opened for real ones.
// Shows only what the program of this computer reports (/api/state); it never holds a key and never invents a balance.
"use strict";
const $ = (id) => document.getElementById(id);
const pageTitle = document.title;
const VIEWS = ["carnet", "creer", "echanges", "portefeuille", "reseaux"];
const NAMES = { bitcoin: "Bitcoin", litecoin: "Litecoin", dogecoin: "Dogecoin", zcash: "Zcash", "bitcoin-cash": "Bitcoin Cash", pearl: "Pearl", ethereum: "Ethereum", solana: "Solana", monero: "Monero" };
let state = null;
let failures = 0;
let flash = null;

// Text always goes through textContent: names and amounts come from other people.
function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attributes)) {
    if (k === "onclick") node.addEventListener("click", v);
    else if (v !== false && v !== null && v !== undefined) node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}
// Replaces the content only when it changed, so that a click or a selection is not lost at each refresh.
const shown = new Map();
function put(id, key, build) {
  const text = JSON.stringify(key);
  if (shown.get(id) === text) return;
  shown.set(id, text);
  $(id).replaceChildren(...build());
}

const isPublic = () => state?.profile !== undefined && state.profile !== "lab"; // blocks come at their real pace
const isReal = () => state?.realFunds === true;
const ticker = (c) => state?.tickers?.[c] ?? c;
const decimals = (c) => state?.limits?.[c]?.decimals ?? { ethereum: 18, solana: 9 }[c] ?? 8;
function units(atomic, chain) {
  const d = decimals(chain);
  const negative = String(atomic).startsWith("-");
  const text = String(atomic).replace("-", "").padStart(d + 1, "0");
  const rest = d ? text.slice(-d).replace(/0+$/, "") : "";
  return `${negative ? "−" : ""}${(d ? text.slice(0, -d) : text).replace(/\B(?=(\d{3})+$)/g, "\u202f")}${rest ? `,${rest}` : ""}`;
}
const money = (atomic, chain) => `${units(atomic, chain)} ${ticker(chain)}`;
const number = (text) => Number(String(text).replace(/\s/g, "").replace(",", "."));
const rate = (a, ca, b, cb, label = ticker) => {
  const r = (Number(b) / 10 ** decimals(cb)) / (Number(a) / 10 ** decimals(ca));
  return Number.isFinite(r) && r > 0 ? `1 ${label(ca)} ≈ ${r.toLocaleString("fr-FR", { maximumSignificantDigits: 6 })} ${label(cb)}` : "—";
};
function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 90) return `${s} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  return s < 172800 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} jours`;
}
const clock = (ms) => new Date(ms).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

// The wallet agent listens exclusively on the loopback HTTP server. The
// public site may read the shared book, but must never receive local secrets.
function localAgent() {
  return location.protocol === "http:" && ["localhost", "127.0.0.1"].includes(location.hostname);
}
async function post(path, body = {}) {
  if (!localAgent()) throw Error("Le portefeuille local est inaccessible depuis ce site.");
  let response;
  try {
    response = await fetch(path, { method: "POST", redirect: "error", headers: { "Content-Type": "application/json", "X-GPUbnb-Exchange": "1" }, body: JSON.stringify(body) });
  } catch { throw new Error("L'échange ne répond plus sur cet ordinateur. Relancez DEMARRER."); }
  const value = await response.json().catch(() => ({ error: "Réponse illisible." }));
  if (!response.ok) throw new Error(value.error);
  return value;
}
// Runs an action of a button: disabled meanwhile, and the real error is shown.
async function run(button, work, success) {
  if (button) button.disabled = true;
  try {
    const value = await work();
    if (success) say(success, "good");
    await refresh();
    return value;
  } catch (error) {
    say(error.message, "bad");
    return undefined;
  } finally {
    if (button) button.disabled = false;
  }
}
function say(text, kind) {
  flash = { text, kind, until: Date.now() + (kind === "bad" ? 15000 : 7000) };
  alerts();
  if (kind === "bad") scrollTo({ top: 0 });
}
function ask(title, body, yes) {
  $("dialog-title").textContent = title;
  $("dialog-body").replaceChildren(...body.filter(Boolean));
  $("dialog-yes").hidden = !yes;
  $("dialog-yes").textContent = yes ?? "";
  $("dialog-no").textContent = yes ? "Retour" : "Fermer";
  const dialog = $("dialog");
  dialog.returnValue = "no";
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => { const ok = dialog.returnValue === "yes"; resolve(ok); }, { once: true });
  });
}
const causes = (list) => [...new Set(list.map((r) => r.text.replace(/\.$/, "")))].join(" ; ");
const summary = (rows) => rows.filter(Boolean).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]);

function alerts() {
  const list = [];
  if (flash && flash.until > Date.now()) list.push([flash.text, flash.kind]);
  if (state && failures > 2) list.push(["L'échange ne répond plus sur cet ordinateur. Vos échanges en cours sont enregistrés : relancez DEMARRER.", "bad"]);
  else if (state?.linked && state.hub && !state.hub.ok) list.push([`Le carnet d'offres ne répond pas. Rien n'est perdu : tout reprend dès son retour. (${state.hub.problem})`, ""]);
  else if (state?.walletProblem) list.push([state.walletProblem, ""]);
  // Closed for every pair: said once at the top. Closed for one pair: said next to that pair.
  const everywhere = (state?.pairs?.[0]?.stopped ?? []).filter((r) => r.key === "all");
  if (everywhere.length) list.push([`Nouveaux échanges suspendus par sécurité : ${causes(everywhere)}. Les échanges en cours, les réceptions et les remboursements continuent.`, "bad"]);
  if (state?.damaged?.length) list.push(["Un fichier de l'application était abîmé. Il a été mis de côté et l'application continue. Vos pièces ne sont pas dans ce fichier.", ""]);
  put("alerts", list, () => list.map(([t, k]) => el("div", { class: `ex-alert ${k}`, role: k === "bad" ? "alert" : null }, t)));
}

// What a swap costs in network fees, first try, for one side.
function feesOf(give, get) {
  const [g, r] = [state.limits[give]?.fees, state.limits[get]?.fees];
  if (!g || !r) return "indisponibles";
  // `extra`: locked on top of the amount, so that the other person receives exactly what the offer says.
  return `${money(g.deposit, give)} au dépôt${g.extra ? ` et ${money(g.extra, give)} en plus pour que l'autre reçoive le montant exact` : ""}. ${r.extra ? "Vous recevez le montant exact" : `${money(r.spend, get)} à la réception, payés à part`}`;
}
const FEE_NOTE = "Si un réseau est encombré, votre portefeuille peut augmenter ces frais pour protéger vos pièces. Le montant reçu peut alors baisser un peu.";

// --- order book ------------------------------------------------------------------------------
function options(select, chains, first) {
  const key = chains.join();
  if (select.dataset.key === key) return;
  const value = select.value;
  select.dataset.key = key;
  select.replaceChildren(...(first ? [el("option", { value: "" }, first)] : []), ...chains.map((c) => el("option", { value: c }, `${ticker(c)} — ${NAMES[c]}`)));
  if ([...select.options].some((o) => o.value === value)) select.value = value;
}
const tradable = () => Object.keys(state.tickers).filter((c) => state.pairs.some((p) => p.admissible && (p.a === c || p.b === c)));
const open = (a, b) => state.pairs.some((p) => p.admissible && !p.stopped?.length && ((p.a === a && p.b === b) || (p.a === b && p.b === a)));

function drawBook() {
  options($("filter-get"), tradable(), "Toutes");
  options($("filter-give"), tradable(), "Toutes");
  const [get, give] = [$("filter-get").value, $("filter-give").value];
  // The person who accepts receives what the maker gives.
  const list = state.offers.filter((o) => (!get || o.give === get) && (!give || o.want === give));
  put("offers", [list, Math.floor(Date.now() / 60000)], () => list.map((o) => el("tr", {},
    el("td", {}, el("b", {}, money(o.giveAmount, o.give))), el("td", {}, money(o.wantAmount, o.want)), el("td", {}, rate(o.giveAmount, o.give, o.wantAmount, o.want)),
    el("td", {}, o.mine ? "Vous" : o.maker), el("td", {}, `dans ${duration((o.expires - Date.now()) / 1000)}`),
    el("td", {}, o.mine ? el("button", { class: "button button-secondary", onclick: (e) => run(e.target, () => post("/api/offer/cancel", { digest: o.digest }), "Offre retirée du carnet.") }, "Retirer")
      : el("button", { class: "button button-primary", onclick: (e) => accept(o, e.target) }, "Accepter")))));
  $("offer-count").textContent = list.length + (list.length > 1 ? " offres" : " offre");
  $("shared-book").hidden = !state.sharedBook;
  $("no-offers").hidden = list.length > 0;
  $("no-offers").textContent = state.offers.length ? "Aucune offre pour ces monnaies." : "Le carnet est vide. Créez la première offre, les autres personnes la verront aussitôt.";
}

// The site has no local swap engine. Keep these sessions separate from the agent.
const draftCoins = { pearl: "PRL", ethereum: "ETH", solana: "SOL", bitcoin: "BTC", litecoin: "LTC", dogecoin: "DOGE", zcash: "ZEC", "bitcoin-cash": "BCH" };
// Same signed protocol as app/board.mjs. A fresh, non-exportable signing key
// identifies this one read request only. No wallet session, mail or write operation.
const webHex = (bytes) => Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2, "0")).join("");
const webBytes = (text) => new TextEncoder().encode(text);
const unhex = (s) => Uint8Array.from(s.match(/../g), b => parseInt(b, 16));
function canonicalBook(value) {
  if (value === null || typeof value === "boolean" || typeof value === "string" || Number.isSafeInteger(value)) return JSON.stringify(value);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw Error("format");
  return "{" + Object.keys(value).sort().map(k => JSON.stringify(k) + ":" + canonicalBook(value[k])).join(",") + "}";
}
const bookBytes = (kind, body) => webBytes("GPUBNB:ASSET-EXCHANGE:P2P-" + kind + ":v1\n" + canonicalBook(body));
async function webAsk() {
  const keys = await crypto.subtle.generateKey("Ed25519", false, ["sign", "verify"]);
  const me = "ed25519:" + webHex(await crypto.subtle.exportKey("raw", keys.publicKey));
  const body = { me, at: Date.now() };
  return { ask: { ...body, signature: webHex(await crypto.subtle.sign("Ed25519", keys.privateKey, bookBytes("ASK", body))) } };
}
async function checkBookSignature(kind, body, signature) {
  if (!/^ed25519:[0-9a-f]{64}$/.test(body.maker) || !/^[0-9a-f]{128}$/.test(signature)) throw Error("format");
  const key = await crypto.subtle.importKey("raw", unhex(body.maker.slice(8)), "Ed25519", false, ["verify"]);
  if (!await crypto.subtle.verify("Ed25519", key, unhex(signature), bookBytes(kind, body))) throw Error("signature");
}
function webAsset(a, key) {
  const c = a?.chainId;
  return Object.hasOwn(draftCoins, c) && a.networkId === "mainnet" && a.assetType === "NATIVE" &&
    a.assetId === draftCoins[c] + "_NATIVE" && a.decimals === decimals(c) &&
    key === [c, a.networkId, a.assetType, a.assetId, a.decimals].join("|");
}
async function webOffers({ book, closed }) {
  const { offers, cancellations } = book;
  if (![offers, cancellations, closed].every(Array.isArray) || offers.length > 300 || cancellations.length > 300 ||
      closed.length > 60 || closed.some(x => typeof x !== "string")) throw Error("limits");
  const ended = new Set(), live = new Map();
  for (const { cancel, signature } of cancellations) {
    await checkBookSignature("CANCEL", cancel, signature);
    ended.add(cancel.maker + ":" + cancel.offerDigest);
  }
  for (const { offer: o, signature } of offers) {
    await checkBookSignature("OFFER", o, signature);
    const fee = o.feePolicy;
    if (o.domain !== "GPUBNB:ASSET-EXCHANGE:OFFER:v1" || o.protocolVersion !== 1 || o.deploymentId !== "ae-test-01" ||
        o.policyEpoch !== 0 || !Number.isSafeInteger(o.expiryUnixMs) || o.expiryUnixMs <= Date.now() ||
        o.expiryUnixMs > Date.now() + 73 * 3600000 || fee?.rateBps !== 0 || fee.recipient !== "none:no-platform-fee" ||
        ![null, "0"].includes(fee.minimumAtomic) || !webAsset(o.giveAsset, o.giveAssetKey) || !webAsset(o.wantAsset, o.wantAssetKey) ||
        ![o.giveAmountAtomic, o.wantAmountAtomic].every(v => typeof v === "string" && /^[1-9][0-9]{0,49}$/.test(v))) continue;
    const a = o.wantAsset.chainId, b = o.giveAsset.chainId;
    if (a === b || ["all", a, b, [a,b].sort().join("+")].some(x => closed.includes(x))) continue;
    const digest = webHex(await crypto.subtle.digest("SHA-256", webBytes(canonicalBook(o))));
    if (!ended.has(o.maker + ":" + digest)) live.set(digest, { a, b, x: o.wantAmountAtomic, y: o.giveAmountAtomic, until: o.expiryUnixMs });
  }
  return [...live.values()].sort((a,b) => a.until - b.until);
}
// Both the hosted proxy and the direct API expose the same web path.
function exchangePath(path) {
  return location.protocol === "https:" ? "/api" + path : path;
}
async function readWebBook() {
  const response = await fetch(exchangePath("/exchange/board/sync"), { method: "POST", cache: "no-store", credentials: "omit",
    redirect: "error", signal: AbortSignal.timeout(12000), headers: { "Content-Type": "application/json" }, body: JSON.stringify(await webAsk()) });
  if (!response.ok) throw Error("offline");
  const stream = response.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let size = 0, text = "";
  while (true) {
    const { done, value } = await stream.read();
    if (done) break;
    size += value.byteLength;
    if (size > 1500000) { await stream.cancel(); throw Error("limits"); }
    text += decoder.decode(value, { stream: true });
  }
  return webOffers(JSON.parse(text + decoder.decode()));
}
let webExpiry;
function expireBook() {
  $("web-results").replaceChildren();
  $("web-status").textContent = "Actualisez le carnet pour consulter les offres à jour.";
}
function webRow({ a, b, x, y, until }, validUntil) {
  const plain = (n,c) => units(n,c).replace(/\u202f/g, "");
  const loadDraft = () => {
    if (state || Date.now() >= validUntil) return expireBook();
    $("draft-a").value = a;
    $("draft-b").value = b;
    $("draft-x").value = plain(x,a);
    $("draft-y").value = plain(y,b);
    draftRate();
    $("draft").scrollIntoView({ block: "center" });
    $("draft-x").focus({ preventScroll: true });
  };
  return el("div", { class: "ex-outside" },
    el("strong", {}, "Vous donnez " + units(x,a) + " " + draftCoins[a] + " · Vous recevez " + units(y,b) + " " + draftCoins[b]),
    el("div", {}, rate(x, a, y, b, c => draftCoins[c]) + " · Expire le " + clock(until)),
    el("button", { type: "button", class: "button button-secondary", onclick: loadDraft }, "Simuler cette offre"));
}
$("web-refresh").addEventListener("click", async () => {
  const button = $("web-refresh"), status = $("web-status"), results = $("web-results");
  if (state || button.disabled || $("web-book").hidden) return;
  button.disabled = true;
  clearTimeout(webExpiry);
  results.replaceChildren();
  status.textContent = "Vérification du carnet…";
  try {
    const rows = (await readWebBook()).filter(o => o.until > Date.now());
    if (state) return;
    const validUntil = Math.min(Date.now() + 60000, ...rows.map(o => o.until));
    results.replaceChildren(...rows.map(o => webRow(o, validUntil)));
    status.textContent = rows.length ? "Signatures vérifiées · Simulation uniquement" : "Aucune offre compatible à afficher.";
    webExpiry = setTimeout(expireBook, validUntil - Date.now());
  } catch {
    status.textContent = "Carnet indisponible ou signatures non vérifiables. Réessayez avec un navigateur récent.";
  } finally {
    button.disabled = false;
    button.textContent = "Actualiser le carnet";
  }
});

// Browser-only trial. Never forwards wallet data or calls the settlement endpoints.
let trialBusy = false, trialTimer, trialStarted = false, trialRetries = 0;
function retryTrialRead() {
  if (!state && !trialBusy && trialRetries && !$("trial").hidden) void trialRequest({ action: "list" });
}
addEventListener("online", retryTrialRead);
function trialTerms(r) {
  const format = (n, c) => units(n, c) + " " + draftCoins[c];
  const give = format(r.x, r.a), receive = format(r.y, r.b);
  return r.role === "maker" ? "Vous donnez " + give + " · Vous recevez " + receive :
    "Vous donnez " + receive + " · Vous recevez " + give;
}
function trialRow(r) {
  const labels = { open: "Disponible", held: "Réservée · En attente de l’auteur", cancelled: "Annulée", confirmed: "Essai confirmé · Aucun transfert" };
  const button = (action, label) => el("button", { type: "button", class: "button button-secondary",
    onclick: () => trialConfirm(action, r, label) }, label);
  const mine = r.role === "maker";
  return el("div", { class: "ex-outside" },
    el("strong", {}, trialTerms(r)),
    el("p", {}, (mine ? "Votre offre · " : "") + labels[r.status] + " · Jusqu’au " + clock(r.expires)),
    el("div", { class: "ex-actions" },
      r.status === "open" && !mine && button("reserve", "Accepter en essai"),
      r.status === "held" && mine && button("confirm", "Confirmer l’essai"),
      (mine || r.role === "taker") && ["open", "held"].includes(r.status) && button("cancel", "Annuler l’essai"),
      (mine || r.role === "taker") && ["open", "held"].includes(r.status) && button("backup", "Obtenir un code de reprise")));
}
async function trialRequest(body) {
  if (state || $("trial").hidden || trialBusy) return false;
  clearTimeout(trialTimer);
  const message = $("trial-message");
  trialBusy = true;
  trialRetries = body.action === "list" ? trialRetries : 0;
  try {
    const request = () => fetch(exchangePath("/exchange/web-trial"), { method: "POST", cache: "no-store",
      credentials: "same-origin", redirect: "error", signal: AbortSignal.timeout(10000),
      headers: { "Content-Type": "application/json", "X-Exchange-Trial": "1" }, body: JSON.stringify(body) });
    // Serialise initial cookie creation across tabs sharing the same origin.
    const response = body.action === "list" && window.navigator?.locks
      ? await window.navigator.locks.request("exchange-trial-session", { signal: AbortSignal.timeout(12000) }, request)
      : await request();
    if (response.status >= 500) throw Error("offline");
    if (!response.ok) {
      trialRetries = 0;
      trialStarted = false;
      message.textContent = body.action === "recover" && response.status === 409 ? "Code invalide, déjà utilisé, essai expiré ou rôle déjà présent sur ce navigateur." :
        response.status === 409 ? "Offre déjà active, modifiée, expirée ou limite atteinte. Actualisez le carnet." :
        "Essai indisponible. Actualisez le carnet et vérifiez que les cookies sont autorisés.";
      shown.delete("trial-rows");
      $("trial-rows").replaceChildren();
      return false;
    }
    const result = await response.json();
    if (state || result.trial !== true || !Array.isArray(result.rows)) throw Error("trial");
    trialStarted = true;
    trialRetries = 0;
    if (body.action === "backup" && /^ESSAI-[0-9a-f]{64}$/.test(result.code)) {
      const secret = el("code", { class: "ex-address" }, result.code);
      try {
        await ask("Code de reprise de cet essai", [
          el("p", {}, "Conservez ce code en privé. Il remplace le précédent. Son utilisation sur un autre navigateur vous retirera ce rôle ici."),
          secret, el("p", {}, "Aucun accès aux fonds ni au portefeuille. Le code expire avec l’essai.")
        ]);
      } finally { secret.textContent = ""; }
    }
    put("trial-rows", result.rows, () => result.rows.map(trialRow));
    message.textContent = result.rows.length ? "Suivi automatique · Essais uniquement" : "Aucune offre d’essai en cours.";
    return true;
  } catch {
    trialStarted = false;
    // A write may have succeeded. Never replay it, even after a timeout.
    trialRetries = Math.min(5, trialRetries + 1);
    message.textContent = "Connexion interrompue. Relecture automatique du carnet sans répéter votre action.";
    shown.delete("trial-rows");
    $("trial-rows").replaceChildren();
    return false;
  } finally {
    trialBusy = false;
    if (!state && (trialStarted || trialRetries)) {
      const delay = trialRetries ? Math.min(30000, 1000 * 2 ** trialRetries) : 7000;
      trialTimer = setTimeout(() => trialRequest({ action: "list" }), document.hidden ? 30000 : delay);
    }
  }
}
async function trialConfirm(action, r, label) {
  if (state || trialBusy || $("dialog").open) return;
  const ok = await ask(label, [el("strong", {}, trialTerms(r)),
    el("p", {}, "Carnet d’essai uniquement. Aucun paiement, aucune signature de portefeuille, aucune commission.")], label);
  if (!ok || state) return;
  if (!trialStarted && !await trialRequest({ action: "list" })) return;
  const { id, a, b, x, y, expires } = r;
  await trialRequest({ action, id, a, b, x, y, expires });
}
$("trial-recover").addEventListener("submit", async event => {
  event.preventDefault();
  const field = $("trial-code");
  const code = field.value.trim();
  if (!/^ESSAI-[0-9a-f]{64}$/.test(code)) {
    field.value = "";
    $("trial-message").textContent = "Utilisez uniquement un code ESSAI- généré depuis le carnet d’essai.";
    return;
  }
  if (trialBusy || state) return;
  if (!trialStarted && !await trialRequest({ action: "list" })) return;
  field.value = "";
  if (await trialRequest({ action: "recover", code })) {
    $("trial-message").textContent = "Essai repris. L’ancien navigateur ne peut plus agir à votre place.";
    field.closest("details").open = false;
  }
});
$("trial-refresh").addEventListener("click", () => trialRequest({ action: "list" }));
$("trial-publish").addEventListener("click", () => {
  const a = $("draft-a").value, b = $("draft-b").value;
  const x = draftUnits($("draft-x").value, a), y = draftUnits($("draft-y").value, b);
  if (a === b || !x || !y || String(x).length > 50 || String(y).length > 50) {
    $("trial-message").textContent = "Choisissez deux monnaies différentes et deux montants positifs valides dans le calculateur.";
    return;
  }
  trialConfirm("publish", { id: webHex(crypto.getRandomValues(new Uint8Array(16))), role: "maker", a, b, x: String(x), y: String(y) }, "Publier un essai");
});

// Explicit, read-only checks. Never infer a payment from an inclusion proof.
async function networkRead(chain, receipt) {
  if (state || $("network-read").hidden || location.protocol !== "https:" ||
      !["dogecoin","litecoin"].includes(chain)) throw Error("unavailable");
  const response = await fetch(exchangePath("/exchange/networks/check"), {
    method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal: AbortSignal.timeout(15000),
    headers: { "Content-Type": "application/json", "X-Exchange-Read": "1" },
    body: JSON.stringify({ chain, ...receipt })
  });
  if (!response.ok) throw Error("unavailable");
  const r = await response.json();
  const validHash = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
  const binding = receipt && webHex(await crypto.subtle.digest("SHA-256", webBytes([chain, receipt.height, receipt.txid].join(":"))));
  if (r.chain !== chain || !Number.isSafeInteger(r.height) || r.height < 1 ||
      !Number.isSafeInteger(r.checkedAt) || Math.abs(Date.now()-r.checkedAt) > 60000 ||
      !validHash(r.hash) || (receipt && (r.receiptHash !== binding || !validHash(r.block) ||
      (r.height === receipt.height && r.hash !== r.block) ||
      r.height < receipt.height || r.confirmations !== r.height - receipt.height + 1))) throw Error("unverified");
  return r;
}
let receiptRevision = 0, networkRevision = 0, receiptTimer, tracking = false;
function stopTracking() {
  if (receiptTimer !== undefined) clearTimeout(receiptTimer);
  receiptTimer = undefined;
  tracking = false;
  $("receipt-track").textContent = "Suivre les confirmations";
  $("receipt-track").setAttribute("aria-pressed", "false");
  $("receipt-check").disabled = false;
}
function resetReceipt(clear) {
  receiptRevision++;
  stopTracking();
  $("receipt-result").textContent = "";
  if (clear) $("receipt-id").value = $("receipt-height").value = $("receipt-address").value = $("receipt-amount").value = "";
}
for (const id of ["receipt-chain","receipt-id","receipt-height","receipt-address","receipt-amount"]) $(id).addEventListener("input", () => resetReceipt(false));
$("receipt-clear").addEventListener("click", () => resetReceipt(true));
addEventListener("pagehide", () => {
  resetReceipt(true);
  networkRevision++;
  $("network-result").textContent = "";
});
$("network-check").addEventListener("click", async () => {
  const button = $("network-check"), result = $("network-result"), revision = ++networkRevision;
  button.disabled = true;
  result.textContent = "Comparaison en cours…";
  try {
    const rows = await Promise.all(["dogecoin","litecoin"].map(async chain => {
      try {
        const r = await networkRead(chain);
        return draftCoins[chain] + " · Bloc commun " + r.height + " à " + clock(r.checkedAt);
      } catch { return draftCoins[chain] + " · Accord des sources non vérifié"; }
    }));
    if (revision === networkRevision) result.textContent = rows.join("  /  ");
  } finally { button.disabled = false; }
});
async function expectedOutput(chain, address, amount) {
  if (!address && !amount) return null;
  if (!address || address.length > 96 || !/^[0-9]{1,19}([.,][0-9]{1,8})?$/.test(amount)) throw Error("fields");
  const atoms = draftUnits(amount, chain);
  const script = await GPUbnbWallets.nativeScript(chain, address);
  if (!script || !atoms || atoms > 9223372036854775807n) throw Error("fields");
  return { scriptHash: webHex(await crypto.subtle.digest("SHA-256", unhex(script))), amount: String(atoms) };
}

function outputStatus(outputs, expected) {
  if (!Array.isArray(outputs) || !outputs.length || outputs.length > 256 ||
      outputs.some(o => typeof o?.scriptHash !== "string" || !/^[a-f0-9]{64}$/.test(o.scriptHash) ||
        typeof o.amount !== "string" || !/^(0|[1-9][0-9]{0,18})$/.test(o.amount) ||
        BigInt(o.amount) > 9223372036854775807n)) throw Error("outputs");
  const matches = outputs.filter(o => o.scriptHash === expected.scriptHash);
  if (matches.length > 1) return "Plusieurs sorties vers cette adresse. Vérifiez le détail et ne payez pas à nouveau.";
  if (!matches.length) return "Adresse absente de cette transaction. Ne renvoyez pas de fonds.";
  if (matches[0].amount !== expected.amount) return "Montant différent à cette adresse. Ne renvoyez pas de fonds.";
  return "Adresse et montant exacts sur une seule sortie.";
}

async function checkReceipt(repeat) {
  resetReceipt(false);
  const revision = receiptRevision, result = $("receipt-result");
  const chain = $("receipt-chain").value, txid = $("receipt-id").value.trim().toLowerCase();
  const raw = $("receipt-height").value.trim(), height = Number(raw);
  if (!/^[a-f0-9]{64}$/.test(txid) || !/^[1-9][0-9]{0,8}$/.test(raw) || height > 100000000) {
    result.textContent = "Vérifiez le TXID et le numéro de bloc.";
    return;
  }
  $("receipt-check").disabled = true;
  if (repeat) {
    tracking = true;
    $("receipt-track").textContent = "Arrêter le suivi";
    $("receipt-track").setAttribute("aria-pressed", "true");
  }
  const address = $("receipt-address").value?.trim() || "", amount = $("receipt-amount").value?.trim() || "";
  let expected = null;
  if (address || amount) {
    try { expected = await expectedOutput(chain, address, amount); }
    catch {
      if (revision !== receiptRevision) return;
      result.textContent = "Vérifiez l’adresse, le réseau et le montant positif (8 décimales maximum).";
      return stopTracking();
    }
    if (revision !== receiptRevision) return;
  }
  const end = Date.now() + 600000;
  let previous, attempts = 0;
  async function poll() {
    if (revision !== receiptRevision) return;
    if (document.hidden || Date.now() >= end) return stopTracking();
    attempts++;
    try {
      const r = await networkRead(chain, { txid, height, ...(expected ? { outputs: true } : {}) });
      if (revision !== receiptRevision) return;
      if (previous && (previous.block !== r.block || previous.height > r.height ||
          (previous.height === r.height && previous.hash !== r.hash))) {
        result.textContent = "Les observations du réseau ont changé. Suivi arrêté. Vérifiez le bloc avant toute action et ne renvoyez pas de fonds.";
        return stopTracking();
      }
      previous = r;
      result.textContent = draftCoins[chain] + " · Transaction incluse au bloc " + height +
        " · Confirmations observées à " + clock(r.checkedAt) + " : " + r.confirmations +
        (expected ? " · " + outputStatus(r.outputs, expected) : " · Adresse et montant non vérifiés.");
    } catch {
      if (revision !== receiptRevision) return;
      result.textContent = "Inclusion non vérifiée. Contrôlez le réseau et le bloc. Ne renvoyez pas de fonds.";
    }
    if (repeat && attempts < 20 && Date.now() + 30000 < end) receiptTimer = setTimeout(poll, 30000);
    else stopTracking();
  }
  result.textContent = "Vérification en cours…";
  await poll();
}
$("receipt-check").addEventListener("click", () => checkReceipt(false));
$("receipt-track").addEventListener("click", () => tracking ? resetReceipt(false) : checkReceipt(true));
addEventListener("visibilitychange", () => { if (document.hidden) resetReceipt(false); });

const addressFields = [
  ["native-doge","dogecoin"], ["native-ltc","litecoin"], ["native-zec","zcash"], ["native-prl","pearl"]
];
let addressRevision = 0;
function resetAddresses(clear) {
  addressRevision++;
  $("native-result").textContent = "";
  if (clear) for (const [id] of addressFields) $(id).value = "";
}
for (const [id] of addressFields) $(id).addEventListener("input", () => resetAddresses(false));
$("native-clear").addEventListener("click", () => resetAddresses(true));
addEventListener("pagehide", () => resetAddresses(true));
$("native-check").addEventListener("click", async () => {
  if (state || $("native-wallet").hidden || location.protocol !== "https:") return;
  const revision = ++addressRevision;
  const result = $("native-result");
  result.textContent = "Vérification…";
  try {
    const rows = await Promise.all(addressFields.map(async ([id, chain]) => {
      const address = $(id).value.trim();
      if (!address) return "";
      const script = await GPUbnbWallets.nativeScript(chain,address);
      return draftCoins[chain] + (script ? " · Format valide." : " · Adresse incorrecte ou format non pris en charge.");
    }));
    if (revision !== addressRevision) return;
    result.textContent = rows.filter(Boolean).join(" ") || "Indiquez au moins une adresse publique.";
  } catch {
    if (revision === addressRevision) result.textContent = "Contrôle impossible sur ce navigateur.";
  }
});

function draftUnits(value, chain) {
  const match = /^(\d+)(?:[.,](\d+))?$/.exec(value.trim());
  const d = decimals(chain);
  if (!match || (match[2]?.length ?? 0) > d) return null;
  return BigInt(match[1] + (match[2] ?? "").padEnd(d, "0"));
}
function draftRate() {
  const a = $("draft-a").value, b = $("draft-b").value;
  const x = draftUnits($("draft-x").value, a), y = draftUnits($("draft-y").value, b);
  $("draft-rate").textContent = a === b ? "Choisissez deux monnaies différentes." :
    !x || !y ? "Saisissez deux montants positifs, avec au plus " + decimals(a) + " et " + decimals(b) + " décimales." :
    rate(x, a, y, b, (key) => draftCoins[key]);
}
for (const id of ["draft-a", "draft-b"]) {
  $(id).replaceChildren(...Object.entries(draftCoins).map(([value, name]) => el("option", { value }, name)));
}
$("draft-b").value = "ethereum";
$("draft").addEventListener("input", draftRate);
$("draft-flip").addEventListener("click", () => {
  for (const [a, b] of [["draft-a", "draft-b"], ["draft-x", "draft-y"]]) {
    [$(a).value, $(b).value] = [$(b).value, $(a).value];
  }
  draftRate();
});

let reader;
let selecting = false;
function showAddresses() {
  const sessions = reader.getSessions();
  $("browser-sessions").replaceChildren(...sessions.map((x) =>
    el("div", { class: "ex-outside" },
      el("strong", {}, x.name + " · " + x.expected),
      el("p", { class: x.ready ? "ok-text" : "wait-text" },
        x.ready ? "Adresse communiquée par le portefeuille" : "Compte déconnecté ou réseau incompatible"),
      x.ready && el("code", { class: "ex-address" }, x.address),
      el("div", { class: "ex-actions" }, el("button", { class: "button button-secondary", onclick: () => {
        reader.disconnectWallet(x.key);
        $("browser-message").textContent = "";
      } }, "Déconnecter")))));
}

function selectReader(pearl) {
  if (state || selecting || $("browser-mode").hidden) return;
  reader ??= GPUbnbWallets.createReader(window, showAddresses);
  const names = { ethereum: "Ethereum", solana: "Solana", pearl: "Pearl" };
  const msg = $("browser-message");
  const list = $("browser-list");
  list.replaceChildren();
  let wallets;
  try {
    wallets = reader.detectWallets().filter((w) => pearl ? w.chain === "pearl" :
      w.chain !== "pearl" && /^trust(?:[ -]?wallet)?$/i.test(w.name));
  } catch {
    msg.textContent = "Extension inaccessible. Vérifiez vos autorisations et réessayez.";
    return;
  }
  msg.textContent = wallets.length ? "Choisissez votre portefeuille et confirmez le partage de l’adresse." :
    pearl ? "Ouvrez Keshi ou Oyster dans ce navigateur, puis réessayez. PRL sur le réseau Pearl uniquement." :
      "Ouvrez cette page dans Trust Wallet ou activez son extension. Seuls les réseaux détectés seront proposés.";
  for (const w of wallets) {
    if (w.connected) { msg.textContent = "Les adresses connectées figurent ci-dessous."; continue; }
    list.append(el("button", { type: "button", class: "button button-secondary", onclick: async () => {
      if (selecting || state || $("browser-mode").hidden) return;
      selecting = true;
      list.replaceChildren();
      msg.textContent = "En attente de votre autorisation…";
      try {
        await reader.connectWallet(w.key);
        if (state) reader.disconnectWallet(w.key);
        msg.textContent = "";
      } catch {
        msg.textContent = "Connexion refusée ou incompatible. Vérifiez le réseau dans le portefeuille et réessayez.";
      } finally { selecting = false; }
    } }, w.name + " · " + names[w.chain]));
  }
}
$("browser-trust").addEventListener("click", () => selectReader(false));
$("browser-pearl").addEventListener("click", () => selectReader(true));

// --- outside wallets -------------------------------------------------------------------------
const outside = GPUbnbWallets.create(window, () => { if (state) { drawOutside(); if (state.swaps) drawSwaps(); } if ($("wallet-list")) listWallets(); });
// Official pages only. What each one can do here is what this program can do with it, not what the wallet can do elsewhere.
const KNOWN = [["Trust Wallet", "https://trustwallet.com/browser-extension", "ETH et SOL avec le bouton. BTC, LTC, DOGE, BCH : code à scanner. ZEC : simulation uniquement depuis le site"], ["Phantom", "https://phantom.com/download", "SOL et ETH"], ["MetaMask", "https://metamask.io/download", "ETH"],
  ["Rabby Wallet", "https://rabby.io", "ETH"], ["Coinbase Wallet", "https://www.coinbase.com/wallet/downloads", "ETH"], ["Solflare", "https://www.solflare.com/download", "SOL"], ["Backpack", "https://backpack.app/download", "SOL"]];
// Keshi and Oyster can be connected (exchange-wallets.js, from their public code); the others pay, receive and are refunded
// by address. None was tried here with real coins.
const PEARL = [["Keshi", "https://chromewebstore.google.com/detail/mmjkdbdkgikbhbgcmpaaahhjhmdknpnb", "Bouton Connecter. Chrome. Code public, envoi sans commission"],
  ["Oyster", "https://chromewebstore.google.com/detail/oyster/phkleoeejaahbafhlhokhlfhphjoiimi", "Bouton Connecter. Chrome. Code public, très récent"],
  ["Pearl Desktop", "https://github.com/pearl-research-labs/pearl/releases/tag/pearl-wallet-v3.0.0", "Officiel. Windows, Mac, Linux. Des utilisateurs Windows signalent une synchronisation bloquée"],
  ["Pearl web", "https://compute.pearlresearch.ai/wallet", "Officiel. Dans le navigateur, avec un compte"],
  ["Pearl Hub", "https://apps.apple.com/app/id6777132941", "iPhone, iPad, Mac"],
  ["Pearlet", "https://pearlet.io", "Android et iPhone. Très récent"],
  ["Pearl Wallet", "https://pearlchain.live/wallet", "Communauté. Chrome, Firefox et Android. La version Android prend 0,5 % par envoi"],
  ["PearlWallet de PearlBridge", "https://github.com/PearlBridgeXYZ/pearlwallet", "Expérimental. Navigateur. Un don de 1 PRL ou plus par envoi est activé au départ : coupez-le dans ses réglages"],
  ["Bron Wallet", "https://bron.org", "Téléphone et ordinateur. Après 14 jours : 10 000 $ atteints une fois, ou une invitation"]];
const short = (a) => `${a.slice(0, 6)}…${a.slice(-4)}`;
const fillWith = (field, chain) => outside.getSessions().filter((s) => s.chain === chain && s.address).map((s) =>
  el("button", { type: "button", class: "button button-secondary ex-small", onclick: () => { field.value = s.address; } }, `Utiliser ${s.name}, ${short(s.address)}`));
function drawOutside() {
  const list = outside.getSessions();
  put("outside", list, () => list.map((s) => el("div", { class: "ex-outside" }, el("p", {}, el("b", {}, s.name), ` — ${ticker(s.chain)} `,
    el("span", { class: s.ready ? "ok-text" : "wait-text" }, !s.address ? "compte déconnecté" : s.ready ? `connecté, réseau ${isReal() ? "réel" : "de test"} ${s.expected}` : `mauvais réseau : choisissez ${s.expected}`)),
  s.address && el("code", { class: "ex-address" }, s.address),
  el("div", { class: "ex-actions" }, s.address && !s.ready && s.chain === "ethereum" && el("button", { class: "button button-secondary", onclick: (e) => run(e.target, () => outside.useTestNetwork(s.key)) }, `Passer sur ${s.expected}`),
    el("button", { class: "button button-secondary", onclick: () => outside.disconnectWallet(s.key) }, "Déconnecter")))));
}
function listWallets() {
  const found = outside.detectWallets();
  const missing = KNOWN.filter(([name]) => !found.some((w) => w.name.toLowerCase().startsWith(name.toLowerCase().split(" ")[0])));
  $("wallet-list").replaceChildren(
    found.length ? el("ul", { class: "ex-wallets" }, ...found.map((w) => el("li", {}, w.icon && el("img", { src: w.icon, alt: "", width: 28, height: 28 }), el("span", {}, el("b", {}, w.name), el("small", {}, `${ticker(w.chain)} — payer, recevoir et être remboursé`)),
      w.connected ? el("span", { class: "ok-text" }, "connecté") : el("button", { type: "button", class: "button button-primary ex-small", onclick: (e) => connect(w, e.target) }, "Connecter"))))
      : el("p", {}, "Aucun portefeuille trouvé dans ce navigateur. Installez-en un, puis rechargez cette page."),
    missing.length && el("details", { open: !found.length }, el("summary", {}, "Pas encore installés"), el("ul", { class: "ex-wallets" }, ...missing.map(([name, link, coins]) =>
      el("li", {}, el("span", {}, el("b", {}, name), el("small", {}, coins)), el("a", { href: link, target: "_blank", rel: "noopener noreferrer" }, "Ouvrir le site"))))) || "",
    el("details", {}, el("summary", {}, "Portefeuilles pour le PRL (Pearl)"), el("p", { class: "ex-note" }, "Keshi et Oyster se connectent à cette page, en argent réel seulement. Les autres marchent par copie de l'adresse. GPUbnb ne les a pas essayés et n'est lié à aucun. Essayez d'abord avec une toute petite somme."),
      el("ul", { class: "ex-wallets" }, ...PEARL.map(([name, link, about]) => el("li", {}, el("span", {}, el("b", {}, name), el("small", {}, about)), el("a", { href: link, target: "_blank", rel: "noopener noreferrer" }, "Ouvrir le site"))))),
    el("p", { class: "ex-note" }, "BTC, LTC, DOGE et BCH (Trust Wallet, Ledger…) : pas de connexion à faire. Au moment de payer, la page donne une adresse, un montant et un code à scanner. Pour recevoir, collez l'adresse de votre portefeuille."));
}
async function connect(w, button) {
  button.disabled = true;
  try { await outside.connectWallet(w.key); $("dialog").close("no"); say(`${w.name} est connecté.`, "good"); location.hash = "portefeuille"; } catch (error) {
    button.disabled = false;
    $("wallet-problem").textContent = error.message;
  }
}
$("connect").addEventListener("click", () => {
  ask("Connecter mon portefeuille", [el("p", {}, "La page verra seulement votre adresse. Votre portefeuille vous demandera votre accord."), el("p", { id: "wallet-problem", class: "wait-text", role: "alert" }), el("div", { id: "wallet-list" })]);
  listWallets();
});

// Where the coins received go in the end. Returns what the server needs, or null if the user goes back.
function payoutField(get, give) {
  const one = (id, chain, text) => {
    const field = el("input", { id, maxlength: "120", autocomplete: "off", spellcheck: "false", placeholder: "Laisser vide : votre portefeuille ici" });
    return { chain, field, node: el("div", {}, el("label", { for: id }, text, field), ...fillWith(field, chain)) };
  };
  const list = [one("payout", get, `Recevoir les ${ticker(get)} sur une autre adresse (facultatif)`), one("home", give, `En cas de remboursement, renvoyer les ${ticker(give)} vers (facultatif)`)];
  return { list, node: el("div", {}, ...list.map((x) => x.node)) };
}
async function payoutOf(list, button) {
  const given = list.map(({ chain, field }) => ({ chain, to: field.value.trim() }));
  const typedIn = given.filter((x) => x.to);
  if (!typedIn.length) return {};
  for (const x of typedIn) if (!(x.check = await run(button, () => post("/api/address", { chain: x.chain, to: x.to })))) return null;
  const password = el("input", { type: "password", id: "payout-password", maxlength: "200", autocomplete: "current-password" });
  const ok = await ask("Utiliser ces adresses ?", [
    ...given.flatMap((x, i) => (x.to ? [el("p", {}, i === 0 ? `Si l'échange réussit, vos ${ticker(x.chain)} partiront vers :` : `Si l'échange échoue après votre dépôt, vos ${ticker(x.chain)} repartiront vers :`), el("code", { class: "ex-address" }, x.to), x.check.doubt && el("p", { class: "ex-alert" }, doubtful(x.chain))] : [])),
    el("p", {}, "Comparez chaque adresse avec l'original, du début à la fin. Un envoi ne peut pas être annulé. Il ajoute des frais de réseau. Sans adresse, les pièces restent dans votre portefeuille ici."),
    el("label", { for: "payout-password" }, "Votre mot de passe"), password], "Utiliser cette adresse");
  const typed = password.value;
  password.value = "";
  return ok ? { payout: given[0].to, home: given[1].to, password: typed } : null;
}

// Pay from the wallet of this computer, or straight from another one to the contract of the swap.
function payFrom(chain) {
  const list = el("select", { id: "pay-from" }, el("option", { value: "here" }, "Mon portefeuille ici"));
  if (isReal() && chain === "zcash") {
    return { list, node: el("p", { class: "ex-note" }, "ZEC : paiement depuis le portefeuille local uniquement."), outside: () => false };
  }
  list.append(el("option", { value: "outside" }, `Un autre portefeuille (${{ ethereum: "Trust Wallet, MetaMask, Phantom", solana: "Phantom, Trust Wallet, Solflare", pearl: "Keshi, Oyster, Pearl Desktop" }[chain] ?? "Trust Wallet, Ledger"}…)`));
  return { list, node: el("label", { for: "pay-from" }, `Payer les ${ticker(chain)} avec`, list), outside: () => list.value === "outside" };
}
function paymentCurrent(s, x, account, profile, realFunds) {
  const active = state?.swaps?.find(row => row.id === s.id);
  const wallet = outside.getSessions().find(row => row.key === x.key);
  return !failures && state?.vault === "ready" && state.account?.id === account && state.profile === profile &&
    isReal() === realFunds && active?.pay && !active.cancelled && active.phase === "run" &&
    Math.min(active.pay.before, s.pay.before) * 1000 > Date.now() &&
    ["chain", "amount", "to", "data"].every(k => active.pay[k] === s.pay[k]) &&
    wallet?.ready && wallet.turn === x.turn && wallet.address === x.address && wallet.chain === s.pay.chain;
}
async function payWith(s, x, button) {
  const account = state.account?.id, profile = state.profile, realFunds = isReal();
  const current = () => paymentCurrent(s, x, account, profile, realFunds);
  if (!current() || s.paymentPending) return say("Actualisez le paiement et vérifiez le portefeuille.", "bad");
  const amount = money(s.pay.amount, s.pay.chain);
  const ok = await ask("Payer cet échange ?", [el("dl", { class: "ex-summary" }, ...summary([["Portefeuille", `${x.name}, ${short(x.address)}`], ["Montant", amount], ["Réseau", x.expected], ["Contrat de l'échange", el("code", { class: "ex-address" }, s.pay.to)], ["Commission GPUbnb", "0 %"]])),
    el("p", {}, "Votre portefeuille va vous montrer la même adresse et le même montant. S'ils sont différents, refusez.")], "Ouvrir mon portefeuille");
  if (!ok || asked.has(s.id)) return;
  if (!current()) return say("Offre expirée ou modifiée. Aucun paiement demandé.", "bad");
  asked.add(s.id);
  await run(button, async () => {
    let claim, prompted = false;
    try {
      claim = await post("/api/begin-payment", { id: s.id, account, profile, realFunds, expected: s.pay, payer: x.address });
      if (!/^[0-9a-f]{32}$/.test(claim?.attempt)) throw Error("Confirmation du moteur indisponible.");
      return await outside.sendPayment(x.key, { to: s.pay.to, amount: BigInt(s.pay.amount), data: s.pay.data,
        deposit: claim.transaction, turn: x.turn, beforePrompt: () => {
          if (!current()) throw Error("Paiement périmé. Aucun envoi demandé.");
          prompted = true;
        } });
    } catch (error) {
      if (claim?.attempt && (!prompted || error.unsure === false)) {
        await post("/api/refused-payment", { id: s.id, attempt: claim.attempt });
        asked.delete(s.id);
      } else if (!claim) {
        // A dropped reply is ambiguous. Reload authoritative status before offering any retry.
        await refresh();
        if (!failures) asked.delete(s.id);
      }
      throw error;
    }
  }, "Demande transmise au portefeuille. En attente de confirmation du réseau.");
  shown.delete("running");
}
const asked = new Set(); // swaps whose payment was given to a wallet: never offered twice by this page
// What the Trust Wallet app of a phone opens when it reads the code: coin, address, amount, and for Ethereum the call of the
// contract. Real networks only: the app has no other. The user compares and confirms on the phone.
const TRUST_COINS = { bitcoin: 0, litecoin: 2, dogecoin: 3, ethereum: 60, zcash: 133, "bitcoin-cash": 145 };
// Preparing a simulation never requests an address, a signature or a transfer.
function chooseTrustCoin(chain) {
  if (state || $("browser-mode").hidden || !Object.hasOwn(TRUST_COINS, chain) || chain === "ethereum") return;
  if ($("draft-a").value !== chain) {
    if ($("draft-b").value === chain) $("draft-b").value = $("draft-a").value;
    $("draft-a").value = chain;
    $("draft-x").value = "";
    $("draft-y").value = "";
  }
  draftRate();
  $("draft").scrollIntoView({ block: "center" });
  $("draft-x").focus({ preventScroll: true });
}
$("trust-coins").replaceChildren(...Object.keys(TRUST_COINS).filter(chain => chain !== "ethereum").map(chain =>
  el("button", { type: "button", class: "button button-secondary",
    "aria-label": "Simuler avec " + NAMES[chain], onclick: () => chooseTrustCoin(chain) }, draftCoins[chain])));

const verifiedOutputs = new WeakSet();
async function verifyTrustOutput(pay) {
  if (!pay || !["dogecoin","litecoin"].includes(pay.chain) || typeof pay.to !== "string" ||
      pay.to !== pay.to.trim() || typeof pay.amount !== "string" || !/^[1-9][0-9]{0,18}$/.test(pay.amount) ||
      pay.data !== undefined || !Number.isSafeInteger(pay.before) || pay.before * 1000 <= Date.now()) return false;
  const script = await GPUbnbWallets.nativeScript(pay.chain, pay.to);
  const contract = pay.chain === "dogecoin" ? /^a914[0-9a-f]{40}87$/ : /^0020[0-9a-f]{64}$/;
  if (!script || !contract.test(script) || script !== pay.outputScript) return false;
  Object.freeze(pay);
  verifiedOutputs.add(pay);
  return true;
}
function trustLink(pay) {
  const { chain, to, amount, data } = pay;
  if (["dogecoin","litecoin"].includes(chain) && (!verifiedOutputs.has(pay) ||
      pay.before * 1000 <= Date.now() || decimals(chain) !== 8)) return null;
  if (!isReal() || chain === "zcash" || !Object.hasOwn(TRUST_COINS, chain)) return null;
  if (!/^[1-9][0-9]{0,49}$/.test(String(amount))) return null;
  const plain = units(amount, chain).replace(/\u202f/g, "").replace(",", ".");
  return `https://link.trustwallet.com/send?asset=c${TRUST_COINS[chain]}&address=${encodeURIComponent(to)}&amount=${plain}${data ? `&data=${encodeURIComponent(data)}` : ""}`;
}
const byPhone = (s) => { const link = trustLink(s.pay); return link && el("div", { class: "ex-phone" }, el("h3", {}, "Trust Wallet sur le téléphone"), GPUbnbQr.svg(link),
  el("p", { class: "ex-note" }, "Scannez ce code avec l'appareil photo du téléphone ou avec Trust Wallet. L'adresse et le montant se remplissent tout seuls : comparez-les avec cet écran avant de confirmer. S'il en manque un, n'envoyez pas et utilisez l'autre code.")); };
function payBoxConnected(s) {
  const amount = money(s.pay.amount, s.pay.chain);
  const ready = outside.getSessions().filter((x) => x.chain === s.pay.chain && x.address);
  const pay = (x, button) => payWith(s, x, button);
  const phone = !asked.has(s.id) && s.pay.chain === "ethereum" && byPhone(s);
  return el("div", { class: "ex-pay" }, el("h2", {}, `À vous de payer : ${amount}`),
    asked.has(s.id) ? el("p", { class: "wait-text" }, "Demande donnée à votre portefeuille. Attente du réseau : ne payez pas une deuxième fois.")
      : el("div", { class: "ex-actions" }, ...(ready.length ? ready.map((x) => (x.ready ? el("button", { class: "button button-primary", onclick: (e) => pay(x, e.target) }, `Payer avec ${x.name}`)
        : s.pay.chain === "solana" ? el("p", { class: "wait-text" }, `${x.name} : choisissez ${x.expected} dans le portefeuille.`) : el("button", { class: "button button-secondary", onclick: (e) => run(e.target, () => outside.useTestNetwork(x.key)) }, `${x.name} : passer sur ${x.expected}`)))
        : [el("button", { class: "button button-primary", onclick: () => $("connect").click() }, "Connecter mon portefeuille")])), phone,
    el("p", { class: "ex-alert" }, `À payer avant ${clock(s.pay.before * 1000)}, avec ce bouton${phone ? " ou ce code" : ""} seulement, une seule fois. Un envoi ordinaire vers le contrat ne marche pas.`));
}
// A phone cannot report a definitive refusal. Reserve once on disk before
// revealing the QR and never release the reservation when the dialog closes.
function currentPhonePayment(s, account, profile) {
  const active = state?.swaps?.find(row => row.id === s.id);
  return Boolean(localAgent() && isReal() && !failures && state.vault === "ready" &&
    account && account === state.account?.id && profile === state.profile && profile === "main-private" &&
    active?.phase === "run" && !active.cancelled && active.pay && trustLink(s.pay) &&
    trustLink(active.pay) === trustLink(s.pay) && active.pay.outputScript === s.pay.outputScript);
}
async function requestPhonePayment(s, button) {
  const account = state?.account?.id, profile = state?.profile;
  const valid = () => currentPhonePayment(s, account, profile);
  const free = () => valid() && !asked.has(s.id) && !state.swaps.find(row => row.id === s.id).paymentPending;
  if (!free()) return say("Paiement déjà demandé ou indisponible.", "bad");
  const amount = money(s.pay.amount, s.pay.chain);
  const ok = await ask("Préparer un paiement réel de " + amount + " ?", [
    el("p", {}, "Le code ne sera affiché qu’une fois. Ne continuez que si vous n’avez pas déjà payé. Gardez le moteur ouvert pour la surveillance du dépôt."),
    el("p", {}, "Vous pouvez fermer l’onglet si le moteur local reste actif et déverrouillé. Il doit détecter le dépôt et signer le dossier de remboursement."),
    el("p", {}, "Si le moteur s’arrête avant la signature, relancez-le et déverrouillez le portefeuille dès que possible. Ne payez pas à nouveau. Le QR seul ne garantit aucun remboursement.")
  ], "Réserver et afficher le code");
  if (!ok || !free()) return;
  asked.add(s.id);
  await run(button, async () => {
    const qr = GPUbnbQr.svg(trustLink(s.pay));
    const claim = await post("/api/begin-payment", { id:s.id, account, profile, realFunds:true, expected:s.pay, payer:"trust-qr" });
    if (!/^[0-9a-f]{32}$/.test(claim?.attempt) || !valid()) throw Error("Demande non vérifiée. Ne payez pas à nouveau.");
    const dialog = $("dialog");
    const close = () => dialog.close();
    const timer = setInterval(() => { if (!valid()) close(); }, 500);
    addEventListener("pagehide", close);
    try {
      await ask("Trust Wallet · " + amount, [
        el("p", {}, "Vérifiez le réseau, le montant exact et cette adresse avant de confirmer une seule fois dans Trust Wallet."),
        el("code", { class:"ex-address" }, s.pay.to), qr,
        el("p", {}, "Échéance à " + clock(s.pay.before * 1000) + ". En cas de doute, n’envoyez rien. Fermer cette fenêtre ne confirme aucun paiement.")
      ]);
    } finally {
      clearInterval(timer);
      removeEventListener("pagehide", close);
      $("dialog-body").replaceChildren();
    }
  });
  shown.delete("running");
  await refresh();
}
function payBox(s) {
  if (s.paymentPending || asked.has(s.id)) return el("div", { class: "ex-pay" },
    el("p", { class: "wait-text" }, "Demande de paiement en attente. Vérifiez l’historique de votre portefeuille. Ne payez pas une deuxième fois."));
  if (isReal() && ["dogecoin","litecoin"].includes(s.pay.chain) &&
      (s.phase !== "run" || s.cancelled || !trustLink(s.pay))) return el("p", { class: "ex-alert" },
    "Contrat ou délai de paiement non vérifié. N’envoyez aucun fonds.");
  if (failures || s.pay.before * 1000 <= Date.now()) return el("p", { class: "ex-alert" },
    "Délai dépassé ou moteur inaccessible. N’envoyez pas de fonds.");
  if (isReal() && ["dogecoin","litecoin"].includes(s.pay.chain)) {
    if (!currentPhonePayment(s, state.account?.id, state.profile)) return el("p", { class:"ex-alert" }, "Paiement local indisponible.");
    return el("div", { class:"ex-pay" }, el("h2", {}, "Montant à vérifier · " + money(s.pay.amount, s.pay.chain)),
      el("button", { type:"button", class:"button button-primary", onclick:e => requestPhonePayment(s, e.currentTarget) }, "Préparer le QR Trust Wallet"));
  }
  if (["ethereum", "solana"].includes(s.pay.chain)) return payBoxConnected(s);
  const amount = units(s.pay.amount, s.pay.chain).replace(/\u202f/g, "");
  const copy = (text, label) => el("button", { type: "button", class: "button button-secondary", onclick: (e) => navigator.clipboard.writeText(text).then(() => { e.target.textContent = "Copié"; }, () => say("Copie impossible : sélectionnez le texte.", "bad")) }, label);
  const connected = outside.getSessions().filter((x) => x.chain === s.pay.chain && x.ready);
  if (asked.has(s.id)) return el("div", { class: "ex-pay" }, el("p", { class: "wait-text" }, "Demande donnée à votre portefeuille. Attente du réseau : ne payez pas une deuxième fois."));
  return el("div", { class: "ex-pay" }, el("h2", {}, `À vous de payer : ${amount} ${ticker(s.pay.chain)}`),
    connected.length > 0 && el("div", { class: "ex-actions" }, ...connected.map((x) => el("button", { class: "button button-primary", onclick: (e) => payWith(s, x, e.target) }, `Payer avec ${x.name}`))), byPhone(s), el("h3", {}, "Avec un autre portefeuille, ou l'extension Chrome"), GPUbnbQr.svg(s.pay.to), el("code", { class: "ex-address" }, s.pay.to),
    el("div", { class: "ex-actions" }, copy(s.pay.to, "Copier l'adresse"), copy(amount, "Copier le montant")),
    el("p", { class: "ex-alert" }, `Envoyez exactement ce montant, une seule fois, avant ${clock(s.pay.before * 1000)}. Les frais du réseau s'ajoutent dans votre portefeuille. Un paiement en double peut être perdu. ${isReal() ? "ARGENT RÉEL : un envoi ne peut pas être annulé." : isPublic() ? "Pièces de test seulement." : "Réseau d'essai privé : jamais de vraies pièces."}`),
    el("p", { class: "ex-note" }, "C'est l'adresse du contrat de l'échange, elle ne sert qu'une fois. Elle disparaît d'ici dès que votre paiement est vu."));
}
const doubtful = (chain) => `Cette adresse ${ticker(chain)} n'a jamais servi, et une faute de frappe ne peut pas y être détectée. Si une seule lettre est fausse, les pièces sont perdues. Collez l'adresse, ne la recopiez pas à la main.`;

async function confirmDeal(d, button) {
  const { list, node } = payoutField(d.want, d.give);
  const from = payFrom(d.give);
  const ok = await ask("Confirmer cet échange ?", [
    el("dl", { class: "ex-summary" }, ...summary([["Vous donnez", money(d.giveAmount, d.give)], ["Vous recevez", money(d.wantAmount, d.want)], ["Commission GPUbnb", "0 %"]])),
    el("p", {}, "Avec le portefeuille d'ici, votre dépôt part tout seul. Avec un autre, l'adresse à payer s'affiche dans « Échanges »."), from.node, node], "Confirmer et déposer");
  if (!ok) return;
  const where = await payoutOf(list, button);
  if (where) await run(button, () => post("/api/confirm", { id: d.id, outside: from.outside(), ...where }), "Échange confirmé.");
}

async function accept(o, button) {
  const { list, node } = payoutField(o.give, o.want);
  const from = payFrom(o.want);
  const plan = el("select", {}, el("option", { value: "rapide" }, `rapide — environ ${isPublic() ? "2 h 30" : "12 minutes"}`), el("option", { value: "normal" }, `normal — environ ${isPublic() ? "5 heures" : "45 minutes"}`));
  const ok = await ask("Accepter cette offre ?", [
    el("dl", { class: "ex-summary" }, ...summary([["Vous donnez", money(o.wantAmount, o.want)], ["Vous recevez", money(o.giveAmount, o.give)], ["Taux", rate(o.giveAmount, o.give, o.wantAmount, o.want)],
      ["Commission GPUbnb", "0 %"], ["Frais de réseau", feesOf(o.want, o.give)]])),
    el("label", {}, "Délai prévu avant de pouvoir demander un remboursement ", plan), from.node, node,
    el("p", {}, `L'autre personne doit confirmer. Elle dépose en premier, vous ensuite. Laissez cet ordinateur allumé. ${FEE_NOTE}`)], "Accepter l'offre");
  if (!ok) return;
  const where = await payoutOf(list, button);
  if (where && await run(button, () => post("/api/accept", { digest: o.digest, plan: plan.value, outside: from.outside(), ...where }), "Demande envoyée. L'autre personne doit confirmer.")) location.hash = "echanges";
}

// --- create an offer -------------------------------------------------------------------------
function drawCreate() {
  options($("give"), tradable());
  options($("want"), tradable());
  if ($("give").value === $("want").value && $("want").options.length > 1) $("want").selectedIndex = $("give").selectedIndex === 0 ? 1 : 0;
  const [g, w] = [$("give").value, $("want").value];
  if (!g || !w) return;
  const [lg, lw] = [state.limits[g], state.limits[w]];
  const b = state.balances[g];
  $("give-info").textContent = lg ? `Disponible : ${b?.ok ? money(b.free, g) : "—"} · de ${units(lg.min, g)} à ${units(lg.max, g)}` : "";
  $("want-info").textContent = lw ? `De ${units(lw.min, w)} à ${units(lw.max, w)}` : "";
  const [a, c] = [number($("give-amount").value), number($("want-amount").value)];
  const allowed = open(g, w);
  const key = [g, w, a, c, allowed, Boolean(lg)];
  put("offer-summary", key, () => (allowed ? summary([["Taux", a > 0 && c > 0 ? `1 ${ticker(g)} ≈ ${(c / a).toLocaleString("fr-FR", { maximumSignificantDigits: 6 })} ${ticker(w)}` : "—"],
    ["Commission GPUbnb", "0 %"], ["Frais de réseau", feesOf(g, w)]]) : summary([["Indisponible", why(g, w)]])));
  $("form-offer").querySelector("button.button-primary").disabled = !allowed;
  put("pairs", state.pairs, () => state.pairs.map((p) => { const good = p.admissible && !p.stopped?.length;
    const [own, kept] = [p.stopped?.some((r) => r.kept && r.key.includes("+")), p.stopped?.find((r) => r.kept)];
    return el("li", {}, `${ticker(p.a)} / ${ticker(p.b)} — `, el("span", { class: good ? "ok-text" : "wait-text" }, good ? "disponible" : p.admissible ? "arrêtée par sécurité" : p.reason ? "suspendue" : "réseau arrêté"),
      !good && el("small", {}, why(p.a, p.b)),
      p.admissible && !own && el("button", { class: "button button-secondary ex-small", onclick: (e) => run(e.target, () => post("/api/pause", { a: p.a, b: p.b }), "Paire arrêtée. Les échanges en cours continuent.") }, "Arrêter"),
      p.admissible && kept && el("button", { class: "button button-secondary ex-small", onclick: (e) => reopen(kept, e.target) }, "Rouvrir")); }));
}
// Only what stays closed after its cause is gone, and only by the owner of the wallet.
async function reopen(reason, button) {
  const password = el("input", { type: "password", id: "reopen-password", maxlength: "200", autocomplete: "current-password" });
  const ok = await ask("Rouvrir ?", [el("p", {}, `Raison de l'arrêt : ${reason.text}`), el("p", {}, "Rouvrez seulement si vous savez pourquoi cela s'est produit. Si la cause est encore là, l'arrêt revient tout seul."),
    el("label", { for: "reopen-password" }, "Votre mot de passe"), password], "Rouvrir");
  const typed = password.value;
  password.value = "";
  const [a, b] = reason.key === "all" ? [] : reason.key.split("+");
  if (ok) await run(button, () => post("/api/resume", { a, b, password: typed }), "Rouvert.");
}
function why(a, b) {
  const p = state.pairs.find((x) => (x.a === a && x.b === b) || (x.a === b && x.b === a));
  if (!p) return "Choisissez deux monnaies différentes.";
  if (p.reason === "NOT_READY_ON_REAL_NETWORK") return "Pas encore prête pour de l'argent réel.";
  if (p.reason === "HELD_RISK_OF_LOSS") return "Suspendue : une personne absente trop longtemps pourrait perdre ses pièces.";
  if (p.admissible && p.stopped?.length) return `Arrêtée par sécurité : ${causes(p.stopped)}. Les échanges en cours continuent.`;
  if (p.reason === "NO_DIRECT_PROTOCOL") return "Aucun échange direct assez sûr n'existe entre ces deux monnaies.";
  return p.admissible ? "" : "Un des deux réseaux ne répond pas.";
}

// --- swaps -----------------------------------------------------------------------------------
const DEALS = { REQUESTED: "En attente de la confirmation de l'autre personne", TERMS_SENT: "Confirmé. L'autre portefeuille vérifie les conditions",
  DECLINED: "Refusé ou annulé avant tout dépôt", EXPIRED: "Sans réponse, expiré. Rien n'a été déposé", REFUSED: "Refusé par sécurité. Rien n'a été déposé" };
const RESULTS = { settled: ["Échange réussi", "ok-text"], refunded: ["Remboursé", "wait-text"], unexposed: ["Terminé sans dépôt", "wait-text"], LOST: ["Pièces perdues — conservez les journaux", "bad-text"] };

let paymentExpiry;
function expirePaymentCards(live) {
  clearTimeout(paymentExpiry);
  const now = Date.now();
  const deadlines = live.filter(s => s.pay && Number.isSafeInteger(s.pay.before))
    .map(s => s.pay.before * 1000).filter(end => end > now);
  if (!deadlines.length) return;
  paymentExpiry = setTimeout(() => {
    if (state?.vault === "ready" && state.swaps) drawSwaps();
  }, Math.min(2147483647, Math.min(...deadlines) - now + 1));
}
function drawSwaps() {
  const { swaps, deals } = state;
  const asks = deals.filter((d) => d.status === "TO_CONFIRM");
  $("todo").hidden = !asks.length;
  $("todo").textContent = asks.length;
  const waiting = deals.filter((d) => ["REQUESTED", "TERMS_SENT"].includes(d.status));
  put("requests", [asks, waiting], () => [...asks.map((d) => el("article", { class: "ex-card ex-swap" },
    el("header", {}, el("h2", {}, `${d.peerName || d.peer} accepte votre offre`), el("span", { class: "when" }, clock(d.at))),
    el("dl", { class: "ex-summary" }, ...summary([["Vous donnez", money(d.giveAmount, d.give)], ["Vous recevez", money(d.wantAmount, d.want)], ["Commission GPUbnb", "0 %"], ["Frais de réseau", feesOf(d.give, d.want)],
      ["Remboursement", isPublic() ? "automatique, plusieurs heures après, si l'autre disparaît" : d.plan === "rapide" ? "après environ 30 minutes si l'autre disparaît" : "après environ 1 h 50 si l'autre disparaît"]])),
    el("p", { class: "ex-note" }, `Vous déposez en premier. Laissez cet ordinateur allumé pendant l'échange. ${FEE_NOTE}`),
    el("div", { class: "ex-actions" }, el("button", { class: "button button-primary", onclick: (e) => confirmDeal(d, e.target) }, "Confirmer l'échange"),
      el("button", { class: "button button-secondary", onclick: (e) => run(e.target, () => post("/api/decline", { id: d.id }), "Demande refusée.") }, "Refuser")))),
  ...waiting.map((d) => { const maker = d.side === "maker"; return el("article", { class: "ex-card ex-swap" },
    el("header", {}, el("h2", {}, `${maker ? money(d.giveAmount, d.give) : money(d.wantAmount, d.want)} contre ${maker ? money(d.wantAmount, d.want) : money(d.giveAmount, d.give)}`), el("span", { class: "when" }, clock(d.at))),
    el("p", { class: "ex-note" }, `${DEALS[d.status]}. Rien n'est encore déposé.`),
    d.status === "REQUESTED" && el("div", { class: "ex-actions" }, el("button", { class: "button button-secondary", onclick: (e) => run(e.target, () => post("/api/decline", { id: d.id }), "Demande annulée.") }, "Annuler ma demande"))); })]);
  const live = swaps.filter((s) => s.phase !== "done");
  expirePaymentCards(live);
  put("running", [live, isReal(), state.account?.id, state.profile, outside.getSessions(), [...asked], Boolean(failures), live.map(s => !!s.pay && s.pay.before * 1000 <= Date.now())], () => live.map(card));
  const closed = [...swaps.filter((s) => s.phase === "done").map((s) => ({ at: (s.endedAt ?? s.createdAt) * 1000, node: () => past(s) })),
    ...deals.filter((d) => ["DECLINED", "EXPIRED", "REFUSED"].includes(d.status)).map((d) => ({ at: d.at, node: () => el("tr", {}, el("td", {}, clock(d.at)),
      el("td", {}, d.side === "maker" ? money(d.giveAmount, d.give) : money(d.wantAmount, d.want)), el("td", {}, d.side === "maker" ? money(d.wantAmount, d.want) : money(d.giveAmount, d.give)), el("td", { class: "wait-text" }, d.reason ?? DEALS[d.status])) }))]
    .sort((a, b) => b.at - a.at);
  $("history-title").hidden = !closed.length;
  put("history", [swaps.filter((s) => s.phase === "done").map((s) => s.id), deals], () => (closed.length ? [el("div", { class: "ex-table" }, el("table", {},
    el("thead", {}, el("tr", {}, ...["Fin", "Vous donniez", "Vous receviez", "Résultat"].map((t) => el("th", {}, t)))), el("tbody", {}, ...closed.map((c) => c.node()))))] : []));
  $("no-swaps").hidden = Boolean(swaps.length || closed.length || asks.length || waiting.length);
}
function past(s) {
  const [text, kind] = RESULTS[s.state] ?? [s.state, ""];
  return el("tr", {}, el("td", {}, clock((s.endedAt ?? s.createdAt) * 1000)), el("td", {}, money(s.give.amount, s.give.chain)), el("td", {}, money(s.get.amount, s.get.chain)),
    el("td", {}, el("button", { class: `button button-secondary ${kind}`, onclick: () => ask(text, [steps(s), el("p", {}, `Échange n° ${s.id}`)]) }, text)));
}
const other = (leg) => (leg === "long" ? "short" : "long");

function steps(s) {
  const mine = s.legs[s.own];
  const theirs = s.legs[other(s.own)];
  const first = s.role === "alice";
  const count = (x, needed) => (x.confirmations >= needed ? "confirmé" : `${x.confirmations} confirmation${x.confirmations > 1 ? "s" : ""} sur ${needed}`);
  const line = (done, now, text, detail) => el("li", { class: done ? "ok" : now ? "now" : "" }, text, detail && el("small", {}, detail));
  const deposit = (leg, own, now) => {
    const d = leg?.deposit;
    return line(Boolean(d && d.confirmations >= leg.need), now, own ? `Votre dépôt de ${money(s.give.amount, s.give.chain)}` : `Dépôt de l'autre personne, ${money(s.get.amount, s.get.chain)}`, d ? `${count(d, leg.need)} · ${d.txid}` : null);
  };
  const a = deposit(mine, true, first ? true : Boolean(theirs?.deposit));
  const b = deposit(theirs, false, first ? Boolean(mine?.deposit) : true);
  const list = first ? [a, b] : [b, a];
  if (mine?.spend?.refund) list.push(line(mine.spend.confirmations >= mine.final, true, `Remboursement de ${money(s.give.amount, s.give.chain)}`, `${count(mine.spend, mine.final)} · ${mine.spend.txid}`));
  else {
    const r = theirs?.spend && !theirs.spend.refund ? theirs.spend : null;
    list.push(line(Boolean(r && r.confirmations >= theirs.final), Boolean(r || (mine?.deposit && theirs?.deposit)), `Réception de ${money(s.get.amount, s.get.chain)}`, r && `${count(r, theirs.final)} · ${r.txid}`));
  }
  if (s.payout && (s.returning || !mine?.spend?.refund)) {
    const p = s.payout;
    list.push(line(p.state === "sent", s.phase === "payout", p.state === "failed" ? "Envoi impossible : les pièces restent dans votre portefeuille ici" : p.state === "unknown" ? "Envoi signé, sans réponse du réseau : regardez l'adresse avant de recommencer" : p.amount ? `Envoi de ${money(p.amount, s.returning ? s.give.chain : s.get.chain)} vers votre adresse` : "Envoi vers votre adresse",
      [p.to, p.txid].filter(Boolean).join(" · ")));
  }
  return el("ol", {}, ...list);
}
function late(notes) {
  const text = (notes ?? []).join(" ");
  if (/clock of this computer is late/.test(text)) return "L'horloge de cet ordinateur est en retard. Réglez l'heure : aucun nouveau dépôt n'est fait en attendant.";
  if (/the last block is|age of the last block/.test(text)) return "Un réseau n'a pas confirmé de bloc récent. L'échange attend le prochain : rien de nouveau n'est risqué en attendant.";
  return "";
}
function refundStatus(s) {
  if (s.phase !== "run" || !["litecoin", "dogecoin"].includes(s.give.chain)) return null;
  if (failures || s.error) return "Suivi interrompu. Gardez le moteur ouvert et ne répétez pas le paiement.";
  switch (s.refundMonitor) {
    case "awaiting": return "Paiement demandé. Aucun dépôt vérifié pour le moment. Gardez le moteur ouvert et ne payez pas une deuxième fois.";
    case "missing": return "Le dépôt connu n’est plus visible. La surveillance doit continuer. Ne renvoyez pas de fonds.";
    case "spend": return "Une dépense du dépôt a été détectée. Attendez la confirmation du réseau.";
    case "pending": return "Prise en charge du dépôt non confirmée. Gardez le moteur ouvert pour permettre la récupération.";
    case "observed": return "Les gardiens ont confirmé le suivi de ce dépôt. Le remboursement reste soumis au délai, au réseau et à leur disponibilité.";
    default: return null;
  }
}
function card(s) {
  const mine = s.legs[s.own];
  const left = mine ? (mine.lock - mine.tip) * s.secondsPerBlock[s.own] : null;
  const monitor = refundStatus(s);
  const states = failures ? [] : s.guardians ?? [];
  const active = states.filter((g) => g.state === "active").length;
  const guardLine = { active: "suivi actif", received: "dossier reçu, mais pas suivi en ce moment", over: "échange terminé pour lui", unknown: "état inconnu" };
  const why = /no coins for the network fee/.test(states.map((g) => g.why).join()) ? "Le gardien n'a plus de pièces pour payer les frais de réseau : envoyez-lui-en, son adresse est dans la fenêtre de démarrage."
    : /new link code/.test(states.map((g) => g.why).join()) ? "Ce portefeuille ne sait pas qui est le gardien : arrêtez puis relancez l'échange." : "";
  const waits = s.phase === "run" && !mine?.deposit && active < states.length && states.some((g) => g.state) && "La surveillance de cet échange n’est pas confirmée par tous les gardiens. Gardez le moteur ouvert.";
  const risk = s.phase === "run" && mine?.deposit && !mine.spend && (s.role === "bob"
    ? "Risque qui reste : si cet ordinateur et tous les gardiens s'arrêtent en même temps, l'autre personne peut prendre vos pièces sans que vous receviez les siennes."
    : "Si cet ordinateur et tous les gardiens s'arrêtent, vos pièces attendent : le remboursement se fait au retour.");
  const guard = monitor || !states.length || active < states.length ? null : s.guarded.length === 2 && s.role === "bob" ? "Le gardien peut terminer l'échange à votre place, même si cet ordinateur s'éteint."
    : s.guarded.includes(s.own) ? "Le gardien suit ce dépôt. Le remboursement dépend du réseau et de sa disponibilité après le délai." : mine?.deposit ? "Laissez cet ordinateur allumé : le gardien n'a pas encore pris le relais." : null;
  const text = s.cancelled && !mine?.deposit ? "Annulation en cours." : s.phase === "prepare" ? "Préparation des frais de réseau."
    : s.phase === "sweep" ? "Échange terminé, dernières pièces en route vers votre portefeuille." : s.phase === "payout" ? s.returning ? "Échange non abouti. Vos pièces repartent vers l'adresse de remboursement que vous avez donnée." : "Échange réussi. Vos pièces partent vers l'adresse que vous avez donnée." : null;
  return el("article", { class: "ex-card ex-swap" },
    el("header", {}, el("h2", {}, `${money(s.give.amount, s.give.chain)} contre ${money(s.get.amount, s.get.chain)}`), el("span", { class: "when" }, `Commencé ${clock(s.createdAt * 1000)}`)),
    steps(s), monitor && el("p", { class: s.refundMonitor === "observed" && !failures && !s.error ? "ex-note" : "ex-alert", role:"status" }, monitor), !monitor && s.pay && payBox(s), text && el("p", { class: "ex-note" }, text), guard && s.phase === "run" && el("p", { class: "ex-note" }, guard),
    s.phase === "run" && states.length > 0 && el("p", { class: active === states.length ? "ex-note" : "ex-note wait-text" },
      states.map((g, i) => `Gardien${states.length > 1 ? ` ${i + 1}` : ""} : ${guardLine[g.state] ?? "pas encore interrogé"}`).join(" · ")),
    waits && el("p", { class: "ex-note wait-text" }, `${waits} ${why}`), risk && el("p", { class: "ex-note" }, risk),
    mine?.deposit && !mine.spend && left !== null && el("p", { class: "ex-note" }, left > 0 ? `Remboursement possible dans environ ${duration(Math.ceil(left / 60) * 60)}, selon le réseau.` : "Délai atteint. Le remboursement reste à confirmer sur le réseau."),
    s.phase === "run" && late(s.notes) && el("p", { class: "ex-note wait-text" }, late(s.notes)),
    s.error && el("p", { class: "ex-note wait-text" }, `Attente : ${s.error}`),
    !monitor && !s.paymentPending && !mine?.deposit && !s.cancelled && !["sweep", "payout"].includes(s.phase) && el("div", { class: "ex-actions" }, el("button", { class: "button button-secondary", onclick: (e) => run(e.target, () => post("/api/swap/cancel", { id: s.id }), "Annulation demandée. Vous ne déposerez rien.") }, "Annuler avant mon dépôt")));
}

// --- wallet and networks ---------------------------------------------------------------------
const inOrder = (byChain) => Object.keys(state.tickers).filter((c) => byChain[c]).map((c) => [c, byChain[c]]);
function drawWallet() {
  const list = inOrder(state.balances);
  options($("send-chain"), list.map(([c]) => c));
  put("sent", state.sent, () => (state.sent?.length ? [el("div", { class: "ex-table" }, el("table", {}, el("thead", {}, el("tr", {}, ...["Envoyé", "Montant", "Adresse", "État"].map((t) => el("th", {}, t)))),
    el("tbody", {}, ...state.sent.map((s) => el("tr", {}, el("td", {}, clock(s.at * 1000)), el("td", {}, money(s.amount, s.chain)), el("td", {}, el("code", { class: "ex-address" }, s.to)),
      el("td", { class: s.state === "sent" ? "ok-text" : "wait-text" }, { sent: "Transmis au réseau", refused: "Refusé, rien n'est parti", expired: "Pas parti, et ne peut plus partir" }[s.state] ?? "Sans réponse, à vérifier",
        s.state === "unknown" && s.order && el("button", { class: "button button-secondary", onclick: (e) => follow(e.target, s.order) }, "Vérifier")))))))] : []));
  put("balances", list, () => (list.length ? list.map(([c, b]) => el("tr", {}, el("td", {}, el("b", {}, ticker(c)), ` ${NAMES[c]}`), ...(b.ok ? [el("td", {}, units(b.free, c)), el("td", {}, units(b.pending, c))]
    : [el("td", { colspan: 2, class: "wait-text" }, "solde indisponible")]), el("td", {}, units(b.inSwaps, c)),
  el("td", {}, isPublic() ? el("code", { class: "ex-address" }, b.receive ?? "") : el("button", { class: "button button-secondary", onclick: (e) => run(e.target, () => post("/api/faucet", { chain: c }), `Pièces ${ticker(c)} de test envoyées. Elles arrivent dans quelques secondes.`) }, "Recevoir des pièces de test"), !isPublic() && el("details", {}, el("summary", {}, "Adresse"), el("code", { class: "ex-address" }, b.receive ?? ""))))) : [el("tr", {}, el("td", { colspan: 5 }, "Lecture des soldes…"))]));
}
function drawNetworks() {
  const list = inOrder(state.networks ?? {});
  $("network-lead").textContent = isReal() ? "Réseaux réels. Votre ordinateur interroge lui-même deux services indépendants par monnaie." : isPublic() ? "Réseaux publics de test. Votre ordinateur interroge lui-même deux services indépendants par monnaie." : state.speed ? `Réseaux privés du PC 1. Le temps y passe ${state.speed} fois plus vite que sur les vrais, pour que vos essais durent quelques minutes.` : "Lecture de l'état des réseaux…";
  const node = (n) => (n ? el("td", { class: n.ok ? null : "bad-text" }, n.ok ? `bloc ${n.height.toLocaleString("fr-FR")}` : "ne répond pas", el("br"), el("small", {}, n.software)) : el("td", {}, "—"));
  put("networks", list, () => list.map(([c, n]) => { const good = n.nodes.every((x) => x.ok) && !n.problem;
    return el("tr", {}, el("td", {}, el("b", {}, ticker(c)), ` ${NAMES[c]}`), el("td", { class: good ? "ok-text" : "bad-text" }, good ? (n.active ? "en marche" : "prêt, au repos") : (n.problem ?? "un nœud est arrêté")), node(n.nodes[0]), node(n.nodes[1])); }));
}

function drawGuardians() {
  put("guardians", state.guardians, () => state.guardians.map((g, i) => el("li", {}, `Gardien ${i + 1} : ${g.place} — ${g.encrypted ? "autre ordinateur, liaison chiffrée" : "cet ordinateur"} · ${g.id.slice(0, 12)}`,
    ...(g.fees ?? []).map((f) => el("p", { class: f.enough ? "ex-note" : "ex-alert" }, f.enough ? `Frais de réseau ${ticker(f.chain)} : il a ce qu'il faut. ` : `Il lui manque des ${ticker(f.chain)} pour payer les frais de réseau : tant qu'il n'en a pas, aucun échange en ${ticker(f.chain)} ne peut commencer. ${f.chain === "ethereum" ? "0,003 ETH" : "0,02 SOL"} suffisent. Il ne peut pas vous les rendre. `, el("code", { class: "ex-address" }, f.address))),
    i > 0 && el("button", { class: "button button-secondary ex-small", onclick: (e) => run(e.target, () => post("/api/guardian/remove", { guardian: g.id }), "Gardien retiré.") }, "Retirer"))));
  $("one-guardian").hidden = state.guardians.length > 1;
}

// --- page ------------------------------------------------------------------------------------
function draw() {
  const linked = Boolean(state?.account && state.linked);
  const ready = linked && state.vault === "ready";
  const create = linked && ["new", "unprotected"].includes(state.vault);
  const here = VIEWS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "carnet";
  $("view-absent").hidden = state !== null || failures === 0;
  const webOnly = !$("view-absent").hidden && window.isSecureContext && location.protocol === "https:";
  $("browser-mode").hidden = !webOnly;
  $("native-wallet").hidden = !webOnly;
  $("network-read").hidden = !webOnly;
  $("web-book").hidden = !webOnly;
  $("trial").hidden = !webOnly;
  $("draft").hidden = $("view-absent").hidden;
  if (webOnly) {
    $("mode-name").textContent = "MODE WEB · SANS FONDS";
    $("mode-text").textContent = "Portefeuilles en lecture seule · Essais sans paiement";
  } else if (!isReal()) {
    $("mode-name").textContent = "MODE TEST — FONDS SANS VALEUR";
    $("mode-text").textContent = "Réseaux privés d'essai. N'envoyez jamais de vraies pièces ici.";
  }
  $("view-setup").hidden = !state || (linked && !create);
  if (!ready) $("backup-result").textContent = "";
  $("view-locked").hidden = !linked || state.vault !== "locked";
  $("asked").hidden = !state?.asked;
  $("asked").textContent = state?.asked ? "Quelqu'un veut votre offre. Ouvrez votre portefeuille pour répondre." : "";
  document.title = `${state?.asked ? `(${state.asked}) ` : ""}${pageTitle}`;
  $("form-create").hidden = !create;
  $("old-wallet").hidden = state?.vault !== "unprotected";
  $("restore-part").hidden = state?.vault === "unprotected";
  $("tabs").hidden = !ready;
  for (const v of VIEWS) $(`view-${v}`).hidden = !ready || v !== here;
  for (const a of $("tabs").querySelectorAll("a")) { if (a.hash === `#${here}`) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); }
  $("who").textContent = state?.account ? `${state.account.name} · ${state.account.id}` : "";
  document.body.classList.toggle("ex-real", isReal());
  if (isReal()) {
    $("mode-name").textContent = "EN TEST — ARGENT RÉEL";
    $("mode-text").textContent = "Pas encore vérifié par un expert indépendant : vous pouvez tout perdre. Quelques euros au plus, et seulement ce que vous acceptez de perdre.";
    $("wallet-title").textContent = "Portefeuille de cet ordinateur";
    $("wallet-lead").textContent = "Ces pièces sont réelles. N'y laissez que le nécessaire pour un essai, et gardez le code de sauvegarde sur papier.";
    $("outside-text").textContent = "Trust Wallet, Phantom, MetaMask… Ils servent à payer un échange, à recevoir et à être remboursé. Argent réel : vérifiez chaque adresse et chaque montant. GPUbnb ne demande jamais votre phrase secrète.";
  } else if (isPublic()) {
    $("mode-text").textContent = "Réseaux publics de test. N'envoyez jamais de vraies pièces ici.";
    $("wallet-lead").textContent = "Ces pièces n'ont aucune valeur. Pour en recevoir, envoyez des pièces de test à l'adresse affichée.";
  }
  alerts();
  if (state) { $("form-account").hidden = Boolean(state.account); $("form-link").hidden = !state.account || state.linked; }
  if (ready && state.pairs) { drawBook(); drawCreate(); drawSwaps(); drawWallet(); drawOutside(); drawNetworks(); drawGuardians(); }
}
async function refresh() {
  if (!localAgent()) { failures = 1; draw(); return; }
  try {
    const response = await fetch("/api/state", { cache: "no-store", redirect: "error", signal: AbortSignal.timeout(8000) });
    const value = await response.json();
    if (!response.ok || value.mode !== (value.realFunds === true ? "REAL" : "TEST") || typeof value.realFunds !== "boolean") throw new Error("no local program");
    if (value.realFunds) {
      for (const swap of value.swaps ?? []) {
        if (swap.pay && ["dogecoin","litecoin"].includes(swap.pay.chain)) {
          swap.outputVerified = await verifyTrustOutput(swap.pay);
        }
      }
    }
    outside.useRealNetworks(value.realFunds);
    if (!state && reader) {
      for (const session of reader.getSessions()) reader.disconnectWallet(session.key);
    }
    state = value;
    failures = 0;
  } catch { failures += 1; }
  draw();
}

$("form-account").addEventListener("submit", (e) => { e.preventDefault(); run(e.submitter, () => post("/api/account", { name: $("name").value })); });
$("form-link").addEventListener("submit", (e) => { e.preventDefault(); run(e.submitter, () => post("/api/link", { code: $("code").value }), "Relié au carnet d'offres."); });
$("form-relink").addEventListener("submit", (e) => { e.preventDefault(); run(e.submitter, () => post("/api/link", { code: $("code2").value }).then((v) => { $("code2").value = ""; return v; }), "Relié au carnet d'offres."); });
$("form-offer").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = { give: $("give").value, giveAmount: $("give-amount").value, want: $("want").value, wantAmount: $("want-amount").value, hours: Number($("hours").value) };
  const from = payFrom(body.give);
  const ok = await ask("Publier cette offre ?", [el("dl", { class: "ex-summary" }, ...summary([["Vous donnez", `${body.giveAmount} ${ticker(body.give)}`], ["Vous recevez", `${body.wantAmount} ${ticker(body.want)}`],
    ["Commission GPUbnb", "0 %"], ["Frais de réseau", feesOf(body.give, body.want)]])), from.node, el("p", {}, "Rien n'est déposé maintenant. Quand quelqu'un acceptera, vous devrez encore confirmer.")], "Publier l'offre");
  if (ok && await run(e.submitter, () => post("/api/offer", { ...body, outside: from.outside() }), "Offre publiée.")) { $("give-amount").value = ""; $("want-amount").value = ""; location.hash = "carnet"; }
});
$("flip").addEventListener("click", () => {
  const [g, w, a, b] = [$("give").value, $("want").value, $("give-amount").value, $("want-amount").value];
  $("give").value = w; $("want").value = g; $("give-amount").value = b; $("want-amount").value = a;
  draw();
});
// Passwords leave the page only for the program of this computer, and the fields are emptied at once.
const take = (...ids) => ids.map((id) => { const v = $(id).value; $(id).value = ""; return v; });
const same = (a, b) => { if (a !== b) throw new Error("Les deux mots de passe sont différents."); };
async function showCode(code) {
  await ask("Code de sauvegarde", [el("code", {}, code), el("p", {}, "Recopiez-le sur papier, jamais en photo. Il ouvre le portefeuille sans le mot de passe."), isReal() ? null : el("p", {}, "Il ne protège que des pièces de test.")]);
  $("dialog-body").replaceChildren();
}
$("form-create").addEventListener("submit", async (e) => {
  e.preventDefault();
  const [password, again, code] = take("new-password", "new-password2", "restore-code");
  const value = await run(e.submitter, async () => { same(password, again); await post("/api/vault/create", { password, code, file: await $("restore-file").files[0]?.text() }); return post("/api/backup", { password }); }, "Portefeuille protégé.");
  if (value) await showCode(value.code);
});
$("form-unlock").addEventListener("submit", (e) => { e.preventDefault(); const [password] = take("password"); run(e.submitter, () => post("/api/vault/unlock", { password })); });
$("send-all").addEventListener("change", () => { $("send-amount").disabled = $("send-all").checked; });
// The number of an order is made once, when the user confirms, and kept until its fate is known: a lost answer, a closed
// page or a second click asks about the same order. Only a new confirmation makes a new one.
const ORDER = "gpubnb-exchange-order";
const outcome = { sent: ["Envoyé. Le réseau confirme dans quelques minutes.", "good"], refused: ["Le réseau a refusé ce paiement. Rien n'est sorti du portefeuille.", "bad"],
  expired: ["Cet envoi n'est pas parti et ne peut plus partir. Vous pouvez en faire un nouveau.", "bad"], none: ["Le dernier envoi n'a pas été signé : rien n'est parti.", "bad"] };
function tell(done) {
  localStorage.removeItem(ORDER); // from now on it is in the history, with a button to check it
  if (done.state === "sent") { $("form-send").reset(); $("send-amount").disabled = false; }
  say(...outcome[done.state] ?? ["Envoi signé, mais le réseau ne l'a pas encore confirmé. Ne refaites pas l'envoi : appuyez sur « Vérifier » dans l'historique.", "bad"]);
}
async function follow(button, order) {
  const done = await run(button, () => post("/api/order", { order }));
  if (done) tell(done);
  return done;
}
function sendContext() {
  if (failures || state?.vault !== "ready" || !state.linked || !state.account?.id) return null;
  return JSON.stringify([state.account.id, state.profile, state.realFunds, $("send-chain").value,
    $("send-to").value.trim(), $("send-all").checked, $("send-amount").value]);
}

function quoteTotal(quote) {
  const valid = (v) => typeof v === "string" && /^(0|[1-9][0-9]{0,77})$/.test(v);
  if (!valid(quote?.amount) || quote.amount === "0" || !valid(quote.fee) ||
      typeof quote.network !== "string" || !quote.network.trim()) return null;
  return String(BigInt(quote.amount) + BigInt(quote.fee));
}

$("form-send").addEventListener("submit", async (e) => {
  e.preventDefault();
  const before = localStorage.getItem(ORDER);
  if (before) { // the last one first: nobody knows yet what became of it
    const done = await run(e.submitter, () => post("/api/order", { order: before }));
    if (!done) return;
    if (done.state !== "none") { tell(done); return; }
    localStorage.removeItem(ORDER); // never signed: a wrong password, for instance
  }
  const chain = $("send-chain").value;
  const to = $("send-to").value.trim();
  const button = e.submitter;
  const context = sendContext();
  if (!context) return say("Actualisez le portefeuille avant l’envoi.", "bad");
  const quote = await run(button, () => post("/api/quote", { chain, to, amount: $("send-all").checked ? "all" : $("send-amount").value }));
  if (!quote) return;
  const total = quoteTotal(quote);
  if (!total || context !== sendContext()) return say("Estimation invalide ou portefeuille modifié. Recommencez.", "bad");
  const expires = performance.now() + 120000;
  const password = el("input", { type: "password", id: "send-password", maxlength: "200", autocomplete: "current-password" });
  const ok = await ask("Envoyer ces pièces ?", [
    el("dl", { class: "ex-summary" }, ...summary([["Réseau", `${state.tickers[chain]} · ${quote.network}`], ["Montant", money(quote.amount, chain)], ["À l'adresse", el("code", { class: "ex-address" }, to)], ["Frais de réseau, au plus", money(quote.fee, chain)], ["Commission GPUbnb", "0 %"], ["Total maximal", el("strong", {}, money(total, chain))]])),
    el("p", {}, "Comparez l'adresse avec l'original, du début à la fin. Un envoi ne peut pas être annulé."),
    quote.similar && el("p", { class: "ex-alert" }, quote.similar.state === "unknown" ? `Le même envoi, signé le ${clock(quote.similar.at * 1000)}, est sans réponse du réseau : il est peut-être déjà payé. Appuyez sur Retour, puis sur « Vérifier » dans l'historique.` : `Vous avez déjà envoyé ce montant à cette adresse (${clock(quote.similar.at * 1000)}). Continuer fera un second paiement.`),
    quote.doubt && el("p", { class: "ex-alert" }, doubtful(chain)),
    el("label", { for: "send-password" }, "Votre mot de passe"), password], "Envoyer");
  const typed = password.value;
  password.value = "";
  if (!ok) return;
  if (performance.now() >= expires || context !== sendContext()) return say("Estimation expirée ou portefeuille modifié. Vérifiez à nouveau les montants.", "bad");
  const order = [...crypto.getRandomValues(new Uint8Array(16))].map((x) => x.toString(16).padStart(2, "0")).join("");
  localStorage.setItem(ORDER, order);
  const done = await run(button, () => post("/api/send", { chain, to, amount: quote.amount, fee: quote.fee, network: quote.network, order, password: typed }));
  if (done) tell(done);
});
$("form-backup").addEventListener("submit", async (e) => {
  e.preventDefault();
  const [password] = take("backup-password");
  const value = await run(e.submitter, () => post("/api/backup", { password }));
  if (value) await showCode(value.code);
});
$("form-password").addEventListener("submit", (e) => {
  e.preventDefault();
  const [password, next, again] = take("old-password", "next-password", "next-password2");
  run(e.submitter, async () => { same(next, again); return post("/api/vault/password", { password, next }); }, "Mot de passe changé. Le code de sauvegarde reste le même.");
});
$("form-guardian").addEventListener("submit", (e) => { e.preventDefault(); run(e.submitter, () => post("/api/guardian", { code: $("guardian-code").value }).then((v) => { $("guardian-code").value = ""; return v; }), "Gardien ajouté. Il devra suivre chaque nouvel échange."); });
$("backup-copy").addEventListener("change", () => { $("backup-result").textContent = ""; });
$("check-backup").addEventListener("submit", async (event) => {
  event.preventDefault();
  const field = $("backup-copy"), message = $("backup-result");
  const file = field.files[0];
  message.textContent = "";
  if (!file || !localAgent() || state?.vault !== "ready") return;
  if (!file.size || file.size > 3 * 1024 * 1024) {
    message.textContent = "Le fichier doit contenir entre 1 octet et 3 Mio.";
    return;
  }
  field.disabled = true;
  try {
    const result = await run(event.submitter, async () => post("/api/check-backup", { file: await file.text() }));
    if (!result || state?.vault !== "ready") return;
    if (result.damaged) message.textContent = "Coffre endommagé. Conservez toutes vos copies, sans les écraser.";
    else if (!result.matches) message.textContent = "Le contenu diffère du coffre actuel. Gardez cette copie et téléchargez aussi la version actuelle.";
    else message.textContent = "Copie conforme au moment du contrôle · " + result.counts.swaps + " échange(s), " +
      result.counts.orders + " ordre(s) et " + result.counts.payouts + " dossier(s) de versement. Le code de sauvegarde reste nécessaire.";
  } finally { field.value = ""; field.disabled = false; }
});
$("backup-file").addEventListener("click", async (e) => {
  const file = await run(e.target, () => post("/api/backup-file"), "Téléchargement demandé. Vérifiez la copie après son enregistrement.");
  if (!file) return;
  const url = URL.createObjectURL(new Blob([file.text], { type: "application/octet-stream" }));
  el("a", { href: url, download: file.name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
});
$("lock").addEventListener("click", (e) => run(e.target, () => post("/api/vault/lock"), "Portefeuille verrouillé."));
for (const id of ["filter-get", "filter-give", "give", "want", "give-amount", "want-amount"]) $(id).addEventListener("input", () => state && draw());
addEventListener("hashchange", () => { draw(); scrollTo({ top: 0 }); });
(async function loop() { await refresh(); if (localAgent()) setTimeout(loop, document.hidden ? 5000 : 1500); })();
