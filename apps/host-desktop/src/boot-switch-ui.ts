import { invoke } from '@tauri-apps/api/core';

// Windows <-> GPUunion OS switch: the owner's settings card and the warning
// shown before the PC restarts for a rental. The agent (a Windows service)
// decides; this app only reports whether someone is using the PC and relays
// the owner's answer (accept / postpone / refuse / cancel).

export type AvailabilityWindow = { days: number[]; start: string; end: string };
export type BootSwitchSettings = { autoSwitch: boolean; availability: AvailabilityWindow[] };
export type BootSwitchRequest = {
  key: string;
  state: 'asking' | 'switching' | 'refused' | string;
  bookingId?: string | null;
  startsAt?: string | null;
  askedAt?: string | null;
  timeoutSeconds?: number | null;
  countdownSeconds?: number | null;
  reason?: string | null;
  at?: string | null;
};

const DAY_LABELS = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim'];
const TICK_MS = 15_000;
const TIME_PATTERN = /^([01]\d|2[0-3]):[0-5]\d$|^24:00$/;

const escapeHtml = (value: string): string => value.replace(/[&<>"']/g, (char) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[char] ?? char));

export const secondsLeft = (from: string | null | undefined, total: number | null | undefined, now = Date.now()): number | null => {
  if (!from || total == null) return null;
  const start = Date.parse(from);
  if (Number.isNaN(start)) return null;
  return Math.max(0, Math.round(total - (now - start) / 1000));
};

export const refusalLabel = (reason: string | null | undefined): string => ({
  user_refuse: 'Vous avez refusé cette location. Votre PC reste sous Windows.',
  user_postpone: 'C’est noté : votre PC reste sous Windows pour l’instant.',
  user_cancel: 'Redémarrage annulé. Votre PC reste sous Windows.',
  auto_switch_disabled: 'La bascule automatique est désactivée.',
  outside_availability: 'En dehors de vos horaires de disponibilité.',
  boot_entry_missing: 'GPUunion OS n’est pas installé sur ce PC (entrée de démarrage introuvable).',
}[reason ?? ''] ?? 'Bascule refusée.');

const formatLocal = (iso: string | null | undefined): string => {
  if (!iso) return '';
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' });
};

let settings: BootSwitchSettings | null = null;
let available = true;
let currentRequest: BootSwitchRequest | null = null;
let tickTimer: number | undefined;
let countdownTimer: number | undefined;

export const renderBootSwitchCard = (): string => {
  if (!available) return '';
  if (!settings) return '<section class="boot-switch-card" id="boot-switch-card"><p class="eyebrow">Location quand vous n’utilisez pas le PC</p><p>Chargement…</p></section>';
  const window = settings.availability[0] ?? { days: [0, 1, 2, 3, 4, 5, 6], start: '00:00', end: '24:00' };
  const always = settings.availability.length === 0;
  const days = DAY_LABELS.map((label, index) => `<label class="day"><input type="checkbox" name="bs-day" value="${index}" ${window.days.includes(index) ? 'checked' : ''} ${always ? 'disabled' : ''}>${label}</label>`).join('');
  return `<section class="boot-switch-card" id="boot-switch-card">
    <div><p class="eyebrow">Location quand vous n’utilisez pas le PC</p><h2>Bascule automatique vers GPUunion OS</h2>
    <p>Votre PC reste sous Windows. Quand quelqu’un loue votre carte, GPUunion vous prévient. Si vous n’êtes pas devant le PC (10 minutes sans clavier ni souris, ou personne connecté), il redémarre tout seul sur GPUunion OS, puis revient sur Windows après la location. Vos fichiers Windows ne sont jamais touchés.</p></div>
    <form id="boot-switch-form" class="boot-switch-form">
      <label class="toggle"><input type="checkbox" id="bs-auto" ${settings.autoSwitch ? 'checked' : ''}> Autoriser la bascule automatique</label>
      <fieldset><legend>Quand ?</legend>
        <label><input type="radio" name="bs-when" value="always" ${always ? 'checked' : ''}> À tout moment</label>
        <label><input type="radio" name="bs-when" value="hours" ${always ? '' : 'checked'}> Seulement à ces horaires</label>
        <div class="days">${days}</div>
        <label>De <input type="time" id="bs-start" value="${escapeHtml(window.start === '24:00' ? '23:59' : window.start)}" ${always ? 'disabled' : ''}></label>
        <label>à <input type="time" id="bs-end" value="${escapeHtml(window.end === '24:00' ? '23:59' : window.end)}" ${always ? 'disabled' : ''}></label>
      </fieldset>
      <button class="primary" type="submit">Enregistrer</button>
      <p id="bs-status" class="action-status" aria-live="polite"></p>
    </form></section>`;
};

const readForm = (): BootSwitchSettings | string => {
  const autoSwitch = document.querySelector<HTMLInputElement>('#bs-auto')?.checked ?? false;
  const when = document.querySelector<HTMLInputElement>('input[name="bs-when"]:checked')?.value ?? 'always';
  if (when === 'always') return { autoSwitch, availability: [] };
  const days = Array.from(document.querySelectorAll<HTMLInputElement>('input[name="bs-day"]:checked')).map((input) => Number(input.value));
  const start = document.querySelector<HTMLInputElement>('#bs-start')?.value ?? '';
  let end = document.querySelector<HTMLInputElement>('#bs-end')?.value ?? '';
  if (end === '23:59') end = '24:00';
  if (days.length === 0) return 'Choisissez au moins un jour.';
  if (!TIME_PATTERN.test(start) || !TIME_PATTERN.test(end) || start >= end) return 'L’heure de fin doit être après l’heure de début.';
  return { autoSwitch, availability: [{ days, start, end }] };
};

export const bindBootSwitchCard = (): void => {
  const form = document.querySelector<HTMLFormElement>('#boot-switch-form');
  if (!form) return;
  form.querySelectorAll<HTMLInputElement>('input[name="bs-when"]').forEach((radio) => radio.addEventListener('change', () => {
    const always = radio.value === 'always' && radio.checked;
    form.querySelectorAll<HTMLInputElement>('input[name="bs-day"], #bs-start, #bs-end').forEach((input) => { input.disabled = always; });
  }));
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const status = document.querySelector<HTMLElement>('#bs-status');
    const candidate = readForm();
    if (typeof candidate === 'string') {
      if (status) status.textContent = candidate;
      return;
    }
    void invoke('boot_switch_settings_save', { settings: candidate })
      .then(() => {
        settings = candidate;
        if (status) status.textContent = 'Enregistré.';
      })
      .catch(() => { if (status) status.textContent = 'Enregistrement refusé : réglage invalide.'; });
  });
};

const closeDialog = (): void => {
  if (countdownTimer !== undefined) window.clearInterval(countdownTimer);
  countdownTimer = undefined;
  document.querySelector('#boot-switch-dialog')?.remove();
};

const answer = (value: 'accept' | 'postpone' | 'refuse' | 'cancel'): void => {
  if (!currentRequest) return;
  const key = currentRequest.key;
  document.querySelectorAll<HTMLButtonElement>('#boot-switch-dialog button').forEach((button) => { button.disabled = true; });
  const note = document.querySelector<HTMLElement>('#boot-switch-dialog .note');
  if (note) note.textContent = 'Réponse envoyée. GPUunion la prend en compte dans quelques secondes.';
  void invoke('boot_switch_answer', { key, value }).catch(() => {
    if (note) note.textContent = 'La réponse n’a pas pu être enregistrée.';
  });
};

const showDialog = (request: BootSwitchRequest): void => {
  const existing = document.querySelector<HTMLElement>('#boot-switch-dialog');
  if (existing && existing.dataset.key === request.key && existing.dataset.state === request.state) return;
  closeDialog();
  if (request.state !== 'asking' && request.state !== 'switching') return;
  const asking = request.state === 'asking';
  const starts = formatLocal(request.startsAt);
  const dialog = document.createElement('div');
  dialog.id = 'boot-switch-dialog';
  dialog.className = 'boot-switch-dialog';
  dialog.dataset.key = request.key;
  dialog.dataset.state = request.state;
  dialog.setAttribute('role', 'alertdialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.innerHTML = asking
    ? `<div class="panel"><h2>Quelqu’un veut louer votre carte graphique</h2>
      <p>${starts ? `La location commence le ${escapeHtml(starts)}. ` : ''}Pour cela, le PC doit redémarrer sur GPUunion OS. Enregistrez votre travail.</p>
      <p>Sans réponse, le PC redémarrera dans <strong class="countdown"></strong>.</p>
      <div class="actions"><button class="primary" data-answer="accept">Redémarrer maintenant</button><button class="secondary" data-answer="postpone">Pas maintenant</button><button class="secondary" data-answer="refuse">Refuser cette location</button></div>
      <p class="note"></p></div>`
    : `<div class="panel"><h2>Le PC va redémarrer sur GPUunion OS</h2>
      <p>Une location commence. Enregistrez votre travail. Le PC reviendra sur Windows à la fin de la location.</p>
      <p>Redémarrage dans <strong class="countdown"></strong>.</p>
      <div class="actions"><button class="secondary" data-answer="cancel">Annuler le redémarrage</button></div>
      <p class="note"></p></div>`;
  document.body.append(dialog);
  dialog.querySelectorAll<HTMLButtonElement>('[data-answer]').forEach((button) => button.addEventListener('click', () => {
    answer(button.dataset.answer as 'accept' | 'postpone' | 'refuse' | 'cancel');
  }));
  const from = asking ? request.askedAt : request.at;
  const total = asking ? request.timeoutSeconds : request.countdownSeconds;
  const update = (): void => {
    const left = secondsLeft(from, total);
    const node = dialog.querySelector<HTMLElement>('.countdown');
    if (node) node.textContent = left == null ? 'quelques minutes' : `${Math.floor(left / 60)} min ${String(left % 60).padStart(2, '0')} s`;
  };
  update();
  countdownTimer = window.setInterval(update, 1000);
  dialog.querySelector<HTMLButtonElement>('button')?.focus();
};

const tick = async (): Promise<void> => {
  try {
    const request = await invoke<BootSwitchRequest | null>('boot_switch_tick');
    currentRequest = request;
    if (request && (request.state === 'asking' || request.state === 'switching')) showDialog(request);
    else {
      const open = document.querySelector<HTMLElement>('#boot-switch-dialog');
      if (open && request?.state === 'refused' && request.key === open.dataset.key) {
        const note = open.querySelector<HTMLElement>('.note');
        if (note) note.textContent = refusalLabel(request.reason);
        window.setTimeout(closeDialog, 8_000);
      } else if (open && !request) closeDialog();
    }
  } catch {
    // Not available on this system (e.g. macOS) or app data folder missing.
  }
};

export const startBootSwitch = async (onSettingsLoaded: () => void): Promise<void> => {
  try {
    settings = await invoke<BootSwitchSettings>('boot_switch_settings_get');
    available = true;
  } catch {
    available = false;
  }
  onSettingsLoaded();
  if (!available) return;
  if (tickTimer !== undefined) window.clearInterval(tickTimer);
  void tick();
  tickTimer = window.setInterval(() => void tick(), TICK_MS);
};
