#!/usr/bin/env node
// Every coin sent from user A to user B on the laboratory networks, through the interface of the page.
//   node send.mjs <port A> <port B> [chains]      both users linked, open, password "essai-sans-valeur-7"
import { generateKeyPairSync, randomBytes } from "node:crypto";

const [portA, portB, only] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => { setTimeout(r, ms); });
const state = async (port) => (await fetch(`http://127.0.0.1:${port}/api/state`)).json();
const post = async (port, path, body) => {
  const base = `http://127.0.0.1:${port}`;
  const r = await fetch(base + path, { method: "POST", body: JSON.stringify(body), headers: { Origin: base, "X-GPUbnb-Exchange": "1" } });
  return { ok: r.ok, ...(await r.json()) };
};
const total = (b) => BigInt(b.free) + BigInt(b.pending);
const until = async (what, test) => {
  for (const end = Date.now() + 75_000; ;) {
    const v = await test().catch(() => null);
    if (v) return v;
    if (Date.now() > end) throw new Error(`timeout: ${what}`);
    await sleep(700);
  }
};
const need = (ok, text) => { if (!ok) throw new Error(text); };
const newSolana = () => {
  let n = BigInt(`0x${generateKeyPairSync("ed25519").publicKey.export({ type: "spki", format: "der" }).subarray(-32).toString("hex")}`);
  let text = "";
  for (; n; n /= 58n) text = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"[Number(n % 58n)] + text;
  return text;
};
const AMOUNT = { ethereum: "0,5", solana: "0,5", dogecoin: "50", zcash: "0,02" };

async function one(chain) {
  await post(portA, "/api/faucet", { chain });
  const read = async (port) => { const b = (await state(port)).balances[chain]; return b?.ok && b; };
  await until(`${chain} coins`, async () => { const b = await read(portA); return b && BigInt(b.free) > 0n && b.pending === "0"; });
  const b0 = await until(chain, () => read(portB));
  const order = { chain, to: b0.receive, amount: AMOUNT[chain] ?? "0,1" };
  const quote = await post(portA, "/api/quote", order);
  need(quote.ok, `${chain} quote: ${quote.error}`);
  const unused = { ethereum: `0x${randomBytes(20).toString("hex")}`, solana: newSolana() }[chain];
  if (unused) need((await post(portA, "/api/quote", { ...order, to: unused })).doubt === true, `${chain}: unused address not announced`);
  const send = { chain, to: order.to, amount: quote.amount, fee: quote.fee, network: quote.network, order: randomBytes(16).toString("hex"), password: "essai-sans-valeur-7" };
  need(!(await post(portA, "/api/send", { ...send, password: "wrong-password-9" })).ok, `${chain}: sent without the password`);
  need(!(await post(portA, "/api/send", { ...send, to: order.to.slice(0, -2) })).ok, `${chain}: cut address accepted`);
  need(!(await post(portA, "/api/send", { ...send, amount: "9".repeat(29) })).ok, `${chain}: more than owned`);
  need(!(await post(portA, "/api/send", { ...send, network: "mainnet" })).ok, `${chain}: another network accepted`);
  need((await post(portA, "/api/order", { order: send.order })).state === "none", `${chain}: signed by a refused order`);
  const [done, twice] = await Promise.all([send, send].map((x) => post(portA, "/api/send", x))); // a double click
  need(done.ok && done.state === "sent", `${chain} send: ${JSON.stringify(done)}`);
  const later = await post(portA, "/api/send", send); // the answer was lost: the page asks again
  const asked = await post(portA, "/api/order", { order: send.order });
  need([twice, later, asked].every((x) => x.ok && x.txid === done.txid), `${chain}: one order, several payments`);
  need(!(await post(portA, "/api/send", { ...send, amount: String(BigInt(send.amount) + 1n) })).ok, `${chain}: an order changed`);
  await until(`${chain} received`, async () => { const b = await read(portB); return b && total(b) - total(b0) === BigInt(quote.amount); });
  await sleep(4000);
  need(total(await until(chain, () => read(portB))) - total(b0) === BigInt(quote.amount), `${chain}: paid twice`);
  if (process.env.SEND_AGAIN) { // the user wants a second payment, exactly the same
    const next = await until(`${chain} second quote`, async () => { const q = await post(portA, "/api/quote", order); return q.ok && q; });
    need(next.similar, `${chain}: the second payment is not announced`);
    const more = await until(`${chain} second payment`, async () => { const v = await post(portA, "/api/send", { ...send, fee: next.fee, order: randomBytes(16).toString("hex") }); return v.ok && v; });
    need(more.txid !== done.txid, `${chain}: the second payment is the first one`);
    await until(`${chain} received twice`, async () => { const b = await read(portB); return b && total(b) - total(b0) === 2n * BigInt(quote.amount); });
  }
  await until(`${chain} in the history`, async () => (await state(portA)).sent.some((s) => s.txid === done.txid));
  return `${chain} ${quote.amount} fee<=${quote.fee}`;
}
const chains = only ? only.split(",") : Object.keys((await state(portA)).balances);
const results = await Promise.allSettled(chains.map(one));
for (const r of results) console.log(r.status === "fulfilled" ? `ok   ${r.value}` : `FAIL ${r.reason.message}`);
process.exit(results.every((r) => r.status === "fulfilled") ? 0 : 1);
