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
  await assert.rejects(w.sendPayment("solana:Phantom", { to: YOU, amount: 1n, turn: s.turn }), /pas encore/);
  change({ accounts: [account(["solana:mainnet"])] });
  const [eth, sol] = w.getSessions();
  assert.equal(sol.ready, false); assert.equal(eth.ready, true);
  w.disconnectWallet("solana:Phantom");
  assert.equal(w.getSessions().length, 1);
});
