#!/usr/bin/env node
// Two users trade through the same HTTP interface as the page, on real nodes (hub, gateway and both agents running).
//
//   node e2e.mjs <hub directory> <port A> <port B> <give> <amount> <want> <amount> [scenario] [link host]
// Scenarios: settle (default), refund (B's computer stops answering after A's deposit: see run-e2e.sh), cancel
import { readFileSync } from "node:fs";
import { join } from "node:path";

const [hub, portA, portB, give, giveAmount, want, wantAmount, scenario = "settle", linkHost = "127.0.0.1"] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => { setTimeout(r, ms); });
const code = Buffer.from(JSON.stringify({ h: linkHost, p: Number(process.env.GPUBNB_GATE ?? 7400), t: readFileSync(join(hub, "token"), "utf8").trim() })).toString("base64url");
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
// Each user types the password when the page asks for it, also after a power cut. Test value, coins without value.
const password = "essai-sans-valeur-7";
const opened = async (u) => {
  const s = await u.state();
  if (["new", "unprotected"].includes(s.vault)) await u.post("/api/vault/create", { password });
  if (s.vault === "locked") await u.post("/api/vault/unlock", { password });
  return u.state();
};
const free = (s, chain) => BigInt(s.balances[chain]?.free ?? 0);

for (const u of [a, b]) {
  const s = await u.state();
  if (!s.account) await u.post("/api/account", { name: `Testeur ${u.name}` });
  if (!s.linked) await u.post("/api/link", { code });
  await until(`vault ${u.name}`, 30, async () => (await opened(u)).vault === "ready");
}
await Promise.all([[a, give], [b, want], ...["ethereum", "solana"].filter((c) => [give, want].includes(c)).flatMap((c) => [[a, c], [b, c]])]
  .map(async ([u, chain]) => {
    await until(`wallet ${u.name}`, 60, async () => (await u.state()).balances?.[chain]?.ok);
    const before = free(await u.state(), chain);
    if (before === 0n) await u.post("/api/faucet", { chain }).catch((e) => log(e.message));
    await until(`${u.name} funded ${chain}`, 90, async () => free(await u.state(), chain) > 0n);
  }));
const [a0, b0] = [await a.state(), await b.state()];
log("funded", String(free(a0, give)), give, String(free(b0, want)), want);

const { digest } = await a.post("/api/offer", { give, giveAmount, want, wantAmount, hours: 1 });
await until("offer seen by B", 20, async () => (await b.state()).offers.some((o) => o.digest === digest && !o.mine));
const { id } = await b.post("/api/accept", { digest, plan: "rapide" });
await until("A is asked", 20, async () => (await a.state()).deals.some((d) => d.id === id && d.status === "TO_CONFIRM"));
await a.post("/api/confirm", { id });
await until("both started", 40, async () => (await Promise.all([a, b].map((u) => u.state()))).every((s) => s.swaps.some((x) => x.id === id)));
log("swap started", id);
if (scenario === "cancel") {
  await b.post("/api/swap/cancel", { id });
  const r = await until("B out", 60, async () => (await b.state()).swaps.find((x) => x.id === id && x.phase === "done"));
  log("B", r.state);
  process.exit(r.state === "unexposed" ? 0 : 1);
}
const say = {};
const done = await until("both done", Number(process.env.E2E_SECONDS ?? (scenario === "refund" ? 3300 : 1500)), async () => {
  const swaps = await Promise.all([a, b].map(async (u) => (await opened(u).catch(() => ({}))).swaps?.find((x) => x.id === id))); // one of the computers may be off
  swaps.forEach((s, i) => {
    if (!s) return;
    const leg = (l) => l && `${l.chain}:${l.deposit ? `d${l.deposit.confirmations}` : "-"}${l.spend ? `/${l.spend.refund ? "r" : "c"}${l.spend.confirmations}` : ""}`;
    const line = `${"AB"[i]} ${s.phase} ${s.state} ${leg(s.legs.long)} ${leg(s.legs.short)} ${s.error ?? ""} ${s.notes.filter((n) => !/funding sent/.test(n)).join("; ").slice(0, 160)}`;
    if (say[i] !== line) log(line);
    say[i] = line;
  });
  return swaps.every((s) => s?.phase === "done") && swaps;
});
await sleep(5000);
const [a1, b1] = [await a.state(), await b.state()];
const expected = scenario === "refund" ? "refunded" : "settled";
const change = { A: { [give]: String(free(a1, give) - free(a0, give)), [want]: String(free(a1, want) - free(a0, want)) },
  B: { [give]: String(free(b1, give) - free(b0, give)), [want]: String(free(b1, want) - free(b0, want)) } };
log(JSON.stringify({ result: done.map((s) => s.state), guarded: done.map((s) => s.guarded), change }));
process.exit(done.every((s) => s.state === expected || (expected === "refunded" && s.state === "unexposed")) ? 0 : 1);
