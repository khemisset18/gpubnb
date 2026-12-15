import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { readTarGz } from './tar-reader.mjs';

export const sha256 = data => createHash('sha256').update(data).digest('hex');

export function verifyIntegrity(buffer, integrity) {
  const match = /^(sha256|sha384|sha512)-([A-Za-z0-9+/]+=*)$/.exec(integrity ?? '');
  if (!match) return false;
  return createHash(match[1]).update(buffer).digest('base64') === match[2];
}

const allowedRegistry = url => {
  const parsed = new URL(url);
  return parsed.protocol === 'https:' && parsed.hostname === 'registry.npmjs.org' && !parsed.username && !parsed.password;
};

// Returns the archive bytes after verifying them against the lockfile integrity.
// The cache is keyed by the integrity value, so a cached file is re-verified on use.
export async function fetchArchive({ source, integrity }, cacheDir) {
  if (!allowedRegistry(source)) throw new Error(`refusing archive outside the npm registry: ${source}`);
  mkdirSync(cacheDir, { recursive: true });
  const file = join(cacheDir, `${sha256(integrity)}.tgz`);
  if (existsSync(file)) {
    const cached = readFileSync(file);
    if (verifyIntegrity(cached, integrity)) return cached;
  }
  for (let attempt = 1; ; attempt += 1) {
    try {
      const response = await fetch(source, { redirect: 'error' });
      if (!response.ok) throw new Error(`HTTP ${response.status} for ${source}`);
      const buffer = Buffer.from(await response.arrayBuffer());
      if (!verifyIntegrity(buffer, integrity)) throw new Error(`integrity mismatch for ${source}`);
      writeFileSync(file, buffer);
      return buffer;
    } catch (error) {
      if (attempt >= 4 || /integrity mismatch/.test(error.message)) throw error;
      await new Promise(resolve => setTimeout(resolve, 500 * 2 ** attempt));
    }
  }
}

const MAGIC = [
  ['elf', buffer => buffer.subarray(0, 4).equals(Buffer.from([0x7f, 0x45, 0x4c, 0x46]))],
  ['pe', buffer => buffer.subarray(0, 2).toString('latin1') === 'MZ'],
  ['macho', buffer => ['cffaedfe', 'cefaedfe', 'feedface', 'feedfacf', 'cafebabe', 'bebafeca'].includes(buffer.subarray(0, 4).toString('hex'))],
  ['wasm', buffer => buffer.subarray(0, 4).equals(Buffer.from([0x00, 0x61, 0x73, 0x6d]))],
];

export function binaryFormat(path, data) {
  if (data.length >= 4) for (const [format, test] of MAGIC) if (test(data)) return format;
  if (/\.(node|so|dylib|dll|exe)$/i.test(path)) return 'native-unknown';
  return null;
}

const GO_MODINFO_START = Buffer.from('3077af0c9274080241e1c107e6d618e6', 'hex');
const GO_MODINFO_END = Buffer.from('f932433186182072008242104116d8f2', 'hex');

// Go embeds its module graph between fixed sentinels (runtime/debug.BuildInfo).
export function goBuildInfo(data) {
  const start = data.indexOf(GO_MODINFO_START);
  if (start === -1) return null;
  const end = data.indexOf(GO_MODINFO_END, start + 16);
  if (end === -1) return null;
  const text = data.subarray(start + 16, end).toString('utf8');
  const lines = text.split('\n').map(line => line.split('\t'));
  const versions = [...new Set(data.toString('latin1').match(/go1\.\d+\.\d+(?![0-9.])/g) ?? [])];
  return {
    path: lines.find(line => line[0] === 'path')?.[1] ?? null,
    main: lines.find(line => line[0] === 'mod')?.slice(1, 3) ?? null,
    deps: lines.filter(line => line[0] === 'dep').map(line => ({ path: line[1], version: line[2], sum: line[3] ?? null })),
    build: lines.filter(line => line[0] === 'build').map(line => line[1]).filter(value => !value.startsWith('DefaultGODEBUG')),
    goVersions: versions.sort(),
  };
}

const LICENSE_FILE = /^((un)?licen[cs]e|copying)([-_.].*)?$/i;
const NOTICE_FILE = /^(notice|third[-_ ]?party[-_ ]?(notices?|licen[cs]es?)|thirdpartynoticetext|authors|patents)([-_.].*)?$/i;
const INSTALL_SCRIPTS = ['preinstall', 'install', 'postinstall'];

export function inspectArchive(buffer) {
  const entries = readTarGz(buffer);
  const files = entries.filter(entry => entry.kind === 'file');
  const unsupported = entries.filter(entry => !['file', 'directory'].includes(entry.kind)).map(entry => `${entry.kind}:${entry.path}`);
  const roots = [...new Set(files.map(entry => entry.path.split('/')[0]))];
  if (roots.length !== 1) throw new Error(`archive must have one top-level directory, found ${roots.join(',')}`);
  const root = roots[0];
  const relative = entry => entry.path.slice(root.length + 1);
  const manifestEntry = files.find(entry => relative(entry) === 'package.json');
  if (!manifestEntry) throw new Error('archive has no package.json');
  const manifest = JSON.parse(manifestEntry.data.toString('utf8'));
  const tree = files.map(entry => `${relative(entry)}\0${sha256(entry.data)}\0${entry.mode & 0o111 ? 'x' : '-'}`).sort();
  const licenseFiles = [];
  const noticeFiles = [];
  const binaries = [];
  for (const entry of files) {
    const path = relative(entry);
    const base = path.split('/').at(-1);
    if (LICENSE_FILE.test(base) && !/\.(spdx|js|ts|json|d\.ts|map)$/i.test(base)) {
      licenseFiles.push({ path, sha256: sha256(entry.data), text: entry.data.toString('utf8') });
    } else if (NOTICE_FILE.test(base) && !/\.(js|ts|json|map)$/i.test(base)) {
      noticeFiles.push({ path, sha256: sha256(entry.data), text: entry.data.toString('utf8') });
    }
    const format = binaryFormat(path, entry.data);
    if (format) {
      const go = format === 'wasm' || format === 'elf' || format === 'pe' || format === 'macho' ? goBuildInfo(entry.data) : null;
      binaries.push({ path, format, size: entry.data.length, sha256: sha256(entry.data), ...(go ? { go } : {}) });
    }
  }
  const scripts = manifest.scripts && typeof manifest.scripts === 'object' ? manifest.scripts : {};
  const installScripts = INSTALL_SCRIPTS.filter(name => typeof scripts[name] === 'string')
    .map(name => ({ name, command: scripts[name] }));
  if (manifest.gypfile === true || files.some(entry => relative(entry) === 'binding.gyp')) {
    if (!installScripts.some(script => script.name === 'install')) installScripts.push({ name: 'install', command: 'node-gyp rebuild (implicit: binding.gyp)' });
  }
  const byPath = path => files.find(entry => relative(entry) === path);
  return {
    root,
    manifest,
    fileCount: files.length,
    unsupported,
    treeSha256: sha256(tree.join('\n')),
    fileHashes: Object.fromEntries(files.map(entry => [relative(entry), sha256(entry.data)])),
    licenseFiles: licenseFiles.sort((a, b) => a.path.localeCompare(b.path)),
    noticeFiles: noticeFiles.sort((a, b) => a.path.localeCompare(b.path)),
    binaries: binaries.sort((a, b) => a.path.localeCompare(b.path)),
    installScripts,
    installScriptFiles: installScripts.flatMap(script => {
      const match = /^node\s+([\w./-]+\.(?:c?js|mjs))\b/.exec(script.command);
      const entry = match ? byPath(match[1].replace(/^\.\//, '')) : null;
      return entry ? [{ path: relative(entry), sha256: sha256(entry.data), text: entry.data.toString('utf8') }] : [];
    }),
  };
}
