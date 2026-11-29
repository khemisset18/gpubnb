import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { Prisma, PrismaClient } from '@prisma/client';
import {z} from 'zod';
import {lockAgentosActor,type AgentosActor} from './agentos-access.js';
import {AgentosReadError,readApprovedEndpoint,type ReadEndpoint,type ReadResponse} from './agentos-read-engine.js';

type Authenticate=(req:FastifyRequest,reply:FastifyReply,humanOnly?:boolean)=>Promise<AgentosActor|undefined>;
type Reader=(endpoint:ReadEndpoint)=>Promise<ReadResponse>;
export const agentosReadDailyLimit=30;
const params=z.object({space:z.enum(['browser','tools']),id:z.string().regex(/^[a-z][a-z0-9-]{0,39}$/).optional()}).strict();
const readInput=z.object({authorizeRead:z.literal(true)}).strict();
const quotaParams=z.object({space:z.literal('budgets')}).strict();
const utcDay=()=>new Date().toISOString().slice(0,10);

// Call while holding the AgentOS owner row lock.
export async function reserveAgentosRead(tx:Prisma.TransactionClient,ownerId:string):Promise<boolean>{
  const day=utcDay();
  const previous=await tx.agentosReadQuota.findUnique({where:{ownerId}});
  const count=previous?.day===day?previous.count:0;
  if(count>=agentosReadDailyLimit)return false;
  await tx.agentosReadQuota.upsert({
    where:{ownerId},create:{ownerId,day,count:count+1},update:{day,count:count+1},
  });
  return true;
}

export function registerAgentosReadRoutes(app:FastifyInstance,db:PrismaClient,account:Authenticate,endpoints:readonly ReadEndpoint[],reader:Reader=readApprovedEndpoint){
  let inFlight=0;
  const base='/agentos/workspaces/:space/read-endpoints';
  app.get(base,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=params.safeParse(req.params);
    if(!p.success)return reply.code(404).send({error:'reader_not_available'});
    const type=p.data.space==='browser'?'document':'json';
    return {endpoints:endpoints.filter(e=>e.type===type),mode:'approved_https_get',dailyLimit:agentosReadDailyLimit};
  });
  app.post(base+'/:id/read',{bodyLimit:1024,config:{rateLimit:{max:5,timeWindow:'1 minute'}}},async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=params.safeParse(req.params);
    if(!p.success||!p.data.id)return reply.code(404).send({error:'reader_not_available'});
    if(!readInput.safeParse(req.body).success)return reply.code(400).send({error:'explicit_read_required'});
    const space=p.data.space,type=space==='browser'?'document':'json';
    const endpoint=endpoints.find(e=>e.id===p.data.id&&e.type===type);
    if(!endpoint)return reply.code(404).send({error:'approved_endpoint_not_found'});
    // Bound per-process concurrent reads without queuing unbounded work.
    if(inFlight>=8)return reply.code(503).send({error:'reader_busy'});
    inFlight++;
    try{
      const quota=await db.$transaction(async tx=>{
        if(!await lockAgentosActor(tx,actor,space))return {kind:'denied'} as const;
        return await reserveAgentosRead(tx,actor.ownerId)?{kind:'ok'} as const:{kind:'quota'} as const;
      });
      if(quota.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
      if(quota.kind==='quota')return reply.code(429).send({error:'daily_read_quota_reached'});
      // Quota is charged before DNS/network, even on failure. No credentials,
      // caller-supplied URL, body, query, cookies or headers reach the upstream.
      try{
        const result=await reader(endpoint);
        return {endpointId:endpoint.id,contentType:result.contentType,text:result.text,bytes:result.bytes,fetchedAt:new Date()};
      }catch(error){
        return reply.code(502).send({error:error instanceof AgentosReadError?error.code:'read_transport_failed'});
      }
    }finally{inFlight--;}
  });
  app.get('/agentos/workspaces/:space/read-quota',async(req,reply)=>{
    const actor=await account(req,reply,true);if(!actor)return;
    if(!quotaParams.safeParse(req.params).success)return reply.code(404).send({error:'read_quota_not_found'});
    const day=utcDay(),row=await db.agentosReadQuota.findUnique({where:{ownerId:actor.ownerId}});
    const used=row?.day===day?row.count:0;
    return {day,limit:agentosReadDailyLimit,used,remaining:agentosReadDailyLimit-used,unit:'approved_https_read_attempts',monetaryBudgetEnforced:false};
  });
}
