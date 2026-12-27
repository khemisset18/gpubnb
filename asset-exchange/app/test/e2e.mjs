#!/usr/bin/env node
// Two users trade through the same HTTP interface as the page, on real nodes (hub, gateway and both agents running).
//
//   node e2e.mjs <hub directory> <port A> <port B> <give> <amount> <want> <amount> [scenario] [link host]
// E2E_PAYOUT=<port C>: what A and B receive goes on to the wallet of a third user, C.
// E2E_OUTSIDE=1: C also pays for both, straight to the contracts, as an ordinary wallet would. E2E_WRONG=A: C pays twice
// the amount for A: B must not deposit, and everything must come back after the time-lock.
// Scenarios: settle (default), refund (B's computer stops answering after A's deposit: see run-e2e.sh), cancel
import { execFile } from "node:child_process";
import { randomBytes } from "node:crypto";
import { promisify } from "node:util";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const [hub, portA, portB, give, giveAmount, want, wantAmount, scenario = "settle", linkHost = "127.0.0.1"] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => { setTimeout(r, ms); });
const code = Buffer.from(JSON.stringify({ h: linkHost, p: Number(process.env.GPUBNB_GATE ?? 7400), t: readFileSync(join(hub, "token"), "utf8").trim(),
  g: readFileSync(join(hub, "guardian.pub"), "utf8").trim(), w: JSON.parse(process.env.GPUBNB_OTHER_GUARDIANS ?? "[]") })).toString("base64url");
const started = Date.now();
const log = (...x) => console.log(`${((Date.now() - started) / 1000).toFixed(0)}s`, ...x);

function user(port, name) {
  const base = `http://127.0.0.1:${port}`;
  const post = async (path, body = {}) => {
    const r = await fetch(base + path, { method: "POST", body: JSON.stringify(body), headers: { Origin: base, "X-GPUbnb-Exchange": "1" } });
    const v = await r.json();
    if (!r.ok) throw new Error(`${name} ${path}: ${v.error}`);
    return v;
  };
  return { name, post, state: async () => (await fetch(`${base}/api/state`)).json() };
}
const until = async (what, seconds, test) => {
  const end = Date.now() + seconds * 1000;
  for (;;) {
    try { const v = await test(); if (v) return v; } catch (e) { if (Date.now() > end) throw e; }
    if (Date.now() > end) throw new Error(`timeout: ${what}`);
    await sleep(1000);
  }
};
const [a, b] = [user(portA, "A"), user(portB, "B")];
const c = process.env.E2E_PAYOUT ? user(process.env.E2E_PAYOUT, "C") : null;
// Each user types the password when the page asks for it, also after a power cut. Test value, coins without value.
const password = "essai-sans-valeur-7";
const opened = async (u) => {
  const s = await u.state();
  if (["new", "unprotected"].includes(s.vault)) await u.post("/api/vault/create", { password });
  if (s.vault === "locked") await u.post("/api/vault/unlock", { password });
  return u.state();
};
const free = (s, chain) => BigInt(s.balances[chain]?.free ?? 0);

for (const u of [a, b, c].filter(Boolean)) {
  const s = await u.state();
  if (!s.account) await u.post("/api/account", { name: `Testeur ${u.name}` });
  if (!s.linked) await u.post("/api/link", { code });
  await until(`vault ${u.name}`, 30, async () => (await opened(u)).vault === "ready");
}
await Promise.all([[a, give], [b, want], ...["ethereum", "solana"].filter((c) => [give, want].includes(c)).flatMap((c) => [[a, c], [b, c]]), ...(process.env.E2E_OUTSIDE ? [[c, give], [c, want]] : [])]
  .map(async ([u, chain]) => {
    await until(`wallet ${u.name}`, 60, async () => (await u.state()).balances?.[chain]?.ok);
    const before = free(await u.state(), chain);
    if (before === 0n) await u.post("/api/faucet", { chain }).catch((e) => log(e.message));
    await until(`${u.name} funded ${chain}`, 90, async () => free(await u.state(), chain) > 0n);
  }));
const [a0, b0] = [await a.state(), await b.state()];
log("funded", String(free(a0, give)), give, String(free(b0, want)), want);

const c0 = c && await until("wallet C", 60, async () => { const s = await c.state(); return s.balances?.[give]?.ok && s.balances?.[want]?.ok && s; });
const ownC = (s, chain) => BigInt(s.balances[chain].free) + BigInt(s.balances[chain].pending);
const goesTo = (get, own) => (c && !process.env.E2E_OUTSIDE ? { payout: c0.balances[get].receive, home: c0.balances[own].receive, password } : {});
const { digest } = await a.post("/api/offer", { give, giveAmount, want, wantAmount, hours: 1, outside: Boolean(process.env.E2E_OUTSIDE) });
await until("offer seen by B", 20, async () => (await b.state()).offers.some((o) => o.digest === digest && !o.mine));
if (c && !process.env.E2E_OUTSIDE) {
  const refused = (body) => b.post("/api/accept", { digest, plan: "rapide", ...body }).then(() => { throw new Error("accepted a bad address or password"); }, () => {});
  await refused({ ...goesTo(give, want), password: "wrong-password-9" });
  await refused({ payout: c0.balances[want].receive, password });
  await refused({ home: c0.balances[give].receive, password });
}
const outside = Boolean(process.env.E2E_OUTSIDE);
const { id } = await b.post("/api/accept", { digest, plan: "rapide", outside, ...goesTo(give, want) });
await until("A is asked", 20, async () => (await a.state()).deals.some((d) => d.id === id && d.status === "TO_CONFIRM"));
await a.post("/api/confirm", { id, outside, ...goesTo(want, give) });
await until("both started", 40, async () => (await Promise.all([a, b].map((u) => u.state()))).every((s) => s.swaps.some((x) => x.id === id)));
log("swap started", id);
if (scenario === "cancel") {
  await b.post("/api/swap/cancel", { id });
  const r = await until("B out", 60, async () => (await b.state()).swaps.find((x) => x.id === id && x.phase === "done"));
  log("B", r.state);
  process.exit(r.state === "unexposed" ? 0 : 1);
}
const say = {};
const paid = {};
async function payFor(name, { pay }) { // what a person does with the address on the screen, and only once
  if (!pay || paid[name]) return;
  paid[name] = pay;
  if (["ethereum", "solana"].includes(pay.chain)) {
    const how = pay.chain === "solana" ? ["solana", `http://127.0.0.1:${name === "A" ? portA : portB}`, id] : [pay.to, pay.data, pay.amount];
    const { stdout } = await promisify(execFile)("python3", [new URL("pay_contract.py", import.meta.url).pathname, hub, ...how]);
    log(`a stranger pays for ${name}: ${stdout.trim()}`);
    return;
  }
  const amount = (BigInt(pay.amount) * (process.env.E2E_WRONG === name ? 2n : 1n)).toString();
  await until("wallet C open", 120, async () => (await opened(c)).balances?.[pay.chain]?.ok); // it locks itself when nobody uses it
  const quote = await c.post("/api/quote", { chain: pay.chain, to: pay.to, amount: amount.padStart(9, "0").replace(/(\d{8})$/, ".$1") });
  const r = await c.post("/api/send", { ...quote, chain: pay.chain, to: pay.to, order: randomBytes(16).toString("hex"), password });
  log(`C pays for ${name}: ${amount} ${pay.chain} to ${pay.to}: ${r.state}, ${pay.before - Date.now() / 1000 | 0} s before the end`);
}
const done = await until("both done", Number(process.env.E2E_SECONDS ?? (scenario === "refund" || process.env.E2E_WRONG ? 3300 : 1500)), async () => {
  const swaps = await Promise.all([a, b].map(async (u) => (await opened(u).catch(() => ({}))).swaps?.find((x) => x.id === id))); // one of the computers may be off
  swaps.forEach((s, i) => {
    if (!s) return;
    const leg = (l) => l && `${l.chain}:${l.deposit ? `d${l.deposit.confirmations}` : "-"}${l.spend ? `/${l.spend.refund ? "r" : "c"}${l.spend.confirmations}` : ""}`;
    const line = `${"AB"[i]} ${s.phase} ${s.state} ${leg(s.legs.long)} ${leg(s.legs.short)} ${s.error ?? ""} ${s.notes.filter((n) => !/funding sent/.test(n)).join("; ").slice(0, 160)}`;
    if (say[i] !== line) log(line);
    say[i] = line;
  });
  if (outside) for (const [i, s] of swaps.entries()) if (s) await payFor("AB"[i], s);
  return swaps.every((s) => s?.phase === "done") && swaps;
});
await sleep(12_000); // the page keeps a balance for a few seconds
// A vault may have closed, or a wallet be starting again: wait for real balances, never read them as zero.
const settledState = (u) => until(`balances of ${u.name}`, 120, async () => { const s = await opened(u); return [give, want].every((x) => s.balances?.[x]?.ok) && s; });
const [a1, b1] = [await settledState(a), await settledState(b)];
const expected = process.env.E2E_WRONG ? "unexposed" : scenario === "refund" ? "refunded" : "settled";
const change = { A: { [give]: String(free(a1, give) - free(a0, give)), [want]: String(free(a1, want) - free(a0, want)) },
  B: { [give]: String(free(b1, give) - free(b0, give)), [want]: String(free(b1, want) - free(b0, want)) } };
log(JSON.stringify({ result: done.map((s) => s.state), guarded: done.map((s) => s.guarded), change }));
if (outside && Object.keys(paid).length !== (scenario === "refund" || process.env.E2E_WRONG ? 1 : 2)) process.exit(1);
if (outside && scenario === "refund" && done[0].state === "refunded") // what the stranger paid is now in the wallet of A
  await until("the refund is in the wallet of A", 120, async () => (free(await settledState(a), give) - free(a0, give)) * 100n >= 99n * BigInt(paid.A.amount));
if (process.env.E2E_WRONG) { // both are over without a swap: twice the amount, less one fee, comes back to A
  const back = await until("the wrong amount is back", 600, async () => { const v = free(await settledState(a), give) - free(a0, give); return v > 0n && v; });
  log(JSON.stringify({ paid: String(2n * BigInt(paid.A.amount)), back: String(back) }));
  if (back > 2n * BigInt(paid.A.amount) || back * 100n < 198n * BigInt(paid.A.amount)) process.exit(1);
}
if (c && !outside && expected === "settled") {
  await until("C has received both coins", 120, async () => { const s = await opened(c); return s.balances?.[give]?.ok && s.balances?.[want]?.ok && [give, want].every((x) => ownC(s, x) > ownC(c0, x)); });
  const s = await c.state();
  const got = Object.fromEntries([[want, 0], [give, 1]].map(([x, i]) => [x, { promised: done[i].get.amount, received: String(ownC(s, x) - ownC(c0, x)), signed: done[i].payout.amount, state: done[i].payout.state }]));
  log(JSON.stringify({ C: got }));
  if (Object.values(got).some((g) => g.received !== g.signed || g.state !== "sent" || BigInt(g.received) > BigInt(g.promised))) process.exit(1);
}
if (c && !outside && expected === "refunded") { // the deposit of A came back, then went on to its return address
  const s = await until("C has received the refund", 120, async () => { const v = await opened(c); if (!v.balances?.[give]?.ok) return false; return ownC(v, give) > ownC(c0, give) && v; });
  const got = { received: String(ownC(s, give) - ownC(c0, give)), signed: done[0].payout.amount, state: done[0].payout.state, returning: done[0].returning, deposited: done[0].give.amount };
  log(JSON.stringify({ C: got }));
  if (got.received !== got.signed || got.state !== "sent" || !got.returning || BigInt(got.received) > BigInt(got.deposited)) process.exit(1);
}
process.exit(done.every((s) => s.state === expected || (expected === "refunded" && s.state === "unexposed")) ? 0 : 1);
