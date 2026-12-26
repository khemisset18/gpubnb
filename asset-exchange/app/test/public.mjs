#!/usr/bin/env node
// Two users on the public test networks, through the interface of the page. Coins without value; hours, not minutes.
//   node public.mjs setup <hub directory> <port A> <port B> [gate]          accounts, link, passwords; prints the addresses
//   node public.mjs swap  <hub directory> <port A> <port B> <give> <amount> <want> <amount>      A offers, B accepts
//   node public.mjs watch <hub directory> <port A> <port B>                 one line for each swap of each user
import { readFileSync } from "node:fs";
import { join } from "node:path";

const [command, hub, portA, portB, ...rest] = process.argv.slice(2);
const password = "essai-sans-valeur-7";
const sleep = (ms) => new Promise((r) => { setTimeout(r, ms); });
const user = (port, name) => {
  const base = `http://127.0.0.1:${port}`;
  return { name, state: async () => (await fetch(`${base}/api/state`)).json(),
    post: async (path, body = {}) => {
      const r = await fetch(base + path, { method: "POST", body: JSON.stringify(body), headers: { Origin: base, "X-GPUbnb-Exchange": "1" } });
      const v = await r.json();
      if (!r.ok) throw new Error(`${name} ${path}: ${v.error}`);
      return v;
    } };
};
const until = async (what, seconds, test) => {
  for (const end = Date.now() + seconds * 1000; ;) {
    const v = await test();
    if (v) return v;
    if (Date.now() > end) throw new Error(`timeout: ${what}`);
    await sleep(1000);
  }
};
const [a, b] = [user(portA, "A"), user(portB, "B")];
if ((await a.state()).profile !== "public-test") throw new Error("not the public test profile");

async function ready(u, code) {
  let s = await u.state();
  if (!s.account) await u.post("/api/account", { name: `Testeur ${u.name}` });
  if (!s.linked) await u.post("/api/link", { code });
  s = await until("vault", 30, async () => { const v = await u.state(); return v.vault !== "starting" && v; });
  if (["new", "unprotected"].includes(s.vault)) await u.post("/api/vault/create", { password });
  if (s.vault === "locked") await u.post("/api/vault/unlock", { password });
  return until("balances", 60, async () => { const v = await u.state(); return Object.keys(v.balances ?? {}).length && v; });
}
const code = Buffer.from(JSON.stringify({ h: "127.0.0.1", p: Number(process.env.GPUBNB_GATE ?? 7700), t: readFileSync(join(hub, "token"), "utf8").trim(),
  g: readFileSync(join(hub, "guardian.pub"), "utf8").trim(), w: JSON.parse(process.env.GPUBNB_OTHER_GUARDIANS ?? "[]") })).toString("base64url");
for (const u of [a, b]) u.now = await ready(u, code);
if (command === "setup") {
  for (const u of [a, b]) {
    for (const [c, v] of Object.entries(u.now.balances)) console.log(u.name, c, v.receive ?? v.problem, v.free, v.pending);
    for (const [c, n] of Object.entries(u.now.networks ?? {})) console.log(u.name, c, ...n.nodes.map((x) => `${x.software}=${x.height ?? x.problem}`));
  }
} else if (command === "swap") {
  const [give, giveAmount, want, wantAmount] = rest;
  const { digest } = await a.post("/api/offer", { give, giveAmount, want, wantAmount, hours: 1 });
  await until("offer", 30, async () => (await b.state()).offers.some((o) => o.digest === digest));
  const { id } = await b.post("/api/accept", { digest, plan: process.env.PLAN ?? "rapide" });
  await until("request", 30, async () => (await a.state()).deals.some((d) => d.id === id && d.status === "TO_CONFIRM"));
  await a.post("/api/confirm", { id });
  await until("start", 90, async () => (await Promise.all([a, b].map((u) => u.state()))).every((s) => s.swaps.some((x) => x.id === id)));
  console.log("started", id);
} else {
  for (const u of [a, b]) {
    for (const s of u.now.swaps) {
      const leg = (l) => l && `${l.chain}@${l.tip}/${l.lock}:${l.deposit ? `d${l.deposit.confirmations}` : "-"}${l.spend ? `/${l.spend.refund ? "r" : "c"}${l.spend.confirmations}` : ""}`;
      console.log(u.name, s.id.slice(0, 8), s.phase, s.state, leg(s.legs.long), leg(s.legs.short), `guarded=${s.guarded}`, s.error ?? "", s.notes.join("; ").slice(0, 200));
    }
  }
}
