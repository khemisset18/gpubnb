import assert from 'node:assert/strict';
import { gzipSync } from 'node:zlib';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { readTarGz } from './lib/tar-reader.mjs';
import { classifyLicenseFile, createTemplateMatcher, parseSpdxExpression } from './lib/license-text.mjs';
import { goBuildInfo, inspectArchive, verifyIntegrity } from './lib/npm-archive.mjs';
import { loadTemplates, uniquePackages } from './npm-qualify.mjs';
import { checkEngine, embeddedCrates } from './prisma-engines-verify.mjs';
import { classify, parseLicenseExpression } from './npm-binary-review.mjs';

// Minimal ustar writer for fixtures.
function tar(entries) {
  const blocks = [];
  for (const { name, data = Buffer.alloc(0), type = '0', mode = 0o644, link = '' } of entries) {
    const header = Buffer.alloc(512);
    header.write(name, 0, 100, 'utf8');
    header.write(mode.toString(8).padStart(7, '0'), 100);
    header.write('0000000', 108); header.write('0000000', 116);
    header.write(data.length.toString(8).padStart(11, '0'), 124);
    header.write('00000000000', 136);
    header.write('        ', 148);
    header.write(type, 156);
    header.write(link, 157, 100, 'utf8');
    header.write('ustar\0', 257); header.write('00', 263);
    let sum = 0;
    for (const byte of header) sum += byte;
    header.write(sum.toString(8).padStart(6, '0') + '\0 ', 148);
    blocks.push(header, data, Buffer.alloc((512 - (data.length % 512)) % 512));
  }
  blocks.push(Buffer.alloc(1024));
  return gzipSync(Buffer.concat(blocks));
}

const MIT = readFileSync(new URL('../config/license-guard/spdx/text/MIT.txt', import.meta.url), 'utf8')
  .replace('<year> <copyright holders>', '2024 Fixture Authors');
const matchTemplate = createTemplateMatcher(loadTemplates());
const approved = new Set(['MIT', 'ISC', 'Apache-2.0', 'BSD-3-Clause']);
const isApproved = expression => (parseSpdxExpression(expression)?.licenses ?? []).every(id => approved.has(id));

test('the tar reader refuses paths that escape the archive', () => {
  assert.throws(() => readTarGz(tar([{ name: 'package/../../etc/passwd', data: Buffer.from('x') }])));
  assert.throws(() => readTarGz(tar([{ name: '/etc/passwd', data: Buffer.from('x') }])));
  const ok = readTarGz(tar([{ name: 'package/index.js', data: Buffer.from('ok') }]));
  assert.equal(ok[0].path, 'package/index.js');
});

test('archives report links, binaries, install scripts and licence files', () => {
  const archive = inspectArchive(tar([
    { name: 'package/package.json', data: Buffer.from(JSON.stringify({ name: 'fixture', version: '1.0.0', license: 'MIT', scripts: { postinstall: 'node install.js' } })) },
    { name: 'package/install.js', data: Buffer.from('console.log(1)') },
    { name: 'package/LICENSE', data: Buffer.from(MIT) },
    { name: 'package/bin/tool', data: Buffer.concat([Buffer.from([0x7f, 0x45, 0x4c, 0x46]), Buffer.alloc(60)]), mode: 0o755 },
    { name: 'package/link', type: '2', link: '/etc/shadow' },
  ]));
  assert.deepEqual(archive.unsupported, ['symlink:package/link']);
  assert.equal(archive.binaries[0].format, 'elf');
  assert.deepEqual(archive.installScripts, [{ name: 'postinstall', command: 'node install.js' }]);
  assert.equal(archive.installScriptFiles[0].path, 'install.js');
  assert.equal(archive.licenseFiles[0].path, 'LICENSE');
});

test('integrity must match the lockfile', () => {
  assert.equal(verifyIntegrity(Buffer.from('a'), 'sha512-' + Buffer.alloc(64).toString('base64')), false);
  assert.equal(verifyIntegrity(Buffer.from('a'), 'md5-AAAA'), false);
});

test('licence texts are matched word for word against SPDX templates', () => {
  assert.deepEqual(classifyLicenseFile(MIT, { matchTemplate, isApproved }).licenses, ['MIT']);
  // An extra condition inside an MIT text (as in bowser 2.14.1) must not be accepted as MIT.
  const extra = MIT.replace('THE SOFTWARE IS PROVIDED', 'Distributions that remove functionality shall replace the Original Author\'s contact details.\n\nTHE SOFTWARE IS PROVIDED');
  const result = classifyLicenseFile(extra, { matchTemplate, isApproved });
  assert.ok(result.unresolved.length > 0 || !result.licenses.includes('MIT'));
  // Additional terms hidden in the copyright line are refused as well.
  const hidden = MIT.replace('2024 Fixture Authors', '2024 Fixture Authors. Commercial use requires a paid licence');
  assert.ok(classifyLicenseFile(hidden, { matchTemplate, isApproved }).unresolved.length > 0);
  const titled = `Non-Commercial License\n\n${MIT}`;
  assert.ok(classifyLicenseFile(titled, { matchTemplate, isApproved }).unresolved.length > 0);
  assert.deepEqual(classifyLicenseFile(`The MIT License (MIT)\n\n${MIT.replace('MIT License\n\n', '')}`, { matchTemplate, isApproved }).licenses, ['MIT']);
});

test('SPDX expressions and crate licence classes', () => {
  assert.deepEqual(parseSpdxExpression('(MIT OR Apache-2.0)'), { operator: 'OR', licenses: ['MIT', 'Apache-2.0'] });
  assert.equal(parseSpdxExpression('MIT OR (GPL-2.0 AND BSD)'), null);
  assert.equal(classify(parseLicenseExpression('MIT/Apache-2.0')), 'permissive');
  assert.equal(classify(parseLicenseExpression('LGPL-3.0 OR MPL-2.0')), 'weak-copyleft');
  assert.equal(classify(parseLicenseExpression('GPL-3.0-only')), null);
});

test('one identity per integrity; conflicting archives for a name@version are reported', () => {
  const entry = (integrity, path = 'node_modules/a') => ({ name: 'a', version: '1.0.0', source: 'https://registry.npmjs.org/a/-/a-1.0.0.tgz', integrity, path, devOnly: false, declaredLicense: 'MIT' });
  const { packages, conflicts } = uniquePackages([
    { path: 'x/package-lock.json', packages: [entry('sha512-AAAA'), entry('sha512-AAAA', 'node_modules/b/node_modules/a')] },
    { path: 'y/package-lock.json', packages: [entry('sha512-BBBB')] },
  ]);
  assert.equal(packages.length, 2);
  assert.equal(conflicts.length, 1);
});

test('Go build information is read from the module sentinels', () => {
  const info = Buffer.concat([
    Buffer.from('go1.26.4\0'),
    Buffer.from('3077af0c9274080241e1c107e6d618e6', 'hex'),
    Buffer.from('path\tgithub.com/evanw/esbuild/cmd/esbuild\nmod\tgithub.com/evanw/esbuild\t(devel)\t\ndep\tgolang.org/x/sys\tv0.1.0\th1:x=\n'),
    Buffer.from('f932433186182072008242104116d8f2', 'hex'),
  ]);
  const parsed = goBuildInfo(info);
  assert.equal(parsed.path, 'github.com/evanw/esbuild/cmd/esbuild');
  assert.deepEqual(parsed.deps.map(dep => dep.path), ['golang.org/x/sys']);
  assert.deepEqual(parsed.goVersions, ['go1.26.4']);
});

test('downloaded engines must carry the pinned digest, commit and reviewed crates', () => {
  const commit = 'c2990dca591cba766e3b7ef5d9e8a84796e47ab7';
  const binary = Buffer.from(`${commit} /root/.cargo/registry/src/index.crates.io-6f17d22bba15001f/serde-1.0.200/src/lib.rs /root/.cargo/registry/src/index.crates.io-6f17d22bba15001f/evil-0.1.0/src/lib.rs`);
  assert.deepEqual(embeddedCrates(binary), ['evil-0.1.0', 'serde-1.0.200']);
  const problems = checkEngine(binary, { sha256: '0'.repeat(64) }, { commit, crates: [{ name: 'serde', version: '1.0.200' }] });
  assert.equal(problems.length, 2);
  assert.match(problems[1], /evil-0\.1\.0/);
});
