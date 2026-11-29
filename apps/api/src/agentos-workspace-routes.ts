import { createHash } from 'node:crypto';
import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import { Prisma, type PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { fieldsFor, parseWorkspacePayload } from './agentos-workspace-fields.js';

import { isAgentosSpace, lockAgentosActor, type AgentosActor } from './agentos-access.js';
type Actor = AgentosActor;
type Authenticate = (req:FastifyRequest, reply:FastifyReply)=>Promise<Actor|undefined>;
const maxFileBytes=131072;
const maxOwnerRecords=1000;
const maxSpaceRecords=100;
const maxOwnerFiles=20;
const maxOwnerEvents=2000;
const paramsSchema=z.object({space:z.string().max(32),id:z.string().cuid().optional()});
const title=z.string().trim().min(1).max(120);
const fileInput=z.object({
  name:z.string().min(1).max(120).regex(/^[A-Za-z0-9][A-Za-z0-9_.-]*$/).refine(name=>!name.endsWith('.')),
  base64:z.string().min(4).max(Math.ceil(maxFileBytes/3)*4).regex(/^[A-Za-z0-9+/]+={0,2}$/),
}).strict();
const createInput=z.object({title,payload:z.unknown(),file:fileInput.optional()}).strict();
const updateInput=z.object({title,payload:z.unknown(),version:z.number().int().min(1).max(2147483646)}).strict();
const deleteInput=z.object({version:z.number().int().min(1).max(2147483646)}).strict();
const recordView={
  id:true,space:true,title:true,payload:true,fileName:true,fileSize:true,fileSha256:true,
  version:true,createdAt:true,updatedAt:true,
} satisfies Prisma.AgentosRecordSelect;
const scope=(actor:Actor)=>({ownerId:actor.ownerId,actorKey:actor.actorKey});
const identity=(actor:Actor)=>({...scope(actor),agentId:actor.agentId});
async function event(tx:Prisma.TransactionClient,actor:Actor,space:string,recordId:string,action:string){
  await tx.agentosEvent.create({data:{...identity(actor),space,recordId,action}});
  // Bounded metadata-only activity history. No private payload or credentials in logs.
  const excess=await tx.agentosEvent.findMany({
    where:{ownerId:actor.ownerId},orderBy:[{createdAt:'desc'},{id:'desc'}],
    skip:maxOwnerEvents,take:100,select:{id:true},
  });
  if(excess.length) await tx.agentosEvent.deleteMany({where:{ownerId:actor.ownerId,id:{in:excess.map(row=>row.id)}}});
}
export function registerAgentosWorkspaceRoutes(app:FastifyInstance,db:PrismaClient,account:Authenticate){
  const readActor=async(req:FastifyRequest,reply:FastifyReply)=>{
    reply.header('cache-control','no-store');
    return account(req,reply);
  };
  const path=(req:FastifyRequest,reply:FastifyReply)=>{
    const parsed=paramsSchema.safeParse(req.params);
    if(!parsed.success||!fieldsFor(parsed.data.space)){
      reply.code(404).send({error:'workspace_not_found'});
      return;
    }
    return parsed.data;
  };
  const base='/agentos/workspaces/:space/records';
  app.get(base,async(req,reply)=>{
    const actor=await readActor(req,reply); if(!actor)return;
    const p=path(req,reply); if(!p)return;
    const query=z.object({q:z.string().trim().max(120).optional()}).strict().safeParse(req.query);
    if(!query.success)return reply.code(400).send({error:'invalid_search'});
    const rows=await db.agentosRecord.findMany({
      where:{...scope(actor),space:p.space},select:recordView,
      orderBy:[{updatedAt:'desc'},{id:'desc'}],take:maxSpaceRecords,
    });
    const q=query.data.q?.toLocaleLowerCase();
    return {records:q?rows.filter(row=>(row.title+' '+JSON.stringify(row.payload)).toLocaleLowerCase().includes(q)):rows};
  });
  app.post(base,{bodyLimit:196608,config:{rateLimit:{max:15,timeWindow:'1 minute'}}},async(req,reply)=>{
    const actor=await readActor(req,reply);if(!actor)return;
    const p=path(req,reply);if(!p)return;
    const parsed=createInput.safeParse(req.body);
    if(!parsed.success)return reply.code(400).send({error:'invalid_workspace_record'});
    const payload=parseWorkspacePayload(p.space,parsed.data.payload);
    if(!payload||(p.space==='files')!==Boolean(parsed.data.file))return reply.code(400).send({error:'invalid_workspace_payload'});
    let fileFields:{fileName?:string;fileSize?:number;fileSha256?:string;fileData?:Uint8Array<ArrayBuffer>}={};
    if(parsed.data.file){
      const bytes=Buffer.from(parsed.data.file.base64,'base64');
      if(!bytes.length||bytes.length>maxFileBytes||bytes.toString('base64')!==parsed.data.file.base64)
        return reply.code(400).send({error:'invalid_file_bytes'});
      fileFields={fileName:parsed.data.file.name,fileSize:bytes.length,fileSha256:createHash('sha256').update(bytes).digest('hex'),fileData:new Uint8Array(bytes)};
    }
    const row=await db.$transaction(async tx=>{
      if(!isAgentosSpace(p.space)||!await lockAgentosActor(tx,actor,p.space))return 'denied' as const;
      const total=await tx.agentosRecord.count({where:{ownerId:actor.ownerId}});
      const count=await tx.agentosRecord.count({where:{...scope(actor),space:p.space}});
      if(total>=maxOwnerRecords||count>=maxSpaceRecords)return null;
      if(p.space==='files'&&await tx.agentosRecord.count({where:{ownerId:actor.ownerId,space:'files'}})>=maxOwnerFiles)return null;
      const created=await tx.agentosRecord.create({data:{...identity(actor),space:p.space,title:parsed.data.title,payload,...fileFields},select:recordView});
      await event(tx,actor,p.space,created.id,'CREATE');
      return created;
    });
    if(row==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(!row)return reply.code(409).send({error:'workspace_quota_reached'});
    return reply.code(201).send(row);
  });
  app.put(base+'/:id',{config:{rateLimit:{max:30,timeWindow:'1 minute'}}},async(req,reply)=>{
    const actor=await readActor(req,reply);if(!actor)return;
    const p=path(req,reply);if(!p?.id)return;
    const parsed=updateInput.safeParse(req.body);
    if(!parsed.success)return reply.code(400).send({error:'invalid_workspace_record'});
    const payload=parseWorkspacePayload(p.space,parsed.data.payload);
    if(!payload)return reply.code(400).send({error:'invalid_workspace_payload'});
    const id=p.id;
    const row=await db.$transaction(async tx=>{
      if(!isAgentosSpace(p.space)||!await lockAgentosActor(tx,actor,p.space))return {kind:'denied'} as const;
      const where={...scope(actor),space:p.space,id};
      const current=await tx.agentosRecord.findFirst({where,select:{version:true}});
      if(!current)return {kind:'missing'} as const;
      if(current.version!==parsed.data.version)return {kind:'stale'} as const;
      const updated=await tx.agentosRecord.update({where:{id},data:{title:parsed.data.title,payload,version:{increment:1}},select:recordView});
      if(p.space==='memory')await tx.agentosMemoryEmbedding.deleteMany({where:{recordId:id}});
      await event(tx,actor,p.space,id,'UPDATE');
      return {kind:'ok',updated} as const;
    });
    if(row.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(row.kind==='missing')return reply.code(404).send({error:'record_not_found'});
    if(row.kind==='stale')return reply.code(409).send({error:'record_version_conflict'});
    return row.updated;
  });
  app.delete(base+'/:id',{config:{rateLimit:{max:30,timeWindow:'1 minute'}}},async(req,reply)=>{
    const actor=await readActor(req,reply);if(!actor)return;
    const p=path(req,reply);if(!p?.id)return;
    const parsed=deleteInput.safeParse(req.body);
    if(!parsed.success)return reply.code(400).send({error:'invalid_record_version'});
    const id=p.id;
    const result=await db.$transaction(async tx=>{
      if(!isAgentosSpace(p.space)||!await lockAgentosActor(tx,actor,p.space))return 'denied';
      const where={...scope(actor),space:p.space,id};
      const current=await tx.agentosRecord.findFirst({where,select:{version:true}});
      if(!current)return 'missing';
      if(current.version!==parsed.data.version)return 'stale';
      await tx.agentosRecord.delete({where:{id}});
      await event(tx,actor,p.space,id,'DELETE');
      return 'ok';
    });
    if(result==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result==='missing')return reply.code(404).send({error:'record_not_found'});
    if(result==='stale')return reply.code(409).send({error:'record_version_conflict'});
    return {deleted:true};
  });
  app.get(base+'/:id/download',async(req,reply)=>{
    const actor=await readActor(req,reply);if(!actor)return;
    const p=path(req,reply);if(!p?.id)return;
    if(p.space!=='files')return reply.code(404).send({error:'file_not_found'});
    const row=await db.agentosRecord.findFirst({where:{...scope(actor),space:'files',id:p.id},select:{fileName:true,fileSize:true,fileSha256:true,fileData:true}});
    if(!row?.fileData||!row.fileName||!row.fileSha256)return reply.code(404).send({error:'file_not_found'});
    // Validate persisted metadata again before using it as a response header.
    if(!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/.test(row.fileName)||row.fileName.endsWith('.'))return reply.code(500).send({error:'file_integrity_failed'});
    const bytes=Buffer.from(row.fileData);
    if(bytes.length!==row.fileSize||createHash('sha256').update(bytes).digest('hex')!==row.fileSha256)
      return reply.code(500).send({error:'file_integrity_failed'});
    // Never serve uploaded HTML/scripts inline. No server-side file execution.
    return reply.type('application/octet-stream').header('x-content-type-options','nosniff')
      .header('content-disposition','attachment; filename="'+row.fileName+'"').send(bytes);
  });
  app.get('/agentos/activity',async(req,reply)=>{
    const actor=await readActor(req,reply);if(!actor)return;
    const events=await db.agentosEvent.findMany({where:scope(actor),orderBy:[{createdAt:'desc'},{id:'desc'}],take:100,select:{id:true,space:true,recordId:true,action:true,createdAt:true}});
    return {events,retention:'latest_2000_per_account',scope:'workspace_record_changes'};
  });
}
