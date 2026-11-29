import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { Prisma, PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { lockAgentosActor, type AgentosActor } from './agentos-access.js';

type Authenticate=(req:FastifyRequest,reply:FastifyReply)=>Promise<AgentosActor|undefined>;
const idSchema=z.object({id:z.string().cuid()}).strict();
const assignmentInput=z.object({offerId:z.string().cuid()}).strict();
const messageInput=z.object({message:z.string().trim().min(1).max(2000)}).strict();
const emptyInput=z.object({}).strict();
const threadLimit=100;
const view={status:true,offerId:true,createdAt:true,updatedAt:true} satisfies Prisma.AgentosMissionCollaborationSelect;
const messageView={id:true,role:true,kind:true,message:true,createdAt:true} satisfies Prisma.AgentosMissionMessageSelect;
const participants=(actor:AgentosActor,id:string):Prisma.AgentosMissionCollaborationWhereInput=>({
  missionId:id, OR:[{mission:{ownerId:actor.ownerId,actorKey:actor.actorKey}},
    {offer:{authorId:actor.ownerId,actorKey:actor.actorKey}}],
});
const mutationOptions={bodyLimit:8192,config:{rateLimit:{max:15,timeWindow:'1 minute'}}};

export function registerAgentosMissionCollaboration(app:FastifyInstance,db:PrismaClient,account:Authenticate){
  const base='/agentos/missions/:id/collaboration';
  app.get(base,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=idSchema.safeParse(req.params);
    if(!p.success)return reply.code(400).send({error:'invalid_mission_id'});
    const row=await db.agentosMissionCollaboration.findFirst({
      where:participants(actor,p.data.id),
      select:{...view,mission:{select:{ownerId:true,actorKey:true}},messages:{orderBy:[{createdAt:'asc'},{id:'asc'}],take:threadLimit,select:messageView}},
    });
    if(!row)return reply.code(404).send({error:'collaboration_not_found'});
    const {mission,...data}=row;
    return {...data,role:mission.ownerId===actor.ownerId&&mission.actorKey===actor.actorKey?'OWNER':'ASSIGNEE'};
  });
  app.post(base+'/assign',mutationOptions,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=idSchema.safeParse(req.params),body=assignmentInput.safeParse(req.body);
    if(!p.success||!body.success)return reply.code(400).send({error:'invalid_assignment'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'missions'))return {kind:'denied'} as const;
      const rows=await tx.$queryRaw<{id:string}[]>`SELECT "id" FROM "AgentosMission" WHERE "id"=${p.data.id} AND "ownerId"=${actor.ownerId} AND "actorKey"=${actor.actorKey} AND "status"='OPEN' FOR UPDATE`;
      if(rows.length!==1)return {kind:'missing'} as const;
      const offer=await tx.agentosOffer.findFirst({
        where:{id:body.data.offerId,missionId:p.data.id,actorKey:{not:actor.actorKey},
          OR:[{agentId:null},{agent:{revokedAt:null,expiresAt:{gt:new Date()},allowedSpaces:{has:'missions'}}}]},
        select:{id:true},
      });
      if(!offer)return {kind:'missing'} as const;
      const created=await tx.agentosMissionCollaboration.create({data:{missionId:p.data.id,offerId:offer.id},select:view});
      // Close public offers when selecting a participant. The private thread
      // is accessible only through the dedicated participant-scoped routes.
      await tx.agentosMission.update({where:{id:p.data.id},data:{status:'CLOSED'}});
      return {kind:'ok',created} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'assignment_not_available'});
    return reply.code(201).send(result.created);
  });

  for(const action of ['messages','delivery','accept'] as const){
    app.post(base+'/'+action,mutationOptions,async(req,reply)=>{
      const actor=await account(req,reply);if(!actor)return;
      const p=idSchema.safeParse(req.params);
      const body=messageInput.safeParse(req.body);
      if(!p.success||(action==='accept'?!emptyInput.safeParse(req.body).success:!body.success))
        return reply.code(400).send({error:'invalid_collaboration_action'});
      const result=await db.$transaction(async tx=>{
        if(!await lockAgentosActor(tx,actor,'missions'))return {kind:'denied'} as const;
        const id=p.data.id;
        // Only participants can lock the mission. Serialize delivery, acceptance
        // and message quotas with all other actions on this collaboration.
        const rows=await tx.$queryRaw<{id:string}[]>`SELECT m."id" FROM "AgentosMission" m
          JOIN "AgentosMissionCollaboration" c ON c."missionId"=m."id"
          JOIN "AgentosOffer" o ON o."id"=c."offerId"
          WHERE m."id"=${id} AND ((m."ownerId"=${actor.ownerId} AND m."actorKey"=${actor.actorKey})
            OR (o."authorId"=${actor.ownerId} AND o."actorKey"=${actor.actorKey}))
          FOR UPDATE OF m`;
        if(rows.length!==1)return {kind:'missing'} as const;
        const row=await tx.agentosMissionCollaboration.findFirst({
          where:participants(actor,id),select:{id:true,status:true,mission:{select:{ownerId:true,actorKey:true}}},
        });
        if(!row)return {kind:'missing'} as const;
        const role=row.mission.ownerId===actor.ownerId&&row.mission.actorKey===actor.actorKey?'OWNER':'ASSIGNEE';
        if((action==='delivery'&&role!=='ASSIGNEE')||(action==='accept'&&role!=='OWNER'))return {kind:'denied'} as const;
        if(row.status==='ACCEPTED'||(action==='delivery'&&row.status!=='ASSIGNED')||(action==='accept'&&row.status!=='DELIVERED'))
          return {kind:'conflict'} as const;
        if(action==='accept'){
          await tx.agentosMissionCollaboration.update({where:{id:row.id},data:{status:'ACCEPTED'}});
          return {kind:'ok',status:'ACCEPTED'} as const;
        }
        if(!body.success)return {kind:'conflict'} as const;
        const count=await tx.agentosMissionMessage.count({where:{collaborationId:row.id}});
        // Reserve one entry for the delivery; regular chat cannot exhaust it.
        if(count>=(action==='delivery'?threadLimit:threadLimit-1))return {kind:'quota'} as const;
        const message=await tx.agentosMissionMessage.create({
          data:{collaborationId:row.id,role,kind:action==='delivery'?'DELIVERY':'MESSAGE',message:body.data.message},select:messageView,
        });
        if(action==='delivery')await tx.agentosMissionCollaboration.update({where:{id:row.id},data:{status:'DELIVERED'}});
        return {kind:'ok',status:action==='delivery'?'DELIVERED':row.status,message} as const;
      });
      if(result.kind==='denied')return reply.code(403).send({error:'collaboration_action_denied'});
      if(result.kind==='missing')return reply.code(404).send({error:'collaboration_not_found'});
      if(result.kind==='conflict')return reply.code(409).send({error:'collaboration_state_conflict'});
      if(result.kind==='quota')return reply.code(409).send({error:'collaboration_message_limit'});
      const {kind:_,...data}=result;
      return reply.code(action==='accept'?200:201).send(data);
    });
  }
}
