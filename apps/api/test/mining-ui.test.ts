import test from 'node:test';
import assert from 'node:assert/strict';
import { access, readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { MINING_PROFILE_CATALOG } from '../src/mining-profile-catalog.js';

const webRoot = path.resolve(process.cwd(), '../web');

test('the web site has no mining page: mining is set in GPUbnb Host only', async () => {
  await assert.rejects(access(path.join(webRoot, 'mining.html')));
  await assert.rejects(access(path.join(webRoot, 'mining.js')));
  for (const file of (await readdir(webRoot)).filter((name) => /\.(html|js)$/.test(name))) {
    assert.doesNotMatch(await readFile(path.join(webRoot, file), 'utf8'), /mining\.(html|js)/, file);
  }
  const dashboard = await readFile(path.join(webRoot, 'dashboard.html'), 'utf8');
  assert.match(dashboard, /Expérimental sécurisé/);
  assert.match(dashboard, /désactivé par défaut/);
  assert.doesNotMatch(dashboard, /Minage.*Fonctionnel/s);
});

test('GPUbnb Host offers exactly the enabled profiles, with their miner fees and the ASIC warning', async () => {
  const app = await readFile(path.resolve(process.cwd(), '../host-desktop/src/main.ts'), 'utf8');
  const offered = [...app.matchAll(/^  \{ symbol: '([A-Z]+)'.*?profileId: '([a-z0-9_]+)'(.*)\},$/gm)];
  const enabled = MINING_PROFILE_CATALOG.filter((profile) => profile.enabled);
  assert.deepEqual(offered.map((row) => row[2]).sort(), enabled.map((profile) => profile.id).sort());
  for (const profile of enabled) {
    const [, symbol, , rest] = offered.find((row) => row[2] === profile.id)!;
    assert.equal(symbol, profile.cryptocurrency);
    assert.match(rest!, new RegExp(`minerFee: ${profile.minerDevFeePercent}[, ]`), profile.id);
    assert.equal(/asic: true/.test(rest!), profile.asicDominated === true, profile.id);
  }
  // Every owner brings their own pool, and their own coins never enter the GPUbnb catalogue.
  assert.deepEqual([...app.matchAll(/stratum\+\w+:\/\/[a-z0-9.-]+:\d+/g)].map(([url]) => url), ['stratum+tls://pool.example.com:443', 'stratum+tcp://autre-pool.example.com:3333']);
  assert.match(app, /GPUunion ne fournit aucun pool/);
  // Owner decision: the heat limit from 75 to 95 C stays in every Host. It was lost once.
  assert.match(app, /id="mining-thermal-limit" type="range" min="75" max="95"/);
  assert.match(app, /invoke\('set_mining_thermal_limit'/);
  assert.match(app, /activeView === 'custom' \? customCoins\(\) : MINING_CATALOG/);
  assert.match(app, /Commission GPUunion : 0 %/);
  assert.doesNotMatch(app, /type=["']password["']/i);
});
