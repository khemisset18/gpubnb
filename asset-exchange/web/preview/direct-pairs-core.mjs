// What the interface may propose, computed only from the answer of GET /v1/pairs.
// Fail closed: an unexpected policy, environment or field proposes nothing. A missing pair is
// reported as unavailable; there is no code here that looks for another route.
const NAMES = Object.freeze({ bitcoin: 'BTC', litecoin: 'LTC', dogecoin: 'DOGE', zcash: 'ZEC', monero: 'XMR', 'bitcoin-cash': 'BCH', pearl: 'PRL',
  ethereum: 'ETH', solana: 'SOL' });
const ENVIRONMENTS = Object.freeze({ LABORATORY: 'Laboratoire (Regtest)', PUBLIC_TEST: 'Réseaux publics de test' });

export function readDirectPairs(answer) {
  if (answer?.policy !== 'DIRECT_ONLY' || answer.realFunds !== false || !Object.hasOwn(ENVIRONMENTS, answer.environment)
    || !Array.isArray(answer.pairs)) throw new Error('Réponse refusée : échanges directs de test uniquement.');
  const pairs = answer.pairs.map((p) => {
    if (p?.direct !== true || p.admissible !== true || p.intermediateAsset !== null || p.platformFeeBps !== 0
      || !Object.hasOwn(NAMES, p.a) || !Object.hasOwn(NAMES, p.b) || p.a === p.b) throw new Error('Paire refusée.');
    return Object.freeze([p.a, p.b]);
  });
  return Object.freeze({ environment: ENVIRONMENTS[answer.environment], pairs: Object.freeze(pairs) });
}

export const coinName = (chain) => NAMES[chain];

export function coinsToGive({ pairs }) {
  return [...new Set(pairs.flat())].sort((x, y) => NAMES[x].localeCompare(NAMES[y]));
}

// Only the coins with an admissible direct pair against `give`.
export function coinsToReceive({ pairs }, give) {
  return pairs.filter((p) => p.includes(give)).map(([a, b]) => (a === give ? b : a))
    .sort((x, y) => NAMES[x].localeCompare(NAMES[y]));
}
