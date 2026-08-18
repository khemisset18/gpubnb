import { ModerationStatus, WorkspaceSessionStatus, type PrismaClient } from '@prisma/client';
import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { Redis } from 'ioredis';
import { z } from 'zod';

import { requireSession } from './auth.js';
import { recordSecurityFailure, verifyAgentRequestV2 } from './security.js';
import {
  buildRentalResourceAuthority,
  releaseRentalResourceAuthority,
} from './rental-resource-authority.js';
import { loadP2pRendezvousRuntime } from './p2p-rendezvous-runtime.js';
import { getOrIssueP2pTicket, publishP2pAdvertisement } from './p2p-rendezvous-store.js';

const machineParamsSchema = z.object({ machineId: z.string().cuid() });
const sessionParamsSchema = machineParamsSchema.extend({ sessionId: z.string().cuid() });
const releaseBodySchema = z.object({
  leases: z.array(z.object({
    resourceId: z.string().min(8).max(191),
    holderId: z.string().min(8).max(191),
    leaseId: z.string().min(8).max(191),
    fencingToken: z.string().regex(/^[1-9]\d{0,18}$/),
  }).strict()).min(1).max(16),
}).strict();
const p2pAdvertisementSchema=z.object({
  ephemeralKeyBase58:z.string().min(32).max(64).regex(/^[1-9A-HJ-NP-Za-km-z]+$/),
  candidates:z.array(z.object({
    kind:z.enum(['HOST','SERVER_REFLEXIVE','RELAY']),endpoint:z.string().min(3).max(255),
    priority:z.number().int().min(1).max(0xffff_ffff),
  }).strict()).max(12),
}).strict();
const p2pSessionParamsSchema=z.object({sessionId:z.string().cuid()});
const p2pAgentParamsSchema=p2pSessionParamsSchema.extend({machineId:z.string().cuid()});
const p2pLiveStatuses=[WorkspaceSessionStatus.READY,WorkspaceSessionStatus.RUNNING] as const;

async function authenticateAgent(
  db: PrismaClient,
  redis: Redis,
  machineId: string,
  request: FastifyRequest,
  routePath: string,
): Promise<boolean> {
  const machine = await db.machine.findUnique({
    where: { id: machineId },
    select: { agentPublicKey: true, keyRevokedAt: true, moderationStatus: true },
  });
  if (!machine || machine.keyRevokedAt || machine.moderationStatus !== ModerationStatus.CLEAR) {
    return false;
  }
  const rawBody = request.rawBody ?? Buffer.alloc(0);
  const valid = await verifyAgentRequestV2(
    redis,
    machineId,
    machine.agentPublicKey,
    request.method,
    routePath,
    rawBody,
    {
      timestamp: request.headers['x-agent-timestamp'],
      nonce: request.headers['x-agent-nonce'],
      bodySha256: request.headers['x-agent-body-sha256'],
      signature: request.headers['x-agent-signature-v2'],
      version: request.headers['x-agent-signature-version'],
    },
  );
  if (!valid) await recordSecurityFailure(redis, `agent-v2:${machineId}`, 4);
  return valid;
}

export function registerRentalResourceAuthorityRoutes(
  app: FastifyInstance,
  db: PrismaClient,
  redis: Redis,
): void {
  const p2pRuntime=loadP2pRendezvousRuntime();

  async function authorityFor(machineId:string,sessionId:string){
    const authority=await buildRentalResourceAuthority(db,redis,machineId);
    const session=authority.sessions.find(item=>item.sessionId===sessionId);
    if(!session)throw new Error('p2p_rental_authority_missing');
    if(session.blockedReason)throw new Error(session.blockedReason);
    const primary=session.resources[0]?.lease;
    if(!primary)throw new Error('p2p_rental_lease_missing');
    return {sessionId,machineId,leaseId:primary.leaseId,fencingToken:primary.fencingToken};
  }

  function unavailable(reply:FastifyReply){
    return reply.code(404).send({error:'p2p_rendezvous_disabled'});
  }

  async function renterAuthority(request:FastifyRequest,reply:FastifyReply,sessionId:string){
    const auth=await requireSession(request,reply,redis);if(!auth)return null;
    const row=await db.workspaceSession.findFirst({
      where:{id:sessionId,renterId:auth.userId,status:{in:[...p2pLiveStatuses]},expiresAt:{gt:new Date()}},
      select:{machineId:true},
    });
    if(!row){reply.code(404).send({error:'p2p_session_not_found'});return null;}
    return authorityFor(row.machineId,sessionId);
  }

  app.post('/agent/p2p/:machineId/sessions/:sessionId/advertisement',async(request,reply)=>{
    if(!p2pRuntime)return unavailable(reply);
    const {machineId,sessionId}=p2pAgentParamsSchema.parse(request.params);
    const route=`/agent/p2p/${machineId}/sessions/${sessionId}/advertisement`;
    if(!await authenticateAgent(db,redis,machineId,request,route))return reply.code(401).send({error:'invalid_agent_request'});
    const authority=await authorityFor(machineId,sessionId);
    await publishP2pAdvertisement(redis,sessionId,'host',p2pAdvertisementSchema.parse(request.body));
    const result=await getOrIssueP2pTicket(redis,authority,p2pRuntime.privateKey);
    return {...result,verifyingKeyBase58:p2pRuntime.publicKeyBase58};
  });

  app.get('/agent/p2p/:machineId/sessions/:sessionId/ticket',async(request,reply)=>{
    if(!p2pRuntime)return unavailable(reply);
    const {machineId,sessionId}=p2pAgentParamsSchema.parse(request.params);
    const route=`/agent/p2p/${machineId}/sessions/${sessionId}/ticket`;
    if(!await authenticateAgent(db,redis,machineId,request,route))return reply.code(401).send({error:'invalid_agent_request'});
    const result=await getOrIssueP2pTicket(redis,await authorityFor(machineId,sessionId),p2pRuntime.privateKey);
    return {...result,verifyingKeyBase58:p2pRuntime.publicKeyBase58};
  });

  app.post('/p2p/sessions/:sessionId/advertisement',async(request,reply)=>{
    if(!p2pRuntime)return unavailable(reply);
    const {sessionId}=p2pSessionParamsSchema.parse(request.params);
    const authority=await renterAuthority(request,reply,sessionId);if(!authority)return;
    await publishP2pAdvertisement(redis,sessionId,'renter',p2pAdvertisementSchema.parse(request.body));
    const result=await getOrIssueP2pTicket(redis,authority,p2pRuntime.privateKey);
    return {...result,verifyingKeyBase58:p2pRuntime.publicKeyBase58};
  });

  app.get('/p2p/sessions/:sessionId/ticket',async(request,reply)=>{
    if(!p2pRuntime)return unavailable(reply);
    const {sessionId}=p2pSessionParamsSchema.parse(request.params);
    const authority=await renterAuthority(request,reply,sessionId);if(!authority)return;
    const result=await getOrIssueP2pTicket(redis,authority,p2pRuntime.privateKey);
    return {...result,verifyingKeyBase58:p2pRuntime.publicKeyBase58};
  });

  app.get('/agent/mining/:machineId/rental-authority', async (request, reply) => {
    const { machineId } = machineParamsSchema.parse(request.params);
    const route = `/agent/mining/${machineId}/rental-authority`;
    if (!await authenticateAgent(db, redis, machineId, request, route)) {
      return reply.code(401).send({ error: 'invalid_agent_request' });
    }
    try {
      return await buildRentalResourceAuthority(db, redis, machineId);
    } catch (error) {
      const code = error instanceof Error ? error.message : 'rental_resource_authority_failed';
      return reply.code(code.endsWith('_conflict') ? 409 : 503).send({ error: code });
    }
  });

  app.post('/agent/mining/:machineId/rental-authority/:sessionId/release', async (request, reply) => {
    const { machineId, sessionId } = sessionParamsSchema.parse(request.params);
    const route = `/agent/mining/${machineId}/rental-authority/${sessionId}/release`;
    if (!await authenticateAgent(db, redis, machineId, request, route)) {
      return reply.code(401).send({ error: 'invalid_agent_request' });
    }
    const body = releaseBodySchema.parse(request.body);
    try {
      return await releaseRentalResourceAuthority(db, redis, machineId, sessionId, body.leases);
    } catch (error) {
      const code = error instanceof Error ? error.message : 'rental_resource_release_failed';
      const status = code.endsWith('_not_found') ? 404 : code.includes('not_releasable') ? 409 : 409;
      return reply.code(status).send({ error: code });
    }
  });
}
