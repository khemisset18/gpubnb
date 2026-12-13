import { gunzipSync } from 'node:zlib';

// Minimal in-memory reader for npm package tarballs (ustar, GNU long names and pax
// headers). Nothing is written to disk and no archive content is ever executed.
const field = (block, start, length) => {
  const raw = block.subarray(start, start + length);
  const end = raw.indexOf(0);
  return raw.subarray(0, end === -1 ? raw.length : end).toString('utf8');
};
const octal = (block, start, length) => {
  const text = field(block, start, length).trim();
  if (text === '') return 0;
  if (!/^[0-7]+$/.test(text)) throw new Error('invalid tar numeric field');
  return Number.parseInt(text, 8);
};
const paxRecords = data => {
  const records = {};
  let offset = 0;
  while (offset < data.length) {
    const space = data.indexOf(0x20, offset);
    if (space === -1) throw new Error('invalid pax header');
    const length = Number.parseInt(data.subarray(offset, space).toString('ascii'), 10);
    if (!Number.isSafeInteger(length) || length <= 0) throw new Error('invalid pax record length');
    const record = data.subarray(space + 1, offset + length - 1).toString('utf8');
    const equals = record.indexOf('=');
    if (equals === -1) throw new Error('invalid pax record');
    records[record.slice(0, equals)] = record.slice(equals + 1);
    offset += length;
  }
  return records;
};

export function normalizeArchivePath(name) {
  const parts = name.replaceAll('\\', '/').split('/').filter(part => part !== '' && part !== '.');
  if (name.startsWith('/') || parts.some(part => part === '..')) throw new Error(`unsafe archive path: ${name}`);
  return parts.join('/');
}

export function readTarGz(buffer) {
  const tar = gunzipSync(buffer);
  const entries = [];
  let offset = 0;
  let pending = {};
  while (offset + 512 <= tar.length) {
    const header = tar.subarray(offset, offset + 512);
    if (header.every(byte => byte === 0)) break;
    const size = octal(header, 124, 12);
    const type = String.fromCharCode(header[156] || 0x30);
    const data = tar.subarray(offset + 512, offset + 512 + size);
    if (data.length !== size) throw new Error('truncated tar entry');
    offset += 512 + Math.ceil(size / 512) * 512;
    if (type === 'x') { pending = { ...pending, ...paxRecords(data) }; continue; }
    if (type === 'g') continue;
    if (type === 'L') { pending.path = field(data, 0, data.length); continue; }
    const prefix = field(header, 345, 155);
    const name = pending.path ?? (prefix ? `${prefix}/${field(header, 0, 100)}` : field(header, 0, 100));
    const linkTarget = pending.linkpath ?? field(header, 157, 100);
    pending = {};
    const kind = type === '0' || type === '\0' || type === '7' ? 'file'
      : type === '5' ? 'directory' : type === '2' ? 'symlink' : type === '1' ? 'hardlink' : `type-${type}`;
    entries.push({ path: normalizeArchivePath(name), kind, mode: octal(header, 100, 8), size, data: kind === 'file' ? data : null,
      linkTarget: kind === 'symlink' || kind === 'hardlink' ? linkTarget : null });
  }
  return entries;
}
