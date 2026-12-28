'use strict';
// Fails the build when the image contains a Node module or an editor extension whose
// licence is not a free one, or GitHub Copilot, which code-server started bundling.
const { existsSync, readFileSync, readdirSync } = require('node:fs');
const { join } = require('node:path');

const FREE = new Set(['MIT', 'ISC', '0BSD', 'BSD-2-Clause', 'BSD-3-Clause', 'Apache-2.0', 'Apache 2.0', 'BlueOak-1.0.0',
  'CC0-1.0', 'CC-BY-3.0', 'CC-BY-4.0', 'Unlicense', 'WTFPL', 'Python-2.0', 'Artistic-2.0', 'LGPL-2.1+', 'MPL-2.0', 'Zlib']);
const roots = ['/usr/lib/code-server', '/usr/local/lib/node_modules'];
const counts = {}, refused = [];

function licence(pkg) {
  const value = pkg.license ?? pkg.licenses;
  if (Array.isArray(value)) return value.map(item => item.type ?? item).join(' OR ');
  return typeof value === 'object' && value ? value.type : value;
}
const free = text => typeof text === 'string'
  && text.replace(/[()]/g, '').split(' OR ').some(choice => choice.split(' AND ').every(part => FREE.has(part.trim())));

function visit(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (/copilot/i.test(entry.name)) { refused.push(`${path}: Copilot`); continue; }
    if (!entry.isDirectory()) continue;
    const parent = dir.split('/').pop();
    const isPackage = parent === 'node_modules' || parent === 'extensions' || (parent.startsWith('@') && dir.includes('node_modules'));
    const manifest = join(path, 'package.json');
    if (isPackage && !entry.name.startsWith('.') && existsSync(manifest)) {
      const pkg = JSON.parse(readFileSync(manifest, 'utf8'));
      const text = licence(pkg);
      counts[text] = (counts[text] ?? 0) + 1;
      if (!free(text)) refused.push(`${path}: ${text ?? 'no licence'}`);
    }
    visit(path);
  }
}
roots.forEach(visit);
console.log(JSON.stringify({ counts, refused }, null, 2));
process.exit(refused.length ? 1 : 0);
