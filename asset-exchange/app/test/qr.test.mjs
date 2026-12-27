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
const LONG = `https://link.trustwallet.com/send?asset=c2&address=ltc1q${"0123456789abcdef".repeat(40)}`; // versions 6, 7, 10 and 13
KNOWN.push([LONG.slice(0, 131), "e1b032077c3f3e41a5a6e01a5a1df25e40932a2b64c43585f9b98f35a9c7b660"], [LONG.slice(0, 154), "e1d6c4935270ba8e5443fc3ef5362396b5b1805ed4d33d77234a1453ed78ed90"], [LONG.slice(0, 271), "95c133d49504f57d467b40c728553d4af739bc7dbd15b4c629f616fdf4800508"], [LONG.slice(0, 422), "01e43f56eb7ec0dabe6cea7ef0ede4d5bce56d8174ce6903eb5577dcaade8efe"]);
test("same squares as an independent encoder; a text too long is refused", () => {
  for (const [text, sha256] of KNOWN) assert.equal(createHash("sha256").update(globalThis.GPUbnbQr.matrix(text).flat().join("")).digest("hex"), sha256, text);
  assert.throws(() => globalThis.GPUbnbQr.matrix("a".repeat(426)));
  assert.throws(() => globalThis.GPUbnbQr.matrix(""));
});
