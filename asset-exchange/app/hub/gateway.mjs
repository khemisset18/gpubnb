#!/usr/bin/env node
// Door of the hub: node requests, shared order book and signed messages. TEST MODE, coins without value.
//
//   node gateway.mjs <directory> [port] [host]
//
// Every request needs the token of <directory>/token (in the link code given to PC 2). The hub is not trusted with
// anything else: offers and messages are signed by their authors and checked again by whoever receives them, and the
// terms of a swap are recomputed by both wallets.
import { createServer } from "node:http";
import { connect } from "node:net";
import { randomBytes, timingSafeEqual, createHash } from "node:crypto";
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createOfferBook } from "../../core/src/p2p-offer-book.mjs";
import { openMessage } from "../messages.mjs";

const MAX_BODY = 8 * 1024 * 1024;
const MAX_MAIL = 5000;

export function askSocket(path, request, timeout = 90_000) {
  return new Promise((resolve, reject) => {
    const socket = connect(path);
    let text = "";
    socket.setEncoding("utf8");
    socket.setTimeout(timeout, () => socket.destroy(new Error("no answer")));
    socket.once("connect", () => socket.write(`${JSON.stringify(request)}\n`));
    socket.on("data", (chunk) => { text += chunk; });
    socket.once("error", reject);
    socket.once("end", () => { try { resolve(JSON.parse(text)); } catch { reject(new Error("unreadable answer")); } });
  });
}

export function readBody(request, limit = MAX_BODY) {
  return new Promise((resolve, reject) => {
    const parts = [];
    let size = 0;
    request.on("data", (chunk) => {
      size += chunk.length;
      if (size > limit) { reject(new Error("request too large")); request.destroy(); } else parts.push(chunk);
    });
    request.once("end", () => { try { resolve(JSON.parse(Buffer.concat(parts).toString("utf8") || "{}")); } catch (e) { reject(e); } });
    request.once("error", reject);
  });
}

export function saveJson(path, value) {
  writeFileSync(`${path}.tmp`, JSON.stringify(value), { mode: 0o600 });
  renameSync(`${path}.tmp`, path);
}

export function createGateway({ directory, ask = (r) => askSocket(join(directory, "hub.sock"), r) }) {
  const tokenPath = join(directory, "token");
  if (!existsSync(tokenPath)) writeFileSync(tokenPath, randomBytes(24).toString("base64url"), { mode: 0o600 });
  const digest = (x) => createHash("sha256").update(x).digest();
  const token = digest(`Bearer ${readFileSync(tokenPath, "utf8").trim()}`);
  const boardPath = join(directory, "board.json");
  const board = existsSync(boardPath) ? JSON.parse(readFileSync(boardPath, "utf8")) : {};
  const yesterday = Date.now() - 86_400_000;
  const book = createOfferBook();
  book.merge({ offers: (board.offers ?? []).filter((e) => e.offer.expiryUnixMs > yesterday), cancellations: board.cancellations });
  let mail = board.mail ?? [];
  let next = board.next ?? 1;
  const save = () => saveJson(boardPath, { ...book.export(), mail, next });

  function sync(body) {
    const before = book.stateDigest();
    const rejected = book.merge({ offers: body.offers, cancellations: body.cancellations });
    let added = 0;
    for (const env of (body.mail ?? []).slice(0, 50)) {
      openMessage(env); // throws when the signature is not the author's
      if (mail.some((m) => m.env.signature === env.signature)) continue;
      mail.push({ seq: next, env });
      next += 1;
      added += 1;
    }
    mail = mail.slice(-MAX_MAIL);
    const now = book.stateDigest();
    if (added || now !== before) save();
    return { digest: now, rejected, next, book: body.digest === now ? null : book.export(),
      mail: mail.filter((m) => m.seq > (body.after ?? 0) && m.env.message.to === body.me).slice(0, 200) };
  }

  const server = createServer(async (request, response) => {
    const send = (status, value) => {
      const text = JSON.stringify(value);
      response.writeHead(status, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(text) });
      response.end(text);
    };
    try {
      if (!timingSafeEqual(digest(request.headers.authorization ?? ""), token)) return send(401, { error: "bad link code" });
      if (request.method !== "POST") return send(405, { error: "POST only" });
      const body = await readBody(request);
      if (request.url === "/sync") return send(200, sync(body));
      if (request.url === "/node") {
        const reply = await ask(body);
        return send(reply.error ? 422 : 200, reply);
      }
      return send(404, { error: "unknown address" });
    } catch (error) {
      return send(502, { error: String(error.message).slice(0, 300) });
    }
  });
  server.requestTimeout = 120_000;
  return server;
}

if (process.argv[1]?.endsWith("gateway.mjs")) {
  const [directory, port = "7400", host = "127.0.0.1"] = process.argv.slice(2);
  createGateway({ directory }).listen(Number(port), host, () => console.log(`ready on ${host}:${port}`));
}
