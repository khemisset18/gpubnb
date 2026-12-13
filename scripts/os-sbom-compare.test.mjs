// Tests of the GPUbnb OS package comparison (scripts/os-sbom-compare.mjs).
import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { compare, dep5Licences, inventory } from './os-sbom-compare.mjs';

const DEP5 = 'Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n\n';
function rootfs() {
  const r = mkdtempSync(join(tmpdir(), 'gpubnb-os-'));
  mkdirSync(join(r, 'var/lib/dpkg'), { recursive: true });
  writeFileSync(join(r, 'var/lib/dpkg/status'), [
    'Package: bash\nStatus: install ok installed\nSection: shells\nArchitecture: amd64\nVersion: 5.2.37-2',
    'Package: firmware-amd-graphics\nStatus: install ok installed\nSection: non-free-firmware/kernel\nArchitecture: all\nVersion: 20250410-2',
    'Package: libfoo1\nStatus: install ok installed\nSection: libs\nSource: foo (1.0-1)\nArchitecture: amd64\nVersion: 1.0-1',
    'Package: removed-pkg\nStatus: deinstall ok config-files\nSection: utils\nArchitecture: amd64\nVersion: 1',
  ].join('\n\n') + '\n');
  mkdirSync(join(r, 'usr/share/doc/bash'), { recursive: true });
  writeFileSync(join(r, 'usr/share/doc/bash/copyright'), `${DEP5}Files: *\nLicense: GPL-3+\n\nFiles: lib/x\nLicense: BSD-3-clause or Expat\n`);
  mkdirSync(join(r, 'usr/share/doc/foo'), { recursive: true });
  writeFileSync(join(r, 'usr/share/doc/foo/copyright'), 'Free-text copyright file.\n');
  symlinkSync('foo', join(r, 'usr/share/doc/libfoo1'));
  return r;
}

test('the image inventory reads installed packages, archive areas, copyright files and DEP-5 licences', () => {
  const r = rootfs();
  try {
    const inv = inventory(r);
    assert.deepEqual(inv.map(p => [p.name, p.area, p.copyright]), [['bash', 'main', true], ['firmware-amd-graphics', 'non-free-firmware', false], ['libfoo1', 'main', true]]);
    assert.deepEqual(inv[0].licences, ['BSD-3-Clause', 'GPL-3.0-or-later', 'MIT']);
    assert.equal(inv[2].licences, null, 'free-text copyright file needs a human reading');
    assert.equal(inv[2].source, 'foo');
  } finally { rmSync(r, { recursive: true, force: true }); }
});

test('packages outside main, without copyright file, or missing from the reference are refused', () => {
  const r = rootfs();
  try {
    const inv = inventory(r);
    assert.deepEqual(compare(inv, null).problems, [
      'NON_FREE_AREA: firmware-amd-graphics 20250410-2 is in non-free-firmware',
      'MISSING_NOTICE: firmware-amd-graphics has no /usr/share/doc/firmware-amd-graphics/copyright',
      'NOT_IN_REGISTRY: no reference package list (compliance/os/gpubnb-os-open.packages.json)',
    ]);
    const clean = inv.filter(p => p.area === 'main');
    assert.deepEqual(compare(clean, { packages: clean }), { problems: [], warnings: [] });
    assert.deepEqual(compare(clean, { packages: clean.slice(0, 1) }).problems, ['NOT_IN_REGISTRY: libfoo1 1.0-1 (amd64)']);
    assert.deepEqual(compare(clean.slice(0, 1), { packages: clean }).problems, ['REMOVED: libfoo1 1.0-1 (amd64) is in the reference but not in the image']);
  } finally { rmSync(r, { recursive: true, force: true }); }
});

test('a different version is a warning on pull requests and a refusal for publication; a licence change always refuses', () => {
  const p = { name: 'bash', version: '5.2.37-2', arch: 'amd64', area: 'main', copyright: true, licences: ['GPL-3.0-or-later'] };
  const ref = { packages: [{ ...p, version: '5.2.37-1' }] };
  assert.deepEqual(compare([p], ref), { problems: [], warnings: ['DIGEST_CHANGED: bash 5.2.37-1 -> 5.2.37-2'] });
  assert.deepEqual(compare([p], ref, { publication: true }).problems, ['DIGEST_CHANGED: bash 5.2.37-1 -> 5.2.37-2']);
  assert.deepEqual(compare([p], { packages: [{ ...p, licences: ['MIT'] }] }).problems, ['LICENCE_CHANGED: bash 5.2.37-2']);
});

test('DEP-5 parsing ignores free-text files and splits licence expressions', () => {
  assert.equal(dep5Licences('This package was debianized by someone.'), null);
  assert.deepEqual(dep5Licences(`${DEP5}Files: *\nLicense: LGPL-2.1+ and GPL-2+ with OpenSSL exception\n\nFiles: x\nLicense: (MIT or Apache-2.0)\n`), ['Apache-2.0', 'GPL-2+', 'LGPL-2.1+', 'MIT']);
});
