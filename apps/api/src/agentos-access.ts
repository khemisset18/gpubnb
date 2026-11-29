import type { Prisma } from '@prisma/client';
import type { FastifyRequest } from 'fastify';

export const AGENTOS_SPACES = ['missions','code','browser','memory','skills','evolution','training','multiagent','files','automation','models','tools','compute','observability','deploy','budgets'] as const;
export type AgentosSpace = typeof AGENTOS_SPACES[number];
export type AgentosActor = { ownerId:string; actorKey:string; agentId:string|null };
export function isAgentosSpace(value:unknown): value is AgentosSpace {
  return typeof value==='string' && (AGENTOS_SPACES as readonly string[]).includes(value);
}
export function requestedAgentosSpace(req:FastifyRequest): AgentosSpace|undefined {
  const route=req.routeOptions.url;
  if(route?.startsWith('/agentos/missions')) return 'missions';
  if(route==='/agentos/activity') return 'observability';
  if(route?.startsWith('/agentos/workspaces/')){
    const space=(req.params as {space?:unknown}|undefined)?.space;
    if(isAgentosSpace(space)&&space!=='missions')return space;
  }
  return undefined;
}
export async function lockAgentosOwner(tx:Prisma.TransactionClient,ownerId:string):Promise<boolean>{
  const rows=await tx.$queryRaw<{id:string}[]>`SELECT "id" FROM "User" WHERE "id" = ${ownerId} FOR UPDATE`;
  return rows.length===1;
}
// All scoped writes and permission changes take the same owner lock. Recheck
// after waiting: a credential authenticated before revocation cannot start a
// new mutation after revocation/permission changes have committed.
export async function lockAgentosActor(tx:Prisma.TransactionClient,actor:AgentosActor,space:AgentosSpace):Promise<boolean>{
  if(!await lockAgentosOwner(tx,actor.ownerId))return false;
  if(!actor.agentId)return true;
  const agent=await tx.agentosAgent.findFirst({where:{id:actor.agentId,ownerId:actor.ownerId,revokedAt:null,expiresAt:{gt:new Date()},allowedSpaces:{has:space}},select:{id:true}});
  return Boolean(agent);
}
