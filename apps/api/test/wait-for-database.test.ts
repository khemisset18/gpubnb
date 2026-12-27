import assert from 'node:assert/strict';
import { createServer } from 'node:net';
import test from 'node:test';
import { waitForDatabase } from '../src/wait-for-database.js';

const full = { code: 1, text: 'Error: Schema engine error:\nFATAL: (EMAXCONNSESSION) max clients reached in session mode' };
const freePort = () => new Promise<number>((resolve) => { const s = createServer().listen(0, '127.0.0.1', () => { const { port } = s.address() as { port: number }; s.close(() => resolve(port)); }); });

test('a full database: healthy for the host, closed for everybody else, then the migrations run and the port is free', async () => {
  const port = await freePort();
  const seen: number[] = [];
  let tries = 0;
  const run = async () => {
    tries += 1;
    if (tries === 1) return full;
    for (const path of ['/health', '/listings']) seen.push((await fetch(`http://127.0.0.1:${port}${path}`)).status);
    return tries < 3 ? full : { code: 0, text: '' };
  };
  assert.equal(await waitForDatabase({ run, port, host: '127.0.0.1', everyMs: 10, say: () => {} }), 0);
  assert.deepEqual(seen, [200, 503, 200, 503]);
  await assert.rejects(fetch(`http://127.0.0.1:${port}/health`));
});

test('any other failure stops at once and never looks healthy; a database that stays full is given up', async () => {
  const port = await freePort();
  let tries = 0;
  assert.equal(await waitForDatabase({ run: async () => { tries += 1; return { code: 7, text: 'P3009 migrate found failed migrations' }; }, port }), 7);
  assert.equal(tries, 1);
  assert.equal(await waitForDatabase({ run: async () => full, port, host: '127.0.0.1', everyMs: 5, patienceMs: 40, say: () => {} }), 1);
});
