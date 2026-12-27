import { z } from 'zod';
import { PublicKey } from './solana-address.js';

const publicGatewayHost = z.string().min(1).max(253).regex(/^[A-Za-z0-9.-]+$/);

const schema = z.object({
  NODE_ENV: z.enum(['development', 'test', 'production']).default('development'),
  // Collaboration pilot: explicit deployment approval required before activation.
  AGENTOS_COLLABORATION_ENABLED: z.enum(['true','false']).default('false'),
  // Operator-defined fixed public read endpoints. No destination is enabled by default.
  AGENTOS_READ_ENDPOINTS_JSON: z.string().max(32768).default('[]'),
  AGENTOS_CONNECTORS_JSON: z.string().max(32768).default('[]'),
  AGENTOS_CONNECTOR_KEYRING_JSON: z.string().max(4096).default(''),
  AGENTOS_LOCAL_MODELS_JSON: z.string().max(8192).default('[]'),
  PORT: z.coerce.number().int().min(1).max(65535).default(8787),
  // Default preserved as 0.0.0.0 because the production deployment runs the
  // API inside a container (Render) - Docker's own port publishing requires
  // the process inside to bind all interfaces, not just loopback, regardless
  // of what sits in front of it. Set to 127.0.0.1 for a local reverse-proxy
  // setup (e.g. Caddy on the same host terminating TLS) where the API itself
  // must never be reachable directly from the LAN.
  API_BIND_HOST: z.string().min(1).default('0.0.0.0'),
  DATABASE_URL: z.string().min(1),
  REDIS_URL: z.string().regex(/^rediss?:\/\//),
  SESSION_COOKIE_NAME: z.string().default('gpubnb_session'),
  SESSION_TTL_SECONDS: z.coerce.number().int().min(300).max(604800).default(86400),
  SESSION_IDLE_TTL_SECONDS: z.coerce.number().int().min(300).max(86400).default(3600),
  TRUST_PROXY: z.enum(['true','false']).default('false'),
  MAX_BODY_BYTES: z.coerce.number().int().min(1024).max(1_048_576).default(131072),
  SESSION_SECRET: z.string().min(32),
  INTERNAL_SERVICE_TOKEN: z.string().min(32),
  PUBLIC_APP_DOMAIN: z.string().min(3).default('localhost'),
  PLATFORM_WALLET: z.string(),
  SOLANA_CLUSTER: z.enum(['devnet', 'testnet', 'mainnet-beta']).default('devnet'),
  SOLANA_RPC_URL: z.string().url().default('https://api.devnet.solana.com'),
  SOLANA_COMMITMENT: z.enum(['confirmed', 'finalized']).default('finalized'),
  ESCROW_PROGRAM_ID: z.string().default('NOT_DEPLOYED_YET'),
  ALLOW_MAINNET: z.enum(['true', 'false']).default('false'),
  DEV_PAYMENT_BYPASS: z.enum(['true', 'false']).default('false'),
  // Distinct from DEV_PAYMENT_BYPASS: allowed in production, but only ever has an effect
  // while ESCROW_PROGRAM_ID is still the NOT_DEPLOYED_YET placeholder (checked at every use
  // site, not just here), so it can never bypass a real payment once escrow is deployed.
  // Exists to unblock the private-beta two-machine test protocol (BETA_PRIVATE_TEST_PLAN.md)
  // without weakening the NODE_ENV==='production' guard on DEV_PAYMENT_BYPASS below.
  BETA_TEST_DEV_BYPASS: z.enum(['true', 'false']).default('false'),
  // Optional public demo: one exact listing, authenticated renters, no escrow, and a pinned Compute image.
  // Empty by default. Configuration is not admission; the registry still needs independently verified evidence.
  BETA_FREE_COMPUTE_LISTING_ID: z.string().cuid().optional(),
  BETA_FREE_COMPUTE_IMAGE_DIGEST: z.string().regex(/^sha256:[a-f0-9]{64}$/).optional(),
  // Free Compute rental between two accounts, for one exact machine and one pinned image.
  // Refused in production unless FREE_COMPUTE_PUBLIC_ENABLED is also set; always 0 SOL,
  // Devnet without escrow. Configuration is not admission: the registry must still
  // qualify the exact card, driver and image.
  FREE_COMPUTE_PUBLIC_ENABLED: z.enum(['true','false']).default('false'),
  STAGING_COMPUTE_ENABLE_LIFECYCLE: z.enum(['true','false']).default('false'),
  STAGING_COMPUTE_MACHINE_ID: z.string().cuid().optional(),
  STAGING_COMPUTE_IMAGE_DIGEST: z.string().regex(/^sha256:[a-f0-9]{64}$/).optional(),
  DEV_DIAGNOSTIC_IMAGE: z.string().regex(/^ghcr\.io\/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$/).optional(),
  // Clock-skew check on the heartbeat submission's OWN embedded timestamp
  // (agent's Date.now() at signing time vs the server's Date.now() at receipt) -
  // unrelated to how long ago the last *accepted* heartbeat was. Kept tight and
  // separate from WORKSPACE_ACCESS_HEARTBEAT_MAX_AGE_SECONDS below, which answers
  // a different question with a very different real-world tolerance.
  HEARTBEAT_MAX_AGE_SECONDS: z.coerce.number().int().min(5).max(120).default(25),
  // Real bug found live (2026-09-02): this used to be the same value as
  // HEARTBEAT_MAX_AGE_SECONDS (25s) for evaluateWorkspaceAccess's "is the last
  // stored heartbeat still fresh enough to allow opening the workspace" gate too -
  // but that check measures time since the *last accepted* heartbeat, not clock
  // skew on one submission. Measured directly from this real machine's own
  // agent.log: successive heartbeats land 28-40s apart (the agent's own
  // system/GPU inventory collection dominates its nominal 10s loop interval), so
  // a 25s freshness threshold made the "Ouvrir mon espace" button - and a real
  // open attempt - intermittently fail with HEARTBEAT_STALE on a perfectly
  // healthy machine, for no user-visible reason. Given a comfortable margin
  // above the worst observed single gap, and kept at or below
  // HEARTBEAT_OFFLINE_SECONDS so interactive access can never be considered
  // fresher than the machine's own general online/offline status.
  WORKSPACE_ACCESS_HEARTBEAT_MAX_AGE_SECONDS: z.coerce.number().int().min(5).max(120).default(55),
  // Physical Windows qualification on 2026-09-09 observed healthy accepted
  // heartbeat gaps above 60s while the service process remained alive. The
  // offline sweep is a destructive control-plane transition (it cancels active
  // work), so its grace must be materially larger than normal Host jitter.
  HEARTBEAT_OFFLINE_SECONDS: z.coerce.number().int().min(15).max(300).default(300),
  JOB_STALE_AFTER_SECONDS: z.coerce.number().int().min(120).max(3600).default(900),
  // Real incident (2026-09-02, PC A<->PC B beta test): a single real network blip
  // (agent<->API connection reset, ~1-2 minutes) let this lease expire before the
  // agent's next successful refresh, and the job-staleness sweep (job-staleness-sweep.ts)
  // fail-closed-quarantined the whole machine over it - even though the agent process
  // and its heartbeat never actually stopped. 45s left almost no margin for a real
  // consumer network hiccup against a 10s agent refresh cadence with its own retries.
  // Doubled to 90s (still well inside [30,300]) so a brief, genuinely transient outage
  // survives without tripping the same fail-closed protection a truly abandoned/dead
  // job still correctly hits.
  JOB_RECLAIM_AFTER_SECONDS: z.coerce.number().int().min(30).max(300).default(90),
  COMMISSION_BPS: z.coerce.number().int().min(0).max(1000).default(500),
  SUPABASE_URL: z.string().url().optional(),
  SUPABASE_ANON_KEY: z.string().min(20).optional(),
  FILE_STORAGE_DIR: z.string().default('./data/artifacts'),
  MAX_ARTIFACT_BYTES: z.coerce.number().int().min(1024).max(500_000_000).default(104_857_600),
  ARTIFACT_STORAGE_BACKEND: z.enum(['filesystem', 's3']).default('filesystem'),
  ARTIFACT_S3_ENDPOINT: z.string().url().optional(),
  ARTIFACT_S3_REGION: z.string().min(1).max(64).default('local'),
  ARTIFACT_S3_BUCKET: z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._-]{1,62}$/).optional(),
  ARTIFACT_S3_ACCESS_KEY_ID: z.string().min(8).optional(),
  ARTIFACT_S3_SECRET_ACCESS_KEY: z.string().min(16).optional(),

  // Global control-plane migration. `legacy` keeps the current PostgreSQL-backed
  // heartbeat path authoritative. `shadow` is reserved for dual-write validation,
  // and `hot` for the later Redis/gateway cutover once parity gates pass.
  CONTROL_PLANE_REGION: z.string().regex(/^[a-z0-9][a-z0-9-]{1,31}$/).default('local'),
  MACHINE_PRESENCE_MODE: z.enum(['legacy', 'shadow', 'hot']).default('legacy'),
  MACHINE_PRESENCE_TTL_SECONDS: z.coerce.number().int().min(15).max(300).default(60),
  RESOURCE_LEASE_TTL_SECONDS: z.coerce.number().int().min(15).max(300).default(45),

  // Persistent Host control-channel rollout. Keep rollout at zero until the
  // regional gateway is deployed dark and synthetic qualification is green.
  CONTROL_GATEWAY_PUBLIC_HOST: publicGatewayHost.optional(),
  CONTROL_GATEWAY_PUBLIC_PORT: z.coerce.number().int().min(1).max(65535).default(4443),
  CONTROL_GATEWAY_TLS_SERVER_NAME: publicGatewayHost.optional(),
  AGENT_CONTROL_CHANNEL_ROLLOUT_BPS: z.coerce.number().int().min(0).max(10_000).default(0),
  AGENT_CONTROL_FALLBACK_POLL_SECONDS: z.coerce.number().int().min(30).max(900).default(120),
});

export const config = schema.parse(process.env);
new PublicKey(config.PLATFORM_WALLET);

if (config.ARTIFACT_STORAGE_BACKEND === 's3') {
  const missing = [
    ['ARTIFACT_S3_ENDPOINT', config.ARTIFACT_S3_ENDPOINT],
    ['ARTIFACT_S3_BUCKET', config.ARTIFACT_S3_BUCKET],
    ['ARTIFACT_S3_ACCESS_KEY_ID', config.ARTIFACT_S3_ACCESS_KEY_ID],
    ['ARTIFACT_S3_SECRET_ACCESS_KEY', config.ARTIFACT_S3_SECRET_ACCESS_KEY],
  ].filter(([, value]) => !value).map(([name]) => name);
  if (missing.length > 0) {
    throw new Error(`S3 artifact storage requires: ${missing.join(', ')}`);
  }
}

const redisUrl = new URL(config.REDIS_URL);
const isTlsRedis = redisUrl.protocol === 'rediss:';
const isPrivateRenderRedis =
  process.env.RENDER === 'true' &&
  redisUrl.protocol === 'redis:' &&
  redisUrl.port === '6379' &&
  /^red-[a-z0-9-]+$/.test(redisUrl.hostname);

if (config.NODE_ENV === 'production' && !isTlsRedis && !isPrivateRenderRedis) {
  throw new Error('Production Redis must use TLS or a private Render Key Value URL');
}
if (config.NODE_ENV === 'production' && config.DEV_PAYMENT_BYPASS === 'true') {
  throw new Error('DEV_PAYMENT_BYPASS is forbidden in production');
}
if (config.SOLANA_CLUSTER === 'mainnet-beta' && config.ALLOW_MAINNET !== 'true') {
  throw new Error('Mainnet is disabled until independent audit approval');
}
if (config.COMMISSION_BPS !== 500) throw new Error('Commission must remain 500 bps for this release');

if (config.AGENT_CONTROL_CHANNEL_ROLLOUT_BPS > 0 && !config.CONTROL_GATEWAY_PUBLIC_HOST) {
  throw new Error('CONTROL_GATEWAY_PUBLIC_HOST is required when the Agent Control Channel rollout is enabled');
}
if (config.CONTROL_GATEWAY_TLS_SERVER_NAME && !config.CONTROL_GATEWAY_PUBLIC_HOST) {
  throw new Error('CONTROL_GATEWAY_TLS_SERVER_NAME requires CONTROL_GATEWAY_PUBLIC_HOST');
}
if (
  config.NODE_ENV === 'production'
  && config.AGENT_CONTROL_CHANNEL_ROLLOUT_BPS > 0
  && /^(localhost|127\.|0\.0\.0\.0$)/i.test(config.CONTROL_GATEWAY_PUBLIC_HOST ?? '')
) {
  throw new Error('Production Agent Control Channel cannot target a loopback gateway');
}
if (config.NODE_ENV === 'production' && config.PUBLIC_APP_DOMAIN === 'localhost') throw new Error('PUBLIC_APP_DOMAIN must be configured in production');
if (config.SOLANA_CLUSTER === 'mainnet-beta' && config.SOLANA_COMMITMENT !== 'finalized') throw new Error('Mainnet deposits must use finalized commitment');
if (config.SOLANA_CLUSTER === 'mainnet-beta' && /api\.mainnet-beta\.solana\.com/.test(config.SOLANA_RPC_URL)) throw new Error('Use a private authenticated RPC endpoint for mainnet');
