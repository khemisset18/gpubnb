// The way from one computer to the hub or guardian of another. TEST MODE, coins without value.
//
// On this computer: plain HTTP on 127.0.0.1. To another one: TLS 1.3 only, and the certificate must be the very one whose
// SHA-256 is in the link code. No public authority and no host name is trusted: the code, passed from hand to hand by the
// two people, says who the server is. The token is only sent once that is proved. Each client has its own token, kept as
// a hash by the server, and can be put out alone.
import { execFileSync } from "node:child_process";
import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { chmodSync, existsSync, readFileSync, renameSync, statSync, writeFileSync } from "node:fs";
import { request as httpRequest } from "node:http";
import { join } from "node:path";
import { connect as tlsConnect } from "node:tls";

export const LOOPBACK = Object.freeze(["127.0.0.1", "localhost"]);
export const PIN = /^[0-9a-f]{64}$/;
export const TLS = Object.freeze({ minVersion: "TLSv1.3", maxVersion: "TLSv1.3" });
const NAME = /^[\p{L}\p{N} ._-]{1,40}$/u;
export const hash = (x) => createHash("sha256").update(x).digest();

export function saveJson(path, value) {
  writeFileSync(`${path}.tmp`, JSON.stringify(value), { mode: 0o600, flush: true });
  renameSync(`${path}.tmp`, path);
}

// --- server ------------------------------------------------------------------------------------
export function certificate(directory) {
  const [key, cert] = ["tls-key.pem", "tls-cert.pem"].map((n) => join(directory, n));
  if (!existsSync(cert)) {
    execFileSync("openssl", ["req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "3650",
      "-subj", "/CN=gpubnb-exchange-test", "-keyout", key, "-out", `${cert}.tmp`], { stdio: "ignore" });
    chmodSync(key, 0o600);
    renameSync(`${cert}.tmp`, cert); // the certificate last: an interrupted start begins again
  }
  return { key: readFileSync(key), cert: readFileSync(cert) };
}
export const pinOf = (pem) => hash(Buffer.from(String(pem).replace(/-----[A-Z ]+-----|\s/g, ""), "base64")).toString("hex");

export class Clients {
  constructor(directory) { this.path = join(directory, "clients.json"); this.at = -1; this.list = []; }

  read() { // looked at for each request: somebody put out is out at once
    const at = existsSync(this.path) ? statSync(this.path).mtimeMs : 0;
    if (at !== this.at) { this.list = at ? JSON.parse(readFileSync(this.path, "utf8")) : []; this.at = at; }
    return this.list;
  }

  invite(name) {
    if (!NAME.test(name)) throw new Error("name: 1 to 40 letters or digits");
    if (this.read().some((c) => c.name === name && !c.revoked)) throw new Error("this name already has an access: revoke it first");
    const token = randomBytes(24).toString("base64url");
    saveJson(this.path, [...this.list, { name, hash: hash(token).toString("hex"), at: Date.now(), revoked: false }]);
    return token;
  }

  revoke(name) {
    const found = this.read().filter((c) => c.name === name && !c.revoked);
    if (!found.length) throw new Error("nobody has this name");
    saveJson(this.path, this.list.map((c) => (found.includes(c) ? { ...c, revoked: true } : c)));
  }

  find(authorization) {
    const given = hash(String(authorization ?? "").replace(/^Bearer /, ""));
    let who = null;
    for (const c of this.read()) if (timingSafeEqual(given, Buffer.from(c.hash, "hex")) && !c.revoked) who = c.name;
    return who;
  }
}

// So many requests per second each, with some reserve; a stranger who guesses tokens is stopped much sooner.
export class Pace {
  constructor(perSecond, reserve) { Object.assign(this, { perSecond, reserve, left: new Map() }); }

  take(who, now = Date.now()) {
    const [left, at] = this.left.get(who) ?? [this.reserve, now];
    const have = Math.min(this.reserve, left + (now - at) / 1000 * this.perSecond);
    if (this.left.size > 5000) this.left.clear();
    this.left.set(who, [have >= 1 ? have - 1 : have, now]);
    return have >= 1;
  }
}

// --- client ------------------------------------------------------------------------------------
export function usable(link) { return LOOPBACK.includes(link.host) ? link.pin === undefined || PIN.test(link.pin) : PIN.test(link.pin ?? ""); }

function secure(link, timeout) {
  return new Promise((resolve, reject) => {
    // The usual checks (authority, name) are replaced by a stricter one just below: this exact certificate.
    const socket = tlsConnect({ host: link.host, port: link.port, rejectUnauthorized: false, ...TLS });
    socket.setTimeout(timeout, () => socket.destroy(new Error("pas de réponse")));
    socket.once("error", reject);
    socket.once("secureConnect", () => {
      const seen = hash(socket.getPeerCertificate().raw ?? "");
      if (!timingSafeEqual(seen, Buffer.from(link.pin, "hex"))) { const e = new Error("ce n'est pas l'ordinateur du code de liaison"); socket.destroy(e); reject(e); return; }
      resolve(socket);
    });
  });
}

// POST, JSON text in, { status, text } out.
export async function askLink(link, path, text, timeout = 20_000) {
  if (!usable(link)) throw new Error("Liaison refusée : elle ne serait pas chiffrée.");
  const socket = link.pin ? await secure(link, timeout) : null;
  return new Promise((resolve, reject) => {
    const r = httpRequest({ host: link.host, port: link.port, path, method: "POST", timeout, ...(socket && { createConnection: () => socket }), headers: {
      Authorization: `Bearer ${link.token}`, "Content-Type": "application/json", "Content-Length": Buffer.byteLength(text), Connection: "close" } }, (answer) => {
      const parts = [];
      answer.on("data", (c) => parts.push(c));
      answer.on("end", () => resolve({ status: answer.statusCode, text: Buffer.concat(parts).toString("utf8") }));
      answer.on("error", reject);
    });
    r.on("timeout", () => r.destroy(new Error("pas de réponse")));
    r.on("error", reject);
    r.end(text);
  });
}
