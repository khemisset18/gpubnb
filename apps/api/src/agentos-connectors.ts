import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto';
import { z } from 'zod';
import { parseReadEndpoints, providerBearerToken, type ReadEndpoint } from './agentos-read-engine.js';

export const connectorId = z.string().regex(/^[a-z][a-z0-9-]{0,39}$/);
export const connectorVersion = z.string().regex(/^[a-f0-9]{32}$/);
const field = z.string().regex(/^[A-Za-z][A-Za-z0-9_]{0,39}$/)
  .refine(name => name !== 'constructor' && name !== 'prototype');
const profileSchema = z.object({
  id: connectorId, label: z.string().trim().min(1).max(100), url: z.string().max(1000),
  fields: z.array(field).min(1).max(24).refine(fields => new Set(fields).size === fields.length),
}).strict();
export type ConnectorProfile = z.infer<typeof profileSchema>;
export const maxConnectorCredentials = 16;

export function parseConnectorProfiles(raw: string): ConnectorProfile[] {
  try {
    const list = z.array(profileSchema).max(maxConnectorCredentials).parse(JSON.parse(raw));
    parseReadEndpoints(JSON.stringify(list.map(({ id, label, url }) => ({ id, label, url, type: 'json' }))));
    return list;
  } catch {
    throw new Error('invalid_agentos_connector_registry');
  }
}

const keyId = z.string().regex(/^[a-z0-9][a-z0-9-]{0,31}$/);
const keyringSchema = z.object({
  active: keyId, keys: z.record(keyId, z.string().regex(/^[A-Za-z0-9+/]{43}=$/)),
}).strict();
export type ConnectorKeyring = { active: string; keys: ReadonlyMap<string, Buffer> };
export function parseConnectorKeyring(raw: string, required: boolean): ConnectorKeyring | null {
  if (!required && raw === '') return null;
  try {
    const config = keyringSchema.parse(JSON.parse(raw));
    const keys = new Map(Object.entries(config.keys).map(([id, encoded]) => {
      const key = Buffer.from(encoded, 'base64');
      if (key.length !== 32 || key.toString('base64') !== encoded) throw new Error();
      return [id, key] as const;
    }));
    if (keys.size > 4 || !keys.has(config.active)) throw new Error();
    return { active: config.active, keys };
  } catch {
    // Configuration parsing must never include encryption key text in startup logs.
    throw new Error('invalid_agentos_connector_keyring');
  }
}

type ConnectorBinding = {
  ownerId: string; endpointId: string; endpointUrl: string; projectionHash: string; version: string; keyId: string;
};
type SealedCredential = ConnectorBinding & {
  nonce: Uint8Array; tag: Uint8Array; ciphertext: Uint8Array;
};

function authenticatedData(binding: ConnectorBinding): Buffer {
  return Buffer.from(JSON.stringify([
    'agentos-connector-v1', binding.ownerId, binding.endpointId, binding.endpointUrl,
    binding.projectionHash, binding.version, binding.keyId,
  ]));
}

const hashFields = (profile: ConnectorProfile) =>
  createHash('sha256').update(JSON.stringify([...profile.fields].sort())).digest('hex');

export function sealConnectorToken(keyring: ConnectorKeyring, ownerId: string, profile: ConnectorProfile, token: string) {
  const binding = {
    ownerId, endpointId: profile.id, endpointUrl: profile.url, projectionHash: hashFields(profile),
    version: randomBytes(16).toString('hex'), keyId: keyring.active,
  };
  const nonce = randomBytes(12);
  const cipher = createCipheriv('aes-256-gcm', keyring.keys.get(keyring.active)!, nonce, { authTagLength: 16 });
  cipher.setAAD(authenticatedData(binding));
  const ciphertext = Buffer.concat([cipher.update(token, 'utf8'), cipher.final()]);
  return {
    ...binding, nonce: Uint8Array.from(nonce), ciphertext: Uint8Array.from(ciphertext), tag: Uint8Array.from(cipher.getAuthTag()),
  };
}

export function connectorCredentialUsable(
  keyring: ConnectorKeyring | null, profile: ConnectorProfile, binding: Pick<ConnectorBinding, 'endpointUrl' | 'projectionHash' | 'keyId'>,
) {
  return binding.endpointUrl === profile.url && binding.projectionHash === hashFields(profile)
    && keyring?.keys.has(binding.keyId) === true;
}

export function openConnectorToken(keyring: ConnectorKeyring, row: SealedCredential): string {
  const key = keyring.keys.get(row.keyId);
  if (!key) throw new Error('connector_credential_unavailable');
  const decipher = createDecipheriv('aes-256-gcm', key, row.nonce, { authTagLength: 16 });
  decipher.setAAD(authenticatedData(row));
  decipher.setAuthTag(row.tag);
  return providerBearerToken.parse(Buffer.concat([decipher.update(row.ciphertext), decipher.final()]).toString('utf8'));
}

export type ConnectorReader = (endpoint: ReadEndpoint, token: string) => Promise<{ text: string }>;

export function projectConnectorResponse(text: string, fields: readonly string[], token: string) {
  const source: unknown = JSON.parse(text);
  if (!source || typeof source !== 'object' || Array.isArray(source)) throw new Error('invalid_connector_response');
  const record = source as Record<string, unknown>;
  return Object.fromEntries(fields.map(name => {
    if (!Object.hasOwn(record, name)) throw new Error('invalid_connector_response');
    const value = record[name];
    if ((typeof value === 'string' && value.length <= 4096 && !value.includes(token))
      || (typeof value === 'number' && Number.isFinite(value)) || typeof value === 'boolean' || value === null) {
      return [name, value] as const;
    }
    throw new Error('invalid_connector_response');
  }));
}
