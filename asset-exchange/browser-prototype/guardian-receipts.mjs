// Laboratory browser verifier for the signed receipt format in app/watching.py.
// It performs no wallet operation, sends no transaction, and contains no
// guardian endpoint or credential. Integrators must pin independently
// provisioned identities; two keys or two names do not prove physical independence.
const HEX64 = /^[0-9a-f]{64}$/;
const SWAP = /^[0-9a-f]{32}-(alice|bob)$/;
const BODY_KEYS = [
  "age", "guardian", "name", "nonce", "package", "problem", "profile",
  "status", "version",
];
const PREFIX = "gpubnb-guard-receipt-v1\n";
const encoder = new TextEncoder();
const freshness = Object.freeze({ lab: 60, "public-test": 300, "main-private": 300 });
const bytes = hex => Uint8Array.from(hex.match(/../g), h => Number.parseInt(h, 16));
const hexOf = array => Array.from(array, b => b.toString(16).padStart(2, "0")).join("");

export class GuardianFault extends Error {
  constructor(code) { super(code); this.name = "GuardianFault"; this.code = code; }
}
const require = (condition, code) => { if (!condition) throw new GuardianFault(code); };
const now = () => performance.now();

function canonicalHealthyBody(body) {
  // All allowed string fields here are restricted to ASCII. Python's
  // json.dumps(sort_keys=True,separators=(",",":")) has the same encoding.
  return encoder.encode(PREFIX + JSON.stringify(Object.fromEntries(BODY_KEYS.map(k => [k, body[k]]))));
}

function guardianConfig(guardians) {
  require(Array.isArray(guardians) && guardians.length >= 2 && guardians.length <= 8,
    "two-guardians-required");
  const checked = guardians.map(g => {
    require(g && typeof g.identity === "string" && HEX64.test(g.identity)
      && typeof g.endpoint === "string" && typeof g.ask === "function", "invalid-guardian");
    let url;
    try { url = new URL(g.endpoint); } catch { throw new GuardianFault("invalid-guardian"); }
    require(url.protocol === "https:" && !url.username && !url.password
      && !url.search && !url.hash, "invalid-guardian");
    const host = url.hostname.toLowerCase().replace(/\.$/, "");
    const loopback = host === "localhost" || host.endsWith(".localhost")
      || /^127\./.test(host) || host === "[::1]" || host === "[::]";
    require(!loopback, "loopback-guardian");
    return { identity: g.identity, host, ask: g.ask };
  });
  require(new Set(checked.map(g => g.identity)).size === checked.length
    && new Set(checked.map(g => g.host)).size === checked.length,
  "duplicate-guardian");
  return checked;
}

// Snapshot values before awaiting any external work. A guardian's signed
// receipt must correspond to this exact question and pinned public key.
async function one(guardian, name, packageHash, profile, timeoutMs) {
  const nonce = hexOf(crypto.getRandomValues(new Uint8Array(16)));
  const began = now();
  const controller = new AbortController();
  let timer;
  try {
    const answer = await Promise.race([
      Promise.resolve().then(() => guardian.ask(Object.freeze({
        op: "guard-state", id: name, nonce,
      }), controller.signal)),
      new Promise((_, reject) => {
        timer = setTimeout(() => {
          controller.abort();
          reject(new GuardianFault("guardian-timeout"));
        }, timeoutMs);
      }),
    ]);
    require(now() - began <= timeoutMs, "guardian-timeout");
    const body = answer?.receipt?.body;
    const sig = answer?.receipt?.sig;
    require(body && typeof body === "object" && !Array.isArray(body)
      && Object.keys(body).sort().join(",") === BODY_KEYS.join(",")
      && typeof sig === "string" && /^[0-9a-f]{128}$/.test(sig), "invalid-receipt");
    const snapshot = Object.fromEntries(BODY_KEYS.map(k => [k, body[k]]));
    require(snapshot.version === 1 && snapshot.guardian === guardian.identity
      && snapshot.name === name && snapshot.package === packageHash
      && snapshot.nonce === nonce && snapshot.profile === profile,
    "receipt-mismatch");
    require(snapshot.status === "active" && snapshot.problem === null
      && Number.isSafeInteger(snapshot.age) && snapshot.age >= 0
      && snapshot.age < freshness[profile], "guardian-not-active");
    const key = await crypto.subtle.importKey("raw", bytes(guardian.identity), {name: "Ed25519"}, false, ["verify"]);
    require(await crypto.subtle.verify({name: "Ed25519"}, key, bytes(sig),
      canonicalHealthyBody(snapshot)), "invalid-signature");
    // Match the guardian protocol's conservative freshness calculation.
    // Charge an additional second for the Python integer age rounding.
    const until = began + (freshness[profile] - snapshot.age - 1) * 1000;
    require(now() < until, "receipt-expired");
    return Object.freeze({identity: guardian.identity, until});
  } finally {
    clearTimeout(timer);
    controller.abort();
  }
}

export async function verifyGuardianCoverage({guardians, name, packageHash, profile, timeoutMs = 10_000}) {
  require(globalThis.isSecureContext !== false && globalThis.crypto?.subtle
    && typeof globalThis.performance?.now === "function", "unsupported");
  require(typeof name === "string" && SWAP.test(name)
    && typeof packageHash === "string" && HEX64.test(packageHash)
    && Object.hasOwn(freshness, profile)
    && Number.isSafeInteger(timeoutMs) && timeoutMs > 0 && timeoutMs <= 10_000,
  "invalid-question");
  const checked = guardianConfig(guardians);
  const receipts = await Promise.all(checked.map(g => one(g, name, packageHash, profile, timeoutMs)));
  const expiresAt = Math.min(...receipts.map(r => r.until));
  require(now() < expiresAt, "receipt-expired");
  // No reusable authorization token or serialized receipt. The caller must
  // ask again immediately before any new funding attempt. A true result
  // attests only to the receipts, not physical uptime or actual repayment.
  return Object.freeze({name, packageHash, profile, guardians: Object.freeze(receipts.map(r => r.identity)),
    expiresAt, isFresh: () => now() < expiresAt});
}
