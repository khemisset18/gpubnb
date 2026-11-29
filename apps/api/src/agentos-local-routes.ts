import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { Prisma, PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { lockAgentosActor, lockAgentosOwner, type AgentosActor } from './agentos-access.js';
import { executeLocalSkill, evaluateLocalSkills, rankMemory, localOperations, localSkillInput, evaluationInput } from './agentos-local-engine.js';
import {config} from './config.js';
import {registerAgentosEventHooks} from './agentos-event-hooks.js';

type Authenticate=(req:FastifyRequest,reply:FastifyReply)=>Promise<AgentosActor|undefined>;
const scope=(actor:AgentosActor)=>({ownerId:actor.ownerId,actorKey:actor.actorKey});
const identity=(actor:AgentosActor)=>({...scope(actor),agentId:actor.agentId});
const routeParams=z.object({space:z.string().max(32),id:z.string().cuid().optional()}).strict();
const memoryInput=z.object({query:z.string().trim().min(1).max(200)}).strict();
const scheduleInput=z.object({
  title:z.string().trim().min(1).max(120),operation:z.enum(localOperations),text:z.string().max(8000),
  firstRunAt:z.string().datetime({offset:true}),intervalSeconds:z.number().int().min(60).max(86400).nullable(),
  maxRuns:z.number().int().min(1).max(100),authorizeLocalExecution:z.literal(true),
}).strict().refine(x=>x.intervalSeconds!==null||x.maxRuns===1);
const resumeInput=z.object({firstRunAt:z.string().datetime({offset:true}),authorizeLocalExecution:z.literal(true)}).strict();
const scheduleView={id:true,title:true,operation:true,intervalSeconds:true,maxRuns:true,runCount:true,status:true,nextRunAt:true,createdAt:true,updatedAt:true} satisfies Prisma.AgentosScheduleSelect;
const runView={sequence:true,output:true,executedAt:true} satisfies Prisma.AgentosScheduleRunSelect;
const limits={bodyLimit:196608,config:{rateLimit:{max:15,timeWindow:'1 minute'}}};
const validStart=(value:string,now:Date)=>{
  const date=new Date(value);
  return Number.isFinite(date.getTime())&&date.getTime()>=now.getTime()+1000&&date.getTime()<=now.getTime()+30*86400000?date:null;
};
async function lockLocalAutomationActor(tx:Prisma.TransactionClient,actor:AgentosActor){
  return await lockAgentosActor(tx,actor,'automation')&&await lockAgentosActor(tx,actor,'skills');
}
export function registerAgentosLocalRoutes(app:FastifyInstance,db:PrismaClient,account:Authenticate){
  registerAgentosEventHooks(app,db,account,lockLocalAutomationActor);
  app.post('/agentos/workspaces/:space/execute',limits,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=routeParams.safeParse(req.params);
    if(!p.success)return reply.code(404).send({error:'local_engine_not_found'});
    const space=p.data.space;
    if(space==='memory'){
      const input=memoryInput.safeParse(req.body);
      if(!input.success)return reply.code(400).send({error:'invalid_memory_query'});
      const rows=await db.agentosRecord.findMany({where:{...scope(actor),space:'memory'},select:{id:true,title:true,payload:true,updatedAt:true},take:100,orderBy:{updatedAt:'desc'}});
      return {method:'weighted_lexical_match',matches:rankMemory(rows,input.data.query)};
    }
    if(space==='skills'){
      const input=localSkillInput.safeParse(req.body);
      if(!input.success)return reply.code(400).send({error:'invalid_local_skill'});
      const result=await db.$transaction(async tx=>{
        if(!await lockAgentosActor(tx,actor,'skills'))return null;
        return {operation:input.data.operation,output:executeLocalSkill(input.data)};
      });
      if(!result)return reply.code(403).send({error:'workspace_access_denied'});
      return result;
    }
    if(space==='evolution'){
      const input=evaluationInput.safeParse(req.body);
      if(!input.success)return reply.code(400).send({error:'invalid_evaluation'});
      const result=await db.$transaction(async tx=>{
        if(!await lockAgentosActor(tx,actor,'evolution')||!await lockAgentosActor(tx,actor,'skills'))return null;
        return evaluateLocalSkills(input.data);
      });
      if(!result)return reply.code(403).send({error:'workspace_access_denied'});
      return result;
    }
    return reply.code(404).send({error:'local_engine_not_found'});
  });
  const base='/agentos/workspaces/:space/schedules';
  const isAutomation=(req:FastifyRequest)=>(req.params as {space?:string}).space==='automation';
  app.get(base,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    if(!isAutomation(req))return reply.code(404).send({error:'local_engine_not_found'});
    const schedules=await db.agentosSchedule.findMany({where:scope(actor),select:scheduleView,orderBy:{createdAt:'desc'},take:20});
    return {schedules};
  });
  app.post(base,limits,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    if(!isAutomation(req))return reply.code(404).send({error:'local_engine_not_found'});
    const body=scheduleInput.safeParse(req.body);
    if(!body.success)return reply.code(400).send({error:'invalid_local_schedule'});
    const result=await db.$transaction(async tx=>{
      if(!await lockLocalAutomationActor(tx,actor))return {kind:'denied'} as const;
      const nextRunAt=validStart(body.data.firstRunAt,new Date());
      if(!nextRunAt)return {kind:'invalid'} as const;
      if(await tx.agentosSchedule.count({where:{ownerId:actor.ownerId}})>=20)return {kind:'quota'} as const;
      const schedule=await tx.agentosSchedule.create({data:{...identity(actor),title:body.data.title,operation:body.data.operation,inputText:body.data.text,intervalSeconds:body.data.intervalSeconds,maxRuns:body.data.maxRuns,nextRunAt},select:scheduleView});
      return {kind:'ok',schedule} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='invalid')return reply.code(400).send({error:'invalid_schedule_start'});
    if(result.kind==='quota')return reply.code(409).send({error:'schedule_quota_reached'});
    return reply.code(201).send(result.schedule);
  });
  app.get(base+'/:id/runs',async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=routeParams.safeParse(req.params);
    if(!p.success||!p.data.id||!isAutomation(req))return reply.code(404).send({error:'schedule_not_found'});
    const row=await db.agentosSchedule.findFirst({where:{...scope(actor),id:p.data.id},select:{id:true,runs:{orderBy:{sequence:'desc'},take:100,select:runView}}});
    if(!row)return reply.code(404).send({error:'schedule_not_found'});
    return row;
  });
  app.post(base+'/:id/pause',limits,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=routeParams.safeParse(req.params);
    if(!p.success||!p.data.id||!isAutomation(req))return reply.code(404).send({error:'schedule_not_found'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'automation'))return null;
      return tx.agentosSchedule.updateMany({where:{...scope(actor),id:p.data.id!,status:'ACTIVE'},data:{status:'PAUSED',nextRunAt:null}});
    });
    if(!result)return reply.code(403).send({error:'workspace_access_denied'});
    if(!result.count)return reply.code(404).send({error:'active_schedule_not_found'});
    return {status:'PAUSED'};
  });
  app.post(base+'/:id/resume',limits,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=routeParams.safeParse(req.params),body=resumeInput.safeParse(req.body);
    if(!p.success||!p.data.id||!isAutomation(req))return reply.code(404).send({error:'schedule_not_found'});
    if(!body.success)return reply.code(400).send({error:'explicit_local_execution_required'});
    const result=await db.$transaction(async tx=>{
      if(!await lockLocalAutomationActor(tx,actor))return {kind:'denied'} as const;
      const nextRunAt=validStart(body.data.firstRunAt,new Date());
      if(!nextRunAt)return {kind:'invalid'} as const;
      const row=await tx.agentosSchedule.findFirst({where:{...scope(actor),id:p.data.id!,status:'PAUSED'},select:{id:true,runCount:true,maxRuns:true}});
      if(!row||row.runCount>=row.maxRuns)return {kind:'missing'} as const;
      await tx.agentosSchedule.update({where:{id:row.id},data:{status:'ACTIVE',nextRunAt}});
      return {kind:'ok'} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='invalid')return reply.code(400).send({error:'invalid_schedule_start'});
    if(result.kind==='missing')return reply.code(404).send({error:'paused_schedule_not_found'});
    return {status:'ACTIVE'};
  });
  app.delete(base+'/:id',limits,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=routeParams.safeParse(req.params);
    if(!p.success||!p.data.id||!isAutomation(req))return reply.code(404).send({error:'schedule_not_found'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'automation'))return null;
      return tx.agentosSchedule.deleteMany({where:{...scope(actor),id:p.data.id!}});
    });
    if(!result)return reply.code(403).send({error:'workspace_access_denied'});
    if(!result.count)return reply.code(404).send({error:'schedule_not_found'});
    return {deleted:true};
  });
}

// Worker executes bounded, side-effect-free operations inside the same
// transaction that records the result and advances the schedule. The owner
// lock serializes competing workers and permission changes; no duplicate
// execution record, no external call, no retry of side effects.
export async function runDueAgentosSchedules(db:PrismaClient,now=new Date()){
  if(config.AGENTOS_COLLABORATION_ENABLED!=='true')return {ran:0,paused:0,failed:0};
  const due=await db.agentosSchedule.findMany({where:{status:'ACTIVE',nextRunAt:{lte:now}},select:{id:true,ownerId:true},orderBy:[{nextRunAt:'asc'},{id:'asc'}],take:20});
  const result={ran:0,paused:0,failed:0};
  for(const candidate of due){
    const kind=await db.$transaction(async tx=>{
      if(!await lockAgentosOwner(tx,candidate.ownerId))return 'skipped';
      const row=await tx.agentosSchedule.findFirst({where:{id:candidate.id,ownerId:candidate.ownerId,status:'ACTIVE',nextRunAt:{lte:now}}});
      if(!row)return 'skipped';
      if(config.AGENTOS_COLLABORATION_ENABLED!=='true')return 'skipped';
      const actor={ownerId:row.ownerId,agentId:row.agentId,actorKey:row.actorKey};
      if(!await lockLocalAutomationActor(tx,actor)){
        await tx.agentosSchedule.update({where:{id:row.id},data:{status:'PAUSED',nextRunAt:null}});
        return 'paused';
      }
      const input=localSkillInput.safeParse({operation:row.operation,text:row.inputText});
      if(!input.success||row.runCount>=row.maxRuns){
        await tx.agentosSchedule.update({where:{id:row.id},data:{status:'FAILED',nextRunAt:null}});
        return 'failed';
      }
      const sequence=row.runCount+1,output=executeLocalSkill(input.data);
      const completed=sequence>=row.maxRuns||row.intervalSeconds===null;
      // Coalesce missed periods rather than replaying a burst after downtime.
      const nextRunAt=completed?null:new Date(Math.max(now.getTime(),Date.now())+row.intervalSeconds!*1000);
      await tx.agentosScheduleRun.create({data:{scheduleId:row.id,sequence,output,executedAt:new Date()}});
      await tx.agentosSchedule.update({where:{id:row.id},data:{runCount:sequence,status:completed?'COMPLETED':'ACTIVE',nextRunAt}});
      return 'ran';
    });
    if(kind==='ran'||kind==='paused'||kind==='failed')result[kind]++;
  }
  return result;
}
