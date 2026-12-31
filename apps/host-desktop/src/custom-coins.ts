import { invoke } from '@tauri-apps/api/core';

/**
 * Coins the owner adds themselves. They stay on this computer: nothing is sent to the website,
 * and no other Host sees them. The native side checks every field again before mining.
 */
export type CustomMiner = {
  algorithm: string;
  personalization: string;
  program: string;
  programSha256: string;
  options: string;
};

type CustomCoin = { symbol: string; name: string; profileId: string; minerFee?: number; custom: CustomMiner };

type Choices = {
  lolminerAlgorithms: string[];
  xmrigAlgorithms: string[];
  folder: string;
  programs: { name: string; sha256: string }[];
};

type Page = {
  taken: () => string[];
  added: (symbol: string) => void;
  redraw: () => void;
  report: (text: string) => void;
  escapeHtml: (value: string) => string;
};

const STORAGE_KEY = 'gpubnb-custom-coins';
const PERSONAL = 'personal_miner';
const NEEDS_WORD = ['EQUI144_5', 'EQUI192_7'];
// Fees printed by `lolMiner --list-algos` (1.98a); the others are 1 %. XMRig keeps 1 %.
const LOLMINER_FEES: Record<string, number> = {
  ALEPH: 0.75, RADIANT: 0.75, ETCHASH: 0.7, ETHASH: 0.7, UBQHASH: 0.7, AUTOLYKOS2: 1.5, FLUX: 1.5,
  C29AE: 2, C31: 2, C32: 2, CR29: 2, NEXA: 2, OCTOPUS: 2, C30CTX: 2.5,
};

let formOpen = false;

export const isPersonalMiner = (profileId?: string | null): boolean => profileId === PERSONAL;
export const customCoinFormIsOpen = (): boolean => formOpen;

export const customCoins = (): CustomCoin[] => {
  try {
    const saved: unknown = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? '[]');
    if (!Array.isArray(saved)) return [];
    return saved.filter((coin: Partial<CustomCoin> | null): coin is CustomCoin => (
      typeof coin?.symbol === 'string' && typeof coin.name === 'string'
      && typeof coin.profileId === 'string' && typeof coin.custom === 'object' && coin.custom !== null
    ));
  } catch {
    return [];
  }
};

const save = (coins: CustomCoin[]): void => window.localStorage.setItem(STORAGE_KEY, JSON.stringify(coins));

export const removeCustomCoin = (symbol: string): void => save(customCoins().filter((coin) => coin.symbol !== symbol));

export const renderCustomCoins = (): string => {
  if (!formOpen) return '<button id="custom-coin-open" class="primary custom-coin-open" type="button">+ Ajouter ta crypto</button>';
  return `<form id="custom-coin-form" class="mining-configuration" novalidate>
    <div class="configuration-heading"><div><strong>Ajouter ta crypto</strong><small>Elle reste seulement sur cet ordinateur.</small></div></div>
    <div class="configuration-fields">
      <label>Nom<input id="custom-coin-name" maxlength="40" placeholder="Karlsen" required></label>
      <label>Sigle<input id="custom-coin-symbol" maxlength="12" placeholder="KLS" required></label>
      <label>Algorithme<select id="custom-coin-algorithm" required><option value="">Chargement…</option></select></label>
      <label id="custom-coin-word-field" hidden>Mot de personnalisation<input id="custom-coin-word" maxlength="16" placeholder="BgoldPoW"></label>
    </div>
    <p class="mining-notice">L’algorithme est écrit sur le site de la crypto ou sur la page d’aide de son pool.</p>
    <div id="custom-coin-personal" hidden>
      <p class="mining-notice">1. Mettez votre mineur dans ce dossier : <code id="custom-coin-folder"></code><br>
        2. Choisissez-le ici, puis recopiez ses options depuis la page d’aide du pool.<br>
        <strong>GPUbnb n’a pas vérifié ce programme : prenez-le seulement sur le site officiel de son auteur.</strong></p>
      <div class="configuration-fields">
        <label>Mineur<select id="custom-coin-program"></select></label>
        <label>Options<input id="custom-coin-options" maxlength="512" placeholder="-a kawpow -o {pool} -u {wallet}.{worker}"></label>
      </div>
      <p class="mining-notice"><code>{pool}</code> : adresse complète du pool. <code>{serveur}</code> : la même sans « stratum+tcp:// ». <code>{wallet}</code> : votre portefeuille. <code>{worker}</code> : nom de ce PC.</p>
      <button id="custom-coin-reload" class="secondary" type="button">Actualiser la liste</button>
    </div>
    <div class="configuration-actions"><button class="primary" type="submit">Ajouter</button><button id="custom-coin-cancel" class="secondary" type="button">Annuler</button></div>
  </form>`;
};

export const bindCustomCoins = (page: Page): void => {
  document.querySelector<HTMLButtonElement>('#custom-coin-open')?.addEventListener('click', () => {
    formOpen = true;
    page.redraw();
  });
  const form = document.querySelector<HTMLFormElement>('#custom-coin-form');
  if (!form) return;
  const field = <T extends HTMLElement = HTMLInputElement>(id: string): T => form.querySelector<T>(`#custom-coin-${id}`)!;
  const algorithm = field<HTMLSelectElement>('algorithm');
  const program = field<HTMLSelectElement>('program');
  let choices: Choices | null = null;

  const load = async (): Promise<void> => {
    try {
      choices = await invoke<Choices>('custom_miner_choices');
    } catch {
      page.report('La liste des algorithmes est indisponible.');
      return;
    }
    const options = (profile: string, names: string[]): string => names
      .map((name) => `<option value="${profile}:${page.escapeHtml(name)}">${page.escapeHtml(name)}</option>`).join('');
    const selected = algorithm.value;
    algorithm.innerHTML = `<option value="">Choisir…</option>
      <optgroup label="Carte graphique">${options('lolminer_custom', choices.lolminerAlgorithms)}</optgroup>
      <optgroup label="Processeur">${options('xmrig_custom', choices.xmrigAlgorithms)}</optgroup>
      <optgroup label="Autre"><option value="${PERSONAL}:">Pas dans la liste : utiliser mon propre mineur</option></optgroup>`;
    algorithm.value = selected;
    field<HTMLElement>('folder').textContent = choices.folder;
    program.innerHTML = choices.programs.length
      ? choices.programs.map(({ name }) => `<option value="${page.escapeHtml(name)}">${page.escapeHtml(name)}</option>`).join('')
      : '<option value="">Aucun mineur dans le dossier</option>';
  };
  const chosen = (): [string, string] => {
    const [profile = '', name = ''] = algorithm.value.split(':');
    return [profile, name];
  };
  algorithm.addEventListener('change', () => {
    const [profile, name] = chosen();
    field<HTMLElement>('personal').hidden = profile !== PERSONAL;
    field<HTMLElement>('word-field').hidden = !NEEDS_WORD.includes(name);
  });
  field<HTMLButtonElement>('reload').addEventListener('click', () => void load());
  field<HTMLButtonElement>('cancel').addEventListener('click', () => {
    formOpen = false;
    page.redraw();
  });
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const name = field('name').value.trim();
    const symbol = field('symbol').value.trim().toUpperCase();
    const [profileId, algorithmName] = chosen();
    const personal = profileId === PERSONAL;
    const word = NEEDS_WORD.includes(algorithmName) ? field('word').value.trim() : '';
    const file = personal ? choices?.programs.find((entry) => entry.name === program.value) : undefined;
    const options = personal ? field('options').value.trim() : '';
    if (!name || !/^[A-Z0-9]{1,12}$/.test(symbol)) return page.report('Écrivez le nom et le sigle de la crypto.');
    if (page.taken().includes(symbol)) return page.report('Cette crypto est déjà dans la liste.');
    if (!profileId) return page.report('Choisissez l’algorithme.');
    if (NEEDS_WORD.includes(algorithmName) && !/^[A-Za-z0-9_]{1,16}$/.test(word)) return page.report('Écrivez le mot de personnalisation donné par le pool.');
    if (personal && !file) return page.report('Mettez votre mineur dans le dossier indiqué, puis actualisez la liste.');
    if (personal && !(options.includes('{wallet}') && /\{(pool|serveur)\}/.test(options))) return page.report('Les options doivent contenir {wallet} et {pool} ou {serveur}.');
    save([...customCoins(), {
      symbol,
      name,
      profileId,
      ...(personal ? {} : { minerFee: profileId === 'xmrig_custom' ? 1 : LOLMINER_FEES[algorithmName] ?? 1 }),
      custom: { algorithm: algorithmName, personalization: word, program: file?.name ?? '', programSha256: file?.sha256 ?? '', options },
    }]);
    formOpen = false;
    page.added(symbol);
  });
  void load();
};
