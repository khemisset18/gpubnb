import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { z } from 'zod';

// Server-side registry of what is qualified for each GPUbnb profile. It is the only
// source the admission authority trusts: nothing a provider or renter sends can add
// hardware, drivers, engines, images or licences to it. Every entry names the
// evidence that qualified it, stored by SHA-256 next to the registry; a registry
// that is missing, malformed or cites absent evidence is rejected as a whole and the
// authority then refuses every admission (default deny).

export const ADMISSION_PROFILES = ['OPEN', 'LICENSED', 'EXPERIMENTAL'] as const;
export type AdmissionProfileName = typeof ADMISSION_PROFILES[number];

const id = z.string().regex(/^[a-z0-9][a-z0-9._-]{0,63}$/);
const sha256 = z.string().regex(/^[a-f0-9]{64}$/);
const evidence = z.object({ sha256, uri: z.string().min(1).max(500) }).strict();
const text = z.string().min(1).max(160);

const hardware = z.object({ id, vendor: text, model: text, minVramMiB: z.number().int().positive(), evidence }).strict();
const driver = z.object({ id, vendor: text, version: z.string().regex(/^[0-9A-Za-z.+_-]{1,40}$/), hardware: z.array(id).min(1), evidence }).strict();
const engine = z.object({
  id, workspace: z.string().regex(/^[a-z0-9][a-z0-9-]{0,63}$/), version: z.string().min(1).max(80),
  hardware: z.array(id).min(1), drivers: z.array(id).min(1), evidence,
}).strict();
const grant = z.object({
  component: text, licensor: text, scopes: z.array(z.enum(['commercial-hosting', 'redistribution', 'evaluation'])).min(1),
  expiresAt: z.string().datetime(), evidence,
}).strict();
const image = z.object({
  id, workspace: z.string().regex(/^[a-z0-9][a-z0-9-]{0,63}$/), engine: id,
  digest: z.string().regex(/^sha256:[a-f0-9]{64}$/),
  licences: z.object({ policy: z.enum(['open', 'licensed', 'evaluation']), report: evidence, grants: z.array(grant) }).strict(),
  evidence,
}).strict();
const profile = z.object({
  commercial: z.boolean(),
  hardware: z.array(hardware), drivers: z.array(driver), engines: z.array(engine), images: z.array(image),
}).strict();
// Zero Royalty commercial offer. When it is present, a paid booking is admitted only on
// the OPEN profile (Licensed and Experimental are disabled for paid bookings, with no
// fallback) and only for an exact combination listed here: hardware, firmware, driver,
// system, engine, image, AI models, codecs, virtualisation mode and usage, each with
// its digest and the rights decision that qualified it. A rights decision is the
// APPROVED entry of the component in compliance/license-registry.json (cited by the
// digest of that registry) with its evidence and the date it must be reviewed again;
// past that date the component, and every combination using it, is refused.
const componentId = z.string().regex(/^[a-z0-9][a-z0-9+._:@/-]{0,159}$/);
const rights = z.object({
  status: z.literal('APPROVED'), registrySha256: sha256, reviewBy: z.string().datetime(), evidence,
}).strict();
const component = z.object({ component: componentId, digest: z.string().regex(/^sha256:[a-f0-9]{64}$/), rights }).strict();
const combination = z.object({
  id, hardware: id, driver: id, engine: id, image: id,
  firmware: z.array(component).max(32), system: component,
  models: z.array(component).max(16), codecs: z.array(component).max(32),
  virtualisation: z.enum(['container', 'kvm-vfio']),
  usage: z.literal('commercial-rental'),
  // Rights profile of the firmware (compliance/open-policy.json). OPEN_ZERO_ROYALTY_FW_R1
  // also admits firmware that is free and redistributable but not modifiable; every other
  // component of the combination is always judged by the strict profile.
  profile: z.enum(['OPEN_ZERO_ROYALTY', 'OPEN_ZERO_ROYALTY_FW_R1']).default('OPEN_ZERO_ROYALTY'),
  evidence,
}).strict();
const offer = z.object({
  mode: z.literal('zero-royalty'),
  combinations: z.array(combination),
}).strict();
const registrySchema = z.object({
  schema: z.literal(1),
  profiles: z.object({ OPEN: profile, LICENSED: profile, EXPERIMENTAL: profile }).strict(),
  // A revocation names a profile entry, a combination or a component of a combination.
  revocations: z.array(z.object({ id: componentId, reason: text, evidence }).strict()),
  offer: offer.optional(),
}).strict();

export type AdmissionRegistry = z.infer<typeof registrySchema>;
export type ProfileRegistry = AdmissionRegistry['profiles'][AdmissionProfileName];
export type ZeroRoyaltyCombination = NonNullable<AdmissionRegistry['offer']>['combinations'][number];
export const combinationComponents = (item: ZeroRoyaltyCombination) => [...item.firmware, item.system, ...item.models, ...item.codecs];
export type LoadedAdmissionRegistry = {
  registry: AdmissionRegistry;
  sha256: string;
  // Set when the file could not be trusted; the authority then denies everything.
  invalid: string | null;
};

const emptyProfile = (commercial: boolean): ProfileRegistry => ({ commercial, hardware: [], drivers: [], engines: [], images: [] });
export const EMPTY_REGISTRY: AdmissionRegistry = Object.freeze({
  schema: 1,
  profiles: { OPEN: emptyProfile(true), LICENSED: emptyProfile(true), EXPERIMENTAL: emptyProfile(false) },
  revocations: [],
}) as AdmissionRegistry;

function evidenceOf(registry: AdmissionRegistry) {
  const items: { sha256: string; uri: string }[] = registry.revocations.map(entry => entry.evidence);
  for (const name of ADMISSION_PROFILES) {
    const p = registry.profiles[name];
    for (const entry of [...p.hardware, ...p.drivers, ...p.engines]) items.push(entry.evidence);
    for (const entry of p.images) items.push(entry.evidence, entry.licences.report, ...entry.licences.grants.map(item => item.evidence));
  }
  for (const item of registry.offer?.combinations ?? []) items.push(item.evidence, ...combinationComponents(item).map(entry => entry.rights.evidence));
  return items;
}

function crossReferences(registry: AdmissionRegistry): string | null {
  if (registry.profiles.EXPERIMENTAL.commercial) return 'experimental_profile_cannot_be_commercial';
  for (const name of ADMISSION_PROFILES) {
    const p = registry.profiles[name];
    const ids = [...p.hardware, ...p.drivers, ...p.engines, ...p.images].map(entry => entry.id);
    if (new Set(ids).size !== ids.length) return `duplicate_id_in_${name}`;
    const hw = new Set(p.hardware.map(entry => entry.id));
    const drv = new Set(p.drivers.map(entry => entry.id));
    const eng = new Map(p.engines.map(entry => [entry.id, entry]));
    if (p.drivers.some(entry => entry.hardware.some(item => !hw.has(item)))) return `driver_references_unknown_hardware_in_${name}`;
    if (p.engines.some(entry => entry.hardware.some(item => !hw.has(item)) || entry.drivers.some(item => !drv.has(item)))) return `engine_references_unknown_entry_in_${name}`;
    for (const item of p.images) {
      const parent = eng.get(item.engine);
      if (!parent || parent.workspace !== item.workspace) return `image_references_unknown_engine_in_${name}`;
      if (name === 'OPEN' && (item.licences.policy !== 'open' || item.licences.grants.length)) return 'open_image_requires_open_licences_only';
      if (name === 'LICENSED' && item.licences.policy === 'evaluation') return 'licensed_image_cannot_use_evaluation_licences';
      if (name !== 'EXPERIMENTAL' && item.licences.grants.some(entry => !entry.scopes.includes('commercial-hosting'))) return `grant_without_commercial_hosting_in_${name}`;
    }
  }
  if (registry.offer) {
    // A Zero Royalty combination may only name OPEN entries, and an OPEN image it names
    // must carry no licence grant: a paid authorisation is exactly what the offer excludes.
    const open = registry.profiles.OPEN;
    const ids = registry.offer.combinations.map(item => item.id);
    if (new Set(ids).size !== ids.length) return 'duplicate_combination_id';
    for (const item of registry.offer.combinations) {
      const image = open.images.find(entry => entry.id === item.image);
      const engine = open.engines.find(entry => entry.id === item.engine);
      const driver = open.drivers.find(entry => entry.id === item.driver);
      if (!open.hardware.some(entry => entry.id === item.hardware) || !driver || !engine || !image) return 'combination_references_entry_outside_open';
      if (!driver.hardware.includes(item.hardware) || !engine.hardware.includes(item.hardware) || !engine.drivers.includes(item.driver) || image.engine !== item.engine) return 'combination_entries_do_not_match';
      if (image.licences.policy !== 'open' || image.licences.grants.length) return 'combination_image_requires_open_licences_only';
      const parts = combinationComponents(item).map(entry => entry.component);
      if (new Set(parts).size !== parts.length) return 'duplicate_component_in_combination';
    }
  }
  return null;
}

export function parseAdmissionRegistry(bytes: Buffer, evidenceDir: string | null): LoadedAdmissionRegistry {
  const digest = createHash('sha256').update(bytes).digest('hex');
  const reject = (invalid: string): LoadedAdmissionRegistry => ({ registry: EMPTY_REGISTRY, sha256: digest, invalid });
  let registry: AdmissionRegistry;
  try {
    const parsed = registrySchema.safeParse(JSON.parse(bytes.toString('utf8')));
    if (!parsed.success) return reject('registry_schema_invalid');
    registry = parsed.data;
  } catch {
    return reject('registry_not_json');
  }
  const references = crossReferences(registry);
  if (references) return reject(references);
  if (evidenceDir) {
    for (const item of evidenceOf(registry)) {
      const path = join(evidenceDir, `${item.sha256}`);
      if (!existsSync(path) || createHash('sha256').update(readFileSync(path)).digest('hex') !== item.sha256) return reject(`evidence_missing:${item.sha256}`);
    }
  }
  return { registry, sha256: digest, invalid: null };
}

export function loadAdmissionRegistry(path: string): LoadedAdmissionRegistry {
  if (!existsSync(path)) return { registry: EMPTY_REGISTRY, sha256: '0'.repeat(64), invalid: 'registry_missing' };
  return parseAdmissionRegistry(readFileSync(path), join(dirname(path), 'evidence'));
}
