import './i18n';
import { invoke } from '@tauri-apps/api/core';
import {
  bindCustomCoins, customCoins, customCoinFormIsOpen, editCustomCoin, isPersonalMiner, removeCustomCoin, renderCustomCoins,
  type CustomMiner,
} from './custom-coins';
import {
  renderDashboard, type Account, type Connection, type MiningDay, type Money, type Telemetry,
} from './miner-dashboard';
import { openUrl } from '@tauri-apps/plugin-opener';
import { bindBootSwitchCard, renderBootSwitchCard, startBootSwitch } from './boot-switch-ui';
import { renderExchangePage, startExchangePage } from './exchange-ui';
import { completeIntroduction, readOnboardingState } from './onboarding-state';
import './boot-switch.css';
import './styles.css';
import './pairing.css';

type Lifecycle = 'setup_required' | 'ready' | 'online' | 'emergency_stopped';
type Check = { id: string; label: string; ok: boolean; detail: string; actionLabel?: string | null };
type PairingConfiguration = { configured: boolean; browserUrl?: string | null; storesPassword: boolean; explanation: string };
type AgentStatus = { installed: boolean; linked: boolean; running: boolean; machineId?: string | null; detail: string };
type GpuDevice = { index: number; uuid: string; model: string; driverVersion: string; vramMib: number };
type NativeDiagnostic = { canHost: boolean; reason: string; gpus?: GpuDevice[] };
type GpuProcessClassification = 'SYSTEM_PROTECTED' | 'GPUBNB_PROTECTED' | 'USER_APPLICATION' | 'UNKNOWN';
type GpuProcessEntry = {
  pid: number;
  processName: string;
  executablePath?: string | null;
  usedGpuMemoryMib?: number | null;
  classification: GpuProcessClassification;
  blocksRental: boolean;
  hasVisibleWindow: boolean;
  closable: boolean;
  reason?: string | null;
};
type GpuProcessListResult = {
  hardwareUuid: string;
  gpuReadyForRental: boolean;
  blockingReasonIfAny: string | null;
  processes: GpuProcessEntry[];
};
type GpuProcessCloseResult = { pid: number; result: string; waitedMs: number; stillRunning: boolean };
type MiningRuntimeStatus = {
  runtime: {
    state: string;
    consent: string;
    autoResumeAfterRental: boolean;
    reservationId?: string | null;
    lastError?: string | null;
  };
  process: {
    status: 'stopped' | 'running' | 'exited';
    pid?: number | null;
    profileId?: string | null;
    lastExitCode?: number | null;
  };
};
type MiningRuntimeRead = { status: MiningRuntimeStatus | null; error: string | null };
type MinerInstallationStatus = {
  profileId: string;
  version: string;
  archiveName: string;
  sourceUrl: string;
  installed: boolean;
  verified: boolean;
  verificationError?: string | null;
};
type MinerInstallationRead = { status: MinerInstallationStatus | null; error: string | null };
type MiningThermalSafety = {
  latched: boolean;
  lastTemperatureCelsius?: number | null;
  warningCelsius: number;
  stopCelsius: number;
  rearmCelsius: number;
};
type MiningTelemetry = Telemetry;
type MiningConfiguration = {
  enabled: boolean;
  autoMineWhenIdle: boolean;
  performanceMode: 'eco' | 'balanced' | 'full';
  cryptocurrency: string;
  minerProfileId: string;
  poolMode: 'custom';
  customPoolUrl: string;
  walletAddress: string;
  workerName: string;
  poolCredentialRef: null;
  custom?: CustomMiner | null;
  backupPoolUrl?: string | null;
};
type MiningConfigurationView = {
  configured: boolean;
  configuration?: Omit<MiningConfiguration, 'poolCredentialRef'> & { hasPoolCredential: boolean } | null;
  status?: 'disabled' | 'needs_connection_test' | 'ready' | null;
  revision: number;
  connectionVerifiedAtUnixSeconds?: number | null;
};
type HostStatus = {
  platform: string;
  architecture: string;
  ready: boolean;
  lifecycle: Lifecycle;
  progress: number;
  blockingCount: number;
  summary: string;
  nextActionId?: string | null;
  pairing: PairingConfiguration;
  agent: AgentStatus;
  diagnostic: NativeDiagnostic;
  checks: Check[];
};

type MessageTone = 'info' | 'success' | 'error';
type AppView = 'host' | 'mining' | 'exchange' | 'custom';
type DisplayCurrency = 'USD' | 'EUR' | 'JPY' | 'GBP' | 'CNY';

const OFFICIAL_ORIGINS = new Set(['https://gpubnb.com', 'https://app.gpubnb.com', 'https://gpubnb.netlify.app']);
const MACHINE_ID_PATTERN = /^[A-Za-z0-9_-]{3,128}$/;
const GPU_UUID_PATTERN = /^GPU-[A-Za-z0-9-]{3,124}$/;

const root = document.querySelector<HTMLElement>('#app');
if (!root) throw new Error('missing_app_root');
const app = root;
let activeView: AppView = 'host';
let selectedMiningCoin = 'XMR';
let selectedCustomCoin = '';
const DISPLAY_CURRENCIES: DisplayCurrency[] = ['USD', 'EUR', 'JPY', 'GBP', 'CNY'];
const savedCurrency = window.localStorage.getItem('gpubnb-mining-currency');
let displayCurrency: DisplayCurrency = DISPLAY_CURRENCIES.includes(savedCurrency as DisplayCurrency)
  ? savedCurrency as DisplayCurrency
  : 'USD';
let refreshTimer: number | undefined;

type GpuReleaseUiState = {
  loading: boolean;
  result: GpuProcessListResult | null;
  error: string | null;
  confirmingPid: number | null;
  closingPid: number | null;
  lastCloseMessage: { tone: MessageTone; text: string } | null;
};
let gpuReleaseState: GpuReleaseUiState = {
  loading: false,
  result: null,
  error: null,
  confirmingPid: null,
  closingPid: null,
  lastCloseMessage: null,
};

const escapeHtml = (value: string): string => value.replace(/[&<>"']/g, (char) => ({
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#039;',
})[char] ?? char);

const lifecycleLabel = (lifecycle: Lifecycle): string => ({
  setup_required: 'Configuration',
  ready: 'Prêt',
  online: 'En ligne',
  emergency_stopped: 'Arrêté',
})[lifecycle];

const formatVram = (mib: number): string => `${Math.round((mib / 1024) * 10) / 10} Go`;

const diagnosticDetail = (reason: string): string => ({
  operating_system_not_supported: "Ce système d’exploitation n’est pas pris en charge.",
  architecture_not_supported: "L’architecture du processeur n’est pas prise en charge.",
  nvidia_gpu_not_detected: 'Aucun GPU NVIDIA compatible n’a été détecté.',
  docker_not_installed: 'Docker doit être installé avant la mise en location.',
  docker_daemon_unreachable: 'Docker est installé, mais son service ne répond pas.',
  nvidia_container_runtime_missing: 'Le runtime NVIDIA pour conteneurs est absent.',
  hardware_isolation_unavailable: 'La virtualisation matérielle ou son accès sécurisé est indisponible.',
  native_prerequisites_ready: 'Le matériel et les prérequis techniques sont prêts.',
})[reason] ?? 'Une vérification technique obligatoire a échoué.';

const pairingErrorMessage = (error: unknown): string => {
  const value = String(error);
  if (value.includes('invalid_link_code')) return 'Le code doit contenir exactement 10 caractères hexadécimaux.';
  if (value.includes('agent_not_installed')) return 'Le service GPUunion n’est pas présent dans cette version. Réinstallez le paquet Windows complet.';
  if (value.includes('agent_setup_required')) return 'Préparation locale requise : installez le service GPUunion, puis réessayez.';
  if (value.includes('agent_not_linked')) return 'Cette machine doit d’abord être reliée avec un code GPUunion valide.';
  if (value.includes('agent_link_not_persisted')) return 'La liaison n’a pas été sauvegardée par le service local.';
  if (value.includes('agent_key_already_registered')) return 'Cette clé agent est déjà reliée à un autre compte. Réinitialisez la clé puis recréez un code.';
  if (value.includes('agent_link_failed')) return 'Le code a été refusé, a expiré ou a déjà été utilisé.';
  if (value.includes('storage_protection_unverified')) return 'Docker n’a pas confirmé le stockage isolé et sans montage hôte. La mise en ligne reste bloquée.';
  if (value.includes('network_filter_unverified')) return 'Docker n’a pas confirmé la coupure réseau du conteneur de contrôle. La mise en ligne reste bloquée.';
  if (value.includes('agent_command_failed')) return 'Le service GPUunion n’a pas pu exécuter la commande demandée.';
  return 'La liaison ou la configuration n’a pas abouti. La machine reste hors ligne.';
};

const setMessage = (message: string, tone: MessageTone = 'info', fallbackUrl?: string): void => {
  const node = document.querySelector<HTMLElement>('#action-status');
  if (!node) return;
  node.dataset.tone = tone;
  node.replaceChildren(document.createTextNode(message));

  if (fallbackUrl) {
    const link = document.createElement('a');
    link.className = 'fallback-link';
    link.href = fallbackUrl;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.textContent = 'Ouvrir dans le navigateur';
    node.append(document.createTextNode(' '), link);
  }
};

const officialUrl = (rawUrl: string): URL | null => {
  try {
    const url = new URL(rawUrl);
    if (!OFFICIAL_ORIGINS.has(url.origin) || url.protocol !== 'https:') return null;
    url.username = '';
    url.password = '';
    url.hash = '';
    return url;
  } catch {
    return null;
  }
};

const officialMinerUrl = (installation: MinerInstallationStatus): URL | null => {
  try {
    const url = new URL(installation.sourceUrl);
    const expectedPath = installation.profileId.startsWith('xmrig_')
      ? `/xmrig/xmrig/releases/download/v${installation.version}/${installation.archiveName}`
      : installation.profileId.startsWith('lolminer_')
        ? `/Lolliedieb/lolMiner-releases/releases/download/${installation.version}/${installation.archiveName}`
        : '';
    if (!expectedPath || url.origin !== 'https://github.com' || url.pathname !== expectedPath || url.search || url.hash) return null;
    return url;
  } catch {
    return null;
  }
};

const openOfficialUrl = (url: URL, successMessage: string): void => {
  const href = url.toString();
  void openUrl(href).then(() => {
    setMessage(`${successMessage} Si rien ne s’ouvre, utilisez le lien suivant.`, 'success', href);
  }).catch(() => {
    setMessage("Le navigateur n’a pas pu s’ouvrir automatiquement.", 'error', href);
  });
};

const listingUrl = (baseUrl: string, machineId: string, gpuUuid: string): URL | null => {
  if (!MACHINE_ID_PATTERN.test(machineId) || !GPU_UUID_PATTERN.test(gpuUuid)) return null;
  const url = officialUrl(baseUrl);
  if (!url) return null;
  url.pathname = '/publish.html';
  url.search = '';
  url.searchParams.set('machineId', machineId);
  url.searchParams.set('gpuUuid', gpuUuid);
  url.searchParams.set('source', 'host-desktop');
  return url;
};

const renderChecks = (checks: Check[]): string => checks.map((check) => `
  <li class="check ${check.ok ? 'ok' : 'blocked'}">
    <span class="check-icon" aria-hidden="true">${check.ok ? '✓' : '!'}</span>
    <div class="check-copy"><strong>${escapeHtml(check.label)}</strong><small>${escapeHtml(check.detail)}</small></div>
    ${!check.ok && check.actionLabel ? `<button class="secondary" data-action="${escapeHtml(check.id)}">${escapeHtml(check.actionLabel)}</button>` : ''}
  </li>`).join('');

const renderPairing = (status: HostStatus): string => {
  if (status.agent.linked && status.agent.machineId) return `<section class="explanation pairing-guide">
    <p class="eyebrow">Machine associée</p><h2>Ce Host est relié à votre compte</h2><p>${escapeHtml(status.agent.detail)}</p>
    <div class="machine-identity"><span>Identifiant machine</span><code>${escapeHtml(status.agent.machineId)}</code></div></section>`;

  return `<section class="explanation pairing-guide"><p class="eyebrow">Connexion sécurisée</p><h2>Reliez cet ordinateur à votre compte</h2>
    <p>${status.pairing.configured ? 'Connectez-vous sur GPUunion, générez un code temporaire puis saisissez-le ci-dessous.' : 'Le service officiel de liaison n’est pas configuré dans cette version.'}</p>
    ${status.pairing.configured ? `<form id="pairing-form" class="pairing-form" novalidate><label for="pairing-code">Code de liaison</label><div class="pairing-controls">
      <input id="pairing-code" autocomplete="one-time-code" inputmode="text" maxlength="10" pattern="[A-Fa-f0-9]{10}" placeholder="A1B2C3D4E5" required>
      <button id="pairing-submit" class="primary large" type="submit">Relier cette machine</button></div><small>Le mot de passe du compte n’est jamais transmis à l’application.</small></form>` : ''}
    <p>${escapeHtml(status.pairing.explanation)}</p></section>`;
};

const renderGpuInventory = (status: HostStatus): string => {
  const gpus = status.diagnostic.gpus ?? [];
  if (gpus.length === 0) return `<section class="gpu-inventory"><p class="eyebrow">Matériel détecté</p><h2>Aucun GPU publié</h2><p>${escapeHtml(diagnosticDetail(status.diagnostic.reason))}</p></section>`;

  const canCreateListing = Boolean(
    status.agent.linked
    && status.agent.machineId
    && MACHINE_ID_PATTERN.test(status.agent.machineId)
    && status.pairing.browserUrl
    && officialUrl(status.pairing.browserUrl),
  );

  return `<section class="gpu-inventory"><div class="inventory-heading"><div><p class="eyebrow">Matériel détecté automatiquement</p><h2>${gpus.length} GPU ${gpus.length > 1 ? 'détectés' : 'détecté'}</h2></div><span class="badge">Données techniques vérifiées</span></div>
    <div class="gpu-grid">${gpus.map((gpu) => {
      const valid = Number.isInteger(gpu.index) && gpu.index >= 0 && GPU_UUID_PATTERN.test(gpu.uuid) && gpu.vramMib > 0;
      return `<article class="gpu-card"><div><span class="gpu-index">GPU ${valid ? gpu.index : '?'}</span><h3>${escapeHtml(gpu.model)}</h3></div>
        <dl><div><dt>Mémoire</dt><dd>${valid ? formatVram(gpu.vramMib) : 'Invalide'}</dd></div><div><dt>Pilote</dt><dd>${escapeHtml(gpu.driverVersion)}</dd></div></dl>
        <code title="${escapeHtml(gpu.uuid)}">${escapeHtml(gpu.uuid)}</code>
        <button class="primary create-listing" data-gpu-uuid="${escapeHtml(gpu.uuid)}" ${canCreateListing && valid ? '' : 'disabled'}>Nouvelle annonce</button>
      </article>`;
    }).join('')}</div></section>`;
};

const gpuClassificationLabel = (classification: GpuProcessClassification): string => ({
  SYSTEM_PROTECTED: 'Protégé · système Windows',
  GPUBNB_PROTECTED: 'Protégé · GPUunion',
  USER_APPLICATION: 'Application utilisateur',
  UNKNOWN: 'Inconnu · protégé par prudence',
})[classification];

const gpuCloseResultMessage = (result: GpuProcessCloseResult): string => ({
  closed_gracefully: `Le processus (PID ${result.pid}) s’est fermé proprement en ${result.waitedMs} ms.`,
  did_not_close_in_time: `Le processus (PID ${result.pid}) n’a pas répondu à la demande de fermeture et continue de tourner. Aucune fermeture forcée n’a été effectuée.`,
  refused_protected: `Ce processus (PID ${result.pid}) est protégé et ne peut pas être fermé depuis cet écran.`,
  refused_pid_mismatch: `Ce processus (PID ${result.pid}) n’existe plus — la liste a changé entre-temps.`,
  refused_no_graceful_method: `Ce processus (PID ${result.pid}) n’a pas de fenêtre visible : aucune fermeture propre n’est possible depuis cet écran.`,
}[result.result] ?? `Résultat : ${result.result}`);

const gpuReleaseErrorMessage = (error: unknown): string => {
  const value = String(error);
  if (value.includes('rental_gpu_nvidia_smi_unavailable')) return 'nvidia-smi est introuvable : impossible de lister les processus GPU.';
  if (value.includes('rental_gpu_compute_process_query_failed')) return 'La requête GPU a échoué. Réessayez.';
  if (value.includes('invalid_pid')) return 'Identifiant de processus invalide.';
  if (value.includes('no_gpu_detected')) return 'Aucun GPU n’a été détecté sur cette machine.';
  if (value.includes('agent_not_installed') || value.includes('agent_not_linked')) return 'Le service GPUunion doit être installé et relié avant de vérifier le GPU.';
  return `La vérification du GPU a échoué : ${value}`;
};

const renderGpuRelease = (status: HostStatus): string => {
  if ((status.diagnostic.gpus ?? []).length === 0) return '';
  const state = gpuReleaseState;
  const header = `<div class="gpu-release-heading"><div><p class="eyebrow">Avant la mise en location</p><h2>Détecter et libérer le GPU</h2></div>
    <button id="gpu-release-detect" class="secondary" type="button" ${state.loading ? 'disabled' : ''}>${state.loading ? 'Détection…' : state.result ? 'Redétecter' : 'Détecter les processus GPU'}</button></div>`;

  if (state.loading && !state.result) {
    return `<section class="gpu-release">${header}<p>Interrogation du GPU en cours…</p></section>`;
  }
  if (state.error) {
    return `<section class="gpu-release">${header}<p class="runtime-error">${escapeHtml(state.error)}</p></section>`;
  }
  if (!state.result) {
    return `<section class="gpu-release">${header}<p>Vérifiez quels programmes utilisent actuellement le GPU avant de mettre cette machine en location. Rien n’est fermé automatiquement.</p></section>`;
  }

  const { result } = state;
  const blockers = result.processes.filter((process) => process.blocksRental);
  const statusBanner = result.gpuReadyForRental
    ? '<div class="gpu-release-status ok">✓ GPU prêt pour la location — aucun processus bloquant.</div>'
    : `<div class="gpu-release-status blocked">⚠ GPU occupé — ${blockers.length} processus bloque${blockers.length > 1 ? 'nt' : ''} la location.</div>`;
  const closeMessage = state.lastCloseMessage
    ? `<p class="gpu-release-message" data-tone="${state.lastCloseMessage.tone}">${escapeHtml(state.lastCloseMessage.text)}</p>`
    : '';

  const rows = result.processes.map((process) => {
    const isConfirming = state.confirmingPid === process.pid;
    const isClosing = state.closingPid === process.pid;
    let action: string;
    if (process.closable) {
      action = isConfirming
        ? `<div class="gpu-process-confirm"><span>Fermer ${escapeHtml(process.processName)} (PID ${process.pid}) comme si vous cliquiez sur sa croix de fermeture ?</span>
            <div class="gpu-process-confirm-actions"><button class="danger-button gpu-process-confirm-yes" type="button" data-pid="${process.pid}" ${isClosing ? 'disabled' : ''}>${isClosing ? 'Fermeture…' : 'Confirmer la fermeture'}</button>
            <button class="secondary gpu-process-confirm-no" type="button" data-pid="${process.pid}" ${isClosing ? 'disabled' : ''}>Annuler</button></div></div>`
        : `<button class="secondary gpu-process-close" type="button" data-pid="${process.pid}">Fermer proprement…</button>`;
    } else {
      action = `<span class="gpu-process-locked" title="${escapeHtml(process.reason ?? '')}">🔒 Non modifiable</span>`;
    }
    return `<li class="gpu-process ${process.classification.toLowerCase().replace(/_/g, '-')}">
      <div class="gpu-process-info"><strong>${escapeHtml(process.processName)}</strong><small>PID ${process.pid}${typeof process.usedGpuMemoryMib === 'number' ? ` · ${process.usedGpuMemoryMib} Mio VRAM` : ''}</small></div>
      <span class="gpu-process-badge">${escapeHtml(gpuClassificationLabel(process.classification))}</span>
      <div class="gpu-process-action">${action}</div>
    </li>`;
  }).join('');

  return `<section class="gpu-release">${header}${statusBanner}${closeMessage}<ul class="gpu-process-list">${rows || '<li class="gpu-process-empty">Aucun processus actif sur le GPU.</li>'}</ul></section>`;
};

const miningStateLabel = (state: string): string => ({
  idle: 'Inactif',
  mining_starting: 'Démarrage',
  mining: 'Minage actif',
  preempting_mining: 'Arrêt prioritaire',
  verifying_rental_readiness: 'Préparation de location',
  rental_ready: 'Location prête',
  rental_active: 'Location active',
  cleaning_rental: 'Nettoyage',
  quarantined: 'Quarantaine',
  emergency_stopped: 'Arrêt d’urgence',
})[state] ?? 'État inconnu';

type MiningCatalogEntry = {
  symbol: string;
  name: string;
  profileId?: string;
  hardwareValidated?: boolean;
  /** Added by the owner, on this machine only. */
  custom?: CustomMiner;
  suggestedPool?: string;
  /** Share kept by the miner's author, in percent. GPUunion takes nothing. */
  minerFee?: number;
  /** Network dominated by dedicated machines. */
  asic?: boolean;
  /** What the algorithm must hold in the memory of the card (31 December 2026; it grows). */
  needsGigabytes?: number;
};

const MINING_CATALOG: MiningCatalogEntry[] = [
  { symbol: 'XMR', name: 'Monero', profileId: 'xmrig_randomx', hardwareValidated: true, minerFee: 1 },
  { symbol: 'ALPH', name: 'Alephium', profileId: 'lolminer_blake3', hardwareValidated: true, minerFee: 0.75, asic: true },
  { symbol: 'ETC', name: 'Ethereum Classic', profileId: 'lolminer_etchash', minerFee: 0.7, asic: true, needsGigabytes: 4.5 },
  { symbol: 'CFX', name: 'Conflux', profileId: 'lolminer_octopus', minerFee: 2, needsGigabytes: 16.2 },
  { symbol: 'NEXA', name: 'Nexa', profileId: 'lolminer_nexa', minerFee: 2, asic: true },
  { symbol: 'RXD', name: 'Radiant', profileId: 'lolminer_radiant', minerFee: 0.75, asic: true },
  { symbol: 'XTM', name: 'Tari', profileId: 'lolminer_sha3x', minerFee: 1, asic: true },
];

// The owner's own coins live on their own page, never among the coins GPUunion offers.
const shownCoins = (): MiningCatalogEntry[] => (activeView === 'custom' ? customCoins() : MINING_CATALOG);
const shownCoin = (): MiningCatalogEntry | undefined => (activeView === 'custom'
  ? customCoins().find((entry) => entry.symbol === selectedCustomCoin) ?? customCoins()[0]
  : MINING_CATALOG.find((entry) => entry.symbol === selectedMiningCoin));

// Pool, address and computer name typed by the owner for each coin, kept on this computer.
type OwnSettings = { pool: string; wallet: string; worker: string; backup?: string };
const OWN_SETTINGS_KEY = 'gpubnb-mining-own-settings';
const allOwnSettings = (): Record<string, OwnSettings | undefined> => {
  try {
    const saved: unknown = JSON.parse(window.localStorage.getItem(OWN_SETTINGS_KEY) ?? '{}');
    return saved && typeof saved === 'object' ? saved as Record<string, OwnSettings | undefined> : {};
  } catch {
    return {};
  }
};
const ownSettingsKey = (coin: MiningCatalogEntry): string => (coin.custom ? `custom:${coin.symbol}` : coin.symbol);
const rememberOwnSettings = (coin: MiningCatalogEntry, settings: OwnSettings): void => window.localStorage
  .setItem(OWN_SETTINGS_KEY, JSON.stringify({ ...allOwnSettings(), [ownSettingsKey(coin)]: settings }));
/** The owner wrote the address inside the command: there is nothing more to ask. */
const walletIsInCommand = (coin: MiningCatalogEntry): boolean => isPersonalMiner(coin.profileId) && !coin.custom?.options.includes('{wallet}');
const minerLabel = (coin: MiningCatalogEntry): string => {
  if (isPersonalMiner(coin.profileId)) return coin.custom?.program ?? '';
  return coin.profileId?.startsWith('xmrig_') ? 'XMRig' : 'lolMiner';
};
const sameCustomMiner = (left?: CustomMiner | null, right?: CustomMiner | null): boolean => (
  (left?.algorithm ?? '') === (right?.algorithm ?? '')
  && (left?.personalization ?? '') === (right?.personalization ?? '')
  && (left?.program ?? '') === (right?.program ?? '')
  && (left?.programSha256 ?? '') === (right?.programSha256 ?? '')
  && (left?.options ?? '') === (right?.options ?? '')
);

const miningNotice = (entry: MiningCatalogEntry): string => {
  if (isPersonalMiner(entry.profileId)) return '<p class="mining-notice"><span>Commission GPUunion : 0 %.</span> <strong>Votre propre mineur : GPUunion ne l’a pas vérifié.</strong></p>';
  if (typeof entry.minerFee !== 'number') return '';
  const french = (value: number): string => String(value).replace('.', ',');
  return `<p class="mining-notice"><span>Commission GPUunion : 0 %.</span> <span>Frais de l’auteur du mineur : ${french(entry.minerFee)} %, pris par le mineur lui-même.</span>${entry.needsGigabytes ? ` <strong>Demande plus de ${french(entry.needsGigabytes)} Go de mémoire : sur une carte plus petite, très lent ou aucun résultat.</strong>` : ''}${entry.asic ? ' <span>Réseau dominé par des machines spécialisées : une carte graphique y gagne très peu, parfois moins que l’électricité.</span>' : ''}</p>`;
};

const renderMiningCatalog = (): string => {
  const selected = shownCoin()?.symbol;
  const custom = activeView === 'custom';
  return `<section class="mining-catalog">
  <div class="catalog-heading"><div><p class="eyebrow">${custom ? 'Seulement sur cet ordinateur' : 'Catalogue multi-crypto'}</p><h2>${custom ? 'Vos cryptomonnaies' : 'Choisissez votre cryptomonnaie'}</h2></div>
    <label class="currency-selector">Devise<select id="mining-currency" aria-label="Devise d’affichage">${DISPLAY_CURRENCIES.map((currency) => `<option value="${currency}" ${currency === displayCurrency ? 'selected' : ''}>${currency}</option>`).join('')}</select></label></div>
  ${custom ? renderCustomCoins() : ''}
  <div class="catalog-grid">${shownCoins().map((entry) => `<article class="catalog-card ${selected === entry.symbol ? 'selected' : ''}">
    <div class="catalog-card-heading"><div><span class="coin-symbol">${escapeHtml(entry.symbol)}</span><h3>${escapeHtml(entry.name)}</h3></div>${entry.hardwareValidated ? '<span class="catalog-validation">✓ Test réel validé</span>' : ''}</div>
    ${miningNotice(entry)}
    <button class="${selected === entry.symbol ? 'primary' : 'secondary'} catalog-select" data-coin="${escapeHtml(entry.symbol)}">${selected === entry.symbol ? 'Sélectionnée' : 'Sélectionner'}</button>
    ${entry.custom ? `<button class="secondary custom-coin-edit" data-coin="${escapeHtml(entry.symbol)}">Modifier</button><button class="secondary custom-coin-remove" data-coin="${escapeHtml(entry.symbol)}">Retirer</button>` : ''}
  </article>`).join('')}</div>
</section>`;
};

const formatDuration = (seconds?: number | null): string => {
  if (typeof seconds !== 'number') return '—';
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remaining = seconds % 60;
  return `${hours} h ${minutes} min ${remaining} s`;
};

const formatMetric = (value: number | null | undefined, unit: string): string => (
  typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(value < 10 ? 1 : 0)} ${unit}` : '—'
);

let minerOutput = '';
// The owner's miner has its own way of writing its speed: show its words, never guess a number.
const renderMinerOutput = (output: string): string => `<section class="mining-performance">
  <div class="performance-heading"><div><p class="eyebrow">Votre mineur</p><h2>Ce qu’il écrit</h2></div></div>
  <pre class="powershell miner-output" translate="no">${escapeHtml(output || 'Rien pour le moment. Démarrez le minage.')}</pre></section>`;

const thermalAdvice = (limit: number): string => (limit > 90
  ? 'Très chaud : beaucoup de cartes ralentissent toutes seules et s’usent plus vite. C’est votre choix.'
  : limit > 85 ? 'Chaud : la carte peut s’user plus vite.' : 'Température prudente.');

// What the owner typed: a price for each coin, the price of electricity, the power of the PC.
const MONEY_KEY = 'gpubnb-miner-money';
const savedMoney = (): Record<string, number | undefined> => {
  try {
    const saved: unknown = JSON.parse(window.localStorage.getItem(MONEY_KEY) ?? '{}');
    return saved && typeof saved === 'object' ? saved as Record<string, number | undefined> : {};
  } catch {
    return {};
  }
};
const moneyKeys = (coin: MiningCatalogEntry): Record<keyof Money, string> => ({
  price: `price:${ownSettingsKey(coin)}:${displayCurrency}`, kwh: `kwh:${displayCurrency}`, watts: `watts:${coin.profileId ?? ''}`,
});
const moneyOf = (coin: MiningCatalogEntry): Money => {
  const saved = savedMoney();
  const keys = moneyKeys(coin);
  return { price: saved[keys.price] ?? null, kwh: saved[keys.kwh] ?? null, watts: saved[keys.watts] ?? null };
};

// The pool is asked once a minute, never while the page waits for it.
let poolReading: { key: string; at: number; account: Account | null; failed: boolean; connection: Connection | null; history: MiningDay[] } | null = null;
let poolAsked = false;
const readPool = (key: string): void => {
  if (poolAsked || (poolReading?.key === key && Date.now() - poolReading.at < 60_000)) return;
  poolAsked = true;
  void Promise.all([
    invoke<Account>('mining_account_status').catch(() => null),
    invoke<Connection>('mining_connection_status').catch(() => null),
    invoke<MiningDay[]>('mining_history_days').catch(() => []),
  ]).then(([account, connection, history]) => {
    poolReading = { key, at: Date.now(), account, failed: account === null, connection, history };
  }).finally(() => {
    poolAsked = false;
    if ((activeView === 'mining' || activeView === 'custom') && !customCoinFormIsOpen()) redrawWhenIdle();
  });
};

type MiningWaiting = 'rental' | 'heat' | 'pool' | 'restart';
const WAITING_TEXT: Record<MiningWaiting, string> = {
  rental: 'Une location utilise la carte. Le minage reprendra tout seul quand elle sera finie.',
  heat: 'La carte refroidit. Le minage reprendra tout seul.',
  pool: 'Le pool ne répond pas. Nouvel essai toutes les minutes.',
  restart: 'Le mineur s’est arrêté tout seul. Il redémarre dans quelques secondes.',
};

const releaseButton = '<button class="secondary release-emergency" type="button">Enlever l’arrêt d’urgence</button>';
const bindRelease = (): void => {
  for (const button of document.querySelectorAll<HTMLButtonElement>('.release-emergency')) button.addEventListener('click', () => {
    setMessage('Vérification que tout est bien arrêté…');
    lastHostStatus = null;
    void invoke('release_emergency_stop')
      .then(() => refresh())
      .then(() => setMessage('Arrêt d’urgence enlevé. Rien ne redémarre seul : cliquez sur « Démarrer le minage » quand vous voulez.', 'success'))
      .catch((error: unknown) => setMessage(miningErrorMessage(error), 'error'));
  });
};

const renderMiningRuntime = (
  coin: MiningCatalogEntry,
  read: MiningRuntimeRead,
  installationRead: MinerInstallationRead,
  configuration: MiningConfigurationView | null,
  telemetry: MiningTelemetry | null,
  thermalSafety: MiningThermalSafety | null,
  waiting: MiningWaiting | null,
  stopped: boolean,
): string => {
  const installation = installationRead.status;
  const minerName = minerLabel(coin);
  const installReady = Boolean(installation?.verified);
  const installPanel = isPersonalMiner(coin.profileId) ? `<div class="miner-installation required"><div><strong>${escapeHtml(minerName)}</strong><small>Votre propre mineur. GPUunion vérifie seulement que le fichier n’a pas changé depuis votre choix.</small></div></div>` : installation ? `<div class="miner-installation ${installReady ? 'verified' : 'required'}">
    <div><strong>${escapeHtml(minerName)} ${escapeHtml(installation.version)}</strong><small>${installReady ? 'Exécutable installé et empreinte vérifiée.' : installation.installed ? 'Installation présente mais non valide.' : 'Téléchargez l’archive officielle avant l’installation.'}</small></div>
    <div class="miner-install-actions">${installReady ? '<span class="verification-badge">✓ Vérifié</span>' : `<button id="download-miner" class="secondary">Télécharger</button><label class="consent-check"><input id="miner-consent" type="checkbox"> J’autorise l’installation de ${escapeHtml(minerName)}</label><button id="install-miner" class="primary" disabled>Installer depuis Téléchargements</button>`}</div>
    ${installation.verificationError && installation.installed ? `<code>${escapeHtml(installation.verificationError)}</code>` : ''}</div>`
    : `<div class="miner-installation required"><strong>Installation indisponible</strong><code>${escapeHtml(installationRead.error ?? 'miner_installation_status_unavailable')}</code></div>`;

  if (!read.status) return `<section class="mining-runtime unavailable"><div><p class="eyebrow">Minage personnel</p><h2>Runtime indisponible</h2></div>
    <p>Le lancement reste bloqué tant que le runtime natif n’est pas disponible.</p><code>${escapeHtml(read.error ?? 'miner_runtime_unavailable')}</code>${installPanel}</section>`;

  const { runtime, process } = read.status;
  const running = process.status === 'running' && typeof process.pid === 'number';
  const processLabel = running ? 'Processus confirmé' : process.status === 'exited' ? 'Processus terminé' : 'Aucun processus actif';
  const saved = configuration?.configuration;
  const configurationMatches = saved?.cryptocurrency === coin.symbol
    && saved?.minerProfileId === coin.profileId
    && sameCustomMiner(saved?.custom, coin.custom);
  const configurationReady = configurationMatches && configuration?.status === 'ready';
  const own = allOwnSettings()[ownSettingsKey(coin)];
  const gpuMining = coin.profileId?.startsWith('lolminer_') === true;
  const performanceMode = configurationMatches ? saved?.performanceMode ?? 'balanced' : 'balanced';
  const thermalLatched = thermalSafety?.latched === true;
  const thermalStop = Math.round(thermalSafety?.stopCelsius ?? 85);
  const usesCard = gpuMining || isPersonalMiner(coin.profileId);
  const thermalSettingsPanel = usesCard ? `<section id="mining-thermal" class="mining-configuration">
    <div class="configuration-heading"><div><strong>Température de sécurité</strong><small>Vous choisissez la chaleur maximale de votre carte, de 75 à 95 °C.</small></div><span class="verification-badge ${thermalStop > 85 ? 'pending' : ''}">${thermalStop} °C</span></div>
    <label for="mining-thermal-limit">Le minage s’arrête à <output id="mining-thermal-value">${thermalStop} °C</output></label>
    <input id="mining-thermal-limit" type="range" min="75" max="95" step="1" value="${thermalStop}">
    <p id="mining-thermal-advice" class="mining-notice">${thermalAdvice(thermalStop)}</p>
    <div class="configuration-actions"><button id="save-mining-thermal" class="secondary" type="button">Enregistrer la température</button></div></section>` : '';
  const thermalPanel = thermalLatched ? `<div class="thermal-alert thermal-latched"><strong>Protection thermique déclenchée</strong><span>Le mineur a été arrêté automatiquement à ${formatMetric(thermalSafety?.lastTemperatureCelsius, '°C')}. Attendez que la carte descende à ${thermalSafety?.rearmCelsius ?? 75} °C maximum.</span><button id="acknowledge-thermal-safety" class="secondary" type="button">Vérifier et réarmer</button></div>` : '';
  const readingKey = JSON.stringify([saved?.cryptocurrency, saved?.customPoolUrl, saved?.backupPoolUrl, saved?.walletAddress]);
  if (configurationMatches) readPool(readingKey);
  const reading = poolReading?.key === readingKey ? poolReading : null;
  const dashboard = configurationMatches && saved ? renderDashboard({
    symbol: coin.symbol, coinName: coin.name, minerName, worker: saved.workerName, wallet: saved.walletAddress, running,
    currency: displayCurrency, heatLimit: thermalStop, minerFeePercent: coin.minerFee ?? 0, hasBackup: Boolean(saved.backupPoolUrl),
    personal: isPersonalMiner(coin.profileId), telemetry, account: reading?.account ?? null, accountError: reading?.failed === true,
    connection: reading?.connection ?? null, history: reading?.history ?? [], money: moneyOf(coin), nowSeconds: Math.floor(Date.now() / 1000),
  }) : '';
  const configurationPanel = installReady ? `<form id="mining-configuration" class="mining-configuration" novalidate>
    <div class="configuration-heading"><div><strong>Pool ${escapeHtml(coin.symbol)} personnel</strong><small>${configurationReady ? 'Connexion vérifiée. Le démarrage est autorisé.' : 'Enregistrez puis testez la connexion avant le démarrage.'}</small></div><span class="verification-badge ${configurationReady ? '' : 'pending'}">${configurationReady ? '✓ Prêt' : 'Test requis'}</span></div>
    ${gpuMining ? `<fieldset class="performance-modes"><legend>Puissance de minage</legend>
      <label><input type="radio" name="performance-mode" value="eco" ${performanceMode === 'eco' ? 'checked' : ''}><strong>Éco</strong><span>33 %</span></label>
      <label><input type="radio" name="performance-mode" value="balanced" ${performanceMode === 'balanced' ? 'checked' : ''}><strong>Équilibré</strong><span>66 %</span></label>
      <label><input type="radio" name="performance-mode" value="full" ${performanceMode === 'full' ? 'checked' : ''}><strong>Pleine puissance</strong><span>100 %</span></label>
      <small>Le mineur fait une pause un peu avant votre limite de ${thermalStop} °C, puis repart seul quand la carte a refroidi. Plus le mode est fort, plus il s’en approche.</small></fieldset>` : isPersonalMiner(coin.profileId) ? `<p class="cpu-mining-note">Les modes de puissance GPUunion ne s’appliquent pas à votre propre mineur. La protection thermique l’arrête à ${thermalStop} °C sur une carte NVIDIA.</p>` : '<p class="cpu-mining-note">Cette crypto utilise le processeur sur cette machine ; les modes de puissance GPU ne s’appliquent pas.</p>'}
    <div class="configuration-fields"><label>Adresse de votre pool<input id="mining-pool" value="${escapeHtml(configurationMatches ? saved?.customPoolUrl ?? '' : own?.pool ?? coin.suggestedPool ?? '')}" placeholder="stratum+tls://pool.example.com:443" required></label>
    ${walletIsInCommand(coin) ? '' : `<label>Adresse du portefeuille ${escapeHtml(coin.symbol)}<input id="mining-wallet" value="${escapeHtml(configurationMatches ? saved?.walletAddress ?? '' : own?.wallet ?? '')}" maxlength="192" required></label>`}
    ${isPersonalMiner(coin.profileId) ? '' : `<label>Pool de secours (facultatif)<input id="mining-backup" value="${escapeHtml(configurationMatches ? saved?.backupPoolUrl ?? '' : own?.backup ?? '')}" placeholder="stratum+tcp://autre-pool.example.com:3333"></label>`}
    <label>Nom de ce PC<input id="mining-worker" value="${escapeHtml(configurationMatches ? saved?.workerName ?? 'gpubnb-host' : own?.worker ?? 'gpubnb-host')}" maxlength="96" required></label></div>
    <div class="configuration-actions"><button id="save-mining" class="secondary" type="submit">Enregistrer</button><button id="test-mining" class="secondary" type="button" ${configurationMatches && configuration?.configured ? '' : 'disabled'}>Tester la connexion</button></div></form>` : '';
  return `<section class="mining-runtime ${running ? 'running' : ''}"><div class="runtime-heading"><div><p class="eyebrow">Minage personnel</p><h2>${escapeHtml(miningStateLabel(runtime.state))}</h2></div>
    <span class="status-pill ${running ? 'online' : ''}">${escapeHtml(processLabel)}</span></div>
    <dl class="runtime-details"><div><dt>Profil</dt><dd>${escapeHtml(process.profileId ?? 'Aucun')}</dd></div><div><dt>PID</dt><dd>${process.pid ?? '—'}</dd></div>
    <div><dt>Consentement</dt><dd>${escapeHtml(runtime.consent)}</dd></div><div><dt>Dernière sortie</dt><dd>${process.lastExitCode ?? '—'}</dd></div></dl>
    ${runtime.lastError ? `<p class="runtime-error">${escapeHtml(runtime.lastError)}</p>` : ''}${waiting ? `<div class="thermal-alert" role="status"><strong>Minage en pause</strong><span>${WAITING_TEXT[waiting]}</span></div>` : ''}${thermalSettingsPanel}${thermalPanel}${dashboard}${isPersonalMiner(coin.profileId) ? renderMinerOutput(minerOutput) : ''}${installPanel}${configurationPanel}
    <div class="mining-controls"><button id="start-mining" class="primary" ${installReady && configurationReady && !running && !thermalLatched && !stopped ? '' : 'disabled'}>Démarrer le minage</button><button id="stop-mining" class="secondary" ${running || waiting ? '' : 'disabled'}>Arrêter le minage</button><button id="emergency-mining" class="danger-button" ${stopped ? 'disabled' : ''}>Arrêt d’urgence</button>${stopped ? releaseButton : ''}</div></section>`;
};

const miningErrorMessage = (error: unknown): string => {
  const value = String(error);
  if (value.includes('emergency_stop_requires_review')) return 'L’arrêt d’urgence est actif. Cliquez d’abord sur « Enlever l’arrêt d’urgence ».';
  if (value.includes('emergency_stop_not_releasable')) return 'L’arrêt d’urgence n’a pas pu confirmer que tout est arrêté. Fermez puis rouvrez GPUunion Host.';
  if (value.includes('miner_installation_consent_required')) return 'Confirmez explicitement l’installation du mineur.';
  if (value.includes('miner_archive_unavailable')) return 'L’archive attendue est absente du dossier Téléchargements.';
  if (value.includes('miner_archive_hash_mismatch')) return 'L’archive téléchargée ne correspond pas à la version officielle approuvée.';
  if (value.includes('miner_archive_binary_hash_mismatch')) return 'L’exécutable contenu dans l’archive a une empreinte invalide.';
  if (value.includes('mining_pool_connection_test_required')) return 'Testez la connexion au pool avant de démarrer.';
  if (value.includes('mining_configuration_missing')) return 'Enregistrez la configuration de minage.';
  if (value.includes('miner_binary_missing')) return 'Installez d’abord le mineur approuvé.';
  if (value.includes('thermal_safety_review_required')) return 'Le redémarrage reste bloqué après un arrêt thermique. Laissez refroidir la carte puis cliquez sur « Vérifier et réarmer ».';
  if (value.includes('miner_temperature_still_too_high')) return 'La carte est encore trop chaude. Attendez qu’elle descende à 75 °C maximum.';
  if (value.includes('gpu_temperature_sensor_unavailable') || value.includes('gpu_temperature_sensor_invalid')) return 'Le capteur NVIDIA ne peut pas être vérifié. Le réarmement reste bloqué par sécurité.';
  if (value.includes('gpu_power_limit_unavailable') || value.includes('gpu_power_limit_invalid')) return 'La limite de puissance NVIDIA n’est pas disponible sur cette carte. Le mineur reste arrêté.';
  if (value.includes('mining_wallet_bad_checksum')) return 'Cette adresse contient une faute. Copiez-la de nouveau depuis votre portefeuille.';
  if (value.includes('mining_wallet_wrong_format')) return 'Cette adresse n’est pas une adresse de cette crypto. Vérifiez votre portefeuille.';
  if (value.includes('rental_has_priority')) return 'Une location utilise la carte. Le minage ne peut pas démarrer maintenant.';
  if (value.includes('mining_backup_pool_unreachable')) return 'Votre premier pool marche. Le pool de secours ne répond pas : vérifiez son adresse.';
  if (value.includes('mining_pool_certificate_refused')) return 'Le certificat de sécurité de ce pool n’est pas reconnu par Windows. Utilisez une autre adresse de ce pool, ou un autre pool.';
  if (value.includes('mining_pool_tls_probe_unavailable')) return 'Ce pool ne répond pas en mode sécurisé sur ce port. Vérifiez le port, ou utilisez stratum+tcp://.';
  if (value.includes('mining_thermal')) return 'La température n’a pas pu être enregistrée. Choisissez entre 75 et 95 °C.';
  if (value.includes('mining_pool_scheme_not_allowed')) return 'L’adresse du pool doit commencer par stratum+tcp://, stratum+ssl:// ou stratum+tls://.';
  if (value.includes('custom_options')) return 'La commande n’est pas comprise. Pour plusieurs commandes, utilisez un script .ps1 dans le dossier.';
  if (value.includes('custom_program_changed')) return 'Votre mineur a changé depuis que vous l’avez choisi. Retirez cette crypto puis ajoutez-la de nouveau.';
  if (value.includes('custom_program_missing')) return 'Votre mineur n’est plus dans le dossier « personnel ».';
  return `Opération refusée : ${value}`;
};

const bindMining = (
  coin: MiningCatalogEntry,
  runtime: MiningRuntimeRead,
  installationRead: MinerInstallationRead,
  configuration: MiningConfigurationView | null,
): void => {
  const installation = installationRead.status;
  const minerName = minerLabel(coin);
  const consent = document.querySelector<HTMLInputElement>('#miner-consent');
  const install = document.querySelector<HTMLButtonElement>('#install-miner');
  consent?.addEventListener('change', () => { if (install) install.disabled = !consent.checked; });
  document.querySelector<HTMLButtonElement>('#download-miner')?.addEventListener('click', () => {
    if (!installation) return;
    const target = officialMinerUrl(installation);
    if (!target) {
      setMessage('La source du mineur a été refusée car son adresse ne correspond pas au manifeste.', 'error');
      return;
    }
    openOfficialUrl(target, `Téléchargez ${installation.archiveName} sans le renommer.`);
  });
  install?.addEventListener('click', () => {
    if (!consent?.checked) return;
    install.disabled = true;
    setMessage(`Vérification et installation transactionnelle de ${minerName}…`);
    void invoke('install_approved_miner', { profileId: coin.profileId, consentConfirmed: true })
      .then(() => { setMessage(`${minerName} est installé et vérifié.`, 'success'); window.setTimeout(() => void refresh(), 500); })
      .catch((error: unknown) => setMessage(miningErrorMessage(error), 'error'))
      .finally(() => { install.disabled = false; });
  });

  document.querySelector<HTMLFormElement>('#mining-configuration')?.addEventListener('submit', (event) => {
    event.preventDefault();
    const pool = document.querySelector<HTMLInputElement>('#mining-pool')?.value.trim() ?? '';
    // The native side always expects an address; here it is already inside the command.
    const wallet = walletIsInCommand(coin) ? 'dans-la-commande' : document.querySelector<HTMLInputElement>('#mining-wallet')?.value.trim() ?? '';
    const worker = document.querySelector<HTMLInputElement>('#mining-worker')?.value.trim() ?? '';
    const backup = document.querySelector<HTMLInputElement>('#mining-backup')?.value.trim() ?? '';
    const selectedMode = document.querySelector<HTMLInputElement>('input[name="performance-mode"]:checked')?.value;
    const performanceMode = selectedMode === 'eco' || selectedMode === 'full' ? selectedMode : 'balanced';
    const candidate: MiningConfiguration = { enabled: true, autoMineWhenIdle: true, performanceMode: coin.profileId?.startsWith('lolminer_') ? performanceMode : 'full', cryptocurrency: coin.symbol, minerProfileId: coin.profileId ?? '', poolMode: 'custom', customPoolUrl: pool, walletAddress: wallet, workerName: worker, poolCredentialRef: null, custom: coin.custom ?? null, backupPoolUrl: backup || null };
    setMessage('Enregistrement sécurisé de la configuration…');
    void invoke('mining_configuration_save', { expectedRevision: configuration?.revision ?? 0, configuration: candidate })
      .then(() => { rememberOwnSettings(coin, { pool, wallet, worker, backup }); setMessage('Configuration enregistrée. Testez maintenant le pool.', 'success'); window.setTimeout(() => void refresh(), 400); })
      .catch((error: unknown) => setMessage(miningErrorMessage(error), 'error'));
  });
  document.querySelector<HTMLButtonElement>('#test-mining')?.addEventListener('click', () => {
    setMessage('Test DNS, TCP et TLS du pool…');
    void invoke('mining_configuration_test_connection', { expectedRevision: configuration?.revision ?? 0 })
      .then(() => { setMessage('Connexion au pool vérifiée.', 'success'); window.setTimeout(() => void refresh(), 400); })
      .catch((error: unknown) => setMessage(miningErrorMessage(error), 'error'));
  });
  document.querySelector<HTMLButtonElement>('#start-mining')?.addEventListener('click', () => {
    setMessage('Démarrage du processus minier vérifié…');
    void invoke('set_idle_mining_mode', { consent: 'owner_pool' })
      .then(() => invoke('start_idle_mining'))
      .then(() => { setMessage('Minage démarré avec PID confirmé.', 'success'); window.setTimeout(() => void refresh(), 500); })
      .catch((error: unknown) => setMessage(miningErrorMessage(error), 'error'));
  });
  document.querySelector<HTMLButtonElement>('#stop-mining')?.addEventListener('click', () => {
    setMessage('Arrêt et confirmation du processus…');
    void invoke('set_idle_mining_mode', { consent: 'disabled' })
      .then(() => { setMessage('Processus minier arrêté.', 'success'); window.setTimeout(() => void refresh(), 400); })
      .catch((error: unknown) => setMessage(miningErrorMessage(error), 'error'));
  });
  document.querySelector<HTMLButtonElement>('#emergency-mining')?.addEventListener('click', () => {
    setMessage('Arrêt d’urgence en cours…', 'error');
    lastHostStatus = null;
    void invoke('emergency_stop')
      .then(() => void refresh())
      .catch((error: unknown) => setMessage(miningErrorMessage(error), 'error'));
  });
  document.querySelector<HTMLButtonElement>('#acknowledge-thermal-safety')?.addEventListener('click', () => {
    setMessage('Vérification de la température avant réarmement…');
    void invoke('acknowledge_mining_thermal_safety')
      .then(() => { setMessage('Protection thermique réarmée. Le démarrage manuel est de nouveau disponible.', 'success'); window.setTimeout(() => void refresh(), 400); })
      .catch((error: unknown) => setMessage(miningErrorMessage(error), 'error'));
  });
  document.querySelector<HTMLFormElement>('#miner-money')?.addEventListener('submit', (event) => {
    event.preventDefault();
    const saved = savedMoney();
    for (const [name, key] of Object.entries(moneyKeys(coin))) {
      const typed = document.querySelector<HTMLInputElement>(`#miner-${name}`)?.value.trim().replace(',', '.') ?? '';
      const value = Number(typed);
      if (typed && !(Number.isFinite(value) && value >= 0)) { setMessage('Écrivez un nombre, par exemple 0,20.', 'error'); return; }
      saved[key] = typed ? value : undefined;
    }
    window.localStorage.setItem(MONEY_KEY, JSON.stringify(saved));
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    void refresh(false);
  });
  const thermalLimit = document.querySelector<HTMLInputElement>('#mining-thermal-limit');
  thermalLimit?.addEventListener('input', () => {
    document.querySelector('#mining-thermal-value')!.textContent = `${thermalLimit.value} °C`;
    document.querySelector('#mining-thermal-advice')!.textContent = thermalAdvice(Number(thermalLimit.value));
  });
  document.querySelector<HTMLButtonElement>('#save-mining-thermal')?.addEventListener('click', () => {
    void invoke('set_mining_thermal_limit', { stopCelsius: Number(thermalLimit?.value ?? 85) })
      .then(() => {
        setMessage(runtime.status?.process.status === 'running' ? 'Température enregistrée. Arrêtez puis redémarrez le minage pour l’utiliser entièrement.' : 'Température enregistrée.', 'success');
        window.setTimeout(() => void refresh(), 1_500);
      })
      .catch((error: unknown) => setMessage(miningErrorMessage(error), 'error'));
  });

};

const bindNavigation = (): void => {
  document.querySelectorAll<HTMLButtonElement>('[data-view]').forEach((button) => button.addEventListener('click', () => {
    const view = button.dataset.view;
    if (view !== 'host' && view !== 'mining' && view !== 'custom' && view !== 'exchange') return;
    activeView = view;
    void refresh();
  }));
};

const bindCatalog = (): void => {
  document.querySelector<HTMLSelectElement>('#mining-currency')?.addEventListener('change', (event) => {
    const currency = (event.currentTarget as HTMLSelectElement).value as DisplayCurrency;
    if (!DISPLAY_CURRENCIES.includes(currency)) return;
    displayCurrency = currency;
    window.localStorage.setItem('gpubnb-mining-currency', currency);
    void refresh();
  });
  document.querySelectorAll<HTMLButtonElement>('.catalog-select').forEach((button) => button.addEventListener('click', () => {
    const coin = button.dataset.coin;
    if (!coin || !shownCoins().some((entry) => entry.symbol === coin)) return;
    if (activeView === 'custom') selectedCustomCoin = coin;
    else selectedMiningCoin = coin;
    void refresh();
  }));
  document.querySelectorAll<HTMLButtonElement>('.custom-coin-edit').forEach((button) => button.addEventListener('click', () => {
    editCustomCoin(button.dataset.coin ?? '');
    void refresh(false);
  }));
  document.querySelectorAll<HTMLButtonElement>('.custom-coin-remove').forEach((button) => button.addEventListener('click', () => {
    const coin = button.dataset.coin ?? '';
    removeCustomCoin(coin);
    void refresh();
  }));
  bindCustomCoins({
    added: (symbol) => { selectedCustomCoin = symbol; void refresh(); },
    redraw: () => void refresh(false),
    report: (text) => setMessage(text, 'error'),
    escapeHtml,
  });
};

const bindPairing = (): void => {
  const input = document.querySelector<HTMLInputElement>('#pairing-code');
  input?.addEventListener('input', () => {
    input.value = input.value.toUpperCase().replace(/[^A-F0-9]/g, '').slice(0, 10);
    input.setCustomValidity('');
  });

  document.querySelector<HTMLFormElement>('#pairing-form')?.addEventListener('submit', (event) => {
    event.preventDefault();
    const button = document.querySelector<HTMLButtonElement>('#pairing-submit');
    const code = input?.value.trim().toUpperCase() ?? '';
    if (!/^[A-F0-9]{10}$/.test(code)) {
      input?.setCustomValidity('Code invalide');
      input?.reportValidity();
      setMessage('Le code doit contenir exactement 10 caractères hexadécimaux.', 'error');
      return;
    }

    if (button) {
      button.disabled = true;
      button.textContent = 'Liaison…';
    }
    setMessage('Association sécurisée de la machine en cours…');

    void invoke<AgentStatus>('link_local_agent', { code }).then((agent) => {
      if (!agent.linked || !agent.machineId || !MACHINE_ID_PATTERN.test(agent.machineId)) throw new Error('agent_link_not_persisted');
      setMessage('Machine associée avec succès.', 'success');
      window.setTimeout(() => void refresh(), 400);
    }).catch((error: unknown) => setMessage(pairingErrorMessage(error), 'error')).finally(() => {
      if (button) {
        button.disabled = false;
        button.textContent = 'Relier cette machine';
      }
      if (input) input.value = '';
    });
  });
};

const verifyAgentSetup = async (): Promise<void> => {
  const agent = await invoke<AgentStatus>('local_agent_status');
  if (!agent.installed) throw new Error('agent_not_installed');
  setMessage('Service GPUunion installé. Créez ou collez maintenant le code de liaison.', 'success');
};

const handleSetupResult = async (result: string): Promise<void> => {
  if (result === 'isolation_verified') {
    setMessage('Isolation matérielle vérifiée.', 'success');
    return;
  }
  if (result === 'storage_verified') {
    setMessage('Stockage locataire isolé vérifié.', 'success');
    return;
  }
  if (result === 'network_verified') {
    setMessage('Filtrage réseau locataire vérifié.', 'success');
    return;
  }
  if (result === 'agent_setup_completed') {
    await verifyAgentSetup();
    return;
  }
  if (result === 'agent_started') {
    const agent = await invoke<AgentStatus>('local_agent_status');
    if (!agent.running) throw new Error('agent_command_failed');
    setMessage('Service GPUunion démarré. Vérification en cours…', 'success');
    return;
  }
  if (result === 'open_secure_pairing') {
    setMessage('Ouvrez GPUunion dans le navigateur pour créer le code.', 'success');
    return;
  }
  throw new Error('agent_command_failed');
};

const bindActions = (status: HostStatus): void => {
  document.querySelector<HTMLButtonElement>('#refresh')?.addEventListener('click', () => void refresh());
  document.querySelector<HTMLButtonElement>('#publish')?.addEventListener('click', () => {
    void invoke('request_publish')
      .then(() => void refresh())
      .catch(() => setMessage('Activation refusée : une protection obligatoire manque.', 'error'));
  });

  document.querySelectorAll<HTMLButtonElement>('.create-listing').forEach((button) => button.addEventListener('click', () => {
    const gpuUuid = button.dataset.gpuUuid;
    const machineId = status.agent.machineId;
    const baseUrl = status.pairing.browserUrl;
    if (!gpuUuid || !machineId || !baseUrl) {
      setMessage('Connectez d’abord cette machine à votre compte.', 'error');
      return;
    }
    const target = listingUrl(baseUrl, machineId, gpuUuid);
    if (!target) {
      setMessage('La création a été bloquée car les données de la machine sont invalides.', 'error');
      return;
    }
    openOfficialUrl(target, 'Ouverture de l’annonce préremplie.');
  }));

  document.querySelectorAll<HTMLButtonElement>('[data-action]').forEach((button) => button.addEventListener('click', () => {
    const actionId = button.dataset.action;
    if (!actionId) return;
    if (actionId === 'account') {
      const target = status.pairing.browserUrl ? officialUrl(status.pairing.browserUrl) : null;
      if (!target) {
        setMessage('L’adresse officielle de connexion est invalide ou absente.', 'error');
        return;
      }
      openOfficialUrl(target, 'Le site officiel GPUunion a été ouvert.');
      return;
    }
    button.disabled = true;
    void invoke<string>('run_setup_action', { actionId })
      .then((result) => handleSetupResult(result))
      .then(() => window.setTimeout(() => void refresh(), 700))
      .catch((error: unknown) => setMessage(pairingErrorMessage(error), 'error'))
      .finally(() => { button.disabled = false; });
  }));
};

const performGpuDetection = async (): Promise<void> => {
  gpuReleaseState = { ...gpuReleaseState, loading: true, error: null };
  await refresh(false);
  try {
    const result = await invoke<GpuProcessListResult>('gpu_release_list');
    gpuReleaseState = { loading: false, result, error: null, confirmingPid: null, closingPid: null, lastCloseMessage: gpuReleaseState.lastCloseMessage };
  } catch (error: unknown) {
    gpuReleaseState = { ...gpuReleaseState, loading: false, result: null, error: gpuReleaseErrorMessage(error) };
  }
  await refresh(false);
};

const performGpuClose = async (pid: number): Promise<void> => {
  gpuReleaseState = { ...gpuReleaseState, closingPid: pid };
  await refresh(false);
  try {
    const result = await invoke<GpuProcessCloseResult>('gpu_release_close', { pid });
    const tone: MessageTone = result.result === 'closed_gracefully' ? 'success' : 'error';
    gpuReleaseState = { ...gpuReleaseState, closingPid: null, confirmingPid: null, lastCloseMessage: { tone, text: gpuCloseResultMessage(result) } };
    // Nouvelle détection automatique après une fermeture, pour refléter l'état réel du GPU.
    await performGpuDetection();
    return;
  } catch (error: unknown) {
    gpuReleaseState = { ...gpuReleaseState, closingPid: null, lastCloseMessage: { tone: 'error', text: gpuReleaseErrorMessage(error) } };
  }
  await refresh(false);
};

const bindGpuRelease = (): void => {
  document.querySelector<HTMLButtonElement>('#gpu-release-detect')?.addEventListener('click', () => void performGpuDetection());
  document.querySelectorAll<HTMLButtonElement>('.gpu-process-close').forEach((button) => button.addEventListener('click', () => {
    const pid = Number(button.dataset.pid);
    if (!Number.isInteger(pid)) return;
    gpuReleaseState = { ...gpuReleaseState, confirmingPid: pid, lastCloseMessage: null };
    void refresh(false);
  }));
  document.querySelectorAll<HTMLButtonElement>('.gpu-process-confirm-no').forEach((button) => button.addEventListener('click', () => {
    gpuReleaseState = { ...gpuReleaseState, confirmingPid: null };
    void refresh(false);
  }));
  document.querySelectorAll<HTMLButtonElement>('.gpu-process-confirm-yes').forEach((button) => button.addEventListener('click', () => {
    const pid = Number(button.dataset.pid);
    if (!Number.isInteger(pid)) return;
    void performGpuClose(pid);
  }));
};

let lastHostStatus: HostStatus | null = null;
let refreshNumber = 0;
/** The full check of the computer takes seconds: the mining pages reuse the last one. */
const hostStatus = (): Promise<HostStatus> => {
  if (lastHostStatus && (activeView === 'mining' || activeView === 'custom')) return Promise.resolve(lastHostStatus);
  return invoke<HostStatus>('host_status').then((status) => { lastHostStatus = status; return status; });
};

const OWNER_FORMS = '#mining-configuration, #mining-thermal, #miner-money';
let lastTyped = 0;
for (const kind of ['input', 'change']) {
  document.addEventListener(kind, (event) => {
    if (event.target instanceof Element && event.target.closest(OWNER_FORMS)) lastTyped = Date.now();
  });
}

/** Never redraws a field while the owner is typing in it, nor just after: it may not be saved yet. */
function redrawWhenIdle(): void {
  if (refreshTimer !== undefined) window.clearTimeout(refreshTimer);
  if (document.activeElement?.closest(OWNER_FORMS) || Date.now() - lastTyped < 60_000) refreshTimer = window.setTimeout(redrawWhenIdle, 2_000);
  else void refresh(false);
}

async function refresh(showLoading = true): Promise<void> {
  const number = ++refreshNumber;
  lastTyped = 0;
  if (refreshTimer !== undefined) window.clearTimeout(refreshTimer);
  if (showLoading && !((activeView === 'mining' || activeView === 'custom') && document.querySelector('.mining-page'))) {
    app.innerHTML = '<main class="loading"><div class="spinner"></div><p>Vérification sécurisée de votre ordinateur…</p></main>';
  }
  try {
    const selectedProfileId = shownCoin()?.profileId;
    const [status, mining, installation, miningConfiguration, telemetry, thermalSafety, waiting] = await Promise.all([
      hostStatus(),
      invoke<MiningRuntimeStatus>('mining_runtime_status')
        .then((runtime): MiningRuntimeRead => ({ status: runtime, error: null }))
        .catch((error: unknown): MiningRuntimeRead => ({ status: null, error: String(error) })),
      (() => {
        const profileId = shownCoin()?.profileId;
        if (!profileId) return Promise.resolve<MinerInstallationRead>({ status: null, error: 'miner_profile_not_integrated' });
        // The owner's program is checked by its own fingerprint each time it starts.
        if (isPersonalMiner(profileId)) return Promise.resolve<MinerInstallationRead>({ status: { profileId, version: '', archiveName: '', sourceUrl: '', installed: true, verified: true }, error: null });
        return invoke<MinerInstallationStatus>('approved_miner_status', { profileId })
          .then((value): MinerInstallationRead => ({ status: value, error: null }))
          .catch((error: unknown): MinerInstallationRead => ({ status: null, error: String(error) }));
      })(),
      invoke<MiningConfigurationView>('mining_configuration_get').catch(() => null),
      selectedProfileId
        ? invoke<MiningTelemetry>('mining_telemetry_status', { profileId: selectedProfileId }).catch(() => null)
        : Promise.resolve(null),
      invoke<MiningThermalSafety>('mining_thermal_safety_status').catch(() => null),
      invoke<MiningWaiting | null>('mining_waiting_reason').catch(() => null),
    ]);
    // Also after it stopped: these words say why a command does not work.
    minerOutput = isPersonalMiner(shownCoin()?.profileId) && mining.status?.process.status !== 'stopped'
      ? await invoke<string>('personal_miner_output').catch(() => '') : '';
    // A newer refresh is under way: its answer is the one to show.
    if (number !== refreshNumber) return;
    // The owner began typing meanwhile: their text comes first, the figures can wait.
    if (lastTyped > 0 || (!showLoading && document.activeElement?.closest(OWNER_FORMS))) {
      refreshTimer = window.setTimeout(redrawWhenIdle, 2_000);
      return;
    }
    const progress = Math.round(Math.min(100, Math.max(0, status.progress)));
    const online = status.lifecycle === 'online';
    const stopped = status.lifecycle === 'emergency_stopped';
    const sidebar = `<aside class="sidebar"><div class="brand"><span class="brand-mark">G</span><div><strong>GPUunion Host</strong><small>Location, minage et échange</small></div></div>
      <nav class="app-navigation" aria-label="Sections principales"><button class="${activeView === 'host' ? 'active' : ''}" data-view="host"><span>01</span><div><strong>GPUunion</strong><small>Préparation et location</small></div></button>
      <button class="${activeView === 'mining' ? 'active' : ''}" data-view="mining"><span>02</span><div><strong>Minage</strong><small>Cryptos et rendement</small></div></button>
      <button class="${activeView === 'custom' ? 'active' : ''}" data-view="custom"><span>03</span><div><strong>Ajouter une crypto</strong><small>La vôtre, sur ce PC</small></div></button>
      <button class="${activeView === 'exchange' ? 'active' : ''}" data-view="exchange"><span>04</span><div><strong>Échange</strong><small>Direct, en mode test</small></div></button></nav></aside>`;
    const hostPage = `<section class="content"><header class="topbar"><div><p class="eyebrow">GPUunion Host</p><h1>${online ? 'Votre machine est disponible.' : 'Préparez cet ordinateur.'}</h1><p class="lead">Cette page gère uniquement la préparation sécurisée et la location GPUunion.</p></div>
      <div class="status-stack"><span class="status-pill ${status.lifecycle}">${lifecycleLabel(status.lifecycle)}</span><span class="badge">${escapeHtml(status.platform)} · ${escapeHtml(status.architecture)}</span></div></header>
      ${stopped ? '<section class="alert-card danger"><strong>Arrêt d’urgence actif</strong>' + releaseButton + '</section>' : ''}
      <section class="progress-card"><div class="progress-heading"><div><p class="eyebrow">État de préparation</p><h2>${escapeHtml(status.summary)}</h2></div><strong>${progress}%</strong></div><div class="progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}"><span style="width:${progress}%"></span></div></section>
      ${renderPairing(status)}${renderGpuInventory(status)}${renderGpuRelease(status)}${renderBootSwitchCard()}<p id="action-status" class="action-status" aria-live="polite"></p><ul class="checks">${renderChecks(status.checks)}</ul>
      <div class="actions"><button id="refresh" class="secondary large">Revérifier</button><button id="publish" class="primary large" ${status.ready && !stopped && !online ? '' : 'disabled'}>${online ? 'Machine déjà en ligne' : 'Mettre en ligne'}</button></div></section>`;
    const miningPage = `<section class="content mining-page"><header class="topbar"><div>${activeView === 'custom'
      ? '<p class="eyebrow">Minage personnel</p><h1>Ajoutez votre cryptomonnaie.</h1><p class="lead">Vous choisissez tout : la crypto, le mineur, le pool et le portefeuille. Rien n’est envoyé au site GPUunion.</p>'
      : '<p class="eyebrow">Minage personnel</p><h1>Choisissez une cryptomonnaie.</h1><p class="lead">Vous utilisez votre propre pool et votre propre portefeuille. GPUunion ne fournit aucun pool et ne prend rien.</p>'}</div>
      <div class="status-stack"><span class="badge">${escapeHtml(status.platform)} · ${escapeHtml(status.architecture)}</span></div></header>
      ${stopped ? '<section class="alert-card danger"><strong>Arrêt d’urgence actif : le minage est bloqué. Cliquez sur « Enlever l’arrêt d’urgence », puis sur « Démarrer le minage ».</strong>' + releaseButton + '</section>' : ''}
      ${renderMiningCatalog()}${(() => {
        const coin = shownCoin();
        return coin?.profileId
          ? renderMiningRuntime(coin, mining, installation, miningConfiguration, telemetry, thermalSafety, waiting, stopped)
          : '';
      })()}<p id="action-status" class="action-status" aria-live="polite"></p></section>`;
    app.innerHTML = `<main class="layout">${sidebar}${activeView === 'host' ? hostPage : activeView === 'mining' || activeView === 'custom' ? miningPage : renderExchangePage()}</main>`;
    bindNavigation();
    bindRelease();
    bindCatalog();
    if (activeView === 'host') {
      bindPairing();
      bindActions(status);
      bindGpuRelease();
      bindBootSwitchCard();
    } else if (activeView === 'exchange') {
      startExchangePage();
    } else {
      const coin = shownCoin();
      if (coin?.profileId) bindMining(coin, mining, installation, miningConfiguration);
    }
    if ((activeView === 'mining' || activeView === 'custom') && !customCoinFormIsOpen() && (mining.status?.process.status === 'running' || waiting)) {
      refreshTimer = window.setTimeout(redrawWhenIdle, 5_000);
    }
  } catch (error: unknown) {
    app.innerHTML = `<main class="error-state"><h1>Votre ordinateur reste protégé.</h1><p>${escapeHtml(String(error))}</p><button id="retry" class="primary large">Relancer</button></main>`;
    document.querySelector<HTMLButtonElement>('#retry')?.addEventListener('click', () => void refresh());
  }
}

let bootSwitchStarted = false;
const startBootSwitchOnce = (): void => {
  if (bootSwitchStarted) return;
  bootSwitchStarted = true;
  void startBootSwitch(() => {
    const card = document.querySelector<HTMLElement>('#boot-switch-card');
    if (!card) return;
    card.outerHTML = renderBootSwitchCard();
    bindBootSwitchCard();
  });
};

startBootSwitchOnce();
if (readOnboardingState().introductionCompleted) void refresh();
else {
  app.innerHTML = '<main class="welcome-shell"><section class="welcome-card"><div class="brand"><span class="brand-mark">G</span><strong>GPUunion Host</strong></div><h1>Préparons votre ordinateur.</h1><p>La configuration reste bloquée tant qu’une protection obligatoire manque.</p><button id="start-onboarding" class="primary large">Commencer</button></section></main>';
  document.querySelector<HTMLButtonElement>('#start-onboarding')?.addEventListener('click', () => {
    completeIntroduction();
    void refresh();
  });
}
