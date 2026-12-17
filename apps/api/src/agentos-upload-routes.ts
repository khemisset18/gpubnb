import {createHash} from 'node:crypto';
import type {FastifyInstance,FastifyRequest,FastifyReply} from 'fastify';
import type {Prisma,PrismaClient} from '@prisma/client';
import {z} from 'zod';
import {lockAgentosActor,lockAgentosOwner,type AgentosActor} from './agentos-access.js';

export const chunkSize=131072;
export const maxUploadBytes=8388608;
export const maxAccountUploadBytes=33554432;
const maxUploads=20;
const sha=z.string().regex(/^[a-f0-9]{64}$/);
const filename=z.string().min(1).max(120).regex(/^[A-Za-z0-9][A-Za-z0-9_.-]*$/).refine(n=>!n.endsWith('.'));
const manifestInput=z.object({name:filename,size:z.number().int().min(1).max(maxUploadBytes),sha256:sha}).strict();
const chunkInput=z.object({base64:z.string().min(4).max(Math.ceil(chunkSize/3)*4).regex(/^[A-Za-z0-9+/]+={0,2}$/),sha256:sha}).strict();
const pathInput=z.object({space:z.literal('files'),id:z.string().cuid().optional(),position:z.coerce.number().int().min(0).max(63).optional()}).strict();
const empty=z.object({}).strict();
const view={id:true,name:true,size:true,sha256:true,status:true,expiresAt:true,createdAt:true,updatedAt:true} satisfies Prisma.AgentosUploadSelect;
const scope=(actor:AgentosActor)=>({ownerId:actor.ownerId,actorKey:actor.actorKey});
const active=(now:Date):Prisma.AgentosUploadWhereInput=>({OR:[{status:'READY'},{status:'UPLOADING',expiresAt:{gt:now}}]});
const hash=(data:Uint8Array)=>createHash('sha256').update(data).digest('hex');
export function expectedChunkSize(size:number,position:number):number{
  return position>=0&&Number.isInteger(position)?Math.max(0,Math.min(chunkSize,size-position*chunkSize)):0;
}

export async function purgeExpiredAgentosUploads(db: PrismaClient, now = new Date(), signal?: AbortSignal): Promise<number> {
  const expiry = { status: 'UPLOADING', expiresAt: { lte: now } };
  const expired = await db.agentosUpload.findMany({
    where: expiry, select: { id: true, ownerId: true },
    orderBy: { expiresAt: 'asc' }, take: 100,
  });
  const batches = new Map<string, string[]>();
  for (const { id, ownerId } of expired) {
    const ids = batches.get(ownerId) ?? [];
    ids.push(id);
    batches.set(ownerId, ids);
  }
  let total = 0;
  for (const [ownerId, ids] of batches) {
    if (signal?.aborted) break;
    total += await db.$transaction(async tx => {
      if (!await lockAgentosOwner(tx, ownerId)) return 0;
      const deleted = await tx.agentosUpload.deleteMany({
        where: { ...expiry, ownerId, id: { in: ids } },
      });
      return deleted.count;
    });
  }
  return total;
}

type Authenticate=(req:FastifyRequest,reply:FastifyReply)=>Promise<AgentosActor|undefined>;
const options={bodyLimit:196608,config:{rateLimit:{max:90,timeWindow:'1 minute'}}};
export function registerAgentosUploadRoutes(app:FastifyInstance,db:PrismaClient,account:Authenticate){
  const base='/agentos/workspaces/:space/uploads';
  app.get(base,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    if(!pathInput.safeParse(req.params).success)return reply.code(404).send({error:'uploads_not_found'});
    const rows=await db.agentosUpload.findMany({where:{...scope(actor),...active(new Date())},select:view,orderBy:{createdAt:'desc'},take:maxUploads});
    return {uploads:rows,chunkSize,maxUploadBytes,maxAccountUploadBytes};
  });
  app.post(base,options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    if(!pathInput.safeParse(req.params).success)return reply.code(404).send({error:'uploads_not_found'});
    const input=manifestInput.safeParse(req.body);
    if(!input.success)return reply.code(400).send({error:'invalid_upload_manifest'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'files'))return {kind:'denied'} as const;
      const now=new Date();
      await tx.agentosUpload.deleteMany({where:{ownerId:actor.ownerId,status:'UPLOADING',expiresAt:{lte:now}}});
      const totals=await tx.agentosUpload.aggregate({where:{ownerId:actor.ownerId},_sum:{size:true},_count:{_all:true}});
      if(totals._count._all>=maxUploads||(totals._sum.size??0)+input.data.size>maxAccountUploadBytes)return {kind:'quota'} as const;
      const upload=await tx.agentosUpload.create({data:{...scope(actor),agentId:actor.agentId,...input.data,expiresAt:new Date(now.getTime()+3600000)},select:view});
      return {kind:'ok',upload} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='quota')return reply.code(409).send({error:'upload_quota_reached'});
    return reply.code(201).send({...result.upload,chunkSize});
  });
  app.get(base+'/:id',async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params);
    if(!p.success||!p.data.id)return reply.code(404).send({error:'upload_not_found'});
    const row=await db.agentosUpload.findFirst({where:{...scope(actor),id:p.data.id,...active(new Date())},select:{...view,chunks:{select:{position:true,size:true,sha256:true},orderBy:{position:'asc'}}}});
    if(!row)return reply.code(404).send({error:'upload_not_found'});
    return row;
  });
  app.put(base+'/:id/chunks/:position',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params),input=chunkInput.safeParse(req.body);
    if(!p.success||!p.data.id||p.data.position===undefined||!input.success)return reply.code(400).send({error:'invalid_upload_chunk'});
    const id=p.data.id,position=p.data.position;
    const bytes=Buffer.from(input.data.base64,'base64');
    if(bytes.length>chunkSize||bytes.toString('base64')!==input.data.base64||hash(bytes)!==input.data.sha256)return reply.code(400).send({error:'invalid_chunk_integrity'});
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'files'))return 'denied';
      const row=await tx.agentosUpload.findFirst({where:{...scope(actor),id,status:'UPLOADING',expiresAt:{gt:new Date()}},select:{size:true}});
      if(!row)return 'missing';
      const expected=expectedChunkSize(row.size,position);
      if(!expected||expected!==bytes.length)return 'invalid';
      const where={uploadId_position:{uploadId:id,position}};
      const previous=await tx.agentosUploadChunk.findUnique({where,select:{size:true,sha256:true}});
      if(previous)return previous.size===bytes.length&&previous.sha256===input.data.sha256?'duplicate':'conflict';
      await tx.agentosUploadChunk.create({data:{uploadId:id,position,size:bytes.length,sha256:input.data.sha256,data:new Uint8Array(bytes)}});
      return 'ok';
    });
    if(result==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result==='missing')return reply.code(404).send({error:'upload_not_found'});
    if(result==='invalid')return reply.code(400).send({error:'invalid_chunk_position_or_size'});
    if(result==='conflict')return reply.code(409).send({error:'chunk_conflict'});
    return reply.code(result==='duplicate'?200:201).send({position,duplicate:result==='duplicate'});
  });
  app.post(base+'/:id/finalize',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params);
    if(!p.success||!p.data.id||!empty.safeParse(req.body).success)return reply.code(400).send({error:'invalid_finalize'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'files'))return {kind:'denied'} as const;
      const row=await tx.agentosUpload.findFirst({where:{...scope(actor),id,...active(new Date())},select:view});
      if(!row)return {kind:'missing'} as const;
      if(row.status==='READY')return {kind:'ok',upload:row} as const;
      const count=Math.ceil(row.size/chunkSize);
      const chunks=await tx.agentosUploadChunk.findMany({where:{uploadId:id},select:{position:true,size:true,sha256:true,data:true},orderBy:{position:'asc'},take:64});
      if(chunks.length!==count)return {kind:'incomplete'} as const;
      const digest=createHash('sha256');
      for(let position=0;position<count;position++){
        const part=chunks[position]!;
        if(part.position!==position||part.size!==expectedChunkSize(row.size,position)||part.data.length!==part.size||hash(part.data)!==part.sha256)return {kind:'integrity'} as const;
        digest.update(part.data);
      }
      if(digest.digest('hex')!==row.sha256)return {kind:'integrity'} as const;
      const upload=await tx.agentosUpload.update({where:{id},data:{status:'READY',expiresAt:null},select:view});
      await tx.agentosEvent.create({data:{...scope(actor),agentId:actor.agentId,space:'files',recordId:id,action:'UPLOAD_FINALIZE'}});
      const excess=await tx.agentosEvent.findMany({where:{ownerId:actor.ownerId},orderBy:[{createdAt:'desc'},{id:'desc'}],skip:2000,take:100,select:{id:true}});
      if(excess.length)await tx.agentosEvent.deleteMany({where:{ownerId:actor.ownerId,id:{in:excess.map(x=>x.id)}}});
      return {kind:'ok',upload} as const;
    });
    if(result.kind==='denied')return reply.code(403).send({error:'workspace_access_denied'});
    if(result.kind==='missing')return reply.code(404).send({error:'upload_not_found'});
    if(result.kind==='incomplete')return reply.code(409).send({error:'upload_incomplete'});
    if(result.kind==='integrity')return reply.code(409).send({error:'upload_integrity_failed'});
    return result.upload;
  });
  app.get(base+'/:id/chunks/:position',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params);
    if(!p.success||!p.data.id||p.data.position===undefined)return reply.code(404).send({error:'chunk_not_found'});
    const part=await db.agentosUploadChunk.findFirst({where:{uploadId:p.data.id,position:p.data.position,upload:{...scope(actor),status:'READY'}},select:{size:true,sha256:true,data:true,upload:{select:{size:true}}}});
    if(!part)return reply.code(404).send({error:'chunk_not_found'});
    if(part.size!==expectedChunkSize(part.upload.size,p.data.position)||part.data.length!==part.size||hash(part.data)!==part.sha256)return reply.code(500).send({error:'chunk_integrity_failed'});
    return reply.type('application/octet-stream').header('x-content-type-options','nosniff').header('content-disposition','attachment; filename="chunk.bin"').header('x-content-sha256',part.sha256).send(Buffer.from(part.data));
  });
  app.delete(base+'/:id',options,async(req,reply)=>{
    const actor=await account(req,reply);if(!actor)return;
    const p=pathInput.safeParse(req.params);
    if(!p.success||!p.data.id)return reply.code(404).send({error:'upload_not_found'});
    const id=p.data.id;
    const result=await db.$transaction(async tx=>{
      if(!await lockAgentosActor(tx,actor,'files'))return null;
      return tx.agentosUpload.deleteMany({where:{...scope(actor),id}});
    });
    if(!result)return reply.code(403).send({error:'workspace_access_denied'});
    if(!result.count)return reply.code(404).send({error:'upload_not_found'});
    return {deleted:true};
  });
}
