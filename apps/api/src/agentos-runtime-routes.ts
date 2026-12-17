import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import { BookingStatus, WorkspaceSessionStatus, type Prisma, type PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { lockAgentosOwner, type AgentosActor } from './agentos-access.js';

type Authenticate=(req:FastifyRequest,reply:FastifyReply,humanOnly?:boolean)=>Promise<AgentosActor|undefined>;
const mappings={
  code:['developer'],training:['ai'],models:['ai'],tools:['api'],
  compute:['compute','developer','data','ai','api','video','audio','mobile','security-lab'],
  observability:['compute','developer','data','ai','api','video','audio','mobile','security-lab'],
  files:['data'],
} as const;
type RuntimeSpace=keyof typeof mappings;
export function runtimeSlugs(space:string):readonly string[]|undefined {
  return Object.hasOwn(mappings,space)?mappings[space as RuntimeSpace]:undefined;
}
const activeBookings=[BookingStatus.FUNDED,BookingStatus.STARTING,BookingStatus.ACTIVE];
const activeSessions=[WorkspaceSessionStatus.RESERVED,WorkspaceSessionStatus.PREPARING,WorkspaceSessionStatus.READY,WorkspaceSessionStatus.RUNNING];
const grantInput=z.object({agentId:z.string().cuid(),sessionId:z.string().cuid(),minutes:z.number().int().min(1).max(60),authorizeReadOnly:z.literal(true)}).strict();
const params=z.object({space:z.string().max(32),id:z.string().cuid().optional()}).strict();
const grantParams=z.object({id:z.string().cuid()}).strict();
const activeWhere=(ownerId:string,now:Date):Prisma.WorkspaceSessionWhereInput=>({
  renterId:ownerId,status:{in:activeSessions},expiresAt:{gt:now},
  booking:{buyerId:ownerId,status:{in:activeBookings},endsAt:{gt:now}},
});
const grantView={id:true,agentId:true,sessionId:true,expiresAt:true,createdAt:true} satisfies Prisma.AgentosRuntimeGrantSelect;
export function runtimeSessionScope(actor:AgentosActor,slugs:readonly string[],now:Date,space:string):Prisma.WorkspaceSessionWhereInput{
  const ownerScope:Prisma.WorkspaceSessionWhereInput={
    renterId:actor.ownerId,booking:{buyerId:actor.ownerId},machineWorkspace:{workspace:{slug:{in:[...slugs]}}},
  };
  if(!actor.agentId)return ownerScope;
  return {AND:[ownerScope,activeWhere(actor.ownerId,now),{agentosRuntimeGrants:{some:{
    agentId:actor.agentId,expiresAt:{gt:now},
    agent:{ownerId:actor.ownerId,revokedAt:null,expiresAt:{gt:now},allowedSpaces:{has:space}},
  }}}]};
}
const metricView={capturedAt:true,intervalSeconds:true,gpuUtilization:true,memoryUsedMiB:true,temperatureC:true,cpuUtilization:true,ramUsedMiB:true,diskUsedMiB:true,available:true,workloadProof:true} satisfies Prisma.WorkspaceMetricSelect;
const sessionView={
  id:true,bookingId:true,status:true,isolationType:true,expiresAt:true,createdAt:true,updatedAt:true,
  preparationProgress:true,startedAt:true,endedAt:true,
  booking:{select:{status:true,startsAt:true,endsAt:true}},
  machineWorkspace:{select:{workspace:{select:{slug:true,name:true}}}},
  job:{select:{status:true}},
  metrics:{orderBy:[{capturedAt:'desc'},{id:'desc'}],take:1,select:metricView},
} satisfies Prisma.WorkspaceSessionSelect;

export function registerAgentosRuntimeRoutes(app:FastifyInstance,db:PrismaClient,account:Authenticate){
  const base='/agentos/workspaces/:space/runtime-sessions';
  app.get(base,{config:{rateLimit:{max:30,timeWindow:'1 minute'}}},async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=params.safeParse(req.params);
    const slugs=p.success?runtimeSlugs(p.data.space):undefined;
    if(!p.success||!slugs)return reply.code(404).send({error:'runtime_not_connected'});
    if(!z.object({}).strict().safeParse(req.query).success)return reply.code(400).send({error:'invalid_runtime_query'});
    const sessions=await db.workspaceSession.findMany({where:runtimeSessionScope(actor,slugs,new Date(),p.data.space),orderBy:[{updatedAt:'desc'},{id:'desc'}],take:50,select:sessionView});
    return {sessions:sessions.map(({bookingId,...row})=>actor.agentId?row:{...row,bookingId}),mode:'existing_rental_read_only'};
  });
  app.get(base+'/:id/metrics',{config:{rateLimit:{max:30,timeWindow:'1 minute'}}},async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=params.safeParse(req.params);
    const slugs=p.success?runtimeSlugs(p.data.space):undefined;
    if(!p.success||!p.data.id||!slugs)return reply.code(404).send({error:'runtime_not_connected'});
    const row=await db.workspaceSession.findFirst({
      where:{AND:[runtimeSessionScope(actor,slugs,new Date(),p.data.space),{id:p.data.id}]},
      select:{id:true,metrics:{orderBy:[{capturedAt:'desc'},{id:'desc'}],take:100,select:metricView}},
    });
    if(!row)return reply.code(404).send({error:'runtime_session_not_found'});
    return {sessionId:row.id,metrics:row.metrics};
  });
  app.get('/agentos/runtime-grants',async(req,reply)=>{
    const actor=await account(req,reply,true);if(!actor)return;
    const grants=await db.agentosRuntimeGrant.findMany({where:{agent:{ownerId:actor.ownerId},session:{renterId:actor.ownerId,booking:{buyerId:actor.ownerId}}},select:grantView,orderBy:{createdAt:'desc'},take:100});
    return {grants};
  });
  app.post('/agentos/runtime-grants',{bodyLimit:4096,config:{rateLimit:{max:10,timeWindow:'1 minute'}}},async(req,reply)=>{
    const actor=await account(req,reply,true);if(!actor)return;
    const body=grantInput.safeParse(req.body);
    if(!body.success)return reply.code(400).send({error:'explicit_read_only_grant_required'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosOwner(tx,actor.ownerId))return {kind:'missing'} as const;
      const now=new Date();
      const agent=await tx.agentosAgent.findFirst({where:{id:body.data.agentId,ownerId:actor.ownerId,revokedAt:null,expiresAt:{gt:now}},select:{id:true,expiresAt:true,allowedSpaces:true}});
      const session=await tx.workspaceSession.findFirst({where:{...activeWhere(actor.ownerId,now),id:body.data.sessionId},select:{id:true,expiresAt:true,booking:{select:{endsAt:true}},machineWorkspace:{select:{workspace:{select:{slug:true}}}}}});
      if(!agent||!session||!agent.allowedSpaces.some(space=>runtimeSlugs(space)?.includes(session.machineWorkspace.workspace.slug)))return {kind:'missing'} as const;
      const expiresAt=new Date(Math.min(now.getTime()+body.data.minutes*60000,agent.expiresAt.getTime(),session.expiresAt.getTime(),session.booking.endsAt.getTime()));
      if(expiresAt<=now)return {kind:'missing'} as const;
      await tx.agentosRuntimeGrant.deleteMany({where:{agent:{ownerId:actor.ownerId},expiresAt:{lte:now}}});
      const where={agentId_sessionId:{agentId:agent.id,sessionId:session.id}};
      const existing=await tx.agentosRuntimeGrant.findUnique({where,select:{id:true}});
      if(!existing&&await tx.agentosRuntimeGrant.count({where:{agent:{ownerId:actor.ownerId}}})>=100)return {kind:'quota'} as const;
      const grant=await tx.agentosRuntimeGrant.upsert({where,create:{agentId:agent.id,sessionId:session.id,expiresAt},update:{expiresAt},select:grantView});
      return {kind:'ok',grant} as const;
    });
    if(result.kind==='missing')return reply.code(404).send({error:'runtime_grant_target_not_found'});
    if(result.kind==='quota')return reply.code(409).send({error:'runtime_grant_quota'});
    return reply.code(201).send(result.grant);
  });
  app.delete('/agentos/runtime-grants/:id',async(req,reply)=>{
    const actor=await account(req,reply,true);if(!actor)return;
    const p=grantParams.safeParse(req.params);
    if(!p.success)return reply.code(400).send({error:'invalid_runtime_grant'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosOwner(tx,actor.ownerId))return {count:0};
      return tx.agentosRuntimeGrant.deleteMany({where:{id:p.data.id,agent:{ownerId:actor.ownerId},session:{renterId:actor.ownerId,booking:{buyerId:actor.ownerId}}}});
    });
    if(!result.count)return reply.code(404).send({error:'runtime_grant_not_found'});
    return {revoked:true};
  });
}
