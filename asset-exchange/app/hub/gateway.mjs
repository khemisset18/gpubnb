#!/usr/bin/env node
// Door of the hub: node requests, shared order book and signed messages. TEST MODE, coins without value.
//
//   node gateway.mjs <directory> [port]                              this computer only, 127.0.0.1
//   node gateway.mjs <directory> <port> --remote <port 2> [address]  and other computers, encrypted, on port 2
//   node gateway.mjs <directory> --invite <name> <address> <port 2>  a link code for one other computer
//   node gateway.mjs <directory> --revoke <name>                     that computer is out at once
//
// Nothing travels in clear to another computer: see link.mjs. Every request needs a token: the one of <directory>/token on
// this computer, one for each client from elsewhere. The hub is not trusted with
// anything else: offers and messages are signed by their authors and checked again by whoever receives them, and the
// terms of a swap are recomputed by both wallets.
import { createServer } from "node:http";
import { createServer as createSecureServer } from "node:https";
import { connect } from "node:net";
import { randomBytes, timingSafeEqual } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createOfferBook } from "../../core/src/p2p-offer-book.mjs";
import { openMessage } from "../messages.mjs";
import { certificate, Clients, hash, LOOPBACK, Pace, pinOf, saveJson, TLS } from "../link.mjs";

const MAX_BODY = 8 * 1024 * 1024;
const MAX_MAIL = 5000;

// Text in, text out: an amount in wei is larger than what a JavaScript number holds, so it is never parsed here.
export function askSocketText(path, request, timeout = 90_000) {
  return new Promise((resolve, reject) => {
    const socket = connect(path);
    let text = "";
    socket.setEncoding("utf8");
    socket.setTimeout(timeout, () => socket.destroy(new Error("no answer")));
    socket.once("connect", () => socket.write(`${request.replaceAll("\n", " ")}\n`));
    socket.on("data", (chunk) => { text += chunk; });
    socket.once("error", reject);
    socket.once("end", () => (text ? resolve(text) : reject(new Error("no answer"))));
  });
}

export function readText(request, limit = MAX_BODY) {
  return new Promise((resolve, reject) => {
    const parts = [];
    let size = 0;
    request.on("data", (chunk) => {
      size += chunk.length;
      if (size > limit) { reject(new Error("request too large")); request.destroy(); } else parts.push(chunk);
    });
    request.once("end", () => resolve(Buffer.concat(parts).toString("utf8") || "{}"));
    request.once("error", reject);
  });
}
export const readBody = async (request, limit) => JSON.parse(await readText(request, limit));

export function createGateway({ directory, ask = (text) => askSocketText(join(directory, "hub.sock"), text) }) {
  const tokenPath = join(directory, "token");
  if (!existsSync(tokenPath)) writeFileSync(tokenPath, randomBytes(24).toString("base64url"), { mode: 0o600 });
  const clients = new Clients(directory);
  const [pace, strangers] = [new Pace(100, 600), new Pace(0.2, 10)];
  const token = hash(`Bearer ${readFileSync(tokenPath, "utf8").trim()}`);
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

  const answer = (remote) => async (request, response) => {
    const send = (status, value) => {
      const text = typeof value === "string" ? value : JSON.stringify(value);
      response.writeHead(status, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(text) });
      response.end(text);
    };
    try {
      // A page of another web site can reach this port under its own name (DNS rebinding): only ours is answered.
      if (request.headers.origin || (!remote && !LOOPBACK.includes(String(request.headers.host ?? "").replace(/:\d+$/, "")))) return send(403, { error: "this computer only" });
      const who = remote ? clients.find(request.headers.authorization) : timingSafeEqual(hash(request.headers.authorization ?? ""), token) && "here";
      if (!who) return strangers.take(request.socket.remoteAddress) ? send(401, { error: "bad link code" }) : send(429, { error: "too many tries" });
      if (remote && !pace.take(who)) return send(429, { error: "too many requests" });
      if (request.method !== "POST") return send(405, { error: "POST only" });
      if (request.url === "/sync") return send(200, sync(await readBody(request)));
      if (request.url === "/node") {
        const reply = await ask(await readText(request));
        return send(reply.startsWith('{"error"') ? 422 : 200, reply);
      }
      return send(404, { error: "unknown address" });
    } catch (error) {
      return send(502, { error: String(error.message).slice(0, 300) });
    }
  };
  const server = createServer(answer(false));
  server.requestTimeout = 120_000;
  // The same book and messages for the other computers, through TLS only.
  server.remote = () => {
    const secured = createSecureServer({ ...certificate(directory), ...TLS }, answer(true));
    secured.requestTimeout = 120_000;
    secured.headersTimeout = 10_000;
    secured.maxConnections = 200;
    return secured;
  };
  return server;
}

// What the user carries to the other computer: where, who (certificate and guardian), and a token of its own.
export function invitation(directory, name, host, port) {
  const { cert } = certificate(directory);
  const guardian = readFileSync(join(directory, "guardian.pub"), "utf8").trim();
  return Buffer.from(JSON.stringify({ h: host, p: Number(port), t: new Clients(directory).invite(name), g: guardian, f: pinOf(cert) })).toString("base64url");
}

if (process.argv[1]?.endsWith("gateway.mjs")) {
  process.umask(0o077);
  const [directory, ...rest] = process.argv.slice(2);
  const stop = (text) => { console.error(text); process.exit(2); };
  if (rest[0] === "--invite" && rest.length === 4) {
    try { console.log(invitation(directory, rest[1], rest[2], rest[3])); } catch (error) { stop(error.message); }
  } else if (rest[0] === "--revoke" && rest.length === 2) {
    try { new Clients(directory).revoke(rest[1]); console.log("revoked"); } catch (error) { stop(error.message); }
  } else {
    const [port = "7400", option, port2] = rest;
    if (option !== undefined && !(option === "--remote" && Number(port2) > 0)) {
      stop("refused: in clear, the gateway only listens on 127.0.0.1. For another computer: --remote <port>, encrypted.");
    }
    const server = createGateway({ directory });
    server.listen(Number(port), LOOPBACK[0], () => {
      if (!port2) { console.log(`ready on ${LOOPBACK[0]}:${port}`); return; }
      server.remote().listen(Number(port2), rest[3] ?? LOOPBACK[0], () => console.log(`ready on ${LOOPBACK[0]}:${port}, and encrypted for other computers on ${port2}`));
    });
  }
}
