import assert from 'node:assert/strict';
import test from 'node:test';
import { advice, figures, hashesPerSecond, lasting, renderDashboard, type DashboardInput } from '../../host-desktop/src/miner-dashboard.js';

const mining = (change: Partial<DashboardInput> = {}): DashboardInput => ({
  symbol: 'ALPH', coinName: 'Alephium', minerName: 'lolMiner', worker: 'pc', wallet: 'w'.repeat(44), running: true, currency: 'EUR',
  heatLimit: 95, minerFeePercent: 1, hasBackup: true, personal: false,
  telemetry: { available: true, hashrate: 200, averageHashrate: 100, hashrateUnit: 'MH/s', acceptedShares: 98, staleShares: 2, hardwareErrors: 0, temperatureCelsius: 80, powerWatts: 50, uptimeSeconds: 3600, poolConnected: true },
  account: { recognised: true, poolName: 'pool', unpaid: 0.5, minimumPayout: 1, payments: [], coinsPerHashDay: 1e-9, poolFeePercent: 1 },
  accountError: false, connection: { poolMs: 30, backupMs: 40 }, history: [], money: { price: 10, kwh: 0.2, watts: null }, nowSeconds: 1_800_000_000, ...change,
});

test('computes what is left to earn and what electricity takes', () => {
  const result = figures(mining());
  assert.ok(Math.abs(result.coinsPerDay! - 0.1 * 0.99 * 0.99) < 1e-9);
  assert.equal(result.source, 'network');
  assert.ok(Math.abs(result.costPerDay! - 0.24) < 1e-9);
  assert.ok(Math.abs(result.profitPerDay! - (0.9801 - 0.24)) < 1e-6);
  assert.equal(result.payoutProgress, 50);
  assert.ok(Math.abs(result.daysToPayout! - 0.5 / 0.09801) < 1e-6);
  assert.equal(result.goodShares, 98);
});

test('an unknown value stays unknown, never zero', () => {
  const input = mining({ telemetry: null, account: null, connection: null, running: false, money: { price: null, kwh: null, watts: null } });
  assert.deepEqual(figures(input), { coinsPerDay: null, source: null, incomePerDay: null, watts: null, costPerDay: null, profitPerDay: null, payoutProgress: null, daysToPayout: null, goodShares: null });
  assert.doesNotMatch(renderDashboard(input), /NaN|undefined|null/);
  assert.equal(hashesPerSecond(5, 'Sol/s'), null);
  assert.equal(hashesPerSecond(5, 'kH/s'), 5000);
});

test('tells the miner what to do, the worst first', () => {
  const texts = (change: Partial<DashboardInput>): string => advice(mining(change)).map(({ level, text }) => `${level}: ${text}`).join('\n');
  assert.match(texts({ money: { price: 0.001, kwh: 0.2, watts: null } }), /^danger: Vous perdez de l’argent/);
  assert.match(texts({}), /good: Vous gagnez plus/);
  assert.match(texts({ hasBackup: false }), /pool de secours/);
  assert.match(texts({ connection: { poolMs: null } }), /^danger: Votre pool ne répond pas/);
  assert.match(texts({ connection: { poolMs: 300 } }), /Votre pool est loin/);
  assert.match(texts({ heatLimit: 82 }), /près de votre limite/);
  assert.match(texts({ money: { price: null, kwh: null, watts: null } }), /Écrivez le prix/);
});

test('shows text from a pool or a miner without running it', () => {
  const page = renderDashboard(mining({ account: { recognised: true, poolName: '<img src=x>', payments: [{ amount: 1, at: '<b>' }] }, worker: '"><script>' }));
  assert.doesNotMatch(page, /<img|<script|<b>/);
  assert.equal(lasting(90_000), '1 j 1 h');
});
