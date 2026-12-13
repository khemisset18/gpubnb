#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';

export const npmLockPaths = ['package-lock.json', 'apps/api/package-lock.json', 'apps/host-desktop/package-lock.json'];

export function inventoryLock(raw, path) {
  const lock = JSON.parse(raw);
  if (!lock.packages || typeof lock.packages !== 'object' || Array.isArray(lock.packages)) throw new Error('unsupported lockfile');
  const packages = Object.entries(lock.packages).filter(([name]) => name !== '').map(([name, v]) => {
    if (!v || typeof v !== 'object' || Array.isArray(v)) throw new Error('invalid package entry');
    const license = typeof v.license === 'string' && v.license.trim() ? v.license : null;
    return { path: name, name: typeof v.name === 'string' ? v.name : name.split('node_modules/').at(-1),
      version: typeof v.version === 'string' ? v.version : null,
      declaredLicense: license, integrity: typeof v.integrity === 'string' ? v.integrity : null,
      source: typeof v.resolved === 'string' ? v.resolved : null,
      devOnly: v.dev === true && v.devOptional !== true, review: 'REQUIRED' };
  }).sort((a,b) => a.path.localeCompare(b.path));
  return { path, sha256: createHash('sha256').update(raw).digest('hex'), packageEntries: packages.length,
    missingLicense: packages.filter(p => p.declaredLicense === null).length,
    missingIntegrity: packages.filter(p => p.integrity === null).length,
    commercialAuthorized: false, packages };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const root = fileURLToPath(new URL('../', import.meta.url));
  const results = npmLockPaths.map(path => inventoryLock(readFileSync(resolve(root,path)),path));
  process.stdout.write(JSON.stringify({ schema:1, scope:'npm lock metadata only; not SBOM or license approval',
    commercialAuthorized:false, locks:results },null,2)+'\n');
}
