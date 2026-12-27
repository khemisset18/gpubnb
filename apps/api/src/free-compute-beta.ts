export const FREE_COMPUTE_BETA_MAX_MINUTES = 30;
const MIN_SECONDS = 5 * 60;
const MAX_START_AHEAD_MS = 5 * 60_000;

type BetaConfig = {
  BETA_TEST_DEV_BYPASS: string;
  ALLOW_MAINNET: string;
  SOLANA_CLUSTER: string;
  ESCROW_PROGRAM_ID: string;
  BETA_FREE_COMPUTE_LISTING_ID?: string | undefined;
  BETA_FREE_COMPUTE_IMAGE_DIGEST?: string | undefined;
};

export function freeComputeBetaForListing(config: BetaConfig, listingId: string) {
  const digest = config.BETA_FREE_COMPUTE_IMAGE_DIGEST;
  if (!listingId || config.BETA_FREE_COMPUTE_LISTING_ID !== listingId
      || config.BETA_TEST_DEV_BYPASS !== 'true' || config.ALLOW_MAINNET !== 'false'
      || config.SOLANA_CLUSTER !== 'devnet' || config.ESCROW_PROGRAM_ID !== 'NOT_DEPLOYED_YET'
      || !digest || !/^sha256:[a-f0-9]{64}$/.test(digest)) return null;
  return { maxMinutes: FREE_COMPUTE_BETA_MAX_MINUTES, workspaceSlug: 'compute' as const, imageDigest: digest };
}

export function validFreeComputePeriod(start: Date, end: Date, now: Date): boolean {
  const seconds = (end.getTime() - start.getTime()) / 1000;
  return start.getTime() >= now.getTime() - 60_000 && start.getTime() <= now.getTime() + MAX_START_AHEAD_MS
    && Number.isInteger(seconds) && seconds >= MIN_SECONDS && seconds <= FREE_COMPUTE_BETA_MAX_MINUTES * 60;
}
