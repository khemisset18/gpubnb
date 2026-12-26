// The parts of the application that need no blockchain node. Run with node --test (Linux or WSL).
import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { createServer, request as httpRequest } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { openMessage, writeMessage } from "../messages.mjs";
import { createGateway } from "../hub/gateway.mjs";
import { asset, createExchangeServer, Exchange, readLink, toAtomic } from "../agent/server.mjs";
import { generateMakerKey } from "../../wallet-agent/p2p-book-signer.mjs";

const temporary = () => mkdtempSync(join(tmpdir(), "gpubnb-app-"));
const listen = (server) => new Promise((r) => { server.listen(0, "127.0.0.1", () => r(server.address().port)); });
const call = (port, path, { headers = {}, body = "{}", method = "POST" } = {}) => new Promise((resolve, reject) => {
  const r = httpRequest({ host: "127.0.0.1", port, path, method, headers }, (a) => {
    let text = ""; a.on("data", (c) => { text += c; }); a.on("end", () => resolve({ status: a.statusCode, text, headers: a.headers }));
  });
  r.on("error", reject); r.end(method === "GET" ? undefined : body);
});

test("amounts are converted exactly, or refused", () => {
  assert.equal(toAtomic("1,5", "litecoin"), "150000000");
  assert.equal(toAtomic("1.234567890123456789", "ethereum"), "1234567890123456789");
  for (const bad of ["0", "-1", "1e3", "", "0,123456789", "abc", "1,2,3"]) assert.throws(() => toAtomic(bad, "litecoin"));
});

test("a message is only accepted from its author, unmodified", () => {
  const [a, b] = [generateMakerKey(), generateMakerKey()];
  const env = writeMessage({ from: a.maker, to: b.maker, kind: "TAKE", id: "ab".repeat(16), body: "{}" }, a.signingKeyPem);
  assert.equal(openMessage(env).kind, "TAKE");
  assert.throws(() => openMessage({ ...env, message: { ...env.message, body: "{\"x\":1}" } }));
  assert.throws(() => openMessage(writeMessage({ from: a.maker, to: b.maker, kind: "TAKE", id: "ab".repeat(16), body: "{}" }, b.signingKeyPem)));
});

test("the gateway wants its token and never rounds a number", async (t) => {
  const directory = temporary();
  let seen;
  const server = createGateway({ directory, ask: async (text) => { seen = text; return '{"result": 1234567890123456789}'; } });
  const port = await listen(server);
  t.after(() => server.close());
  const headers = { Authorization: `Bearer ${readFileSync(join(directory, "token"), "utf8")}` };
  assert.equal((await call(port, "/node")).status, 401);
  assert.equal((await call(port, "/node", { headers: { Authorization: "Bearer x" } })).status, 401);
  const answer = await call(port, "/node", { headers, body: '{"op":"x","amount":1234567890123456789}' });
  assert.equal(answer.text, '{"result": 1234567890123456789}');
  assert.match(seen, /1234567890123456789/);
});

test("the page refuses other web sites and foreign host names", async (t) => {
  const exchange = new Exchange(temporary());
  const probe = createServer(); const port = await listen(probe); await new Promise((r) => { probe.close(r); });
  const server = createExchangeServer(exchange, port);
  await new Promise((r) => { server.listen(port, "127.0.0.1", r); });
  t.after(() => server.close());
  const good = { Host: `127.0.0.1:${port}`, Origin: `http://127.0.0.1:${port}`, "X-GPUbnb-Exchange": "1" };
  const body = '{"name":"Testeur"}';
  for (const headers of [{ ...good, Origin: "https://evil.example" }, { ...good, Host: "evil.example" }, { ...good, "X-GPUbnb-Exchange": "0" }]) {
    assert.equal((await call(port, "/api/account", { headers, body })).status, 403);
  }
  assert.equal(exchange.account, null);
  assert.equal((await call(port, "/api/account", { headers: good, body })).status, 200);
  const state = await call(port, "/api/state", { headers: { Host: good.Host }, method: "GET" });
  assert.ok(!/PRIVATE KEY|signingKey|token/.test(state.text), "no secret reaches the page");
  assert.equal(JSON.parse(state.text).realFunds, false);
});

const codeOf = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
const run = (args) => new Promise((resolve) => {
  const child = spawn(process.execPath, args, { stdio: ["ignore", "ignore", "pipe"] });
  let text = ""; child.stderr.on("data", (c) => { text += c; });
  child.once("exit", (status) => resolve({ status, text }));
});

test("nothing links this computer to another one in clear", async (t) => {
  const good = { h: "127.0.0.1", p: 7400, t: "x".repeat(20), g: "ab".repeat(32) };
  assert.deepEqual(readLink(codeOf(good)), { host: "127.0.0.1", port: 7400, token: good.t, guardian: good.g });
  const second = { h: "localhost", p: 7401, t: "y".repeat(20), g: "cd".repeat(32) };
  assert.equal(readLink(codeOf({ ...good, w: [second] })).guardians[0].guardian, second.g);
  for (const h of ["192.168.1.20", "0.0.0.0", "example.org", "127.0.0.1.example.org"]) {
    assert.throws(() => readLink(codeOf({ ...good, h })), /ne serait pas chiffrée/);
    assert.throws(() => readLink(codeOf({ ...good, w: [{ ...second, h }] })), /ne serait pas chiffrée/);
  }
  assert.throws(() => readLink(codeOf({ ...good, g: undefined })), /ancien/, "the guardian is unknown");
  assert.throws(() => readLink(codeOf({ ...good, w: [{ ...second, g: good.g }] })), /deux fois/);
  const u = new Exchange(temporary()); // a link file written by an earlier version
  u.createAccount("Testeur");
  u.link = { host: "192.0.2.1", port: 7401, token: "x".repeat(20) };
  await u.sync();
  assert.match(u.hubState.problem, /ne serait pas chiffrée/);
  const gateway = fileURLToPath(new URL("../hub/gateway.mjs", import.meta.url));
  for (const host of ["0.0.0.0", "192.168.1.20", "::"]) {
    const { status, text } = await run([gateway, temporary(), "0", host]);
    assert.equal(status, 2);
    assert.match(text, /not encrypted/);
  }
  const directory = temporary();
  const server = createGateway({ directory, ask: async () => '{"result": 1}' });
  const port = await listen(server);
  t.after(() => server.close());
  const headers = { Authorization: `Bearer ${readFileSync(join(directory, "token"), "utf8")}` };
  assert.equal((await call(port, "/node", { headers })).status, 200, "the local link still works");
  assert.equal((await call(port, "/node", { headers: { ...headers, Host: "evil.example" } })).status, 403);
  assert.equal((await call(port, "/node", { headers: { ...headers, Origin: "https://evil.example" } })).status, 403);
});

test("an order needs its number, and keeps the network, the amount and the fee the user has seen", async (t) => {
  const [a] = await market(t);
  const order = { chain: "litecoin", to: "x", amount: "5", fee: "2", network: "regtest", order: "ab".repeat(16), password: "p" };
  await a.act("/api/send", order);
  assert.deepEqual(a.asked.at(-1), { op: "send", ...order });
  for (const bad of [undefined, "", "AB".repeat(16), "ab"]) {
    await assert.rejects(a.act("/api/send", { ...order, order: bad }), /Numéro/);
    await assert.rejects(a.act("/api/order", { order: bad }), /Numéro/);
  }
  await a.act("/api/order", { order: order.order });
  assert.deepEqual(a.asked.at(-1), { op: "order", order: order.order });
});

// Two users joined by a gateway; wallets are simulated and record what they are asked.
async function market(t) {
  const directory = temporary();
  const gateway = createGateway({ directory, ask: async () => '{"result": {"chains": {}}}' });
  const port = await listen(gateway);
  t.after(() => gateway.close());
  const link = codeOf({ h: "127.0.0.1", p: port, t: readFileSync(join(directory, "token"), "utf8"), g: "ab".repeat(32) });
  const users = [];
  for (const name of ["Alice", "Bob"]) {
    const asked = [];
    const u = new Exchange(temporary(), { wallet: async (r) => {
      const request = typeof r === "string" ? JSON.parse(r) : r;
      asked.push(request);
      if (u.refuse === request.op) throw new Error("no");
      if (request.op === "identity") return { value: { public: `02${"11".repeat(32)}`, accounts: {} } };
      return { value: {}, raw: '{"longAmount": 1234567890123456789}' };
    } });
    u.startWallet = () => {};
    u.createAccount(name);
    await u.setLink(link);
    u.asked = asked;
    users.push(u);
  }
  return users;
}
const offer = { give: "ethereum", giveAmount: "1.234567890123456789", want: "litecoin", wantAmount: "2", hours: 1 };
const rounds = async (...users) => { for (let i = 0; i < 3; i += 1) for (const u of users) await u.sync(); };
const ops = (u) => u.asked.map((r) => r.op);

test("offer, acceptance, confirmation: each wallet starts once and only after agreement", async (t) => {
  const [a, b] = await market(t);
  const { digest } = await a.publish(offer);
  await rounds(a, b);
  const { id } = await b.accept({ digest, plan: "rapide" });
  await rounds(a, b);
  assert.equal(a.deals[id].status, "TO_CONFIRM");
  assert.ok(!ops(a).includes("start") && !ops(b).includes("start"), "nothing starts before the maker confirms");
  await a.confirm({ id });
  await rounds(a, b);
  assert.equal(ops(a).filter((o) => o === "start").length, 1);
  assert.equal(ops(b).filter((o) => o === "start").length, 1);
  assert.ok(ops(b).indexOf("check-terms") < ops(b).indexOf("start"), "the taker checks the terms first");
  assert.equal(a.book.liveOffers().length, 0, "one offer, one swap");
  assert.match(a.deals[id].terms, /1234567890123456789/);
});

test("terms refused by the taker's wallet start nothing", async (t) => {
  const [a, b] = await market(t);
  const { digest } = await a.publish(offer);
  await rounds(a, b);
  const { id } = await b.accept({ digest, plan: "rapide" });
  await rounds(a, b);
  b.refuse = "check-terms";
  await a.confirm({ id });
  await rounds(a, b);
  assert.equal(b.deals[id].status, "REFUSED");
  assert.equal(a.deals[id].status, "DECLINED");
  assert.ok(!ops(a).includes("start") && !ops(b).includes("start"));
});

test("a late agreement and a withdrawn offer start nothing", async (t) => {
  const [a, b] = await market(t);
  const { digest } = await a.publish(offer);
  await rounds(a, b);
  const { id } = await b.accept({ digest, plan: "rapide" });
  a.withdraw(digest);
  await rounds(a, b);
  assert.equal(a.deals[id], undefined);
  assert.equal(b.deals[id].status, "DECLINED");
  await assert.rejects(b.accept({ digest, plan: "rapide" }), /plus disponible/);
});

test("suspended pairs and hostile offers cannot be published", async (t) => {
  const [a] = await market(t);
  await assert.rejects(a.publish({ ...offer, want: "monero", wantAmount: "1" }), /n'est pas proposée/);
  await assert.rejects(a.publish({ ...offer, want: "ethereum" }));
  await assert.rejects(a.publish({ ...offer, hours: 1000 }));
  assert.throws(() => readLink("n'importe quoi"));
  assert.equal(asset("bitcoin").networkId, "regtest");
});

test("everything survives a restart of the program", async (t) => {
  const [a] = await market(t);
  await a.publish(offer);
  const again = new Exchange(a.dir, { wallet: async () => ({ value: {} }) });
  assert.equal(again.book.liveOffers().length, 1);
  assert.equal(again.account.maker, a.account.maker);
});

test("a locked wallet shows nothing, and cannot be locked during a swap", async () => {
  const link = { host: "127.0.0.1", port: 1, token: "x".repeat(20) };
  let [vault, phase, killed] = ["locked", "run", 0];
  const u = new Exchange(temporary(), { hub: async () => { throw new Error("off"); }, vault: async () => ({ state: vault }),
    wallet: async (r) => ({ value: r.op === "swaps" ? [{ phase }] : {} }) });
  u.createAccount("Testeur");
  u.link = link;
  u.children = [{ kill: () => { killed += 1; vault = "locked"; } }];
  const s = await u.state();
  assert.equal(s.vault, "locked");
  assert.equal(s.balances, undefined);
  vault = "ready";
  await assert.rejects(u.act("/api/vault/lock", {}), /échange est en cours/);
  phase = "done";
  await u.act("/api/vault/lock", {});
  assert.equal(killed, 1);
});
