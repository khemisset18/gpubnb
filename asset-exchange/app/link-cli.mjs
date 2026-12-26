// Small steps for run.sh: the link codes of two computers. TEST MODE.
//   node link-cli.mjs join <hub directory> <file>       reads a code on standard input, keeps where the other computer is
//   node link-cli.mjs both <hub directory> <port> <user directory>   this wallet: book of the other computer, both guardians
//   node link-cli.mjs code <hub directory> <name> <address> <port>   the code to carry to the other computer, always the same one
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { readLink } from "./agent/server.mjs";
import { invitation } from "./hub/gateway.mjs";
import { saveJson } from "./link.mjs";

process.umask(0o077);
const [what, hub, ...rest] = process.argv.slice(2);
const read = (path) => readFileSync(path, "utf8").trim();
try {
  if (what === "join") {
    const link = readLink(readFileSync(0, "utf8").trim());
    if (!link.pin || !link.guardian) throw new Error("Ce n'est pas le code de l'autre ordinateur.");
    saveJson(rest[0], link);
  } else if (what === "both") {
    const [port, user] = rest;
    const mine = { host: "127.0.0.1", port: Number(port), token: read(join(hub, "token")), guardian: read(join(hub, "guardian.pub")) };
    saveJson(join(user, "hub.json"), { ...JSON.parse(read(join(hub, "link.json"))), guardians: [mine], needed: 2 });
  } else if (what === "code") {
    const [name, host, port] = rest;
    const path = join(hub, `code-${name}.txt`);
    if (existsSync(path)) { // the address of a computer changes; who it is does not
      const known = JSON.parse(Buffer.from(read(path), "base64url").toString("utf8"));
      writeFileSync(path, Buffer.from(JSON.stringify({ ...known, h: host, p: Number(port) })).toString("base64url"), { mode: 0o600 });
    } else writeFileSync(path, invitation(hub, name, host, port), { mode: 0o600 });
    console.log(read(path));
  } else throw new Error("join, both or code");
} catch (error) { console.error(error.message); process.exit(1); }
