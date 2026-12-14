// Tests of the GPUbnb OS package comparison (scripts/os-sbom-compare.mjs).
import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { compare, dep5Licences, firmwareAdmitted, inventory, spdxOf } from './os-sbom-compare.mjs';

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
  mkdirSync(join(r, 'var/lib/apt/lists'), { recursive: true });
  writeFileSync(join(r, 'var/lib/apt/lists/deb.debian.org_debian_dists_trixie_main_binary-amd64_Packages'),
    `Package: bash\nVersion: 5.2.37-2\nArchitecture: amd64\nSHA256: ${'a'.repeat(64)}\n\nPackage: libfoo1\nVersion: 0.9-1\nArchitecture: amd64\nSHA256: ${'b'.repeat(64)}\n`);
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
    assert.equal(inv[0].debSha256, 'a'.repeat(64), 'archive digest of the installed version, from the apt indices');
    assert.equal(inv[2].debSha256, null, 'an index entry for another version is not the installed archive');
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

test('a different archive for the same version always refuses; SPDX names are matched without case, look-alikes are not', () => {
  const p = { name: 'bash', version: '5.2.37-2', arch: 'amd64', area: 'main', copyright: true, licences: ['GPL-3.0-or-later'], debSha256: 'a'.repeat(64) };
  assert.deepEqual(compare([p], { packages: [{ ...p, debSha256: 'c'.repeat(64) }] }).problems, [`DIGEST_CHANGED: bash 5.2.37-2 archive ${'c'.repeat(64)} -> ${'a'.repeat(64)}`]);
  assert.deepEqual(compare([p], { packages: [{ ...p, debSha256: null }] }), { problems: [], warnings: ['DIGEST_NOT_RECORDED: bash 5.2.37-2 (the reference has no archive digest)'] });
  // A digest finding must not hide a licence change (seen in CI run 49181784171).
  assert.deepEqual(compare([p], { packages: [{ ...p, debSha256: null, licences: ['LicenseRef-debian-GPL-3+'] }] }),
    { problems: ['LICENCE_CHANGED: bash 5.2.37-2'], warnings: ['DIGEST_NOT_RECORDED: bash 5.2.37-2 (the reference has no archive digest)'] });
  assert.deepEqual(compare([p], { packages: [{ ...p, debSha256: 'c'.repeat(64), licences: ['MIT'] }] }).problems,
    [`DIGEST_CHANGED: bash 5.2.37-2 archive ${'c'.repeat(64)} -> ${'a'.repeat(64)}`, 'LICENCE_CHANGED: bash 5.2.37-2']);
  assert.equal(spdxOf('isc'), 'ISC');
  assert.equal(spdxOf('bsd-3-clause'), 'BSD-3-Clause');
  assert.equal(spdxOf('BSD-3-clause-generic'), 'LicenseRef-debian-BSD-3-clause-generic');
  assert.equal(spdxOf('GPL'), 'LicenseRef-debian-GPL');
});

test('a firmware profile admits only its named packages, and only their listed firmware directories', () => {
  const profile = { name: 'OPEN_ZERO_ROYALTY_FW_R1', packages: { 'firmware-amd-graphics': { components: [], firmwareDirs: ['amdgpu', 'radeon'] } } };
  const amd = files => ({ name: 'firmware-amd-graphics', version: '20250410-2', arch: 'all', area: 'non-free-firmware', copyright: true, licences: null, firmwareFiles: files });
  assert.equal(firmwareAdmitted(amd(['amdgpu/navi10_sos.bin', 'radeon/R600_pfp.bin']), profile), null);
  assert.match(firmwareAdmitted(amd(['amdgpu/a.bin', 'nvidia/gsp.bin']), profile), /^FIRMWARE_OUTSIDE_PROFILE: .*nvidia\/gsp\.bin/);
  assert.match(firmwareAdmitted(amd(null), profile), /^MISSING_NOTICE/);
  assert.match(firmwareAdmitted({ ...amd([]), name: 'firmware-nvidia-graphics' }, profile), /^NON_FREE_AREA/);
  // Without a profile, non-free-firmware is refused as before; with one, only the named package passes.
  const reference = { packages: [amd(['amdgpu/a.bin'])] };
  assert.ok(compare([amd(['amdgpu/a.bin'])], reference).problems.some(p => p.startsWith('NON_FREE_AREA')));
  const admitted = compare([amd(['amdgpu/a.bin'])], reference, { firmwareProfile: profile });
  assert.deepEqual(admitted.problems, []);
  assert.ok(admitted.warnings.some(w => w.startsWith('FIRMWARE_PROFILE: firmware-amd-graphics')));
  // A non-free package in another area is never admitted by a firmware profile.
  const nonFree = { ...amd([]), name: 'firmware-amd-graphics', area: 'non-free' };
  assert.ok(compare([nonFree], { packages: [nonFree] }, { firmwareProfile: profile }).problems.some(p => p.startsWith('NON_FREE_AREA')));
});

test('the inventory lists the firmware files of a non-free-firmware package from its dpkg file list', () => {
  const r = rootfs();
  try {
    mkdirSync(join(r, 'var/lib/dpkg/info'), { recursive: true });
    writeFileSync(join(r, 'var/lib/dpkg/info/firmware-amd-graphics.list'), '/.\n/usr\n/usr/lib/firmware\n/usr/lib/firmware/amdgpu\n/usr/lib/firmware/amdgpu/x.bin\n/usr/lib/firmware/radeon/y.bin\n/usr/lib/firmware/amdnpu/removed.sbin\n/usr/share/doc/firmware-amd-graphics/copyright\n');
    mkdirSync(join(r, 'usr/lib/firmware/amdgpu'), { recursive: true });
    mkdirSync(join(r, 'usr/lib/firmware/radeon'), { recursive: true });
    writeFileSync(join(r, 'usr/lib/firmware/amdgpu/x.bin'), 'x');
    writeFileSync(join(r, 'usr/lib/firmware/radeon/y.bin'), 'y');
    const amd = inventory(r).find(p => p.name === 'firmware-amd-graphics');
    // amdnpu/removed.sbin is in the dpkg list but was dropped by the image build: not shipped.
    assert.deepEqual(amd.firmwareFiles, ['amdgpu', 'amdgpu/x.bin', 'radeon/y.bin']);
    assert.equal(inventory(r).find(p => p.name === 'bash').firmwareFiles, undefined);
  } finally { rmSync(r, { recursive: true, force: true }); }
});
