import { invoke } from '@tauri-apps/api/core';
import { openUrl } from '@tauri-apps/plugin-opener';

// The direct exchange: test coins, or real ones after a warning (still in test, not audited). The native side runs the program shipped with the Host inside
// Ubuntu (WSL); its pages open in the browser, where the wallet extensions are.

type ExchangeStatus = { bundled: boolean; ubuntuInstalled: boolean; openPages: number[]; log: string };

const PAGES: ReadonlyArray<readonly [number, string]> = [
  [7421, 'Ouvrir la page de la première personne'],
  [7422, 'Ouvrir la page de la deuxième personne'],
  [7411, 'Ouvrir la page de l’échange'],
];
const POLL_MS = 4_000;

let timer: number | undefined;
let drawn = '';

const escapeHtml = (value: string): string => value.replace(/[&<>"']/g, (char) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[char] ?? char));

const problem = (error: unknown): string => {
  const value = String(error);
  if (value.includes('exchange_already_running')) return 'L’échange est déjà démarré.';
  if (value.includes('exchange_ubuntu_missing')) return 'Ubuntu n’est pas installé sur ce PC.';
  if (value.includes('exchange_not_bundled')) return 'Cette version de GPUunion Host ne contient pas l’échange.';
  return 'L’échange n’a pas pu démarrer.';
};

export const renderExchangePage = (): string => `<section class="content exchange-page"><header class="topbar"><div><p class="eyebrow">Échange direct</p><h1>Échangez sans intermédiaire.</h1>
  <p class="lead">Deux personnes s’échangent des cryptomonnaies directement. GPUunion ne garde jamais les fonds et ne prend aucune commission.</p></div></header>
  <section class="alert-card danger"><strong>L’échange est en test. Il n’a pas encore été vérifié par un expert indépendant.</strong></section>
  <div id="exchange-root"><p>Chargement…</p></div><p id="exchange-message" class="action-status" aria-live="polite"></p></section>`;

const body = (status: ExchangeStatus): string => {
  if (!status.bundled) return `<section class="explanation"><h2>Cette version de GPUunion Host ne contient pas l’échange.</h2></section>`;
  if (!status.ubuntuInstalled) return `<section class="explanation"><h2>Ubuntu n’est pas installé sur ce PC.</h2>
    <p>Ouvrez PowerShell, copiez cette commande, puis redémarrez le PC.</p><code>wsl --install -d Ubuntu</code></section>`;
  const running = status.openPages.length > 0;
  const pages = PAGES.filter(([port]) => status.openPages.includes(port))
    .map(([port, label]) => `<button class="primary large" data-exchange-page="${port}">${label}</button>`).join('');
  return `<section class="explanation"><h2>${running ? 'L’échange est démarré.' : 'L’échange est arrêté.'}</h2>
    <p>${running ? 'Un échange en cours continue même si vous fermez GPUunion Host. Laissez le PC allumé.' : 'Avec l’argent réel, le carnet d’offres est commun à tout le monde sur Internet. Sinon, essayez avec des pièces sans valeur, seul ou avec un deuxième ordinateur.'}</p>
    <div class="actions">${running ? `${pages}<button class="secondary large" data-exchange-action="stop">Arrêter l’échange</button>`
    : `<button class="primary large" data-exchange-action="start">Démarrer sur ce PC</button>
      <button class="secondary large" data-exchange-warning>Argent réel (en test)</button>
      <button class="secondary large" data-exchange-action="first_computer">Deux ordinateurs : je suis le PC 1</button>
      <button class="secondary large" data-exchange-action="second_computer">Deux ordinateurs : je suis le PC 2</button>`}
      ${running ? '' : '<button class="secondary large" data-exchange-action="check">Diagnostic</button>'}</div>
    ${running ? '' : `<section id="exchange-warning" class="alert-card danger" hidden><strong>Argent réel, en test</strong>
      <p>Vous échangez avec des personnes que GPUunion ne connaît pas. Vous pouvez perdre tout ce que vous envoyez. N’envoyez que quelques euros. GPUunion ne peut pas annuler un paiement ni vous rembourser.</p>
      <button class="primary large" data-exchange-action="start_real">J’accepte le risque et je démarre</button></section>`}
    ${status.log.trim() ? `<h3>Messages du programme</h3><pre class="exchange-log" translate="no" data-i18n-skip>${escapeHtml(status.log.trim())}</pre>` : ''}</section>`;
};

const message = (text: string, tone: 'info' | 'error' = 'info'): void => {
  const node = document.querySelector<HTMLElement>('#exchange-message');
  if (!node) return;
  node.dataset.tone = tone;
  node.textContent = text;
};

const bind = (): void => {
  document.querySelector('[data-exchange-warning]')?.addEventListener('click', () => {
    const warning = document.querySelector<HTMLElement>('#exchange-warning');
    if (warning) warning.hidden = false;
  });
  document.querySelectorAll<HTMLButtonElement>('[data-exchange-page]').forEach((button) => button.addEventListener('click', () => {
    void openUrl(`http://localhost:${Number(button.dataset.exchangePage)}/`).catch(() => message('Le navigateur n’a pas pu s’ouvrir automatiquement.', 'error'));
  }));
  document.querySelectorAll<HTMLButtonElement>('[data-exchange-action]').forEach((button) => button.addEventListener('click', () => {
    document.querySelectorAll<HTMLButtonElement>('[data-exchange-action]').forEach((other) => { other.disabled = true; });
    message('Demande envoyée. Cela peut prendre une minute.');
    void invoke('exchange_action', { action: button.dataset.exchangeAction })
      .catch((error: unknown) => message(problem(error), 'error'))
      .finally(() => { drawn = ''; });
  }));
};

const poll = async (): Promise<void> => {
  const root = document.querySelector<HTMLElement>('#exchange-root');
  if (!root) return; // another tab is shown
  try {
    const html = body(await invoke<ExchangeStatus>('exchange_status'));
    if (html !== drawn) {
      drawn = html;
      root.innerHTML = html;
      bind();
    }
  } catch (error: unknown) {
    message(problem(error), 'error');
  }
  if (timer !== undefined) window.clearTimeout(timer);
  timer = window.setTimeout(() => void poll(), POLL_MS);
};

export const startExchangePage = (): void => {
  drawn = '';
  void poll();
};
