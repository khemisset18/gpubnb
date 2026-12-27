import { z } from 'zod';

export const COMPUTE_BATCH_CONNECTION = 'GPUBNB_COMPUTE_BATCH';
const MAX_ELEMENTS = 4096;
const MAX_INPUT = 1_000_000;
const vector = z.array(z.number().int().min(-MAX_INPUT).max(MAX_INPUT)).min(1).max(MAX_ELEMENTS);
export const computeBatchInput = z.object({
  operation: z.literal('vector-add-i32'), a: vector, b: vector,
}).strict().refine(value => value.a.length === value.b.length);
export const computeBatchJobInput = z.object({
  workspaceSlug: z.literal('compute'), batch: computeBatchInput, deadlineAt: z.string().datetime(),
}).strict();
export const computeBatchMetrics = z.object({
  operation: z.literal('vector-add-i32'), valuesJson: z.string().max(65536),
  elements: z.number().int().min(1).max(MAX_ELEMENTS), gpuMemoryBytes: z.number().int(),
  containerCleaned: z.literal(true), gpuQuiescent: z.literal(true),
}).strict();

type Gate = {
  NODE_ENV: string; SOLANA_CLUSTER: string; ALLOW_MAINNET: string; ESCROW_PROGRAM_ID: string;
  FREE_COMPUTE_PUBLIC_ENABLED?: string | undefined;
  STAGING_COMPUTE_MACHINE_ID?: string | undefined; STAGING_COMPUTE_IMAGE_DIGEST?: string | undefined;
};
export function computeStagingGate(config: Gate) {
  const machineId = config.STAGING_COMPUTE_MACHINE_ID;
  const digest = config.STAGING_COMPUTE_IMAGE_DIGEST;
  const environment = ['development', 'test'].includes(config.NODE_ENV)
    || (config.NODE_ENV === 'production' && config.FREE_COMPUTE_PUBLIC_ENABLED === 'true');
  if (!machineId || !digest || !/^sha256:[a-f0-9]{64}$/.test(digest)
      || !environment || config.SOLANA_CLUSTER !== 'devnet'
      || config.ALLOW_MAINNET !== 'false' || config.ESCROW_PROGRAM_ID !== 'NOT_DEPLOYED_YET') return null;
  return { machineId, digest };
}

export function acceptsComputeBatchResult(parameters: unknown, result: { gpuDetected: boolean; metrics?: unknown }): boolean {
  const payload = computeBatchJobInput.safeParse(parameters);
  const metrics = computeBatchMetrics.safeParse(result.metrics);
  if (!result.gpuDetected || !payload.success || !metrics.success) return false;
  const { a, b } = payload.data.batch;
  const { elements, gpuMemoryBytes, valuesJson } = metrics.data;
  if (elements !== a.length || gpuMemoryBytes !== elements * 12) return false;
  try {
    const values:unknown = JSON.parse(valuesJson);
    return Array.isArray(values) && values.length === elements
      && a.every((value, index) => values[index] === value + b[index]!);
  } catch {
    return false;
  }
}
