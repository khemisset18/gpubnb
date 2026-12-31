// The parts of the application that need no blockchain node. Run with node --test (Linux or WSL).
import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { createServer, request as httpRequest } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { openMessage, writeMessage } from "../messages.mjs";
import { createGateway, invitation } from "../hub/gateway.mjs";
import { askLink, Clients, Pace } from "../link.mjs";
import { asset, createExchangeServer, Exchange, explain, readLink, toAtomic } from "../agent/server.mjs";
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
    assert.match(text, /in clear/);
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

test("another computer is only reached through the certificate of its link code", async (t) => {
  const directory = temporary();
  writeFileSync(join(directory, "guardian.pub"), "ab".repeat(32));
  const gateway = createGateway({ directory, ask: async () => '{"result": 1234567890123456789}' });
  const remote = gateway.remote();
  const port = await listen(remote);
  t.after(() => remote.close());
  const link = readLink(invitation(directory, "PC 2", "127.0.0.1", port));
  assert.deepEqual(await askLink(link, "/node", "{}"), { status: 200, text: '{"result": 1234567890123456789}' });
  // Somebody else answers in its place: the token is never sent.
  const other = temporary();
  const thief = createGateway({ directory: other, ask: async () => '{"result": 1}' }).remote();
  let requests = 0; thief.on("request", () => { requests += 1; });
  const thiefPort = await listen(thief);
  t.after(() => thief.close());
  await assert.rejects(askLink({ ...link, port: thiefPort }, "/node", "{}"), /pas l'ordinateur/);
  assert.equal(requests, 0);
  // In clear, or without knowing who answers: refused before any connection.
  await assert.rejects(askLink({ ...link, host: "192.0.2.1", pin: undefined }, "/node", "{}"), /chiffrée/);
  await assert.rejects(call(port, "/node", { headers: { Authorization: `Bearer ${link.token}` } }), "no plain HTTP on that port");
  // The token of this computer does not work from elsewhere, and an access can be taken back alone.
  const local = readFileSync(join(directory, "token"), "utf8");
  assert.equal((await askLink({ ...link, token: local }, "/node", "{}")).status, 401);
  const third = readLink(invitation(directory, "PC 3", "127.0.0.1", port));
  assert.throws(() => new Clients(directory).invite("PC 3"), /already/);
  new Clients(directory).revoke("PC 2");
  assert.equal((await askLink(link, "/node", "{}")).status, 401);
  assert.equal((await askLink(third, "/node", "{}")).status, 200);
  const files = readdirSync(directory).filter((n) => n !== "token").map((n) => readFileSync(join(directory, n), "utf8")).join();
  assert.ok(!files.includes(link.token) && !files.includes(third.token), "only a hash of each token is kept");
  let last;
  for (let i = 0; i < 12; i += 1) last = await askLink(link, "/node", "{}");
  assert.equal(last.status, 429, "guessing is slowed down");
  assert.equal((await askLink(third, "/node", "{}")).status, 200, "and the others go on");
  const pace = new Pace(1, 2);
  assert.deepEqual([0, 0, 0, 1000].map((at) => pace.take("x", at)), [true, true, false, true]);
});

test("a second guardian is added once, and only if it is the one of its code", async (t) => {
  const [a] = await market(t);
  const other = temporary();
  const key = "cd".repeat(32);
  writeFileSync(join(other, "guardian.pub"), key);
  let says = key;
  const remote = createGateway({ directory: other, ask: async () => JSON.stringify({ result: { guardian: says } }) }).remote();
  const port = await listen(remote);
  t.after(() => remote.close());
  const code = invitation(other, "PC 1", "127.0.0.1", port);
  says = "ef".repeat(32);
  await assert.rejects(a.act("/api/guardian", { code }), /ne répond pas/);
  says = key;
  await a.act("/api/guardian", { code });
  assert.equal(a.link.guardians[0].guardian, key);
  assert.equal(a.link.needed, 2, "from now on both are needed");
  await a.act("/api/guardian", { code }); // its computer changed address: replaced, not counted twice
  assert.deepEqual([a.link.guardians.length, a.link.needed], [1, 2]);
  a.askWallet = async () => ({ value: [{ phase: "run" }] });
  await assert.rejects(a.act("/api/guardian/remove", { guardian: key }), /échange est en cours/);
  a.askWallet = async () => ({ value: [] });
  await a.act("/api/guardian/remove", { guardian: key });
  assert.deepEqual([a.link.guardians, a.link.needed], [[], 1]);
});

test("a forgotten wallet locks by itself, never during a swap", async () => {
  let [vault, phase, killed] = ["ready", "run", 0];
  const u = new Exchange(temporary(), { hub: async () => { throw new Error("off"); }, vault: async () => ({ state: vault }), wallet: async () => ({ value: [{ phase }] }) });
  u.createAccount("Testeur");
  u.link = { host: "127.0.0.1", port: 1, token: "x".repeat(20) };
  u.children = [{ kill: () => { killed += 1; vault = "locked"; } }];
  const later = Date.now() + 16 * 60_000;
  assert.equal(await u.lockWhenIdle(), false, "just used");
  assert.equal(await u.lockWhenIdle(later), false, "a swap runs");
  phase = "done";
  u.deals = { x: { status: "REQUESTED" } };
  assert.equal(await u.lockWhenIdle(later), false, "an answer is expected");
  u.deals = {};
  assert.equal(await u.lockWhenIdle(later), true);
  assert.equal(killed, 1);
});

test("a damaged file is put aside and the program starts", () => {
  const directory = temporary();
  for (const name of ["deals.json", "book.json", "outbox.json", "cursor.json"]) writeFileSync(join(directory, name), "{");
  const u = new Exchange(directory, { wallet: async () => ({ value: {} }) });
  assert.deepEqual(u.damaged.sort(), ["book.json", "cursor.json", "deals.json", "outbox.json"]);
  assert.equal(readdirSync(directory).filter((n) => n.includes(".damaged-")).length, 4);
});

test("the reasons of a stop are said in plain words", () => {
  assert.equal(explain("suspended for safety: all guardian: x is off; bitcoin fees: the network asks 9"),
    "Paire suspendue par sécurité : Un gardien nécessaire ne répond pas ou n'a plus de pièces pour les frais. Les frais de réseau sont trop élevés en ce moment. Rien n'est engagé. Vos échanges en cours continuent.");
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

test("outside payment binds the account, mode and deadline before asking the wallet", async () => {
  const calls = [];
  const u = new Exchange(temporary(), { wallet: async r => { calls.push(r); return { value: { attempt: "1".repeat(32) } }; } });
  u.createAccount("Alice");
  const { PROFILE, REAL } = await import("../agent/server.mjs");
  const req = { id: "2".repeat(32), account: u.account.maker.slice(8, 20), profile: PROFILE, realFunds: REAL,
    payer: "payer", expected: { chain: "pearl", to: "test", amount: "1", before: Math.floor(Date.now()/1000) + 60 } };
  for (const bad of [{ account: "changed" }, { realFunds: !REAL }, { profile: "other" }, { expected: { ...req.expected, before: 1 } }]) {
    await assert.rejects(u.act("/api/begin-payment", { ...req, ...bad }));
  }
  assert.equal(calls.length, 0);
  const { attempt } = await u.act("/api/begin-payment", req);
  assert.equal(calls[0].op, "begin-payment");
  await u.act("/api/refused-payment", { id: req.id, attempt });
  assert.equal(calls[1].op, "refused-payment");
});

test("Trust QR requires the real local profile and the correct contract format before reservation", async () => {
  const calls = [];
  const u = new Exchange(temporary(), { wallet: async r => { calls.push(r); return { value: { attempt: "1".repeat(32) } }; } });
  u.createAccount("Alice");
  const { PROFILE, REAL } = await import("../agent/server.mjs");
  const req = { id:"2".repeat(32), account:u.account.maker.slice(8,20), profile:PROFILE, realFunds:REAL, payer:"trust-qr" };
  for (const [chain, outputScript] of [["dogecoin","a914"+"42".repeat(20)+"87"],["litecoin","0020"+"43".repeat(32)]]) {
    const expected = { chain, outputScript, amount:"1", to:"fixture", before:Math.floor(Date.now()/1000)+60 };
    for (const bad of [{ payer:"other" }, { expected:{...expected,outputScript:"00"} }, { expected:{...expected,data:"extra"} }])
      await assert.rejects(u.act("/api/begin-payment",{...req,expected,...bad}));
    if (REAL) {
      await u.act("/api/begin-payment",{...req,expected});
      assert.equal(calls.at(-1).expected.outputScript,outputScript);
    } else await assert.rejects(u.act("/api/begin-payment",{...req,expected}));
  }
  assert.equal(calls.length,REAL ? 2 : 0);
});
