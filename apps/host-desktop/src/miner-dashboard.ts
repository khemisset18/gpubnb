/**
 * What a miner needs to know while mining: speed, connection, real earnings, next payment, cost,
 * and what to do. Pure functions: nothing here asks the network. An unknown value stays "—".
 */
export type Telemetry = {
  available: boolean;
  deviceName?: string | null;
  hashrate?: number | null;
  hashrateUnit?: string | null;
  averageHashrate?: number | null;
  efficiency?: number | null;
  fanPercent?: number | null;
  acceptedShares?: number | null;
  staleShares?: number | null;
  rejectedShares?: number | null;
  hardwareErrors?: number | null;
  temperatureCelsius?: number | null;
  powerWatts?: number | null;
  uptimeSeconds?: number | null;
  poolLatencyMs?: number | null;
  poolConnected: boolean;
};

export type Account = {
  recognised: boolean;
  poolName: string;
  unpaid?: number | null;
  maturing?: number | null;
  paid?: number | null;
  minimumPayout?: number | null;
  earnedDay?: number | null;
  earnedWeek?: number | null;
  poolHashrate?: number | null;
  workersOnline?: number | null;
  lastShareUnix?: number | null;
  poolFeePercent?: number | null;
  payments: { amount: number; at: number | string | null }[];
  coinsPerHashDay?: number | null;
};

export type Connection = { poolMs?: number | null; backupMs?: number | null };
export type MiningDay = { day: number; coin: string; seconds: number; measuredSeconds: number; wattHours: number };

/** Typed by the owner: no price service allows a free use here. */
export type Money = { price: number | null; kwh: number | null; watts: number | null };

export type DashboardInput = {
  symbol: string;
  coinName: string;
  minerName: string;
  worker: string;
  wallet: string;
  running: boolean;
  currency: string;
  heatLimit: number;
  minerFeePercent: number;
  hasBackup: boolean;
  /** The owner's own program chooses its pools itself. */
  personal: boolean;
  telemetry: Telemetry | null;
  account: Account | null;
  accountError: boolean;
  connection: Connection | null;
  history: MiningDay[];
  money: Money;
  nowSeconds: number;
};

const known = (value: number | null | undefined): value is number => typeof value === 'number' && Number.isFinite(value);

/** `150 MH/s` as a number of hashes per second; `null` for a unit that cannot be converted. */
export const hashesPerSecond = (speed: number | null | undefined, unit: string | null | undefined): number | null => {
  const factor = /^([kMGT]?)H\/s$/.exec(unit ?? '');
  if (!known(speed) || !factor) return null;
  return speed * { '': 1, k: 1e3, M: 1e6, G: 1e9, T: 1e12 }[factor[1] as '' | 'k' | 'M' | 'G' | 'T'];
};

export type Figures = {
  coinsPerDay: number | null;
  /** `pool`: really earned in the last 24 hours. `network`: average expected at the present speed. */
  source: 'pool' | 'network' | null;
  incomePerDay: number | null;
  watts: number | null;
  costPerDay: number | null;
  profitPerDay: number | null;
  payoutProgress: number | null;
  daysToPayout: number | null;
  goodShares: number | null;
};

export const figures = (input: DashboardInput): Figures => {
  const { telemetry, account, money } = input;
  const speed = hashesPerSecond(telemetry?.averageHashrate ?? telemetry?.hashrate, telemetry?.hashrateUnit);
  let coinsPerDay: number | null = null;
  let source: Figures['source'] = null;
  if (input.running && known(speed) && known(account?.coinsPerHashDay)) {
    const kept = (1 - input.minerFeePercent / 100) * (1 - (account.poolFeePercent ?? 0) / 100);
    coinsPerDay = speed * account.coinsPerHashDay * kept;
    source = 'network';
  } else if (known(account?.earnedDay) && account.earnedDay > 0) {
    coinsPerDay = account.earnedDay;
    source = 'pool';
  }
  const watts = money.watts ?? telemetry?.powerWatts ?? null;
  const incomePerDay = known(coinsPerDay) && known(money.price) ? coinsPerDay * money.price : null;
  const costPerDay = known(watts) && known(money.kwh) ? (watts * 24 * money.kwh) / 1000 : null;
  const unpaid = account?.unpaid;
  const minimum = account?.minimumPayout;
  const payout = known(unpaid) && known(minimum) && minimum > 0;
  const good = telemetry?.acceptedShares ?? 0;
  const lost = (telemetry?.staleShares ?? 0) + (telemetry?.rejectedShares ?? 0) + (telemetry?.hardwareErrors ?? 0);
  return {
    coinsPerDay, source, incomePerDay, watts, costPerDay,
    profitPerDay: known(incomePerDay) && known(costPerDay) ? incomePerDay - costPerDay : null,
    payoutProgress: payout ? Math.min(100, (unpaid / minimum) * 100) : null,
    daysToPayout: payout && known(coinsPerDay) && coinsPerDay > 0 ? Math.max(0, minimum - unpaid) / coinsPerDay : null,
    goodShares: good + lost > 0 ? (good / (good + lost)) * 100 : null,
  };
};

export type Advice = { level: 'good' | 'warning' | 'danger'; text: string };

/** What to do now, the most important first. Every sentence rests on a measured value. */
export const advice = (input: DashboardInput, result: Figures = figures(input)): Advice[] => {
  const { telemetry, account, connection } = input;
  const list: Advice[] = [];
  const add = (level: Advice['level'], text: string): void => { list.push({ level, text }); };
  if (input.running) {
    if (telemetry?.available && !telemetry.poolConnected) add('danger', 'Le mineur n’est pas connecté au pool. Vérifiez votre connexion et l’adresse du pool.');
    const temperature = telemetry?.temperatureCelsius;
    if (known(temperature) && temperature >= input.heatLimit - 5) {
      add('warning', `La carte est à ${temperature} °C, près de votre limite de ${input.heatLimit} °C. Le mineur va faire des pauses : aérez le PC ou baissez la puissance.`);
    }
    const speed = telemetry?.hashrate;
    const mean = telemetry?.averageHashrate;
    if (known(speed) && known(mean) && mean > 0 && speed < mean * 0.6) add('warning', 'La vitesse a beaucoup baissé. La carte ralentit peut-être à cause de la chaleur, ou un autre programme l’utilise.');
    const shares = (telemetry?.acceptedShares ?? 0) + (telemetry?.staleShares ?? 0) + (telemetry?.rejectedShares ?? 0) + (telemetry?.hardwareErrors ?? 0);
    if (shares >= 20 && known(result.goodShares) && result.goodShares < 97) add('warning', `${(100 - result.goodShares).toFixed(1).replace('.', ',')} % de votre travail est perdu. Essayez un pool plus proche.`);
    if (telemetry?.acceptedShares === 0 && (telemetry.uptimeSeconds ?? 0) > 1800) add('warning', 'Aucune part acceptée depuis plus de 30 minutes. Votre carte est peut-être trop lente pour ce pool : cherchez-en un avec une difficulté plus basse.');
  }
  if (known(connection?.poolMs) && connection.poolMs > 150) add('warning', `Votre pool est loin (${connection.poolMs} ms). Choisissez une adresse plus proche, souvent « eu » en Europe.`);
  if (connection && !known(connection.poolMs)) add('danger', 'Votre pool ne répond pas en ce moment.');
  if (known(result.profitPerDay)) {
    if (result.profitPerDay < 0) add('danger', `Vous perdez de l’argent : l’électricité coûte plus que la crypto gagnée (${money(result.profitPerDay, input.currency)} par jour).`);
    else add('good', `Vous gagnez plus que l’électricité ne coûte (${money(result.profitPerDay, input.currency)} par jour).`);
  } else if (input.running) add('warning', 'Écrivez le prix de la crypto et celui de votre électricité pour savoir si vous gagnez ou perdez de l’argent.');
  if (known(result.daysToPayout) && result.daysToPayout > 365) add('warning', 'À cette vitesse, le premier paiement demande plus d’un an. Choisissez un pool avec un paiement minimum plus bas, ou une autre crypto.');
  if (account && known(account.unpaid) && known(account.minimumPayout) && account.unpaid >= account.minimumPayout) add('good', 'Vous avez atteint le minimum : le pool va vous payer bientôt.');
  if (!input.personal && !input.hasBackup) add('warning', 'Ajoutez un pool de secours : le mineur changera tout seul si le premier tombe en panne.');
  const order = { danger: 0, warning: 1, good: 2 };
  return list.sort((a, b) => order[a.level] - order[b.level]);
};

const plain = (value: number, digits = 4): string => new Intl.NumberFormat('fr-FR', { maximumSignificantDigits: digits }).format(value);
const coins = (value: number | null | undefined, symbol: string): string => (known(value) ? `${plain(value)} ${symbol}` : '—');
const metric = (value: number | null | undefined, unit: string, digits = 3): string => (known(value) ? `${plain(value, digits)} ${unit}` : '—');
function money(value: number | null | undefined, currency: string): string {
  if (!known(value)) return '—';
  const small = Math.abs(value) < 1;
  return new Intl.NumberFormat('fr-FR', { style: 'currency', currency, ...(small ? { maximumSignificantDigits: 3 } : {}) }).format(value);
}
const speedOf = (hashes: number | null | undefined): string => {
  if (!known(hashes)) return '—';
  const step = hashes >= 1e12 ? [1e12, 'TH/s'] as const : hashes >= 1e9 ? [1e9, 'GH/s'] as const : hashes >= 1e6 ? [1e6, 'MH/s'] as const : hashes >= 1e3 ? [1e3, 'kH/s'] as const : [1, 'H/s'] as const;
  return `${plain(hashes / step[0], 3)} ${step[1]}`;
};
export const lasting = (seconds: number | null | undefined): string => {
  if (!known(seconds)) return '—';
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days > 3650) return 'plus de 10 ans';
  if (days > 60) return `${Math.round(days / 30.4)} mois`;
  if (days > 0) return `${days} j ${hours} h`;
  return hours > 0 ? `${hours} h ${minutes} min` : `${minutes} min`;
};
const text = (value: string): string => value.replace(/[&<>"']/g, (character) => `&#${character.charCodeAt(0)};`);
const shortWallet = (wallet: string): string => (wallet.length > 20 ? `${wallet.slice(0, 8)}…${wallet.slice(-6)}` : wallet);
const moment = (at: number | string | null): string => {
  const date = new Date(typeof at === 'number' ? at * 1000 : at ?? NaN);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' });
};
const cells = (entries: [string, string, (string | undefined)?][]): string => `<dl class="performance-grid">${entries
  .map(([label, value, note]) => `<div><dt>${label}</dt><dd title="${text(value)}">${text(value)}</dd>${note ? `<small>${text(note)}</small>` : ''}</div>`).join('')}</dl>`;

export const renderDashboard = (input: DashboardInput): string => {
  const { telemetry, account, connection, symbol, currency } = input;
  const result = figures(input);
  const live = input.running ? telemetry : null;
  const today = Math.floor(input.nowSeconds / 86400);
  const sum = (days: number): MiningDay => input.history
    .filter((entry) => entry.coin === symbol && entry.day > today - days)
    .reduce((all, entry) => ({ ...all, seconds: all.seconds + entry.seconds, measuredSeconds: all.measuredSeconds + entry.measuredSeconds, wattHours: all.wattHours + entry.wattHours }), { day: 0, coin: symbol, seconds: 0, measuredSeconds: 0, wattHours: 0 });
  const used = (days: number): [string, string] => {
    const total = sum(days);
    const energy = total.measuredSeconds > 0 ? total.wattHours / 1000 : null;
    const cost = known(energy) && known(input.money.kwh) ? ` · ${money(energy * input.money.kwh, currency)}` : '';
    return [lasting(total.seconds), known(energy) ? `${plain(energy, 3)} kWh${cost}` : 'électricité non mesurée'];
  };
  const worth = (value: number | null | undefined): string | undefined => (known(value) && known(input.money.price) ? `≈ ${money(value * input.money.price, currency)}` : undefined);
  const paidNote = !account ? (input.accountError ? 'Le pool ne répond pas' : 'Lecture en cours…') : !account.recognised ? 'À lire sur la page de votre pool' : undefined;
  const poolStop = !connection ? '—' : known(connection.poolMs) ? `${connection.poolMs} ms` : 'Ne répond pas';
  const progress = result.payoutProgress;
  return `<section class="mining-performance miner-dashboard">
  <div class="performance-heading"><div><p class="eyebrow">Tableau de bord du mineur</p><h2>${text(input.coinName)} (${text(symbol)})</h2></div><span class="badge">${input.running ? 'Minage en cours' : 'À l’arrêt'}</span></div>
  <h3>Que faire maintenant ?</h3>
  <ul class="miner-advice">${(advice(input, result).map(({ level, text: line }) => `<li class="${level}">${text(line)}</li>`).join('')) || '<li class="good">Tout va bien.</li>'}</ul>
  <h3>Ce que vous gagnez</h3>
  ${cells([
    ['Pas encore payé', coins(account?.unpaid, symbol), paidNote ?? worth(account?.unpaid)],
    ['Déjà payé', coins(account?.paid, symbol), paidNote ?? worth(account?.paid)],
    ['Gagné en 24 h', coins(account?.earnedDay, symbol), paidNote ?? worth(account?.earnedDay)],
    ['Gagné en 7 jours', coins(account?.earnedWeek, symbol), paidNote ?? worth(account?.earnedWeek)],
    ['À gagner par jour', coins(result.coinsPerDay, symbol), result.source === 'network' ? 'moyenne prévue à cette vitesse' : result.source === 'pool' ? 'comme les dernières 24 h' : 'pas assez d’informations'],
    ['À gagner par mois', coins(known(result.coinsPerDay) ? result.coinsPerDay * 30 : null, symbol), worth(known(result.coinsPerDay) ? result.coinsPerDay * 30 : null)],
    ['En attente de validation', coins(account?.maturing, symbol)],
    ['Prochain paiement dans', known(result.daysToPayout) ? lasting(result.daysToPayout * 86400) : '—', known(account?.minimumPayout) ? `minimum : ${coins(account.minimumPayout, symbol)}` : undefined],
  ])}
  ${known(progress) ? `<div class="payout-progress"><progress max="100" value="${progress}"></progress><span>${plain(progress, 3)} % du prochain paiement</span></div>` : ''}
  ${account?.payments.length ? `<details><summary>Derniers paiements</summary><ul class="miner-payments">${account.payments.map((payment) => `<li>${text(moment(payment.at))} : <strong>${text(coins(payment.amount, symbol))}</strong></li>`).join('')}</ul></details>` : ''}
  <h3>Argent et électricité</h3>
  ${cells([
    ['Revenu par jour', money(result.incomePerDay, currency)],
    ['Électricité par jour', money(result.costPerDay, currency), known(result.watts) ? `${plain(result.watts, 3)} W${known(input.money.watts) ? ', écrits par vous' : ', carte seulement'}` : 'puissance inconnue'],
    ['Résultat par jour', money(result.profitPerDay, currency), 'revenu moins électricité'],
    ['Résultat par mois', money(known(result.profitPerDay) ? result.profitPerDay * 30 : null, currency)],
    ['Miné aujourd’hui', ...used(1)],
    ['Miné en 7 jours', ...used(7)],
  ])}
  <form id="miner-money" class="configuration-fields">
    <label>Prix de 1 ${text(symbol)} (${currency})<input id="miner-price" inputmode="decimal" maxlength="24" value="${input.money.price ?? ''}" placeholder="0,02"></label>
    <label>Prix du kWh (${currency})<input id="miner-kwh" inputmode="decimal" maxlength="12" value="${input.money.kwh ?? ''}" placeholder="0,20"></label>
    <label>Puissance du PC entier (W)<input id="miner-watts" inputmode="decimal" maxlength="6" value="${input.money.watts ?? ''}" placeholder="facultatif"></label>
    <button class="secondary" type="submit">Calculer</button>
  </form>
  <h3>Votre machine</h3>
  ${cells([
    ['Vitesse', metric(live?.hashrate, live?.hashrateUnit ?? 'H/s')],
    ['Vitesse moyenne', metric(live?.averageHashrate, live?.hashrateUnit ?? 'H/s'), 'pauses comprises'],
    ['Vitesse vue par le pool', speedOf(account?.poolHashrate)],
    ['Température', metric(live?.temperatureCelsius, '°C'), `limite : ${input.heatLimit} °C`],
    ['Puissance', metric(live?.powerWatts, 'W'), known(live?.fanPercent) ? `ventilateur : ${live.fanPercent} %` : undefined],
    ['Efficacité', metric(live?.efficiency, `${live?.hashrateUnit ?? 'H/s'} par W`)],
    ['Miné depuis', lasting(live?.uptimeSeconds)],
    ['Matériel', live?.deviceName ?? '—', input.minerName],
  ])}
  <h3>Votre connexion</h3>
  ${cells([
    ['Pool', input.running ? live?.poolConnected ? 'Connecté' : 'En attente' : 'À l’arrêt', account?.poolName],
    ['Délai du pool', poolStop, known(connection?.poolMs) ? connection.poolMs <= 60 ? 'très bon' : connection.poolMs <= 150 ? 'bon' : 'lent' : undefined],
    ['Pool de secours', input.personal ? 'Dans votre commande' : !input.hasBackup ? 'Aucun' : known(connection?.backupMs) ? `Prêt, ${connection.backupMs} ms` : connection ? 'Ne répond pas' : '—'],
    ['Travail accepté', known(result.goodShares) ? `${plain(result.goodShares, 3)} %` : '—', live ? `${live.acceptedShares ?? 0} acceptées, ${(live.staleShares ?? 0) + (live.rejectedShares ?? 0)} perdues` : undefined],
    ['Dernière part vue', known(account?.lastShareUnix) ? `il y a ${lasting(Math.max(0, input.nowSeconds - account.lastShareUnix))}` : '—'],
    ['PC en ligne au pool', known(account?.workersOnline) ? String(account.workersOnline) : '—', `ce PC : ${input.worker}`],
    ['Frais', known(account?.poolFeePercent) ? `Pool ${plain(account.poolFeePercent)} %` : '—', `mineur ${plain(input.minerFeePercent)} %, GPUunion 0 %`],
    ['Portefeuille', shortWallet(input.wallet)],
  ])}
  <p class="performance-note">Les gains viennent directement de votre pool. « À gagner » est une moyenne : la chance, le réseau et le prix changent. Le prix est celui que vous avez écrit.</p></section>`;
};
