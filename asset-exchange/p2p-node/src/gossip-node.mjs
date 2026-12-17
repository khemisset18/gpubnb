import net from "node:net";
import { createOfferBook } from "../../core/src/p2p-offer-book.mjs";

// Network transport for the serverless order book (core/src/p2p-offer-book.mjs).
//
// Every user runs one node. A node listens on a TCP port and connects to peers that the user
// chooses (friends, LAN, any address); GPUbnb runs no server and no default bootstrap list.
// Frames are newline-delimited JSON. The protocol is anti-entropy plus flooding:
//   hello    {t:"hello", v:1, digest}         sent on connect;
//   snapshot {t:"snapshot", offers, cancellations}  sent when the peer's digest differs;
//   offer    {t:"offer", env}                 a signed offer this node has just learned;
//   cancel   {t:"cancel", env}                a signed cancellation this node has just learned.
// A node forwards an item only the first time it learns it, so floods stop by themselves.
// Every item is re-verified by the receiving book (maker signature, free fee policy):
// a peer can only relay what makers really signed. A peer that sends too many invalid items
// or an oversized frame is disconnected.

export const PROTOCOL_VERSION = 1;
export const MAX_FRAME_BYTES = 4 * 1024 * 1024;
export const MAX_INVALID_PER_PEER = 20;
export const MAX_ITEMS_PER_SNAPSHOT = 10_000;

function frame(obj) {
  return `${JSON.stringify(obj)}\n`;
}

export function createGossipNode({ book = createOfferBook(), log = () => {} } = {}) {
  const peers = new Set();
  const seen = new Set();
  const listeners = new Set();
  let server = null;
  const stats = { invalid: 0, forwarded: 0, disconnectedPeers: 0 };

  function emitChange() {
    for (const fn of listeners) fn();
  }

  function broadcast(obj, except) {
    const line = frame(obj);
    for (const p of peers) if (p !== except && !p.socket.destroyed) p.socket.write(line);
  }

  // Returns true when the item was new to this node.
  function ingestOffer(env, from) {
    const digest = book.addOffer(env); // throws on an invalid item
    const key = `o:${digest}`;
    if (seen.has(key)) return false;
    seen.add(key);
    stats.forwarded += 1;
    broadcast({ t: "offer", env }, from);
    emitChange();
    return true;
  }

  function ingestCancel(env, from) {
    const digest = book.addCancellation(env);
    const key = `c:${digest}`;
    if (seen.has(key)) return false;
    seen.add(key);
    stats.forwarded += 1;
    broadcast({ t: "cancel", env }, from);
    emitChange();
    return true;
  }

  function penalise(peer, why) {
    peer.invalid += 1;
    stats.invalid += 1;
    log(`peer ${peer.label}: ${why}`);
    if (peer.invalid > MAX_INVALID_PER_PEER) dropPeer(peer, "too many invalid items");
  }

  function dropPeer(peer, why) {
    if (!peers.has(peer)) return;
    peers.delete(peer);
    stats.disconnectedPeers += 1;
    log(`dropping ${peer.label}: ${why}`);
    peer.socket.destroy();
  }

  function sendSnapshot(peer) {
    const snap = book.export();
    peer.socket.write(frame({ t: "snapshot", offers: snap.offers, cancellations: snap.cancellations }));
  }

  function handle(peer, msg) {
    switch (msg?.t) {
      case "hello":
        if (msg.v !== PROTOCOL_VERSION) return dropPeer(peer, `protocol version ${msg.v}`);
        if (msg.digest !== book.stateDigest()) sendSnapshot(peer);
        return undefined;
      case "snapshot": {
        const offers = Array.isArray(msg.offers) ? msg.offers : [];
        const cancels = Array.isArray(msg.cancellations) ? msg.cancellations : [];
        if (offers.length + cancels.length > MAX_ITEMS_PER_SNAPSHOT) return dropPeer(peer, "snapshot too large");
        for (const env of offers) {
          try { ingestOffer(env, peer); } catch { penalise(peer, "invalid offer"); }
        }
        for (const env of cancels) {
          try { ingestCancel(env, peer); } catch { penalise(peer, "invalid cancellation"); }
        }
        return undefined;
      }
      case "offer":
        try { ingestOffer(msg.env, peer); } catch { penalise(peer, "invalid offer"); }
        return undefined;
      case "cancel":
        try { ingestCancel(msg.env, peer); } catch { penalise(peer, "invalid cancellation"); }
        return undefined;
      default:
        return penalise(peer, "unknown message");
    }
  }

  function attach(socket, label) {
    const peer = { socket, label, invalid: 0, buffer: "" };
    peers.add(peer);
    socket.setEncoding("utf8");
    socket.on("data", (chunk) => {
      peer.buffer += chunk;
      if (peer.buffer.length > MAX_FRAME_BYTES) return dropPeer(peer, "oversized frame");
      let nl;
      while ((nl = peer.buffer.indexOf("\n")) >= 0) {
        const line = peer.buffer.slice(0, nl);
        peer.buffer = peer.buffer.slice(nl + 1);
        if (!line.trim()) continue;
        let msg;
        try { msg = JSON.parse(line); } catch { penalise(peer, "malformed JSON"); continue; }
        handle(peer, msg);
        if (!peers.has(peer)) return undefined;
      }
      return undefined;
    });
    socket.on("error", () => {});
    socket.on("close", () => { peers.delete(peer); });
    socket.write(frame({ t: "hello", v: PROTOCOL_VERSION, digest: book.stateDigest() }));
    return peer;
  }

  // Seed the dedupe set with whatever the book already holds.
  for (const env of book.export().offers) seen.add(`o:${book.addOffer(env)}`);
  for (const env of book.export().cancellations) seen.add(`c:${book.addCancellation(env)}`);

  return Object.freeze({
    book,
    stats,
    peerCount: () => peers.size,
    onChange(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    /** Publish an offer signed on this device (wallet-agent/p2p-book-signer.mjs). */
    publishOffer(env) { ingestOffer(env, null); return env; },
    publishCancellation(env) { ingestCancel(env, null); return env; },
    listen(port = 0, host = "127.0.0.1") {
      return new Promise((resolve, reject) => {
        server = net.createServer((socket) => attach(socket, `${socket.remoteAddress}:${socket.remotePort}`));
        server.once("error", reject);
        server.listen(port, host, () => resolve(server.address()));
      });
    },
    connect(port, host = "127.0.0.1") {
      return new Promise((resolve, reject) => {
        const socket = net.connect(port, host);
        socket.once("error", reject);
        socket.once("connect", () => { socket.off("error", reject); resolve(attach(socket, `${host}:${port}`)); });
      });
    },
    async close() {
      for (const p of [...peers]) p.socket.destroy();
      peers.clear();
      if (server) await new Promise((r) => server.close(() => r()));
    }
  });
}

/** Resolves once every node holds the same book (or rejects after timeoutMs). */
export function waitForConvergence(nodes, timeoutMs = 5000) {
  const started = Date.now();
  return new Promise((resolve, reject) => {
    const tick = () => {
      const digests = new Set(nodes.map((n) => n.book.stateDigest()));
      if (digests.size === 1) return resolve([...digests][0]);
      if (Date.now() - started > timeoutMs) return reject(new Error(`no convergence: ${digests.size} distinct books`));
      return setTimeout(tick, 20);
    };
    tick();
  });
}
