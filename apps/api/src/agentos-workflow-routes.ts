import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { Prisma, PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { lockAgentosActor, type AgentosActor } from './agentos-access.js';

type Authenticate=(req:FastifyRequest,reply:FastifyReply,humanOnly?:boolean)=>Promise<AgentosActor|undefined>;
const params=z.object({space:z.literal('multiagent'),id:z.string().cuid().optional()}).strict();
const empty=z.object({}).strict();
const maxAttempts=3;
const attemptInput=z.number().int().min(1).max(maxAttempts);
const createInput=z.object({
  title:z.string().trim().min(1).max(120),objective:z.string().trim().min(1).max(2000),
  strategy:z.enum(['SEQUENTIAL','PARALLEL','DAG']),
  stepTimeoutSeconds:z.number().int().min(30).max(3600).optional(),
  steps:z.array(z.object({
    agentId:z.string().cuid(),instruction:z.string().trim().min(1).max(2000),
    dependsOn:z.array(z.number().int().min(1).max(9)).max(9).optional(),
  }).strict()).min(2).max(10),
  authorizeTeamSharing:z.literal(true),
}).strict().refine(workflow=>{
  if(new Set(workflow.steps.map(step=>step.agentId)).size!==workflow.steps.length)return false;
  if(workflow.strategy!=='DAG'){
    return workflow.stepTimeoutSeconds===undefined&&workflow.steps.every(step=>step.dependsOn===undefined);
  }
  // The submitted order is topological. Earlier positions are the only
  // possible dependencies, which also rejects cycles and missing positions.
  return workflow.steps.every(({dependsOn=[]},index)=>
    new Set(dependsOn).size===dependsOn.length&&dependsOn.every(position=>position<=index));
});
const consentInput=z.object({accept:z.boolean()}).strict();
const completeInput=z.object({output:z.string().min(1).max(8000),attempt:attemptInput.optional()}).strict();
const failureInput=z.object({attempt:attemptInput,reason:z.enum(['EXECUTION_FAILED','TEMPORARY_UNAVAILABLE'])}).strict();
const startInput=z.object({authorizeTeamExecution:z.literal(true)}).strict();
const options={bodyLimit:196608,config:{rateLimit:{max:15,timeWindow:'1 minute'}}};
const workflowView={id:true,title:true,objective:true,strategy:true,stepTimeoutSeconds:true,status:true,createdAt:true,updatedAt:true} satisfies Prisma.AgentosWorkflowSelect;
const stepView={id:true,agentId:true,position:true,dependsOn:true,instruction:true,status:true,output:true,attempt:true,leaseExpiresAt:true,lastFailure:true,claimedAt:true,completedAt:true,agent:{select:{name:true}}} satisfies Prisma.AgentosWorkflowStepSelect;
const activeAgent=(ownerId:string,now:Date):Prisma.AgentosAgentWhereInput=>({ownerId,revokedAt:null,expiresAt:{gt:now},allowedSpaces:{has:'multiagent'}});
const readView=(actor:AgentosActor)=>({
  ...workflowView,steps:{where:actor.agentId?{agentId:actor.agentId}:{},orderBy:{position:'asc' as const},select:stepView},
});

export function registerAgentosWorkflowRoutes(app:FastifyInstance,db:PrismaClient,account:Authenticate){
  const base='/agentos/workspaces/:space/workflows';
  app.get(base,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    if(!params.safeParse(req.params).success)return reply.code(404).send({error:'workflow_not_found'});
    const workflows=await db.agentosWorkflow.findMany({
      where:{ownerId:actor.ownerId,...(actor.agentId?{steps:{some:{agentId:actor.agentId}}}:{})},
      select:readView(actor),orderBy:[{createdAt:'desc'},{id:'desc'}],take:20,
    });
    // Before consent, disclose only the team's title/objective and invitation,
    // not the assigned task instruction or another participant's data.
    return {workflows:workflows.map(row=>actor.agentId?{...row,steps:row.steps.map(step=>{
      if(step.status!=='INVITED'&&step.status!=='DECLINED')return step;
      const {instruction,dependsOn,...invitation}=step;
      return invitation;
    })}:row)};
  });
  app.post(base,options,async(req,reply)=>{
    const actor=await account(req,reply,true);if(!actor)return;
    if(!params.safeParse(req.params).success)return reply.code(404).send({error:'workflow_not_found'});
    const body=createInput.safeParse(req.body);
    if(!body.success)return reply.code(400).send({error:'invalid_workflow'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'multiagent'))return {kind:'denied'} as const;
      const count=await tx.agentosAgent.count({where:{...activeAgent(actor.ownerId,new Date()),id:{in:body.data.steps.map(x=>x.agentId)}}});
      if(count!==body.data.steps.length)return {kind:'missing'} as const;
      if(await tx.agentosWorkflow.count({where:{ownerId:actor.ownerId}})>=20)return {kind:'quota'} as const;
      const {title,objective,strategy,stepTimeoutSeconds,steps}=body.data;
      const workflow=await tx.agentosWorkflow.create({data:{
        ownerId:actor.ownerId,title,objective,strategy,
        stepTimeoutSeconds:strategy==='DAG'?(stepTimeoutSeconds??300):null,
        steps:{create:steps.map(({agentId,instruction,dependsOn=[]},i)=>({
          agentId,instruction,position:i+1,dependsOn:[...dependsOn].sort((a,b)=>a-b),
        }))},
      },select:readView(actor)});
      return {kind:'ok',workflow} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'eligible_agents_not_found'});
    if(result.kind==='quota')return reply.code(409).send({error:'workflow_quota_reached'});
    return reply.code(201).send(result.workflow);
  });
  app.post(base+'/:id/consent',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=params.safeParse(req.params),body=consentInput.safeParse(req.body);
    if(!p.success||!p.data.id||!body.success)return reply.code(400).send({error:'invalid_workflow_consent'});
    const id=p.data.id,agentId=actor.agentId;
    if(!agentId)return reply.code(403).send({error:'agent_consent_required'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'multiagent'))return {kind:'denied'} as const;
      const row=await tx.agentosWorkflowStep.findFirst({where:{workflowId:id,agentId,workflow:{ownerId:actor.ownerId,status:'DRAFT'}},select:{id:true,status:true}});
      if(!row)return {kind:'missing'} as const;
      const status=body.data.accept?'ACCEPTED':'DECLINED';
      if(row.status==='INVITED'||row.status==='ACCEPTED'||row.status==='DECLINED'){
        await tx.agentosWorkflowStep.update({where:{id:row.id},data:{status}});
        return {kind:'ok',status} as const;
      }
      return {kind:'conflict'} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'invitation_not_found'});
    if(result.kind==='conflict')return reply.code(409).send({error:'workflow_state_conflict'});
    return {status:result.status};
  });
  app.post(base+'/:id/start',options,async(req,reply)=>{
    const actor=await account(req,reply,true);if(!actor)return;
    const p=params.safeParse(req.params);
    if(!p.success||!p.data.id||!startInput.safeParse(req.body).success)return reply.code(400).send({error:'explicit_team_start_required'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'multiagent'))return 'denied';
      const row=await tx.agentosWorkflow.findFirst({where:{id,ownerId:actor.ownerId},select:{status:true,steps:{select:{status:true,agentId:true}}}});
      if(!row)return 'missing';
      if(row.status!=='DRAFT'||row.steps.length<2||row.steps.some(step=>step.status!=='ACCEPTED'))return 'conflict';
      if(await tx.agentosAgent.count({where:{...activeAgent(actor.ownerId,new Date()),id:{in:row.steps.map(step=>step.agentId)}}})!==row.steps.length)return 'conflict';
      await tx.agentosWorkflow.update({where:{id},data:{status:'RUNNING'}});
      return 'ok';
    });
    if(result==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result==='missing')return reply.code(404).send({error:'workflow_not_found'});
    if(result==='conflict')return reply.code(409).send({error:'workflow_not_ready'});
    return {status:'RUNNING'};
  });
  app.post(base+'/:id/claim',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=params.safeParse(req.params);
    if(!p.success||!p.data.id||!empty.safeParse(req.body).success)return reply.code(400).send({error:'invalid_workflow_claim'});
    const id=p.data.id,agentId=actor.agentId;
    if(!agentId)return reply.code(403).send({error:'assigned_agent_required'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'multiagent'))return {kind:'denied'} as const;
      const step=await tx.agentosWorkflowStep.findFirst({
        where:{workflowId:id,agentId,workflow:{ownerId:actor.ownerId}},
        select:{id:true,status:true,position:true,instruction:true,dependsOn:true,attempt:true,leaseExpiresAt:true,
          workflow:{select:{status:true,strategy:true,objective:true,stepTimeoutSeconds:true}}},
      });
      if(!step)return {kind:'missing'} as const;
      if(step.workflow.status!=='RUNNING'||!['ACCEPTED','RUNNING'].includes(step.status))return {kind:'conflict'} as const;
      const {strategy,stepTimeoutSeconds,objective}=step.workflow;
      const positions=strategy==='SEQUENTIAL'&&step.position>1?[step.position-1]:step.dependsOn;
      const dependencies=positions.length===0?[]:await tx.agentosWorkflowStep.findMany({
        where:{workflowId:id,position:{in:positions},status:'COMPLETED',output:{not:null}},
        select:{position:true,output:true},orderBy:{position:'asc'},
      });
      if(dependencies.length!==positions.length)return {kind:'conflict'} as const;
      const task={id:step.id,position:step.position,objective,instruction:step.instruction,
        previousOutput:strategy==='SEQUENTIAL'?(dependencies[0]?.output??null):null,status:'RUNNING'};
      const now=new Date();
      if(stepTimeoutSeconds===null){
        if(step.status==='ACCEPTED'){
          await tx.agentosWorkflowStep.update({where:{id:step.id},data:{status:'RUNNING',claimedAt:now}});
        }
        return {kind:'ok',task:{...task,duplicate:step.status==='RUNNING'}} as const;
      }
      if(step.status==='RUNNING'&&step.leaseExpiresAt&&step.leaseExpiresAt>now){
        return {kind:'ok',task:{...task,dependencies,attempt:step.attempt,leaseExpiresAt:step.leaseExpiresAt,duplicate:true}} as const;
      }
      if(step.attempt>=maxAttempts){
        await tx.agentosWorkflowStep.update({where:{id:step.id},data:{status:'FAILED',leaseExpiresAt:null,lastFailure:'LEASE_EXPIRED'}});
        await tx.agentosWorkflow.update({where:{id},data:{status:'FAILED'}});
        return {kind:'exhausted'} as const;
      }
      const attempt=step.attempt+1;
      const leaseExpiresAt=new Date(now.getTime()+stepTimeoutSeconds*1000);
      await tx.agentosWorkflowStep.update({where:{id:step.id},data:{
        status:'RUNNING',claimedAt:now,attempt,leaseExpiresAt,
        ...(step.status==='RUNNING'?{lastFailure:'LEASE_EXPIRED'}:{}),
      }});
      return {kind:'ok',task:{...task,dependencies,attempt,leaseExpiresAt,duplicate:false}} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'workflow_task_not_found'});
    if(result.kind==='conflict')return reply.code(409).send({error:'workflow_task_not_ready'});
    if(result.kind==='exhausted')return reply.code(409).send({error:'workflow_attempts_exhausted'});
    return result.task;
  });
  app.post(base+'/:id/complete',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=params.safeParse(req.params),body=completeInput.safeParse(req.body);
    if(!p.success||!p.data.id||!body.success)return reply.code(400).send({error:'invalid_workflow_result'});
    const id=p.data.id,agentId=actor.agentId;
    if(!agentId)return reply.code(403).send({error:'assigned_agent_required'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'multiagent'))return {kind:'denied'} as const;
      const step=await tx.agentosWorkflowStep.findFirst({
        where:{workflowId:id,agentId,workflow:{ownerId:actor.ownerId}},
        select:{id:true,status:true,output:true,attempt:true,leaseExpiresAt:true,workflow:{select:{status:true,stepTimeoutSeconds:true}}},
      });
      if(!step)return {kind:'missing'} as const;
      const leased=step.workflow.stepTimeoutSeconds!==null;
      if(leased?body.data.attempt!==step.attempt:body.data.attempt!==undefined)return {kind:'conflict'} as const;
      if(step.status==='COMPLETED'&&step.output===body.data.output&&['RUNNING','COMPLETED'].includes(step.workflow.status))
        return {kind:'ok',status:step.workflow.status,duplicate:true} as const;
      if(step.workflow.status!=='RUNNING'||step.status!=='RUNNING')return {kind:'conflict'} as const;
      const now=new Date();
      if(leased&&(!step.leaseExpiresAt||step.leaseExpiresAt<=now))return {kind:'conflict'} as const;
      await tx.agentosWorkflowStep.update({where:{id:step.id},data:{status:'COMPLETED',output:body.data.output,completedAt:now,leaseExpiresAt:null}});
      const remaining=await tx.agentosWorkflowStep.count({where:{workflowId:id,status:{not:'COMPLETED'}}});
      const status=remaining===0?'COMPLETED':'RUNNING';
      await tx.agentosWorkflow.update({where:{id},data:{status}});
      return {kind:'ok',status,duplicate:false} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'workflow_task_not_found'});
    if(result.kind==='conflict')return reply.code(409).send({error:'workflow_state_conflict'});
    return {status:result.status,duplicate:result.duplicate};
  });
  app.post(base+'/:id/fail',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=params.safeParse(req.params),body=failureInput.safeParse(req.body);
    if(!p.success||!p.data.id||!body.success)return reply.code(400).send({error:'invalid_workflow_failure'});
    const id=p.data.id,agentId=actor.agentId;
    if(!agentId)return reply.code(403).send({error:'assigned_agent_required'});
    const {attempt,reason}=body.data;
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'multiagent'))return {kind:'denied'} as const;
      const step=await tx.agentosWorkflowStep.findFirst({
        where:{workflowId:id,agentId,workflow:{ownerId:actor.ownerId}},
        select:{id:true,status:true,attempt:true,lastFailure:true,leaseExpiresAt:true,workflow:{select:{status:true}}},
      });
      if(!step)return {kind:'missing'} as const;
      if(step.attempt!==attempt)return {kind:'conflict'} as const;
      const {status}=step.workflow;
      if(step.lastFailure===reason&&((status==='RUNNING'&&step.status==='ACCEPTED')||(status==='FAILED'&&step.status==='FAILED'))){
        return {kind:'ok',status,duplicate:true} as const;
      }
      if(status!=='RUNNING'||step.status!=='RUNNING'||!step.leaseExpiresAt||step.leaseExpiresAt<=new Date()){
        return {kind:'conflict'} as const;
      }
      const exhausted=attempt===maxAttempts;
      await tx.agentosWorkflowStep.update({where:{id:step.id},data:{
        status:exhausted?'FAILED':'ACCEPTED',leaseExpiresAt:null,lastFailure:reason,
      }});
      if(exhausted)await tx.agentosWorkflow.update({where:{id},data:{status:'FAILED'}});
      return {kind:'ok',status:exhausted?'FAILED':'RUNNING',duplicate:false} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'workflow_task_not_found'});
    if(result.kind==='conflict')return reply.code(409).send({error:'workflow_state_conflict'});
    return {status:result.status,duplicate:result.duplicate};
  });
  app.post(base+'/:id/cancel',options,async(req,reply)=>{
    const actor=await account(req,reply,true);if(!actor)return;
    const p=params.safeParse(req.params);
    if(!p.success||!p.data.id||!empty.safeParse(req.body).success)return reply.code(400).send({error:'invalid_workflow_cancel'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'multiagent'))return null;
      return tx.agentosWorkflow.updateMany({where:{id,ownerId:actor.ownerId,status:{in:['DRAFT','RUNNING']}},data:{status:'CANCELLED'}});
    });
    if(!result)return reply.code(403).send({error:'workspace_access_denied'});
    if(!result.count)return reply.code(404).send({error:'active_workflow_not_found'});
    return {status:'CANCELLED'};
  });
  app.delete(base+'/:id',options,async(req,reply)=>{
    const actor=await account(req,reply,true);if(!actor)return;
    const p=params.safeParse(req.params);
    if(!p.success||!p.data.id)return reply.code(404).send({error:'workflow_not_found'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'multiagent'))return null;
      return tx.agentosWorkflow.deleteMany({where:{id,ownerId:actor.ownerId,status:{in:['CANCELLED','COMPLETED','FAILED']}}});
    });
    if(!result)return reply.code(403).send({error:'workspace_access_denied'});
    if(!result.count)return reply.code(404).send({error:'terminal_workflow_not_found'});
    return {deleted:true};
  });
}
