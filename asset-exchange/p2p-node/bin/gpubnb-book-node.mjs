#!/usr/bin/env node
// Runs one order-book node on the user's machine. No GPUbnb server is involved:
// the user lists the peers to connect to, and the book is saved to a local file.
//
//   node gpubnb-book-node.mjs --listen 7420 --peer 192.0.2.10:7420 --book ~/.gpubnb/book.json \
//        [--publish signed-offer.json] [--matches]
//
// Signed offers come from wallet-agent/p2p-book-signer.mjs on the same device.
import { existsSync, readFileSync, writeFileSync, renameSync } from "node:fs";
import { createOfferBook } from "../../core/src/p2p-offer-book.mjs";
import { createGossipNode } from "../src/gossip-node.mjs";

function parseArgs(argv) {
  const out = { peers: [], publish: [], listen: null, host: "127.0.0.1", book: null, matches: false };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === "--listen") out.listen = Number(argv[++i]);
    else if (a === "--host") out.host = argv[++i];
    else if (a === "--peer") out.peers.push(argv[++i]);
    else if (a === "--book") out.book = argv[++i];
    else if (a === "--publish") out.publish.push(argv[++i]);
    else if (a === "--matches") out.matches = true;
    else throw new Error(`unknown argument ${a}`);
  }
  return out;
}

const args = parseArgs(process.argv.slice(2));
const book = createOfferBook();
if (args.book && existsSync(args.book)) {
  const rejected = book.merge(JSON.parse(readFileSync(args.book, "utf8")));
  if (rejected) console.error(`ignored ${rejected} invalid item(s) in ${args.book}`);
}
const node = createGossipNode({ book, log: (m) => console.error(m) });

function save() {
  if (!args.book) return;
  const tmp = `${args.book}.tmp`;
  writeFileSync(tmp, JSON.stringify(book.export()));
  renameSync(tmp, args.book);
}
node.onChange(() => {
  save();
  if (args.matches) console.log(JSON.stringify({ matches: book.matches({ nowUnixMs: Date.now() }) }));
});

if (args.listen !== null) {
  const addr = await node.listen(args.listen, args.host);
  console.error(`listening on ${addr.address}:${addr.port}`);
}
for (const peer of args.peers) {
  const at = peer.lastIndexOf(":");
  try {
    await node.connect(Number(peer.slice(at + 1)), peer.slice(0, at));
    console.error(`connected to ${peer}`);
  } catch (e) {
    console.error(`cannot reach ${peer}: ${e.message}`);
  }
}
for (const file of args.publish) {
  const env = JSON.parse(readFileSync(file, "utf8"));
  if (env.cancel) node.publishCancellation(env); else node.publishOffer(env);
}
save();
process.on("SIGINT", async () => { save(); await node.close(); process.exit(0); });
