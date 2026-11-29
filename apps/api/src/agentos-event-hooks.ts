import { createHash } from 'node:crypto';
import type { Prisma, PrismaClient } from '@prisma/client';
import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import { z } from 'zod';
import { lockAgentosActor, type AgentosActor } from './agentos-access.js';
import { executeLocalSkill, localOperations, localSkillInput } from './agentos-local-engine.js';

type Authenticate = (req: FastifyRequest, reply: FastifyReply) => Promise<AgentosActor | undefined>;
type CanExecute = (tx: Prisma.TransactionClient, actor: AgentosActor) => Promise<boolean>;
const base = '/agentos/workspaces/:space/event-hooks';
const listParams = z.object({ space: z.literal('automation') }).strict();
const hookParams = listParams.extend({ id: z.string().cuid() });
const bodyLimit = { bodyLimit: 65536, config: { rateLimit: { max: 15, timeWindow: '1 minute' } } };
const createInput = z.object({
  title: z.string().trim().min(1).max(120), operation: z.enum(localOperations),
  maxRuns: z.number().int().min(1).max(100), authorizeLocalExecution: z.literal(true),
}).strict();
const deliveryInput = z.object({
  eventId: z.string().regex(/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/),
  text: z.string().max(8000).refine(text => !text.includes('\0')),
}).strict();
const stateInput = z.discriminatedUnion('action', [
  z.object({ action: z.literal('pause') }).strict(),
  z.object({ action: z.literal('resume'), authorizeLocalExecution: z.literal(true) }).strict(),
  z.object({ action: z.literal('cancel') }).strict(),
]);
const view = {
  id: true, title: true, operation: true, status: true, maxRuns: true, runCount: true, createdAt: true, updatedAt: true,
} satisfies Prisma.AgentosEventHookSelect;
const deliveryView = { eventId: true, output: true, executedAt: true } satisfies Prisma.AgentosEventDeliverySelect;
const scope = ({ ownerId, actorKey }: AgentosActor) => ({ ownerId, actorKey });
const maxHooks = 20;
const terminal = ['COMPLETED', 'CANCELLED'];

export function registerAgentosEventHooks(app: FastifyInstance, db: PrismaClient, account: Authenticate, canExecute: CanExecute) {
  app.get(base, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    if (!listParams.safeParse(req.params).success) return reply.code(404).send({ error: 'event_hook_not_found' });
    const hooks = await db.agentosEventHook.findMany({
      where: scope(actor), select: view, orderBy: [{ createdAt: 'desc' }, { id: 'desc' }], take: maxHooks,
    });
    return { hooks, maxHooks };
  });
  app.post(base, bodyLimit, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    if (!listParams.safeParse(req.params).success) return reply.code(404).send({ error: 'event_hook_not_found' });
    const input = createInput.safeParse(req.body);
    if (!input.success) return reply.code(400).send({ error: 'invalid_event_hook' });
    const { title, operation, maxRuns } = input.data;
    const result = await db.$transaction(async tx => {
      if (!await canExecute(tx, actor)) return { kind: 'denied' } as const;
      if (await tx.agentosEventHook.count({ where: { ownerId: actor.ownerId } }) >= maxHooks) {
        return { kind: 'quota' } as const;
      }
      const hook = await tx.agentosEventHook.create({
        data: { ...scope(actor), agentId: actor.agentId, title, operation, maxRuns }, select: view,
      });
      return { kind: 'ok', hook } as const;
    });
    if (result.kind === 'denied') return reply.code(403).send({ error: 'workspace_access_denied' });
    if (result.kind === 'quota') return reply.code(409).send({ error: 'event_hook_quota_reached' });
    return reply.code(201).send(result.hook);
  });
  app.post(base + '/:id/deliver', bodyLimit, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const params = hookParams.safeParse(req.params);
    if (!params.success) return reply.code(404).send({ error: 'event_hook_not_found' });
    const input = deliveryInput.safeParse(req.body);
    if (!input.success) return reply.code(400).send({ error: 'invalid_event_delivery' });
    const { id: hookId } = params.data;
    const { eventId, text } = input.data;
    const inputHash = createHash('sha256').update(JSON.stringify(text)).digest('hex');
    const result = await db.$transaction(async tx => {
      if (!await canExecute(tx, actor)) return { kind: 'denied' } as const;
      const hook = await tx.agentosEventHook.findFirst({ where: { ...scope(actor), id: hookId }, select: view });
      if (!hook) return { kind: 'missing' } as const;
      const key = { hookId, eventId };
      const previous = await tx.agentosEventDelivery.findUnique({
        where: { hookId_eventId: key }, select: { ...deliveryView, inputHash: true },
      });
      if (previous) {
        if (previous.inputHash !== inputHash) return { kind: 'conflict' } as const;
        const { inputHash: _discard, ...delivery } = previous;
        return { kind: 'ok', delivery, status: hook.status, duplicate: true } as const;
      }
      if (hook.status !== 'ACTIVE' || hook.runCount >= hook.maxRuns) return { kind: 'inactive' } as const;
      const spec = localSkillInput.safeParse({ operation: hook.operation, text });
      if (!spec.success) return { kind: 'inactive' } as const;
      const runCount = hook.runCount + 1;
      const status = runCount === hook.maxRuns ? 'COMPLETED' : 'ACTIVE';
      const delivery = await tx.agentosEventDelivery.create({
        data: { ...key, inputHash, output: executeLocalSkill(spec.data) }, select: deliveryView,
      });
      await tx.agentosEventHook.update({ where: { id: hookId }, data: { runCount, status } });
      return { kind: 'ok', delivery, status, duplicate: false } as const;
    });
    if (result.kind === 'denied') return reply.code(403).send({ error: 'workspace_access_denied' });
    if (result.kind === 'missing') return reply.code(404).send({ error: 'event_hook_not_found' });
    if (result.kind === 'conflict') return reply.code(409).send({ error: 'event_id_conflict' });
    if (result.kind === 'inactive') return reply.code(409).send({ error: 'event_hook_inactive' });
    return reply.code(result.duplicate ? 200 : 201).send({ ...result.delivery, status: result.status, duplicate: result.duplicate });
  });
  app.get(base + '/:id/runs', async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const params = hookParams.safeParse(req.params);
    if (!params.success) return reply.code(404).send({ error: 'event_hook_not_found' });
    const result = await db.agentosEventHook.findFirst({
      where: { ...scope(actor), id: params.data.id },
      select: { deliveries: { select: deliveryView, orderBy: [{ executedAt: 'desc' }, { eventId: 'asc' }], take: 100 } },
    });
    if (!result) return reply.code(404).send({ error: 'event_hook_not_found' });
    return { runs: result.deliveries };
  });
  app.post(base + '/:id/state', bodyLimit, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const params = hookParams.safeParse(req.params), input = stateInput.safeParse(req.body);
    if (!params.success) return reply.code(404).send({ error: 'event_hook_not_found' });
    if (!input.success) return reply.code(400).send({ error: 'invalid_event_hook_transition' });
    const spec = {
      pause: { from: ['ACTIVE'], to: 'PAUSED' },
      resume: { from: ['PAUSED'], to: 'ACTIVE' },
      cancel: { from: ['ACTIVE', 'PAUSED'], to: 'CANCELLED' },
    }[input.data.action];
    const id = params.data.id;
    const result = await db.$transaction(async tx => {
      const allowed = input.data.action === 'resume' ? await canExecute(tx, actor) : await lockAgentosActor(tx, actor, 'automation');
      if (!allowed) return null;
      return tx.agentosEventHook.updateMany({
        where: { ...scope(actor), id, status: { in: spec.from } }, data: { status: spec.to },
      });
    });
    if (!result) return reply.code(403).send({ error: 'workspace_access_denied' });
    if (result.count !== 1) return reply.code(404).send({ error: 'event_hook_transition_not_available' });
    return { status: spec.to };
  });
  app.delete(base + '/:id', bodyLimit, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const params = hookParams.safeParse(req.params);
    if (!params.success) return reply.code(404).send({ error: 'event_hook_not_found' });
    const id = params.data.id;
    const result = await db.$transaction(async tx => {
      if (!await lockAgentosActor(tx, actor, 'automation')) return null;
      return tx.agentosEventHook.deleteMany({ where: { ...scope(actor), id, status: { in: terminal } } });
    });
    if (!result) return reply.code(403).send({ error: 'workspace_access_denied' });
    if (result.count !== 1) return reply.code(404).send({ error: 'terminal_event_hook_not_found' });
    return { deleted: true };
  });
}
