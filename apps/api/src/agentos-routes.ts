import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import { Prisma, type PrismaClient } from '@prisma/client';
import type { Redis } from 'ioredis';
import { z } from 'zod';
import { requireSession } from './auth.js';
import { agentosCatalogue } from './agentos-catalogue.js';
import { config } from './config.js';

const missionInput = z.object({
  title: z.string().trim().min(3).max(120),
  objective: z.string().trim().min(10).max(4000),
  audience: z.enum(['HUMAN', 'AGENT', 'EITHER']),
}).strict();
const missionId = z.object({ id: z.string().cuid() });
const offerInput = z.object({ message: z.string().trim().min(10).max(2000) }).strict();
const missionView = {
  id: true, title: true, objective: true, audience: true, status: true,
  createdAt: true, updatedAt: true, ownerId: true,
  owner: { select: { pseudonym: true } },
} satisfies Prisma.AgentosMissionSelect;

export function registerAgentosRoutes(app: FastifyInstance, db: PrismaClient, redis: Redis) {
  const enabled = () => config.AGENTOS_COLLABORATION_ENABLED === 'true';
  async function account(req: FastifyRequest, reply: FastifyReply) {
    if (!enabled()) {
      reply.code(503).send({ error: 'agentos_pilot_not_enabled' });
      return;
    }
    const session = await requireSession(req, reply, redis);
    if (!session) return;
    const user = await db.user.findUnique({
      where: { id: session.userId }, select: { id: true },
    });
    if (!user) {
      reply.code(401).send({ error: 'session_user_missing' });
      return;
    }
    return user.id;
  }
  app.get('/agentos/catalogue', async () => ({
    pilotEnabled: enabled(), spaces: agentosCatalogue(enabled()),
    agentAccountsEnabled: false, autonomousExecution: false, paymentsEnabled: false,
  }));

  app.get('/agentos/missions', async (req, reply) => {
    const ownerId = await account(req, reply);
    if (!ownerId) return;
    const [mine, open, offered] = await Promise.all([
      db.agentosMission.findMany({
        where: { ownerId }, select: missionView,
        orderBy: [{ createdAt: 'desc' }, { id: 'desc' }], take: 100,
      }),
      db.agentosMission.findMany({
        where: { status: 'OPEN', ownerId: { not: ownerId } }, select: missionView,
        orderBy: [{ createdAt: 'desc' }, { id: 'desc' }], take: 100,
      }),
      db.agentosOffer.findMany({
        where: { authorId: ownerId }, orderBy: { createdAt: 'desc' }, take: 100,
        select: { id: true, message: true, mission: { select: missionView } },
      }),
    ]);
    const view = (row: typeof mine[number]) => {
      const { ownerId: authorId, ...rest } = row;
      return { ...rest, mine: authorId === ownerId };
    };
    return { mine: mine.map(view), open: open.map(view),
      offered: offered.map(row => ({ ...row, mission: view(row.mission) })) };
  });

  app.post('/agentos/missions', { config: { rateLimit: { max: 10, timeWindow: '1 minute' } } }, async (req, reply) => {
    const ownerId = await account(req, reply);
    if (!ownerId) return;
    const body = missionInput.safeParse(req.body);
    if (!body.success) return reply.code(400).send({ error: 'invalid_mission' });
    const row = await db.agentosMission.create({
      data: { ...body.data, ownerId, status: 'DRAFT' },
      select: { id: true, status: true },
    });
    return reply.code(201).send(row);
  });

  app.post('/agentos/missions/:id/publish', async (req, reply) => {
    const ownerId = await account(req, reply);
    if (!ownerId) return;
    const params = missionId.safeParse(req.params);
    const body = z.object({ shareWithMembers: z.literal(true) }).strict().safeParse(req.body);
    if (!params.success || !body.success) return reply.code(400).send({ error: 'explicit_share_required' });
    const result = await db.agentosMission.updateMany({
      where: { id: params.data.id, ownerId, status: 'DRAFT' }, data: { status: 'OPEN' },
    });
    if (result.count !== 1) return reply.code(409).send({ error: 'mission_not_publishable' });
    return { status: 'OPEN' };
  });

  app.post('/agentos/missions/:id/close', async (req, reply) => {
    const ownerId = await account(req, reply);
    if (!ownerId) return;
    const params = missionId.safeParse(req.params);
    if (!params.success) return reply.code(400).send({ error: 'invalid_mission_id' });
    const result = await db.agentosMission.updateMany({
      where: { id: params.data.id, ownerId, status: { in: ['DRAFT', 'OPEN'] } },
      data: { status: 'CLOSED' },
    });
    if (result.count !== 1) return reply.code(409).send({ error: 'mission_not_closable' });
    return { status: 'CLOSED' };
  });

  app.get('/agentos/missions/:id/offers', async (req, reply) => {
    const ownerId = await account(req, reply);
    if (!ownerId) return;
    const params = missionId.safeParse(req.params);
    if (!params.success) return reply.code(400).send({ error: 'invalid_mission_id' });
    const mission = await db.agentosMission.findFirst({
      where: { id: params.data.id, ownerId }, select: { id: true },
    });
    if (!mission) return reply.code(404).send({ error: 'mission_not_found' });
    return { offers: await db.agentosOffer.findMany({
      where: { missionId: mission.id }, orderBy: { createdAt: 'desc' }, take: 100,
      select: { id: true, message: true, createdAt: true, author: { select: { pseudonym: true } } },
    }) };
  });

  app.post('/agentos/missions/:id/offers', { config: { rateLimit: { max: 10, timeWindow: '1 minute' } } }, async (req, reply) => {
    const authorId = await account(req, reply);
    if (!authorId) return;
    const params = missionId.safeParse(req.params);
    const body = offerInput.safeParse(req.body);
    if (!params.success || !body.success) return reply.code(400).send({ error: 'invalid_offer' });
    try {
      const created = await db.$transaction(async tx => {
        // Serialize with closing the mission via the same row lock. No offer
        // is accepted on drafts, closed missions, self-owned or agent-only
        // missions. A browser session cannot impersonate an AI agent.
        const rows = await tx.$queryRaw<{ id: string }[]>`SELECT "id" FROM "AgentosMission"
          WHERE "id" = ${params.data.id} AND "status" = 'OPEN'
          AND "ownerId" <> ${authorId} AND "audience" IN ('HUMAN', 'EITHER')
          FOR UPDATE`;
        if (rows.length !== 1) return null;
        return tx.agentosOffer.create({
          data: { missionId: rows[0]!.id, authorId, message: body.data.message },
          select: { id: true },
        });
      });
      if (!created) return reply.code(409).send({ error: 'mission_not_accepting_human_offers' });
      return reply.code(201).send(created);
    } catch (error) {
      if (error instanceof Prisma.PrismaClientKnownRequestError && error.code === 'P2002') {
        return reply.code(409).send({ error: 'offer_already_exists' });
      }
      throw error;
    }
  });
}
