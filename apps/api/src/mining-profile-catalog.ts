export type MiningProfileResourceKind = 'CPU' | 'GPU';
export type MiningGpuVendor = 'NVIDIA' | 'AMD';

export type MiningProfileDefinition = {
  id: string;
  resourceKind: MiningProfileResourceKind;
  cryptocurrency: string;
  algorithm: string;
  miner: string;
  enabled: boolean;
  gpuVendors?: readonly MiningGpuVendor[];
  /** Fee kept by the miner's author (never by GPUbnb), in percent, as published upstream. */
  minerDevFeePercent: number;
  /** Miner source licence (SPDX) or LicenseRef-Proprietary for a closed binary. */
  minerLicense: string;
  /**
   * Honest economic warning shown before activation: the network is dominated by ASICs, so this
   * hardware class earns little or nothing. See compliance/mining/coin-registry.json.
   */
  asicDominated?: boolean;
  /** Why a profile can never be enabled (coin no longer mineable, wrong algorithm...). */
  retiredReason?: string;
};

// GPUbnb takes no commission on mining, whatever the mode (owner decision, 16 December 2026).
export const GPUBNB_MINING_COMMISSION_PERCENT = 0;

// Server-side allowlist. An enabled profile MUST have a pinned binary in
// approved_miner_manifest.rs and an Agent execution adapter. Catalog ideas that
// are not yet supply-chain-qualified remain visible but disabled.
export const MINING_PROFILE_CATALOG: readonly MiningProfileDefinition[] = [
  {
    id: 'lolminer_blake3',
    resourceKind: 'GPU',
    cryptocurrency: 'ALPH',
    algorithm: 'blake3',
    miner: 'lolminer',
    enabled: true,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 0.75,
    minerLicense: 'LicenseRef-Proprietary',
    asicDominated: true,
  },
  {
    id: 'lolminer_etchash',
    resourceKind: 'GPU',
    cryptocurrency: 'ETC',
    algorithm: 'etchash',
    miner: 'lolminer',
    enabled: true,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 0.7,
    minerLicense: 'LicenseRef-Proprietary',
    asicDominated: true,
  },
  {
    id: 'lolminer_octopus',
    resourceKind: 'GPU',
    cryptocurrency: 'CFX',
    algorithm: 'octopus',
    miner: 'lolminer',
    enabled: true,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 2,
    minerLicense: 'LicenseRef-Proprietary',
  },
  {
    id: 'lolminer_nexa',
    resourceKind: 'GPU',
    cryptocurrency: 'NEXA',
    algorithm: 'nexapow',
    miner: 'lolminer',
    enabled: true,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 2,
    minerLicense: 'LicenseRef-Proprietary',
    asicDominated: true,
  },
  {
    id: 'lolminer_radiant',
    resourceKind: 'GPU',
    cryptocurrency: 'RXD',
    algorithm: 'sha512_256d',
    miner: 'lolminer',
    enabled: true,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 0.75,
    minerLicense: 'LicenseRef-Proprietary',
    asicDominated: true,
  },
  {
    id: 'lolminer_sha3x',
    resourceKind: 'GPU',
    cryptocurrency: 'XTM',
    algorithm: 'sha3x',
    miner: 'lolminer',
    enabled: true,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 1,
    minerLicense: 'LicenseRef-Proprietary',
    asicDominated: true,
  },
  {
    id: 'xmrig_randomx',
    resourceKind: 'CPU',
    cryptocurrency: 'XMR',
    algorithm: 'randomx',
    miner: 'xmrig',
    enabled: true,
    // Official XMRig binaries enforce kMinimumDonateLevel = 1 (src/donate.h). A 0 % build from
    // the GPL-3.0-or-later source is the planned replacement (decision D-4).
    minerDevFeePercent: 1,
    minerLicense: 'GPL-3.0-or-later',
  },

  // Not production-enabled until the corresponding executable provenance,
  // arguments and per-resource selector are pinned and cross-language tested.
  {
    id: 'trex_rvn_kawpow',
    resourceKind: 'GPU',
    cryptocurrency: 'RVN',
    algorithm: 'kawpow',
    miner: 't-rex',
    enabled: false,
    gpuVendors: ['NVIDIA'],
    minerDevFeePercent: 1,
    minerLicense: 'LicenseRef-Proprietary',
  },
  {
    id: 'teamredminer_rvn_kawpow',
    resourceKind: 'GPU',
    cryptocurrency: 'RVN',
    algorithm: 'kawpow',
    miner: 'teamredminer',
    enabled: false,
    gpuVendors: ['AMD'],
    minerDevFeePercent: 2,
    minerLicense: 'LicenseRef-Proprietary',
  },
  {
    id: 'lolminer_etc_etchash',
    resourceKind: 'GPU',
    cryptocurrency: 'ETC',
    algorithm: 'etchash',
    miner: 'lolminer',
    enabled: false,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 0.7,
    minerLicense: 'LicenseRef-Proprietary',
    asicDominated: true,
    retiredReason: 'duplicate_of_lolminer_etchash',
  },
  {
    id: 'lolminer_erg_autolykos2',
    resourceKind: 'GPU',
    cryptocurrency: 'ERG',
    algorithm: 'autolykos2',
    miner: 'lolminer',
    enabled: false,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 1.5,
    minerLicense: 'LicenseRef-Proprietary',
  },
  {
    id: 'lolminer_flux_zelhash',
    resourceKind: 'GPU',
    cryptocurrency: 'FLUX',
    algorithm: 'zelhash',
    miner: 'lolminer',
    enabled: false,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 1,
    minerLicense: 'LicenseRef-Proprietary',
    // Flux replaced proof of work with PoUW v2 at block 2,020,000 (October 2025).
    retiredReason: 'coin_no_longer_mineable',
  },
  {
    id: 'lolminer_beam_beamhashiii',
    resourceKind: 'GPU',
    cryptocurrency: 'BEAM',
    algorithm: 'beamhashiii',
    miner: 'lolminer',
    enabled: false,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 1,
    minerLicense: 'LicenseRef-Proprietary',
  },
  {
    id: 'lolminer_ctxc_cuckatoo32',
    resourceKind: 'GPU',
    cryptocurrency: 'CTXC',
    // Cortex mines Cuckaroo 30; Cuckatoo 32 is Grin's algorithm. The historical id is kept so
    // stored configurations still resolve, but the profile can never be enabled under it.
    algorithm: 'cuckaroo30',
    miner: 'lolminer',
    enabled: false,
    gpuVendors: ['AMD', 'NVIDIA'],
    minerDevFeePercent: 2.5,
    minerLicense: 'LicenseRef-Proprietary',
    retiredReason: 'wrong_algorithm_in_identifier',
  },
] as const;

export function miningProfileById(profileId: string): MiningProfileDefinition | undefined {
  return MINING_PROFILE_CATALOG.find((profile) => profile.id === profileId);
}

export function normalizeMiningGpuVendor(value: string | null | undefined): MiningGpuVendor | undefined {
  if (!value) return undefined;
  const normalized = value.trim().toUpperCase();
  if (normalized.includes('NVIDIA')) return 'NVIDIA';
  if (normalized === 'AMD' || normalized.includes('ADVANCED MICRO DEVICES')) return 'AMD';
  return undefined;
}

export function isMiningProfileApproved(
  profileId: string,
  resourceKind: MiningProfileResourceKind,
  gpuVendor?: MiningGpuVendor,
): boolean {
  const profile = miningProfileById(profileId);
  if (!profile?.enabled || profile.retiredReason || profile.resourceKind !== resourceKind) return false;
  if (resourceKind === 'CPU') return true;
  return Boolean(gpuVendor && profile.gpuVendors?.includes(gpuVendor));
}

/** What the owner pays and to whom, shown before activation. GPUbnb never takes a share. */
export function miningProfileFeeDisclosure(profileId: string): {
  gpubnbCommissionPercent: number;
  minerDevFeePercent: number;
  minerLicense: string;
  closedSource: boolean;
  asicDominated: boolean;
} | undefined {
  const profile = miningProfileById(profileId);
  if (!profile) return undefined;
  return {
    gpubnbCommissionPercent: GPUBNB_MINING_COMMISSION_PERCENT,
    minerDevFeePercent: profile.minerDevFeePercent,
    minerLicense: profile.minerLicense,
    closedSource: profile.minerLicense.startsWith('LicenseRef-'),
    asicDominated: Boolean(profile.asicDominated),
  };
}
