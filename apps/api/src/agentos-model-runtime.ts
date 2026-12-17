import { Agent, request } from 'node:http';
import { performance } from 'node:perf_hooks';
import { z } from 'zod';

const modelIdentity = {
  id: z.string().regex(/^[a-z][a-z0-9-]{0,39}$/),
  label: z.string().trim().min(1).max(100),
  model: z.string().regex(/^[a-zA-Z0-9][a-zA-Z0-9._/:\-]{0,127}$/),
  revision: z.string().regex(/^[a-f0-9]{64}$/),
  port: z.number().int().min(1024).max(65535),
};
const modelProfile = z.discriminatedUnion('kind', [
  z.object({ ...modelIdentity, kind: z.literal('chat') }).strict(),
  z.object({
    ...modelIdentity, kind: z.literal('embedding'), dimensions: z.number().int().min(2).max(1536),
  }).strict(),
]);
export type AgentosModelProfile = z.infer<typeof modelProfile>;
type ChatProfile = Extract<AgentosModelProfile, {kind: 'chat'}>;
type EmbeddingProfile = Extract<AgentosModelProfile, {kind: 'embedding'}>;

export function parseAgentosModelProfiles(raw: string): AgentosModelProfile[] {
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    throw new Error('invalid_agentos_model_registry');
  }
  const result = z.array(modelProfile).max(8).safeParse(value);
  if (!result.success || new Set(result.data.map(profile => profile.id)).size !== result.data.length) {
    throw new Error('invalid_agentos_model_registry');
  }
  return result.data;
}

const maxResponseBytes = 131072;
const localAgent = new Agent({ keepAlive: false });
const chatReply = z.object({
  model: z.string(),
  choices: z.array(z.object({ message: z.object({ content: z.string().min(1).max(32768) }) })).length(1),
  usage: z.object({
    prompt_tokens: z.number().int().nonnegative(),
    completion_tokens: z.number().int().nonnegative(),
  }).optional(),
});
const embeddingReply = z.object({
  model: z.string(),
  data: z.array(z.object({ embedding: z.array(z.number().min(-1e6).max(1e6)).min(2).max(1536) })).length(1),
});

function postLocalModel(
  port: number, path: '/v1/chat/completions' | '/v1/embeddings', body: object,
): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const payload = JSON.stringify(body);
    const failure = () => reject(new Error('agentos_model_transport_failed'));
    // Literal loopback, fixed paths and a dedicated agent without proxy configuration.
    const req = request({
      hostname: '127.0.0.1', port, path, method: 'POST', agent: localAgent,
      signal: AbortSignal.timeout(30_000), maxHeaderSize: 8192,
      headers: {
        'content-type': 'application/json', accept: 'application/json',
        'accept-encoding': 'identity', 'content-length': Buffer.byteLength(payload),
      },
    }, res => {
      res.on('error', failure);
      res.on('aborted', failure);
      const contentType = res.headers['content-type']?.split(';')[0]?.trim().toLowerCase();
      const encoding = res.headers['content-encoding'];
      const length = res.headers['content-length'];
      if (res.statusCode !== 200 || contentType !== 'application/json'
        || (encoding && encoding !== 'identity')
        || (length !== undefined && (!/^\d+$/.test(length) || Number(length) > maxResponseBytes))) {
        failure();
        res.destroy();
        return;
      }
      const chunks: Buffer[] = [];
      let size = 0;
      res.on('data', (chunk: Buffer) => {
        size += chunk.length;
        if (size > maxResponseBytes) {
          failure();
          res.destroy();
          return;
        }
        chunks.push(chunk);
      });
      res.on('end', () => {
        try {
          resolve(JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(Buffer.concat(chunks))));
        } catch {
          failure();
        }
      });
    });
    req.on('error', failure);
    req.end(payload);
  });
}

export async function runAgentosInference(profile: ChatProfile, prompt: string, maxTokens: number, temperature: number) {
  const started = performance.now();
  const result = chatReply.parse(await postLocalModel(profile.port, '/v1/chat/completions', {
    model: profile.model, messages: [{ role: 'user', content: prompt }],
    max_tokens: maxTokens, temperature, n: 1, stream: false,
  }));
  if (result.model !== profile.model || (result.usage && result.usage.completion_tokens > maxTokens)) {
    throw new Error('agentos_model_identity_or_usage_mismatch');
  }
  return {
    text: result.choices[0]!.message.content,
    usage: result.usage ? {
      inputTokens: result.usage.prompt_tokens, outputTokens: result.usage.completion_tokens,
    } : null,
    latencyMs: Math.round(performance.now() - started),
  };
}

export async function embedAgentosText(profile: EmbeddingProfile, text: string): Promise<number[]> {
  const result = embeddingReply.parse(await postLocalModel(profile.port, '/v1/embeddings', {
    model: profile.model, input: text, encoding_format: 'float',
  }));
  const vector = result.data[0]!.embedding;
  if (result.model !== profile.model || vector.length !== profile.dimensions) {
    throw new Error('agentos_embedding_identity_or_dimensions_mismatch');
  }
  const norm = Math.hypot(...vector);
  if (norm === 0) throw new Error('agentos_embedding_zero_norm');
  return vector.map(component => component / norm);
}
