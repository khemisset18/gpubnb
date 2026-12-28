'use strict';
// Replaces the vulnerable Node modules bundled by code-server and npm by fixed versions.
// Usage: patch-modules.js <directory where the fixed modules were installed, nested>
// A copy is replaced only by the same major version, unless MAJOR says otherwise.
const { cpSync, existsSync, readFileSync, readdirSync, rmSync } = require('node:fs');
const { join } = require('node:path');

const MAJOR = { tar: '7', 'basic-ftp': '5' };
const fixes = join(process.argv[2], 'node_modules');
const version = dir => JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8')).version;
const wanted = new Map(readdirSync(fixes).filter(name => !name.startsWith('.')).map(name => [name, version(join(fixes, name))]));
const used = new Set();

function visit(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    const path = join(dir, entry.name), fixed = wanted.get(entry.name);
    if (fixed && dir.endsWith('/node_modules') && existsSync(join(path, 'package.json'))) {
      const current = version(path);
      if (current === fixed) used.add(entry.name);
      else if (current.split('.')[0] === (MAJOR[entry.name] ?? fixed.split('.')[0])) {
        rmSync(path, { recursive: true });
        cpSync(join(fixes, entry.name), path, { recursive: true });
        console.log(`${path}: ${current} -> ${fixed}`);
        used.add(entry.name);
      }
    }
    visit(path); // A replaced module can itself bundle another one to replace.
  }
}
['/usr/lib/code-server', '/usr/local/lib/node_modules'].forEach(visit);
const unused = [...wanted.keys()].filter(name => !used.has(name));
if (unused.length) { console.error(`nothing to replace for: ${unused}`); process.exit(1); }
