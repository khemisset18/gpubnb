import { coinName, coinsToGive, coinsToReceive, readDirectPairs } from './direct-pairs-core.mjs';

const give = document.querySelector('#give');
const receive = document.querySelector('#receive');
const status = document.querySelector('#pairs-status');

function fill(select, chains) {
  select.replaceChildren(...chains.map((c) => new Option(coinName(c), c)));
  select.disabled = chains.length === 0;
}

try {
  const reply = await fetch('/v1/pairs', { credentials: 'same-origin', headers: { accept: 'application/json' } });
  if (!reply.ok) throw new Error('Paires indisponibles : session de test requise.');
  const book = readDirectPairs(await reply.json());
  const update = () => {
    fill(receive, coinsToReceive(book, give.value));
    status.textContent = `${book.environment}. ${book.pairs.length} paires directes. Aucun fonds réel, aucune commission GPUbnb.`;
  };
  fill(give, coinsToGive(book));
  give.addEventListener('change', update);
  update();
} catch (error) {
  fill(give, []);
  fill(receive, []);
  status.textContent = error.message;
}
