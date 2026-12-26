// The QR code of an address, against the results of an independent encoder (python-qrcode, level L, mask 0).
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
await import("../../../apps/web/exchange-qr.js");
const KNOWN = [
  ["29999999999999999999999999999999", "c82eca5a9744799cab7e94d8923d1c7ef0ed32eb3116965f74465f88c3d0a5c1"],
  ["0x52908400098527886E0F7030069857D2E4169EE7", "0aaef86b8091f7f19169e936435da5c4ce6d7c0162c7445a98a7afd318f7d974"],
  ["tltc1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq", "926cab0004eec13c4924475e4df86e4d689b44c0cf3fa9e4b379f24738f42dca"]
];
test("same squares as an independent encoder; a text too long is refused", () => {
  for (const [text, sha256] of KNOWN) assert.equal(createHash("sha256").update(globalThis.GPUbnbQr.matrix(text).flat().join("")).digest("hex"), sha256, text);
  assert.throws(() => globalThis.GPUbnbQr.matrix("a".repeat(107)));
  assert.throws(() => globalThis.GPUbnbQr.matrix(""));
});
