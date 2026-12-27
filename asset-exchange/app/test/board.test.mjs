// The book shared by everybody: two people who have nothing in common but its address. Wallets are simulated.
import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createBoard, LIMITS, readClosed } from "../board.mjs";
import { writeAsk, writeMessage } from "../messages.mjs";
import { readBody } from "../hub/gateway.mjs";
import { generateMakerKey, signCancellation, signOffer } from "../../wallet-agent/p2p-book-signer.mjs";
import { createUnsignedOffer } from "../../core/src/offer.mjs";
import { assetKey, createAssetIdentity } from "../../core/src/asset.mjs";
import { freeFeePolicy } from "../../core/src/fee-policy.mjs";

process.env.GPUBNB_NETWORKS = "main-private"; // read by server.mjs when it is loaded
const { Exchange } = await import("../agent/server.mjs");

async function serve(t, board) {
  const seen = { sync: 0, wait: 0, bytes: 0 };
  const server = createServer(async (q, r) => {
    const what = q.url.split("/").at(-1);
    seen[what] += 1;
    let [code, value] = [200, null];
    try { value = await board.now[what](await readBody(q)); } catch (e) { code = 400; value = { error: e.message }; }
    const text = JSON.stringify(value); seen.bytes += text.length;
    r.writeHead(code, { "Content-Type": "application/json" }); r.end(text);
  });
  await new Promise((r) => { server.listen(0, "127.0.0.1", r); });
  t.after(() => { server.closeAllConnections(); server.close(); });
  return { url: `http://127.0.0.1:${server.address().port}/exchange/board`, seen };
}

function person(name, board) {
  const asked = [];
  const u = new Exchange(mkdtempSync(join(tmpdir(), "gpubnb-board-")), { board, wallet: async (r) => {
    const request = typeof r === "string" ? JSON.parse(r) : r;
    asked.push(request.op);
    if (request.op === "identity") return { value: { public: `02${"11".repeat(32)}`, accounts: {} } };
    if (request.op === "safety") return { value: { pairs: {} } };
    return { value: {}, raw: '{"longAmount": 5000000}' };
  } });
  u.createAccount(name);
  u.link = { host: "127.0.0.1", port: 1, token: "x".repeat(20), guardian: name === "Alice" ? "aa".repeat(32) : "bb".repeat(32) }; // each has its own
  return Object.assign(u, { asked });
}
const wanted = { give: "litecoin", giveAmount: "0.05", want: "dogecoin", wantAmount: "60", hours: 1 };
const rounds = async (...users) => { for (let i = 0; i < 3; i += 1) for (const u of users) await u.sync(); };

test("two strangers: an offer on the shared book is seen, taken, confirmed, and starts once on each side", async (t) => {
  const board = { now: createBoard() };
  const { url } = await serve(t, board);
  const [a, b] = [person("Alice", url), person("Bob", url)];
  const { digest } = await a.publish(wanted);
  await rounds(a, b);
  assert.deepEqual([a.hubState, b.hubState], [{ ok: true, problem: null }, { ok: true, problem: null }]);
  const { id } = await b.accept({ digest, plan: "normal" });
  board.now = createBoard({ saved: JSON.parse(JSON.stringify(board.now.export())) }); // the server is restarted in between
  await rounds(b, a);
  assert.equal((await a.state()).asked, 1);
  assert.ok(!a.asked.includes("start"));
  await a.confirm({ id });
  await rounds(a, b);
  for (const u of [a, b]) assert.equal(u.asked.filter((o) => o === "start").length, 1);
  assert.equal(b.book.liveOffers().length, 0, "one offer, one swap");
  board.now = createBoard(); // everything lost by the server: nothing starts twice, live offers come back
  const second = await a.publish(wanted);
  await rounds(a, b);
  assert.ok(b.offer(second.digest));
  for (const u of [a, b]) assert.equal(u.asked.filter((o) => o === "start").length, 1);
});

test("news arrive without asking all the time, and a silent book is said so", async (t) => {
  const board = { now: createBoard() };
  const { url, seen } = await serve(t, board);
  const [a, b] = [person("Alice", url), person("Bob", url)];
  await rounds(a, b);
  const before = seen.sync;
  const waiting = b.pause();
  await new Promise((r) => { setTimeout(r, 2500); });
  assert.equal(seen.sync, before);
  const { digest } = await a.publish(wanted);
  const at = Date.now();
  await a.sync();
  await waiting;
  assert.ok(Date.now() - at < 1000, "told at once");
  await b.sync();
  assert.ok(b.offer(digest));
  const bytes = seen.bytes;
  await b.sync();
  assert.ok(seen.bytes - bytes < 300, "the same book is not sent twice");
  const c = person("Carole", "http://127.0.0.1:9/x");
  await c.sync();
  assert.match(c.hubState.problem, /carnet commun ne répond pas/);
  assert.throws(() => person("Denis", "http://example.org/x"), /https/);
});

const asset = (chainId, assetId, networkId = "mainnet") => createAssetIdentity({ chainId, networkId, assetType: "NATIVE", assetId, decimals: 8 });
let count = 0;
function signed(key, { life = 3_600_000, network = "mainnet" } = {}) {
  const [giveAsset, wantAsset] = [asset("litecoin", "LTC_NATIVE", network), asset("dogecoin", "DOGE_NATIVE", network)];
  count += 1;
  return signOffer(createUnsignedOffer({ offerId: `offer-${String(count).padStart(24, "0")}`, deploymentId: "ae-test-01", maker: key.maker, giveAsset, giveAmountAtomic: "5000000",
    wantAsset, wantAmountAtomic: "6000000000", expiryUnixMs: Date.now() + life, nonce: String(count).padStart(32, "0"), policyEpoch: 0, feePolicy: freeFeePolicy(assetKey(giveAsset)) }), key.signingKeyPem);
}
const ask = (key, at) => writeAsk(key.maker, key.signingKeyPem, at);

test("nobody writes for another, reads the messages of another, or fills the book", () => {
  const board = createBoard();
  const [a, b, c] = [generateMakerKey(), generateMakerKey(), generateMakerKey()];
  assert.throws(() => board.sync({ ask: { ...ask(a), me: b.maker } }), /author/);
  assert.throws(() => board.wait({ ask: { ...ask(a), me: b.maker } }), /author/);
  assert.throws(() => board.sync({ ask: ask(a, Date.now() - 600_000) }), /clock/);
  for (const bad of [signed(a), signed(b, { life: 80 * 3_600_000 }), signed(b, { network: "regtest" }), { ...signed(b), signature: "00".repeat(64) }, null, {}]) {
    assert.equal(board.sync({ ask: ask(b), offers: [bad] }).refused, 1);
  }
  const mine = signed(a);
  assert.equal(board.sync({ ask: ask(a), offers: [mine] }).refused, 0);
  board.sync({ ask: ask(b), cancellations: [signCancellation(mine.offer, a.signingKeyPem)] });
  assert.equal(board.export().cancellations.length, 0, "only the author ends an offer");
  const mail = writeMessage({ from: a.maker, to: b.maker, kind: "TAKE", id: "ab".repeat(16), body: "{}" }, a.signingKeyPem);
  assert.equal(board.sync({ ask: ask(c), mail: [mail] }).refusedMail, 1);
  assert.equal(board.sync({ ask: ask(a), mail: [mail, mail] }).refusedMail, 0);
  assert.equal(board.sync({ ask: ask(c) }).mail.length, 0);
  const got = board.sync({ ask: ask(b) });
  assert.equal(got.mail.length, 1);
  board.sync({ ask: ask(b), epoch: got.epoch, after: got.mail[0].seq });
  assert.equal(board.export().mail.length, 0, "read: no longer kept");
  assert.equal(board.sync({ ask: ask(c), offers: Array.from({ length: 30 }, () => signed(c)) }).refused, 30 - LIMITS.live);
  const many = Array.from({ length: 40 }, () => generateMakerKey());
  for (const k of many) board.sync({ ask: ask(k), offers: Array.from({ length: 10 }, () => signed(k)) });
  assert.equal(board.export().offers.length, LIMITS.offers);
  assert.ok(JSON.stringify(board.export()).length < 900_000);
});

test("what has ended leaves the book, and offers of another network are not shown", () => {
  let now = Date.now();
  const board = createBoard({ now: () => now });
  const a = generateMakerKey();
  const [one, two] = [signed(a), signed(a, { life: 2 * 3_600_000 })];
  board.sync({ ask: ask(a), offers: [one, two], cancellations: [signCancellation(one.offer, a.signingKeyPem)] });
  assert.equal(board.export().cancellations.length, 1);
  now += 3_700_000;
  board.sync({ ask: ask(a, now) });
  assert.deepEqual([board.export().offers.length, board.export().cancellations.length], [1, 0]);
  const u = person("Alice", "off");
  const foreign = u.book.addOffer(signed(a, { network: "regtest" }));
  return assert.rejects(u.accept({ digest: foreign, plan: "normal" }), /autre réseau/);
});

test("a pair closed by the site: nothing new starts, the other pairs go on, and it opens again", async (t) => {
  assert.deepEqual(readClosed(" Solana, litecoin+dogecoin;"), ["solana", "dogecoin+litecoin"]);
  const board = { now: createBoard() };
  const { url } = await serve(t, board);
  const [a, b] = [person("Alice", url), person("Bob", url)];
  const { digest } = await a.publish(wanted);
  await rounds(a, b);
  const { id } = await b.accept({ digest, plan: "normal" });
  await rounds(b, a);
  const again = (closed) => { board.now = createBoard({ saved: JSON.parse(JSON.stringify(board.now.export())), closed: readClosed(closed) }); return rounds(a, b); };
  await again("litecoin+dogecoin");
  await assert.rejects(a.confirm({ id }), /LTC\/DOGE est fermée/);
  await assert.rejects(a.publish(wanted), /fermée/);
  const c = person("Carole", url);
  await rounds(c);
  await assert.rejects(c.accept({ digest, plan: "normal" }), /fermée/);
  assert.ok((await a.publish({ ...wanted, want: "bitcoin", wantAmount: "0.0001" })).digest);
  const k = generateMakerKey();
  assert.equal(board.now.sync({ ask: ask(k), offers: [signed(k)] }).refused, 1, "an older program cannot add one either");
  await again("");
  await a.confirm({ id });
  await a.sync();
  await again("all");
  assert.ok(!b.asked.includes("start"), "agreed, nothing paid yet: it does not start");
  for (const odd of [null, 7, [null, {}], "all"]) { a.seen.closed = odd; a.needOpen("bitcoin", "solana"); }
});
