#!/usr/bin/env node
// Many complete swaps at the same time between two users, through the HTTP interface of the page, on real private nodes.
//   node soak.mjs <hub dir> <dir A> <port A> <dir B> <port B> all [a:b ...]     each direction once (56 without a list)
//   node soak.mjs <hub dir> <dir A> <port A> <dir B> <port B> minutes <n>       random directions for n minutes, while the
//        programs of one user or of both are killed (kill -9) and started again at random moments
// SOAK_AT_ONCE (3), SOAK_CHAINS (all: a,b,c), SOAK_SEED (printed: the same number makes the same choices).
// Passes when every swap ends the same way for both, none is lost, and the last balances are the first ones plus what was
// received, minus what was given, minus network fees.
import { spawn, spawnSync } from "node:child_process";
import { openSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const [hub, dirA, portA, dirB, portB, mode, ...rest] = process.argv.slice(2);
const AT_ONCE = Number(process.env.SOAK_AT_ONCE ?? 3);
const password = "essai-sans-valeur-7";
let seed = Number(process.env.SOAK_SEED ?? (Date.now() % 1e9)) >>> 0;
console.log(`seed ${seed}`);
const random = (n) => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return Math.floor((seed / 2 ** 32) * n); };
const started = Date.now();
const log = (...x) => console.log(`${((Date.now() - started) / 1000).toFixed(0)}s`, ...x);
const sleep = (ms) => new Promise((r) => { setTimeout(r, ms); });
const AMOUNT = { bitcoin: 0.05, litecoin: 0.1, dogecoin: 100, zcash: 0.02, "bitcoin-cash": 0.05, pearl: 0.1, ethereum: 0.05, solana: 0.1 };
const CHAINS = process.env.SOAK_CHAINS?.split(",") ?? Object.keys(AMOUNT);
const link = Buffer.from(JSON.stringify({ h: "127.0.0.1", p: Number(process.env.GPUBNB_GATE ?? 7400), t: readFileSync(join(hub, "token"), "utf8").trim(),
  g: readFileSync(join(hub, "guardian.pub"), "utf8").trim(), w: JSON.parse(process.env.GPUBNB_OTHER_GUARDIANS ?? "[]") })).toString("base64url");

const user = (name, dir, port) => {
  const base = `http://127.0.0.1:${port}`;
  const u = { name, dir, port,
    post: async (path, body = {}) => {
      const r = await fetch(base + path, { method: "POST", body: JSON.stringify(body), headers: { Origin: base, "X-GPUbnb-Exchange": "1" } });
      const v = await r.json();
      if (!r.ok) throw new Error(`${name} ${path}: ${v.error}`);
      return v;
    },
    state: async () => {
      const s = await (await fetch(`${base}/api/state`)).json();
      if (s.vault === "new") await u.post("/api/vault/create", { password });
      if (s.vault === "locked") await u.post("/api/vault/unlock", { password });
      return s;
    } };
  return u;
};
const [a, b] = [user("A", dirA, portA), user("B", dirB, portB)];
const until = async (what, seconds, test) => {
  const end = Date.now() + seconds * 1000;
  for (let last = ""; ; await sleep(1000)) {
    try { const v = await test(); if (v) return v; } catch (e) { last = e.message; }
    if (Date.now() > end) throw new Error(`timeout: ${what} ${last}`);
  }
};
const whole = (s, c) => { const x = s.balances?.[c]; if (!x?.ok) throw new Error(`${c}: no balance`); return BigInt(x.free) + BigInt(x.pending); };
const restless = async (chains) => { // balances once nothing moves any more
  let before;
  return until("still balances", 180, async () => {
    const now = await Promise.all([a, b].map(async (u) => { const s = await u.state(); return Object.fromEntries(chains.map((c) => [c, String(whole(s, c))])); }));
    const same = JSON.stringify(now) === JSON.stringify(before);
    before = now;
    if (!same) await sleep(4000);
    return same && now;
  });
};

const wanted = mode === "all" ? (rest.length ? rest.map((x) => x.split(":")) : CHAINS.flatMap((x) => CHAINS.filter((y) => y !== x).map((y) => [x, y]))) : [];
const chains = mode === "all" ? [...new Set(wanted.flat())] : CHAINS;
await Promise.all([a, b].map(async (u) => {
  const s = await until("page", 30, u.state);
  if (!s.account) await u.post("/api/account", { name: `Endurance ${u.name}` });
  if (!s.linked) await u.post("/api/link", { code: link });
  await Promise.all(chains.map(async (c) => {
    for (let i = 0; i < 2; i += 1) { // two coins: the change of one swap does not hold up the next one
      const before = await until(`wallet ${c}`, 60, async () => whole(await u.state(), c) + 1n);
      await until(`faucet ${c}`, 60, () => u.post("/api/faucet", { chain: c }).then(() => true));
      await until(`${u.name} ${c}`, 120, async () => whole(await u.state(), c) + 1n > before);
    }
  }));
}));
const first = await restless(chains);
log("funded", JSON.stringify(first));

const swaps = [];
let kills = 0;
let refusals = 0;
async function one([give, want], [maker, taker]) {
  const swap = { give, want, maker: maker.name };
  const get = (u) => until("state", 60, u.state);
  const { digest } = await maker.post("/api/offer", { give, giveAmount: String(AMOUNT[give]), want, wantAmount: String(AMOUNT[want]), hours: 1 });
  await until("offer seen", 90, async () => (await taker.state()).offers.some((o) => o.digest === digest && !o.mine));
  const { id } = await until("accepted", 60, () => taker.post("/api/accept", { digest, plan: "rapide" }));
  await until("asked", 90, async () => (await maker.state()).deals.some((d) => d.id === id && d.status === "TO_CONFIRM"));
  await until("confirmed", 60, async () => (await maker.state()).swaps.some((x) => x.id === id) || (await maker.post("/api/confirm", { id }), true));
  await until("started", 90, async () => (await Promise.all([get(maker), get(taker)])).every((s) => s.swaps?.some((x) => x.id === id)));
  Object.assign(swap, { id, at: Date.now() });
  swaps.push(swap);
  const end = await until(`${give}:${want} done`, 3600, async () => {
    const both = await Promise.all([maker, taker].map(async (u) => (await u.state()).swaps?.find((x) => x.id === id)));
    return both.every((x) => x?.phase === "done") && both;
  });
  swap.states = end.map((x) => x.state);
  swap.seconds = Math.round((Date.now() - swap.at) / 1000);
  log(`${maker.name} ${give}:${want}`, swap.states.join("/"), `${swap.seconds}s`);
}

const down = (u) => { for (const p of [`server.mjs ${u.dir} ${u.port}$`, `vault.py ${u.dir}/vault$`, `wallet.py ${u.dir} ${u.dir}/hub.json$`]) spawnSync("pkill", ["-9", "-f", p]); };
const up = (u) => { const out = openSync(`${u.dir}.log`, "a"); spawn(process.execPath, [fileURLToPath(new URL("../agent/server.mjs", import.meta.url)), u.dir, String(u.port)], { detached: true, stdio: ["ignore", out, out] }).unref(); };
let over = false;
async function trouble() {
  while (!over) {
    await sleep(60_000 + random(90_000));
    if (over) break;
    const who = [[a], [b], [a, b]][random(3)];
    const seconds = 2 + random(25);
    log(`power cut of ${who.map((u) => u.name).join(" and ")}, ${seconds}s`);
    who.forEach(down); kills += 1;
    await sleep(seconds * 1000);
    who.forEach(up);
  }
}

const failures = [];
let next;
if (mode === "all") {
  const left = [...wanted];
  next = () => { const x = left.shift(); return x && [x, [a, b]]; };
} else {
  const end = Date.now() + Number(rest[0]) * 60_000;
  next = () => { if (Date.now() > end) return null; const x = CHAINS[random(CHAINS.length)]; const y = CHAINS.filter((c) => c !== x)[random(CHAINS.length - 1)]; return [[x, y], random(2) ? [a, b] : [b, a]]; };
}
const disturbed = mode === "all" ? null : trouble();
await Promise.all(Array.from({ length: AT_ONCE }, async () => {
  for (let job = next(); job; job = next()) {
    for (let tries = 1; ; tries += 1) {
      try { await one(...job); break; } catch (e) {
        const begun = swaps.find((s) => !s.states && e.message.includes(`${s.give}:${s.want} done`));
        if (begun || (mode === "all" && tries >= 20)) { failures.push(`${job[0].join(":")} ${e.message}`); log("FAIL", failures.at(-1)); break; }
        refusals += 1; // nothing was started: the wallet waits for its change, a guardian is being checked, a computer is off
        log("not started", job[0].join(":"), e.message.slice(0, 200));
        await sleep(8000);
        if (mode !== "all") break;
      }
    }
  }
}));
over = true;
await disturbed;
// What was confirmed on one side while the answer was lost is finished too.
const all = await until("every swap over", 3600, async () => { const s = await Promise.all([a.state(), b.state()]); return s.every((x) => x.swaps && x.swaps.every((y) => y.phase === "done")) && s; });
const last = await restless(chains);
const limits = all[0].limits;
for (const [i, u] of [a, b].entries()) {
  for (const c of chains) {
    let [due, fees] = [BigInt(first[i][c]), 0n];
    for (const s of all[i].swaps) {
      if (!["settled", "refunded", "unexposed"].includes(s.state)) failures.push(`${u.name} ${s.id.slice(0, 8)} ended ${s.state}`);
      const other = all[1 - i].swaps.find((x) => x.id === s.id);
      if ((s.state === "settled") !== (other?.state === "settled")) failures.push(`${s.id.slice(0, 8)}: ${s.state} for one, ${other?.state} for the other`);
      if (s.state === "settled" && s.give.chain === c) due -= BigInt(s.give.amount);
      if (s.state === "settled" && s.get.chain === c) due += BigInt(s.get.amount);
      if ([s.give.chain, s.get.chain].includes(c)) fees += 10n * (BigInt(limits[c].fees.deposit) + BigInt(limits[c].fees.spend));
    }
    const off = BigInt(last[i][c]) - due;
    if (off > 0n || off < -fees) failures.push(`${u.name} ${c}: ${last[i][c]} instead of ${due} (fees at most ${fees})`);
  }
}
const count = (x) => all[0].swaps.filter((s) => s.state === x).length;
log(JSON.stringify({ swaps: all[0].swaps.length, settled: count("settled"), refunded: count("refunded"), unexposed: count("unexposed"), kills, refusals, failures, first, last }));
process.exit(failures.length || (mode === "all" && count("settled") < wanted.length) ? 1 : 0);
