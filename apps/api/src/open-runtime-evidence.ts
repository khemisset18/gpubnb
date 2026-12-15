import { createHash, createPublicKey, verify, type KeyObject } from 'node:crypto';

// Offline qualification primitive only. Never use as an independent booking or
// legal authorization. Expected identity, policy, keys and revocations MUST be
// obtained from a trusted server-side source, not a provider request.
export type ReviewBinding = {
  scope: 'rental' | 'agentos';
  workspaceId: string;
  machineId: string;
  acceleratorId: string | null;
  configurationSha256: string;
  artifactSha256: string;
  policySha256: string;
};
export type ReviewContext = {
  expected: ReviewBinding;
  requiredEvidence: readonly string[];
  trustedKeys: ReadonlyMap<string, KeyObject>;
  revokedPayloadHashes: ReadonlySet<string>;
  nowMs: number;
};
export type ReviewResult = {
  reviewPassed: boolean;
  commercialAuthorized: false;
  reason: string;
};
const fail = (reason: string): ReviewResult => ({ reviewPassed: false, commercialAuthorized: false, reason });
const hash = (s: unknown): s is string => typeof s === 'string' && /^[a-f0-9]{64}$/.test(s);
const identifier = (s: unknown): s is string => typeof s === 'string' && /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(s);
const record = (v: unknown): v is Record<string, unknown> => v !== null && typeof v === 'object' && !Array.isArray(v);
const keysEqual = (v: Record<string, unknown>, names: readonly string[]) =>
  Object.keys(v).length === names.length && names.every(k => Object.hasOwn(v, k));
const bindingKeys = ['scope','workspaceId','machineId','acceleratorId','configurationSha256','artifactSha256','policySha256'] as const;
const maxAgeMs = 30 * 24 * 60 * 60 * 1000;

export function verifyOpenRuntimeReview(
  payload: Buffer, signature: Buffer, keyId: string, context: ReviewContext,
): ReviewResult {
  try {
    if (!Buffer.isBuffer(payload) || payload.length === 0 || payload.length > 65536 ||
        !Buffer.isBuffer(signature) || signature.length !== 64 || !identifier(keyId)) return fail('invalid_envelope');
    const key = context.trustedKeys.get(keyId);
    if (!key || key.type !== 'public' || key.asymmetricKeyType !== 'ed25519' ||
        !verify(null, payload, key, signature)) return fail('untrusted_signature');
    const digest = createHash('sha256').update(payload).digest('hex');
    if (context.revokedPayloadHashes.has(digest)) return fail('revoked_review');
    const parsed: unknown = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(payload));
    if (!record(parsed) || !keysEqual(parsed, ['schema','binding','issuedAtMs','expiresAtMs','evidence']) ||
        parsed.schema !== 1 || !record(parsed.binding) || !keysEqual(parsed.binding, bindingKeys)) return fail('invalid_payload');
    const b = parsed.binding;
    if ((b.scope !== 'rental' && b.scope !== 'agentos') || !identifier(b.workspaceId) ||
        !identifier(b.machineId) || (b.acceleratorId !== null && !identifier(b.acceleratorId)) ||
        !hash(b.configurationSha256) || !hash(b.artifactSha256) || !hash(b.policySha256) ||
        !bindingKeys.every(k => b[k] === context.expected[k])) return fail('binding_mismatch');
    const issued = parsed.issuedAtMs, expires = parsed.expiresAtMs, now = context.nowMs;
    if (typeof issued !== 'number' || typeof expires !== 'number' ||
        !Number.isSafeInteger(issued) || !Number.isSafeInteger(expires) || !Number.isSafeInteger(now) ||
        issued < 0 || issued > now || expires <= now || expires <= issued ||
        expires - issued > maxAgeMs) return fail('invalid_or_expired_review');
    const required = context.requiredEvidence;
    if (!Array.isArray(required) || required.length === 0 || required.length > 128 ||
        !required.every(identifier) || new Set(required).size !== required.length ||
        !Array.isArray(parsed.evidence) || parsed.evidence.length !== required.length) return fail('evidence_incomplete');
    const names = new Set<string>();
    for (const entry of parsed.evidence) {
      if (!record(entry) || !keysEqual(entry, ['id','sha256']) || !identifier(entry.id) ||
          !hash(entry.sha256) || names.has(entry.id) || !required.includes(entry.id)) return fail('evidence_incomplete');
      names.add(entry.id);
    }
    if (!required.every(id => names.has(id))) return fail('evidence_incomplete');
    return { reviewPassed: true, commercialAuthorized: false, reason: 'signed_review_verified_not_release_authority' };
  } catch {
    return fail('invalid_review');
  }
}

// Explicitly reject private or non-Ed25519 keys at operator key import.
export function importReviewPublicKey(pem: string): KeyObject {
  if (!pem.startsWith('-----BEGIN PUBLIC KEY-----')) throw new Error('review_public_key_required');
  const key = createPublicKey(pem);
  if (key.type !== 'public' || key.asymmetricKeyType !== 'ed25519') throw new Error('review_ed25519_required');
  return key;
}
