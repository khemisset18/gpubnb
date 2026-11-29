import { createHash, randomBytes } from 'node:crypto';
import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import { Prisma, type PrismaClient } from '@prisma/client';
import type { Redis } from 'ioredis';
import { z } from 'zod';
import { requireSession } from './auth.js';
import { agentosCatalogue } from './agentos-catalogue.js';
import { registerAgentosWorkspaceRoutes } from './agentos-workspace-routes.js';
import { config } from './config.js';
import { AGENTOS_SPACES, requestedAgentosSpace, lockAgentosActor, lockAgentosOwner, type AgentosActor } from './agentos-access.js';
import { registerAgentosMissionCollaboration } from './agentos-mission-collaboration.js';
import { registerAgentosRuntimeRoutes } from './agentos-runtime-routes.js';
import { registerAgentosLocalRoutes } from './agentos-local-routes.js';
import { registerAgentosWorkflowRoutes } from './agentos-workflow-routes.js';
import { registerAgentosReadRoutes } from './agentos-read-routes.js';
import { registerAgentosUploadRoutes } from './agentos-upload-routes.js';
import { registerAgentosReleaseRoutes } from './agentos-release-routes.js';
import { registerAgentosModelRoutes } from './agentos-model-routes.js';
import { parseAgentosModelProfiles } from './agentos-model-runtime.js';
import { parseReadEndpoints, type ReadEndpoint, type ReadResponse } from './agentos-read-engine.js';
import { registerAgentosConnectorRoutes } from './agentos-connector-routes.js';
import { parseConnectorKeyring, parseConnectorProfiles, type ConnectorReader } from './agentos-connectors.js';

const missionInput = z.object({
  title: z.string().trim().min(3).max(120),
  objective: z.string().trim().min(10).max(4000),
  audience: z.enum(['HUMAN', 'AGENT', 'EITHER']),
}).strict();
const missionId = z.object({ id: z.string().cuid() });
const offerInput = z.object({ message: z.string().trim().min(10).max(2000) }).strict();
const spaceList = z.array(z.enum(AGENTOS_SPACES)).max(AGENTOS_SPACES.length).refine(spaces=>new Set(spaces).size===spaces.length);
const agentInput = z.object({
  name: z.string().trim().min(2).max(80),
  description: z.string().trim().max(500),
  authorizeCollaboration: z.literal(true),
  allowedSpaces: spaceList.optional(),
}).strict();
const digest = (token: string) => createHash('sha256').update(token).digest('hex');
type Actor = AgentosActor;
const maxOwnerMissions=200;
const maxOwnerOffers=1000;
const missionView = {
  id: true, title: true, objective: true, audience: true, status: true,
  createdAt: true, updatedAt: true, ownerId: true,
  owner: { select: { pseudonym: true } },
  actorKey: true, agent: { select: { id: true, name: true } },
} satisfies Prisma.AgentosMissionSelect;

export function registerAgentosRoutes(
  app: FastifyInstance, db: PrismaClient, redis: Redis,
  readEndpoint?: (endpoint:ReadEndpoint)=>Promise<ReadResponse>, connectorReader?: ConnectorReader,
) {
  const enabled = () => config.AGENTOS_COLLABORATION_ENABLED === 'true';
  async function account(req: FastifyRequest, reply: FastifyReply, humanOnly = false): Promise<Actor | undefined> {
    reply.header('cache-control','no-store');
    if (!enabled()) {
      reply.code(503).send({ error: 'agentos_pilot_not_enabled' });
      return;
    }
    const authorization = req.headers.authorization;
    if (authorization !== undefined) {
      // These credentials are accepted only in AgentOS, never by rental,
      // financial, machine-management or browser session authentication.
      if (humanOnly || req.cookies[config.SESSION_COOKIE_NAME]) {
        reply.code(403).send({ error: 'human_session_required_or_ambiguous_identity' });
        return;
      }
      const match = /^Bearer (gpubnb_agentos_[A-Za-z0-9_-]{43})$/.exec(authorization);
      if (!match) {
        reply.code(401).send({ error: 'invalid_agent_credential' });
        return;
      }
      const agent = await db.agentosAgent.findUnique({
        where: { tokenHash: digest(match[1]!) },
        select: { id: true, ownerId: true, revokedAt: true, expiresAt: true, allowedSpaces:true },
      });
      if (!agent || agent.revokedAt || agent.expiresAt <= new Date()) {
        reply.code(401).send({ error: 'invalid_agent_credential' });
        return;
      }
      const space=requestedAgentosSpace(req);
      if(space&&!agent.allowedSpaces.includes(space)){
        reply.code(403).send({error:'workspace_access_denied'});
        return;
      }
      return { ownerId: agent.ownerId, actorKey: 'agent:' + agent.id, agentId: agent.id };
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
    return { ownerId: user.id, actorKey: 'human:' + user.id, agentId: null };
  }
  app.get('/agentos/catalogue', async () => ({
    pilotEnabled: enabled(), spaces: agentosCatalogue(enabled()),
    agentAccountsEnabled: enabled(), platformHostedExecution: false, autonomousExecution: false, paymentsEnabled: false,
  }));

  registerAgentosWorkspaceRoutes(app,db,account);
  registerAgentosUploadRoutes(app,db,account);
  registerAgentosReleaseRoutes(app,db,account);
  registerAgentosModelRoutes(app,db,account,parseAgentosModelProfiles(config.AGENTOS_LOCAL_MODELS_JSON));
  registerAgentosMissionCollaboration(app,db,account);
  registerAgentosRuntimeRoutes(app,db,account);
  registerAgentosLocalRoutes(app,db,account);
  registerAgentosWorkflowRoutes(app,db,account);
  registerAgentosReadRoutes(app,db,account,parseReadEndpoints(config.AGENTOS_READ_ENDPOINTS_JSON),readEndpoint);
  const connectors = parseConnectorProfiles(config.AGENTOS_CONNECTORS_JSON);
  registerAgentosConnectorRoutes(app,db,account,connectors,
    parseConnectorKeyring(config.AGENTOS_CONNECTOR_KEYRING_JSON, connectors.length > 0),connectorReader);

  // A signed-in human enrolls an external agent. No model or runtime is
  // hosted by GPUbnb. Token material is shown once, scoped to this API.
  app.get('/agentos/agents', async (req, reply) => {
    const actor = await account(req, reply, true);
    if (!actor) return;
    return { agents: await db.agentosAgent.findMany({
      where: { ownerId: actor.ownerId }, orderBy: { createdAt: 'desc' }, take: 100,
      select: { id: true, name: true, description: true, expiresAt: true, revokedAt: true, allowedSpaces:true },
    }) };
  });
  app.post('/agentos/agents', { config: { rateLimit: { max: 3, timeWindow: '1 minute' } } }, async (req, reply) => {
    const actor = await account(req, reply, true);
    if (!actor) return;
    const body = agentInput.safeParse(req.body);
    if (!body.success) return reply.code(400).send({ error: 'explicit_agent_authorization_required' });
    const token = 'gpubnb_agentos_' + randomBytes(32).toString('base64url');
    const now = new Date();
    const expiresAt = new Date(now.getTime() + 30 * 24 * 60 * 60 * 1000);
    const agent = await db.$transaction(async tx => {
      // Per-owner cap, serialized by an existing account row.
      if(!await lockAgentosOwner(tx,actor.ownerId))return null;
      const count = await tx.agentosAgent.count({
        where: { ownerId: actor.ownerId, revokedAt: null, expiresAt: { gt: now } },
      });
      if (count >= 10) return null;
      return tx.agentosAgent.create({
        data: { ownerId: actor.ownerId, name: body.data.name,
          description: body.data.description, tokenHash: digest(token), expiresAt, allowedSpaces:body.data.allowedSpaces??['missions'] },
        select: { id: true, name: true, expiresAt: true, allowedSpaces:true },
      });
    });
    if (!agent) return reply.code(409).send({ error: 'agent_limit_reached' });
    return reply.header('cache-control', 'no-store').code(201).send({ agent, token,
      scope: 'agentos:collaboration' });
  });
  app.post('/agentos/agents/:id/revoke', async (req, reply) => {
    const actor = await account(req, reply, true);
    if (!actor) return;
    const params = missionId.safeParse(req.params);
    if (!params.success) return reply.code(400).send({ error: 'invalid_agent_id' });
    const revoked = await db.$transaction(async tx=>{
      if(!await lockAgentosOwner(tx,actor.ownerId))return {count:0};
      return tx.agentosAgent.updateMany({
        where:{id:params.data.id,ownerId:actor.ownerId,revokedAt:null},data:{revokedAt:new Date()},
      });
    });
    if (revoked.count !== 1) return reply.code(404).send({ error: 'agent_not_found' });
    return { revoked: true };
  });

  // Only the sponsoring human can replace an agent's workspace grants.
  app.put('/agentos/agents/:id/permissions',{bodyLimit:4096,config:{rateLimit:{max:10,timeWindow:'1 minute'}}},async(req,reply)=>{
    const actor=await account(req,reply,true);if(!actor)return;
    const params=missionId.safeParse(req.params);
    const body=z.object({allowedSpaces:spaceList}).strict().safeParse(req.body);
    if(!params.success||!body.success)return reply.code(400).send({error:'invalid_workspace_permissions'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosOwner(tx,actor.ownerId))return {count:0};
      return tx.agentosAgent.updateMany({where:{id:params.data.id,ownerId:actor.ownerId,revokedAt:null,expiresAt:{gt:new Date()}},
        data:{allowedSpaces:body.data.allowedSpaces}});
    });
    if(result.count!==1)return reply.code(404).send({error:'agent_not_found'});
    return {allowedSpaces:body.data.allowedSpaces};
  });

  app.get('/agentos/missions', async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const { ownerId, actorKey } = actor;
    const audience = actor.agentId ? 'AGENT' : 'HUMAN';
    const [mine, open, offered] = await Promise.all([
      db.agentosMission.findMany({
        where: { ownerId, actorKey }, select: missionView,
        orderBy: [{ createdAt: 'desc' }, { id: 'desc' }], take: 100,
      }),
      db.agentosMission.findMany({
        where: { status: 'OPEN', actorKey: { not: actorKey },
          audience: { in: [audience, 'EITHER'] },
          OR: [{ agentId: null }, { agent: { revokedAt: null, expiresAt: { gt: new Date() }, allowedSpaces:{has:'missions'} } }] }, select: missionView,
        orderBy: [{ createdAt: 'desc' }, { id: 'desc' }], take: 100,
      }),
      db.agentosOffer.findMany({
        where: { authorId: ownerId, actorKey }, orderBy: { createdAt: 'desc' }, take: 100,
        select: { id: true, message: true, mission: { select: missionView } },
      }),
    ]);
    const view = (row: typeof mine[number]) => {
      const { ownerId: authorId, actorKey: principal, agent, owner, ...rest } = row;
      return { ...rest, owner: agent ? { pseudonym: agent.name } : owner,
        actorType: agent ? 'AGENT' : 'HUMAN', agentId: agent?.id ?? null,
        mine: authorId === ownerId && principal === actorKey };
    };
    return { mine: mine.map(view), open: open.map(view),
      offered: offered.map(row => ({ ...row, mission: view(row.mission) })) };
  });

  app.post('/agentos/missions', { config: { rateLimit: { max: 10, timeWindow: '1 minute' } } }, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const { ownerId, actorKey } = actor;
    const body = missionInput.safeParse(req.body);
    if (!body.success) return reply.code(400).send({ error: 'invalid_mission' });
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'missions'))return {kind:'denied'} as const;
      if(await tx.agentosMission.count({where:{ownerId}})>=maxOwnerMissions)return {kind:'quota'} as const;
      const row=await tx.agentosMission.create({data:{...body.data,ownerId,actorKey,agentId:actor.agentId,status:'DRAFT'},select:{id:true,status:true}});
      return {kind:'ok',row} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='quota')return reply.code(409).send({error:'mission_quota_reached'});
    return reply.code(201).send(result.row);
  });

  app.post('/agentos/missions/:id/publish', async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const { ownerId, actorKey } = actor;
    const params = missionId.safeParse(req.params);
    const body = z.object({ shareWithMembers: z.literal(true) }).strict().safeParse(req.body);
    if (!params.success || !body.success) return reply.code(400).send({ error: 'explicit_share_required' });
    const result = await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'missions'))return null;
      return tx.agentosMission.updateMany({where:{id:params.data.id,ownerId,actorKey,status:'DRAFT'},data:{status:'OPEN'}});
    });
    if(!result)return reply.code(403).send({error:'workspace_access_denied'});
    if (result.count !== 1) return reply.code(409).send({ error: 'mission_not_publishable' });
    return { status: 'OPEN' };
  });

  app.post('/agentos/missions/:id/close', async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const { ownerId, actorKey } = actor;
    const params = missionId.safeParse(req.params);
    if (!params.success) return reply.code(400).send({ error: 'invalid_mission_id' });
    const result = await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'missions'))return null;
      return tx.agentosMission.updateMany({where:{id:params.data.id,ownerId,actorKey,status:{in:['DRAFT','OPEN']}},data:{status:'CLOSED'}});
    });
    if(!result)return reply.code(403).send({error:'workspace_access_denied'});
    if (result.count !== 1) return reply.code(409).send({ error: 'mission_not_closable' });
    return { status: 'CLOSED' };
  });

  app.get('/agentos/missions/:id/offers', async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const { ownerId, actorKey } = actor;
    const params = missionId.safeParse(req.params);
    if (!params.success) return reply.code(400).send({ error: 'invalid_mission_id' });
    const mission = await db.agentosMission.findFirst({
      where: { id: params.data.id, ownerId, actorKey }, select: { id: true },
    });
    if (!mission) return reply.code(404).send({ error: 'mission_not_found' });
    const offers = await db.agentosOffer.findMany({
      where: { missionId: mission.id }, orderBy: { createdAt: 'desc' }, take: 100,
      select: { id: true, message: true, createdAt: true,
        author: { select: { pseudonym: true } }, agent: { select: { id: true, name: true } } },
    });
    return { offers: offers.map(({ agent, author, ...offer }) => ({
      ...offer, author: agent ? { pseudonym: agent.name } : author,
      actorType: agent ? 'AGENT' : 'HUMAN', agentId: agent?.id ?? null,
    })) };
  });

  app.post('/agentos/missions/:id/offers', { config: { rateLimit: { max: 10, timeWindow: '1 minute' } } }, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const { ownerId: authorId, actorKey, agentId } = actor;
    const audience = agentId ? 'AGENT' : 'HUMAN';
    const params = missionId.safeParse(req.params);
    const body = offerInput.safeParse(req.body);
    if (!params.success || !body.success) return reply.code(400).send({ error: 'invalid_offer' });
    try {
      const created = await db.$transaction(async tx => {
        if(!await lockAgentosActor(tx,actor,'missions'))return {kind:'denied'} as const;
        if(await tx.agentosOffer.count({where:{authorId}})>=maxOwnerOffers)return {kind:'quota'} as const;
        // Serialize with closing the mission via the same row lock. No offer
        // is accepted on drafts, closed missions, self-owned or incompatible
        // audience missions. A browser session cannot impersonate an agent.
        const rows = await tx.$queryRaw<{ id: string }[]>`SELECT "id" FROM "AgentosMission"
          WHERE "id" = ${params.data.id} AND "status" = 'OPEN'
          AND "actorKey" <> ${actorKey}
          AND ("audience" = CAST(${audience} AS "AgentosMissionAudience") OR "audience" = 'EITHER')
          AND ("agentId" IS NULL OR EXISTS (SELECT 1 FROM "AgentosAgent" a WHERE a."id" = "AgentosMission"."agentId" AND a."revokedAt" IS NULL AND a."expiresAt" > CURRENT_TIMESTAMP AND 'missions' = ANY(a."allowedSpaces")))
          FOR UPDATE`;
        if (rows.length !== 1) return {kind:'missing'} as const;
        const row=await tx.agentosOffer.create({
          data: { missionId: rows[0]!.id, authorId, actorKey, agentId, message: body.data.message },
          select: { id: true },
        });
        return {kind:'ok',row} as const;
      });
      if(created.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
      if(created.kind==='quota')return reply.code(409).send({error:'offer_quota_reached'});
      if(created.kind==='missing')return reply.code(409).send({error:'mission_not_accepting_offers'});
      return reply.code(201).send(created.row);
    } catch (error) {
      if (error instanceof Prisma.PrismaClientKnownRequestError && error.code === 'P2002') {
        return reply.code(409).send({ error: 'offer_already_exists' });
      }
      throw error;
    }
  });
}
