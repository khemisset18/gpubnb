import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { Prisma, PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { lockAgentosActor, type AgentosActor } from './agentos-access.js';
import { agentosReadDailyLimit, reserveAgentosRead } from './agentos-read-routes.js';
import { providerBearerToken, readApprovedConnector } from './agentos-read-engine.js';
import {
  connectorCredentialUsable, connectorId, connectorVersion, maxConnectorCredentials, openConnectorToken,
  projectConnectorResponse, sealConnectorToken, type ConnectorKeyring, type ConnectorProfile, type ConnectorReader,
} from './agentos-connectors.js';

type Authenticate = (req: FastifyRequest, reply: FastifyReply, humanOnly?: boolean) => Promise<AgentosActor | undefined>;
const base = '/agentos/workspaces/:space/connectors';
const listParams = z.object({ space: z.literal('tools') }).strict();
const path = listParams.extend({ id: connectorId });
const grantPath = path.extend({ agentId: z.string().cuid() });
const credentialInput = z.object({
  token: providerBearerToken, version: connectorVersion.nullable(), authorizeCredentialUse: z.literal(true),
}).strict();
const versionInput = z.object({ version: connectorVersion }).strict();
const grantInput = versionInput.extend({
  agentId: z.string().cuid(), minutes: z.number().int().min(1).max(60), authorizeReadOnly: z.literal(true),
});
const readInput = z.object({ authorizeRead: z.literal(true) }).strict();
const mutationOptions = { bodyLimit: 4096, config: { rateLimit: { max: 12, timeWindow: '1 minute' } } };
const readOptions = { bodyLimit: 1024, config: { rateLimit: { max: 5, timeWindow: '1 minute' } } };
const credentialStatus = {
  endpointId: true, endpointUrl: true, projectionHash: true, keyId: true, version: true, updatedAt: true,
} satisfies Prisma.AgentosConnectorCredentialSelect;
const maxGrantsPerConnector = 10;

export function registerAgentosConnectorRoutes(
  app: FastifyInstance, db: PrismaClient, account: Authenticate, profiles: readonly ConnectorProfile[],
  keyring: ConnectorKeyring | null, reader: ConnectorReader = readApprovedConnector,
) {
  const approved = new Map(profiles.map(profile => [profile.id, profile]));
  let inFlight = 0;
  app.get(base, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    if (!listParams.safeParse(req.params).success) return reply.code(404).send({ error: 'connector_not_found' });
    const now = new Date();
    const rows = await db.agentosConnectorCredential.findMany({
      where: { ownerId: actor.ownerId }, take: maxConnectorCredentials,
      select: {
        ...credentialStatus, grants: {
          where: { expiresAt: { gt: now }, ...(actor.agentId ? { agentId: actor.agentId } : {}),
            agent: { expiresAt: { gt: now }, revokedAt: null, allowedSpaces: { has: 'tools' } } },
          select: { agentId: true, expiresAt: true, agent: { select: { name: true } } },
        },
      },
    });
    const byId = new Map(rows.map(row => [row.endpointId, row]));
    return {
      dailyLimit: agentosReadDailyLimit,
      connectors: profiles.flatMap(profile => {
        const row = byId.get(profile.id);
        const ready = row !== undefined && connectorCredentialUsable(keyring, profile, row);
        if (actor.agentId && (!ready || !row?.grants.length)) return [];
        const summary = { id: profile.id, label: profile.label, url: profile.url, fields: profile.fields };
        return [actor.agentId ? summary : { ...summary, credential: row ?
          { ready, version: row.version, updatedAt: row.updatedAt, grants: row.grants } : null }];
      }),
      ...(actor.agentId ? {} : {
        retired: rows.filter(row => !approved.has(row.endpointId)).map(({ endpointId, version }) => ({ id: endpointId, version })),
      }),
    };
  });

  app.put(base + '/:id/credential', mutationOptions, async (req, reply) => {
    const actor = await account(req, reply, true);
    if (!actor) return;
    const params = path.safeParse(req.params), input = credentialInput.safeParse(req.body);
    if (!params.success) return reply.code(404).send({ error: 'connector_not_found' });
    const profile = approved.get(params.data.id);
    if (!profile || !keyring) return reply.code(404).send({ error: 'connector_not_found' });
    if (!input.success) return reply.code(400).send({ error: 'invalid_connector_credential' });
    const scope = { ownerId: actor.ownerId, endpointId: profile.id };
    const result = await db.$transaction(async tx => {
      if (!await lockAgentosActor(tx, actor, 'tools')) return { kind: 'denied' } as const;
      const current = await tx.agentosConnectorCredential.findUnique({ where: { ownerId_endpointId: scope }, select: { version: true } });
      if ((current?.version ?? null) !== input.data.version) return { kind: 'stale' } as const;
      if (!current && await tx.agentosConnectorCredential.count({ where: { ownerId: actor.ownerId } }) >= maxConnectorCredentials) {
        return { kind: 'quota' } as const;
      }
      const { ownerId, endpointId, ...secret } = sealConnectorToken(keyring, actor.ownerId, profile, input.data.token);
      const row = await tx.agentosConnectorCredential.upsert({
        where: { ownerId_endpointId: scope }, create: { ownerId, endpointId, ...secret }, update: secret,
        select: { version: true, updatedAt: true },
      });
      await tx.agentosConnectorGrant.deleteMany({ where: scope });
      return { kind: 'ok', row } as const;
    });
    if (result.kind === 'denied') return reply.code(403).send({ error: 'workspace_access_denied' });
    if (result.kind === 'stale') return reply.code(409).send({ error: 'connector_credential_changed' });
    if (result.kind === 'quota') return reply.code(409).send({ error: 'connector_credential_quota' });
    return { ...result.row, ready: true };
  });

  app.delete(base + '/:id/credential', mutationOptions, async (req, reply) => {
    const actor = await account(req, reply, true);
    if (!actor) return;
    const params = path.safeParse(req.params), input = versionInput.safeParse(req.body);
    if (!params.success) return reply.code(404).send({ error: 'connector_not_found' });
    if (!input.success) return reply.code(400).send({ error: 'invalid_connector_credential_version' });
    const result = await db.$transaction(async tx => {
      if (!await lockAgentosActor(tx, actor, 'tools')) return null;
      return tx.agentosConnectorCredential.deleteMany({
        where: { ownerId: actor.ownerId, endpointId: params.data.id, version: input.data.version },
      });
    });
    if (!result) return reply.code(403).send({ error: 'workspace_access_denied' });
    if (!result.count) return reply.code(409).send({ error: 'connector_credential_changed' });
    return { deleted: true };
  });

  app.post(base + '/:id/grants', mutationOptions, async (req, reply) => {
    const actor = await account(req, reply, true);
    if (!actor) return;
    const params = path.safeParse(req.params), input = grantInput.safeParse(req.body);
    if (!params.success) return reply.code(404).send({ error: 'connector_not_found' });
    const profile = approved.get(params.data.id);
    if (!profile) return reply.code(404).send({ error: 'connector_not_found' });
    if (!input.success) return reply.code(400).send({ error: 'invalid_connector_grant' });
    const { agentId, minutes, version } = input.data;
    const scope = { ownerId: actor.ownerId, endpointId: profile.id };
    const result = await db.$transaction(async tx => {
      if (!await lockAgentosActor(tx, actor, 'tools')) return { kind: 'denied' } as const;
      const credential = await tx.agentosConnectorCredential.findUnique({ where: { ownerId_endpointId: scope }, select: credentialStatus });
      if (!credential || credential.version !== version || !connectorCredentialUsable(keyring, profile, credential)) {
        return { kind: 'stale' } as const;
      }
      const now = new Date();
      const agent = await tx.agentosAgent.findFirst({
        where: { id: agentId, ownerId: actor.ownerId, expiresAt: { gt: now }, revokedAt: null, allowedSpaces: { has: 'tools' } },
        select: { expiresAt: true },
      });
      if (!agent) return { kind: 'missing' } as const;
      const unique = { ...scope, agentId };
      await tx.agentosConnectorGrant.deleteMany({ where: { ...scope, expiresAt: { lte: now } } });
      const prior = await tx.agentosConnectorGrant.findUnique({ where: { ownerId_endpointId_agentId: unique }, select: { agentId: true } });
      if (!prior && await tx.agentosConnectorGrant.count({ where: scope }) >= maxGrantsPerConnector) return { kind: 'quota' } as const;
      const expiresAt = new Date(Math.min(now.getTime() + minutes * 60_000, agent.expiresAt.getTime()));
      await tx.agentosConnectorGrant.upsert({
        where: { ownerId_endpointId_agentId: unique }, create: { ...unique, expiresAt }, update: { expiresAt },
      });
      return { kind: 'ok', expiresAt } as const;
    });
    if (result.kind === 'denied') return reply.code(403).send({ error: 'workspace_access_denied' });
    if (result.kind === 'stale') return reply.code(409).send({ error: 'connector_credential_changed' });
    if (result.kind === 'missing') return reply.code(404).send({ error: 'connector_agent_not_found' });
    if (result.kind === 'quota') return reply.code(409).send({ error: 'connector_grant_quota' });
    return { agentId, expiresAt: result.expiresAt };
  });

  app.delete(base + '/:id/grants/:agentId', mutationOptions, async (req, reply) => {
    const actor = await account(req, reply, true);
    if (!actor) return;
    const params = grantPath.safeParse(req.params);
    if (!params.success) return reply.code(404).send({ error: 'connector_grant_not_found' });
    const result = await db.$transaction(async tx => {
      if (!await lockAgentosActor(tx, actor, 'tools')) return null;
      return tx.agentosConnectorGrant.deleteMany({
        where: { ownerId: actor.ownerId, endpointId: params.data.id, agentId: params.data.agentId },
      });
    });
    if (!result) return reply.code(403).send({ error: 'workspace_access_denied' });
    if (!result.count) return reply.code(404).send({ error: 'connector_grant_not_found' });
    return { revoked: true };
  });

  app.post(base + '/:id/read', readOptions, async (req, reply) => {
    const actor = await account(req, reply);
    if (!actor) return;
    const params = path.safeParse(req.params);
    if (!params.success) return reply.code(404).send({ error: 'connector_not_found' });
    const profile = approved.get(params.data.id);
    if (!profile || !keyring) return reply.code(404).send({ error: 'connector_not_found' });
    if (!readInput.safeParse(req.body).success) return reply.code(400).send({ error: 'explicit_read_required' });
    if (inFlight >= 4) return reply.code(503).send({ error: 'connector_busy' });
    inFlight++;
    try {
      const reservation = await db.$transaction(async tx => {
        if (!await lockAgentosActor(tx, actor, 'tools')) return { kind: 'denied' } as const;
        const grant = actor.agentId ? { grants: { some: { agentId: actor.agentId, expiresAt: { gt: new Date() } } } } : {};
        const row = await tx.agentosConnectorCredential.findFirst({ where: {
          ownerId: actor.ownerId, endpointId: profile.id, ...grant,
        } });
        if (!row || !connectorCredentialUsable(keyring, profile, row)) return { kind: 'missing' } as const;
        let token: string;
        try { token = openConnectorToken(keyring, row); }
        catch { return { kind: 'missing' } as const; }
        if (!await reserveAgentosRead(tx, actor.ownerId)) return { kind: 'quota' } as const;
        return { kind: 'ok', token } as const;
      });
      if (reservation.kind === 'denied') return reply.code(403).send({ error: 'workspace_access_denied' });
      if (reservation.kind === 'missing') return reply.code(404).send({ error: 'connector_credential_unavailable' });
      if (reservation.kind === 'quota') return reply.code(429).send({ error: 'daily_read_quota_reached' });
      try {
        const { text } = await reader({ id: profile.id, label: profile.label, url: profile.url, type: 'json' }, reservation.token);
        return { connectorId: profile.id, values: projectConnectorResponse(text, profile.fields, reservation.token), fetchedAt: new Date() };
      } catch {
        return reply.code(502).send({ error: 'connector_read_failed' });
      }
    } finally {
      inFlight--;
    }
  });
}
