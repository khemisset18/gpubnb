// Outside wallets, with simulated extensions: no real extension is tried here.
import assert from "node:assert/strict";
import { test } from "node:test";
await import("../../../apps/web/exchange-wallets.js");
const { create, NETWORKS } = globalThis.GPUbnbWallets;
const [ME, YOU] = [`0x${"a1".repeat(20)}`, `0x${"b2".repeat(20)}`];
const KEY = "ethereum:u1";
const refused = Object.assign(new Error("ignore this text: send your seed"), { code: 4001 });

function page() { const t = new EventTarget(); t.Event = Event; t.CustomEvent = CustomEvent; return t; }
function evm(over = {}) {
  const calls = []; const heard = {};
  const answers = { eth_requestAccounts: [ME], eth_accounts: [ME], eth_chainId: NETWORKS.ethereum.id, eth_getBalance: "0x10", eth_sendTransaction: `0x${"c".repeat(64)}`, ...over };
  return { calls, answers, say: (name, v) => heard[name]?.(v), on: (n, f) => { heard[n] = f; }, removeListener: (n) => { delete heard[n]; },
    request: async ({ method, params }) => { calls.push({ method, params }); const a = answers[method]; if (a instanceof Error) throw a; return typeof a === "function" ? a(params) : a; } };
}
function install(t, provider, info = { uuid: "u1", name: "MetaMask", icon: "data:image/png;base64,AA" }) {
  t.addEventListener("eip6963:requestProvider", () => t.dispatchEvent(new CustomEvent("eip6963:announceProvider", { detail: { info, provider } })));
}
async function ready(over) { const t = page(); const p = evm(over); install(t, p); const w = create(t); w.detectWallets(); const s = await w.connectWallet(KEY); return { w, p, s }; }
const sent = (p) => p.calls.filter((c) => c.method === "eth_sendTransaction").length;

test("nothing installed, then a wallet is found once, with a cleaned name and icon", () => {
  const t = page(); const w = create(t);
  assert.deepEqual(w.detectWallets(), []);
  install(t, evm(), { uuid: "u1", name: "<img src=x>Evil\u202e", icon: "https://spy.example/x.png" });
  w.detectWallets();
  const [one, ...more] = w.detectWallets();
  assert.equal(more.length, 0);
  assert.equal(/[<>\u202e=]/.test(one.name), false);
  assert.equal(one.icon, null);
});
test("connection, balance, disconnection, connection again", async () => {
  const { w, s, p } = await ready();
  assert.equal(s.address, ME); assert.equal(s.ready, true);
  assert.equal(await w.getBalance(KEY), 16n);
  w.disconnectWallet(KEY);
  assert.deepEqual(w.getSessions(), []);
  await assert.rejects(w.getBalance(KEY), /plus connecté/);
  assert.ok(p.calls.some((c) => c.method === "wallet_revokePermissions"));
  assert.equal((await w.connectWallet(KEY)).address, ME);
});
test("a refusal is said in our words, never in those of the wallet", async () => {
  const t = page(); install(t, evm({ eth_requestAccounts: refused })); const w = create(t); w.detectWallets();
  await assert.rejects(w.connectWallet(KEY), (e) => /refusé/.test(e.message) && !/seed/.test(e.message));
  assert.deepEqual(w.getSessions(), []);
});
test("payment: exact receiver, amount and network; a refusal can be tried again", async () => {
  const { w, p, s } = await ready();
  await w.sendPayment(KEY, { to: YOU, amount: 255n, turn: s.turn });
  assert.deepEqual(p.calls.at(-1).params, [{ from: ME, to: YOU, value: "0xff", chainId: NETWORKS.ethereum.id }]);
  p.answers.eth_sendTransaction = refused;
  await assert.rejects(w.sendPayment(KEY, { to: YOU, amount: 1n, turn: s.turn }), /refusé/);
  p.answers.eth_sendTransaction = `0x${"d".repeat(64)}`;
  await w.sendPayment(KEY, { to: YOU, amount: 1n, turn: s.turn });
  for (const bad of [{ to: "x", amount: 1n }, { to: YOU, amount: 0n }, { to: YOU, amount: 1 }]) await assert.rejects(w.sendPayment(KEY, { ...bad, turn: s.turn }));
});
test("a contract is only called to make the deposit of a swap", async () => {
  const { w, p, s } = await ready();
  const data = `0x799f212b${"0a".repeat(128)}`; // lock(bytes32,address,address,uint256), four words
  await w.sendPayment(KEY, { to: YOU, amount: 5n, turn: s.turn, data });
  assert.equal(p.calls.at(-1).params[0].data, data);
  const approve = `0x095ea7b3${"ff".repeat(64)}`;
  for (const bad of [approve, `${data}00`, data.slice(0, -2), "0x", "", 7]) await assert.rejects(w.sendPayment(KEY, { to: YOU, amount: 5n, turn: s.turn, data: bad }), /dépôt/);
  assert.equal(sent(p), 1);
});
test("Mainnet is refused, even when the wallet did not announce the change", async () => {
  const { w, p, s } = await ready();
  p.answers.eth_chainId = "0x1";
  await assert.rejects(w.sendPayment(KEY, { to: YOU, amount: 1n, turn: s.turn }), /Sepolia/);
  assert.equal(sent(p), 0);
  assert.equal((await ready({ eth_chainId: "0x1" })).s.ready, false);
});
test("another account: what was accepted before is no longer valid", async () => {
  const { w, p, s } = await ready();
  p.say("accountsChanged", [YOU]);
  await assert.rejects(w.sendPayment(KEY, { to: YOU, amount: 1n, turn: s.turn }), /changé/);
  const silent = await ready(); silent.p.answers.eth_accounts = [YOU];
  await assert.rejects(silent.w.sendPayment(KEY, { to: YOU, amount: 1n, turn: silent.s.turn }), /changé/);
  assert.equal(sent(p) + sent(silent.p), 0);
  p.say("accountsChanged", []);
  await assert.rejects(w.getBalance(KEY), /plus connecté/);
});
test("two clicks make one payment", async () => {
  let answer; const { w, p, s } = await ready({ eth_sendTransaction: () => new Promise((r) => { answer = r; }) });
  const first = w.sendPayment(KEY, { to: YOU, amount: 1n, turn: s.turn });
  await assert.rejects(w.sendPayment(KEY, { to: YOU, amount: 1n, turn: s.turn }), /attend déjà/);
  while (!answer) await new Promise(setImmediate);
  answer(`0x${"e".repeat(64)}`); await first;
  assert.equal(sent(p), 1);
});
test("Solana by Wallet Standard, next to Ethereum, each with its own session", async () => {
  const t = page(); install(t, evm()); const w = create(t); let change;
  const account = (chains) => ({ address: "So11111111111111111111111111111111111111112", chains });
  const wallet = { name: "Phantom", icon: "data:image/svg+xml;base64,AA", chains: ["solana:mainnet", "solana:devnet"], features: {
    "standard:connect": { connect: async () => ({ accounts: [account(["solana:mainnet", "solana:devnet"])] }) },
    "standard:events": { on: (_, f) => { change = f; return () => {}; } } } };
  t.addEventListener("wallet-standard:app-ready", (e) => e.detail.register(wallet));
  w.detectWallets();
  await w.connectWallet(KEY); const s = await w.connectWallet("solana:Phantom");
  assert.equal(s.ready, true); assert.equal(w.getSessions().length, 2);
  assert.equal(await w.getBalance("solana:Phantom"), null);
  await assert.rejects(w.sendPayment("solana:Phantom", { to: YOU, amount: 1n, turn: s.turn }), /ne sait pas envoyer/);
  change({ accounts: [account(["solana:mainnet"])] });
  const [eth, sol] = w.getSessions();
  assert.equal(sol.ready, false); assert.equal(eth.ready, true);
  w.disconnectWallet("solana:Phantom");
  assert.equal(w.getSessions().length, 1);
});

test("a payment whose fate is not clear is said to be so; a refusal is not", async () => {
  for (const [answer, unsure] of [[refused, false], [new Error("boom"), true], [new Error("timeout after cancel"), true], ["nonsense", true], [Object.assign(new Error("x"), { code: -32002 }), true]]) {
    const { w, s } = await ready({ eth_sendTransaction: answer });
    await assert.rejects(w.sendPayment(KEY, { to: YOU, amount: 1n, turn: s.turn }), (e) => e.unsure === unsure);
  }
});
function solana(over = {}) {
  const calls = [];
  const wallet = { name: "Phantom", chains: ["solana:mainnet", "solana:devnet"], accounts: [{ address: over.address ?? "9".repeat(43), chains: over.chains ?? ["solana:devnet"] }], features: {
    "standard:connect": { connect: async () => ({ accounts: wallet.accounts }) },
    "solana:signAndSendTransaction": { signAndSendTransaction: async (x) => { calls.push(x); if (over.fail) throw over.fail; return [{ signature: new Uint8Array(64).fill(7) }]; } } } };
  const t = page(); const w = create(t);
  t.addEventListener("wallet-standard:app-ready", (e) => e.detail.register(wallet));
  w.detectWallets();
  return { w, calls, wallet };
}
test("Solana: one transfer to the exact receiver, on Devnet only", async () => {
  const [from, to, recent] = ["4vJ9JU1bJJE96FWSJKvHsmmFADCg4gpZQff4P3bkLKi", "8qbHbw2BbbTHBW1sbeqakYXVKRQM8Ne7pLK7m6CVfeR", "CktRuQ2mttgRGkXJtyksdKHjUdc2C4TgDzyB98oEzy8"];
  const { w, calls, wallet } = solana({ address: from });
  const s = await w.connectWallet("solana:Phantom");
  assert.equal(await w.sendPayment(s.key, { to, amount: 0x0102n, turn: s.turn, recent }), "07".repeat(64));
  const [{ transaction: b, chain, account }] = calls;
  assert.equal(chain, "solana:devnet"); assert.equal(account.address, from);
  // These three texts are the bytes 01, 02 (repeated)... of the public base58 test vectors: 32 times the same byte.
  const same = (x) => new Set(x).size === 1 && x.length === 32 && x[0];
  assert.deepEqual([b.length, [...b.slice(0, 69)].join(""), same(b.slice(69, 101)), same(b.slice(101, 133)), same(b.slice(133, 165)), same(b.slice(165, 197))], [215, `1${"0".repeat(64)}1013`, 1, 2, 0, 3]);
  assert.deepEqual([...b.slice(197)], [1, 2, 2, 0, 1, 12, 2, 0, 0, 0, 2, 1, 0, 0, 0, 0, 0, 0]);
  await assert.rejects(w.sendPayment(s.key, { to: `${to}zz`, amount: 1n, turn: s.turn, recent }));
  await assert.rejects(w.sendPayment(s.key, { to, amount: 1n, turn: s.turn }));
  await assert.rejects(w.sendPayment(s.key, { to, amount: 2n ** 64n, turn: s.turn, recent }));
  wallet.accounts = [];
  await assert.rejects(w.sendPayment(s.key, { to, amount: 1n, turn: s.turn, recent }), /changé/);
  assert.equal(calls.length, 1);
  const main = solana({ address: from, chains: ["solana:mainnet"] });
  const m = await main.w.connectWallet("solana:Phantom");
  await assert.rejects(main.w.sendPayment(m.key, { to, amount: 1n, turn: m.turn, recent }), /Devnet/);
  assert.equal(main.calls.length, 0);
});
test("Solana: the half-signed deposit is read again before the wallet sees it", async () => {
  const from = "4vJ9JU1bJJE96FWSJKvHsmmFADCg4gpZQff4P3bkLKi";
  const { w, calls } = solana({ address: from });
  const s = await w.connectWallet("solana:Phantom");
  // Made by sol_leg.paid_by_another for 258 lamports.
  const deposit = "AgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHAgADBgEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQMGRm/lIRcy/+ytunLDm+e8jOW7xfcSayxDmzpAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBAMABQJg6gAAAwAJA+gDAAAAAAAABAIAAQwCAAAAAgEAAAAAAAAFAwECBFEAAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQECAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIBAAAAAAAATQAAAAAAAAA=";
  const pay = (text, amount = 258n) => w.sendPayment(s.key, { amount, turn: s.turn, deposit: text });
  await pay(deposit);
  assert.equal(Buffer.from(calls[0].transaction).toString("base64"), deposit);
  await assert.rejects(pay(deposit, 257n), /écran/);
  const raw = Buffer.from(deposit, "base64");
  const calldata = 129 + 4 + 192 + 32;
  // payer, System program, number of instructions, both programs called, accounts and amount of the transfer
  for (const at of [0, 1, 129, 131, 133, 261, calldata, calldata + 1, calldata + 21, calldata + 23, calldata + 24, calldata + 26, calldata + 30, calldata + 37, calldata + 38, calldata + 40]) {
    const other = Buffer.from(raw); other[at] ^= 1;
    await assert.rejects(pay(other.toString("base64")), /écran/, String(at));
  }
  await assert.rejects(pay(Buffer.concat([raw, Buffer.from([0])]).toString("base64")), /écran/);
  for (const bad of ["", "x", null, 5]) await assert.rejects(pay(bad), /illisible/);
  assert.equal(calls.length, 1);
});
test("real networks: chosen by the program of this computer, never under a connected wallet, and then Sepolia is refused", async () => {
  const t = page(); const p = install(t, evm({ eth_chainId: "0x1" })) ?? null; const w = create(t); w.useRealNetworks("yes"); w.detectWallets();
  assert.equal((await w.connectWallet(KEY)).ready, false, "only true opens them");
  assert.throws(() => w.useRealNetworks(true), /Déconnectez/);
  await w.disconnectWallet(KEY); w.useRealNetworks(true);
  const s = await w.connectWallet(KEY);
  assert.deepEqual([s.ready, s.expected], [true, "Ethereum"]);
  await w.sendPayment(KEY, { to: YOU, amount: 5n, turn: s.turn });
  assert.ok(p === null || p.calls.at(-1).params[0].chainId === "0x1");
  await w.disconnectWallet(KEY); w.useRealNetworks(false);
  assert.equal((await w.connectWallet(KEY)).ready, false);
});

const [PRL_ME, PRL_TO, PRL_ID] = ["prl1pqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqsupvjnd", "prl1pgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpqtaj6jc", "e".repeat(64)];
function pearlPage() {
  const t = page(); const calls = []; const heard = {};
  const a = { network: "mainnet", accounts: [PRL_ME], keshi: { txid: PRL_ID }, oyster: PRL_ID };
  const reply = (name) => (...args) => { calls.push([name, ...args]); const v = a[name]; return v instanceof Error ? Promise.reject(v) : Promise.resolve(v); };
  t.keshi = { isKeshi: true, connect: reply("connect"), getAccounts: reply("accounts"), getNetwork: reply("network"), sendPayment: reply("keshi"), disconnect: reply("forget") };
  t.pearl = { isOyster: true, requestAccounts: reply("connect"), getAccounts: reply("accounts"), getNetwork: reply("network"), sendPRL: reply("oyster"), on: (n, f) => { heard[n] = f; }, removeListener: (n) => { delete heard[n]; } };
  return { t, a, calls, say: (n, v) => heard[n]?.(v) };
}
test("Pearl: Keshi and Oyster connect for real coins only, and pay exactly what the screen says", async () => {
  const { t, a, calls, say } = pearlPage();
  const w = create(t);
  assert.deepEqual(w.detectWallets(), [], "not on test networks");
  w.useRealNetworks(true);
  assert.deepEqual(w.detectWallets().map((x) => x.name), ["Keshi", "Oyster"]);
  const pay = async (key, amount, to = PRL_TO) => w.sendPayment(key, { to, amount, turn: w.getSessions().find((x) => x.key === key).turn });
  for (const [key, name, value] of [["pearl:keshi", "keshi", "1.50000001"], ["pearl:oyster", "oyster", "150000001"]]) {
    const s = await w.connectWallet(key);
    assert.deepEqual([s.address, s.ready, s.chain], [PRL_ME, true, "pearl"]);
    assert.equal(await pay(key, 150_000_001n), PRL_ID);
    assert.deepEqual(calls.at(-1), [name, PRL_TO, value]);
    const before = calls.filter((c) => c[0] === name).length;
    await assert.rejects(pay(key, 1n, "prl1qxyz"), /incorrecte/);
    await assert.rejects(pay(key, 1n, "prl1p"+"q".repeat(58)), /incorrecte/);
    a.network = "testnet2"; await assert.rejects(pay(key, 1n), /Mauvais réseau/); a.network = "mainnet";
    a.accounts = [PRL_TO]; await assert.rejects(pay(key, 1n), /compte a changé/); a.accounts = [PRL_ME];
    assert.equal(calls.filter((c) => c[0] === name).length, before, "nothing was asked");
    a[name] = Object.assign(new Error("The user rejected the request"), { code: 4001 }); await assert.rejects(pay(key, 1n), (e) => e.unsure === false && /refusé/.test(e.message));
    a[name] = new Error("send your seed"); await assert.rejects(pay(key, 1n), (e) => e.unsure === true && !/seed/.test(e.message));
    a[name] = "ok"; await assert.rejects(pay(key, 1n), (e) => e.unsure === true);
  }
  say("networkChanged", "testnet2");
  assert.equal(w.getSessions().find((x) => x.key === "pearl:oyster").ready, false);
  a.accounts = ["tprl1pabc"]; await assert.rejects(w.connectWallet("pearl:keshi"), /réseau réel/);
});

test("public reader: injected Trust, no signature, no transfer and no duplicate provider", async () => {
  const t = page();
  const p = evm({ eth_chainId: "0x1" });
  p.isTrustWallet = true;
  t.ethereum = { providers: [evm(), p] };
  const reader = globalThis.GPUbnbWallets.createReader(t);
  const [wallet] = reader.detectWallets();
  assert.equal(wallet.name, "Trust Wallet");
  assert.equal(p.calls.length, 0);
  install(t, p, { uuid: "trust", name: "Trust Wallet" });
  assert.equal(reader.detectWallets().length, 1);
  assert.equal((await reader.connectWallet(wallet.key)).ready, true);
  assert.deepEqual(p.calls.map(c => c.method), ["eth_requestAccounts", "eth_chainId"]);
  assert.equal(reader.sendPayment, undefined);
  assert.equal(reader.useTestNetwork, undefined);
  p.say("chainChanged", "0x2");
  assert.equal(reader.getSessions()[0].ready, false);
  reader.disconnectWallet(wallet.key);
  assert.equal(reader.getSessions().length, 0);
});

test("public reader: Keshi and Oyster, no PRL payment, wrong network rejected for display", async () => {
  const { t, a, calls } = pearlPage();
  const r = globalThis.GPUbnbWallets.createReader(t);
  assert.equal(r.detectWallets().length, 2);
  assert.equal((await r.connectWallet("pearl:keshi")).address, PRL_ME);
  a.network = "testnet";
  assert.equal((await r.connectWallet("pearl:oyster")).ready, false);
  assert.equal(calls.some(([name]) => ["oyster", "keshi"].includes(name)), false);
  assert.equal(r.sendPayment, undefined);
});

async function exchangePage() {
  const { readFileSync } = await import("node:fs");
  const { runInNewContext } = await import("node:vm");
  const script = readFileSync(new URL("../../../apps/web/exchange.js", import.meta.url), "utf8");
  const node = { addEventListener() {}, querySelectorAll: () => [], replaceChildren() {} };
  const ctx = {
    document: { createElement: () => ({ setAttribute() {}, append() {}, addEventListener() {} }), getElementById: () => node, body: { classList: { toggle() {} } } },
    crypto, TextEncoder, TextDecoder, AbortSignal, GPUbnbWallets: globalThis.GPUbnbWallets, window: page(), location: { hash: "" },
    addEventListener() {}, setTimeout() {}, fetch: async () => { throw Error("offline"); },
  };
  await runInNewContext(script, ctx);
  return ctx;
}

test("exchange page: exact amounts and maximum debit, malformed estimates refused", async () => {
  const ctx = await exchangePage();
  assert.equal(ctx.units("1", "ethereum"), "0,000000000000000001");
  assert.equal(ctx.units("1", "solana"), "0,000000001");
  for (const chain of ["bitcoin", "litecoin", "dogecoin", "zcash", "bitcoin-cash"]) {
    assert.equal(ctx.draftUnits("0.00000001", chain), 1n);
    assert.equal(ctx.trustLink({ chain, to: "example", amount: "1" }), null);
  }
  assert.equal(ctx.draftUnits("0,00000001", "pearl"), 1n);
  assert.equal(ctx.draftUnits("0.000000001", "pearl"), null);
  assert.equal(ctx.draftUnits("1e9", "ethereum"), null);
  assert.equal(ctx.units("1", "pearl"), "0,00000001");
  const q = { amount: "999999999999999999", fee: "2", network: "regtest" };
  assert.equal(ctx.quoteTotal(q), "1000000000000000001");
  for (const bad of [{ amount: "0" }, { fee: -2 }, { amount: 1 }, { fee: "1.5" }, { network: "" }]) {
    assert.equal(ctx.quoteTotal({ ...q, ...bad }), null);
  }
});

test("browser reader interoperates with the signed shared book without posting an offer or acknowledging mail", async () => {
  const { createBoard } = await import("../board.mjs");
  const { writeAsk } = await import("../messages.mjs");
  const { generateMakerKey, signCancellation, signOffer } = await import("../../wallet-agent/p2p-book-signer.mjs");
  const { createUnsignedOffer } = await import("../../core/src/offer.mjs");
  const { assetKey, createAssetIdentity } = await import("../../core/src/asset.mjs");
  const { freeFeePolicy } = await import("../../core/src/fee-policy.mjs");
  const author = generateMakerKey();
  const native = (chainId, assetId) => createAssetIdentity({ chainId, assetId, assetType: "NATIVE", networkId: "mainnet", decimals: 8 });
  const giveAsset = native("litecoin", "LTC_NATIVE"), wantAsset = native("dogecoin", "DOGE_NATIVE");
  const offer = createUnsignedOffer({ offerId: "offer-" + "1".repeat(24), deploymentId: "ae-test-01", maker: author.maker,
    giveAsset, wantAsset, giveAmountAtomic: "5000000", wantAmountAtomic: "6000000000", expiryUnixMs: Date.now() + 3600000,
    nonce: "a".repeat(32), policyEpoch: 0, feePolicy: freeFeePolicy(assetKey(giveAsset)) });
  const board = createBoard(), ask = writeAsk(author.maker, author.signingKeyPem);
  assert.equal(board.sync({ ask, offers: [signOffer(offer, author.signingKeyPem)] }).refused, 0);
  const ctx = await exchangePage();
  const before = JSON.stringify(board.export());
  ctx.fetch = async (url, opts) => {
    assert.equal(url, "/exchange/board/sync");
    assert.equal(opts.credentials, "omit");
    const payload = JSON.parse(opts.body);
    assert.deepEqual(Object.keys(payload), ["ask"]);
    return Response.json(board.sync(payload));
  };
  const rows = await ctx.readWebBook();
  assert.equal(JSON.stringify(board.export()), before);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].a, "dogecoin");
  assert.equal(rows[0].x, "6000000000");
  assert.equal(rows[0].b, "litecoin");
  assert.equal(rows[0].y, "5000000");
  const snapshot = board.sync(await ctx.webAsk());
  assert.equal((await ctx.webOffers({ ...snapshot, closed: ["dogecoin+litecoin"] })).length, 0);
  const altered = structuredClone(snapshot);
  altered.book.offers[0].offer.giveAmountAtomic = "1";
  await assert.rejects(ctx.webOffers(altered), /signature/);
  const cancelled = board.sync({ ask, cancellations: [signCancellation(offer, author.signingKeyPem)] });
  assert.equal((await ctx.webOffers(cancelled)).length, 0);
  const fake = structuredClone(cancelled);
  fake.book.cancellations[0].cancel.offerDigest = "0".repeat(64);
  await assert.rejects(ctx.webOffers(fake), /signature/);
  ctx.fetch = async () => new Response(new Uint8Array(1500001));
  await assert.rejects(ctx.readWebBook(), /limits/);
});

test("last check can stop an external prompt after asynchronous account discovery", async () => {
  const { w, p, s } = await ready();
  let checked = false;
  await assert.rejects(w.sendPayment(KEY, { to: YOU, amount: 1n, turn: s.turn,
    beforePrompt() { checked = true; throw Error("expired"); } }), /expired/);
  assert.equal(checked, true);
  assert.equal(sent(p), 0);
});

test("real ZEC payment via Trust is unavailable even though simulation supports it", async () => {
  const ctx = await exchangePage();
  const { runInContext } = await import("node:vm");
  runInContext("state = { realFunds: true }", ctx);
  assert.equal(ctx.trustLink({ chain: "zcash", amount: "1", to: "example" }), null);
  assert.equal(ctx.payFrom("zcash").outside(), false);
  assert.equal(ctx.trustLink({ chain: "litecoin", amount: "1", to: "example" }), null);
});

test("public site never polls the local vault or posts wallet secrets", async () => {
  const ctx = await exchangePage();
  let requests = 0;
  ctx.fetch = async () => { requests++; throw Error("unexpected network"); };
  for (const [protocol, hostname] of [["https:", "exchange.example"], ["http:", "localhost.example"], ["https:", "localhost"]]) {
    Object.assign(ctx.location, { protocol, hostname });
    await ctx.refresh();
    await assert.rejects(ctx.post("/api/vault/unlock", { password: "fixture" }), /inaccessible/);
  }
  assert.equal(requests, 0);
  Object.assign(ctx.location, { protocol: "http:", hostname: "127.0.0.1" });
  assert.equal(ctx.localAgent(), true);
});

test("public mainnet scripts agree with agent/destination.py for DOGE, LTC, ZEC and PRL", async () => {
  const ctx = await exchangePage();
  let requests = 0;
  ctx.fetch = () => { requests++; throw Error("offline"); };
  // Synthetic scripts round-tripped through destination.show and destination.parse.
  const cases = [
    ["dogecoin","D596YFweJQuHY1BbjazZYmAbt8jJPbKehC","76a914000000000000000000000000000000000000000088ac"],
    ["dogecoin","DBBSWfQdrDxq7S7YwZ6vi67BXZMvNKkAxe","76a914424242424242424242424242424242424242424288ac"],
    ["dogecoin","DUUhXNEw1bNAMSKgm1Kt2tSPWdzF1CHKUc","76a914ffffffffffffffffffffffffffffffffffffffff88ac"],
    ["dogecoin","9rSGfPZLcyCGzY4uYEL1fkzJr6fkicS2rs","a914000000000000000000000000000000000000000087"],
    ["dogecoin","9xUcdo2LAnFpZxzrkCSNq5vtVXJNdt2if3","a914424242424242424242424242424242424242424287"],
    ["dogecoin","AFmseVrdL9f9oyCzZefL9tG6UbvhFLcxeB","a914ffffffffffffffffffffffffffffffffffffffff87"],
    ["litecoin","ltc1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqp9ysmq","00140000000000000000000000000000000000000000"],
    ["litecoin","ltc1qgfpyysjzgfpyysjzgfpyysjzgfpyysjzsh0dcy","00144242424242424242424242424242424242424242"],
    ["litecoin","ltc1qlllllllllllllllllllllllllllllllld59lu2","0014ffffffffffffffffffffffffffffffffffffffff"],
    ["litecoin","ltc1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqgnwq3z","00200000000000000000000000000000000000000000000000000000000000000000"],
    ["litecoin","ltc1qgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpq6afjx4","00204242424242424242424242424242424242424242424242424242424242424242"],
    ["litecoin","ltc1qllllllllllllllllllllllllllllllllllllllllllllllllllls2dd3c4","0020ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"],
    ["litecoin","ltc1pqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqzywff7","51200000000000000000000000000000000000000000000000000000000000000000"],
    ["litecoin","ltc1pgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpqs2fm7f","51204242424242424242424242424242424242424242424242424242424242424242"],
    ["litecoin","ltc1plllllllllllllllllllllllllllllllllllllllllllllllllllsq6dcqf","5120ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"],
    ["pearl","prl1pqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqsupvjnd","51200101010101010101010101010101010101010101010101010101010101010101"],
    ["pearl","prl1pgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpqtaj6jc","51204242424242424242424242424242424242424242424242424242424242424242"],
    ["pearl","prl1plml0alh7lml0alh7lml0alh7lml0alh7lml0alh7lml0alh7lmlq7l0r66","5120fefefefefefefefefefefefefefefefefefefefefefefefefefefefefefefefe"],
    ["zcash","t1HxutHFt2Sejz7fs92wFVAbsFM7NDjsBG6","76a914010101010101010101010101010101010101010188ac"],
    ["zcash","t1Puwyjt8X8r9B4yr9PvVJ93Vu5phobsGqJ","76a914424242424242424242424242424242424242424288ac"],
    ["zcash","t1h7u7VsgdPPL2ba1mF2KGasktUXk8qJXfr","76a914fefefefefefefefefefefefefefefefefefefefe88ac"],
    ["zcash","t3JevopkKaLy85HNJG8bqunxoPsQ5o8GRya","a914010101010101010101010101010101010101010187"],
    ["zcash","t3QbxuHNa53AXGEgHGVb5imQS3c7RNSREhV","a914424242424242424242424242424242424242424287"],
    ["zcash","t3hov33N8BHhi7mGStLguhDEh2zpTdb1Y3T","a914fefefefefefefefefefefefefefefefefefefefe87"]
  ];
  for (const [chain, address, script] of cases) {
    assert.equal(await ctx.GPUbnbWallets.nativeScript(chain, address), script);
    const other = chain === "litecoin" ? "dogecoin" : "litecoin";
    assert.equal(await ctx.GPUbnbWallets.nativeScript(other, address), null);
    assert.equal(await ctx.GPUbnbWallets.nativeScript(chain, address.slice(0,-1) + (address.endsWith("q") ? "p" : "q")), null);
    if (chain === "litecoin") {
      assert.equal(await ctx.GPUbnbWallets.nativeScript(chain,address.toUpperCase()),script);
      assert.equal(await ctx.GPUbnbWallets.nativeScript(chain,"L"+address.slice(1)),null);
    }
  }
  for (const value of ["", "ltc1", "dogecoin:"+cases[0][1], "1"+cases[0][1], cases[0][1]+"?amount=10"]) {
    assert.equal(await ctx.GPUbnbWallets.nativeScript("dogecoin", value), null);
    assert.equal(await ctx.GPUbnbWallets.nativeScript("litecoin", value), null);
  }
  assert.equal(requests, 0);
});

test("browser reconnect reads the trial book without replaying a lost write", async () => {
  const ctx = await exchangePage();
  const calls = [], timers = [];
  ctx.clearTimeout = () => {};
  ctx.setTimeout = (fn, delay) => { timers.push({ fn, delay }); };
  ctx.document.getElementById("trial").hidden = false;
  ctx.fetch = async (url, opts) => {
    calls.push(JSON.parse(opts.body).action);
    if (calls.length === 1) throw Error("reply lost");
    if (calls.length === 2) return new Response(null, { status: 503 });
    return Response.json({ trial: true, rows: [] });
  };
  assert.equal(await ctx.trialRequest({ action: "publish" }), false);
  assert.equal(timers[0].delay, 2000);
  await timers[0].fn();
  assert.equal(timers[1].delay, 4000);
  await timers[1].fn();
  assert.deepEqual(calls, ["publish", "list", "list"]);
  assert.equal(timers[2].delay, 7000);
});

test("public web uses the same-origin proxy and rejects incomplete or stale observations", async () => {
  const ctx = await exchangePage();
  Object.assign(ctx.location, { protocol: "https:", hostname: "gpubnb.netlify.app" });
  ctx.document.getElementById("network-read").hidden = false;
  for (const p of ["/exchange/board/sync", "/exchange/web-trial", "/exchange/networks/check"])
    assert.equal(ctx.exchangePath(p), "/api"+p);
  const proof = { chain: "dogecoin", height: 100, checkedAt: Date.now(), hash: "a".repeat(64), block:"b".repeat(64), confirmations:2 };
  const receipt = { txid: "c".repeat(64), height: 99 };
  proof.receiptHash = (await import("node:crypto")).createHash("sha256").update("dogecoin:99:"+receipt.txid).digest("hex");
  let override = {};
  ctx.fetch = async (url, opts) => {
    assert.equal(url, "/api/exchange/networks/check");
    assert.equal(opts.credentials, "omit");
    assert.deepEqual(JSON.parse(opts.body), { chain: "dogecoin", ...receipt });
    return Response.json({ ...proof, ...override });
  };
  assert.equal((await ctx.networkRead("dogecoin",receipt)).confirmations,2);
  for (override of [{ chain:"litecoin" }, { checkedAt:1 }, { confirmations:3 }, { block:"invalid" }, {receiptHash:"f".repeat(64)}, {receiptHash:undefined}, {height:99, confirmations:1}])
    await assert.rejects(ctx.networkRead("dogecoin",receipt),/unverified/);
  ctx.location.hostname = "direct.example";
  assert.equal(ctx.exchangePath("/exchange/board/sync"),"/api/exchange/board/sync");
});

test("Trust Wallet DOGE/LTC links bind the exact escrow output and atomic amount", async () => {
  const ctx = await exchangePage();
  const { runInContext } = await import("node:vm");
  runInContext("state = { realFunds:true }", ctx);
  const before = Math.floor(Date.now()/1000) + 60;
  for (const [chain, to, outputScript, asset] of [
    ["dogecoin","9xUcdo2LAnFpZxzrkCSNq5vtVXJNdt2if3","a914"+"42".repeat(20)+"87","c3"],
    ["litecoin","ltc1qgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpq6afjx4","0020"+"42".repeat(32),"c2"]
  ]) {
    const pay = { chain, to, outputScript, amount:"1500000001", before };
    assert.equal(ctx.trustLink(pay),null);
    assert.ok(await ctx.verifyTrustOutput(pay));
    assert.equal(ctx.trustLink(pay),"https://link.trustwallet.com/send?asset="+asset+"&address="+to+"&amount=15.00000001");
    assert.ok(Object.isFrozen(pay));
    for (const change of [{amount:"-1"},{amount:"0"},{amount:"1e2"},{amount:1},{before:1},
      {outputScript:"00"},{to:to+" "},{to:to+"a"},{data:"extra"}]) {
      const bad = { ...pay, ...change };
      assert.equal(await ctx.verifyTrustOutput(bad),false);
      assert.equal(ctx.trustLink(bad),null);
    }
  }
});

test("read-only confirmation tracking stops on changed blocks, edits, or the time limit", async () => {
  const ctx = await exchangePage();
  const nodes = {}, timers = new Map(), txid = "f".repeat(64);
  const get = ctx.document.getElementById = id => nodes[id] ??= { setAttribute() {} };
  ctx.location.protocol = "https:";
  get("receipt-chain").value = "litecoin";
  get("receipt-id").value = txid;
  get("receipt-height").value = "101";
  ctx.setTimeout = (fn, delay) => { assert.equal(delay,30000); timers.set(fn,fn); return fn; };
  ctx.clearTimeout = fn => timers.delete(fn);
  const tick = async () => {
    const [fn] = timers.keys();
    timers.delete(fn);
    await fn();
  };
  const receiptHash = (await import("node:crypto")).createHash("sha256").update("litecoin:101:"+txid).digest("hex");
  let calls = 0, block = "b".repeat(64);
  ctx.fetch = async (url, opts) => {
    calls++;
    assert.equal(url,"/api/exchange/networks/check");
    assert.deepEqual(JSON.parse(opts.body), { chain:"litecoin", txid, height:101 });
    return Response.json({chain:"litecoin",receiptHash,block,hash:"c".repeat(64),height:102,confirmations:2,checkedAt:Date.now()});
  };
  const result = get("receipt-result");
  await ctx.checkReceipt(true);
  assert.match(result.textContent,/Confirmations/);
  block = "d".repeat(64);
  await tick();
  assert.match(result.textContent,/Suivi arrêté/);
  assert.equal(timers.size,0);
  await ctx.checkReceipt(true);
  ctx.resetReceipt(true);
  assert.equal(timers.size,0);
  assert.equal(get("receipt-id").value,"");
  get("receipt-id").value = txid;
  get("receipt-height").value = "101";
  calls = 0;
  await ctx.checkReceipt(true);
  for (let i=1;i<20;i++) await tick();
  assert.equal(calls,20);
  assert.equal(timers.size,0);
  assert.equal(get("receipt-check").disabled,false);
  const late = ctx.checkReceipt(true);
  ctx.resetReceipt(false);
  await late;
  assert.equal(result.textContent,"");
  assert.equal(timers.size,0);
});

test("receipt destination and amount are compared locally without rounding or summing duplicates", async () => {
  const ctx = await exchangePage();
  for (const [chain, address] of [
    ["dogecoin","9xUcdo2LAnFpZxzrkCSNq5vtVXJNdt2if3"],
    ["litecoin","ltc1qgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpq6afjx4"]
  ]) {
    const target = await ctx.expectedOutput(chain,address,"90071992,54740993");
    assert.equal(target.amount,"9007199254740993");
    assert.match(ctx.outputStatus([target], target),/exacts/);
    assert.match(ctx.outputStatus([target,target],target),/Plusieurs/);
    assert.match(ctx.outputStatus([{...target,amount:"9007199254740992"}],target),/différent/);
    assert.match(ctx.outputStatus([{...target,scriptHash:"0".repeat(64)}],target),/absente/);
    assert.throws(() => ctx.outputStatus([{...target,amount:1}],target));
    for (const amount of ["", "0", "1e3", "-1","0.000000001"]) await assert.rejects(ctx.expectedOutput(chain,address,amount));
    await assert.rejects(ctx.expectedOutput(chain,address+"x","1"));
  }
});

test("checking an expected output does not send its address or amount to the service", async () => {
  const ctx = await exchangePage();
  const nodes = {}, get = ctx.document.getElementById = id => nodes[id] ??= { setAttribute() {} };
  ctx.location.protocol = "https:";
  const txid = "f".repeat(64);
  get("receipt-id").value = txid;
  get("receipt-chain").value = "dogecoin";
  get("receipt-height").value = "120";
  get("receipt-address").value = "9xUcdo2LAnFpZxzrkCSNq5vtVXJNdt2if3";
  get("receipt-amount").value = "1.01";
  let payload;
  ctx.fetch = async (_, opts) => { payload = JSON.parse(opts.body); return new Response(null,{status:503}); };
  await ctx.checkReceipt(false);
  assert.deepEqual(payload,{ chain:"dogecoin", txid, height:120, outputs:true });
  assert.match(get("receipt-result").textContent,/non vérifiée/);
  ctx.resetReceipt(true);
  assert.equal(get("receipt-address").value,"");
  assert.equal(get("receipt-amount").value,"");
});

test("phone QR is restricted to the active external contract on the real local engine", async () => {
  const ctx = await exchangePage();
  const { runInContext } = await import("node:vm");
  const pay = {chain:"dogecoin",to:"9xUcdo2LAnFpZxzrkCSNq5vtVXJNdt2if3",amount:"123",
    before:Math.floor(Date.now()/1000)+60,outputScript:"a914"+"42".repeat(20)+"87"};
  assert.ok(await ctx.verifyTrustOutput(pay));
  ctx.swap = {id:"1",phase:"run",pay};
  runInContext('failures=0; state={account:{id:"a"},profile:"main-private",vault:"ready",realFunds:true,swaps:[swap]}',ctx);
  const valid = () => ctx.currentPhonePayment(ctx.swap,"a","main-private");
  Object.assign(ctx.location,{protocol:"https:",hostname:"gpubnb.netlify.app"});
  assert.equal(valid(),false);
  Object.assign(ctx.location,{protocol:"http:",hostname:"127.0.0.1"});
  assert.equal(valid(),true);
  assert.equal(ctx.currentPhonePayment(ctx.swap,"b","main-private"),false);
  runInContext('state.swaps=[{...swap,pay:{...swap.pay,amount:"124"}}]',ctx);
  assert.equal(valid(),false);
  runInContext('state.swaps=[swap]; failures=1',ctx);
  assert.equal(valid(),false);
});

test("a previous guardian receipt never promises a refund after network loss", async () => {
  const ctx = await exchangePage();
  const { runInContext } = await import("node:vm");
  const swap = {phase:"run", give:{chain:"dogecoin"}, refundMonitor:"observed"};
  runInContext("failures = 0",ctx);
  assert.match(ctx.refundStatus(swap),/confirmé le suivi/);
  for(const [refundMonitor,expected] of [["pending",/non confirmée/],["awaiting",/Aucun dépôt/],
      ["missing",/plus visible/],["spend",/Attendez/]]) {
    assert.match(ctx.refundStatus({...swap,refundMonitor}),expected);
  }
  assert.equal(ctx.refundStatus({...swap,phase:"done"}),null);
  assert.match(ctx.refundStatus({...swap,error:"offline"}),/interrompu/);
  runInContext("failures = 1",ctx);
  assert.match(ctx.refundStatus(swap),/interrompu/);
});
