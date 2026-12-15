import type {FastifyInstance,FastifyRequest,FastifyReply} from 'fastify';
import type {Prisma,PrismaClient} from '@prisma/client';
import {z} from 'zod';
import {lockAgentosActor,type AgentosActor} from './agentos-access.js';
import {localOperations,localSkillInput,executeLocalSkill} from './agentos-local-engine.js';

type Authenticate=(req:FastifyRequest,reply:FastifyReply)=>Promise<AgentosActor|undefined>;
const scope=(actor:AgentosActor)=>({ownerId:actor.ownerId,actorKey:actor.actorKey});
const pathInput=z.object({space:z.literal('deploy'),id:z.string().cuid().optional()}).strict();
const createInput=z.object({title:z.string().trim().min(1).max(120),operation:z.enum(localOperations)}).strict();
const versionInput=z.object({operation:z.enum(localOperations)}).strict();
const activateInput=z.object({version:z.number().int().min(1).max(10),authorizeLocalActivation:z.literal(true)}).strict();
const invokeInput=z.object({text:z.string().max(8000)}).strict();
const empty=z.object({}).strict();
const view={id:true,title:true,activeVersion:true,createdAt:true,updatedAt:true,versions:{select:{version:true,operation:true,createdAt:true},orderBy:{version:'desc' as const}}} satisfies Prisma.AgentosReleaseSelect;
const options={bodyLimit:65536,config:{rateLimit:{max:20,timeWindow:'1 minute'}}};
const permitted=async(tx:Prisma.TransactionClient,actor:AgentosActor)=>await lockAgentosActor(tx,actor,'deploy')&&await lockAgentosActor(tx,actor,'skills');
async function audit(tx:Prisma.TransactionClient,actor:AgentosActor,id:string,action:string){
  await tx.agentosEvent.create({data:{...scope(actor),agentId:actor.agentId,space:'deploy',recordId:id,action}});
  const old=await tx.agentosEvent.findMany({where:{ownerId:actor.ownerId},orderBy:[{createdAt:'desc'},{id:'desc'}],skip:2000,take:100,select:{id:true}});
  if(old.length)await tx.agentosEvent.deleteMany({where:{ownerId:actor.ownerId,id:{in:old.map(x=>x.id)}}});
}
export function registerAgentosReleaseRoutes(app:FastifyInstance,db:PrismaClient,account:Authenticate){
  const base='/agentos/workspaces/:space/releases';
  app.get(base,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    if(!pathInput.safeParse(req.params).success)return reply.code(404).send({error:'release_not_found'});
    const releases=await db.agentosRelease.findMany({where:scope(actor),select:view,orderBy:{createdAt:'desc'},take:10});
    return {releases,mode:'private_local_skill_service'};
  });
  app.post(base,options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    if(!pathInput.safeParse(req.params).success)return reply.code(404).send({error:'release_not_found'});
    const input=createInput.safeParse(req.body);
    if(!input.success)return reply.code(400).send({error:'invalid_release'});
    const result=await db.$transaction(async tx=>{
      if(!await permitted(tx,actor))return {kind:'denied'} as const;
      if(await tx.agentosRelease.count({where:{ownerId:actor.ownerId}})>=10)return {kind:'quota'} as const;
      const release=await tx.agentosRelease.create({data:{...scope(actor),agentId:actor.agentId,title:input.data.title,versions:{create:{version:1,operation:input.data.operation}}},select:view});
      await audit(tx,actor,release.id,'RELEASE_CREATE');
      return {kind:'ok',release} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='quota')return reply.code(409).send({error:'release_quota_reached'});
    return reply.code(201).send(result.release);
  });
  app.post(base+'/:id/versions',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params),input=versionInput.safeParse(req.body);
    if(!p.success||!p.data.id||!input.success)return reply.code(400).send({error:'invalid_release_version'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await permitted(tx,actor))return {kind:'denied'} as const;
      const release=await tx.agentosRelease.findFirst({where:{...scope(actor),id},select:{id:true}});
      if(!release)return {kind:'missing'} as const;
      const latest=await tx.agentosReleaseVersion.findFirst({where:{releaseId:id},orderBy:{version:'desc'},select:{version:true}});
      if(!latest||latest.version>=10)return {kind:'quota'} as const;
      const version=await tx.agentosReleaseVersion.create({data:{releaseId:id,version:latest.version+1,operation:input.data.operation},select:{version:true,operation:true,createdAt:true}});
      await audit(tx,actor,id,'RELEASE_VERSION');
      return {kind:'ok',version} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'release_not_found'});
    if(result.kind==='quota')return reply.code(409).send({error:'release_version_quota'});
    return reply.code(201).send(result.version);
  });
  app.post(base+'/:id/activate',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params),input=activateInput.safeParse(req.body);
    if(!p.success||!p.data.id||!input.success)return reply.code(400).send({error:'explicit_activation_required'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await permitted(tx,actor))return {kind:'denied'} as const;
      const release=await tx.agentosRelease.findFirst({where:{...scope(actor),id},select:{activeVersion:true}});
      if(!release)return {kind:'missing'} as const;
      const version=await tx.agentosReleaseVersion.findUnique({where:{releaseId_version:{releaseId:id,version:input.data.version}},select:{version:true}});
      if(!version)return {kind:'missing'} as const;
      if(release.activeVersion!==version.version){
        await tx.agentosRelease.update({where:{id},data:{activeVersion:version.version}});
        await audit(tx,actor,id,'RELEASE_ACTIVATE');
      }
      return {kind:'ok',activeVersion:version.version} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'release_version_not_found'});
    return {activeVersion:result.activeVersion};
  });
  app.post(base+'/:id/invoke',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params),input=invokeInput.safeParse(req.body);
    if(!p.success||!p.data.id||!input.success)return reply.code(400).send({error:'invalid_release_input'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await permitted(tx,actor))return {kind:'denied'} as const;
      const release=await tx.agentosRelease.findFirst({where:{...scope(actor),id},select:{activeVersion:true}});
      if(!release)return {kind:'missing'} as const;
      if(release.activeVersion===null)return {kind:'inactive'} as const;
      const version=await tx.agentosReleaseVersion.findUnique({where:{releaseId_version:{releaseId:id,version:release.activeVersion}},select:{operation:true,version:true}});
      if(!version)return {kind:'inactive'} as const;
      const skill=localSkillInput.safeParse({operation:version.operation,text:input.data.text});
      if(!skill.success)return {kind:'inactive'} as const;
      const output=executeLocalSkill(skill.data);
      await audit(tx,actor,id,'RELEASE_INVOKE');
      return {kind:'ok',version:version.version,operation:version.operation,output} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'release_not_found'});
    if(result.kind==='inactive')return reply.code(409).send({error:'release_inactive'});
    return {releaseId:id,version:result.version,operation:result.operation,output:result.output};
  });
  app.post(base+'/:id/disable',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params);
    if(!p.success||!p.data.id||!empty.safeParse(req.body).success)return reply.code(400).send({error:'invalid_release_disable'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'deploy'))return 'denied';
      const row=await tx.agentosRelease.findFirst({where:{...scope(actor),id},select:{activeVersion:true}});
      if(!row)return 'missing';
      if(row.activeVersion!==null){
        await tx.agentosRelease.update({where:{id},data:{activeVersion:null}});
        await audit(tx,actor,id,'RELEASE_DISABLE');
      }
      return 'ok';
    });
    if(result==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result==='missing')return reply.code(404).send({error:'release_not_found'});
    return {activeVersion:null};
  });
  app.delete(base+'/:id',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params);
    if(!p.success||!p.data.id)return reply.code(404).send({error:'release_not_found'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'deploy'))return 'denied';
      const row=await tx.agentosRelease.findFirst({where:{...scope(actor),id},select:{activeVersion:true}});
      if(!row)return 'missing';
      if(row.activeVersion!==null)return 'active';
      await tx.agentosRelease.delete({where:{id}});
      await audit(tx,actor,id,'RELEASE_DELETE');
      return 'ok';
    });
    if(result==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result==='missing')return reply.code(404).send({error:'release_not_found'});
    if(result==='active')return reply.code(409).send({error:'disable_release_first'});
    return {deleted:true};
  });
}
