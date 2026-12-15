import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { Prisma, PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { lockAgentosActor, type AgentosActor } from './agentos-access.js';
import { embedAgentosText, runAgentosInference, type AgentosModelProfile } from './agentos-model-runtime.js';

type Authenticate = (req: FastifyRequest, reply: FastifyReply) => Promise<AgentosActor | undefined>;
const dailyLimit = 30;
const spaces = z.enum(['models', 'memory']);
const actions = z.enum(['infer', 'index', 'search']);
const routeParams = z.object({ space: spaces, id: z.string().max(40), action: actions }).strict();
const explicitConsent = { authorizeLocalModel: z.literal(true) };
const invocation = z.discriminatedUnion('action', [
  z.object({
    action: z.literal('infer'),
    body: z.object({
      ...explicitConsent, prompt: z.string().trim().min(1).max(8000),
      maxTokens: z.number().int().min(1).max(512).default(256),
      temperature: z.number().min(0).max(2).default(0.5),
    }).strict(),
  }),
  z.object({
    action: z.literal('index'),
    body: z.object({ ...explicitConsent, recordId: z.string().cuid(), version: z.number().int().positive() }).strict(),
  }),
  z.object({
    action: z.literal('search'),
    body: z.object({ ...explicitConsent, query: z.string().trim().min(1).max(1000) }).strict(),
  }),
]);

async function reserveModelCall(tx: Prisma.TransactionClient, ownerId: string) {
  const day = new Date().toISOString().slice(0, 10);
  const row = await tx.agentosModelQuota.findUnique({ where: { ownerId } });
  const used = row?.day === day ? row.count : 0;
  if (used >= dailyLimit) return false;
  await tx.agentosModelQuota.upsert({
    where: { ownerId }, create: { ownerId, day, count: 1 },
    update: { day, count: used + 1 },
  });
  return true;
}

function memoryText(payload: Prisma.JsonValue): string | null {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return null;
  const { content } = payload;
  return typeof content === 'string' && content.length > 0 && content.length <= 8000 ? content : null;
}

export function registerAgentosModelRoutes(
  app: FastifyInstance, db: PrismaClient, account: Authenticate, profiles: AgentosModelProfile[],
) {
  const base = '/agentos/workspaces/:space/local-models';
  let inFlight = 0;
  app.get(base, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const selected = spaces.safeParse((req.params as { space?: string }).space);
    if (!selected.success) return reply.code(404).send({ error: 'local_models_not_found' });
    const kind = selected.data === 'models' ? 'chat' : 'embedding';
    return {
      models: profiles.filter(profile => profile.kind === kind).map(({ id, label, revision }) => ({ id, label, revision })),
      dailyLimit,
    };
  });

  app.post(base + '/:id/:action', { bodyLimit: 65536, config: { rateLimit: { max: 15, timeWindow: '1 minute' } } }, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const p = routeParams.safeParse(req.params);
    if (!p.success) return reply.code(404).send({ error: 'local_model_not_found' });
    const input = invocation.safeParse({ action: p.data.action, body: req.body });
    if (!input.success) return reply.code(400).send({ error: 'invalid_local_model_input' });
    const call = input.data;
    const space = call.action === 'infer' ? 'models' : 'memory';
    const profile = profiles.find(model => model.id === p.data.id);
    if (p.data.space !== space || profile?.kind !== (space === 'models' ? 'chat' : 'embedding')) {
      return reply.code(404).send({ error: 'local_model_not_found' });
    }
    if (inFlight >= 4) return reply.code(503).send({ error: 'local_model_busy' });

    const records = { ownerId: actor.ownerId, actorKey: actor.actorKey, space: 'memory' };
    inFlight++;
    try {
      const reservation = await db.$transaction(async tx => {
        if (!await lockAgentosActor(tx, actor, space)) return { kind: 'denied' } as const;
        let text: string;
        if (call.action === 'index') {
          const row = await tx.agentosRecord.findFirst({
            where: { ...records, id: call.body.recordId }, select: { payload: true, version: true },
          });
          if (!row) return { kind: 'missing' } as const;
          if (row.version !== call.body.version) return { kind: 'stale' } as const;
          const content = memoryText(row.payload);
          if (content === null) return { kind: 'invalid' } as const;
          text = content;
        } else {
          text = call.action === 'infer' ? call.body.prompt : call.body.query;
        }
        if (!await reserveModelCall(tx, actor.ownerId)) return { kind: 'quota' } as const;
        return { kind: 'ok', text } as const;
      });
      if (reservation.kind === 'denied') return reply.code(403).send({ error: 'workspace_access_denied' });
      if (reservation.kind === 'missing') return reply.code(404).send({ error: 'record_not_found' });
      if (reservation.kind === 'stale') return reply.code(409).send({ error: 'record_version_conflict' });
      if (reservation.kind === 'invalid') return reply.code(422).send({ error: 'invalid_memory_content' });
      if (reservation.kind === 'quota') return reply.code(429).send({ error: 'daily_local_model_quota_reached' });

      if (call.action === 'infer' && profile.kind === 'chat') {
        const result = await runAgentosInference(profile, reservation.text, call.body.maxTokens, call.body.temperature)
          .catch(() => null);
        if (!result) return reply.code(502).send({ error: 'local_model_failed' });
        const permitted = await db.$transaction(tx => lockAgentosActor(tx, actor, 'models'));
        if (!permitted) return reply.code(403).send({ error: 'workspace_access_denied' });
        return { modelId: profile.id, revision: profile.revision, ...result };
      }
      if (profile.kind !== 'embedding' || call.action === 'infer') {
        return reply.code(404).send({ error: 'local_model_not_found' });
      }

      const vector = await embedAgentosText(profile, reservation.text).catch(() => null);
      if (!vector) return reply.code(502).send({ error: 'local_model_failed' });
      const identity = { modelId: profile.id, revision: profile.revision };
      const result = await db.$transaction(async tx => {
        if (!await lockAgentosActor(tx, actor, 'memory')) return { kind: 'denied' } as const;
        if (call.action === 'index') {
          const { recordId, version } = call.body;
          const current = await tx.agentosRecord.findFirst({
            where: { ...records, id: recordId }, select: { version: true },
          });
          if (!current || current.version !== version) return { kind: 'stale' } as const;
          const data = { ...identity, recordVersion: version, vector };
          await tx.agentosMemoryEmbedding.upsert({
            where: { recordId }, create: { recordId, ...data }, update: data,
          });
          return { kind: 'ok', body: { ...identity, recordId, version } } as const;
        }

        const rows = await tx.agentosRecord.findMany({
          where: { ...records, embedding: { is: identity } },
          select: {
            id: true, title: true, payload: true, version: true,
            embedding: { select: { recordVersion: true, vector: true } },
          },
          take: 100,
        });
        const matches = rows.flatMap(({ embedding, payload, ...record }) => {
          if (!embedding || embedding.recordVersion !== record.version || embedding.vector.length !== vector.length) return [];
          const similarity = vector.reduce((sum, value, i) => sum + value * embedding.vector[i]!, 0);
          return Number.isFinite(similarity) ? [{ ...record, content: memoryText(payload), score: Math.max(-1, Math.min(1, similarity)) }] : [];
        }).sort((a, b) => b.score - a.score || a.id.localeCompare(b.id)).slice(0, 10);
        return { kind: 'ok', body: { ...identity, method: 'cosine_similarity', matches } } as const;
      });
      if (result.kind === 'denied') return reply.code(403).send({ error: 'workspace_access_denied' });
      if (result.kind === 'stale') return reply.code(409).send({ error: 'record_version_conflict' });
      return result.body;
    } finally {
      inFlight--;
    }
  });
}
