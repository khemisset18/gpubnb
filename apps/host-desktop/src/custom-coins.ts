import { invoke } from '@tauri-apps/api/core';
import { findProgram, readCommand } from './miner-command.js';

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

type CustomCoin = {
  symbol: string; name: string; profileId: string; minerFee?: number; suggestedPool?: string; custom: CustomMiner;
};

type Choices = {
  lolminerAlgorithms: string[];
  xmrigAlgorithms: string[];
  folder: string;
  programs: string[];
};

type Page = {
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
let editing = '';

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

export const editCustomCoin = (symbol: string): void => {
  editing = symbol;
  formOpen = true;
};

export const removeCustomCoin = (symbol: string): void => save(customCoins().filter((coin) => coin.symbol !== symbol));

export const renderCustomCoins = (): string => {
  if (!formOpen) return '<button id="custom-coin-open" class="primary custom-coin-open" type="button">+ Ajouter une crypto</button>';
  const coin = customCoins().find((entry) => entry.symbol === editing);
  const text = (value = ''): string => value.replace(/[&<>"']/g, (character) => `&#${character.charCodeAt(0)};`);
  const command = coin?.profileId === PERSONAL ? `"${coin.custom.program}" ${coin.custom.options}`.trim() : '';
  return `<form id="custom-coin-form" class="mining-configuration" novalidate>
    <div class="configuration-heading"><div><strong>${coin ? 'Modifier' : 'Ajouter une crypto'}</strong><small>Elle reste seulement sur cet ordinateur.</small></div></div>
    <div class="configuration-fields">
      <label>Nom<input id="custom-coin-name" maxlength="40" placeholder="Karlsen" value="${text(coin?.name)}" required></label>
      <label>Sigle<input id="custom-coin-symbol" maxlength="12" placeholder="KLS" value="${text(coin?.symbol)}" ${coin ? 'readonly' : ''} required></label>
      <label>Façon de miner<select id="custom-coin-algorithm" required><option value="">Chargement…</option></select></label>
      <label id="custom-coin-word-field" hidden>Mot de personnalisation<input id="custom-coin-word" maxlength="16" placeholder="BgoldPoW" value="${text(coin?.custom.personalization)}"></label>
    </div>
    <div id="custom-coin-personal">
      <p class="mining-notice">Pour <strong>toutes les cryptos, même celles sorties aujourd’hui</strong> : processeur ou carte graphique. Le site officiel de la crypto, ou l’aide de votre pool, donne le mineur et sa commande.</p>
      <p class="mining-notice"><strong>1.</strong> Mettez le mineur, avec tout son dossier, ici : <code id="custom-coin-folder"></code></p>
      <div class="configuration-actions"><button id="custom-coin-folder-open" class="secondary" type="button">Ouvrir le dossier</button></div>
      <p class="mining-notice"><strong>2.</strong> Collez la commande, ou tout le contenu du fichier .bat donné avec le mineur.</p>
      <textarea id="custom-coin-command" class="powershell" rows="5" maxlength="6000" spellcheck="false" aria-label="Commande PowerShell" placeholder=".\\mineur.exe -a algorithme -o adresse-de-votre-pool:port -u votre-portefeuille.nom-du-pc">${text(command)}</textarea>
      <div class="configuration-actions"><button id="custom-coin-script" class="secondary" type="button">Écrire un script PowerShell</button></div>
      <p class="mining-notice">Le script sert pour lancer plusieurs mineurs à la fois, par exemple carte graphique et processeur. Il s’ouvre dans le Bloc-notes.</p>
      <p class="mining-notice"><span>Dans le dossier :</span> <code id="custom-coin-programs"></code><br>
        <strong>GPUunion n’a pas vérifié ce programme : prenez-le seulement sur le site officiel de son auteur.</strong></p>
    </div>
    <div class="configuration-actions"><button class="primary" type="submit">${coin ? 'Enregistrer' : 'Ajouter'}</button><button id="custom-coin-cancel" class="secondary" type="button">Annuler</button></div>
  </form>`;
};

export const bindCustomCoins = (page: Page): void => {
  document.querySelector<HTMLButtonElement>('#custom-coin-open')?.addEventListener('click', () => {
    editing = '';
    formOpen = true;
    page.redraw();
  });
  const form = document.querySelector<HTMLFormElement>('#custom-coin-form');
  if (!form) return;
  const field = <T extends HTMLElement = HTMLInputElement>(id: string): T => form.querySelector<T>(`#custom-coin-${id}`)!;
  const algorithm = field<HTMLSelectElement>('algorithm');
  const edited = customCoins().find((coin) => coin.symbol === editing);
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
    const selected = algorithm.value || (edited ? `${edited.profileId}:${edited.custom.algorithm}` : '');
    algorithm.innerHTML = `<option value="${PERSONAL}:">Ma commande PowerShell</option>
      <optgroup label="Carte graphique">${options('lolminer_custom', choices.lolminerAlgorithms)}</optgroup>
      <optgroup label="Processeur">${options('xmrig_custom', choices.xmrigAlgorithms)}</optgroup>`;
    if (selected) algorithm.value = selected;
    showChosen();
    field<HTMLElement>('folder').textContent = choices.folder;
    field<HTMLElement>('programs').textContent = choices.programs.slice(0, 12).join(', ') || 'rien pour le moment';
  };
  const chosen = (): [string, string] => {
    const [profile = '', name = ''] = algorithm.value.split(':');
    return [profile, name];
  };
  const showChosen = (): void => {
    const [profile, name] = chosen();
    field<HTMLElement>('personal').hidden = profile !== PERSONAL;
    field<HTMLElement>('word-field').hidden = !NEEDS_WORD.includes(name);
  };
  algorithm.addEventListener('change', showChosen);
  field<HTMLButtonElement>('script').addEventListener('click', () => {
    const symbol = field('symbol').value.trim().toUpperCase();
    if (!/^[A-Z0-9]{1,12}$/.test(symbol)) return page.report('Écrivez d’abord le sigle de la crypto.');
    void invoke<string>('open_personal_script', { symbol }).then((script) => {
      field<HTMLTextAreaElement>('command').value = `.\\${script}`;
    }).catch(() => page.report('Le script ne peut pas être ouvert.'));
  });
  field<HTMLButtonElement>('folder-open').addEventListener('click', () => {
    void invoke('open_personal_miner_folder').catch(() => page.report('Le dossier ne peut pas être ouvert.'));
  });
  field<HTMLButtonElement>('cancel').addEventListener('click', () => {
    formOpen = false;
    page.redraw();
  });
  const submit = async (): Promise<void> => {
    const name = field('name').value.trim();
    const symbol = field('symbol').value.trim().toUpperCase();
    if (!name || !/^[A-Z0-9]{1,12}$/.test(symbol)) return page.report('Écrivez le nom et le sigle de la crypto.');
    if (symbol !== editing && customCoins().some((coin) => coin.symbol === symbol)) return page.report('Vous avez déjà ajouté cette crypto.');
    const [profileId, algorithmName] = chosen();
    if (!profileId) return page.report('La liste des algorithmes est indisponible.');
    let coin: CustomCoin;
    if (profileId === PERSONAL) {
      const command = readCommand(field<HTMLTextAreaElement>('command').value);
      if (!command) return page.report('Une seule commande de mineur est attendue ici. Pour en lancer plusieurs, utilisez « Écrire un script PowerShell ».');
      if (/[|&<>`]/.test(command.options.replace(/"[^"]*"|'[^']*'/g, ''))) return page.report('Pour enchaîner plusieurs commandes, utilisez « Écrire un script PowerShell ».');
      await load(); // the owner may have just added the file
      const found = findProgram(choices?.programs ?? [], command.program);
      if (found.length === 0) return page.report(`« ${command.program} » n’est pas dans le dossier. Mettez-le dedans, puis recommencez.`);
      if (found.length > 1) return page.report(`Il y a plusieurs « ${command.program} ». Écrivez aussi son dossier, par exemple ${found[0]}.`);
      let programSha256: string;
      try {
        programSha256 = await invoke<string>('choose_personal_miner', { program: found[0]! });
      } catch {
        return page.report('Ce programme ne peut pas être lu. Votre antivirus l’a peut-être retiré.');
      }
      coin = {
        symbol, name, profileId, suggestedPool: command.pool,
        custom: { algorithm: '', personalization: '', program: found[0]!, programSha256, options: command.options },
      };
    } else {
      const word = NEEDS_WORD.includes(algorithmName) ? field('word').value.trim() : '';
      if (NEEDS_WORD.includes(algorithmName) && !/^[A-Za-z0-9_]{1,16}$/.test(word)) return page.report('Écrivez le mot de personnalisation donné par le pool.');
      coin = {
        symbol, name, profileId,
        minerFee: profileId === 'xmrig_custom' ? 1 : LOLMINER_FEES[algorithmName] ?? 1,
        custom: { algorithm: algorithmName, personalization: word, program: '', programSha256: '', options: '' },
      };
    }
    save(edited ? customCoins().map((entry) => (entry.symbol === symbol ? coin : entry)) : [...customCoins(), coin]);
    formOpen = false;
    page.added(symbol);
  };
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    void submit();
  });
  void load();
};
