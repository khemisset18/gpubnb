// QR code of an address, made on this computer: no outside service ever sees the address. Byte mode, level L, versions 1 to 5
// (106 characters), mask 0. Checked against an independent encoder and an independent reader.
(function (root) {
  "use strict";
  const DATA = [19, 34, 55, 80, 108];
  const CHECK = [7, 10, 15, 20, 26];
  const mul = (a, b) => { let r = 0; for (let i = 7; i >= 0; i -= 1) { r = (r << 1) ^ ((r >> 7) * 0x11d); r ^= ((b >> i) & 1) * a; } return r; };

  function codewords(bytes, version) {
    const size = DATA[version - 1];
    const bits = [];
    const add = (value, n) => { for (let i = n - 1; i >= 0; i -= 1) bits.push((value >> i) & 1); };
    add(4, 4); add(bytes.length, 8);
    bytes.forEach((b) => add(b, 8));
    add(0, Math.min(4, size * 8 - bits.length));
    while (bits.length % 8) bits.push(0);
    const out = [];
    for (let i = 0; i < bits.length; i += 8) out.push(Number.parseInt(bits.slice(i, i + 8).join(""), 2));
    for (let pad = 0xec; out.length < size; pad ^= 0xec ^ 0x11) out.push(pad);
    // Reed-Solomon, one block at these sizes
    const n = CHECK[version - 1];
    const generator = Array(n).fill(0);
    generator[n - 1] = 1;
    for (let i = 0, power = 1; i < n; i += 1, power = mul(power, 2)) for (let j = 0; j < n; j += 1) generator[j] = mul(generator[j], power) ^ (generator[j + 1] ?? 0);
    const rest = Array(n).fill(0);
    for (const b of out) { const f = b ^ rest.shift(); rest.push(0); generator.forEach((g, i) => { rest[i] ^= mul(g, f); }); }
    return [...out, ...rest];
  }

  function matrix(text) { // rows of 0 and 1
    const bytes = [...new TextEncoder().encode(text)];
    const version = DATA.findIndex((d) => bytes.length <= d - 2) + 1;
    if (!version || !bytes.length) throw new RangeError("text too long for this code");
    const size = 17 + 4 * version;
    const cell = Array.from({ length: size }, () => Array(size).fill(null));
    const set = (x, y, dark) => { if (x >= 0 && y >= 0 && x < size && y < size) cell[y][x] = dark ? 1 : 0; };
    for (let i = 0; i < size; i += 1) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
    for (const [cx, cy] of [[3, 3], [size - 4, 3], [3, size - 4]]) {
      for (let y = -4; y <= 4; y += 1) for (let x = -4; x <= 4; x += 1) { const d = Math.max(Math.abs(x), Math.abs(y)); set(cx + x, cy + y, d !== 2 && d !== 4); }
    }
    if (version > 1) for (let y = -2; y <= 2; y += 1) for (let x = -2; x <= 2; x += 1) set(size - 7 + x, size - 7 + y, Math.max(Math.abs(x), Math.abs(y)) !== 1);
    const FORMAT = 0b111011111000100; // level L, mask 0
    const bit = (i) => (FORMAT >> i) & 1;
    for (let i = 0; i < 6; i += 1) set(8, i, bit(i));
    set(8, 7, bit(6)); set(8, 8, bit(7)); set(7, 8, bit(8));
    for (let i = 9; i < 15; i += 1) set(14 - i, 8, bit(i));
    for (let i = 0; i < 8; i += 1) set(size - 1 - i, 8, bit(i));
    for (let i = 8; i < 15; i += 1) set(8, size - 15 + i, bit(i));
    set(8, size - 8, 1);
    const stream = codewords(bytes, version).flatMap((b) => [7, 6, 5, 4, 3, 2, 1, 0].map((i) => (b >> i) & 1));
    let at = 0;
    let up = true;
    for (let right = size - 1; right > 0; right -= 2, up = !up) {
      if (right === 6) right = 5;
      for (let i = 0; i < size; i += 1) {
        const y = up ? size - 1 - i : i;
        for (const x of [right, right - 1]) if (cell[y][x] === null) { cell[y][x] = (stream[at] ?? 0) ^ ((x + y) % 2 === 0 ? 1 : 0); at += 1; }
      }
    }
    return cell;
  }

  function svg(text) {
    const cells = matrix(text);
    const side = cells.length + 8;
    const node = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", cells.flatMap((row, y) => row.map((dark, x) => (dark ? `M${x + 4} ${y + 4}h1v1h-1z` : ""))).join(""));
    node.setAttribute("viewBox", `0 0 ${side} ${side}`);
    node.setAttribute("class", "ex-qr");
    node.setAttribute("role", "img");
    node.setAttribute("aria-label", "Code à scanner avec votre portefeuille");
    node.append(path);
    return node;
  }
  root.GPUbnbQr = { matrix, svg };
})(globalThis);
